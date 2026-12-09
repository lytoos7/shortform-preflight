#!/usr/bin/env python3
"""
seamless-loop-engineer (v1.3.3): Audits end-to-start visual/audio loop seams via
ffmpeg (RGB24 color + luminance delta, head/tail PCM silence, RMS jump) and checks
scripts/subtitles for narrative loop bridges vs outro cliches.
"""

import argparse
import json
import math
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

OUTRO_CLICHES = [
    r"\bjangan lupa\b",
    r"\blike\s+(dan|and|&)\s+(subscribe|follow|share)\b",
    r"\bfollow\s+(untuk|buat|for)\s+(part|bagian|konten)\b",
    r"\bterima kasih sudah menonton\b",
    r"\bthanks for watching\b",
    r"\bsubscribe\b",
    r"\bsee you in the next\b",
    r"\bsampai jumpa\b",
]

BRIDGE_WORDS = {
    "karena", "sebab", "tapi", "tetapi", "makanya", "itulah", "dan", "jadi",
    "because", "so", "which", "that", "and", "but", "when", "why",
}


def compute_rgb_seam_metrics(rgb_first: bytes, rgb_last: bytes) -> dict:
    """Compute RGB color delta (%) and perceptual luminance delta (%) between two raw RGB24 frames."""
    n_bytes = min(len(rgb_first), len(rgb_last))
    n_pixels = n_bytes // 3
    if n_pixels == 0:
        return {}

    rgb_diff_sum = 0.0
    lum1_sum = 0.0
    lum2_sum = 0.0

    for i in range(0, n_pixels * 3, 3):
        r1, g1, b1 = rgb_first[i], rgb_first[i + 1], rgb_first[i + 2]
        r2, g2, b2 = rgb_last[i], rgb_last[i + 1], rgb_last[i + 2]
        rgb_diff_sum += (abs(r1 - r2) + abs(g1 - g2) + abs(b1 - b2)) / (3.0 * 255.0)
        lum1_sum += (0.299 * r1 + 0.587 * g1 + 0.114 * b1) / 255.0
        lum2_sum += (0.299 * r2 + 0.587 * g2 + 0.114 * b2) / 255.0

    rgb_mae = rgb_diff_sum / n_pixels
    lum_delta = abs(lum1_sum - lum2_sum) / n_pixels
    return {
        "visual_rgb_delta_pct": round(rgb_mae * 100.0, 1),
        "luminance_delta_pct": round(lum_delta * 100.0, 1),
    }


def measure_pcm_edge_silence(
    pcm_bytes: bytes,
    sample_rate: int = 16000,
    from_end: bool = False,
    threshold: float = 0.012,
) -> tuple[float, float]:
    """Return (silence_duration_s, overall_rms) from 16-bit signed mono PCM bytes."""
    n = len(pcm_bytes) // 2
    if n < 160:
        return 0.0, 0.0
    samples = struct.unpack(f"<{n}h", pcm_bytes[:n * 2])
    overall_rms = math.sqrt(sum(s * s for s in samples) / n) / 32768.0

    win = max(1, int(sample_rate * 0.02))
    windows = []
    for start in range(0, n, win):
        chunk = samples[start:start + win]
        if not chunk:
            break
        w_rms = math.sqrt(sum(s * s for s in chunk) / len(chunk)) / 32768.0
        windows.append(w_rms)

    if from_end:
        windows.reverse()

    silent_windows = 0
    for w_rms in windows:
        if w_rms < threshold:
            silent_windows += 1
        else:
            break

    return round(silent_windows * 0.02, 2), round(overall_rms, 4)


def extract_clean_lines(path: Path) -> list[str]:
    raw = path.read_text(encoding="utf-8-sig", errors="ignore")
    suffix = path.suffix.lower()

    if suffix == ".srt":
        # Block-based parsing: caption text is everything after the block's
        # timing line. Taking lines by position (instead of dropping digit-only
        # lines) keeps legitimate numeric caption text such as "2026" intact;
        # the cue index sits before the timing line, so it is excluded.
        lines = []
        for block in re.split(r"\r?\n\s*\r?\n", raw.strip()):
            blines = [ln.strip() for ln in block.splitlines() if ln.strip()]
            t_idx = next((i for i, ln in enumerate(blines) if "-->" in ln), None)
            if t_idx is None:
                continue
            for ln in blines[t_idx + 1:]:
                lines.append(re.sub(r"<[^>]+>", "", ln))
        return lines

    if suffix == ".ass":
        lines = []
        for line in raw.splitlines():
            if line.startswith("Dialogue:"):
                parts = line[len("Dialogue:"):].split(",", 9)
                if len(parts) < 10:
                    continue
                text = re.sub(r"\{[^}]*\}", "", parts[9]).replace("\\N", " ").replace("\\n", " ").strip()
                if text:
                    lines.append(text)
        return lines

    if suffix == ".json":
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return []
        segments = data.get("segments") if isinstance(data, dict) else data
        lines = []
        if isinstance(segments, list):
            for seg in segments:
                if isinstance(seg, dict):
                    text = str(seg.get("text", seg.get("word", ""))).strip()
                    if text:
                        lines.append(text)
        return lines

    return [ln.strip() for ln in raw.splitlines() if ln.strip()]


def audit_script_loop(script_path: Path) -> dict:
    lines = extract_clean_lines(script_path)
    findings = []
    if not lines:
        # An empty script file is a hard failure, scored exactly like the
        # other pillars score empty input: 0 with a CRITICAL finding
        # (empty-captions for timed subtitle formats, empty-script for
        # plain text). build_loop_report applies the 0 score.
        suffix = script_path.suffix.lower()
        rule = "empty-captions" if suffix in (".srt", ".ass", ".json") else "empty-script"
        return {
            "findings": [{
                "severity": "CRITICAL",
                "rule": rule,
                "detail": "Script file is empty; there is no loop bridge to evaluate.",
                "fix": "Write the script first (opening hook plus a closing bridge line), then re-run.",
            }],
            "seam_preview": "",
            "empty": True,
        }
    if len(lines) < 2:
        return {
            "findings": [{
                "severity": "MEDIUM",
                "rule": "short-script",
                "detail": "Script has fewer than 2 lines; cannot evaluate loop bridge.",
                "fix": "Ensure both opening hook and closing bridge line are present.",
            }],
            "seam_preview": "",
        }

    opening = lines[0]
    closing = lines[-1]
    seam_preview = f"... {closing}  -->  {opening} ..."

    for pat in OUTRO_CLICHES:
        if re.search(pat, closing, re.IGNORECASE):
            findings.append({
                "severity": "CRITICAL",
                "rule": "outro-cliche-breaks-loop",
                "detail": f"Closing line contains an outro cliche (`{closing}`), signaling viewers to swipe away.",
                "fix": "Delete the sign-off and end mid-thought so the final words flow directly into the opening hook.",
            })
            break

    closing_clean = closing.strip()
    last_word = re.sub(r"[^a-zA-Z0-9]", "", closing_clean.split()[-1]).lower() if closing_clean.split() else ""
    if closing_clean.endswith((".", "!", "?")) and last_word not in BRIDGE_WORDS:
        findings.append({
            "severity": "MEDIUM",
            "rule": "hard-stop-ending",
            "detail": f"Closing sentence ends on a hard stop (`{closing_clean[-30:]}`), making the loop transition obvious.",
            "fix": f"Rewrite the last clause to end with a connector (e.g., '...and that is exactly why') that leads grammatically into \"{opening}\".",
        })

    return {"findings": findings, "seam_preview": seam_preview}


def audit_video_seam(video_path: Path) -> dict:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        return {
            "error": "ffmpeg and ffprobe are required for video seam inspection.",
            "findings": [],
            "metrics": {},
            "ffmpeg_fix": None,
        }

    probe = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video_path)],
        capture_output=True, text=True,
    )
    try:
        meta = json.loads(probe.stdout or "{}")
    except json.JSONDecodeError:
        meta = {}
    try:
        duration = float((meta.get("format") or {}).get("duration"))
    except (TypeError, ValueError):
        # ffprobe reports "N/A" for some .webm/.mkv or damaged containers.
        duration = 0.0
    if probe.returncode != 0 or duration <= 0:
        return {
            "error": "ffprobe could not determine the video duration (file may be corrupt, truncated, or an unsupported container).",
            "findings": [],
            "metrics": {},
            "ffmpeg_fix": None,
        }
    has_audio = any(s.get("codec_type") == "audio" for s in meta.get("streams") or [])
    findings = []
    metrics: dict = {"duration_s": round(duration, 2)}

    p_first = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(video_path), "-frames:v", "1", "-vf", "scale=64:64,format=rgb24", "-f", "rawvideo", "pipe:1"],
        capture_output=True,
    )
    p_last = subprocess.run(
        [ffmpeg, "-v", "error", "-sseof", "-0.12", "-i", str(video_path), "-frames:v", "1", "-vf", "scale=64:64,format=rgb24", "-f", "rawvideo", "pipe:1"],
        capture_output=True,
    )

    if len(p_first.stdout) == 12288 and len(p_last.stdout) == 12288:
        v_metrics = compute_rgb_seam_metrics(p_first.stdout, p_last.stdout)
        metrics.update(v_metrics)
        rgb_pct = v_metrics["visual_rgb_delta_pct"]
        lum_pct = v_metrics["luminance_delta_pct"]

        if rgb_pct > 32.0:
            findings.append({
                "severity": "HIGH",
                "rule": "hard-visual-loop-jump",
                "detail": f"End-to-start RGB color jump is {rgb_pct:.1f}% (luminance delta {lum_pct:.1f}%).",
                "fix": "Match opening and closing color palette/framing or add a 0.15s whip/dissolve transition across the seam.",
            })
        elif rgb_pct > 18.0:
            findings.append({
                "severity": "MEDIUM",
                "rule": "moderate-visual-loop-jump",
                "detail": f"End-to-start RGB visual difference is {rgb_pct:.1f}% (luminance delta {lum_pct:.1f}%).",
                "fix": "Add a subtle 0.10s cross-dissolve or matching background plate for an invisible loop.",
            })
    else:
        # FFmpeg ran but could not decode the seam frames: report an error
        # instead of silently scoring an unmeasured seam as perfect.
        return {
            "error": "FFmpeg could not decode the first/last frames of this video (file may be corrupt or use an unsupported codec).",
            "findings": [],
            "metrics": metrics,
            "ffmpeg_fix": None,
        }

    trim_start = 0.0
    trim_end = duration

    if not has_audio:
        # No audio stream: skip the head/tail PCM extraction entirely —
        # FFmpeg would only produce empty output that is discarded anyway.
        findings.append({
            "severity": "MEDIUM",
            "rule": "no-audio-track",
            "detail": "Video has no audio stream, so head/tail silence and click checks at the loop seam could not be measured.",
            "fix": "Add an audio track (music/voiceover) that runs continuously across the loop point, then re-run.",
        })
    else:
        p_head = subprocess.run(
            [ffmpeg, "-v", "error", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", "-t", "1.0", "-f", "s16le", "pipe:1"],
            capture_output=True,
        )
        p_tail = subprocess.run(
            [ffmpeg, "-v", "error", "-sseof", "-1.0", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", "-t", "1.0", "-f", "s16le", "pipe:1"],
            capture_output=True,
        )

        head_sil, rms_start = measure_pcm_edge_silence(p_head.stdout, from_end=False)
        tail_sil, rms_end = measure_pcm_edge_silence(p_tail.stdout, from_end=True)

        if p_head.returncode != 0 or p_tail.returncode != 0 or len(p_head.stdout) < 320 or len(p_tail.stdout) < 320:
            # A non-zero FFmpeg exit code means the decode failed even when some
            # PCM bytes were produced before the failure; the byte-count check
            # alone would miss that, so the returncode is authoritative.
            findings.append({
                "severity": "HIGH",
                "rule": "audio-decode-failed",
                "detail": (
                    "FFmpeg could not decode audio at the loop seam even though the video has an audio stream "
                    f"(head exit code {p_head.returncode}, tail exit code {p_tail.returncode}); the audio seam was not measured."
                ),
                "fix": "Re-encode the audio track (e.g., AAC 192k) and re-run the audit.",
            })
        else:
            metrics["head_silence_s"] = head_sil
            metrics["tail_silence_s"] = tail_sil
            metrics["audio_start_rms"] = rms_start
            metrics["audio_end_rms"] = rms_end

            total_seam_gap = round(head_sil + tail_sil, 2)
            if total_seam_gap > 0.14:
                trim_start = max(0.0, head_sil - 0.02)
                trim_end = max(trim_start + 0.5, duration - max(0.0, tail_sil - 0.02))
                findings.append({
                    "severity": "HIGH" if total_seam_gap >= 0.35 else "MEDIUM",
                    "rule": "dead-gap-at-loop-seam",
                    "detail": f"Combined silence across loop seam is {total_seam_gap:.2f}s (tail {tail_sil:.2f}s + head {head_sil:.2f}s).",
                    "fix": f"Trim head to {trim_start:.2f}s and end at {trim_end:.2f}s so audio flows continuously across the loop.",
                })
            elif abs(rms_start - rms_end) > 0.12:
                findings.append({
                    "severity": "MEDIUM",
                    "rule": "audio-seam-pop-risk",
                    "detail": f"Abrupt audio level jump at loop boundary (end RMS {rms_end:.3f} vs start RMS {rms_start:.3f}).",
                    "fix": "Apply a 30ms fade-in/out or short `acrossfade` at the loop seam.",
                })

    new_dur = max(0.5, trim_end - trim_start)
    fade_out_st = max(0.0, new_dur - 0.04)
    out_name = f"{video_path.stem}_loopready.mp4"
    trim_args = f"-ss {trim_start:.2f} -to {trim_end:.2f} " if (trim_start > 0 or trim_end < duration - 0.05) else ""
    if has_audio:
        ffmpeg_fix = (
            f"ffmpeg -y {trim_args}-i \"{video_path}\" "
            f"-c:v libx264 -crf 18 -pix_fmt yuv420p "
            f"-af \"afade=t=in:st=0:d=0.03,afade=t=out:st={fade_out_st:.2f}:d=0.04\" "
            f"-c:a aac -b:a 192k -movflags +faststart \"{out_name}\""
        )
    else:
        # No audio stream: audio fade/AAC flags would fail, so emit a video-only trim.
        ffmpeg_fix = (
            f"ffmpeg -y {trim_args}-i \"{video_path}\" "
            f"-c:v libx264 -crf 18 -pix_fmt yuv420p "
            f"-an -movflags +faststart \"{out_name}\""
        )

    return {"findings": findings, "metrics": metrics, "ffmpeg_fix": ffmpeg_fix}


def build_loop_report(video_path: Path | None = None, script_path: Path | None = None) -> dict:
    findings = []
    metrics = {}
    seam_preview = None
    ffmpeg_fix = None
    video_error = None

    if video_path is not None:
        vres = audit_video_seam(video_path)
        video_error = vres.get("error")
        findings.extend(vres.get("findings", []))
        metrics.update(vres.get("metrics", {}))
        ffmpeg_fix = vres.get("ffmpeg_fix")

    script_empty = False
    if script_path is not None:
        sres = audit_script_loop(script_path)
        findings.extend(sres.get("findings", []))
        seam_preview = sres.get("seam_preview")
        script_empty = bool(sres.get("empty"))

    # If ONLY video was requested and video inspection failed (e.g., FFmpeg missing),
    # emit "error" so the orchestrator cleanly skips this pillar instead of scoring 0/20.
    if video_error and script_path is None:
        return {
            "module": "seamless-loop-engineer",
            "score": 0,
            "max_score": 20,
            "error": video_error,
            "metrics": metrics,
            "seam_preview": None,
            "findings": [],
            "ffmpeg_fix": None,
        }

    penalties = {"CRITICAL": 9, "HIGH": 6, "MEDIUM": 3}
    score = max(0, 20 - sum(penalties.get(f["severity"], 3) for f in findings))
    if script_empty and video_path is None:
        # Standalone script audit of an empty file scores 0, consistent
        # with caption-readability-lint and retention-drop-forensics.
        score = 0

    report = {
        "module": "seamless-loop-engineer",
        "score": score,
        "max_score": 20,
        "metrics": metrics,
        "seam_preview": seam_preview,
        "findings": findings,
        "ffmpeg_fix": ffmpeg_fix,
    }
    if video_error:
        report["warning"] = f"Video seam skipped ({video_error}); scored using script bridge check only."
    return report


def main():
    parser = argparse.ArgumentParser(description="Audit short-form loop transitions (video seam and/or script bridge).")
    parser.add_argument("--video", help="Path to video file (.mp4/.mov)")
    parser.add_argument("--script", help="Path to .srt, .ass, Whisper .json, or .txt script")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    if not args.video and not args.script:
        parser.error("Provide --video and/or --script.")

    vp = Path(args.video) if args.video else None
    sp = Path(args.script) if args.script else None

    def fail(message: str):
        """Exit with code 2, emitting a JSON error report when --json was requested."""
        if args.json:
            print(json.dumps({
                "module": "seamless-loop-engineer",
                "score": 0,
                "max_score": 20,
                "error": message,
                "findings": [],
            }, indent=2))
        else:
            print(f"Error: {message}", file=sys.stderr)
        sys.exit(2)

    if vp and not vp.exists():
        fail(f"File not found: {vp}")
    if sp and not sp.exists():
        fail(f"File not found: {sp}")

    report = build_loop_report(video_path=vp, script_path=sp)

    if args.json:
        print(json.dumps(report, indent=2))
        return

    print(f"# Seamless Loop Engineer — Score: {report['score']}/{report['max_score']}")
    if "error" in report:
        print(f"Error: {report['error']}")
        sys.exit(1)
    if "warning" in report:
        print(f"Note: {report['warning']}")
    if report.get("seam_preview"):
        print(f"Narrative Seam: {report['seam_preview']}")
    if report.get("metrics"):
        print(f"Video Metrics: {json.dumps(report['metrics'])}")
    if not report["findings"]:
        print("Loop transition looks clean and continuous.")
    else:
        for i, f in enumerate(report["findings"], start=1):
            print(f"\n{i}. [{f['severity']}] `{f['rule']}`")
            print(f"   - Why: {f['detail']}")
            print(f"   - Fix: {f['fix']}")
    if report.get("ffmpeg_fix"):
        print(f"\nRecommended FFmpeg Loop Trim & Micro-Fade:\n```bash\n{report['ffmpeg_fix']}\n```")


if __name__ == "__main__":
    main()
