---
name: seamless-loop-engineer
description: Audits and engineers infinite loop transitions for Instagram Reels, YouTube Shorts, and TikTok. Measures RGB color delta and luminance jump between end and start frames, detects trailing/leading audio silence gaps and pop risks, checks scripts for loop-breaking outro cliches, and outputs FFmpeg trim + acrossfade commands. Use when crafting looping short-form videos.
---

# Seamless Loop Engineer

Engineer invisible end-to-start loops that push average view duration past 100% without jarring color snaps, dead gaps, or audio clicks.

## Loop Failure Modes

1. **RGB Color & Luminance Snap Jump:** Large color or brightness jump between final frame and frame 0 (even when grayscale luminance looks similar, e.g., red-to-blue cuts).
2. **Leading/Trailing Silence Gap:** Silence `> 0.10s` at the tail or head exposes the loop seam.
3. **Audio Click / Pop:** Abrupt non-zero RMS difference at the loop boundary.
4. **Outro Cliches:** Sign-offs like *"jangan lupa follow"*, *"subscribe"*, or *"thanks for watching"* cue the viewer to swipe away.

## Workflow

1. **Run the loop auditor** on a video and/or script/SRT:
   ```bash
   python3 skills/seamless-loop-engineer/scripts/check_loop.py --video final.mp4 --script captions.srt
   ```
2. **Review RGB Visual Delta, Tail/Head Silence, & Narrative Seam.**
3. **Deliver Fixes:** Rewrite the closing-to-opening sentence bridge and provide both the exact trim+micro-fade command and the true audio `acrossfade` loop command.
