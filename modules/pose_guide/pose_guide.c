/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * Pose Guide live-view overlay (position-independent Thumb-2 payload).
 * Renders smooth, crisp dashed human-pose outlines directly onto the 720x480
 * RGBA8888 live-view image surface (IMAGE_SLOT = 0xC18200C0, y-down in memory)
 * below native UI overlays. Supports Auto gravity-sensor orientation (via
 * POSE_BYTE = 0xC1D413A8 with debounce hysteresis), CCW/CW vertical rotation,
 * and aspect-profile letterboxing. Never touches JPEG or NEF output files.
 *
 * Pixel contract matches z30_extensions.host.pose_guide.draw_pose.
 */

typedef unsigned int u32;
typedef int s32;
typedef unsigned short u16;
typedef unsigned char u8;

#define CANVAS_W 720u
#define CANVAS_H 480u
#define COORD_MAX 1000
#define TABLE_MAGIC 0x5047u
#define POSE_MAX 30u

#define ORIENT_AUTO       0u
#define ORIENT_HORIZONTAL 1u
#define ORIENT_VERTICAL   2u

#define RENDER_HORIZ 0u
#define RENDER_CCW   1u
#define RENDER_CW    2u

/* Little-endian RGBA8888 (0xAABBGGRR in u32 -> [R, G, B, A] in memory) for Z30 IMAGE_SLOT */
#define COLOR_WHITE  0xD8FFFFFFu
#define COLOR_GOLD   0xE066D1FFu /* #FFD166 warm gold */
#define COLOR_CYAN   0xE0D8E828u /* #28E8D8 bright cyan */
#define COLOR_RED    0xD85252FFu /* #FF5252 night red */
#define COLOR_SHADOW 0x66000000u

#define STYLE_MASK       0xFFu
#define STYLE_SCALE_MAX  12u

static inline u32 color_for_idx(u32 idx)
{
    switch (idx & 3u) {
    case 1u:  return COLOR_GOLD;
    case 2u:  return COLOR_CYAN;
    case 3u:  return COLOR_RED;
    default:  return COLOR_WHITE;
    }
}

static inline u32 scale_pct_for_idx(u32 idx)
{
    /* Backward-compatible mapping: 0=100%, 1=115%, 2=85%, 3..12=remaining 70%..130% (5% steps). */
    static const u8 PCTS[13] = {
        100u, 115u, 85u,
        70u, 75u, 80u, 90u, 95u, 105u, 110u, 120u, 125u, 130u
    };
    return (idx <= STYLE_SCALE_MAX) ? (u32)PCTS[idx] : 100u;
}

#define DASH_ON     12u
#define DASH_PERIOD 20u

#define DEBOUNCE_FRAMES 6u

/* Runtime call block passed by firmware hook wrapper */
struct pg_call {
    u32 *state;          /* pose_guide state block (+0 pose_id, +4 fd, +8 orient, +12.. history) */
    const u8 *templates; /* packed vector table built by host.pose_guide.pack_templates() */
    u32 *rgba_surface;   /* current IMAGE_SLOT RGBA8888 pointer (720x480, y-down) */
    u32 aspect_idx;      /* 0..6 matching aspect_profiles */
    u32 active;          /* 1 if photo live-view context is safe to draw, 0 to retire/erase */
    u32 width;           /* canvas width (720) */
    u32 height;          /* canvas height (480) */
    u32 sensor_pose;     /* live gravity orientation byte (0xC1D413A8: 0 level, 1/2 upright, 3 inv) */
};

/* Word offsets inside pose_guide state block (matching pose_guide_ui.py, 64 bytes) */
enum {
    ST_POSE_ID    = 0,  /* +0:  0=OFF, 1..30 active pose */
    ST_FD         = 1,  /* +4:  settings fd */
    ST_ORIENT     = 2,  /* +8:  style flags (bit0=mirror, bits1..2=color 0..3, bits3..4=scale 0..2) */
    ST_LOCK       = 3,  /* +12: try-lock */
    ST_DRAWN      = 4,  /* +16: 1 if pixels currently owned */
    ST_LAST_IMG   = 5,  /* +20: last RGBA pointer written */
    ST_LAST_POSE  = 6,  /* +24: last pose_id */
    ST_LAST_ORI   = 7,  /* +28: last effective render orient (0=H, 1=CCW, 2=CW) */
    ST_LAST_ASP   = 8,  /* +32: last aspect_idx */
    ST_LAST_W     = 9,  /* +36: last canvas width */
    ST_LAST_H     = 10, /* +40: last canvas height */
    ST_CAND_ORI   = 11, /* +44: pending sensor orientation candidate */
    ST_CAND_CNT   = 12, /* +48: consecutive frames matching candidate */
    ST_CUR_ORI    = 13, /* +52: debounced effective render orientation */
    ST_LAST_STYLE = 14, /* +56: last rendered style flags (used for zero-ghost erase) */
};

#ifdef HOST_TEST
#define DSB_SY() do {} while (0)
#define ENTRY_ATTR __attribute__((section(".text.entry")))
#else
#define DSB_SY() __asm__ volatile ("dsb sy" ::: "memory")
#define ENTRY_ATTR __attribute__((section(".text.entry")))
#endif

static inline u16 rd_u16(const u8 *p)
{
    return (u16)((u16)p[0] | ((u16)p[1] << 8));
}

static void active_rect(u32 aspect_idx, u32 cw, u32 ch,
                        s32 *rx0, s32 *ry0, s32 *rx1, s32 *ry1)
{
    static const u16 P[7] = { 3u, 4u, 5u, 2u, 235u, 239u, 65u };
    static const u16 Q[7] = { 2u, 3u, 4u, 1u, 100u, 100u, 24u };
    if (aspect_idx >= 7u) aspect_idx = 0u;
    u32 p = P[aspect_idx];
    u32 q = Q[aspect_idx];
    u32 rw, rh;
    if (cw * q >= ch * p) {
        rw = (ch * p) / q;
        rh = ch;
    } else {
        rw = cw;
        rh = (cw * q) / p;
    }
    rw &= ~1u;
    rh &= ~1u;
    s32 x0 = (s32)(((cw - rw) >> 1) & ~1u);
    s32 y0 = (s32)(((ch - rh) >> 1) & ~1u);
    *rx0 = x0;
    *ry0 = y0;
    *rx1 = x0 + (s32)rw;
    *ry1 = y0 + (s32)rh;
}

static void fit_pose_box(s32 rx0, s32 ry0, s32 rx1, s32 ry1, u32 render_ori, u32 scale_idx,
                         s32 *ox, s32 *oy, s32 *side)
{
    s32 rw = rx1 - rx0;
    s32 rh = ry1 - ry0;
    s32 pct = (s32)scale_pct_for_idx(scale_idx);
    if (render_ori == RENDER_HORIZ) {
        s32 s = (rw < rh) ? rw : rh;
        s = (s * 96) / 100;
        s = (s * pct) / 100;
        *ox = rx0 + (rw - s) / 2;
        *oy = ry0 + (rh - s) / 2;
        *side = s;
        return;
    }
    /* Vertical CCW/CW: taller leg-lengthening framing with feet flush near bottom edge. */
    s32 s_max_w = (rw * 92) / 100;
    s32 s_max_h = (rh * 112) / 100;
    s32 s = (s_max_w < s_max_h) ? s_max_w : s_max_h;
    s = (s * pct) / 100;
    s32 pad_bot = (rw * 3) / 100;
    *oy = ry0 + (rh - s) / 2;
    if (render_ori == RENDER_CCW) {
        *ox = rx0 + pad_bot;
    } else {
        *ox = rx1 - s - pad_bot;
    }
    *side = s;
}

static inline void put_px(u32 *buf, s32 w, s32 h, s32 x, s32 y, u32 active_color, u32 pass_kind)
{
    if (x < 0 || y < 0 || x >= w || y >= h) return;
    u32 *p = &buf[y * w + x];
    if (pass_kind == 2u) {
        u32 cur = *p;
        if (cur == COLOR_SHADOW || cur == active_color) *p = 0u;
    } else if (pass_kind == 0u) {
        *p = COLOR_SHADOW;
    } else {
        *p = active_color;
    }
}

static void draw_dashed_seg(u32 *buf, s32 w, s32 h,
                            s32 x0, s32 y0, s32 x1, s32 y1,
                            u32 dash_in, u32 *dash_out, u32 active_color, u32 pass_kind)
{
    s32 dx = x1 - x0;
    s32 adx = (dx < 0) ? -dx : dx;
    s32 sx = (x0 < x1) ? 1 : -1;
    s32 dy = y1 - y0;
    s32 ady = (dy < 0) ? -dy : dy;
    s32 sy = (y0 < y1) ? 1 : -1;
    s32 err = adx - ady;
    u32 dash = dash_in;
    s32 x = x0, y = y0;
    u32 horiz = (adx >= ady) ? 1u : 0u;

    for (;;) {
        if (dash < DASH_ON) {
            if (pass_kind == 0u) {
                /* Soft 1px backing shifted slightly down-right for visibility on bright walls */
                put_px(buf, w, h, x, y + 1, active_color, 0u);
                put_px(buf, w, h, x + 1, y + 1, active_color, 0u);
            } else if (pass_kind == 1u) {
                /* Smooth 2px-thick styled stroke */
                put_px(buf, w, h, x, y, active_color, 1u);
                if (horiz)
                    put_px(buf, w, h, x, y + 1, active_color, 1u);
                else
                    put_px(buf, w, h, x + 1, y, active_color, 1u);
            } else {
                put_px(buf, w, h, x, y, active_color, 2u);
                put_px(buf, w, h, x + 1, y, active_color, 2u);
                put_px(buf, w, h, x, y + 1, active_color, 2u);
                put_px(buf, w, h, x + 1, y + 1, active_color, 2u);
            }
        }
        if (x == x1 && y == y1)
            break;
        s32 e2 = err * 2;
        if (e2 > -ady) {
            err -= ady;
            x += sx;
        }
        if (e2 < adx) {
            err += adx;
            y += sy;
        }
        dash++;
        if (dash >= DASH_PERIOD) dash = 0u;
    }
    *dash_out = dash;
}

static void render_pose_pass(u32 *buf, s32 w, s32 h, const u8 *tpl,
                             u32 pose_id, u32 render_ori, u32 aspect_idx,
                             u32 style_flags, u32 pass_kind)
{
    if (pose_id < 1u || pose_id > POSE_MAX) return;
    if (rd_u16(tpl) != TABLE_MAGIC) return;
    u32 count = rd_u16(tpl + 2u);
    if (pose_id > count) return;
    u32 off = rd_u16(tpl + 4u + (pose_id - 1u) * 2u);
    const u8 *rec = tpl + off;
    u32 seg_count = rd_u16(rec);
    const u8 *coords = rec + 4u;

    u32 mirror = style_flags & 1u;
    u32 color = color_for_idx((style_flags >> 1) & 3u);
    u32 scale_idx = (style_flags >> 3) & 0x1Fu;
    if (scale_idx > STYLE_SCALE_MAX) scale_idx = 0u;

    s32 rx0, ry0, rx1, ry1, ox, oy, side;
    active_rect(aspect_idx, (u32)w, (u32)h, &rx0, &ry0, &rx1, &ry1);
    fit_pose_box(rx0, ry0, rx1, ry1, render_ori, scale_idx, &ox, &oy, &side);
    if (side < 16) return;

    u32 dash = 0u;
    s32 prev_px1 = -99999, prev_py1 = -99999;

    for (u32 i = 0u; i < seg_count; ++i) {
        const u8 *s = coords + i * 8u;
        s32 nx0 = (s32)rd_u16(s + 0u);
        s32 ny0 = (s32)rd_u16(s + 2u);
        s32 nx1 = (s32)rd_u16(s + 4u);
        s32 ny1 = (s32)rd_u16(s + 6u);
        if (mirror) {
            nx0 = COORD_MAX - nx0;
            nx1 = COORD_MAX - nx1;
        }
        s32 r0x, r0y, r1x, r1y;
        if (render_ori == RENDER_CCW) {
            r0x = COORD_MAX - ny0; r0y = nx0;
            r1x = COORD_MAX - ny1; r1y = nx1;
        } else if (render_ori == RENDER_CW) {
            r0x = ny0; r0y = COORD_MAX - nx0;
            r1x = ny1; r1y = COORD_MAX - nx1;
        } else {
            r0x = nx0; r0y = ny0;
            r1x = nx1; r1y = ny1;
        }
        s32 px0 = ox + (r0x * side) / COORD_MAX;
        s32 py0 = oy + (r0y * side) / COORD_MAX;
        s32 px1 = ox + (r1x * side) / COORD_MAX;
        s32 py1 = oy + (r1y * side) / COORD_MAX;
        /* Keep continuous dash phase along connected polylines/curves! */
        if (px0 != prev_px1 || py0 != prev_py1) {
            dash = 0u;
        }
        draw_dashed_seg(buf, w, h, px0, py0, px1, py1, dash, &dash, color, pass_kind);
        prev_px1 = px1;
        prev_py1 = py1;
    }
}

static u32 resolve_render_ori(u32 *st, u32 orient_mode, u32 sensor_pose)
{
    u32 raw = RENDER_HORIZ;
    u32 sp = sensor_pose & 3u;
    if (orient_mode == ORIENT_HORIZONTAL) {
        st[ST_CUR_ORI] = RENDER_HORIZ;
        st[ST_CAND_ORI] = RENDER_HORIZ;
        st[ST_CAND_CNT] = 0u;
        return RENDER_HORIZ;
    }
    if (orient_mode == ORIENT_VERTICAL) {
        u32 v = (sp == 2u) ? RENDER_CW : RENDER_CCW;
        st[ST_CUR_ORI] = v;
        st[ST_CAND_ORI] = v;
        st[ST_CAND_CNT] = 0u;
        return v;
    }
    /* ORIENT_AUTO: map Z30 POSE_BYTE (0 level, 1/2 upright, 3 inverted) with debounce. */
    if (sp == 1u) raw = RENDER_CCW;
    else if (sp == 2u) raw = RENDER_CW;
    else raw = RENDER_HORIZ;

    if (!st[ST_DRAWN]) {
        /* First frame: snap immediately to live orientation. */
        st[ST_CUR_ORI] = raw;
        st[ST_CAND_ORI] = raw;
        st[ST_CAND_CNT] = 0u;
        return raw;
    }
    if (raw == st[ST_CUR_ORI]) {
        st[ST_CAND_ORI] = raw;
        st[ST_CAND_CNT] = 0u;
        return st[ST_CUR_ORI];
    }
    if (raw == st[ST_CAND_ORI]) {
        u32 cnt = st[ST_CAND_CNT] + 1u;
        if (cnt >= DEBOUNCE_FRAMES) {
            st[ST_CUR_ORI] = raw;
            st[ST_CAND_CNT] = 0u;
        } else {
            st[ST_CAND_CNT] = cnt;
        }
    } else {
        st[ST_CAND_ORI] = raw;
        st[ST_CAND_CNT] = 1u;
    }
    return st[ST_CUR_ORI];
}

static void erase_last(u32 *st, const u8 *tpl, u32 *cur_img)
{
    if (!st[ST_DRAWN]) return;
    u32 *last_img = (u32 *)st[ST_LAST_IMG];
    if (last_img && last_img == cur_img) {
        u32 lw = st[ST_LAST_W];
        u32 lh = st[ST_LAST_H];
        if (lw >= 64u && lh >= 64u && lw <= CANVAS_W && lh <= CANVAS_H) {
            /* Strictly erase using the PREVIOUS frame's ST_LAST_STYLE (old color + mirror + scale). */
            render_pose_pass(cur_img, (s32)lw, (s32)lh, tpl,
                             st[ST_LAST_POSE], st[ST_LAST_ORI], st[ST_LAST_ASP],
                             st[ST_LAST_STYLE], 2u);
        }
    }
    st[ST_DRAWN] = 0u;
    DSB_SY();
}

ENTRY_ATTR u32 pose_guide_render(const struct pg_call *c)
{
    if (!c || !c->state || !c->templates)
        return 0u;
    u32 *st = c->state;
    u32 *img = c->rgba_surface;
    u32 w = c->width ? c->width : CANVAS_W;
    u32 h = c->height ? c->height : CANVAS_H;
    u32 pose = st[ST_POSE_ID];
    u32 style = st[ST_ORIENT] & STYLE_MASK;
    if (((style >> 3) & 0x1Fu) > STYLE_SCALE_MAX) style &= ~(0x1Fu << 3);
    /* Always force automatic gravity-sensor orientation (no manual switch needed). */
    u32 orient_mode = ORIENT_AUTO;
    u32 asp = (c->aspect_idx < 7u) ? c->aspect_idx : 0u;

#ifndef HOST_TEST
    if (!img || ((u32)img >> 28) != 0xDu) {
        st[ST_DRAWN] = 0u;
        return 0u;
    }
#else
    if (!img) {
        st[ST_DRAWN] = 0u;
        return 0u;
    }
#endif

    if (!c->active || pose < 1u || pose > POSE_MAX || w < 64u || h < 64u || w > CANVAS_W || h > CANVAS_H) {
        erase_last(st, c->templates, img);
        return 0u;
    }

    u32 render_ori = resolve_render_ori(st, orient_mode, c->sensor_pose);

    if (st[ST_DRAWN]) {
        if ((u32 *)st[ST_LAST_IMG] != img ||
            st[ST_LAST_POSE] != pose ||
            st[ST_LAST_ORI] != render_ori ||
            st[ST_LAST_ASP] != asp ||
            st[ST_LAST_W] != w ||
            st[ST_LAST_H] != h ||
            st[ST_LAST_STYLE] != style) {
            erase_last(st, c->templates, img);
        }
    }

    render_pose_pass(img, (s32)w, (s32)h, c->templates, pose, render_ori, asp, style, 0u);
    render_pose_pass(img, (s32)w, (s32)h, c->templates, pose, render_ori, asp, style, 1u);

    st[ST_LAST_IMG] = (u32)img;
    st[ST_LAST_POSE] = pose;
    st[ST_LAST_ORI] = render_ori;
    st[ST_LAST_ASP] = asp;
    st[ST_LAST_W] = w;
    st[ST_LAST_H] = h;
    st[ST_LAST_STYLE] = style;
    st[ST_DRAWN] = 1u;
    DSB_SY();
    return 1u;
}
