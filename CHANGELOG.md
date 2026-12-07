# Changelog

All notable changes to `shortform-preflight` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.3.1] - 2026-12-04

### Fixed
- `retention-drop-forensics` is no longer skipped by the Skills CLI: its
  SKILL.md description contained an unquoted `: ` ("retention risks: hook
  dead air..."), which strict YAML parsers reject as a nested mapping. The
  description is now quoted, and all five skills are discovered.
- Skill execution paths: every `SKILL.md` now runs its scripts relative to
  the skill's own folder, so the skills work after being copied into an
  agent's skill directory.
- Safe-zone code lint: CSS property matching is now whole-name
  (`border-bottom`, `margin-bottom`, `padding-bottom` are no longer flagged
  as `bottom`), Tailwind padding utilities (`pb-*`, `pt-*`, `pr-*`) are no
  longer flagged as positional collisions, real `top: 0` / `right: 0` /
  `left: 0` collisions are caught, and the documented left safe-zone margin
  is enforced for CSS, Tailwind, and SVG coordinates.
- Pipeline integrity: `.ass` and Whisper `.json` captions are now parsed
  natively by the retention and loop pillars instead of being misread as
  plain text.
- Hook dead-air detection now resolves leading silences of 0.35s and up
  (previously, silences between 0.35s and 0.64s were invisible).
- CLI robustness: empty `.srt` files, `N/A` container durations, invalid
  `--canvas` values, and missing Pillow now produce consistent errors
  (with JSON output when `--json` is passed) instead of tracebacks;
  undecodable videos report an error instead of a false perfect score;
  videos without an audio track no longer receive an audio repair command.
- SRT parsing no longer drops legitimate numeric caption lines
  (e.g. "2026"); the caption auto-fixer can no longer create negative
  durations and now honours a strict user `--max-cps`.
- `run_preflight.py --doctor` verifies all four sibling skill scripts in
  addition to Python, Pillow, FFmpeg, and FFprobe, and console output is
  forced to UTF-8 so the scorecard prints correctly on Windows terminals.
- Packaging: `pyproject.toml` declares a build system and console entry
  points (`shortform-preflight`, `shortform-safezone-lint`,
  `retention-drop-forensics`, `caption-readability-lint`,
  `seamless-loop-engineer`), so `pip install .` works.

## [1.3.0] - 2026-12-04

### Changed
- Correct rem/em parsing, canvas-aware scaling, the loop pillar error
  contract, dated HUD zone data, and documented detection limits.
- Larger automated test suite (16 tests), `vh`/`vw` unit support, and
  configurable loudness targets (`--target-lufs`, `--target-tp`, default
  `-1.5 dBTP`).

## [1.0.0] - 2026-12-04

### Added
- **5-in-1 Modular Agent Skills Suite (`SKILL.md` standard):**
  - `shortform-preflight`: Unified 4-pillar orchestrator (`run_preflight.py`) with balanced 0–100 scoring, `--doctor` dependency check, and clean pillar skipping when optional tools (FFmpeg/Pillow) are unavailable.
  - `shortform-safezone-lint`: 9:16 HUD safe-zone linter (`check_safezone.py`) supporting images, multi-frame video sampling, annotated PNG overlay output, and template code analysis (`px`, `%`, `rem`, `em`, `vh`, `vw`, Tailwind CSS, SVG) with automatic canvas scaling and `--canvas` override.
  - `retention-drop-forensics`: Pacing, silence, and loudness auditor (`audit_retention.py`) with configurable `--target-lufs` (default `-14.0`), `--target-tp` (default `-1.5 dBTP`), style presets (`talking-head`, `documentary`, `fast-cut`), and FFmpeg repair commands.
  - `caption-readability-lint`: Zero-dependency subtitle linter and auto-fixer (`lint_captions.py`) for `.srt`, `.ass`, and Whisper `.json` featuring silent gap-extension and semantic punctuation/conjunction wrapping.
  - `seamless-loop-engineer`: End-to-start loop seam auditor (`check_loop.py`) measuring RGB24 color + luminance delta, PCM head/tail silence gaps, audio pop risks, and script outro clichés.
- Versioned HUD reference geometry (`skills/shortform-safezone-lint/references/hud-zones.json`) with verification date, device baseline, and maintenance caveats.
- Automated unit test suite (`tests/test_shortform_preflight.py`), demo fixtures (`examples/`), and GitHub Actions CI workflow.
