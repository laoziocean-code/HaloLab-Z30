/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * Virtual Film Camera Profile Manager v3 (position-independent Thumb-2 payload).
 * 5 customizable user slots (IDs 0..4, renamable via Z30/CAM_NAMES.TXT) +
 * 6 Nikon Imaging Cloud (.NP3) presets (IDs 5..10, also renamable) +
 * 7 curated Virtual Film Camera presets (IDs 11..17).
 *
 * Coordinates Photo LUT <-> Cloud Color NP3 (mutually exclusive), Skin Soften,
 * Soft Focus, Halation, Film Grain, Aspect Ratio, Film Finish (Vignette / Light
 * Leak / White Frame), Date Stamp, and Shutter Sound (+ volume) in a single
 * transactional WL.CFG batch write with full RAM rollback on failure.
 */

typedef unsigned int u32;
typedef unsigned char u8;

/* WL.CFG tags (little-endian). */
#define TAG_CAM     0x31504357u /* WCP1: active + Custom 1 + watermark */
#define TAG_CAM2    0x32504357u /* WCP2: Custom 2 + Custom 3 */
#define TAG_CAM3    0x33504357u /* WCP3: Custom 4 + Custom 5 */
#define TAG_PLUT    0x324C5057u /* WPL2 */
#define TAG_NP3     0x31504E57u /* WNP1 */
#define TAG_HAL     0x31474C57u /* WLG1 */
#define TAG_SOFT    0x314D5357u /* WSM1 */
#define TAG_SKIN    0x314B4C57u /* WLK1 */
#define TAG_GRAIN   0x31464C57u /* WLF1 */
#define TAG_ASPECT  0x32414C57u /* WLA2 */
#define TAG_STAMP   0x31544457u /* WDT1 */
#define TAG_SOUND   0x31534C57u /* WLS1 */

#define SCHEMA_VERSION         3u
#define CUSTOM_COUNT           5u
#define CLOUD_COUNT            6u
#define RENAMABLE_COUNT        (CUSTOM_COUNT + CLOUD_COUNT) /* 11 */
#define PRESET_START           CUSTOM_COUNT
#define PROFILE_NONE           0xFFu
#define FLAG_MODIFIED          (1u << 8)
#define CALL_FLAG_STRICT_SOUND  1u
#define CALL_FLAG_QUIET_PREVIEW 2u

#define CUSTOM_NAME_MAX_LEN    16u
#define CUSTOM_NAME_STRIDE     20u

enum {
    CP_OP_APPLY = 0,
    CP_OP_CAPTURE_CUSTOM = 1,
    CP_OP_CHECK_MODIFIED = 2,
    CP_OP_PARSE_NAMES = 3,
};

enum {
    CP_OK = 1,
    CP_OK_SOUND_SKIPPED = 2,
    CP_ERR_ARG = 3,
    CP_ERR_SOUND_BUSY = 4,
    CP_ERR_SOUND_LOAD = 5,
    CP_ERR_SAVE = 6,
};

/* u32 word offsets inside camera_profile state block (matches camera_profile_ui.py). */
enum {
    CS_ACTIVE_ID = 0,     /* +0:   active_id | FLAG_MODIFIED | (SCHEMA_VERSION << 16) */
    CS_FD = 1,            /* +4:   reserved */
    CS_RESERVED0 = 2,     /* +8:   reserved */
    CS_RESERVED1 = 3,     /* +12:  reserved */
    CS_STATUS = 4,        /* +16:  last CP_* result */
    CS_APPLIED = 5,       /* +20:  successful apply count */
    CS_WM_ENABLED = 6,    /* +24:  brand watermark 0/1 (read by cam_watermark.c) */
    CS_WM_W3 = 7,         /* +28:  raw WCP1 w3 word (en | valid | pos<<2) */
    CS_WM_POS = 8,        /* +32:  brand watermark position 0..7 (read by cam_watermark.c) */
    CS_CUSTOM_WORDS = 9,  /* +36:  5 x (w1, w2) = 10 words (+36..+75) */
    CS_NAMES_BUF = 19,    /* +76:  char names[11][20] = 220 bytes (+76..+295) */
    CS_VIGNETTE = 74,     /* +296: 0=OFF, 1=Low, 2=Mid, 3=High (read by film_finish.c) */
    CS_LEAK = 75,         /* +300: 0=OFF, 1=Subtle, 2=Warm, 3=Random (read by film_finish.c) */
    CS_FRAME = 76,        /* +304: 0=OFF, 1=Bar, 2=Polaroid (read by film_finish.c & cam_watermark.c) */
};

struct cp_preset {
    u32 w1;
    u32 w2;
};

struct cp_batch_entry {
    u32 tag;
    u32 w0;
    u32 w1;
    u32 w2;
    u32 w3;
};

/* Optional module descriptors (base=0 disables a module cleanly). */
struct cp_env {
    u32 preset_count;
    const struct cp_preset *presets;
    u32 (*cfg_write_batch)(const struct cp_batch_entry *entries, u32 count);
    void (*plut_preview)(u32 *plut_state, u32 slot, u32 flags);
    u32 (*sound_load)(u32 idx);

    u32 *cam_state;

    u32 *plut_state;     /* +0 slot, +64 strength */
    u32 plut_str_word;   /* 16 (=64/4) */

    u32 *hal_state;      /* +0 strength */

    u32 *grain_state;    /* +0 style, +8 strength_code, +64 nef */
    u32 grain_str_word;  /* 2 (=8/4) */
    u32 grain_nef_word;  /* 16 (=64/4) */

    u32 *stamp_state;    /* +0 mode, +8 style (color | GLOW_FLAG) */
    u32 stamp_style_word;/* 2 (=8/4) */

    u32 *sound_state;    /* shutter_sound state base */
    u32 sound_busy_word;
    u32 sound_en_word;
    u32 sound_sel_word;
    u32 sound_vol_word;

    u32 write_sound_cfg; /* 1 when safe to write WLS1 */

    u32 *soft_state;     /* +0 style, +8 level */
    u32 soft_level_word; /* 2 (=8/4) */

    /* v3 additions: Cloud Color NP3 (mutually exclusive with plut), Skin Soften, Aspect Ratio */
    u32 *np3_state;      /* +0 slot */
    void (*np3_preview)(u32 *np3_state, u32 slot, u32 flags);
    u32 *skin_state;     /* +0 level (0..3) */
    u32 *aspect_state;   /* +0 profile (0..6), +8 prior area */
    u32 (*aspect_select)(u32 profile);
};

struct cp_call {
    const struct cp_env *env;
    u32 op;
    u32 profile_id;
    u32 flags;
};

struct cp_snapshot {
    u32 cam_ctrl;
    u32 plut_slot, plut_str;
    u32 np3_slot;
    u32 hal_str;
    u32 soft_style, soft_level;
    u32 skin_level;
    u32 aspect_idx;
    u32 grain_style, grain_str, grain_nef;
    u32 vig, leak, frame;
    u32 stamp_mode, stamp_style;
    u32 sound_en, sound_sel, sound_vol;
};

struct cp_fields {
    u32 lut_slot, lut_strength;
    u32 np3_slot;
    u32 skin_level;
    u32 aspect_idx;
    u32 halation;
    u32 soft_style, soft_level;
    u32 grain_style, grain_strength_code, grain_nef;
    u32 vignette, leak_mode, frame_mode;
    u32 stamp_mode, stamp_style;
    u32 shutter_en, shutter_idx, shutter_volume;
};

static inline void dmb_ish(void)
{
    __asm__ volatile ("dmb ish" ::: "memory");
}

static void unpack_fields(u32 w1, u32 w2, struct cp_fields *f)
{
    f->lut_slot            = w1 & 0x1Fu;
    f->lut_strength        = (w1 >> 5) & 0x3u;
    f->halation            = (w1 >> 7) & 0x3u;
    f->grain_style         = (w1 >> 9) & 0x3u;
    f->grain_strength_code = (w1 >> 11) & 0x7u;
    f->grain_nef           = (w1 >> 14) & 0x1u;
    f->soft_style          = (w1 >> 15) & 0x3u;
    f->soft_level          = (w1 >> 17) & 0x3u;
    f->np3_slot            = (w1 >> 19) & 0x1Fu;
    f->skin_level          = (w1 >> 24) & 0x3u;
    f->aspect_idx          = (w1 >> 26) & 0x7u;
    f->vignette            = (w1 >> 29) & 0x3u;

    f->stamp_mode          = w2 & 0x7u;
    f->stamp_style         = (w2 >> 3) & 0x7u;
    f->shutter_en          = (w2 >> 6) & 0x1u;
    f->shutter_idx         = (w2 >> 7) & 0x7u;
    f->shutter_volume      = (w2 >> 10) & 0x7u;
    f->leak_mode           = (w2 >> 13) & 0x3u;
    f->frame_mode          = (w2 >> 15) & 0x3u;

    /* Clamp and enforce mutual exclusion (Photo LUT takes precedence if corrupt). */
    if (f->lut_slot > 16u) f->lut_slot = 0u;
    if (f->np3_slot > 16u) f->np3_slot = 0u;
    if (f->lut_slot && f->np3_slot) f->np3_slot = 0u;
    if (f->aspect_idx > 6u) f->aspect_idx = 0u;
    if (f->halation > 3u) f->halation = 0u;
    if (f->soft_style > 2u) f->soft_style = 0u;
    if (f->soft_level > 2u) f->soft_level = 0u;
    if (f->grain_style > 2u) f->grain_style = 0u;
    if (f->grain_strength_code > 5u) f->grain_strength_code = 0u;
    if (f->stamp_mode > 5u) f->stamp_mode = 0u;
    if (f->stamp_style > 7u) f->stamp_style = 0u;
    if (f->shutter_idx > 4u) f->shutter_idx = 0u;
    if (f->shutter_volume > 5u) f->shutter_volume = 0u;
    if (f->frame_mode > 2u) f->frame_mode = 0u;
}

static u32 resolve_words(const struct cp_env *e, u32 id, u32 *out_w1, u32 *out_w2)
{
    if (id < CUSTOM_COUNT) {
        *out_w1 = e->cam_state[CS_CUSTOM_WORDS + id * 2u];
        *out_w2 = e->cam_state[CS_CUSTOM_WORDS + id * 2u + 1u];
        return 1u;
    }
    u32 idx = id - PRESET_START;
    if (idx < e->preset_count && e->presets) {
        *out_w1 = e->presets[idx].w1;
        *out_w2 = e->presets[idx].w2;
        return 1u;
    }
    return 0u;
}

static void save_snapshot(const struct cp_env *e, struct cp_snapshot *s)
{
    u32 *sw = (u32 *)s;
    for (u32 i = 0u; i < (sizeof(*s) / 4u); ++i) sw[i] = 0u;
    s->cam_ctrl = e->cam_state[CS_ACTIVE_ID];
    s->vig = e->cam_state[CS_VIGNETTE];
    s->leak = e->cam_state[CS_LEAK];
    s->frame = e->cam_state[CS_FRAME];
    if (e->plut_state) {
        s->plut_slot = e->plut_state[0];
        s->plut_str  = e->plut_state[e->plut_str_word];
    }
    if (e->np3_state) {
        s->np3_slot = e->np3_state[0];
    }
    if (e->hal_state) {
        s->hal_str = e->hal_state[0];
    }
    if (e->soft_state) {
        s->soft_style = e->soft_state[0];
        s->soft_level = e->soft_state[e->soft_level_word];
    }
    if (e->skin_state) {
        s->skin_level = e->skin_state[0];
    }
    if (e->aspect_state) {
        s->aspect_idx = e->aspect_state[0];
    }
    if (e->grain_state) {
        s->grain_style = e->grain_state[0];
        s->grain_str   = e->grain_state[e->grain_str_word];
        s->grain_nef   = e->grain_state[e->grain_nef_word];
    }
    if (e->stamp_state) {
        s->stamp_mode  = e->stamp_state[0];
        s->stamp_style = e->stamp_state[e->stamp_style_word];
    }
    if (e->sound_state) {
        s->sound_en  = e->sound_state[e->sound_en_word];
        s->sound_sel = e->sound_state[e->sound_sel_word];
        s->sound_vol = e->sound_state[e->sound_vol_word];
    }
}

static void restore_snapshot(const struct cp_env *e, const struct cp_snapshot *s, u32 preview)
{
    e->cam_state[CS_ACTIVE_ID] = s->cam_ctrl;
    e->cam_state[CS_VIGNETTE] = s->vig;
    e->cam_state[CS_LEAK] = s->leak;
    e->cam_state[CS_FRAME] = s->frame;
    if (e->plut_state) {
        e->plut_state[0] = s->plut_slot;
        e->plut_state[e->plut_str_word] = s->plut_str;
    }
    if (e->np3_state) {
        e->np3_state[0] = s->np3_slot;
    }
    if (e->hal_state) {
        e->hal_state[0] = s->hal_str;
    }
    if (e->soft_state) {
        e->soft_state[0] = s->soft_style;
        e->soft_state[e->soft_level_word] = s->soft_level;
    }
    if (e->skin_state) {
        e->skin_state[0] = s->skin_level;
    }
    if (e->aspect_state && e->aspect_state[0] != s->aspect_idx) {
        if (e->aspect_select) {
            (void)e->aspect_select(s->aspect_idx);
        } else {
            e->aspect_state[0] = s->aspect_idx;
        }
    }
    if (e->grain_state) {
        e->grain_state[0] = s->grain_style;
        e->grain_state[e->grain_str_word] = s->grain_str;
        e->grain_state[e->grain_nef_word] = s->grain_nef;
    }
    if (e->stamp_state) {
        e->stamp_state[0] = s->stamp_mode;
        e->stamp_state[e->stamp_style_word] = s->stamp_style;
    }
    if (e->sound_state) {
        e->sound_state[e->sound_en_word] = s->sound_en;
        e->sound_state[e->sound_sel_word] = s->sound_sel;
        e->sound_state[e->sound_vol_word] = s->sound_vol;
    }
    dmb_ish();
    if (preview) {
        if (e->plut_state && e->plut_preview) e->plut_preview(e->plut_state, s->plut_slot, 1u);
        if (e->np3_state && e->np3_preview) e->np3_preview(e->np3_state, s->np3_slot, 1u);
    }
}

static void push_entry(struct cp_batch_entry *buf, u32 *cnt, u32 tag, u32 w0, u32 w1, u32 w2, u32 w3)
{
    u32 i = (*cnt)++;
    buf[i].tag = tag;
    buf[i].w0 = w0;
    buf[i].w1 = w1;
    buf[i].w2 = w2;
    buf[i].w3 = w3;
}

static u32 pack_w3_with_ff(const struct cp_env *e)
{
    u32 en = e->cam_state[CS_WM_ENABLED] ? 1u : 0u;
    u32 pos = e->cam_state[CS_WM_POS] & 0xFu;
    if (pos >= 8u) pos = 0u;
    u32 vig = e->cam_state[CS_VIGNETTE] & 3u;
    u32 lk = e->cam_state[CS_LEAK] & 3u;
    u32 fr = e->cam_state[CS_FRAME] & 3u;
    if (fr > 2u) fr = 0u;
    u32 w3 = en | (1u << 1) | (pos << 2) | (1u << 6) | (vig << 7) | (lk << 9) | (fr << 11);
    e->cam_state[CS_WM_W3] = w3;
    return w3;
}

static void push_cam_records(const struct cp_env *e, u32 ctrl_word, struct cp_batch_entry *buf, u32 *cnt)
{
    const u32 *cw = &e->cam_state[CS_CUSTOM_WORDS];
    u32 w3 = pack_w3_with_ff(e);
    push_entry(buf, cnt, TAG_CAM,  ctrl_word, cw[0], cw[1], w3);
    push_entry(buf, cnt, TAG_CAM2, cw[2], cw[3], cw[4], cw[5]);
    push_entry(buf, cnt, TAG_CAM3, cw[6], cw[7], cw[8], cw[9]);
}

static u32 do_apply(const struct cp_env *e, u32 id, u32 flags)
{
    u32 w1 = 0u, w2 = 0u;
    if (!e || !e->cam_state || !resolve_words(e, id, &w1, &w2)) {
        if (e && e->cam_state) e->cam_state[CS_STATUS] = CP_ERR_ARG;
        return CP_ERR_ARG;
    }

    struct cp_fields f;
    unpack_fields(w1, w2, &f);

    if (e->sound_state && e->sound_state[e->sound_busy_word]) {
        e->cam_state[CS_STATUS] = CP_ERR_SOUND_BUSY;
        return CP_ERR_SOUND_BUSY;
    }

    u32 sound_en = f.shutter_en;
    u32 sound_sel = f.shutter_idx;
    u32 sound_vol = f.shutter_volume;
    u32 sound_skipped = 0u;
    if (e->sound_state && f.shutter_en && e->sound_load) {
        if (!e->sound_load(sound_sel)) {
            if (flags & CALL_FLAG_STRICT_SOUND) {
                e->cam_state[CS_STATUS] = CP_ERR_SOUND_LOAD;
                return CP_ERR_SOUND_LOAD;
            }
            sound_en = 0u;
            sound_skipped = 1u;
        }
    }

    struct cp_snapshot snap;
    save_snapshot(e, &snap);

    u32 ctrl_word = (id & 0xFFu) | (SCHEMA_VERSION << 16);
    e->cam_state[CS_ACTIVE_ID] = ctrl_word;
    e->cam_state[CS_VIGNETTE] = f.vignette;
    e->cam_state[CS_LEAK] = f.leak_mode;
    e->cam_state[CS_FRAME] = f.frame_mode;

    if (e->plut_state) {
        e->plut_state[0] = f.lut_slot;
        e->plut_state[e->plut_str_word] = f.lut_strength;
    }
    if (e->np3_state) {
        e->np3_state[0] = f.np3_slot;
    }
    if (e->hal_state) {
        e->hal_state[0] = f.halation;
    }
    if (e->soft_state) {
        e->soft_state[0] = f.soft_style;
        e->soft_state[e->soft_level_word] = f.soft_level;
    }
    if (e->skin_state) {
        e->skin_state[0] = f.skin_level;
    }
    if (e->grain_state) {
        e->grain_state[0] = f.grain_style;
        e->grain_state[e->grain_str_word] = f.grain_strength_code;
        e->grain_state[e->grain_nef_word] = f.grain_nef;
    }
    if (e->stamp_state) {
        e->stamp_state[0] = f.stamp_mode;
        e->stamp_state[e->stamp_style_word] = f.stamp_style;
    }
    if (e->sound_state) {
        e->sound_state[e->sound_en_word] = sound_en;
        e->sound_state[e->sound_sel_word] = sound_sel;
        e->sound_state[e->sound_vol_word] = sound_vol;
    }
    if (e->aspect_state && e->aspect_state[0] != f.aspect_idx) {
        if (e->aspect_select) {
            (void)e->aspect_select(f.aspect_idx);
        } else {
            e->aspect_state[0] = f.aspect_idx;
        }
    }
    dmb_ish();

    struct cp_batch_entry entries[12];
    u32 n = 0u;
    push_cam_records(e, ctrl_word, entries, &n);
    if (e->plut_state) push_entry(entries, &n, TAG_PLUT, f.lut_slot, f.lut_strength, 0u, 0u);
    if (e->np3_state)  push_entry(entries, &n, TAG_NP3,  f.np3_slot, 0u, 0u, 0u);
    if (e->hal_state)  push_entry(entries, &n, TAG_HAL,  f.halation, 0u, 0u, 0u);
    if (e->soft_state) push_entry(entries, &n, TAG_SOFT, f.soft_style, f.soft_level, 0u, 0u);
    if (e->skin_state) push_entry(entries, &n, TAG_SKIN, f.skin_level, 0u, 0u, 0u);
    if (e->grain_state) {
        push_entry(entries, &n, TAG_GRAIN, f.grain_style, f.grain_strength_code, f.grain_nef, 0u);
    }
    if (e->aspect_state) {
        push_entry(entries, &n, TAG_ASPECT, e->aspect_state[0], 0u, e->aspect_state[2], 0u);
    }
    if (e->stamp_state) push_entry(entries, &n, TAG_STAMP, f.stamp_mode, f.stamp_style, 0u, 0u);
    if (e->sound_state && e->write_sound_cfg) {
        push_entry(entries, &n, TAG_SOUND, sound_en, sound_sel, sound_vol, 0u);
    }

    if (e->cfg_write_batch && !e->cfg_write_batch(entries, n)) {
        restore_snapshot(e, &snap, 0u);
        e->cam_state[CS_STATUS] = CP_ERR_SAVE;
        return CP_ERR_SAVE;
    }

    /* Update live-view preview: quietly clear inactive side (flags=2u: no POOL_FREE,
     * no PROP_SET, no RTOS_SLEEP), then activate the target side (quiet when called
     * from the i-menu exit hook so UI teardown never sleeps or nudges 0x0526). */
    u32 target_flags = (flags & CALL_FLAG_QUIET_PREVIEW) ? 2u : 0u;
    if (f.lut_slot) {
        if (e->np3_state && e->np3_preview) e->np3_preview(e->np3_state, 0u, 2u);
        if (e->plut_state && e->plut_preview) {
            e->plut_preview(e->plut_state, f.lut_slot, target_flags);
        }
    } else if (f.np3_slot) {
        if (e->plut_state && e->plut_preview) e->plut_preview(e->plut_state, 0u, 2u);
        if (e->np3_state && e->np3_preview) {
            e->np3_preview(e->np3_state, f.np3_slot, target_flags);
        }
    } else {
        if (e->plut_state && e->plut_preview) e->plut_preview(e->plut_state, 0u, 2u);
        if (e->np3_state && e->np3_preview) e->np3_preview(e->np3_state, 0u, 2u);
    }

    u32 rc = sound_skipped ? CP_OK_SOUND_SKIPPED : CP_OK;
    e->cam_state[CS_STATUS] = rc;
    e->cam_state[CS_APPLIED] += 1u;
    return rc;
}

static void capture_live_words(const struct cp_env *e, u32 *out_w1, u32 *out_w2)
{
    u32 w1 = 0u, w2 = 0u;
    u32 ls = 0u;
    if (e->plut_state) {
        ls = e->plut_state[0];
        u32 lk = e->plut_state[e->plut_str_word];
        if (ls > 16u) ls = 0u;
        if (lk > 3u) lk = 0u;
        w1 |= ls | (lk << 5);
    }
    if (e->np3_state && !ls) {
        u32 ns = e->np3_state[0];
        if (ns > 16u) ns = 0u;
        w1 |= (ns << 19);
    }
    if (e->hal_state) {
        u32 h = e->hal_state[0];
        if (h > 3u) h = 0u;
        w1 |= (h << 7);
    }
    if (e->grain_state) {
        u32 gs = e->grain_state[0];
        u32 gk = e->grain_state[e->grain_str_word];
        u32 gn = e->grain_state[e->grain_nef_word] ? 1u : 0u;
        if (gs > 2u) gs = 0u;
        if (gk > 5u) gk = 0u;
        w1 |= (gs << 9) | (gk << 11) | (gn << 14);
    }
    if (e->soft_state) {
        u32 ss = e->soft_state[0];
        u32 sl = e->soft_state[e->soft_level_word];
        if (ss > 2u) ss = 0u;
        if (sl > 2u) sl = 0u;
        w1 |= (ss << 15) | (sl << 17);
    }
    if (e->skin_state) {
        u32 sk = e->skin_state[0];
        if (sk > 3u) sk = 0u;
        w1 |= (sk << 24);
    }
    if (e->aspect_state) {
        u32 ai = e->aspect_state[0];
        if (ai > 6u) ai = 0u;
        w1 |= (ai << 26);
    }
    u32 vig = e->cam_state[CS_VIGNETTE];
    if (vig > 3u) vig = 0u;
    w1 |= (vig << 29);

    if (e->stamp_state) {
        u32 sm = e->stamp_state[0];
        u32 ss = e->stamp_state[e->stamp_style_word];
        if (sm > 5u) sm = 0u;
        if (ss > 7u) ss = 0u;
        w2 |= sm | (ss << 3);
    }
    if (e->sound_state) {
        u32 se = e->sound_state[e->sound_en_word] ? 1u : 0u;
        u32 si = e->sound_state[e->sound_sel_word];
        u32 sv = e->sound_state[e->sound_vol_word];
        if (si > 4u) si = 0u;
        if (sv > 5u) sv = 0u;
        w2 |= (se << 6) | (si << 7) | (sv << 10);
    }
    u32 lk = e->cam_state[CS_LEAK];
    u32 fr = e->cam_state[CS_FRAME];
    if (lk > 3u) lk = 0u;
    if (fr > 2u) fr = 0u;
    w2 |= (lk << 13) | (fr << 15);

    *out_w1 = w1;
    *out_w2 = w2;
}

static u32 do_capture_custom(const struct cp_env *e, u32 target_slot)
{
    if (!e || !e->cam_state || target_slot >= CUSTOM_COUNT) {
        if (e && e->cam_state) e->cam_state[CS_STATUS] = CP_ERR_ARG;
        return CP_ERR_ARG;
    }
    u32 w1 = 0u, w2 = 0u;
    capture_live_words(e, &w1, &w2);

    u32 old_ctrl = e->cam_state[CS_ACTIVE_ID];
    u32 old_w1 = e->cam_state[CS_CUSTOM_WORDS + target_slot * 2u];
    u32 old_w2 = e->cam_state[CS_CUSTOM_WORDS + target_slot * 2u + 1u];
    u32 ctrl_word = (target_slot & 0xFFu) | (SCHEMA_VERSION << 16);

    e->cam_state[CS_ACTIVE_ID] = ctrl_word;
    e->cam_state[CS_CUSTOM_WORDS + target_slot * 2u] = w1;
    e->cam_state[CS_CUSTOM_WORDS + target_slot * 2u + 1u] = w2;
    dmb_ish();

    struct cp_batch_entry entries[3];
    u32 n = 0u;
    push_cam_records(e, ctrl_word, entries, &n);
    if (e->cfg_write_batch && !e->cfg_write_batch(entries, n)) {
        e->cam_state[CS_ACTIVE_ID] = old_ctrl;
        e->cam_state[CS_CUSTOM_WORDS + target_slot * 2u] = old_w1;
        e->cam_state[CS_CUSTOM_WORDS + target_slot * 2u + 1u] = old_w2;
        dmb_ish();
        e->cam_state[CS_STATUS] = CP_ERR_SAVE;
        return CP_ERR_SAVE;
    }
    e->cam_state[CS_STATUS] = CP_OK;
    return CP_OK;
}

static u32 do_check_modified(const struct cp_env *e)
{
    if (!e || !e->cam_state) return 0u;
    u32 ctrl = e->cam_state[CS_ACTIVE_ID];
    u32 id = ctrl & 0xFFu;
    u32 w1 = 0u, w2 = 0u;
    if (id == PROFILE_NONE || !resolve_words(e, id, &w1, &w2)) {
        return 0u;
    }
    struct cp_fields f;
    unpack_fields(w1, w2, &f);
    u32 mod = 0u;
    if (e->plut_state) {
        if (e->plut_state[0] != f.lut_slot ||
            (f.lut_slot && e->plut_state[e->plut_str_word] != f.lut_strength))
            mod = 1u;
    }
    if (e->np3_state && e->np3_state[0] != f.np3_slot) mod = 1u;
    if (e->hal_state && e->hal_state[0] != f.halation) mod = 1u;
    if (e->soft_state) {
        if (e->soft_state[0] != f.soft_style ||
            (f.soft_style && e->soft_state[e->soft_level_word] != f.soft_level))
            mod = 1u;
    }
    if (e->skin_state && e->skin_state[0] != f.skin_level) mod = 1u;
    if (e->aspect_state && e->aspect_state[0] != f.aspect_idx) mod = 1u;
    if (e->grain_state) {
        if (e->grain_state[0] != f.grain_style ||
            (f.grain_style && e->grain_state[e->grain_str_word] != f.grain_strength_code) ||
            e->grain_state[e->grain_nef_word] != f.grain_nef)
            mod = 1u;
    }
    if (e->cam_state[CS_VIGNETTE] != f.vignette ||
        e->cam_state[CS_LEAK] != f.leak_mode ||
        e->cam_state[CS_FRAME] != f.frame_mode)
        mod = 1u;
    if (e->stamp_state) {
        if (e->stamp_state[0] != f.stamp_mode ||
            (f.stamp_mode && e->stamp_state[e->stamp_style_word] != f.stamp_style))
            mod = 1u;
    }
    if (e->sound_state) {
        if (e->sound_state[e->sound_en_word] != f.shutter_en ||
            (f.shutter_en && (e->sound_state[e->sound_sel_word] != f.shutter_idx ||
                              e->sound_state[e->sound_vol_word] != f.shutter_volume)))
            mod = 1u;
    }
    u32 new_ctrl = (ctrl & ~FLAG_MODIFIED) | (mod ? FLAG_MODIFIED : 0u);
    if (new_ctrl != ctrl) {
        e->cam_state[CS_ACTIVE_ID] = new_ctrl;
        dmb_ish();
    }
    return mod;
}

/* Parse Z30/CAM_NAMES.TXT (raw buffer ptr in profile_id, byte length in flags).
 * Supports UTF-8 BOM, CRLF/LF, '#' comments, '1=Name' / '1:Name' (1..11), and sequential lines.
 */
static u32 do_parse_names(const struct cp_env *e, u32 buf_addr, u32 len)
{
    if (!e || !e->cam_state || !buf_addr || !len) return 0u;
    const u8 *src = (const u8 *)buf_addr;
    u32 pos = 0u;
    if (len >= 3u && src[0] == 0xEFu && src[1] == 0xBBu && src[2] == 0xBFu) {
        pos = 3u;
    }
    u8 *dst_base = (u8 *)&e->cam_state[CS_NAMES_BUF];
    u32 seq = 0u, updated = 0u;

    while (pos < len) {
        u32 start = pos;
        while (pos < len && src[pos] != '\n' && src[pos] != '\r') pos++;
        u32 end = pos;
        while (pos < len && (src[pos] == '\n' || src[pos] == '\r')) pos++;

        while (start < end && (src[start] == ' ' || src[start] == '\t')) start++;
        while (end > start && (src[end - 1u] == ' ' || src[end - 1u] == '\t')) end--;
        if (start >= end || src[start] == '#') continue;

        u32 idx = 0xFFFFFFFFu;
        u32 vstart = start;
        u32 sep = start;
        while (sep < end && src[sep] != '=' && src[sep] != ':') sep++;
        if (sep < end) {
            u32 ls = start, le = sep;
            while (le > ls && (src[le - 1u] == ' ' || src[le - 1u] == '\t')) le--;
            u32 num = 0u, ok = (le > ls) ? 1u : 0u;
            for (u32 k = ls; k < le; ++k) {
                if (src[k] < '0' || src[k] > '9') { ok = 0u; break; }
                num = num * 10u + (u32)(src[k] - '0');
                if (num > RENAMABLE_COUNT) { ok = 0u; break; }
            }
            if (ok && num >= 1u && num <= RENAMABLE_COUNT) {
                idx = num - 1u;
                vstart = sep + 1u;
            }
        }
        if (idx == 0xFFFFFFFFu) {
            if (seq >= RENAMABLE_COUNT) continue;
            idx = seq++;
        }

        while (vstart < end && (src[vstart] == ' ' || src[vstart] == '\t')) vstart++;
        u8 tmp[CUSTOM_NAME_MAX_LEN + 1u];
        u32 out_len = 0u;
        for (u32 k = vstart; k < end && out_len < CUSTOM_NAME_MAX_LEN; ++k) {
            u8 ch = src[k];
            if (ch >= 0x20u && ch <= 0x7Eu) {
                tmp[out_len++] = ch;
            }
        }
        while (out_len > 0u && tmp[out_len - 1u] == ' ') out_len--;
        if (out_len == 0u) continue;

        u8 *slot = dst_base + idx * CUSTOM_NAME_STRIDE;
        for (u32 k = 0u; k < out_len; ++k) slot[k] = tmp[k];
        slot[out_len] = 0u;
        updated++;
    }
    dmb_ish();
    return updated;
}

__attribute__((section(".text.entry")))
u32 camera_profile_entry(const struct cp_call *call)
{
    if (!call || !call->env || !call->env->cam_state) {
        return CP_ERR_ARG;
    }
    if (call->op == CP_OP_APPLY) {
        return do_apply(call->env, call->profile_id, call->flags);
    }
    if (call->op == CP_OP_CAPTURE_CUSTOM) {
        return do_capture_custom(call->env, call->profile_id);
    }
    if (call->op == CP_OP_CHECK_MODIFIED) {
        return do_check_modified(call->env);
    }
    if (call->op == CP_OP_PARSE_NAMES) {
        return do_parse_names(call->env, call->profile_id, call->flags);
    }
    return CP_ERR_ARG;
}
