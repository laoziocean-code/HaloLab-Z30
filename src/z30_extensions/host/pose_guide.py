# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host reference model and compact vector template pack for Pose Guide live-view overlay.

Draws smooth, crisp 2px dashed human-pose outlines (30 Xiaohongshu-style female poses
across 6 categories x 5 poses in host/pose_guide_data.py) directly onto the 720x480 RGBA
live-view image surface (y-down in memory, matching aspect/mask.py's IMAGE_SLOT = 0xC18200C0).
Supports Auto gravity-sensor orientation (POSE_BYTE = 0xC1D413A8) with CCW/CW rotation,
vertical 2:3 feet-flush leg-lengthening framing, and aspect-profile letterboxing.
Never modifies JPEG or NEF output files.

Wire format (little-endian, read directly by modules/pose_guide/pose_guide.c):
  Header:
    u16 magic (0x5047 = 'GP')
    u16 count (number of non-OFF poses: 30)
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

POSE_CAT_COUNT = 6
POSES_PER_CAT = 5
POSE_ACTIVE_COUNT = POSE_CAT_COUNT * POSES_PER_CAT  # 30

POSE_OFF = 0
# Backward-compatible category anchor aliases
POSE_HALF = 1
POSE_SIDE = 6
POSE_FULL = 11
POSE_SEATED = 16
POSE_FASHION = 21
POSE_COUPLE = 26
POSE_OVERHEAD = POSE_FASHION

POSE_CAT_NAMES = ('Cute', 'Mood', 'Stand', 'Cafe', 'Street', 'Beach')
POSE_CAT_LABELS_ZH = (
    ('怼脸甜妹', '近臉甜妹'),
    ('氛围侧颜', '氛圍側顏'),
    ('显腿站姿', '顯腿站姿'),
    ('探店坐姿', '探店坐姿'),
    ('街拍动态', '街拍動態'),
    ('海边旅拍', '海邊旅拍'),
)
POSE_CAT_SHORT = ('CUTE', 'MOOD', 'TALL', 'CAFE', 'WALK', 'SEA')

POSE_NAMES = (
    'OFF',
    # 1. Cute (1..5)
    'Chin Rest',
    'Tilt Peace',
    'Cup Cheeks',
    'Cheek Heart',
    'Shy Smile',
    # 2. Mood (6..10)
    'Side Profile',
    'Shade Sun',
    'Tuck Hair',
    'Sunglasses',
    'Hold Flowers',
    # 3. Stand (11..15)
    'S-Curve Hip',
    'Cross Step',
    'Lift Foot',
    'Wall Lean',
    'Lean Forward',
    # 4. Cafe (16..20)
    'Table Chin',
    'Blow Coffee',
    'Window Gaze',
    'Chair Stretch',
    'Step Sit',
    # 5. Street (21..25)
    'Crosswalk',
    'Twirl Skirt',
    'Walk Snap',
    'Street Squat',
    'Light Jump',
    # 6. Beach (26..30)
    'Hat Lookback',
    'Wave Skirt',
    'Back Arms',
    'Beach Knees',
    'Sun Stretch',
)
POSE_LABELS_ZH = (
    ('关闭', '關閉'),
    # 1. Cute (1..5)
    ('单手托腮', '單手托腮'),
    ('歪头比耶', '歪頭比耶'),
    ('双手捧脸', '雙手捧臉'),
    ('脸颊比心', '臉頰比心'),
    ('捂嘴偷笑', '掩嘴偷笑'),
    # 2. Mood (6..10)
    ('侧颜回眸', '側顏回眸'),
    ('伸手遮阳', '伸手遮陽'),
    ('耳后撩发', '耳後撩髮'),
    ('墨镜拉低', '墨鏡拉低'),
    ('捧花半身', '捧花半身'),
    # 3. Stand (11..15)
    ('叉腰S弯', '叉腰S彎'),
    ('交叉步显高', '交叉步顯高'),
    ('俏皮翘脚', '俏皮翹腳'),
    ('靠墙单腿', '靠牆單腿'),
    ('俏皮前倾', '俏皮前傾'),
    # 4. Cafe (16..20)
    ('趴桌托腮', '趴桌托腮'),
    ('捧杯吹气', '捧杯吹氣'),
    ('窗边侧望', '窗邊側望'),
    ('椅子斜伸腿', '椅子斜伸腿'),
    ('台阶托腮坐', '台階托腮坐'),
    # 5. Street (21..25)
    ('过街回眸', '過街回眸'),
    ('提裙转圈', '提裙轉圈'),
    ('漫步抓拍', '漫步抓拍'),
    ('街头蹲拍', '街頭蹲拍'),
    ('轻盈跳起', '輕盈跳起'),
    # 6. Beach (26..30)
    ('扶帽回眸', '扶帽回眸'),
    ('提裙踩浪', '提裙踩浪'),
    ('背影张臂', '背影張臂'),
    ('沙滩抱膝', '沙灘抱膝'),
    ('逆光伸懒腰', '逆光伸懶腰'),
)
POSE_COUNT = len(POSE_NAMES)  # 31 (0=OFF, 1..30 active poses)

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

# Little-endian RGBA8888 (0xAABBGGRR in u32 -> [R, G, B, A] in memory) matching Z30 live-view image surface.
COLOR_WHITE = 0xD8FFFFFF   # ~85% alpha crisp soft-white 2px dash
COLOR_GOLD = 0xE066D1FF    # #FFD166 warm gold
COLOR_CYAN = 0xE0D8E828    # #28E8D8 cyan
COLOR_RED = 0xD85252FF     # #FF5252 night red
STYLE_COLORS = (COLOR_WHITE, COLOR_GOLD, COLOR_CYAN, COLOR_RED)
STYLE_COLOR_NAMES = ('White', 'Gold', 'Cyan', 'Red')
STYLE_COLOR_LABELS_ZH = (('经典白', '經典白'), ('暖金', '暖金'), ('荧光青', '螢光青'), ('暗夜红', '暗夜紅'))
# Backward-compatible 13-step scale table: 0=100%, 1=115%, 2=85%, 3..12=remaining 70%..130% (5% steps).
STYLE_SCALE_PCTS = (100, 115, 85, 70, 75, 80, 90, 95, 105, 110, 120, 125, 130)
STYLE_SCALE_NAMES = tuple(f'{p}%' for p in STYLE_SCALE_PCTS)
STYLE_SCALE_MAX = len(STYLE_SCALE_PCTS) - 1
STYLE_MASK = 0xFF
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
    'ORIENT_NAMES', 'ORIENT_VERTICAL', 'POSE_ACTIVE_COUNT', 'POSE_CAT_COUNT',
    'POSE_CAT_LABELS_ZH', 'POSE_CAT_NAMES', 'POSE_CAT_SHORT', 'POSE_COUNT', 'POSE_COUPLE',
    'POSE_FASHION', 'POSE_FULL', 'POSE_HALF', 'POSE_LABELS_ZH', 'POSE_NAMES', 'POSE_OFF',
    'POSE_OVERHEAD', 'POSE_SEATED', 'POSE_SIDE', 'POSE_TEMPLATES', 'POSES_PER_CAT',
    'RENDER_CCW', 'RENDER_CW', 'RENDER_HORIZ', 'Seg', 'TABLE_MAGIC',
    'active_viewport_rect', 'draw_pose', 'fit_pose_box', 'fit_square_box',
    'pack_templates', 'resolve_render_orient', 'verify_template_table',
]


def pack_templates() -> bytes:
    """Serialize all 30 active pose templates into the compact binary table."""
    count = len(POSE_TEMPLATES)
    header_size = (4 + count * 2 + 3) & ~3
    body = bytearray()
    offsets: list[int] = []
    for segs in POSE_TEMPLATES:
        off = header_size + len(body)
        if off > 0xFFFF:
            raise ValueError(f'Pose template offset exceeds u16 limit: {off}')
        offsets.append(off)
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


def fit_pose_box(rect: tuple[int, int, int, int], render_ori: int, scale_idx: int = 0) -> tuple[int, int, int]:
    """Orientation-aware pose framing box (ox, oy, side) matching modules/pose_guide/pose_guide.c.

    - Horizontal: centered square (96% of min(rw, rh)) * scale.
    - Vertical CCW/CW: taller leg-lengthening framing with feet flush near the bottom edge
      (r0x=0 for CCW -> x0 + pad_bot; r0x=1000 for CW -> x1 - side - pad_bot).
    """
    pct = STYLE_SCALE_PCTS[scale_idx] if 0 <= scale_idx < len(STYLE_SCALE_PCTS) else 100
    if render_ori == RENDER_HORIZ:
        ox, oy, side = fit_square_box(rect)
        if pct == 100:
            return ox, oy, side
        x0, y0, x1, y1 = rect
        rw, rh = x1 - x0, y1 - y0
        s = (min(rw, rh) * 96) // 100
        s = (s * pct) // 100
        return x0 + int((rw - s) / 2), y0 + int((rh - s) / 2), s
    x0, y0, x1, y1 = rect
    rw = x1 - x0
    rh = y1 - y0
    s_max_w = (rw * 92) // 100
    s_max_h = (rh * 112) // 100
    side = s_max_w if s_max_w < s_max_h else s_max_h
    side = (side * pct) // 100
    oy = y0 + int((rh - side) / 2)  # match C truncate-toward-zero when side > rh
    pad_bot = (rw * 3) // 100
    if render_ori == RENDER_CCW:
        ox = x0 + pad_bot
    else:
        ox = x1 - side - pad_bot
    return ox, oy, side


def resolve_render_orient(orient_mode: int, sensor_pose: int = 0) -> int:
    """Always resolve live orientation automatically from POSE_BYTE (0 level, 1/2 upright, 3 inv)."""
    del orient_mode
    sp = sensor_pose & 3
    if sp == 1:
        return RENDER_CCW
    if sp == 2:
        return RENDER_CW
    return RENDER_HORIZ


def _project_point(nx: int, ny: int, ox: int, oy: int, side: int, render_ori: int,
                   mirror: bool = False) -> tuple[int, int]:
    if mirror:
        nx = COORD_MAX - nx
    if render_ori == RENDER_CCW:
        rx, ry = COORD_MAX - ny, nx
    elif render_ori == RENDER_CW:
        rx, ry = ny, COORD_MAX - nx
    else:
        rx, ry = nx, ny
    px = ox + (rx * side) // COORD_MAX
    py = oy + (ry * side) // COORD_MAX
    return px, py


def _put_px(buf: bytearray, w: int, h: int, x: int, y: int, active_color: int, pass_kind: int) -> None:
    if x < 0 or y < 0 or x >= w or y >= h:
        return
    off = (y * w + x) * 4
    if pass_kind == 2:
        if struct.unpack_from('<I', buf, off)[0] in (COLOR_SHADOW, active_color):
            struct.pack_into('<I', buf, off, 0)
    elif pass_kind == 0:
        struct.pack_into('<I', buf, off, COLOR_SHADOW)
    else:
        struct.pack_into('<I', buf, off, active_color)


def _draw_dashed_seg(buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int,
                     dash_in: int, *, active_color: int = COLOR_WHITE, pass_kind: int) -> int:
    """pass_kind: 0=draw shadow, 1=draw 2px styled stroke, 2=erase both."""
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
                _put_px(buf, w, h, x, y + 1, active_color, 0)
                _put_px(buf, w, h, x + 1, y + 1, active_color, 0)
            elif pass_kind == 1:
                _put_px(buf, w, h, x, y, active_color, 1)
                if horiz:
                    _put_px(buf, w, h, x, y + 1, active_color, 1)
                else:
                    _put_px(buf, w, h, x + 1, y, active_color, 1)
            else:
                _put_px(buf, w, h, x, y, active_color, 2)
                _put_px(buf, w, h, x + 1, y, active_color, 2)
                _put_px(buf, w, h, x, y + 1, active_color, 2)
                _put_px(buf, w, h, x + 1, y + 1, active_color, 2)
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
              style_flags: int = 0,
              width: int = CANVAS_W, height: int = CANVAS_H,
              erase: bool = False) -> tuple[int, int, int, int] | None:
    """Render (or erase) pose_id (1..30) onto a width*height*4 RGBA8888 bytearray."""
    if not (1 <= pose_id < POSE_COUNT):
        return None
    sf = style_flags & STYLE_MASK
    mirror = bool(sf & 1)
    active_color = STYLE_COLORS[(sf >> 1) & 3]
    scale_idx = (sf >> 3) & 0x1F
    if scale_idx > STYLE_SCALE_MAX:
        scale_idx = 0
    render_ori = resolve_render_orient(orient, sensor_pose)
    rect = active_viewport_rect(aspect_idx, width, height)
    ox, oy, side = fit_pose_box(rect, render_ori, scale_idx)
    if side < 16:
        return None
    segs = POSE_TEMPLATES[pose_id - 1]
    passes = (2,) if erase else (0, 1)
    for pass_kind in passes:
        dash = 0
        prev_p1: tuple[int, int] | None = None
        for x0, y0, x1, y1 in segs:
            px0, py0 = _project_point(x0, y0, ox, oy, side, render_ori, mirror=mirror)
            px1, py1 = _project_point(x1, y1, ox, oy, side, render_ori, mirror=mirror)
            if prev_p1 != (px0, py0):
                dash = 0
            dash = _draw_dashed_seg(rgba, width, height, px0, py0, px1, py1, dash,
                                    active_color=active_color, pass_kind=pass_kind)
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
