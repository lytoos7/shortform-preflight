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

    def test_compound_css_properties_and_tailwind_padding_not_flagged(self):
        """Regression (F4): border-bottom / margin-bottom / padding-bottom /
        margin-top / padding-right are whole property names, not bottom/top/right;
        Tailwind padding utilities (pb-*, pt-*, pr-*) are inner spacing, not position."""
        zones = check_safezone.load_hud_zones()
        css = """
        .card {
          border-bottom: 1px solid #000;
          margin-bottom: 16px;
          padding-bottom: 12px;
          margin-top: 8px;
          padding-right: 12px;
        }
        """
        tsx = 'export const B = () => <button className="pt-2 pb-2 pr-4">Go</button>;\n'
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "card.css"
            p.write_text(css, encoding="utf-8")
            rep_css = check_safezone.analyze_code_file(p, zones)
            q = Path(td) / "B.tsx"
            q.write_text(tsx, encoding="utf-8")
            rep_tsx = check_safezone.analyze_code_file(q, zones)

        self.assertEqual(rep_css["findings"], [], f"False positives: {rep_css['findings']}")
        self.assertEqual(rep_tsx["findings"], [], f"False positives: {rep_tsx['findings']}")

    def test_zero_position_offsets_are_caught(self):
        """Regression (F4): real `top: 0` / `right: 0` / `left: 0` collisions must be flagged."""
        zones = check_safezone.load_hud_zones()
        css = """
        .a { top: 0; }
        .b { right: 0; }
        .c { left: 0; }
        """
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "zero.css"
            p.write_text(css, encoding="utf-8")
            rep = check_safezone.analyze_code_file(p, zones)

        zones_hit = {f["zone"] for f in rep["findings"]}
        self.assertIn("top_hud_zone", zones_hit)
        self.assertIn("right_hud_zone", zones_hit)
        self.assertIn("left_hud_zone", zones_hit)
        self.assertEqual(len(rep["findings"]), 3)

    def test_tailwind_bottom_10_spacing_is_critical(self):
        """Explicit assertion (v1.3.2 item 7): the standard Tailwind spacing
        branch stays locked — bottom-10 = 10 * 4px = 40px, deep inside the
        bottom HUD cut-off (< 349px), so it must be CRITICAL."""
        zones = check_safezone.load_hud_zones()
        tsx = 'export const C = () => <footer className="bottom-10">Caption</footer>;\n'
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "C.tsx"
            p.write_text(tsx, encoding="utf-8")
            rep = check_safezone.analyze_code_file(p, zones)

        self.assertEqual([f["zone"] for f in rep["findings"]], ["bottom_hud_zone"])
        self.assertEqual(rep["findings"][0]["severity"], "CRITICAL")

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


class TestNumericCaptionLinesKept(unittest.TestCase):
    SRT = (
        "1\n00:00:00,000 --> 00:00:02,000\n2026\n\n"
        "2\n00:00:02,500 --> 00:00:04,500\nThe answer is\n100\n"
    )

    def test_retention_parser_keeps_numeric_caption_text(self):
        """Regression (M7): numeric caption lines are speech, not cue indices."""
        cues = audit_retention.parse_srt_blocks(self.SRT)
        bodies = [c[2] for c in cues]
        self.assertIn("2026", bodies[0])
        self.assertIn("100", bodies[1])

    def test_loop_parser_keeps_numeric_caption_text(self):
        """Regression (M7): check_loop must not drop numeric caption lines either."""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "caps.srt"
            p.write_text(self.SRT, encoding="utf-8")
            lines = check_loop.extract_clean_lines(p)
        self.assertIn("2026", lines)
        self.assertTrue(any("100" in ln for ln in lines))


class TestAssAndWhisperPipeline(unittest.TestCase):
    def test_retention_parses_whisper_json_as_cues(self):
        """Regression (F5): Whisper .json must be parsed as timed cues, not raw text."""
        payload = {"segments": [
            {"start": 0.0, "end": 2.0, "text": "Hook line lands immediately"},
            {"start": 2.2, "end": 4.0, "text": "and the story continues here"},
        ]}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "caps.json"
            p.write_text(json.dumps(payload), encoding="utf-8")
            rep = audit_retention.audit_script_pacing(p)
        self.assertEqual(rep["stats"]["total_words"], 9)
        self.assertEqual([f for f in rep["findings"] if f["rule"] == "overlong-script"], [])

    def test_loop_parses_ass_dialogue_lines(self):
        """Regression (F5): .ass Dialogue text, not [Script Info], drives the loop check."""
        ass = (
            "[Script Info]\nTitle: Demo\n\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:00.00,0:00:02.00,Default,,0,0,0,,Why do hooks fail\n"
            "Dialogue: 0,0:00:02.00,0:00:04.00,Default,,0,0,0,,because the opening never connects\n"
        )
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "caps.ass"
            p.write_text(ass, encoding="utf-8")
            lines = check_loop.extract_clean_lines(p)
        self.assertEqual(lines[0], "Why do hooks fail")
        self.assertNotIn("[Script Info]", lines)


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
        self.assertEqual(data["version"], "1.3.3")


class TestSafeZoneFullBleedAndCompoundClasses(unittest.TestCase):
    """Regression (F4 residual): compound class names and full-bleed layers."""

    def _report(self, name: str, text: str):
        zones = check_safezone.load_hud_zones()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / name
            p.write_text(text, encoding="utf-8")
            return check_safezone.analyze_code_file(p, zones)

    def test_compound_tailwind_class_names_not_flagged(self):
        rep = self._report("Card.tsx", '<div className="border-bottom-2 card-top-4"></div>\n')
        self.assertEqual(rep["findings"], [], f"False positives: {rep['findings']}")
        self.assertEqual(rep["score"], 25)

    def test_full_bleed_css_block_not_flagged(self):
        css = (
            ".bg {\n  position: absolute;\n  top: 0;\n  right: 0;\n  bottom: 0;\n  left: 0;\n}\n"
            ".bg2 { position: fixed; top: 0px; right: 0; bottom: 0%; left: 0; }\n"
        )
        rep = self._report("bg.css", css)
        self.assertEqual(rep["findings"], [], f"False positives: {rep['findings']}")
        self.assertEqual(rep["score"], 25)

    def test_full_bleed_tailwind_classes_not_flagged(self):
        rep = self._report(
            "Bg.tsx",
            '<div className="absolute top-0 right-0 bottom-0 left-0"></div>\n'
            '<div className="fixed inset-0"></div>\n',
        )
        self.assertEqual(rep["findings"], [], f"False positives: {rep['findings']}")
        self.assertEqual(rep["score"], 25)

    def test_partial_zero_offsets_still_flagged(self):
        """A lone `top: 0` without the other three edges is NOT full-bleed."""
        rep = self._report("partial.css", ".a { position: absolute; top: 0; }\n")
        self.assertEqual([f["zone"] for f in rep["findings"]], ["top_hud_zone"])


class TestSafeZoneTailwindFractions(unittest.TestCase):
    """Regression (round-3 major): fractional Tailwind positional classes
    (top-1/2, bottom-1/4, ...) are fractions of the canvas axis, NOT spacing
    units. The old regex stopped at "/", reading `top-1/2` as `top-1` (4px)
    and false-flagging standard centering layouts as HIGH/CRITICAL."""

    def _report(self, name: str, text: str):
        zones = check_safezone.load_hud_zones()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / name
            p.write_text(text, encoding="utf-8")
            return check_safezone.analyze_code_file(p, zones)

    def test_fractional_centering_layout_not_flagged(self):
        rep = self._report(
            "Center.tsx",
            '<div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2">Hi</div>\n',
        )
        self.assertEqual(rep["findings"], [], f"False positives: {rep['findings']}")
        self.assertEqual(rep["score"], 25)

    def test_fraction_inside_bottom_hud_zone_still_flagged(self):
        """bottom-1/4 = 25% of 1920 = 480px < 538px required bottom margin."""
        rep = self._report(
            "Low.tsx",
            '<div className="absolute bottom-1/4">Caption</div>\n',
        )
        self.assertEqual([f["zone"] for f in rep["findings"]], ["bottom_hud_zone"])
        self.assertEqual(rep["findings"][0]["severity"], "HIGH")

    def test_fraction_outside_bottom_hud_zone_not_flagged(self):
        """bottom-1/3 = 33.3% of 1920 = 640px >= 538px required bottom margin."""
        rep = self._report(
            "Ok.tsx",
            '<div className="absolute bottom-1/3">Caption</div>\n',
        )
        self.assertEqual(rep["findings"], [], f"False positives: {rep['findings']}")
        self.assertEqual(rep["score"], 25)


class TestVideoFrameAggregation(unittest.TestCase):
    """Regression (M2): collisions from non-worst frames must not be dropped."""

    def test_aggregate_merges_zones_across_frames(self):
        reports = [
            {"score": 16, "sampled_at_s": 0.5, "findings": [
                {"severity": "CRITICAL", "platform": "TikTok", "zone": "bottom_hud_zone",
                 "peak_edge_density": 0.30, "peak_contrast": 200, "detail": "d1", "fix": "f1"}]},
            {"score": 20, "sampled_at_s": 9.0, "findings": [
                {"severity": "HIGH", "platform": "Reels", "zone": "top_hud_zone",
                 "peak_edge_density": 0.20, "peak_contrast": 150, "detail": "d2", "fix": "f2"}]},
            {"score": 25, "sampled_at_s": 11.0, "findings": []},
        ]
        score, findings = check_safezone.aggregate_frame_findings(reports)
        self.assertEqual({f["zone"] for f in findings}, {"bottom_hud_zone", "top_hud_zone"})
        self.assertEqual(score, 25 - 9 - 5)
        bottom = next(f for f in findings if f["zone"] == "bottom_hud_zone")
        self.assertEqual(bottom["timestamps_s"], [0.5])

    def test_analyze_video_report_includes_all_frames(self):
        zones = check_safezone.load_hud_zones()
        frame_results = iter([
            {"severity": "CRITICAL", "platform": "TikTok", "zone": "bottom_hud_zone",
             "peak_edge_density": 0.30, "peak_contrast": 200, "detail": "d1", "fix": "f1"},
            {"severity": "HIGH", "platform": "Reels", "zone": "top_hud_zone",
             "peak_edge_density": 0.20, "peak_contrast": 150, "detail": "d2", "fix": "f2"},
        ])

        def fake_image(img_path, zones_, overlay_out=None, sensitivity="medium"):
            try:
                finding = next(frame_results)
                return {"module": "x", "mode": "image", "input": str(img_path),
                        "score": 16 if finding["severity"] == "CRITICAL" else 20,
                        "max_score": 25, "findings": [finding]}
            except StopIteration:
                return {"module": "x", "mode": "image", "input": str(img_path),
                        "score": 25, "max_score": 25, "findings": []}

        def fake_run(cmd, capture_output=False, text=False):
            if "ffprobe" in cmd[0]:
                return subprocess.CompletedProcess(cmd, 0, stdout="12.0", stderr="")
            Path(cmd[-1]).write_bytes(b"frame")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as td:
            video = Path(td) / "clip.mp4"
            video.write_bytes(b"fake")
            with mock.patch.object(check_safezone.shutil, "which", return_value="/usr/bin/ffmpeg"), \
                 mock.patch.object(check_safezone, "analyze_image_pil", side_effect=fake_image), \
                 mock.patch.object(check_safezone.subprocess, "run", side_effect=fake_run):
                rep = check_safezone.analyze_video(video, zones, samples=7)

        self.assertEqual({f["zone"] for f in rep["findings"]}, {"bottom_hud_zone", "top_hud_zone"})
        self.assertEqual(rep["score"], 25 - 9 - 5)
        self.assertEqual(rep["worst_frame"]["score"], 16)
        self.assertIn("bottom_hud_zone", rep["colliding_timestamps_by_zone"])
        self.assertIn("top_hud_zone", rep["colliding_timestamps_by_zone"])


class TestWheelPackaging(unittest.TestCase):
    """Regression (M1): the built wheel must contain the skills/ tree."""

    def test_wheel_includes_skill_scripts(self):
        import importlib.util as iu
        if iu.find_spec("setuptools") is None:
            self.skipTest("setuptools not available")
        with tempfile.TemporaryDirectory() as td:
            proc = subprocess.run(
                [sys.executable, "-m", "pip", "wheel", str(ROOT),
                 "--no-deps", "--no-build-isolation", "-w", td],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            wheels = list(Path(td).glob("*.whl"))
            self.assertEqual(len(wheels), 1)
            import zipfile
            names = zipfile.ZipFile(wheels[0]).namelist()
        for expected in (
            "skills/shortform-preflight/scripts/run_preflight.py",
            "skills/shortform-safezone-lint/scripts/check_safezone.py",
            "skills/shortform-safezone-lint/references/hud-zones.json",
            "skills/retention-drop-forensics/scripts/audit_retention.py",
            "skills/caption-readability-lint/scripts/lint_captions.py",
            "skills/seamless-loop-engineer/scripts/check_loop.py",
        ):
            self.assertIn(expected, names)


class TestCaptionEmptyAndBadInputs(unittest.TestCase):
    """Regression (M4): empty files never score 25/25; bad inputs never traceback."""

    def test_empty_cue_list_scores_zero(self):
        rep = lint_captions.lint_cues([])
        self.assertEqual(rep["score"], 0)
        self.assertEqual(rep["stats"]["total_cues"], 0)
        self.assertEqual(rep["findings"][0]["rule"], "empty-captions")

    def test_load_cues_rejects_malformed_json_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.json"
            p.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                lint_captions.load_cues(p)
            q = Path(td) / "bad2.json"
            q.write_text('[{"start": "soon", "end": 2, "text": "hi"}]', encoding="utf-8")
            with self.assertRaises(ValueError):
                lint_captions.load_cues(q)

    def _run_lint_cli(self, name: str, content: str):
        script = ROOT / "skills/caption-readability-lint/scripts/lint_captions.py"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / name
            p.write_text(content, encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(script), str(p), "--json"],
                capture_output=True, text=True,
            )

    def test_empty_srt_cli_scores_zero(self):
        proc = self._run_lint_cli("empty.srt", "")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["score"], 0)
        self.assertEqual(data["stats"]["total_cues"], 0)
        self.assertNotEqual(data["findings"], [])

    def test_malformed_json_cli_no_traceback(self):
        proc = self._run_lint_cli("bad.json", "{oops")
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("error", json.loads(proc.stdout))

    def test_vtt_cli_no_traceback(self):
        proc = self._run_lint_cli("caps.vtt", "WEBVTT\n\n00:00.000 --> 00:02.000\nHello\n")
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("error", json.loads(proc.stdout))


class TestSafezoneCleanErrors(unittest.TestCase):
    """Regression (M5a): corrupt images / missing --zones files fail cleanly."""

    def _run_safezone_cli(self, extra_args, make_input):
        script = ROOT / "skills/shortform-safezone-lint/scripts/check_safezone.py"
        with tempfile.TemporaryDirectory() as td:
            in_path = make_input(Path(td))
            return subprocess.run(
                [sys.executable, str(script), str(in_path), "--json", *extra_args],
                capture_output=True, text=True,
            )

    def test_corrupt_image_no_traceback(self):
        proc = self._run_safezone_cli([], lambda td: (td / "x.png").write_bytes(b"not an image") or td / "x.png")
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("error", json.loads(proc.stdout))

    def test_missing_zones_file_no_traceback(self):
        def make(td):
            p = td / "ok.css"
            p.write_text(".a { top: 10px; }", encoding="utf-8")
            return p
        proc = self._run_safezone_cli(["--zones", "/nonexistent/hud-zones.json"], make)
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("error", json.loads(proc.stdout))


class TestRetentionSilenceFixAndDecodeChecks(unittest.TestCase):
    """Regression (M3 + M5b): repair threshold matches findings; decode errors surface."""

    SILENCE_STDERR = (
        "[silencedetect @ 0x1] silence_start: 5.000\n"
        "[silencedetect @ 0x1] silence_end: 6.500 | silence_duration: 1.500\n"
        "[Parsed_ebur128_1 @ 0x2] Summary:\n  Integrated loudness:\n    I:         -14.0 LUFS\n"
        "  True peak:\n    Peak:       -2.0 dBFS\n"
    )

    def _audit(self, audio_rc=0, video_rc=0):
        probe_out = json.dumps({
            "format": {"duration": "20.0"},
            "streams": [
                {"codec_type": "video", "width": 1080, "height": 1920},
                {"codec_type": "audio"},
            ],
        })

        def fake_run(cmd, capture_output=False, text=False):
            if "-show_format" in cmd:  # ffprobe invocation (which() is mocked to one path)
                return subprocess.CompletedProcess(cmd, 0, stdout=probe_out, stderr="")
            if "-vn" in cmd:
                return subprocess.CompletedProcess(cmd, audio_rc, stdout="", stderr=self.SILENCE_STDERR)
            return subprocess.CompletedProcess(cmd, video_rc, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as td:
            video = Path(td) / "clip.mp4"
            video.write_bytes(b"fake")
            with mock.patch.object(audit_retention.shutil, "which", return_value="/usr/bin/ffmpeg"), \
                 mock.patch.object(audit_retention.subprocess, "run", side_effect=fake_run):
                return audit_retention.audit_video(video)

    def test_silence_fix_uses_finding_threshold(self):
        rep = self._audit()
        self.assertIsNotNone(rep["ffmpeg_silence_fix"])
        self.assertIn("stop_duration=0.65", rep["ffmpeg_silence_fix"])
        self.assertNotIn("stop_duration=0.35", rep["ffmpeg_silence_fix"])
        self.assertIn("mid-video-dead-air", [f["rule"] for f in rep["findings"]])

    def test_audio_decode_failure_is_a_finding(self):
        rep = self._audit(audio_rc=1)
        self.assertIn("audio-decode-failed", [f["rule"] for f in rep["findings"]])

    def test_video_decode_failure_is_a_finding_without_fake_stagnation(self):
        rep = self._audit(video_rc=1)
        rules = [f["rule"] for f in rep["findings"]]
        self.assertIn("video-decode-failed", rules)
        self.assertNotIn("visual-stagnation", rules)


class TestSafeZoneNegativeOffsets(unittest.TestCase):
    """Regression (v1.3.2 item 1): negative offsets push elements INTO the
    HUD zones; the linter must measure them instead of skipping them."""

    def _report(self, name: str, text: str):
        zones = check_safezone.load_hud_zones()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / name
            p.write_text(text, encoding="utf-8")
            return check_safezone.analyze_code_file(p, zones)

    def test_negative_tailwind_offsets_flagged(self):
        rep = self._report(
            "Neg.tsx",
            '<div className="-bottom-4">A</div>\n'
            '<div className="-top-8">B</div>\n',
        )
        by_zone = {f["zone"]: f for f in rep["findings"]}
        # -bottom-4 = -16px: past the bottom edge, under the 349px CRITICAL cut.
        self.assertEqual(by_zone["bottom_hud_zone"]["severity"], "CRITICAL")
        # -top-8 = -32px: inside the top HUD zone.
        self.assertEqual(by_zone["top_hud_zone"]["severity"], "HIGH")

    def test_negative_css_offsets_flagged(self):
        rep = self._report("neg.css", ".a { bottom: -20px; }\n.b { left: -5%; }\n")
        by_zone = {f["zone"]: f for f in rep["findings"]}
        self.assertEqual(by_zone["bottom_hud_zone"]["severity"], "CRITICAL")
        self.assertEqual(by_zone["left_hud_zone"]["severity"], "HIGH")

    def test_negative_fraction_and_arbitrary_offsets_flagged(self):
        """Regression (v1.3.3 item 3): the negative fractional (-bottom-1/4)
        and arbitrary-value (-bottom-[20px], bottom-[-20px]) branches were
        verified by hand but had no explicit suite coverage."""
        rep = self._report(
            "NegForms.tsx",
            '<div className="-bottom-1/4">A</div>\n'
            '<div className="-bottom-[20px]">B</div>\n'
            '<div className="bottom-[-20px]">C</div>\n',
        )
        bottom = [f for f in rep["findings"] if f["zone"] == "bottom_hud_zone"]
        self.assertEqual(len(bottom), 3, f"Findings: {rep['findings']}")
        self.assertTrue(all(f["severity"] == "CRITICAL" for f in bottom))

    def test_negative_non_positional_utilities_not_flagged(self):
        """Negative margins and translate utilities are not positional offsets."""
        rep = self._report(
            "Safe.tsx",
            '<div className="-mt-4 -mb-2 -translate-x-1/2 -translate-y-1/2">Ok</div>\n',
        )
        self.assertEqual(rep["findings"], [], f"False positives: {rep['findings']}")
        rep_css = self._report("safe.css", ".a { margin-bottom: -20px; margin-top: -8px; }\n")
        self.assertEqual(rep_css["findings"], [], f"False positives: {rep_css['findings']}")


class TestEmptyScriptScoring(unittest.TestCase):
    """Regression (v1.3.2 item 2): empty scripts score 0 with a CRITICAL
    finding in retention-drop-forensics, matching caption-readability-lint."""

    def _pacing(self, name: str, content: str):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / name
            p.write_text(content, encoding="utf-8")
            return audit_retention.audit_script_pacing(p)

    def test_empty_srt_scores_zero_critical(self):
        rep = self._pacing("empty.srt", "")
        self.assertEqual(rep["score"], 0)
        self.assertEqual(rep["findings"][0]["rule"], "empty-captions")
        self.assertEqual(rep["findings"][0]["severity"], "CRITICAL")

    def test_empty_whisper_json_scores_zero_critical(self):
        rep = self._pacing("empty.json", '{"segments": []}')
        self.assertEqual(rep["score"], 0)
        self.assertEqual(rep["findings"][0]["rule"], "empty-captions")
        self.assertEqual(rep["findings"][0]["severity"], "CRITICAL")

    def test_empty_txt_scores_zero_critical(self):
        rep = self._pacing("empty.txt", "")
        self.assertEqual(rep["score"], 0)
        self.assertEqual(rep["findings"][0]["rule"], "empty-script")
        self.assertEqual(rep["findings"][0]["severity"], "CRITICAL")

    def test_whitespace_only_txt_scores_zero_critical(self):
        rep = self._pacing("blank.txt", "   \n\n  \n")
        self.assertEqual(rep["score"], 0)
        self.assertEqual(rep["findings"][0]["rule"], "empty-script")
        self.assertEqual(rep["findings"][0]["severity"], "CRITICAL")

    def test_empty_captions_schema_matches_other_paths(self):
        """Regression (v1.3.3 item 4a): the empty-subtitle early return used
        mode "script-<suffix>" and omitted the finding timestamp, unlike the
        empty-txt and non-empty paths (mode "script", timestamp present)."""
        rep = self._pacing("empty.srt", "")
        self.assertEqual(rep["mode"], "script")
        self.assertEqual(rep["findings"][0]["timestamp"], "full script")

    def test_whisper_empty_text_segments_count_as_empty(self):
        """Regression (v1.3.3 item 4c): parse_whisper_cues kept segments
        whose text was empty, so a Whisper JSON of only blank segments
        slipped past empty-captions (lint_captions skips them)."""
        payload = {"segments": [
            {"start": 0.0, "end": 1.0, "text": ""},
            {"start": 1.0, "end": 2.0, "text": "   "},
        ]}
        rep = self._pacing("blank.json", json.dumps(payload))
        self.assertEqual(rep["score"], 0)
        self.assertEqual(rep["findings"][0]["rule"], "empty-captions")
        self.assertEqual(rep["findings"][0]["severity"], "CRITICAL")

    def test_cli_usage_hint_lists_all_script_formats(self):
        """Regression (v1.3.3 item 4b): the no-argument usage error still
        advertised only .srt/.txt after .ass/.json support landed."""
        script = ROOT / "skills/retention-drop-forensics/scripts/audit_retention.py"
        proc = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("file.srt/.ass/.json/.txt", proc.stderr)


class TestLoopEmptyScriptScoring(unittest.TestCase):
    """Regression (v1.3.3 item 2): an empty script scored 17/20 MEDIUM
    (short-script) in seamless-loop-engineer while the other pillars score
    empty input 0 CRITICAL; standalone loop runs must match."""

    def _report(self, name: str, content: str):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / name
            p.write_text(content, encoding="utf-8")
            return check_loop.build_loop_report(script_path=p)

    def test_empty_txt_scores_zero_critical(self):
        rep = self._report("empty.txt", "")
        self.assertEqual(rep["score"], 0)
        self.assertEqual(rep["findings"][0]["rule"], "empty-script")
        self.assertEqual(rep["findings"][0]["severity"], "CRITICAL")

    def test_empty_srt_scores_zero_critical(self):
        rep = self._report("empty.srt", "")
        self.assertEqual(rep["score"], 0)
        self.assertEqual(rep["findings"][0]["rule"], "empty-captions")
        self.assertEqual(rep["findings"][0]["severity"], "CRITICAL")

    def test_empty_whisper_json_scores_zero_critical(self):
        rep = self._report("empty.json", '{"segments": []}')
        self.assertEqual(rep["score"], 0)
        self.assertEqual(rep["findings"][0]["rule"], "empty-captions")
        self.assertEqual(rep["findings"][0]["severity"], "CRITICAL")

    def test_single_line_script_still_medium_not_zero(self):
        """Only a truly empty file is a hard failure; a one-line script
        keeps the existing MEDIUM short-script behaviour (17/20)."""
        rep = self._report("one.txt", "Only one lonely line\n")
        self.assertEqual(rep["score"], 17)
        self.assertEqual(rep["findings"][0]["rule"], "short-script")
        self.assertEqual(rep["findings"][0]["severity"], "MEDIUM")


class TestJsonFileNotFoundConsistency(unittest.TestCase):
    """Regression (v1.3.2 item 3): every sub-CLI emits a structured JSON
    error report for a missing input file when --json is passed
    (exit code 2, no traceback), matching check_safezone.py."""

    def _run_missing(self, script_rel: str, args_template: list[str]):
        script = ROOT / script_rel
        with tempfile.TemporaryDirectory() as td:
            missing = str(Path(td) / "nope.srt")
            cmd = [sys.executable, str(script)] + [a.replace("{MISSING}", missing) for a in args_template] + ["--json"]
            return subprocess.run(cmd, capture_output=True, text=True)

    def _assert_json_error(self, proc):
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("error", json.loads(proc.stdout))

    def test_lint_captions_missing_file_json(self):
        proc = self._run_missing(
            "skills/caption-readability-lint/scripts/lint_captions.py", ["{MISSING}"])
        self._assert_json_error(proc)

    def test_audit_retention_missing_script_json(self):
        proc = self._run_missing(
            "skills/retention-drop-forensics/scripts/audit_retention.py", ["--script", "{MISSING}"])
        self._assert_json_error(proc)

    def test_check_loop_missing_script_json(self):
        proc = self._run_missing(
            "skills/seamless-loop-engineer/scripts/check_loop.py", ["--script", "{MISSING}"])
        self._assert_json_error(proc)


class TestLoopAudioDecodeReturncode(unittest.TestCase):
    """Regression (v1.3.2 item 4): a non-zero FFmpeg exit code means the
    audio decode failed even when partial PCM bytes were produced; the old
    byte-count-only check missed that case."""

    TONE_PCM = b"\xff\x3f" * 16000  # 1s of loud mono PCM: no silence, plenty of bytes

    def _seam(self, head_rc: int):
        probe_out = json.dumps({
            "format": {"duration": "10.0"},
            "streams": [{"codec_type": "video"}, {"codec_type": "audio"}],
        })

        def fake_run(cmd, capture_output=False, text=False):
            if "-show_format" in cmd:  # ffprobe invocation
                return subprocess.CompletedProcess(cmd, 0, stdout=probe_out, stderr="")
            if "rawvideo" in cmd:  # seam frame extracts
                return subprocess.CompletedProcess(cmd, 0, stdout=b"\x80" * 12288, stderr=b"")
            if "-sseof" in cmd:  # tail audio extract
                return subprocess.CompletedProcess(cmd, 0, stdout=self.TONE_PCM, stderr=b"")
            # head audio extract: full-length output, caller-chosen exit code
            return subprocess.CompletedProcess(cmd, head_rc, stdout=self.TONE_PCM, stderr=b"")

        with tempfile.TemporaryDirectory() as td:
            video = Path(td) / "clip.mp4"
            video.write_bytes(b"fake")
            with mock.patch.object(check_loop.shutil, "which", return_value="/usr/bin/ffmpeg"), \
                 mock.patch.object(check_loop.subprocess, "run", side_effect=fake_run):
                return check_loop.audit_video_seam(video)

    def test_failed_head_decode_flagged_despite_full_output(self):
        rep = self._seam(head_rc=1)
        self.assertIn("audio-decode-failed", [f["rule"] for f in rep["findings"]])

    def test_clean_decode_not_flagged(self):
        rep = self._seam(head_rc=0)
        self.assertEqual(rep["findings"], [])


class TestLeftEdgeDensityDenominator(unittest.TestCase):
    """Regression (v1.3.2 item 5): the left_edge zone is ~15px wide at
    analysis scale vs the 24px sampling block; dividing by the full block
    area under-reported its density by ~1.6x and missed collisions."""

    def _stripe_report(self, stripes, sensitivity):
        if not check_safezone.HAS_PIL:
            self.skipTest("Pillow not installed")
        from PIL import Image, ImageDraw
        zones = check_safezone.load_hud_zones()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "leftedge.png"
            img = Image.new("RGB", (1080, 1920), (255, 255, 255))
            draw = ImageDraw.Draw(img)
            for x1, x2 in stripes:
                draw.rectangle([x1, 0, x2, 1919], fill=(0, 0, 0))
            img.save(p)
            return check_safezone.analyze_image_pil(p, zones, sensitivity=sensitivity)

    def test_left_edge_activity_detected(self):
        # High-contrast vertical stripes confined to the left strip
        # (strip is 0..60px at full res); the rest of the frame is flat.
        rep = self._stripe_report([(0, 15), (32, 47)], "high")
        self.assertIn("left_hud_zone", {f["zone"] for f in rep["findings"]})

    def test_left_edge_density_value_locks_denominator_fix(self):
        """Regression lock (v1.3.3 item 1): merely detecting the finding did
        NOT lock the denominator fix — under the old bw*bh denominator this
        fixture still produced a finding, just at density 0.25 instead of
        0.40. Asserting the density value itself fails if the denominator
        ever reverts to bw*bh (verified by a local revert experiment)."""
        rep = self._stripe_report([(0, 15), (32, 47)], "high")
        left = next(f for f in rep["findings"] if f["zone"] == "left_hud_zone")
        self.assertGreaterEqual(left["peak_edge_density"], 0.30)

    def test_single_stripe_medium_sensitivity_density(self):
        """A single stripe at medium sensitivity: fixed denominator reports
        ~0.27 peak density; the old bw*bh denominator reported ~0.17."""
        rep = self._stripe_report([(16, 31)], "medium")
        left = next(f for f in rep["findings"] if f["zone"] == "left_hud_zone")
        self.assertGreaterEqual(left["peak_edge_density"], 0.25)


class TestLoopSkipsAudioExtractionWithoutAudioTrack(unittest.TestCase):
    """Regression (v1.3.3 item 5): the head/tail PCM extraction ran even
    when the video had no audio stream, and its output was discarded."""

    def test_no_audio_extraction_when_no_audio_stream(self):
        probe_out = json.dumps({
            "format": {"duration": "10.0"},
            "streams": [{"codec_type": "video"}],
        })
        calls = []

        def fake_run(cmd, capture_output=False, text=False):
            calls.append(cmd)
            if "-show_format" in cmd:  # ffprobe invocation
                return subprocess.CompletedProcess(cmd, 0, stdout=probe_out, stderr="")
            # seam frame extracts return a full 64x64 RGB24 frame
            return subprocess.CompletedProcess(cmd, 0, stdout=b"\x80" * 12288, stderr=b"")

        with tempfile.TemporaryDirectory() as td:
            video = Path(td) / "silent.mp4"
            video.write_bytes(b"fake")
            with mock.patch.object(check_loop.shutil, "which", return_value="/usr/bin/ffmpeg"), \
                 mock.patch.object(check_loop.subprocess, "run", side_effect=fake_run):
                rep = check_loop.audit_video_seam(video)

        self.assertIn("no-audio-track", [f["rule"] for f in rep["findings"]])
        self.assertFalse(
            any("s16le" in cmd for cmd in calls),
            f"PCM audio extraction ran for a silent video: {calls}",
        )


class TestSvgNegativeCoordinates(unittest.TestCase):
    """Regression (v1.3.3 item 6): SVG <text> coordinates are signed, but
    the unsigned regex silently ignored negative values like y="-20"."""

    def test_negative_svg_text_coordinates_flagged(self):
        zones = check_safezone.load_hud_zones()
        svg = '<svg viewBox="0 0 360 640"><text x="-20" y="-20">Off</text></svg>'
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "neg.svg"
            p.write_text(svg, encoding="utf-8")
            rep = check_safezone.analyze_code_file(p, zones)
        by_zone = {f["zone"]: f for f in rep["findings"]}
        self.assertEqual(by_zone["top_hud_zone"]["severity"], "HIGH")
        self.assertEqual(by_zone["left_hud_zone"]["severity"], "HIGH")


if __name__ == "__main__":
    unittest.main()
