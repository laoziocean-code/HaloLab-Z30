# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 Wonder Lantern Z30 contributors
"""Host reference model for photographic highlight soft-glow / warm halation.

Integer-only fixed-point YCbCr model matching modules/halation/halation.c
byte-for-byte:
  1. 1/16 downsampling (16x16 tiles, 4x4 sparse samples) using quadratic
     highlight energy above THRESHOLD (Y > 192).
  2. One 5-tap binomial pre-blur [1, 4, 6, 4, 1] / 16, two passes of separable
     symmetric causal+anticausal EMA blended with the local core (wide smooth
     atmospheric tail + luminous inner glow), and one final 5-tap binomial pass.
  3. Bilinear upsample + smooth screen-blend luminance bloom and subtle creamy
     warmth, naturally attenuating by (255 - Y) with zero highlight-rim ring.
"""
from __future__ import annotations

STRENGTHS = ('OFF', 'Low', 'Medium', 'High')
# Strength multipliers applied to blurred highlight map (scaled by >> 8).
STRENGTH_GAINS = (0, 112, 184, 255)

TILE_SIZE = 16
MAX_GRID_BYTES = 81920   # 348 * 232 = 80,736 bytes for Z30 5568x3712 main JPEG
THRESHOLD = 192
EMA_ALPHA = 84
EMA_CORE = 56
Y_LIFT = 235
CB_SHIFT = 28
CR_SHIFT = 20


def _clamp_u8(v: int) -> int:
    return 0 if v < 0 else 255 if v > 255 else v


def _ema_1d(src: list[int], n: int) -> list[int]:
    tmp_f = [0] * n
    s = src[0] << 8
    tmp_f[0] = s >> 4
    for i in range(1, n):
        target = src[i] << 8
        if target >= s:
            s += ((target - s) * EMA_ALPHA + 128) >> 8
        else:
            s -= ((s - target) * EMA_ALPHA + 128) >> 8
        tmp_f[i] = (s + 8) >> 4

    out = [0] * n
    s = tmp_f[n - 1] << 4
    v = (s + 128) >> 8
    m = (src[n - 1] * EMA_CORE + v * (256 - EMA_CORE) + 128) >> 8
    out[n - 1] = 255 if m > 255 else m
    for i in range(n - 2, -1, -1):
        target = tmp_f[i] << 4
        if target >= s:
            s += ((target - s) * EMA_ALPHA + 128) >> 8
        else:
            s -= ((s - target) * EMA_ALPHA + 128) >> 8
        v = (s + 128) >> 8
        m = (src[i] * EMA_CORE + v * (256 - EMA_CORE) + 128) >> 8
        out[i] = 255 if m > 255 else m
    return out


def _blur_1d(src: list[int], n: int) -> list[int]:
    out = [0] * n
    for i in range(n):
        v0 = src[0 if i < 2 else i - 2]
        v1 = src[0 if i < 1 else i - 1]
        v2 = src[i]
        v3 = src[n - 1 if i + 1 >= n else i + 1]
        v4 = src[n - 1 if i + 2 >= n else i + 2]
        out[i] = (v0 + (v1 << 2) + (v2 * 6) + (v3 << 2) + v4 + 8) >> 4
    return out


def build_highlight_map(y_plane: bytes | bytearray, width: int, height: int, stride_y: int) -> tuple[int, int, bytearray]:
    """Compute the 1/16 downsampled and wide-smoothed highlight map."""
    gw = width // TILE_SIZE
    gh = height // TILE_SIZE
    if gw < 2 or gh < 2 or gw * gh > MAX_GRID_BYTES:
        return 0, 0, bytearray()

    buf = bytearray(gw * gh)
    offsets = (2, 6, 10, 14)
    for gy in range(gh):
        base_y = gy * TILE_SIZE
        for gx in range(gw):
            base_x = gx * TILE_SIZE
            sum_q = 0
            max_q = 0
            for oy in offsets:
                row_off = (base_y + oy) * stride_y + base_x
                for ox in offsets:
                    yv = y_plane[row_off + ox]
                    if yv > THRESHOLD:
                        ex = yv - THRESHOLD
                        eq = ex * ex
                        sum_q += eq
                        if eq > max_q:
                            max_q = eq
            val = (sum_q + max_q * 8) >> 8
            buf[gy * gw + gx] = 255 if val > 255 else val

    def _binom_pass():
        for gy in range(gh):
            row_start = gy * gw
            buf[row_start:row_start + gw] = bytes(_blur_1d(list(buf[row_start:row_start + gw]), gw))
        for gx in range(gw):
            col = _blur_1d([buf[gy * gw + gx] for gy in range(gh)], gh)
            for gy in range(gh):
                buf[gy * gw + gx] = col[gy]

    _binom_pass()
    for _ in range(2):
        for gy in range(gh):
            row_start = gy * gw
            buf[row_start:row_start + gw] = bytes(_ema_1d(list(buf[row_start:row_start + gw]), gw))
        for gx in range(gw):
            col = _ema_1d([buf[gy * gw + gx] for gy in range(gh)], gh)
            for gy in range(gh):
                buf[gy * gw + gx] = col[gy]
    _binom_pass()

    return gw, gh, buf


def _tile_g(buf: bytearray, gw: int, gh: int, gx: int, gy: int, dx: int, dy: int) -> int:
    gx1 = gx + 1 if gx + 1 < gw else gx
    gy1 = gy + 1 if gy + 1 < gh else gy
    g00 = buf[gy * gw + gx]
    g10 = buf[gy * gw + gx1]
    g01 = buf[gy1 * gw + gx]
    g11 = buf[gy1 * gw + gx1]
    left = (g00 << 4) + (g01 - g00) * dy
    right = (g10 << 4) + (g11 - g10) * dy
    return ((left << 4) + (right - left) * dx + 128) >> 8


def _apply_y(y_val: int, g_val: int) -> int:
    eff = (g_val * (255 - y_val)) >> 8
    return _clamp_u8(y_val + ((eff * Y_LIFT + 128) >> 8))


def _apply_chroma_pair(cb: int, cr: int, y_avg: int, g_avg: int) -> tuple[int, int]:
    eff_c = (g_avg * (255 - y_avg)) >> 8
    cb_out = cb - ((eff_c * CB_SHIFT + 128) >> 8)
    cr_out = cr + ((eff_c * CR_SHIFT + 128) >> 8)
    return _clamp_u8(cb_out), _clamp_u8(cr_out)


def apply_frame_int(y_plane: bytes, c_plane: bytes, width: int, height: int,
                    stride_y: int, stride_c: int, image_format: int = 1,
                    strength_code: int = 2) -> tuple[bytes, bytes]:
    """Apply film halation to Y/C planes (exact match to C kernel)."""
    if image_format not in (1, 2) or width < 32 or height < 32 or width > 8192 or height > 8192:
        return bytes(y_plane), bytes(c_plane)
    if strength_code < 1 or strength_code >= len(STRENGTHS):
        return bytes(y_plane), bytes(c_plane)
    gain = STRENGTH_GAINS[strength_code]

    y_out = bytearray(y_plane)
    c_out = bytearray(c_plane)
    gw, gh, buf = build_highlight_map(y_out, width, height, stride_y)
    if gw == 0:
        return bytes(y_out), bytes(c_out)

    # Precompute tile-level activity so dark/midtone tiles skip with zero writes
    if image_format == 1:
        for y in range(height):
            gy = y >> 4
            if gy >= gh:
                gy = gh - 1
            dy = y - (gy << 4)
            if dy > 15:
                dy = 15
            gy1 = gy + 1 if gy + 1 < gh else gy
            row_y = y * stride_y
            row_c = y * stride_c
            x = 0
            while x + 1 < width:
                gx = x >> 4
                if gx >= gw:
                    gx = gw - 1
                gx1 = gx + 1 if gx + 1 < gw else gx
                g00 = buf[gy * gw + gx]
                g10 = buf[gy * gw + gx1]
                g01 = buf[gy1 * gw + gx]
                g11 = buf[gy1 * gw + gx1]
                if (g00 | g10 | g01 | g11) == 0:
                    # Skip remaining pairs in this tile
                    tile_end = (gx + 1) << 4
                    if gx == gw - 1 or tile_end > width:
                        tile_end = width
                    next_x = tile_end & ~1
                    if next_x <= x:
                        next_x = x + 2
                    x = next_x
                    continue
                dx0 = x - (gx << 4)
                if dx0 > 15:
                    dx0 = 15
                dx1 = (x + 1) - (gx << 4)
                if dx1 > 15:
                    dx1 = 15
                g0 = (_tile_g(buf, gw, gh, gx, gy, dx0, dy) * gain) >> 8
                g1 = (_tile_g(buf, gw, gh, gx, gy, dx1, dy) * gain) >> 8
                if g0 | g1:
                    y0 = y_out[row_y + x]
                    y1 = y_out[row_y + x + 1]
                    y_out[row_y + x] = _apply_y(y0, g0)
                    y_out[row_y + x + 1] = _apply_y(y1, g1)
                    cb_n, cr_n = _apply_chroma_pair(c_out[row_c + x], c_out[row_c + x + 1],
                                                    (y0 + y1) >> 1, (g0 + g1) >> 1)
                    c_out[row_c + x] = cb_n
                    c_out[row_c + x + 1] = cr_n
                x += 2
            if width & 1:
                gx = x >> 4
                if gx >= gw:
                    gx = gw - 1
                dx = min(15, x - (gx << 4))
                g0 = (_tile_g(buf, gw, gh, gx, gy, dx, dy) * gain) >> 8
                if g0:
                    y0 = y_out[row_y + x]
                    y_out[row_y + x] = _apply_y(y0, g0)
                    cb_n, cr_n = _apply_chroma_pair(c_out[row_c + x], c_out[row_c + x + 1], y0, g0)
                    c_out[row_c + x] = cb_n
                    c_out[row_c + x + 1] = cr_n
    else:
        y = 0
        while y + 1 < height:
            gy = y >> 4
            if gy >= gh:
                gy = gh - 1
            dy0 = y - (gy << 4)
            if dy0 > 15:
                dy0 = 15
            dy1 = (y + 1) - (gy << 4)
            if dy1 > 15:
                dy1 = 15
            gy1 = gy + 1 if gy + 1 < gh else gy
            row_y0 = y * stride_y
            row_y1 = (y + 1) * stride_y
            row_c = (y >> 1) * stride_c
            x = 0
            while x + 1 < width:
                gx = x >> 4
                if gx >= gw:
                    gx = gw - 1
                gx1 = gx + 1 if gx + 1 < gw else gx
                g00 = buf[gy * gw + gx]
                g10 = buf[gy * gw + gx1]
                g01 = buf[gy1 * gw + gx]
                g11 = buf[gy1 * gw + gx1]
                if (g00 | g10 | g01 | g11) == 0:
                    tile_end = (gx + 1) << 4
                    if gx == gw - 1 or tile_end > width:
                        tile_end = width
                    next_x = tile_end & ~1
                    if next_x <= x:
                        next_x = x + 2
                    x = next_x
                    continue
                dx0 = min(15, x - (gx << 4))
                dx1 = min(15, (x + 1) - (gx << 4))
                g00_px = (_tile_g(buf, gw, gh, gx, gy, dx0, dy0) * gain) >> 8
                g10_px = (_tile_g(buf, gw, gh, gx, gy, dx1, dy0) * gain) >> 8
                g01_px = (_tile_g(buf, gw, gh, gx, gy, dx0, dy1) * gain) >> 8
                g11_px = (_tile_g(buf, gw, gh, gx, gy, dx1, dy1) * gain) >> 8
                if g00_px | g10_px | g01_px | g11_px:
                    y00 = y_out[row_y0 + x]
                    y10 = y_out[row_y0 + x + 1]
                    y01 = y_out[row_y1 + x]
                    y11 = y_out[row_y1 + x + 1]
                    y_out[row_y0 + x] = _apply_y(y00, g00_px)
                    y_out[row_y0 + x + 1] = _apply_y(y10, g10_px)
                    y_out[row_y1 + x] = _apply_y(y01, g01_px)
                    y_out[row_y1 + x + 1] = _apply_y(y11, g11_px)
                    cb_n, cr_n = _apply_chroma_pair(
                        c_out[row_c + x], c_out[row_c + x + 1],
                        (y00 + y10 + y01 + y11) >> 2,
                        (g00_px + g10_px + g01_px + g11_px) >> 2,
                    )
                    c_out[row_c + x] = cb_n
                    c_out[row_c + x + 1] = cr_n
                x += 2
            if width & 1:
                gx = min(gw - 1, x >> 4)
                dx = min(15, x - (gx << 4))
                g0 = (_tile_g(buf, gw, gh, gx, gy, dx, dy0) * gain) >> 8
                g1 = (_tile_g(buf, gw, gh, gx, gy, dx, dy1) * gain) >> 8
                if g0 | g1:
                    y0 = y_out[row_y0 + x]
                    y1 = y_out[row_y1 + x]
                    y_out[row_y0 + x] = _apply_y(y0, g0)
                    y_out[row_y1 + x] = _apply_y(y1, g1)
                    cb_n, cr_n = _apply_chroma_pair(
                        c_out[row_c + x], c_out[row_c + x + 1],
                        (y0 + y1) >> 1, (g0 + g1) >> 1,
                    )
                    c_out[row_c + x] = cb_n
                    c_out[row_c + x + 1] = cr_n
            y += 2
        if height & 1:
            gy = min(gh - 1, y >> 4)
            dy = min(15, y - (gy << 4))
            row_y = y * stride_y
            row_c = (y >> 1) * stride_c
            x = 0
            while x + 1 < width:
                gx = min(gw - 1, x >> 4)
                dx0 = min(15, x - (gx << 4))
                dx1 = min(15, (x + 1) - (gx << 4))
                g0 = (_tile_g(buf, gw, gh, gx, gy, dx0, dy) * gain) >> 8
                g1 = (_tile_g(buf, gw, gh, gx, gy, dx1, dy) * gain) >> 8
                if g0 | g1:
                    y0 = y_out[row_y + x]
                    y1 = y_out[row_y + x + 1]
                    y_out[row_y + x] = _apply_y(y0, g0)
                    y_out[row_y + x + 1] = _apply_y(y1, g1)
                    cb_n, cr_n = _apply_chroma_pair(c_out[row_c + x], c_out[row_c + x + 1],
                                                    (y0 + y1) >> 1, (g0 + g1) >> 1)
                    c_out[row_c + x] = cb_n
                    c_out[row_c + x + 1] = cr_n
                x += 2
            if width & 1:
                gx = min(gw - 1, x >> 4)
                dx = min(15, x - (gx << 4))
                g0 = (_tile_g(buf, gw, gh, gx, gy, dx, dy) * gain) >> 8
                if g0:
                    y0 = y_out[row_y + x]
                    y_out[row_y + x] = _apply_y(y0, g0)
                    cb_n, cr_n = _apply_chroma_pair(c_out[row_c + x], c_out[row_c + x + 1], y0, g0)
                    c_out[row_c + x] = cb_n
                    c_out[row_c + x + 1] = cr_n

    return bytes(y_out), bytes(c_out)
