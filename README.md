# 🎬 Shortform Preflight (`v1.3.3`)

> **Deterministic pre-upload technical QA linter for Instagram Reels, YouTube Shorts, and TikTok.**  
> Audit 9:16 layouts, subtitle readability, silence/loudness targets, and loop seams locally before you publish.

Packaged as a **5-in-1 modular skill suite** following the open `SKILL.md` format (YAML frontmatter + Markdown instructions + local Python/FFmpeg scripts), designed for compatibility with `SKILL.md`-compliant agents such as **Gemini**, **Claude**, and **Muse AI** — or standalone via CLI.

![Shortform Safe-Zone Overlay Preview](examples/assets/demo_safezone_preview.png)

---

## Included Skills (5-in-1 Modular Suite)

| Skill | Weight | What It Checks & Repairs |
|---|---:|---|
| **`shortform-preflight`** | **Orchestrator (100 pts)** | Runs all 4 auditors together, blends visual + code Safe-Zone into one 25-pt pillar, skips pillars cleanly if optional binaries are absent, and includes `--doctor`. |
| **`shortform-safezone-lint`** | **25 pts** | Checks 9:16 HUD overlays across Reels, Shorts, and TikTok via image/video edge-contrast heuristics (plus annotated PNG overlay) and exact code analysis (`px`, `%`, `rem`, `em`, `vh`, `vw`, Tailwind CSS, SVG) with automatic canvas scaling. |
| **`retention-drop-forensics`** | **30 pts** | Detects hook dead air (`0–1s`), mid-video silence gaps, style-aware visual stagnation (`talking-head`, `documentary`, `fast-cut`), and loudness/true-peak compliance (configurable `--target-lufs -14.0`, `--target-tp -1.5`). |
| **`caption-readability-lint`** | **25 pts** | Zero-dependency linter for `.srt`, `.ass`, and Whisper `.json` checking CPS, flash captions, overlaps, dense blocks, and orphan words — with silent gap-extension and semantic `--fix`. |
| **`seamless-loop-engineer`** | **20 pts** | Measures RGB24 color + luminance jump across end/start frames, PCM head/tail silence gaps, audio pop risks, and script outro clichés. |

---

## Installation

### 1. Unpack the Purchased Package
Extract the ZIP file you received after purchase, then open a terminal in the extracted `shortform-preflight` folder. Keep all 5 folders inside `skills/` together — the `shortform-preflight` orchestrator locates its 4 sibling skills relative to its own folder.

> **Windows note:** use `py` instead of `python3` in every command below (the standard Windows Python launcher), e.g. `py skills/shortform-preflight/scripts/run_preflight.py --doctor`.

### 2. Copy Skills into Your Agent Directory
Copy the 5 folders inside `skills/` into your agent's skill path:
- **Gemini / Gemini CLI:** `.gemini/skills/` (project) or `~/.gemini/skills/` (global)
- **Claude Code:** `.claude/skills/` (project) or `~/.claude/skills/` (global)
- **Muse AI / Open Agent Standard:** `.agents/skills/`

Each `SKILL.md` runs its scripts relative to that skill's own folder, so the skills keep working from any project directory after copying.

### 3. Optional Dependencies
- **Python 3.10+** — required (standard library only for caption linting, template code auditing, and pre-render script pacing).
- **Pillow** — optional, required for image/video safe-zone frame analysis and PNG overlay export. Install it inside a virtual environment (recommended, and required on systems with externally managed Python — PEP 668):
  ```bash
  python3 -m venv .venv
  source .venv/bin/activate        # Windows: .venv\Scripts\activate
  pip install -r requirements.txt
  ```
  Alternatively, `pip install .[vision]` from the package folder installs the same dependency plus the `shortform-preflight` console commands.
- **FFmpeg & FFprobe** — optional, required for `.mp4`/`.mov` auditing and repair commands. Install with your OS package manager: `winget install Gyan.FFmpeg` (Windows), `brew install ffmpeg` (macOS), or `sudo apt install ffmpeg` (Debian/Ubuntu). Verify with `run_preflight.py --doctor`.

---

## Quick Start

### Check your environment
```bash
python3 skills/shortform-preflight/scripts/run_preflight.py --doctor
```

### Run the automated unit test suite
```bash
python3 -m unittest discover -s tests -v
```

### Run a full pre-upload audit on demo fixtures
```bash
python3 examples/generate_demo_assets.py

python3 skills/shortform-preflight/scripts/run_preflight.py \
  --image examples/demo_frame.png \
  --code examples/sample-overlay.tsx \
  --captions examples/sample-captions.srt \
  --overlay examples/demo_overlay.png \
  --fix-captions examples/sample-captions-fixed.srt
```

### Audit a rendered `.mp4` video
```bash
python3 skills/shortform-preflight/scripts/run_preflight.py \
  --video final_reel.mp4 \
  --captions final_reel.srt \
  --style documentary \
  --target-lufs -14.0 \
  --target-tp -1.5 \
  --sensitivity medium \
  --overlay safezone_check.png
```

---

## Scope, Heuristics & Limitations

This project is a **technical pre-flight linter**, not a predictive algorithm simulator or retention guarantee:

- **Visual Safe-Zone Uses Edge-Contrast Heuristics (Not OCR):** Image and video frame checks detect high-contrast edge density in HUD danger zones without heavy ML/OCR models. Detailed/high-contrast backgrounds (foliage, patterned clothing, crowds) can trigger false positives, while very low-contrast text may pass unnoticed. Use `--sensitivity low` for busy footage, visually inspect the exported `--overlay` PNG, or pair with `--code` mode for exact coordinate verification.
- **HUD Coordinates Evolve Over Time:** Platform UI zones in `skills/shortform-safezone-lint/references/hud-zones.json` carry a `last_verified` date (`2026-12-04`) and mobile viewport baseline. Reels, Shorts, and TikTok update chrome geometry periodically; override with `--zones custom.json` if needed.
- **Configurable Industry Heuristics:** Thresholds such as `18 CPS`, `3.5s` static stretch, `-14.0 LUFS`, and `-1.5 dBTP` are hand-tuned broadcast/short-form defaults rather than empirically fitted retention curves. Adjust them via CLI flags (`--max-cps`, `--style`, `--target-lufs`, `--target-tp`, `--canvas`) to match your production pipeline.
- **Cross-Agent Compatibility:** All 5 skills follow the open `SKILL.md` format (YAML frontmatter + Markdown instructions + local scripts). Runtime tool invocation behavior depends on each host agent's shell/file permissions.

---

## Example Prompts

- *"Run `shortform-preflight` on `final_reel.mp4` and `subs.srt` using `documentary` pacing and `-1.5 dBTP` ceiling."*
- *"Use `shortform-safezone-lint` on `src/Video.tsx` (canvas `1080x1920`) and fix every HUD collision."*
- *"Lint and auto-fix `captions.srt` with `caption-readability-lint` using gap-extension to lower CPS."*
- *"Use `seamless-loop-engineer` to audit the loop seam and rewrite my closing line into a narrative bridge."*

---

## Changelog & License

See [CHANGELOG.md](CHANGELOG.md) for release notes. Licensed under the [Lytoos Commercial License](LICENSE) — see `LICENSE` for the full terms.
