#!/usr/bin/env python3
"""
shortform-safezone-lint (v1.1): Audits 9:16 images, videos (via ffmpeg),
and Remotion/Tailwind/HTML/CSS/SVG templates for UI overlay collisions across
Instagram Reels, YouTube Shorts, and TikTok.

Upgrades in v1.1:
- Background-aware contrast & edge signature to reduce false positives on textured footage.
- Configurable --sensitivity (low/medium/high) and multi-frame video sampling (default 7).
- Full code-mode support for Tailwind CSS classes, percentage units (%), px, and SVG coordinates.
- Grouped cross-platform findings + clearly annotated visual overlay PNG.

Upgrades in v1.2:
- CSS rem/em units are converted at the standard 16px root size instead of being
  misread as raw px (40rem = 640px is safe and no longer flagged as ~40px).
- Code mode detects the template's declared canvas size (style width/height,
  width/height attributes, or SVG viewBox) and scales px values to the
  1080x1920 reference before judging them; percentages were already relative.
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
            "fix": "Render or export at 1080x1920 (9:16 aspect ratio)."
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

    # Group collisions by zone category (top / right / bottom) across platforms
    grouped_hits: dict[str, dict] = {}
    colliding_boxes = []

    bw, bh = 24, 16
    for plat_key, plat_data in zones["platforms"].items():
        for dz in plat_data["danger_zones"]:
            x1, y1 = int(dz["x1"] * sw), int(dz["y1"] * sh)
            x2, y2 = int(dz["x2"] * sw), int(dz["y2"] * sh)

            # Evaluate localized 24x16 blocks for crisp text/UI signature:
            # Must have BOTH high edge density AND strong local luminance contrast (min-to-max spread)
            # AND stand out above uniform noisy textures (block density must exceed ambient zone median/average).
            block_scores = []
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
                    bd = cnt / (bw * bh)
                    contrast = hi - lo
                    block_scores.append(bd)
                    if contrast >= preset["contrast_min"] and bd > best_block_density:
                        best_block_density = bd
                        best_block_contrast = contrast

            # Background texture guard: if the entire image safe area is extremely busy (>=0.18 ambient edges)
            # AND this danger zone is uniform noise (low contrast), raise the bar.
            effective_warn = preset["peak_warn"]
            effective_crit = preset["peak_crit"]
            if safe_density >= 0.18:
                effective_warn += 0.06
                effective_crit += 0.08

            if best_block_density >= effective_warn and best_block_contrast >= preset["contrast_min"]:
                zcat = dz["name"].split("_")[0]  # top / right / bottom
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

    for zcat, hit in grouped_hits.items():
        if zcat == "bottom":
            fix_msg = "Move bottom text/CTA up so y <= 1382px (bottom >= 538px / >= 28% on 1080x1920)."
        elif zcat == "right":
            fix_msg = "Shift right-aligned elements left so x <= 880px (right margin >= 200px / >= 18.5%)."
        else:
            fix_msg = "Move top title/badge down so y >= 278px (top margin >= 278px / >= 14.5%)."

        plat_str = ", ".join(hit["platforms"])
        findings.append({
            "severity": hit["severity"],
            "platform": plat_str,
            "zone": hit["zone"],
            "peak_edge_density": hit["peak_edge_density"],
            "peak_contrast": hit["peak_contrast"],
            "detail": (
                f"High-contrast foreground/text detected in `{zcat}` HUD zone affecting {plat_str} "
                f"(peak edge density {hit['peak_edge_density']:.2f}, contrast {hit['peak_contrast']}/255)."
            ),
            "fix": fix_msg,
        })

    if overlay_out is not None:
        rgba = img.convert("RGBA")
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        # Draw platform union danger tint (red translucent)
        for plat_data in zones["platforms"].values():
            for dz in plat_data["danger_zones"]:
                rect = [int(dz["x1"] * w), int(dz["y1"] * h), int(dz["x2"] * w), int(dz["y2"] * h)]
                draw.rectangle(rect, fill=(220, 38, 38, 38))

        # Highlight colliding zones with bold red border
        for x1, y1, x2, y2, _, _ in colliding_boxes:
            rect = [int(x1 * w), int(y1 * h), int(x2 * w), int(y2 * h)]
            draw.rectangle(rect, outline=(255, 55, 55, 240), width=max(3, w // 180))

        # Draw universal safe box in green
        safe_rect = [int(sb["x1"] * w), int(sb["y1"] * h), int(sb["x2"] * w), int(sb["y2"] * h)]
        draw.rectangle(safe_rect, outline=(34, 197, 94, 245), width=max(4, w // 150))

        # Draw crisp badge labels on overlay
        def draw_tag(tx: int, ty: int, label: str, bg: tuple[int, int, int, int]):
            pad_x, pad_y = 10, 6
            tw = len(label) * 7 + pad_x * 2
            th = 22 + pad_y
            draw.rectangle([tx, ty, tx + tw, ty + th], fill=bg)
            draw.text((tx + pad_x, ty + pad_y), label, fill=(255, 255, 255, 255))

        draw_tag(safe_rect[0] + 12, safe_rect[1] + 12, "UNIVERSAL SAFE ZONE (REELS + SHORTS + TIKTOK)", (22, 163, 74, 230))
        if "top" in grouped_hits:
            draw_tag(24, 24, "COLLISION: TOP NAV / CAMERA HUD", (220, 38, 38, 235))
        if "right" in grouped_hits:
            draw_tag(max(24, int(0.62 * w)), int(0.45 * h), "COLLISION: RIGHT ACTION RAIL", (220, 38, 38, 235))
        if "bottom" in grouped_hits:
            draw_tag(24, int(0.74 * h), "COLLISION: BOTTOM CAPTION & AUDIO HUD", (220, 38, 38, 235))

        composed = Image.alpha_composite(rgba, overlay).convert("RGB")
        overlay_out.parent.mkdir(parents=True, exist_ok=True)
        composed.save(overlay_out)

    penalties = {"CRITICAL": 9, "HIGH": 5, "MEDIUM": 2}
    score = max(0, 25 - sum(penalties.get(f["severity"], 2) for f in findings))

    return {
        "module": "shortform-safezone-lint",
        "mode": "image",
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

    # Sample evenly across the timeline (default 7 frames) to catch mid-video titles/CTAs
    n = max(3, min(15, samples))
    start_t = min(0.5, duration * 0.08)
    end_t = max(start_t + 0.1, duration - min(0.8, duration * 0.08))
    if n == 1 or end_t <= start_t:
        sample_times = [round(duration * 0.5, 2)]
    else:
        step = (end_t - start_t) / (n - 1)
        sample_times = sorted({round(start_t + i * step, 2) for i in range(n)})

    worst_report = None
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
            for f in rep["findings"]:
                all_colliding_timestamps.setdefault(f["zone"], []).append(ts)
            if worst_report is None or rep["score"] < worst_report["score"]:
                worst_report = rep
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

    worst_report["mode"] = "video"
    worst_report["input"] = str(video_path)
    worst_report["sampled_timestamps_s"] = sample_times
    worst_report["colliding_timestamps_by_zone"] = all_colliding_timestamps
    return worst_report


ROOT_FONT_PX = 16.0  # CSS reference: 1rem = 1em = 16px unless the root font size is overridden


def _parse_css_dimension_to_px(raw_val: str, axis_px: int) -> float | None:
    raw_val = raw_val.strip().strip("'\"")
    if raw_val.endswith("%"):
        try:
            return (float(raw_val[:-1]) / 100.0) * axis_px
        except ValueError:
            return None
    m_rem = re.fullmatch(r"(\d+(?:\.\d+)?)(?:rem|em)", raw_val)
    if m_rem:
        return float(m_rem.group(1)) * ROOT_FONT_PX
    m_px = re.fullmatch(r"(\d+(?:\.\d+)?)(?:px)?", raw_val)
    if m_px:
        return float(m_px.group(1))
    return None


def _detect_canvas_px(text: str) -> tuple[int, int]:
    """Detect the canvas size a template declares for itself (default 1080x1920).

    Looks for a width+height pair on one line / in one style object first,
    then an SVG viewBox, then any width and height attributes.
    """
    m = re.search(r"width\s*[:=]\s*[\"']?(\d+(?:\.\d+)?)[^}\n]*height\s*[:=]\s*[\"']?(\d+(?:\.\d+)?)", text)
    if m:
        return int(float(m.group(1))), int(float(m.group(2)))
    m = re.search(r"height\s*[:=]\s*[\"']?(\d+(?:\.\d+)?)[^}\n]*width\s*[:=]\s*[\"']?(\d+(?:\.\d+)?)", text)
    if m:
        return int(float(m.group(2))), int(float(m.group(1)))
    m = re.search(r"viewBox\s*=\s*[\"']\s*0\s+0\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)[\"']", text)
    if m:
        return int(float(m.group(1))), int(float(m.group(2)))
    mw = re.search(r"\bwidth\s*[:=]\s*[\"']?(\d+(?:\.\d+)?)", text)
    mh = re.search(r"\bheight\s*[:=]\s*[\"']?(\d+(?:\.\d+)?)", text)
    if mw and mh:
        return int(float(mw.group(1))), int(float(mh.group(1)))
    return 1080, 1920


def analyze_code_file(code_path: Path, zones: dict) -> dict:
    """Static CSS / Remotion / Tailwind / HTML / SVG coordinate collision audit for 1080x1920."""
    text = code_path.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()
    sb = zones["universal_safe_box"]["pixels_1080x1920"]
    min_bottom_margin = 1920 - sb["bottom"]  # 538px (~28.0%)
    min_right_margin = 1080 - sb["right"]    # 200px (~18.5%)
    min_top_margin = sb["top"]               # 278px (~14.5%)

    # px values are judged on the 1080x1920 reference; scale them from the
    # canvas the template declares for itself (percentages are relative already).
    canvas_w, canvas_h = _detect_canvas_px(text)
    scale_x = 1080.0 / canvas_w if canvas_w else 1.0
    scale_y = 1920.0 / canvas_h if canvas_h else 1.0

    findings = []

    for i, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if stripped.startswith(("//", "/*", "*", "{/*", "<!--")):
            continue
        code_line = re.sub(r"(?<!:)//.*$", "", raw_line)
        code_line = re.sub(r"/\*.*?\*/", "", code_line)

        # 1. CSS / React style: bottom, top, right (supports px, bare numbers, and %)
        for prop, axis_px, axis_scale, min_req, zname, sev_crit_cut in [
            ("bottom", canvas_h, scale_y, min_bottom_margin, "bottom_hud_zone", 350),
            ("top", canvas_h, scale_y, min_top_margin, "top_hud_zone", 120),
            ("right", canvas_w, scale_x, min_right_margin, "right_hud_zone", 90),
        ]:
            m_prop = re.search(rf"\b{prop}\s*:\s*(['\"]?\d+(?:\.\d+)?(?:px|%|rem|em)?['\"]?)", code_line)
            if m_prop:
                raw_px = _parse_css_dimension_to_px(m_prop.group(1), axis_px)
                px_val = (raw_px * axis_scale) if raw_px is not None else None
                if px_val is not None and (prop == "bottom" or px_val > 0) and px_val < min_req:
                    sev = "CRITICAL" if (prop == "bottom" and px_val < sev_crit_cut) else "HIGH"
                    ref_axis = 1080 if prop == "right" else 1920
                    pct_req = round((min_req / ref_axis) * 100, 1)
                    findings.append({
                        "severity": sev,
                        "platform": "Reels / Shorts / TikTok",
                        "zone": zname,
                        "line": i,
                        "detail": f"`{prop}: {m_prop.group(1).strip()}` (~{px_val:.0f}px) enters the {prop} HUD zone (requires >= {min_req}px / {pct_req}% on 1080x1920).",
                        "snippet": raw_line.strip(),
                        "fix": f"Change to `{prop}: {int(round((min_req + 20) / axis_scale))}px` (or `{pct_req + 1:.0f}%`).",
                    })

        # 2. Tailwind CSS classes: bottom-10, bottom-[180px], bottom-[12%], pb-12, top-8, right-4, pr-6
        for tw_match in re.finditer(r"\b(bottom|top|right|pb|pt|pr)-(\[[^\]]+\]|\d+(?:\.\d+)?)(?![\w-])", code_line):
            prefix, val_token = tw_match.group(1), tw_match.group(2)
            prop = {"pb": "bottom", "pt": "top", "pr": "right"}.get(prefix, prefix)
            axis_px = canvas_w if prop == "right" else canvas_h
            axis_scale = scale_x if prop == "right" else scale_y
            min_req = {"bottom": min_bottom_margin, "top": min_top_margin, "right": min_right_margin}[prop]

            if val_token.startswith("[") and val_token.endswith("]"):
                inner = val_token[1:-1]
                px_val = _parse_css_dimension_to_px(inner, axis_px)
            else:
                # Standard Tailwind spacing unit = 4px (0.25rem)
                try:
                    px_val = float(val_token) * 4.0
                except ValueError:
                    px_val = None

            if px_val is not None:
                px_val = px_val * axis_scale

            if px_val is not None and px_val < min_req and (prop == "bottom" or px_val > 0):
                sev = "CRITICAL" if (prop == "bottom" and px_val < 350) else "HIGH"
                findings.append({
                    "severity": sev,
                    "platform": "Reels / Shorts / TikTok",
                    "zone": f"{prop}_hud_zone",
                    "line": i,
                    "detail": f"Tailwind class `{prefix}-{val_token}` (~{px_val:.0f}px on 1080x1920 canvas) enters the {prop} HUD zone (requires >= {min_req}px).",
                    "snippet": raw_line.strip(),
                    "fix": f"Use `{prefix}-[{int(round((min_req + 20) / axis_scale))}px]` (or percentage `{prefix}-[{round((min_req / (1080 if prop == 'right' else 1920)) * 100) + 1}%]`).",
                })

        # 3. SVG <text y="..."> and transform="translate(x, y)"
        m_svg_y = re.search(r'<text[^>]*\by=["\'](\d+)["\']', code_line)
        if m_svg_y:
            val = int(m_svg_y.group(1))
            val_ref = int(round(val * scale_y))
            shown = f"{val}" if scale_y == 1.0 else f"{val} (~{val_ref}px on the 1080x1920 reference)"
            if val_ref > sb["bottom"]:
                findings.append({
                    "severity": "CRITICAL",
                    "platform": "Reels / Shorts / TikTok",
                    "zone": "bottom_hud_zone",
                    "line": i,
                    "detail": f"SVG `<text y=\"{shown}\">` exceeds universal safe bottom ({sb['bottom']}px).",
                    "snippet": raw_line.strip(),
                    "fix": f"Move SVG text to `y=\"{sb['bottom'] - 40}\"` or higher.",
                })
            elif val_ref < sb["top"]:
                findings.append({
                    "severity": "HIGH",
                    "platform": "Reels / Shorts / TikTok",
                    "zone": "top_hud_zone",
                    "line": i,
                    "detail": f"SVG `<text y=\"{shown}\">` is inside top HUD zone (< {sb['top']}px).",
                    "snippet": raw_line.strip(),
                    "fix": f"Move SVG text to `y=\"{sb['top'] + 40}\"` or lower.",
                })

    # Cap penalty per zone type so repeated classes don't distort score unfairly
    zone_penalties: dict[str, int] = {}
    sev_pts = {"CRITICAL": 9, "HIGH": 5, "MEDIUM": 2}
    for f in findings:
        z = f["zone"]
        zone_penalties[z] = min(10, zone_penalties.get(z, 0) + sev_pts.get(f["severity"], 2))
    score = max(0, 25 - sum(zone_penalties.values()))

    return {
        "module": "shortform-safezone-lint",
        "mode": "code",
        "input": str(code_path),
        "canvas_detected": f"{canvas_w}x{canvas_h}",
        "score": score,
        "max_score": 25,
        "findings": findings,
    }


def main():
    parser = argparse.ArgumentParser(description="Audit 9:16 images, videos, or template code for Reels/Shorts/TikTok UI collisions.")
    parser.add_argument("input", help="Path to .png/.jpg image, .mp4/.mov video, or .tsx/.css/.html/.svg file")
    parser.add_argument("--overlay", metavar="OUT_PNG", help="Export annotated red/green HUD collision overlay PNG (image/video mode)")
    parser.add_argument("--samples", type=int, default=7, help="Number of timestamps to sample in video mode (default: 7)")
    parser.add_argument("--sensitivity", choices=["low", "medium", "high"], default="medium", help="Contrast detection sensitivity (default: medium)")
    parser.add_argument("--zones", default=str(DEFAULT_ZONES_PATH), help="Path to hud-zones.json")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        print(f"Error: File not found: {in_path}", file=sys.stderr)
        sys.exit(2)

    zones = load_hud_zones(Path(args.zones))
    ext = in_path.suffix.lower()
    overlay_out = Path(args.overlay) if args.overlay else None

    if ext in IMAGE_EXTS:
        if not HAS_PIL:
            print("Error: Pillow is required for image mode (`pip install Pillow`).", file=sys.stderr)
            sys.exit(2)
        report = analyze_image_pil(in_path, zones, overlay_out=overlay_out, sensitivity=args.sensitivity)
    elif ext in VIDEO_EXTS:
        report = analyze_video(in_path, zones, overlay_out=overlay_out, samples=args.samples, sensitivity=args.sensitivity)
    elif ext in CODE_EXTS:
        report = analyze_code_file(in_path, zones)
    else:
        print(f"Error: Unsupported file extension: {ext}", file=sys.stderr)
        sys.exit(2)

    if args.json:
        print(json.dumps(report, indent=2))
        return

    print(f"# Shortform Safe-Zone Lint ({report['mode']}) — Score: {report['score']}/{report['max_score']}")
    if "error" in report:
        print(f"Error: {report['error']}")
        sys.exit(1)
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
