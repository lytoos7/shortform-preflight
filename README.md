# 🎬 Shortform Preflight v1.2 (5-in-1 Agent Skills Suite)

> **Google Lighthouse for Instagram Reels, YouTube Shorts, and TikTok.**  
> Audit 9:16 vertical videos, frame layouts, subtitles, and seamless loops **before** you hit publish.

Built on the open `SKILL.md` Agent Skills standard so it works seamlessly across **Gemini**, **Claude (Claude Code & Claude.ai)**, and **Muse AI**—backed by deterministic local Python & FFmpeg scripts (zero paid API keys required).

![Shortform Safe-Zone Overlay Preview](examples/assets/demo_safezone_preview.png)

---

## Included Skills (5-in-1 Modular Suite)

| Skill | Weight | What It Catches & Fixes |
|---|---:|---|
| **`shortform-preflight`** | **Orchestrator (100 pts)** | Runs all 4 auditors together, blends visual + code Safe-Zone without double-counting, and outputs a 0–100 Publish Scorecard + `--doctor` diagnostics. |
| **`shortform-safezone-lint`** | **25 pts** | Background-aware HUD collision detection across Reels, Shorts, and TikTok (`.mp4` multi-frame sampling, `.png/.jpg` + annotated overlay PNG, and `.tsx`/Tailwind/`%`/CSS/SVG code). |
| **`retention-drop-forensics`** | **30 pts** | Hook dead air (`0–1s`), mid-video silence gaps, style-aware visual stagnation (`talking-head`, `documentary`, `fast-cut`), and `-14 LUFS` / `-1.0 dBTP` loudness compliance. |
| **`caption-readability-lint`** | **25 pts** | High CPS (`>18`), flash captions (`<0.45s`), overlaps, dense blocks, and orphan words in `.srt`, `.ass`, and Whisper `.json` — with silent gap-extension & semantic `--fix`. |
| **`seamless-loop-engineer`** | **20 pts** | True RGB color + luminance seam jump detection, tail/head silence gap measurement, audio click risk, and loop-breaking outro clichés. |

---

## Quick Install

### Via Skills CLI (Cross-Agent)
```bash
npx skills add lytoos7/shortform-preflight
```

### Manual Installation
Copy the folders inside `skills/` into your agent's skill directory:
- **Gemini / Gemini CLI:** `.gemini/skills/` (project) or `~/.gemini/skills/` (global)
- **Claude Code:** `.claude/skills/` (project) or `~/.claude/skills/` (global)
- **Muse AI / Open Agent Standard:** `.agents/skills/`

### Optional Dependencies
```bash
pip install -r requirements.txt   # Installs Pillow for image/overlay checks
```
*(Install `ffmpeg` & `ffprobe` on your system PATH to enable `.mp4`/`.mov` auditing.)*

---

## Try It Locally in 10 Seconds

### 1. Check your environment
```bash
python3 skills/shortform-preflight/scripts/run_preflight.py --doctor
```

### 2. Run the unit test suite
```bash
python3 -m unittest discover -s tests -v
```

### 3. Run the full 4-Pillar Preflight Scorecard on demo assets
```bash
python3 examples/generate_demo_assets.py

python3 skills/shortform-preflight/scripts/run_preflight.py \
  --image examples/demo_frame.png \
  --code examples/sample-overlay.tsx \
  --captions examples/sample-captions.srt \
  --overlay examples/demo_overlay.png \
  --fix-captions examples/sample-captions-fixed.srt
```

### 4. Audit a rendered `.mp4` video before uploading
```bash
python3 skills/shortform-preflight/scripts/run_preflight.py \
  --video final_reel.mp4 \
  --captions final_reel.srt \
  --style documentary \
  --sensitivity medium \
  --overlay safezone_check.png
```

---

## Example Prompts (Gemini, Claude, Muse AI)

- *"Run `shortform-preflight` on `final_reel.mp4` and `subs.srt` using `documentary` pacing style."*
- *"Use `shortform-safezone-lint` on my Remotion + Tailwind template `src/Video.tsx` and fix every HUD collision."*
- *"Lint and auto-fix `captions.srt` with `caption-readability-lint` using gap-extension to lower CPS."*
- *"Use `seamless-loop-engineer` to audit the loop seam and rewrite my closing line into a narrative bridge."*

---

## Detection Limits & Validation Status

- **Safe-zone visual detection is a heuristic.** It measures edge density and local contrast inside HUD danger zones; it cannot tell text from a bright patterned shirt. False positives on busy footage and misses on pale low-contrast text are both possible. The `--sensitivity` presets and the background-texture guard reduce, but do not eliminate, this.
- **HUD zone coordinates are dated approximations** of the Reels, Shorts, and TikTok player UI (see `metadata` in `skills/shortform-safezone-lint/references/hud-zones.json`). Platform UIs change; re-verify before relying on exact boundaries.
- **Verified so far:** the bundled unit tests, the demo assets in `examples/` (which plant known collisions, caption faults, and an outro cliche), and synthetic videos with measured defects (leading silence, low loudness, static frames, loop-seam gaps). The thresholds are hand-tuned constants; the suite has **not** yet been validated against a corpus of real published Reels/Shorts/TikToks with known retention outcomes.
- **Compatibility:** the skills follow the open `SKILL.md` format and are discovered by the Skills CLI; behavior inside each agent product can still differ.

---

## License

MIT
