#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
"""Generate grayscale mask icons for the Pose Guide i-menu cell and strip items."""
from __future__ import annotations

import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'src') not in sys.path:
    sys.path.insert(0, str(ROOT / 'src'))

from z30_extensions.host import pose_guide as pg

OUT_DIR = ROOT / 'src' / 'z30_extensions' / 'platform'


def _load_font(size: int):
    for name in ('arialbd.ttf', 'segoeui.ttf', 'DejaVuSans-Bold.ttf', 'arial.ttf'):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _draw_mini_pose(draw: ImageDraw.ImageDraw, pose_id: int, box: tuple[int, int, int, int]) -> None:
    x0, y0, x1, y1 = box
    side = min(x1 - x0, y1 - y0)
    ox = x0 + (x1 - x0 - side) // 2
    oy = y0 + (y1 - y0 - side) // 2
    for sx0, sy0, sx1, sy1 in pg.POSE_TEMPLATES[pose_id - 1]:
        px0 = ox + sx0 * side / pg.COORD_MAX
        py0 = oy + sy0 * side / pg.COORD_MAX
        px1 = ox + sx1 * side / pg.COORD_MAX
        py1 = oy + sy1 * side / pg.COORD_MAX
        draw.line((px0, py0, px1, py1), fill=255, width=2)


def build_main_icon() -> Path:
    W, H = 72, 36
    img = Image.new('L', (W, H), 0)
    draw = ImageDraw.Draw(img)
    # Dashed rounded framing corners
    for seg in (
        (6, 5, 16, 5), (6, 5, 6, 13),
        (W - 7, 5, W - 17, 5), (W - 7, 5, W - 7, 13),
        (6, H - 6, 16, H - 6), (6, H - 6, 6, H - 14),
        (W - 7, H - 6, W - 17, H - 6), (W - 7, H - 6, W - 7, H - 14),
    ):
        draw.line(seg, fill=235, width=2)
    _draw_mini_pose(draw, pg.POSE_HALF, (18, 2, 54, 34))
    out = OUT_DIR / 'imenu_icon_pose.png'
    img.save(out)
    return out


def build_strip_icons() -> list[Path]:
    W, H = 88, 32
    font = _load_font(12)
    labels = ('OFF', 'HALF', 'FULL', 'SIDE', 'SEAT', 'PAIR', 'WALK')
    paths: list[Path] = []
    for idx, label in enumerate(labels):
        img = Image.new('L', (W, H), 0)
        draw = ImageDraw.Draw(img)
        if idx == 0:
            # Crossed-out minimal icon + OFF
            cx, cy = 22, 16
            draw.ellipse((cx - 8, cy - 8, cx + 8, cy + 8), outline=190, width=2)
            draw.line((cx - 6, cy + 6, cx + 6, cy - 6), fill=235, width=2)
            draw.text((38, 9), label, fill=230, font=font)
        else:
            # Mini silhouette on left + crisp label on right
            _draw_mini_pose(draw, idx, (4, 1, 34, 31))
            draw.text((40, 9), label, fill=255, font=font)
        out = OUT_DIR / f'imenu_icon_pose_{idx}.png'
        img.save(out)
        paths.append(out)
    return paths


def main() -> None:
    p0 = build_main_icon()
    ps = build_strip_icons()
    print('Wrote', p0.name, 'and', len(ps), 'strip icons')


if __name__ == '__main__':
    main()
