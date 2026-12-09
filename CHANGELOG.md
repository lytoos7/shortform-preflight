# Changelog

All notable changes to `shortform-preflight` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.3.3] - 2026-12-09

### Fixed
- `seamless-loop-engineer` now scores an empty script file 0/20 with a
  CRITICAL `empty-captions` (subtitle formats) or `empty-script` (plain
  text) finding in standalone script runs, matching the other pillars;
  previously an empty file scored 17/20 MEDIUM (`short-script`). A one-line
  script keeps the MEDIUM behaviour.
- `seamless-loop-engineer` no longer runs the head/tail FFmpeg PCM
  extraction when the video has no audio stream (the output was always
  discarded).
- `retention-drop-forensics`: the empty-subtitle report now uses the same
  schema as every other path (`mode: "script"`, finding carries
  `timestamp: "full script"`); the no-argument usage error lists all
  supported script formats (`.srt/.ass/.json/.txt`); Whisper JSON segments
  with empty text are skipped when parsing cues (matching
  `caption-readability-lint`), so a file of only blank segments is detected
  as `empty-captions`.
- Safe-zone code lint now measures negative SVG `<text>` coordinates
  (`x="-20"`, `y="-20"`); the unsigned coordinate regex previously ignored
  them.

### Added
- Regression coverage for all of the above, including a strengthened
  left-edge density lock: the tests now assert the peak edge-density value
  itself (>= 0.30 for the two-stripe fixture, >= 0.25 for a single stripe
  at medium sensitivity), which fails if block density ever reverts to the
  old full-block denominator, plus explicit tests for negative fractional
  (`-bottom-1/4`) and arbitrary-value (`-bottom-[20px]`, `bottom-[-20px]`)
  Tailwind offsets.

## [1.3.2] - 2026-12-09

### Fixed
- Safe-zone code lint now measures negative offsets instead of skipping
  them: Tailwind negative utilities (`-bottom-4`, `-top-8`, fractional and
  arbitrary-value forms) and CSS declarations (`bottom: -20px`) are
  evaluated as negative pixel values, so elements pushed into a HUD zone
  are flagged. Negative non-positional utilities (`-mt-4`,
  `-translate-x-1/2`) and compound names are still never misread.
- Visual safe-zone analysis under-reported edge density in narrow zones:
  block density now divides by the pixels actually counted instead of the
  full block size, so the ~15px-wide `left_edge` zone is as sensitive as
  every other zone (~1.6x correction).
- Empty inputs are scored consistently across pillars: an empty
  `.srt`/`.ass`/Whisper `.json` now scores 0/30 with a CRITICAL
  `empty-captions` finding in `retention-drop-forensics` (matching
  `caption-readability-lint`'s 0/25 CRITICAL), and an empty `.txt` script
  scores 0/30 with a CRITICAL `empty-script` finding instead of passing
  silently at 30/30.
- All sub-CLIs now honour the `--json` error contract for missing input
  files: `lint_captions.py`, `audit_retention.py`, and `check_loop.py`
  print a structured JSON error report and exit 2, matching
  `check_safezone.py`.
- `seamless-loop-engineer` audio seam check now treats a non-zero FFmpeg
  exit code as an audio decode failure even when partial PCM output was
  produced (previously only a byte-count threshold was checked).
- CLI help for `--script` (`check_loop.py`, `run_preflight.py`) now lists
  all supported script formats: `.srt`, `.ass`, Whisper `.json`, and `.txt`.

### Added
- Regression coverage for all of the above, plus an explicit
  `bottom-10` → CRITICAL assertion locking the standard Tailwind spacing
  branch against regressions.

### Changed (post-1.3.1 hardening, previously unreleased)
- Packaging: the built wheel now includes the full `skills/` tree
  (scripts, references, and SKILL.md files), verified by a wheel-content
  regression test and an isolated-install check.
- Safe-zone video analysis aggregates findings across ALL sampled frames
  (peak severity, merged platforms, every colliding timestamp) instead of
  scoring only the single worst frame.
- Full-bleed background layers (`position: absolute/fixed` with all four
  edges at 0, CSS `inset: 0`, Tailwind `absolute inset-0` /
  `top-0 right-0 bottom-0 left-0`) are exempt from per-side offset
  findings; compound class names (`border-bottom-2`, `card-top-4`) are
  never misread as positional utilities.
- Fractional Tailwind positional classes (`top-1/2`, `bottom-1/4`, ...)
  are evaluated as fractions of the canvas axis instead of spacing units,
  so standard centering layouts pass cleanly while genuinely low
  fractions are still flagged.
- Licensing aligned to the Lytoos Commercial License with per-buyer
  scope (one buyer, that buyer's own projects); no MIT text remains.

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
