/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * Pose Guide live-view overlay (position-independent Thumb-2 payload).
 * Renders crisp dashed human-pose outlines directly onto the 720x480 RGBA8888
 * live-view image surface (IMAGE_SLOT = 0xC18200C0, y-down in memory) below
 * native UI overlays. Never touches JPEG or NEF output files.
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
#define POSE_MAX 6u

#define ORIENT_HORIZONTAL 0u
#define ORIENT_VERTICAL   1u

#define COLOR_WHITE  0xCCFFFFFFu
#define COLOR_SHADOW 0x80000000u

#define DASH_ON     7u
#define DASH_PERIOD 12u

/* Runtime call block passed by firmware hook wrapper */
struct pg_call {
    u32 *state;          /* pose_guide state block (+0 pose_id, +4 fd, +8 orient, +12.. history) */
    const u8 *templates; /* packed vector table built by host.pose_guide.pack_templates() */
    u32 *rgba_surface;   /* current IMAGE_SLOT RGBA8888 pointer (720x480, y-down) */
    u32 aspect_idx;      /* 0..6 matching aspect_profiles */
    u32 active;          /* 1 if photo live-view context is safe to draw, 0 to retire/erase */
    u32 width;           /* canvas width (720) */
    u32 height;          /* canvas height (480) */
};

/* Word offsets inside pose_guide state block (matching pose_guide_ui.py) */
enum {
    ST_POSE_ID    = 0,  /* +0:  0=OFF, 1..6 active pose */
    ST_FD         = 1,  /* +4:  settings fd */
    ST_ORIENT     = 2,  /* +8:  0=Horizontal, 1=Vertical */
    ST_LOCK       = 3,  /* +12: try-lock */
    ST_DRAWN      = 4,  /* +16: 1 if pixels currently owned */
    ST_LAST_IMG   = 5,  /* +20: last RGBA pointer written */
    ST_LAST_POSE  = 6,  /* +24: last pose_id */
    ST_LAST_ORI   = 7,  /* +28: last orient */
    ST_LAST_ASP   = 8,  /* +32: last aspect_idx */
    ST_LAST_W     = 9,  /* +36: last canvas width */
    ST_LAST_H     = 10, /* +40: last canvas height */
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

static void fit_square(s32 rx0, s32 ry0, s32 rx1, s32 ry1,
                       s32 *ox, s32 *oy, s32 *side)
{
    s32 rw = rx1 - rx0;
    s32 rh = ry1 - ry0;
    s32 s = (rw < rh) ? rw : rh;
    s = (s * 96) / 100;
    *ox = rx0 + (rw - s) / 2;
    *oy = ry0 + (rh - s) / 2;
    *side = s;
}

static void draw_dashed_seg(u32 *buf, s32 w, s32 h,
                            s32 x0, s32 y0, s32 x1, s32 y1, u32 pass_kind)
{
    s32 dx = x1 - x0;
    s32 adx = (dx < 0) ? -dx : dx;
    s32 sx = (x0 < x1) ? 1 : -1;
    s32 dy = y1 - y0;
    s32 ady = (dy < 0) ? -dy : dy;
    s32 sy = (y0 < y1) ? 1 : -1;
    s32 err = adx - ady;
    u32 dash = 0u;
    s32 x = x0, y = y0;
    for (;;) {
        if (dash < DASH_ON && x >= 0 && x < w) {
            if (pass_kind == 0u) {
                s32 sy1 = y + 1;
                if (sy1 >= 0 && sy1 < h)
                    buf[sy1 * w + x] = COLOR_SHADOW;
            } else if (pass_kind == 1u) {
                if (y >= 0 && y < h)
                    buf[y * w + x] = COLOR_WHITE;
            } else {
                if (y >= 0 && y < h) {
                    u32 cur = buf[y * w + x];
                    if (cur == COLOR_SHADOW || cur == COLOR_WHITE)
                        buf[y * w + x] = 0u;
                }
                s32 sy1 = y + 1;
                if (sy1 >= 0 && sy1 < h) {
                    u32 cur = buf[sy1 * w + x];
                    if (cur == COLOR_SHADOW || cur == COLOR_WHITE)
                        buf[sy1 * w + x] = 0u;
                }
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
}

static void render_pose_pass(u32 *buf, s32 w, s32 h, const u8 *tpl,
                             u32 pose_id, u32 orient, u32 aspect_idx, u32 pass_kind)
{
    if (pose_id < 1u || pose_id > POSE_MAX) return;
    if (rd_u16(tpl) != TABLE_MAGIC) return;
    u32 count = rd_u16(tpl + 2u);
    if (pose_id > count) return;
    u32 off = rd_u16(tpl + 4u + (pose_id - 1u) * 2u);
    const u8 *rec = tpl + off;
    u32 seg_count = rd_u16(rec);
    const u8 *coords = rec + 4u;

    s32 rx0, ry0, rx1, ry1, ox, oy, side;
    active_rect(aspect_idx, (u32)w, (u32)h, &rx0, &ry0, &rx1, &ry1);
    fit_square(rx0, ry0, rx1, ry1, &ox, &oy, &side);
    if (side < 16) return;

    for (u32 i = 0u; i < seg_count; ++i) {
        const u8 *s = coords + i * 8u;
        s32 nx0 = (s32)rd_u16(s + 0u);
        s32 ny0 = (s32)rd_u16(s + 2u);
        s32 nx1 = (s32)rd_u16(s + 4u);
        s32 ny1 = (s32)rd_u16(s + 6u);
        s32 r0x, r0y, r1x, r1y;
        if (orient == ORIENT_VERTICAL) {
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
        draw_dashed_seg(buf, w, h, px0, py0, px1, py1, pass_kind);
    }
}

static void erase_last(u32 *st, const u8 *tpl, u32 *cur_img)
{
    if (!st[ST_DRAWN]) return;
    u32 *last_img = (u32 *)st[ST_LAST_IMG];
    /* Never dereference a previous surface pointer that is no longer current. */
    if (last_img && last_img == cur_img) {
        u32 lw = st[ST_LAST_W];
        u32 lh = st[ST_LAST_H];
        if (lw >= 64u && lh >= 64u && lw <= CANVAS_W && lh <= CANVAS_H) {
            render_pose_pass(cur_img, (s32)lw, (s32)lh, tpl,
                             st[ST_LAST_POSE], st[ST_LAST_ORI], st[ST_LAST_ASP], 2u);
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
    u32 orient = st[ST_ORIENT] ? ORIENT_VERTICAL : ORIENT_HORIZONTAL;
    u32 asp = (c->aspect_idx < 7u) ? c->aspect_idx : 0u;

    /* Check pointer validity: live-view RGBA surface in Z30 sits at 0xDxxxxxxx (tests pass any non-null). */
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

    if (st[ST_DRAWN]) {
        if ((u32 *)st[ST_LAST_IMG] != img ||
            st[ST_LAST_POSE] != pose ||
            st[ST_LAST_ORI] != orient ||
            st[ST_LAST_ASP] != asp ||
            st[ST_LAST_W] != w ||
            st[ST_LAST_H] != h) {
            erase_last(st, c->templates, img);
        }
    }

    render_pose_pass(img, (s32)w, (s32)h, c->templates, pose, orient, asp, 0u);
    render_pose_pass(img, (s32)w, (s32)h, c->templates, pose, orient, asp, 1u);

    st[ST_LAST_IMG] = (u32)img;
    st[ST_LAST_POSE] = pose;
    st[ST_LAST_ORI] = orient;
    st[ST_LAST_ASP] = asp;
    st[ST_LAST_W] = w;
    st[ST_LAST_H] = h;
    st[ST_DRAWN] = 1u;
    DSB_SY();
    return 1u;
}
