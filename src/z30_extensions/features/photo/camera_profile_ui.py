# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Dual Simulated Camera v4 4-page menu (16 Cloud + 16 Film, WYSIWYG auto-save, master switch).

Pages (zero extra dedicated slots beyond cam_root = fnkey4 [115]):
  - ROOT     (1001, 8 rows full screen):
      0: Simulated Camera (ON / OFF -> Pause/Resume + stock silent mode restore)
      1: Cloud Camera     (-> 1002, live name or '—')
      2: Film Camera      (-> 1004, live name or '—')
      3: Camera Settings  (-> 1003, 12-row scrolling hub)
      4: Vignette         (cycle OFF/Low/Mid/High, auto-save)
      5: Light Leak       (cycle OFF/Subtle/Warm/Random, auto-save)
      6: White Frame      (cycle OFF/Bar/Polaroid, auto-save)
      7: Brand Watermark  (Decision 3 cycle: OFF -> recommended -> other 9 -> OFF, auto-save)
  - CLOUD    (1002, 16 rows scrolling, 8/screen): Cloud 01..16 (Z30/NP3/B01..B16.YF4)
  - SETTINGS (1003, up to 12 rows scrolling, 8/screen):
      0..9: 10 native module pages (LUT/strength/NP3/skin/soft/halation/grain/aspect/stamp/sound)
        10: Shutter Vol (cycle 100/150/200/25/50/75%, auto-save)
        11: Reset Defaults (restore active camera to ROM factory defaults)
  - FILM     (1004, 16 rows scrolling, 8/screen): Film 01..16 (Z30/LUT/LUT01..16.YF4)

Global refresh (cam_labels) ONLY writes cam_root (115); subpage labels are no-ops.
"""
import struct
from ...assembly import assemble, constant as c, invoke as n
from ...host import cam_watermark as wm_host
from ...host import camera_profiles as host
from ...host import film_finish as ff_host
from ..menu.config_store import CACHE_CLEAN, CACHE_CLEAN_INVALIDATE, CLOSE, CREATE, FD_CLOSE, FD_WRITE, MEMSET, OPEN, READ, SET_PATH
from ..menu.layout import EMPTY_SLOT, MAX_ROWS, RESULT, SOUND_GROUP_INDEX, SUCCESS, VOLUME as SND_VOL, VOLUME_LEVELS
from ..menu.slots import BLOCKS, shared
from ..menu.ui import list_top

ROOT_PAGE_INDEX = 1001
CLOUD_PAGE_INDEX = 1002
SETTINGS_PAGE_INDEX = 1003
FILM_PAGE_INDEX = 1004
WM_PAGE_INDEX = 1005
VISIBLE = MAX_ROWS

ROOT_ROWS = 8
CLOUD_ROWS = host.CLOUD_COUNT  # 16
FILM_ROWS = host.FILM_COUNT    # 16
WM_ROWS = 3

SETTINGS_CANDIDATES = (
    ('plut', 'Photo LUT', ('照片 LUT', '照片 LUT'), 'plut_open'),
    ('plutst', 'LUT strength', ('LUT 强度', 'LUT 強度'), 'plutst_open'),
    ('np3', 'Cloud Color', ('云创色彩', '雲創色彩'), 'np3_open'),
    ('skin', 'Skin softening', ('美颜磨皮', '美顏磨皮'), 'skin_open'),
    ('soft', 'Soft focus', ('柔焦', '柔焦'), 'soft_open'),
    ('halation', 'Halation', ('高光柔光', '高光柔光'), 'hal_open'),
    ('grain', 'Film grain', ('胶片颗粒', '膠片顆粒'), 'grain_open'),
    ('aspect', 'Aspect ratio', ('画幅比例', '畫幅比例'), 'aspect_open'),
    ('stamp', 'Date stamp', ('日期水印', '日期水印'), 'stamp_open'),
    ('live', 'Live Photo', ('实况照片', '實況照片'), 'live_open'),
    ('sound', 'Shutter sound', ('快门声音', '快門聲音'), None),
)

_CHOICE = shared('choice6', 'cam')
_ROWS_BASE = BLOCKS['plut_rows'][0]
ROOT_SLOT = BLOCKS['fnkey4'][0]
CURRENT_SLOT = EMPTY_SLOT

SELECT_TITLE_SLOT = _CHOICE[0]
SELECT_SCREEN_LABELS = (_CHOICE[0], *range(_ROWS_BASE, _ROWS_BASE + 7))
SELECT_SCREEN_MARKS = (*range(_ROWS_BASE + 7, _ROWS_BASE + 11), *_CHOICE[-4:])
CLOUD_ROW_SLOTS = tuple((SELECT_SCREEN_LABELS[i % VISIBLE], SELECT_SCREEN_MARKS[i % VISIBLE]) for i in range(CLOUD_ROWS))
FILM_ROW_SLOTS = tuple((SELECT_SCREEN_LABELS[i % VISIBLE], SELECT_SCREEN_MARKS[i % VISIBLE]) for i in range(FILM_ROWS))

ROOT_TITLE_SLOT = _CHOICE[0]
ROOT_LABEL_SLOTS = SELECT_SCREEN_LABELS
ROOT_MARK_SLOTS = SELECT_SCREEN_MARKS

SETTINGS_TITLE_SLOT = _CHOICE[0]
SETTINGS_LABEL_SLOTS = SELECT_SCREEN_LABELS
SETTINGS_MARK_SLOTS = SELECT_SCREEN_MARKS

# State block layout (must match modules/camera_profile/camera_profile.c v5).
CS_ACTIVE_ID_BYTE = 0
CS_WM_STYLE_BYTE = 24
CS_VIGNETTE_BYTE = 296
CS_LEAK_BYTE = 300
CS_FRAME_BYTE = 304
CS_NAMES_BUF_BYTE = 324     # char[64][20] = 1280 bytes (+324..+1603)
CS_PROFILES_BYTE = 1604     # 64 x (w1, w2) = 512 bytes (+1604..+2115)
CS_IO_SCRATCH_BYTE = 2116   # 2048 bytes (+2116..+4163)
FD_FIELD = 4
IO_MAX_BYTES = 2048
STATE_BYTES = CS_IO_SCRATCH_BYTE + IO_MAX_BYTES
TITLE = 'Sim Camera'

SIZES = dict(
    cam_get=96,
    cam_labels=160,
    cam_name_ptr=128,
    cam_load_file=320,
    cam_save_cfg_file=320,
    cam_page_labels=1024,
    cam_open=160,
    cam_action=640,
    cam_restore=640,
    cam_apply=96,
    cam_pause=96,
    cam_resume=96,
    cam_sync_current=96,
    cam_reset_current=96,
    cam_cycle_wm=96,
    cam_parse_names=96,
    cam_load_cfg=96,
    cam_check_mod=96,
    camsel_labels=16,
    camsel_rows=448,
    camsel_open=224,
    camsel_action=224,
    camfilm_labels=16,
    camfilm_rows=448,
    camfilm_open=224,
    camfilm_action=224,
    camset_labels=16,
    camset_rows=512,
    camset_open=192,
    camset_action=384,
    camwm_labels=16,
    camwm_rows=448,
    camwm_open=192,
    camwm_action=384,
)


class _PageMeta:
    def __init__(self, index, rows, title_slot, label_slot, mark_slot, root_slot, current_slot,
                 label_slots=None, mark_slots=None, wide_values=False):
        self.PAGE_INDEX = index
        self.ROWS = rows
        self.TITLE_SLOT = title_slot
        self.LABEL_SLOT = label_slot
        self.MARK_SLOT = mark_slot
        self.ROOT_SLOT = root_slot
        self.CURRENT_SLOT = current_slot
        if label_slots is not None:
            self.LABEL_SLOTS = label_slots
        if mark_slots is not None:
            self.MARK_SLOTS = mark_slots
        if wide_values:
            self.WIDE_VALUES = True


ROOT = _PageMeta(
    ROOT_PAGE_INDEX, ROOT_ROWS, ROOT_TITLE_SLOT, ROOT_LABEL_SLOTS[0], ROOT_MARK_SLOTS[0],
    ROOT_SLOT, CURRENT_SLOT, label_slots=ROOT_LABEL_SLOTS, mark_slots=ROOT_MARK_SLOTS, wide_values=True,
)
CLOUD = _PageMeta(
    CLOUD_PAGE_INDEX, CLOUD_ROWS, SELECT_TITLE_SLOT, SELECT_SCREEN_LABELS[0], SELECT_SCREEN_MARKS[0],
    EMPTY_SLOT, EMPTY_SLOT,
)
FILM = _PageMeta(
    FILM_PAGE_INDEX, FILM_ROWS, SELECT_TITLE_SLOT, SELECT_SCREEN_LABELS[0], SELECT_SCREEN_MARKS[0],
    EMPTY_SLOT, EMPTY_SLOT,
)
SETTINGS = _PageMeta(
    SETTINGS_PAGE_INDEX, len(SETTINGS_CANDIDATES) + 2, SETTINGS_TITLE_SLOT,
    SETTINGS_LABEL_SLOTS[0], EMPTY_SLOT, EMPTY_SLOT, EMPTY_SLOT, wide_values=True,
)
WM = _PageMeta(
    WM_PAGE_INDEX, WM_ROWS, SELECT_TITLE_SLOT,
    SELECT_SCREEN_LABELS[0], SELECT_SCREEN_MARKS[0], EMPTY_SLOT, EMPTY_SLOT, wide_values=True,
)


def prepare(plan, f, resources, allocation_size, available_settings):
    """Prepare ROOT (1001), CLOUD (1002), SETTINGS (1003), FILM (1004), and WM (1005)."""
    for name, size in SIZES.items():
        f[name] = plan.alloc(bytes(size))

    root_page_off = allocation_size
    state_off = allocation_size + 44
    cloud_page_off = state_off + STATE_BYTES
    set_page_off = cloud_page_off + 48
    film_page_off = set_page_off + 48
    wm_page_off = film_page_off + 48
    end_off = wm_page_off + 48

    ops_cell = plan.alloc(bytes(9 * 4))
    f['cam_ops_cell'] = ops_cell

    title = resources.alloc(TITLE, ('模拟相机', '模擬相機'))
    cloud_title = resources.alloc('Cloud Cameras', ('云创模拟相机', '雲創模擬相機'))
    film_title = resources.alloc('Film Cameras', ('胶片模拟相机', '膠片模擬相機'))
    set_title = resources.alloc('Camera Settings', ('相机参数', '相機參數'))
    vol_title = resources.alloc('Shutter Vol', ('快门音量', '快門音量'))
    reset_title = resources.alloc('Reset Defaults', ('恢复此机默认', '恢復此機預設'))
    s_empty = resources.alloc('')
    s_mark = resources.alloc('*')
    s_dash = resources.alloc('-')
    s_on = resources.alloc('ON', ('开启', '開啟'))
    s_off = resources.alloc('OFF', ('关闭', '關閉'))

    root_label_ptrs = [
        title,
        cloud_title,
        film_title,
        set_title,
        resources.alloc('Vignette', ('光学暗角', '光學暗角')),
        resources.alloc('Light Leak', ('胶片烧边', '膠片燒邊')),
        resources.alloc('White Frame', ('白边相框', '白邊相框')),
        resources.alloc('Watermark', ('水印设置', '水印設定')),
    ]
    wm_title = resources.alloc('Watermark', ('水印设置', '水印設定'))
    wm_row_labels = plan.alloc(struct.pack(
        f'<{WM_ROWS}I',
        resources.alloc('Brand Badge', ('品牌徽标', '品牌徽標')),
        resources.alloc('EXIF Info', ('EXIF 参数', 'EXIF 參數')),
        resources.alloc('Date Text', ('时间水印', '時間水印')),
    ))
    root_labels = plan.alloc(struct.pack(f'<{ROOT_ROWS}I', *root_label_ptrs))
    root_slot_tbl = plan.alloc(struct.pack(f'<{2 * ROOT_ROWS}H', *ROOT_LABEL_SLOTS, *ROOT_MARK_SLOTS))

    has_sound = ('rescale' in f and 'save_settings' in f)
    vol_labels = plan.alloc(struct.pack(
        f'<{len(VOLUME_LEVELS)}I',
        *(resources.alloc(f'{lvl}%') for lvl in VOLUME_LEVELS),
    ))
    vig_labels = plan.alloc(struct.pack('<4I', *(resources.alloc(en, (zh, zh)) for en, zh in zip(ff_host.VIGNETTE_NAMES, ff_host.VIGNETTE_ZH))))
    leak_labels = plan.alloc(struct.pack(f'<{len(ff_host.LEAK_NAMES)}I', *(resources.alloc(en, (zh, zh)) for en, zh in zip(ff_host.LEAK_NAMES, ff_host.LEAK_ZH))))
    frame_labels = plan.alloc(struct.pack(f'<{len(ff_host.FRAME_NAMES)}I', *(resources.alloc(en, (zh, zh)) for en, zh in zip(ff_host.FRAME_NAMES, ff_host.FRAME_ZH))))
    wm_labels = plan.alloc(struct.pack(f'<{len(wm_host.WM_STYLE_NAMES)}I', *(resources.alloc(en, (zh, zh)) for en, zh in zip(wm_host.WM_STYLE_NAMES, wm_host.WM_STYLE_ZH))))

    def_names = bytearray()
    for nm in host.PROFILE_NAMES:
        b = nm.encode('ascii')[:host.CUSTOM_NAME_MAX_LEN]
        def_names.extend(b + bytes(host.CUSTOM_NAME_STRIDE - len(b)))
    def_names_addr = plan.alloc(bytes(def_names))

    def_words = []
    for p in host.BUILTIN_PROFILES:
        def_words.extend(host.pack_profile_words(p))
    def_profiles_addr = plan.alloc(struct.pack(f'<{len(def_words)}I', *def_words))

    cfg_primary_path = plan.alloc(host.CAMS_CFG_CAMERA_PATH.encode('ascii') + b'\0')
    cfg_fallback_path = plan.alloc(host.CAMS_CFG_FALLBACK_PATH.encode('ascii') + b'\0')
    names_primary_path = plan.alloc(host.NAMES_CAMERA_PATH.encode('ascii') + b'\0')
    names_fallback_path = plan.alloc(host.NAMES_FALLBACK_PATH.encode('ascii') + b'\0')

    empty_ascii = plan.alloc(b'\0')
    mark_ascii = plan.alloc(b'*\0')
    sel_slots_tbl = plan.alloc(struct.pack(f'<{2 * VISIBLE}H', *SELECT_SCREEN_LABELS, *SELECT_SCREEN_MARKS))

    active_settings = [item for item in SETTINGS_CANDIDATES if item[0] in available_settings]
    mod_count = len(active_settings)
    vol_row_idx = mod_count
    reset_row_idx = mod_count + 1
    set_count = mod_count + 2

    set_label_ptrs = [resources.alloc(en, zh) for _, en, zh, _ in active_settings] + [vol_title, reset_title]
    set_labels = plan.alloc(struct.pack(f'<{set_count}I', *set_label_ptrs))
    set_targets_addr = plan.alloc(bytes(mod_count * 12)) if mod_count else 0

    call = lambda name: n(f[name])
    codes = {}

    codes['cam_get'] = (
        f'push {{r4,lr}};{call("get")}cmp r0,#0;beq done;'
        f'{c("r1", state_off)}add r0,r0,r1;done:pop {{r4,pc}};'
    )
    codes['cam_labels'] = (
        f'push {{r4,lr}};{c("r0", title)}{c("r1", ROOT_SLOT)}movs r2,#0;{call("text")}'
        'movs r0,#0;pop {r4,pc};'
    )
    codes['camsel_labels'] = 'movs r0,#0;bx lr;'
    codes['camfilm_labels'] = 'movs r0,#0;bx lr;'
    codes['camset_labels'] = 'movs r0,#0;bx lr;'
    codes['camwm_labels'] = 'movs r0,#0;bx lr;'

    codes['cam_name_ptr'] = (
        f'push {{r4,lr}};mov r4,r0;cmp r4,#{host.TOTAL_PROFILES};bhs fallback;'
        f'{call("cam_get")}cmp r0,#0;beq fallback;'
        f'addw r0,r0,#{CS_NAMES_BUF_BYTE};movs r1,#{host.CUSTOM_NAME_STRIDE};mla r0,r4,r1,r0;pop {{r4,pc}};'
        f'fallback:{c("r0", empty_ascii)}pop {{r4,pc}};'
    )

    codes['cam_load_file'] = f'''
        push {{r4-r7,lr}};sub sp,#64;mov r4,r0;mov r5,r1;
        mov r0,sp;movs r1,#48;{n(MEMSET)}
        mvn r0,#0;str r0,[sp,#8];mov r0,sp;mov r1,r4;{n(SET_PATH)}
        mov r0,sp;movs r1,#0;movs r2,#0;{n(OPEN)}
        {c('r1', SUCCESS)}cmp r0,r1;bne nf_open_fail;
        mov r0,r5;{c('r1', IO_MAX_BYTES)}{n(CACHE_CLEAN_INVALIDATE)}
        movs r6,#0;
        nf_loop:{c('r2', IO_MAX_BYTES)}subs r2,r2,r6;beq nf_close;
        movs r0,#0;str r0,[sp,#48];
        mov r0,sp;add r1,r5,r6;add r3,sp,#48;{n(READ)}
        {c('r1', SUCCESS)}cmp r0,r1;bne nf_close_fail;
        ldr r0,[sp,#48];cmp r0,#0;beq nf_close;
        add r6,r6,r0;b nf_loop;
        nf_close:mov r0,sp;{n(CLOSE)}
        mov r0,r5;{c('r1', IO_MAX_BYTES)}{n(CACHE_CLEAN_INVALIDATE)}
        mov r0,r6;b nf_out;
        nf_close_fail:mov r0,sp;{n(CLOSE)}movs r0,#0;b nf_out;
        nf_open_fail:ldr r0,[sp,#8];cmp r0,#0;blt nf_zero;{n(FD_CLOSE)}
        nf_zero:movs r0,#0;
        nf_out:add sp,#64;pop {{r4-r7,pc}};
    '''

    # cam_save_cfg_file(r0=buf, r1=bytes) -> 1 ok, 0 fail (DMA-safe write to Z30\WL-CAMS.CFG, fallback A:\WL-CAMS.CFG).
    codes['cam_save_cfg_file'] = f'''
        push {{r4-r7,lr}};sub sp,#64;mov r4,r0;mov r5,r1;
        mov r0,sp;movs r1,#48;{n(MEMSET)}
        mvn r0,#0;str r0,[sp,#8];mov r0,sp;{c('r1', cfg_primary_path)}{n(SET_PATH)}
        mov r0,sp;{c('r1', CREATE)}movs r2,#0;{n(OPEN)}
        {c('r1', SUCCESS)}cmp r0,r1;beq sc_open;
        ldr r0,[sp,#8];cmp r0,#0;blt sc_fb;{n(FD_CLOSE)}
        sc_fb:mov r0,sp;movs r1,#48;{n(MEMSET)}
        mvn r0,#0;str r0,[sp,#8];mov r0,sp;{c('r1', cfg_fallback_path)}{n(SET_PATH)}
        mov r0,sp;{c('r1', CREATE)}movs r2,#0;{n(OPEN)}
        {c('r1', SUCCESS)}cmp r0,r1;bne sc_opfail;
        sc_open:mov r0,r4;mov r1,r5;{n(CACHE_CLEAN)}
        movs r0,#0;str r0,[sp,#48];
        ldr r0,[sp,#8];mov r1,r4;mov r2,r5;add r3,sp,#48;{n(FD_WRITE)}
        mov r6,r0;mov r0,sp;{n(CLOSE)}
        {c('r1', SUCCESS)}cmp r6,r1;bne sc_fail;
        ldr r0,[sp,#48];cmp r0,r5;bne sc_fail;
        movs r0,#1;b sc_out;
        sc_opfail:ldr r0,[sp,#8];cmp r0,#0;blt sc_fail;{n(FD_CLOSE)}
        sc_fail:movs r0,#0;
        sc_out:add sp,#64;pop {{r4-r7,pc}};
    '''

    def op_stub(name, idx, default_ret=3):
        return (
            f'push {{r4,lr}};{c("r2", ops_cell)}ldr r2,[r2,#{idx * 4}];cmp r2,#0;beq {name}_z;'
            f'blx r2;pop {{r4,pc}};{name}_z:movs r0,#{default_ret};pop {{r4,pc}};'
        )

    codes['cam_apply'] = op_stub('ap', 0, 3)
    codes['cam_pause'] = op_stub('pa', 1, 3)
    codes['cam_resume'] = op_stub('rs', 2, 3)
    codes['cam_sync_current'] = op_stub('sy', 3, 0)
    codes['cam_reset_current'] = op_stub('rc', 4, 3)
    codes['cam_cycle_wm'] = op_stub('cw', 5, 3)
    codes['cam_parse_names'] = op_stub('pn', 6, 0)
    codes['cam_load_cfg'] = op_stub('lc', 7, 0)
    codes['cam_check_mod'] = op_stub('cm', 8, 0)

    # Restore: populate 64 ROM defaults + names, load WL-CAMS.CFG (v2 548B or v1 364B, primary -> fallback), load CAM_NAMES.TXT.
    codes['cam_restore'] = (
        f'push {{r4-r7,lr}};{call("cam_get")}mov r4,r0;cmp r4,#0;beq done;'
        f'{c("r1", def_profiles_addr)}addw r2,r4,#{CS_PROFILES_BYTE};movs r5,#{host.TOTAL_PROFILES * 2};'
        'cp_def:ldr r0,[r1],#4;str r0,[r2],#4;subs r5,#1;bne cp_def;'
        f'{c("r1", def_names_addr)}addw r2,r4,#{CS_NAMES_BUF_BYTE};{c("r5", (host.TOTAL_PROFILES * host.CUSTOM_NAME_STRIDE) // 4)}'
        'cp_nm:ldr r0,[r1],#4;str r0,[r2],#4;subs r5,#1;bne cp_nm;'
        f'{c("r1", (host.SCHEMA_VERSION << 16) | host.PROFILE_NONE)}str r1,[r4];'
        f'{c("r1", (host.FILM_START << 8) | 0)}str r1,[r4,#8];'
        'movs r1,#0;str r1,[r4,#24];str r1,[r4,#296];str r1,[r4,#300];str r1,[r4,#304];'
        # Load WL-CAMS.CFG (accept v2 548B or v1 364B for seamless migration)
        f'{c("r0", cfg_primary_path)}addw r5,r4,#{CS_IO_SCRATCH_BYTE};mov r1,r5;'
        f'{call("cam_load_file")}{c("r2", host.CAMS_CFG_BYTES)}cmp r0,r2;beq ld_cfg_go;'
        f'{c("r2", host.CAMS_CFG_BYTES_V1)}cmp r0,r2;beq ld_cfg_go;'
        f'{c("r0", cfg_fallback_path)}mov r1,r5;{call("cam_load_file")}'
        f'{c("r2", host.CAMS_CFG_BYTES)}cmp r0,r2;beq ld_cfg_go;'
        f'{c("r2", host.CAMS_CFG_BYTES_V1)}cmp r0,r2;bne load_names;'
        f'ld_cfg_go:mov r1,r0;mov r0,r5;{call("cam_load_cfg")}'
        # Load Z30/CAM_NAMES.TXT
        f'load_names:{c("r0", names_primary_path)}addw r5,r4,#{CS_IO_SCRATCH_BYTE};mov r1,r5;'
        f'{call("cam_load_file")}mov r6,r0;cmp r6,#0;bgt parse_it;'
        f'{c("r0", names_fallback_path)}mov r1,r5;{call("cam_load_file")}mov r6,r0;'
        f'parse_it:cmp r6,#0;ble done;mov r0,r5;mov r1,r6;{call("cam_parse_names")}'
        'done:movs r0,#0;pop {r4-r7,pc};'
    )

    # ROOT page draw (1001): 8 rows full screen.
    codes['cam_page_labels'] = (
        f'push {{r4-r8,lr}};sub sp,#32;{c("r0", title)}{c("r1", ROOT_TITLE_SLOT)}movs r2,#0;{call("text")}'
        f'movs r5,#0;{c("r8", root_slot_tbl)}'
        f'lbl_loop:{c("r0", root_labels)}ldr r0,[r0,r5,lsl #2];ldrh r1,[r8,r5,lsl #1];movs r2,#0;{call("text")}'
        f'adds r5,#1;cmp r5,#{ROOT_ROWS};blo lbl_loop;'
        'movs r5,#0;'
        f'clr_loop:{c("r0", s_empty)}adds r1,r5,#{ROOT_ROWS};ldrh r1,[r8,r1,lsl #1];movs r2,#0;{call("text")}'
        f'adds r5,#1;cmp r5,#{ROOT_ROWS};blo clr_loop;'
        f'{call("cam_get")}mov r7,r0;cmp r7,#0;beq done;'
        # Row 0: Master switch ON / OFF
        f'ldr r4,[r7,#{CS_ACTIVE_ID_BYTE}];tst r4,#{host.FLAG_PAUSED};bne r0_off;'
        f'and r1,r4,#0xFF;cmp r1,#{host.TOTAL_PROFILES};bhs r0_off;'
        f'{c("r0", s_on)}b r0_put;r0_off:{c("r0", s_off)}'
        f'r0_put:ldrh r1,[r8,#{ROOT_ROWS * 2}];movs r2,#0;{call("text")}'
        # Row 1: Cloud Camera name (or '-')
        f'tst r4,#{host.FLAG_PAUSED};bne r1_dash;and r0,r4,#0xFF;cmp r0,#{host.CLOUD_COUNT};bhs r1_dash;'
        f'{call("cam_name_ptr")}ldrh r1,[r8,#{(ROOT_ROWS + 1) * 2}];movs r2,#0;{call("text_ascii")}b do_r2;'
        f'r1_dash:{c("r0", s_dash)}ldrh r1,[r8,#{(ROOT_ROWS + 1) * 2}];movs r2,#0;{call("text")}'
        # Row 2: Film Camera name (or '-')
        f'do_r2:tst r4,#{host.FLAG_PAUSED};bne r2_dash;and r0,r4,#0xFF;cmp r0,#{host.FILM_START};blo r2_dash;'
        f'cmp r0,#{host.TOTAL_PROFILES};bhs r2_dash;'
        f'{call("cam_name_ptr")}ldrh r1,[r8,#{(ROOT_ROWS + 2) * 2}];movs r2,#0;{call("text_ascii")}b do_fx;'
        f'r2_dash:{c("r0", s_dash)}ldrh r1,[r8,#{(ROOT_ROWS + 2) * 2}];movs r2,#0;{call("text")}'
        # Row 4: Vignette
        f'do_fx:ldr r1,[r7,#{CS_VIGNETTE_BYTE}];and r1,r1,#3;{c("r0", vig_labels)}ldr r0,[r0,r1,lsl #2];'
        f'ldrh r1,[r8,#{(ROOT_ROWS + 4) * 2}];movs r2,#0;{call("text")}'
        # Row 5: Light Leak
        f'ldr r1,[r7,#{CS_LEAK_BYTE}];cmp r1,#4;it hi;movhi r1,#0;{c("r0", leak_labels)}ldr r0,[r0,r1,lsl #2];'
        f'ldrh r1,[r8,#{(ROOT_ROWS + 5) * 2}];movs r2,#0;{call("text")}'
        # Row 6: White Frame
        f'ldr r1,[r7,#{CS_FRAME_BYTE}];cmp r1,#{len(ff_host.FRAME_NAMES) - 1};it hi;movhi r1,#0;{c("r0", frame_labels)}ldr r0,[r0,r1,lsl #2];'
        f'ldrh r1,[r8,#{(ROOT_ROWS + 6) * 2}];movs r2,#0;{call("text")}'
        # Row 7: Brand Watermark badge (mask low nibble so independent split/exif/date bits never hide badge!)
        f'ldr r1,[r7,#{CS_WM_STYLE_BYTE}];and r1,r1,#0xF;cmp r1,#{wm_host.WM_STYLE_COUNT};it hi;movhi r1,#0;'
        f'{c("r0", wm_labels)}ldr r0,[r0,r1,lsl #2];'
        f'ldrh r1,[r8,#{(ROOT_ROWS + 7) * 2}];movs r2,#0;{call("text")}'
        'done:movs r0,#0;add sp,#32;pop {r4-r8,pc};'
    )

    codes['cam_open'] = (
        f'push {{r4,lr}};{call("ensure")}cmp r0,#0;beq done;{list_top(root_page_off)}'
        f'{call("cam_sync_current")}'
        f'{call("cam_page_labels")}movs r0,#2;{c("r1", ROOT_PAGE_INDEX)}{n(0x1045f732)}'
        f'{call("get")}{c("r1", root_page_off)}add r0,r0,r1;'
        'CAM_ROOT_IDS;ldr r1,[r1];'
        f'{n(0x1045d54c)}done:movs r0,#0;pop {{r4,pc}};'
    )

    codes['cam_action'] = (
        'push {r4-r6,lr};mov r4,r0;'
        f'ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{ROOT_ROWS};bhs done;'
        'cmp r5,#0;beq toggle_master;cmp r5,#1;beq open_cloud;cmp r5,#2;beq open_film;cmp r5,#3;beq open_set;'
        'cmp r5,#4;beq cyc_vig;cmp r5,#5;beq cyc_leak;cmp r5,#6;beq cyc_frame;b open_wm;'
        f'toggle_master:{call("cam_get")}cmp r0,#0;beq done;ldr r1,[r0];'
        f'tst r1,#{host.FLAG_PAUSED};bne do_res;and r1,r1,#0xFF;cmp r1,#{host.TOTAL_PROFILES};bhs do_res;'
        f'movs r0,#0;movs r1,#0;{call("cam_pause")}b chk_rc;'
        f'do_res:movs r0,#0;movs r1,#0;{call("cam_resume")}'
        'chk_rc:cmp r0,#1;beq refresh;cmp r0,#2;beq refresh;b err_pop;'
        f'cyc_vig:{call("cam_get")}cmp r0,#0;beq done;mov r6,r0;ldr r5,[r6,#{CS_VIGNETTE_BYTE}];'
        f'adds r1,r5,#1;and r1,r1,#3;str r1,[r6,#{CS_VIGNETTE_BYTE}];dmb ish;'
        f'{call("cam_sync_current")}b refresh;'
        f'cyc_leak:{call("cam_get")}cmp r0,#0;beq done;mov r6,r0;ldr r5,[r6,#{CS_LEAK_BYTE}];'
        f'adds r1,r5,#1;cmp r1,#5;it hs;movhs r1,#0;str r1,[r6,#{CS_LEAK_BYTE}];dmb ish;'
        f'{call("cam_sync_current")}b refresh;'
        f'cyc_frame:{call("cam_get")}cmp r0,#0;beq done;mov r6,r0;ldr r5,[r6,#{CS_FRAME_BYTE}];'
        f'adds r1,r5,#1;cmp r1,#{len(ff_host.FRAME_NAMES)};it hs;movhs r1,#0;str r1,[r6,#{CS_FRAME_BYTE}];dmb ish;'
        f'{call("cam_sync_current")}b refresh;'
        f'cyc_wm:movs r0,#0;movs r1,#0;{call("cam_cycle_wm")}b refresh;'
        f'err_pop:{call("get")}cmp r0,#0;beq popup;movs r1,#8;str r1,[r0,#{RESULT}];'
        f'popup:mov r0,r4;{call("show_error")}b done;'
        f'refresh:{call("cam_page_labels")}movs r0,#2;{c("r1", ROOT_PAGE_INDEX)}{n(0x1045f732)}b done;'
        f'open_cloud:{call("camsel_open")}b done;'
        f'open_film:{call("camfilm_open")}b done;'
        f'open_set:{call("camset_open")}b done;'
        f'open_wm:{call("camwm_open")}b done;'
        'done:movs r0,#0;pop {r4-r6,pc};'
    )

    def _list_codes(prefix, page_idx, page_off, start_id, count, title_ptr, ids_tok):
        out = {}
        out[f'{prefix}_rows'] = (
            'push {r4-r11,lr};mov r5,r0;'
            f'{c("r0", title_ptr)}{c("r1", SELECT_TITLE_SLOT)}movs r2,#0;{call("text")}'
            f'{call("cam_get")}movs r4,#{host.PROFILE_NONE};cmp r0,#0;beq {prefix}_rdy;'
            f'ldr r1,[r0];tst r1,#{host.FLAG_PAUSED};it eq;andeq r4,r1,#0xFF;'
            f'{prefix}_rdy:ldrh r9,[r5,#24];movs r7,#0;{c("r11", sel_slots_tbl)}'
            f'{prefix}_row:add r10,r9,r7;cmp r10,#{count};bhs {prefix}_blk;'
            f'add r0,r10,#{start_id};{call("cam_name_ptr")}'
            f'and r1,r10,#{VISIBLE - 1};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text_ascii")}'
            f'{c("r0", empty_ascii)}add r2,r10,#{start_id};cmp r2,r4;bne {prefix}_mk;{c("r0", mark_ascii)}'
            f'{prefix}_mk:and r1,r10,#{VISIBLE - 1};adds r1,#{VISIBLE};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text_ascii")}b {prefix}_nxt;'
            f'{prefix}_blk:{c("r0", empty_ascii)}add r1,r9,r7;and r1,r1,#{VISIBLE - 1};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text_ascii")}'
            f'{c("r0", empty_ascii)}add r1,r9,r7;and r1,r1,#{VISIBLE - 1};adds r1,#{VISIBLE};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text_ascii")}'
            f'{prefix}_nxt:adds r7,#1;cmp r7,#{VISIBLE};blo {prefix}_row;'
            'movs r0,#0;pop {r4-r11,pc};'
        )
        out[f'{prefix}_open'] = (
            f'push {{r4-r6,lr}};{call("ensure")}cmp r0,#0;beq {prefix}_od;'
            f'{c("r5", page_off)}add r5,r0,r5;'
            f'{call("cam_get")}movs r4,#0;cmp r0,#0;beq {prefix}_op;'
            f'ldr r1,[r0];tst r1,#{host.FLAG_PAUSED};bne {prefix}_op;and r1,r1,#0xFF;'
            f'subs r1,r1,#{start_id};cmp r1,#{count};it lo;movlo r4,r1;'
            f'{prefix}_op:bic r0,r4,#{VISIBLE - 1};strh r0,[r5,#24];subs r1,r4,r0;strh r1,[r5,#22];'
            f'mov r0,r5;{call(f"{prefix}_rows")}'
            f'movs r0,#2;{c("r1", page_idx)}{n(0x1045f732)}'
            f'mov r0,r5;{ids_tok};ldr r1,[r1,r4,lsl #2];{n(0x1045d54c)}'
            f'{prefix}_od:movs r0,#0;pop {{r4-r6,pc}};'
        )
        out[f'{prefix}_action'] = (
            'push {r4-r6,lr};mov r4,r0;'
            f'ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{count};bhs {prefix}_ad;'
            f'add r0,r5,#{start_id};movs r1,#0;{call("cam_apply")}'
            f'cmp r0,#1;beq {prefix}_ok;cmp r0,#2;beq {prefix}_ok;'
            f'mov r6,r0;{call("get")}cmp r0,#0;beq {prefix}_pop;'
            f'movs r1,#8;cmp r6,#4;it eq;moveq r1,#5;str r1,[r0,#{RESULT}];'
            f'{prefix}_pop:mov r0,r4;{call("show_error")}b {prefix}_ad;'
            f'{prefix}_ok:mov r0,r4;{call("page_return")}'
            f'{prefix}_ad:movs r0,#0;pop {{r4-r6,pc}};'
        )
        return out

    codes.update(_list_codes('camsel', CLOUD_PAGE_INDEX, cloud_page_off, host.CLOUD_START, CLOUD_ROWS, cloud_title, 'CAM_CLOUD_IDS'))
    codes.update(_list_codes('camfilm', FILM_PAGE_INDEX, film_page_off, host.FILM_START, FILM_ROWS, film_title, 'CAM_FILM_IDS'))

    # SETTINGS hub (1003): 0..mod_count-1 native modules, vol_row_idx Shutter Vol, reset_row_idx Reset Defaults.
    codes['camset_rows'] = (
        'push {r4-r11,lr};mov r5,r0;'
        f'{c("r0", set_title)}{c("r1", SETTINGS_TITLE_SLOT)}movs r2,#0;{call("text")}'
        f'ldrh r9,[r5,#24];movs r7,#0;{c("r11", sel_slots_tbl)}'
        f'srow:add r10,r9,r7;cmp r10,#{set_count};bhs sblank;'
        f'{c("r0", set_labels)}ldr r0,[r0,r10,lsl #2];'
        f'and r1,r10,#{VISIBLE - 1};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text")}'
        f'cmp r10,#{vol_row_idx};bne sval_empty;'
        + (
            f'{call("get")}movs r1,#0;cmp r0,#0;beq sv_put;'
            f'ldr r1,[r0,#{SND_VOL}];cmp r1,#{len(VOLUME_LEVELS) - 1};it hi;movhi r1,#0;'
            f'sv_put:{c("r0", vol_labels)}ldr r0,[r0,r1,lsl #2];b sval_put;'
            if has_sound else
            f'{c("r0", s_off)}b sval_put;'
        )
        + f'sval_empty:{c("r0", s_empty)}'
        f'sval_put:and r1,r10,#{VISIBLE - 1};adds r1,#{VISIBLE};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text")}b snext;'
        f'sblank:{c("r0", s_empty)}add r1,r9,r7;and r1,r1,#{VISIBLE - 1};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text")}'
        f'{c("r0", s_empty)}add r1,r9,r7;and r1,r1,#{VISIBLE - 1};adds r1,#{VISIBLE};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text")}'
        f'snext:adds r7,#1;cmp r7,#{VISIBLE};blo srow;'
        'movs r0,#0;pop {r4-r11,pc};'
    )

    codes['camset_open'] = (
        f'push {{r4-r5,lr}};{call("ensure")}cmp r0,#0;beq done;'
        f'{c("r5", set_page_off)}add r5,r0,r5;'
        'movs r0,#0;strh r0,[r5,#22];strh r0,[r5,#24];'
        f'mov r0,r5;{call("camset_rows")}'
        f'movs r0,#2;{c("r1", SETTINGS_PAGE_INDEX)}{n(0x1045f732)}'
        f'mov r0,r5;CAM_SET_IDS;ldr r1,[r1];{n(0x1045d54c)}'
        'done:movs r0,#0;pop {r4-r5,pc};'
    )

    codes['camset_action'] = (
        'push {r4-r7,lr};mov r4,r0;'
        f'ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{set_count};bhs done;'
        f'cmp r5,#{reset_row_idx};beq do_reset;'
        f'cmp r5,#{vol_row_idx};beq do_vol;'
        + (
            f'{call("get")}cmp r0,#0;beq done;mov r6,r0;'
            f'add r0,r5,r5,lsl #1;{c("r1", set_targets_addr)}add r7,r1,r0,lsl #2;'
            'ldr r1,[r7,#0];cmp r1,#0;beq done;'
            'add r2,r6,r1;str r4,[r2,#4];'
            'ldr r3,[r7,#4];cmp r3,#0;beq open_raw;'
            'blx r3;b done;'
            'open_raw:movs r0,#0;strh r0,[r2,#22];strh r0,[r2,#24];'
            f'movs r0,#2;ldr r1,[r7,#8];{n(0x1045f732)}b done;'
            if mod_count else 'b done;'
        )
        + (
            f'do_vol:{call("get")}cmp r0,#0;beq done;mov r6,r0;ldr r5,[r6,#{SND_VOL}];'
            f'cmp r5,#{len(VOLUME_LEVELS) - 1};it hi;movhi r5,#0;'
            f'adds r1,r5,#1;cmp r1,#{len(VOLUME_LEVELS) - 1};it hi;movhi r1,#0;'
            f'str r1,[r6,#{SND_VOL}];movs r0,#0;str r0,[r6,#{RESULT}];'
            f'{call("rescale")}cmp r0,#1;beq cv_save;'
            f'str r5,[r6,#{SND_VOL}];b popup;'
            f'cv_save:{call("save_settings")}cmp r0,#1;bne popup;'
            f'{call("cam_sync_current")}b srefresh;'
            if has_sound else 'do_vol:b done;'
        )
        + f'do_reset:movs r0,#0;movs r1,#0;{call("cam_reset_current")}'
        f'cmp r0,#1;beq srefresh;cmp r0,#2;beq srefresh;'
        f'popup:mov r0,r4;{call("show_error")}b done;'
        f'srefresh:mov r0,r4;{call("camset_rows")}movs r0,#2;{c("r1", SETTINGS_PAGE_INDEX)}{n(0x1045f732)}'
        'done:movs r0,#0;pop {r4-r7,pc};'
    )

    # WM subpage (1005): 3 independent toggles (0: Brand Badge, 1: EXIF Info, 2: Date Text).
    codes['camwm_rows'] = (
        'push {r4-r8,lr};mov r5,r0;'
        f'{c("r0", wm_title)}{c("r1", SELECT_TITLE_SLOT)}movs r2,#0;{call("text")}'
        f'{c("r8", sel_slots_tbl)}movs r4,#0;'
        f'{call("cam_get")}cmp r0,#0;beq wm_rdy;ldr r4,[r0,#{CS_WM_STYLE_BYTE}];'
        'wm_rdy:movs r7,#0;'
        f'wm_lp:{c("r0", wm_row_labels)}ldr r0,[r0,r7,lsl #2];'
        f'ldrh r1,[r8,r7,lsl #1];movs r2,#0;{call("text")}'
        'cmp r7,#0;bne wm_sw;'
        f'and r1,r4,#0xF;cmp r1,#{wm_host.WM_STYLE_COUNT};it hi;movhi r1,#0;'
        f'{c("r0", wm_labels)}ldr r0,[r0,r1,lsl #2];b wm_val;'
        f'wm_sw:cmp r7,#1;bne wm_dt;'
        f'tst r4,#32;bne wm_on;b wm_off;'
        f'wm_dt:tst r4,#64;bne wm_on;'
        f'wm_off:{c("r0", s_off)}b wm_val;'
        f'wm_on:{c("r0", s_on)}'
        f'wm_val:adds r1,r7,#{VISIBLE};ldrh r1,[r8,r1,lsl #1];movs r2,#0;{call("text")}'
        f'adds r7,#1;cmp r7,#{WM_ROWS};blo wm_lp;'
        f'wm_clr:{c("r0", s_empty)}ldrh r1,[r8,r7,lsl #1];movs r2,#0;{call("text")}'
        f'{c("r0", s_empty)}adds r1,r7,#{VISIBLE};ldrh r1,[r8,r1,lsl #1];movs r2,#0;{call("text")}'
        f'adds r7,#1;cmp r7,#{VISIBLE};blo wm_clr;'
        'movs r0,#0;pop {r4-r8,pc};'
    )

    codes['camwm_open'] = (
        f'push {{r4-r5,lr}};{call("ensure")}cmp r0,#0;beq done;'
        f'{c("r5", wm_page_off)}add r5,r0,r5;'
        'movs r0,#0;strh r0,[r5,#22];strh r0,[r5,#24];'
        f'mov r0,r5;{call("camwm_rows")}'
        f'movs r0,#2;{c("r1", WM_PAGE_INDEX)}{n(0x1045f732)}'
        f'mov r0,r5;CAM_WM_IDS;ldr r1,[r1];{n(0x1045d54c)}'
        'done:movs r0,#0;pop {r4-r5,pc};'
    )

    codes['camwm_action'] = (
        'push {r4-r6,lr};mov r4,r0;'
        f'ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{WM_ROWS};bhs done;'
        'cmp r5,#0;beq wm_badge;'
        f'{call("cam_get")}cmp r0,#0;beq done;mov r6,r0;ldr r1,[r6,#{CS_WM_STYLE_BYTE}];'
        'orr r1,r1,#16;'  # split_set = 1 so independent flags persist in WL-CAMS.CFG and App
        'cmp r5,#1;bne wm_tgl_date;'
        'eor r1,r1,#32;b wm_store;'
        'wm_tgl_date:eor r1,r1,#64;'
        f'wm_store:str r1,[r6,#{CS_WM_STYLE_BYTE}];dmb ish;'
        f'{call("cam_sync_current")}b wm_ref;'
        f'wm_badge:movs r0,#0;movs r1,#0;{call("cam_cycle_wm")}'
        f'wm_ref:mov r0,r4;{call("camwm_rows")}movs r0,#2;{c("r1", WM_PAGE_INDEX)}{n(0x1045f732)}'
        'done:movs r0,#0;pop {r4-r6,pc};'
    )

    root_ext = dict(
        page_offset=root_page_off, state_offset=state_off, fd_offset=FD_FIELD,
        allocation_size=end_off, codes=codes,
        cloud_page_offset=cloud_page_off, set_page_offset=set_page_off,
        film_page_offset=film_page_off, wm_page_offset=wm_page_off,
        active_settings=active_settings, set_targets_addr=set_targets_addr,
    )
    cloud_ext = dict(page_offset=cloud_page_off, state_offset=state_off, fd_offset=FD_FIELD, allocation_size=end_off)
    set_ext = dict(page_offset=set_page_off, state_offset=state_off, fd_offset=FD_FIELD, allocation_size=end_off,
                   rows=set_count)
    film_ext = dict(page_offset=film_page_off, state_offset=state_off, fd_offset=FD_FIELD, allocation_size=end_off)
    wm_ext = dict(page_offset=wm_page_off, state_offset=state_off, fd_offset=FD_FIELD, allocation_size=end_off)
    return root_ext, cloud_ext, set_ext, film_ext, wm_ext


def finish(plan, f, root_ext, root_ids, cloud_ids, set_ids, film_ids, wm_ids, by_key, group):
    root_ext['codes']['cam_open'] = root_ext['codes']['cam_open'].replace(
        'CAM_ROOT_IDS;', c('r1', plan.alloc(struct.pack(f'<{ROOT_ROWS}I', *root_ids))))
    root_ext['codes']['camsel_open'] = root_ext['codes']['camsel_open'].replace(
        'CAM_CLOUD_IDS;', c('r1', plan.alloc(struct.pack(f'<{CLOUD_ROWS}I', *cloud_ids))))
    set_count = len(root_ext['active_settings']) + 2
    root_ext['codes']['camset_open'] = root_ext['codes']['camset_open'].replace(
        'CAM_SET_IDS;', c('r1', plan.alloc(struct.pack(f'<{set_count}I', *set_ids))))
    root_ext['codes']['camfilm_open'] = root_ext['codes']['camfilm_open'].replace(
        'CAM_FILM_IDS;', c('r1', plan.alloc(struct.pack(f'<{FILM_ROWS}I', *film_ids))))
    root_ext['codes']['camwm_open'] = root_ext['codes']['camwm_open'].replace(
        'CAM_WM_IDS;', c('r1', plan.alloc(struct.pack(f'<{WM_ROWS}I', *wm_ids))))

    if root_ext['set_targets_addr']:
        target_words = []
        for key, _, _, open_fn in root_ext['active_settings']:
            if key == 'sound' and group and group.get('page_offset') is not None:
                target_words.extend((group['page_offset'], 0, SOUND_GROUP_INDEX))
            elif key in by_key and open_fn and open_fn in f:
                target_words.extend((by_key[key]['page_offset'], f[open_fn] | 1, by_key[key]['index']))
            else:
                target_words.extend((0, 0, 0))
        plan.put(root_ext['set_targets_addr'], struct.pack(f'<{len(target_words)}I', *target_words))

    for name, source in root_ext['codes'].items():
        plan.put(f[name], assemble(source, f[name], SIZES[name]))

    plan.features['camera_profile_control'] = dict(
        page_index=ROOT_PAGE_INDEX,
        cloud_page_index=CLOUD_PAGE_INDEX,
        settings_page_index=SETTINGS_PAGE_INDEX,
        film_page_index=FILM_PAGE_INDEX,
        wm_page_index=WM_PAGE_INDEX,
        page_offset=root_ext['page_offset'],
        cloud_page_offset=root_ext['cloud_page_offset'],
        settings_page_offset=root_ext['set_page_offset'],
        film_page_offset=root_ext['film_page_offset'],
        wm_page_offset=root_ext['wm_page_offset'],
        state_offset=root_ext['state_offset'],
        profiles_offset=root_ext['state_offset'] + CS_PROFILES_BYTE,
        custom_names_offset=root_ext['state_offset'] + CS_NAMES_BUF_BYTE,
        vignette_offset=root_ext['state_offset'] + CS_VIGNETTE_BYTE,
        leak_offset=root_ext['state_offset'] + CS_LEAK_BYTE,
        frame_offset=root_ext['state_offset'] + CS_FRAME_BYTE,
        wm_style_offset=root_ext['state_offset'] + CS_WM_STYLE_BYTE,
        ops_cell=hex(f['cam_ops_cell']),
        settings_file='Z30/WL-CAMS.CFG',
        names_file='Z30/CAM_NAMES.TXT',
        cloud_count=host.CLOUD_COUNT,
        film_count=host.FILM_COUNT,
        total_profiles=host.TOTAL_PROFILES,
        profiles=list(host.PROFILE_NAMES),
        settings_items=[item[0] for item in root_ext['active_settings']] + ['shutter_vol', 'reset_defaults'],
        text_slots=dict(root=ROOT_SLOT, title=ROOT_TITLE_SLOT, select_labels=list(SELECT_SCREEN_LABELS)),
        functions={k: hex(f[k] | 1) for k in SIZES},
        physical_verified=False,
    )
