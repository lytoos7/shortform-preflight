import importlib.util
import json
import math
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


lint_captions = load_module("lint_captions", "skills/caption-readability-lint/scripts/lint_captions.py")
check_safezone = load_module("check_safezone", "skills/shortform-safezone-lint/scripts/check_safezone.py")
audit_retention = load_module("audit_retention", "skills/retention-drop-forensics/scripts/audit_retention.py")
check_loop = load_module("check_loop", "skills/seamless-loop-engineer/scripts/check_loop.py")
run_preflight = load_module("run_preflight", "skills/shortform-preflight/scripts/run_preflight.py")


class TestCaptionReadabilityLint(unittest.TestCase):
    def test_fix_improves_score_and_extends_gaps(self):
        cues = lint_captions.load_cues(ROOT / "examples/sample-captions.srt")
        before = lint_captions.lint_cues(cues)
        fixed = lint_captions.fix_cues(cues)
        after = lint_captions.lint_cues(fixed)

        self.assertGreater(after["score"], before["score"])
        self.assertEqual([f for f in after["findings"] if f["rule"] == "timestamp-overlap"], [])
        self.assertEqual([f for f in after["findings"] if f["rule"] == "orphan-word"], [])

    def test_capped_scoring_not_zeroed_by_minor_warnings(self):
        findings = [{"severity": "MEDIUM", "rule": "line-too-wide"} for _ in range(10)]
        score = lint_captions.compute_capped_score(findings, max_score=25)
        self.assertEqual(score, 22)


class TestSafeZoneLint(unittest.TestCase):
    def test_rem_em_vh_vw_units_not_misread_as_px(self):
        """Regression test: bottom: 40rem (640px) and top: 20rem (320px) must PASS cleanly."""
        zones = check_safezone.load_hud_zones()
        safe_css = """
        .safe-box {
          bottom: 40rem;
          top: 20rem;
          right: 15em;
        }
        .safe-viewport {
          bottom: 30vh;
          right: 22vw;
        }
        .safe-tailwind {
          class: "bottom-[40rem] top-[20rem] right-[20vw]";
        }
        """
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "safe.css"
            p.write_text(safe_css, encoding="utf-8")
            rep = check_safezone.analyze_code_file(p, zones)

        self.assertEqual(rep["findings"], [], f"Expected zero false positives, got: {rep['findings']}")
        self.assertEqual(rep["score"], 25)

    def test_unsafe_rem_and_vh_are_caught(self):
        """Unsafe rem/vh (e.g., bottom: 10rem = 160px, bottom: 10vh = 192px) must be flagged CRITICAL."""
        zones = check_safezone.load_hud_zones()
        unsafe_css = """
        .bad-a { bottom: 10rem; }
        .bad-b { bottom: 10vh; }
        .bad-c { top: 5rem; }
        """
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "unsafe.css"
            p.write_text(unsafe_css, encoding="utf-8")
            rep = check_safezone.analyze_code_file(p, zones)

        self.assertEqual(len(rep["findings"]), 3)
        self.assertEqual(rep["findings"][0]["severity"], "CRITICAL")
        self.assertEqual(rep["findings"][1]["severity"], "CRITICAL")
        self.assertEqual(rep["findings"][2]["severity"], "HIGH")

    def test_canvas_auto_detection_and_scaling(self):
        """On a 540x960 canvas, bottom: 300px (~31.2%) is SAFE (min 269px), whereas on 1080x1920 it would fail."""
        zones = check_safezone.load_hud_zones()
        half_res_tsx = """
        export const HalfRes = () => (
          <div style={{ width: 540, height: 960 }}>
            <p style={{ bottom: 300, top: 160, right: 110 }}>Safe on 540x960</p>
          </div>
        );
        """
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "HalfRes.tsx"
            p.write_text(half_res_tsx, encoding="utf-8")
            rep = check_safezone.analyze_code_file(p, zones)

        self.assertEqual(rep["canvas"], "540x960")
        self.assertEqual(rep["canvas_source"], "auto-detected")
        self.assertEqual(rep["findings"], [])

    def test_svg_viewbox_auto_scaling(self):
        zones = check_safezone.load_hud_zones()
        svg = '<svg viewBox="0 0 360 640"><text y="400">Safe</text><text y="580">Unsafe</text></svg>'
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "card.svg"
            p.write_text(svg, encoding="utf-8")
            rep = check_safezone.analyze_code_file(p, zones)

        self.assertEqual(rep["canvas"], "360x640")
        self.assertEqual(len(rep["findings"]), 1)
        self.assertEqual(rep["findings"][0]["zone"], "bottom_hud_zone")

    def test_code_detects_px_percent_tailwind_and_ignores_comments(self):
        zones = check_safezone.load_hud_zones()
        sample_tsx = """
        // bottom: 10px should be ignored in comment
        export const Demo = () => (
          <div>
            <h1 style={{ top: "8%" }}>Title</h1>
            <aside className="right-6">Rail</aside>
            <footer className="bottom-[160px]">Caption</footer>
            <svg><text y="1650">SVG Text</text></svg>
          </div>
        );
        """
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "Demo.tsx"
            p.write_text(sample_tsx, encoding="utf-8")
            rep = check_safezone.analyze_code_file(p, zones)

        zones_hit = {f["zone"] for f in rep["findings"]}
        self.assertIn("top_hud_zone", zones_hit)
        self.assertIn("right_hud_zone", zones_hit)
        self.assertIn("bottom_hud_zone", zones_hit)
        self.assertEqual(len(rep["findings"]), 4)

    def test_clean_image_passes(self):
        if not check_safezone.HAS_PIL:
            self.skipTest("Pillow not installed")
        from PIL import Image, ImageDraw
        zones = check_safezone.load_hud_zones()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "clean.png"
            img = Image.new("RGB", (1080, 1920), (20, 24, 34))
            draw = ImageDraw.Draw(img)
            draw.rectangle([120, 500, 800, 700], fill=(255, 255, 255))
            img.save(p)
            rep = check_safezone.analyze_image_pil(p, zones)
            self.assertEqual(rep["score"], 25)
            self.assertEqual(rep["findings"], [])
            self.assertEqual(rep["detection_method"], "edge-contrast-heuristic")


class TestRetentionParsersAndTargets(unittest.TestCase):
    def test_ffmpeg_ebur128_and_silence_parsers(self):
        mock_stderr = """
        [silencedetect @ 0x1] silence_start: 0.000
        [silencedetect @ 0x1] silence_end: 0.850 | silence_duration: 0.850
        [silencedetect @ 0x1] silence_start: 5.100
        [silencedetect @ 0x1] silence_end: 6.450 | silence_duration: 1.350
        [Parsed_ebur128_1 @ 0x2] Summary:
          Integrated loudness:
            I:         -21.4 LUFS
            Threshold: -31.6 LUFS
          True peak:
            Peak:       -0.1 dBFS
        """
        silences = audit_retention.parse_silencedetect_output(mock_stderr, 15.0)
        self.assertEqual(len(silences), 2)
        self.assertAlmostEqual(silences[0][2], 0.85, places=2)

        lufs, tp = audit_retention.parse_ebur128_output(mock_stderr)
        self.assertAlmostEqual(lufs, -21.4, places=1)
        self.assertAlmostEqual(tp, -0.1, places=1)

    def test_configurable_true_peak_target(self):
        # -1.1 dBFS exceeds -1.5 dBTP ceiling (default), but passes -1.0 dBTP ceiling
        f_strict = audit_retention.evaluate_audio_loudness(-14.0, -1.1, target_lufs=-14.0, target_tp=-1.5)
        f_relaxed = audit_retention.evaluate_audio_loudness(-14.0, -1.1, target_lufs=-14.0, target_tp=-1.0)
        self.assertEqual([f["rule"] for f in f_strict], ["audio-clipping-risk"])
        self.assertEqual(f_relaxed, [])

    def test_scene_cuts_parser(self):
        mock_stderr = "[Parsed_showinfo_1] n:0 pts:100 pts_time:2.500\n[Parsed_showinfo_1] n:1 pts:200 pts_time:6.250\n"
        cuts = audit_retention.parse_scene_cuts_output(mock_stderr, 10.0)
        self.assertEqual(cuts, [0.0, 2.5, 6.25, 10.0])


class TestSeamlessLoopEngineer(unittest.TestCase):
    def test_rgb_catches_color_jump_with_similar_luminance(self):
        px_red = bytes([255, 0, 0]) * (64 * 64)
        px_blue_green = bytes([0, 128, 12]) * (64 * 64)
        metrics = check_loop.compute_rgb_seam_metrics(px_red, px_blue_green)
        self.assertLess(metrics["luminance_delta_pct"], 2.0)
        self.assertGreater(metrics["visual_rgb_delta_pct"], 45.0)

    def test_pcm_edge_silence_measurement(self):
        sr = 16000
        silence = [0] * int(sr * 0.30)
        tone = [int(12000 * math.sin(2 * math.pi * 440 * i / sr)) for i in range(int(sr * 0.50))]
        samples = silence + tone
        pcm = struct.pack(f"<{len(samples)}h", *samples)
        head_sil, rms = check_loop.measure_pcm_edge_silence(pcm, sample_rate=sr, from_end=False)
        self.assertGreaterEqual(head_sil, 0.28)
        self.assertGreater(rms, 0.1)

    def test_missing_ffmpeg_video_only_emits_error_for_clean_skip(self):
        """Regression test: video-only loop audit without FFmpeg must return 'error', not score 0/20."""
        with mock.patch.object(check_loop.shutil, "which", return_value=None):
            with tempfile.TemporaryDirectory() as td:
                dummy_mp4 = Path(td) / "dummy.mp4"
                dummy_mp4.write_bytes(b"")
                rep = check_loop.build_loop_report(video_path=dummy_mp4, script_path=None)
        self.assertIn("error", rep)
        self.assertNotIn("warning", rep)


class TestOrchestratorScoring(unittest.TestCase):
    def test_safezone_never_double_counted(self):
        v = {"mode": "image", "score": 10, "max_score": 25, "findings": [{"severity": "CRITICAL", "zone": "bottom"}]}
        c = {"mode": "code", "score": 20, "max_score": 25, "findings": [{"severity": "HIGH", "zone": "top"}]}
        merged = run_preflight.merge_safezone_reports(v, c)
        self.assertEqual(merged["max_score"], 25)
        self.assertEqual(merged["score"], 15)
        self.assertEqual(len(merged["findings"]), 2)

    def test_cli_total_possible_never_exceeds_100(self):
        proc = subprocess.run(
            [
                sys.executable,
                str(ROOT / "skills/shortform-preflight/scripts/run_preflight.py"),
                "--code", str(ROOT / "examples/sample-overlay.tsx"),
                "--captions", str(ROOT / "examples/sample-captions.srt"),
                "--json",
            ],
            capture_output=True, text=True, check=True,
        )
        data = json.loads(proc.stdout)
        earned, possible = map(int, data["raw_points"].split("/"))
        self.assertEqual(possible, 100)
        self.assertGreaterEqual(data["overall_score"], 0)
        self.assertLessEqual(data["overall_score"], 100)
        self.assertEqual(data["version"], "1.3.1")


if __name__ == "__main__":
    unittest.main()
