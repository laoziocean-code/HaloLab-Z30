# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host reference model and compact vector template pack for Pose Guide live-view overlay.

Draws smooth, crisp 2px dashed human-pose outlines sourced from CC0 Openclipart
vectors (host/pose_guide_data.py) directly onto the 720x480 RGBA live-view image
surface (y-down in memory, matching aspect/mask.py's IMAGE_SLOT = 0xC18200C0).
Supports Auto gravity-sensor orientation (POSE_BYTE = 0xC1D413A8) with CCW/CW
rotation and aspect-profile letterboxing. Never modifies JPEG or NEF output files.

Wire format (little-endian, read directly by modules/pose_guide/pose_guide.c):
  Header:
    u16 magic (0x5047 = 'GP')
    u16 count (number of non-OFF poses: 6)
    u16 offsets[count] (byte offset from start of table to each pose record)
  Pose record:
    u16 seg_count (number of line segments, each 4 x u16: x0, y0, x1, y1 in 0..1000)
    u16 pad (0)
    u16 coords[seg_count * 4]
"""
from __future__ import annotations

import struct

from .pose_guide_data import POSE_TEMPLATES, Seg

CANVAS_W = 720
CANVAS_H = 480
COORD_MAX = 1000

TABLE_MAGIC = 0x5047  # 'GP'

POSE_OFF = 0
POSE_HALF = 1
POSE_FULL = 2
POSE_SIDE = 3
POSE_SEATED = 4
POSE_COUPLE = 5
POSE_FASHION = 6
POSE_OVERHEAD = POSE_FASHION  # backward-compatible alias

POSE_NAMES = (
    'OFF',
    'Half Body',
    'Full Body',
    'Side Profile',
    'Seated',
    'Couple',
    'Fashion',
)
POSE_LABELS_ZH = (
    ('关闭', '關閉'),
    ('半身人像', '半身人像'),
    ('全身显高', '全身顯高'),
    ('侧颜剪影', '側顏剪影'),
    ('坐姿构图', '坐姿構圖'),
    ('情侣双人', '情侶雙人'),
    ('时尚街拍', '時尚街拍'),
)
POSE_COUNT = len(POSE_NAMES)  # 7 (0=OFF, 1..6 active poses)

ORIENT_AUTO = 0
ORIENT_HORIZONTAL = 1
ORIENT_VERTICAL = 2
ORIENT_NAMES = ('Auto', 'Horizontal', 'Vertical')
ORIENT_LABELS_ZH = (
    ('自动感应', '自動感應'),
    ('横屏', '橫屏'),
    ('竖屏', '豎屏'),
)

RENDER_HORIZ = 0
RENDER_CCW = 1
RENDER_CW = 2

# RGBA8888 (0xAABBGGRR) matching Z30 live-view image surface.
COLOR_WHITE = 0xD8FFFFFF   # ~85% alpha crisp soft-white 2px dash
COLOR_SHADOW = 0x66000000  # ~40% alpha subtle dark backing for bright walls

# Dash pattern along connected polyline step count (in pixels).
DASH_ON = 12
DASH_PERIOD = 20

# Aspect profile ratios matching aspect/geometry.py (0=3:2, 1=4:3, 2=5:4, 3=2:1, 4=2.35:1, 5=2.39:1, 6=65:24)
ASPECT_RATIOS = (
    (3, 2),
    (4, 3),
    (5, 4),
    (2, 1),
    (235, 100),
    (239, 100),
    (65, 24),
)

__all__ = [
    'ASPECT_RATIOS', 'CANVAS_H', 'CANVAS_W', 'COLOR_SHADOW', 'COLOR_WHITE', 'COORD_MAX',
    'DASH_ON', 'DASH_PERIOD', 'ORIENT_AUTO', 'ORIENT_HORIZONTAL', 'ORIENT_LABELS_ZH',
    'ORIENT_NAMES', 'ORIENT_VERTICAL', 'POSE_COUNT', 'POSE_COUPLE', 'POSE_FASHION',
    'POSE_FULL', 'POSE_HALF', 'POSE_LABELS_ZH', 'POSE_NAMES', 'POSE_OFF', 'POSE_OVERHEAD',
    'POSE_SEATED', 'POSE_SIDE', 'POSE_TEMPLATES', 'RENDER_CCW', 'RENDER_CW', 'RENDER_HORIZ',
    'Seg', 'TABLE_MAGIC', 'active_viewport_rect', 'draw_pose', 'fit_square_box',
    'pack_templates', 'resolve_render_orient', 'verify_template_table',
]


def pack_templates() -> bytes:
    """Serialize all 6 active pose templates into the compact binary table."""
    count = len(POSE_TEMPLATES)
    header_size = (4 + count * 2 + 3) & ~3
    body = bytearray()
    offsets: list[int] = []
    for segs in POSE_TEMPLATES:
        offsets.append(header_size + len(body))
        body += struct.pack('<HH', len(segs), 0)
        for x0, y0, x1, y1 in segs:
            body += struct.pack('<4H', x0, y0, x1, y1)
    hdr = bytearray(struct.pack('<HH', TABLE_MAGIC, count))
    for off in offsets:
        hdr += struct.pack('<H', off)
    while len(hdr) < header_size:
        hdr += b'\0'
    return bytes(hdr) + bytes(body)


def active_viewport_rect(aspect_idx: int, canvas_w: int = CANVAS_W, canvas_h: int = CANVAS_H) -> tuple[int, int, int, int]:
    """Centered aspect-ratio rectangle inside the 720x480 live-view canvas."""
    if not (0 <= aspect_idx < len(ASPECT_RATIOS)):
        aspect_idx = 0
    p, q = ASPECT_RATIOS[aspect_idx]
    if canvas_w * q >= canvas_h * p:
        rw = (canvas_h * p) // q
        rh = canvas_h
    else:
        rw = canvas_w
        rh = (canvas_w * q) // p
    rw &= ~1
    rh &= ~1
    x0 = ((canvas_w - rw) // 2) & ~1
    y0 = ((canvas_h - rh) // 2) & ~1
    return x0, y0, x0 + rw, y0 + rh


def fit_square_box(rect: tuple[int, int, int, int]) -> tuple[int, int, int]:
    """Largest centered square (ox, oy, side) inside rect (keeping human proportions undistorted)."""
    x0, y0, x1, y1 = rect
    rw = x1 - x0
    rh = y1 - y0
    side = (min(rw, rh) * 96) // 100
    ox = x0 + (rw - side) // 2
    oy = y0 + (rh - side) // 2
    return ox, oy, side


def resolve_render_orient(orient_mode: int, sensor_pose: int = 0) -> int:
    """Map menu orientation mode + live POSE_BYTE (0 level, 1/2 upright, 3 inv) to RENDER_*."""
    sp = sensor_pose & 3
    if orient_mode == ORIENT_HORIZONTAL:
        return RENDER_HORIZ
    if orient_mode == ORIENT_VERTICAL:
        return RENDER_CW if sp == 2 else RENDER_CCW
    if sp == 1:
        return RENDER_CCW
    if sp == 2:
        return RENDER_CW
    return RENDER_HORIZ


def _project_point(nx: int, ny: int, ox: int, oy: int, side: int, render_ori: int) -> tuple[int, int]:
    if render_ori == RENDER_CCW:
        rx, ry = COORD_MAX - ny, nx
    elif render_ori == RENDER_CW:
        rx, ry = ny, COORD_MAX - nx
    else:
        rx, ry = nx, ny
    px = ox + (rx * side) // COORD_MAX
    py = oy + (ry * side) // COORD_MAX
    return px, py


def _put_px(buf: bytearray, w: int, h: int, x: int, y: int, color: int, pass_kind: int) -> None:
    if x < 0 or y < 0 or x >= w or y >= h:
        return
    off = (y * w + x) * 4
    if pass_kind == 2:
        if struct.unpack_from('<I', buf, off)[0] in (COLOR_SHADOW, COLOR_WHITE):
            struct.pack_into('<I', buf, off, 0)
    else:
        struct.pack_into('<I', buf, off, color)


def _draw_dashed_seg(buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int,
                     dash_in: int, *, pass_kind: int) -> int:
    """pass_kind: 0=draw shadow, 1=draw 2px white, 2=erase both."""
    dx = x1 - x0
    adx = -dx if dx < 0 else dx
    sx = 1 if x0 < x1 else -1
    dy = y1 - y0
    ady = -dy if dy < 0 else dy
    sy = 1 if y0 < y1 else -1
    err = adx - ady
    horiz = adx >= ady
    dash = dash_in
    x, y = x0, y0
    while True:
        if dash < DASH_ON:
            if pass_kind == 0:
                _put_px(buf, w, h, x, y + 1, COLOR_SHADOW, 0)
                _put_px(buf, w, h, x + 1, y + 1, COLOR_SHADOW, 0)
            elif pass_kind == 1:
                _put_px(buf, w, h, x, y, COLOR_WHITE, 1)
                if horiz:
                    _put_px(buf, w, h, x, y + 1, COLOR_WHITE, 1)
                else:
                    _put_px(buf, w, h, x + 1, y, COLOR_WHITE, 1)
            else:
                _put_px(buf, w, h, x, y, 0, 2)
                _put_px(buf, w, h, x + 1, y, 0, 2)
                _put_px(buf, w, h, x, y + 1, 0, 2)
                _put_px(buf, w, h, x + 1, y + 1, 0, 2)
        if x == x1 and y == y1:
            break
        e2 = err * 2
        if e2 > -ady:
            err -= ady
            x += sx
        if e2 < adx:
            err += adx
            y += sy
        dash += 1
        if dash >= DASH_PERIOD:
            dash = 0
    return dash


def draw_pose(rgba: bytearray, pose_id: int, orient: int = ORIENT_AUTO,
              aspect_idx: int = 0, *, sensor_pose: int = 0,
              width: int = CANVAS_W, height: int = CANVAS_H,
              erase: bool = False) -> tuple[int, int, int, int] | None:
    """Render (or erase) pose_id (1..6) onto a width*height*4 RGBA8888 bytearray."""
    if not (1 <= pose_id < POSE_COUNT):
        return None
    render_ori = resolve_render_orient(orient, sensor_pose)
    rect = active_viewport_rect(aspect_idx, width, height)
    ox, oy, side = fit_square_box(rect)
    if side < 16:
        return None
    segs = POSE_TEMPLATES[pose_id - 1]
    passes = (2,) if erase else (0, 1)
    for pass_kind in passes:
        dash = 0
        prev_p1: tuple[int, int] | None = None
        for x0, y0, x1, y1 in segs:
            px0, py0 = _project_point(x0, y0, ox, oy, side, render_ori)
            px1, py1 = _project_point(x1, y1, ox, oy, side, render_ori)
            if prev_p1 != (px0, py0):
                dash = 0
            dash = _draw_dashed_seg(rgba, width, height, px0, py0, px1, py1, dash, pass_kind=pass_kind)
            prev_p1 = (px1, py1)
    return rect


def verify_template_table(blob: bytes) -> dict:
    """Validate packed table header and segment counts."""
    magic, count = struct.unpack_from('<HH', blob, 0)
    if magic != TABLE_MAGIC or count != POSE_COUNT - 1:
        raise ValueError(f'Invalid pose template header: {magic:#x}, count={count}')
    offsets = struct.unpack_from(f'<{count}H', blob, 4)
    counts = []
    for off in offsets:
        sc, _ = struct.unpack_from('<HH', blob, off)
        counts.append(sc)
    return dict(bytes=len(blob), poses=count, segment_counts=counts)
