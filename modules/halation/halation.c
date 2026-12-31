/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * In-camera highlight soft-glow & warm halation applied to
 * main-image Y/C planes after the fused pipeline and before film-finish (Z30 C1.20).
 *
 * v15 fast edition:
 *   - Uses pipeline pipe_alias() WBWA cached VA alias when available (single whole-cache
 *     clean+invalidate before & after, eliminating ~10,000 IRQ-masked check_pages calls).
 *   - Dual-core par_for over 16-row tile bands for both highlight map sampling & glow apply.
 *   - Incremental fixed-point stepping inside each 16px tile (bit-exact with tile_g).
 *
 * Pixel contract: z30_extensions.host.halation.apply_frame_int.
 * Built position independent with no relocations (tools/build_halolab_payloads.py).
 */

typedef unsigned int u32;
typedef int s32;
typedef unsigned short u16;
typedef unsigned char u8;

typedef u32 (*hal_par_cb)(void *arg, u32 begin, u32 end, u32 who);
typedef u32 (*hal_par_for_fn)(hal_par_cb fn, void *arg, u32 count, u32 step);
typedef u32 (*hal_alias_fn)(u32 va, u32 bytes);

struct halation_call {
    const u32 *args;           /* stock encode argument block; args[0] = image descriptor */
    const u8 *ctx;             /* capture context (r4 of the step family) */
    u32 site;                  /* return address of the encode call (site + 5) */
    u32 *state;                /* this page's words in the extension menu state */
    u8 *buf;                   /* 81920-byte static 1/16 highlight map buffer */
    hal_par_for_fn par_for;    /* optional dual-core dispatcher (0 = single core) */
    hal_alias_fn pipe_alias;   /* optional WBWA cached alias mapper (0 = fallback) */
};

/* State words (features/photo/halation_ui.py lays them out). */
enum {
    ST_STRENGTH = 0,   /* 0 = OFF, 1 = Low, 2 = Medium, 3 = High */
    ST_FD = 1,         /* settings fd */
    ST_CODE = 2,       /* last R_* result */
    ST_MS = 3,         /* last main-image duration in ms */
    ST_COUNT = 4,      /* processed main-image count */
    ST_PAR = 5,        /* first page PAR */
    ST_CALLS = 6,      /* total calls */
    ST_SIZE = 7,       /* width | (rows << 16) */
    ST_SITE = 8,       /* last call site */
};

enum { R_OK = 1, R_DESCRIPTOR = 3, R_MODE = 4, R_TRANSLATION = 5, R_MEMORY = 6 };

#define SITE_MAIN     0x100A619Du
#define INFO_FIELD    0x3A4u
#define KIND_OFFSET   0x228u
#define KIND_RAW_JPEG 0u
#define KIND_JPEG     3u

#define TILE_SIZE      16u
#define MAX_GRID_BYTES 81920u
#define MAX_GRID_DIM   512u
#define THRESHOLD      192u
#define EMA_ALPHA      84u
#define EMA_CORE       56u
#define Y_LIFT         235u
#define CB_SHIFT       28u
#define CR_SHIFT       20u
#define WHOLE_CACHE_SZ 0x50000u

#ifdef HOST_TEST
static u32 host_ms_clock = 100u;
#define MS_CLOCK host_ms_clock
#define CACHE_CLEAN_INVALIDATE(p, n) do { (void)(p); (void)(n); } while (0)
#define CACHE_CLEAN(p, n) do { (void)(p); (void)(n); } while (0)
#define ENTRY_ATTR
#else
#define MS_CLOCK (*(volatile u32 *)0xC18EB098u)
#define CACHE_CLEAN_INVALIDATE ((void (*)(void *, u32))0x10204B7Du)
#define CACHE_CLEAN            ((void (*)(void *, u32))0x10204B0Du)
#define ENTRY_ATTR __attribute__((section(".text.entry")))
#endif

static inline u8 clamp_u8(s32 v)
{
    if (v < 0) return 0u;
    if (v > 255) return 255u;
    return (u8)v;
}

static void ema_line(u8 *data, u32 stride, u16 *tmp_f, u32 n)
{
    u32 s = (u32)data[0] << 8;
    tmp_f[0] = (u16)(s >> 4);
    for (u32 i = 1u; i < n; ++i) {
        u32 target = (u32)data[i * stride] << 8;
        if (target >= s)
            s += ((target - s) * EMA_ALPHA + 128u) >> 8;
        else
            s -= ((s - target) * EMA_ALPHA + 128u) >> 8;
        tmp_f[i] = (u16)((s + 8u) >> 4);
    }
    s = (u32)tmp_f[n - 1u] << 4;
    u32 v = (s + 128u) >> 8;
    u32 m = ((u32)data[(n - 1u) * stride] * EMA_CORE + v * (256u - EMA_CORE) + 128u) >> 8;
    data[(n - 1u) * stride] = (m > 255u) ? 255u : (u8)m;
    for (u32 i = n - 1u; i > 0u; --i) {
        u32 idx = i - 1u;
        u32 target = (u32)tmp_f[idx] << 4;
        if (target >= s)
            s += ((target - s) * EMA_ALPHA + 128u) >> 8;
        else
            s -= ((s - target) * EMA_ALPHA + 128u) >> 8;
        v = (s + 128u) >> 8;
        m = ((u32)data[idx * stride] * EMA_CORE + v * (256u - EMA_CORE) + 128u) >> 8;
        data[idx * stride] = (m > 255u) ? 255u : (u8)m;
    }
}

static void blur_line(const u8 *src, u32 stride, u8 *tmp, u32 n)
{
    for (u32 i = 0; i < n; ++i) {
        u32 i0 = (i < 2u) ? 0u : (i - 2u);
        u32 i1 = (i < 1u) ? 0u : (i - 1u);
        u32 i3 = (i + 1u >= n) ? (n - 1u) : (i + 1u);
        u32 i4 = (i + 2u >= n) ? (n - 1u) : (i + 2u);
        u32 sum = (u32)src[i0 * stride]
                + ((u32)src[i1 * stride] << 2)
                + ((u32)src[i * stride] * 6u)
                + ((u32)src[i3 * stride] << 2)
                + (u32)src[i4 * stride]
                + 8u;
        tmp[i] = (u8)(sum >> 4);
    }
}

static void binom_pass(u8 *buf, u32 gw, u32 gh, u8 *tmp)
{
    for (u32 gy = 0; gy < gh; ++gy) {
        u8 *row = buf + gy * gw;
        blur_line(row, 1u, tmp, gw);
        for (u32 gx = 0; gx < gw; ++gx)
            row[gx] = tmp[gx];
    }
    for (u32 gx = 0; gx < gw; ++gx) {
        u8 *col = buf + gx;
        blur_line(col, gw, tmp, gh);
        for (u32 gy = 0; gy < gh; ++gy)
            col[gy * gw] = tmp[gy];
    }
}

struct hal_job {
    u8 *yb;
    u8 *cb;
    u32 pitch_y;
    u32 pitch_c;
    u32 width;
    u32 rows;
    u32 gw;
    u32 gh;
    u8 *buf;
    u32 gain;
    u32 maintain;
    u32 fmt;
};

static u32 sample_worker(void *arg, u32 begin, u32 end, u32 who)
{
    (void)who;
    const struct hal_job *j = (const struct hal_job *)arg;
    const u8 *yb = j->yb;
    u32 width = j->width, pitch_y = j->pitch_y, gw = j->gw, maintain = j->maintain;
    u8 *buf = j->buf;
    for (u32 gy = begin; gy < end; ++gy) {
        u32 base_y = gy * TILE_SIZE;
        if (maintain) {
            CACHE_CLEAN_INVALIDATE((void *)(yb + (base_y + 2u) * pitch_y), width);
            CACHE_CLEAN_INVALIDATE((void *)(yb + (base_y + 6u) * pitch_y), width);
            CACHE_CLEAN_INVALIDATE((void *)(yb + (base_y + 10u) * pitch_y), width);
            CACHE_CLEAN_INVALIDATE((void *)(yb + (base_y + 14u) * pitch_y), width);
        }
        const u8 *r0 = yb + (base_y + 2u) * pitch_y;
        const u8 *r1 = yb + (base_y + 6u) * pitch_y;
        const u8 *r2 = yb + (base_y + 10u) * pitch_y;
        const u8 *r3 = yb + (base_y + 14u) * pitch_y;
        u8 *out_row = buf + gy * gw;
        for (u32 gx = 0; gx < gw; ++gx) {
            u32 bx = gx * TILE_SIZE;
            u32 sum_q = 0u, max_q = 0u;
            const u8 *p0 = r0 + bx, *p1 = r1 + bx, *p2 = r2 + bx, *p3 = r3 + bx;
            for (u32 ox = 2u; ox <= 14u; ox += 4u) {
                u32 yv;
                yv = p0[ox]; if (yv > THRESHOLD) { u32 ex = yv - THRESHOLD; u32 eq = ex * ex; sum_q += eq; if (eq > max_q) max_q = eq; }
                yv = p1[ox]; if (yv > THRESHOLD) { u32 ex = yv - THRESHOLD; u32 eq = ex * ex; sum_q += eq; if (eq > max_q) max_q = eq; }
                yv = p2[ox]; if (yv > THRESHOLD) { u32 ex = yv - THRESHOLD; u32 eq = ex * ex; sum_q += eq; if (eq > max_q) max_q = eq; }
                yv = p3[ox]; if (yv > THRESHOLD) { u32 ex = yv - THRESHOLD; u32 eq = ex * ex; sum_q += eq; if (eq > max_q) max_q = eq; }
            }
            u32 val = (sum_q + max_q * 8u) >> 8;
            out_row[gx] = (val > 255u) ? 255u : (u8)val;
        }
    }
    return 0u;
}

static void build_highlight_map(const struct hal_job *j, hal_par_for_fn par_for)
{
    u16 tmp_f[MAX_GRID_DIM];
    u8 *tmp = (u8 *)tmp_f;
    if (par_for && j->gh >= 16u) {
        par_for(sample_worker, (void *)j, j->gh, 8u);
    } else {
        sample_worker((void *)j, 0u, j->gh, 0u);
    }
    binom_pass(j->buf, j->gw, j->gh, tmp);
    for (u32 pass = 0; pass < 2u; ++pass) {
        for (u32 gy = 0; gy < j->gh; ++gy)
            ema_line(j->buf + gy * j->gw, 1u, tmp_f, j->gw);
        for (u32 gx = 0; gx < j->gw; ++gx)
            ema_line(j->buf + gx, j->gw, tmp_f, j->gh);
    }
    binom_pass(j->buf, j->gw, j->gh, tmp);
}

static inline u8 apply_y(u32 y_val, u32 g_val)
{
    u32 eff = (g_val * (255u - y_val)) >> 8;
    return clamp_u8((s32)y_val + (s32)((eff * Y_LIFT + 128u) >> 8));
}

static inline void apply_chroma_pair(u8 *cr, u32 x, u32 y_avg, u32 g_avg)
{
    u32 eff_c = (g_avg * (255u - y_avg)) >> 8;
    s32 cb_out = (s32)cr[x] - (s32)((eff_c * CB_SHIFT + 128u) >> 8);
    s32 cr_out = (s32)cr[x + 1u] + (s32)((eff_c * CR_SHIFT + 128u) >> 8);
    cr[x] = clamp_u8(cb_out);
    cr[x + 1u] = clamp_u8(cr_out);
}

static u32 row_has_glow(const u8 *buf, u32 gw, u32 gh, u32 gy)
{
    u32 gy1 = (gy + 1u < gh) ? (gy + 1u) : gy;
    const u8 *r0 = buf + gy * gw;
    const u8 *r1 = buf + gy1 * gw;
    for (u32 gx = 0; gx < gw; ++gx) {
        if (r0[gx] | r1[gx])
            return 1u;
    }
    return 0u;
}

/* Incremental tile bilinear evaluator: bit-exact with ((left<<4)+(right-left)*dx+128)>>8. */
static inline void tile_row_setup(const u8 *buf, u32 gw, u32 gh, u32 gx, u32 gy, u32 dy,
                                  s32 *out_acc, s32 *out_step)
{
    u32 gx1 = (gx + 1u < gw) ? (gx + 1u) : gx;
    u32 gy1 = (gy + 1u < gh) ? (gy + 1u) : gy;
    s32 g00 = buf[gy * gw + gx];
    s32 g10 = buf[gy * gw + gx1];
    s32 g01 = buf[gy1 * gw + gx];
    s32 g11 = buf[gy1 * gw + gx1];
    s32 left = (g00 << 4) + (g01 - g00) * (s32)dy;
    s32 right = (g10 << 4) + (g11 - g10) * (s32)dy;
    *out_acc = (left << 4) + 128;
    *out_step = right - left;
}

static u32 apply_422_worker(void *arg, u32 begin_gy, u32 end_gy, u32 who)
{
    (void)who;
    const struct hal_job *j = (const struct hal_job *)arg;
    u8 *yb = j->yb, *cb_plane = j->cb;
    u32 pitch_y = j->pitch_y, pitch_c = j->pitch_c;
    u32 width = j->width, rows = j->rows, gw = j->gw, gh = j->gh;
    const u8 *buf = j->buf;
    u32 gain = j->gain, maintain = j->maintain;
    u32 c_span = (width + 1u) & ~1u;

    u32 y_start = begin_gy << 4;
    u32 y_end = (end_gy == gh) ? rows : (end_gy << 4);
    if (y_end > rows) y_end = rows;

    for (u32 y = y_start; y < y_end; ++y) {
        u32 gy = y >> 4;
        if (gy >= gh) gy = gh - 1u;
        if (!row_has_glow(buf, gw, gh, gy))
            continue;
        u32 dy = y - (gy << 4);
        if (dy > 15u) dy = 15u;
        u32 gy1 = (gy + 1u < gh) ? (gy + 1u) : gy;
        u8 *yr = yb + y * pitch_y;
        u8 *cr = cb_plane + y * pitch_c;
        if (maintain) {
            CACHE_CLEAN_INVALIDATE(yr, width);
            CACHE_CLEAN_INVALIDATE(cr, c_span);
        }
        const u8 *br0 = buf + gy * gw;
        const u8 *br1 = buf + gy1 * gw;
        u32 x = 0u;
        for (u32 gx = 0u; gx < gw && x < width; ++gx) {
            u32 gx1 = (gx + 1u < gw) ? (gx + 1u) : gx;
            u32 tile_end = (gx == gw - 1u) ? width : ((gx + 1u) << 4);
            if (tile_end > width) tile_end = width;
            if (!(br0[gx] | br0[gx1] | br1[gx] | br1[gx1])) {
                u32 next_x = tile_end & ~1u;
                if (next_x < tile_end && (gx == gw - 1u)) next_x = tile_end;
                if (next_x < x) next_x = x;
                x = next_x;
                continue;
            }
            s32 acc, step;
            tile_row_setup(buf, gw, gh, gx, gy, dy, &acc, &step);
            u32 dx = x - (gx << 4);
            if (dx > 15u) dx = 15u;
            acc += step * (s32)dx;
            while (x + 1u < tile_end) {
                u32 g0 = ((u32)(acc >> 8) * gain) >> 8;
                acc += (dx < 15u) ? step : 0;
                if (dx < 15u) dx++;
                u32 g1 = ((u32)(acc >> 8) * gain) >> 8;
                acc += (dx < 15u) ? step : 0;
                if (dx < 15u) dx++;
                if (g0 | g1) {
                    u32 y0 = yr[x], y1 = yr[x + 1u];
                    yr[x] = apply_y(y0, g0);
                    yr[x + 1u] = apply_y(y1, g1);
                    apply_chroma_pair(cr, x, (y0 + y1) >> 1, (g0 + g1) >> 1);
                }
                x += 2u;
            }
            if (gx == gw - 1u && (width & 1u) && x < width) {
                u32 g0 = ((u32)(acc >> 8) * gain) >> 8;
                if (g0) {
                    u32 y0 = yr[x];
                    yr[x] = apply_y(y0, g0);
                    apply_chroma_pair(cr, x, y0, g0);
                }
                x++;
            }
        }
        if (maintain) {
            CACHE_CLEAN(yr, width);
            CACHE_CLEAN(cr, c_span);
        }
    }
    return 0u;
}

static u32 apply_420_worker(void *arg, u32 begin_gy, u32 end_gy, u32 who)
{
    (void)who;
    const struct hal_job *j = (const struct hal_job *)arg;
    u8 *yb = j->yb, *cb_plane = j->cb;
    u32 pitch_y = j->pitch_y, pitch_c = j->pitch_c;
    u32 width = j->width, rows = j->rows, gw = j->gw, gh = j->gh;
    const u8 *buf = j->buf;
    u32 gain = j->gain, maintain = j->maintain;
    u32 c_span = (width + 1u) & ~1u;

    /* begin_gy << 4 is always even, so 2-row 4:2:0 pairing stays strictly disjoint across workers. */
    u32 y_start = begin_gy << 4;
    u32 y_end = (end_gy == gh) ? rows : (end_gy << 4);
    if (y_end > rows) y_end = rows;
    u32 y = y_start;
    while (y + 1u < y_end) {
        u32 gy = y >> 4;
        if (gy >= gh) gy = gh - 1u;
        if (!row_has_glow(buf, gw, gh, gy)) {
            y += 2u;
            continue;
        }
        u32 dy0 = y - (gy << 4); if (dy0 > 15u) dy0 = 15u;
        u32 dy1 = (y + 1u) - (gy << 4); if (dy1 > 15u) dy1 = 15u;
        u32 gy1 = (gy + 1u < gh) ? (gy + 1u) : gy;
        u8 *yr0 = yb + y * pitch_y;
        u8 *yr1 = yr0 + pitch_y;
        u8 *cr = cb_plane + (y >> 1) * pitch_c;
        if (maintain) {
            CACHE_CLEAN_INVALIDATE(yr0, width);
            CACHE_CLEAN_INVALIDATE(yr1, width);
            CACHE_CLEAN_INVALIDATE(cr, c_span);
        }
        const u8 *br0 = buf + gy * gw;
        const u8 *br1 = buf + gy1 * gw;
        u32 x = 0u;
        for (u32 gx = 0u; gx < gw && x < width; ++gx) {
            u32 gx1 = (gx + 1u < gw) ? (gx + 1u) : gx;
            u32 tile_end = (gx == gw - 1u) ? width : ((gx + 1u) << 4);
            if (tile_end > width) tile_end = width;
            if (!(br0[gx] | br0[gx1] | br1[gx] | br1[gx1])) {
                u32 next_x = tile_end & ~1u;
                if (next_x < tile_end && (gx == gw - 1u)) next_x = tile_end;
                if (next_x < x) next_x = x;
                x = next_x;
                continue;
            }
            s32 acc0, step0, acc1, step1;
            tile_row_setup(buf, gw, gh, gx, gy, dy0, &acc0, &step0);
            tile_row_setup(buf, gw, gh, gx, gy, dy1, &acc1, &step1);
            u32 dx = x - (gx << 4);
            if (dx > 15u) dx = 15u;
            acc0 += step0 * (s32)dx;
            acc1 += step1 * (s32)dx;
            while (x + 1u < tile_end) {
                u32 g00 = ((u32)(acc0 >> 8) * gain) >> 8;
                u32 g01 = ((u32)(acc1 >> 8) * gain) >> 8;
                if (dx < 15u) { acc0 += step0; acc1 += step1; dx++; }
                u32 g10 = ((u32)(acc0 >> 8) * gain) >> 8;
                u32 g11 = ((u32)(acc1 >> 8) * gain) >> 8;
                if (dx < 15u) { acc0 += step0; acc1 += step1; dx++; }
                if (g00 | g10 | g01 | g11) {
                    u32 y00 = yr0[x], y10 = yr0[x + 1u], y01 = yr1[x], y11 = yr1[x + 1u];
                    yr0[x]      = apply_y(y00, g00);
                    yr0[x + 1u] = apply_y(y10, g10);
                    yr1[x]      = apply_y(y01, g01);
                    yr1[x + 1u] = apply_y(y11, g11);
                    apply_chroma_pair(cr, x, (y00 + y10 + y01 + y11) >> 2, (g00 + g10 + g01 + g11) >> 2);
                }
                x += 2u;
            }
            if (gx == gw - 1u && (width & 1u) && x < width) {
                u32 g0 = ((u32)(acc0 >> 8) * gain) >> 8;
                u32 g1 = ((u32)(acc1 >> 8) * gain) >> 8;
                if (g0 | g1) {
                    u32 y0 = yr0[x], y1 = yr1[x];
                    yr0[x] = apply_y(y0, g0);
                    yr1[x] = apply_y(y1, g1);
                    apply_chroma_pair(cr, x, (y0 + y1) >> 1, (g0 + g1) >> 1);
                }
                x++;
            }
        }
        if (maintain) {
            CACHE_CLEAN(yr0, width);
            CACHE_CLEAN(yr1, width);
            CACHE_CLEAN(cr, c_span);
        }
        y += 2u;
    }
    if (end_gy == gh && (rows & 1u) && y < rows) {
        u32 gy = y >> 4;
        if (gy >= gh) gy = gh - 1u;
        if (row_has_glow(buf, gw, gh, gy)) {
            u32 dy = y - (gy << 4); if (dy > 15u) dy = 15u;
            u8 *yr = yb + y * pitch_y;
            u8 *cr = cb_plane + (y >> 1) * pitch_c;
            if (maintain) {
                CACHE_CLEAN_INVALIDATE(yr, width);
                CACHE_CLEAN_INVALIDATE(cr, c_span);
            }
            u32 x = 0u;
            for (u32 gx = 0u; gx < gw && x < width; ++gx) {
                u32 tile_end = (gx == gw - 1u) ? width : ((gx + 1u) << 4);
                if (tile_end > width) tile_end = width;
                s32 acc, step;
                tile_row_setup(buf, gw, gh, gx, gy, dy, &acc, &step);
                u32 dx = x - (gx << 4);
                if (dx > 15u) dx = 15u;
                acc += step * (s32)dx;
                while (x + 1u < tile_end) {
                    u32 g0 = ((u32)(acc >> 8) * gain) >> 8;
                    if (dx < 15u) { acc += step; dx++; }
                    u32 g1 = ((u32)(acc >> 8) * gain) >> 8;
                    if (dx < 15u) { acc += step; dx++; }
                    if (g0 | g1) {
                        u32 y0 = yr[x], y1 = yr[x + 1u];
                        yr[x] = apply_y(y0, g0);
                        yr[x + 1u] = apply_y(y1, g1);
                        apply_chroma_pair(cr, x, (y0 + y1) >> 1, (g0 + g1) >> 1);
                    }
                    x += 2u;
                }
                if (gx == gw - 1u && (width & 1u) && x < width) {
                    u32 g0 = ((u32)(acc >> 8) * gain) >> 8;
                    if (g0) {
                        u32 y0 = yr[x];
                        yr[x] = apply_y(y0, g0);
                        apply_chroma_pair(cr, x, y0, g0);
                    }
                    x++;
                }
            }
            if (maintain) {
                CACHE_CLEAN(yr, width);
                CACHE_CLEAN(cr, c_span);
            }
        }
    }
    return 0u;
}

#ifdef HOST_TEST
static u32 check_pages(u32 begin, u32 end, u32 *first)
{
    (void)begin; (void)end;
    if (first) *first = 0u;
    return 1u;
}
#else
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

static u32 check_pages(u32 begin, u32 end, u32 *first)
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
        if (va == (begin & ~0xFFFu) && first)
            *first = par;
        u32 pa = (par & 2u) ? (par & 0xFF000000u) | (va & 0x00FFF000u) : par & 0xFFFFF000u;
        if ((par & 1u) || pa != va)
            return 0x100u;
        u32 inner = (par >> 4) & 7u, outer = (par >> 2) & 3u;
        if (inner == 1u || inner == 3u)
            return 0x200u;
        if (inner || outer)
            kind = 2u;
    }
    return kind;
}
#endif

ENTRY_ATTR u32 halation(const struct halation_call *c)
{
    u32 *st = c->state;
    u32 scode = st[ST_STRENGTH];
    if (scode < 1u || scode > 3u || !c->buf)
        return 0u;

    const u8 *info = *(const u8 *const *)(c->ctx + INFO_FIELD);
    if (!info)
        return 0u;
    u32 kind = info[KIND_OFFSET], site = c->site;
    if (site != SITE_MAIN)
        return 0u;
    if (kind != KIND_JPEG && kind != KIND_RAW_JPEG)
        return 0u;

    u32 gain = (scode == 1u) ? 112u : (scode == 2u) ? 184u : 255u;
    u32 begin = MS_CLOCK;
    st[ST_CALLS] += 1u;

    const volatile u8 *d = (const volatile u8 *)c->args[0];
    u32 result = R_DESCRIPTOR, par = 0u;
    if (d) {
        u32 format = d[0];
        u32 pitch_y = d[2] | ((u32)d[3] << 8);
        u32 pitch_c = d[4] | ((u32)d[5] << 8);
        u32 width = d[10] | ((u32)d[11] << 8);
        u32 rows = d[12] | ((u32)d[13] << 8);
        u32 yb = d[20] | ((u32)d[21] << 8) | ((u32)d[22] << 16) | ((u32)d[23] << 24);
        u32 cb = d[24] | ((u32)d[25] << 8) | ((u32)d[26] << 16) | ((u32)d[27] << 24);
        u32 c_span = (width + 1u) & ~1u;
        u32 c_rows = (format == 2u) ? ((rows + 1u) >> 1) : rows;
        u32 y_bytes = (rows - 1u) * pitch_y + width;
        u32 c_bytes = (c_rows - 1u) * pitch_c + c_span;
        u32 y_end = yb + y_bytes;
        u32 c_end = cb + c_bytes;
        u32 gw = width >> 4, gh = rows >> 4;
        st[ST_SIZE] = width | (rows << 16);
        st[ST_SITE] = site;
        if ((format == 1u || format == 2u) && width >= 32u && rows >= 32u
            && width <= 8192u && rows <= 8192u
            && gw >= 2u && gh >= 2u && gw <= MAX_GRID_DIM && gh <= MAX_GRID_DIM
            && gw * gh <= MAX_GRID_BYTES
            && pitch_y >= width && pitch_c >= c_span
            && yb && cb && y_end > yb && c_end > cb
            && !(cb < y_end && yb < c_end)) {

            u32 yb_work = yb, cb_work = cb;
            u32 used_alias = 0u, maintain = 0u;
            u32 ok = 0u;
            if (c->pipe_alias) {
                u32 ya = c->pipe_alias(yb, y_bytes);
                u32 ca = ya ? c->pipe_alias(cb, c_bytes) : 0u;
                if (ya && ca) {
                    yb_work = ya;
                    cb_work = ca;
                    used_alias = 1u;
                    ok = 1u;
                }
            }
            if (!ok) {
                u32 pages_y = check_pages(yb, y_end, &par);
                u32 pages_c = (pages_y == 1u || pages_y == 2u) ? check_pages(cb, c_end, 0) : pages_y;
                if (!pages_y || !pages_c) {
                    result = R_MODE;
                } else if (pages_y == 0x100u || pages_c == 0x100u) {
                    result = R_TRANSLATION;
                } else if (pages_y == 0x200u || pages_c == 0x200u) {
                    result = R_MEMORY;
                } else {
                    maintain = (pages_y == 2u || pages_c == 2u) ? 1u : 0u;
                    ok = 1u;
                }
            }
            if (ok) {
                if (used_alias)
                    CACHE_CLEAN_INVALIDATE((void *)yb_work, WHOLE_CACHE_SZ);
                struct hal_job job;
                job.yb = (u8 *)yb_work;
                job.cb = (u8 *)cb_work;
                job.pitch_y = pitch_y;
                job.pitch_c = pitch_c;
                job.width = width;
                job.rows = rows;
                job.gw = gw;
                job.gh = gh;
                job.buf = c->buf;
                job.gain = gain;
                job.maintain = used_alias ? 0u : maintain;
                job.fmt = format;

                build_highlight_map(&job, c->par_for);
                hal_par_cb worker = (format == 1u) ? apply_422_worker : apply_420_worker;
                if (c->par_for && gh >= 4u) {
                    c->par_for(worker, &job, gh, 2u);
                } else {
                    worker(&job, 0u, gh, 0u);
                }
                if (used_alias)
                    CACHE_CLEAN_INVALIDATE((void *)yb_work, WHOLE_CACHE_SZ);
                result = R_OK;
            }
        }
    }
    st[ST_PAR] = par;
    st[ST_CODE] = result;
    if (result == R_OK) {
        st[ST_MS] = MS_CLOCK - begin;
        st[ST_COUNT] += 1u;
    }
    return result;
}
