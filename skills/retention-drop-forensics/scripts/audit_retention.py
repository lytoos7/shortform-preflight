#!/usr/bin/env python3
"""
retention-drop-forensics (v1.3.3): Audits short-form videos (.mp4/.mov) via
ffmpeg/ffprobe for hook dead air, mid-video silence gaps, style-aware visual
stagnation, and audio loudness/true-peak targets. Also supports pre-render
pacing audits on .srt, .ass, Whisper .json, and .txt scripts.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

STYLE_PRESETS = {
    "talking-head": {"scene_threshold": 0.10, "max_static_s": 4.5},
    "documentary":  {"scene_threshold": 0.15, "max_static_s": 3.5},
    "fast-cut":     {"scene_threshold": 0.20, "max_static_s": 2.5},
}

# Mid-video dead air is only a finding at >= 0.65s; shorter pauses are normal
# speech breathing room. The generated silenceremove repair command MUST use
# this same threshold, never the finer 0.35s hook-detection floor.
MID_SILENCE_MIN_S = 0.65

RULE_CAPS = {
    "hook-dead-air": 10,
    "missing-audio-track": 15,
    "mid-video-dead-air": 8,
    "audio-decode-failed": 6,
    "video-decode-failed": 6,
    "visual-stagnation": 8,
    "audio-too-quiet": 6,
    "audio-over-compressed": 4,
    "audio-clipping-risk": 6,
    "weak-greeting-hook": 10,
    "slow-speaking-pace": 4,
    "overlong-script": 4,
}


def compute_capped_score(findings: list[dict], max_score: int = 30) -> int:
    weights = {"CRITICAL": 9.0, "HIGH": 4.5, "MEDIUM": 2.0}
    per_rule: dict[str, float] = {}
    for f in findings:
        r = f["rule"]
        per_rule[r] = per_rule.get(r, 0.0) + weights.get(f["severity"], 2.0)
    deduction = sum(min(v, float(RULE_CAPS.get(r, 6))) for r, v in per_rule.items())
    return max(0, int(round(max_score - deduction)))


def parse_silencedetect_output(stderr_text: str, duration: float) -> list[tuple[float, float, float]]:
    """Parse FFmpeg silencedetect stderr reliably across FFmpeg versions."""
    silences = []
    current_start = None
    for line in stderr_text.splitlines():
        ms = re.search(r"silence_start:\s*(-?[0-9.]+)", line)
        if ms:
            current_start = max(0.0, float(ms.group(1)))
            continue
        me = re.search(r"silence_end:\s*([0-9.]+)", line)
        if me:
            end_val = float(me.group(1))
            st_val = current_start if current_start is not None else max(0.0, end_val - 0.5)
            silences.append((st_val, end_val, max(0.0, end_val - st_val)))
            current_start = None
    if current_start is not None and duration > current_start:
        silences.append((current_start, duration, duration - current_start))
    return silences


def parse_ebur128_output(stderr_text: str) -> tuple[float | None, float | None]:
    """Parse integrated LUFS and True Peak dBFS across FFmpeg 5, 6, and 7 summary layouts."""
    lufs_i = None
    true_peak = None

    summary_idx = stderr_text.rfind("Summary:")
    search_block = stderr_text[summary_idx:] if summary_idx != -1 else stderr_text

    m_i = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", search_block)
    if not m_i:
        m_i = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", stderr_text)
    if m_i:
        lufs_i = float(m_i[-1])

    m_tp = re.findall(r"(?:True\s*peak[\s\S]{0,40}?)?Peak:\s*(-?[0-9.]+)\s*dBFS", search_block)
    if not m_tp:
        m_tp = re.findall(r"TP:\s*(-?[0-9.]+)\s*dBFS", stderr_text)
    if m_tp:
        true_peak = float(m_tp[-1])

    return lufs_i, true_peak


def parse_scene_cuts_output(stderr_text: str, duration: float) -> list[float]:
    """Extract scene-change timestamps from FFmpeg showinfo filter stderr."""
    pts = [float(x) for x in re.findall(r"pts_time:\s*([0-9.]+)", stderr_text)]
    cuts = [0.0] + [t for t in pts if 0.0 < t < duration] + ([duration] if duration > 0 else [])
    return sorted(set(cuts))


def evaluate_audio_loudness(
    lufs_i: float | None,
    true_peak: float | None,
    target_lufs: float = -14.0,
    target_tp: float = -1.5,
) -> list[dict]:
    """Evaluate integrated loudness and true peak against configurable mastering targets."""
    findings = []
    quiet_floor = target_lufs - 4.0
    hot_ceiling = target_lufs + 3.5

    if lufs_i is not None:
        if lufs_i < quiet_floor:
            findings.append({
                "severity": "HIGH",
                "rule": "audio-too-quiet",
                "timestamp": "full video",
                "detail": f"Integrated loudness is {lufs_i:.1f} LUFS (target {target_lufs:.1f} LUFS; quiet below {quiet_floor:.1f} LUFS).",
                "fix": f"Normalize with `loudnorm=I={target_lufs:.1f}:TP={target_tp:.1f}:LRA=11`.",
            })
        elif lufs_i > hot_ceiling:
            findings.append({
                "severity": "MEDIUM",
                "rule": "audio-over-compressed",
                "timestamp": "full video",
                "detail": f"Integrated loudness is {lufs_i:.1f} LUFS (hotter than {target_lufs:.1f} LUFS target; platform may attenuate).",
                "fix": f"Normalize to `{target_lufs:.1f} LUFS` with `{target_tp:.1f} dBTP` ceiling.",
            })

    if true_peak is not None and true_peak > target_tp + 0.2:
        sev = "HIGH" if true_peak > -0.3 else "MEDIUM"
        findings.append({
            "severity": sev,
            "rule": "audio-clipping-risk",
            "timestamp": "full video",
            "detail": f"Audio true peak reaches {true_peak:.1f} dBFS (exceeds target ceiling {target_tp:.1f} dBTP).",
            "fix": f"Apply limiter/loudnorm with `TP={target_tp:.1f}` to prevent AAC inter-sample clipping.",
        })

    return findings


def parse_srt_blocks(text: str) -> list[tuple[float, float, str]]:
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    out = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        tline = next((ln for ln in lines if "-->" in ln), None)
        if not tline:
            continue
        m = re.search(
            r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})",
            tline,
        )
        if not m:
            continue
        s = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4).ljust(3, "0")) / 1000.0
        e = int(m.group(5)) * 3600 + int(m.group(6)) * 60 + int(m.group(7)) + int(m.group(8).ljust(3, "0")) / 1000.0
        # Caption text is everything AFTER the timing line. Taking lines by
        # position (instead of filtering out digit-only lines) keeps legitimate
        # numeric caption text such as "2026" or "100" intact; the SRT cue
        # index sits before the timing line, so it is excluded automatically.
        t_idx = lines.index(tline)
        body = " ".join(lines[t_idx + 1:])
        out.append((s, e, body))
    return out


def parse_ass_cues(text: str) -> list[tuple[float, float, str]]:
    """Parse ASS/SSA Dialogue lines into (start, end, text) cues."""
    out = []
    for line in text.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        parts = line[len("Dialogue:"):].split(",", 9)
        if len(parts) < 10:
            continue
        try:
            def _ts(ts: str) -> float:
                h, m, s = ts.strip().split(":")
                return int(h) * 3600 + int(m) * 60 + float(s)
            start, end = _ts(parts[1]), _ts(parts[2])
        except ValueError:
            continue
        body = re.sub(r"\{[^}]*\}", "", parts[9]).replace("\\N", " ").replace("\\n", " ").strip()
        out.append((start, end, body))
    return out


def parse_whisper_cues(text: str) -> list[tuple[float, float, str]]:
    """Parse Whisper JSON output (segments list or segment array) into cues."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    segments = []
    if isinstance(data, dict) and isinstance(data.get("segments"), list):
        segments = data["segments"]
    elif isinstance(data, list):
        segments = data
    out = []
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        body = str(seg.get("text", seg.get("word", ""))).strip()
        if not body:
            # Match caption-readability-lint: text-less segments are not
            # cues, so a file of only empty segments reads as empty.
            continue
        try:
            start = float(seg.get("start", 0.0))
            end = float(seg.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        out.append((start, end, body))
    return out


def audit_script_pacing(script_path: Path) -> dict:
    raw = script_path.read_text(encoding="utf-8-sig", errors="ignore")
    findings = []
    stats = {}

    suffix = script_path.suffix.lower()
    if suffix in (".srt", ".ass", ".json"):
        if suffix == ".srt":
            cues = parse_srt_blocks(raw)
        elif suffix == ".ass":
            cues = parse_ass_cues(raw)
        else:
            cues = parse_whisper_cues(raw)
        if not cues:
            # An empty subtitle file is a hard failure, scored exactly like
            # caption-readability-lint scores it: 0 with a CRITICAL finding.
            return {
                "module": "retention-drop-forensics",
                "mode": "script",
                "input": str(script_path),
                "score": 0,
                "max_score": 30,
                "stats": {},
                "findings": [{
                    "severity": "CRITICAL",
                    "rule": "empty-captions",
                    "timestamp": "full script",
                    "detail": "No valid subtitle cues found.",
                    "fix": "Check that the file is a valid subtitle file with at least one timed cue, then re-run.",
                }],
                "ffmpeg_fix": None,
            }
        first_start = cues[0][0]
        total_dur = cues[-1][1]
        total_words = sum(len(c[2].split()) for c in cues)
        wpm = (total_words / total_dur) * 60.0 if total_dur > 0 else 0.0
        stats = {
            "first_speech_s": round(first_start, 2),
            "duration_s": round(total_dur, 2),
            "total_words": total_words,
            "estimated_wpm": round(wpm, 1),
        }

        if first_start >= 0.40:
            findings.append({
                "severity": "CRITICAL" if first_start >= 0.80 else "HIGH",
                "rule": "hook-dead-air",
                "timestamp": f"0.00s - {first_start:.2f}s",
                "detail": f"First spoken word starts late at {first_start:.2f}s (target <= 0.30s).",
                "fix": f"Trim the first {max(0.0, first_start - 0.1):.2f}s so the hook hits immediately.",
            })

        for i in range(1, len(cues)):
            gap = cues[i][0] - cues[i - 1][1]
            if gap >= 0.75:
                findings.append({
                    "severity": "HIGH" if gap >= 1.2 else "MEDIUM",
                    "rule": "mid-video-dead-air",
                    "timestamp": f"{cues[i - 1][1]:.2f}s - {cues[i][0]:.2f}s",
                    "detail": f"Speech gap of {gap:.2f}s detected between cues.",
                    "fix": "Tighten jump-cut or insert a visual/SFX pattern interrupt.",
                })

        if wpm < 115:
            findings.append({
                "severity": "MEDIUM",
                "rule": "slow-speaking-pace",
                "timestamp": "0.00s - end",
                "detail": f"Estimated speaking pace is {wpm:.0f} WPM (short-form sweet spot: 140-185 WPM).",
                "fix": "Cut filler words and tighten pauses to raise energy.",
            })
    else:
        if not raw.strip():
            # An empty plain-text script has no hook and no pacing to audit;
            # it must not sail through with a perfect score.
            return {
                "module": "retention-drop-forensics",
                "mode": "script",
                "input": str(script_path),
                "score": 0,
                "max_score": 30,
                "stats": {"total_words": 0, "estimated_duration_s": 0.0},
                "findings": [{
                    "severity": "CRITICAL",
                    "rule": "empty-script",
                    "timestamp": "full script",
                    "detail": "Script file is empty; there is no hook or pacing to audit.",
                    "fix": "Write the script first (110-165 words for a 45-60s short), then re-run.",
                }],
                "ffmpeg_fix": None,
            }
        words = raw.split()
        first_line = next((ln.strip() for ln in raw.splitlines() if ln.strip()), "")
        stats = {"total_words": len(words), "estimated_duration_s": round(len(words) / 2.6, 1)}
        weak_openers = ("halo semuanya", "hai guys", "selamat datang", "di video kali ini", "hey guys", "welcome back")
        if any(first_line.lower().startswith(w) for w in weak_openers):
            findings.append({
                "severity": "CRITICAL",
                "rule": "weak-greeting-hook",
                "timestamp": "0.00s - 2.00s",
                "detail": f"Opening line uses a low-retention greeting: \"{first_line[:60]}\".",
                "fix": "Delete the greeting and open directly with tension, contrast, or the core payoff.",
            })
        if len(words) > 190:
            findings.append({
                "severity": "MEDIUM",
                "rule": "overlong-script",
                "timestamp": "full script",
                "detail": f"Script is {len(words)} words (~{len(words) / 2.6:.0f}s), risking fatigue past 60s.",
                "fix": "Trim redundant setup to stay within 110-165 words (45-60s).",
            })

    score = compute_capped_score(findings, max_score=30)
    return {
        "module": "retention-drop-forensics",
        "mode": "script",
        "input": str(script_path),
        "score": score,
        "max_score": 30,
        "stats": stats,
        "findings": findings,
        "ffmpeg_fix": None,
    }


def audit_video(
    video_path: Path,
    style: str = "documentary",
    target_lufs: float = -14.0,
    target_tp: float = -1.5,
    silence_db: float = -35.0,
    min_silence: float = 0.35,
    max_static_s: float | None = None,
    scene_threshold: float | None = None,
) -> dict:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        return {
            "module": "retention-drop-forensics",
            "mode": "video",
            "input": str(video_path),
            "score": 0,
            "max_score": 30,
            "error": "ffmpeg and ffprobe are required for video retention auditing. Install ffmpeg or pass --script <file.srt>.",
            "findings": [],
        }

    preset = STYLE_PRESETS.get(style, STYLE_PRESETS["documentary"])
    eff_static = max_static_s if max_static_s is not None else preset["max_static_s"]
    eff_scene = scene_threshold if scene_threshold is not None else preset["scene_threshold"]

    probe = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video_path)],
        capture_output=True, text=True,
    )
    try:
        meta = json.loads(probe.stdout or "{}")
    except json.JSONDecodeError:
        meta = {}
    try:
        duration = float(meta.get("format", {}).get("duration", 0.0) or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    if probe.returncode != 0 or duration <= 0:
        return {
            "module": "retention-drop-forensics",
            "mode": "video",
            "input": str(video_path),
            "score": 0,
            "max_score": 30,
            "error": "ffprobe could not read this video (file may be corrupt, truncated, or an unsupported container). Re-export the video and re-run.",
            "findings": [],
        }
    vstream = next((s for s in meta.get("streams", []) if s.get("codec_type") == "video"), {})
    astream = next((s for s in meta.get("streams", []) if s.get("codec_type") == "audio"), None)
    width = int(vstream.get("width", 0) or 0)
    height = int(vstream.get("height", 0) or 0)

    findings = []
    trim_start = 0.0
    lufs_i = None
    true_peak = None
    silences = []
    mid_silences = []

    if astream:
        af = f"silencedetect=noise={silence_db}dB:d={min_silence},ebur128=peak=true"
        proc_a = subprocess.run(
            [ffmpeg, "-i", str(video_path), "-vn", "-af", af, "-f", "null", "-"],
            capture_output=True, text=True,
        )
        if proc_a.returncode != 0:
            # A failed decode must never pass silently as "no loudness data":
            # unmeasured audio is a finding, not a clean bill of health.
            findings.append({
                "severity": "HIGH",
                "rule": "audio-decode-failed",
                "timestamp": "full video",
                "detail": f"FFmpeg failed to decode the audio stream (exit code {proc_a.returncode}); silence and loudness could not be measured.",
                "fix": "Re-export the video with a standard AAC/PCM audio track and re-run the audit.",
            })
        silences = parse_silencedetect_output(proc_a.stderr, duration)
        lufs_i, true_peak = parse_ebur128_output(proc_a.stderr)

        if silences and silences[0][0] <= 0.15 and silences[0][2] >= 0.35:
            dead = silences[0][1]
            trim_start = max(0.0, dead - 0.05)
            findings.append({
                "severity": "CRITICAL",
                "rule": "hook-dead-air",
                "timestamp": f"0.00s - {dead:.2f}s",
                "detail": f"Leading silence of {dead:.2f}s at the hook delays audio engagement.",
                "fix": f"Trim the first {trim_start:.2f}s (`-ss {trim_start:.2f}`).",
            })

        # Mid-video dead air keeps the documented >= 0.65s threshold; the finer
        # 0.35s detection floor exists so the hook check above can resolve the
        # 0.35s-0.64s band it promises.
        mid_silences = [s for s in silences if s[0] > 0.15 and s[1] < max(0.0, duration - 0.3) and s[2] >= MID_SILENCE_MIN_S]
        for st, en, dur in mid_silences[:5]:
            findings.append({
                "severity": "HIGH" if dur >= 1.2 else "MEDIUM",
                "rule": "mid-video-dead-air",
                "timestamp": f"{st:.2f}s - {en:.2f}s",
                "detail": f"Audio silence gap of {dur:.2f}s detected.",
                "fix": "Tighten jump-cut or bridge with subtle SFX/music riser.",
            })

        findings.extend(evaluate_audio_loudness(lufs_i, true_peak, target_lufs=target_lufs, target_tp=target_tp))
    else:
        findings.append({
            "severity": "CRITICAL",
            "rule": "missing-audio-track",
            "timestamp": "full video",
            "detail": "Video has no audio stream.",
            "fix": f"Add voiceover, sound design, or music track normalized to {target_lufs:.1f} LUFS / {target_tp:.1f} dBTP.",
        })

    proc_v = subprocess.run(
        [ffmpeg, "-i", str(video_path), "-an", "-vf", f"select='gt(scene,{eff_scene})',showinfo", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    video_decode_failed = proc_v.returncode != 0
    if video_decode_failed:
        findings.append({
            "severity": "HIGH",
            "rule": "video-decode-failed",
            "timestamp": "full video",
            "detail": f"FFmpeg failed to decode the video stream (exit code {proc_v.returncode}); scene changes could not be measured.",
            "fix": "Re-export the video with a standard H.264/H.265 video track and re-run the audit.",
        })
    # On decode failure, skip the stagnation scan entirely (a single anchor
    # point yields no gaps) instead of inventing one full-length static stretch.
    cuts = parse_scene_cuts_output(proc_v.stderr, duration) if not video_decode_failed else [0.0]
    max_gap = 0.0
    for i in range(1, len(cuts)):
        gap = cuts[i] - cuts[i - 1]
        if gap > max_gap:
            max_gap = gap
        if gap > eff_static:
            findings.append({
                "severity": "HIGH" if gap >= eff_static + 2.5 else "MEDIUM",
                "rule": "visual-stagnation",
                "timestamp": f"{cuts[i - 1]:.2f}s - {cuts[i]:.2f}s",
                "detail": f"No major visual change for {gap:.1f}s (> {eff_static:.1f}s threshold for `{style}` style).",
                "fix": "Add a punch-in zoom, B-roll cutaway, or kinetic text card.",
            })

    trim_flag = f"-ss {trim_start:.2f} " if trim_start > 0 else ""
    out_name = f"{video_path.stem}_polished.mp4"
    if astream:
        ffmpeg_fix = (
            f"ffmpeg -y {trim_flag}-i \"{video_path}\" "
            f"-c:v libx264 -preset medium -crf 18 -pix_fmt yuv420p "
            f"-af \"loudnorm=I={target_lufs:.1f}:TP={target_tp:.1f}:LRA=11\" -c:a aac -b:a 192k -movflags +faststart \"{out_name}\""
        )
    else:
        # No audio stream: a loudnorm/AAC command would fail, so the repair is
        # a video-only re-encode (the missing-audio finding carries the audio fix).
        ffmpeg_fix = (
            f"ffmpeg -y {trim_flag}-i \"{video_path}\" "
            f"-c:v libx264 -preset medium -crf 18 -pix_fmt yuv420p "
            f"-an -movflags +faststart \"{out_name}\""
        )
    ffmpeg_silence_fix = None
    if mid_silences:
        ffmpeg_silence_fix = (
            f"# Optional: strip mid-video audio pauses (re-generate SRT after trimming audio)\n"
            f"ffmpeg -y -i \"{video_path}\" "
            f"-af \"silenceremove=stop_periods=-1:stop_duration={MID_SILENCE_MIN_S}:stop_threshold={silence_db}dB,"
            f"loudnorm=I={target_lufs:.1f}:TP={target_tp:.1f}:LRA=11\" \"{video_path.stem}_tight_audio.wav\""
        )

    score = compute_capped_score(findings, max_score=30)

    return {
        "module": "retention-drop-forensics",
        "mode": "video",
        "style": style,
        "targets": {"lufs": target_lufs, "true_peak_dbtp": target_tp},
        "input": str(video_path),
        "score": score,
        "max_score": 30,
        "stats": {
            "resolution": f"{width}x{height}",
            "duration_s": round(duration, 2),
            "integrated_lufs": lufs_i,
            "true_peak_dbfs": true_peak,
            "silence_gaps_detected": len(silences),
            "longest_static_stretch_s": round(max_gap, 2),
        },
        "findings": findings,
        "ffmpeg_fix": ffmpeg_fix,
        "ffmpeg_silence_fix": ffmpeg_silence_fix,
    }


def main():
    parser = argparse.ArgumentParser(description="Audit Reels/Shorts/TikTok videos or scripts for technical retention risks.")
    parser.add_argument("video", nargs="?", help="Path to video file (.mp4/.mov/.mkv)")
    parser.add_argument("--script", help="Path to .srt, .ass, Whisper .json, or .txt script for pre-render pacing audit")
    parser.add_argument("--style", choices=["talking-head", "documentary", "fast-cut"], default="documentary",
                        help="Pacing style preset for visual stagnation checks (default: documentary)")
    parser.add_argument("--target-lufs", type=float, default=-14.0, help="Target integrated loudness in LUFS (default: -14.0)")
    parser.add_argument("--target-tp", type=float, default=-1.5, help="Target true peak ceiling in dBTP (default: -1.5)")
    parser.add_argument("--max-static", type=float, default=None, help="Override max seconds without visual change")
    parser.add_argument("--scene-threshold", type=float, default=None, help="Override FFmpeg scene change threshold (0.05-0.40)")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    if not args.video and not args.script:
        parser.error("Provide a video path or --script <file.srt/.ass/.json/.txt>.")

    def fail(message: str):
        """Exit with code 2, emitting a JSON error report when --json was requested."""
        if args.json:
            print(json.dumps({
                "module": "retention-drop-forensics",
                "score": 0,
                "max_score": 30,
                "error": message,
                "findings": [],
            }, indent=2))
        else:
            print(f"Error: {message}", file=sys.stderr)
        sys.exit(2)

    if args.video:
        vpath = Path(args.video)
        if not vpath.exists():
            fail(f"File not found: {vpath}")
        report = audit_video(
            vpath,
            style=args.style,
            target_lufs=args.target_lufs,
            target_tp=args.target_tp,
            max_static_s=args.max_static,
            scene_threshold=args.scene_threshold,
        )
    else:
        spath = Path(args.script)
        if not spath.exists():
            fail(f"File not found: {spath}")
        report = audit_script_pacing(spath)

    if args.json:
        print(json.dumps(report, indent=2))
        return

    print(f"# Retention Drop Forensics ({report['mode']}) — Score: {report['score']}/{report['max_score']}")
    if "error" in report:
        print(f"Error: {report['error']}")
        sys.exit(1)
    print(f"Stats: {json.dumps(report.get('stats', {}))}")
    if not report["findings"]:
        print("Strong pacing, clean hook entry, and compliant loudness.")
    else:
        for i, f in enumerate(report["findings"], start=1):
            print(f"\n{i}. [{f['severity']}] `{f['rule']}` @ {f.get('timestamp', 'n/a')}")
            print(f"   - Why: {f['detail']}")
            print(f"   - Fix: {f.get('fix', 'See the detail above.')}")
    if report.get("ffmpeg_fix"):
        print(f"\nRecommended FFmpeg Fix:\n```bash\n{report['ffmpeg_fix']}\n```")
    if report.get("ffmpeg_silence_fix"):
        print(f"\nOptional Mid-Video Silence Tightener:\n```bash\n{report['ffmpeg_silence_fix']}\n```")


if __name__ == "__main__":
    main()
