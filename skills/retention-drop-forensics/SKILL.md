---
name: retention-drop-forensics
description: "Audits vertical short-form videos (.mp4/.mov) and scripts for technical retention risks: hook dead air in the first second, mid-video silence gaps, style-aware visual stagnation (talking-head, documentary, fast-cut), and audio loudness/true-peak drift (configurable --target-lufs and --target-tp, defaulting to -14.0 LUFS / -1.5 dBTP). Outputs timestamped findings plus ready-to-run FFmpeg repair commands. Use when auditing Reels, Shorts, or TikTok pacing and audio mastering."
---

# Retention Drop Forensics

Diagnose **measurable technical pacing and audio defects** using FFmpeg/FFprobe signals and configurable production targets.

## Technical Checks

1. **Hook Dead Air (`0.00s – 0.40s`):** Leading silence before the first spoken word or sound hit delays hook engagement.
2. **Mid-Video Dead Air (`>= 0.65s`):** Uncut breath pauses or silent gaps break pacing momentum.
3. **Visual Stagnation (Style-Aware):**
   - `talking-head`: scene delta `0.10`, max static `4.5s`
   - `documentary` (default): scene delta `0.15`, max static `3.5s`
   - `fast-cut`: scene delta `0.20`, max static `2.5s`
4. **Audio Loudness & True Peak:** Defaults to **`-14.0 LUFS`** integrated loudness and **`-1.5 dBTP`** true peak ceiling (leaving headroom for aggressive AAC transcoding on Reels/Shorts/TikTok). Override anytime via `--target-lufs` and `--target-tp` (e.g., `--target-tp -1.0`).

> **Script location:** Every command below is relative to this skill's own folder (the directory containing this `SKILL.md`), not to your project folder. Run the commands from that folder, or replace `scripts/...` with the full path to the script inside this skill's folder. On Windows, use `py` instead of `python3`.

## Workflow

1. **Run the forensics script:**
   ```bash
   python3 scripts/audit_retention.py final.mp4 --style documentary --target-lufs -14.0 --target-tp -1.5
   # Or run pre-render script pacing audit:
   python3 scripts/audit_retention.py --script captions.srt
   ```
2. **Report findings chronologically** with exact timestamps and severity.
3. **Provide Copy-Paste FFmpeg Repairs:** Include the generated `loudnorm` + hook trim command, plus the optional mid-video silence tightener when mid-video gaps are detected.
