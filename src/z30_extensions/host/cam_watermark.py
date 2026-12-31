# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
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

# Dual-line modern sans-serif font table (appended to atlas with magic 'EXF3').
EXIF_MAGIC = 0x33465845  # 'EXF3' (EXIF + Date + Model Name)
EXIF_CHARS_MAIN = '0123456789mf/.sISO -'
EXIF_CHARS_DATE = '0123456789.: -'
MODEL_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz .-&_+/'()"
EXIF_MAIN_H = 82
EXIF_DATE_H = 50
MODEL_NAME_H = 82

# 10 classic camera/film brand universal badges (wm_style 1..10; 0 = OFF):
# (subtitle, title, accent_rgb, text_rgb, logo_kind, keep_emblem_white, badge_mode)
# badge_mode stored in ent[11]:
#   0 = default (white on dark / charcoal on white, keep_white_x protects emblem white)
#   1 = Nikon (yellow badge, charcoal 'Nikon' ink on both dark & white frames)
#   2 = Kodak (yellow badge, Kodak-red 'K' ink on both dark & white frames)
#   3 = Ricoh GR (charcoal block + crimson border/bar + pure-white 'GR' on both dark & white)
#   4 = HaloLab (light gold on dark, deep bronze gold on white frames)
BADGE_MODE_DEFAULT = 0
BADGE_MODE_NIKON = 1
BADGE_MODE_KODAK = 2
BADGE_MODE_RICOH = 3
BADGE_MODE_HALOLAB = 4

BADGE_SPECS: tuple[tuple[str, str, tuple[int, int, int], tuple[int, int, int], str, bool, int], ...] = (
    ('Z SERIES',        'NIKON',          (246, 206, 24),  (242, 240, 236), '01_nikon',      True,  BADGE_MODE_NIKON),    # 1: Nikon
    ('IMAGING CLOUD',   'CLOUD',          (52, 152, 218),  (242, 240, 236), '02_cloud',      True,  BADGE_MODE_DEFAULT),  # 2: Cloud (keep_white_x limited to icon!)
    ('M-SYSTEM',        'LEICA',          (218, 34, 42),   (242, 240, 236), '03_leica',      True,  BADGE_MODE_DEFAULT),  # 3: Leica (white script inside red dot)
    ('MEDIUM FORMAT',   'HASSELBLAD',     (238, 236, 232), (242, 240, 236), '04_hasselblad', False, BADGE_MODE_DEFAULT),  # 4: Hasselblad
    ('FILM SIMULATION', 'FUJIFILM',       (218, 34, 46),   (242, 240, 236), '05_fujifilm',   False, BADGE_MODE_DEFAULT),  # 5: Fujifilm (dark ink on white + red slash)
    ('COLOR FILM',      'KODAK',          (244, 194, 20),  (242, 240, 236), '06_kodak',      True,  BADGE_MODE_KODAK),    # 6: Kodak 2016/1971 K
    ('SILVER GELATIN',  'ILFORD',         (238, 236, 232), (242, 240, 236), '07_ilford',     False, BADGE_MODE_DEFAULT),  # 7: Ilford
    ('STREET SNAP',     'RICOH',          (208, 32, 54),   (242, 240, 236), '08_ricoh',      False, BADGE_MODE_DEFAULT),  # 8: Ricoh (crimson red wordmark)
    ('CINEMA LOOK',     'ARRI',           (238, 236, 232), (242, 240, 236), '09_arri',       False, BADGE_MODE_DEFAULT),  # 9: ARRI
    ('HALOLAB',         'HALOLAB',        (40, 214, 200),  (242, 240, 236), '10_halolab',    False, BADGE_MODE_HALOLAB),  # 10: HaloLab
    ('COLOR FILM',      'KODAK RED',      (218, 24, 40),   (242, 240, 236), '11_kodak_red',  False, BADGE_MODE_DEFAULT),  # 11: Kodak Red
)

# Exact YCbCr constants shared between host/cam_watermark.py and modules/cam_watermark/cam_watermark.c
KODAK_RED_YCBCR = (92, 98, 210)       # rgb(220, 34, 28)
HALO_DARK_GOLD_YCBCR = (112, 90, 151) # rgb(148, 108, 36)
RICOH_BG_YCBCR = (37, 129, 128)       # rgb(24, 24, 26)
RICOH_BG_SRC_BOX = (18, 57, 230, 218) # (sx0, sy0, sx1, sy1) matching ricoh_gr rectangle
DARK_INK_YCBCR = (49, 128, 128)       # rgb(38, 38, 38)

WM_STYLE_OFF = 0
WM_STYLE_NIKON = 1
WM_STYLE_CLOUD = 2
WM_STYLE_LEICA = 3
WM_STYLE_HASSY = 4
WM_STYLE_FUJI = 5
WM_STYLE_KODAK = 6
WM_STYLE_ILFORD = 7
WM_STYLE_RICOH = 8
WM_STYLE_ARRI = 9
WM_STYLE_HALOLAB = 10
WM_STYLE_KODAK_RED = 11
WM_STYLE_COUNT = len(BADGE_SPECS)  # 11

WM_STYLE_NAMES: tuple[str, ...] = (
    'OFF', 'Nikon', 'Cloud', 'Leica', 'Hassy', 'Fuji', 'Kodak', 'Ilford', 'Ricoh', 'ARRI', 'HaloLab', 'KodakRed',
)
WM_STYLE_ZH: tuple[str, ...] = (
    '关闭', 'Nikon', 'Cloud', 'Leica', 'Hassy', 'Fuji', 'Kodak', 'Ilford', 'Ricoh', 'ARRI', 'HaloLab', 'Kodak红',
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
        # Classic Nikon yellow badge with diagonal light rays and bold italic charcoal 'Nikon'
        pad = 6 * s
        x0, y0, x1, y1 = ex + pad, ey + pad, ex + ew - pad, ey + eh - pad
        da.rounded_rectangle((x0, y0, x1, y1), radius=12 * s, fill=255)
        # Subtle diagonal light-ray cutouts in the upper half (white/bright against yellow)
        for frac, thick in ((0.16, 0.045), (0.30, 0.055), (0.44, 0.06)):
            yy = y0 + int((y1 - y0) * frac)
            da.polygon([
                (x0, yy + int(12 * s)),
                (x1, yy - int(18 * s)),
                (x1, yy - int(18 * s) + int((y1 - y0) * thick)),
                (x0, yy + int(12 * s) + int((y1 - y0) * thick)),
            ], fill=0)
        f_nk = _find_font(int((x1 - x0) * 0.30), bold=True, italic=True)
        txt = 'Nikon'
        bb = dt.textbbox((0, 0), txt, font=f_nk)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        tx = cx - tw // 2 - bb[0]
        ty = y1 - th - int(18 * s) - bb[1]
        # Solid yellow bed under 'Nikon' so charcoal ink reads sharply on dark & white frames
        da.rectangle((x0 + 4 * s, ty + bb[1] - 8 * s, x1 - 4 * s, y1 - 4 * s), fill=255)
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
        # Iconic Ricoh GR street badge: sharp crimson frame & bottom ring bar on charcoal block
        # (charcoal backing is filled by badge_mode=BADGE_MODE_RICOH), crisp white bold 'GR'
        pad = 6 * s
        x0, y0, x1, y1 = ex + pad, ey + int(eh * 0.14), ex + ew - pad, ey + int(eh * 0.86)
        da.rectangle((x0, y0, x1, y1), outline=255, width=7 * s)
        # Signature crimson bar along the inner bottom edge (drawn on accent layer, NOT white text)
        da.rectangle((x0 + 18 * s, y1 - 24 * s, x1 - 18 * s, y1 - 16 * s), fill=255)
        f_gr = _find_font(int((y1 - y0) * 0.56), bold=True)
        txt = 'GR'
        bb = dt.textbbox((0, 0), txt, font=f_gr)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        dt.text((cx - tw // 2 - bb[0], cy - th // 2 - bb[1] - 6 * s), txt, fill=255, font=f_gr)

    elif kind == 'arri':
        # Classic ARRI cinema camera emblem: solid blue rounded badge with centered white 'ARRI'
        # and clean thin white bottom rule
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
        dt.text((cx - tw // 2 - bb[0], cy - th // 2 - bb[1] - 4 * s), txt, fill=255, font=f_ar)
        # Clean thin white underline bar inside the blue badge
        dt.rectangle((bx0 + 24 * s, by1 - 16 * s, bx1 - 24 * s, by1 - 11 * s), fill=255)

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
    """Render (width, height, code_grid, keep_white_x4) from official transparent PNGs in assets/brand_logos/."""
    from PIL import Image, ImageFilter

    subtitle, title, _, _, slug, keep_emblem_white, badge_mode, *_ = spec
    logo_path = Path(__file__).resolve().parents[3] / 'assets' / 'brand_logos' / f'{slug}_light.png'
    im = Image.open(logo_path).convert('RGBA')
    target_h = 200
    target_w = max(8, int(round(im.width * target_h / im.height)))
    # Clamp ultra-wide wordmarks so they fit comfortably next to EXIF text
    if target_w > 980:
        scale = 980.0 / target_w
        target_w = 980
        target_h = max(48, int(round(target_h * scale)))
    im = im.resize((target_w, target_h), Image.LANCZOS)

    pad_x = 12
    pad_y = (BADGE_HEIGHT - target_h) // 2
    W = (target_w + pad_x * 2 + 3) & ~3
    canvas = Image.new('RGBA', (W, BADGE_HEIGHT), (0, 0, 0, 0))
    canvas.paste(im, (pad_x, pad_y), im)

    # Soft diffused shadow for frameless photos (zero effect on white/dark frames)
    alpha = canvas.split()[3]
    sh_img = Image.new('L', (W, BADGE_HEIGHT), 0)
    sh_img.paste(alpha.filter(ImageFilter.GaussianBlur(radius=5.0)), (1, 2))
    sh = sh_img.tobytes()

    px = canvas.load()
    grid = bytearray(W * BADGE_HEIGHT)
    for y in range(BADGE_HEIGHT):
        row = y * W
        for x in range(W):
            r, g, b, a = px[x, y]
            i = row + x
            if a < 48:
                if sh[i] >= 100:
                    grid[i] = CODE_SHADOW_HI
                elif sh[i] >= 36:
                    grid[i] = CODE_SHADOW_LO
                else:
                    grid[i] = CODE_TRANS
                continue
            mx, mn = max(r, g, b), min(r, g, b)
            sat = (mx - mn) / mx if mx > 0 else 0.0
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            is_accent = False
            is_nikon_white = False
            if badge_mode == BADGE_MODE_NIKON:
                # Nikon square badge: yellow -> ACCENT, black 'Nikon' -> TEXT, white light rays -> SHADOW_HI (solid white in C)
                if sat > 0.30 and r > 160 and g > 140:
                    is_accent = True
                elif lum >= 145:
                    is_nikon_white = True
            elif badge_mode == BADGE_MODE_KODAK:
                # Yellow box -> ACCENT, red K -> TEXT (rendered as KODAK_RED_YCBCR in C)
                is_accent = (g > 130 and r > 180)
            elif sat > 0.28 and (mx - mn) > 36:
                is_accent = True
            elif keep_emblem_white and lum > 215:
                # Preserve internal white script inside Leica red dot / Cloud ring
                is_accent = False
            if is_nikon_white:
                grid[i] = CODE_SHADOW_HI
            elif is_accent:
                grid[i] = CODE_ACCENT_FULL if a >= 180 else CODE_ACCENT_HALF
            else:
                grid[i] = CODE_TEXT_FULL if a >= 180 else CODE_TEXT_HALF

    if slug == '02_cloud':
        # Only protect the left cloud-ring icon's white inner center; right wordmark adapts to light/dark bars.
        split_x = pad_x + int(round(198 * target_w / 569.0))
        keep_white_x4 = min(255, (split_x + 3) // 4)
    elif keep_emblem_white:
        keep_white_x4 = min(255, (W + 3) // 4)
    else:
        keep_white_x4 = 0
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
    """Pack EXF3 glyph tables: <IIII magic, main_off, date_off, model_off + subtables."""
    main_tbl = _pack_font_subtable(EXIF_CHARS_MAIN, EXIF_MAIN_H, 64, bold=True)
    date_tbl = _pack_font_subtable(EXIF_CHARS_DATE, EXIF_DATE_H, 38, bold=False)
    model_tbl = _pack_font_subtable(MODEL_CHARS, MODEL_NAME_H, 60, bold=True)
    main_off = 16
    pad1 = (-len(main_tbl)) & 3
    date_off = main_off + len(main_tbl) + pad1
    pad2 = (-len(date_tbl)) & 3
    model_off = date_off + len(date_tbl) + pad2
    return (
        struct.pack('<IIII', EXIF_MAGIC, main_off, date_off, model_off)
        + main_tbl + bytes(pad1)
        + date_tbl + bytes(pad2)
        + model_tbl
    )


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
    """Build v4 atlas: u32 count, u32 exif_off, 10 x 16B entries, RLEs, EXF2."""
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
        # ent[10] = keep_white_x4, ent[11] = badge_mode (0..4)
        badge_mode = spec[6]
        entries += struct.pack('<HHBBBBBBBB I', w, h, ty, tcb, tcr, ay, acb, acr, keep_white_x4, badge_mode, off_rel)
        meta.append(dict(id=idx, title=spec[1], width=w, height=h, rle_bytes=len(rle),
                         keep_white_x4=keep_white_x4, badge_mode=badge_mode))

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
    if frame_mode in (1, 2):
        return (short // 13) & ~1
    if frame_mode == 3:
        return (short // 10) & ~1
    if frame_mode == 4:
        return (short // 12) & ~1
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
    w, h, ty, tcb, tcr, ay, acb, acr, keep_white_x4, badge_mode, off = struct.unpack_from(
        '<HHBBBBBBBB I', atlas, 8 + badge_id * 16)
    on_white = frame_mode in (1, 2)
    keep_white_x = keep_white_x4 * 4
    body_ty, body_tcb, body_tcr = (38, 128, 128) if on_white else (ty, tcb, tcr)
    if badge_mode == BADGE_MODE_HALOLAB and on_white:
        ay, acb, acr = HALO_DARK_GOLD_YCBCR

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
        # Charcoal backing block for Ricoh GR badge (before border/text RLE pass)
        if badge_mode == BADGE_MODE_RICOH:
            sx0, sy0, sx1, sy1 = RICOH_BG_SRC_BOX
            bu0 = (sx0 * scale_q8) >> 8
            bv0 = (sy0 * scale_q8) >> 8
            bu1 = min(dw, (sx1 * scale_q8) >> 8)
            bv1 = min(dh, (sy1 * scale_q8) >> 8)
            by_t, bcb_t, bcr_t = RICOH_BG_YCBCR
            for v in range(bv0, bv1):
                for u in range(bu0, bu1):
                    if orientation == ORIENT_CW:
                        x, y = x0 + v, y0 + dw - 1 - u
                    elif orientation == ORIENT_CCW:
                        x, y = x0 + dh - 1 - v, y0 + u
                    else:
                        x, y = x0 + u, y0 + v
                    y_out[y * pitch_y + x] = by_t
                    if (x & 1) == 0 and ((not is_420) or ((y & 1) == 0)):
                        ci = (y >> 1 if is_420 else y) * pitch_c + x
                        c_out[ci] = bcb_t
                        c_out[ci + 1] = bcr_t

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
                        if sx < keep_white_x and badge_mode == BADGE_MODE_NIKON:
                            py_t, cb_t, cr_t = DARK_INK_YCBCR
                        elif sx < keep_white_x and badge_mode == BADGE_MODE_KODAK:
                            py_t, cb_t, cr_t = KODAK_RED_YCBCR
                        elif sx < keep_white_x and badge_mode == BADGE_MODE_RICOH:
                            py_t, cb_t, cr_t = 248, 128, 128
                        elif on_white and sx < keep_white_x:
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
