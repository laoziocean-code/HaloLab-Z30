# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host reference model for Film Finish effects (vignette, light leak, white frame).

Applies directly to main JPEG YCbCr planes (NV16 / NV12) via plan.jpeg_encode_post_hooks
strictly after photo-lut/film-grain/halation and before cam-watermark/date-stamp.
Vignette uses division-free Q16 incremental stepping and skips pixels covered by
any active white frame border. NEF sensor data is never touched.
"""
from __future__ import annotations

VIGNETTE_NAMES = ('OFF', 'Low', 'Mid', 'High')
VIGNETTE_ZH = ('关闭', '弱', '中', '强')
VIGNETTE_K = (0, 42, 88, 140)
VIGNETTE_START = 128
VIGNETTE_MIN_GAIN = 96

LEAK_NAMES = ('OFF', 'Subtle', 'Warm', 'Random')
LEAK_ZH = ('关闭', '微弱', '暖边', '随机')
LEAK_STRENGTH = (0, 60, 122, 92)  # peak blend alpha (0..255)
LEAK_CB = 92
LEAK_CR = 178

FRAME_NAMES = ('OFF', 'Bar', 'Polaroid')
FRAME_ZH = ('关闭', '白底栏', '拍立得')
FRAME_Y = 248
FRAME_CB = 128
FRAME_CR = 128

ORIENT_LANDSCAPE = 0  # native info[0x2615] == 0
ORIENT_CCW = 1        # portrait, stored bottom = right edge (native info[0x2615] == 1)
ORIENT_CW = 2         # portrait, stored bottom = left edge (native info[0x2615] == 2)


def _clamp_u8(v: int) -> int:
    return 0 if v < 0 else (255 if v > 255 else v)


def _c_div_trunc(a: int, b: int) -> int:
    """Truncating signed integer division matching C on ARM."""
    if a >= 0:
        return a // b
    return -((-a) // b)


def frame_margins(width: int, height: int, mode: int, orientation: int = ORIENT_LANDSCAPE) -> tuple[int, int, int, int]:
    """Return (top, bottom, left, right) margins in stored pixels, all even-aligned."""
    if mode not in (1, 2) or width < 64 or height < 64:
        return 0, 0, 0, 0
    short = min(width, height)
    if mode == 1:
        bot = (short // 10) & ~1
        side = 0
    else:
        bot = (short // 8) & ~1
        side = (short // 28) & ~1
    if orientation == ORIENT_CCW:
        return side, side, side, bot
    if orientation == ORIENT_CW:
        return side, side, bot, side
    return side, bot, side, side


def apply_film_finish(
    y_plane: bytes | bytearray,
    c_plane: bytes | bytearray,
    width: int,
    height: int,
    stride_y: int,
    stride_c: int,
    image_format: int,
    *,
    vignette: int = 0,
    leak: int = 0,
    frame: int = 0,
    orientation: int = ORIENT_LANDSCAPE,
    seed: int = 0,
) -> tuple[bytes, bytes]:
    """Exact integer reference matching modules/film_finish/film_finish.c."""
    y_out = bytearray(y_plane)
    c_out = bytearray(c_plane)
    if width < 64 or height < 64 or (width & 1) or (height & 1):
        return bytes(y_out), bytes(c_out)
    is_420 = (image_format == 2)
    top, bot, left, right = frame_margins(width, height, frame, orientation)
    vy_lo = top
    vy_hi = height - bot
    vx_lo = left
    vx_hi = width - right

    # 1. Optical Vignette (Y plane only, Q16 incremental stepping — 0 divisions per pixel)
    if 1 <= vignette <= 3 and vx_lo < vx_hi and vy_lo < vy_hi:
        k = VIGNETTE_K[vignette]
        step_x = (512 << 16) // width
        step_y = (512 << 16) // height
        nx0_q = _c_div_trunc((1 - width) * (256 << 16), width)
        ny0_q = _c_div_trunc((1 - height) * (256 << 16), height)
        for y in range(vy_lo, vy_hi):
            ny = (ny0_q + y * step_y) >> 16
            ny2 = (ny * ny) >> 8
            row_off = y * stride_y
            nx_q = nx0_q + vx_lo * step_x
            for x in range(vx_lo, vx_hi):
                nx = nx_q >> 16
                nx_q += step_x
                r2 = ((nx * nx) >> 8) + ny2
                if r2 > VIGNETTE_START:
                    d = r2 - VIGNETTE_START
                    gain = 256 - ((d * k) >> 9)
                    if gain < VIGNETTE_MIN_GAIN:
                        gain = VIGNETTE_MIN_GAIN
                    y_out[row_off + x] = (y_out[row_off + x] * gain) >> 8

    # 2. Film Burn / Light Leak (edge-bounded soft warm amber glow)
    if 1 <= leak <= 3:
        peak = LEAK_STRENGTH[leak]
        edge = (seed & 3) if leak == 3 else (0 if leak == 1 else 1)
        if orientation == ORIENT_CCW:
            mapped = (3, 2, 0, 1)[edge]
        elif orientation == ORIENT_CW:
            mapped = (2, 3, 1, 0)[edge]
        else:
            mapped = edge
        if mapped in (0, 1):
            span = max(2, (width // 5) & ~1)
            x0 = 0 if mapped == 0 else (width - span)
            x1 = x0 + span
            cy = height // 3 if (seed & 4) else (2 * height // 3)
            half_h = max(1, height // 2)
            for y in range(height):
                vy = abs(y - cy)
                v_w = 128 if vy >= half_h else (128 + (((half_h - vy) * 128) // half_h))
                row_y = y * stride_y
                row_c = (y >> 1 if is_420 else y) * stride_c
                do_c = (not is_420) or ((y & 1) == 0)
                for x in range(x0, x1):
                    dist = (x - x0) if mapped == 0 else (x1 - 1 - x)
                    t = ((span - dist) * 256) // span
                    w = (t * t) >> 8
                    w = (w * v_w) >> 8
                    a = (w * peak) >> 8
                    if a == 0:
                        continue
                    yv = y_out[row_y + x]
                    y_out[row_y + x] = _clamp_u8(yv + (((255 - yv) * a) >> 8))
                    if do_c and (x & 1) == 0:
                        ac = a >> 1
                        if ac > 0:
                            ci = row_c + x
                            inv = 256 - ac
                            c_out[ci] = _clamp_u8((c_out[ci] * inv + LEAK_CB * ac) >> 8)
                            c_out[ci + 1] = _clamp_u8((c_out[ci + 1] * inv + LEAK_CR * ac) >> 8)
        else:
            span = max(2, (height // 5) & ~1)
            y0 = 0 if mapped == 2 else (height - span)
            y1 = y0 + span
            cx = width // 3 if (seed & 4) else (2 * width // 3)
            half_w = max(1, width // 2)
            for y in range(y0, y1):
                dist = (y - y0) if mapped == 2 else (y1 - 1 - y)
                t = ((span - dist) * 256) // span
                wy = (t * t) >> 8
                row_y = y * stride_y
                row_c = (y >> 1 if is_420 else y) * stride_c
                do_c = (not is_420) or ((y & 1) == 0)
                for x in range(width):
                    vx = abs(x - cx)
                    v_w = 128 if vx >= half_w else (128 + (((half_w - vx) * 128) // half_w))
                    w = (wy * v_w) >> 8
                    a = (w * peak) >> 8
                    if a == 0:
                        continue
                    yv = y_out[row_y + x]
                    y_out[row_y + x] = _clamp_u8(yv + (((255 - yv) * a) >> 8))
                    if do_c and (x & 1) == 0:
                        ac = a >> 1
                        if ac > 0:
                            ci = row_c + x
                            inv = 256 - ac
                            c_out[ci] = _clamp_u8((c_out[ci] * inv + LEAK_CB * ac) >> 8)
                            c_out[ci + 1] = _clamp_u8((c_out[ci + 1] * inv + LEAK_CR * ac) >> 8)

    # 3. White Border Frame / Polaroid Bar (warm photo-paper white)
    if top or bot or left or right:
        def fill_rect(rx0: int, ry0: int, rx1: int, ry1: int):
            rx0 &= ~1
            rx1 = (rx1 + 1) & ~1
            if rx1 > width:
                rx1 = width
            if ry0 < 0:
                ry0 = 0
            if ry1 > height:
                ry1 = height
            for y in range(ry0, ry1):
                row_y = y * stride_y
                for x in range(rx0, rx1):
                    y_out[row_y + x] = FRAME_Y
                if (not is_420) or ((y & 1) == 0):
                    row_c = (y >> 1 if is_420 else y) * stride_c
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
