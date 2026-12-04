---
name: shortform-preflight
description: Runs a full 4-pillar pre-upload quality audit (0-100 score) for 9:16 vertical short-form videos (Instagram Reels, YouTube Shorts, TikTok). Combines UI safe-zone collision checks, retention/dead-air/loudness forensics, caption readability linting, and seamless loop verification. Use before publishing Reels, Shorts, or TikToks, or when auditing rendered MP4 files, thumbnails/frames, SRT/ASS/Whisper captions, or Remotion/Tailwind/HTML video templates.
---

# Shortform Preflight (All-in-One 9:16 QA Suite)

Act as a deterministic **pre-upload QA engineer** for vertical 9:16 videos (Instagram Reels, YouTube Shorts, and TikTok). Combine objective measurements from the bundled Python/FFmpeg scripts with concrete, immediately actionable fixes.

## Workflow

1. **Check environment & artifacts** (optional quick check: `python3 skills/shortform-preflight/scripts/run_preflight.py --doctor`):
   - Video file (`.mp4`, `.mov`, `.mkv`, `.webm`)
   - Frame / preview image (`.png`, `.jpg`, `.webp`)
   - Subtitle / transcript file (`.srt`, `.ass`, Whisper `.json`)
   - Video template code (`.tsx`, `.jsx`, `.html`, `.css`, `.svg` — including Tailwind classes & `%` units)
   - Script text (`.txt`, `.md`)

2. **Run the unified orchestrator script** (when shell access is available):
   ```bash
   python3 skills/shortform-preflight/scripts/run_preflight.py \
     --video path/to/final.mp4 \
     --captions path/to/captions.srt \
     --code path/to/template.tsx \
     --style documentary \
     --overlay safezone_overlay.png
   ```
   Pass only the flags for artifacts that exist. Add `--json` for structured output or `--fix-captions cleaned.srt` to auto-repair subtitles.

3. **Review the 4-Pillar Scorecard (strictly 100 points total, auto-normalized if partial inputs):**
   - **Safe-Zone Integrity (25 pts):** HUD collision checks across Reels, Shorts, and TikTok (`shortform-safezone-lint`). If both visual and template code are provided, they are blended into a single 25-point pillar so weights stay balanced.
   - **Retention & Audio Health (30 pts):** Hook dead-air (`0–1s`), mid-video silences, style-aware visual stagnation (`talking-head`, `documentary`, `fast-cut`), and `-14 LUFS` loudness compliance (`retention-drop-forensics`).
   - **Caption Readability (25 pts):** CPS, flash captions, word count per screen, overlaps, and orphan words, with gap-extension auto-repair (`caption-readability-lint`).
   - **Loop Smoothness (20 pts):** RGB color + luminance seam check, trailing/leading silence detection, audio click prevention, and narrative bridge audit (`seamless-loop-engineer`).

4. **Deliver the Preflight Report:**
   - Lead with the **Overall Preflight Score (0–100)** and **Publish Verdict** (`READY TO PUBLISH`, `FIX WARNINGS FIRST`, or `BLOCKED — CRITICAL ISSUES`).
   - Show the **4-Pillar Table** with scores and top issue per pillar.
   - List confirmed **CRITICAL** and **HIGH** issues with exact timestamps, pixel offsets, or line numbers.
   - End with a **Copy-Paste Fix Pack** (FFmpeg repair commands, `--fix-captions` output, or CSS/Tailwind adjustments).
