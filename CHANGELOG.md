# Changelog

All notable changes to `shortform-preflight` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.3.1] - 2026-12-04

### Fixed
- `retention-drop-forensics` is no longer skipped by the Skills CLI: its
  SKILL.md description contained an unquoted `: ` ("retention risks: hook
  dead air..."), which strict YAML parsers reject as a nested mapping. The
  description is now quoted, and all five skills are discovered. (The same
  latent defect existed in the superseded v1.2.0 lineage's copy of the file.)

## [1.3.0] - 2026-12-04

### Changed
- **This repository's codebase is now the 1.0.0 lineage described below.** It was
  compared head-to-head against the v1.2.0 fix-pass lineage (demo scorecard,
  synthetic defective video, CSS unit and canvas-scaling probes) and produced
  identical detection results while natively including that lineage's fixes:
  correct rem/em parsing, canvas-aware scaling, the loop pillar error contract,
  dated HUD zone data, and documented detection limits. It adds a larger test
  suite (16 tests), `vh`/`vw` unit support, and configurable loudness targets
  (`--target-lufs`, `--target-tp`, default `-1.5 dBTP`). The 1.0.0 lineage is
  adopted unchanged apart from the version number and the install command,
  which now points at this repository. The v1.2.0 release remains in the
  release history for reference.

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
