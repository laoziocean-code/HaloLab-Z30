# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host model, badge renderer, and compact RLE codec for film-camera brand watermarks.

Draws a refined stylized film-brand badge + model name at any of 8 selectable
anchor positions (4 corners + 4 edge midpoints), sized tastefully:
~92 px glyph height (~2.5% of Z30's 3712 px main JPEG height; canvas 156 px = 4.2%)
and ~388-536 px wide (~7.0-9.6% of 5568 px width). Automatically halves on medium
JPEGs and rotates for portrait EXIF using the verified date_stamp coordinate map.
"""
from __future__ import annotations

import struct
from pathlib import Path

from .lut import rgb_to_ycbcr_int

# RLE byte format: bits [7:3] = run_len - 1 (1..32), bits [2:0] = code (0..7)
#   0: transparent
#   1: soft shadow 35% (Y -> 0)
#   2: soft shadow 65% (Y -> 0)
#   3: text color 50%
#   4: text color 100%
#   5: accent color 50%
#   6: accent color 100%
#   7: extended transparent skip: next byte b -> skip (b + 1) * 32 pixels
CODE_TRANS = 0
CODE_SHADOW_LO = 1
CODE_SHADOW_HI = 2
CODE_TEXT_HALF = 3
CODE_TEXT_FULL = 4
CODE_ACCENT_HALF = 5
CODE_ACCENT_FULL = 6
CODE_SKIP_EXT = 7

MARGIN_X_DIVISOR = 28
MARGIN_Y_DIVISOR = 20
ORIENT_LANDSCAPE, ORIENT_CCW, ORIENT_CW = 0, 1, 2

# 8 selectable anchor positions (matches camera_profiles.WM_POS_*):
#   (hx, vy) in upright viewer space: hx in {0=left, 1=center, 2=right}, vy in {0=top, 1=mid, 2=bottom}.
POS_BL, POS_BC, POS_BR, POS_TL, POS_TC, POS_TR, POS_ML, POS_MR = range(8)
POS_COUNT = 8
POS_GRID: tuple[tuple[int, int], ...] = (
    (0, 2),  # 0: Bottom-Left (default)
    (1, 2),  # 1: Bottom-Center
    (2, 2),  # 2: Bottom-Right
    (0, 0),  # 3: Top-Left
    (1, 0),  # 4: Top-Center
    (2, 0),  # 5: Top-Right
    (0, 1),  # 6: Mid-Left
    (2, 1),  # 7: Mid-Right
)

BADGE_HEIGHT = 156
SUPERSAMPLE = 2

# 18 fixed stylized original badges matching camera_profiles IDs 0..17:
#   0..4   : Custom 1..Custom 5
#   5..10  : 6 Nikon Imaging Cloud (.NP3) presets
#   11..17 : 7 Curated Virtual Film Camera presets
# (badge_mark, series_subtitle, model_title, accent_rgb, text_rgb, style_kind)
BADGE_SPECS: tuple[tuple[str, str, str, tuple[int, int, int], tuple[int, int, int], str], ...] = (
    ('C1', 'HALOLAB Z30',     'CUSTOM 1',       (234, 206, 146), (246, 244, 238), 'rect'),   # 0 Custom 1
    ('C2', 'HALOLAB Z30',     'CUSTOM 2',       (168, 208, 236), (246, 246, 248), 'rect'),   # 1 Custom 2
    ('C3', 'HALOLAB Z30',     'CUSTOM 3',       (150, 212, 178), (244, 246, 244), 'rect'),   # 2 Custom 3
    ('C4', 'HALOLAB Z30',     'CUSTOM 4',       (236, 166, 134), (246, 244, 238), 'rect'),   # 3 Custom 4
    ('C5', 'HALOLAB Z30',     'CUSTOM 5',       (214, 188, 232), (246, 246, 248), 'rect'),   # 4 Custom 5
    ('NC', 'CLOUD COLOR',     'PORTRAIT',       (238, 190, 148), (246, 244, 238), 'rect'),   # 5 Cloud Portrait
    ('NC', 'CLOUD COLOR',     'STREET',         (232, 174, 92),  (246, 244, 238), 'rect'),   # 6 Cloud Street
    ('NC', 'CLOUD COLOR',     'VIVID',          (110, 198, 232), (246, 248, 250), 'rect'),   # 7 Cloud Vivid
    ('NC', 'CLOUD COLOR',     'CINE',           (98, 196, 204),  (246, 244, 238), 'cine'),   # 8 Cloud Cine
    ('NC', 'CLOUD COLOR',     'NIGHT',          (182, 148, 234), (246, 246, 248), 'cine'),   # 9 Cloud Night
    ('NC', 'CLOUD COLOR',     'MONO',           (224, 224, 224), (246, 246, 246), 'mono'),   # 10 Cloud Mono
    ('K',  'PORTRAIT FILM',   'PORTRA 400',     (238, 194, 110), (246, 244, 238), 'box'),    # 11 Portra 400
    ('K',  'COLOR NEGATIVE',  'GOLD 200',       (244, 196, 78),  (246, 244, 238), 'box'),    # 12 Gold 200
    ('V3', 'TUNGSTEN CINE',   'VISION3 500T',   (242, 132, 74),  (246, 244, 238), 'cine'),   # 13 Vision3 500T
    ('F',  'STREET NEGATIVE', 'CLASSIC NEG',    (118, 198, 150), (246, 244, 238), 'film'),   # 14 Classic Neg
    ('F',  'SLIDE FILM',      'VELVIA 100',     (112, 204, 144), (246, 244, 238), 'film'),   # 15 Velvia 100
    ('I',  'MONO FILM',       'HP5 PLUS 400',   (210, 210, 210), (246, 246, 246), 'mono'),   # 16 HP5 400
    ('GR', 'STREET POSITIVE', 'GR3 POSITIVE',   (238, 92, 82),   (246, 246, 246), 'rect'),   # 17 GR3 Positive
)


def _find_font(size: int, *, bold: bool = True):
    from PIL import ImageFont
    candidates = (
        (r'C:\Windows\Fonts\segoeuib.ttf', r'C:\Windows\Fonts\arialbd.ttf', r'C:\Windows\Fonts\consolab.ttf')
        if bold else
        (r'C:\Windows\Fonts\segoeui.ttf', r'C:\Windows\Fonts\arial.ttf', r'C:\Windows\Fonts\consola.ttf')
    )
    for p in candidates:
        if Path(p).is_file():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def _render_badge_layers(spec):
    """Render (width, height, code_grid) using 2x supersampling for crisp anti-aliasing."""
    from PIL import Image, ImageDraw, ImageFilter

    mark, subtitle, title, _, _, kind = spec
    s = SUPERSAMPLE
    H = BADGE_HEIGHT * s

    f_mark = _find_font(44 * s if len(mark) <= 1 else 34 * s, bold=True)
    f_sub = _find_font(20 * s, bold=False)
    f_title = _find_font(48 * s, bold=True)

    probe = ImageDraw.Draw(Image.new('L', (16, 16), 0))
    sub_gap = 4 * s
    sub_w = sum((probe.textbbox((0, 0), ch, font=f_sub)[2] - probe.textbbox((0, 0), ch, font=f_sub)[0])
                for ch in subtitle) + sub_gap * max(0, len(subtitle) - 1)
    title_bb = probe.textbbox((0, 0), title, font=f_title)
    title_w = title_bb[2] - title_bb[0]

    emblem_w = 92 * s
    emblem_h = 92 * s
    pad_l = 12 * s
    div_gap = 20 * s
    pad_r = 14 * s
    text_x = pad_l + emblem_w + div_gap + 3 * s + div_gap
    text_w = max(sub_w, title_w)
    W = text_x + text_w + pad_r
    W = ((W + s - 1) // s)
    W = (W + 1) & ~1
    WS = W * s

    accent_hi = Image.new('L', (WS, H), 0)
    text_hi = Image.new('L', (WS, H), 0)
    da = ImageDraw.Draw(accent_hi)
    dt = ImageDraw.Draw(text_hi)

    ey = (H - emblem_h) // 2
    ex = pad_l
    if kind == 'film':
        da.rounded_rectangle((ex, ey, ex + emblem_w, ey + emblem_h), radius=12 * s, outline=255, width=5 * s)
        for ty in (ey + 16 * s, ey + 40 * s, ey + 64 * s):
            da.rectangle((ex + 8 * s, ty, ex + 15 * s, ty + 12 * s), fill=255)
            da.rectangle((ex + emblem_w - 15 * s, ty, ex + emblem_w - 8 * s, ty + 12 * s), fill=255)
    elif kind == 'cine':
        da.rounded_rectangle((ex, ey + 6 * s, ex + emblem_w, ey + emblem_h - 6 * s), radius=9 * s, outline=255, width=5 * s)
        da.rectangle((ex + 7 * s, ey + 17 * s, ex + emblem_w - 7 * s, ey + 22 * s), fill=255)
        da.rectangle((ex + 7 * s, ey + emblem_h - 22 * s, ex + emblem_w - 7 * s, ey + emblem_h - 17 * s), fill=255)
    elif kind == 'mono':
        da.rounded_rectangle((ex, ey, ex + emblem_w, ey + emblem_h), radius=7 * s, outline=255, width=6 * s)
    elif kind == 'rect':
        da.rectangle((ex, ey, ex + emblem_w, ey + emblem_h), outline=255, width=5 * s)
    else:
        da.rounded_rectangle((ex, ey, ex + emblem_w, ey + emblem_h), radius=10 * s, outline=255, width=5 * s)
        da.rectangle((ex + 10 * s, ey + 10 * s, ex + emblem_w - 10 * s, ey + 19 * s), fill=255)

    m_bb = da.textbbox((0, 0), mark, font=f_mark)
    mw, mh = m_bb[2] - m_bb[0], m_bb[3] - m_bb[1]
    mx = ex + (emblem_w - mw) // 2 - m_bb[0]
    my = ey + (emblem_h - mh) // 2 - m_bb[1] + (4 * s if kind == 'box' else 0)
    da.text((mx, my), mark, fill=255, font=f_mark)

    div_x = pad_l + emblem_w + div_gap
    da.rectangle((div_x, ey + 6 * s, div_x + 3 * s, ey + emblem_h - 6 * s), fill=255)

    sx = text_x
    sy = ey + 4 * s
    for ch in subtitle:
        dt.text((sx, sy), ch, fill=255, font=f_sub)
        cb = dt.textbbox((0, 0), ch, font=f_sub)
        sx += (cb[2] - cb[0]) + sub_gap

    ty = ey + 34 * s - title_bb[1]
    dt.text((text_x - title_bb[0], ty), title, fill=255, font=f_title)

    ink = Image.frombytes('L', (WS, H), bytes(max(a, b) for a, b in zip(accent_hi.tobytes(), text_hi.tobytes())))
    shadow_hi = Image.new('L', (WS, H), 0)
    shadow_hi.paste(ink, (3 * s, 3 * s))
    shadow_hi = shadow_hi.filter(ImageFilter.GaussianBlur(radius=4.5 * s))

    accent = accent_hi.resize((W, BADGE_HEIGHT), Image.Resampling.LANCZOS).tobytes()
    text = text_hi.resize((W, BADGE_HEIGHT), Image.Resampling.LANCZOS).tobytes()
    shadow = shadow_hi.resize((W, BADGE_HEIGHT), Image.Resampling.LANCZOS).tobytes()

    grid = bytearray(W * BADGE_HEIGHT)
    for i in range(W * BADGE_HEIGHT):
        a = accent[i]
        t = text[i]
        sh = shadow[i]
        if a >= 180:
            grid[i] = CODE_ACCENT_FULL
        elif t >= 180:
            grid[i] = CODE_TEXT_FULL
        elif a >= 72:
            grid[i] = CODE_ACCENT_HALF
        elif t >= 72:
            grid[i] = CODE_TEXT_HALF
        elif sh >= 115:
            grid[i] = CODE_SHADOW_HI
        elif sh >= 42:
            grid[i] = CODE_SHADOW_LO
        else:
            grid[i] = CODE_TRANS
    return W, BADGE_HEIGHT, bytes(grid)


def encode_rle(grid: bytes) -> bytes:
    """Compact 5-bit run / 3-bit code RLE stream."""
    out = bytearray()
    n = len(grid)
    i = 0
    while i < n:
        code = grid[i]
        j = i + 1
        while j < n and grid[j] == code:
            j += 1
        run = j - i
        if code == CODE_TRANS:
            while run >= 32:
                blocks = min(256, run // 32)
                out.append(CODE_SKIP_EXT)
                out.append(blocks - 1)
                run -= blocks * 32
        while run > 0:
            chunk = min(32, run)
            out.append(((chunk - 1) << 3) | code)
            run -= chunk
        i = j
    return bytes(out)


def decode_rle(data: bytes, expected_pixels: int) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        b = data[i]
        i += 1
        code = b & 7
        if code == CODE_SKIP_EXT:
            blocks = data[i] + 1
            i += 1
            out.extend(bytes(blocks * 32))
        else:
            run = (b >> 3) + 1
            out.extend(bytes([code]) * run)
    if len(out) != expected_pixels:
        raise ValueError(f'RLE size mismatch: {len(out)} != {expected_pixels}')
    return bytes(out)


def build_atlas() -> tuple[bytes, list[dict]]:
    """Build flat binary atlas consumed by modules/cam_watermark/cam_watermark.c."""
    entries = []
    blobs = bytearray()
    meta = []
    header_bytes = 4 + len(BADGE_SPECS) * 16
    for idx, spec in enumerate(BADGE_SPECS):
        w, h, grid = _render_badge_layers(spec)
        rle = encode_rle(grid)
        assert decode_rle(rle, w * h) == grid
        ay, acb, acr = rgb_to_ycbcr_int(*spec[3])
        ty, tcb, tcr = rgb_to_ycbcr_int(*spec[4])
        off = header_bytes + len(blobs)
        blobs.extend(rle)
        blobs.extend(bytes(-len(blobs) % 4))
        entries.append(struct.pack('<HHBBBBBBBBI',
                                   w, h, ay, acb, acr, 0, ty, tcb, tcr, 0, off))
        meta.append(dict(id=idx, title=spec[2], w=w, h=h, rle_bytes=len(rle)))
    atlas = struct.pack('<I', len(BADGE_SPECS)) + b''.join(entries) + bytes(blobs)
    return atlas, meta


def compute_origin(width: int, height: int, box_w: int, box_h: int,
                   orientation: int, pos: int, frame_mode: int = 0) -> tuple[int, int]:
    """Compute stored top-left (x0, y0) matching date_stamp.py's verified EXIF rotation map.

    When a white border frame (1=Bar, 2=Polaroid) is active, bottom anchors
    automatically center inside the white bottom bar.
    """
    if pos < 0 or pos >= POS_COUNT:
        pos = POS_BL
    hx, vy = POS_GRID[pos]
    mx = width // MARGIN_X_DIVISOR
    my = height // MARGIN_Y_DIVISOR
    ori = orientation if orientation in (ORIENT_CCW, ORIENT_CW) else ORIENT_LANDSCAPE

    if frame_mode in (1, 2) and vy == 2:
        short = min(width, height)
        bot = (short // 10 if frame_mode == 1 else short // 8) & ~1
        if ori == ORIENT_CCW:
            x0 = width - bot + (bot - box_w) // 2
            y0 = my if hx == 0 else (height - box_h) // 2 if hx == 1 else height - my - box_h
        elif ori == ORIENT_CW:
            x0 = (bot - box_w) // 2
            y0 = height - my - box_h if hx == 0 else (height - box_h) // 2 if hx == 1 else my
        else:
            x0 = mx if hx == 0 else (width - box_w) // 2 if hx == 1 else width - mx - box_w
            y0 = height - bot + (bot - box_h) // 2
        return x0 & ~1, y0 & ~1

    if ori == ORIENT_CCW:
        # x = x0 + box_w - 1 - v  (+v = -x),  y = y0 + u  (+u = +y)
        x0 = width - mx - box_w if vy == 0 else (width - box_w) // 2 if vy == 1 else mx
        y0 = my if hx == 0 else (height - box_h) // 2 if hx == 1 else height - my - box_h
    elif ori == ORIENT_CW:
        # x = x0 + v  (+v = +x),  y = y0 + box_h - 1 - u  (+u = -y)
        x0 = mx if vy == 0 else (width - box_w) // 2 if vy == 1 else width - mx - box_w
        y0 = height - my - box_h if hx == 0 else (height - box_h) // 2 if hx == 1 else my
    else:
        # x = x0 + u,  y = y0 + v
        x0 = mx if hx == 0 else (width - box_w) // 2 if hx == 1 else width - mx - box_w
        y0 = my if vy == 0 else (height - box_h) // 2 if vy == 1 else height - my - box_h
    return x0 & ~1, y0 & ~1


def apply_frame(y_plane: bytes, c_plane: bytes, width: int, height: int,
                stride_y: int, stride_c: int, image_format: int,
                atlas: bytes, badge_id: int, orientation: int = ORIENT_LANDSCAPE,
                pos: int = POS_BL, frame_mode: int = 0) -> tuple[bytes, bytes]:
    """Byte-for-byte reference implementation matching modules/cam_watermark/cam_watermark.c."""
    if image_format not in (1, 2) or width < 64 or height < 64:
        return bytes(y_plane), bytes(c_plane)
    count = struct.unpack_from('<I', atlas, 0)[0]
    if badge_id >= count:
        return bytes(y_plane), bytes(c_plane)
    long_side = max(width, height)
    if long_side >= 3600:
        step = 1
    elif long_side >= 1800:
        step = 2
    else:
        return bytes(y_plane), bytes(c_plane)

    w, h, ay, acb, acr, _, ty, tcb, tcr, _, off = struct.unpack_from('<HHBBBBBBBBI', atlas, 4 + badge_id * 16)
    on_white = frame_mode in (1, 2) and POS_GRID[pos if 0 <= pos < POS_COUNT else 0][1] == 2
    if on_white:
        ty, tcb, tcr = 38, 128, 128
    dw = w // step
    dh = h // step
    ori = orientation if orientation in (ORIENT_CCW, ORIENT_CW) else ORIENT_LANDSCAPE
    box_w, box_h = (dh, dw) if ori else (dw, dh)
    x0, y0 = compute_origin(width, height, box_w, box_h, ori, pos, frame_mode)
    if x0 < 0 or y0 < 0 or x0 + box_w > width or y0 + box_h > height:
        return bytes(y_plane), bytes(c_plane)

    y_out = bytearray(y_plane)
    c_out = bytearray(c_plane)
    total = w * h
    pos_px = 0
    ptr = off
    while pos_px < total:
        b = atlas[ptr]
        ptr += 1
        code = b & 7
        if code == CODE_SKIP_EXT:
            blocks = atlas[ptr] + 1
            ptr += 1
            pos_px += blocks * 32
            continue
        run = (b >> 3) + 1
        if code == CODE_TRANS:
            pos_px += run
            continue
        for _ in range(run):
            if pos_px >= total:
                break
            sy = pos_px // w
            sx = pos_px - sy * w
            pos_px += 1
            if step == 2 and ((sx & 1) or (sy & 1)):
                continue
            u = sx // step
            v = sy // step
            if u >= dw or v >= dh:
                continue
            if ori == ORIENT_CW:
                x, y = x0 + v, y0 + dw - 1 - u
            elif ori == ORIENT_CCW:
                x, y = x0 + dh - 1 - v, y0 + u
            else:
                x, y = x0 + u, y0 + v
            yi = y * stride_y + x
            yv = y_out[yi]
            if code == CODE_SHADOW_LO:
                if not on_white:
                    y_out[yi] = (yv * 166) >> 8
            elif code == CODE_SHADOW_HI:
                if not on_white:
                    y_out[yi] = (yv * 96) >> 8
            else:
                if code == CODE_TEXT_HALF:
                    y_out[yi] = (yv + ty) >> 1
                    cb_t, cr_t, half = tcb, tcr, True
                elif code == CODE_TEXT_FULL:
                    y_out[yi] = ty
                    cb_t, cr_t, half = tcb, tcr, False
                elif code == CODE_ACCENT_HALF:
                    y_out[yi] = (yv + ay) >> 1
                    cb_t, cr_t, half = acb, acr, True
                else:
                    y_out[yi] = ay
                    cb_t, cr_t, half = acb, acr, False
                if (x & 1) == 0 and (image_format == 1 or (y & 1) == 0):
                    ci = (y >> 1 if image_format == 2 else y) * stride_c + x
                    if half:
                        c_out[ci] = (c_out[ci] + cb_t) >> 1
                        c_out[ci + 1] = (c_out[ci + 1] + cr_t) >> 1
                    else:
                        c_out[ci] = cb_t
                        c_out[ci + 1] = cr_t
    return bytes(y_out), bytes(c_out)
