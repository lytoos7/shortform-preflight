---
name: retention-drop-forensics
description: Audits vertical short-form videos (.mp4/.mov) and scripts for technical retention killers: hook dead air in the first second, mid-video silence gaps, style-aware visual stagnation (talking-head, documentary, fast-cut), and non-compliant audio loudness (-14 LUFS / -1.0 dBTP). Outputs timestamped drop-off risks plus ready-to-run FFmpeg repair and silence-trim commands. Use when optimizing Reels, Shorts, or TikTok watch time and pacing.
---

# Retention Drop Forensics

Diagnose **measurable technical causes of viewer drop-off** tailored to the creator's video style.

## What Kills Retention Technically

1. **Hook Dead Air (`0.00s – 0.40s`):** Leading silence before the first spoken word or sound hit triggers immediate swipe-aways.
2. **Mid-Video Dead Air (`>= 0.65s`):** Uncut breath pauses or awkward silences kill pacing.
3. **Visual Stagnation:** Threshold adapts by style:
   - `talking-head`: lower scene delta (`0.10`), max static `4.5s` (accounts for subtle punch-in zooms and facial motion).
   - `documentary` (default): scene delta `0.15`, max static `3.5s`.
   - `fast-cut`: scene delta `0.20`, max static `2.5s`.
4. **Audio Loudness Drift:** Short-form platforms normalize around **`-14 LUFS`** with **`<= -1.0 dBTP`** true peak.

## Workflow

1. **Run the forensics script:**
   ```bash
   python3 skills/retention-drop-forensics/scripts/audit_retention.py final.mp4 --style documentary
   # Or run pre-render script pacing audit:
   python3 skills/retention-drop-forensics/scripts/audit_retention.py --script captions.srt
   ```
2. **Report findings chronologically** with exact timestamps and severity.
3. **Provide Copy-Paste FFmpeg Repairs:** Include the generated `-14 LUFS` loudness + hook trim command, plus the optional mid-video silence removal filter if mid-video gaps were detected.
