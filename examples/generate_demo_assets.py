#!/usr/bin/env python3
"""
Generate a 1080x1920 demo PNG frame with deliberate Reels/Shorts/TikTok
HUD collisions so you can test shortform-safezone-lint & shortform-preflight locally.
"""

import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw
except ImportError:
    sys.exit("Error: Pillow is required to generate demo assets. Install it first: `pip install Pillow` (see README > Installation).")

out_path = Path(__file__).resolve().parent / "demo_frame.png"
w, h = 1080, 1920
img = Image.new("RGB", (w, h), (18, 24, 38))
draw = ImageDraw.Draw(img)

# Clean safe-zone headline
draw.rectangle([120, 460, 820, 560], fill=(248, 250, 252))
draw.rectangle([150, 495, 790, 525], fill=(15, 23, 42))

# Deliberate collision #1: Top bar header (y=80..150 -> collides with top HUD < 278px)
for x in range(140, 940, 22):
    draw.rectangle([x, 80, x + 14, 150], fill=(250, 204, 21))

# Deliberate collision #2: Right action rail badge (x=900..1050, y=960..1340)
for y in range(960, 1340, 20):
    draw.rectangle([900, y, 1050, y + 10], fill=(56, 189, 248))

# Deliberate collision #3: Bottom caption text (y=1540..1740 -> collides with bottom HUD > 1382px)
for y in range(1540, 1740, 24):
    for x in range(80, 960, 18):
        draw.rectangle([x, y, x + 10, y + 14], fill=(255, 255, 255))

img.save(out_path)
print(f"Generated demo 9:16 frame: {out_path}")
