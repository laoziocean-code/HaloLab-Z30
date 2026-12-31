/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * Film Finish post-hook (v15 fast edition): optical vignette (center-skipping),
 * rich amber-orange film light leak (1D precomputed lookup, zero inner division),
 * and refined gallery/Polaroid white border frames (u32 word fills) rendered
 * directly onto the main JPEG Y/C planes (NV16 / NV12). Never touches NEF.
 *
 * v15 optimizations:
 *   - Unified WBWA cached VA alias via pipeline pipe_alias() shared across vignette,
 *     light leak and white frame (single whole-cache clean+invalidate before & after,
 *     eliminating ~10,000 IRQ-masked check_pages calls).
 *   - Dual-core par_for over 32-row horizontal bands for vignette and light leak.
 *   - 32-bit word burst fills for white border frames directly on the cached alias.
 *
 * Pixel contract matches z30_extensions.host.film_finish.apply_film_finish.
 */

#include <stdint.h>

typedef unsigned int u32;
typedef int s32;
typedef unsigned short u16;
typedef unsigned char u8;

typedef u32 (*ff_par_cb)(void *arg, u32 begin, u32 end, u32 who);
typedef u32 (*ff_par_for_fn)(ff_par_cb fn, void *arg, u32 count, u32 step);
typedef u32 (*ff_alias_fn)(u32 va, u32 bytes);

struct ff_call {
    const u32 *args;           /* stock encode argument block; args[0] = image descriptor */
    const u8 *ctx;             /* capture context (r4) */
    u32 site;                  /* return address of the encode call (site + 5) */
    u32 *cam_state;            /* camera_profile state block */
    ff_par_for_fn par_for;     /* optional dual-core dispatcher (0 = single core) */
    ff_alias_fn pipe_alias;    /* optional WBWA cached alias mapper (0 = fallback) */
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
#define LEAK_LUT_MAX 800u

#define FRAME_Y  248u
#define FRAME_CB 128u
#define FRAME_CR 128u
#define FRAME_Y4 0xF8F8F8F8u
#define FRAME_C4 0x80808080u
#define FRAME_DARK_Y  18u
#define FRAME_DARK_Y4 0x12121212u
#define FRAME_FILM_Y  14u
#define FRAME_FILM_Y4 0x0E0E0E0Eu
#define FRAME_HOLE_Y  40u
#define FRAME_HOLE_Y4 0x28282828u
#define WHOLE_CACHE_SZ 0x50000u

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

static void fill_rect_y(u8 *yb, u8 *cb, u32 width, u32 height, u32 pitch_y, u32 pitch_c,
                        u32 fmt, u32 rx0, u32 ry0, u32 rx1, u32 ry1, u8 y_val, u32 y4, u32 maintain)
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
        fill_span_u32(yr, span, y4, y_val, y_val);
        if (maintain) CACHE_CLEAN(yr, span);
        if (!is_420 || ((y & 1u) == 0u)) {
            u32 cy = is_420 ? (y >> 1) : y;
            u8 *cr = cb + cy * pitch_c + rx0;
            fill_span_u32(cr, span, FRAME_C4, FRAME_CB, FRAME_CR);
            if (maintain) CACHE_CLEAN(cr, span);
        }
    }
}

static void draw_sprockets_horiz(u8 *yb, u8 *cb, u32 width, u32 height, u32 pitch_y, u32 pitch_c,
                                 u32 fmt, u32 rail_y0, u32 rail_h, u32 maintain)
{
    u32 pitch = (width / 19u) & ~1u;
    if (pitch < 24u) pitch = 24u;
    u32 hw = ((pitch * 44u) / 100u) & ~1u;
    if (hw < 10u) hw = 10u;
    u32 hh = ((rail_h * 48u) / 100u) & ~1u;
    if (hh < 6u) hh = 6u;
    u32 hy0 = rail_y0 + (rail_h - hh) / 2u;
    for (u32 hx = pitch / 3u; hx + hw + 4u <= width; hx += pitch) {
        fill_rect_y(yb, cb, width, height, pitch_y, pitch_c, fmt,
                    hx, hy0, hx + hw, hy0 + hh, FRAME_HOLE_Y, FRAME_HOLE_Y4, maintain);
    }
}

static void draw_sprockets_vert(u8 *yb, u8 *cb, u32 width, u32 height, u32 pitch_y, u32 pitch_c,
                                u32 fmt, u32 rail_x0, u32 rail_w, u32 maintain)
{
    u32 pitch = (height / 19u) & ~1u;
    if (pitch < 24u) pitch = 24u;
    u32 hh = ((pitch * 44u) / 100u) & ~1u;
    if (hh < 10u) hh = 10u;
    u32 hw = ((rail_w * 48u) / 100u) & ~1u;
    if (hw < 6u) hw = 6u;
    u32 hx0 = rail_x0 + (rail_w - hw) / 2u;
    for (u32 hy = pitch / 3u; hy + hh + 4u <= height; hy += pitch) {
        fill_rect_y(yb, cb, width, height, pitch_y, pitch_c, fmt,
                    hx0, hy, hx0 + hw, hy + hh, FRAME_HOLE_Y, FRAME_HOLE_Y4, maintain);
    }
}

struct vig_job {
    u8 *yb;
    u32 width;
    u32 height;
    u32 pitch_y;
    s32 k;
    s32 step_x;
    s32 step_y;
    s32 nx0_q;
    s32 ny0_q;
    u32 x_lo;
    u32 x_hi;
    u32 y_lo;
    u32 maintain;
};

static u32 vignette_worker(void *arg, u32 begin, u32 end, u32 who)
{
    (void)who;
    const struct vig_job *j = (const struct vig_job *)arg;
    u8 *yb = j->yb;
    u32 pitch_y = j->pitch_y, x_lo = j->x_lo, x_hi = j->x_hi, maintain = j->maintain;
    s32 k = j->k, step_x = j->step_x, step_y = j->step_y;
    s32 nx0_q = j->nx0_q, ny0_q = j->ny0_q;
    u32 y_start = j->y_lo + begin;
    u32 y_end = j->y_lo + end;

    for (u32 y = y_start; y < y_end; ++y) {
        s32 ny = (ny0_q + (s32)y * step_y) >> 16;
        s32 ny2 = (ny * ny) >> 8;
        s32 rem = VIGNETTE_START - ny2;
        u8 *yr = yb + y * pitch_y;
        if (rem < 0) {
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
            u32 max_nx = isqrt_u32((u32)((rem + 1) << 8) - 1u);
            s32 inner_l_q = (-(s32)max_nx << 16) - nx0_q;
            s32 inner_r_q = (((s32)max_nx + 1) << 16) - nx0_q;
            s32 il = (inner_l_q + step_x - 1) / step_x;
            s32 ir = inner_r_q / step_x;
            if (il < (s32)x_lo) il = (s32)x_lo;
            if (ir > (s32)x_hi) ir = (s32)x_hi;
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
    return 0u;
}

static void apply_vignette(u8 *yb, u32 width, u32 height, u32 pitch_y, u32 level,
                           u32 x_lo, u32 x_hi, u32 y_lo, u32 y_hi, u32 maintain,
                           ff_par_for_fn par_for)
{
    static const s32 K_TBL[4] = { 0, 44, 92, 148 };
    s32 k = K_TBL[level & 3u];
    if (!k || x_lo >= x_hi || y_lo >= y_hi) return;
    s32 w = (s32)width;
    s32 h = (s32)height;
    struct vig_job job;
    job.yb = yb;
    job.width = width;
    job.height = height;
    job.pitch_y = pitch_y;
    job.k = k;
    job.step_x = (512 << 16) / w;
    job.step_y = (512 << 16) / h;
    job.nx0_q = (s32)((((long long)(1 - w)) * (256LL << 16)) / w);
    job.ny0_q = (s32)((((long long)(1 - h)) * (256LL << 16)) / h);
    job.x_lo = x_lo;
    job.x_hi = x_hi;
    job.y_lo = y_lo;
    job.maintain = maintain;

    u32 count = y_hi - y_lo;
    if (par_for && count >= 64u) {
        par_for(vignette_worker, &job, count, 32u);
    } else {
        vignette_worker(&job, 0u, count, 0u);
    }
}

struct leak_job {
    u8 *yb;
    u8 *cb;
    u32 pitch_y;
    u32 pitch_c;
    u32 is_420;
    u32 horiz; /* 1 = left/right edge (mapped 0/1), 0 = top/bottom edge (mapped 2/3) */
    u32 mapped;
    u32 x0, x1, ax0, ax1;
    u32 y0, y1, ay0;
    u32 peak;
    s32 c_mid;
    s32 half_ext;
    u32 inv_half_w;
    u32 maintain;
    u32 phase;
    u32 wave_span;
    const u16 *w_lut;
    const u8 *cb_lut;
    const u8 *cr_lut;
};

static u32 leak_wave(u32 u, u32 phase)
{
    static const s32 SIN16[16] = {
        0, 98, 181, 237, 256, 237, 181, 98,
        0, -98, -181, -237, -256, -237, -181, -98
    };
    s32 w = 200 + ((SIN16[(u >> 4) & 15u] * 38 + SIN16[((u >> 3) + phase) & 15u] * 18) >> 8);
    if (w < 144) w = 144;
    if (w > 256) w = 256;
    return (u32)w;
}

static void build_burn_luts(u32 span, u16 *w_lut, u8 *cb_lut, u8 *cr_lut)
{
    for (u32 d = 0u; d < span; ++d) {
        u32 t = ((span - d) * 256u) / span;
        u32 t2 = (t * t) >> 8;
        u32 w = (t2 * (t + 64u)) >> 8;
        if (w > 256u) w = 256u;
        w_lut[d] = (u16)w;
        if (t < 96u) {
            cb_lut[d] = (u8)(92u - (t * 28u) / 96u);
            cr_lut[d] = (u8)(158u + (t * 38u) / 96u);
        } else if (t < 192u) {
            u32 p = t - 96u;
            cb_lut[d] = (u8)(64u - (p * 18u) / 96u);
            cr_lut[d] = (u8)(196u + (p * 32u) / 96u);
        } else {
            u32 p = t - 192u;
            u32 crv = 228u + (p * 18u) / 64u;
            if (crv > 246u) crv = 246u;
            cb_lut[d] = (u8)(46u + (p * 10u) / 64u);
            cr_lut[d] = (u8)crv;
        }
    }
}

static u32 leak_worker(void *arg, u32 begin, u32 end, u32 who)
{
    (void)who;
    const struct leak_job *j = (const struct leak_job *)arg;
    u8 *yb = j->yb, *cb = j->cb;
    u32 pitch_y = j->pitch_y, pitch_c = j->pitch_c;
    u32 is_420 = j->is_420, maintain = j->maintain;
    const u16 *w_lut = j->w_lut;
    const u8 *cb_lut = j->cb_lut, *cr_lut = j->cr_lut;
    u32 y_start = j->ay0 + begin;
    u32 y_end = j->ay0 + end;
    u32 wave_span = j->wave_span ? j->wave_span : 1u;

    if (j->horiz) {
        u32 ax0 = j->ax0, ax1 = j->ax1, x0 = j->x0, x1 = j->x1;
        u32 is_left = (j->mapped == 0u);
        s32 cy = j->c_mid, half_h = j->half_ext;
        u32 peak = j->peak;
        u32 c_x0 = ax0 & ~1u;
        u32 c_span = ((ax1 + 1u) & ~1u) - c_x0;
        for (u32 y = y_start; y < y_end; ++y) {
            s32 vy = (s32)y - cy;
            if (vy < 0) vy = -vy;
            u32 v_w = (vy >= half_h) ? 48u : (48u + (u32)(((half_h - vy) * 208) / half_h));
            u32 row_pk = (v_w * peak) >> 8;
            if (!row_pk) continue;
            u32 u = (y * 255u) / wave_span;
            u32 wave = leak_wave(u, j->phase);
            u8 *yr = yb + y * pitch_y;
            u32 do_c = !is_420 || ((y & 1u) == 0u);
            u32 cy_row = is_420 ? (y >> 1) : y;
            u8 *cr = cb + cy_row * pitch_c;
            if (maintain) {
                CACHE_CLEAN_INVALIDATE(yr + ax0, ax1 - ax0);
                if (do_c) CACHE_CLEAN_INVALIDATE(cr + c_x0, c_span);
            }
            for (u32 x = ax0; x < ax1; ++x) {
                u32 dist = is_left ? (x - x0) : (x1 - 1u - x);
                u32 a = ((u32)w_lut[dist] * row_pk * wave) >> 16;
                if (a > 255u) a = 255u;
                if (!a) continue;
                u32 yv = yr[x];
                u32 fog = (a * 28u) >> 8;
                u32 y_lift = ((255u - yv) * a * 200u) >> 16;
                yr[x] = clamp_u8((s32)(yv + fog + y_lift));
                if (do_c && ((x & 1u) == 0u)) {
                    u32 ac = (a > 230u) ? 230u : a;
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
        u32 fx_lo = j->ax0, fx_hi = j->ax1, y0 = j->y0, y1 = j->y1;
        u32 is_top = (j->mapped == 2u);
        s32 cx = j->c_mid, half_w = j->half_ext;
        u32 inv_half_w = j->inv_half_w, peak = j->peak;
        u32 c_x0 = fx_lo & ~1u;
        u32 c_span = ((fx_hi + 1u) & ~1u) - c_x0;
        for (u32 y = y_start; y < y_end; ++y) {
            u32 dist = is_top ? (y - y0) : (y1 - 1u - y);
            u32 wy = ((u32)w_lut[dist] * peak) >> 8;
            if (!wy) continue;
            u8 *yr = yb + y * pitch_y;
            u32 do_c = !is_420 || ((y & 1u) == 0u);
            u32 cy_row = is_420 ? (y >> 1) : y;
            u8 *cr = cb + cy_row * pitch_c;
            if (maintain) {
                CACHE_CLEAN_INVALIDATE(yr + fx_lo, fx_hi - fx_lo);
                if (do_c) CACHE_CLEAN_INVALIDATE(cr + c_x0, c_span);
            }
            for (u32 x = fx_lo; x < fx_hi; ++x) {
                s32 vx = (s32)x - cx;
                if (vx < 0) vx = -vx;
                u32 v_w = (vx >= half_w) ? 48u : (48u + (((u32)(half_w - vx) * inv_half_w) >> 16));
                u32 u = (x * 255u) / wave_span;
                u32 wave = leak_wave(u, j->phase);
                u32 a = (wy * v_w * wave) >> 16;
                if (a > 255u) a = 255u;
                if (!a) continue;
                u32 yv = yr[x];
                u32 fog = (a * 28u) >> 8;
                u32 y_lift = ((255u - yv) * a * 200u) >> 16;
                yr[x] = clamp_u8((s32)(yv + fog + y_lift));
                if (do_c && ((x & 1u) == 0u)) {
                    u32 ac = (a > 230u) ? 230u : a;
                    u32 inv = 256u - ac;
                    cr[x] = clamp_u8((s32)(((u32)cr[x] * inv + (u32)cb_lut[dist] * ac) >> 8));
                    cr[x + 1u] = clamp_u8((s32)(((u32)cr[x + 1u] * inv + (u32)cr_lut[dist] * ac) >> 8));
                }
            }
            if (maintain) {
                CACHE_CLEAN(yr + fx_lo, fx_hi - fx_lo);
                if (do_c) CACHE_CLEAN(cr + c_x0, c_span);
            }
        }
    }
    return 0u;
}

static void apply_leak_edge(u8 *yb, u8 *cb, u32 width, u32 height, u32 pitch_y, u32 pitch_c,
                            u32 fmt, u32 edge, u32 ori, u32 span_div, u32 peak, u32 cy_third,
                            u32 phase,
                            u32 fx_lo, u32 fx_hi, u32 fy_lo, u32 fy_hi, u32 maintain,
                            ff_par_for_fn par_for)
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
    u16 w_lut[LEAK_LUT_MAX];
    u8 cb_lut[LEAK_LUT_MAX];
    u8 cr_lut[LEAK_LUT_MAX];

    struct leak_job job;
    job.yb = yb; job.cb = cb;
    job.pitch_y = pitch_y; job.pitch_c = pitch_c;
    job.is_420 = (fmt == 2u);
    job.mapped = mapped;
    job.peak = peak;
    job.maintain = maintain;
    job.phase = phase;
    job.wave_span = 1u;
    job.w_lut = w_lut; job.cb_lut = cb_lut; job.cr_lut = cr_lut;
    job.inv_half_w = 0u;

    u32 count = 0u;
    if (mapped == 0u || mapped == 1u) {
        u32 span = (width / span_div) & ~1u;
        if (span < 2u) span = 2u;
        if (span > LEAK_LUT_MAX) span = LEAK_LUT_MAX;
        build_burn_luts(span, w_lut, cb_lut, cr_lut);
        u32 x0 = (mapped == 0u) ? 0u : (width - span);
        u32 x1 = x0 + span;
        u32 ax0 = (x0 < fx_lo) ? fx_lo : x0;
        u32 ax1 = (x1 > fx_hi) ? fx_hi : x1;
        if (ax0 >= ax1 || fy_lo >= fy_hi) return;
        s32 half_h = (s32)((height * 3u) / 5u);
        if (half_h < 1) half_h = 1;
        job.horiz = 1u;
        job.x0 = x0; job.x1 = x1; job.ax0 = ax0; job.ax1 = ax1;
        job.y0 = 0u; job.y1 = 0u; job.ay0 = fy_lo;
        job.c_mid = (s32)((height * cy_third) / 6u);
        job.half_ext = half_h;
        job.wave_span = height ? height : 1u;
        count = fy_hi - fy_lo;
    } else {
        u32 span = (height / span_div) & ~1u;
        if (span < 2u) span = 2u;
        if (span > LEAK_LUT_MAX) span = LEAK_LUT_MAX;
        build_burn_luts(span, w_lut, cb_lut, cr_lut);
        u32 y0 = (mapped == 2u) ? 0u : (height - span);
        u32 y1 = y0 + span;
        u32 ay0 = (y0 < fy_lo) ? fy_lo : y0;
        u32 ay1 = (y1 > fy_hi) ? fy_hi : y1;
        if (ay0 >= ay1 || fx_lo >= fx_hi) return;
        s32 half_w = (s32)((width * 3u) / 5u);
        if (half_w < 1) half_w = 1;
        job.horiz = 0u;
        job.x0 = 0u; job.x1 = 0u; job.ax0 = fx_lo; job.ax1 = fx_hi;
        job.y0 = y0; job.y1 = y1; job.ay0 = ay0;
        job.c_mid = (s32)((width * cy_third) / 6u);
        job.half_ext = half_w;
        job.inv_half_w = ((u32)(208u << 16)) / (u32)half_w;
        job.wave_span = width ? width : 1u;
        count = ay1 - ay0;
    }

    /* Step 32 keeps 4:2:0 pairs disjoint across workers when ay0 is even; guard odd ay0 to single-core. */
    if (par_for && count >= 64u && (!job.is_420 || ((job.ay0 & 1u) == 0u))) {
        par_for(leak_worker, &job, count, 32u);
    } else {
        leak_worker(&job, 0u, count, 0u);
    }
}

static void apply_leak(u8 *yb, u8 *cb, u32 width, u32 height, u32 pitch_y, u32 pitch_c,
                       u32 fmt, u32 mode, u32 ori, u32 seed,
                       u32 fx_lo, u32 fx_hi, u32 fy_lo, u32 fy_hi, u32 maintain,
                       ff_par_for_fn par_for)
{
    if (fx_lo >= fx_hi || fy_lo >= fy_hi) return;
    u32 phase = seed & 15u;
    if (mode == 1u) {
        /* 柔光暖晕 */
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, 0u, ori, 9u, 110u, 2u, phase, fx_lo, fx_hi, fy_lo, fy_hi, maintain, par_for);
    } else if (mode == 2u) {
        /* 炽红焦边 */
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, 1u, ori, 6u, 210u, 3u, phase, fx_lo, fx_hi, fy_lo, fy_hi, maintain, par_for);
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, 0u, ori, 12u, 75u, 5u, (phase + 5u) & 15u, fx_lo, fx_hi, fy_lo, fy_hi, maintain, par_for);
    } else if (mode == 3u) {
        /* 双角漏光 */
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, 1u, ori, 7u, 175u, 1u, phase, fx_lo, fx_hi, fy_lo, fy_hi, maintain, par_for);
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, 0u, ori, 8u, 145u, 5u, (phase + 7u) & 15u, fx_lo, fx_hi, fy_lo, fy_hi, maintain, par_for);
    } else if (mode == 4u) {
        /* 随机胶片 */
        u32 e1 = seed & 3u;
        u32 e2 = (e1 + 1u + ((seed >> 2) & 1u)) & 3u;
        u32 span_div = 6u + ((seed >> 3) & 3u);
        u32 peak = 135u + ((seed >> 5) & 63u);
        u32 c1 = (seed & 4u) ? 2u : 4u;
        u32 c2 = (seed & 4u) ? 5u : 1u;
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, e1, ori, span_div, peak, c1, phase, fx_lo, fx_hi, fy_lo, fy_hi, maintain, par_for);
        apply_leak_edge(yb, cb, width, height, pitch_y, pitch_c, fmt, e2, ori, span_div + 2u, (peak * 3u) >> 2, c2, (phase + 6u) & 15u, fx_lo, fx_hi, fy_lo, fy_hi, maintain, par_for);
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
    if (leak > 4u) leak = 0u;
    if (frame > 4u) frame = 0u;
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

    u32 y_bytes = (height - 1u) * pitch_y + width;
    u32 c_rows = (fmt == 2u) ? ((height + 1u) >> 1) : height;
    u32 c_bytes = (c_rows - 1u) * pitch_c + c_span;
    u32 y_end = yb_addr + y_bytes;
    u32 c_end = cb_addr + c_bytes;
    if (y_end <= yb_addr || c_end <= cb_addr || (cb_addr < y_end && yb_addr < c_end))
        return 0u;

    u32 yb_work = yb_addr, cb_work = cb_addr;
    u32 used_alias = 0u, maintain = 0u;
    if (c->pipe_alias) {
        u32 ya = c->pipe_alias(yb_addr, y_bytes);
        u32 ca = ya ? c->pipe_alias(cb_addr, c_bytes) : 0u;
        if (ya && ca) {
            yb_work = ya;
            cb_work = ca;
            used_alias = 1u;
        }
    }
    if (!used_alias) {
        u32 pk_y = check_pages(yb_addr, y_end);
        u32 pk_c = check_pages(cb_addr, c_end);
        if (!pk_y || !pk_c)
            return 0u;
        maintain = (pk_y == 2u || pk_c == 2u) ? 1u : 0u;
    } else {
        CACHE_CLEAN_INVALIDATE((void *)yb_work, WHOLE_CACHE_SZ);
    }

    u32 ori = info[ORIENT_OFFSET];
    u32 top = 0u, bottom = 0u, left = 0u, right = 0u;
    u32 sp_h = 0u;
    if (frame) {
        u32 short_s = (width < height) ? width : height;
        u32 bot = 0u, side = 0u;
        if (frame == 1u || frame == 2u) {
            /* 1=WhiteBar, 2=BlackBar (~7.7%) */
            bot = (short_s / 13u) & ~1u;
            side = 0u;
        } else if (frame == 3u) {
            /* 3=Polaroid (white matte, ~9.5-10%) */
            bot = (short_s / 10u) & ~1u;
            side = (short_s / 30u) & ~1u;
        } else {
            /* 4=FilmFrame: outer sprocket rail + dedicated inner watermark safe zone */
            sp_h = (short_s / 24u) & ~1u;
            u32 wm_h = (short_s / 12u) & ~1u;
            bot = sp_h + wm_h;
            side = 0u;
        }
        top = (frame == 4u) ? sp_h : side;
        bottom = (frame == 4u) ? sp_h : side;
        left = (frame == 4u) ? 0u : side;
        right = (frame == 4u) ? 0u : side;
        if (ori == ORIENT_CCW) {
            left = bot;
            right = (frame == 4u) ? sp_h : side;
            top = side; bottom = side;
        } else if (ori == ORIENT_CW) {
            right = bot;
            left = (frame == 4u) ? sp_h : side;
            top = side; bottom = side;
        } else {
            bottom = bot;
        }
    }

    u32 step_maintain = used_alias ? 0u : maintain;
    if (vig) {
        apply_vignette((u8 *)yb_work, width, height, pitch_y, vig,
                       left, width - right, top, height - bottom, step_maintain, c->par_for);
    }
    if (leak) {
#ifdef HOST_TEST
        u32 seed = c->cam_state[CS_ACTIVE_ID] >> 16;
#else
        u32 seed = MS_CLOCK_VAL ^ (width << 3) ^ (height << 1);
#endif
        apply_leak((u8 *)yb_work, (u8 *)cb_work, width, height, pitch_y, pitch_c, fmt,
                   leak, ori, seed, left, width - right, top, height - bottom, step_maintain, c->par_for);
    }
    if (frame) {
        u8 fy = (frame == 2u) ? FRAME_DARK_Y : ((frame == 4u) ? FRAME_FILM_Y : FRAME_Y);
        u32 fy4 = (frame == 2u) ? FRAME_DARK_Y4 : ((frame == 4u) ? FRAME_FILM_Y4 : FRAME_Y4);
        if (top) fill_rect_y((u8 *)yb_work, (u8 *)cb_work, width, height, pitch_y, pitch_c, fmt, 0u, 0u, width, top, fy, fy4, step_maintain);
        if (bottom) fill_rect_y((u8 *)yb_work, (u8 *)cb_work, width, height, pitch_y, pitch_c, fmt, 0u, height - bottom, width, height, fy, fy4, step_maintain);
        if (left) fill_rect_y((u8 *)yb_work, (u8 *)cb_work, width, height, pitch_y, pitch_c, fmt, 0u, 0u, left, height, fy, fy4, step_maintain);
        if (right) fill_rect_y((u8 *)yb_work, (u8 *)cb_work, width, height, pitch_y, pitch_c, fmt, width - right, 0u, width, height, fy, fy4, step_maintain);
        if (frame == 4u && sp_h >= 12u) {
            if (ori == ORIENT_CCW || ori == ORIENT_CW) {
                draw_sprockets_vert((u8 *)yb_work, (u8 *)cb_work, width, height, pitch_y, pitch_c, fmt, 0u, sp_h, step_maintain);
                draw_sprockets_vert((u8 *)yb_work, (u8 *)cb_work, width, height, pitch_y, pitch_c, fmt, width - sp_h, sp_h, step_maintain);
            } else {
                draw_sprockets_horiz((u8 *)yb_work, (u8 *)cb_work, width, height, pitch_y, pitch_c, fmt, 0u, sp_h, step_maintain);
                draw_sprockets_horiz((u8 *)yb_work, (u8 *)cb_work, width, height, pitch_y, pitch_c, fmt, height - sp_h, sp_h, step_maintain);
            }
        }
    }
    if (used_alias) {
        CACHE_CLEAN_INVALIDATE((void *)yb_work, WHOLE_CACHE_SZ);
    }
    return 1u;
}
