/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
 * Copyright (c) 2026 HaloLab Z30 contributors
 *
 * HaloLab Z30 5 GHz Wi-Fi STA high-speed TCP/UDP service (Z30 C 1.20).
 *
 * - TCP server on port 15741 (single client, 32 KiB 64B-aligned I/O buffer, CRC-32)
 * - UDP discovery beacon on port 15742 (64-byte "HLZ3" packet every 1 s)
 * - Reads up to 4 Wi-Fi networks from A:\Z30\STA_WIFI.CONF (fallback A:\Z30\LINUX\WIFI.CONF)
 * - Mutual exclusion with stock radio (0xC1811A30) and Quick Share busy flag
 * - Holds awake slot 5 while running; idle timeout (2m / 5m / Always ON) cleanly powers off
 * - Position-independent Thumb-2 with zero .data/.bss/.got/.plt; all state lives in struct sta_state.
 */
#include <stdint.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int32_t i32;

#define CACHE_ALIGNED __attribute__((aligned(64)))

#define HL_TCP_PORT       15741u
#define HL_UDP_PORT       15742u
#define HL_REQ_MAGIC      0x31534C48u  /* "HLS1" */
#define HL_RESP_MAGIC     0x31524C48u  /* "HLR1" */
#define HL_BEACON_MAGIC   0x335A4C48u  /* "HLZ3" */
#define HL_CALL_MAGIC     0x4C434C48u  /* "HLCL" */
#define HL_PROTO_VER      1u

#define HL_ST_OK          0u
#define HL_ST_PARAM       1u
#define HL_ST_IO          2u
#define HL_ST_CRC         3u
#define HL_ST_BUSY        4u
#define HL_ST_NOT_FOUND   5u
#define HL_ST_STATE       6u

#define HL_CMD_PING            0x01u
#define HL_CMD_LIST_PHOTOS     0x02u
#define HL_CMD_READ_THUMB      0x03u
#define HL_CMD_READ_FILE       0x04u
#define HL_CMD_BEGIN_WRITE     0x05u
#define HL_CMD_WRITE_CHUNK     0x06u
#define HL_CMD_COMMIT_WRITE    0x07u
#define HL_CMD_ABORT_WRITE     0x08u
#define HL_CMD_RELOAD_MASK     0x09u
#define HL_CMD_STAT_LIVE_BATCH 0x0Au
#define HL_CMD_READ_LIVE_CHUNK 0x0Bu
#define HL_CMD_SHUTDOWN_STA    0x0Cu
#define HL_CMD_GRAB_LV         0x0Du
#define HL_CMD_LV_JPEG_START   0x0Eu
#define HL_CMD_LV_JPEG_STOP    0x0Fu
#define HL_CMD_LV_JPEG_GRAB    0x10u
#define HL_CMD_AF_DRIVE        0x11u
#define HL_CMD_CAPTURE         0x12u
#define HL_CMD_PARAM_GET       0x13u
#define HL_CMD_PARAM_SET       0x14u
#define HL_CMD_IMENU_GET       0x15u
#define HL_CMD_IMENU_SET       0x16u
#define HL_CMD_SLOT_OP         0x17u
#define HL_CMD_MODELOOK_GET    0x18u

#define HL_LIST_FLAG_MTIME_V2  0x0001u
#define HL_MOVIE_MODE_RAM      0xC2501718u  /* == 2 表示录像模式 */
#define HL_FOCUS_MODE_RAM      0xC237C7F9u  /* 1=AF-S, 2=AF-C, 3=AF-A, 4=AF-F, 0=MF */

#define HL_LCD_SRC_W           720u
#define HL_LCD_H_MIN           270u
#define HL_LCD_H_MAX           480u

#define HL_KIND_NP3        1u
#define HL_KIND_LUT        2u
#define HL_KIND_NAMES      3u
#define HL_KIND_POSE       4u
#define HL_KIND_SHUTTER    5u
#define HL_KIND_POSE_NAMES 6u
#define HL_KIND_CAMS_CFG   7u
#define HL_KIND_STA_WIFI   8u
#define HL_KIND_QS_PHONES  9u
#define HL_KIND_WL_PATCH   0x100u

#define HL_RELOAD_POSE     (1u << 0)
#define HL_RELOAD_NP3      (1u << 1)
#define HL_RELOAD_LUT      (1u << 2)
#define HL_RELOAD_CAMS     (1u << 3)
#define HL_RELOAD_SOUND    (1u << 4)

#define HL_MAX_FILE_BYTES  (80u * 1024u * 1024u)
#define HL_IO_BYTES        32768u
#define HL_THUMB_MAX       65536u
#define HL_MAX_NETS        4u
#define HL_EVENT_COUNT     15u
#define HL_ROW_BYTES       28u
#define HL_AWAKE_NUM       5u

#define HL_AF_INET         2
#define HL_SOCK_STREAM     1
#define HL_SOCK_DGRAM      2
#define HL_SOL_SOCKET      0xFFFFu
#define HL_SO_BROADCAST    0x0020u
#define HL_SO_SNDBUF       0x1001u
#define HL_SO_SNDTIMEO     0x1005u
#define HL_SO_RCVTIMEO     0x1006u
#define HL_WIFI_OK         2u
#define HL_PHOTO_OK        0x04370080u
#define HL_BEFORE          1u

/* Entry commands called by stubs */
enum {
    ENT_TOGGLE = 0,
    ENT_RUN = 1,
    ENT_TASK = 2,
    ENT_WIFI_EVT = 3,
    ENT_STOP = 4,
    ENT_CYCLE_NET = 5,
    ENT_CYCLE_IDLE = 6,
    ENT_REFRESH_UI = 7,
    ENT_START = 8,
    ENT_BOOT_TICK = 9,
    ENT_TOGGLE_AUTOBOOT = 10,
    ENT_PARAM_GET = 11,
    ENT_PARAM_SET = 12,
    ENT_IMENU_GET = 13,
    ENT_IMENU_SET = 14,
    ENT_SLOT_OP = 15,
    ENT_MODELOOK_GET = 16,
};

struct hl_req_hdr {
    u32 magic;
    u16 cmd;
    u16 flags;
    u32 p0;
    u32 p1;
    u32 payload_len;
};

struct hl_resp_hdr {
    u32 magic;
    u16 status;
    u16 flags;
    u32 aux;
    u32 payload_len;
};

struct hl_net_entry {
    char ssid[36];
    char psk[68];
    char name[24];
};

/* All ROM / loader / cross-module hooks live here so Unicorn tests can swap them cleanly. */
struct sta_env {
    u32 resident_id;
    u32 build_tag_ptr;
    u32 qs_busy_ptr;        /* optional pointer to quick_share state->busy (u32) */
    u32 fn_reload_cams;
    u32 fn_reload_np3;
    u32 fn_reload_lut;
    u32 fn_reload_sound;
    u32 fn_pose_load;
    u32 fs_success;
    u32 fs_create;
    /* Addresses of ROM functions & globals (Thumb bit set for callables) */
    u32 radio_running_ptr;  /* 0xC1811A30 */
    u32 wifi_events_ptr;    /* 0xC1D80BBC */
    u32 ms_clock_ptr;       /* 0xC18EB098 */
    u32 core_connect_ptr;   /* 0xC1093490 (0 = skip ARP patch) */
    u32 core_forget_fn;     /* 0xC107CF5F */
    u32 fn_sleep_ms;
    u32 fn_awake_hold;
    u32 fn_awake_release;
    u32 fn_event_create;
    u32 fn_event_post;
    u32 fn_event_dispatch;
    u32 fn_task_build;
    u32 fn_task_start;
    u32 fn_wifi_boot;
    u32 fn_wifi_power;
    u32 fn_wifi_country;
    u32 fn_wifi_init;
    u32 fn_wifi_deinit;
    u32 fn_wifi_connect;
    u32 fn_wifi_disconnect;
    u32 fn_wifi_netif_up;
    u32 fn_sock_socket;
    u32 fn_sock_bind;
    u32 fn_sock_listen;
    u32 fn_sock_accept;
    u32 fn_sock_connect;
    u32 fn_sock_send;
    u32 fn_sock_sendto;
    u32 fn_sock_recv;
    u32 fn_sock_close;
    u32 fn_sock_setopt;
    u32 fn_sock_getsockname;
    u32 fn_sock_select;
    u32 fn_sock_errno;
    u32 fn_cache_clean;
    u32 fn_cache_discard;
    u32 fn_file_set_path;
    u32 fn_file_open;
    u32 fn_file_read;
    u32 fn_file_close;
    u32 fn_fd_write;
    u32 fn_fd_close;
    u32 fn_file_delete;
    u32 fn_file_rename;
    u32 fn_raw_open;
    u32 fn_raw_read;
    u32 fn_raw_seek;
    u32 fn_raw_close;
    u32 fn_photo_folder;
    u32 fn_photo_step;
    u32 fn_photo_record;
    u32 fn_photo_path;
    u32 fn_photo_release;
    u32 no_cb_ptr;
    u32 lcd_base;           /* 0x20144000 on real Z30 C 1.20 */
    u32 fn_range_service;   /* 0x10035AAC ARM mode (even address, never | 1) */
    u32 fn_lv_prep;         /* 0x1020A523 Thumb */
    u32 fn_lv_start;        /* 0x1020A47B Thumb */
    u32 fn_lv_stop;         /* 0x1020A54D Thumb */
    u32 fn_lv_stop_tail;    /* 0x1020B571 Thumb */
    u32 fn_lv_get_frame;    /* 0x1020B2C1 Thumb */
    u32 fn_af_drive;        /* 0x1020AD39 Thumb */
    u32 fn_shutter;         /* 0x1020A631 Thumb */
    u32 lv_cb_cell;         /* 0xC18CACA0 */
    u32 af_cb_cell;         /* 0xC18CAA00 */
    u32 shutter_cb_cell;    /* 0xC18CA9E4 */
    u32 fn_setting_get;     /* ROM 0x10465985 (Thumb) */
    u32 fn_setting_set;     /* ROM 0x10465991 (Thumb) */
    u32 fn_af_area_set;     /* ROM 0x1042B2D9 (Thumb): r0 = base * 100 + sub */
    u32 fn_lv_refresh;      /* ROM 0x100AA665 (Thumb): (0, 0xC23469BC) */
    u32 ptr_plut_state;     /* optional direct photo_lut state ptr */
    u32 fn_plut_get;        /* plut_get | 1 */
    u32 fn_plut_save;       /* plut_save | 1 */
    u32 fn_plut_preview;    /* plut_core + 17 | 1 or 0 */
    u32 fn_tonemode_get;    /* tonemode_get | 1 (0 if absent) */
    u32 fn_face_v2_get;     /* face_v2 state getter | 1 (0 if absent) */
    u32 fn_bird_v1_get;     /* bird_v1 state getter | 1 (0 if absent) */
    u32 fn_live_photo_get;  /* live_photo state getter | 1 (0 if absent) */
    u32 fn_cam_state_get;   /* camera_profile state getter | 1 */
    u32 fn_fn_scene_get;    /* Fn scene state/config getter | 1 */
    u32 fn_fn_scene_save;   /* Fn scene save function | 1 */
    u32 fn_fnkey_get;       /* fn_zebra fnkey_get() (+0 zebra, +8 plut, +12 starlight) | 1 */
    u32 fn_fnkey_save;      /* fn_zebra fnkey_save() | 1 */
    u32 fn_cam_apply;       /* camera_profile apply(id 0..63, flags) | 1 */
    u32 fn_cam_pause;       /* camera_profile pause(0, flags) | 1 */
    u32 fn_live_photo_save; /* live_photo live_save() | 1 */
    u32 fn_tonemode_save;   /* tone_mode tonemode_save() | 1 */
    u32 fn_pose_get;        /* pose_guide pose_get() | 1 */
    u32 fn_pose_save;       /* pose_guide pose_save() | 1 */
    u32 fn_imenu_state;     /* imenu_page2 imenu_state() (+4 codes, +28 overrides) | 1 */
    u32 fn_imenu_save;      /* imenu_page2 imenu_save() (WIM2 page 2) | 1 */
    u32 fn_imenu_save1;     /* imenu_page2 imenu_save1() (WIM1 page 1 overrides) | 1 */
    u32 fn_sound_get;       /* shutter_sound get() (main sound state ptr) | 1 */
    u32 fn_half_select;     /* shutter_sound half_select(choice 0..6, main) | 1 */
    u32 fn_sound_save;      /* shutter_sound save_settings() | 1 */
    u32 fn_modelook_get;    /* mode_look_memory modelook_get() | 1 */
    u32 fn_modelook_save;   /* mode_look_memory modelook_save() | 1 */
    u32 fn_modelook_apply;  /* mode_look_memory apply_mode(dial 0..10) | 1 */
    u32 fn_np3_get;         /* cloud_np3 np3_get() | 1 */
    u32 fn_np3_preview;     /* cloud_np3 core + 5 | 1 */
};

struct sta_state {
    u32 on_event;           /* +0  stub calling ENT_RUN */
    u32 task_entry;         /* +4  stub calling ENT_TASK */
    u32 on_wifi;            /* +8  stub calling ENT_WIFI_EVT */
    volatile u32 busy;      /* +12 1 while STA worker is active */
    volatile u32 stop_req;  /* +16 1 to stop cleanly */
    u32 task_state;         /* +20 0 none, 1 ok, 2 failed */
    u32 net_choice;         /* +24 0=Auto(1..4), 1..4=fixed slot */
    u32 idle_mode;          /* +28 0=2min, 1=5min, 2=Always ON */
    char status[HL_ROW_BYTES];     /* +32 */
    char switch_txt[HL_ROW_BYTES]; /* +60 */
    char net_txt[HL_ROW_BYTES];    /* +88 */
    char idle_txt[HL_ROW_BYTES];   /* +116 */
    u8 local_ip[4];         /* +144 */
    u32 connected;          /* +148 1 when STA DHCP is up */
    u32 client_active;      /* +152 */
    u32 last_active_ms;     /* +156 */
    u32 pending_reload;     /* +160 */
    char autoboot_txt[HL_ROW_BYTES]; /* +164 */
    u32 auto_boot;          /* +192 1=ON (default), 0=OFF */
    u32 boot_done;          /* +196 1 once ENT_BOOT_TICK ran */
    u32 boot_attempt;       /* +200 1 during auto-boot fast probe */
    u32 start_ms;           /* +204 timestamp when worker started */
    u32 net_count;
    u32 active_net_idx;
    volatile u32 init_res;
    volatile u32 joined_done;
    volatile i32 joined_err;
    volatile u32 addr_res;
    volatile u32 answered;
    volatile u32 answer_res;
    int32_t listen_fd;
    int32_t udp_fd;
    int32_t client_fd;
    u32 lv_jpeg_active;
    /* Active write transaction */
    u32 wr_active;
    u32 wr_open;
    u32 wr_kind;
    u32 wr_slot;
    u32 wr_total;
    u32 wr_written;
    u32 wr_exp_crc;
    u32 wr_crc;
    u32 wr_fobj[12];
    char wr_dst[48];
    char wr_tmp[48];
    /* Cached helpers */
    void (*saved_events[HL_EVENT_COUNT])(void);
    u32 config[7];
    u32 fobj[12];
    char active_ssid[36];
    char text[512];
    struct hl_net_entry nets[HL_MAX_NETS];
    /* Cache-line aligned IPC / DMA buffers */
    u32 task[32] CACHE_ALIGNED;
    struct {
        char ssid[36];
        u32 security;
        char password[68];
    } wifi CACHE_ALIGNED;
    struct {
        u8 ip[4], mask[4], dhcp, pad[3];
    } netif CACHE_ALIGNED;
    u8 addr[64] CACHE_ALIGNED;
    u8 baddr[64] CACHE_ALIGNED;
    u8 beacon[64] CACHE_ALIGNED;
    u32 timeout[16] CACHE_ALIGNED;
    u32 ready[16] CACHE_ALIGNED;
    u32 length[16] CACHE_ALIGNED;
    u32 forget[16] CACHE_ALIGNED;
    u32 forgot[16] CACHE_ALIGNED;
    u8 resp_hdr[64] CACHE_ALIGNED;
    u8 head_buf[2048] CACHE_ALIGNED;
    u8 io_buf[HL_IO_BYTES] CACHE_ALIGNED;
};

static void mzero(void *dst, u32 n) {
    u8 *p = (u8 *)dst;
    for (u32 i = 0; i < n; ++i) p[i] = 0;
}

static void mcopy(void *dst, const void *src, u32 n) {
    u8 *d = (u8 *)dst;
    const u8 *s = (const u8 *)src;
    for (u32 i = 0; i < n; ++i) d[i] = s[i];
}

static u32 slen(const char *s) {
    u32 n = 0;
    while (s[n]) ++n;
    return n;
}

static void scopy(char *dst, const char *src, u32 cap) {
    u32 i = 0;
    while (i + 1u < cap && src[i]) {
        dst[i] = src[i];
        ++i;
    }
    dst[i] = 0;
}

static void sapp_c(char *dst, u32 cap, u32 *pos, char ch) {
    if (*pos + 1u < cap) dst[(*pos)++] = ch;
}

static void sapp_s(char *dst, u32 cap, u32 *pos, const char *s) {
    if (!s) return;
    while (*s && *pos + 1u < cap) dst[(*pos)++] = *s++;
}

static void sapp_u32(char *dst, u32 cap, u32 *pos, u32 v) {
    char t[12];
    u32 n = 0;
    if (!v) {
        sapp_c(dst, cap, pos, '0');
        return;
    }
    while (v && n < 12u) {
        t[n++] = (char)('0' + v % 10u);
        v /= 10u;
    }
    while (n) sapp_c(dst, cap, pos, t[--n]);
}

static void sapp_i32(char *dst, u32 cap, u32 *pos, i32 v) {
    if (v < 0) {
        sapp_c(dst, cap, pos, '-');
        sapp_u32(dst, cap, pos, 0u - (u32)v);
    } else {
        sapp_u32(dst, cap, pos, (u32)v);
    }
}

static void sapp_hex8(char *dst, u32 cap, u32 *pos, u32 v) {
    static const char H[] = "0123456789abcdef";
    for (int sh = 28; sh >= 0; sh -= 4) {
        sapp_c(dst, cap, pos, H[(v >> (u32)sh) & 0xFu]);
    }
}

static void sapp_ip(char *dst, u32 cap, u32 *pos, const u8 ip[4]) {
    for (u32 i = 0; i < 4u; ++i) {
        if (i) sapp_c(dst, cap, pos, '.');
        sapp_u32(dst, cap, pos, ip[i]);
    }
}

static u32 crc32_upd(u32 crc, const u8 *buf, u32 len) {
    for (u32 i = 0; i < len; ++i) {
        crc ^= buf[i];
        for (u32 b = 0; b < 8u; ++b) {
            u32 mask = -(crc & 1u);
            crc = (crc >> 1) ^ (0xEDB88320u & mask);
        }
    }
    return crc;
}

static u32 rd_u32_le(const u8 *p) {
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}

static void wr_u32_le(u8 *p, u32 v) {
    p[0] = (u8)v;
    p[1] = (u8)(v >> 8);
    p[2] = (u8)(v >> 16);
    p[3] = (u8)(v >> 24);
}

static void wr_u16_le(u8 *p, u16 v) {
    p[0] = (u8)v;
    p[1] = (u8)(v >> 8);
}

static u32 now_ms(const struct sta_env *env) {
    return *(volatile u32 *)(uintptr_t)env->ms_clock_ptr;
}

static void sleep_ms(const struct sta_env *env, u32 ms) {
    ((void (*)(u32))(uintptr_t)env->fn_sleep_ms)(ms);
}

static void cache_clean(const struct sta_env *env, const void *p, u32 n) {
    if (env->fn_cache_clean) ((void (*)(const void *, u32))(uintptr_t)env->fn_cache_clean)(p, n);
}

static void cache_discard(const struct sta_env *env, void *p, u32 n) {
    if (env->fn_cache_discard) ((void (*)(void *, u32))(uintptr_t)env->fn_cache_discard)(p, n);
}

static void set_status(struct sta_state *s, const char *txt) {
    scopy(s->status, txt, HL_ROW_BYTES);
    s->status[HL_ROW_BYTES - 1u] = 0;
}

static void set_status_ip(struct sta_state *s, const u8 ip[4]) {
    u32 pos = 0;
    sapp_s(s->status, HL_ROW_BYTES, &pos, "IP ");
    sapp_ip(s->status, HL_ROW_BYTES, &pos, ip);
    s->status[pos] = 0;
}

static void set_status_ip_err(struct sta_state *s, const u8 ip[4]) {
    u32 pos = 0;
    sapp_s(s->status, HL_ROW_BYTES, &pos, "IP ");
    sapp_ip(s->status, HL_ROW_BYTES, &pos, ip);
    sapp_s(s->status, HL_ROW_BYTES, &pos, " E");
    s->status[pos] = 0;
}

static void set_status_accepted(struct sta_state *s, const u8 ip[4]) {
    u32 pos = 0;
    sapp_s(s->status, HL_ROW_BYTES, &pos, "AC ");
    sapp_ip(s->status, HL_ROW_BYTES, &pos, ip);
    s->status[pos] = 0;
}

static void set_status_connected(struct sta_state *s, const u8 ip[4]) {
    u32 pos = 0;
    sapp_s(s->status, HL_ROW_BYTES, &pos, "OK ");
    sapp_ip(s->status, HL_ROW_BYTES, &pos, ip);
    s->status[pos] = 0;
}

static void update_ui_texts(struct sta_state *s) {
    if (s->busy && s->connected) {
        scopy(s->switch_txt, "ON (Stop)", HL_ROW_BYTES);
    } else if (s->busy) {
        scopy(s->switch_txt, "Starting...", HL_ROW_BYTES);
    } else {
        scopy(s->switch_txt, "OFF (Start)", HL_ROW_BYTES);
    }
    if (s->net_choice == 0u) {
        scopy(s->net_txt, "Auto (1-4)", HL_ROW_BYTES);
    } else {
        u32 pos = 0;
        sapp_s(s->net_txt, HL_ROW_BYTES, &pos, "Net ");
        sapp_u32(s->net_txt, HL_ROW_BYTES, &pos, s->net_choice);
        s->net_txt[pos] = 0;
    }
    if (s->idle_mode == 0u) scopy(s->idle_txt, "2 min", HL_ROW_BYTES);
    else if (s->idle_mode == 1u) scopy(s->idle_txt, "5 min", HL_ROW_BYTES);
    else scopy(s->idle_txt, "Always ON", HL_ROW_BYTES);
    scopy(s->autoboot_txt, s->auto_boot ? "ON" : "OFF", HL_ROW_BYTES);
}

static u32 idle_limit_ms(const struct sta_state *s) {
    if (s->idle_mode == 0u) return 120000u;
    if (s->idle_mode == 1u) return 300000u;
    return 0u; /* Always ON */
}

static int file_open_obj(const struct sta_env *env, u32 obj[12], const char *path, u32 mode) {
    mzero(obj, 48u);
    obj[2] = 0xFFFFFFFFu;
    ((void (*)(void *, const char *))(uintptr_t)env->fn_file_set_path)(obj, path);
    u32 rc = ((u32 (*)(void *, u32, u32))(uintptr_t)env->fn_file_open)(obj, mode, 0u);
    if (rc == env->fs_success && (i32)obj[2] >= 0) return 1;
    if ((i32)obj[2] >= 0) ((u32 (*)(u32))(uintptr_t)env->fn_fd_close)(obj[2]);
    obj[2] = 0xFFFFFFFFu;
    return 0;
}

static void file_close_obj(const struct sta_env *env, u32 obj[12]) {
    ((u32 (*)(void *))(uintptr_t)env->fn_file_close)(obj);
    obj[2] = 0xFFFFFFFFu;
}

static u32 read_text_file(const struct sta_env *env, struct sta_state *s, const char *path) {
    u32 got = 0;
    if (!file_open_obj(env, s->fobj, path, 0u)) return 0;
    ((u32 (*)(void *, void *, u32, u32 *))(uintptr_t)env->fn_file_read)(
        s->fobj, s->text, sizeof(s->text) - 1u, &got);
    file_close_obj(env, s->fobj);
    if (got >= sizeof(s->text) - 1u) got = sizeof(s->text) - 1u;
    s->text[got] = 0;
    return got;
}

static void load_autoboot_cfg(const struct sta_env *env, struct sta_state *s) {
    u32 n = read_text_file(env, s, "A:\\Z30\\WL-STA.CFG");
    if (n > 0u && s->text[0] == '0') {
        s->auto_boot = 0u;
    } else {
        s->auto_boot = 1u;
    }
    scopy(s->autoboot_txt, s->auto_boot ? "ON" : "OFF", HL_ROW_BYTES);
}

static void save_autoboot_cfg(const struct sta_env *env, struct sta_state *s) {
    const char path[] = "A:\\Z30\\WL-STA.CFG";
    const char tmp[] = "A:\\Z30\\WL-STAC.TMP";
    u8 val = (u8)(s->auto_boot ? '1' : '0');
    u32 wrote = 0u;
    if (!file_open_obj(env, s->fobj, tmp, env->fs_create)) return;
    u32 rc = ((u32 (*)(u32, const void *, u32, u32 *))(uintptr_t)env->fn_fd_write)(
        s->fobj[2], &val, 1u, &wrote);
    file_close_obj(env, s->fobj);
    if (rc == 0u && wrote == 1u) {
        ((u32 (*)(const char *))(uintptr_t)env->fn_file_delete)(path);
        (void)((u32 (*)(const char *, const char *))(uintptr_t)env->fn_file_rename)(tmp, path);
    } else {
        ((u32 (*)(const char *))(uintptr_t)env->fn_file_delete)(tmp);
    }
}

static int starts_with(const char *p, const char *end, const char *prefix) {
    while (*prefix) {
        if (p >= end || *p != *prefix) return 0;
        ++p;
        ++prefix;
    }
    return 1;
}

static void copy_span(char *dst, u32 cap, const char *a, const char *b) {
    u32 i = 0;
    while (a < b && i + 1u < cap) {
        dst[i++] = *a++;
    }
    dst[i] = 0;
}

/* Parse A:\Z30\STA_WIFI.CONF (SSID=...\tPSK=...\tNAME=...) or fallback A:\Z30\LINUX\WIFI.CONF */
static u32 load_wifi_configs(const struct sta_env *env, struct sta_state *s) {
    const char sta_path[] = "A:\\Z30\\STA_WIFI.CONF";
    const char old_path[] = "A:\\Z30\\LINUX\\WIFI.CONF";
    mzero(s->nets, sizeof(s->nets));
    s->net_count = 0;

    u32 n = read_text_file(env, s, sta_path);
    if (n > 0u) {
        const char *p = s->text;
        if (n >= 3u && (u8)p[0] == 0xEFu && (u8)p[1] == 0xBBu && (u8)p[2] == 0xBFu) p += 3;
        while (*p && s->net_count < HL_MAX_NETS) {
            while (*p == '\r' || *p == '\n' || *p == ' ' || *p == '\t') ++p;
            if (!*p) break;
            const char *ls = p;
            while (*p && *p != '\r' && *p != '\n') ++p;
            const char *le = p;
            if (*ls == '#') continue;

            struct hl_net_entry *ne = &s->nets[s->net_count];
            const char *q = ls;
            while (q < le) {
                while (q < le && (*q == '\t' || *q == ' ')) ++q;
                const char *fs = q;
                while (q < le && *q != '\t') ++q;
                const char *fe = q;
                if (starts_with(fs, fe, "SSID=")) {
                    copy_span(ne->ssid, sizeof(ne->ssid), fs + 5, fe);
                } else if (starts_with(fs, fe, "PSK=")) {
                    copy_span(ne->psk, sizeof(ne->psk), fs + 4, fe);
                } else if (starts_with(fs, fe, "NAME=")) {
                    copy_span(ne->name, sizeof(ne->name), fs + 5, fe);
                }
            }
            if (ne->ssid[0] != 0) s->net_count++;
        }
        if (s->net_count > 0u) return s->net_count;
    }

    /* Fallback: legacy A:\Z30\LINUX\WIFI.CONF (line 1 = SSID, line 2 = PSK) */
    n = read_text_file(env, s, old_path);
    if (n > 0u) {
        const char *p = s->text;
        const char *l1 = p;
        while (*p && *p != '\r' && *p != '\n') ++p;
        const char *l1e = p;
        if (*p == '\r') ++p;
        if (*p == '\n') ++p;
        const char *l2 = p;
        while (*p && *p != '\r' && *p != '\n') ++p;
        const char *l2e = p;
        copy_span(s->nets[0].ssid, sizeof(s->nets[0].ssid), l1, l1e);
        copy_span(s->nets[0].psk, sizeof(s->nets[0].psk), l2, l2e);
        if (s->nets[0].ssid[0] != 0) {
            scopy(s->nets[0].name, s->nets[0].ssid, sizeof(s->nets[0].name));
            s->net_count = 1u;
            return 1u;
        }
    }
    return 0u;
}

static void forget_old_addresses(const struct sta_env *env, struct sta_state *s) {
    static const u16 code[18] = {
        0xB508, 0xA802, 0x4B07, 0x4798,
        0x4907, 0x680A, 0x3201, 0x600A, 0x6048,
        0xBC08, 0xBC01,
        0x68A8, 0x2104, 0x466A, 0x47A0,
        0x4903, 0x4708, 0xBF00,
    };
    if (!env->core_connect_ptr || !env->core_forget_fn) return;
    volatile u32 *cc = (volatile u32 *)(uintptr_t)env->core_connect_ptr;
    u32 target = (u32)(uintptr_t)s->forget | 1u;
    cache_discard(env, (void *)((u32)(uintptr_t)cc & ~63u), 64u);
    if (cc[0] == 0x47084900u && cc[1] == target) return;
    if (cc[0] != 0x210468A8u || cc[1] != 0x47A0466Au) return;
    for (u32 i = 0; i < 9u; ++i) {
        s->forget[i] = (u32)code[2u * i] | ((u32)code[2u * i + 1u] << 16);
    }
    s->forget[9] = env->core_forget_fn;
    s->forget[10] = (u32)(uintptr_t)s->forgot;
    s->forget[11] = ((u32)(uintptr_t)cc + 8u) | 1u;
    s->forgot[0] = s->forgot[1] = 0;
    cache_clean(env, s->forget, 64u);
    cache_clean(env, s->forgot, 64u);
    cc[0] = 0x47084900u;
    cc[1] = target;
    cache_clean(env, (const void *)((u32)(uintptr_t)cc & ~63u), 64u);
}

static void wifi_event_cb(struct sta_state *s, u32 event, u32 result) {
    if (event == 0x7000u) s->init_res = result + 1u;
    if (event == 0x900Eu) {
        s->joined_err = (i32)result;
        __asm__ volatile("dmb sy" ::: "memory");
        s->joined_done = 1u;
    }
    if (event >= 0x900Bu && event <= 0x900Du) s->addr_res = event - 0x900Au;
    if (event == 0x700Du || event == 0x700Eu || event == 0x700Fu) {
        s->answer_res = result;
        __asm__ volatile("dmb sy" ::: "memory");
        s->answered = event + 1u;
    }
}

static int probe_local_ip(const struct sta_env *env, struct sta_state *s) {
    int fd = ((int (*)(int, int, int))(uintptr_t)env->fn_sock_socket)(HL_AF_INET, HL_SOCK_DGRAM, 0);
    if (fd < 1 || fd > 32) return 0;
    mzero(s->addr, 16u);
    s->addr[0] = 16u;
    s->addr[1] = HL_AF_INET;
    s->addr[2] = 0;
    s->addr[3] = 53u;
    s->addr[4] = 8u;
    s->addr[5] = 8u;
    s->addr[6] = 8u;
    s->addr[7] = 8u;
    int rc = ((int (*)(int, const void *, u32))(uintptr_t)env->fn_sock_connect)(fd, s->addr, 16u);
    int ok = 0;
    if (rc == 0) {
        mzero(s->baddr, 64u);
        s->length[0] = 16u;
        cache_clean(env, s->length, 64u);
        if (((int (*)(int, void *, u32 *))(uintptr_t)env->fn_sock_getsockname)(fd, s->baddr, s->length) == 0) {
            cache_discard(env, s->baddr, 64u);
            if (s->baddr[4] != 0u) {
                for (u32 i = 0; i < 4u; ++i) s->local_ip[i] = s->baddr[4u + i];
                ok = 1;
            }
        }
    }
    ((int (*)(int))(uintptr_t)env->fn_sock_close)(fd);
    return ok;
}

static int wifi_connect_any(const struct sta_env *env, struct sta_state *s) {
    void (*volatile *ev_tbl)(void) = (void (*volatile *)(void))(uintptr_t)env->wifi_events_ptr;
    void *cb = (void *)(uintptr_t)s->on_wifi;
    void *no_cb = (void *)(uintptr_t)env->no_cb_ptr;

    s->init_res = s->joined_done = s->addr_res = 0;
    s->joined_err = 0;
    for (u32 i = 0; i < HL_EVENT_COUNT; ++i) {
        s->saved_events[i] = ev_tbl[i];
        ev_tbl[i] = (void (*)(void))(uintptr_t)s->on_wifi;
    }

    ((u32 (*)(void))(uintptr_t)env->fn_wifi_boot)();
    ((u32 (*)(const char *, int, void *))(uintptr_t)env->fn_wifi_country)("US", -1, no_cb);
    sleep_ms(env, 100u);
    u32 rc = ((u32 (*)(u32, void *))(uintptr_t)env->fn_wifi_init)(0u, no_cb);
    if (rc != HL_WIFI_OK) {
        set_status(s, "Fail: init");
        goto restore_err;
    }
    sleep_ms(env, 250u);
    forget_old_addresses(env, s);

    u32 first = 0u, last = s->net_count;
    if (s->net_choice >= 1u && s->net_choice <= s->net_count) {
        first = s->net_choice - 1u;
        last = s->net_choice;
    } else if (s->net_choice > s->net_count) {
        set_status(s, "No net slot");
        goto restore_err;
    }

    int joined = 0;
    u32 max_rounds = 2u;
    int fail_stage = 0; /* 1=conn, 2=join_err, 3=netif, 4=dhcp */
    i32 fail_code = 0;
    for (u32 idx = first; idx < last && !s->stop_req && !joined; ++idx) {
        struct hl_net_entry *ne = &s->nets[idx];
        mzero(&s->wifi, sizeof(s->wifi));
        scopy(s->wifi.ssid, ne->ssid, sizeof(s->wifi.ssid));
        scopy(s->wifi.password, ne->psk, sizeof(s->wifi.password));
        s->wifi.security = ne->psk[0] ? 1u : 0u;
        cache_clean(env, &s->wifi, sizeof(s->wifi));

        mzero(&s->netif, sizeof(s->netif));
        s->netif.dhcp = 1u;
        cache_clean(env, &s->netif, sizeof(s->netif));

        set_status(s, "Joining Wi-Fi...");
        for (u32 round = 0; round < max_rounds && !s->stop_req; ++round) {
            s->joined_done = 0u;
            s->joined_err = 0;
            s->addr_res = 0u;
            /* Stage A: poll CYW43455 SDIO firmware until connect request is accepted (up to 6 s). */
            rc = 0xFFFFFFFFu;
            for (u32 i = 0; i < 24u && !s->stop_req; ++i) {
                rc = ((u32 (*)(const void *, void *))(uintptr_t)env->fn_wifi_connect)(&s->wifi, cb);
                if (rc == HL_WIFI_OK) break;
                sleep_ms(env, 250u);
            }
            if (rc != HL_WIFI_OK) {
                fail_stage = 1;
                fail_code = (i32)rc;
                if (round + 1u < max_rounds && !s->stop_req) sleep_ms(env, 500u);
                continue;
            }

            /* Stage B: poll netif_up (up to 10 s, matching free_wifi.c/tcp_test.c) while waiting for WPA2 assoc. */
            rc = 0xFFFFFFFFu;
            int join_failed = 0;
            i32 join_err = 0;
            for (u32 i = 0; i < 40u && !s->stop_req; ++i) {
                if (s->joined_done && s->joined_err != 0) {
                    join_failed = 1;
                    join_err = s->joined_err;
                    break;
                }
                rc = ((u32 (*)(const void *, void *))(uintptr_t)env->fn_wifi_netif_up)(&s->netif, cb);
                if (rc == HL_WIFI_OK) break;
                sleep_ms(env, 250u);
            }
            if (join_failed) {
                fail_stage = 2;
                fail_code = join_err;
                if (round + 1u < max_rounds && !s->stop_req) sleep_ms(env, 500u);
                continue;
            }
            if (rc != HL_WIFI_OK) {
                fail_stage = 3;
                fail_code = (i32)rc;
                if (round + 1u < max_rounds && !s->stop_req) sleep_ms(env, 500u);
                continue;
            }

            /* Stage C: wait for DHCP address (up to 6 s), also probing local IP after 1 s. */
            set_status(s, "Getting IP...");
            int got_ip = 0;
            for (u32 i = 0; i < 24u && !s->stop_req; ++i) {
                if (s->addr_res == 1u) {
                    got_ip = 1;
                    break;
                }
                if (i >= 4u && probe_local_ip(env, s)) {
                    got_ip = 1;
                    break;
                }
                sleep_ms(env, 250u);
            }
            if (got_ip) {
                s->active_net_idx = idx;
                scopy(s->active_ssid, ne->ssid, sizeof(s->active_ssid));
                joined = 1;
                break;
            }
            fail_stage = 4;
            fail_code = (i32)s->addr_res;
            if (round + 1u < max_rounds && !s->stop_req) sleep_ms(env, 500u);
        }
    }
    mzero(&s->wifi, sizeof(s->wifi));
    cache_clean(env, &s->wifi, sizeof(s->wifi));
    if (!joined) {
        u32 pos = 0u;
        if (fail_stage == 1) {
            sapp_s(s->status, HL_ROW_BYTES, &pos, "Fail: conn ");
            sapp_i32(s->status, HL_ROW_BYTES, &pos, fail_code);
        } else if (fail_stage == 2) {
            sapp_s(s->status, HL_ROW_BYTES, &pos, "Fail: join ");
            sapp_i32(s->status, HL_ROW_BYTES, &pos, fail_code);
        } else if (fail_stage == 3) {
            sapp_s(s->status, HL_ROW_BYTES, &pos, "Fail: netif");
        } else {
            sapp_s(s->status, HL_ROW_BYTES, &pos, "Fail: DHCP");
        }
        s->status[pos] = 0;
        goto restore_err;
    }

    if (s->local_ip[0] == 0u) {
        (void)probe_local_ip(env, s);
    }
    s->connected = 1u;
    set_status_ip(s, s->local_ip);
    update_ui_texts(s);
    return 1;

restore_err:
    ((u32 (*)(void *))(uintptr_t)env->fn_wifi_disconnect)(no_cb);
    sleep_ms(env, 150u);
    ((u32 (*)(void *))(uintptr_t)env->fn_wifi_deinit)(no_cb);
    sleep_ms(env, 150u);
    ((void (*)(u32))(uintptr_t)env->fn_wifi_power)(0u);
    for (u32 i = 0; i < HL_EVENT_COUNT; ++i) ev_tbl[i] = s->saved_events[i];
    return 0;
}

static void stop_lv_jpeg_if_active(const struct sta_env *env, struct sta_state *s) {
    if (!s->lv_jpeg_active) return;
    if (env->fn_lv_stop) ((u32 (*)(void))(uintptr_t)env->fn_lv_stop)();
    if (env->fn_lv_stop_tail) ((void (*)(void))(uintptr_t)env->fn_lv_stop_tail)();
    s->lv_jpeg_active = 0u;
}

static void wifi_shutdown_all(const struct sta_env *env, struct sta_state *s) {
    void (*volatile *ev_tbl)(void) = (void (*volatile *)(void))(uintptr_t)env->wifi_events_ptr;
    void *no_cb = (void *)(uintptr_t)env->no_cb_ptr;
    stop_lv_jpeg_if_active(env, s);
    if (s->client_fd > 0) {
        ((int (*)(int))(uintptr_t)env->fn_sock_close)(s->client_fd);
        s->client_fd = -1;
    }
    if (s->listen_fd > 0) {
        ((int (*)(int))(uintptr_t)env->fn_sock_close)(s->listen_fd);
        s->listen_fd = -1;
    }
    if (s->udp_fd > 0) {
        ((int (*)(int))(uintptr_t)env->fn_sock_close)(s->udp_fd);
        s->udp_fd = -1;
    }
    ((u32 (*)(void *))(uintptr_t)env->fn_wifi_disconnect)(no_cb);
    sleep_ms(env, 150u);
    ((u32 (*)(void *))(uintptr_t)env->fn_wifi_deinit)(no_cb);
    sleep_ms(env, 150u);
    ((void (*)(u32))(uintptr_t)env->fn_wifi_power)(0u);
    for (u32 i = 0; i < HL_EVENT_COUNT; ++i) ev_tbl[i] = s->saved_events[i];
    s->connected = 0u;
    s->client_active = 0u;
    mzero(s->local_ip, 4u);
}

static void send_beacon(const struct sta_env *env, struct sta_state *s) {
    if (s->udp_fd < 1 || !env->fn_sock_sendto) return;
    mzero(s->beacon, 64u);
    wr_u32_le(s->beacon + 0, HL_BEACON_MAGIC);
    s->beacon[4] = HL_PROTO_VER;
    s->beacon[5] = s->client_active ? 1u : 0u;
    wr_u16_le(s->beacon + 6, HL_TCP_PORT);
    for (u32 i = 0; i < 4u; ++i) s->beacon[8u + i] = s->local_ip[i];
    wr_u32_le(s->beacon + 12, env->resident_id);
    scopy((char *)(s->beacon + 16), s->active_ssid, 24u);
    if (env->build_tag_ptr) {
        scopy((char *)(s->beacon + 40), (const char *)(uintptr_t)env->build_tag_ptr, 24u);
    }
    cache_clean(env, s->beacon, 64u);

    mzero(s->baddr, 16u);
    s->baddr[0] = 16u;
    s->baddr[1] = HL_AF_INET;
    s->baddr[2] = (u8)(HL_UDP_PORT >> 8);
    s->baddr[3] = (u8)(HL_UDP_PORT & 0xFFu);
    if (s->local_ip[0] != 0u) {
        s->baddr[4] = s->local_ip[0];
        s->baddr[5] = s->local_ip[1];
        s->baddr[6] = s->local_ip[2];
        s->baddr[7] = 255u;
    } else {
        s->baddr[4] = 255u;
        s->baddr[5] = 255u;
        s->baddr[6] = 255u;
        s->baddr[7] = 255u;
    }
    int sent = ((int (*)(int, const void *, u32, u32, const void *, u32))(uintptr_t)env->fn_sock_sendto)(
        s->udp_fd, s->beacon, 64u, 0u, s->baddr, 16u);
    if (sent < 0) {
        ((int (*)(int))(uintptr_t)env->fn_sock_close)(s->udp_fd);
        s->udp_fd = -1;
    }
}

static int send_all(const struct sta_env *env, int fd, const u8 *data, u32 len) {
    u32 done = 0;
    while (done < len) {
        int rc = ((int (*)(int, const void *, u32, u32))(uintptr_t)env->fn_sock_send)(
            fd, data + done, len - done, 0u);
        if (rc <= 0 || (u32)rc > len - done) return 0;
        done += (u32)rc;
    }
    return 1;
}

static int recv_all(const struct sta_env *env, struct sta_state *s, int fd, u8 *out, u32 len) {
    u32 done = 0;
    while (done < len) {
        u32 want = len - done;
        if (want > HL_IO_BYTES) want = HL_IO_BYTES;
        int rc = ((int (*)(int, void *, u32, u32))(uintptr_t)env->fn_sock_recv)(
            fd, s->io_buf, want, 0u);
        if (rc <= 0 || (u32)rc > want) return 0;
        cache_discard(env, s->io_buf, (u32)rc);
        mcopy(out + done, s->io_buf, (u32)rc);
        done += (u32)rc;
    }
    return 1;
}

static int recv_to_buf(const struct sta_env *env, struct sta_state *s, int fd, u32 len) {
    u32 done = 0;
    while (done < len) {
        int rc = ((int (*)(int, void *, u32, u32))(uintptr_t)env->fn_sock_recv)(
            fd, s->io_buf + done, len - done, 0u);
        if (rc <= 0 || (u32)rc > len - done) return 0;
        cache_discard(env, s->io_buf + done, (u32)rc);
        done += (u32)rc;
    }
    return 1;
}

static int send_resp(const struct sta_env *env, struct sta_state *s, int fd, u16 st, u32 aux, const void *payload, u32 len) {
    wr_u32_le(s->resp_hdr + 0, HL_RESP_MAGIC);
    wr_u16_le(s->resp_hdr + 4, st);
    wr_u16_le(s->resp_hdr + 6, 0u);
    wr_u32_le(s->resp_hdr + 8, aux);
    wr_u32_le(s->resp_hdr + 12, len);
    cache_clean(env, s->resp_hdr, 64u);
    if (!send_all(env, fd, s->resp_hdr, 16u)) return 0;
    if (len > 0u && payload != 0) {
        if (payload != s->io_buf) {
            u32 off = 0;
            while (off < len) {
                u32 chunk = len - off;
                if (chunk > HL_IO_BYTES) chunk = HL_IO_BYTES;
                mcopy(s->io_buf, (const u8 *)payload + off, chunk);
                if (!send_all(env, fd, s->io_buf, chunk)) return 0;
                off += chunk;
            }
        } else {
            cache_clean(env, s->io_buf, (len + 63u) & ~63u);
            if (!send_all(env, fd, s->io_buf, len)) return 0;
        }
    }
    return 1;
}

static void close_wr_tmp(const struct sta_env *env, struct sta_state *s, int del) {
    if (s->wr_open) {
        file_close_obj(env, s->wr_fobj);
        s->wr_open = 0u;
    }
    if (del && s->wr_tmp[0]) {
        ((u32 (*)(const char *))(uintptr_t)env->fn_file_delete)(s->wr_tmp);
    }
    s->wr_active = 0u;
}

static int resolve_write_target(u32 kind, u32 slot, char dst[48], char tmp[48]) {
    u32 pd = 0, pt = 0;
    mzero(dst, 48u);
    mzero(tmp, 48u);
    if (kind == HL_KIND_NP3 && slot >= 1u && slot <= 32u) {
        sapp_s(dst, 48u, &pd, "A:\\Z30\\NP3\\B");
        sapp_c(dst, 48u, &pd, (char)('0' + slot / 10u));
        sapp_c(dst, 48u, &pd, (char)('0' + slot % 10u));
        sapp_s(dst, 48u, &pd, ".YF4");
        sapp_s(tmp, 48u, &pt, "A:\\Z30\\NP3\\WL-XFER.TMP");
        return 1;
    }
    if (kind == HL_KIND_LUT && slot >= 1u && slot <= 32u) {
        sapp_s(dst, 48u, &pd, "A:\\Z30\\LUT\\LUT");
        sapp_c(dst, 48u, &pd, (char)('0' + slot / 10u));
        sapp_c(dst, 48u, &pd, (char)('0' + slot % 10u));
        sapp_s(dst, 48u, &pd, ".YF4");
        sapp_s(tmp, 48u, &pt, "A:\\Z30\\LUT\\WL-XFER.TMP");
        return 1;
    }
    if (kind == HL_KIND_NAMES && slot == 0u) {
        scopy(dst, "A:\\Z30\\CAM_NAMES.TXT", 48u);
        scopy(tmp, "A:\\Z30\\WL-NAMES.TMP", 48u);
        return 1;
    }
    if (kind == HL_KIND_POSE && slot == 0u) {
        scopy(dst, "A:\\Z30\\POSE.BIN", 48u);
        scopy(tmp, "A:\\Z30\\WL-POSE.TMP", 48u);
        return 1;
    }
    if (kind == HL_KIND_SHUTTER) {
        if (slot == 0u) {
            scopy(dst, "A:\\SHUTTER.WAV", 48u);
            scopy(tmp, "A:\\WL-SHT.TMP", 48u);
            return 1;
        }
        if (slot <= 4u) {
            sapp_s(dst, 48u, &pd, "A:\\SHUTTER\\");
            sapp_c(dst, 48u, &pd, (char)('0' + slot));
            sapp_s(dst, 48u, &pd, ".WAV");
            scopy(tmp, "A:\\SHUTTER\\WL-SHT.TMP", 48u);
            return 1;
        }
        if (slot == 5u) {
            scopy(dst, "A:\\SHUTTER\\HALF.WAV", 48u);
            scopy(tmp, "A:\\SHUTTER\\WL-HLF.TMP", 48u);
            return 1;
        }
        return 0;
    }
    if (kind == HL_KIND_POSE_NAMES && slot == 0u) {
        scopy(dst, "A:\\Z30\\POSE_NAMES.TXT", 48u);
        scopy(tmp, "A:\\Z30\\WL-PNM.TMP", 48u);
        return 1;
    }
    if (kind == HL_KIND_CAMS_CFG && slot == 0u) {
        scopy(dst, "A:\\Z30\\WL-CAMS.CFG", 48u);
        scopy(tmp, "A:\\Z30\\WL-CMS.TMP", 48u);
        return 1;
    }
    if (kind == HL_KIND_STA_WIFI && slot == 0u) {
        scopy(dst, "A:\\Z30\\STA_WIFI.CONF", 48u);
        scopy(tmp, "A:\\Z30\\WL-STAWF.TMP", 48u);
        return 1;
    }
    if (kind == HL_KIND_QS_PHONES && slot == 0u) {
        scopy(dst, "A:\\Z30\\PHONE.TXT", 48u);
        scopy(tmp, "A:\\Z30\\WL-PHONE.TMP", 48u);
        return 1;
    }
    if (kind == HL_KIND_WL_PATCH && slot == 0u) {
        scopy(dst, "A:\\Z30\\WL.PATCH", 48u);
        scopy(tmp, "A:\\Z30\\WL-PATCH.TMP", 48u);
        return 1;
    }
    return 0;
}

static int is_safe_path(const char *p, u32 len) {
    if (len < 6u || len > 96u) return 0;
    if (p[0] != 'A' || p[1] != ':' || p[2] != '\\') return 0;
    for (u32 i = 0; i < len; ++i) {
        if (p[i] == 0) return 0;
        if (i + 1u < len && p[i] == '.' && p[i + 1u] == '.') return 0;
    }
    return 1;
}

static u32 raw_file_size(const struct sta_env *env, const char *path) {
    i32 fd = ((i32 (*)(const char *, u32, u32))(uintptr_t)env->fn_raw_open)(path, 0u, 0u);
    if (fd < 0) return 0u;
    uint64_t end = 0u;
    (void)((i32 (*)(i32, u32, uint64_t, u32, uint64_t *))(uintptr_t)env->fn_raw_seek)(fd, 0u, 0u, 2u, &end);
    ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(fd);
    return end > 0xFFFFFFFFu ? 0xFFFFFFFFu : (u32)end;
}

static void handle_ping(const struct sta_env *env, struct sta_state *s, int fd) {
    char *out = (char *)s->io_buf;
    u32 pos = 0;
    sapp_s(out, 512u, &pos, "{\"proto\":1,\"tag\":\"");
    if (env->build_tag_ptr) sapp_s(out, 512u, &pos, (const char *)(uintptr_t)env->build_tag_ptr);
    sapp_s(out, 512u, &pos, "\",\"resident_id\":\"0x");
    sapp_hex8(out, 512u, &pos, env->resident_id);
    sapp_s(out, 512u, &pos, "\",\"ip\":\"");
    sapp_ip(out, 512u, &pos, s->local_ip);
    sapp_s(out, 512u, &pos, "\",\"ssid\":\"");
    sapp_s(out, 512u, &pos, s->active_ssid);
    sapp_s(out, 512u, &pos, "\",\"live_reload\":true,\"live_read\":true,\"lv_mirror\":true,\"lv_jpeg\":true,\"remote_ctrl\":true,\"sta_wifi\":true,\"qs_phones\":true,\"photo_mtime\":true,\"param_ctrl\":true,\"pose_ctrl\":true,\"imenu_ctrl\":true,\"lut_slots\":32,\"fn_scene\":true,\"tone_mode\":true,\"face_v2\":true,\"kinds\":[1,2,3,4,5,6,7,8,9]}");
    out[pos] = 0;
    send_resp(env, s, fd, HL_ST_OK, env->resident_id, s->io_buf, pos);
}

static u8 classify_ext(const char *path, u32 len) {
    if (len >= 4u) {
        u8 c0 = (u8)(path[len - 3u] | 32u);
        u8 c1 = (u8)(path[len - 2u] | 32u);
        u8 c2 = (u8)(path[len - 1u] | 32u);
        if (c0 == 'j' && c1 == 'p' && c2 == 'g') return 0u;
        if (c0 == 'n' && c1 == 'e' && c2 == 'f') return 1u;
        if (c0 == 'm' && c1 == 'o' && c2 == 'v') return 2u;
        if (c0 == 'm' && c1 == 'p' && c2 == '4') return 2u;
    }
    return 3u;
}

static i32 raw_read_cached(const struct sta_env *env, i32 rfd, u8 *buf, u32 want, u32 *got) {
    u32 span = (want + 63u) & ~63u;
    cache_discard(env, buf, span);
    i32 rc = ((i32 (*)(i32, void *, u32, u32 *))(uintptr_t)env->fn_raw_read)(rfd, buf, want, got);
    cache_discard(env, buf, span);
    return rc;
}

static u16 rd_u16_be(const u8 *p) {
    return (u16)(((u16)p[0] << 8) | (u16)p[1]);
}

static u16 rd_u16_e(const u8 *p, int big) {
    return big ? (u16)(((u16)p[0] << 8) | (u16)p[1])
               : (u16)((u16)p[0] | ((u16)p[1] << 8));
}

static u32 rd_u32_e(const u8 *p, int big) {
    return big ? (((u32)p[0] << 24) | ((u32)p[1] << 16) | ((u32)p[2] << 8) | (u32)p[3])
               : ((u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24));
}

static int find_tiff_jpeg_ifd(const u8 *buf, u32 len, u32 tiff_off, u32 ifd_rel, int big,
                              u32 *out_off, u32 *out_len, u32 *out_subifd, u32 *out_next) {
    if (out_subifd) *out_subifd = 0u;
    if (out_next) *out_next = 0u;
    if (ifd_rel == 0u || tiff_off > len || ifd_rel > len - tiff_off) return 0;
    u32 pos = tiff_off + ifd_rel;
    if (len - pos < 2u) return 0;
    u32 cnt = (u32)rd_u16_e(buf + pos, big);
    pos += 2u;
    if (cnt > 128u) cnt = 128u;
    u32 jpg_off = 0u, jpg_len = 0u;
    for (u32 i = 0u; i < cnt; ++i) {
        if (pos > len || len - pos < 12u) return 0;
        u16 tag = rd_u16_e(buf + pos, big);
        u16 type = rd_u16_e(buf + pos + 2u, big);
        u32 num = rd_u32_e(buf + pos + 4u, big);
        u32 val_raw = rd_u32_e(buf + pos + 8u, big);
        if (tag == 0x0201u) {
            jpg_off = val_raw;
        } else if (tag == 0x0202u) {
            jpg_len = val_raw;
        } else if (tag == 0x014Au && out_subifd && num >= 1u) {
            if (num == 1u && (type == 4u || type == 13u)) {
                *out_subifd = val_raw;
            } else if ((type == 4u || type == 13u) &&
                       tiff_off <= len && val_raw <= len - tiff_off &&
                       len - (tiff_off + val_raw) >= 4u) {
                *out_subifd = rd_u32_e(buf + tiff_off + val_raw, big);
            }
        }
        pos += 12u;
    }
    if (out_next && pos <= len && len - pos >= 4u) {
        *out_next = rd_u32_e(buf + pos, big);
    }
    if (jpg_off > 0u && jpg_len >= 128u && jpg_len <= HL_THUMB_MAX) {
        *out_off = tiff_off + jpg_off;
        *out_len = jpg_len;
        return 1;
    }
    return 0;
}

static int find_tiff_thumb(const u8 *buf, u32 len, u32 tiff_off, u32 *out_off, u32 *out_len) {
    if (tiff_off > len || len - tiff_off < 8u) return 0;
    const u8 *t = buf + tiff_off;
    int big = 0;
    if (t[0] == 'M' && t[1] == 'M' && t[2] == 0u && t[3] == 0x2Au) big = 1;
    else if (t[0] == 'I' && t[1] == 'I' && t[2] == 0x2Au && t[3] == 0u) big = 0;
    else return 0;

    u32 ifd0 = rd_u32_e(t + 4u, big);
    u32 subifd = 0u, next_ifd = 0u;
    if (find_tiff_jpeg_ifd(buf, len, tiff_off, ifd0, big, out_off, out_len, &subifd, &next_ifd)) {
        return 1;
    }
    if (subifd) {
        u32 dummy_next = 0u;
        if (find_tiff_jpeg_ifd(buf, len, tiff_off, subifd, big, out_off, out_len, 0, &dummy_next)) {
            return 1;
        }
        if (dummy_next && find_tiff_jpeg_ifd(buf, len, tiff_off, dummy_next, big, out_off, out_len, 0, 0)) {
            return 1;
        }
    }
    if (next_ifd && find_tiff_jpeg_ifd(buf, len, tiff_off, next_ifd, big, out_off, out_len, 0, 0)) {
        return 1;
    }
    return 0;
}

static void stream_file_slice(const struct sta_env *env, struct sta_state *s, int fd,
                              i32 rfd, u32 total, u32 off, u32 len) {
    uint64_t pos_out = 0u;
    (void)((i32 (*)(i32, u32, uint64_t, u32, uint64_t *))(uintptr_t)env->fn_raw_seek)(
        rfd, 0u, (uint64_t)off, 0u, &pos_out);
    wr_u32_le(s->resp_hdr + 0, HL_RESP_MAGIC);
    wr_u16_le(s->resp_hdr + 4, HL_ST_OK);
    wr_u16_le(s->resp_hdr + 6, 0u);
    wr_u32_le(s->resp_hdr + 8, total);
    wr_u32_le(s->resp_hdr + 12, len);
    cache_clean(env, s->resp_hdr, 64u);
    if (!send_all(env, fd, s->resp_hdr, 16u)) return;
    u32 left = len;
    while (left > 0u) {
        u32 want = left > HL_IO_BYTES ? HL_IO_BYTES : left;
        u32 got = 0u;
        i32 rc = raw_read_cached(env, rfd, s->io_buf, want, &got);
        if (rc < 0 || got == 0u || got > want) break;
        if (!send_all(env, fd, s->io_buf, got)) break;
        left -= got;
    }
}

static u32 parse_2d(const u8 *p) {
    if (p[0] < '0' || p[0] > '9' || p[1] < '0' || p[1] > '9') return 0xFFFFFFFFu;
    return (u32)(p[0] - '0') * 10u + (u32)(p[1] - '0');
}

static u32 ymdhms_to_epoch(u32 y, u32 m, u32 d, u32 hh, u32 mm, u32 ss) {
    static const u16 MDAYS[12] = { 0u, 31u, 59u, 90u, 120u, 151u, 181u, 212u, 243u, 273u, 304u, 334u };
    if (y < 2000u || y > 2099u || m < 1u || m > 12u || d < 1u || d > 31u || hh > 23u || mm > 59u || ss > 59u) {
        return 0u;
    }
    u32 days = 0u;
    for (u32 yr = 1970u; yr < y; ++yr) {
        int leap = ((yr % 4u == 0u) && (yr % 100u != 0u)) || (yr % 400u == 0u);
        days += leap ? 366u : 365u;
    }
    int cur_leap = ((y % 4u == 0u) && (y % 100u != 0u)) || (y % 400u == 0u);
    days += (u32)MDAYS[m - 1u] + (d - 1u);
    if (cur_leap && m > 2u) days += 1u;
    return days * 86400u + hh * 3600u + mm * 60u + ss;
}

static u32 scan_exif_mtime(const u8 *buf, u32 got) {
    u32 first = 0u, second = 0u;
    if (got < 19u) return 0u;
    for (u32 i = 0u; i + 19u <= got; ++i) {
        const u8 *p = buf + i;
        if (p[4] != ':' || p[7] != ':' || p[10] != ' ' || p[13] != ':' || p[16] != ':') continue;
        u32 yh = parse_2d(p);
        u32 yl = parse_2d(p + 2);
        u32 mo = parse_2d(p + 5);
        u32 da = parse_2d(p + 8);
        u32 hh = parse_2d(p + 11);
        u32 mi = parse_2d(p + 14);
        u32 se = parse_2d(p + 17);
        if (yh > 99u || yl > 99u || mo > 12u || da > 31u || hh > 23u || mi > 59u || se > 59u) continue;
        u32 ts = ymdhms_to_epoch(yh * 100u + yl, mo, da, hh, mi, se);
        if (!ts) continue;
        if (!first) {
            first = ts;
        } else {
            second = ts;
            break;
        }
        i += 18u;
    }
    return second ? second : first;
}

static u32 scan_mvhd_mtime(const u8 *buf, u32 got) {
    if (got < 16u) return 0u;
    for (u32 i = 0u; i + 12u <= got; ++i) {
        const u8 *p = buf + i;
        if (p[0] == 'm' && p[1] == 'v' && p[2] == 'h' && p[3] == 'd' && p[4] == 0u) {
            u32 qt = ((u32)p[8] << 24) | ((u32)p[9] << 16) | ((u32)p[10] << 8) | (u32)p[11];
            if (qt > 2082844800u) return qt - 2082844800u;
            return 0u;
        }
    }
    return 0u;
}

static void read_file_size_and_mtime(const struct sta_env *env, struct sta_state *s, const char *path,
                                     u8 kind, u32 *out_size, u32 *out_mtime, int need_mtime) {
    *out_size = 0u;
    *out_mtime = 0u;
    i32 rfd = ((i32 (*)(const char *, u32, u32))(uintptr_t)env->fn_raw_open)(path, 0u, 0u);
    if (rfd < 0) return;
    uint64_t end = 0u;
    (void)((i32 (*)(i32, u32, uint64_t, u32, uint64_t *))(uintptr_t)env->fn_raw_seek)(rfd, 0u, 0u, 2u, &end);
    *out_size = end > 0xFFFFFFFFu ? 0xFFFFFFFFu : (u32)end;
    if (need_mtime) {
        uint64_t zero = 0u;
        (void)((i32 (*)(i32, u32, uint64_t, u32, uint64_t *))(uintptr_t)env->fn_raw_seek)(rfd, 0u, 0u, 0u, &zero);
        u32 got = 0u;
        if (raw_read_cached(env, rfd, s->head_buf, 2048u, &got) >= 0 && got >= 16u) {
            if (kind == 0u || kind == 1u) *out_mtime = scan_exif_mtime(s->head_buf, got);
            else if (kind == 2u) *out_mtime = scan_mvhd_mtime(s->head_buf, got);
        }
    }
    ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
}

static void append_photo_rec(struct sta_state *s, u32 *out_pos, u32 rec_hdr, int v2,
                             u32 handle, u32 sz, u32 mt, u8 kind, const char *path, u32 plen) {
    if (plen == 0u || *out_pos + rec_hdr + plen > HL_IO_BYTES) return;
    u8 *dst = s->io_buf + *out_pos;
    wr_u32_le(dst + 0, handle);
    wr_u32_le(dst + 4, sz);
    if (v2) {
        wr_u32_le(dst + 8, mt);
        dst[12] = kind;
        dst[13] = (u8)plen;
        dst[14] = 0u;
        dst[15] = 0u;
        mcopy(dst + 16, path, plen);
    } else {
        dst[8] = kind;
        dst[9] = (u8)plen;
        dst[10] = 0u;
        dst[11] = 0u;
        mcopy(dst + 12, path, plen);
    }
    *out_pos += rec_hdr + plen;
}

static void handle_list_photos(const struct sta_env *env, struct sta_state *s, int fd, u16 flags, u32 cursor, u32 max_count) {
    if (max_count == 0u || max_count > 64u) max_count = 32u;
    int v2 = (flags & HL_LIST_FLAG_MTIME_V2) != 0u;
    u32 rec_hdr = v2 ? 16u : 12u;
    struct { u8 card, r1; u16 folder; char name[8]; u32 kinds; u8 state, r2, every, r3; } filter;
    mzero(&filter, sizeof(filter));
    filter.kinds = 0xEFu;
    filter.state = 7u;
    filter.every = 1u;

    u16 folder = cursor ? (u16)((cursor >> 19) & 0x3FFu) : 1000u;
    if (!cursor) {
        if (((u32 (*)(u32, u16 *, u32))(uintptr_t)env->fn_photo_folder)(0u, &folder, HL_BEFORE) != HL_PHOTO_OK) {
            send_resp(env, s, fd, HL_ST_OK, 0u, 0, 0u);
            return;
        }
    }

    u32 out_pos = 0u, emitted = 0u, next_cursor = 0u;
    u32 cur_photo = cursor;
    for (u32 guard = 0; guard < 900u && emitted < max_count; ++guard) {
        u32 found = cur_photo;
        filter.folder = folder;
        u32 rc = ((u32 (*)(const void *, u32, u32 *))(uintptr_t)env->fn_photo_step)(&filter, HL_BEFORE, &found);
        if (rc == HL_PHOTO_OK && found && found != cur_photo) {
            cur_photo = found;
            void *rec = ((void *(*)(u32))(uintptr_t)env->fn_photo_record)(found);
            if (rec) {
                const char *p = ((const char *(*)(void *))(uintptr_t)env->fn_photo_path)(rec);
                if (p) {
                    char path_copy[96];
                    scopy(path_copy, p, sizeof(path_copy));
                    u32 plen = slen(path_copy);
                    ((void (*)(void *))(uintptr_t)env->fn_photo_release)(rec);
                    /* Ensure enough room for primary + up to 2 companion files (.NEF + LVP_.JPG) */
                    if (plen > 0u && out_pos + (rec_hdr + plen) * 3u <= HL_IO_BYTES) {
                        u8 kind = classify_ext(path_copy, plen);
                        u32 sz = 0u, mt = 0u;
                        read_file_size_and_mtime(env, s, path_copy, kind, &sz, &mt, v2);
                        append_photo_rec(s, &out_pos, rec_hdr, v2, found, sz, mt, kind, path_copy, plen);
                        emitted++;
                        next_cursor = found;

                        /* Probe companion .NEF and LVP_xxxx.JPG alongside DSC_xxxx.JPG (playback DB hides them) */
                        if (kind == 0u && plen >= 12u) {
                            u32 slash = plen;
                            for (u32 k = plen; k > 0u; --k) {
                                char c = path_copy[k - 1u];
                                if (c == '\\' || c == '/') { slash = k; break; }
                            }
                            if (slash < plen && plen - slash >= 12u &&
                                path_copy[plen - 4u] == '.' &&
                                (path_copy[slash] == 'D' || path_copy[slash] == 'd') &&
                                (path_copy[slash + 1u] == 'S' || path_copy[slash + 1u] == 's') &&
                                (path_copy[slash + 2u] == 'C' || path_copy[slash + 2u] == 'c') &&
                                path_copy[slash + 3u] == '_') {
                                char sib[96];
                                /* 1) Companion DSC_xxxx.NEF */
                                mcopy(sib, path_copy, plen + 1u);
                                sib[plen - 3u] = 'N'; sib[plen - 2u] = 'E'; sib[plen - 1u] = 'F';
                                u32 ssz = 0u, smt = 0u;
                                read_file_size_and_mtime(env, s, sib, 1u, &ssz, &smt, v2);
                                if (ssz > 0u) {
                                    if (!smt) smt = mt;
                                    append_photo_rec(s, &out_pos, rec_hdr, v2,
                                                     (found & 0x3FFFFFFFu) | 0x40000000u,
                                                     ssz, smt, 1u, sib, plen);
                                }
                                /* 2) Companion LVP_xxxx.JPG */
                                mcopy(sib, path_copy, plen + 1u);
                                sib[slash] = 'L'; sib[slash + 1u] = 'V'; sib[slash + 2u] = 'P';
                                ssz = 0u; smt = 0u;
                                read_file_size_and_mtime(env, s, sib, 0u, &ssz, &smt, v2);
                                if (ssz > 0u) {
                                    if (!smt) smt = mt;
                                    append_photo_rec(s, &out_pos, rec_hdr, v2,
                                                     (found & 0x3FFFFFFFu) | 0x80000000u,
                                                     ssz, smt, 0u, sib, plen);
                                }
                            }
                        }
                    } else if (plen > 0u && emitted > 0u) {
                        /* Buffer nearly full: stop cleanly and keep previous next_cursor for next page */
                        break;
                    }
                } else {
                    ((void (*)(void *))(uintptr_t)env->fn_photo_release)(rec);
                }
            }
            continue;
        }
        cur_photo = 0u;
        if (((u32 (*)(u32, u16 *, u32))(uintptr_t)env->fn_photo_folder)(0u, &folder, HL_BEFORE) != HL_PHOTO_OK) {
            next_cursor = 0u;
            break;
        }
    }
    if (emitted < max_count && out_pos + 384u < HL_IO_BYTES) next_cursor = 0u;
    send_resp(env, s, fd, HL_ST_OK, next_cursor, s->io_buf, out_pos);
}

static void handle_read_thumb(const struct sta_env *env, struct sta_state *s, int fd, u32 payload_len) {
    char path[98];
    if (payload_len == 0u || payload_len >= sizeof(path)) {
        send_resp(env, s, fd, HL_ST_PARAM, 0u, 0, 0u);
        return;
    }
    if (!recv_to_buf(env, s, fd, payload_len)) return;
    mcopy(path, s->io_buf, payload_len);
    path[payload_len] = 0;
    if (!is_safe_path(path, payload_len)) {
        send_resp(env, s, fd, HL_ST_PARAM, 0u, 0, 0u);
        return;
    }
    i32 rfd = ((i32 (*)(const char *, u32, u32))(uintptr_t)env->fn_raw_open)(path, 0u, 0u);
    if (rfd < 0) {
        send_resp(env, s, fd, HL_ST_NOT_FOUND, 0u, 0, 0u);
        return;
    }
    uint64_t total64 = 0u, zero = 0u;
    (void)((i32 (*)(i32, u32, uint64_t, u32, uint64_t *))(uintptr_t)env->fn_raw_seek)(rfd, 0u, 0u, 2u, &total64);
    (void)((i32 (*)(i32, u32, uint64_t, u32, uint64_t *))(uintptr_t)env->fn_raw_seek)(rfd, 0u, 0u, 0u, &zero);
    u32 total = total64 > 0xFFFFFFFFu ? 0xFFFFFFFFu : (u32)total64;
    if (total == 0u) {
        ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
        send_resp(env, s, fd, HL_ST_NOT_FOUND, 0u, 0, 0u);
        return;
    }

    u32 head_want = total > HL_IO_BYTES ? HL_IO_BYTES : total;
    u32 head_len = 0u;
    while (head_len < head_want) {
        u32 got = 0u;
        i32 rc = raw_read_cached(env, rfd, s->io_buf + head_len, head_want - head_len, &got);
        if (rc < 0 || got == 0u || got > head_want - head_len) break;
        head_len += got;
    }
    if (head_len < 4u) {
        ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
        send_resp(env, s, fd, HL_ST_NOT_FOUND, 0u, 0, 0u);
        return;
    }

    /* Case A: small JPEG already fits within the 32 KiB header buffer. */
    if (total <= HL_IO_BYTES && head_len == total && s->io_buf[0] == 0xFFu && s->io_buf[1] == 0xD8u) {
        ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
        send_resp(env, s, fd, HL_ST_OK, total, s->io_buf, head_len);
        return;
    }

    /* Case B: large JPEG -> extract embedded EXIF/APP1 thumbnail. */
    if (s->io_buf[0] == 0xFFu && s->io_buf[1] == 0xD8u) {
        u32 off = 2u;
        while (off + 4u <= head_len && s->io_buf[off] == 0xFFu) {
            u8 marker = s->io_buf[off + 1u];
            if (marker == 0xFFu) {
                off++;
                continue;
            }
            if (marker == 0xDAu || marker == 0xD9u) break;
            u32 seg_len = (u32)rd_u16_be(s->io_buf + off + 2u);
            if (seg_len < 2u) break;
            u32 seg_start = off + 4u;
            u32 seg_end = off + 2u + seg_len;
            if (marker == 0xE1u && seg_start + 6u <= head_len &&
                s->io_buf[seg_start] == 'E' && s->io_buf[seg_start + 1u] == 'x' &&
                s->io_buf[seg_start + 2u] == 'i' && s->io_buf[seg_start + 3u] == 'f' &&
                s->io_buf[seg_start + 4u] == 0u && s->io_buf[seg_start + 5u] == 0u) {
                u32 scan_end = seg_end < head_len ? seg_end : head_len;
                u32 t_start = 0u, t_end = 0u;
                for (u32 i = seg_start + 6u; i + 2u < scan_end; ++i) {
                    if (s->io_buf[i] == 0xFFu && s->io_buf[i + 1u] == 0xD8u && s->io_buf[i + 2u] == 0xFFu) {
                        t_start = i;
                        break;
                    }
                }
                if (t_start > 0u) {
                    for (u32 i = scan_end - 1u; i > t_start + 2u; --i) {
                        if (s->io_buf[i - 1u] == 0xFFu && s->io_buf[i] == 0xD9u) {
                            t_end = i + 1u;
                            break;
                        }
                    }
                    if (t_end > t_start && (t_end - t_start) >= 128u) {
                        u32 t_len = t_end - t_start;
                        for (u32 k = 0u; k < t_len; ++k) s->io_buf[k] = s->io_buf[t_start + k];
                        ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
                        send_resp(env, s, fd, HL_ST_OK, total, s->io_buf, t_len);
                        return;
                    }
                }
                u32 thumb_off = 0u, thumb_len = 0u;
                if (find_tiff_thumb(s->io_buf, scan_end, seg_start + 6u, &thumb_off, &thumb_len) &&
                    thumb_off < total && thumb_len <= total - thumb_off) {
                    stream_file_slice(env, s, fd, rfd, total, thumb_off, thumb_len);
                    ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
                    return;
                }
            }
            if (seg_end <= off || seg_end > head_len) break;
            off = seg_end;
        }
        ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
        send_resp(env, s, fd, HL_ST_NOT_FOUND, 0u, 0, 0u);
        return;
    }

    /* Case C: NEF / TIFF -> extract embedded JPEG preview via IFD 0x0201 / 0x0202. */
    if (head_len >= 16u &&
        ((s->io_buf[0] == 'M' && s->io_buf[1] == 'M' && s->io_buf[2] == 0u && s->io_buf[3] == 0x2Au) ||
         (s->io_buf[0] == 'I' && s->io_buf[1] == 'I' && s->io_buf[2] == 0x2Au && s->io_buf[3] == 0u))) {
        u32 thumb_off = 0u, thumb_len = 0u;
        if (find_tiff_thumb(s->io_buf, head_len, 0u, &thumb_off, &thumb_len) &&
            thumb_off < total && thumb_len <= total - thumb_off) {
            stream_file_slice(env, s, fd, rfd, total, thumb_off, thumb_len);
            ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
            return;
        }
    }

    ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
    send_resp(env, s, fd, HL_ST_NOT_FOUND, 0u, 0, 0u);
}

static void handle_read_file(const struct sta_env *env, struct sta_state *s, int fd, u32 payload_len) {
    char path[98];
    if (payload_len < 13u || payload_len > 12u + 96u) {
        send_resp(env, s, fd, HL_ST_PARAM, 0u, 0, 0u);
        return;
    }
    if (!recv_to_buf(env, s, fd, payload_len)) return;
    u32 off_lo = rd_u32_le(s->io_buf + 0);
    u32 off_hi = rd_u32_le(s->io_buf + 4);
    u32 max_len = rd_u32_le(s->io_buf + 8);
    u32 plen = payload_len - 12u;
    mcopy(path, s->io_buf + 12, plen);
    path[plen] = 0;
    if (!is_safe_path(path, plen)) {
        send_resp(env, s, fd, HL_ST_PARAM, 0u, 0, 0u);
        return;
    }
    i32 rfd = ((i32 (*)(const char *, u32, u32))(uintptr_t)env->fn_raw_open)(path, 0u, 0u);
    if (rfd < 0) {
        send_resp(env, s, fd, HL_ST_NOT_FOUND, 0u, 0, 0u);
        return;
    }
    uint64_t total = 0u, pos_out = 0u;
    uint64_t off = (uint64_t)off_lo | ((uint64_t)off_hi << 32);
    (void)((i32 (*)(i32, u32, uint64_t, u32, uint64_t *))(uintptr_t)env->fn_raw_seek)(rfd, 0u, 0u, 2u, &total);
    if (off >= total) {
        ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
        send_resp(env, s, fd, HL_ST_OK, (u32)total, 0, 0u);
        return;
    }
    (void)((i32 (*)(i32, u32, uint64_t, u32, uint64_t *))(uintptr_t)env->fn_raw_seek)(rfd, 0u, off, 0u, &pos_out);
    uint64_t rem = total - off;
    u32 to_send = (max_len == 0u || (uint64_t)max_len > rem) ? (u32)rem : max_len;

    wr_u32_le(s->resp_hdr + 0, HL_RESP_MAGIC);
    wr_u16_le(s->resp_hdr + 4, HL_ST_OK);
    wr_u16_le(s->resp_hdr + 6, 0u);
    wr_u32_le(s->resp_hdr + 8, total > 0xFFFFFFFFu ? 0xFFFFFFFFu : (u32)total);
    wr_u32_le(s->resp_hdr + 12, to_send);
    cache_clean(env, s->resp_hdr, 64u);
    if (send_all(env, fd, s->resp_hdr, 16u)) {
        u32 left = to_send;
        while (left > 0u) {
            u32 want = left > HL_IO_BYTES ? HL_IO_BYTES : left;
            u32 got = 0u;
            i32 rc = raw_read_cached(env, rfd, s->io_buf, want, &got);
            if (rc < 0 || got == 0u || got > want) break;
            if (!send_all(env, fd, s->io_buf, got)) break;
            left -= got;
        }
    }
    ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
}

static void handle_begin_write(const struct sta_env *env, struct sta_state *s, int fd, u32 payload_len) {
    if (payload_len != 16u) {
        send_resp(env, s, fd, HL_ST_PARAM, 0u, 0, 0u);
        return;
    }
    if (!recv_to_buf(env, s, fd, 16u)) return;
    u32 kind = rd_u32_le(s->io_buf + 0);
    u32 slot = rd_u32_le(s->io_buf + 4);
    u32 total = rd_u32_le(s->io_buf + 8);
    u32 exp_crc = rd_u32_le(s->io_buf + 12);
    char dst[48], tmp[48];
    if (!resolve_write_target(kind, slot, dst, tmp) || total == 0u || total > HL_MAX_FILE_BYTES) {
        send_resp(env, s, fd, HL_ST_PARAM, 0u, 0, 0u);
        return;
    }
    if (kind == HL_KIND_CAMS_CFG && total != 548u && total != 364u) {
        send_resp(env, s, fd, HL_ST_PARAM, 0u, 0, 0u);
        return;
    }
    if ((kind == HL_KIND_STA_WIFI || kind == HL_KIND_QS_PHONES) && total > 4096u) {
        send_resp(env, s, fd, HL_ST_PARAM, 0u, 0, 0u);
        return;
    }
    close_wr_tmp(env, s, 1);
    mcopy(s->wr_dst, dst, 48u);
    mcopy(s->wr_tmp, tmp, 48u);
    if (!file_open_obj(env, s->wr_fobj, s->wr_tmp, env->fs_create)) {
        s->wr_tmp[0] = 0;
        send_resp(env, s, fd, HL_ST_IO, 0u, 0, 0u);
        return;
    }
    s->wr_kind = kind;
    s->wr_slot = slot;
    s->wr_total = total;
    s->wr_written = 0u;
    s->wr_exp_crc = exp_crc;
    s->wr_crc = 0xFFFFFFFFu;
    s->wr_open = 1u;
    s->wr_active = 1u;
    send_resp(env, s, fd, HL_ST_OK, total, 0, 0u);
}

static void handle_write_chunk(const struct sta_env *env, struct sta_state *s, int fd, u32 offset, u32 payload_len) {
    if (!s->wr_active || !s->wr_open) {
        send_resp(env, s, fd, HL_ST_STATE, 0u, 0, 0u);
        return;
    }
    if (offset != s->wr_written || payload_len == 0u || payload_len > HL_IO_BYTES ||
        payload_len > s->wr_total - s->wr_written) {
        send_resp(env, s, fd, HL_ST_PARAM, s->wr_written, 0, 0u);
        return;
    }
    if (!recv_to_buf(env, s, fd, payload_len)) return;
    u32 done = 0u;
    u32 rc = ((u32 (*)(u32, const void *, u32, u32 *))(uintptr_t)env->fn_fd_write)(
        s->wr_fobj[2], s->io_buf, payload_len, &done);
    if (rc != 0u || done != payload_len) {
        send_resp(env, s, fd, HL_ST_IO, s->wr_written, 0, 0u);
        return;
    }
    s->wr_crc = crc32_upd(s->wr_crc, s->io_buf, payload_len);
    s->wr_written += payload_len;
    send_resp(env, s, fd, HL_ST_OK, s->wr_written, 0, 0u);
}

static void handle_commit_write(const struct sta_env *env, struct sta_state *s, int fd) {
    if (!s->wr_active) {
        send_resp(env, s, fd, HL_ST_STATE, 0u, 0, 0u);
        return;
    }
    u32 got_crc = ~s->wr_crc;
    if (s->wr_written != s->wr_total || got_crc != s->wr_exp_crc) {
        close_wr_tmp(env, s, 1);
        send_resp(env, s, fd, HL_ST_CRC, got_crc, 0, 0u);
        return;
    }
    u32 kind = s->wr_kind;
    char dst[48], tmp[48];
    mcopy(dst, s->wr_dst, 48u);
    mcopy(tmp, s->wr_tmp, 48u);
    close_wr_tmp(env, s, 0);
    ((u32 (*)(const char *))(uintptr_t)env->fn_file_delete)(dst);
    u32 rc = ((u32 (*)(const char *, const char *))(uintptr_t)env->fn_file_rename)(tmp, dst);
    if (rc != env->fs_success) {
        send_resp(env, s, fd, HL_ST_IO, rc, 0, 0u);
        return;
    }
    if (kind == HL_KIND_POSE || kind == HL_KIND_POSE_NAMES) s->pending_reload |= HL_RELOAD_POSE;
    else if (kind == HL_KIND_NP3) s->pending_reload |= HL_RELOAD_NP3;
    else if (kind == HL_KIND_LUT) s->pending_reload |= HL_RELOAD_LUT;
    else if (kind == HL_KIND_NAMES || kind == HL_KIND_CAMS_CFG) s->pending_reload |= HL_RELOAD_CAMS;
    else if (kind == HL_KIND_SHUTTER) s->pending_reload |= HL_RELOAD_SOUND;
    send_resp(env, s, fd, HL_ST_OK, got_crc, 0, 0u);
}

static void handle_reload(const struct sta_env *env, struct sta_state *s, int fd, u32 mask) {
    if (mask == 0u) mask = s->pending_reload;
    u32 done = 0u;
    if ((mask & HL_RELOAD_NP3) && env->fn_reload_np3) {
        ((u32 (*)(void))(uintptr_t)env->fn_reload_np3)();
        done |= HL_RELOAD_NP3;
    }
    if ((mask & HL_RELOAD_LUT) && env->fn_reload_lut) {
        ((u32 (*)(void))(uintptr_t)env->fn_reload_lut)();
        done |= HL_RELOAD_LUT;
    }
    if ((mask & HL_RELOAD_SOUND) && env->fn_reload_sound) {
        ((u32 (*)(void))(uintptr_t)env->fn_reload_sound)();
        done |= HL_RELOAD_SOUND;
    }
    if ((mask & HL_RELOAD_CAMS) && env->fn_reload_cams) {
        ((u32 (*)(void))(uintptr_t)env->fn_reload_cams)();
        done |= HL_RELOAD_CAMS;
    }
    if ((mask & HL_RELOAD_POSE) && env->fn_pose_load) {
        ((u32 (*)(void))(uintptr_t)env->fn_pose_load)();
        done |= HL_RELOAD_POSE;
    }
    s->pending_reload &= ~done;
    send_resp(env, s, fd, HL_ST_OK, done, 0, 0u);
}

static int build_lvp_path(u32 folder, u32 num, char out[36]) {
    if (folder < 100u || folder > 999u || num > 9999u) return 0;
    u32 pos = 0u;
    sapp_s(out, 36u, &pos, "A:\\DCIM\\");
    sapp_c(out, 36u, &pos, (char)('0' + (folder / 100u) % 10u));
    sapp_c(out, 36u, &pos, (char)('0' + (folder / 10u) % 10u));
    sapp_c(out, 36u, &pos, (char)('0' + folder % 10u));
    sapp_s(out, 36u, &pos, "NZ_30\\LVP_");
    sapp_c(out, 36u, &pos, (char)('0' + (num / 1000u) % 10u));
    sapp_c(out, 36u, &pos, (char)('0' + (num / 100u) % 10u));
    sapp_c(out, 36u, &pos, (char)('0' + (num / 10u) % 10u));
    sapp_c(out, 36u, &pos, (char)('0' + num % 10u));
    sapp_s(out, 36u, &pos, ".JPG");
    out[pos] = 0;
    return 1;
}

static void handle_stat_live_batch(const struct sta_env *env, struct sta_state *s, int fd, u32 folder, u32 p1) {
    u32 start = p1 >> 16;
    u32 count = p1 & 0xFFFFu;
    if (folder < 100u || folder > 999u || start > 9999u || count == 0u || count > 256u) {
        send_resp(env, s, fd, HL_ST_PARAM, 0u, 0, 0u);
        return;
    }
    char path[36];
    for (u32 i = 0; i < count; ++i) {
        u32 sz = 0u;
        if (start + i <= 9999u && build_lvp_path(folder, start + i, path)) {
            sz = raw_file_size(env, path);
        }
        wr_u32_le(s->io_buf + i * 4u, sz);
    }
    send_resp(env, s, fd, HL_ST_OK, count, s->io_buf, count * 4u);
}

static void handle_read_live_chunk(const struct sta_env *env, struct sta_state *s, int fd, u32 p0, u32 offset, u32 payload_len) {
    u32 folder = p0 >> 16;
    u32 num = p0 & 0xFFFFu;
    char path[36];
    if (payload_len != 4u || !build_lvp_path(folder, num, path)) {
        send_resp(env, s, fd, HL_ST_PARAM, 0u, 0, 0u);
        return;
    }
    if (!recv_to_buf(env, s, fd, 4u)) return;
    u32 req_len = rd_u32_le(s->io_buf);
    i32 rfd = ((i32 (*)(const char *, u32, u32))(uintptr_t)env->fn_raw_open)(path, 0u, 0u);
    if (rfd < 0) {
        send_resp(env, s, fd, HL_ST_NOT_FOUND, 0u, 0, 0u);
        return;
    }
    uint64_t total = 0u, pos_out = 0u;
    (void)((i32 (*)(i32, u32, uint64_t, u32, uint64_t *))(uintptr_t)env->fn_raw_seek)(rfd, 0u, 0u, 2u, &total);
    if ((uint64_t)offset >= total) {
        ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
        send_resp(env, s, fd, HL_ST_OK, (u32)total, 0, 0u);
        return;
    }
    uint64_t rem = total - (uint64_t)offset;
    u32 to_send = (req_len == 0u || (uint64_t)req_len > rem) ? (u32)rem : req_len;
    u32 total32 = total > 0xFFFFFFFFu ? 0xFFFFFFFFu : (u32)total;
    (void)((i32 (*)(i32, u32, uint64_t, u32, uint64_t *))(uintptr_t)env->fn_raw_seek)(rfd, 0u, (uint64_t)offset, 0u, &pos_out);

    wr_u32_le(s->resp_hdr + 0, HL_RESP_MAGIC);
    wr_u16_le(s->resp_hdr + 4, HL_ST_OK);
    wr_u16_le(s->resp_hdr + 6, 0u);
    wr_u32_le(s->resp_hdr + 8, total32);
    wr_u32_le(s->resp_hdr + 12, to_send);
    cache_clean(env, s->resp_hdr, 64u);
    if (send_all(env, fd, s->resp_hdr, 16u)) {
        u32 left = to_send;
        while (left > 0u) {
            u32 want = left > HL_IO_BYTES ? HL_IO_BYTES : left;
            u32 got = 0u;
            i32 rc = raw_read_cached(env, rfd, s->io_buf, want, &got);
            if (rc < 0 || got == 0u || got > want) break;
            if (!send_all(env, fd, s->io_buf, got)) break;
            left -= got;
        }
    }
    ((i32 (*)(i32))(uintptr_t)env->fn_raw_close)(rfd);
}

static int valid_lv_dram(u32 lcd_base, u32 addr, u32 span) {
    u32 min_addr = (lcd_base == 0x20144000u) ? 0x40000000u : 0x20000000u;
    if (!span || (addr & 3u)) return 0;
    if (addr < min_addr || addr + span <= addr || addr + span > 0xFF800000u) return 0;
    return 1;
}

static void invalidate_lv_plane(const struct sta_env *env, u32 addr, u32 bytes) {
    if (env->fn_range_service && addr >= 0x80000000u) {
        u32 start = addr & ~63u;
        u32 end = (addr + bytes + 63u) & ~63u;
        (void)((i32 (*)(u32, u32, u32, u32))(uintptr_t)env->fn_range_service)(start, end - start, 2u, 2u);
        __asm__ volatile("dsb" ::: "memory");
    } else {
        cache_discard(env, (void *)(uintptr_t)(addr & ~63u), (bytes + 63u) & ~63u);
    }
}

static int flush_lv_buf(const struct sta_env *env, int fd, struct sta_state *s, u32 *pos) {
    if (*pos == 0u) return 1;
    cache_clean(env, s->io_buf, (*pos + 63u) & ~63u);
    int ok = send_all(env, fd, s->io_buf, *pos);
    *pos = 0u;
    return ok;
}

static void handle_grab_lv(const struct sta_env *env, struct sta_state *s, int fd, u32 scale) {
    if (!env->lcd_base) {
        send_resp(env, s, fd, HL_ST_STATE, 0u, 0, 0u);
        return;
    }
    if (scale != 1u && scale != 3u) scale = 2u;

    u32 lcd = env->lcd_base;
    u32 size = *(const volatile u32 *)(uintptr_t)(lcd + 0x204u);
    u32 sw = size & 0xFFFFu;
    u32 sh = size >> 16;
    if (sw != HL_LCD_SRC_W || sh < HL_LCD_H_MIN || sh > HL_LCD_H_MAX) {
        send_resp(env, s, fd, HL_ST_BUSY, 0u, 0, 0u);
        return;
    }
    u32 slot = (*(const volatile u32 *)(uintptr_t)(lcd + 0x260u) >> 8) & 3u;
    u32 y_addr = *(const volatile u32 *)(uintptr_t)(lcd + 0x210u + 4u * slot);
    u32 yp = *(const volatile u32 *)(uintptr_t)(lcd + 0x240u);
    u32 uv_addr = *(const volatile u32 *)(uintptr_t)(lcd + 0x220u + 4u * slot);
    u32 uvp = *(const volatile u32 *)(uintptr_t)(lcd + 0x250u);
    u32 y_span = yp * sh;
    u32 uv_span = uvp * (sh >> 1);
    if (yp < sw || yp > 2048u || (yp & 3u) || uvp < sw || uvp > 2048u || (uvp & 3u) ||
        !valid_lv_dram(lcd, y_addr, y_span) || !valid_lv_dram(lcd, uv_addr, uv_span)) {
        send_resp(env, s, fd, HL_ST_BUSY, 0u, 0, 0u);
        return;
    }

    invalidate_lv_plane(env, y_addr, y_span);
    invalidate_lv_plane(env, uv_addr, uv_span);

    u32 ow, oh;
    if (scale == 1u) {
        ow = sw;
        oh = sh & ~1u;
    } else if (scale == 3u) {
        ow = (sw / 3u) & ~1u;
        oh = (sh / 3u) & ~1u;
    } else {
        ow = (sw >> 1) & ~1u;
        oh = (sh >> 1) & ~1u;
    }
    u32 y_bytes = ow * oh;
    u32 uv_bytes = ow * (oh >> 1);
    u32 total_len = 8u + y_bytes + uv_bytes;

    wr_u32_le(s->resp_hdr + 0, HL_RESP_MAGIC);
    wr_u16_le(s->resp_hdr + 4, HL_ST_OK);
    wr_u16_le(s->resp_hdr + 6, 0u);
    wr_u32_le(s->resp_hdr + 8, (oh << 16) | ow);
    wr_u32_le(s->resp_hdr + 12, total_len);
    cache_clean(env, s->resp_hdr, 64u);
    if (!send_all(env, fd, s->resp_hdr, 16u)) return;

    u32 bpos = 0u;
    wr_u16_le(s->io_buf + 0, (u16)ow);
    wr_u16_le(s->io_buf + 2, (u16)oh);
    s->io_buf[4] = 1u; /* NV12 BT.601 studio-swing */
    s->io_buf[5] = (u8)scale;
    wr_u16_le(s->io_buf + 6, 0u);
    bpos = 8u;

    /* Stream Y plane */
    for (u32 r = 0u; r < oh; ++r) {
        if (bpos + ow > HL_IO_BYTES) {
            if (!flush_lv_buf(env, fd, s, &bpos)) return;
        }
        u32 src_row = (scale == 1u) ? r : ((scale == 3u) ? (r * 3u) : (r << 1));
        const volatile u8 *src = (const volatile u8 *)(uintptr_t)(y_addr + src_row * yp);
        u8 *dst = s->io_buf + bpos;
        if (scale == 1u) {
            for (u32 x = 0u; x < ow; ++x) dst[x] = src[x];
        } else if (scale == 3u) {
            u32 sx = 0u;
            for (u32 x = 0u; x < ow; ++x, sx += 3u) dst[x] = src[sx];
        } else {
            u32 x = 0u;
            for (; x + 3u < ow; x += 4u) {
                dst[x] = src[x << 1];
                dst[x + 1u] = src[(x + 1u) << 1];
                dst[x + 2u] = src[(x + 2u) << 1];
                dst[x + 3u] = src[(x + 3u) << 1];
            }
            for (; x < ow; ++x) dst[x] = src[x << 1];
        }
        bpos += ow;
    }

    /* Stream UV plane */
    u32 uv_rows = oh >> 1;
    u32 uv_pairs = ow >> 1;
    for (u32 ur = 0u; ur < uv_rows; ++ur) {
        if (bpos + ow > HL_IO_BYTES) {
            if (!flush_lv_buf(env, fd, s, &bpos)) return;
        }
        u32 src_row = (scale == 1u) ? ur : ((scale == 3u) ? (ur * 3u) : (ur << 1));
        const volatile u8 *src = (const volatile u8 *)(uintptr_t)(uv_addr + src_row * uvp);
        u8 *dst = s->io_buf + bpos;
        if (scale == 1u) {
            for (u32 x = 0u; x < ow; ++x) dst[x] = src[x];
        } else if (scale == 3u) {
            u32 sx = 0u;
            for (u32 x = 0u; x < uv_pairs; ++x, sx += 6u) {
                dst[x << 1] = src[sx];
                dst[(x << 1) + 1u] = src[sx + 1u];
            }
        } else {
            for (u32 x = 0u; x < uv_pairs; ++x) {
                dst[x << 1] = src[x << 2];
                dst[(x << 1) + 1u] = src[(x << 2) + 1u];
            }
        }
        bpos += ow;
    }
    (void)flush_lv_buf(env, fd, s, &bpos);
}

static void handle_lv_jpeg_start(const struct sta_env *env, struct sta_state *s, int fd) {
    u32 movie_mode = *(const volatile u32 *)(uintptr_t)HL_MOVIE_MODE_RAM;
    if (movie_mode == 2u) {
        stop_lv_jpeg_if_active(env, s);
        send_resp(env, s, fd, HL_ST_STATE, 0x564944u, 0, 0u); /* 'VID' */
        return;
    }
    if (!env->fn_lv_prep || !env->fn_lv_start) {
        send_resp(env, s, fd, HL_ST_STATE, 0u, 0, 0u);
        return;
    }
    (void)((u32 (*)(u32))(uintptr_t)env->fn_lv_prep)(0u);
    u32 cb = env->lv_cb_cell ? *(const volatile u32 *)(uintptr_t)env->lv_cb_cell : 0u;
    u32 rc = ((u32 (*)(u32))(uintptr_t)env->fn_lv_start)(cb);
    if (rc == 0u || rc == 0x1Du) {
        s->lv_jpeg_active = 1u;
        send_resp(env, s, fd, HL_ST_OK, rc, 0, 0u);
    } else {
        send_resp(env, s, fd, HL_ST_BUSY, rc, 0, 0u);
    }
}

static void handle_lv_jpeg_stop(const struct sta_env *env, struct sta_state *s, int fd) {
    stop_lv_jpeg_if_active(env, s);
    send_resp(env, s, fd, HL_ST_OK, 0u, 0, 0u);
}

static void handle_lv_jpeg_grab(const struct sta_env *env, struct sta_state *s, int fd) {
    u32 movie_mode = *(const volatile u32 *)(uintptr_t)HL_MOVIE_MODE_RAM;
    if (movie_mode == 2u) {
        stop_lv_jpeg_if_active(env, s);
        send_resp(env, s, fd, HL_ST_STATE, 0x564944u, 0, 0u); /* 'VID' */
        return;
    }
    if (!env->fn_lv_get_frame) {
        send_resp(env, s, fd, HL_ST_STATE, 0u, 0, 0u);
        return;
    }
    u32 pair[2];
    int got_frame = 0;
    for (u32 tries = 0u; tries < 4u; ++tries) {
        pair[0] = 0u;
        pair[1] = 0u;
        u32 rc = ((u32 (*)(u32 *))(uintptr_t)env->fn_lv_get_frame)(pair);
        if (rc == 0u && pair[1] != 0u) {
            got_frame = 1;
            break;
        }
        sleep_ms(env, 5u);
    }
    if (!got_frame) {
        send_resp(env, s, fd, HL_ST_BUSY, 0u, 0, 0u);
        return;
    }
    u32 desc = pair[1];
    if (!valid_lv_dram(env->lcd_base, desc, 32u)) {
        send_resp(env, s, fd, HL_ST_BUSY, 0u, 0, 0u);
        return;
    }
    u32 jpeg_ptr = *(const volatile u32 *)(uintptr_t)(desc + 0x18u);
    u32 jpeg_len = *(const volatile u32 *)(uintptr_t)(desc + 0x1Cu);
    if (jpeg_len < 256u || jpeg_len > 262144u || !valid_lv_dram(env->lcd_base, jpeg_ptr, jpeg_len)) {
        send_resp(env, s, fd, HL_ST_BUSY, jpeg_len, 0, 0u);
        return;
    }
    invalidate_lv_plane(env, jpeg_ptr, jpeg_len);

    wr_u32_le(s->resp_hdr + 0, HL_RESP_MAGIC);
    wr_u16_le(s->resp_hdr + 4, HL_ST_OK);
    wr_u16_le(s->resp_hdr + 6, 0u);
    wr_u32_le(s->resp_hdr + 8, jpeg_len);
    wr_u32_le(s->resp_hdr + 12, jpeg_len);
    cache_clean(env, s->resp_hdr, 64u);
    if (!send_all(env, fd, s->resp_hdr, 16u)) return;

    u32 off = 0u;
    const volatile u8 *src = (const volatile u8 *)(uintptr_t)jpeg_ptr;
    while (off < jpeg_len) {
        u32 chunk = jpeg_len - off;
        if (chunk > HL_IO_BYTES) chunk = HL_IO_BYTES;
        for (u32 i = 0u; i < chunk; ++i) s->io_buf[i] = src[off + i];
        cache_clean(env, s->io_buf, (chunk + 63u) & ~63u);
        if (!send_all(env, fd, s->io_buf, chunk)) return;
        off += chunk;
    }
}

static void handle_af_drive(const struct sta_env *env, struct sta_state *s, int fd) {
    if (!env->fn_af_drive) {
        send_resp(env, s, fd, HL_ST_STATE, 0u, 0, 0u);
        return;
    }
    u32 cb = env->af_cb_cell ? *(const volatile u32 *)(uintptr_t)env->af_cb_cell : 0u;
    u32 rc = ((u32 (*)(u32))(uintptr_t)env->fn_af_drive)(cb);
    if (rc == 0u || rc == 0x1Au || rc == 0x1Cu) {
        send_resp(env, s, fd, HL_ST_OK, rc, 0, 0u);
    } else {
        send_resp(env, s, fd, HL_ST_BUSY, rc, 0, 0u);
    }
}

static void handle_capture(const struct sta_env *env, struct sta_state *s, int fd, u32 af) {
    if (!env->fn_shutter) {
        send_resp(env, s, fd, HL_ST_STATE, 0u, 0, 0u);
        return;
    }
    u8 param[24];
    mzero(param, 24u);
    param[0] = af ? 1u : 0u;
    wr_u32_le(param + 4, 1u);
    wr_u32_le(param + 12, 1u);
    u32 cb = env->shutter_cb_cell ? *(const volatile u32 *)(uintptr_t)env->shutter_cb_cell : 0u;
    u32 rc = ((u32 (*)(const void *, u32))(uintptr_t)env->fn_shutter)(param, cb);
    if (rc == 0u) {
        send_resp(env, s, fd, HL_ST_OK, rc, 0, 0u);
    } else {
        send_resp(env, s, fd, HL_ST_BUSY, rc, 0, 0u);
    }
}

static u32 *get_plut_state(const struct sta_env *env) {
    if (env->fn_plut_get) {
        return ((u32 *(*)(void))(uintptr_t)env->fn_plut_get)();
    }
    return env->ptr_plut_state ? (u32 *)(uintptr_t)env->ptr_plut_state : 0;
}

static void exec_param_get(const struct sta_env *env, u32 out[16]) {
    mzero(out, 64u);
    out[0] = 1u; /* version */
    if (env->fn_sound_get) {
        u32 *snd = ((u32 *(*)(void))(uintptr_t)env->fn_sound_get)();
        if (snd) {
            u32 *hb = (u32 *)(uintptr_t)snd[108 / 4]; /* HALF_BUFFER = +108 */
            if (hb) {
                u32 hc = hb[36 / 4]; /* ENABLED = +36 */
                if (hc <= 6u) out[0] |= (hc << 8);
            }
        }
    }
    u32 *plut = get_plut_state(env);
    if (plut) {
        out[1] = plut[0];
        out[2] = plut[16]; /* ST_STRENGTH = +64 */
    }
    if (env->fn_tonemode_get) {
        u32 *tm = ((u32 *(*)(void))(uintptr_t)env->fn_tonemode_get)();
        if (tm) out[3] = tm[0];
    }
    if (env->fn_face_v2_get) {
        u32 *fv = ((u32 *(*)(void))(uintptr_t)env->fn_face_v2_get)();
        if (fv) out[4] = fv[0];
    }
    if (env->fn_bird_v1_get) {
        u32 *bv = ((u32 *(*)(void))(uintptr_t)env->fn_bird_v1_get)();
        if (bv) out[5] = bv[0];
    }
    if (env->fn_setting_get) {
        u32 (*sget)(u32) = (u32 (*)(u32))(uintptr_t)env->fn_setting_get;
        u32 base = sget(0x0C2Bu);
        u32 sub = 0u;
        if (base == 6u) sub = sget(0x0C3Du);
        else if (base == 4u) sub = sget(0x0C3Cu);
        out[6] = base * 100u + sub;
    }
    out[7] = (u32)(*(const volatile u8 *)(uintptr_t)HL_FOCUS_MODE_RAM);
    if (env->fn_live_photo_get) {
        u32 *lp = ((u32 *(*)(void))(uintptr_t)env->fn_live_photo_get)();
        if (lp) out[8] = lp[0];
    }
    if (env->fn_cam_state_get) {
        u32 *cs = ((u32 *(*)(void))(uintptr_t)env->fn_cam_state_get)();
        if (cs) {
            u32 ctrl = cs[0];
            u32 aid = ctrl & 0xFFu;
            out[9] = ((ctrl & 0x200u) == 0u && aid < 64u) ? (aid + 1u) : 0u;
            out[13] = cs[300 / 4]; /* CS_LEAK_BYTE = 300 */
        }
    }
    if (env->fn_pose_get) {
        u32 *pg = ((u32 *(*)(void))(uintptr_t)env->fn_pose_get)();
        if (pg) out[10] = pg[0] <= 30u ? pg[0] : 0u;
    }
    /* Fn1/Fn2 7-mode mapping */
    {
        u32 *fk = env->fn_fnkey_get ? ((u32 *(*)(void))(uintptr_t)env->fn_fnkey_get)() : 0;
        u32 *sc = env->fn_fn_scene_get ? ((u32 *(*)(void))(uintptr_t)env->fn_fn_scene_get)() : 0;
        u32 sc3 = sc ? sc[3] : 0u;
        u32 sc_p = sc3 & 0xFFu;
        u32 ex1 = (sc3 >> 8) & 0xFFu;
        u32 ex2 = (sc3 >> 16) & 0xFFu;
        u32 b1 = 0u, b2 = 0u;
        if (ex1 >= 1u && ex1 <= 3u) b1 = ex1;
        else if (sc_p == 1u) b1 = 4u;
        else if (fk && fk[0] == 1u) b1 = 5u;
        else if (fk && fk[3] == 1u) b1 = 6u;
        else if (fk && fk[2] == 1u) b1 = 1u;

        if (ex2 >= 1u && ex2 <= 3u) b2 = ex2;
        else if (sc_p == 2u) b2 = 4u;
        else if (fk && fk[0] == 2u) b2 = 5u;
        else if (fk && fk[3] == 2u) b2 = 6u;
        else if (fk && fk[2] == 2u) b2 = 1u;

        out[11] = b1;
        out[12] = b2;
        if (sc) {
            out[14] = sc[0];
            out[15] = sc[1];
        }
    }
}

static void handle_param_get(const struct sta_env *env, struct sta_state *s, int fd) {
    u32 out[16];
    exec_param_get(env, out);
    mcopy(s->io_buf, out, sizeof(out));
    send_resp(env, s, fd, HL_ST_OK, 1u, s->io_buf, sizeof(out));
}

static u32 exec_param_set(const struct sta_env *env, u32 param_id, u32 value, u32 extra0, u32 extra1, u32 has_extra) {
    u32 ok = 0u;
    switch (param_id) {
        case 1u: { /* lut_slot 0..32 */
            u32 *plut = get_plut_state(env);
            if (plut && value <= 32u) {
                plut[0] = value;
                if (env->fn_plut_save) ((void (*)(void))(uintptr_t)env->fn_plut_save)();
                if (env->fn_plut_preview) ((void (*)(u32 *, u32, u32))(uintptr_t)env->fn_plut_preview)(plut, value, 1u);
                if (env->fn_lv_refresh) ((void (*)(u32, u32))(uintptr_t)env->fn_lv_refresh)(0u, 0xC23469BCu);
                ok = 1u;
            }
            break;
        }
        case 2u: { /* lut_strength_idx 0..9 */
            u32 *plut = get_plut_state(env);
            if (plut && value <= 9u) {
                plut[16] = value;
                if (env->fn_plut_save) ((void (*)(void))(uintptr_t)env->fn_plut_save)();
                if (env->fn_plut_preview) ((void (*)(u32 *, u32, u32))(uintptr_t)env->fn_plut_preview)(plut, plut[0], 1u);
                if (env->fn_lv_refresh) ((void (*)(u32, u32))(uintptr_t)env->fn_lv_refresh)(0u, 0xC23469BCu);
                ok = 1u;
            }
            break;
        }
        case 3u: { /* tone_mode 0..2: write + save WTM1 + lock/restore independent movie PC */
            if (env->fn_tonemode_get && value <= 2u) {
                u32 *tm = ((u32 *(*)(void))(uintptr_t)env->fn_tonemode_get)();
                if (tm) {
                    tm[0] = value;
                    __asm__ volatile("dmb ish" ::: "memory");
                    if (env->fn_tonemode_save) ((void (*)(void))(uintptr_t)env->fn_tonemode_save)();
                    if (env->fn_setting_get && env->fn_setting_set) {
                        u32 (*sget)(u32) = (u32 (*)(u32))(uintptr_t)env->fn_setting_get;
                        void (*sset)(u32, u32) = (void (*)(u32, u32))(uintptr_t)env->fn_setting_set;
                        u32 in_movie = (*(volatile u32 *)(uintptr_t)HL_MOVIE_MODE_RAM == 2u) ? 1u : 0u;
                        if (value == 1u || value == 2u) {
                            if ((tm[4] & 1u) == 0u) {
                                u32 orig_same = sget(0x0C20u) & 0xFFu;
                                u32 orig_pc = sget(0x0C1Fu) & 0xFFu;
                                tm[4] = 1u | (orig_same << 8) | (orig_pc << 16);
                            }
                            sset(0x0C20u, 0u);
                            if (in_movie) {
                                /* Nudge 0x0C1F (2 -> 1) so live movie MIPU rebuilds immediately with STANDARD */
                                sset(0x0C1Fu, 2u);
                                if (env->fn_sleep_ms) ((void (*)(u32))(uintptr_t)env->fn_sleep_ms)(25u);
                            }
                            sset(0x0C1Fu, 1u);
                        } else {
                            u32 restored_pc = 1u;
                            u32 restored_same = 0u;
                            if ((tm[4] & 1u) != 0u) {
                                u32 saved = tm[4];
                                tm[4] = 0u;
                                restored_same = (saved >> 8) & 0xFFu;
                                restored_pc = (saved >> 16) & 0xFFu;
                                sset(0x0C1Fu, restored_pc);
                                sset(0x0C20u, restored_same);
                            }
                            if (in_movie) {
                                /* Nudge movie PC briefly so live view immediately rebuilds back to SDR */
                                if (restored_same != 0u) {
                                    u32 cur_photo = sget(0x0526u) & 0xFFu;
                                    sset(0x0C20u, 0u);
                                    sset(0x0C1Fu, (cur_photo == 1u) ? 2u : 1u);
                                    if (env->fn_sleep_ms) ((void (*)(u32))(uintptr_t)env->fn_sleep_ms)(25u);
                                    sset(0x0C1Fu, restored_pc);
                                    sset(0x0C20u, restored_same);
                                } else {
                                    u32 alt = (restored_pc == 1u) ? 2u : 1u;
                                    sset(0x0C1Fu, alt);
                                    if (env->fn_sleep_ms) ((void (*)(u32))(uintptr_t)env->fn_sleep_ms)(25u);
                                    sset(0x0C1Fu, restored_pc);
                                }
                            }
                        }
                        __asm__ volatile("dmb ish" ::: "memory");
                    }
                    ok = 1u;
                }
            }
            break;
        }
        case 4u: { /* face_v2 0..1 */
            if (env->fn_face_v2_get && value <= 1u) {
                u32 *fv = ((u32 *(*)(void))(uintptr_t)env->fn_face_v2_get)();
                if (fv) { fv[0] = value; ok = 1u; }
            }
            break;
        }
        case 5u: { /* bird_v1 0..2 */
            if (env->fn_bird_v1_get && value <= 2u) {
                u32 *bv = ((u32 *(*)(void))(uintptr_t)env->fn_bird_v1_get)();
                if (bv) { bv[0] = value; ok = 1u; }
            }
            break;
        }
        case 6u: { /* af_area_code: auto-route photo 0x1042B30F vs movie 0x1042B2D9 */
            u32 in_movie = (*(volatile u8 *)(uintptr_t)0xC2016AACu != 0u) ? 1u : 0u;
            u32 setter = in_movie ? env->fn_af_area_set : 0x1042B30Fu;
            if (setter) {
                ((void (*)(u32))(uintptr_t)setter)(value);
                if (env->fn_lv_refresh) ((void (*)(u32, u32))(uintptr_t)env->fn_lv_refresh)(0u, 0xC23469BCu);
                ok = 1u;
            }
            break;
        }
        case 8u: { /* live_photo 0..1 */
            if (env->fn_live_photo_get && value <= 1u) {
                u32 *lp = ((u32 *(*)(void))(uintptr_t)env->fn_live_photo_get)();
                if (lp) {
                    lp[0] = value;
                    lp[3] = 0u; /* clear APPLIED so live_tick applies safely on UI thread */
                    __asm__ volatile("dmb ish" ::: "memory");
                    if (env->fn_live_photo_save) ((void (*)(void))(uintptr_t)env->fn_live_photo_save)();
                    ok = 1u;
                }
            }
            break;
        }
        case 9u: { /* active_cam_id: 0=OFF(pause), 1..32=Cloud C01..C32, 33..64=LUT F01..F32 */
            if (value == 0u) {
                if (env->fn_cam_pause) {
                    (void)((u32 (*)(u32, u32))(uintptr_t)env->fn_cam_pause)(0u, 0u);
                    ok = 1u;
                }
            } else if (value <= 64u && env->fn_cam_apply) {
                (void)((u32 (*)(u32, u32))(uintptr_t)env->fn_cam_apply)(value - 1u, 0u);
                ok = 1u;
            }
            break;
        }
        case 10u: { /* pose_id: 0=OFF, 1..30=pose 01..30 (immediate display on camera) */
            if (env->fn_pose_get && value <= 30u) {
                u32 *pg = ((u32 *(*)(void))(uintptr_t)env->fn_pose_get)();
                if (pg) {
                    pg[0] = value;
                    __asm__ volatile("dmb ish" ::: "memory");
                    if (env->fn_pose_save) ((void (*)(void))(uintptr_t)env->fn_pose_save)();
                    if (env->fn_lv_refresh) ((void (*)(u32, u32))(uintptr_t)env->fn_lv_refresh)(0u, 0xC23469BCu);
                    ok = 1u;
                }
            }
            break;
        }
        case 13u: { /* film_leak 0..4 */
            if (env->fn_cam_state_get && value <= 4u) {
                u32 *cs = ((u32 *(*)(void))(uintptr_t)env->fn_cam_state_get)();
                if (cs) { cs[300 / 4] = value; ok = 1u; }
            }
            break;
        }
        case 14u: { /* fn_scene recipe (word0/word1) */
            if (env->fn_fn_scene_get) {
                u32 *sc = ((u32 *(*)(void))(uintptr_t)env->fn_fn_scene_get)();
                if (sc) {
                    sc[0] = has_extra ? extra0 : value;
                    if (has_extra) {
                        u32 af_base = extra1 & 0xFFu;
                        u32 af_sub = (extra1 >> 8) & 0xFFu;
                        if ((af_base != 6u && af_base != 4u) || af_sub > 2u) {
                            extra1 = (extra1 & 0xFFFF0000u) | 6u | (1u << 8);
                        }
                        sc[1] = extra1;
                    }
                    if (env->fn_fn_scene_save) ((void (*)(void))(uintptr_t)env->fn_fn_scene_save)();
                    ok = 1u;
                }
            }
            break;
        }
        case 16u: /* fn1_bind 0..6 */
        case 17u: /* fn2_bind 0..6 */ {
            if (value <= 6u && (env->fn_fnkey_get || env->fn_fn_scene_get)) {
                u32 btn = (param_id == 16u) ? 1u : 2u;
                u32 key = (param_id == 16u) ? 0x1141u : 0x1144u;
                u32 *fk = env->fn_fnkey_get ? ((u32 *(*)(void))(uintptr_t)env->fn_fnkey_get)() : 0;
                u32 *sc = env->fn_fn_scene_get ? ((u32 *(*)(void))(uintptr_t)env->fn_fn_scene_get)() : 0;
                if (fk) {
                    if (fk[0] == btn) fk[0] = 0u;
                    if (fk[2] == btn) fk[2] = 0u;
                    if (fk[3] == btn) fk[3] = 0u;
                }
                if (sc) {
                    u32 sc3 = sc[3];
                    if ((sc3 & 0xFFu) == btn) sc3 &= ~0xFFu;
                    if (btn == 1u) sc3 &= ~0xFF00u;
                    else sc3 &= ~0xFF0000u;
                    if (value >= 1u && value <= 3u) {
                        sc3 |= (btn == 1u) ? (value << 8) : (value << 16);
                    } else if (value == 4u) {
                        sc3 = (sc3 & ~0xFFu) | btn;
                    }
                    sc[3] = sc3;
                }
                if (fk) {
                    if (value == 5u) fk[0] = btn;
                    else if (value == 6u) fk[3] = btn;
                }
                if (env->fn_setting_set) {
                    ((void (*)(u32, u32))(uintptr_t)env->fn_setting_set)(key, 0u);
                }
                __asm__ volatile("dmb ish" ::: "memory");
                if (fk && env->fn_fnkey_save) ((void (*)(void))(uintptr_t)env->fn_fnkey_save)();
                if (sc && env->fn_fn_scene_save) ((void (*)(void))(uintptr_t)env->fn_fn_scene_save)();
                ok = 1u;
            }
            break;
        }
        case 18u: { /* half_press_sound choice: 0=OFF, 1=HALF.WAV, 2..6=SHUTTER 0..4 */
            if (value <= 6u && env->fn_sound_get && env->fn_half_select) {
                u32 *snd = ((u32 *(*)(void))(uintptr_t)env->fn_sound_get)();
                if (snd) {
                    ((void (*)(u32, u32 *))(uintptr_t)env->fn_half_select)(value, snd);
                    if (env->fn_sound_save) ((void (*)(void))(uintptr_t)env->fn_sound_save)();
                    ok = 1u;
                }
            }
            break;
        }
        case 19u: { /* mode_look_enabled: 0 or 1 */
            if (value <= 1u && env->fn_modelook_get) {
                u32 *ml = ((u32 *(*)(void))(uintptr_t)env->fn_modelook_get)();
                if (ml) {
                    /* Hold WL-MLM lock briefly (word 14 = offset 56) so 100ms worker cannot race. */
                    u32 tries = 20u;
                    while (ml[14] != 0u && tries-- > 0u) {
                        if (env->fn_sleep_ms) ((void (*)(u32))(uintptr_t)env->fn_sleep_ms)(5u);
                    }
                    ml[14] = 1u;
                    __asm__ volatile("dmb ish" ::: "memory");
                    ml[0] = value;
                    ml[12] = 0xFFu; /* LAST_MODE = INITIAL_LAST_MODE */
                    __asm__ volatile("dmb ish" ::: "memory");
                    if (env->fn_modelook_save) ((void (*)(void))(uintptr_t)env->fn_modelook_save)();
                    if (value == 1u && env->fn_setting_get && env->fn_modelook_apply) {
                        u32 cur_dial = ((u32 (*)(u32))(uintptr_t)env->fn_setting_get)(0x1901u);
                        if (cur_dial <= 10u && cur_dial != 4u) {
                            u32 applied = ((u32 (*)(u32))(uintptr_t)env->fn_modelook_apply)(cur_dial);
                            if (applied) ml[12] = cur_dial;
                        }
                    }
                    __asm__ volatile("dmb ish" ::: "memory");
                    ml[14] = 0u;
                    ok = 1u;
                }
            }
            break;
        }
        case 20u: { /* mode_look_bind: value = dial_mode | (cam_id << 8), optional extra0 = 29-bit filter word */
            u32 dial = value & 0xFFu;
            u32 cam_id = (value >> 8) & 0xFFu;
            if (dial <= 10u && dial != 4u && cam_id <= 64u && env->fn_modelook_get) {
                u32 *ml = ((u32 *(*)(void))(uintptr_t)env->fn_modelook_get)();
                if (ml) {
                    u32 tries = 20u;
                    while (ml[14] != 0u && tries-- > 0u) {
                        if (env->fn_sleep_ms) ((void (*)(u32))(uintptr_t)env->fn_sleep_ms)(5u);
                    }
                    ml[14] = 1u;
                    __asm__ volatile("dmb ish" ::: "memory");
                    u8 *cam_ids = (u8 *)ml + 128u;
                    /* Mirror U1 (6 <-> 7) and U2 (8 <-> 10) legacy/primary dial indices so stock
                     * 0x1901 always hits the phone's binding regardless of dial code variant. */
                    u32 alias = dial;
                    if (dial == 7u) alias = 6u;
                    else if (dial == 6u) alias = 7u;
                    else if (dial == 8u) alias = 10u;
                    else if (dial == 10u) alias = 8u;
                    cam_ids[dial] = (u8)cam_id;
                    cam_ids[alias] = (u8)cam_id;
                    if (has_extra) {
                        u32 w = (extra0 & 0x1FFFFFFFu) | 1u;
                        ml[1u + dial] = w;
                        ml[1u + alias] = w;
                    } else if (cam_id != 0u) {
                        ml[1u + dial] |= 1u;
                        ml[1u + alias] |= 1u;
                    } else {
                        /* Unbinding cam_id=0 clears standalone slot valid bit if no filter given */
                        ml[1u + dial] = 0u;
                        ml[1u + alias] = 0u;
                    }
                    __asm__ volatile("dmb ish" ::: "memory");
                    if (env->fn_modelook_save) ((void (*)(void))(uintptr_t)env->fn_modelook_save)();
                    if (env->fn_setting_get && env->fn_modelook_apply) {
                        u32 cur_dial = ((u32 (*)(u32))(uintptr_t)env->fn_setting_get)(0x1901u);
                        if ((cur_dial == dial || cur_dial == alias) && ml[0] == 1u) {
                            if (cam_id != 0u) {
                                (void)((u32 (*)(u32))(uintptr_t)env->fn_modelook_apply)(cur_dial);
                            } else if (env->fn_cam_pause) {
                                (void)((u32 (*)(u32, u32))(uintptr_t)env->fn_cam_pause)(0u, 0u);
                            }
                            ml[12] = cur_dial;
                        }
                    }
                    __asm__ volatile("dmb ish" ::: "memory");
                    ml[14] = 0u;
                    ok = 1u;
                }
            }
            break;
        }
        case 21u: { /* pose_style_flags: bit0=mirror, bits1..2=color(0..3), bits3..7=scale(0..12) */
            if (env->fn_pose_get) {
                u32 *pg = ((u32 *(*)(void))(uintptr_t)env->fn_pose_get)();
                if (pg) {
                    u32 sf = value & 0xFFu;
                    if (((sf >> 3) & 0x1Fu) > 12u) sf &= ~(0x1Fu << 3);
                    pg[2] = sf;
                    __asm__ volatile("dmb ish" ::: "memory");
                    if (env->fn_pose_save) ((void (*)(void))(uintptr_t)env->fn_pose_save)();
                    ok = 1u;
                }
            }
            break;
        }
        case 22u: { /* u_profile_lo: value = u_idx(0..2) | (cam_id<<8, 0xFF=keep), extra0=p0, extra1=p1 */
            u32 u_idx = value & 0xFFu;
            u32 cam_id = (value >> 8) & 0xFFu;
            if (u_idx < 3u && has_extra && env->fn_modelook_get) {
                u32 *ml = ((u32 *(*)(void))(uintptr_t)env->fn_modelook_get)();
                if (ml) {
                    u32 tries = 20u;
                    while (ml[14] != 0u && tries-- > 0u) {
                        if (env->fn_sleep_ms) ((void (*)(u32))(uintptr_t)env->fn_sleep_ms)(5u);
                    }
                    ml[14] = 1u;
                    __asm__ volatile("dmb ish" ::: "memory");
                    u32 *up = &ml[(144u / 4u) + u_idx * 4u];
                    up[0] = extra0;
                    up[1] = extra1;
                    if (cam_id != 0xFFu && cam_id <= 64u) {
                        u8 *cam_ids = (u8 *)ml + 128u;
                        u32 d0 = (u_idx == 0u) ? 7u : ((u_idx == 1u) ? 8u : 9u);
                        u32 d1 = (u_idx == 0u) ? 6u : ((u_idx == 1u) ? 10u : 9u);
                        cam_ids[d0] = (u8)cam_id;
                        cam_ids[d1] = (u8)cam_id;
                        if (cam_id != 0u) {
                            ml[1u + d0] |= 1u;
                            ml[1u + d1] |= 1u;
                        } else {
                            ml[1u + d0] = 0u;
                            ml[1u + d1] = 0u;
                        }
                    }
                    __asm__ volatile("dmb ish" ::: "memory");
                    ml[14] = 0u;
                    ok = 1u;
                }
            }
            break;
        }
        case 23u: { /* u_profile_hi: value = u_idx(0..2) | (apply_now<<8), extra0=p2, extra1=p3 */
            u32 u_idx = value & 0xFFu;
            u32 apply_now = (value >> 8) & 0xFFu;
            if (u_idx < 3u && has_extra && env->fn_modelook_get) {
                u32 *ml = ((u32 *(*)(void))(uintptr_t)env->fn_modelook_get)();
                if (ml) {
                    u32 tries = 20u;
                    while (ml[14] != 0u && tries-- > 0u) {
                        if (env->fn_sleep_ms) ((void (*)(u32))(uintptr_t)env->fn_sleep_ms)(5u);
                    }
                    ml[14] = 1u;
                    __asm__ volatile("dmb ish" ::: "memory");
                    u32 *up = &ml[(144u / 4u) + u_idx * 4u];
                    up[2] = extra0;
                    up[3] = extra1;
                    __asm__ volatile("dmb ish" ::: "memory");
                    if (env->fn_modelook_save) ((void (*)(void))(uintptr_t)env->fn_modelook_save)();
                    if (apply_now && env->fn_setting_get && env->fn_modelook_apply) {
                        u32 cur_dial = ((u32 (*)(u32))(uintptr_t)env->fn_setting_get)(0x1901u);
                        u32 match = (u_idx == 0u && (cur_dial == 6u || cur_dial == 7u)) ||
                                    (u_idx == 1u && (cur_dial == 8u || cur_dial == 10u)) ||
                                    (u_idx == 2u && cur_dial == 9u);
                        if (match && ml[0] == 1u) {
                            (void)((u32 (*)(u32))(uintptr_t)env->fn_modelook_apply)(cur_dial);
                            ml[12] = cur_dial;
                            if (env->fn_lv_refresh) ((void (*)(u32, u32))(uintptr_t)env->fn_lv_refresh)(0u, 0xC23469BCu);
                        }
                    }
                    __asm__ volatile("dmb ish" ::: "memory");
                    ml[14] = 0u;
                    ok = 1u;
                }
            }
            break;
        }
        default:
            break;
    }
    return ok;
}

static void build_slot_path(u32 kind, u32 slot, char out[40]) {
    u32 pos = 0u;
    mzero(out, 40u);
    if (kind == HL_KIND_NP3) {
        const char p[] = "A:\\Z30\\NP3\\B";
        for (u32 i = 0u; p[i]; ++i) out[pos++] = p[i];
    } else {
        const char p[] = "A:\\Z30\\LUT\\LUT";
        for (u32 i = 0u; p[i]; ++i) out[pos++] = p[i];
    }
    out[pos++] = (char)('0' + (slot / 10u));
    out[pos++] = (char)('0' + (slot % 10u));
    out[pos++] = '.'; out[pos++] = 'Y'; out[pos++] = 'F'; out[pos++] = '4';
    out[pos] = 0;
}

static void build_swap_tmp_path(u32 kind, char out[40]) {
    const char *p = (kind == HL_KIND_NP3) ? "A:\\Z30\\NP3\\_SWP.TMP" : "A:\\Z30\\LUT\\_SWP.TMP";
    u32 pos = 0u;
    mzero(out, 40u);
    while (p[pos] && pos < 39u) { out[pos] = p[pos]; ++pos; }
    out[pos] = 0;
}

static int file_exists_probe(const struct sta_env *env, const char *path) {
    u32 obj[12];
    if (!file_open_obj(env, obj, path, 0u)) return 0;
    file_close_obj(env, obj);
    return 1;
}

/* Returns HL_ST_OK / HL_ST_PARAM / HL_ST_IO / HL_ST_NOT_FOUND */
static u32 exec_slot_op(const struct sta_env *env, u32 op, u32 kind, u32 slot_a, u32 slot_b) {
    if ((kind != HL_KIND_NP3 && kind != HL_KIND_LUT) || slot_a < 1u || slot_a > 32u) {
        return HL_ST_PARAM;
    }
    if (!env->fn_file_delete || !env->fn_file_rename) {
        return HL_ST_IO;
    }
    u32 (*fdel)(const char *) = (u32 (*)(const char *))(uintptr_t)env->fn_file_delete;
    u32 (*fren)(const char *, const char *) = (u32 (*)(const char *, const char *))(uintptr_t)env->fn_file_rename;
    char pa[40], pb[40], tmp[40];
    build_slot_path(kind, slot_a, pa);

    if (op == 1u) { /* DELETE */
        if (kind == HL_KIND_LUT) {
            u32 *plut = get_plut_state(env);
            if (plut && plut[0] == slot_a) {
                plut[0] = 0u;
                __asm__ volatile("dmb ish" ::: "memory");
                if (env->fn_plut_preview) ((void (*)(u32 *, u32, u32))(uintptr_t)env->fn_plut_preview)(plut, 0u, 1u);
                if (env->fn_plut_save) ((void (*)(void))(uintptr_t)env->fn_plut_save)();
                if (env->fn_lv_refresh) ((void (*)(u32, u32))(uintptr_t)env->fn_lv_refresh)(0u, 0xC23469BCu);
            }
        } else {
            u32 *np3 = env->fn_np3_get ? ((u32 *(*)(void))(uintptr_t)env->fn_np3_get)() : 0;
            if (np3 && np3[0] == slot_a) {
                np3[0] = 0u;
                __asm__ volatile("dmb ish" ::: "memory");
                if (env->fn_np3_preview) ((void (*)(u32 *, u32, u32))(uintptr_t)env->fn_np3_preview)(np3, 0u, 1u);
                if (env->fn_plut_save) ((void (*)(void))(uintptr_t)env->fn_plut_save)();
                if (env->fn_lv_refresh) ((void (*)(u32, u32))(uintptr_t)env->fn_lv_refresh)(0u, 0xC23469BCu);
            }
        }
        (void)fdel(pa);
        if (kind == HL_KIND_NP3 && env->fn_reload_np3) ((void (*)(void))(uintptr_t)env->fn_reload_np3)();
        if (kind == HL_KIND_LUT && env->fn_reload_lut) ((void (*)(void))(uintptr_t)env->fn_reload_lut)();
        return HL_ST_OK;
    }

    if (op == 2u) { /* SWAP / MOVE */
        if (slot_b < 1u || slot_b > 32u || slot_a == slot_b) return HL_ST_PARAM;
        build_slot_path(kind, slot_b, pb);
        build_swap_tmp_path(kind, tmp);
        (void)fdel(tmp);
        int has_a = file_exists_probe(env, pa);
        int has_b = file_exists_probe(env, pb);
        if (!has_a && !has_b) return HL_ST_NOT_FOUND;
        if (has_a && has_b) {
            if (fren(pa, tmp) != env->fs_success) return HL_ST_IO;
            if (fren(pb, pa) != env->fs_success) {
                (void)fren(tmp, pa); /* rollback */
                return HL_ST_IO;
            }
            if (fren(tmp, pb) != env->fs_success) {
                (void)fren(pa, pb); /* rollback */
                (void)fren(tmp, pa);
                return HL_ST_IO;
            }
        } else if (has_a) {
            if (fren(pa, pb) != env->fs_success) return HL_ST_IO;
        } else {
            if (fren(pb, pa) != env->fs_success) return HL_ST_IO;
        }
        /* Update active RAM slot pointer if it pointed to slot_a or slot_b */
        if (kind == HL_KIND_LUT) {
            u32 *plut = get_plut_state(env);
            if (plut && (plut[0] == slot_a || plut[0] == slot_b)) {
                plut[0] = (plut[0] == slot_a) ? slot_b : slot_a;
                __asm__ volatile("dmb ish" ::: "memory");
                if (env->fn_plut_save) ((void (*)(void))(uintptr_t)env->fn_plut_save)();
            }
            if (env->fn_reload_lut) ((void (*)(void))(uintptr_t)env->fn_reload_lut)();
        } else {
            u32 *np3 = env->fn_np3_get ? ((u32 *(*)(void))(uintptr_t)env->fn_np3_get)() : 0;
            if (np3 && (np3[0] == slot_a || np3[0] == slot_b)) {
                np3[0] = (np3[0] == slot_a) ? slot_b : slot_a;
                __asm__ volatile("dmb ish" ::: "memory");
                if (env->fn_plut_save) ((void (*)(void))(uintptr_t)env->fn_plut_save)();
            }
            if (env->fn_reload_np3) ((void (*)(void))(uintptr_t)env->fn_reload_np3)();
        }
        return HL_ST_OK;
    }

    return HL_ST_PARAM;
}

static void exec_modelook_get(const struct sta_env *env, u8 out[112]) {
    mzero(out, 112u);
    if (env->fn_setting_get) {
        out[1] = (u8)(((u32 (*)(u32))(uintptr_t)env->fn_setting_get)(0x1901u) & 0xFFu);
    }
    if (env->fn_pose_get) {
        u32 *pg = ((u32 *(*)(void))(uintptr_t)env->fn_pose_get)();
        if (pg) out[2] = (u8)(pg[2] & 0xFFu);
    }
    if (env->fn_modelook_get) {
        u32 *ml = ((u32 *(*)(void))(uintptr_t)env->fn_modelook_get)();
        if (ml) {
            out[0] = (u8)(ml[0] & 1u);
            mcopy(out + 4u, &ml[1], 44u);          /* u32 slots[11] at [4..47] */
            mcopy(out + 48u, (u8 *)ml + 128u, 11u); /* u8 cam_ids[11] at [48..58] */
            /* Mirror U1 (6 <-> 7) and U2 (8 <-> 10) for consistent UI readout */
            if (out[48u + 7u] == 0u && out[48u + 6u] != 0u) out[48u + 7u] = out[48u + 6u];
            if (out[48u + 6u] == 0u && out[48u + 7u] != 0u) out[48u + 6u] = out[48u + 7u];
            if (out[48u + 8u] == 0u && out[48u + 10u] != 0u) out[48u + 8u] = out[48u + 10u];
            if (out[48u + 10u] == 0u && out[48u + 8u] != 0u) out[48u + 10u] = out[48u + 8u];
            mcopy(out + 64u, (u8 *)ml + 144u, 48u); /* U1/U2/U3 16B profiles at [64..111] */
        }
    }
}

static void handle_slot_op(const struct sta_env *env, struct sta_state *s, int fd, u32 p0) {
    if (s->wr_active) {
        send_resp(env, s, fd, HL_ST_BUSY, 0u, 0, 0u);
        return;
    }
    u32 op = p0 & 0xFFu;
    u32 kind = (p0 >> 8) & 0xFFu;
    u32 slot_a = (p0 >> 16) & 0xFFu;
    u32 slot_b = (p0 >> 24) & 0xFFu;
    u32 st = exec_slot_op(env, op, kind, slot_a, slot_b);
    send_resp(env, s, fd, (u16)st, p0, 0, 0u);
}

static void handle_modelook_get(const struct sta_env *env, struct sta_state *s, int fd) {
    u8 out[112];
    exec_modelook_get(env, out);
    mcopy(s->io_buf, out, 112u);
    send_resp(env, s, fd, HL_ST_OK, 112u, s->io_buf, 112u);
}

static void handle_param_set(const struct sta_env *env, struct sta_state *s, int fd, u32 param_id, u32 value, u32 plen) {
    u32 extra[2] = {0u, 0u};
    u32 has_extra = 0u;
    if (plen == 8u) {
        if (!recv_to_buf(env, s, fd, 8u)) return;
        extra[0] = rd_u32_le(s->io_buf + 0);
        extra[1] = rd_u32_le(s->io_buf + 4);
        has_extra = 1u;
    } else if (plen > 0u) {
        send_resp(env, s, fd, HL_ST_PARAM, param_id, 0, 0u);
        return;
    }
    u32 ok = exec_param_set(env, param_id, value, extra[0], extra[1], has_extra);
    send_resp(env, s, fd, ok ? HL_ST_OK : HL_ST_PARAM, param_id, 0, 0u);
}

static void exec_imenu_get(const struct sta_env *env, u8 out[36]) {
    mzero(out, 36u);
    if (env->fn_setting_get) {
        u32 (*sget)(u32) = (u32 (*)(u32))(uintptr_t)env->fn_setting_get;
        for (u32 i = 0u; i < 12u; ++i) {
            out[i] = (u8)(sget(0x1135u + i) & 0xFFu);
        }
    }
    if (env->fn_imenu_state) {
        u8 *im = ((u8 *(*)(void))(uintptr_t)env->fn_imenu_state)();
        if (im) {
            mcopy(out + 12u, im + 28u, 12u); /* page 1 extension overrides (WIM1) */
            mcopy(out + 24u, im + 4u, 12u);  /* page 2 codes (WIM2) */
        }
    }
}

static u32 exec_imenu_set(const struct sta_env *env, const u8 req[36]) {
    if (env->fn_setting_set) {
        void (*sset)(u32, u32) = (void (*)(u32, u32))(uintptr_t)env->fn_setting_set;
        for (u32 i = 0u; i < 12u; ++i) {
            u8 v = req[i];
            if (v != 0xFFu && v < 0x40u) {
                sset(0x1135u + i, (u32)v);
            }
        }
    }
    if (env->fn_imenu_state) {
        u8 *im = ((u8 *(*)(void))(uintptr_t)env->fn_imenu_state)();
        if (im) {
            for (u32 i = 0u; i < 12u; ++i) {
                u8 ov = req[12u + i];
                im[28u + i] = (ov >= 0x50u && ov <= 0x5Au) ? ov : 0u;
                u8 c2 = req[24u + i];
                if (c2 < 0x40u || (c2 >= 0x50u && c2 <= 0x5Au)) {
                    im[4u + i] = c2;
                }
            }
            __asm__ volatile("dmb ish" ::: "memory");
            if (env->fn_imenu_save1) ((void (*)(void))(uintptr_t)env->fn_imenu_save1)();
            if (env->fn_imenu_save) ((void (*)(void))(uintptr_t)env->fn_imenu_save)();
            return 1u;
        }
    }
    return 0u;
}

static void handle_imenu_get(const struct sta_env *env, struct sta_state *s, int fd) {
    u8 out[36];
    exec_imenu_get(env, out);
    mcopy(s->io_buf, out, sizeof(out));
    send_resp(env, s, fd, HL_ST_OK, 36u, s->io_buf, sizeof(out));
}

static void handle_imenu_set(const struct sta_env *env, struct sta_state *s, int fd, u32 plen) {
    if (plen != 36u) {
        send_resp(env, s, fd, HL_ST_PARAM, plen, 0, 0u);
        return;
    }
    if (!recv_to_buf(env, s, fd, 36u)) return;
    u8 req[36];
    mcopy(req, s->io_buf, 36u);
    u32 ok = exec_imenu_set(env, req);
    send_resp(env, s, fd, ok ? HL_ST_OK : HL_ST_STATE, ok ? 36u : 0u, 0, 0u);
}

static u32 serve_client(const struct sta_env *env, struct sta_state *s, int fd) {
    u8 hdr_raw[20];
    u32 cmds = 0u;
    s->timeout[0] = 15u;
    s->timeout[1] = s->timeout[2] = s->timeout[3] = 0u;
    ((int (*)(int, u32, u32, const void *, u32))(uintptr_t)env->fn_sock_setopt)(
        fd, HL_SOL_SOCKET, HL_SO_SNDTIMEO, s->timeout, 16u);
    ((int (*)(int, u32, u32, const void *, u32))(uintptr_t)env->fn_sock_setopt)(
        fd, HL_SOL_SOCKET, HL_SO_RCVTIMEO, s->timeout, 16u);
    s->timeout[0] = 65536u;
    (void)((int (*)(int, u32, u32, const void *, u32))(uintptr_t)env->fn_sock_setopt)(
        fd, HL_SOL_SOCKET, HL_SO_SNDBUF, s->timeout, 4u);

    /* Calibrate local IP from accepted socket if still empty */
    if (s->local_ip[0] == 0u) {
        mzero(s->baddr, 64u);
        s->length[0] = 16u;
        cache_clean(env, s->length, 64u);
        if (((int (*)(int, void *, u32 *))(uintptr_t)env->fn_sock_getsockname)(fd, s->baddr, s->length) == 0) {
            cache_discard(env, s->baddr, 64u);
            if (s->baddr[4] != 0u) {
                for (u32 i = 0; i < 4u; ++i) s->local_ip[i] = s->baddr[4u + i];
            }
        }
    }

    if (s->local_ip[0] != 0u) {
        set_status_accepted(s, s->local_ip);
    }
    s->client_active = 1u;
    s->last_active_ms = now_ms(env);
    while (!s->stop_req) {
        /* Poll with 1 s select so idle connections are not killed by SO_RCVTIMEO (15 s)
         * and Stop requests take effect promptly. */
        s->ready[0] = 1u << (u32)(fd - 1);
        s->timeout[0] = 1u;
        s->timeout[1] = s->timeout[2] = s->timeout[3] = 0u;
        cache_clean(env, s->ready, 64u);
        int sr = ((int (*)(int, void *, void *, void *, const void *))(uintptr_t)env->fn_sock_select)(
            fd, s->ready, 0, 0, s->timeout);
        if (sr < 0) break;
        if (sr == 0) {
            u32 limit = idle_limit_ms(s);
            if (limit > 0u && (u32)(now_ms(env) - s->last_active_ms) >= limit) {
                set_status(s, "Idle off");
                s->stop_req = 1u;
                break;
            }
            continue;
        }
        if (!recv_all(env, s, fd, hdr_raw, 20u)) break;
        u32 magic = rd_u32_le(hdr_raw + 0);
        if (magic != HL_REQ_MAGIC) break;
        u16 cmd = (u16)((u16)hdr_raw[4] | ((u16)hdr_raw[5] << 8));
        u16 flags = (u16)((u16)hdr_raw[6] | ((u16)hdr_raw[7] << 8));
        u32 p0 = rd_u32_le(hdr_raw + 8);
        u32 p1 = rd_u32_le(hdr_raw + 12);
        u32 plen = rd_u32_le(hdr_raw + 16);
        s->last_active_ms = now_ms(env);

        switch (cmd) {
            case HL_CMD_PING:            handle_ping(env, s, fd); break;
            case HL_CMD_LIST_PHOTOS:     handle_list_photos(env, s, fd, flags, p0, p1); break;
            case HL_CMD_READ_THUMB:      handle_read_thumb(env, s, fd, plen); break;
            case HL_CMD_READ_FILE:       handle_read_file(env, s, fd, plen); break;
            case HL_CMD_BEGIN_WRITE:     handle_begin_write(env, s, fd, plen); break;
            case HL_CMD_WRITE_CHUNK:     handle_write_chunk(env, s, fd, p0, plen); break;
            case HL_CMD_COMMIT_WRITE:    handle_commit_write(env, s, fd); break;
            case HL_CMD_ABORT_WRITE:     close_wr_tmp(env, s, 1); send_resp(env, s, fd, HL_ST_OK, 0u, 0, 0u); break;
            case HL_CMD_RELOAD_MASK:     handle_reload(env, s, fd, p0); break;
            case HL_CMD_STAT_LIVE_BATCH: handle_stat_live_batch(env, s, fd, p0, p1); break;
            case HL_CMD_READ_LIVE_CHUNK: handle_read_live_chunk(env, s, fd, p0, p1, plen); break;
            case HL_CMD_GRAB_LV:         handle_grab_lv(env, s, fd, p0); break;
            case HL_CMD_LV_JPEG_START:   handle_lv_jpeg_start(env, s, fd); break;
            case HL_CMD_LV_JPEG_STOP:    handle_lv_jpeg_stop(env, s, fd); break;
            case HL_CMD_LV_JPEG_GRAB:    handle_lv_jpeg_grab(env, s, fd); break;
            case HL_CMD_AF_DRIVE:        handle_af_drive(env, s, fd); break;
            case HL_CMD_CAPTURE:         handle_capture(env, s, fd, p0); break;
            case HL_CMD_PARAM_GET:       handle_param_get(env, s, fd); break;
            case HL_CMD_PARAM_SET:       handle_param_set(env, s, fd, p0, p1, plen); break;
            case HL_CMD_IMENU_GET:       handle_imenu_get(env, s, fd); break;
            case HL_CMD_IMENU_SET:       handle_imenu_set(env, s, fd, plen); break;
            case HL_CMD_SLOT_OP:         handle_slot_op(env, s, fd, p0); break;
            case HL_CMD_MODELOOK_GET:    handle_modelook_get(env, s, fd); break;
            case HL_CMD_SHUTDOWN_STA:
                send_resp(env, s, fd, HL_ST_OK, 0u, 0, 0u);
                s->stop_req = 1u;
                break;
            default:
                send_resp(env, s, fd, HL_ST_PARAM, cmd, 0, 0u);
                break;
        }
        if (cmds == 0u && s->local_ip[0] != 0u) {
            set_status_connected(s, s->local_ip);
        }
        cmds++;
        s->last_active_ms = now_ms(env);
    }
    close_wr_tmp(env, s, 1);
    stop_lv_jpeg_if_active(env, s);
    s->client_active = 0u;
    s->last_active_ms = now_ms(env);
    return cmds;
}

static void run_sta_worker(const struct sta_env *env, struct sta_state *s) {
    u8 radio = *(volatile u8 *)(uintptr_t)env->radio_running_ptr;
    u32 qs_busy = env->qs_busy_ptr ? *(volatile u32 *)(uintptr_t)env->qs_busy_ptr : 0u;
    if (radio || qs_busy) {
        set_status(s, "Radio in use");
        return;
    }
    if (!load_wifi_configs(env, s)) {
        set_status(s, "Fail: STA_WIFI");
        return;
    }

    ((void (*)(u32))(uintptr_t)env->fn_awake_hold)(HL_AWAKE_NUM);
    s->stop_req = 0u;
    s->connected = 0u;
    s->listen_fd = -1;
    s->udp_fd = -1;
    s->client_fd = -1;

    if (!wifi_connect_any(env, s)) {
        ((void (*)(u32))(uintptr_t)env->fn_awake_release)(HL_AWAKE_NUM);
        return;
    }

    /* Open send-only UDP broadcast beacon socket (never bound, never placed in select()). */
    s->udp_fd = ((int (*)(int, int, int))(uintptr_t)env->fn_sock_socket)(HL_AF_INET, HL_SOCK_DGRAM, 0);
    if (s->udp_fd >= 1 && s->udp_fd <= 32) {
        s->timeout[0] = 1u;
        ((int (*)(int, u32, u32, const void *, u32))(uintptr_t)env->fn_sock_setopt)(
            s->udp_fd, HL_SOL_SOCKET, HL_SO_BROADCAST, s->timeout, 4u);
    } else {
        s->udp_fd = -1;
    }

    /* Open TCP listener on 0.0.0.0:15741 */
    s->listen_fd = ((int (*)(int, int, int))(uintptr_t)env->fn_sock_socket)(HL_AF_INET, HL_SOCK_STREAM, 0);
    if (s->listen_fd < 1 || s->listen_fd > 32) {
        set_status(s, "Fail: socket");
        goto cleanup;
    }
    mzero(s->addr, 16u);
    s->addr[0] = 16u;
    s->addr[1] = HL_AF_INET;
    s->addr[2] = (u8)(HL_TCP_PORT >> 8);
    s->addr[3] = (u8)(HL_TCP_PORT & 0xFFu);
    if (((int (*)(int, const void *, u32))(uintptr_t)env->fn_sock_bind)(s->listen_fd, s->addr, 16u) != 0 ||
        ((int (*)(int, int))(uintptr_t)env->fn_sock_listen)(s->listen_fd, 2) != 0) {
        set_status(s, "Fail: listen");
        goto cleanup;
    }

    s->last_active_ms = now_ms(env);
    u32 last_beacon_ms = 0u;
    int beacon_sent = 0;
    while (!s->stop_req) {
        u32 now = now_ms(env);
        u32 limit = idle_limit_ms(s);
        if (limit > 0u && (u32)(now - s->last_active_ms) >= limit) {
            set_status(s, "Idle off");
            break;
        }
        if (s->udp_fd >= 1 && (!beacon_sent || (u32)(now - last_beacon_ms) >= 1000u)) {
            send_beacon(env, s);
            last_beacon_ms = now;
            beacon_sent = 1;
        }

        /* Z30 select() uses bit (fd - 1); watch only listen_fd (proven in tcp_test.c:serve). */
        s->ready[0] = 1u << (u32)(s->listen_fd - 1);
        s->timeout[0] = 1u;
        s->timeout[1] = s->timeout[2] = s->timeout[3] = 0u;
        cache_clean(env, s->ready, 64u);
        int rc = ((int (*)(int, void *, void *, void *, const void *))(uintptr_t)env->fn_sock_select)(
            s->listen_fd, s->ready, 0, 0, s->timeout);
        if (rc < 0) {
            set_status(s, "Fail: select");
            break;
        }
        if (rc == 0) continue;

        s->length[0] = 16u;
        cache_clean(env, s->length, 64u);
        int cfd = ((int (*)(int, void *, u32 *))(uintptr_t)env->fn_sock_accept)(s->listen_fd, s->addr, s->length);
        if (cfd < 1 || cfd > 32) {
            sleep_ms(env, 50u);
            continue;
        }
        s->client_fd = cfd;
        u32 cmds = serve_client(env, s, cfd);
        ((int (*)(int))(uintptr_t)env->fn_sock_close)(cfd);
        s->client_fd = -1;
        if (s->connected && !s->stop_req) {
            if (cmds == 0u) set_status_ip_err(s, s->local_ip);
            else set_status_ip(s, s->local_ip);
        }
    }

cleanup:
    wifi_shutdown_all(env, s);
    ((void (*)(u32))(uintptr_t)env->fn_awake_release)(HL_AWAKE_NUM);
    if (s->status[0] == 'I' && s->status[1] == 'P') set_status(s, "OFF");
}

static int make_task(const struct sta_env *env, struct sta_state *s) {
    static const char name[8] = "WL-STA";
    if (s->task_state) return s->task_state == 1u;
    s->task_state = 2u;
    s->config[0] = 1u;       /* Core 1 */
    s->config[1] = 32u;      /* Priority 32 */
    s->config[2] = 16384u;   /* 16 KiB stack */
    s->config[3] = 0u;
    for (u32 i = 0; i < 8u; ++i) ((char *)&s->config[4])[i] = name[i];
    ((void (*)(void *, const void *))(uintptr_t)env->fn_event_create)(&s->task[8], &s->config[4]);
    if ((i32)s->task[8] <= 0) return 0;
    s->task[11] = s->on_event;
    s->task[12] = 1u;
    if (((int (*)(void *, void (*)(void), const void *))(uintptr_t)env->fn_task_build)(
            s->task, (void (*)(void))(uintptr_t)s->task_entry, s->config) != 0 ||
        (i32)s->task[0] <= 0) {
        return 0;
    }
    if (((int (*)(void *))(uintptr_t)env->fn_task_start)(s->task) != 0) return 0;
    s->task_state = 1u;
    return 1;
}

static u32 start_sta_worker(const struct sta_env *env, struct sta_state *s, u32 is_boot) {
    if (s->busy) {
        update_ui_texts(s);
        return 0u;
    }
    if (!make_task(env, s)) {
        set_status(s, "Fail: task");
        update_ui_texts(s);
        return 0u;
    }
    s->boot_attempt = is_boot;
    s->start_ms = now_ms(env);
    s->stop_req = 0u;
    s->busy = 1u;
    set_status(s, "Starting...");
    update_ui_texts(s);
    __asm__ volatile("dmb sy" ::: "memory");
    ((void (*)(void *, u32))(uintptr_t)env->fn_event_post)(s->task, 1u);
    return 1u;
}

__attribute__((section(".text.entry"), used))
u32 halolab_sta(u32 cmd, struct sta_state *s, const struct sta_env *env, u32 a, u32 b) {
    switch (cmd) {
        case ENT_WIFI_EVT:
            wifi_event_cb(s, a, b);
            return 0u;
        case ENT_TASK:
            ((void (*)(void *))(uintptr_t)env->fn_event_dispatch)(s->task);
            for (;;) sleep_ms(env, 1000u);
        case ENT_RUN:
            run_sta_worker(env, s);
            s->boot_attempt = 0u;
            __asm__ volatile("dmb sy" ::: "memory");
            s->busy = 0u;
            update_ui_texts(s);
            return 0u;
        case ENT_STOP:
            s->stop_req = 1u;
            if (s->busy) set_status(s, "Stopping...");
            update_ui_texts(s);
            return 0u;
        case ENT_TOGGLE:
            if (s->busy) {
                /* Guard against accidental double-press cancelling while Wi-Fi is still joining. */
                if (!s->connected && (u32)(now_ms(env) - s->start_ms) < 6000u) {
                    update_ui_texts(s);
                    return 0u;
                }
                s->stop_req = 1u;
                set_status(s, "Stopping...");
                update_ui_texts(s);
                return 0u;
            }
            return start_sta_worker(env, s, 0u);
        case ENT_START:
            return start_sta_worker(env, s, 0u);
        case ENT_BOOT_TICK: {
            if (s->boot_done) return 0u;
            s->boot_done = 1u;
            load_autoboot_cfg(env, s);
            u8 radio = *(volatile u8 *)(uintptr_t)env->radio_running_ptr;
            u32 qs_busy = env->qs_busy_ptr ? *(volatile u32 *)(uintptr_t)env->qs_busy_ptr : 0u;
            if (s->auto_boot && !s->busy && !radio && !qs_busy) {
                return start_sta_worker(env, s, 1u);
            }
            return 0u;
        }
        case ENT_TOGGLE_AUTOBOOT:
            s->auto_boot = s->auto_boot ? 0u : 1u;
            save_autoboot_cfg(env, s);
            update_ui_texts(s);
            return s->auto_boot;
        case ENT_CYCLE_NET:
            s->net_choice = (s->net_choice + 1u) % (HL_MAX_NETS + 1u);
            update_ui_texts(s);
            return s->net_choice;
        case ENT_CYCLE_IDLE:
            s->idle_mode = (s->idle_mode + 1u) % 3u;
            update_ui_texts(s);
            return s->idle_mode;
        case ENT_REFRESH_UI:
            update_ui_texts(s);
            return s->connected;
        case ENT_PARAM_GET:
            if (!a) return 0u;
            exec_param_get(env, (u32 *)(uintptr_t)a);
            return 1u;
        case ENT_PARAM_SET: {
            if (!a) return 0u;
            const u32 *req = (const u32 *)(uintptr_t)a;
            return exec_param_set(env, req[0], req[1], req[2], req[3], req[4]);
        }
        case ENT_IMENU_GET:
            if (!a) return 0u;
            exec_imenu_get(env, (u8 *)(uintptr_t)a);
            return 1u;
        case ENT_IMENU_SET:
            if (!a) return 0u;
            return exec_imenu_set(env, (const u8 *)(uintptr_t)a);
        case ENT_SLOT_OP: {
            if (!a) return 0x201Du;
            const u32 *req = (const u32 *)(uintptr_t)a;
            u32 st = exec_slot_op(env, req[0], req[1], req[2], req[3]);
            if (st == HL_ST_OK) return 0x2001u;
            if (st == HL_ST_PARAM || st == HL_ST_NOT_FOUND) return 0x201Du;
            return 0x2002u;
        }
        case ENT_MODELOOK_GET:
            if (!a) return 0u;
            exec_modelook_get(env, (u8 *)(uintptr_t)a);
            return 1u;
        default:
            return 0u;
    }
}

_Static_assert(__builtin_offsetof(struct sta_state, status) == 32u, "OFF_STATUS mismatch");
_Static_assert(__builtin_offsetof(struct sta_state, switch_txt) == 60u, "OFF_SWITCH_TXT mismatch");
_Static_assert(__builtin_offsetof(struct sta_state, net_txt) == 88u, "OFF_NET_TXT mismatch");
_Static_assert(__builtin_offsetof(struct sta_state, idle_txt) == 116u, "OFF_IDLE_TXT mismatch");
_Static_assert(__builtin_offsetof(struct sta_state, local_ip) == 144u, "OFF_LOCAL_IP mismatch");
_Static_assert(__builtin_offsetof(struct sta_state, connected) == 148u, "OFF_CONNECTED mismatch");
_Static_assert(__builtin_offsetof(struct sta_state, autoboot_txt) == 164u, "OFF_AUTOBOOT_TXT mismatch");
_Static_assert(__builtin_offsetof(struct sta_state, auto_boot) == 192u, "OFF_AUTO_BOOT mismatch");
_Static_assert(__builtin_offsetof(struct sta_state, boot_done) == 196u, "OFF_BOOT_DONE mismatch");
_Static_assert(sizeof(struct sta_state) <= 40960u, "STATE_BYTES too small");
