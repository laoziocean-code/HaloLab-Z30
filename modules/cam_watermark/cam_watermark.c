/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * Mobile-style camera-brand logo + live EXIF watermark (v2).
 *   - Bottom-Left  : large stylized camera-brand emblem + simulated model name
 *   - Bottom-Right : live shooting EXIF specs (e.g. "35mm  f/1.8  1/250s  ISO400")
 * On white frames (Bar: short/11, Polaroid: short/9 + side short/30), both left
 * logo and right EXIF align vertically centered on the white bottom bar in crisp
 * charcoal ink (Y=38) with no muddy drop shadow, preserving brand accent colors.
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
    const u8 *atlas;    /* v2 atlas: <II count, exif_off, 18x16B entries, RLE, EXF1 */
    u32 focal_num;      /* focal length numerator */
    u32 focal_den;      /* focal length denominator */
    u32 f_num;          /* aperture numerator */
    u32 f_den;          /* aperture denominator */
    u32 exp_num;        /* shutter speed numerator */
    u32 exp_den;        /* shutter speed denominator */
    u32 iso;            /* ISO speed (e.g. 400) */
};

/* Offsets inside camera_profile state block (matches camera_profile_ui.py). */
enum {
    CS_ACTIVE_ID = 0,   /* +0:   active_id (0..17, 0xFF = none) */
    CS_WM_ENABLED = 6,  /* +24:  1 = enabled, 0 = off */
    CS_FRAME = 76,      /* +304: 0=OFF, 1=Bar, 2=Polaroid (white frame mode) */
};

enum {
    CODE_TRANS = 0,
    CODE_SHADOW_LO = 1,
    CODE_SHADOW_HI = 2,
    CODE_TEXT_HALF = 3,
    CODE_TEXT_FULL = 4,
    CODE_ACCENT_HALF = 5,
    CODE_ACCENT_FULL = 6,
    CODE_SKIP_EXT = 7,
};

#define BADGE_MAX_COUNT  18u
#define EXIF_MAGIC       0x31465845u /* 'EXF1' */
#define EXIF_BUF_MAX     64u

#define SITE_MAIN      0x100A619Du
#define INFO_FIELD     0x3A4u
#define KIND_OFFSET    0x228u
#define ORIENT_OFFSET  0x2615u
#define KIND_RAW_JPEG  0u
#define KIND_JPEG      3u

#define ORIENT_LANDSCAPE 0u
#define ORIENT_CCW       1u
#define ORIENT_CW        2u

#define MARGIN_X_DIVISOR 28u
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

    if (frame_mode == 1u || frame_mode == 2u) {
        u32 short_s = (width < height) ? width : height;
        u32 bot = (frame_mode == 1u) ? ((short_s / 11u) & ~1u) : ((short_s / 9u) & ~1u);
        if (bot >= up_bh) {
            my = (bot - up_bh) / 2u;
        } else {
            my = 2u;
        }
        if (frame_mode == 2u) {
            u32 side = (short_s / 30u) & ~1u;
            if (side > mx) mx = side;
        }
    }

    s32 ux = side_right ? ((s32)up_w - (s32)mx - (s32)up_bw) : (s32)mx;
    s32 uy = (s32)up_h - (s32)my - (s32)up_bh;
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

static void render_badge(u8 *yb, u8 *cb_plane, u32 width, u32 height,
                         u32 pitch_y, u32 pitch_c, u32 fmt,
                         const u8 *atlas, u32 count, u32 badge_id,
                         u32 ori, u32 frame_mode, u32 maintain)
{
    if (badge_id >= count) return;
    u32 long_side = (width >= height) ? width : height;
    u32 step = (long_side >= 3200u) ? 1u : 2u;

    /* v2 atlas entry at offset 8 + badge_id * 16:
     * <HHBBBBBBBB I = w, h, ty, tcb, tcr, ay, acb, acr, 0, 0, off */
    const u8 *ent = atlas + 8u + badge_id * 16u;
    u32 w = rd_u16(ent + 0);
    u32 h = rd_u16(ent + 2);
    u8 ty = ent[4], tcb = ent[5], tcr = ent[6];
    u8 ay = ent[7], acb = ent[8], acr = ent[9];
    u32 off = rd_u32(ent + 12);
    u32 on_white = (frame_mode == 1u || frame_mode == 2u) ? 1u : 0u;
    if (on_white) {
        ty = 38u; tcb = 128u; tcr = 128u;
    }

    u32 dw = w / step;
    u32 dh = h / step;
    u32 box_w = ori ? dh : dw;
    u32 box_h = ori ? dw : dh;
    u32 ux0 = 0u, uy0 = 0u;
    if (!compute_origin(width, height, box_w, box_h, ori, 0u, frame_mode, &ux0, &uy0))
        return;

    if (maintain)
        cache_rect(yb, cb_plane, pitch_y, pitch_c, fmt, ux0, uy0, box_w, box_h, 0u);

    u32 total = w * h;
    u32 pos_px = 0u;
    const u8 *p = atlas + off;
    while (pos_px < total) {
        u32 b = *p++;
        u32 code = b & 7u;
        if (code == CODE_SKIP_EXT) {
            u32 blocks = (u32)(*p++) + 1u;
            pos_px += blocks * 32u;
            continue;
        }
        u32 run = (b >> 3) + 1u;
        if (code == CODE_TRANS) {
            pos_px += run;
            continue;
        }
        for (u32 k = 0u; k < run && pos_px < total; ++k) {
            u32 sy = pos_px / w;
            u32 sx = pos_px - sy * w;
            pos_px++;
            if (step == 2u && ((sx & 1u) || (sy & 1u))) continue;
            u32 u = (step == 2u) ? (sx >> 1) : sx;
            u32 v = (step == 2u) ? (sy >> 1) : sy;
            if (u >= dw || v >= dh) continue;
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
                if (!on_white) *py = (u8)((yv * 166u) >> 8);
            } else if (code == CODE_SHADOW_HI) {
                if (!on_white) *py = (u8)((yv * 96u) >> 8);
            } else {
                u32 cb_t, cr_t, half;
                if (code == CODE_TEXT_HALF) {
                    *py = (u8)((yv + ty) >> 1);
                    cb_t = tcb; cr_t = tcr; half = 1u;
                } else if (code == CODE_TEXT_FULL) {
                    *py = ty;
                    cb_t = tcb; cr_t = tcr; half = 0u;
                } else if (code == CODE_ACCENT_HALF) {
                    *py = (u8)((yv + ay) >> 1);
                    cb_t = acb; cr_t = acr; half = 1u;
                } else {
                    *py = ay;
                    cb_t = acb; cr_t = acr; half = 0u;
                }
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

static u32 append_u32(char *buf, u32 n, u32 v)
{
    char tmp[12];
    u32 k = 0u;
    if (v == 0u) return append_ch(buf, n, '0');
    while (v && k < 12u) {
        u32 q = v / 10u;
        tmp[k++] = (char)('0' + (v - q * 10u));
        v = q;
    }
    while (k) {
        n = append_ch(buf, n, tmp[--k]);
    }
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
    if (c->focal_num && c->focal_den && c->focal_num < 100000000u) {
        u32 mm10 = (c->focal_num * 10u + c->focal_den / 2u) / c->focal_den;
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
    if (c->f_num && c->f_den && c->f_num < 100000000u) {
        u32 f10 = (c->f_num * 10u + c->f_den / 2u) / c->f_den;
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
    if (c->exp_num && c->exp_den && c->exp_num < 100000000u) {
        n = append_sep(buf, n);
        if (c->exp_num < c->exp_den) {
            u32 denom = (c->exp_den + c->exp_num / 2u) / c->exp_num;
            n = append_ch(buf, n, '1');
            n = append_ch(buf, n, '/');
            n = append_u32(buf, n, denom);
            n = append_ch(buf, n, 's');
        } else {
            u32 s10 = (c->exp_num * 10u + c->exp_den / 2u) / c->exp_den;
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

static const u8 *find_glyph(const u8 *tbl_base, u32 gcnt, u8 ch)
{
    for (u32 i = 0u; i < gcnt; ++i) {
        const u8 *g = tbl_base + i * 8u;
        if (g[0] == ch) return g;
    }
    return 0;
}

static void render_exif(u8 *yb, u32 width, u32 height, u32 pitch_y,
                        const u8 *exif_tbl, const char *str, u32 slen,
                        u32 ori, u32 frame_mode, u32 maintain)
{
    if (!slen || !exif_tbl) return;
    if (rd_u32(exif_tbl) != EXIF_MAGIC) return;
    u32 gh = rd_u32(exif_tbl + 4u);
    u32 gcnt = rd_u32(exif_tbl + 8u);
    if (!gh || !gcnt || gcnt > 64u) return;

    const u8 *tbl_base = exif_tbl + 12u;
    const u8 *bm_base = tbl_base + gcnt * 8u;

    u32 total_w = 0u;
    for (u32 i = 0u; i < slen; ++i) {
        const u8 *g = find_glyph(tbl_base, gcnt, (u8)str[i]);
        if (g) total_w += g[1];
    }
    if (!total_w) return;

    u32 long_side = (width >= height) ? width : height;
    u32 es = (long_side >= 3200u) ? 2u : 1u;
    u32 edw = (total_w * es) >> 1;
    u32 edh = (gh * es) >> 1;
    u32 ebox_w = ori ? edh : edw;
    u32 ebox_h = ori ? edw : edh;
    u32 ex0 = 0u, ey0 = 0u;
    if (!compute_origin(width, height, ebox_w, ebox_h, ori, 1u, frame_mode, &ex0, &ey0))
        return;

    u32 on_white = (frame_mode == 1u || frame_mode == 2u) ? 1u : 0u;
    u32 ink = on_white ? 38u : 244u;

    if (maintain)
        cache_rect(yb, 0, pitch_y, 0u, 1u, ex0, ey0, ebox_w, ebox_h, 0u);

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
            for (u32 gy = 0u; gy < gh; ++gy) {
                u32 v = (gy * es) >> 1;
                if (v >= edh) break;
                const u8 *row_ptr = gaddr + gy * row_bytes;
                for (u32 gx = 0u; gx < bw; ++gx) {
                    u32 byte = row_ptr[gx >> 2];
                    u32 lvl = (byte >> ((gx & 3u) * 2u)) & 3u;
                    if (!lvl) continue;
                    u32 u = ((cur_u + gx) * es) >> 1;
                    if (u >= edw) continue;
                    u32 x, y;
                    if (ori == ORIENT_CW) {
                        x = ex0 + v;
                        y = ey0 + edw - 1u - u;
                    } else if (ori == ORIENT_CCW) {
                        x = ex0 + edh - 1u - v;
                        y = ey0 + u;
                    } else {
                        x = ex0 + u;
                        y = ey0 + v;
                    }
                    u32 alpha;
                    if (on_white)
                        alpha = (lvl == 1u) ? 85u : ((lvl == 2u) ? 175u : 255u);
                    else
                        alpha = (lvl == 1u) ? 75u : ((lvl == 2u) ? 165u : 245u);
                    u8 *py = yb + y * pitch_y + x;
                    u32 yv = *py;
                    *py = (u8)((yv * (256u - alpha) + ink * alpha) >> 8);
                }
            }
        }
        cur_u += adv;
    }

    if (maintain)
        cache_rect(yb, 0, pitch_y, 0u, 1u, ex0, ey0, ebox_w, ebox_h, 1u);
}

ENTRY_ATTR u32 cam_watermark(const struct wm_call *c)
{
    if (!c || !c->cam_state || !c->atlas || !c->args || !c->ctx)
        return 0u;
    if (!c->cam_state[CS_WM_ENABLED])
        return 0u;
    u32 badge_id = c->cam_state[CS_ACTIVE_ID] & 0xFFu;
    if (badge_id >= BADGE_MAX_COUNT)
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
    if (width < 64u || height < 64u || !yb_addr || !cb_addr || pitch_y < width || pitch_c < c_span)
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
    if (ori != ORIENT_CCW && ori != ORIENT_CW) ori = ORIENT_LANDSCAPE;

    u32 frame_mode = c->cam_state[CS_FRAME];
    if (frame_mode > 2u) frame_mode = 0u;

    u32 count = rd_u32(c->atlas);
    u32 exif_off = rd_u32(c->atlas + 4u);

    render_badge((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt,
                 c->atlas, count, badge_id, ori, frame_mode, maintain);

    if (exif_off) {
        char exif_buf[EXIF_BUF_MAX];
        u32 slen = format_exif_text(exif_buf, c);
        if (slen) {
            render_exif((u8 *)yb_addr, width, height, pitch_y,
                        c->atlas + exif_off, exif_buf, slen, ori, frame_mode, maintain);
        }
    }
    return 1u;
}
