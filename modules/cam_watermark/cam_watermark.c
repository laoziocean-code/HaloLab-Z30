/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * Film-camera brand badge & model watermark rendered onto the main JPEG Y/C
 * planes via plan.jpeg_encode_post_hooks at any of 8 selectable anchor
 * positions (4 corners + 4 edge midpoints), matching date_stamp's verified
 * EXIF portrait rotation map.
 * Pixel contract matches z30_extensions.host.cam_watermark.apply_frame.
 */

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

struct wm_call {
    const u32 *args;    /* stock encode argument block; args[0] = image descriptor */
    const u8 *ctx;      /* capture context (r4) */
    u32 site;           /* return address of the encode call (site + 5) */
    u32 *cam_state;     /* camera_profile state block */
    const u8 *atlas;    /* RLE badge atlas (cam_watermark_atlas.py) */
};

/* Offsets inside camera_profile state block (matches camera_profile_ui.py). */
enum {
    CS_ACTIVE_ID = 0,   /* +0:   active_id (0..17, 0xFF = none) */
    CS_WM_ENABLED = 6,  /* +24:  1 = enabled, 0 = off */
    CS_WM_POS = 8,      /* +32:  0=BL, 1=BC, 2=BR, 3=TL, 4=TC, 5=TR, 6=ML, 7=MR */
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
#define POS_COUNT        8u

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

#ifdef HOST_TEST
#define CACHE_CLEAN_INVALIDATE(p, n) do { (void)(p); (void)(n); } while (0)
#define CACHE_CLEAN(p, n) do { (void)(p); (void)(n); } while (0)
#define ENTRY_ATTR
#else
#define CACHE_CLEAN_INVALIDATE ((void (*)(void *, u32))0x10204B7Du)
#define CACHE_CLEAN            ((void (*)(void *, u32))0x10204B0Du)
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

static void compute_origin(u32 width, u32 height, u32 box_w, u32 box_h,
                           u32 ori, u32 pos, u32 frame_mode, int *out_x0, int *out_y0)
{
    static const u8 k_hx[POS_COUNT] = { 0, 1, 2, 0, 1, 2, 0, 2 };
    static const u8 k_vy[POS_COUNT] = { 2, 2, 2, 0, 0, 0, 1, 1 };
    if (pos >= POS_COUNT) pos = 0u;
    u32 hx = k_hx[pos];
    u32 vy = k_vy[pos];
    int mx = (int)(width / MARGIN_X_DIVISOR);
    int my = (int)(height / MARGIN_Y_DIVISOR);
    int w = (int)width, h = (int)height;
    int bw = (int)box_w, bh = (int)box_h;
    int x0, y0;

    if ((frame_mode == 1u || frame_mode == 2u) && vy == 2u) {
        u32 short_s = (width < height) ? width : height;
        int bot = (int)((frame_mode == 1u ? (short_s / 10u) : (short_s / 8u)) & ~1u);
        if (ori == ORIENT_CCW) {
            x0 = w - bot + (bot - bw) / 2;
            y0 = (hx == 0u) ? my : (hx == 1u) ? ((h - bh) / 2) : (h - my - bh);
        } else if (ori == ORIENT_CW) {
            x0 = (bot - bw) / 2;
            y0 = (hx == 0u) ? (h - my - bh) : (hx == 1u) ? ((h - bh) / 2) : my;
        } else {
            x0 = (hx == 0u) ? mx : (hx == 1u) ? ((w - bw) / 2) : (w - mx - bw);
            y0 = h - bot + (bot - bh) / 2;
        }
        *out_x0 = x0 & ~1;
        *out_y0 = y0 & ~1;
        return;
    }

    if (ori == ORIENT_CCW) {
        x0 = (vy == 0u) ? (w - mx - bw) : (vy == 1u) ? ((w - bw) / 2) : mx;
        y0 = (hx == 0u) ? my : (hx == 1u) ? ((h - bh) / 2) : (h - my - bh);
    } else if (ori == ORIENT_CW) {
        x0 = (vy == 0u) ? mx : (vy == 1u) ? ((w - bw) / 2) : (w - mx - bw);
        y0 = (hx == 0u) ? (h - my - bh) : (hx == 1u) ? ((h - bh) / 2) : my;
    } else {
        x0 = (hx == 0u) ? mx : (hx == 1u) ? ((w - bw) / 2) : (w - mx - bw);
        y0 = (vy == 0u) ? my : (vy == 1u) ? ((h - bh) / 2) : (h - my - bh);
    }
    *out_x0 = x0 & ~1;
    *out_y0 = y0 & ~1;
}

static void render_badge(u8 *yb, u8 *cb_plane, u32 width, u32 height,
                         u32 pitch_y, u32 pitch_c, u32 fmt,
                         const u8 *atlas, u32 badge_id, u32 ori, u32 pos, u32 frame_mode, u32 maintain)
{
    static const u8 k_vy_r[POS_COUNT] = { 2, 2, 2, 0, 0, 0, 1, 1 };
    u32 count = rd_u32(atlas);
    if (badge_id >= count) return;
    u32 long_side = (width >= height) ? width : height;
    u32 step;
    if (long_side >= 3600u) step = 1u;
    else if (long_side >= 1800u) step = 2u;
    else return;

    const u8 *ent = atlas + 4u + badge_id * 16u;
    u32 w = rd_u16(ent + 0);
    u32 h = rd_u16(ent + 2);
    u8 ay = ent[4], acb = ent[5], acr = ent[6];
    u8 ty = ent[8], tcb = ent[9], tcr = ent[10];
    u32 off = rd_u32(ent + 12);
    u32 on_white = ((frame_mode == 1u || frame_mode == 2u) && k_vy_r[pos < POS_COUNT ? pos : 0u] == 2u) ? 1u : 0u;
    if (on_white) {
        ty = 38u; tcb = 128u; tcr = 128u;
    }

    u32 dw = w / step;
    u32 dh = h / step;
    if (ori != ORIENT_CCW && ori != ORIENT_CW) ori = ORIENT_LANDSCAPE;
    u32 box_w = ori ? dh : dw;
    u32 box_h = ori ? dw : dh;

    int x0, y0;
    compute_origin(width, height, box_w, box_h, ori, pos, frame_mode, &x0, &y0);
    if (x0 < 0 || y0 < 0 || (u32)x0 + box_w > width || (u32)y0 + box_h > height) return;

    u32 ux0 = (u32)x0, uy0 = (u32)y0;
    u32 c_span = (box_w + 1u) & ~1u;
    if (maintain) {
        for (u32 r = 0u; r < box_h; ++r) {
            CACHE_CLEAN_INVALIDATE(yb + (uy0 + r) * pitch_y + ux0, box_w);
        }
        u32 cy_start = (fmt == 2u) ? (uy0 >> 1) : uy0;
        u32 cy_end = (fmt == 2u) ? ((uy0 + box_h + 1u) >> 1) : (uy0 + box_h);
        for (u32 r = cy_start; r < cy_end; ++r) {
            CACHE_CLEAN_INVALIDATE(cb_plane + r * pitch_c + ux0, c_span);
        }
    }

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

    if (maintain) {
        for (u32 r = 0u; r < box_h; ++r) {
            CACHE_CLEAN(yb + (uy0 + r) * pitch_y + ux0, box_w);
        }
        u32 cy_start = (fmt == 2u) ? (uy0 >> 1) : uy0;
        u32 cy_end = (fmt == 2u) ? ((uy0 + box_h + 1u) >> 1) : (uy0 + box_h);
        for (u32 r = cy_start; r < cy_end; ++r) {
            CACHE_CLEAN(cb_plane + r * pitch_c + ux0, c_span);
        }
    }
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
    u32 pos = c->cam_state[CS_WM_POS];
    if (pos >= POS_COUNT) pos = 0u;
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

    u32 frame_mode = c->cam_state[CS_FRAME];
    if (frame_mode > 2u) frame_mode = 0u;
    render_badge((u8 *)yb_addr, (u8 *)cb_addr, width, height, pitch_y, pitch_c, fmt,
                 c->atlas, badge_id, ori, pos, frame_mode, maintain);
    return 1u;
}
