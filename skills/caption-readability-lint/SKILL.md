---
name: caption-readability-lint
description: Lints and auto-fixes short-form subtitle files (.srt, .ass, Whisper JSON) for mobile readability. Detects excessive reading speed (CPS > 18), flash captions (< 0.45s), stale captions (> 4.5s), dense blocks, timestamp overlaps, and orphan words. Auto-fixer uses silent gap-extension to lower CPS and semantic punctuation/conjunction line-wrapping. Use when polishing Reels, Shorts, or TikTok subtitles.
---

# Caption Readability Lint

Make mobile subtitles effortless to scan at arm's length on a 6-inch screen.

## Short-Form Readability Heuristics

- **Reading Speed (CPS):** Target `<= 18` characters/second (`> 22 CPS` is CRITICAL).
- **Duration Window:** Minimum `0.45s` (avoid unreadable flicker), maximum `4.5s` (maintain kinetic rhythm).
- **Chunk Density:** `2–6 words` per screen (`<= 24` chars per line, `<= 2` lines).
- **Clean Typography:** Zero timestamp overlaps, punctuation/conjunction-aware 2-line breaks, and no dangling single orphan words.

> **Script location:** Every command below is relative to this skill's own folder (the directory containing this `SKILL.md`), not to your project folder. Run the commands from that folder, or replace `scripts/...` with the full path to the script inside this skill's folder. On Windows, use `py` instead of `python3`.

## Workflow

1. **Run the linter** on `.srt`, `.ass`, or Whisper `.json`:
   ```bash
   python3 scripts/lint_captions.py captions.srt
   ```
2. **Auto-fix with gap-extension and semantic wrapping:**
   ```bash
   python3 scripts/lint_captions.py captions.srt --fix captions-fixed.srt
   ```
3. **Highlight Punch Words:** Suggest 1–2 emphasis words every 3–5 seconds for color/scale animation.
