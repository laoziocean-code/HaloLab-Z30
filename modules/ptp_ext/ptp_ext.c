/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT */
/* Copyright (c) 2026 HaloLab Z30 contributors */
/*
 * HaloLab Z30 PTP extension handler (0x9F80..0x9F84) and safe POSE.BIN loader.
 *
 * Freestanding position-independent Thumb module with zero .bss/.data and zero
 * relocations: all ROM pointers, record tables, and RAM state live in the
 * caller-supplied ptp_ext_env_t.
 *
 * Opcodes (contract: halolab-z30-studio/docs/protocol-contract.md):
 *   0x9F80 WlExtGetCaps()
 *   0x9F81 WlExtBeginWrite(kind, slot, total_size, expected_crc32)
 *   0x9F82 WlExtWriteChunk(offset)  [data phase]
 *   0x9F83 WlExtCommitWrite()
 *   0x9F84 WlExtAbortWrite()
 */
#include <stdint.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int32_t i32;

#define WL_EXT_OP_CAPS   0x9F80u
#define WL_EXT_OP_BEGIN  0x9F81u
#define WL_EXT_OP_CHUNK  0x9F82u
#define WL_EXT_OP_COMMIT     0x9F83u
#define WL_EXT_OP_ABORT      0x9F84u
#define WL_EXT_OP_RELOAD     0x9F85u
#define WL_EXT_OP_STAT_LIVE  0x9F86u
#define WL_EXT_OP_READ_LIVE  0x9F87u
#define WL_EXT_OP_PARAM_GET  0x9F88u
#define WL_EXT_OP_PARAM_SET  0x9F89u
#define WL_EXT_OP_IMENU_GET    0x9F8Au
#define WL_EXT_OP_IMENU_SET    0x9F8Bu
#define WL_EXT_OP_SLOT_OP      0x9F8Cu
#define WL_EXT_OP_MODELOOK_GET 0x9F8Du

#define RELOAD_POSE      (1u << 0)
#define RELOAD_NP3       (1u << 1)
#define RELOAD_LUT       (1u << 2)
#define RELOAD_CAMS      (1u << 3)
#define RELOAD_SOUND     (1u << 4)

#define WL_EXT_KIND_NP3      1u
#define WL_EXT_KIND_LUT      2u
#define WL_EXT_KIND_NAMES    3u
#define WL_EXT_KIND_POSE        4u
#define WL_EXT_KIND_SHUTTER     5u
#define WL_EXT_KIND_POSE_NAMES  6u
#define WL_EXT_KIND_CAMS_CFG    7u
#define WL_EXT_KIND_STA_WIFI    8u
#define WL_EXT_KIND_QS_PHONES   9u
#define WL_EXT_CAMS_CFG_BYTES_V1 364u
#define WL_EXT_CAMS_CFG_BYTES    548u
#define WL_EXT_TEXT_CONF_MAX_BYTES 4096u

#define WL_EXT_MAX_FILE_BYTES        (80u * 1024u * 1024u)
#define WL_EXT_POSE_MIN_BYTES        8u
#define WL_EXT_POSE_MAX_BYTES        65536u
#define WL_EXT_POSE_MAX_COUNT        60u
#define WL_EXT_POSE_COORD_MAX        1000u
#define WL_EXT_POSE_MAGIC            0x5047u
#define WL_EXT_POSE_NAMES_MAX_BYTES  4096u
#define POSE_NAMES_SLOTS             36u   /* 0..5 categories, 6..35 poses */
#define POSE_NAMES_STRIDE            48u   /* up to 12 UTF-8 CJK chars (<=36 B) + NUL */
#define POSE_NAMES_MAX_CHARS         12u

#define PTP_OK                 0x2001u
#define PTP_GENERAL_ERROR      0x2002u
#define PTP_INCOMPLETE         0x2007u
#define PTP_INVALID_PARAMETER  0x201Du

#define DEBUG_STATE_BYTES      104u
#define DEBUG_S_STATE_OFF      0x00u
#define DEBUG_S_EXT_OFF        0x60u

#define ACT_INIT               0u
#define ACT_LOOKUP             1u
#define ACT_CAPS               2u
#define ACT_BEGIN              3u
#define ACT_CHUNK_PRE          4u
#define ACT_CHUNK_DATA         5u
#define ACT_COMMIT             6u
#define ACT_ABORT              7u
#define ACT_POSE_LOAD          8u
#define ACT_IDLE               9u
#define ACT_RELOAD             10u
#define ACT_STAT_LIVE          11u
#define ACT_READ_LIVE          12u
#define ACT_PARAM_GET          13u
#define ACT_PARAM_SET          14u
#define ACT_IMENU_GET          15u
#define ACT_IMENU_PRE          16u
#define ACT_IMENU_DATA         17u
#define ACT_SLOT_OP            18u
#define ACT_MODELOOK_GET       19u

#define ENV_FLAG_HAS_CORE_API  1u

typedef struct {
    u32 opcode;
    u32 f1;
    u32 f2;
    u32 data_out_getter;
    u32 handler;
    u32 data_or_idle;
    u32 idle;
} ptp_rec_t;

typedef struct {
    u32 active;
    u32 kind;
    u32 slot;
    u32 total;
    u32 expected_crc;
    u32 written;
    u32 crc;
    u32 open;
    u32 count;
    u32 pose_reload_pending;
    u32 pose_override_active;
    u32 pose_names_active;
    u32 pending_reload_mask;
    u32 prev_ext;
    u32 fobj[12];       /* 48 bytes; fobj[2] is fd */
    u32 lvp_open;
    u32 lvp_folder;
    u32 lvp_num;
    u32 lvp_pos;
    u32 lvp_size;
    u32 lvp_fobj[12];
    char dst_path[48];
    char tmp_path[48];
} ptp_ext_state_t;

typedef struct {
    u32 flags;
    u32 debug_state_cell;
    u32 core_api_table;     /* api_table[8] = core_ptp_register */
    u32 state_cell;         /* u32* pointing to lazily allocated ptp_ext_state_t */
    u32 pose_tpl_cell;      /* u32* read by pose_guide submit hook (optional) */
    u32 resident_id;
    u32 build_tag_ptr;      /* ASCII NUL-terminated build tag */
    u32 recs_ptr;           /* ptp_rec_t[5] */
    u32 lookup_stub;        /* Thumb ptr: fn(opcode, ctx) -> rec* */
    u32 dispatch_stub;      /* Thumb ptr: fn(opcode) -> rec* (non-core_api fallback) */
    /* ROM / loader functions (Thumb addresses with |1 where callable) */
    u32 fn_pool_alloc;
    u32 fn_pool_free;
    u32 fn_memset;
    u32 fn_set_path;
    u32 fn_open;
    u32 fn_read;
    u32 fn_close;
    u32 fn_fd_write;
    u32 fn_fd_close;
    u32 fn_file_delete;
    u32 fn_file_rename;
    u32 fn_cache_clean;
    u32 fn_data_buffer;
    u32 fn_data_capacity;
    u32 fn_data_header;
    u32 fn_send_data;
    u32 fn_respond;
    u32 fs_success;
    u32 fs_create;
    u32 pose_names_cell;    /* u32* pointing to char[36][48] UTF-8 table (optional) */
    u32 fn_reload_cams;     /* optional Thumb fn() -> u32 */
    u32 fn_reload_np3;      /* optional Thumb fn() -> u32 */
    u32 fn_reload_lut;      /* optional Thumb fn() -> u32 */
    u32 fn_reload_sound;    /* optional Thumb fn() -> u32 */
    u32 fn_fd_seek;         /* optional Thumb fn(fd, off, whence, out_ptr) */
    u32 fn_param_get;       /* optional Thumb fn(u32 out[16]) -> u32 */
    u32 fn_param_set;       /* optional Thumb fn(const u32 req[5]) -> u32 */
    u32 fn_imenu_get;       /* optional Thumb fn(u8 out[36]) -> u32 */
    u32 fn_imenu_set;       /* optional Thumb fn(const u8 in[36]) -> u32 */
    u32 fn_slot_op;         /* optional Thumb fn(const u32 req[4]) -> PTP code */
    u32 fn_modelook_get;    /* optional Thumb fn(u8 out[64]) -> u32 */
} ptp_ext_env_t;

static void mem_zero(void *dst, u32 n) {
    u8 *p = (u8 *)dst;
    for (u32 i = 0u; i < n; ++i) p[i] = 0u;
}

static void mem_copy(void *dst, const void *src, u32 n) {
    u8 *d = (u8 *)dst;
    const u8 *s = (const u8 *)src;
    for (u32 i = 0u; i < n; ++i) d[i] = s[i];
}

static inline void dmb_ish(void) {
    __asm__ volatile("dmb ish" ::: "memory");
}

static u32 crc32_update(u32 crc, const u8 *buf, u32 len) {
    for (u32 i = 0u; i < len; ++i) {
        crc ^= (u32)buf[i];
        for (u32 b = 0u; b < 8u; ++b) {
            u32 mask = -(crc & 1u);
            crc = (crc >> 1) ^ (0xEDB88320u & mask);
        }
    }
    return crc;
}

static void str_append_char(char *out, u32 cap, u32 *pos, char ch) {
    if (*pos + 1u < cap) {
        out[*pos] = ch;
        *pos += 1u;
    }
}

static void str_append_cstr(char *out, u32 cap, u32 *pos, const char *s) {
    if (!s) return;
    while (*s && *pos + 1u < cap) {
        out[*pos] = *s++;
        *pos += 1u;
    }
}

static void str_append_dec(char *out, u32 cap, u32 *pos, u32 v) {
    char tmp[12];
    u32 n = 0u;
    if (v == 0u) {
        str_append_char(out, cap, pos, '0');
        return;
    }
    while (v && n < 12u) {
        tmp[n++] = (char)('0' + (v % 10u));
        v /= 10u;
    }
    while (n) str_append_char(out, cap, pos, tmp[--n]);
}

static void str_append_hex8(char *out, u32 cap, u32 *pos, u32 v) {
    for (i32 sh = 28; sh >= 0; sh -= 4) {
        u32 nib = (v >> (u32)sh) & 0xFu;
        char ch = (char)(nib < 10u ? ('0' + nib) : ('a' + (nib - 10u)));
        str_append_char(out, cap, pos, ch);
    }
}

static ptp_ext_state_t *get_state(const ptp_ext_env_t *env, int alloc_ok) {
    volatile u32 *cell = (volatile u32 *)(uintptr_t)env->state_cell;
    ptp_ext_state_t *st = (ptp_ext_state_t *)(uintptr_t)*cell;
    if (st || !alloc_ok) return st;
    void *(*pool_alloc)(u32, u32) = (void *(*)(u32, u32))(uintptr_t)env->fn_pool_alloc;
    st = (ptp_ext_state_t *)pool_alloc(sizeof(ptp_ext_state_t), 0u);
    if (!st) return 0;
    mem_zero(st, sizeof(ptp_ext_state_t));
    st->fobj[2] = 0xFFFFFFFFu;
    *cell = (u32)(uintptr_t)st;
    return st;
}

static int file_open_raw(const ptp_ext_env_t *env, u32 obj[12], const char *path, u32 mode) {
    mem_zero(obj, 48u);
    obj[2] = 0xFFFFFFFFu;
    ((u32 (*)(void *, const char *))(uintptr_t)env->fn_set_path)(obj, path);
    u32 rc = ((u32 (*)(void *, u32, u32))(uintptr_t)env->fn_open)(obj, mode, 0u);
    if (rc == env->fs_success) return 1;
    if ((i32)obj[2] >= 0) {
        ((u32 (*)(u32))(uintptr_t)env->fn_fd_close)(obj[2]);
    }
    return 0;
}

static void file_close_raw(const ptp_ext_env_t *env, u32 obj[12]) {
    ((u32 (*)(void *))(uintptr_t)env->fn_close)(obj);
    obj[2] = 0xFFFFFFFFu;
}

static void close_tmp(const ptp_ext_env_t *env, ptp_ext_state_t *st, int delete_tmp) {
    if (st->open) {
        file_close_raw(env, st->fobj);
        st->open = 0u;
    }
    if (delete_tmp && st->tmp_path[0]) {
        ((u32 (*)(const char *))(uintptr_t)env->fn_file_delete)(st->tmp_path);
    }
    st->active = 0u;
}

static int resolve_target(u32 kind, u32 slot, char dst[48], char tmp[48]) {
    u32 pd = 0u, pt = 0u;
    mem_zero(dst, 48u);
    mem_zero(tmp, 48u);
    if (kind == WL_EXT_KIND_NP3) {
        if (slot < 1u || slot > 32u) return 0;
        const char p[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'N', 'P', '3', '\\', 'B', 0};
        const char e[] = {'.', 'Y', 'F', '4', 0};
        const char t[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'N', 'P', '3', '\\', 'W', 'L', '-', 'X', 'F', 'E', 'R', '.', 'T', 'M', 'P', 0};
        str_append_cstr(dst, 48u, &pd, p);
        str_append_char(dst, 48u, &pd, (char)('0' + (slot / 10u)));
        str_append_char(dst, 48u, &pd, (char)('0' + (slot % 10u)));
        str_append_cstr(dst, 48u, &pd, e);
        str_append_cstr(tmp, 48u, &pt, t);
        dst[pd] = 0; tmp[pt] = 0;
        return 1;
    }
    if (kind == WL_EXT_KIND_LUT) {
        if (slot < 1u || slot > 32u) return 0;
        const char p[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'L', 'U', 'T', '\\', 'L', 'U', 'T', 0};
        const char e[] = {'.', 'Y', 'F', '4', 0};
        const char t[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'L', 'U', 'T', '\\', 'W', 'L', '-', 'X', 'F', 'E', 'R', '.', 'T', 'M', 'P', 0};
        str_append_cstr(dst, 48u, &pd, p);
        str_append_char(dst, 48u, &pd, (char)('0' + (slot / 10u)));
        str_append_char(dst, 48u, &pd, (char)('0' + (slot % 10u)));
        str_append_cstr(dst, 48u, &pd, e);
        str_append_cstr(tmp, 48u, &pt, t);
        dst[pd] = 0; tmp[pt] = 0;
        return 1;
    }
    if (kind == WL_EXT_KIND_NAMES) {
        if (slot != 0u) return 0;
        const char d[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'C', 'A', 'M', '_', 'N', 'A', 'M', 'E', 'S', '.', 'T', 'X', 'T', 0};
        const char t[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'W', 'L', '-', 'N', 'A', 'M', 'E', 'S', '.', 'T', 'M', 'P', 0};
        str_append_cstr(dst, 48u, &pd, d);
        str_append_cstr(tmp, 48u, &pt, t);
        dst[pd] = 0; tmp[pt] = 0;
        return 1;
    }
    if (kind == WL_EXT_KIND_POSE) {
        if (slot != 0u) return 0;
        const char d[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'P', 'O', 'S', 'E', '.', 'B', 'I', 'N', 0};
        const char t[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'W', 'L', '-', 'P', 'O', 'S', 'E', '.', 'T', 'M', 'P', 0};
        str_append_cstr(dst, 48u, &pd, d);
        str_append_cstr(tmp, 48u, &pt, t);
        dst[pd] = 0; tmp[pt] = 0;
        return 1;
    }
    if (kind == WL_EXT_KIND_SHUTTER) {
        if (slot == 0u) {
            const char d[] = {'A', ':', '\\', 'S', 'H', 'U', 'T', 'T', 'E', 'R', '.', 'W', 'A', 'V', 0};
            const char t[] = {'A', ':', '\\', 'W', 'L', '-', 'S', 'H', 'T', '.', 'T', 'M', 'P', 0};
            str_append_cstr(dst, 48u, &pd, d);
            str_append_cstr(tmp, 48u, &pt, t);
            dst[pd] = 0; tmp[pt] = 0;
            return 1;
        }
        if (slot <= 4u) {
            const char p[] = {'A', ':', '\\', 'S', 'H', 'U', 'T', 'T', 'E', 'R', '\\', 0};
            const char e[] = {'.', 'W', 'A', 'V', 0};
            const char t[] = {'A', ':', '\\', 'S', 'H', 'U', 'T', 'T', 'E', 'R', '\\', 'W', 'L', '-', 'S', 'H', 'T', '.', 'T', 'M', 'P', 0};
            str_append_cstr(dst, 48u, &pd, p);
            str_append_char(dst, 48u, &pd, (char)('0' + slot));
            str_append_cstr(dst, 48u, &pd, e);
            str_append_cstr(tmp, 48u, &pt, t);
            dst[pd] = 0; tmp[pt] = 0;
            return 1;
        }
        if (slot == 5u) {
            const char d[] = {'A', ':', '\\', 'S', 'H', 'U', 'T', 'T', 'E', 'R', '\\', 'H', 'A', 'L', 'F', '.', 'W', 'A', 'V', 0};
            const char t[] = {'A', ':', '\\', 'S', 'H', 'U', 'T', 'T', 'E', 'R', '\\', 'W', 'L', '-', 'H', 'L', 'F', '.', 'T', 'M', 'P', 0};
            str_append_cstr(dst, 48u, &pd, d);
            str_append_cstr(tmp, 48u, &pt, t);
            dst[pd] = 0; tmp[pt] = 0;
            return 1;
        }
    }
    if (kind == WL_EXT_KIND_POSE_NAMES) {
        if (slot != 0u) return 0;
        const char d[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'P', 'O', 'S', 'E', '_', 'N', 'A', 'M', 'E', 'S', '.', 'T', 'X', 'T', 0};
        const char t[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'W', 'L', '-', 'P', 'N', 'M', '.', 'T', 'M', 'P', 0};
        str_append_cstr(dst, 48u, &pd, d);
        str_append_cstr(tmp, 48u, &pt, t);
        dst[pd] = 0; tmp[pt] = 0;
        return 1;
    }
    if (kind == WL_EXT_KIND_CAMS_CFG) {
        if (slot != 0u) return 0;
        const char d[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'W', 'L', '-', 'C', 'A', 'M', 'S', '.', 'C', 'F', 'G', 0};
        const char t[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'W', 'L', '-', 'C', 'M', 'S', '.', 'T', 'M', 'P', 0};
        str_append_cstr(dst, 48u, &pd, d);
        str_append_cstr(tmp, 48u, &pt, t);
        dst[pd] = 0; tmp[pt] = 0;
        return 1;
    }
    if (kind == WL_EXT_KIND_STA_WIFI) {
        if (slot != 0u) return 0;
        const char d[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'S', 'T', 'A', '_', 'W', 'I', 'F', 'I', '.', 'C', 'O', 'N', 'F', 0};
        const char t[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'W', 'L', '-', 'S', 'T', 'A', 'W', 'F', '.', 'T', 'M', 'P', 0};
        str_append_cstr(dst, 48u, &pd, d);
        str_append_cstr(tmp, 48u, &pt, t);
        dst[pd] = 0; tmp[pt] = 0;
        return 1;
    }
    if (kind == WL_EXT_KIND_QS_PHONES) {
        if (slot != 0u) return 0;
        const char d[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'P', 'H', 'O', 'N', 'E', '.', 'T', 'X', 'T', 0};
        const char t[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'W', 'L', '-', 'P', 'H', 'O', 'N', 'E', '.', 'T', 'M', 'P', 0};
        str_append_cstr(dst, 48u, &pd, d);
        str_append_cstr(tmp, 48u, &pt, t);
        dst[pd] = 0; tmp[pt] = 0;
        return 1;
    }
    return 0;
}

static void respond(const ptp_ext_env_t *env, const u32 *cmd, u32 code) {
    ((void (*)(const void *, u32, u32, u32, u32))(uintptr_t)env->fn_respond)(cmd, code, 0u, 0u, 0u);
}

static int resident_write_busy(const ptp_ext_env_t *env) {
    volatile u32 *cell = (volatile u32 *)(uintptr_t)env->debug_state_cell;
    if (!cell) return 0;
    u32 base = *cell;
    if (!base) return 0;
    return *(volatile u32 *)(uintptr_t)(base + DEBUG_S_STATE_OFF) != 0u;
}

static u16 read_u16_le(const u8 *p, u32 off) {
    return (u16)((u16)p[off] | ((u16)p[off + 1u] << 8));
}

static int validate_pose_table(const u8 *buf, u32 len) {
    if (len < WL_EXT_POSE_MIN_BYTES || len > WL_EXT_POSE_MAX_BYTES) return 0;
    u16 magic = read_u16_le(buf, 0u);
    if (magic != WL_EXT_POSE_MAGIC) return 0;
    u16 count = read_u16_le(buf, 2u);
    if (count == 0u || count > WL_EXT_POSE_MAX_COUNT) return 0;
    u32 header_end = 4u + (u32)count * 2u;
    if (header_end > len) return 0;
    for (u32 i = 0u; i < (u32)count; ++i) {
        u32 off = (u32)read_u16_le(buf, 4u + i * 2u);
        if ((off & 1u) != 0u || off < header_end || off + 4u > len) return 0;
        u32 seg_count = (u32)read_u16_le(buf, off);
        u32 bytes = seg_count * 8u;
        if (bytes / 8u != seg_count || off + 4u > len || bytes > len - (off + 4u)) return 0;
        for (u32 s = 0u; s < seg_count * 4u; ++s) {
            if (read_u16_le(buf, off + 4u + s * 2u) > WL_EXT_POSE_COORD_MAX) return 0;
        }
    }
    return 1;
}

static u32 copy_utf8_bounded(u8 *dst, const u8 *src, u32 len) {
    u32 pos = 0u, out = 0u, chars = 0u;
    while (pos < len && chars < POSE_NAMES_MAX_CHARS) {
        u8 b0 = src[pos];
        u32 seq = 1u;
        if (b0 < 0x80u) {
            seq = 1u;
        } else if ((b0 & 0xE0u) == 0xC0u) {
            seq = 2u;
        } else if ((b0 & 0xF0u) == 0xE0u) {
            seq = 3u;
        } else if ((b0 & 0xF8u) == 0xF0u) {
            pos += (pos + 4u <= len) ? 4u : (len - pos);
            continue;
        } else {
            pos++;
            continue;
        }
        if (pos + seq > len || out + seq >= POSE_NAMES_STRIDE) break;
        for (u32 k = 0u; k < seq; ++k) dst[out + k] = src[pos + k];
        out += seq;
        pos += seq;
        chars++;
    }
    while (out > 0u && dst[out - 1u] == ' ') out--;
    dst[out] = 0u;
    return out;
}

static u32 do_pose_names_load(const ptp_ext_env_t *env) {
    if (!env->pose_names_cell) return 0u;
    const char path[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'P', 'O', 'S', 'E', '_', 'N', 'A', 'M', 'E', 'S', '.', 'T', 'X', 'T', 0};
    u32 obj[12];
    if (!file_open_raw(env, obj, path, 0u)) return 0u;

    void *(*pool_alloc)(u32, u32) = (void *(*)(u32, u32))(uintptr_t)env->fn_pool_alloc;
    void (*pool_free)(void *) = (void (*)(void *))(uintptr_t)env->fn_pool_free;
    u8 *raw = (u8 *)pool_alloc(WL_EXT_POSE_NAMES_MAX_BYTES + 1u, 0u);
    if (!raw) {
        file_close_raw(env, obj);
        return 0u;
    }
    u32 total = 0u, got = 0u;
    int bad = 0;
    while (total <= WL_EXT_POSE_NAMES_MAX_BYTES) {
        u32 remain = (WL_EXT_POSE_NAMES_MAX_BYTES + 1u) - total;
        got = 0u;
        u32 rc = ((u32 (*)(void *, void *, u32, u32 *))(uintptr_t)env->fn_read)(obj, raw + total, remain, &got);
        if (rc != env->fs_success) { bad = 1; break; }
        if (got == 0u) break;
        total += got;
        if (total > WL_EXT_POSE_NAMES_MAX_BYTES) { bad = 1; break; }
    }
    file_close_raw(env, obj);
    if (bad || total == 0u) {
        pool_free(raw);
        return 0u;
    }

    u8 *tbl = (u8 *)pool_alloc(POSE_NAMES_SLOTS * POSE_NAMES_STRIDE, 0u);
    if (!tbl) {
        pool_free(raw);
        return 0u;
    }
    mem_zero(tbl, POSE_NAMES_SLOTS * POSE_NAMES_STRIDE);

    u32 pos = 0u;
    if (total >= 3u && raw[0] == 0xEFu && raw[1] == 0xBBu && raw[2] == 0xBFu) pos = 3u;
    u32 seq = 0u, updated = 0u;
    while (pos < total) {
        u32 start = pos;
        while (pos < total && raw[pos] != '\n' && raw[pos] != '\r') pos++;
        u32 end = pos;
        while (pos < total && (raw[pos] == '\n' || raw[pos] == '\r')) pos++;
        while (start < end && (raw[start] == ' ' || raw[start] == '\t')) start++;
        while (end > start && (raw[end - 1u] == ' ' || raw[end - 1u] == '\t')) end--;
        if (start >= end || raw[start] == '#') continue;

        u32 idx = 0xFFFFFFFFu;
        u32 vstart = start;
        u32 sep = start;
        while (sep < end && raw[sep] != '=' && raw[sep] != ':') sep++;
        if (sep < end) {
            u32 ls = start, le = sep;
            while (le > ls && (raw[le - 1u] == ' ' || raw[le - 1u] == '\t')) le--;
            if (le > ls + 1u) {
                u8 c0 = raw[ls];
                u32 num = 0u, ok = 1u;
                for (u32 k = ls + 1u; k < le; ++k) {
                    if (raw[k] < '0' || raw[k] > '9') { ok = 0u; break; }
                    num = num * 10u + (u32)(raw[k] - '0');
                    if (num > 30u) { ok = 0u; break; }
                }
                if (ok && (c0 == 'C' || c0 == 'c') && num >= 1u && num <= 6u) {
                    idx = num - 1u;
                    vstart = sep + 1u;
                } else if (ok && (c0 == 'P' || c0 == 'p') && num >= 1u && num <= 30u) {
                    idx = 6u + (num - 1u);
                    vstart = sep + 1u;
                }
            }
        }
        if (idx == 0xFFFFFFFFu) {
            if (seq >= POSE_NAMES_SLOTS) continue;
            idx = seq++;
        }
        while (vstart < end && (raw[vstart] == ' ' || raw[vstart] == '\t')) vstart++;
        if (vstart >= end) continue;
        if (copy_utf8_bounded(tbl + idx * POSE_NAMES_STRIDE, raw + vstart, end - vstart) > 0u) {
            updated++;
        }
    }
    pool_free(raw);
    if (updated == 0u) {
        pool_free(tbl);
        return 0u;
    }
    dmb_ish();
    *(volatile u32 *)(uintptr_t)env->pose_names_cell = (u32)(uintptr_t)tbl;
    ptp_ext_state_t *st = get_state(env, 1);
    if (st) st->pose_names_active = 1u;
    return updated;
}

static u32 do_pose_load(const ptp_ext_env_t *env) {
    u32 ok_names = do_pose_names_load(env);
    if (!env->pose_tpl_cell) return ok_names ? 1u : 0u;
    const char path[] = {'A', ':', '\\', 'Z', '3', '0', '\\', 'P', 'O', 'S', 'E', '.', 'B', 'I', 'N', 0};
    u32 obj[12];
    if (!file_open_raw(env, obj, path, 0u)) return ok_names ? 1u : 0u;

    u8 head[4];
    u32 got = 0u;
    u32 rc = ((u32 (*)(void *, void *, u32, u32 *))(uintptr_t)env->fn_read)(obj, head, 4u, &got);
    if (rc != env->fs_success || got != 4u ||
        read_u16_le(head, 0u) != WL_EXT_POSE_MAGIC) {
        file_close_raw(env, obj);
        return ok_names ? 1u : 0u;
    }
    u16 count = read_u16_le(head, 2u);
    if (count == 0u || count > WL_EXT_POSE_MAX_COUNT) {
        file_close_raw(env, obj);
        return ok_names ? 1u : 0u;
    }

    void *(*pool_alloc)(u32, u32) = (void *(*)(u32, u32))(uintptr_t)env->fn_pool_alloc;
    void (*pool_free)(void *) = (void (*)(void *))(uintptr_t)env->fn_pool_free;
    u8 *buf = (u8 *)pool_alloc(WL_EXT_POSE_MAX_BYTES + 1u, 0u);
    if (!buf) {
        file_close_raw(env, obj);
        return ok_names ? 1u : 0u;
    }
    mem_copy(buf, head, 4u);
    u32 total = 4u;
    int overflow = 0;
    while (total <= WL_EXT_POSE_MAX_BYTES) {
        u32 remain = (WL_EXT_POSE_MAX_BYTES + 1u) - total;
        got = 0u;
        rc = ((u32 (*)(void *, void *, u32, u32 *))(uintptr_t)env->fn_read)(obj, buf + total, remain, &got);
        if (rc != env->fs_success) {
            overflow = 1;
            break;
        }
        if (got == 0u) break;
        total += got;
        if (total > WL_EXT_POSE_MAX_BYTES) {
            overflow = 1;
            break;
        }
    }
    file_close_raw(env, obj);
    if (overflow || !validate_pose_table(buf, total)) {
        pool_free(buf);
        return ok_names ? 1u : 0u;
    }
    dmb_ish();
    *(volatile u32 *)(uintptr_t)env->pose_tpl_cell = (u32)(uintptr_t)buf;
    ptp_ext_state_t *st = get_state(env, 1);
    if (st) {
        st->pose_override_active = 1u;
        st->pose_reload_pending = 0u;
    }
    return 1u;
}

static ptp_rec_t *lookup_opcode(u32 opcode, const ptp_ext_env_t *env) {
    ptp_rec_t *recs = (ptp_rec_t *)(uintptr_t)env->recs_ptr;
    for (u32 i = 0u; i < 14u; ++i) {
        if (recs[i].opcode == opcode) return &recs[i];
    }
    return 0;
}

static u32 do_init(const ptp_ext_env_t *env) {
    ptp_ext_state_t *st = get_state(env, 1);
    if (!st) return 0u;
    if ((env->flags & ENV_FLAG_HAS_CORE_API) && env->core_api_table) {
        volatile u32 *api = (volatile u32 *)(uintptr_t)env->core_api_table;
        int (*ptp_reg)(u32, void *(*)(u32, void *), void *) =
            (int (*)(u32, void *(*)(u32, void *), void *))(uintptr_t)api[8];
        if (ptp_reg) {
            void *(*lk)(u32, void *) = (void *(*)(u32, void *))(uintptr_t)env->lookup_stub;
            ptp_reg(WL_EXT_OP_CAPS, lk, 0);
            ptp_reg(WL_EXT_OP_BEGIN, lk, 0);
            ptp_reg(WL_EXT_OP_CHUNK, lk, 0);
            ptp_reg(WL_EXT_OP_COMMIT, lk, 0);
            ptp_reg(WL_EXT_OP_ABORT, lk, 0);
            ptp_reg(WL_EXT_OP_RELOAD, lk, 0);
            ptp_reg(WL_EXT_OP_STAT_LIVE, lk, 0);
            ptp_reg(WL_EXT_OP_READ_LIVE, lk, 0);
            ptp_reg(WL_EXT_OP_PARAM_GET, lk, 0);
            ptp_reg(WL_EXT_OP_PARAM_SET, lk, 0);
            ptp_reg(WL_EXT_OP_IMENU_GET, lk, 0);
            ptp_reg(WL_EXT_OP_IMENU_SET, lk, 0);
            ptp_reg(WL_EXT_OP_SLOT_OP, lk, 0);
            ptp_reg(WL_EXT_OP_MODELOOK_GET, lk, 0);
        }
    } else if (env->debug_state_cell) {
        volatile u32 *dcell = (volatile u32 *)(uintptr_t)env->debug_state_cell;
        u8 *dstate = (u8 *)(uintptr_t)*dcell;
        if (!dstate) {
            void *(*pool_alloc)(u32, u32) = (void *(*)(u32, u32))(uintptr_t)env->fn_pool_alloc;
            dstate = (u8 *)pool_alloc(DEBUG_STATE_BYTES, 0u);
            if (!dstate) return 0u;
            mem_zero(dstate, DEBUG_STATE_BYTES);
            *dcell = (u32)(uintptr_t)dstate;
        }
        st->prev_ext = *(volatile u32 *)(dstate + DEBUG_S_EXT_OFF);
        dmb_ish();
        *(volatile u32 *)(dstate + DEBUG_S_EXT_OFF) = env->dispatch_stub;
    }
    return 1u;
}

static u32 do_caps(const ptp_ext_env_t *env, const u32 *cmd) {
    u32 cap = ((u32 (*)(void))(uintptr_t)env->fn_data_capacity)();
    u8 *buf = ((u8 *(*)(void))(uintptr_t)env->fn_data_buffer)();
    if (!buf || cap < 64u) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    ptp_ext_state_t *st = get_state(env, 0);
    u32 pose_active = st ? st->pose_override_active : 0u;
    u32 pose_pending = st ? st->pose_reload_pending : 0u;
    u32 pose_names_active = st ? st->pose_names_active : 0u;
    u32 pos = 0u;
    char *s = (char *)buf;
    static const char p1[] = "{\"protocol\":1,\"resident_id\":\"0x";
    static const char p2[] = "\",\"tag\":\"";
    static const char p3[] = "\",\"max_file_bytes\":";
    static const char p4[] = ",\"pose_override\":";
    static const char p5[] = ",\"pose_active\":";
    static const char p5b[] = ",\"pose_names_active\":";
    static const char p6[] = ",\"pose_reload\":";
    static const char p6b[] = ",\"live_reload\":true,\"live_read\":true,\"sta_wifi\":true,\"qs_phones\":true,\"lut_slots\":32,\"param_ctrl\":true,\"imenu\":true,\"half_sound\":true,\"halolab_version\":\"halolab-v28\",\"slot_op\":true,\"mode_look\":true,\"pose_style\":true,\"u_profile\":true";
    static const char p7[] = ",\"kinds\":[1,2,3,4,5,6,7,8,9]}";
    static const char t_true[] = "true";
    static const char t_false[] = "false";
    str_append_cstr(s, cap, &pos, p1);
    str_append_hex8(s, cap, &pos, env->resident_id);
    str_append_cstr(s, cap, &pos, p2);
    str_append_cstr(s, cap, &pos, (const char *)(uintptr_t)env->build_tag_ptr);
    str_append_cstr(s, cap, &pos, p3);
    str_append_dec(s, cap, &pos, WL_EXT_MAX_FILE_BYTES);
    str_append_cstr(s, cap, &pos, p4);
    str_append_cstr(s, cap, &pos, env->pose_tpl_cell ? t_true : t_false);
    str_append_cstr(s, cap, &pos, p5);
    str_append_cstr(s, cap, &pos, pose_active ? t_true : t_false);
    str_append_cstr(s, cap, &pos, p5b);
    str_append_cstr(s, cap, &pos, pose_names_active ? t_true : t_false);
    str_append_cstr(s, cap, &pos, p6);
    str_append_cstr(s, cap, &pos, pose_pending ? t_true : t_false);
    str_append_cstr(s, cap, &pos, p6b);
    str_append_cstr(s, cap, &pos, p7);
    if (pos < cap) s[pos] = 0;

    ((void (*)(void *, u32))(uintptr_t)env->fn_cache_clean)(buf, pos);
    u32 ok = ((u32 (*)(const void *, void *, u32, u32))(uintptr_t)env->fn_send_data)(
        cmd, buf, pos, 0xFFFFFFFFu);
    respond(env, cmd, ok ? PTP_OK : PTP_INCOMPLETE);
    return 0u;
}

static u32 do_begin(const ptp_ext_env_t *env, const u32 *cmd) {
    if (!cmd || cmd[0] < 28u) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    if (resident_write_busy(env)) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    u32 kind = cmd[3];
    u32 slot = cmd[4];
    u32 total = cmd[5];
    u32 exp_crc = cmd[6];
    char dst[48], tmp[48];
    if (!resolve_target(kind, slot, dst, tmp)) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    if (total == 0u || total > WL_EXT_MAX_FILE_BYTES) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    if (kind == WL_EXT_KIND_POSE &&
        (total < WL_EXT_POSE_MIN_BYTES || total > WL_EXT_POSE_MAX_BYTES)) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    if (kind == WL_EXT_KIND_POSE_NAMES && total > WL_EXT_POSE_NAMES_MAX_BYTES) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    if (kind == WL_EXT_KIND_CAMS_CFG && total != WL_EXT_CAMS_CFG_BYTES && total != WL_EXT_CAMS_CFG_BYTES_V1) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    if ((kind == WL_EXT_KIND_STA_WIFI || kind == WL_EXT_KIND_QS_PHONES) &&
        total > WL_EXT_TEXT_CONF_MAX_BYTES) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    ptp_ext_state_t *st = get_state(env, 1);
    if (!st) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    close_tmp(env, st, 1);
    mem_copy(st->dst_path, dst, 48u);
    mem_copy(st->tmp_path, tmp, 48u);
    st->kind = kind;
    st->slot = slot;
    st->total = total;
    st->expected_crc = exp_crc;
    st->written = 0u;
    st->crc = 0xFFFFFFFFu;
    st->count = 0u;
    if (!file_open_raw(env, st->fobj, st->tmp_path, env->fs_create)) {
        st->tmp_path[0] = 0;
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    st->open = 1u;
    st->active = 1u;
    respond(env, cmd, PTP_OK);
    return 0u;
}

static u32 do_chunk_pre(const ptp_ext_env_t *env, const u32 *cmd) {
    ptp_ext_state_t *st = get_state(env, 0);
    if (!st || !st->active) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    if (!cmd || cmd[0] < 16u || cmd[3] != st->written) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    return 1u;
}

static u32 do_chunk_data(const ptp_ext_env_t *env, const u32 *cmd) {
    ptp_ext_state_t *st = get_state(env, 0);
    if (!st || !st->active || !st->open) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    const u32 *hdr = ((const u32 *(*)(void))(uintptr_t)env->fn_data_header)();
    if (!hdr) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    if (hdr[0] < 12u) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    u32 len = hdr[0] - 12u;
    if (len == 0u) {
        respond(env, cmd, PTP_OK);
        return 0u;
    }
    if (len > st->total - st->written) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    const u8 *buf = ((const u8 *(*)(void))(uintptr_t)env->fn_data_buffer)();
    if (!buf) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    st->count = 0u;
    u32 rc = ((u32 (*)(u32, const void *, u32, u32 *))(uintptr_t)env->fn_fd_write)(
        st->fobj[2], buf, len, &st->count);
    if (rc != 0u || st->count != len) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    st->crc = crc32_update(st->crc, buf, len);
    st->written += len;
    respond(env, cmd, PTP_OK);
    return 0u;
}

static u32 do_commit(const ptp_ext_env_t *env, const u32 *cmd) {
    ptp_ext_state_t *st = get_state(env, 0);
    if (!st || !st->active) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    if (st->written != st->total || (~st->crc) != st->expected_crc) {
        close_tmp(env, st, 1);
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    u32 kind = st->kind;
    char dst[48], tmp[48];
    mem_copy(dst, st->dst_path, 48u);
    mem_copy(tmp, st->tmp_path, 48u);
    close_tmp(env, st, 0);
    ((u32 (*)(const char *))(uintptr_t)env->fn_file_delete)(dst);
    u32 rc = ((u32 (*)(const char *, const char *))(uintptr_t)env->fn_file_rename)(tmp, dst);
    if (rc != env->fs_success) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    if (kind == WL_EXT_KIND_POSE || kind == WL_EXT_KIND_POSE_NAMES) {
        st->pose_reload_pending = 1u;
        st->pending_reload_mask |= RELOAD_POSE;
    } else if (kind == WL_EXT_KIND_NP3) {
        st->pending_reload_mask |= RELOAD_NP3;
    } else if (kind == WL_EXT_KIND_LUT) {
        st->pending_reload_mask |= RELOAD_LUT;
    } else if (kind == WL_EXT_KIND_NAMES || kind == WL_EXT_KIND_CAMS_CFG) {
        st->pending_reload_mask |= RELOAD_CAMS;
    } else if (kind == WL_EXT_KIND_SHUTTER) {
        st->pending_reload_mask |= RELOAD_SOUND;
    }
    respond(env, cmd, PTP_OK);
    return 0u;
}

static u32 do_abort(const ptp_ext_env_t *env, const u32 *cmd) {
    ptp_ext_state_t *st = get_state(env, 0);
    if (st) close_tmp(env, st, 1);
    respond(env, cmd, PTP_OK);
    return 0u;
}

static u32 do_reload(const ptp_ext_env_t *env, const u32 *cmd) {
    ptp_ext_state_t *st = get_state(env, 1);
    u32 mask = 0u;
    if (cmd && cmd[0] >= 16u) mask = cmd[3];
    if (mask == 0u && st) mask = st->pending_reload_mask;

    /* Order matters: rescan color slots first so cam_apply picks up fresh LUT/NP3 headers. */
    if ((mask & RELOAD_NP3) && env->fn_reload_np3) {
        ((u32 (*)(void))(uintptr_t)env->fn_reload_np3)();
    }
    if ((mask & RELOAD_LUT) && env->fn_reload_lut) {
        ((u32 (*)(void))(uintptr_t)env->fn_reload_lut)();
    }
    if ((mask & RELOAD_SOUND) && env->fn_reload_sound) {
        ((u32 (*)(void))(uintptr_t)env->fn_reload_sound)();
    }
    if ((mask & RELOAD_CAMS) && env->fn_reload_cams) {
        ((u32 (*)(void))(uintptr_t)env->fn_reload_cams)();
    }
    if (mask & RELOAD_POSE) {
        (void)do_pose_load(env);
    }
    if (st) st->pending_reload_mask &= ~mask;
    respond(env, cmd, PTP_OK);
    return 0u;
}

static int build_lvp_path(u32 folder, u32 num, char out[36]) {
    if (folder < 100u || folder > 999u || num > 9999u) return 0;
    const char p1[] = {'A', ':', '\\', 'D', 'C', 'I', 'M', '\\', 0};
    const char p2[] = {'N', 'Z', '_', '3', '0', '\\', 'L', 'V', 'P', '_', 0};
    const char p3[] = {'.', 'J', 'P', 'G', 0};
    u32 pos = 0u;
    str_append_cstr(out, 36u, &pos, p1);
    str_append_char(out, 36u, &pos, (char)('0' + (folder / 100u) % 10u));
    str_append_char(out, 36u, &pos, (char)('0' + (folder / 10u) % 10u));
    str_append_char(out, 36u, &pos, (char)('0' + folder % 10u));
    str_append_cstr(out, 36u, &pos, p2);
    str_append_char(out, 36u, &pos, (char)('0' + (num / 1000u) % 10u));
    str_append_char(out, 36u, &pos, (char)('0' + (num / 100u) % 10u));
    str_append_char(out, 36u, &pos, (char)('0' + (num / 10u) % 10u));
    str_append_char(out, 36u, &pos, (char)('0' + num % 10u));
    str_append_cstr(out, 36u, &pos, p3);
    out[pos] = 0;
    return 1;
}

static void close_lvp(const ptp_ext_env_t *env, ptp_ext_state_t *st) {
    if (st->lvp_open) {
        file_close_raw(env, st->lvp_fobj);
        st->lvp_open = 0u;
        st->lvp_pos = 0u;
        st->lvp_size = 0u;
    }
}

static u32 do_stat_live(const ptp_ext_env_t *env, const u32 *cmd) {
    if (!cmd || cmd[0] < 24u || !env->fn_fd_seek) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    u32 folder = cmd[3];
    u32 start = cmd[4];
    u32 count = cmd[5];
    if (folder < 100u || folder > 999u || start > 9999u || count == 0u || count > 256u) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    u32 cap = ((u32 (*)(void))(uintptr_t)env->fn_data_capacity)();
    u8 *buf = ((u8 *(*)(void))(uintptr_t)env->fn_data_buffer)();
    if (!buf || cap < count * 4u) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    u32 obj[12];
    char path[36];
    u32 *out = (u32 *)buf;
    for (u32 i = 0u; i < count; ++i) {
        u32 num = start + i;
        u32 sz = 0u;
        if (num <= 9999u && build_lvp_path(folder, num, path)) {
            if (file_open_raw(env, obj, path, 0u)) {
                u32 end_pos = 0u;
                ((u32 (*)(u32, u32, u32, u32 *))(uintptr_t)env->fn_fd_seek)(
                    obj[2], 0u, 2u, &end_pos);
                sz = end_pos;
                file_close_raw(env, obj);
            }
        }
        out[i] = sz;
    }
    u32 nbytes = count * 4u;
    ((void (*)(void *, u32))(uintptr_t)env->fn_cache_clean)(buf, nbytes);
    u32 ok = ((u32 (*)(const void *, void *, u32, u32))(uintptr_t)env->fn_send_data)(
        cmd, buf, nbytes, 0xFFFFFFFFu);
    respond(env, cmd, ok ? PTP_OK : PTP_INCOMPLETE);
    return 0u;
}

static u32 do_read_live(const ptp_ext_env_t *env, const u32 *cmd) {
    if (!cmd || cmd[0] < 28u || !env->fn_fd_seek) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    u32 folder = cmd[3];
    u32 num = cmd[4];
    u32 offset = cmd[5];
    u32 req_len = cmd[6];
    char path[36];
    if (!build_lvp_path(folder, num, path) || req_len == 0u) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    ptp_ext_state_t *st = get_state(env, 1);
    if (!st) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    if (st->lvp_open && (st->lvp_folder != folder || st->lvp_num != num)) {
        close_lvp(env, st);
    }
    if (!st->lvp_open) {
        if (!file_open_raw(env, st->lvp_fobj, path, 0u)) {
            respond(env, cmd, PTP_GENERAL_ERROR);
            return 0u;
        }
        u32 end_pos = 0u;
        ((u32 (*)(u32, u32, u32, u32 *))(uintptr_t)env->fn_fd_seek)(
            st->lvp_fobj[2], 0u, 2u, &end_pos);
        if (end_pos == 0u) {
            file_close_raw(env, st->lvp_fobj);
            respond(env, cmd, PTP_GENERAL_ERROR);
            return 0u;
        }
        st->lvp_open = 1u;
        st->lvp_folder = folder;
        st->lvp_num = num;
        st->lvp_pos = end_pos;
        st->lvp_size = end_pos;
    }
    if (offset >= st->lvp_size) {
        close_lvp(env, st);
        respond(env, cmd, PTP_OK);
        return 0u;
    }
    if (offset != st->lvp_pos) {
        u32 new_pos = 0u;
        ((u32 (*)(u32, u32, u32, u32 *))(uintptr_t)env->fn_fd_seek)(
            st->lvp_fobj[2], offset, 0u, &new_pos);
        st->lvp_pos = offset;
    }
    u32 cap = ((u32 (*)(void))(uintptr_t)env->fn_data_capacity)();
    u8 *buf = ((u8 *(*)(void))(uintptr_t)env->fn_data_buffer)();
    if (!buf || cap == 0u) {
        close_lvp(env, st);
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    u32 remain = st->lvp_size - offset;
    u32 to_read = req_len;
    if (to_read > cap) to_read = cap;
    if (to_read > remain) to_read = remain;
    u32 got = 0u;
    u32 rc = ((u32 (*)(void *, void *, u32, u32 *))(uintptr_t)env->fn_read)(
        st->lvp_fobj, buf, to_read, &got);
    if (rc != env->fs_success) {
        close_lvp(env, st);
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    st->lvp_pos += got;
    if (got == 0u || st->lvp_pos >= st->lvp_size) {
        close_lvp(env, st);
    }
    ((void (*)(void *, u32))(uintptr_t)env->fn_cache_clean)(buf, got);
    u32 ok = ((u32 (*)(const void *, void *, u32, u32))(uintptr_t)env->fn_send_data)(
        cmd, buf, got, 0xFFFFFFFFu);
    respond(env, cmd, ok ? PTP_OK : PTP_INCOMPLETE);
    return 0u;
}

static u32 do_param_get(const ptp_ext_env_t *env, const u32 *cmd) {
    if (!env->fn_param_get) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    u32 cap = ((u32 (*)(void))(uintptr_t)env->fn_data_capacity)();
    u8 *buf = ((u8 *(*)(void))(uintptr_t)env->fn_data_buffer)();
    if (!buf || cap < 64u) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    u32 out[16];
    mem_zero(out, sizeof(out));
    ((u32 (*)(u32 *))(uintptr_t)env->fn_param_get)(out);
    mem_copy(buf, out, 64u);
    ((void (*)(void *, u32))(uintptr_t)env->fn_cache_clean)(buf, 64u);
    u32 ok = ((u32 (*)(const void *, void *, u32, u32))(uintptr_t)env->fn_send_data)(
        cmd, buf, 64u, 0xFFFFFFFFu);
    respond(env, cmd, ok ? PTP_OK : PTP_INCOMPLETE);
    return 0u;
}

static u32 do_param_set(const ptp_ext_env_t *env, const u32 *cmd) {
    if (!env->fn_param_set) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    if (!cmd || cmd[0] < 20u) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    u32 req[5];
    req[0] = cmd[3];
    req[1] = cmd[4];
    req[2] = (cmd[0] >= 28u) ? cmd[5] : 0u;
    req[3] = (cmd[0] >= 28u) ? cmd[6] : 0u;
    req[4] = (cmd[0] >= 28u) ? 1u : 0u;
    u32 ok = ((u32 (*)(const u32 *))(uintptr_t)env->fn_param_set)(req);
    respond(env, cmd, ok ? PTP_OK : PTP_INVALID_PARAMETER);
    return 0u;
}

static u32 do_imenu_get(const ptp_ext_env_t *env, const u32 *cmd) {
    if (!env->fn_imenu_get) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    u32 cap = ((u32 (*)(void))(uintptr_t)env->fn_data_capacity)();
    u8 *buf = ((u8 *(*)(void))(uintptr_t)env->fn_data_buffer)();
    if (!buf || cap < 36u) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    u8 out[36];
    mem_zero(out, sizeof(out));
    ((u32 (*)(u8 *))(uintptr_t)env->fn_imenu_get)(out);
    mem_copy(buf, out, 36u);
    ((void (*)(void *, u32))(uintptr_t)env->fn_cache_clean)(buf, 36u);
    u32 ok = ((u32 (*)(const void *, void *, u32, u32))(uintptr_t)env->fn_send_data)(
        cmd, buf, 36u, 0xFFFFFFFFu);
    respond(env, cmd, ok ? PTP_OK : PTP_INCOMPLETE);
    return 0u;
}

static u32 do_imenu_pre(const ptp_ext_env_t *env, const u32 *cmd) {
    if (!env->fn_imenu_set) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    return 1u;
}

static u32 do_imenu_data(const ptp_ext_env_t *env, const u32 *cmd) {
    if (!env->fn_imenu_set) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    const u32 *hdr = ((const u32 *(*)(void))(uintptr_t)env->fn_data_header)();
    if (!hdr || hdr[0] < 12u + 36u) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    const u8 *buf = ((const u8 *(*)(void))(uintptr_t)env->fn_data_buffer)();
    if (!buf) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    u32 ok = ((u32 (*)(const u8 *))(uintptr_t)env->fn_imenu_set)(buf);
    respond(env, cmd, ok ? PTP_OK : PTP_INVALID_PARAMETER);
    return 0u;
}

static u32 do_slot_op(const ptp_ext_env_t *env, const u32 *cmd) {
    if (!env->fn_slot_op) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    if (resident_write_busy(env)) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    ptp_ext_state_t *st = get_state(env, 0);
    if (st && st->active) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    if (!cmd || cmd[0] < 24u) {
        respond(env, cmd, PTP_INVALID_PARAMETER);
        return 0u;
    }
    u32 req[4];
    req[0] = cmd[3]; /* op: 1=delete, 2=swap */
    req[1] = cmd[4]; /* kind: 1=np3, 2=lut */
    req[2] = cmd[5]; /* slot_a */
    req[3] = (cmd[0] >= 28u) ? cmd[6] : 0u; /* slot_b */
    u32 code = ((u32 (*)(const u32 *))(uintptr_t)env->fn_slot_op)(req);
    respond(env, cmd, code ? code : PTP_GENERAL_ERROR);
    return 0u;
}

static u32 do_modelook_get(const ptp_ext_env_t *env, const u32 *cmd) {
    if (!env->fn_modelook_get) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    u32 cap = ((u32 (*)(void))(uintptr_t)env->fn_data_capacity)();
    u8 *buf = ((u8 *(*)(void))(uintptr_t)env->fn_data_buffer)();
    if (!buf || cap < 112u) {
        respond(env, cmd, PTP_GENERAL_ERROR);
        return 0u;
    }
    u8 out[112];
    mem_zero(out, sizeof(out));
    ((u32 (*)(u8 *))(uintptr_t)env->fn_modelook_get)(out);
    mem_copy(buf, out, 112u);
    ((void (*)(void *, u32))(uintptr_t)env->fn_cache_clean)(buf, 112u);
    u32 ok = ((u32 (*)(const void *, void *, u32, u32))(uintptr_t)env->fn_send_data)(
        cmd, buf, 112u, 0xFFFFFFFFu);
    respond(env, cmd, ok ? PTP_OK : PTP_INCOMPLETE);
    return 0u;
}

__attribute__((section(".text.entry")))
u32 ptp_ext_entry(u32 action, u32 a, u32 b, const ptp_ext_env_t *env) {
    (void)a;
    switch (action) {
        case ACT_INIT:       return do_init(env);
        case ACT_LOOKUP: {
            ptp_rec_t *r = lookup_opcode(a, env);
            if (r) return (u32)(uintptr_t)r;
            if (!(env->flags & ENV_FLAG_HAS_CORE_API)) {
                ptp_ext_state_t *st = get_state(env, 0);
                if (st && st->prev_ext) {
                    return ((u32 (*)(u32))(uintptr_t)st->prev_ext)(a);
                }
            }
            return 0u;
        }
        case ACT_CAPS:       return do_caps(env, (const u32 *)(uintptr_t)b);
        case ACT_BEGIN:      return do_begin(env, (const u32 *)(uintptr_t)b);
        case ACT_CHUNK_PRE:  return do_chunk_pre(env, (const u32 *)(uintptr_t)b);
        case ACT_CHUNK_DATA: return do_chunk_data(env, (const u32 *)(uintptr_t)b);
        case ACT_COMMIT:     return do_commit(env, (const u32 *)(uintptr_t)b);
        case ACT_ABORT:      return do_abort(env, (const u32 *)(uintptr_t)b);
        case ACT_POSE_LOAD:  return do_pose_load(env);
        case ACT_RELOAD:     return do_reload(env, (const u32 *)(uintptr_t)b);
        case ACT_STAT_LIVE:  return do_stat_live(env, (const u32 *)(uintptr_t)b);
        case ACT_READ_LIVE:  return do_read_live(env, (const u32 *)(uintptr_t)b);
        case ACT_PARAM_GET:  return do_param_get(env, (const u32 *)(uintptr_t)b);
        case ACT_PARAM_SET:  return do_param_set(env, (const u32 *)(uintptr_t)b);
        case ACT_IMENU_GET:  return do_imenu_get(env, (const u32 *)(uintptr_t)b);
        case ACT_IMENU_PRE:  return do_imenu_pre(env, (const u32 *)(uintptr_t)b);
        case ACT_IMENU_DATA:   return do_imenu_data(env, (const u32 *)(uintptr_t)b);
        case ACT_SLOT_OP:      return do_slot_op(env, (const u32 *)(uintptr_t)b);
        case ACT_MODELOOK_GET: return do_modelook_get(env, (const u32 *)(uintptr_t)b);
        default:             return 0u;
    }
}
