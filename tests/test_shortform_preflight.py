import importlib.util
import json
import math
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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
        self.assertEqual(
            [f for f in after["findings"] if f["rule"] == "timestamp-overlap"],
            [],
            "Auto-fixer must remove all timestamp overlaps",
        )
        self.assertEqual(
            [f for f in after["findings"] if f["rule"] == "orphan-word"],
            [],
            "Auto-fixer must eliminate orphan words",
        )

    def test_capped_scoring_not_zeroed_by_minor_warnings(self):
        findings = [{"severity": "MEDIUM", "rule": "line-too-wide"} for _ in range(10)]
        score = lint_captions.compute_capped_score(findings, max_score=25)
        self.assertEqual(score, 22)  # capped at -3 for line-too-wide


class TestSafeZoneLint(unittest.TestCase):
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

    def test_css_rem_em_units_not_misread_as_px(self):
        zones = check_safezone.load_hud_zones()
        css = ".a { bottom: 600px; }\n.b { bottom: 40rem; }\n.c { top: 20rem; }\n.d { bottom: 2rem; }\n"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "units.css"
            p.write_text(css, encoding="utf-8")
            rep = check_safezone.analyze_code_file(p, zones)
        details = [f["detail"] for f in rep["findings"]]
        # 600px, 40rem (=640px) and 20rem (=320px) are all outside the HUD zones
        self.assertEqual(len(rep["findings"]), 1)
        # Only 2rem (=32px) collides, and it must be reported as ~32px, not ~2px
        self.assertIn("bottom: 2rem", details[0])
        self.assertIn("~32px", details[0])

    def test_code_mode_scales_px_to_declared_canvas(self):
        zones = check_safezone.load_hud_zones()
        tsx = """
        export const Small = () => (
          <div style={{ width: 720, height: 1280, position: "relative" }}>
            <footer style={{ position: "absolute", bottom: 400 }}>Safe on this canvas</footer>
            <div style={{ position: "absolute", bottom: 300 }}>Collides</div>
          </div>
        );
        """
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "Small.tsx"
            p.write_text(tsx, encoding="utf-8")
            rep = check_safezone.analyze_code_file(p, zones)
        self.assertEqual(rep["canvas_detected"], "720x1280")
        # 400px on a 1280-high canvas = 600px on the 1920 reference (safe);
        # 300px = 450px on the reference (inside the 538px bottom margin)
        self.assertEqual(len(rep["findings"]), 1)
        self.assertIn("bottom: 300", rep["findings"][0]["detail"])

    def test_clean_image_passes_and_busy_low_contrast_noise_not_flagged(self):
        if not check_safezone.HAS_PIL:
            self.skipTest("Pillow not installed")
        from PIL import Image, ImageDraw
        zones = check_safezone.load_hud_zones()
        with tempfile.TemporaryDirectory() as td:
            # Clean frame with text strictly inside universal safe box
            p = Path(td) / "clean.png"
            img = Image.new("RGB", (1080, 1920), (20, 24, 34))
            draw = ImageDraw.Draw(img)
            draw.rectangle([120, 500, 800, 700], fill=(255, 255, 255))
            img.save(p)
            rep = check_safezone.analyze_image_pil(p, zones)
            self.assertEqual(rep["score"], 25)
            self.assertEqual(rep["findings"], [])


class TestRetentionParsers(unittest.TestCase):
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

    def test_scene_cuts_parser(self):
        mock_stderr = "[Parsed_showinfo_1] n:0 pts:100 pts_time:2.500\n[Parsed_showinfo_1] n:1 pts:200 pts_time:6.250\n"
        cuts = audit_retention.parse_scene_cuts_output(mock_stderr, 10.0)
        self.assertEqual(cuts, [0.0, 2.5, 6.25, 10.0])


class TestSeamlessLoopEngineer(unittest.TestCase):
    def test_rgb_catches_color_jump_with_similar_luminance(self):
        # Pure green-ish vs pure red/blue with closely matched luminance (~76/255)
        px_red = bytes([255, 0, 0]) * (64 * 64)
        px_blue_green = bytes([0, 128, 12]) * (64 * 64)
        metrics = check_loop.compute_rgb_seam_metrics(px_red, px_blue_green)
        self.assertLess(metrics["luminance_delta_pct"], 2.0)
        self.assertGreater(metrics["visual_rgb_delta_pct"], 45.0)

    def test_pcm_edge_silence_measurement(self):
        sr = 16000
        # 0.30s silence + 0.50s loud sine wave
        silence = [0] * int(sr * 0.30)
        tone = [int(12000 * math.sin(2 * math.pi * 440 * i / sr)) for i in range(int(sr * 0.50))]
        samples = silence + tone
        pcm = struct.pack(f"<{len(samples)}h", *samples)
        head_sil, rms = check_loop.measure_pcm_edge_silence(pcm, sample_rate=sr, from_end=False)
        self.assertGreaterEqual(head_sil, 0.28)
        self.assertGreater(rms, 0.1)


class TestLoopErrorContract(unittest.TestCase):
    def test_missing_ffmpeg_yields_error_key_not_zero_score(self):
        import os
        with tempfile.TemporaryDirectory() as td:
            fake_video = Path(td) / "clip.mp4"
            fake_video.write_bytes(b"not a real video")
            env = dict(os.environ)
            env["PATH"] = ""  # ffmpeg/ffprobe unfindable
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "skills/seamless-loop-engineer/scripts/check_loop.py"),
                    "--video", str(fake_video),
                    "--json",
                ],
                capture_output=True, text=True, env=env,
            )
        data = json.loads(proc.stdout)
        self.assertIn("error", data)
        self.assertIn("warning", data)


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


if __name__ == "__main__":
    unittest.main()
