# Changelog

All notable changes to Shortform Preflight are documented here.
Versions follow the suite's internal numbering (the packaged bundle was
internally v1.1; the "v2" in early bundle filenames was a packaging label,
not a release version).

## [1.2.0] - 2026-12-04

### Fixed
- Safe-zone code mode no longer misreads CSS `rem`/`em` units as raw px:
  `bottom: 40rem` (640px at the standard 16px root) is correctly treated as
  safe instead of flagged CRITICAL as "~40px". Tailwind arbitrary values in
  rem/em (`bottom-[40rem]`) are now parsed too.
- Safe-zone code mode detects the canvas size a template declares for itself
  (style `width`/`height`, HTML attributes, SVG `viewBox`) and scales px
  values to the 1080x1920 reference before judging them; fix suggestions are
  converted back into the template's own units. Percentages were already
  relative and are unchanged.
- Seamless-loop JSON reports now carry a machine-readable `error` key when
  ffmpeg/ffprobe are missing and no script was supplied, so the orchestrator
  skips the pillar instead of counting a tooling-caused 0/20 into the score.

### Added
- `metadata` block in `references/hud-zones.json` recording when the HUD zone
  coordinates were last verified and that they are approximations of the
  three platforms' player UI.
- "Detection Limits" section in the safe-zone skill and a "Detection Limits
  & Validation Status" section in the README, stating plainly that visual
  detection is an edge-density/contrast heuristic and that the suite has not
  yet been validated on real published videos.
- Unit tests for rem/em parsing, canvas scaling, and the loop error key
  (13 tests total).

### Changed
- README install command now points at the real repository
  (`lytoos7/shortform-preflight`) instead of a placeholder.

## [1.1.0] - 2026-12-04

The 5-in-1 suite as originally packaged (entry reconstructed at the time of
the first public release):

- `shortform-preflight` orchestrator: unified 0-100 scorecard across four
  pillars, safe-zone visual+code blending without double-counting, and a
  `--doctor` environment check.
- `shortform-safezone-lint`: background-aware HUD collision detection for
  images, multi-frame video sampling, and template code (CSS px/%,
  Tailwind, SVG), with annotated overlay PNG export.
- `retention-drop-forensics`: hook dead air, mid-video silence gaps,
  style-aware visual stagnation, and -14 LUFS / -1.0 dBTP loudness checks
  for videos and pre-render scripts.
- `caption-readability-lint`: CPS, flash/stale caption, overlap, density,
  and orphan-word linting for .srt/.ass/Whisper .json, with gap-extension
  and semantic auto-fix.
- `seamless-loop-engineer`: RGB + luminance seam delta, head/tail silence
  measurement, audio pop risk, and outro-cliche detection.
