#!/usr/bin/env python3
"""
shortform-safezone-lint (v1.3.3): Audits 9:16 images, videos (via ffmpeg),
and Remotion/Tailwind/HTML/CSS/SVG templates for UI overlay collisions across
Instagram Reels, YouTube Shorts, and TikTok.

- Visual mode uses a lightweight local edge-and-contrast heuristic (not OCR).
- Code mode evaluates px, %, rem, em, vh, vw, Tailwind classes, and SVG text
  coordinates scaled dynamically to the template's declared canvas dimensions.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from PIL import Image, ImageDraw
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
CODE_EXTS = {".tsx", ".jsx", ".ts", ".js", ".html", ".css", ".svg", ".vue", ".svelte"}

DEFAULT_ZONES_PATH = Path(__file__).resolve().parent.parent / "references" / "hud-zones.json"

SENSITIVITY_PRESETS = {
    "low":    {"grad_thresh": 95, "peak_warn": 0.24, "peak_crit": 0.34, "contrast_min": 125},
    "medium": {"grad_thresh": 75, "peak_warn": 0.16, "peak_crit": 0.25, "contrast_min": 100},
    "high":   {"grad_thresh": 58, "peak_warn": 0.12, "peak_crit": 0.20, "contrast_min": 80},
}


def load_hud_zones(path: Path = DEFAULT_ZONES_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


_FULL_BLEED_PROPS = ("top", "right", "bottom", "left")


def _css_prop_is_zero(chunk: str, prop: str) -> bool:
    """True when `prop: 0` (any zero-valued length: 0, 0px, 0%, 0.0rem, ...) is declared."""
    return re.search(
        rf"(?<![\w-]){prop}\s*:\s*['\"]?0+(?:\.0+)?\s*(?:px|%|rem|em|vh|vw)?['\"]?(?=[;\s,'\"}}]|$)",
        chunk,
    ) is not None


def _is_full_bleed_chunk(chunk: str) -> bool:
    """
    True when a code chunk positions an element over the ENTIRE frame:
    position absolute/fixed plus all four edges pinned to 0 (CSS declarations,
    a CSS `inset: 0`, or Tailwind `absolute top-0 right-0 bottom-0 left-0` /
    `inset-0`). Such an element is a full-frame background layer by design, so
    its zero offsets are not HUD collisions on any single side.
    """
    has_abs_position = (
        re.search(r"(?<![\w-])position\s*:\s*['\"]?(?:absolute|fixed)\b", chunk) is not None
        or re.search(r"(?<![\w-])(?:absolute|fixed)(?![\w-])", chunk) is not None
    )
    if not has_abs_position:
        return False
    if all(_css_prop_is_zero(chunk, prop) for prop in _FULL_BLEED_PROPS):
        return True
    if re.search(r"(?<![\w-])inset\s*:\s*['\"]?0+(?:\.0+)?\s*(?:px|%)?['\"]?(?=[;\s,'\"}]|$)", chunk):
        return True
    if re.search(r"(?<![\w-])inset-0(?![\w-])", chunk):
        return True
    return all(
        re.search(rf"(?<![\w-])-?{prop}-0(?![\w-])", chunk) is not None
        for prop in _FULL_BLEED_PROPS
    )


def find_full_bleed_lines(text: str, lines: list[str]) -> set[int]:
    """1-indexed line numbers that belong to a full-bleed (full-frame) element."""
    exempt: set[int] = set()
    # Whole rule blocks: .bg { position: absolute; top: 0; ... } possibly multi-line,
    # including JSX style objects {{ position: 'absolute', top: 0, ... }}.
    for m in re.finditer(r"\{[^{}]*\}", text, re.DOTALL):
        if _is_full_bleed_chunk(m.group(0)):
            first = text.count("\n", 0, m.start()) + 1
            last = text.count("\n", 0, m.end()) + 1
            exempt.update(range(first, last + 1))
    # Single-line declarations / class lists outside any captured block.
    for i, line in enumerate(lines, start=1):
        if i not in exempt and _is_full_bleed_chunk(line):
            exempt.add(i)
    return exempt


def parse_canvas_arg(canvas_str: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", canvas_str)
    if not m:
        raise ValueError(f"Invalid --canvas format '{canvas_str}'. Expected WxH (e.g., 1080x1920).")
    w, h = int(m.group(1)), int(m.group(2))
    if w <= 0 or h <= 0:
        raise ValueError("Canvas width and height must be positive integers.")
    return w, h


def detect_template_canvas(text: str) -> tuple[int, int] | None:
    """Attempt to infer vertical canvas width & height declared in SVG/React/CSS template code."""
    # 1. SVG viewBox="0 0 W H"
    m_vb = re.search(r'viewBox\s*=\s*["\']\s*0\s+0\s+(\d+)\s+(\d+)\s*["\']', text)
    if m_vb:
        w, h = int(m_vb.group(1)), int(m_vb.group(2))
        if w >= 200 and h >= 300 and h > w:
            return w, h

    # 2. Inline React style or Remotion Composition: width: 1080, height: 1920 or width={540} height={960}
    m_pair = re.search(
        r'\bwidth\s*(?::|=)\s*[{("\']?(\d+)(?:px)?[})"\']?[^;\n]{0,60}?\bheight\s*(?::|=)\s*[{("\']?(\d+)(?:px)?[})"\']?',
        text,
        re.DOTALL,
    )
    if m_pair:
        w, h = int(m_pair.group(1)), int(m_pair.group(2))
        if w >= 200 and h >= 300 and h > w:
            return w, h

    return None


def parse_css_length_to_px(
    raw_val: str,
    axis_px: int,
    canvas_w: int,
    canvas_h: int,
    root_font_size: float = 16.0,
) -> float | None:
    """
    Convert a CSS length token (px, bare number, %, rem, em, vh, vw) to pixels
    relative to the given axis and canvas dimensions.
    Returns None for unsupported or unknown units so they are never misread as px.
    """
    token = raw_val.strip().strip("'\"")
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*([a-zA-Z%]*)", token)
    if not m:
        return None

    num = float(m.group(1))
    unit = m.group(2).lower()

    if unit in ("", "px"):
        return num
    if unit == "%":
        return (num / 100.0) * axis_px
    if unit in ("rem", "em"):
        return num * root_font_size
    if unit == "vh":
        return (num / 100.0) * canvas_h
    if unit == "vw":
        return (num / 100.0) * canvas_w
    return None


def analyze_image_pil(
    img_path: Path,
    zones: dict,
    overlay_out: Path | None = None,
    sensitivity: str = "medium",
) -> dict:
    preset = SENSITIVITY_PRESETS.get(sensitivity, SENSITIVITY_PRESETS["medium"])
    img = Image.open(img_path).convert("RGB")
    w, h = img.size
    findings = []

    ratio = w / h if h else 0
    if abs(ratio - (9 / 16)) > 0.05:
        findings.append({
            "severity": "HIGH",
            "platform": "Reels / Shorts / TikTok",
            "zone": "aspect_ratio",
            "detail": f"Canvas is {w}x{h} (ratio {ratio:.2f}), not standard 9:16 vertical (0.56). Platforms may crop or letterbox.",
            "fix": "Render or export at 9:16 vertical aspect ratio (e.g., 1080x1920)."
        })

    sw, sh = 270, 480
    gray = img.convert("L").resize((sw, sh))
    px = gray.load()

    grad_thresh = preset["grad_thresh"]
    edges = [[0] * sw for _ in range(sh)]
    for y in range(1, sh - 1):
        for x in range(1, sw - 1):
            gx = abs(px[x + 1, y] - px[x - 1, y])
            gy = abs(px[x, y + 1] - px[x, y - 1])
            if gx + gy >= grad_thresh:
                edges[y][x] = 1

    sb = zones["universal_safe_box"]
    sx1, sy1 = int(sb["x1"] * sw), int(sb["y1"] * sh)
    sx2, sy2 = int(sb["x2"] * sw), int(sb["y2"] * sh)
    safe_area_px = max(1, (sx2 - sx1) * (sy2 - sy1))
    safe_edges = sum(edges[y][x] for y in range(sy1, sy2) for x in range(sx1, sx2))
    safe_density = safe_edges / safe_area_px

    grouped_hits: dict[str, dict] = {}
    colliding_boxes = []

    bw, bh = 24, 16
    for _, plat_data in zones["platforms"].items():
        for dz in plat_data["danger_zones"]:
            x1, y1 = int(dz["x1"] * sw), int(dz["y1"] * sh)
            x2, y2 = int(dz["x2"] * sw), int(dz["y2"] * sh)

            best_block_density = 0.0
            best_block_contrast = 0

            for by in range(y1, max(y1 + 1, y2 - bh + 1), 8):
                for bx in range(x1, max(x1 + 1, x2 - bw + 1), 8):
                    cnt = 0
                    lo, hi = 255, 0
                    for yy in range(by, min(y2, by + bh)):
                        for xx in range(bx, min(x2, bx + bw)):
                            cnt += edges[yy][xx]
                            v = px[xx, yy]
                            if v < lo:
                                lo = v
                            if v > hi:
                                hi = v
                    # Divide by the pixels actually counted, not bw * bh: blocks
                    # are clipped at zone edges, and narrow zones (left_edge is
                    # ~15px wide vs the 24px block) would otherwise under-report
                    # density by ~1.6x and miss real collisions.
                    block_area = max(1, (min(x2, bx + bw) - bx) * (min(y2, by + bh) - by))
                    bd = cnt / block_area
                    contrast = hi - lo
                    if contrast >= preset["contrast_min"] and bd > best_block_density:
                        best_block_density = bd
                        best_block_contrast = contrast

            effective_warn = preset["peak_warn"]
            effective_crit = preset["peak_crit"]
            if safe_density >= 0.18:
                effective_warn += 0.06
                effective_crit += 0.08

            if best_block_density >= effective_warn and best_block_contrast >= preset["contrast_min"]:
                zcat = dz["name"].split("_")[0]
                sev = "CRITICAL" if (zcat in ("bottom", "right") and best_block_density >= effective_crit) else "HIGH"
                colliding_boxes.append((dz["x1"], dz["y1"], dz["x2"], dz["y2"], plat_data["label"], zcat))

                entry = grouped_hits.setdefault(zcat, {
                    "severity": sev,
                    "platforms": [],
                    "zone": f"{zcat}_hud_zone",
                    "peak_edge_density": 0.0,
                    "peak_contrast": 0,
                })
                if plat_data["label"] not in entry["platforms"]:
                    entry["platforms"].append(plat_data["label"])
                if sev == "CRITICAL":
                    entry["severity"] = "CRITICAL"
                entry["peak_edge_density"] = max(entry["peak_edge_density"], round(best_block_density, 3))
                entry["peak_contrast"] = max(entry["peak_contrast"], int(best_block_contrast))

    safe_top_px = round(sb["y1"] * h)
    safe_bottom_px = round(sb["y2"] * h)
    safe_right_px = round(sb["x2"] * w)
    safe_left_px = round(sb["x1"] * w)
    min_bottom_margin_px = h - safe_bottom_px
    min_right_margin_px = w - safe_right_px

    for zcat, hit in grouped_hits.items():
        if zcat == "bottom":
            fix_msg = f"Move bottom text/CTA up so y <= {safe_bottom_px}px (bottom >= {min_bottom_margin_px}px / >= 28% on {w}x{h})."
        elif zcat == "right":
            fix_msg = f"Shift right-aligned elements left so x <= {safe_right_px}px (right margin >= {min_right_margin_px}px / >= 18.5%)."
        elif zcat == "left":
            fix_msg = f"Shift left-aligned elements right so x >= {safe_left_px}px (left margin >= {safe_left_px}px / >= 5.6% on {w}x{h})."
        else:
            fix_msg = f"Move top title/badge down so y >= {safe_top_px}px (top margin >= {safe_top_px}px / >= 14.5%)."

        plat_str = ", ".join(hit["platforms"])
        findings.append({
            "severity": hit["severity"],
            "platform": plat_str,
            "zone": hit["zone"],
            "peak_edge_density": hit["peak_edge_density"],
            "peak_contrast": hit["peak_contrast"],
            "detail": (
                f"High-contrast visual activity detected in `{zcat}` HUD zone affecting {plat_str} "
                f"(edge-contrast heuristic: density {hit['peak_edge_density']:.2f}, contrast {hit['peak_contrast']}/255). "
                "Verify whether this is foreground text/CTA or intentional background footage."
            ),
            "fix": fix_msg,
        })

    if overlay_out is not None:
        rgba = img.convert("RGBA")
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        for plat_data in zones["platforms"].values():
            for dz in plat_data["danger_zones"]:
                rect = [int(dz["x1"] * w), int(dz["y1"] * h), int(dz["x2"] * w), int(dz["y2"] * h)]
                draw.rectangle(rect, fill=(220, 38, 38, 38))

        for x1, y1, x2, y2, _, _ in colliding_boxes:
            rect = [int(x1 * w), int(y1 * h), int(x2 * w), int(y2 * h)]
            draw.rectangle(rect, outline=(255, 55, 55, 240), width=max(3, w // 180))

        safe_rect = [int(sb["x1"] * w), int(sb["y1"] * h), int(sb["x2"] * w), int(sb["y2"] * h)]
        draw.rectangle(safe_rect, outline=(34, 197, 94, 245), width=max(4, w // 150))

        def draw_tag(tx: int, ty: int, label: str, bg: tuple[int, int, int, int]):
            pad_x, pad_y = 10, 6
            tw = len(label) * 7 + pad_x * 2
            th = 22 + pad_y
            draw.rectangle([tx, ty, tx + tw, ty + th], fill=bg)
            draw.text((tx + pad_x, ty + pad_y), label, fill=(255, 255, 255, 255))

        draw_tag(safe_rect[0] + 12, safe_rect[1] + 12, "UNIVERSAL SAFE ZONE (REELS + SHORTS + TIKTOK)", (22, 163, 74, 230))
        if "top" in grouped_hits:
            draw_tag(24, 24, "HUD OVERLAP ALERT: TOP NAV / CAMERA", (220, 38, 38, 235))
        if "right" in grouped_hits:
            draw_tag(max(24, int(0.58 * w)), int(0.45 * h), "HUD OVERLAP ALERT: RIGHT RAIL", (220, 38, 38, 235))
        if "left" in grouped_hits:
            draw_tag(24, int(0.45 * h), "HUD OVERLAP ALERT: LEFT EDGE", (220, 38, 38, 235))
        if "bottom" in grouped_hits:
            draw_tag(24, int(0.74 * h), "HUD OVERLAP ALERT: BOTTOM CAPTION / AUDIO", (220, 38, 38, 235))

        composed = Image.alpha_composite(rgba, overlay).convert("RGB")
        overlay_out.parent.mkdir(parents=True, exist_ok=True)
        composed.save(overlay_out)

    penalties = {"CRITICAL": 9, "HIGH": 5, "MEDIUM": 2}
    score = max(0, 25 - sum(penalties.get(f["severity"], 2) for f in findings))

    return {
        "module": "shortform-safezone-lint",
        "mode": "image",
        "detection_method": "edge-contrast-heuristic",
        "hud_zones_verified": zones.get("last_verified", "unknown"),
        "input": str(img_path),
        "dimensions": f"{w}x{h}",
        "sensitivity": sensitivity,
        "safe_area_edge_density": round(safe_density, 4),
        "score": score,
        "max_score": 25,
        "overlay_saved": str(overlay_out) if overlay_out else None,
        "findings": findings,
    }


def analyze_video(
    video_path: Path,
    zones: dict,
    overlay_out: Path | None = None,
    samples: int = 7,
    sensitivity: str = "medium",
) -> dict:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        return {
            "module": "shortform-safezone-lint",
            "mode": "video",
            "input": str(video_path),
            "score": 0,
            "max_score": 25,
            "error": "ffmpeg and ffprobe are required to analyze video files. Install ffmpeg or pass a PNG frame / code file.",
            "findings": [],
        }
    if not HAS_PIL:
        return {
            "module": "shortform-safezone-lint",
            "mode": "video",
            "input": str(video_path),
            "score": 0,
            "max_score": 25,
            "error": "Pillow (`pip install Pillow`) is required for frame image analysis.",
            "findings": [],
        }

    probe = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
        capture_output=True, text=True,
    )
    try:
        duration = max(0.5, float(probe.stdout.strip()))
    except ValueError:
        duration = 5.0

    n = max(3, min(15, samples))
    start_t = min(0.5, duration * 0.08)
    end_t = max(start_t + 0.1, duration - min(0.8, duration * 0.08))
    if n == 1 or end_t <= start_t:
        sample_times = [round(duration * 0.5, 2)]
    else:
        step = (end_t - start_t) / (n - 1)
        sample_times = sorted({round(start_t + i * step, 2) for i in range(n)})

    frame_reports: list[dict] = []
    worst_report = None
    worst_score = None
    worst_frame = None
    all_colliding_timestamps: dict[str, list[float]] = {}

    with tempfile.TemporaryDirectory() as td:
        for idx, ts in enumerate(sample_times):
            frame_path = Path(td) / f"frame_{idx}.png"
            subprocess.run(
                [ffmpeg, "-y", "-ss", str(ts), "-i", str(video_path), "-frames:v", "1", "-q:v", "2", str(frame_path)],
                capture_output=True,
            )
            if not frame_path.exists():
                continue
            rep = analyze_image_pil(frame_path, zones, overlay_out=None, sensitivity=sensitivity)
            rep["sampled_at_s"] = ts
            frame_reports.append(rep)
            for f in rep["findings"]:
                all_colliding_timestamps.setdefault(f["zone"], []).append(ts)
            if worst_report is None or rep["score"] < worst_report["score"]:
                worst_report = rep
                worst_score = rep["score"]
                worst_frame = frame_path

        if worst_report is None:
            return {
                "module": "shortform-safezone-lint",
                "mode": "video",
                "input": str(video_path),
                "score": 0,
                "max_score": 25,
                "error": "Could not extract any frames from video.",
                "findings": [],
            }

        if overlay_out is not None and worst_frame is not None:
            analyze_image_pil(worst_frame, zones, overlay_out=overlay_out, sensitivity=sensitivity)
            worst_report["overlay_saved"] = str(overlay_out)

    # Aggregate across ALL sampled frames: collisions that only appear on a
    # non-worst frame (e.g. a bottom CTA in the final seconds) must stay in the
    # score and the findings list, not be silently dropped with their frame.
    merged_score, merged_findings = aggregate_frame_findings(frame_reports)
    worst_report["mode"] = "video"
    worst_report["input"] = str(video_path)
    worst_report["findings"] = merged_findings
    worst_report["score"] = merged_score
    worst_report["worst_frame"] = {
        "sampled_at_s": worst_report.get("sampled_at_s"),
        "score": worst_score,
    }
    worst_report["frames_sampled"] = len(frame_reports)
    worst_report["sampled_timestamps_s"] = sample_times
    worst_report["colliding_timestamps_by_zone"] = all_colliding_timestamps
    return worst_report


_SEVERITY_RANK = {"MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}


def aggregate_frame_findings(frame_reports: list[dict]) -> tuple[int, list[dict]]:
    """
    Merge per-frame image findings into one video-level result.

    Findings are grouped by zone: the merged entry keeps the highest severity
    seen on any frame, the union of affected platforms, the peak edge density
    and contrast, and every timestamp the zone collided at. The score applies
    the image-mode penalties (CRITICAL 9 / HIGH 5 / MEDIUM 2) to the merged
    findings, so no sampled collision is lost.
    """
    grouped: dict[str, dict] = {}
    for rep in frame_reports:
        ts = rep.get("sampled_at_s")
        for f in rep.get("findings", []):
            key = f.get("zone", "unknown_zone")
            entry = grouped.get(key)
            if entry is None:
                entry = dict(f)
                entry["timestamps_s"] = []
                grouped[key] = entry
            if _SEVERITY_RANK.get(f.get("severity"), 0) > _SEVERITY_RANK.get(entry.get("severity"), 0):
                entry["severity"] = f["severity"]
                entry["detail"] = f.get("detail", entry.get("detail", ""))
                entry["fix"] = f.get("fix", entry.get("fix", ""))
            platforms = [p.strip() for p in str(entry.get("platform", "")).split(",") if p.strip()]
            for p in str(f.get("platform", "")).split(","):
                p = p.strip()
                if p and p not in platforms:
                    platforms.append(p)
            entry["platform"] = ", ".join(platforms)
            if "peak_edge_density" in f:
                entry["peak_edge_density"] = max(entry.get("peak_edge_density", 0.0), f["peak_edge_density"])
            if "peak_contrast" in f:
                entry["peak_contrast"] = max(entry.get("peak_contrast", 0), f["peak_contrast"])
            if ts is not None and ts not in entry["timestamps_s"]:
                entry["timestamps_s"].append(ts)

    findings = list(grouped.values())
    penalties = {"CRITICAL": 9, "HIGH": 5, "MEDIUM": 2}
    score = max(0, 25 - sum(penalties.get(f.get("severity"), 2) for f in findings))
    return score, findings


def analyze_code_file(
    code_path: Path,
    zones: dict,
    canvas: tuple[int, int] | None = None,
    root_font_size: float = 16.0,
) -> dict:
    """
    Static CSS / Remotion / Tailwind / HTML / SVG coordinate collision audit.
    Automatically detects template canvas size (or uses --canvas WxH) and scales
    HUD safe boundaries proportionally. Supports px, %, rem, em, vh, vw, and Tailwind.
    """
    text = code_path.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()

    if canvas is not None:
        canvas_w, canvas_h = canvas
        canvas_source = "cli"
    else:
        detected = detect_template_canvas(text)
        if detected is not None:
            canvas_w, canvas_h = detected
            canvas_source = "auto-detected"
        else:
            ref = zones.get("reference_canvas", {"width": 1080, "height": 1920})
            canvas_w, canvas_h = int(ref["width"]), int(ref["height"])
            canvas_source = "default-reference"

    sb = zones["universal_safe_box"]
    safe_top_y = round(sb["y1"] * canvas_h)
    safe_bottom_y = round(sb["y2"] * canvas_h)
    safe_left_x = round(sb["x1"] * canvas_w)
    min_top_margin = safe_top_y                          # ~14.5% of height
    min_bottom_margin = canvas_h - safe_bottom_y         # ~28.0% of height
    min_right_margin = canvas_w - round(sb["x2"] * canvas_w)  # ~18.5% of width
    min_left_margin = safe_left_x                        # ~5.6% of width
    crit_bottom_cut = round(0.182 * canvas_h)            # ~350px on 1920h

    findings = []
    # Full-bleed background layers (position absolute/fixed with all four edges
    # at 0, or Tailwind `absolute inset-0` / `top-0 right-0 bottom-0 left-0`)
    # cover the whole frame by design; their zero offsets are not per-side
    # HUD collisions, so positional checks are skipped on those lines.
    full_bleed_lines = find_full_bleed_lines(text, lines)

    for i, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if stripped.startswith(("//", "/*", "*", "{/*", "<!--")):
            continue
        code_line = re.sub(r"(?<!:)//.*$", "", raw_line)
        code_line = re.sub(r"/\*.*?\*/", "", code_line)
        is_full_bleed = i in full_bleed_lines

        # 1. CSS / React style: bottom, top, right, left — captures full numeric+unit token cleanly.
        # The (?<![\w-]) lookbehind requires the WHOLE property name to match, so
        # `border-bottom`, `margin-bottom`, `padding-bottom`, `margin-top`, and
        # `padding-right` are never misread as `bottom` / `top` / `right`.
        for prop, axis_px, min_req, zname in ([] if is_full_bleed else [
            ("bottom", canvas_h, min_bottom_margin, "bottom_hud_zone"),
            ("top", canvas_h, min_top_margin, "top_hud_zone"),
            ("right", canvas_w, min_right_margin, "right_hud_zone"),
            ("left", canvas_w, min_left_margin, "left_hud_zone"),
        ]):
            # Match full token including any trailing unit characters so "40rem" is NEVER truncated to "40".
            # A leading "-" is part of the value: `bottom: -20px` pushes the element
            # INTO the HUD zone, so negative offsets must be measured, not skipped.
            for m_prop in re.finditer(rf"(?<![\w-]){prop}\s*:\s*(['\"]?-?\d+(?:\.\d+)?\s*[a-zA-Z%]*['\"]?)", code_line):
                raw_tok = m_prop.group(1).strip()
                px_val = parse_css_length_to_px(raw_tok, axis_px, canvas_w, canvas_h, root_font_size)
                if px_val is not None and px_val < min_req:
                    sev = "CRITICAL" if (prop == "bottom" and px_val < crit_bottom_cut) else "HIGH"
                    pct_req = round((min_req / axis_px) * 100, 1)
                    rec_px = min_req + max(10, round(0.01 * axis_px))
                    findings.append({
                        "severity": sev,
                        "platform": "Reels / Shorts / TikTok",
                        "zone": zname,
                        "line": i,
                        "detail": (
                            f"`{prop}: {raw_tok}` (~{px_val:.0f}px on {canvas_w}x{canvas_h}) enters the {prop} HUD zone "
                            f"(requires >= {min_req}px / {pct_req}%)."
                        ),
                        "snippet": raw_line.strip(),
                        "fix": f"Change to `{prop}: {rec_px}px` (or `{pct_req + 1:.0f}%` / `{rec_px / root_font_size:.1f}rem`).",
                    })

        # 2. Tailwind CSS positional classes: bottom-10, bottom-[40rem], bottom-[180px],
        # bottom-[12%], top-8, right-4, left-2, and fractional classes top-1/2,
        # bottom-1/3, right-1/4 (a fraction of the corresponding canvas axis).
        # Padding utilities (pb-*, pt-*, pr-*, pl-*) describe inner spacing, not
        # element position, so they are intentionally NOT flagged as HUD collisions.
        # The (?<![\w-]) lookbehind (same guard as the CSS check above) keeps
        # compound class names such as `border-bottom-2` or `card-top-4` from
        # being misread as the positional utilities `bottom-2` / `top-4`:
        # \b alone matches right after a hyphen, because `-` is a non-word char.
        # The fraction alternative must come before the plain number, and the
        # trailing lookahead must also exclude "/", otherwise `top-1/2` is
        # truncated to `top-1` (4px) and standard centering layouts are
        # false-flagged as HUD collisions.
        # The optional leading "-" is Tailwind's negative utility prefix
        # (`-bottom-4` = bottom: -16px): the element is pushed INTO the HUD
        # zone, so the value is negated before comparison. The lookbehind sits
        # before the "-", so compound names (`border-bottom-2`) and negative
        # non-positional utilities (`-mt-4`, `-translate-x-1/2`) never match.
        tw_iter = () if is_full_bleed else re.finditer(r"(?<![\w-])(-)?(bottom|top|right|left)-(\[[^\]]+\]|\d+/\d+|\d+(?:\.\d+)?)(?![\w/-])", code_line)
        for tw_match in tw_iter:
            neg_sign, prefix, val_token = tw_match.group(1), tw_match.group(2), tw_match.group(3)
            prop = prefix
            axis_px = canvas_w if prop in ("right", "left") else canvas_h
            min_req = {"bottom": min_bottom_margin, "top": min_top_margin, "right": min_right_margin, "left": min_left_margin}[prop]

            if val_token.startswith("[") and val_token.endswith("]"):
                inner = val_token[1:-1]
                px_val = parse_css_length_to_px(inner, axis_px, canvas_w, canvas_h, root_font_size)
            elif "/" in val_token:
                # Fractional class: position is (num / den) of the axis length,
                # e.g. top-1/2 = 50% of canvas height, bottom-1/4 = 25% of height.
                try:
                    num_s, den_s = val_token.split("/", 1)
                    den = float(den_s)
                    px_val = (float(num_s) / den) * axis_px if den else None
                except ValueError:
                    px_val = None
            else:
                try:
                    # Standard Tailwind spacing scale: 1 unit = 0.25rem = root_font_size / 4
                    px_val = float(val_token) * (root_font_size / 4.0)
                except ValueError:
                    px_val = None

            if px_val is not None and neg_sign:
                px_val = -px_val

            if px_val is not None and px_val < min_req:
                sev = "CRITICAL" if (prop == "bottom" and px_val < crit_bottom_cut) else "HIGH"
                rec_px = min_req + max(10, round(0.01 * axis_px))
                findings.append({
                    "severity": sev,
                    "platform": "Reels / Shorts / TikTok",
                    "zone": f"{prop}_hud_zone",
                    "line": i,
                    "detail": (
                        f"Tailwind class `{neg_sign or ''}{prefix}-{val_token}` (~{px_val:.0f}px on {canvas_w}x{canvas_h} canvas) "
                        f"enters the {prop} HUD zone (requires >= {min_req}px)."
                    ),
                    "snippet": raw_line.strip(),
                    "fix": f"Use `{prefix}-[{rec_px}px]` (or percentage `{prefix}-[{round((min_req / axis_px) * 100) + 1}%]`).",
                })

        # 3. SVG <text y="..."> scaled to detected canvas height (finditer handles minified single-line SVGs)
        for m_svg_y in re.finditer(r'<text[^>]*\by=["\'](-?\d+(?:\.\d+)?)["\']', code_line):
            val = float(m_svg_y.group(1))
            if val > safe_bottom_y:
                findings.append({
                    "severity": "CRITICAL",
                    "platform": "Reels / Shorts / TikTok",
                    "zone": "bottom_hud_zone",
                    "line": i,
                    "detail": f"SVG `<text y=\"{val:g}\">` exceeds universal safe bottom ({safe_bottom_y}px on {canvas_w}x{canvas_h}).",
                    "snippet": raw_line.strip(),
                    "fix": f"Move SVG text to `y=\"{max(0, safe_bottom_y - round(0.02 * canvas_h))}\"` or higher.",
                })
            elif val < safe_top_y:
                findings.append({
                    "severity": "HIGH",
                    "platform": "Reels / Shorts / TikTok",
                    "zone": "top_hud_zone",
                    "line": i,
                    "detail": f"SVG `<text y=\"{val:g}\">` is inside top HUD zone (< {safe_top_y}px on {canvas_w}x{canvas_h}).",
                    "snippet": raw_line.strip(),
                    "fix": f"Move SVG text to `y=\"{safe_top_y + round(0.02 * canvas_h)}\"` or lower.",
                })

        # 4. SVG <text x="..."> against the documented left safe-zone margin
        for m_svg_x in re.finditer(r'<text[^>]*\bx=["\'](-?\d+(?:\.\d+)?)["\']', code_line):
            val = float(m_svg_x.group(1))
            if val < safe_left_x:
                findings.append({
                    "severity": "HIGH",
                    "platform": "Reels / Shorts / TikTok",
                    "zone": "left_hud_zone",
                    "line": i,
                    "detail": f"SVG `<text x=\"{val:g}\">` is inside the left HUD zone (< {safe_left_x}px on {canvas_w}x{canvas_h}).",
                    "snippet": raw_line.strip(),
                    "fix": f"Move SVG text to `x=\"{safe_left_x + round(0.02 * canvas_w)}\"` or further right.",
                })

    zone_penalties: dict[str, int] = {}
    sev_pts = {"CRITICAL": 9, "HIGH": 5, "MEDIUM": 2}
    for f in findings:
        z = f["zone"]
        zone_penalties[z] = min(10, zone_penalties.get(z, 0) + sev_pts.get(f["severity"], 2))
    score = max(0, 25 - sum(zone_penalties.values()))

    return {
        "module": "shortform-safezone-lint",
        "mode": "code",
        "canvas": f"{canvas_w}x{canvas_h}",
        "canvas_source": canvas_source,
        "root_font_size_px": root_font_size,
        "hud_zones_verified": zones.get("last_verified", "unknown"),
        "input": str(code_path),
        "score": score,
        "max_score": 25,
        "findings": findings,
    }


def main():
    parser = argparse.ArgumentParser(description="Audit 9:16 images, videos, or template code for Reels/Shorts/TikTok UI collisions.")
    parser.add_argument("input", help="Path to .png/.jpg image, .mp4/.mov video, or .tsx/.css/.html/.svg file")
    parser.add_argument("--overlay", metavar="OUT_PNG", help="Export annotated red/green HUD collision overlay PNG (image/video mode)")
    parser.add_argument("--samples", type=int, default=7, help="Number of timestamps to sample in video mode (default: 7)")
    parser.add_argument("--sensitivity", choices=["low", "medium", "high"], default="medium", help="Visual edge-contrast sensitivity (default: medium)")
    parser.add_argument("--canvas", help="Override template canvas dimensions in code mode, e.g., 1080x1920 or 540x960")
    parser.add_argument("--root-font-size", type=float, default=16.0, help="Root font size in px for rem/em conversion (default: 16)")
    parser.add_argument("--zones", default=str(DEFAULT_ZONES_PATH), help="Path to hud-zones.json")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    def fail(message: str):
        """Exit with code 2, emitting a JSON error report when --json was requested."""
        if args.json:
            print(json.dumps({
                "module": "shortform-safezone-lint",
                "score": 0,
                "max_score": 25,
                "error": message,
                "findings": [],
            }, indent=2))
        else:
            print(f"Error: {message}", file=sys.stderr)
        sys.exit(2)

    in_path = Path(args.input)
    if not in_path.exists():
        fail(f"File not found: {in_path}")

    try:
        zones = load_hud_zones(Path(args.zones))
    except (OSError, ValueError) as exc:
        fail(f"Could not load HUD zones file '{args.zones}': {exc}")
    ext = in_path.suffix.lower()
    overlay_out = Path(args.overlay) if args.overlay else None

    if ext in IMAGE_EXTS:
        if not HAS_PIL:
            fail("Pillow is required for image mode (`pip install Pillow`).")
        try:
            report = analyze_image_pil(in_path, zones, overlay_out=overlay_out, sensitivity=args.sensitivity)
        except (OSError, ValueError) as exc:
            fail(f"Could not read image '{in_path}': {exc}")
    elif ext in VIDEO_EXTS:
        report = analyze_video(in_path, zones, overlay_out=overlay_out, samples=args.samples, sensitivity=args.sensitivity)
    elif ext in CODE_EXTS:
        try:
            canvas_override = parse_canvas_arg(args.canvas) if args.canvas else None
        except ValueError as exc:
            fail(str(exc))
        report = analyze_code_file(in_path, zones, canvas=canvas_override, root_font_size=args.root_font_size)
    else:
        fail(f"Unsupported file extension: {ext}")

    if args.json:
        print(json.dumps(report, indent=2))
        return

    print(f"# Shortform Safe-Zone Lint ({report['mode']}) — Score: {report['score']}/{report['max_score']}")
    if "error" in report:
        print(f"Error: {report['error']}")
        sys.exit(1)
    if report["mode"] == "code":
        print(f"Canvas: {report['canvas']} ({report['canvas_source']}) | Root font: {report['root_font_size_px']:g}px")
    if not report["findings"]:
        print("No HUD collisions detected across Reels, Shorts, and TikTok safe zones.")
    else:
        for i, f in enumerate(report["findings"], start=1):
            loc = f" (line {f['line']})" if "line" in f else ""
            print(f"\n{i}. [{f['severity']}] {f['platform']} — `{f['zone']}`{loc}")
            print(f"   - Why: {f['detail']}")
            print(f"   - Fix: {f['fix']}")
    if report.get("overlay_saved"):
        print(f"\nVisual HUD overlay saved to: {report['overlay_saved']}")


if __name__ == "__main__":
    main()
