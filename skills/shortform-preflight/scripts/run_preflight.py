#!/usr/bin/env python3
"""
shortform-preflight (v1.3.3): Unified 4-pillar pre-upload auditor (strictly 0-100)
combining safe-zone, retention/audio, caption readability, and loop smoothness.
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

# Windows consoles default to legacy codepages (e.g. cp1252) that cannot encode
# the scorecard's emoji/accent characters; force UTF-8 with replacement so the
# report never crashes with UnicodeEncodeError.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

SKILLS_ROOT = Path(__file__).resolve().parent.parent.parent
SAFEZONE_SCRIPT = SKILLS_ROOT / "shortform-safezone-lint" / "scripts" / "check_safezone.py"
RETENTION_SCRIPT = SKILLS_ROOT / "retention-drop-forensics" / "scripts" / "audit_retention.py"
CAPTION_SCRIPT = SKILLS_ROOT / "caption-readability-lint" / "scripts" / "lint_captions.py"
LOOP_SCRIPT = SKILLS_ROOT / "seamless-loop-engineer" / "scripts" / "check_loop.py"


def run_doctor() -> dict:
    try:
        import PIL
        pil_ver = PIL.__version__
    except ImportError:
        pil_ver = None

    sibling_scripts = {
        "shortform-safezone-lint": SAFEZONE_SCRIPT,
        "retention-drop-forensics": RETENTION_SCRIPT,
        "caption-readability-lint": CAPTION_SCRIPT,
        "seamless-loop-engineer": LOOP_SCRIPT,
    }
    script_status = {
        name: (str(path) if path.is_file() else "missing (copy all 5 skill folders together)")
        for name, path in sibling_scripts.items()
    }
    all_scripts_present = all(path.is_file() for path in sibling_scripts.values())

    return {
        "python": sys.version.split()[0],
        "pillow": pil_ver or "missing (optional: `pip install Pillow` for image/overlay analysis)",
        "ffmpeg": shutil.which("ffmpeg") or "missing (optional: required for .mp4/.mov auditing)",
        "ffprobe": shutil.which("ffprobe") or "missing (optional: required for .mp4/.mov auditing)",
        "sibling_scripts": script_status,
        "ready_for_captions_and_code": bool(CAPTION_SCRIPT.is_file() and SAFEZONE_SCRIPT.is_file()),
        "ready_for_images": pil_ver is not None,
        "ready_for_videos": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
        "ready_for_full_audit": bool(all_scripts_present and pil_ver is not None
                                     and shutil.which("ffmpeg") and shutil.which("ffprobe")),
    }


def run_json_script(cmd: list[str]) -> dict:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    stdout = proc.stdout.strip()
    if stdout:
        try:
            return json.loads(stdout)
        except json.JSONDecodeError:
            pass
    return {
        "score": 0,
        "max_score": 0,
        "error": proc.stderr.strip() or f"Command failed with exit code {proc.returncode}",
        "findings": [],
    }


def merge_safezone_reports(visual_res: dict, code_res: dict) -> dict:
    """Blend visual and code safe-zone audits into a single 25-pt pillar."""
    if "error" in visual_res:
        merged = dict(code_res)
        merged["warning"] = (
            f"Visual safe-zone audit was skipped ({visual_res['error']}); "
            "the Safe-Zone score reflects code analysis only."
        )
        return merged
    if "error" in code_res:
        merged = dict(visual_res)
        merged["warning"] = (
            f"Code safe-zone audit was skipped ({code_res['error']}); "
            "the Safe-Zone score reflects visual analysis only."
        )
        return merged

    blended_score = int(round((visual_res.get("score", 0) + code_res.get("score", 0)) / 2.0))
    combined_findings = []
    for f in visual_res.get("findings", []):
        nf = dict(f)
        nf["source"] = visual_res.get("mode", "visual")
        combined_findings.append(nf)
    for f in code_res.get("findings", []):
        nf = dict(f)
        nf["source"] = "code"
        combined_findings.append(nf)

    return {
        "module": "shortform-safezone-lint",
        "mode": f"{visual_res.get('mode', 'visual')}+code",
        "score": blended_score,
        "max_score": 25,
        "visual_score": visual_res.get("score", 0),
        "code_score": code_res.get("score", 0),
        "overlay_saved": visual_res.get("overlay_saved"),
        "findings": combined_findings,
    }


def main():
    parser = argparse.ArgumentParser(description="Run full 4-pillar Shortform Preflight audit (0-100 score).")
    parser.add_argument("--doctor", action="store_true", help="Check local dependencies (Python, Pillow, ffmpeg, ffprobe)")
    parser.add_argument("--video", help="Path to 9:16 video (.mp4/.mov)")
    parser.add_argument("--image", help="Path to 9:16 preview frame (.png/.jpg)")
    parser.add_argument("--code", help="Path to Remotion/Tailwind/HTML/CSS/SVG template file")
    parser.add_argument("--captions", help="Path to .srt, .ass, or Whisper .json subtitle file")
    parser.add_argument("--script", help="Path to .srt, .ass, Whisper .json, or .txt script (defaults to --captions if omitted)")
    parser.add_argument("--style", choices=["talking-head", "documentary", "fast-cut"], default="documentary",
                        help="Video pacing style preset (default: documentary)")
    parser.add_argument("--target-lufs", type=float, default=-14.0, help="Target integrated loudness in LUFS (default: -14.0)")
    parser.add_argument("--target-tp", type=float, default=-1.5, help="Target true peak ceiling in dBTP (default: -1.5)")
    parser.add_argument("--sensitivity", choices=["low", "medium", "high"], default="medium",
                        help="Safe-zone visual edge-contrast sensitivity (default: medium)")
    parser.add_argument("--canvas", help="Override code-mode canvas size (e.g. 1080x1920 or 540x960)")
    parser.add_argument("--root-font-size", type=float, default=16.0, help="Root font size in px for rem/em CSS units (default: 16)")
    parser.add_argument("--overlay", help="Output path for annotated visual safe-zone overlay PNG")
    parser.add_argument("--fix-captions", help="Output path for auto-fixed .srt file")
    parser.add_argument("--fail-under", type=int, default=0, help="Exit with code 1 if normalized 0-100 score is below threshold")
    parser.add_argument("--json", action="store_true", help="Output unified JSON report")
    args = parser.parse_args()

    if args.doctor:
        info = run_doctor()
        if args.json:
            print(json.dumps(info, indent=2))
        else:
            print("# Shortform Preflight Doctor")
            for k, v in info.items():
                print(f"- **{k}**: {v}")
        return

    if not any([args.video, args.image, args.code, args.captions, args.script]):
        parser.error("Provide at least one artifact: --video, --image, --code, --captions, or --script (or run --doctor).")

    py = sys.executable
    pillars = []

    def build_code_cmd() -> list[str]:
        cmd = [py, str(SAFEZONE_SCRIPT), args.code, "--root-font-size", str(args.root_font_size), "--json"]
        if args.canvas:
            cmd.extend(["--canvas", args.canvas])
        return cmd

    # 1. Safe-Zone Pillar (strictly 25 pts max)
    visual_target = args.video or args.image
    if visual_target and args.code:
        v_cmd = [py, str(SAFEZONE_SCRIPT), visual_target, "--sensitivity", args.sensitivity, "--json"]
        if args.overlay:
            v_cmd.extend(["--overlay", args.overlay])
        v_res = run_json_script(v_cmd)
        c_res = run_json_script(build_code_cmd())
        pillars.append(("Safe-Zone Integrity", merge_safezone_reports(v_res, c_res)))
    elif visual_target:
        v_cmd = [py, str(SAFEZONE_SCRIPT), visual_target, "--sensitivity", args.sensitivity, "--json"]
        if args.overlay:
            v_cmd.extend(["--overlay", args.overlay])
        pillars.append(("Safe-Zone Integrity", run_json_script(v_cmd)))
    elif args.code:
        pillars.append(("Safe-Zone Integrity", run_json_script(build_code_cmd())))

    # 2. Retention & Audio Pillar (30 pts)
    script_source = args.script or args.captions
    if args.video:
        res = run_json_script([
            py, str(RETENTION_SCRIPT), args.video,
            "--style", args.style,
            "--target-lufs", str(args.target_lufs),
            "--target-tp", str(args.target_tp),
            "--json",
        ])
        pillars.append(("Retention & Audio Health", res))
    elif script_source:
        res = run_json_script([py, str(RETENTION_SCRIPT), "--script", script_source, "--json"])
        pillars.append(("Retention & Pacing (Pre-Render)", res))

    # 3. Caption Readability Pillar (25 pts)
    if args.captions:
        cmd = [py, str(CAPTION_SCRIPT), args.captions, "--json"]
        if args.fix_captions:
            cmd.extend(["--fix", args.fix_captions])
        res = run_json_script(cmd)
        pillars.append(("Caption Readability", res))

    # 4. Seamless Loop Pillar (20 pts)
    if args.video or script_source:
        cmd = [py, str(LOOP_SCRIPT), "--json"]
        if args.video:
            cmd.extend(["--video", args.video])
        if script_source:
            cmd.extend(["--script", script_source])
        res = run_json_script(cmd)
        pillars.append(("Loop Smoothness", res))

    active_pillars = [(n, d) for n, d in pillars if "error" not in d]
    earned = sum(d.get("score", 0) for _, d in active_pillars)
    possible = sum(d.get("max_score", 0) for _, d in active_pillars)
    normalized_score = round((earned / possible) * 100) if possible > 0 else 0

    all_findings = []
    for name, data in active_pillars:
        for f in data.get("findings", []):
            item = dict(f)
            item["pillar"] = name
            all_findings.append(item)

    sev_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2}
    all_findings.sort(key=lambda x: sev_rank.get(x.get("severity", "MEDIUM"), 9))

    critical_count = sum(1 for f in all_findings if f.get("severity") == "CRITICAL")
    if possible == 0:
        verdict = "INCOMPLETE — NO AUDITED PILLARS"
    elif critical_count > 0 or normalized_score < 60:
        verdict = "BLOCKED — CRITICAL ISSUES"
    elif normalized_score < 85:
        verdict = "FIX WARNINGS FIRST"
    else:
        verdict = "READY TO PUBLISH"

    summary = {
        "version": "1.3.3",
        "overall_score": normalized_score,
        "raw_points": f"{earned}/{possible}",
        "verdict": verdict,
        "critical_issues": critical_count,
        "total_issues": len(all_findings),
        "pillars": [{"name": name, **data} for name, data in pillars],
        "top_findings": all_findings,
    }

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(f"# 🚀 Shortform Preflight Scorecard: {normalized_score}/100")
        print(f"**Verdict:** {verdict} ({earned}/{possible} raw pts | {critical_count} CRITICAL, {len(all_findings)} total issues)\n")
        print("| Pillar | Score | Status | Issues |")
        print("|---|---:|---|---:|")
        for name, data in pillars:
            if "error" in data:
                print(f"| {name} | N/A | Skipped ({data['error'][:50]}) | 0 |")
            else:
                sc = f"{data.get('score', 0)}/{data.get('max_score', 0)}"
                fc = len(data.get("findings", []))
                st = "PASS" if fc == 0 else ("FAIL" if any(f.get("severity") == "CRITICAL" for f in data.get("findings", [])) else "WARN")
                print(f"| {name} | {sc} | {st} | {fc} |")
        for name, data in pillars:
            if data.get("warning"):
                print(f"\n> **Note ({name}):** {data['warning']}")

        if all_findings:
            print("\n## Priority Findings")
            for idx, f in enumerate(all_findings[:12], start=1):
                detail = f.get("detail", "")
                fix = f.get("fix", "")
                rule = f.get("rule", f.get("zone", "issue"))
                print(f"{idx}. **[{f.get('severity', 'INFO')}]** `{f['pillar']}` — `{rule}`")
                print(f"   - {detail}")
                if fix:
                    print(f"   - **Fix:** {fix}")

        ffmpeg_cmds = []
        for _, d in active_pillars:
            if d.get("ffmpeg_fix"):
                ffmpeg_cmds.append(d["ffmpeg_fix"])
            if d.get("ffmpeg_silence_fix"):
                ffmpeg_cmds.append(d["ffmpeg_silence_fix"])
        if ffmpeg_cmds:
            print("\n## Copy-Paste FFmpeg Repairs")
            for cmd in ffmpeg_cmds:
                print(f"```bash\n{cmd}\n```")

    if args.fail_under > 0 and (possible == 0 or normalized_score < args.fail_under):
        sys.exit(1)


if __name__ == "__main__":
    main()
