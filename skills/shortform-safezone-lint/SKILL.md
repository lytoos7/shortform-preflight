---
name: shortform-safezone-lint
description: Audits 9:16 vertical videos (multi-frame sampling), frame images, and Remotion/HTML/CSS/Tailwind/SVG templates for UI overlay collisions on Instagram Reels, YouTube Shorts, and TikTok. Uses background-aware contrast detection to reduce false positives and outputs exact pixel/Tailwind adjustments plus an annotated collision overlay PNG. Use when checking vertical video layout, caption placement, or motion graphic safe zones.
---

# Shortform Safe-Zone Lint

Prevent subtitles, titles, lower-thirds, and call-to-action elements from getting hidden behind **Instagram Reels**, **YouTube Shorts**, and **TikTok** UI buttons.

## Universal Safe Box (1080×1920 Canvas)

Reference `references/hud-zones.json` for per-platform coordinates. The strict intersection safe area across all 3 platforms is:
- **Left:** `>= 60px` (`5.6%`)
- **Right:** `<= 880px` (`81.5%`, leaving `>= 200px` margin for the right action rail)
- **Top:** `>= 278px` (`14.5%`, clearing top navigation tabs and camera icons)
- **Bottom:** `<= 1382px` (`72.0%`, leaving `>= 538px` margin for username, caption, and audio ticker)

## Workflow

1. **Run the scanner script** on an image, video, or template code file:
   ```bash
   # Check an image and export annotated red/green overlay
   python3 skills/shortform-safezone-lint/scripts/check_safezone.py frame.png --overlay overlay.png

   # Check a rendered MP4 video (samples up to 7 timestamps across the timeline)
   python3 skills/shortform-safezone-lint/scripts/check_safezone.py video.mp4 --samples 7 --sensitivity medium --overlay overlay.png

   # Check Remotion / Tailwind / HTML / CSS / SVG positioning before rendering
   python3 skills/shortform-safezone-lint/scripts/check_safezone.py src/Video.tsx
   ```
2. **Tune Sensitivity for Busy Footage:** Use `--sensitivity low` on highly textured natural footage (foliage, crowds) to avoid background false positives, or `--sensitivity high` on clean flat motion graphics.
3. **Provide Exact Fixes:** Give concrete pixel, percentage, or Tailwind deltas (e.g., *"Change `bottom-10` / `bottom: 180px` to `bottom-[558px]` or `bottom-[29%]`"*).
4. **Code-mode units & canvas:** `px`, `%`, `rem`, and `em` are understood (rem/em at the standard 16px root). If the template declares its own canvas size (style `width`/`height`, HTML attributes, or an SVG `viewBox`), px values are scaled to the 1080x1920 reference before judging; otherwise 1080x1920 is assumed.

## Detection Limits (read before trusting a verdict)

- Visual mode is a **heuristic proxy**: it measures edge density plus local contrast inside each danger zone. It detects "busy, high-contrast content lives here", not "this is text". Bright patterned clothing, detailed scenery, or effects in a danger zone can be flagged even though nothing readable is covered, and pale low-contrast text can slip through. Treat visual findings as prompts to look, not proof.
- The zone coordinates in `references/hud-zones.json` are approximations of the three apps' player UI (see the file's `metadata.last_verified`). Platform UIs change and differ by device; re-verify before treating any boundary as exact.
