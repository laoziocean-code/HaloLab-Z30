# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host model, mobile-style brand logo + EXIF watermark renderer, and RLE codec (v2).

Layout (fixed bottom bar / bottom corners, mirroring Leica/Hasselblad/Xiaomi phone frames):
  - Bottom-Left  : large stylized camera-brand logo mark + simulated camera model name
  - Bottom-Right : live shooting EXIF specs (e.g. '35mm  f/1.8  1/250s  ISO400')
On white borders (Bar: short/11, Polaroid: short/9 + side short/30), both left logo and
right EXIF align vertically centered on the white bottom bar in crisp charcoal ink (Y=38),
preserving authentic brand logo accent colors (Leica red dot, Kodak gold, Hasselblad orange,
Fujifilm crimson, Ricoh red, Nikon yellow). Automatically scales down on smaller JPEGs
and rotates for portrait EXIF using Z30's verified orientation map.
"""
from __future__ import annotations

import struct
from pathlib import Path

from .lut import rgb_to_ycbcr_int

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

# Backward-compatible position constants (v2 fixes layout to Left logo + Right EXIF).
POS_BL, POS_BC, POS_BR, POS_TL, POS_TC, POS_TR, POS_ML, POS_MR = range(8)
POS_COUNT = 8

BADGE_HEIGHT = 204
SUPERSAMPLE = 2

# Compact modern sans-serif EXIF font (appended to atlas with magic 'EXF1').
EXIF_MAGIC = 0x31465845  # 'EXF1'
EXIF_GLYPH_CHARS = '0123456789mf/.sISO -'
EXIF_FONT_HEIGHT = 56
EXIF_GLYPH_STRIDE = 44  # max width stored per glyph header

# 18 camera badges matching camera_profiles IDs 0..17:
# (mark, subtitle, title, accent_rgb, text_rgb, style_kind)
BADGE_SPECS: tuple[tuple[str, str, str, tuple[int, int, int], tuple[int, int, int], str], ...] = (
    ('C1', 'HALOLAB Z30',     'CUSTOM 1',       (236, 198, 120), (246, 244, 238), 'rect'),
    ('C2', 'HALOLAB Z30',     'CUSTOM 2',       (130, 194, 238), (246, 246, 248), 'rect'),
    ('C3', 'HALOLAB Z30',     'CUSTOM 3',       (122, 208, 162), (244, 246, 244), 'rect'),
    ('C4', 'HALOLAB Z30',     'CUSTOM 4',       (238, 152, 118), (246, 244, 238), 'rect'),
    ('C5', 'HALOLAB Z30',     'CUSTOM 5',       (196, 164, 234), (246, 246, 248), 'rect'),
    ('H',  'HASSELBLAD LOOK', 'PORTRAIT',       (240, 122, 42),  (246, 244, 238), 'hassel'),  # 5 Cloud Portrait
    ('N',  'NIKON COLOR',     'SCENERY',        (246, 208, 36),  (246, 244, 238), 'nikon'),   # 6 Cloud Scenery
    ('F',  'CLASSIC CHROME',  'FUJI CC',        (220, 48, 52),   (246, 244, 238), 'fuji'),    # 7 Cloud Classic
    ('A',  'JAPANESE AIRY',   'AIRY DAY',       (82, 186, 228),  (246, 248, 250), 'dot'),     # 8 Cloud Airy
    ('C',  'CINEMA GRADE',    'TEAL ORANGE',    (64, 188, 194),  (246, 244, 238), 'cine'),    # 9 Cloud Cine
    ('M',  'MONOCHROME',      'LEICA M',        (226, 36, 44),   (246, 246, 246), 'leica'),   # 10 Cloud Mono
    ('K',  'PORTRAIT FILM',   'PORTRA 400',     (244, 192, 42),  (246, 244, 238), 'kodak'),   # 11 Portra 400
    ('K',  'COLOR NEGATIVE',  'GOLD 200',       (244, 192, 42),  (246, 244, 238), 'kodak'),   # 12 Gold 200
    ('V3', 'TUNGSTEN CINE',   'VISION3 500T',   (238, 108, 48),  (246, 244, 238), 'cine'),    # 13 Vision3 500T
    ('F',  'STREET NEGATIVE', 'CLASSIC NEG',    (220, 48, 52),   (246, 244, 238), 'fuji'),    # 14 Classic Neg
    ('F',  'SLIDE FILM',      'VELVIA 100',     (220, 48, 52),   (246, 244, 238), 'fuji'),    # 15 Velvia 100
    ('I',  'MONO FILM',       'HP5 PLUS 400',   (40, 40, 42),    (246, 246, 246), 'ilford'),  # 16 HP5 400
    ('GR', 'STREET POSITIVE', 'GR3 POSITIVE',   (226, 52, 48),   (246, 246, 246), 'ricoh'),   # 17 GR3 Positive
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
    """Render (width, height, code_grid) using 2x supersampling for crisp mobile-grade logos."""
    from PIL import Image, ImageDraw, ImageFilter

    mark, subtitle, title, _, _, kind = spec
    s = SUPERSAMPLE
    H = BADGE_HEIGHT * s

    f_mark = _find_font(56 * s if len(mark) <= 1 else 42 * s, bold=True)
    f_sub = _find_font(24 * s, bold=False)
    f_title = _find_font(62 * s, bold=True)

    probe = ImageDraw.Draw(Image.new('L', (16, 16), 0))
    sub_gap = 5 * s
    sub_w = sum((probe.textbbox((0, 0), ch, font=f_sub)[2] - probe.textbbox((0, 0), ch, font=f_sub)[0])
                for ch in subtitle) + sub_gap * max(0, len(subtitle) - 1)
    title_bb = probe.textbbox((0, 0), title, font=f_title)
    title_w = title_bb[2] - title_bb[0]

    emblem_w = 124 * s
    emblem_h = 124 * s
    pad_l = 14 * s
    div_gap = 26 * s
    pad_r = 16 * s
    text_x = pad_l + emblem_w + div_gap + 4 * s + div_gap
    text_w = max(sub_w, title_w)
    W = text_x + text_w + pad_r
    W = (W + s - 1) // s
    W = (W + 1) & ~1
    WS = W * s

    accent_hi = Image.new('L', (WS, H), 0)
    text_hi = Image.new('L', (WS, H), 0)
    da = ImageDraw.Draw(accent_hi)
    dt = ImageDraw.Draw(text_hi)

    ey = (H - emblem_h) // 2
    ex = pad_l

    if kind == 'leica':
        # Iconic Leica red circle with bold crisp white mark inside
        da.ellipse((ex + 2 * s, ey + 2 * s, ex + emblem_w - 2 * s, ey + emblem_h - 2 * s), fill=255)
        m_bb = dt.textbbox((0, 0), mark, font=f_mark)
        mw, mh = m_bb[2] - m_bb[0], m_bb[3] - m_bb[1]
        dt.text((ex + (emblem_w - mw) // 2 - m_bb[0], ey + (emblem_h - mh) // 2 - m_bb[1]), mark, fill=255, font=f_mark)
    elif kind == 'dot':
        da.ellipse((ex + 2 * s, ey + 2 * s, ex + emblem_w - 2 * s, ey + emblem_h - 2 * s), outline=255, width=7 * s)
        m_bb = da.textbbox((0, 0), mark, font=f_mark)
        mw, mh = m_bb[2] - m_bb[0], m_bb[3] - m_bb[1]
        da.text((ex + (emblem_w - mw) // 2 - m_bb[0], ey + (emblem_h - mh) // 2 - m_bb[1]), mark, fill=255, font=f_mark)
    elif kind in ('kodak', 'nikon', 'ricoh'):
        # Bold solid brand block (yellow/red) with crisp high-contrast emblem text
        da.rounded_rectangle((ex, ey, ex + emblem_w, ey + emblem_h), radius=10 * s if kind == 'kodak' else 6 * s, fill=255)
        if kind == 'kodak':
            # Subtle inner notch bar echoing classic film-can badge
            da.rectangle((ex + 10 * s, ey + 10 * s, ex + emblem_w - 10 * s, ey + 18 * s), fill=0)
        m_bb = dt.textbbox((0, 0), mark, font=f_mark)
        mw, mh = m_bb[2] - m_bb[0], m_bb[3] - m_bb[1]
        dt.text((ex + (emblem_w - mw) // 2 - m_bb[0], ey + (emblem_h - mh) // 2 - m_bb[1] + (3 * s if kind == 'kodak' else 0)),
                mark, fill=255, font=f_mark)
    elif kind == 'fuji':
        # Film sprocket emblem with bold crimson accent
        da.rounded_rectangle((ex, ey, ex + emblem_w, ey + emblem_h), radius=14 * s, outline=255, width=7 * s)
        for ty in (ey + 20 * s, ey + 52 * s, ey + 84 * s):
            da.rectangle((ex + 10 * s, ty, ex + 20 * s, ty + 16 * s), fill=255)
            da.rectangle((ex + emblem_w - 20 * s, ty, ex + emblem_w - 10 * s, ty + 16 * s), fill=255)
        m_bb = da.textbbox((0, 0), mark, font=f_mark)
        mw, mh = m_bb[2] - m_bb[0], m_bb[3] - m_bb[1]
        da.text((ex + (emblem_w - mw) // 2 - m_bb[0], ey + (emblem_h - mh) // 2 - m_bb[1]), mark, fill=255, font=f_mark)
    elif kind == 'hassel':
        # Clean Hasselblad-inspired orange double square badge
        da.rectangle((ex, ey, ex + emblem_w, ey + emblem_h), outline=255, width=7 * s)
        da.rectangle((ex + 14 * s, ey + 14 * s, ex + emblem_w - 14 * s, ey + emblem_h - 14 * s), outline=255, width=3 * s)
        m_bb = da.textbbox((0, 0), mark, font=f_mark)
        mw, mh = m_bb[2] - m_bb[0], m_bb[3] - m_bb[1]
        da.text((ex + (emblem_w - mw) // 2 - m_bb[0], ey + (emblem_h - mh) // 2 - m_bb[1]), mark, fill=255, font=f_mark)
    elif kind == 'cine':
        da.rounded_rectangle((ex, ey + 8 * s, ex + emblem_w, ey + emblem_h - 8 * s), radius=10 * s, outline=255, width=7 * s)
        da.rectangle((ex + 8 * s, ey + 22 * s, ex + emblem_w - 8 * s, ey + 29 * s), fill=255)
        da.rectangle((ex + 8 * s, ey + emblem_h - 29 * s, ex + emblem_w - 8 * s, ey + emblem_h - 22 * s), fill=255)
        m_bb = da.textbbox((0, 0), mark, font=f_mark)
        mw, mh = m_bb[2] - m_bb[0], m_bb[3] - m_bb[1]
        da.text((ex + (emblem_w - mw) // 2 - m_bb[0], ey + (emblem_h - mh) // 2 - m_bb[1]), mark, fill=255, font=f_mark)
    elif kind == 'ilford':
        da.rectangle((ex, ey, ex + emblem_w, ey + emblem_h), fill=255)
        m_bb = dt.textbbox((0, 0), mark, font=f_mark)
        mw, mh = m_bb[2] - m_bb[0], m_bb[3] - m_bb[1]
        dt.text((ex + (emblem_w - mw) // 2 - m_bb[0], ey + (emblem_h - mh) // 2 - m_bb[1]), mark, fill=255, font=f_mark)
    else:
        da.rounded_rectangle((ex, ey, ex + emblem_w, ey + emblem_h), radius=10 * s, outline=255, width=6 * s)
        m_bb = da.textbbox((0, 0), mark, font=f_mark)
        mw, mh = m_bb[2] - m_bb[0], m_bb[3] - m_bb[1]
        da.text((ex + (emblem_w - mw) // 2 - m_bb[0], ey + (emblem_h - mh) // 2 - m_bb[1]), mark, fill=255, font=f_mark)

    div_x = pad_l + emblem_w + div_gap
    dt.rectangle((div_x, ey + 6 * s, div_x + 4 * s, ey + emblem_h - 6 * s), fill=255)

    cx = text_x
    sy_pos = ey + 4 * s
    for ch in subtitle:
        bb = dt.textbbox((0, 0), ch, font=f_sub)
        dt.text((cx, sy_pos - bb[1]), ch, fill=255, font=f_sub)
        cx += (bb[2] - bb[0]) + sub_gap

    ty_pos = ey + 46 * s - title_bb[1]
    dt.text((text_x - title_bb[0], ty_pos), title, fill=255, font=f_title)

    # Soft shadow for non-white photo backgrounds
    fg = Image.frombytes(
        'L', (WS, H),
        bytes(max(a, b) for a, b in zip(accent_hi.tobytes(), text_hi.tobytes())),
    )
    fg = fg.resize((W, BADGE_HEIGHT), Image.LANCZOS)
    shadow = fg.filter(ImageFilter.GaussianBlur(radius=3.0))
    # Subtle drop offset
    shadow_shift = Image.new('L', (W, BADGE_HEIGHT), 0)
    shadow_shift.paste(shadow, (0, 2))
    accent = accent_hi.resize((W, BADGE_HEIGHT), Image.LANCZOS).tobytes()
    text = text_hi.resize((W, BADGE_HEIGHT), Image.LANCZOS).tobytes()
    sh = shadow_shift.tobytes()

    grid = bytearray(W * BADGE_HEIGHT)
    for i in range(W * BADGE_HEIGHT):
        t = text[i]
        a = accent[i]
        if t >= 192:
            grid[i] = CODE_TEXT_FULL
        elif t >= 72:
            grid[i] = CODE_TEXT_HALF
        elif a >= 192:
            grid[i] = CODE_ACCENT_FULL
        elif a >= 72:
            grid[i] = CODE_ACCENT_HALF
        elif sh[i] >= 120:
            grid[i] = CODE_SHADOW_HI
        elif sh[i] >= 44:
            grid[i] = CODE_SHADOW_LO
        else:
            grid[i] = CODE_TRANS
    return W, BADGE_HEIGHT, bytes(grid)


def build_exif_font() -> bytes:
    """Pack a crisp 2-bit alpha sans-serif glyph table for live EXIF strings."""
    from PIL import Image, ImageDraw
    s = 2
    H = EXIF_FONT_HEIGHT
    font = _find_font(42 * s, bold=False)
    probe = ImageDraw.Draw(Image.new('L', (16, 16), 0))
    # Align all glyphs to common baseline
    ref_bb = probe.textbbox((0, 0), 'ISO0123456789fm/s', font=font)
    base_y = (H * s - (ref_bb[3] - ref_bb[1])) // 2 - ref_bb[1]

    glyph_blobs: list[bytes] = []
    headers: list[tuple[int, int, int, int]] = []  # char_code, advance_w, bitmap_w, offset
    cur_off = 0
    for ch in EXIF_GLYPH_CHARS:
        if ch == ' ':
            adv = 18
            headers.append((ord(ch), adv, 0, cur_off))
            continue
        bb = probe.textbbox((0, 0), ch, font=font)
        gw = max(8, (bb[2] - bb[0]) + 4 * s)
        img = Image.new('L', (gw, H * s), 0)
        dr = ImageDraw.Draw(img)
        dr.text((2 * s - bb[0], base_y), ch, fill=255, font=font)
        sm = img.resize((max(4, gw // s), H), Image.LANCZOS)
        w, h = sm.size
        # Pack 4 pixels per byte (2-bit alpha: 0=trans, 1=shadow/soft, 2=half, 3=full)
        raw = sm.tobytes()
        packed = bytearray()
        for y in range(h):
            for x in range(0, w, 4):
                b = 0
                for k in range(4):
                    if x + k < w:
                        v = raw[y * w + x + k]
                        lvl = 3 if v >= 190 else (2 if v >= 110 else (1 if v >= 45 else 0))
                        b |= (lvl << (k * 2))
                packed.append(b)
        headers.append((ord(ch), w + 3, w, cur_off))
        glyph_blobs.append(bytes(packed))
        cur_off += len(packed)

    hdr = bytearray(struct.pack('<III', EXIF_MAGIC, H, len(headers)))
    for code, adv, bw, off in headers:
        hdr += struct.pack('<BBHI', code, adv, bw, off)
    return bytes(hdr) + b''.join(glyph_blobs)


def encode_rle(grid: bytes) -> bytes:
    out = bytearray()
    n = len(grid)
    i = 0
    while i < n:
        c = grid[i]
        j = i + 1
        while j < n and grid[j] == c:
            j += 1
        run = j - i
        if c == CODE_TRANS:
            while run >= 32:
                blocks = min(256, run // 32)
                out.append(CODE_SKIP_EXT)
                out.append(blocks - 1)
                run -= blocks * 32
        while run > 0:
            take = min(32, run)
            out.append(((take - 1) << 3) | c)
            run -= take
        i = j
    return bytes(out)


def decode_rle(data: bytes, expected_pixels: int) -> bytes:
    out = bytearray()
    i = 0
    n = len(data)
    while i < n and len(out) < expected_pixels:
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
    if len(out) > expected_pixels:
        del out[expected_pixels:]
    return bytes(out)


def build_atlas() -> tuple[bytes, list[dict]]:
    """Build atlas binary: u32 count, u32 exif_off, 18 x 16B entries, badge RLEs, EXIF font."""
    entries = bytearray()
    payload = bytearray()
    meta = []
    for idx, spec in enumerate(BADGE_SPECS):
        w, h, grid = _render_badge_layers(spec)
        rle = encode_rle(grid)
        ay, acb, acr = rgb_to_ycbcr_int(*spec[3])
        ty, tcb, tcr = rgb_to_ycbcr_int(*spec[4])
        off_rel = len(payload)
        payload += rle
        entries += struct.pack('<HHBBBBBBBB I', w, h, ty, tcb, tcr, ay, acb, acr, 0, 0, off_rel)
        meta.append(dict(id=idx, title=spec[2], width=w, height=h, rle_bytes=len(rle)))

    exif_blob = build_exif_font()
    # Pad header + entries + payload to 4 bytes before appending EXF1 font table
    base_len = 8 + len(entries)
    while (base_len + len(payload)) & 3:
        payload += b'\0'
    exif_off = base_len + len(payload)
    # Rebase badge entry offsets to start of atlas
    rebased = bytearray()
    for i in range(len(BADGE_SPECS)):
        row = bytearray(entries[i * 16:(i + 1) * 16])
        off_rel = struct.unpack_from('<I', row, 12)[0]
        struct.pack_into('<I', row, 12, base_len + off_rel)
        rebased += row
    atlas = struct.pack('<II', len(BADGE_SPECS), exif_off) + bytes(rebased) + bytes(payload) + exif_blob
    return atlas, meta


def _format_exif_text(focal_num: int, focal_den: int, f_num: int, f_den: int,
                      exp_num: int, exp_den: int, iso: int) -> str:
    parts = []
    if focal_num > 0 and focal_den > 0:
        mm10 = (focal_num * 10 + focal_den // 2) // focal_den
        if mm10 % 10 == 0:
            parts.append(f'{mm10 // 10}mm')
        else:
            parts.append(f'{mm10 // 10}.{mm10 % 10}mm')
    if f_num > 0 and f_den > 0:
        f10 = (f_num * 10 + f_den // 2) // f_den
        if f10 >= 10:
            parts.append(f'f/{f10 // 10}.{f10 % 10}')
    if exp_num > 0 and exp_den > 0:
        if exp_num < exp_den:
            denom = (exp_den + exp_num // 2) // exp_num
            parts.append(f'1/{denom}s')
        else:
            s10 = (exp_num * 10 + exp_den // 2) // exp_den
            if s10 % 10 == 0:
                parts.append(f'{s10 // 10}s')
            else:
                parts.append(f'{s10 // 10}.{s10 % 10}s')
    if iso > 0:
        parts.append(f'ISO{iso}')
    return '  '.join(parts)


def compute_origin(width: int, height: int, box_w: int, box_h: int,
                   orientation: int, pos: int = POS_BL, frame_mode: int = 0) -> tuple[int, int]:
    """Bottom-left / Bottom-right anchor inside white frame bar (or photo corner)."""
    # Force left/right corners along real physical bottom edge
    if orientation == ORIENT_CCW:
        up_w, up_h = height, width
    elif orientation == ORIENT_CW:
        up_w, up_h = height, width
    else:
        up_w, up_h = width, height

    up_bw, up_bh = (box_h, box_w) if orientation in (ORIENT_CCW, ORIENT_CW) else (box_w, box_h)
    margin_x = max(12, up_w // MARGIN_X_DIVISOR)
    margin_y = max(10, up_h // MARGIN_Y_DIVISOR)
    if frame_mode in (1, 2):
        short = min(width, height)
        bot = (short // 11 if frame_mode == 1 else short // 9) & ~1
        if bot >= up_bh:
            margin_y = (bot - up_bh) // 2
        else:
            margin_y = max(2, (bot - up_bh) // 2)
        if frame_mode == 2:
            side = (short // 30) & ~1
            margin_x = max(margin_x, side)

    # Left vs Right based on pos == POS_BR (in upright coords!)
    if pos == POS_BR:
        ux = up_w - margin_x - up_bw
    else:
        ux = margin_x
    uy = up_h - margin_y - up_bh

    if orientation == ORIENT_CCW:
        x0 = up_h - 1 - uy - (up_bh - 1)
        y0 = ux
    elif orientation == ORIENT_CW:
        x0 = uy
        y0 = up_w - 1 - ux - (up_bw - 1)
    else:
        x0 = ux
        y0 = uy
    x0 = max(0, min(width - box_w, x0)) & ~1
    y0 = max(0, min(height - box_h, y0)) & ~1
    return x0, y0


def apply_frame(y_plane: bytes, c_plane: bytes, width: int, height: int,
                pitch_y: int, pitch_c: int, fmt: int, atlas: bytes,
                badge_id: int, orientation: int, pos: int = POS_BL,
                frame_mode: int = 0, exif: tuple[int, int, int, int, int, int, int] = (0, 0, 0, 0, 0, 0, 0)) -> tuple[bytes, bytes]:
    """Reference renderer matching modules/cam_watermark/cam_watermark.c (v2)."""
    count, exif_off = struct.unpack_from('<II', atlas, 0)
    if not (0 <= badge_id < count):
        return y_plane, c_plane
    w, h, ty, tcb, tcr, ay, acb, acr, _, _, off = struct.unpack_from('<HHBBBBBBBB I', atlas, 8 + badge_id * 16)
    on_white = frame_mode in (1, 2)
    if on_white:
        ty, tcb, tcr = 38, 128, 128

    long_side = max(width, height)
    step = 1 if long_side >= 3200 else 2
    dw, dh = (w // step), (h // step)
    if orientation in (ORIENT_CCW, ORIENT_CW):
        box_w, box_h = dh, dw
    else:
        box_w, box_h = dw, dh

    y_out = bytearray(y_plane)
    c_out = bytearray(c_plane)
    is_420 = (fmt == 2)

    # 1. Left brand logo + model badge
    x0, y0 = compute_origin(width, height, box_w, box_h, orientation, POS_BL, frame_mode)
    if x0 >= 0 and y0 >= 0 and x0 + box_w <= width and y0 + box_h <= height:
        grid = decode_rle(atlas[off:], w * h)
        for sy in range(0, h, step):
            v = sy // step
            if v >= dh:
                break
            row_base = sy * w
            for sx in range(0, w, step):
                u = sx // step
                if u >= dw:
                    break
                code = grid[row_base + sx]
                if code == CODE_TRANS:
                    continue
                if orientation == ORIENT_CW:
                    x, y = x0 + v, y0 + dw - 1 - u
                elif orientation == ORIENT_CCW:
                    x, y = x0 + dh - 1 - v, y0 + u
                else:
                    x, y = x0 + u, y0 + v
                yi = y * pitch_y + x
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
                        ct, cr_t, half = tcb, tcr, True
                    elif code == CODE_TEXT_FULL:
                        y_out[yi] = ty
                        ct, cr_t, half = tcb, tcr, False
                    elif code == CODE_ACCENT_HALF:
                        y_out[yi] = (yv + ay) >> 1
                        ct, cr_t, half = acb, acr, True
                    else:
                        y_out[yi] = ay
                        ct, cr_t, half = acb, acr, False
                    if (x & 1) == 0 and ((not is_420) or ((y & 1) == 0)):
                        ci = (y >> 1 if is_420 else y) * pitch_c + x
                        if half:
                            c_out[ci] = (c_out[ci] + ct) >> 1
                            c_out[ci + 1] = (c_out[ci + 1] + cr_t) >> 1
                        else:
                            c_out[ci] = ct
                            c_out[ci + 1] = cr_t

    # 2. Right EXIF line (e.g. "35mm  f/1.8  1/250s  ISO400")
    exif_str = _format_exif_text(*exif)
    if exif_str and exif_off + 12 <= len(atlas):
        magic, gh, gcnt = struct.unpack_from('<III', atlas, exif_off)
        if magic == EXIF_MAGIC:
            gmap = {}
            tbl_base = exif_off + 12
            bm_base = tbl_base + gcnt * 8
            for gi in range(gcnt):
                cc, adv, bw, goff = struct.unpack_from('<BBHI', atlas, tbl_base + gi * 8)
                gmap[chr(cc)] = (adv, bw, bm_base + goff)
            total_w = sum(gmap[ch][0] for ch in exif_str if ch in gmap)
            es = 2 if long_side >= 3200 else 1
            edw, edh = total_w * es // 2, gh * es // 2
            # Align right side on same physical bottom bar midline
            ebox_w, ebox_h = (edh, edw) if orientation in (ORIENT_CCW, ORIENT_CW) else (edw, edh)
            ex0, ey0 = compute_origin(width, height, ebox_w, ebox_h, orientation, POS_BR, frame_mode)
            if ex0 >= 0 and ey0 >= 0 and ex0 + ebox_w <= width and ey0 + ebox_h <= height:
                cur_u = 0
                for ch in exif_str:
                    if ch not in gmap:
                        continue
                    adv, bw, gaddr = gmap[ch]
                    if bw > 0:
                        for gy in range(gh):
                            v = gy * es // 2
                            if v >= edh:
                                break
                            row_bytes = (bw + 3) // 4
                            for gx in range(bw):
                                byte = atlas[gaddr + gy * row_bytes + (gx >> 2)]
                                lvl = (byte >> ((gx & 3) * 2)) & 3
                                if lvl == 0:
                                    continue
                                u = (cur_u + gx) * es // 2
                                if u >= edw:
                                    continue
                                if orientation == ORIENT_CW:
                                    x, y = ex0 + v, ey0 + edw - 1 - u
                                elif orientation == ORIENT_CCW:
                                    x, y = ex0 + edh - 1 - v, ey0 + u
                                else:
                                    x, y = ex0 + u, ey0 + v
                                yi = y * pitch_y + x
                                yv = y_out[yi]
                                if on_white:
                                    alpha = (0, 85, 175, 255)[lvl]
                                    y_out[yi] = (yv * (256 - alpha) + 38 * alpha) >> 8
                                else:
                                    alpha = (0, 75, 165, 245)[lvl]
                                    y_out[yi] = (yv * (256 - alpha) + 244 * alpha) >> 8
                    cur_u += adv

    return bytes(y_out), bytes(c_out)
