/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * Film Finish post-hook (v7 fast edition): optical vignette (center-skipping),
 * rich amber-orange film light leak (1D precomputed lookup, zero inner division),
 * and refined gallery/Polaroid white border frames (u32 word fills) rendered
 * directly onto the main JPEG Y/C planes (NV16 / NV12). Never touches NEF.
 * Pixel contract matches z30_extensions.host.film_finish.apply_film_finish.
 */

#include <stdint.h>

typedef unsigned int u32;
typedef int s32;
typedef unsigned short u16;
typedef unsigned char u8;

struct ff_call {
    const u32 *args;    /* stock encode argument block; args[0] = image descriptor */
    const u8 *ctx;      /* capture context (r4) */
    u32 site;           /* return address of the encode call (site + 5) */
    u32 *cam_state;     /* camera_profile state block */
};

enum {
    CS_ACTIVE_ID = 0,
    CS_VIGNETTE  = 74,  /* +296: 0=OFF, 1=Low, 2=Mid, 3=High */
    CS_LEAK      = 75,  /* +300: 0=OFF, 1=Subtle, 2=Warm, 3=Random */
    CS_FRAME     = 76,  /* +304: 0=OFF, 1=Bar, 2=Polaroid */
};

#define SITE_MAIN      0x100A619Du
#define INFO_FIELD     0x3A4u
#define KIND_OFFSET    0x228u
#define ORIENT_OFFSET  0x2615u
#define KIND_RAW_JPEG  0u
#define KIND_JPEG      3u

#define ORIENT_LANDSCAPE 0u
#define ORIENT_CCW       1u
#define ORIENT_CW        2u

#define VIGNETTE_START    128
#define VIGNETTE_MIN_GAIN 92

/* Rich amber-orange film burn (saturated warm chroma, restrained Y lift). */
#define LEAK_CB 52u
#define LEAK_CR 212u
#define LEAK_LUT_MAX 800u

#define FRAME_Y  248u
#define FRAME_CB 128u
#define FRAME_CR 128u
#define FRAME_Y4 0xF8F8F8F8u
#define FRAME_C4 0x80808080u

#ifdef HOST_TEST
#define CACHE_CLEAN_INVALIDATE(p, n) do { (void)(p); (void)(n); } while (0)
#define CACHE_CLEAN(p, n) do { (void)(p); (void)(n); } while (0)
#define MS_CLOCK_VAL (0u)
#define ENTRY_ATTR __attribute__((section(".text.entry")))
#else
#define CACHE_CLEAN_INVALIDATE ((void (*)(void *, u32))0x10204B7Du)
#define CACHE_CLEAN ((void (*)(void *, u32))0x10204B0Du)
#define MS_CLOCK_VAL (*(volatile u32 *)0xC18EB098u)
#define ENTRY_ATTR __attribute__((section(".text.entry")))
#endif

static inline u16 rd_u16(const u8 *p)
{
    return (u16)((u16)p[0] | ((u16)p[1] << 8));
}

static inline u32 rd_u32(const u8 *p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}

static inline u8 clamp_u8(s32 v)
{
    if (v < 0) return 0u;
    if (v > 255) return 255u;
    return (u8)v;
}

static inline u32 isqrt_u32(u32 v)
{
    u32 res = 0u;
    u32 bit = 1u << 30;
    while (bit > v) bit >>= 2;
    while (bit) {
        if (v >= res + bit) {
            v -= res + bit;
            res = (res >> 1) + bit;
        } else {
            res >>= 1;
        }
        bit >>= 2;
    }
    return res;
}

#ifndef HOST_TEST
static u32 translate(u32 va)
{
    u32 cpsr, par = va;
    __asm__ volatile ("mrs %0, cpsr" : "=r"(cpsr));
    __asm__ volatile ("cpsid i" ::: "memory");
    __asm__ volatile ("mcr p15, 0, %0, c7, c8, 1\n\tisb\n\tmrc p15, 0, %0, c7, c4, 0" : "+r"(par) :: "memory");
    if (!(cpsr & 0x80u))
        __asm__ volatile ("cpsie i" ::: "memory");
    return par;
}

static u32 check_pages(u32 begin, u32 end)
{
    u32 cpsr, sctlr, ttbcr, kind = 1u;
    __asm__ volatile ("mrs %0, cpsr" : "=r"(cpsr));
    if ((cpsr & 31u) != 0x13u && (cpsr & 31u) != 0x1Fu)
        return 0u;
    __asm__ volatile ("mrc p15, 0, %0, c1, c0, 0" : "=r"(sctlr));
    __asm__ volatile ("mrc p15, 0, %0, c2, c0, 2" : "=r"(ttbcr));
    if (!(sctlr & 1u) || (ttbcr & 0x80000000u))
        return 0u;
    for (u32 va = begin & ~0xFFFu; va < end; va += 0x1000u) {
        u32 par = translate(va);
        u32 pa = (par & 2u) ? (par & 0xFF000000u) | (va & 0x00FFF000u) : par & 0xFFFFF000u;
        if ((par & 1u) || pa != va)
            return 0u;
        u32 inner = (par >> 4) & 7u, outer = (par >> 2) & 3u;
        if (inner == 1u || inner == 3u)
            return 0u;
        if (inner || outer)
            kind = 2u;
    }
    return kind;
}
#else
static u32 check_pages(u32 begin, u32 end)
{
    (void)begin; (void)end;
    return 1u;
}
#endif

static void fill_span_u32(u8 *dst, u32 span, u32 pat4, u8 b0, u8 b1)
{
    u32 i = 0u;
    while (i < span && (((u32)(uintptr_t)(dst + i)) & 3u)) {
        dst[i] = (i & 1u) ? b1 : b0;
        i++;
    }
    if (i < span && (i & 1u)) {
        /* Swap pattern phase if unaligned start was odd (chroma never hits this since rx0 is even). */
        u32 pswap = ((pat4 & 0xFFu) << 8) | ((pat4 >> 8) & 0xFFu);
        pswap |= (pswap << 16);
        while (i + 4u <= span) {
            *(u32 *)(dst + i) = pswap;
            i += 4u;
        }
    } else {
        while (i + 4u <= span) {
            *(u32 *)(dst + i) = pat4;
            i += 4u;
        }
    }
    while (i < span) {
        dst[i] = (i & 1u) ? b1 : b0;
        i++;
    }
}

static void fill_rect(u8 *yb, u8 *cb, u32 width, u32 height, u32 pitch_y, u32 pitch_c,
                      u32 fmt, u32 rx0, u32 ry0, u32 rx1, u32 ry1, u32 maintain)
{
    rx0 &= ~1u;
    rx1 = (rx1 + 1u) & ~1u;
    if (rx1 > width) rx1 = width;
    if (ry1 > height) ry1 = height;
    if (rx0 >= rx1 || ry0 >= ry1) return;
    u32 span = rx1 - rx0;
    u32 is_420 = (fmt == 2u);
    for (u32 y = ry0; y < ry1; ++y) {
        u8 *yr = yb + y * pitch_y + rx0;
        fill_span_u32(yr, span, FRAME_Y4, FRAME_Y, FRAME_Y);
        if (maintain) CACHE_CLEAN(yr, span);
        if (!is_420 || ((y & 1u) == 0u)) {
            u32 cy = is_420 ? (y >> 1) : y;
            u8 *cr = cb + cy * pitch_c + rx0;
            fill_span_u32(cr, span, FRAME_C4, FRAME_CB, FRAME_CR);
            if (maintain) CACHE_CLEAN(cr, span);
        }
    }
}

static void apply_vignette(u8 *yb, u32 width, u32 height, u32 pitch_y, u32 level,
                           u32 x_lo, u32 x_hi, u32 y_lo, u32 y_hi, u32 maintain)
{
    static const s32 K_TBL[4] = { 0, 44, 92, 148 };
    s32 k = K_TBL[level & 3u];
    if (!k || x_lo >= x_hi || y_lo >= y_hi) return;
    s32 w = (s32)width;
    s32 h = (s32)height;
    /* Division-free Q16 stepping + exact center-circle skip (zero I/O on untouched center!). */
    s32 step_x = (512 << 16) / w;
    s32 step_y = (512 << 16) / h;
    s32 nx0_q = (s32)((((long long)(1 - w)) * (256LL << 16)) / w);
    s32 ny0_q = (s32)((((long long)(1 - h)) * (256LL << 16)) / h);

    for (u32 y = y_lo; y < y_hi; ++y) {
        s32 ny = (ny0_q + (s32)y * step_y) >> 16;
        s32 ny2 = (ny * ny) >> 8;
        s32 rem = VIGNETTE_START - ny2;
        u8 *yr = yb + y * pitch_y;
        if (rem < 0) {
            /* Entire row outside center circle. */
            if (maintain) CACHE_CLEAN_INVALIDATE(yr + x_lo, x_hi - x_lo);
            s32 nx_q = nx0_q + (s32)x_lo * step_x;
            for (u32 x = x_lo; x < x_hi; ++x) {
                s32 nx = nx_q >> 16;
                nx_q += step_x;
                s32 r2 = ((nx * nx) >> 8) + ny2;
                s32 gain = 256 - (((r2 - VIGNETTE_START) * k) >> 9);
                if (gain < VIGNETTE_MIN_GAIN) gain = VIGNETTE_MIN_GAIN;
                yr[x] = (u8)(((s32)yr[x] * gain) >> 8);
            }
            if (maintain) CACHE_CLEAN(yr + x_lo, x_hi - x_lo);
        } else {
            /* Compute max |nx| strictly inside center circle: ((nx*nx)>>8) <= rem. */
            u32 max_nx = isqrt_u32((u32)((rem + 1) << 8) - 1u);
            s32 inner_l_q = (-(s32)max_nx << 16) - nx0_q;
            s32 inner_r_q = (((s32)max_nx + 1) << 16) - nx0_q;
            s32 il = (inner_l_q + step_x - 1) / step_x;
            s32 ir = inner_r_q / step_x;
            if (il < (s32)x_lo) il = (s32)x_lo;
            if (ir > (s32)x_hi) ir = (s32)x_hi;
            /* Process left wing [x_lo, il) */
            if ((s32)x_lo < il) {
                u32 lw = (u32)il - x_lo;
                if (maintain) CACHE_CLEAN_INVALIDATE(yr + x_lo, lw);
                s32 nx_q = nx0_q + (s32)x_lo * step_x;
                for (u32 x = x_lo; x < (u32)il; ++x) {
                    s32 nx = nx_q >> 16;
                    nx_q += step_x;
                    s32 r2 = ((nx * nx) >> 8) + ny2;
                    if (r2 > VIGNETTE_START) {
                        s32 gain = 256 - (((r2 - VIGNETTE_START) * k) >> 9);
                        if (gain < VIGNETTE_MIN_GAIN) gain = VIGNETTE_MIN_GAIN;
                        yr[x] = (u8)(((s32)yr[x] * gain) >> 8);
                    }
                }
                if (maintain) CACHE_CLEAN(yr + x_lo, lw);
            }
            /* Process right wing [ir, x_hi) */
            if (ir < (s32)x_hi) {
                u32 rx0 = (ir < (s32)x_lo) ? x_lo : (u32)ir;
                u32 rw = x_hi - rx0;
                if (maintain) CACHE_CLEAN_INVALIDATE(yr + rx0, rw);
                s32 nx_q = nx0_q + (s32)rx0 * step_x;
                for (u32 x = rx0; x < x_hi; ++x) {
                    s32 nx = nx_q >> 16;
                    nx_q += step_x;
                    s32 r2 = ((nx * nx) >> 8) + ny2;
                    if (r2 > VIGNETTE_START) {
                        s32 gain = 256 - (((r2 - VIGNETTE_START) * k) >> 9);
                        if (gain < VIGNETTE_MIN_GAIN) gain = VIGNETTE_MIN_GAIN;
                        yr[x] = (u8)(((s32)yr[x] * gain) >> 8);
                    }
                }
                if (maintain) CACHE_CLEAN(yr + rx0, rw);
            }
        }
    }
}

static void apply_leak_edge(u8 *yb, u8 *cb, u32 width, u32 height, u32 pitch_y, u32 pitch_c,
                            u32 fmt, u32 edge, u32 ori, u32 span_div, u32 peak, u32 cy_third,
                            u32 fx_lo, u32 fx_hi, u32 fy_lo, u32 fy_hi, u32 maintain)
{
    if (!peak) return;
    u32 mapped = edge & 3u;
    if (ori == ORIENT_CCW) {
        static const u8 M_CCW[4] = { 3u, 2u, 0u, 1u };
        mapped = M_CCW[mapped];
    } else if (ori == ORIENT_CW) {
        static const u8 M_CW[4] = { 2u, 3u, 1u, 0u };
        mapped = M_CW[mapped];
    }
    u32 is_420 = (fmt == 2u);
    u16 w_lut[LEAK_LUT_MAX];
    u8 cb_lut[LEAK_LUT_MAX];
    u8 cr_lut[LEAK_LUT_MAX];

    if (mapped == 0u || mapped == 1u) {
        u32 span = (width / span_div) & ~1u;
        if (span < 2u) span = 2u;
        if (span > LEAK_LUT_MAX) span = LEAK_LUT_MAX;
        for (u32 d = 0u; d < span; ++d) {
            u32 t = ((span - d) * 256u) / span;
            u32 t2 = (t * t) >> 8;
            w_lut[d] = (u16)((t2 * t) >> 8);
            /* Deep crimson-orange at film edge -> warm amber gold inward. */
            cb_lut[d] = (u8)(78u - ((32u * t) >> 8));
            cr_lut[d] = (u8)(178u + ((44u * t) >> 8));
        }
        u32 x0 = (mapped == 0u) ? 0u : (width - span);
        u32 x1 = x0 + span;
        u32 ax0 = (x0 < fx_lo) ? fx_lo : x0;
        u32 ax1 = (x1 > fx_hi) ? fx_hi : x1;
        if (ax0 >= ax1) return;
        s32 cy = (s32)((height * cy_third) / 6u);
        s32 half_h = (s32)((height * 3u) / 5u);
        if (half_h < 1) half_h = 1;
        u32 c_x0 = ax0 & ~1u;
        u32 c_span = ((ax1 + 1u) & ~1u) - c_x0;
        for (u32 y = fy_lo; y < fy_hi; ++y) {
            s32 vy = (s32)y - cy;
            if (vy < 0) vy = -vy;
            u32 v_w = (vy >= half_h) ? 48u : (48u + (u32)(((half_h - vy) * 208) / half_h));
            u32 row_pk = (v_w * peak) >> 8;
            if (!row_pk) continue;
            u8 *yr = yb + y * pitch_y;
            u32 do_c = !is_420 || ((y & 1u) == 0u);
            u32 cy_row = is_420 ? (y >> 1) : y;
            u8 *cr = cb + cy_row * pitch_c;
            if (maintain) {
                CACHE_CLEAN_INVALIDATE(yr + ax0, ax1 - ax0);
                if (do_c) CACHE_CLEAN_INVALIDATE(cr + c_x0, c_span);
            }
            for (u32 x = ax0; x < ax1; ++x) {
                u32 dist = (mapped == 0u) ? (x - x0) : (x1 - 1u - x);
                u32 a = ((u32)w_lut[dist] * row_pk) >> 8;
                if (!a) continue;
                u32 yv = yr[x];
                yr[x] = clamp_u8((s32)yv + (s32)(((255u - yv) * a * 3u) >> 10));
                if (do_c && ((x & 1u) == 0u)) {
                    u32 ac = a;
                    if (ac > 224u) ac = 224u;
                    u32 inv = 256u - ac;
                    cr[x] = clamp_u8((s32)(((u32)cr[x] * inv + (u32)cb_lut[dist] * ac) >> 8));
                    cr[x + 1u] = clamp_u8((s32)(((u32)cr[x + 1u] * inv + (u32)cr_lut[dist] * ac) >> 8));
                }
            }
            if (maintain) {
                CACHE_CLEAN(yr + ax0, ax1 - ax0);
                if (do_c) CACHE_CLEAN(cr + c_x0, c_span);
            }
        }
    } else {
        u32 span = (height / span_div) & ~1u;
        if (span < 2u) span = 2u;
        if (span > LEAK_LUT_MAX) span = LEAK_LUT_MAX;
        for (u32 d = 0u; d < span; ++d) {
            u32 t = ((span - d) * 256u) / span;
            u32 t2 = (t * t) >> 8;
            w_lut[d] = (u16)((t2 * t) >> 8);
            cb_lut[d] = (u8)(78u - ((32u * t) >> 8));
            cr_lut[d] = (u8)(178u + ((44u * t) >> 8));
        }
        u32 y0 = (mapped == 2u) ? 0u : (height - span);
        u32 y1 = y0 + span;
        u32 ay0 = (y0 < fy_lo) ? fy_lo : y0;
        u32 ay1 = (y1 > fy_hi) ? fy_hi : y1;
        if (ay0 >= ay1) return;
        s32 cx = (s32)((width * cy_third) / 6u);
        s32 half_w = (s32)((width * 3u) / 5u);
        if (half_w < 1) half_w = 1;
        u32 inv_half_w = ((u32)(208u << 16)) / (u32)half_w;
        for (u32 y = ay0; y < ay1; ++y) {
            u32 dist = (mapped == 2u) ? (y - y0) : (y1 - 1u - y);
            u32 wy = ((u32)w_lut[dist] * peak) >> 8;
            if (!wy) continue;
            u8 *yr = yb + y * pitch_y;
            u32 do_c = !is_420 || ((y & 1u) == 0u);
            u32 cy_row = is_420 ? (y >> 1) : y;
            u8 *cr = cb + cy_row * pitch_c;
            if (maintain) {
                CACHE_CLEAN_INVALIDATE(yr + fx_lo, fx_hi - fx_lo);
                if (do_c) CACHE_CLEAN_INVALIDATE(cr + (fx_lo & ~1u), ((fx_hi + 1u) & ~1u) - (fx_lo & ~1u));
            }
            for (u32 x = fx_lo; x < fx_hi; ++x) {
                s32 vx = (s32)x - cx;
                if (vx < 0) vx = -vx;
                u32 v_w = (vx >= half_w) ? 48u : (48u + (((u32)(half_w - vx) * inv_half_w) >> 16));
                u32 a = (wy * v_w) >> 8;
                if (!a) continue;
                u32 yv = yr[x];
                yr[x] = clamp_u8((s32)yv + (s32)(((255u - yv) * a * 3u) >> 10));
                if (do_c && ((x & 1u) == 0u)) {
                    u32 ac = a;
                    if (ac > 224u) ac = 224u;
                    u32 inv = 256u - ac;
                    cr[x] = clamp_u8((s32)(((u32)cr[x] * inv + (u32)cb_lut[dist] * ac) >> 8));
                    cr[x + 1u] = clamp_u8((s32)(((u32)cr[x + 1u] * inv + (u32)cr_lut[dist] * ac) >> 8));
                }
            }
            if (maintain) {
                CACHE_CLEAN(yr + fx_lo, fx_hi - fx_lo);
                if (do_c) CACHE_CLEAN(cr + (fx_lo & ~1u), ((fx_hi + 1u) & ~1u) - (fx_lo & ~1u));
            }
        }
    }
}

static void apply_leak(u8 *yb, u8 *cb, u32 width, u32 height, u32 pitch_y, u32 pitch_c,
                       u32 fmt, u32 mode, u32 ori, u32 seed,
                       u32 fx_lo, u32 fx_hi, u32 fy_lo, u32 fy_hi, u32 maintain)
{
    if (fx_lo >= fx_hi || fy_lo >= fy_hi) return;
    if (mode == 1u) {
        /* Subtle balanced dual-corner kiss */
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, 0u, ori, 10u, 92u, 2u, fx_lo, fx_hi, fy_lo, fy_hi, maintain);
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, 1u, ori, 14u, 60u, 4u, fx_lo, fx_hi, fy_lo, fy_hi, maintain);
    } else if (mode == 2u) {
        /* Warm dual-edge organic amber-red burn */
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, 1u, ori, 8u, 152u, 3u, fx_lo, fx_hi, fy_lo, fy_hi, maintain);
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, 0u, ori, 11u, 84u, 1u, fx_lo, fx_hi, fy_lo, fy_hi, maintain);
    } else if (mode == 3u) {
        /* Random primary + softer opposite-edge echo */
        u32 e1 = seed & 3u;
        u32 e2 = e1 ^ 1u;
        u32 c1 = (seed & 4u) ? 2u : 4u;
        u32 c2 = (seed & 4u) ? 4u : 2u;
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, e1, ori, 9u, 136u, c1, fx_lo, fx_hi, fy_lo, fy_hi, maintain);
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, e2, ori, 12u, 72u, c2, fx_lo, fx_hi, fy_lo, fy_hi, maintain);
    }
}

ENTRY_ATTR u32 film_finish(const struct ff_call *c)
{
    if (!c || !c->cam_state || !c->args || !c->ctx)
        return 0u;
    u32 vig = c->cam_state[CS_VIGNETTE];
    u32 leak = c->cam_state[CS_LEAK];
    u32 frame = c->cam_state[CS_FRAME];
    if (vig > 3u) vig = 0u;
    if (leak > 3u) leak = 0u;
    if (frame > 2u) frame = 0u;
    if (!vig && !leak && !frame)
        return 0u;
    if (c->site != SITE_MAIN)
        return 0u;
    const u8 *info = *(const u8 *const *)(c->ctx + INFO_FIELD);
    if (!info)
        return 0u;
    u32 kind = info[KIND_OFFSET];
    if (kind != KIND_JPEG && kind != KIND_RAW_JPEG)
        return 0u;

    const u8 *desc = (const u8 *)c->args[0];
    if (!desc)
        return 0u;
    u32 fmt = desc[0];
    if (fmt != 1u && fmt != 2u)
        return 0u;
    /* Z30 stock JPEG encode descriptor layout (matches date_stamp.py & halation.c). */
    u32 pitch_y = rd_u16(desc + 2);
    u32 pitch_c = rd_u16(desc + 4);
    u32 width = rd_u16(desc + 10);
    u32 height = rd_u16(desc + 12);
    u32 yb_addr = rd_u32(desc + 20);
    u32 cb_addr = rd_u32(desc + 24);
    u32 c_span = (width + 1u) & ~1u;
    if (width < 64u || height < 64u || (width & 1u) || (height & 1u) ||
        !yb_addr || !cb_addr || pitch_y < width || pitch_c < c_span)
        return 0u;

    u32 y_end = yb_addr + (height - 1u) * pitch_y + width;
    u32 c_rows = (fmt == 2u) ? ((height + 1u) >> 1) : height;
    u32 c_end = cb_addr + (c_rows - 1u) * pitch_c + c_span;
    if (y_end <= yb_addr || c_end <= cb_addr || (cb_addr < y_end && yb_addr < c_end))
        return 0u;
    u32 pk_y = check_pages(yb_addr, y_end);
    u32 pk_c = check_pages(cb_addr, c_end);
    if (!pk_y || !pk_c)
        return 0u;
    u32 maintain = (pk_y == 2u || pk_c == 2u) ? 1u : 0u;
    u32 ori = info[ORIENT_OFFSET];

    u32 top = 0u, bottom = 0u, left = 0u, right = 0u;
    if (frame) {
        u32 short_s = (width < height) ? width : height;
        /* Refined gallery proportions matching mobile-camera Leica/Hasselblad frames. */
        u32 bot = (frame == 1u) ? ((short_s / 11u) & ~1u) : ((short_s / 9u) & ~1u);
        u32 side = (frame == 1u) ? 0u : ((short_s / 30u) & ~1u);
        top = side; bottom = side; left = side; right = side;
        /* Verified against physical Z30 EXIF ori=8 (CCW -> raw left) & ori=6 (CW -> raw right). */
        if (ori == ORIENT_CCW) left = bot;
        else if (ori == ORIENT_CW) right = bot;
        else bottom = bot;
    }

    if (vig) {
        apply_vignette((u8 *)yb_addr, width, height, pitch_y, vig,
                       left, width - right, top, height - bottom, maintain);
    }
    if (leak) {
#ifdef HOST_TEST
        u32 seed = c->cam_state[CS_ACTIVE_ID] >> 16;
#else
        u32 seed = MS_CLOCK_VAL ^ (width << 3) ^ (height << 1);
#endif
        apply_leak((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt,
                   leak, ori, seed, left, width - right, top, height - bottom, maintain);
    }
    if (frame) {
        if (top) fill_rect((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt, 0u, 0u, width, top, maintain);
        if (bottom) fill_rect((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt, 0u, height - bottom, width, height, maintain);
        if (left) fill_rect((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt, 0u, 0u, left, height, maintain);
        if (right) fill_rect((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt, width - right, 0u, width, height, maintain);
    }
    return 1u;
}
