/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * Dual Simulated Camera Manager v5 (position-independent Thumb-2 payload).
 *   - IDs  0..31 : 32 Cloud Color (.NP3 Direct-ISP) cameras (Z30/NP3/B01..B32.YF4)
 *   - IDs 32..63 : 32 Virtual Film Cameras (Z30/LUT/LUT01..32.YF4)
 *
 * Features:
 *   - WYSIWYG auto-save to dedicated Z30/WL-CAMS.CFG v2 (548 B, checksummed; auto-migrates v1 364 B).
 *   - Category boundary protection (manual cross-engine LUT/NP3 edit exits active camera).
 *   - Master Pause/Resume switch preserving exact snapshot & restoring stock silent mode (0x57B)
 *     only when owned by the simulated camera.
 *   - Single-row universal brand watermark cycle (OFF -> recommended -> remaining 10 -> OFF).
 *   - Upstream WCL1 (color_mode) synchronization for seamless interop with Photo LUT / Cloud Color.
 *   - 64-camera Z30/CAM_NAMES.TXT parser (supports 1..64, C01..C32, F01..F32 & sequential).
 */

typedef unsigned int u32;
typedef unsigned char u8;

/* WL.CFG tags (little-endian). */
#define TAG_WCL1    0x314C4357u /* WCL1: unified color mode */
#define TAG_PLUT    0x324C5057u /* WPL2 */
#define TAG_NP3     0x31504E57u /* WNP1 */
#define TAG_HAL     0x31474C57u /* WLG1 */
#define TAG_SOFT    0x314D5357u /* WSM1 */
#define TAG_SKIN    0x314B4C57u /* WLK1 */
#define TAG_GRAIN   0x31464C57u /* WLF1 */
#define TAG_ASPECT  0x32414C57u /* WLA2 */
#define TAG_STAMP   0x31544457u /* WDT1 */
#define TAG_SOUND   0x31534C57u /* WLS1 */

/* WL-CAMS.CFG constants (v2 = 548 B for 64 profiles; v1 = 364 B auto-migrated). */
#define CAMS_CFG_MAGIC       0x4D434C57u /* 'WLCM' */
#define CAMS_CFG_VERSION_V1  1u
#define CAMS_CFG_BYTES_V1    364u
#define CAMS_CFG_WORDS_V1    91u
#define CAMS_CFG_VERSION     2u
#define PAUSE_VALID_MAGIC    0x53554150u /* 'PAUS' */
#define CAMS_CFG_BYTES       548u
#define CAMS_CFG_WORDS       137u

#define SCHEMA_VERSION       5u
#define CLOUD_COUNT          32u
#define FILM_START           32u
#define TOTAL_PROFILES       64u
#define LUT_SLOTS            32u
#define NP3_SLOTS            32u
#define LUT_STRENGTH_MAX     9u
#define PROFILE_NONE         0xFFu
#define WM_STYLE_COUNT       11u
#define SILENT_SETTING_KEY   0x57Bu

#define FLAG_MODIFIED        (1u << 8)
#define FLAG_PAUSED          (1u << 9)
#define FLAG_SILENT_TRACKED  (1u << 10)
#define FLAG_SILENT_PREV     (1u << 11)
#define FLAG_SILENT_OWNED    (1u << 12)
#define SILENT_FLAGS_MASK    (FLAG_SILENT_TRACKED | FLAG_SILENT_PREV | FLAG_SILENT_OWNED)

#define CALL_FLAG_STRICT_SOUND  1u
#define CALL_FLAG_QUIET_PREVIEW 2u

#define CUSTOM_NAME_MAX_LEN  16u
#define CUSTOM_NAME_STRIDE   20u

enum {
    CP_OP_APPLY = 0,
    CP_OP_PAUSE = 1,
    CP_OP_RESUME = 2,
    CP_OP_SYNC_CURRENT = 3,
    CP_OP_RESET_CURRENT = 4,
    CP_OP_CYCLE_WM = 5,
    CP_OP_PARSE_NAMES = 6,
    CP_OP_LOAD_CFG = 7,
    CP_OP_CHECK_MODIFIED = 8,
};

enum {
    CP_OK = 1,
    CP_OK_SOUND_SKIPPED = 2,
    CP_ERR_ARG = 3,
    CP_ERR_SOUND_BUSY = 4,
    CP_ERR_SOUND_LOAD = 5,
    CP_ERR_SAVE = 6,
};

/* u32 word offsets inside camera_profile state block (kept aligned with film_finish & cam_watermark). */
enum {
    CS_ACTIVE_ID  = 0,    /* +0:   active_id[7:0] | FLAG_* | (SCHEMA_VERSION << 16) */
    CS_FD         = 1,    /* +4:   reserved */
    CS_LAST_IDS   = 2,    /* +8:   last_cloud_id[7:0] | (last_film_id[15:8]) */
    CS_RESERVED1  = 3,    /* +12:  reserved */
    CS_STATUS     = 4,    /* +16:  last CP_* result */
    CS_APPLIED    = 5,    /* +20:  successful apply count */
    CS_WM_STYLE   = 6,    /* +24:  0=OFF, 1..10 (read by cam_watermark.c hook) */
    CS_WM_W3      = 7,    /* +28:  reserved */
    CS_WM_POS          = 8,    /* +32:   reserved */
    CS_LEGACY_PROFILES = 9,    /* +36:   reserved padding (keeps +292..+323 ABI intact for film_finish/watermark) */
    CS_CFG_DIRTY       = 73,   /* +292:  scratch / last save ok */
    CS_VIGNETTE        = 74,   /* +296:  0..3 (read by film_finish.c) */
    CS_LEAK            = 75,   /* +300:  0..4 (read by film_finish.c) */
    CS_FRAME           = 76,   /* +304:  0..4 (read by film_finish.c & cam_watermark.c) */
    CS_PAUSE_SNAP      = 77,   /* +308:  saved_w1, saved_w2, saved_active_id, valid_magic ('PAUS') */
    CS_NAMES_BUF       = 81,   /* +324:  char names[64][20] = 1280 bytes (+324..+1603) */
    CS_PROFILES        = 401,  /* +1604: 64 x (w1, w2) = 128 words (+1604..+2115) */
    CS_IO_SCRATCH      = 529,  /* +2116: 2048 bytes DMA-safe buffer (+2116..+4163) */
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

struct cp_env {
    u32 profile_count;                      /* 32 */
    const struct cp_preset *def_profiles;   /* 32 ROM factory defaults */
    const u8 *def_wm_styles;                /* 32 recommended brand styles (1..10) */
    u32 (*cfg_write_batch)(const struct cp_batch_entry *entries, u32 count);
    void (*plut_preview)(u32 *plut_state, u32 slot, u32 flags);
    u32 (*sound_load)(u32 idx);
    u32 (*cams_cfg_save)(const u8 *buf, u32 bytes);
    u32 (*setting_get)(u32 key);
    void (*setting_set)(u32 key, u32 val);

    u32 *cam_state;

    u32 *plut_state;     /* +0 slot, +64 strength, +plut_last_word last_lut */
    u32 plut_str_word;
    u32 plut_last_word;

    u32 *hal_state;

    u32 *grain_state;
    u32 grain_str_word;
    u32 grain_nef_word;

    u32 *stamp_state;
    u32 stamp_style_word;

    u32 *sound_state;
    u32 sound_busy_word;
    u32 sound_en_word;
    u32 sound_sel_word;
    u32 sound_vol_word;
    u32 write_sound_cfg;

    u32 *soft_state;
    u32 soft_level_word;

    u32 *np3_state;      /* +0 slot, +3 LAST_CLOUD, +4 PC, +5 ACTIVE, +6 PREVIOUS */
    void (*np3_preview)(u32 *np3_state, u32 slot, u32 flags);
    u32 np3_last_word;
    u32 np3_pc_word;
    u32 np3_active_word;
    u32 np3_prev_word;

    u32 *skin_state;
    u32 *aspect_state;
    u32 (*aspect_select)(u32 profile);
    void (*sound_half_select)(u32 choice, u32 *sound_state);
};

struct cp_call {
    const struct cp_env *env;
    u32 op;
    u32 profile_id;
    u32 flags;
};

struct cp_snapshot {
    u32 cam_ctrl;
    u32 wm_style;
    u32 plut_slot, plut_str, plut_last;
    u32 np3_slot, np3_last, np3_pc, np3_active, np3_prev;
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
    u32 vignette, leak_mode, frame_mode, wm_style;
    u32 stamp_mode, stamp_style;
    u32 shutter_en, shutter_idx, shutter_volume;
    u32 half_sound_mode; /* 0=follow global, 1=OFF, 2=HALF.WAV, 3=follow shutter_idx */
};

static inline void dmb_ish(void)
{
    __asm__ volatile ("dmb ish" ::: "memory");
}

static u32 calc_checksum(const u32 *words, u32 count)
{
    u32 x = 0u;
    for (u32 i = 0u; i < count; ++i) x ^= words[i];
    return ~x;
}

static void unpack_fields(u32 w1, u32 w2, struct cp_fields *f)
{
    f->lut_slot            = (w1 & 0x1Fu) | (((w2 >> 26) & 0x1u) << 5);
    f->lut_strength        = ((w1 >> 5) & 0x3u) | (((w2 >> 29) & 0x3u) << 2);
    f->halation            = (w1 >> 7) & 0x3u;
    f->grain_style         = ((w1 >> 9) & 0x3u) | (((w2 >> 21) & 0x1u) << 2);
    f->grain_strength_code = (w1 >> 11) & 0x7u;
    f->grain_nef           = (w1 >> 14) & 0x1u;
    f->soft_style          = (w1 >> 15) & 0x3u;
    f->soft_level          = (w1 >> 17) & 0x3u;
    f->np3_slot            = ((w1 >> 19) & 0x1Fu) | (((w2 >> 27) & 0x1u) << 5);
    f->skin_level          = (w1 >> 24) & 0x3u;
    f->aspect_idx          = (w1 >> 26) & 0x7u;
    f->vignette            = (w1 >> 29) & 0x3u;

    f->stamp_mode          = w2 & 0x7u;
    f->stamp_style         = (w2 >> 3) & 0x7u;
    f->shutter_en          = (w2 >> 6) & 0x1u;
    f->shutter_idx         = (w2 >> 7) & 0x7u;
    f->shutter_volume      = (w2 >> 10) & 0x7u;
    f->half_sound_mode     = ((w1 >> 31) & 0x1u) | (((w2 >> 31) & 0x1u) << 1);
    f->leak_mode           = ((w2 >> 13) & 0x3u) | (((w2 >> 28) & 0x1u) << 2);
    f->frame_mode          = ((w2 >> 15) & 0x3u) | (((w2 >> 25) & 0x1u) << 2);
    {
        u32 badge = (w2 >> 17) & 0xFu;
        u32 exif_on = (w2 >> 22) & 0x1u;
        u32 date_on = (w2 >> 23) & 0x1u;
        u32 split = (w2 >> 24) & 0x1u;
        if (badge > WM_STYLE_COUNT) badge = 0u;
        f->wm_style = badge | (split << 4) | (exif_on << 5) | (date_on << 6);
    }

    if (f->lut_slot > LUT_SLOTS) f->lut_slot = 0u;
    if (f->lut_strength > LUT_STRENGTH_MAX) f->lut_strength = 0u;
    if (f->np3_slot > NP3_SLOTS) f->np3_slot = 0u;
    if (f->lut_slot && f->np3_slot) f->np3_slot = 0u;
    if (f->aspect_idx > 6u) f->aspect_idx = 0u;
    if (f->halation > 3u) f->halation = 0u;
    if (f->soft_style > 2u) f->soft_style = 0u;
    if (f->soft_level > 2u) f->soft_level = 0u;
    if (f->grain_style > 4u) f->grain_style = 0u;
    if (f->grain_strength_code > 5u) f->grain_strength_code = 0u;
    if (f->stamp_mode > 5u) f->stamp_mode = 0u;
    if (f->stamp_style > 7u) f->stamp_style = 0u;
    if (f->shutter_idx > 4u) f->shutter_idx = 0u;
    if (f->shutter_volume > 5u) f->shutter_volume = 0u;
    if (f->leak_mode > 4u) f->leak_mode = 0u;
    if (f->frame_mode > 4u) f->frame_mode = 0u;
}

static u32 save_cams_cfg(const struct cp_env *e)
{
    if (!e || !e->cam_state || !e->cams_cfg_save)
        return 1u;
    u32 *buf = &e->cam_state[CS_IO_SCRATCH];
    u32 ctrl = e->cam_state[CS_ACTIVE_ID] & (0xFFu | FLAG_PAUSED | SILENT_FLAGS_MASK);
    buf[0] = CAMS_CFG_MAGIC;
    buf[1] = CAMS_CFG_VERSION;
    buf[2] = ctrl;
    buf[3] = e->cam_state[CS_LAST_IDS];
    for (u32 i = 0u; i < 4u; ++i) buf[4u + i] = e->cam_state[CS_PAUSE_SNAP + i];
    for (u32 i = 0u; i < TOTAL_PROFILES * 2u; ++i) buf[8u + i] = e->cam_state[CS_PROFILES + i];
    buf[136] = calc_checksum(buf, 136u);
    u32 ok = e->cams_cfg_save((const u8 *)buf, CAMS_CFG_BYTES);
    e->cam_state[CS_CFG_DIRTY] = ok ? 0u : 1u;
    return ok;
}

static void save_snapshot(const struct cp_env *e, struct cp_snapshot *s)
{
    u32 *sw = (u32 *)s;
    for (u32 i = 0u; i < (sizeof(*s) / 4u); ++i) sw[i] = 0u;
    s->cam_ctrl = e->cam_state[CS_ACTIVE_ID];
    s->wm_style = e->cam_state[CS_WM_STYLE];
    s->vig = e->cam_state[CS_VIGNETTE];
    s->leak = e->cam_state[CS_LEAK];
    s->frame = e->cam_state[CS_FRAME];
    if (e->plut_state) {
        s->plut_slot = e->plut_state[0];
        s->plut_str  = e->plut_state[e->plut_str_word];
        if (e->plut_last_word) s->plut_last = e->plut_state[e->plut_last_word];
    }
    if (e->np3_state) {
        s->np3_slot = e->np3_state[0];
        if (e->np3_last_word) s->np3_last = e->np3_state[e->np3_last_word];
        if (e->np3_pc_word) s->np3_pc = e->np3_state[e->np3_pc_word];
        if (e->np3_active_word) s->np3_active = e->np3_state[e->np3_active_word];
        if (e->np3_prev_word) s->np3_prev = e->np3_state[e->np3_prev_word];
    }
    if (e->hal_state) s->hal_str = e->hal_state[0];
    if (e->soft_state) {
        s->soft_style = e->soft_state[0];
        s->soft_level = e->soft_state[e->soft_level_word];
    }
    if (e->skin_state) s->skin_level = e->skin_state[0];
    if (e->aspect_state) s->aspect_idx = e->aspect_state[0];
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

static void restore_snapshot(const struct cp_env *e, const struct cp_snapshot *s)
{
    e->cam_state[CS_ACTIVE_ID] = s->cam_ctrl;
    e->cam_state[CS_WM_STYLE] = s->wm_style;
    e->cam_state[CS_VIGNETTE] = s->vig;
    e->cam_state[CS_LEAK] = s->leak;
    e->cam_state[CS_FRAME] = s->frame;
    if (e->plut_state) {
        e->plut_state[0] = s->plut_slot;
        e->plut_state[e->plut_str_word] = s->plut_str;
        if (e->plut_last_word) e->plut_state[e->plut_last_word] = s->plut_last;
    }
    if (e->np3_state) {
        e->np3_state[0] = s->np3_slot;
        if (e->np3_last_word) e->np3_state[e->np3_last_word] = s->np3_last;
        if (e->np3_pc_word) e->np3_state[e->np3_pc_word] = s->np3_pc;
        if (e->np3_active_word) e->np3_state[e->np3_active_word] = s->np3_active;
        if (e->np3_prev_word) e->np3_state[e->np3_prev_word] = s->np3_prev;
    }
    if (e->hal_state) e->hal_state[0] = s->hal_str;
    if (e->soft_state) {
        e->soft_state[0] = s->soft_style;
        e->soft_state[e->soft_level_word] = s->soft_level;
    }
    if (e->skin_state) e->skin_state[0] = s->skin_level;
    if (e->aspect_state) {
        if (s->aspect_idx == 0u) e->aspect_state[2] = 0u;
        if (e->aspect_state[0] != s->aspect_idx || s->aspect_idx == 0u) {
            if (e->aspect_select) (void)e->aspect_select(s->aspect_idx);
            else e->aspect_state[0] = s->aspect_idx;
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

static void capture_live_words(const struct cp_env *e, u32 *out_w1, u32 *out_w2, u32 *out_lut, u32 *out_np3)
{
    u32 w1 = 0u, w2 = 0u, ls = 0u, ns = 0u;
    if (e->plut_state) {
        ls = e->plut_state[0];
        u32 lk = e->plut_state[e->plut_str_word];
        if (ls > LUT_SLOTS) ls = 0u;
        if (lk > LUT_STRENGTH_MAX) lk = 0u;
        w1 |= (ls & 0x1Fu) | ((lk & 0x3u) << 5);
        w2 |= (((ls >> 5) & 0x1u) << 26) | (((lk >> 2) & 0x3u) << 29);
    }
    if (e->np3_state) {
        ns = e->np3_state[0];
        if (ns > NP3_SLOTS) ns = 0u;
        if (!ls) {
            w1 |= ((ns & 0x1Fu) << 19);
            w2 |= (((ns >> 5) & 0x1u) << 27);
        }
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
        if (gs > 4u) gs = 0u;
        if (gk > 5u) gk = 0u;
        w1 |= ((gs & 0x3u) << 9) | (gk << 11) | (gn << 14);
        w2 |= (((gs >> 2) & 0x1u) << 21);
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
    u32 wm_raw = e->cam_state[CS_WM_STYLE];
    u32 badge = wm_raw & 0xFu;
    u32 split = (wm_raw >> 4) & 0x1u;
    u32 exif_on = (wm_raw >> 5) & 0x1u;
    u32 date_on = (wm_raw >> 6) & 0x1u;
    if (lk > 4u) lk = 0u;
    if (fr > 4u) fr = 0u;
    if (badge > WM_STYLE_COUNT) badge = 0u;
    w2 |= ((lk & 0x3u) << 13) | ((fr & 0x3u) << 15) | (badge << 17) | (exif_on << 22) | (date_on << 23) | (split << 24) | (((fr >> 2) & 0x1u) << 25) | (((lk >> 2) & 0x1u) << 28);

    *out_w1 = w1;
    *out_w2 = w2;
    if (out_lut) *out_lut = ls;
    if (out_np3) *out_np3 = ns;
}

/* WYSIWYG auto-save with Decision 4 category boundary protection.
 * Returns: 0=inactive, 1=saved/clean, 2=auto-exited active camera (cross-engine edit).
 */
static u32 do_sync_current(const struct cp_env *e, u32 save_now)
{
    if (!e || !e->cam_state) return 0u;
    u32 ctrl = e->cam_state[CS_ACTIVE_ID];
    if (ctrl & FLAG_PAUSED) return 0u;
    u32 id = ctrl & 0xFFu;
    if (id >= TOTAL_PROFILES) return 0u;

    u32 w1 = 0u, w2 = 0u, live_lut = 0u, live_np3 = 0u;
    capture_live_words(e, &w1, &w2, &live_lut, &live_np3);

    /* Decision 4 boundary guard: if user switched color engine manually outside category,
     * detach simulated camera without corrupting its saved slot. */
    u32 out_of_cat = 0u;
    if (id < CLOUD_COUNT) {
        if ((e->plut_state && live_lut > 0u) || (e->np3_state && live_np3 == 0u))
            out_of_cat = 1u;
    } else {
        if ((e->np3_state && live_np3 > 0u) || (e->plut_state && live_lut == 0u))
            out_of_cat = 1u;
    }
    if (out_of_cat) {
        e->cam_state[CS_ACTIVE_ID] = PROFILE_NONE | (ctrl & SILENT_FLAGS_MASK) | (SCHEMA_VERSION << 16);
        dmb_ish();
        if (save_now) (void)save_cams_cfg(e);
        return 2u;
    }

    u32 old_w1 = e->cam_state[CS_PROFILES + id * 2u];
    u32 old_w2 = e->cam_state[CS_PROFILES + id * 2u + 1u];
    if (old_w1 != w1 || old_w2 != w2) {
        e->cam_state[CS_PROFILES + id * 2u] = w1;
        e->cam_state[CS_PROFILES + id * 2u + 1u] = w2;
        dmb_ish();
        if (save_now) (void)save_cams_cfg(e);
    }
    return 1u;
}

static void restore_silent_if_owned(const struct cp_env *e, u32 *ctrl_io)
{
    if (!(*ctrl_io & FLAG_SILENT_OWNED))
        return;
    u32 prev = (*ctrl_io & FLAG_SILENT_PREV) ? 1u : 0u;
    if (e->setting_get && e->setting_set) {
        if (e->setting_get(SILENT_SETTING_KEY) == 1u && prev == 0u) {
            e->setting_set(SILENT_SETTING_KEY, 0u);
        }
    }
    *ctrl_io &= ~SILENT_FLAGS_MASK;
}

static void push_wcl1(const struct cp_env *e, const struct cp_fields *f, struct cp_batch_entry *entries, u32 *n)
{
    u32 mode = 0u, active = 0u;
    u32 last_lut = (e->plut_state && e->plut_last_word) ? e->plut_state[e->plut_last_word] : 0u;
    u32 last_cloud = (e->np3_state && e->np3_last_word) ? e->np3_state[e->np3_last_word] : 0u;
    u32 pc_word = (e->np3_state && e->np3_pc_word) ? e->np3_state[e->np3_pc_word] : 0u;
    u32 prev = (e->np3_state && e->np3_active_word) ? e->np3_state[e->np3_active_word] : 0u;
    if (f->lut_slot) {
        mode = 1u;
        last_lut = f->lut_slot;
        active = f->lut_slot;
    } else if (f->np3_slot) {
        mode = 2u;
        last_cloud = f->np3_slot;
        active = 32u + f->np3_slot;
    }
    if (prev == active && e->np3_state && e->np3_prev_word) {
        prev = e->np3_state[e->np3_prev_word];
    }
    u32 w3 = (f->lut_strength & 0xFu) | ((pc_word & 0xFFFFu) << 8) | ((prev & 0xFFu) << 24);
    push_entry(entries, n, TAG_WCL1, mode, last_lut, last_cloud, w3);
    if (e->plut_state && e->plut_last_word) e->plut_state[e->plut_last_word] = last_lut;
    if (e->np3_state) {
        if (e->np3_last_word) e->np3_state[e->np3_last_word] = last_cloud;
        if (e->np3_active_word) e->np3_state[e->np3_active_word] = active;
        if (e->np3_prev_word) e->np3_state[e->np3_prev_word] = prev;
    }
}

static u32 write_profile_to_hw(const struct cp_env *e, u32 id, u32 w1, u32 w2, u32 flags, u32 is_pause)
{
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

    u32 ctrl_word = (snap.cam_ctrl & SILENT_FLAGS_MASK) | (SCHEMA_VERSION << 16);
    if (is_pause) {
        ctrl_word |= PROFILE_NONE | FLAG_PAUSED;
    } else {
        ctrl_word |= (id & 0xFFu);
        u32 last_ids = e->cam_state[CS_LAST_IDS];
        if (id < CLOUD_COUNT) {
            last_ids = (last_ids & 0xFF00u) | (id & 0xFFu);
        } else {
            last_ids = (last_ids & 0x00FFu) | ((id & 0xFFu) << 8);
        }
        e->cam_state[CS_LAST_IDS] = last_ids;
    }

    e->cam_state[CS_ACTIVE_ID] = ctrl_word;
    e->cam_state[CS_WM_STYLE] = f.wm_style;
    e->cam_state[CS_VIGNETTE] = f.vignette;
    e->cam_state[CS_LEAK] = f.leak_mode;
    e->cam_state[CS_FRAME] = f.frame_mode;

    if (e->plut_state) {
        e->plut_state[0] = f.lut_slot;
        e->plut_state[e->plut_str_word] = f.lut_strength;
    }
    if (e->np3_state) e->np3_state[0] = f.np3_slot;
    if (e->hal_state) e->hal_state[0] = f.halation;
    if (e->soft_state) {
        e->soft_state[0] = f.soft_style;
        e->soft_state[e->soft_level_word] = f.soft_level;
    }
    if (e->skin_state) e->skin_state[0] = f.skin_level;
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
        if (e->sound_half_select && !is_pause && f.half_sound_mode > 0u) {
            u32 hchoice = 0u;
            if (f.half_sound_mode == 2u) hchoice = 1u;
            else if (f.half_sound_mode == 3u) hchoice = sound_sel + 2u;
            e->sound_half_select(hchoice, e->sound_state);
        }
    }
    if (e->aspect_state) {
        /* Clear remembered stock area when returning to 3:2 so a prior 16:9 crop never leaks across presets. */
        if (f.aspect_idx == 0u) e->aspect_state[2] = 0u;
        if (e->aspect_state[0] != f.aspect_idx || f.aspect_idx == 0u) {
            if (e->aspect_select) (void)e->aspect_select(f.aspect_idx);
            else e->aspect_state[0] = f.aspect_idx;
        }
    }
    dmb_ish();

    struct cp_batch_entry entries[12];
    u32 n = 0u;
    push_wcl1(e, &f, entries, &n);
    if (e->plut_state) push_entry(entries, &n, TAG_PLUT, f.lut_slot, f.lut_strength, 0u, 0u);
    if (e->np3_state)  push_entry(entries, &n, TAG_NP3,  f.np3_slot, 0u, 0u, 0u);
    if (e->hal_state)  push_entry(entries, &n, TAG_HAL,  f.halation, 0u, 0u, 0u);
    if (e->soft_state) push_entry(entries, &n, TAG_SOFT, f.soft_style, f.soft_level, 0u, 0u);
    if (e->skin_state) push_entry(entries, &n, TAG_SKIN, f.skin_level, 0u, 0u, 0u);
    if (e->grain_state) push_entry(entries, &n, TAG_GRAIN, f.grain_style, f.grain_strength_code, f.grain_nef, 0u);
    if (e->aspect_state) push_entry(entries, &n, TAG_ASPECT, e->aspect_state[0], 0u, e->aspect_state[2], 0u);
    if (e->stamp_state) push_entry(entries, &n, TAG_STAMP, f.stamp_mode, f.stamp_style, 0u, 0u);
    if (e->sound_state && e->write_sound_cfg) push_entry(entries, &n, TAG_SOUND, sound_en, sound_sel, sound_vol, 0u);

    if (e->cfg_write_batch && !e->cfg_write_batch(entries, n)) {
        restore_snapshot(e, &snap);
        e->cam_state[CS_STATUS] = CP_ERR_SAVE;
        return CP_ERR_SAVE;
    }

    /* Never force silent mode (0x57B) on so hotshoe flash stays usable;
     * also restore stock 0x57B if an older build had temporarily turned it on. */
    (void)sound_en;
    (void)is_pause;
    restore_silent_if_owned(e, &ctrl_word);
    e->cam_state[CS_ACTIVE_ID] = ctrl_word;
    dmb_ish();
    (void)save_cams_cfg(e);

    u32 target_flags = (flags & CALL_FLAG_QUIET_PREVIEW) ? 2u : 0u;
    if (f.lut_slot) {
        if (e->np3_state && e->np3_preview) e->np3_preview(e->np3_state, 0u, 2u);
        if (e->plut_state && e->plut_preview) e->plut_preview(e->plut_state, f.lut_slot, target_flags);
    } else if (f.np3_slot) {
        if (e->plut_state && e->plut_preview) e->plut_preview(e->plut_state, 0u, 2u);
        if (e->np3_state && e->np3_preview) e->np3_preview(e->np3_state, f.np3_slot, target_flags);
    } else {
        if (e->plut_state && e->plut_preview) e->plut_preview(e->plut_state, 0u, 2u);
        if (e->np3_state && e->np3_preview) e->np3_preview(e->np3_state, 0u, 2u);
    }

    u32 rc = sound_skipped ? CP_OK_SOUND_SKIPPED : CP_OK;
    e->cam_state[CS_STATUS] = rc;
    e->cam_state[CS_APPLIED] += 1u;
    return rc;
}

static u32 do_apply(const struct cp_env *e, u32 id, u32 flags)
{
    if (!e || !e->cam_state || id >= TOTAL_PROFILES) {
        if (e && e->cam_state) e->cam_state[CS_STATUS] = CP_ERR_ARG;
        return CP_ERR_ARG;
    }
    u32 ctrl = e->cam_state[CS_ACTIVE_ID];
    u32 cur_id = ctrl & 0xFFu;
    if (!(ctrl & FLAG_PAUSED) && cur_id < TOTAL_PROFILES && cur_id != id) {
        (void)do_sync_current(e, 0u);
    }
    u32 w1 = e->cam_state[CS_PROFILES + id * 2u];
    u32 w2 = e->cam_state[CS_PROFILES + id * 2u + 1u];
    return write_profile_to_hw(e, id, w1, w2, flags, 0u);
}

static u32 do_pause(const struct cp_env *e, u32 flags)
{
    if (!e || !e->cam_state) return CP_ERR_ARG;
    u32 ctrl = e->cam_state[CS_ACTIVE_ID];
    if (ctrl & FLAG_PAUSED) return CP_OK;
    u32 cur_id = ctrl & 0xFFu;
    if (cur_id < TOTAL_PROFILES) {
        (void)do_sync_current(e, 0u);
        u32 cur_ctrl = e->cam_state[CS_ACTIVE_ID];
        if ((cur_ctrl & 0xFFu) < TOTAL_PROFILES) {
            u32 w1 = e->cam_state[CS_PROFILES + cur_id * 2u];
            u32 w2 = e->cam_state[CS_PROFILES + cur_id * 2u + 1u];
            e->cam_state[CS_PAUSE_SNAP + 0] = w1;
            e->cam_state[CS_PAUSE_SNAP + 1] = w2;
            e->cam_state[CS_PAUSE_SNAP + 2] = cur_id;
            e->cam_state[CS_PAUSE_SNAP + 3] = PAUSE_VALID_MAGIC;
        }
    }
    return write_profile_to_hw(e, PROFILE_NONE, 0u, 0u, flags, 1u);
}

static u32 do_resume(const struct cp_env *e, u32 flags)
{
    if (!e || !e->cam_state) return CP_ERR_ARG;
    u32 target = PROFILE_NONE;
    if (e->cam_state[CS_PAUSE_SNAP + 3] == PAUSE_VALID_MAGIC) {
        u32 sid = e->cam_state[CS_PAUSE_SNAP + 2];
        if (sid < TOTAL_PROFILES) {
            target = sid;
            e->cam_state[CS_PROFILES + sid * 2u] = e->cam_state[CS_PAUSE_SNAP + 0];
            e->cam_state[CS_PROFILES + sid * 2u + 1u] = e->cam_state[CS_PAUSE_SNAP + 1];
        }
    }
    if (target >= TOTAL_PROFILES) {
        u32 last_ids = e->cam_state[CS_LAST_IDS];
        u32 lf = (last_ids >> 8) & 0xFFu;
        u32 lc = last_ids & 0xFFu;
        if (lf >= FILM_START && lf < TOTAL_PROFILES) target = lf;
        else if (lc < CLOUD_COUNT) target = lc;
        else target = 0u;
    }
    return write_profile_to_hw(
        e, target,
        e->cam_state[CS_PROFILES + target * 2u],
        e->cam_state[CS_PROFILES + target * 2u + 1u],
        flags, 0u
    );
}

static u32 do_reset_current(const struct cp_env *e, u32 flags)
{
    if (!e || !e->cam_state || !e->def_profiles) return CP_ERR_ARG;
    u32 ctrl = e->cam_state[CS_ACTIVE_ID];
    u32 id = ctrl & 0xFFu;
    if ((ctrl & FLAG_PAUSED) || id >= TOTAL_PROFILES) return CP_ERR_ARG;
    u32 w1 = e->def_profiles[id].w1;
    u32 w2 = e->def_profiles[id].w2;
    e->cam_state[CS_PROFILES + id * 2u] = w1;
    e->cam_state[CS_PROFILES + id * 2u + 1u] = w2;
    dmb_ish();
    return write_profile_to_hw(e, id, w1, w2, flags, 0u);
}

static u32 do_cycle_wm(const struct cp_env *e)
{
    if (!e || !e->cam_state) return CP_ERR_ARG;
    u32 ctrl = e->cam_state[CS_ACTIVE_ID];
    u32 id = ctrl & 0xFFu;
    u32 def_s = 1u;
    if (id < TOTAL_PROFILES && e->def_wm_styles) {
        u8 d = e->def_wm_styles[id];
        if (d >= 1u && d <= WM_STYLE_COUNT) def_s = d;
    }
    u32 cur_raw = e->cam_state[CS_WM_STYLE];
    u32 cur = cur_raw & 0xFu;
    u32 flags = cur_raw & 0x70u;
    u32 nxt;
    if (cur == 0u) {
        nxt = def_s;
    } else {
        nxt = (cur % WM_STYLE_COUNT) + 1u;
        if (nxt == def_s) nxt = 0u;
    }
    e->cam_state[CS_WM_STYLE] = nxt | flags;
    dmb_ish();
    if (!(ctrl & FLAG_PAUSED) && id < TOTAL_PROFILES) {
        u32 w2 = e->cam_state[CS_PROFILES + id * 2u + 1u];
        w2 = (w2 & ~(0xFu << 17)) | (nxt << 17);
        e->cam_state[CS_PROFILES + id * 2u + 1u] = w2;
        dmb_ish();
        (void)save_cams_cfg(e);
    }
    return CP_OK;
}

static u32 do_check_modified(const struct cp_env *e)
{
    if (!e || !e->cam_state || !e->def_profiles) return 0u;
    u32 ctrl = e->cam_state[CS_ACTIVE_ID];
    u32 id = ctrl & 0xFFu;
    if ((ctrl & FLAG_PAUSED) || id >= TOTAL_PROFILES) return 0u;
    u32 dw1 = e->def_profiles[id].w1;
    u32 dw2 = e->def_profiles[id].w2;
    u32 cw1 = e->cam_state[CS_PROFILES + id * 2u];
    u32 cw2 = e->cam_state[CS_PROFILES + id * 2u + 1u];
    u32 mod = (cw1 != dw1 || cw2 != dw2) ? 1u : 0u;
    u32 new_ctrl = (ctrl & ~FLAG_MODIFIED) | (mod ? FLAG_MODIFIED : 0u);
    if (new_ctrl != ctrl) {
        e->cam_state[CS_ACTIVE_ID] = new_ctrl;
        dmb_ish();
    }
    return mod;
}

static u32 do_load_cfg(const struct cp_env *e, u32 buf_addr, u32 len)
{
    if (!e || !e->cam_state || !buf_addr)
        return 0u;
    const u32 *w = (const u32 *)buf_addr;
    if (w[0] != CAMS_CFG_MAGIC)
        return 0u;

    u32 migrated = 0u;
    u32 ctrl = w[2];
    u32 id = ctrl & 0xFFu;
    u32 last_ids = w[3];
    u32 lc = last_ids & 0xFFu;
    u32 lf = (last_ids >> 8) & 0xFFu;

    if (len == CAMS_CFG_BYTES && w[1] == CAMS_CFG_VERSION) {
        if (calc_checksum(w, 136u) != w[136])
            return 0u;
        if (id >= TOTAL_PROFILES && id != PROFILE_NONE)
            return 0u;
        for (u32 i = 0u; i < 4u; ++i) e->cam_state[CS_PAUSE_SNAP + i] = w[4u + i];
        for (u32 i = 0u; i < TOTAL_PROFILES * 2u; ++i) e->cam_state[CS_PROFILES + i] = w[8u + i];
    } else if (len == CAMS_CFG_BYTES_V1 && w[1] == CAMS_CFG_VERSION_V1) {
        if (calc_checksum(w, 90u) != w[90])
            return 0u;
        if (id >= 32u && id != PROFILE_NONE)
            return 0u;
        if (id >= 16u && id < 32u) {
            id += 16u;
            ctrl = (ctrl & ~0xFFu) | id;
        }
        if (lf >= 16u && lf < 32u) lf += 16u;
        for (u32 i = 0u; i < 4u; ++i) e->cam_state[CS_PAUSE_SNAP + i] = w[4u + i];
        if (e->cam_state[CS_PAUSE_SNAP + 3] == PAUSE_VALID_MAGIC) {
            u32 sid = e->cam_state[CS_PAUSE_SNAP + 2];
            if (sid >= 16u && sid < 32u) e->cam_state[CS_PAUSE_SNAP + 2] = sid + 16u;
        }
        /* Keep ROM defaults for new slots 16..31 & 48..63; migrate legacy 0..15 & 16..31. */
        for (u32 i = 0u; i < 16u; ++i) {
            e->cam_state[CS_PROFILES + i * 2u]          = w[8u + i * 2u];
            e->cam_state[CS_PROFILES + i * 2u + 1u]     = w[8u + i * 2u + 1u];
            e->cam_state[CS_PROFILES + (32u + i) * 2u]  = w[8u + (16u + i) * 2u];
            e->cam_state[CS_PROFILES + (32u + i) * 2u + 1u] = w[8u + (16u + i) * 2u + 1u];
        }
        migrated = 1u;
    } else {
        return 0u;
    }

    if (lc >= CLOUD_COUNT) lc = 0u;
    if (lf < FILM_START || lf >= TOTAL_PROFILES) lf = FILM_START;
    e->cam_state[CS_LAST_IDS] = lc | (lf << 8);
    e->cam_state[CS_ACTIVE_ID] = (ctrl & (0xFFu | FLAG_PAUSED | SILENT_FLAGS_MASK)) | (SCHEMA_VERSION << 16);

    /* Auto-migrate legacy WL-CAMS.CFG entries where split_set (w2[24]) == 0:
     *   - Cloud (0..31): keep watermark/EXIF/date OFF by default (0 ms Direct-ISP).
     *   - Film  (32..63): enable recommended brand badge + EXIF + date + varied frame preset. */
    for (u32 i = 0u; i < TOTAL_PROFILES; ++i) {
        u32 pw1 = e->cam_state[CS_PROFILES + i * 2u];
        u32 pw2 = e->cam_state[CS_PROFILES + i * 2u + 1u];
        if (((pw2 >> 24) & 1u) == 0u) {
            if (i < CLOUD_COUNT) {
                pw2 &= ~((0x3u << 15) | (0xFu << 17) | (1u << 22) | (1u << 23) | (1u << 25));
                pw2 |= (1u << 24);
            } else {
                u32 badge = (pw2 >> 17) & 0xFu;
                if (badge == 0u && e->def_wm_styles) {
                    u32 d = e->def_wm_styles[i];
                    if (d >= 1u && d <= WM_STYLE_COUNT) badge = d;
                }
                if (e->def_profiles) {
                    u32 dw2 = e->def_profiles[i].w2;
                    u32 d_fr = ((dw2 >> 15) & 0x3u) | (((dw2 >> 25) & 0x1u) << 2);
                    u32 d_badge = (dw2 >> 17) & 0xFu;
                    if (d_badge >= 1u && d_badge <= WM_STYLE_COUNT) badge = d_badge;
                    pw2 &= ~((0x3u << 15) | (1u << 25));
                    pw2 |= ((d_fr & 0x3u) << 15) | (((d_fr >> 2) & 0x1u) << 25);
                    (void)pw1;
                }
                pw2 &= ~(0xFu << 17);
                pw2 |= (badge << 17) | (1u << 22) | (1u << 23) | (1u << 24);
            }
            e->cam_state[CS_PROFILES + i * 2u + 1u] = pw2;
            migrated = 1u;
        }
    }

    /* Sync live film_finish & watermark words from active profile (or 0 when paused/none). */
    if (!(ctrl & FLAG_PAUSED) && id < TOTAL_PROFILES) {
        struct cp_fields f;
        unpack_fields(e->cam_state[CS_PROFILES + id * 2u], e->cam_state[CS_PROFILES + id * 2u + 1u], &f);
        e->cam_state[CS_WM_STYLE] = f.wm_style;
        e->cam_state[CS_VIGNETTE] = f.vignette;
        e->cam_state[CS_LEAK] = f.leak_mode;
        e->cam_state[CS_FRAME] = f.frame_mode;
    } else {
        e->cam_state[CS_WM_STYLE] = 0u;
        e->cam_state[CS_VIGNETTE] = 0u;
        e->cam_state[CS_LEAK] = 0u;
        e->cam_state[CS_FRAME] = 0u;
    }
    dmb_ish();
    if (migrated) (void)save_cams_cfg(e);
    return 1u;
}

static u32 do_parse_names(const struct cp_env *e, u32 buf_addr, u32 len)
{
    if (!e || !e->cam_state || !buf_addr || !len) return 0u;
    const u8 *src = (const u8 *)buf_addr;
    u32 pos = 0u;
    if (len >= 3u && src[0] == 0xEFu && src[1] == 0xBBu && src[2] == 0xBFu) pos = 3u;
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
            if (le > ls) {
                u8 c0 = src[ls];
                if ((c0 == 'C' || c0 == 'c' || c0 == 'F' || c0 == 'f') && le > ls + 1u) {
                    u32 num = 0u, ok = 1u;
                    for (u32 k = ls + 1u; k < le; ++k) {
                        if (src[k] < '0' || src[k] > '9') { ok = 0u; break; }
                        num = num * 10u + (u32)(src[k] - '0');
                        if (num > CLOUD_COUNT) { ok = 0u; break; }
                    }
                    if (ok && num >= 1u && num <= CLOUD_COUNT) {
                        idx = (c0 == 'C' || c0 == 'c') ? (num - 1u) : (FILM_START + num - 1u);
                        vstart = sep + 1u;
                    }
                } else {
                    u32 num = 0u, ok = 1u;
                    for (u32 k = ls; k < le; ++k) {
                        if (src[k] < '0' || src[k] > '9') { ok = 0u; break; }
                        num = num * 10u + (u32)(src[k] - '0');
                        if (num > TOTAL_PROFILES) { ok = 0u; break; }
                    }
                    if (ok && num >= 1u && num <= TOTAL_PROFILES) {
                        idx = num - 1u;
                        vstart = sep + 1u;
                    }
                }
            }
        }
        if (idx == 0xFFFFFFFFu) {
            if (seq >= TOTAL_PROFILES) continue;
            idx = seq++;
        }

        while (vstart < end && (src[vstart] == ' ' || src[vstart] == '\t')) vstart++;
        u8 tmp[CUSTOM_NAME_MAX_LEN + 1u];
        u32 out_len = 0u;
        for (u32 k = vstart; k < end && out_len < CUSTOM_NAME_MAX_LEN; ++k) {
            u8 ch = src[k];
            if (ch >= 0x20u && ch <= 0x7Eu) tmp[out_len++] = ch;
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
    if (!call || !call->env || !call->env->cam_state) return CP_ERR_ARG;
    switch (call->op) {
    case CP_OP_APPLY:          return do_apply(call->env, call->profile_id, call->flags);
    case CP_OP_PAUSE:          return do_pause(call->env, call->flags);
    case CP_OP_RESUME:         return do_resume(call->env, call->flags);
    case CP_OP_SYNC_CURRENT:   return do_sync_current(call->env, 1u);
    case CP_OP_RESET_CURRENT:  return do_reset_current(call->env, call->flags);
    case CP_OP_CYCLE_WM:       return do_cycle_wm(call->env);
    case CP_OP_PARSE_NAMES:    return do_parse_names(call->env, call->profile_id, call->flags);
    case CP_OP_LOAD_CFG:       return do_load_cfg(call->env, call->profile_id, call->flags);
    case CP_OP_CHECK_MODIFIED: return do_check_modified(call->env);
    default:                   return CP_ERR_ARG;
    }
}
