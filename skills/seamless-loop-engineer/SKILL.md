---
name: seamless-loop-engineer
description: Audits and engineers infinite loop transitions for Instagram Reels, YouTube Shorts, and TikTok. Measures RGB24 color delta and luminance jump between end and start frames, detects head/tail audio silence gaps and click risks, checks scripts for loop-breaking outro cliches, and outputs FFmpeg trim + micro-fade commands. Use when crafting looping short-form videos.
---

# Seamless Loop Engineer

Engineer invisible end-to-start loops without jarring color jumps, silent pauses, or audio clicks at the replay seam.

## Loop Failure Modes

1. **RGB Color & Luminance Jump:** Large RGB color or brightness delta between final frame and frame 0 (catches hue snaps like red-to-blue even when brightness is similar).
2. **Leading/Trailing Silence Gap:** Combined head + tail silence `> 0.14s` exposes the replay boundary.
3. **Audio Click / Pop:** Abrupt RMS level jump across the loop edge.
4. **Outro Clichés:** Closing lines like *"jangan lupa follow"*, *"subscribe"*, or *"thanks for watching"* cue the viewer to swipe away.

## Workflow

1. **Run the loop auditor** on a video and/or script/SRT:
   ```bash
   python3 skills/seamless-loop-engineer/scripts/check_loop.py --video final.mp4 --script captions.srt
   ```
2. **Review RGB Visual Delta, Head/Tail Silence, & Narrative Seam.**
3. **Deliver Fixes:** Rewrite the closing-to-opening sentence bridge and provide the generated FFmpeg trim + micro-fade command.
