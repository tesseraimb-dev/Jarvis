"""Draw the JARVIS icons: the white particle sphere of the core screen.

    python scripts/make_icons.py <out_dir>

Writes app-icon.png (1024 px, macOS rounded square on black, fed to
`npx tauri icon`) and tray.png / tray@2x.png (menu bar template images:
black particles on transparency, which macOS tints for light and dark).
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def particles(count: int, seed: int = 11) -> np.ndarray:
    """(x, y, z, brightness) of points on a shell with a few bright bands."""
    rng = np.random.default_rng(seed)
    pts = []
    bands = [np.array(v, float) / np.linalg.norm(v) for v in ((0.25, 1, 0.1), (-0.6, 0.7, 0.3), (0.8, 0.35, -0.4))]
    for _ in range(count):
        if rng.random() < 0.45:
            axis = bands[rng.integers(len(bands))]
            v = np.cross(axis, rng.normal(size=3))
            v /= np.linalg.norm(v)
            v += axis * rng.normal(0, 0.035)
            r = 0.92 + rng.normal(0, 0.025)
            b = 1.0
        else:
            v = rng.normal(size=3)
            r = 1 - rng.random() ** 2.2 * 0.5
            b = 0.7
        v /= np.linalg.norm(v)
        p = v * r
        pts.append((p[0], p[1], p[2], b))
    return np.array(pts)


def draw_sphere(size: int, radius: float, count: int, dot: float, color, alpha_scale: float = 1.0) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = size / 2
    for x, y, z, b in particles(count):
        depth = min(1.0, max(0.25, 0.6 - z * 0.45))
        a = int(255 * min(1.0, depth * b * alpha_scale))
        px, py = c + x * radius, c - y * radius
        s = dot * (0.75 + 0.5 * depth)
        d.ellipse((px - s, py - s, px + s, py + s), fill=(*color, a))
    return img


def app_icon() -> Image.Image:
    size = 1024
    base = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    # macOS icon grid: an 824 px rounded square centred on the 1024 canvas.
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((100, 100, 924, 924), radius=185, fill=255)
    bg = Image.new("RGBA", (size, size), (6, 7, 10, 255))
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((262, 262, 762, 762), fill=(120, 140, 200, 60))
    bg = Image.alpha_composite(bg, glow.filter(ImageFilter.GaussianBlur(90)))
    sphere = draw_sphere(size, 300, 9000, 2.1, (236, 241, 255))
    halo = sphere.filter(ImageFilter.GaussianBlur(6))
    bg = Image.alpha_composite(bg, halo)
    bg = Image.alpha_composite(bg, sphere)
    base.paste(bg, (0, 0), mask)
    return base


def tray_icon(px: int) -> Image.Image:
    # Template image: only the alpha matters; macOS paints it.
    scale = 4
    big = draw_sphere(px * scale, px * scale * 0.42, 260 if px > 30 else 150, 0.75 * scale * px / 44, (0, 0, 0), 1.3)
    ring = ImageDraw.Draw(big)
    c = px * scale / 2
    r = px * scale * 0.47
    ring.ellipse((c - r, c - r, c + r, c + r), outline=(0, 0, 0, 230), width=max(1, int(scale * px / 16)))
    return big.resize((px, px), Image.LANCZOS)


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    app_icon().save(out / "app-icon.png")
    tray_icon(22).save(out / "tray.png")
    tray_icon(44).save(out / "tray@2x.png")
    print("ok", out)


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "icons-src"))
    _ = math  # kept for readers tweaking the geometry
