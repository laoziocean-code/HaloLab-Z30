# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host reference model for Film Finish v7 (vignette, amber-orange leak, refined white frame).

Applies directly to main JPEG YCbCr planes (NV16 / NV12) inside the JPEG
encode post-hook pipeline (after halation, before cam-watermark & date-stamp).
Never modifies NEF raw sensor data. Exact integer parity with modules/film_finish/film_finish.c.
"""
from __future__ import annotations

ORIENT_LANDSCAPE = 0
ORIENT_CCW = 1
ORIENT_CW = 2

VIGNETTE_NAMES = ('OFF', 'Low', 'Mid', 'High')
VIGNETTE_ZH = ('关闭', '轻度', '中度', '浓郁')

LEAK_NAMES = ('OFF', 'Subtle', 'Warm', 'Random')
LEAK_ZH = ('关闭', '微弱', '暖边', '随机')

FRAME_NAMES = ('OFF', 'Bar', 'Polaroid')
FRAME_ZH = ('关闭', '白底栏', '拍立得')

VIGNETTE_K = (0, 44, 92, 148)
VIGNETTE_START = 128
VIGNETTE_MIN_GAIN = 92

LEAK_PEAK = (0, 112, 184, 148)
LEAK_CB = 52
LEAK_CR = 212
LEAK_LUT_MAX = 1600

FRAME_Y = 248
FRAME_CB = 128
FRAME_CR = 128


def _clamp_u8(v: int) -> int:
    if v < 0:
        return 0
    if v > 255:
        return 255
    return v


def _c_div_trunc(a: int, b: int) -> int:
    """Truncating integer division matching C signed '/'."""
    if a >= 0:
        return a // b
    return -((-a) // b)


def _c_div_q(a: int, b: int) -> int:
    if a >= 0:
        return a // b
    return -((-a) // b)


def frame_margins(width: int, height: int, frame: int, orientation: int) -> tuple[int, int, int, int]:
    """Return (top, bottom, left, right) border widths in pixels."""
    if frame == 0:
        return 0, 0, 0, 0
    short = min(width, height)
    if frame == 1:
        bot = (short // 11) & ~1
        side = 0
    else:
        bot = (short // 9) & ~1
        side = (short // 30) & ~1
    top = bottom = left = right = side
    if orientation == ORIENT_CCW:
        right = bot
    elif orientation == ORIENT_CW:
        left = bot
    else:
        bottom = bot
    return top, bottom, left, right


def apply_film_finish(
    y_plane: bytes,
    c_plane: bytes,
    width: int,
    height: int,
    pitch_y: int,
    pitch_c: int,
    fmt: int,
    *,
    vignette: int = 0,
    leak: int = 0,
    frame: int = 0,
    orientation: int = ORIENT_LANDSCAPE,
    seed: int = 0,
) -> tuple[bytes, bytes]:
    """Exact integer reference matching modules/film_finish/film_finish.c (v7)."""
    if (vignette == 0 and leak == 0 and frame == 0) or fmt not in (1, 2):
        return y_plane, c_plane

    y_out = bytearray(y_plane)
    c_out = bytearray(c_plane)
    is_420 = (fmt == 2)
    top, bot, left, right = frame_margins(width, height, frame, orientation)
    fx_lo, fx_hi = left, width - right
    fy_lo, fy_hi = top, height - bot

    # 1. Optical vignette (Y-only radial falloff, Q16 stepping, skips center circle & borders).
    k = VIGNETTE_K[vignette & 3]
    if k > 0 and fx_lo < fx_hi and fy_lo < fy_hi:
        step_x = (512 << 16) // width
        step_y = (512 << 16) // height
        nx0_q = _c_div_q((1 - width) * (256 << 16), width)
        ny0_q = _c_div_q((1 - height) * (256 << 16), height)
        for y in range(fy_lo, fy_hi):
            ny = (ny0_q + y * step_y) >> 16
            ny2 = (ny * ny) >> 8
            row_y = y * pitch_y
            nx_q = nx0_q + fx_lo * step_x
            for x in range(fx_lo, fx_hi):
                nx = nx_q >> 16
                nx_q += step_x
                r2 = ((nx * nx) >> 8) + ny2
                if r2 > VIGNETTE_START:
                    gain = 256 - (((r2 - VIGNETTE_START) * k) >> 9)
                    if gain < VIGNETTE_MIN_GAIN:
                        gain = VIGNETTE_MIN_GAIN
                    y_out[row_y + x] = (y_out[row_y + x] * gain) >> 8

    # 2. Rich amber-orange film light leak (1D precomputed envelope, restrained Y lift, full chroma).
    peak = LEAK_PEAK[leak & 3]
    if peak > 0 and fx_lo < fx_hi and fy_lo < fy_hi:
        if leak == 3:
            edge = seed & 3
        else:
            edge = 0 if leak == 1 else 1
        if orientation == ORIENT_CCW:
            edge = (3, 2, 0, 1)[edge]
        elif orientation == ORIENT_CW:
            edge = (2, 3, 1, 0)[edge]

        if edge in (0, 1):
            span = max(2, min(LEAK_LUT_MAX, (width // 5) & ~1))
            w_lut = [(((span - d) * 256) // span) ** 2 >> 8 for d in range(span)]
            x0 = 0 if edge == 0 else width - span
            x1 = x0 + span
            ax0 = max(x0, fx_lo)
            ax1 = min(x1, fx_hi)
            cy = (height // 3) if (seed & 4) else ((2 * height) // 3)
            half_h = max(1, height // 2)
            for y in range(fy_lo, fy_hi):
                vy = abs(y - cy)
                v_w = 112 if vy >= half_h else (112 + ((half_h - vy) * 144) // half_h)
                row_pk = (v_w * peak) >> 8
                row_y = y * pitch_y
                do_c = (not is_420) or ((y & 1) == 0)
                row_c = (y >> 1 if is_420 else y) * pitch_c
                for x in range(ax0, ax1):
                    dist = (x - x0) if edge == 0 else (x1 - 1 - x)
                    a = (w_lut[dist] * row_pk) >> 8
                    if a == 0:
                        continue
                    yv = y_out[row_y + x]
                    y_out[row_y + x] = _clamp_u8(yv + (((255 - yv) * a * 3) >> 10))
                    if do_c and (x & 1) == 0:
                        ac = min(240, a)
                        inv = 256 - ac
                        c_out[row_c + x] = _clamp_u8((c_out[row_c + x] * inv + LEAK_CB * ac) >> 8)
                        c_out[row_c + x + 1] = _clamp_u8((c_out[row_c + x + 1] * inv + LEAK_CR * ac) >> 8)
        else:
            span = max(2, min(LEAK_LUT_MAX, (height // 5) & ~1))
            w_lut = [(((span - d) * 256) // span) ** 2 >> 8 for d in range(span)]
            y0 = 0 if edge == 2 else height - span
            y1 = y0 + span
            ay0 = max(y0, fy_lo)
            ay1 = min(y1, fy_hi)
            cx = (width // 3) if (seed & 4) else ((2 * width) // 3)
            half_w = max(1, width // 2)
            inv_half_w = (144 << 16) // half_w
            for y in range(ay0, ay1):
                dist = (y - y0) if edge == 2 else (y1 - 1 - y)
                wy = (w_lut[dist] * peak) >> 8
                if wy == 0:
                    continue
                row_y = y * pitch_y
                do_c = (not is_420) or ((y & 1) == 0)
                row_c = (y >> 1 if is_420 else y) * pitch_c
                for x in range(fx_lo, fx_hi):
                    vx = abs(x - cx)
                    v_w = 112 if vx >= half_w else (112 + (((half_w - vx) * inv_half_w) >> 16))
                    a = (wy * v_w) >> 8
                    if a == 0:
                        continue
                    yv = y_out[row_y + x]
                    y_out[row_y + x] = _clamp_u8(yv + (((255 - yv) * a * 3) >> 10))
                    if do_c and (x & 1) == 0:
                        ac = min(240, a)
                        inv = 256 - ac
                        c_out[row_c + x] = _clamp_u8((c_out[row_c + x] * inv + LEAK_CB * ac) >> 8)
                        c_out[row_c + x + 1] = _clamp_u8((c_out[row_c + x + 1] * inv + LEAK_CR * ac) >> 8)

    # 3. White gallery/Polaroid border frame.
    if frame:
        def fill_rect(rx0: int, ry0: int, rx1: int, ry1: int) -> None:
            rx0 &= ~1
            rx1 = min(width, (rx1 + 1) & ~1)
            ry1 = min(height, ry1)
            if rx0 >= rx1 or ry0 >= ry1:
                return
            for y in range(ry0, ry1):
                row_y = y * pitch_y
                for x in range(rx0, rx1):
                    y_out[row_y + x] = FRAME_Y
                if (not is_420) or ((y & 1) == 0):
                    row_c = (y >> 1 if is_420 else y) * pitch_c
                    for x in range(rx0, rx1, 2):
                        c_out[row_c + x] = FRAME_CB
                        c_out[row_c + x + 1] = FRAME_CR
        if top:
            fill_rect(0, 0, width, top)
        if bot:
            fill_rect(0, height - bot, width, height)
        if left:
            fill_rect(0, 0, left, height)
        if right:
            fill_rect(width - right, 0, width, height)

    return bytes(y_out), bytes(c_out)
