/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * Film Finish post-hook: optical vignette, soft warm light leak, and white
 * gallery/Polaroid border frames rendered directly onto the main JPEG Y/C
 * planes (NV16 / NV12). Never touches NEF sensor data.
 * Pixel contract matches z30_extensions.host.film_finish.apply_film_finish.
 */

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

/* Offsets inside camera_profile state block (must match camera_profile.c v3). */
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
#define VIGNETTE_MIN_GAIN 96

#define LEAK_CB 92u
#define LEAK_CR 178u

#define FRAME_Y  248u
#define FRAME_CB 128u
#define FRAME_CR 128u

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
        for (u32 i = 0u; i < span; ++i) yr[i] = FRAME_Y;
        if (maintain) CACHE_CLEAN(yr, span);
        if (!is_420 || ((y & 1u) == 0u)) {
            u32 cy = is_420 ? (y >> 1) : y;
            u8 *cr = cb + cy * pitch_c + rx0;
            for (u32 i = 0u; i < span; i += 2u) {
                cr[i] = FRAME_CB;
                cr[i + 1u] = FRAME_CR;
            }
            if (maintain) CACHE_CLEAN(cr, span);
        }
    }
}

static void apply_vignette(u8 *yb, u32 width, u32 height, u32 pitch_y, u32 level,
                           u32 x_lo, u32 x_hi, u32 y_lo, u32 y_hi, u32 maintain)
{
    static const s32 K_TBL[4] = { 0, 42, 88, 140 };
    s32 k = K_TBL[level & 3u];
    if (!k || x_lo >= x_hi || y_lo >= y_hi) return;
    s32 w = (s32)width;
    s32 h = (s32)height;
    /* Division-free Q16 incremental stepping across inner loop (~10x faster on Cortex-A7). */
    s32 step_x = (512 << 16) / w;
    s32 step_y = (512 << 16) / h;
    s32 nx0_q = (s32)((((long long)(1 - w)) * (256LL << 16)) / w);
    s32 ny0_q = (s32)((((long long)(1 - h)) * (256LL << 16)) / h);
    s32 row_nx_start = nx0_q + (s32)x_lo * step_x;
    for (u32 y = y_lo; y < y_hi; ++y) {
        s32 ny = (ny0_q + (s32)y * step_y) >> 16;
        s32 ny2 = (ny * ny) >> 8;
        u8 *yr = yb + y * pitch_y;
        if (maintain) CACHE_CLEAN_INVALIDATE(yr + x_lo, x_hi - x_lo);
        s32 nx_q = row_nx_start;
        u32 touched = 0u;
        for (u32 x = x_lo; x < x_hi; ++x) {
            s32 nx = nx_q >> 16;
            nx_q += step_x;
            s32 r2 = ((nx * nx) >> 8) + ny2;
            if (r2 > VIGNETTE_START) {
                s32 d = r2 - VIGNETTE_START;
                s32 gain = 256 - ((d * k) >> 9);
                if (gain < VIGNETTE_MIN_GAIN) gain = VIGNETTE_MIN_GAIN;
                yr[x] = (u8)(((s32)yr[x] * gain) >> 8);
                touched = 1u;
            }
        }
        if (maintain && touched) CACHE_CLEAN(yr + x_lo, x_hi - x_lo);
    }
}

static void apply_leak(u8 *yb, u8 *cb, u32 width, u32 height, u32 pitch_y, u32 pitch_c,
                       u32 fmt, u32 mode, u32 ori, u32 seed, u32 maintain)
{
    static const u32 PEAK_TBL[4] = { 0u, 60u, 122u, 92u };
    u32 peak = PEAK_TBL[mode & 3u];
    if (!peak) return;
    u32 edge = (mode == 3u) ? (seed & 3u) : ((mode == 1u) ? 0u : 1u);
    u32 mapped = edge;
    if (ori == ORIENT_CCW) {
        static const u8 M_CCW[4] = { 3u, 2u, 0u, 1u };
        mapped = M_CCW[edge];
    } else if (ori == ORIENT_CW) {
        static const u8 M_CW[4] = { 2u, 3u, 1u, 0u };
        mapped = M_CW[edge];
    }
    u32 is_420 = (fmt == 2u);
    if (mapped == 0u || mapped == 1u) {
        u32 span = (width / 5u) & ~1u;
        if (span < 2u) span = 2u;
        u32 x0 = (mapped == 0u) ? 0u : (width - span);
        u32 x1 = x0 + span;
        s32 cy = (seed & 4u) ? (s32)(height / 3u) : (s32)((2u * height) / 3u);
        s32 half_h = (s32)(height / 2u);
        if (half_h < 1) half_h = 1;
        for (u32 y = 0u; y < height; ++y) {
            s32 vy = (s32)y - cy;
            if (vy < 0) vy = -vy;
            s32 v_w = (vy >= half_h) ? 128 : (128 + ((half_h - vy) * 128) / half_h);
            u8 *yr = yb + y * pitch_y;
            u32 do_c = !is_420 || ((y & 1u) == 0u);
            u32 cy_row = is_420 ? (y >> 1) : y;
            u8 *cr = cb + cy_row * pitch_c;
            if (maintain) {
                CACHE_CLEAN_INVALIDATE(yr + x0, span);
                if (do_c) CACHE_CLEAN_INVALIDATE(cr + x0, span);
            }
            for (u32 x = x0; x < x1; ++x) {
                u32 dist = (mapped == 0u) ? (x - x0) : (x1 - 1u - x);
                u32 t = ((span - dist) * 256u) / span;
                u32 w = (t * t) >> 8;
                w = (w * (u32)v_w) >> 8;
                u32 a = (w * peak) >> 8;
                if (!a) continue;
                u32 yv = yr[x];
                yr[x] = clamp_u8((s32)yv + (s32)(((255u - yv) * a) >> 8));
                if (do_c && ((x & 1u) == 0u)) {
                    u32 ac = a >> 1;
                    if (ac) {
                        u32 inv = 256u - ac;
                        cr[x] = clamp_u8((s32)(((u32)cr[x] * inv + LEAK_CB * ac) >> 8));
                        cr[x + 1u] = clamp_u8((s32)(((u32)cr[x + 1u] * inv + LEAK_CR * ac) >> 8));
                    }
                }
            }
            if (maintain) {
                CACHE_CLEAN(yr + x0, span);
                if (do_c) CACHE_CLEAN(cr + x0, span);
            }
        }
    } else {
        u32 span = (height / 5u) & ~1u;
        if (span < 2u) span = 2u;
        u32 y0 = (mapped == 2u) ? 0u : (height - span);
        u32 y1 = y0 + span;
        s32 cx = (seed & 4u) ? (s32)(width / 3u) : (s32)((2u * width) / 3u);
        s32 half_w = (s32)(width / 2u);
        if (half_w < 1) half_w = 1;
        for (u32 y = y0; y < y1; ++y) {
            u32 dist = (mapped == 2u) ? (y - y0) : (y1 - 1u - y);
            u32 t = ((span - dist) * 256u) / span;
            u32 wy = (t * t) >> 8;
            u8 *yr = yb + y * pitch_y;
            u32 do_c = !is_420 || ((y & 1u) == 0u);
            u32 cy_row = is_420 ? (y >> 1) : y;
            u8 *cr = cb + cy_row * pitch_c;
            if (maintain) {
                CACHE_CLEAN_INVALIDATE(yr, width);
                if (do_c) CACHE_CLEAN_INVALIDATE(cr, width);
            }
            for (u32 x = 0u; x < width; ++x) {
                s32 vx = (s32)x - cx;
                if (vx < 0) vx = -vx;
                s32 v_w = (vx >= half_w) ? 128 : (128 + ((half_w - vx) * 128) / half_w);
                u32 w = (wy * (u32)v_w) >> 8;
                u32 a = (w * peak) >> 8;
                if (!a) continue;
                u32 yv = yr[x];
                yr[x] = clamp_u8((s32)yv + (s32)(((255u - yv) * a) >> 8));
                if (do_c && ((x & 1u) == 0u)) {
                    u32 ac = a >> 1;
                    if (ac) {
                        u32 inv = 256u - ac;
                        cr[x] = clamp_u8((s32)(((u32)cr[x] * inv + LEAK_CB * ac) >> 8));
                        cr[x + 1u] = clamp_u8((s32)(((u32)cr[x + 1u] * inv + LEAK_CR * ac) >> 8));
                    }
                }
            }
            if (maintain) {
                CACHE_CLEAN(yr, width);
                if (do_c) CACHE_CLEAN(cr, width);
            }
        }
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
        u32 bot = (frame == 1u) ? ((short_s / 10u) & ~1u) : ((short_s / 8u) & ~1u);
        u32 side = (frame == 1u) ? 0u : ((short_s / 28u) & ~1u);
        top = side; bottom = side; left = side; right = side;
        if (ori == ORIENT_CCW) right = bot;
        else if (ori == ORIENT_CW) left = bot;
        else bottom = bot;
    }

    if (vig) {
        apply_vignette((u8 *)yb_addr, width, height, pitch_y, vig,
                       left, width - right, top, height - bottom, maintain);
    }
    if (leak) {
#ifdef HOST_TEST
        u32 seed = c->cam_state[CS_ACTIVE_ID] >> 16; /* deterministic test hook */
#else
        u32 seed = MS_CLOCK_VAL ^ (width << 3) ^ (height << 1);
#endif
        apply_leak((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt,
                   leak, ori, seed, maintain);
    }
    if (frame) {
        if (top) fill_rect((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt, 0u, 0u, width, top, maintain);
        if (bottom) fill_rect((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt, 0u, height - bottom, width, height, maintain);
        if (left) fill_rect((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt, 0u, 0u, left, height, maintain);
        if (right) fill_rect((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt, width - right, 0u, width, height, maintain);
    }
    return 1u;
}
