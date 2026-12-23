# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host model, classic camera-brand logo + dual-line EXIF/date watermark (v3).

Layout (fixed bottom bar / bottom corners, mirroring Leica/Hasselblad/Xiaomi frames):
  - Bottom-Left  : large classic camera/film brand logo + simulated model name
  - Bottom-Right : two-line modern sans-serif block:
                     Line 1 (Bold)    : '21mm  f/4.0  1/30s  ISO800'
                     Line 2 (Regular) : '2026.12.19  20:41'
On white borders (Bar: short/11, Polaroid: short/9 + side short/30), both sides
vertically center in the white bottom bar, scaling down automatically on narrow
bars (e.g. 2.39:1 / 65:24). White-on-color emblem pixels (Ilford, Leica red dot,
Kodak, Nikon, Ricoh GR) stay crisp white via ent[10] (keep_white_x4), while the
model title turns crisp charcoal ink (Y=38). On frameless photos, soft drop
shadows sit beneath both the brand badge and both EXIF/date lines.
"""
from __future__ import annotations

import math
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

MARGIN_X_DIVISOR = 26
MARGIN_Y_DIVISOR = 20
ORIENT_LANDSCAPE, ORIENT_CCW, ORIENT_CW = 0, 1, 2

POS_BL, POS_BC, POS_BR, POS_TL, POS_TC, POS_TR, POS_ML, POS_MR = range(8)
POS_COUNT = 8

BADGE_HEIGHT = 276
SUPERSAMPLE = 2

# Dual-line modern sans-serif font table (appended to atlas with magic 'EXF2').
EXIF_MAGIC = 0x32465845  # 'EXF2'
EXIF_CHARS_MAIN = '0123456789mf/.sISO -'
EXIF_CHARS_DATE = '0123456789.: -'
EXIF_MAIN_H = 82
EXIF_DATE_H = 50

# 18 classic camera-brand badges matching camera_profiles IDs 0..17:
# (subtitle, title, accent_rgb, text_rgb, logo_kind, keep_emblem_white)
BADGE_SPECS: tuple[tuple[str, str, tuple[int, int, int], tuple[int, int, int], str, bool], ...] = (
    ('HALOLAB Z30',     'CUSTOM 1',       (234, 194, 112), (248, 246, 242), 'aperture',   False),
    ('HALOLAB Z30',     'CUSTOM 2',       (122, 188, 236), (248, 248, 250), 'aperture',   False),
    ('HALOLAB Z30',     'CUSTOM 3',       (116, 206, 158), (246, 248, 246), 'aperture',   False),
    ('HALOLAB Z30',     'CUSTOM 4',       (236, 146, 112), (248, 246, 242), 'aperture',   False),
    ('HALOLAB Z30',     'CUSTOM 5',       (194, 160, 232), (248, 248, 250), 'aperture',   False),
    ('HASSELBLAD LOOK', 'C-HASSY-PORT',   (240, 116, 36),  (248, 246, 242), 'hasselblad', False),  # 5
    ('NIKON Z COLOR',   'C-NIKON-SCENE',  (246, 206, 24),  (248, 246, 242), 'nikon',      True),   # 6
    ('CLASSIC CHROME',  'C-FUJI-CC',      (220, 38, 44),   (248, 246, 242), 'fujifilm',   True),   # 7
    ('JAPANESE AIRY',   'C-FUJI-AIRY',    (72, 178, 224),  (248, 250, 252), 'fujifilm',   True),   # 8
    ('CINEMA GRADE',    'C-ARRI-TEAL',    (36, 152, 214),  (248, 250, 252), 'arri',       True),   # 9
    ('M-TONE COLOR',    'C-LEICA-MTONE',  (224, 30, 38),   (248, 248, 248), 'leica',      True),   # 10
    ('PORTRAIT FILM',   'PORTRA 400',     (232, 42, 34),   (248, 246, 242), 'kodak',      True),   # 11
    ('COLOR NEGATIVE',  'GOLD 200',       (232, 42, 34),   (248, 246, 242), 'kodak',      True),   # 12
    ('TUNGSTEN CINE',   'VISION3 500T',   (232, 42, 34),   (248, 246, 242), 'kodak',      True),   # 13
    ('STREET NEGATIVE', 'CLASSIC NEG',    (220, 38, 44),   (248, 246, 242), 'fujifilm',   True),   # 14
    ('SLIDE FILM',      'VELVIA 100',     (220, 38, 44),   (248, 246, 242), 'fujifilm',   True),   # 15
    ('SILVER GELATIN',  'HP5 PLUS 400',   (26, 26, 28),    (248, 248, 248), 'ilford',     True),   # 16
    ('STREET POSITIVE', 'GR3 POSITIVE',   (216, 38, 38),   (248, 248, 248), 'ricoh_gr',   True),   # 17
)


def _find_font(size: int, *, bold: bool = True, italic: bool = False, serif: bool = False):
    from PIL import ImageFont
    if serif and bold and italic:
        cands = (r'C:\Windows\Fonts\georgiaz.ttf', r'C:\Windows\Fonts\timesbi.ttf', r'C:\Windows\Fonts\segoeuiz.ttf')
    elif bold and italic:
        cands = (r'C:\Windows\Fonts\segoeuiz.ttf', r'C:\Windows\Fonts\arialbi.ttf', r'C:\Windows\Fonts\georgiaz.ttf')
    elif bold:
        cands = (r'C:\Windows\Fonts\segoeuib.ttf', r'C:\Windows\Fonts\arialbd.ttf', r'C:\Windows\Fonts\consolab.ttf')
    else:
        cands = (r'C:\Windows\Fonts\segoeui.ttf', r'C:\Windows\Fonts\arial.ttf', r'C:\Windows\Fonts\consola.ttf')
    for p in cands:
        if Path(p).is_file():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def _draw_emblem(da, dt, kind: str, ex: int, ey: int, ew: int, eh: int, s: int) -> None:
    """Draw classic, instantly recognizable camera/film brand emblems at 2x supersample."""
    cx = ex + ew // 2
    cy = ey + eh // 2
    if kind == 'leica':
        # Iconic Leica red circle with classic bold italic 'Leica' script wordmark
        r = min(ew, eh) // 2 - 2 * s
        da.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
        f_leica = _find_font(int(r * 0.68), bold=True, italic=True, serif=True)
        txt = 'Leica'
        bb = dt.textbbox((0, 0), txt, font=f_leica)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        tx = cx - tw // 2 - bb[0]
        ty = cy - th // 2 - bb[1] - 2 * s
        dt.text((tx, ty), txt, fill=255, font=f_leica)
        # Signature script loop flourish beneath 'Leica'
        dt.arc((cx - int(r * 0.62), cy + int(r * 0.14), cx + int(r * 0.56), cy + int(r * 0.52)),
               start=15, end=170, fill=255, width=max(2, 3 * s))

    elif kind == 'kodak':
        # Classic Kodak geometric red square badge with iconic negative-space 'K'
        pad = 6 * s
        x0, y0, x1, y1 = ex + pad, ey + pad, ex + ew - pad, ey + eh - pad
        rad = 14 * s
        da.rounded_rectangle((x0, y0, x1, y1), radius=rad, fill=255)
        # Classic Kodak K built from bold geometric blocks (white inside red badge)
        w = x1 - x0
        h = y1 - y0
        # Left vertical pillar
        px0 = x0 + int(w * 0.18)
        px1 = x0 + int(w * 0.36)
        dt.rectangle((px0, y0 + int(h * 0.16), px1, y1 - int(h * 0.16)), fill=255)
        # Upper diagonal wing (classic chamfered Kodak arm)
        dt.polygon([
            (px1 + int(w * 0.04), y0 + int(h * 0.44)),
            (x0 + int(w * 0.72), y0 + int(h * 0.16)),
            (x0 + int(w * 0.86), y0 + int(h * 0.16)),
            (x0 + int(w * 0.86), y0 + int(h * 0.28)),
            (px1 + int(w * 0.12), y0 + int(h * 0.52)),
        ], fill=255)
        # Lower diagonal leg
        dt.polygon([
            (px1 + int(w * 0.04), y0 + int(h * 0.52)),
            (x0 + int(w * 0.86), y1 - int(h * 0.26)),
            (x0 + int(w * 0.86), y1 - int(h * 0.16)),
            (x0 + int(w * 0.68), y1 - int(h * 0.16)),
            (px1 + int(w * 0.02), y0 + int(h * 0.62)),
        ], fill=255)
        # Classic top micro-notch accent bar
        dt.rectangle((x0 + int(w * 0.18), y0 + int(h * 0.07), x0 + int(w * 0.86), y0 + int(h * 0.11)), fill=255)

    elif kind == 'fujifilm':
        # Classic Fujifilm crimson beveled banner with bold white wordmark & notch bar
        h_box = int(eh * 0.54)
        by0 = cy - h_box // 2
        by1 = by0 + h_box
        bx0 = ex + 2 * s
        bx1 = ex + ew - 2 * s
        da.rectangle((bx0, by0, bx1, by1), fill=255)
        # Top/bottom thin film border framing lines
        da.rectangle((bx0, by0 - 14 * s, bx1, by0 - 5 * s), fill=255)
        da.rectangle((bx0, by1 + 5 * s, bx1, by1 + 14 * s), fill=255)
        # Classic diagonal slash accent in top-left corner
        dt.polygon([(bx0 + 4 * s, by0 + 4 * s), (bx0 + 22 * s, by0 + 4 * s),
                    (bx0 + 8 * s, by0 + 22 * s), (bx0 + 4 * s, by0 + 22 * s)], fill=255)
        f_fj = _find_font(int(h_box * 0.42), bold=True)
        txt = 'FUJIFILM'
        bb = dt.textbbox((0, 0), txt, font=f_fj)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        tx = cx - tw // 2 - bb[0]
        ty = cy - th // 2 - bb[1]
        dt.text((tx, ty), txt, fill=255, font=f_fj)

    elif kind == 'nikon':
        # Classic Nikon yellow tilted sun-ray badge with bold italic wordmark
        pad = 6 * s
        x0, y0, x1, y1 = ex + pad, ey + pad, ex + ew - pad, ey + eh - pad
        da.rounded_rectangle((x0, y0, x1, y1), radius=12 * s, fill=255)
        # Diagonal light bands (carved out in white/text layer to echo Nikon's iconic stripes)
        for frac, thick in ((0.18, 0.05), (0.31, 0.06), (0.45, 0.07)):
            yy = y0 + int((y1 - y0) * frac)
            dt.polygon([
                (x0, yy + int(12 * s)),
                (x1, yy - int(18 * s)),
                (x1, yy - int(18 * s) + int((y1 - y0) * thick)),
                (x0, yy + int(12 * s) + int((y1 - y0) * thick)),
            ], fill=255)
        f_nk = _find_font(int((x1 - x0) * 0.30), bold=True, italic=True)
        txt = 'Nikon'
        bb = dt.textbbox((0, 0), txt, font=f_nk)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        # High-contrast placement near bottom half of yellow square
        tx = cx - tw // 2 - bb[0]
        ty = y1 - th - int(16 * s) - bb[1]
        # Use accent cutout shadow so white wordmark pops inside yellow block
        da.rectangle((tx - 4 * s, ty + bb[1] - 3 * s, tx + tw + 4 * s, ty + bb[1] + th + 3 * s), fill=255)
        dt.text((tx, ty), txt, fill=255, font=f_nk)

    elif kind == 'hasselblad':
        # Authentic Hasselblad italic 'H' monogram with protruding left crossbar (measured 17.5 deg slant)
        H = int(eh * 0.76)
        W = H * 1.24
        oy = cy - H / 2.0
        ox = cx - W / 2.0 + 3 * s
        slant = 0.316   # dx per dy moving downward toward the left
        sw = 0.236 * H  # vertical stroke width
        gap = 0.373 * H # inner horizontal gap between the two strokes
        bar_y0 = oy + 0.485 * H
        bar_y1 = oy + 0.578 * H
        left_top = ox + 0.316 * H

        def _leg(top_x0):
            dx = slant * H
            return [
                (top_x0, oy),
                (top_x0 + sw, oy),
                (top_x0 + sw - dx, oy + H),
                (top_x0 - dx, oy + H),
            ]

        # Left & right slanted stems (text layer: white on dark frames, black on white frames)
        dt.polygon(_leg(left_top), fill=255)
        dt.polygon(_leg(left_top + sw + gap), fill=255)
        # Signature protruding left crossbar (slant-matched outer ends)
        bar_lx0 = ox + 0.01 * H
        bar_dx = slant * (bar_y1 - bar_y0)
        bar_rx_top = left_top + sw + gap - slant * (bar_y0 - oy) + 2 * s
        bar_rx_bot = left_top + sw + gap - slant * (bar_y1 - oy) + 2 * s
        dt.polygon([
            (bar_lx0, bar_y0),
            (bar_rx_top, bar_y0),
            (bar_rx_bot, bar_y1),
            (bar_lx0 - bar_dx, bar_y1),
        ], fill=255)

    elif kind == 'ilford':
        # Classic Ilford darkroom solid rectangle with stark white bold 'ILFORD'
        h_box = int(eh * 0.56)
        by0 = cy - h_box // 2
        by1 = by0 + h_box
        bx0 = ex + 2 * s
        bx1 = ex + ew - 2 * s
        da.rectangle((bx0, by0, bx1, by1), fill=255)
        f_il = _find_font(int(h_box * 0.48), bold=True)
        txt = 'ILFORD'
        bb = dt.textbbox((0, 0), txt, font=f_il)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        dt.text((cx - tw // 2 - bb[0], cy - th // 2 - bb[1]), txt, fill=255, font=f_il)

    elif kind == 'ricoh_gr':
        # Iconic Ricoh GR red-bordered chamfered street badge with bold white 'GR'
        pad = 6 * s
        x0, y0, x1, y1 = ex + pad, ey + int(eh * 0.14), ex + ew - pad, ey + int(eh * 0.86)
        da.rounded_rectangle((x0, y0, x1, y1), radius=10 * s, fill=255)
        f_gr = _find_font(int((y1 - y0) * 0.62), bold=True)
        txt = 'GR'
        bb = dt.textbbox((0, 0), txt, font=f_gr)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        dt.text((cx - tw // 2 - bb[0], cy - th // 2 - bb[1]), txt, fill=255, font=f_gr)
        # Signature red ring accent bar below letters
        dt.rectangle((x0 + 18 * s, y1 - 12 * s, x1 - 18 * s, y1 - 8 * s), fill=255)

    elif kind == 'arri':
        # Classic ARRI cinema camera emblem: solid blue rounded badge with bold white 'ARRI'
        h_box = int(eh * 0.56)
        by0 = cy - h_box // 2
        by1 = by0 + h_box
        bx0 = ex + 2 * s
        bx1 = ex + ew - 2 * s
        da.rounded_rectangle((bx0, by0, bx1, by1), radius=10 * s, fill=255)
        f_ar = _find_font(int(h_box * 0.50), bold=True)
        txt = 'ARRI'
        bb = dt.textbbox((0, 0), txt, font=f_ar)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        dt.text((cx - tw // 2 - bb[0], cy - th // 2 - bb[1]), txt, fill=255, font=f_ar)
        # Signature clean horizontal underline bar
        dt.rectangle((bx0 + 18 * s, by1 - 12 * s, bx1 - 18 * s, by1 - 8 * s), fill=255)

    elif kind == 'cinema':
        # 35mm cinema sprocket frame with bold '35mm' / film strip mark
        x0, y0, x1, y1 = ex + 4 * s, ey + int(eh * 0.10), ex + ew - 4 * s, ey + int(eh * 0.90)
        da.rounded_rectangle((x0, y0, x1, y1), radius=10 * s, outline=255, width=7 * s)
        for fy in (y0 + 14 * s, cy - 8 * s, y1 - 30 * s):
            da.rectangle((x0 + 10 * s, fy, x0 + 21 * s, fy + 16 * s), fill=255)
            da.rectangle((x1 - 21 * s, fy, x1 - 10 * s, fy + 16 * s), fill=255)
        f_c = _find_font(int((y1 - y0) * 0.34), bold=True)
        txt = '35'
        bb = da.textbbox((0, 0), txt, font=f_c)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        da.text((cx - tw // 2 - bb[0], cy - th // 2 - bb[1]), txt, fill=255, font=f_c)

    else:
        # HaloLab custom 6-blade geometric aperture emblem
        r_out = min(ew, eh) // 2 - 4 * s
        r_in = int(r_out * 0.42)
        da.ellipse((cx - r_out, cy - r_out, cx + r_out, cy + r_out), outline=255, width=7 * s)
        da.ellipse((cx - r_in, cy - r_in, cx + r_in, cy + r_in), outline=255, width=4 * s)
        for k in range(6):
            ang = k * math.pi / 3.0
            ax = cx + int(math.cos(ang) * r_in)
            ay = cy + int(math.sin(ang) * r_in)
            bx = cx + int(math.cos(ang + 0.58) * (r_out - 4 * s))
            by = cy + int(math.sin(ang + 0.58) * (r_out - 4 * s))
            da.line((ax, ay, bx, by), fill=255, width=5 * s)


def _render_badge_layers(spec):
    """Render (width, height, code_grid, keep_white_x4) using 2x supersampling."""
    from PIL import Image, ImageDraw, ImageFilter

    subtitle, title, _, _, kind, keep_emblem_white = spec
    s = SUPERSAMPLE
    H = BADGE_HEIGHT * s

    f_sub = _find_font(30 * s, bold=False)
    f_title = _find_font(82 * s, bold=True)

    probe = ImageDraw.Draw(Image.new('L', (16, 16), 0))
    sub_gap = 6 * s
    sub_w = sum((probe.textbbox((0, 0), ch, font=f_sub)[2] - probe.textbbox((0, 0), ch, font=f_sub)[0])
                for ch in subtitle) + sub_gap * max(0, len(subtitle) - 1)
    title_bb = probe.textbbox((0, 0), title, font=f_title)
    title_w = title_bb[2] - title_bb[0]

    # Wide emblems for wordmark brands (FUJIFILM, ILFORD), square for classic marks
    emblem_h = 224 * s
    emblem_w = (278 if kind in ('fujifilm', 'ilford', 'arri') else 224) * s
    pad_l = 12 * s
    div_gap = 32 * s
    pad_r = 14 * s
    div_x = pad_l + emblem_w + div_gap
    text_x = div_x + 6 * s + div_gap
    text_w = max(sub_w, title_w)
    W = (text_x + text_w + pad_r + s - 1) // s
    W = (W + 3) & ~3
    WS = W * s

    accent_hi = Image.new('L', (WS, H), 0)
    text_hi = Image.new('L', (WS, H), 0)
    da = ImageDraw.Draw(accent_hi)
    dt = ImageDraw.Draw(text_hi)

    ey = (H - emblem_h) // 2
    ex = pad_l
    _draw_emblem(da, dt, kind, ex, ey, emblem_w, emblem_h, s)

    # Vertical hairline divider
    dt.rectangle((div_x, ey + 18 * s, div_x + 5 * s, ey + emblem_h - 18 * s), fill=255)

    # Subtitle (top) & bold model title (bottom), vertically balanced with emblem
    sub_top = dt.textbbox((0, 0), subtitle, font=f_sub)[1]
    cx = text_x
    sy_pos = ey + 28 * s
    for ch in subtitle:
        bb = dt.textbbox((0, 0), ch, font=f_sub)
        dt.text((cx - bb[0], sy_pos - sub_top), ch, fill=255, font=f_sub)
        cx += (bb[2] - bb[0]) + sub_gap

    ty_pos = ey + 86 * s - title_bb[1]
    dt.text((text_x - title_bb[0], ty_pos), title, fill=255, font=f_title)

    # Soft diffused drop shadow for bright frameless scenes
    fg = Image.frombytes(
        'L', (WS, H),
        bytes(max(a, b) for a, b in zip(accent_hi.tobytes(), text_hi.tobytes())),
    )
    fg = fg.resize((W, BADGE_HEIGHT), Image.LANCZOS)
    shadow = fg.filter(ImageFilter.GaussianBlur(radius=6.0))
    shadow_shift = Image.new('L', (W, BADGE_HEIGHT), 0)
    shadow_shift.paste(shadow, (1, 2))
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
        elif sh[i] >= 100:
            grid[i] = CODE_SHADOW_HI
        elif sh[i] >= 36:
            grid[i] = CODE_SHADOW_LO
        else:
            grid[i] = CODE_TRANS

    keep_white_x = ((pad_l + emblem_w + 8 * s) // s) if keep_emblem_white else 0
    keep_white_x4 = min(255, (keep_white_x + 3) // 4)
    return W, BADGE_HEIGHT, bytes(grid), keep_white_x4


def _pack_font_subtable(chars: str, height: int, font_px: int, *, bold: bool) -> bytes:
    from PIL import Image, ImageDraw
    s = 2
    font = _find_font(font_px * s, bold=bold)
    probe = ImageDraw.Draw(Image.new('L', (16, 16), 0))
    ref_bb = probe.textbbox((0, 0), 'ISO0123456789fm/s.:', font=font)
    base_y = (height * s - (ref_bb[3] - ref_bb[1])) // 2 - ref_bb[1]

    glyph_blobs: list[bytes] = []
    headers: list[tuple[int, int, int, int]] = []
    cur_off = 0
    for ch in chars:
        if ch == ' ':
            adv = max(12, font_px // 2)
            headers.append((ord(ch), adv, 0, cur_off))
            continue
        bb = probe.textbbox((0, 0), ch, font=font)
        gw = max(8, (bb[2] - bb[0]) + 4 * s)
        img = Image.new('L', (gw, height * s), 0)
        dr = ImageDraw.Draw(img)
        dr.text((2 * s - bb[0], base_y), ch, fill=255, font=font)
        sm = img.resize((max(4, gw // s), height), Image.LANCZOS)
        w, h = sm.size
        raw = sm.tobytes()
        packed = bytearray()
        for y in range(h):
            for x in range(0, w, 4):
                b = 0
                for k in range(4):
                    if x + k < w:
                        v = raw[y * w + x + k]
                        lvl = 3 if v >= 188 else (2 if v >= 106 else (1 if v >= 42 else 0))
                        b |= (lvl << (k * 2))
                packed.append(b)
        headers.append((ord(ch), w + 3, w, cur_off))
        glyph_blobs.append(bytes(packed))
        cur_off += len(packed)

    hdr = bytearray(struct.pack('<II', height, len(headers)))
    for code, adv, bw, off in headers:
        hdr += struct.pack('<BBHI', code, adv, bw, off)
    return bytes(hdr) + b''.join(glyph_blobs)


def build_exif_font() -> bytes:
    """Pack EXF2 dual-line glyph tables: <III magic, main_off, date_off + subtables."""
    main_tbl = _pack_font_subtable(EXIF_CHARS_MAIN, EXIF_MAIN_H, 64, bold=True)
    date_tbl = _pack_font_subtable(EXIF_CHARS_DATE, EXIF_DATE_H, 38, bold=False)
    main_off = 12
    pad = (-len(main_tbl)) & 3
    date_off = main_off + len(main_tbl) + pad
    return struct.pack('<III', EXIF_MAGIC, main_off, date_off) + main_tbl + bytes(pad) + date_tbl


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
    """Build v3 atlas: u32 count, u32 exif_off, 18 x 16B entries, RLEs, EXF2."""
    entries = bytearray()
    payload = bytearray()
    meta = []
    for idx, spec in enumerate(BADGE_SPECS):
        w, h, grid, keep_white_x4 = _render_badge_layers(spec)
        rle = encode_rle(grid)
        ay, acb, acr = rgb_to_ycbcr_int(*spec[2])
        ty, tcb, tcr = rgb_to_ycbcr_int(*spec[3])
        off_rel = len(payload)
        payload += rle
        # ent[10] = keep_white_x4 (emblem internal white pixels stay white on white borders!)
        entries += struct.pack('<HHBBBBBBBB I', w, h, ty, tcb, tcr, ay, acb, acr, keep_white_x4, 0, off_rel)
        meta.append(dict(id=idx, title=spec[1], width=w, height=h, rle_bytes=len(rle), keep_white_x4=keep_white_x4))

    exif_blob = build_exif_font()
    base_len = 8 + len(entries)
    while (base_len + len(payload)) & 3:
        payload += b'\0'
    exif_off = base_len + len(payload)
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
        parts.append(f'{mm10 // 10}mm' if mm10 % 10 == 0 else f'{mm10 // 10}.{mm10 % 10}mm')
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
            parts.append(f'{s10 // 10}s' if s10 % 10 == 0 else f'{s10 // 10}.{s10 % 10}s')
    if iso > 0:
        parts.append(f'ISO{iso}')
    return '  '.join(parts)


def _format_date_text(dt: tuple[int, int, int, int, int] | None) -> str:
    if not dt:
        return ''
    y, mo, d, hh, mi = dt
    if not (2000 <= y <= 2099 and 1 <= mo <= 12 and 1 <= d <= 31 and hh <= 23 and mi <= 59):
        return ''
    return f'{y:04d}.{mo:02d}.{d:02d}  {hh:02d}:{mi:02d}'


def _bar_height(width: int, height: int, frame_mode: int) -> int:
    short = min(width, height)
    if frame_mode == 1:
        return (short // 11) & ~1
    if frame_mode == 2:
        return (short // 9) & ~1
    return 0


def compute_origin(width: int, height: int, box_w: int, box_h: int,
                   orientation: int, pos: int = POS_BL, frame_mode: int = 0) -> tuple[int, int]:
    """Bottom-left / Bottom-right anchor inside white frame bar (or photo corner)."""
    if orientation in (ORIENT_CCW, ORIENT_CW):
        up_w, up_h = height, width
        up_bw, up_bh = box_h, box_w
    else:
        up_w, up_h = width, height
        up_bw, up_bh = box_w, box_h

    margin_x = max(12, up_w // MARGIN_X_DIVISOR)
    margin_y = max(10, up_h // MARGIN_Y_DIVISOR)
    if frame_mode in (1, 2):
        bot = _bar_height(width, height, frame_mode)
        if bot >= up_bh:
            margin_y = (bot - up_bh) // 2
        else:
            margin_y = 2
        if frame_mode == 2:
            side = (min(width, height) // 30) & ~1
            margin_x = max(margin_x, side)

    ux = (up_w - margin_x - up_bw) if pos == POS_BR else margin_x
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


def _decode_subtable(atlas: bytes, sub_off: int) -> tuple[int, dict[str, tuple[int, int, int]]]:
    gh, gcnt = struct.unpack_from('<II', atlas, sub_off)
    tbl_base = sub_off + 8
    bm_base = tbl_base + gcnt * 8
    gmap = {}
    for gi in range(gcnt):
        cc, adv, bw, goff = struct.unpack_from('<BBHI', atlas, tbl_base + gi * 8)
        gmap[chr(cc)] = (adv, bw, bm_base + goff)
    return gh, gmap


def _draw_text_line(y_out: bytearray, width: int, height: int, pitch_y: int,
                    atlas: bytes, gmap: dict, gh: int, text: str,
                    scale_q8: int, ux_right: int, uy_top: int,
                    orientation: int, on_white: bool, ink: int) -> None:
    if not text:
        return
    total_w = sum(gmap[ch][0] for ch in text if ch in gmap)
    if total_w <= 0:
        return
    edw = (total_w * scale_q8) >> 8
    edh = (gh * scale_q8) >> 8
    if edw <= 0 or edh <= 0:
        return

    def plot(u: int, v: int, alpha: int, val: int):
        if u < 0 or v < 0 or u >= edw or v >= edh:
            return
        if orientation == ORIENT_CW:
            x = uy_top + v
            y = height - 1 - (ux_right - edw + u)
        elif orientation == ORIENT_CCW:
            x = width - 1 - (uy_top + v)
            y = ux_right - edw + u
        else:
            x = ux_right - edw + u
            y = uy_top + v
        if x < 0 or y < 0 or x >= width or y >= height:
            return
        yi = y * pitch_y + x
        yv = y_out[yi]
        y_out[yi] = (yv * (256 - alpha) + val * alpha) >> 8

    # Frameless drop shadow pass (soft dark offset for bright backgrounds)
    if not on_white:
        sh_off = max(1, scale_q8 >> 8)
        cur_u = 0
        for ch in text:
            if ch not in gmap:
                continue
            adv, bw, gaddr = gmap[ch]
            if bw > 0:
                row_bytes = (bw + 3) // 4
                for v in range(edh):
                    gy = (v * 256) // scale_q8
                    if gy >= gh:
                        break
                    for u_local in range((bw * scale_q8) >> 8):
                        gx = (u_local * 256) // scale_q8
                        if gx >= bw:
                            break
                        byte = atlas[gaddr + gy * row_bytes + (gx >> 2)]
                        lvl = (byte >> ((gx & 3) * 2)) & 3
                        if lvl == 0:
                            continue
                        sa = (0, 32, 68, 108)[lvl]
                        u = ((cur_u * scale_q8) >> 8) + u_local
                        for dx, dy in ((sh_off, sh_off), (0, sh_off)):
                            uu, vv = u + dx, v + dy
                            if orientation == ORIENT_CW:
                                x = uy_top + vv
                                y = height - 1 - (ux_right - edw + uu)
                            elif orientation == ORIENT_CCW:
                                x = width - 1 - (uy_top + vv)
                                y = ux_right - edw + uu
                            else:
                                x = ux_right - edw + uu
                                y = uy_top + vv
                            if 0 <= x < width and 0 <= y < height:
                                yi = y * pitch_y + x
                                y_out[yi] = (y_out[yi] * (256 - sa)) >> 8
            cur_u += adv

    # Foreground crisp pass
    cur_u = 0
    for ch in text:
        if ch not in gmap:
            continue
        adv, bw, gaddr = gmap[ch]
        if bw > 0:
            row_bytes = (bw + 3) // 4
            for v in range(edh):
                gy = (v * 256) // scale_q8
                if gy >= gh:
                    break
                for u_local in range((bw * scale_q8) >> 8):
                    gx = (u_local * 256) // scale_q8
                    if gx >= bw:
                        break
                    byte = atlas[gaddr + gy * row_bytes + (gx >> 2)]
                    lvl = (byte >> ((gx & 3) * 2)) & 3
                    if lvl == 0:
                        continue
                    alpha = ((0, 88, 178, 255) if on_white else (0, 85, 175, 252))[lvl]
                    u = ((cur_u * scale_q8) >> 8) + u_local
                    plot(u, v, alpha, ink)
        cur_u += adv


def apply_frame(y_plane: bytes, c_plane: bytes, width: int, height: int,
                pitch_y: int, pitch_c: int, fmt: int, atlas: bytes,
                badge_id: int, orientation: int, pos: int = POS_BL,
                frame_mode: int = 0,
                exif: tuple[int, int, int, int, int, int, int] = (0, 0, 0, 0, 0, 0, 0),
                date_ymdhm: tuple[int, int, int, int, int] | None = None) -> tuple[bytes, bytes]:
    """Reference renderer matching modules/cam_watermark/cam_watermark.c (v3)."""
    count, exif_off = struct.unpack_from('<II', atlas, 0)
    if not (0 <= badge_id < count):
        return y_plane, c_plane
    w, h, ty, tcb, tcr, ay, acb, acr, keep_white_x4, _, off = struct.unpack_from(
        '<HHBBBBBBBB I', atlas, 8 + badge_id * 16)
    on_white = frame_mode in (1, 2)
    keep_white_x = keep_white_x4 * 4
    body_ty, body_tcb, body_tcr = (38, 128, 128) if on_white else (ty, tcb, tcr)

    long_side = max(width, height)
    # Q8 scale factor: full-size >=3200px uses 1.0x; shrink cleanly for smaller JPEGs & narrow 2.39:1 bars
    scale_q8 = 256 if long_side >= 3200 else 128
    if on_white:
        bot = _bar_height(width, height, frame_mode)
        max_h = (bot * 78) // 100
        if ((h * scale_q8) >> 8) > max_h and max_h >= 40:
            scale_q8 = (max_h * 256) // h

    dw = max(1, (w * scale_q8) >> 8)
    dh = max(1, (h * scale_q8) >> 8)
    box_w, box_h = (dh, dw) if orientation in (ORIENT_CCW, ORIENT_CW) else (dw, dh)

    y_out = bytearray(y_plane)
    c_out = bytearray(c_plane)
    is_420 = (fmt == 2)

    # 1. Left classic brand logo + model badge
    x0, y0 = compute_origin(width, height, box_w, box_h, orientation, POS_BL, frame_mode)
    if x0 >= 0 and y0 >= 0 and x0 + box_w <= width and y0 + box_h <= height:
        grid = decode_rle(atlas[off:], w * h)
        for v in range(dh):
            sy = (v * 256) // scale_q8
            if sy >= h:
                break
            row_base = sy * w
            for u in range(dw):
                sx = (u * 256) // scale_q8
                if sx >= w:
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
                        y_out[yi] = (yv * 182) >> 8
                elif code == CODE_SHADOW_HI:
                    if not on_white:
                        y_out[yi] = (yv * 124) >> 8
                else:
                    if code in (CODE_TEXT_HALF, CODE_TEXT_FULL):
                        if on_white and sx < keep_white_x:
                            py_t, cb_t, cr_t = 248, 128, 128
                        else:
                            py_t, cb_t, cr_t = body_ty, body_tcb, body_tcr
                        half = (code == CODE_TEXT_HALF)
                    else:
                        py_t, cb_t, cr_t = ay, acb, acr
                        half = (code == CODE_ACCENT_HALF)
                    y_out[yi] = ((yv + py_t) >> 1) if half else py_t
                    if (x & 1) == 0 and ((not is_420) or ((y & 1) == 0)):
                        ci = (y >> 1 if is_420 else y) * pitch_c + x
                        if half:
                            c_out[ci] = (c_out[ci] + cb_t) >> 1
                            c_out[ci + 1] = (c_out[ci + 1] + cr_t) >> 1
                        else:
                            c_out[ci] = cb_t
                            c_out[ci + 1] = cr_t

    # 2. Right dual-line EXIF + DateTime (aligned vertically centered on the same bottom band)
    exif_str = _format_exif_text(*exif)
    date_str = _format_date_text(date_ymdhm)
    if (exif_str or date_str) and exif_off + 12 <= len(atlas):
        magic, main_off, date_off = struct.unpack_from('<III', atlas, exif_off)
        if magic == EXIF_MAGIC:
            gh1, gmap1 = _decode_subtable(atlas, exif_off + main_off)
            gh2, gmap2 = _decode_subtable(atlas, exif_off + date_off)
            gap = 8 if date_str and exif_str else 0
            eh1 = (gh1 * scale_q8) >> 8 if exif_str else 0
            eh2 = (gh2 * scale_q8) >> 8 if date_str else 0
            gap_s = (gap * scale_q8) >> 8
            block_h = eh1 + gap_s + eh2

            up_w, up_h = (height, width) if orientation in (ORIENT_CCW, ORIENT_CW) else (width, height)
            mx = max(12, up_w // MARGIN_X_DIVISOR)
            my = max(10, up_h // MARGIN_Y_DIVISOR)
            if on_white:
                bot = _bar_height(width, height, frame_mode)
                my = max(2, (bot - block_h) // 2) if bot >= block_h else 2
                if frame_mode == 2:
                    mx = max(mx, (min(width, height) // 30) & ~1)
            ux_right = up_w - mx
            uy_top = up_h - my - block_h

            if exif_str:
                _draw_text_line(y_out, width, height, pitch_y, atlas, gmap1, gh1, exif_str,
                                scale_q8, ux_right, uy_top, orientation, on_white,
                                38 if on_white else 248)
            if date_str:
                _draw_text_line(y_out, width, height, pitch_y, atlas, gmap2, gh2, date_str,
                                scale_q8, ux_right, uy_top + eh1 + gap_s, orientation, on_white,
                                102 if on_white else 214)

    return bytes(y_out), bytes(c_out)
