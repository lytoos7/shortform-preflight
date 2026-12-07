---
name: shortform-preflight
description: Runs a deterministic 4-pillar technical pre-upload QA audit (0-100 score) for 9:16 vertical short-form videos (Instagram Reels, YouTube Shorts, TikTok). Combines UI safe-zone checks, dead-air/pacing/loudness forensics, caption readability linting, and seamless loop verification. Use before publishing Reels, Shorts, or TikToks, or when auditing rendered MP4 files, preview frames, SRT/ASS/Whisper captions, or Remotion/Tailwind/HTML video templates.
---

# Shortform Preflight (All-in-One 9:16 Technical QA Suite)

Act as a deterministic **pre-upload technical QA engineer** for vertical 9:16 videos (Instagram Reels, YouTube Shorts, and TikTok). Combine objective measurements from the bundled Python/FFmpeg scripts with concrete, immediately actionable fixes.

> **Script location:** Every command below is relative to this skill's own folder (the directory containing this `SKILL.md`), not to your project folder. Run the commands from that folder, or replace `scripts/...` with the full path to the script inside this skill's folder. On Windows, use `py` instead of `python3`.

## Workflow

1. **Check environment & available artifacts** (run `--doctor` if unsure what tools are installed):
   ```bash
   python3 scripts/run_preflight.py --doctor
   ```
   Collect any provided artifacts:
   - Video file (`.mp4`, `.mov`, `.mkv`, `.webm`)
   - Frame / preview image (`.png`, `.jpg`, `.webp`)
   - Subtitle / transcript file (`.srt`, `.ass`, Whisper `.json`)
   - Video template code (`.tsx`, `.jsx`, `.html`, `.css`, `.svg` — supports `px`, `%`, `rem`, `em`, `vh`, `vw`, Tailwind classes, and SVG coordinates)
   - Script text (`.txt`, `.md`)

2. **Run the unified orchestrator script** (when shell access is available):
   ```bash
   python3 scripts/run_preflight.py \
     --video path/to/final.mp4 \
     --captions path/to/captions.srt \
     --code path/to/template.tsx \
     --style documentary \
     --target-lufs -14.0 \
     --target-tp -1.5 \
     --overlay safezone_overlay.png
   ```
   Pass only the flags for artifacts that exist. Add `--json` for structured data or `--fix-captions cleaned.srt` to auto-repair subtitles.

3. **Review the 4-Pillar Scorecard (strictly 100 points total; auto-normalized when partial inputs or skipped pillars apply):**
   - **Safe-Zone Integrity (25 pts):** HUD collision checks across Reels, Shorts, and TikTok (`shortform-safezone-lint`). Visual and code audits blend into one 25-point pillar.
   - **Retention & Audio Health (30 pts):** Hook dead-air (`0–1s`), mid-video silences, style-aware visual stagnation (`talking-head`, `documentary`, `fast-cut`), and loudness/true-peak compliance (`retention-drop-forensics`).
   - **Caption Readability (25 pts):** CPS, flash captions, word count per screen, overlaps, and orphan words, with gap-extension auto-repair (`caption-readability-lint`).
   - **Loop Smoothness (20 pts):** RGB color + luminance seam check, head/tail silence measurement, audio click prevention, and narrative bridge check (`seamless-loop-engineer`).

4. **Deliver the Preflight Report:**
   - Lead with the **Overall Preflight Score (0–100)** and **Publish Verdict** (`READY TO PUBLISH`, `FIX WARNINGS FIRST`, or `BLOCKED — CRITICAL ISSUES`).
   - Present the **4-Pillar Table** (marking any missing-tool pillar cleanly as `Skipped`, never `0`).
   - List confirmed **CRITICAL** and **HIGH** issues with exact timestamps, pixel/unit fixes, or line numbers.
   - Note heuristic caveats honestly when visual edge-density flags busy background footage.
   - End with a **Copy-Paste Fix Pack** (FFmpeg repair commands, `--fix-captions` output, or CSS/Tailwind adjustments).
