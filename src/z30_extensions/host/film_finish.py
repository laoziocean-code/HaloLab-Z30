# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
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

LEAK_NAMES = ('OFF', 'SoftGlow', 'Crimson', 'DualCorner', 'Random')
LEAK_ZH = ('关闭', '柔光暖晕', '炽红焦边', '双角漏光', '随机胶片')

FRAME_NAMES = ('OFF', 'WhiteBar', 'BlackBar', 'Polaroid', 'FilmFrame')
FRAME_ZH = ('关闭', '白底栏', '黑底栏', '拍立得', '模拟胶片框')

VIGNETTE_K = (0, 44, 92, 148)
VIGNETTE_START = 128
VIGNETTE_MIN_GAIN = 92

LEAK_PEAK = (0, 112, 184, 148)
LEAK_CB = 52
LEAK_CR = 212
LEAK_LUT_MAX = 800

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
    if frame in (1, 2):
        bot = (short // 13) & ~1
        side = 0
        top = bottom = left = right = side
    elif frame == 3:
        bot = (short // 10) & ~1
        side = (short // 30) & ~1
        top = bottom = left = right = side
    else:
        sp_h = (short // 24) & ~1
        wm_h = (short // 12) & ~1
        bot = sp_h + wm_h
        if orientation in (ORIENT_CCW, ORIENT_CW):
            top = bottom = 0
            left = right = sp_h
        else:
            top = bottom = sp_h
            left = right = 0
    # Verified against physical Z30 EXIF ori=8 (CCW -> raw left) & ori=6 (CW -> raw right).
    if orientation == ORIENT_CCW:
        left = bot
    elif orientation == ORIENT_CW:
        right = bot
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

    # 2. Organic dual-edge amber-red -> gold film light leak (cubic falloff).
    _SIN16 = (0, 98, 181, 237, 256, 237, 181, 98, 0, -98, -181, -237, -256, -237, -181, -98)

    def _leak_wave(u: int, phase: int) -> int:
        w = 200 + ((_SIN16[(u >> 4) & 15] * 38 + _SIN16[((u >> 3) + phase) & 15] * 18) >> 8)
        return max(144, min(256, w))

    def _burn_luts(span: int):
        w_lut, cb_lut, cr_lut = [], [], []
        for d in range(span):
            t = ((span - d) * 256) // span
            t2 = (t * t) >> 8
            w_lut.append(min(256, (t2 * (t + 64)) >> 8))
            if t < 96:
                cb_lut.append(92 - (t * 28) // 96)
                cr_lut.append(158 + (t * 38) // 96)
            elif t < 192:
                p = t - 96
                cb_lut.append(64 - (p * 18) // 96)
                cr_lut.append(196 + (p * 32) // 96)
            else:
                p = t - 192
                cb_lut.append(46 + (p * 10) // 64)
                cr_lut.append(min(246, 228 + (p * 18) // 64))
        return w_lut, cb_lut, cr_lut

    def _apply_edge(edge: int, span_div: int, peak: int, cy_third: int, phase: int) -> None:
        if peak <= 0:
            return
        if orientation == ORIENT_CCW:
            edge = (3, 2, 0, 1)[edge & 3]
        elif orientation == ORIENT_CW:
            edge = (2, 3, 1, 0)[edge & 3]
        else:
            edge &= 3

        if edge in (0, 1):
            span = max(2, min(LEAK_LUT_MAX, (width // span_div) & ~1))
            w_lut, cb_lut, cr_lut = _burn_luts(span)
            x0 = 0 if edge == 0 else width - span
            x1 = x0 + span
            ax0 = max(x0, fx_lo)
            ax1 = min(x1, fx_hi)
            cy = (height * cy_third) // 6
            half_h = max(1, (height * 3) // 5)
            wspan = max(1, height)
            for y in range(fy_lo, fy_hi):
                vy = abs(y - cy)
                v_w = 48 if vy >= half_h else (48 + ((half_h - vy) * 208) // half_h)
                row_pk = (v_w * peak) >> 8
                if row_pk == 0:
                    continue
                wave = _leak_wave((y * 255) // wspan, phase)
                row_y = y * pitch_y
                do_c = (not is_420) or ((y & 1) == 0)
                row_c = (y >> 1 if is_420 else y) * pitch_c
                for x in range(ax0, ax1):
                    dist = (x - x0) if edge == 0 else (x1 - 1 - x)
                    a = min(255, (w_lut[dist] * row_pk * wave) >> 16)
                    if a == 0:
                        continue
                    yv = y_out[row_y + x]
                    fog = (a * 28) >> 8
                    y_lift = ((255 - yv) * a * 200) >> 16
                    y_out[row_y + x] = _clamp_u8(yv + fog + y_lift)
                    if do_c and (x & 1) == 0:
                        ac = min(230, a)
                        inv = 256 - ac
                        c_out[row_c + x] = _clamp_u8((c_out[row_c + x] * inv + cb_lut[dist] * ac) >> 8)
                        c_out[row_c + x + 1] = _clamp_u8((c_out[row_c + x + 1] * inv + cr_lut[dist] * ac) >> 8)
        else:
            span = max(2, min(LEAK_LUT_MAX, (height // span_div) & ~1))
            w_lut, cb_lut, cr_lut = _burn_luts(span)
            y0 = 0 if edge == 2 else height - span
            y1 = y0 + span
            ay0 = max(y0, fy_lo)
            ay1 = min(y1, fy_hi)
            cx = (width * cy_third) // 6
            half_w = max(1, (width * 3) // 5)
            inv_half_w = (208 << 16) // half_w
            wspan = max(1, width)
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
                    v_w = 48 if vx >= half_w else (48 + (((half_w - vx) * inv_half_w) >> 16))
                    wave = _leak_wave((x * 255) // wspan, phase)
                    a = min(255, (wy * v_w * wave) >> 16)
                    if a == 0:
                        continue
                    yv = y_out[row_y + x]
                    fog = (a * 28) >> 8
                    y_lift = ((255 - yv) * a * 200) >> 16
                    y_out[row_y + x] = _clamp_u8(yv + fog + y_lift)
                    if do_c and (x & 1) == 0:
                        ac = min(230, a)
                        inv = 256 - ac
                        c_out[row_c + x] = _clamp_u8((c_out[row_c + x] * inv + cb_lut[dist] * ac) >> 8)
                        c_out[row_c + x + 1] = _clamp_u8((c_out[row_c + x + 1] * inv + cr_lut[dist] * ac) >> 8)

    if leak and fx_lo < fx_hi and fy_lo < fy_hi:
        phase = seed & 15
        if leak == 1:
            _apply_edge(0, 9, 110, 2, phase)
        elif leak == 2:
            _apply_edge(1, 6, 210, 3, phase)
            _apply_edge(0, 12, 75, 5, (phase + 5) & 15)
        elif leak == 3:
            _apply_edge(1, 7, 175, 1, phase)
            _apply_edge(0, 8, 145, 5, (phase + 7) & 15)
        elif leak == 4:
            e1 = seed & 3
            e2 = (e1 + 1 + ((seed >> 2) & 1)) & 3
            span_div = 6 + ((seed >> 3) & 3)
            peak = 135 + ((seed >> 5) & 63)
            c1 = 2 if (seed & 4) else 4
            c2 = 5 if (seed & 4) else 1
            _apply_edge(e1, span_div, peak, c1, phase)
            _apply_edge(e2, span_div + 2, (peak * 3) >> 2, c2, (phase + 6) & 15)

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
