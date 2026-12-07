---
name: shortform-safezone-lint
description: Audits 9:16 vertical videos (multi-frame sampling), preview frames, and Remotion/HTML/CSS/Tailwind/SVG templates for UI overlay collisions on Instagram Reels, YouTube Shorts, and TikTok. Supports px, %, rem, em, vh, vw, Tailwind classes, automatic canvas scaling, and annotated PNG overlays. Use when checking vertical video layout, caption placement, or motion graphic safe zones.
---

# Shortform Safe-Zone Lint

Prevent subtitles, titles, lower-thirds, and call-to-action elements from getting hidden behind **Instagram Reels**, **YouTube Shorts**, and **TikTok** UI buttons.

## Universal Safe Box (Normalized Ratios — Reference `1080×1920`)

Reference `references/hud-zones.json` for platform coordinates and verification dates. Normalized safe boundaries scale automatically to any declared template canvas:
- **Left:** `>= 5.6%` (`60px` on `1080px` width)
- **Right:** `<= 81.5%` (right margin `>= 18.5%` / `200px` on `1080px` width)
- **Top:** `>= 14.5%` (`278px` on `1920px` height)
- **Bottom:** `<= 72.0%` (bottom margin `>= 28.0%` / `538px` on `1920px` height)

> **Script location:** Every command below is relative to this skill's own folder (the directory containing this `SKILL.md`), not to your project folder. Run the commands from that folder, or replace `scripts/...` with the full path to the script inside this skill's folder. On Windows, use `py` instead of `python3`.

## Workflow

1. **Run the scanner script** on an image, video, or template code file:
   ```bash
   # Check an image and export annotated red/green overlay
   python3 scripts/check_safezone.py frame.png --overlay overlay.png

   # Check a rendered MP4 video (samples up to 7 timestamps across the timeline)
   python3 scripts/check_safezone.py video.mp4 --samples 7 --sensitivity medium --overlay overlay.png

   # Check Remotion / Tailwind / HTML / CSS / SVG positioning before rendering
   python3 scripts/check_safezone.py src/Video.tsx --canvas 1080x1920 --root-font-size 16
   ```
2. **Understand Visual vs. Code Mode:**
   - **Code mode** performs exact coordinate checks across `px`, `%`, `rem`, `em`, `vh`, `vw`, Tailwind classes, and SVG `<text>`, automatically scaling to any canvas dimensions declared in the file (or passed via `--canvas WxH`).
   - **Image/Video mode** uses a fast local **edge-and-contrast heuristic** (not OCR). Highly textured foreground/background details in danger zones can trigger false positives, while very low-contrast text may pass unnoticed. Use `--sensitivity low` for busy natural footage and inspect the exported `--overlay` PNG.
3. **Provide Exact Fixes:** Always give concrete pixel, `rem`, percentage, or Tailwind deltas scaled to the template's canvas.
