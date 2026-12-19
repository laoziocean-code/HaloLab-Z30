# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host reference model and compact vector template pack for Pose Guide live-view overlay.

Draws crisp dashed human-pose outlines directly onto the 720x480 RGBA live-view
image surface (y-down in memory, matching aspect/mask.py's IMAGE_SLOT = 0xC18200C0).
Never modifies JPEG or NEF output files.

Wire format (little-endian, read directly by modules/pose_guide/pose_guide.c):
  Header:
    u16 magic (0x5047 = 'GP')
    u16 count (number of non-OFF poses: 6)
    u16 offsets[count] (byte offset from start of table to each pose record)
  Pose record:
    u16 seg_count (number of line segments, each 4 x u16: x0, y0, x1, y1 in 0..1000)
    u16 pad (0)
    u16 coords[seg_count * 4]
Coordinates are normalized to a 1000x1000 square design canvas (y=0 top, y=1000 bottom).
When projected onto the 720x480 viewport (or the cropped aspect-profile sub-rect),
the pose preserves its aspect ratio (uniform fit inside the active box) and rotates
90 degrees CCW for Vertical orientation.
"""
from __future__ import annotations

import math
import struct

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
POSE_OVERHEAD = 6

POSE_NAMES = (
    'OFF',
    'Half Body',
    'Full Body',
    'Side Profile',
    'Seated',
    'Couple',
    'Overhead',
)
POSE_LABELS_ZH = (
    ('关闭', '關閉'),
    ('半身人像', '半身人像'),
    ('全身显高', '全身顯高'),
    ('侧颜回眸', '側顏回眸'),
    ('坐姿构图', '坐姿構圖'),
    ('情侣双人', '情侶雙人'),
    ('俯拍打卡', '俯拍打卡'),
)
POSE_COUNT = len(POSE_NAMES)  # 7 (0=OFF, 1..6 active poses)

ORIENT_HORIZONTAL = 0
ORIENT_VERTICAL = 1
ORIENT_NAMES = ('Horizontal', 'Vertical')
ORIENT_LABELS_ZH = (
    ('横屏', '橫屏'),
    ('竖屏', '豎屏'),
)

# RGBA8888 (0xAABBGGRR) matching Z30 live-view image surface.
COLOR_WHITE = 0xCCFFFFFF   # ~80% alpha crisp white dash
COLOR_SHADOW = 0x80000000  # ~50% alpha dark backing shifted +1px down for bright walls

# Dash pattern along segment step count (in pixels).
DASH_ON = 7
DASH_PERIOD = 12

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

Seg = tuple[int, int, int, int]


def _clamp_c(v: float) -> int:
    return max(0, min(COORD_MAX, int(round(v))))


def _poly(pts: list[tuple[float, float]], closed: bool = False) -> list[Seg]:
    segs: list[Seg] = []
    n = len(pts)
    limit = n if closed else n - 1
    for i in range(limit):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        segs.append((_clamp_c(x0), _clamp_c(y0), _clamp_c(x1), _clamp_c(y1)))
    return segs


def _ellipse(cx: float, cy: float, rx: float, ry: float, steps: int = 16,
             a0: float = 0.0, a1: float = 2.0 * math.pi, closed: bool = True) -> list[Seg]:
    pts = [
        (cx + rx * math.cos(a0 + (a1 - a0) * i / steps),
         cy + ry * math.sin(a0 + (a1 - a0) * i / steps))
        for i in range(steps if closed else steps + 1)
    ]
    return _poly(pts, closed=closed)


def _pose_half_body() -> list[Seg]:
    """Classic head-and-shoulders / waist-up editorial portrait frame."""
    segs: list[Seg] = []
    # Head centered slightly above rule-of-thirds upper line
    segs += _ellipse(500, 270, 96, 122, steps=16)
    # Soft hairline / jaw hint
    segs += _poly([(430, 215), (470, 175), (535, 178), (575, 222)])
    # Neck
    segs += _poly([(466, 386), (464, 444)])
    segs += _poly([(534, 386), (536, 444)])
    # Relaxed asymmetric shoulders + upper arms down to frame bottom
    segs += _poly([(464, 444), (350, 480), (296, 540), (255, 720), (236, 940)])
    segs += _poly([(536, 444), (648, 492), (702, 558), (748, 740), (772, 940)])
    # Subtle torso taper inside arms
    segs += _poly([(352, 650), (364, 940)])
    segs += _poly([(644, 660), (630, 940)])
    # Rule-of-thirds subtle eye-line ticks
    segs += _poly([(160, 285), (225, 285)])
    segs += _poly([(775, 285), (840, 285)])
    return segs


def _pose_full_body() -> list[Seg]:
    """Head-to-toe contrapposto stance encouraging generous headroom & long legs."""
    segs: list[Seg] = []
    # Head (compact for full-length)
    segs += _ellipse(500, 155, 58, 74, steps=14)
    # Neck & shoulders
    segs += _poly([(482, 226), (480, 265)])
    segs += _poly([(518, 226), (520, 265)])
    segs += _poly([(480, 265), (402, 290), (368, 360), (350, 490), (370, 560)])
    segs += _poly([(520, 265), (598, 282), (636, 355), (656, 485), (636, 570)])
    # Torso / waist
    segs += _poly([(414, 345), (432, 485), (408, 575)])
    segs += _poly([(582, 340), (566, 478), (592, 570)])
    # Waist line guide
    segs += _poly([(432, 485), (566, 478)])
    # Contrapposto legs down to ground baseline
    segs += _poly([(408, 575), (420, 745), (412, 925)])
    segs += _poly([(498, 600), (486, 745), (470, 925)])
    segs += _poly([(592, 570), (582, 735), (618, 925)])
    segs += _poly([(516, 600), (532, 735), (564, 925)])
    # Ground anchor bar
    segs += _poly([(315, 938), (695, 938)])
    return segs


def _pose_side_profile() -> list[Seg]:
    """Over-the-shoulder / side-profile looking toward leading negative space."""
    segs: list[Seg] = []
    # Head facing right with slight tilt
    segs += _ellipse(415, 295, 86, 114, steps=14)
    # Profile nose/chin hint
    segs += _poly([(496, 280), (518, 312), (492, 332), (498, 360), (466, 396)])
    # Looking direction guide ticks on the right
    segs += _poly([(565, 295), (645, 295)])
    segs += _poly([(615, 270), (645, 295), (615, 320)])
    # Neck and turned shoulder
    segs += _poly([(372, 395), (366, 460)])
    segs += _poly([(448, 398), (458, 458)])
    segs += _poly([(366, 460), (265, 515), (225, 650), (218, 925)])
    segs += _poly([(458, 458), (578, 515), (616, 645), (590, 925)])
    # Back curve & tucked arm
    segs += _poly([(295, 610), (355, 760), (455, 800)])
    segs += _poly([(515, 585), (528, 760), (508, 925)])
    return segs


def _pose_seated() -> list[Seg]:
    """Relaxed cafe / bench seated pose with folded knee line."""
    segs: list[Seg] = []
    # Head
    segs += _ellipse(440, 215, 72, 92, steps=14)
    # Neck & leaning shoulders
    segs += _poly([(414, 305), (410, 350)])
    segs += _poly([(468, 305), (474, 352)])
    segs += _poly([(410, 350), (318, 396), (295, 520), (355, 608)])
    segs += _poly([(474, 352), (558, 390), (586, 510), (540, 595)])
    # Torso slightly leaning forward
    segs += _poly([(346, 460), (364, 622)])
    segs += _poly([(528, 455), (512, 608)])
    # Forearm resting across lap
    segs += _poly([(355, 608), (508, 616)])
    # Seated thighs & bent calves
    segs += _poly([(364, 622), (568, 618), (682, 646), (722, 825), (728, 925)])
    segs += _poly([(374, 688), (565, 690), (636, 718), (654, 925)])
    # Seat / stool horizontal hint
    segs += _poly([(245, 705), (515, 705)])
    return segs


def _pose_couple() -> list[Seg]:
    """Balanced two-person portrait framing with gentle inward tilt."""
    segs: list[Seg] = []
    # Left person (slightly taller)
    segs += _ellipse(368, 255, 74, 94, steps=14)
    segs += _poly([(342, 348), (340, 398)])
    segs += _poly([(398, 348), (402, 398)])
    segs += _poly([(340, 398), (225, 448), (186, 565), (176, 925)])
    segs += _poly([(402, 398), (488, 438)])
    segs += _poly([(270, 590), (278, 925)])
    # Right person (slightly closer & lower, leaning in)
    segs += _ellipse(622, 305, 70, 88, steps=14)
    segs += _poly([(598, 392), (595, 438)])
    segs += _poly([(648, 392), (652, 438)])
    segs += _poly([(595, 438), (508, 476), (476, 615), (472, 925)])
    segs += _poly([(652, 438), (762, 488), (806, 608), (818, 925)])
    segs += _poly([(728, 625), (720, 925)])
    # Subtle joining shoulder-line hint
    segs += _poly([(478, 520), (508, 476)])
    return segs


def _pose_overhead() -> list[Seg]:
    """Top-down flatlay / cafe table framing brackets + center subject circle."""
    segs: list[Seg] = []
    # Four corner crop brackets
    segs += _poly([(130, 230), (130, 120), (240, 120)])
    segs += _poly([(760, 120), (870, 120), (870, 230)])
    segs += _poly([(130, 770), (130, 880), (240, 880)])
    segs += _poly([(760, 880), (870, 880), (870, 770)])
    # Center focal ring (plate / face / prop)
    segs += _ellipse(500, 500, 210, 210, steps=20)
    # Crosshair ticks
    segs += _poly([(455, 500), (545, 500)])
    segs += _poly([(500, 455), (500, 545)])
    # Subtle upper-left & lower-right secondary prop hints
    segs += _ellipse(265, 290, 62, 62, steps=12)
    segs += _ellipse(745, 715, 70, 70, steps=12)
    return segs


POSE_BUILDERS = (
    _pose_half_body,
    _pose_full_body,
    _pose_side_profile,
    _pose_seated,
    _pose_couple,
    _pose_overhead,
)

POSE_TEMPLATES: tuple[tuple[Seg, ...], ...] = tuple(tuple(b()) for b in POSE_BUILDERS)


def pack_templates() -> bytes:
    """Serialize all 6 active pose templates into the compact binary table."""
    count = len(POSE_TEMPLATES)
    header_size = 4 + count * 2
    # Pad header to 4 bytes
    header_size = (header_size + 3) & ~3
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
    side = min(rw, rh)
    # Leave ~2% margin so bottom ground line doesn't clip edge
    side = (side * 96) // 100
    ox = x0 + (rw - side) // 2
    oy = y0 + (rh - side) // 2
    return ox, oy, side


def _project_point(nx: int, ny: int, ox: int, oy: int, side: int, orient: int) -> tuple[int, int]:
    if orient == ORIENT_VERTICAL:
        # Rotate 90° CCW so upright portrait aligns with camera rotated to shoot vertically
        rx = ny
        ry = COORD_MAX - nx
    else:
        rx = nx
        ry = ny
    px = ox + (rx * side) // COORD_MAX
    py = oy + (ry * side) // COORD_MAX
    return px, py


def _draw_dashed_seg(buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int,
                     *, pass_kind: int) -> None:
    """pass_kind: 0=draw shadow, 1=draw white, 2=erase both."""
    dx = x1 - x0
    adx = -dx if dx < 0 else dx
    sx = 1 if x0 < x1 else -1
    dy = y1 - y0
    ady = -dy if dy < 0 else dy
    sy = 1 if y0 < y1 else -1
    err = adx - ady
    step = 0
    x, y = x0, y0
    while True:
        if (step % DASH_PERIOD) < DASH_ON:
            if 0 <= x < w:
                if pass_kind == 0:
                    sy1 = y + 1
                    if 0 <= sy1 < h:
                        off_s = (sy1 * w + x) * 4
                        struct.pack_into('<I', buf, off_s, COLOR_SHADOW)
                elif pass_kind == 1:
                    if 0 <= y < h:
                        off = (y * w + x) * 4
                        struct.pack_into('<I', buf, off, COLOR_WHITE)
                else:
                    if 0 <= y < h:
                        off = (y * w + x) * 4
                        if struct.unpack_from('<I', buf, off)[0] in (COLOR_SHADOW, COLOR_WHITE):
                            struct.pack_into('<I', buf, off, 0)
                    sy1 = y + 1
                    if 0 <= sy1 < h:
                        off_s = (sy1 * w + x) * 4
                        if struct.unpack_from('<I', buf, off_s)[0] in (COLOR_SHADOW, COLOR_WHITE):
                            struct.pack_into('<I', buf, off_s, 0)
        if x == x1 and y == y1:
            break
        e2 = err * 2
        if e2 > -ady:
            err -= ady
            x += sx
        if e2 < adx:
            err += adx
            y += sy
        step += 1


def draw_pose(rgba: bytearray, pose_id: int, orient: int = ORIENT_HORIZONTAL,
              aspect_idx: int = 0, *, width: int = CANVAS_W, height: int = CANVAS_H,
              erase: bool = False) -> tuple[int, int, int, int] | None:
    """Render (or erase) pose_id (1..6) onto a width*height*4 RGBA8888 bytearray."""
    if not (1 <= pose_id < POSE_COUNT):
        return None
    rect = active_viewport_rect(aspect_idx, width, height)
    ox, oy, side = fit_square_box(rect)
    if side < 16:
        return None
    segs = POSE_TEMPLATES[pose_id - 1]
    passes = (2,) if erase else (0, 1)
    for pass_kind in passes:
        for x0, y0, x1, y1 in segs:
            px0, py0 = _project_point(x0, y0, ox, oy, side, orient)
            px1, py1 = _project_point(x1, y1, ox, oy, side, orient)
            _draw_dashed_seg(rgba, width, height, px0, py0, px1, py1, pass_kind=pass_kind)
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
