/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * Classic camera-brand logo + dual-line live EXIF/date watermark (v4 fast edition).
 *   - Bottom-Left  : 1 of 10 classic universal brand badges (wm_style 1..10; 0 = OFF)
 *   - Bottom-Right : Line 1 (Bold)    "21mm  f/4.0  1/30s  ISO800"
 *                    Line 2 (Regular) "2026.12.19  20:41" (from info + 0x2624)
 *
 * v15 optimizations:
 *   - Localized 4 KiB page verification covering only the badge & EXIF boxes (~40-80 pages
 *     instead of scanning the entire 40 MB Y/C planes under CPSID i).
 *   - Zero-division RLE coordinate stepping (incremental sx, sy counters).
 *   - Early single-instruction bail when wm_style == 0.
 *
 * Pixel contract matches z30_extensions.host.cam_watermark.apply_frame.
 */

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
typedef int s32;

struct wm_call {
    const u32 *args;    /* stock encode argument block; args[0] = image descriptor */
    const u8 *ctx;      /* capture context (r4) */
    u32 site;           /* return address of the encode call (site + 5) */
    u32 *cam_state;     /* camera_profile state block */
    const u8 *atlas;    /* v4 atlas: <II count, exif_off, 10x16B entries, RLE, EXF2 */
    u32 focal_num;      /* focal length numerator */
    u32 focal_den;      /* focal length denominator */
    u32 f_num;          /* aperture numerator */
    u32 f_den;          /* aperture denominator */
    u32 exp_num;        /* shutter speed numerator */
    u32 exp_den;        /* shutter speed denominator */
    u32 iso;            /* ISO speed (e.g. 400) */
    u32 wm_style;       /* 0 = OFF, 1..11 = brand badge index + 1; bits 5/6 = exif/date */
    const char *model_name; /* optional active simulated camera ASCII name */
};

enum {
    CS_ACTIVE_ID  = 0,  /* +0:   active_id (0..31, 0xFF = none) */
    CS_WM_ENABLED = 6,  /* +24:  current wm_style (0=OFF, 1..10) */
    CS_FRAME      = 76, /* +304: 0=OFF, 1=Bar, 2=Polaroid */
};

enum {
    CODE_TRANS       = 0,
    CODE_SHADOW_LO   = 1,
    CODE_SHADOW_HI   = 2,
    CODE_TEXT_HALF   = 3,
    CODE_TEXT_FULL   = 4,
    CODE_ACCENT_HALF = 5,
    CODE_ACCENT_FULL = 6,
    CODE_SKIP_EXT    = 7,
};

enum {
    BADGE_MODE_DEFAULT = 0,
    BADGE_MODE_NIKON   = 1,
    BADGE_MODE_KODAK   = 2,
    BADGE_MODE_RICOH   = 3,
    BADGE_MODE_HALOLAB = 4,
};

#define BADGE_MAX_COUNT  11u
#define EXIF_MAGIC       0x33465845u /* 'EXF3' (main + date + model name) */
#define EXIF_BUF_MAX     64u

#define SITE_MAIN        0x100A619Du
#define INFO_FIELD       0x3A4u
#define KIND_OFFSET      0x228u
#define ORIENT_OFFSET    0x2615u
#define DATE_OFFSET      0x2624u
#define KIND_RAW_JPEG    0u
#define KIND_JPEG        3u

#define ORIENT_LANDSCAPE 0u
#define ORIENT_CCW       1u
#define ORIENT_CW        2u

#define MARGIN_X_DIVISOR 26u
#define MARGIN_Y_DIVISOR 20u

#define ENTRY_ATTR __attribute__((section(".text.entry")))

#ifdef HOST_TEST
#define CACHE_CLEAN_INVALIDATE(p, n) do { (void)(p); (void)(n); } while (0)
#define CACHE_CLEAN(p, n) do { (void)(p); (void)(n); } while (0)
#else
#define CACHE_CLEAN_INVALIDATE ((void (*)(void *, u32))0x10204B7Du)
#define CACHE_CLEAN            ((void (*)(void *, u32))0x10204B0Du)
#endif

static inline u16 rd_u16(const u8 *p)
{
    return (u16)((u16)p[0] | ((u16)p[1] << 8));
}

static inline u32 rd_u32(const u8 *p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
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

static u32 check_pages_range(u32 begin, u32 end, u32 *kind_io)
{
    u32 cpsr, sctlr, ttbcr;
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
            *kind_io = 2u;
    }
    return 1u;
}
#else
static u32 check_pages_range(u32 begin, u32 end, u32 *kind_io)
{
    (void)begin; (void)end; (void)kind_io;
    return 1u;
}
#endif

static u32 check_rect_pages(u32 yb, u32 cb, u32 pitch_y, u32 pitch_c, u32 fmt,
                            u32 rx, u32 ry, u32 rw, u32 rh, u32 *kind_io)
{
    if (!rw || !rh) return 1u;
    u32 y_begin = yb + ry * pitch_y + rx;
    u32 y_end = yb + (ry + rh - 1u) * pitch_y + rx + rw;
    if (!check_pages_range(y_begin, y_end, kind_io))
        return 0u;
    if (cb) {
        u32 c_span = (rw + 1u) & ~1u;
        u32 cy0 = (fmt == 2u) ? (ry >> 1) : ry;
        u32 cy1 = (fmt == 2u) ? ((ry + rh + 1u) >> 1) : (ry + rh);
        if (cy1 > cy0) {
            u32 c_begin = cb + cy0 * pitch_c + (rx & ~1u);
            u32 c_end = cb + (cy1 - 1u) * pitch_c + (rx & ~1u) + c_span;
            if (!check_pages_range(c_begin, c_end, kind_io))
                return 0u;
        }
    }
    return 1u;
}

static u32 bar_height(u32 width, u32 height, u32 frame_mode)
{
    u32 short_s = (width < height) ? width : height;
    if (frame_mode == 1u || frame_mode == 2u) return (short_s / 13u) & ~1u;
    if (frame_mode == 3u) return (short_s / 10u) & ~1u;
    if (frame_mode == 4u) return (short_s / 12u) & ~1u; /* inner watermark safe zone */
    return 0u;
}

static u32 film_rail_height(u32 width, u32 height, u32 frame_mode)
{
    if (frame_mode != 4u) return 0u;
    u32 short_s = (width < height) ? width : height;
    return (short_s / 24u) & ~1u;
}

static u32 is_light_frame(u32 frame_mode)
{
    return (frame_mode == 1u || frame_mode == 3u) ? 1u : 0u;
}

static u32 is_any_frame(u32 frame_mode)
{
    return (frame_mode >= 1u && frame_mode <= 4u) ? 1u : 0u;
}

static u32 compute_origin(u32 width, u32 height, u32 box_w, u32 box_h,
                          u32 ori, u32 side_right, u32 frame_mode,
                          u32 *out_x0, u32 *out_y0)
{
    if (box_w > width || box_h > height)
        return 0u;
    u32 up_w = ori ? height : width;
    u32 up_h = ori ? width : height;
    u32 up_bw = ori ? box_h : box_w;
    u32 up_bh = ori ? box_w : box_h;
    u32 mx = up_w / MARGIN_X_DIVISOR;
    if (mx < 12u) mx = 12u;
    u32 my = up_h / MARGIN_Y_DIVISOR;
    if (my < 10u) my = 10u;

    if (is_any_frame(frame_mode)) {
        u32 bot = bar_height(width, height, frame_mode);
        u32 rail = film_rail_height(width, height, frame_mode);
        my = rail + ((bot >= up_bh) ? ((bot - up_bh) / 2u) : 2u);
        if (frame_mode == 3u) {
            u32 short_s = (width < height) ? width : height;
            u32 side = (short_s / 30u) & ~1u;
            if (side > mx) mx = side;
        }
    }

    s32 ux = side_right ? (s32)(up_w - mx - up_bw) : (s32)mx;
    s32 uy = (s32)(up_h - my - up_bh);
    s32 x0, y0;
    if (ori == ORIENT_CCW) {
        x0 = (s32)up_h - 1 - uy - ((s32)up_bh - 1);
        y0 = ux;
    } else if (ori == ORIENT_CW) {
        x0 = uy;
        y0 = (s32)up_w - 1 - ux - ((s32)up_bw - 1);
    } else {
        x0 = ux;
        y0 = uy;
    }
    if (x0 < 0) x0 = 0;
    if (x0 > (s32)(width - box_w)) x0 = (s32)(width - box_w);
    if (y0 < 0) y0 = 0;
    if (y0 > (s32)(height - box_h)) y0 = (s32)(height - box_h);
    *out_x0 = (u32)x0 & ~1u;
    *out_y0 = (u32)y0 & ~1u;
    return 1u;
}

static void cache_rect(u8 *yb, u8 *cb_plane, u32 pitch_y, u32 pitch_c, u32 fmt,
                       u32 ux0, u32 uy0, u32 box_w, u32 box_h, u32 clean_only)
{
    u32 c_span = (box_w + 1u) & ~1u;
    for (u32 r = 0u; r < box_h; ++r) {
        u8 *p = yb + (uy0 + r) * pitch_y + ux0;
        if (clean_only) CACHE_CLEAN(p, box_w);
        else CACHE_CLEAN_INVALIDATE(p, box_w);
    }
    if (!cb_plane) return;
    u32 cy_start = (fmt == 2u) ? (uy0 >> 1) : uy0;
    u32 cy_end = (fmt == 2u) ? ((uy0 + box_h + 1u) >> 1) : (uy0 + box_h);
    for (u32 r = cy_start; r < cy_end; ++r) {
        u8 *p = cb_plane + r * pitch_c + ux0;
        if (clean_only) CACHE_CLEAN(p, c_span);
        else CACHE_CLEAN_INVALIDATE(p, c_span);
    }
}

static void compute_scales(u32 width, u32 height, u32 frame_mode,
                           u32 badge_h, u32 badge_w, u32 ori,
                           u32 *out_badge_q8, u32 *out_text_q8)
{
    u32 short_s = (width < height) ? width : height;
    u32 up_w = ori ? height : width;
    (void)badge_h;

    /* 1. Unified badge scale anchored to photo short side (never swings with bar thickness!).
     *    Standard 3:2 (short_s=3712): entity height ~126px (compact square marks +8% optical boost). */
    u32 target_vis_h = (short_s * 34u) / 1000u;
    if (target_vis_h < 22u) target_vis_h = 22u;
    u32 b_q8 = (target_vis_h * 256u) / 200u;
    if (badge_w > 0u && badge_w < 380u) {
        b_q8 = (b_q8 * 108u) / 100u; /* optical parity between square & wide wordmarks */
    }

    /* 2. Unified text scale anchored to photo short side (matches Xiaomi Leica / semi-utils authority ratio).
     *    EXIF_MAIN_H=82 includes padding (~54px cap-height), so scale ~248 gives ~53px real cap-height (~1.45% H, ~19% of 284px bar). */
    u32 target_main_h = (short_s * 218u) / 10000u;
    if (target_main_h < 14u) target_main_h = 14u;
    u32 t_q8 = (target_main_h * 256u) / 82u;

    /* Safety clamp only when a very narrow frame (e.g. 2.39:1 film bar) cannot hold the unified size. */
    if (is_any_frame(frame_mode)) {
        u32 bot = bar_height(width, height, frame_mode);
        u32 max_vis = (bot * 64u) / 100u;
        if (max_vis >= 20u && ((200u * b_q8) >> 8) > max_vis) {
            b_q8 = (max_vis * 256u) / 200u;
        }
        u32 max_txt_block = (bot * 78u) / 100u;
        u32 est_block = ((82u + 6u + 50u) * t_q8) >> 8;
        if (max_txt_block >= 18u && est_block > max_txt_block) {
            t_q8 = (max_txt_block * 256u) / 138u;
        }
        u32 max_bw = (up_w * 34u) / 100u;
        if (badge_w && ((badge_w * b_q8) >> 8) > max_bw) {
            u32 w_q8 = (max_bw * 256u) / badge_w;
            if (w_q8 < b_q8) b_q8 = w_q8;
        }
    }

    if (b_q8 < 28u) b_q8 = 28u;
    if (b_q8 > 256u) b_q8 = 256u;
    if (t_q8 < 28u) t_q8 = 28u;
    if (t_q8 > 256u) t_q8 = 256u;
    *out_badge_q8 = b_q8;
    *out_text_q8 = t_q8;
}

static void render_badge(u8 *yb, u8 *cb_plane, u32 width, u32 height,
                         u32 pitch_y, u32 pitch_c, u32 fmt,
                         const u8 *atlas, u32 count, u32 badge_id,
                         u32 ori, u32 frame_mode, u32 scale_q8)
{
    if (badge_id >= count) return;
    const u8 *ent = atlas + 8u + badge_id * 16u;
    u32 w = rd_u16(ent + 0);
    u32 h = rd_u16(ent + 2);
    u8 ty = ent[4], tcb = ent[5], tcr = ent[6];
    u8 ay = ent[7], acb = ent[8], acr = ent[9];
    u32 keep_white_x = (u32)ent[10] * 4u;
    u32 badge_mode = (u32)ent[11];
    u32 off = rd_u32(ent + 12);
    u32 on_white = is_light_frame(frame_mode);
    u8 body_ty = on_white ? 38u : ty;
    u8 body_tcb = on_white ? 128u : tcb;
    u8 body_tcr = on_white ? 128u : tcr;
    if (badge_mode == BADGE_MODE_HALOLAB) {
        if (on_white) { ay = 124u; acb = 146u; acr = 56u; }
        else { ay = 160u; acb = 148u; acr = 44u; }
    }

    u32 dw = (w * scale_q8) >> 8;
    u32 dh = (h * scale_q8) >> 8;
    if (!dw) dw = 1u;
    if (!dh) dh = 1u;
    u32 box_w = ori ? dh : dw;
    u32 box_h = ori ? dw : dh;
    u32 ux0 = 0u, uy0 = 0u;
    if (!compute_origin(width, height, box_w, box_h, ori, 0u, frame_mode, &ux0, &uy0))
        return;

    /* Localized page-table check strictly on the badge rectangle. */
    u32 kind = 1u;
    if (!check_rect_pages((u32)yb, (u32)cb_plane, pitch_y, pitch_c, fmt, ux0, uy0, box_w, box_h, &kind))
        return;
    u32 maintain = (kind == 2u) ? 1u : 0u;
    if (maintain)
        cache_rect(yb, cb_plane, pitch_y, pitch_c, fmt, ux0, uy0, box_w, box_h, 0u);

    /* Official transparent logo assets are self-contained (no legacy charcoal GR backing box). */
    if (0 && badge_mode == BADGE_MODE_RICOH) {
        u32 bu0 = (18u * scale_q8) >> 8;
        u32 bv0 = (57u * scale_q8) >> 8;
        u32 bu1 = (230u * scale_q8) >> 8;
        u32 bv1 = (218u * scale_q8) >> 8;
        if (bu1 > dw) bu1 = dw;
        if (bv1 > dh) bv1 = dh;
        for (u32 v = bv0; v < bv1; ++v) {
            for (u32 u = bu0; u < bu1; ++u) {
                u32 x, y;
                if (ori == ORIENT_CW) {
                    x = ux0 + v;
                    y = uy0 + dw - 1u - u;
                } else if (ori == ORIENT_CCW) {
                    x = ux0 + dh - 1u - v;
                    y = uy0 + u;
                } else {
                    x = ux0 + u;
                    y = uy0 + v;
                }
                yb[y * pitch_y + x] = 37u;
                if ((x & 1u) == 0u && (fmt == 1u || (y & 1u) == 0u)) {
                    u32 cy = (fmt == 2u) ? (y >> 1) : y;
                    u8 *pc = cb_plane + cy * pitch_c + x;
                    pc[0] = 129u;
                    pc[1] = 128u;
                }
            }
        }
    }

    const u8 *p = atlas + off;
    u32 sx = 0u, sy = 0u;
    u32 last_sy = 0xFFFFFFFFu;
    u32 last_v = 0u;
    u32 sy_ok = 0u;
    while (sy < h) {
        u32 b = *p++;
        u32 code = b & 7u;
        if (code == CODE_SKIP_EXT) {
            u32 skip = ((u32)(*p++) + 1u) * 32u;
            sx += skip;
            while (sx >= w) { sx -= w; sy++; }
            continue;
        }
        u32 run = (b >> 3) + 1u;
        if (code == CODE_TRANS) {
            sx += run;
            while (sx >= w) { sx -= w; sy++; }
            continue;
        }
        for (u32 k = 0u; k < run && sy < h; ++k) {
            u32 cur_sx = sx, cur_sy = sy;
            if (++sx == w) { sx = 0u; sy++; }
            u32 u, v;
            if (scale_q8 == 256u) {
                /* Zero-division 1:1 fast path */
                u = cur_sx;
                v = cur_sy;
            } else {
                if (cur_sy != last_sy) {
                    last_sy = cur_sy;
                    u32 tv = (cur_sy * scale_q8 + 255u) >> 8;
                    sy_ok = (tv < dh && ((tv * 256u) / scale_q8) == cur_sy) ? 1u : 0u;
                    last_v = tv;
                }
                if (!sy_ok) continue;
                u = (cur_sx * scale_q8 + 255u) >> 8;
                if (u >= dw || ((u * 256u) / scale_q8) != cur_sx) continue;
                v = last_v;
            }
            u32 x, y;
            if (ori == ORIENT_CW) {
                x = ux0 + v;
                y = uy0 + dw - 1u - u;
            } else if (ori == ORIENT_CCW) {
                x = ux0 + dh - 1u - v;
                y = uy0 + u;
            } else {
                x = ux0 + u;
                y = uy0 + v;
            }
            u8 *py = yb + y * pitch_y + x;
            u32 yv = *py;
            if (code == CODE_SHADOW_LO) {
                if (!on_white && badge_mode != BADGE_MODE_NIKON) *py = (u8)((yv * 182u) >> 8);
            } else if (code == CODE_SHADOW_HI) {
                if (badge_mode == BADGE_MODE_NIKON) {
                    /* Solid pure white diagonal light rays inside Nikon yellow badge (never bleed background). */
                    *py = 248u;
                    if ((x & 1u) == 0u && (fmt == 1u || (y & 1u) == 0u)) {
                        u32 cy = (fmt == 2u) ? (y >> 1) : y;
                        u8 *pc = cb_plane + cy * pitch_c + x;
                        pc[0] = 128u;
                        pc[1] = 128u;
                    }
                } else if (!on_white) {
                    *py = (u8)((yv * 124u) >> 8);
                }
            } else {
                u32 py_t, cb_t, cr_t, half;
                if (code == CODE_TEXT_HALF || code == CODE_TEXT_FULL) {
                    if (cur_sx < keep_white_x && badge_mode == BADGE_MODE_NIKON) {
                        py_t = 49u; cb_t = 128u; cr_t = 128u;
                    } else if (cur_sx < keep_white_x && badge_mode == BADGE_MODE_KODAK) {
                        py_t = 92u; cb_t = 98u; cr_t = 210u;
                    } else if (cur_sx < keep_white_x && badge_mode == BADGE_MODE_RICOH) {
                        py_t = 248u; cb_t = 128u; cr_t = 128u;
                    } else if (on_white && cur_sx < keep_white_x) {
                        py_t = 248u; cb_t = 128u; cr_t = 128u;
                    } else {
                        py_t = body_ty; cb_t = body_tcb; cr_t = body_tcr;
                    }
                    half = (code == CODE_TEXT_HALF) ? 1u : 0u;
                } else {
                    py_t = ay; cb_t = acb; cr_t = acr;
                    half = (code == CODE_ACCENT_HALF) ? 1u : 0u;
                }
                *py = half ? (u8)((yv + py_t) >> 1) : (u8)py_t;
                if ((x & 1u) == 0u && (fmt == 1u || (y & 1u) == 0u)) {
                    u32 cy = (fmt == 2u) ? (y >> 1) : y;
                    u8 *pc = cb_plane + cy * pitch_c + x;
                    if (half) {
                        pc[0] = (u8)(((u32)pc[0] + cb_t) >> 1);
                        pc[1] = (u8)(((u32)pc[1] + cr_t) >> 1);
                    } else {
                        pc[0] = (u8)cb_t;
                        pc[1] = (u8)cr_t;
                    }
                }
            }
        }
    }

    if (maintain)
        cache_rect(yb, cb_plane, pitch_y, pitch_c, fmt, ux0, uy0, box_w, box_h, 1u);
}

static u32 append_ch(char *buf, u32 n, char ch)
{
    if (n + 1u < EXIF_BUF_MAX) buf[n++] = ch;
    return n;
}

static u32 append_u32(char *buf, u32 n, u32 val)
{
    char tmp[12];
    u32 len = 0u;
    if (!val) return append_ch(buf, n, '0');
    while (val && len < 12u) {
        u32 q = val / 10u;
        tmp[len++] = (char)('0' + (val - q * 10u));
        val = q;
    }
    while (len) n = append_ch(buf, n, tmp[--len]);
    return n;
}

static u32 append_2d(char *buf, u32 n, u32 val)
{
    u32 q = val / 10u;
    n = append_ch(buf, n, (char)('0' + (q % 10u)));
    n = append_ch(buf, n, (char)('0' + (val - q * 10u)));
    return n;
}

static u32 append_sep(char *buf, u32 n)
{
    if (n) {
        n = append_ch(buf, n, ' ');
        n = append_ch(buf, n, ' ');
    }
    return n;
}

static u32 format_exif_text(char *buf, const struct wm_call *c)
{
    u32 n = 0u;
    if (c->focal_num && c->focal_den) {
        u32 mm10 = (c->focal_num * 10u + (c->focal_den >> 1)) / c->focal_den;
        if (mm10) {
            u32 whole = mm10 / 10u;
            u32 frac = mm10 - whole * 10u;
            n = append_u32(buf, n, whole);
            if (frac) {
                n = append_ch(buf, n, '.');
                n = append_ch(buf, n, (char)('0' + frac));
            }
            n = append_ch(buf, n, 'm');
            n = append_ch(buf, n, 'm');
        }
    }
    if (c->f_num && c->f_den) {
        u32 f10 = (c->f_num * 10u + (c->f_den >> 1)) / c->f_den;
        if (f10 >= 10u) {
            u32 whole = f10 / 10u;
            u32 frac = f10 - whole * 10u;
            n = append_sep(buf, n);
            n = append_ch(buf, n, 'f');
            n = append_ch(buf, n, '/');
            n = append_u32(buf, n, whole);
            n = append_ch(buf, n, '.');
            n = append_ch(buf, n, (char)('0' + frac));
        }
    }
    if (c->exp_num && c->exp_den) {
        n = append_sep(buf, n);
        if (c->exp_num < c->exp_den) {
            u32 denom = (c->exp_den + (c->exp_num >> 1)) / c->exp_num;
            if (!denom) denom = 1u;
            n = append_ch(buf, n, '1');
            n = append_ch(buf, n, '/');
            n = append_u32(buf, n, denom);
            n = append_ch(buf, n, 's');
        } else {
            u32 s10 = (c->exp_num * 10u + (c->exp_den >> 1)) / c->exp_den;
            u32 whole = s10 / 10u;
            u32 frac = s10 - whole * 10u;
            n = append_u32(buf, n, whole);
            if (frac) {
                n = append_ch(buf, n, '.');
                n = append_ch(buf, n, (char)('0' + frac));
            }
            n = append_ch(buf, n, 's');
        }
    }
    if (c->iso && c->iso <= 204800u) {
        n = append_sep(buf, n);
        n = append_ch(buf, n, 'I');
        n = append_ch(buf, n, 'S');
        n = append_ch(buf, n, 'O');
        n = append_u32(buf, n, c->iso);
    }
    buf[n] = '\0';
    return n;
}

static u32 format_date_text(char *buf, const u8 *info)
{
    u32 y = rd_u16(info + DATE_OFFSET);
    u32 mo = info[DATE_OFFSET + 2u];
    u32 d = info[DATE_OFFSET + 3u];
    u32 hh = info[DATE_OFFSET + 4u];
    u32 mi = info[DATE_OFFSET + 5u];
    if (y < 2000u || y > 2099u || mo < 1u || mo > 12u || d < 1u || d > 31u || hh > 23u || mi > 59u) {
        buf[0] = '\0';
        return 0u;
    }
    u32 n = 0u;
    n = append_u32(buf, n, y);
    n = append_ch(buf, n, '.');
    n = append_2d(buf, n, mo);
    n = append_ch(buf, n, '.');
    n = append_2d(buf, n, d);
    n = append_ch(buf, n, ' ');
    n = append_ch(buf, n, ' ');
    n = append_2d(buf, n, hh);
    n = append_ch(buf, n, ':');
    n = append_2d(buf, n, mi);
    buf[n] = '\0';
    return n;
}

static const u8 *find_glyph(const u8 *tbl_base, u32 gcnt, u8 ch)
{
    for (u32 i = 0u; i < gcnt; ++i) {
        const u8 *g = tbl_base + i * 8u;
        if (g[0] == ch) return g;
    }
    return 0;
}

static u32 measure_text_w(const u8 *sub_tbl, const char *str, u32 slen, u32 scale_q8)
{
    if (!slen || !sub_tbl) return 0u;
    u32 gcnt = rd_u32(sub_tbl + 4u);
    if (!gcnt || gcnt > 96u) return 0u;
    const u8 *tbl_base = sub_tbl + 8u;
    u32 total_w = 0u;
    for (u32 i = 0u; i < slen; ++i) {
        const u8 *g = find_glyph(tbl_base, gcnt, (u8)str[i]);
        if (g) total_w += g[1];
    }
    return (total_w * scale_q8) >> 8;
}

static void draw_vdivider(u8 *yb, u32 width, u32 height, u32 pitch_y,
                          s32 ux, s32 uy_top, u32 div_h, u32 div_w,
                          u32 ori, u32 ink)
{
    if (!div_h || !div_w) return;
    u32 rx = 0u, ry = 0u, rw = 0u, rh = 0u;
    s32 x0, y0;
    if (ori == ORIENT_CW) {
        x0 = uy_top; y0 = (s32)height - 1 - (ux + (s32)div_w - 1);
        rw = div_h; rh = div_w;
    } else if (ori == ORIENT_CCW) {
        x0 = (s32)width - 1 - (uy_top + (s32)div_h - 1); y0 = ux;
        rw = div_h; rh = div_w;
    } else {
        x0 = ux; y0 = uy_top;
        rw = div_w; rh = div_h;
    }
    if (x0 < 0 || y0 < 0) return;
    rx = (u32)x0; ry = (u32)y0;
    if (rx + rw > width || ry + rh > height) return;
    u32 kind = 1u;
    if (!check_rect_pages((u32)yb, 0u, pitch_y, 0u, 1u, rx, ry, rw, rh, &kind))
        return;
    u32 maintain = (kind == 2u) ? 1u : 0u;
    if (maintain) cache_rect(yb, 0, pitch_y, 0u, 1u, rx, ry, rw, rh, 0u);
    for (u32 r = 0u; r < rh; ++r) {
        u8 *py = yb + (ry + r) * pitch_y + rx;
        for (u32 k = 0u; k < rw; ++k) py[k] = (u8)ink;
    }
    if (maintain) cache_rect(yb, 0, pitch_y, 0u, 1u, rx, ry, rw, rh, 1u);
}

static void draw_text_line(u8 *yb, u32 width, u32 height, u32 pitch_y,
                           const u8 *sub_tbl, const char *str, u32 slen,
                           u32 scale_q8, s32 ux_right, s32 uy_top,
                           u32 ori, u32 on_white, u32 ink)
{
    if (!slen || !sub_tbl) return;
    u32 gh = rd_u32(sub_tbl);
    u32 gcnt = rd_u32(sub_tbl + 4u);
    if (!gh || !gcnt || gcnt > 96u) return;
    const u8 *tbl_base = sub_tbl + 8u;
    const u8 *bm_base = tbl_base + gcnt * 8u;

    u32 total_w = 0u;
    for (u32 i = 0u; i < slen; ++i) {
        const u8 *g = find_glyph(tbl_base, gcnt, (u8)str[i]);
        if (g) total_w += g[1];
    }
    if (!total_w) return;
    u32 edw = (total_w * scale_q8) >> 8;
    u32 edh = (gh * scale_q8) >> 8;
    if (!edw || !edh) return;

    s32 sh_off = (!on_white) ? (s32)(scale_q8 >> 8) : 0;
    if (!on_white && sh_off < 1) sh_off = 1;

    u32 rx = 0u, ry = 0u, rw = 0u, rh = 0u;
    {
        s32 u0 = ux_right - (s32)edw;
        s32 v0 = uy_top;
        u32 bw = edw + (u32)sh_off;
        u32 bh = edh + (u32)sh_off;
        s32 x0, y0;
        if (ori == ORIENT_CW) {
            x0 = v0; y0 = (s32)height - 1 - (u0 + (s32)bw - 1);
            rw = bh; rh = bw;
        } else if (ori == ORIENT_CCW) {
            x0 = (s32)width - 1 - (v0 + (s32)bh - 1); y0 = u0;
            rw = bh; rh = bw;
        } else {
            x0 = u0; y0 = v0;
            rw = bw; rh = bh;
        }
        if (x0 < 0) { if ((s32)rw + x0 <= 0) return; rw = (u32)((s32)rw + x0); x0 = 0; }
        if (y0 < 0) { if ((s32)rh + y0 <= 0) return; rh = (u32)((s32)rh + y0); y0 = 0; }
        rx = (u32)x0; ry = (u32)y0;
        if (rx + rw > width) rw = (rx < width) ? (width - rx) : 0u;
        if (ry + rh > height) rh = (ry < height) ? (height - ry) : 0u;
        if (!rw || !rh) return;
    }

    /* Localized page-table check strictly on the text line rectangle. */
    u32 kind = 1u;
    if (!check_rect_pages((u32)yb, 0u, pitch_y, 0u, 1u, rx, ry, rw, rh, &kind))
        return;
    u32 maintain = (kind == 2u) ? 1u : 0u;
    if (maintain)
        cache_rect(yb, 0, pitch_y, 0u, 1u, rx, ry, rw, rh, 0u);

    u32 pass_end = on_white ? 1u : 2u;
    for (u32 pass = 0u; pass < pass_end; ++pass) {
        u32 is_shadow = (!on_white && pass == 0u) ? 1u : 0u;
        u32 cur_u = 0u;
        for (u32 i = 0u; i < slen; ++i) {
            const u8 *g = find_glyph(tbl_base, gcnt, (u8)str[i]);
            if (!g) continue;
            u32 adv = g[1];
            u32 bw = rd_u16(g + 2u);
            u32 goff = rd_u32(g + 4u);
            if (bw) {
                const u8 *gaddr = bm_base + goff;
                u32 row_bytes = (bw + 3u) >> 2;
                u32 draw_w = (bw * scale_q8) >> 8;
                u32 u_base = (cur_u * scale_q8) >> 8;
                for (u32 v = 0u; v < edh; ++v) {
                    u32 gy = (scale_q8 == 256u) ? v : ((v * 256u) / scale_q8);
                    if (gy >= gh) break;
                    const u8 *row_ptr = gaddr + gy * row_bytes;
                    for (u32 ul = 0u; ul < draw_w; ++ul) {
                        u32 gx = (scale_q8 == 256u) ? ul : ((ul * 256u) / scale_q8);
                        if (gx >= bw) break;
                        u32 byte = row_ptr[gx >> 2];
                        u32 lvl = (byte >> ((gx & 3u) * 2u)) & 3u;
                        if (!lvl) continue;
                        s32 u = (s32)(u_base + ul);
                        if (is_shadow) {
                            u32 sa = (lvl == 1u) ? 32u : ((lvl == 2u) ? 68u : 108u);
                            s32 dxs[2] = { sh_off, 0 };
                            s32 dys[2] = { sh_off, sh_off };
                            for (u32 s = 0u; s < 2u; ++s) {
                                s32 uu = u + dxs[s];
                                s32 vv = (s32)v + dys[s];
                                s32 x, y;
                                if (ori == ORIENT_CW) {
                                    x = uy_top + vv;
                                    y = (s32)height - 1 - (ux_right - (s32)edw + uu);
                                } else if (ori == ORIENT_CCW) {
                                    x = (s32)width - 1 - (uy_top + vv);
                                    y = ux_right - (s32)edw + uu;
                                } else {
                                    x = ux_right - (s32)edw + uu;
                                    y = uy_top + vv;
                                }
                                if ((u32)x < width && (u32)y < height) {
                                    u8 *py = yb + (u32)y * pitch_y + (u32)x;
                                    *py = (u8)(((u32)(*py) * (256u - sa)) >> 8);
                                }
                            }
                        } else {
                            u32 alpha;
                            if (on_white)
                                alpha = (lvl == 1u) ? 88u : ((lvl == 2u) ? 178u : 255u);
                            else
                                alpha = (lvl == 1u) ? 85u : ((lvl == 2u) ? 175u : 252u);
                            s32 x, y;
                            if (ori == ORIENT_CW) {
                                x = uy_top + (s32)v;
                                y = (s32)height - 1 - (ux_right - (s32)edw + u);
                            } else if (ori == ORIENT_CCW) {
                                x = (s32)width - 1 - (uy_top + (s32)v);
                                y = ux_right - (s32)edw + u;
                            } else {
                                x = ux_right - (s32)edw + u;
                                y = uy_top + (s32)v;
                            }
                            if ((u32)x < width && (u32)y < height) {
                                u8 *py = yb + (u32)y * pitch_y + (u32)x;
                                u32 yv = *py;
                                *py = (u8)((yv * (256u - alpha) + ink * alpha) >> 8);
                            }
                        }
                    }
                }
            }
            cur_u += adv;
        }
    }

    if (maintain)
        cache_rect(yb, 0, pitch_y, 0u, 1u, rx, ry, rw, rh, 1u);
}

ENTRY_ATTR u32 cam_watermark(const struct wm_call *c)
{
    if (!c || !c->cam_state || !c->atlas || !c->args || !c->ctx)
        return 0u;
    /* Packed wm_style: bits[3:0]=badge(0..10), bit4=split_set, bit5=exif_on, bit6=date_on.
     * Brand badge, right-side EXIF, and date text are always strictly independent. */
    u32 wm_raw = c->wm_style;
    u32 badge_style = wm_raw & 0xFu;
    u32 show_badge = (badge_style >= 1u && badge_style <= BADGE_MAX_COUNT) ? 1u : 0u;
    u32 show_exif = (wm_raw >> 5) & 1u;
    u32 show_date = (wm_raw >> 6) & 1u;
    if (!show_badge && !show_exif && !show_date)
        return 0u;
    u32 badge_id = show_badge ? (badge_style - 1u) : 0u;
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
    if (width < 64u || height < 64u || !yb_addr || !cb_addr || pitch_y < width || pitch_c < c_span)
        return 0u;

    u32 y_end = yb_addr + (height - 1u) * pitch_y + width;
    u32 c_rows = (fmt == 2u) ? ((height + 1u) >> 1) : height;
    u32 c_end = cb_addr + (c_rows - 1u) * pitch_c + c_span;
    if (y_end <= yb_addr || c_end <= cb_addr || (cb_addr < y_end && yb_addr < c_end))
        return 0u;

    u32 ori = info[ORIENT_OFFSET];
    if (ori != ORIENT_CCW && ori != ORIENT_CW) ori = ORIENT_LANDSCAPE;

    u32 frame_mode = c->cam_state[CS_FRAME];
    if (frame_mode > 4u) frame_mode = 0u;

    u32 count = rd_u32(c->atlas);
    u32 exif_off = rd_u32(c->atlas + 4u);
    if (badge_id >= count) badge_id = 0u;
    u32 badge_w = rd_u16(c->atlas + 8u + badge_id * 16u + 0u);
    u32 badge_h = rd_u16(c->atlas + 8u + badge_id * 16u + 2u);
    u32 badge_q8 = 160u, text_q8 = 160u;
    compute_scales(width, height, frame_mode, badge_h, badge_w, ori, &badge_q8, &text_q8);

    if (show_badge) {
        render_badge((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt,
                     c->atlas, count, badge_id, ori, frame_mode, badge_q8);
    }

    if (exif_off && (show_exif || show_date || show_badge)) {
        const u8 *exif_tbl = c->atlas + exif_off;
        if (rd_u32(exif_tbl) == EXIF_MAGIC) {
            u32 main_off = rd_u32(exif_tbl + 4u);
            u32 date_off = rd_u32(exif_tbl + 8u);
            u32 model_off = rd_u32(exif_tbl + 12u);
            const u8 *main_tbl = exif_tbl + main_off;
            const u8 *date_tbl = exif_tbl + date_off;
            const u8 *model_tbl = exif_tbl + model_off;

            u32 up_w = ori ? height : width;
            u32 up_h = ori ? width : height;
            u32 mx = up_w / MARGIN_X_DIVISOR;
            if (mx < 12u) mx = 12u;
            u32 my_base = up_h / MARGIN_Y_DIVISOR;
            if (my_base < 10u) my_base = 10u;
            u32 on_white = is_light_frame(frame_mode);
            u32 on_dark_frame = (frame_mode == 2u || frame_mode == 4u) ? 1u : 0u;
            u32 no_shadow = (on_white || on_dark_frame) ? 1u : 0u;
            if (frame_mode == 3u) {
                u32 short_s = (width < height) ? width : height;
                u32 side = (short_s / 30u) & ~1u;
                if (side > mx) mx = side;
            }

            /* 1. Active simulated camera model name next to brand logo (left side, unified height!) */
            if (show_badge && model_off && c->model_name && c->model_name[0]) {
                u32 mlen = 0u;
                while (mlen < 20u && c->model_name[mlen]) mlen++;
                if (mlen) {
                    u32 badge_dw = (badge_w * badge_q8) >> 8;
                    u32 badge_dh = (badge_h * badge_q8) >> 8;
                    u32 gap_x = (up_w / 180u);
                    if (gap_x < 6u) gap_x = 6u;
                    u32 div_w = (up_w >= 3200u) ? 5u : 3u;
                    u32 m_scale = text_q8;
                    if (m_scale < 36u) m_scale = 36u;
                    if (m_scale > 320u) m_scale = 320u;
                    u32 mw = measure_text_w(model_tbl, c->model_name, mlen, m_scale);
                    u32 max_mw = (up_w * 56u) / 100u;
                    u32 left_base = mx + badge_dw + gap_x + div_w + gap_x;
                    if (left_base + mw > max_mw && max_mw > left_base + 24u) {
                        m_scale = (m_scale * (max_mw - left_base)) / mw;
                        if (m_scale < 24u) m_scale = 24u;
                        mw = measure_text_w(model_tbl, c->model_name, mlen, m_scale);
                    }
                    if (left_base + mw <= (up_w * 62u) / 100u) {
                        u32 mh = (rd_u32(model_tbl) * m_scale) >> 8;
                        u32 div_h = (badge_dh * 48u) / 100u;
                        if (div_h < mh + 12u) div_h = mh + 12u;
                        u32 m_my = my_base;
                        u32 d_my = my_base;
                        if (is_any_frame(frame_mode)) {
                            u32 bot = bar_height(width, height, frame_mode);
                            u32 rail = film_rail_height(width, height, frame_mode);
                            m_my = rail + ((bot >= mh) ? ((bot - mh) / 2u) : 2u);
                            d_my = rail + ((bot >= div_h) ? ((bot - div_h) / 2u) : 2u);
                        } else {
                            m_my = my_base + ((badge_dh >= mh) ? ((badge_dh - mh) / 2u) : 0u);
                            d_my = my_base + ((badge_dh >= div_h) ? ((badge_dh - div_h) / 2u) : 0u);
                        }
                        s32 div_x = (s32)(mx + badge_dw + gap_x);
                        draw_vdivider((u8 *)yb_addr, width, height, pitch_y,
                                      div_x, (s32)(up_h - d_my - div_h), div_h, div_w,
                                      ori, on_white ? 145u : 132u);
                        draw_text_line((u8 *)yb_addr, width, height, pitch_y, model_tbl,
                                       c->model_name, mlen, m_scale,
                                       (s32)(left_base + mw), (s32)(up_h - m_my - mh),
                                       ori, no_shadow, on_white ? 44u : 228u);
                    }
                }
            }

            /* 2. Right-side dual-line EXIF & Date (unified text_q8!) */
            char exif_buf[EXIF_BUF_MAX];
            char date_buf[EXIF_BUF_MAX];
            u32 slen = show_exif ? format_exif_text(exif_buf, c) : 0u;
            u32 dlen = show_date ? format_date_text(date_buf, info) : 0u;
            if (slen || dlen) {
                u32 gh1 = rd_u32(main_tbl);
                u32 gh2 = rd_u32(date_tbl);
                u32 eh1 = slen ? ((gh1 * text_q8) >> 8) : 0u;
                u32 eh2 = dlen ? ((gh2 * text_q8) >> 8) : 0u;
                u32 gap_s = (slen && dlen) ? ((10u * text_q8) >> 8) : 0u;
                u32 block_h = eh1 + gap_s + eh2;

                u32 my = my_base;
                if (is_any_frame(frame_mode)) {
                    u32 bot = bar_height(width, height, frame_mode);
                    u32 rail = film_rail_height(width, height, frame_mode);
                    my = rail + ((bot >= block_h) ? ((bot - block_h) / 2u) : 2u);
                }
                s32 ux_right = (s32)(up_w - mx);
                s32 uy_top = (s32)(up_h - my - block_h);
                if (slen)
                    draw_text_line((u8 *)yb_addr, width, height, pitch_y, main_tbl,
                                   exif_buf, slen, text_q8, ux_right, uy_top, ori,
                                   no_shadow, on_white ? 38u : 232u);
                if (dlen)
                    draw_text_line((u8 *)yb_addr, width, height, pitch_y, date_tbl,
                                   date_buf, dlen, text_q8, ux_right, uy_top + (s32)(eh1 + gap_s), ori,
                                   no_shadow, on_white ? 90u : (on_dark_frame ? 188u : 228u));
            }
        }
    }
    return 1u;
}
