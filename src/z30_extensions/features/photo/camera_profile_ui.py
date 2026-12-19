# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Virtual Film Camera v3 5-page menu (5 Custom + 6 Cloud NP3 + 7 Film Cameras).

Pages (zero extra dedicated slots beyond cam_root = 286):
  - ROOT     (994, 8 rows): Current (-> 995, live name + '*' if modified),
                            Camera Settings (-> 996),
                            Vignette (cycle OFF/Low/Mid/High),
                            Light Leak (cycle OFF/Subtle/Warm/Random),
                            White Frame (cycle OFF/Bar/Polaroid),
                            Logo Mark (ON/OFF),
                            Shutter Vol (cycle 100/150/200/25/50/75%),
                            Save to Custom (-> 997).
  - SELECT   (995, 18 rows scrolling, 8/screen): Custom 1..5, Cloud 1..6, Film 1..7.
  - SETTINGS (996, up to 10 rows scrolling, 8/screen): Quick jump hub to Photo LUT,
                            LUT strength, Cloud Color, Skin softening, Soft focus,
                            Halation, Film grain, Aspect ratio, Date stamp, Shutter sound.
  - SAVE     (997, 5 rows): Choose Custom 1..5 (live names) to save current settings.
  - WMPOS    (998, 8 rows): Choose watermark anchor position (4 corners + 4 edge midpoints).

Global refresh (cam_labels) ONLY writes cam_root (286); subpage labels are no-ops,
keeping check_refresh() strictly clean.
"""
import struct
from ...assembly import assemble, constant as c, invoke as n
from ...host import camera_profiles as host
from ...host import film_finish as ff_host
from ..menu.config_store import CACHE_CLEAN_INVALIDATE, CLOSE, FD_CLOSE, MEMSET, OPEN, READ, SET_PATH
from ..menu.layout import EMPTY_SLOT, ENABLED as SND_EN, MAX_ROWS, RESULT, SOUND_GROUP_INDEX, SUCCESS, VOLUME as SND_VOL, VOLUME_LEVELS
from ..menu.slots import BLOCKS, shared
from ..menu.ui import list_top

ROOT_PAGE_INDEX = 994
SELECT_PAGE_INDEX = 995
SETTINGS_PAGE_INDEX = 996
SAVE_PAGE_INDEX = 997
WMPOS_PAGE_INDEX = 998
VISIBLE = MAX_ROWS

ROOT_ROWS = 8
SELECT_ROWS = host.TOTAL_PROFILES      # 5 custom + 6 cloud + 7 film = 18
SAVE_ROWS = host.CUSTOM_COUNT          # 5
WMPOS_ROWS = host.WM_POS_COUNT         # 8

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
    ('sound', 'Shutter sound', ('快门声音', '快門聲音'), None),
)

_CHOICE = shared('choice6', 'cam')
_ROWS_BASE = BLOCKS['plut_rows'][0]
ROOT_SLOT = BLOCKS['cam_root'][0]
CURRENT_SLOT = EMPTY_SLOT

SELECT_TITLE_SLOT = _CHOICE[0]
SELECT_SCREEN_LABELS = (_CHOICE[0], *range(_ROWS_BASE, _ROWS_BASE + 7))
SELECT_SCREEN_MARKS = (*range(_ROWS_BASE + 7, _ROWS_BASE + 11), *_CHOICE[-4:])
SELECT_ROW_SLOTS = tuple(
    (SELECT_SCREEN_LABELS[i % VISIBLE], SELECT_SCREEN_MARKS[i % VISIBLE])
    for i in range(SELECT_ROWS)
)

# Root page (994): 8 rows fit one full screen sharing SELECT_SCREEN_*
ROOT_TITLE_SLOT = _CHOICE[0]
ROOT_LABEL_SLOTS = SELECT_SCREEN_LABELS
ROOT_MARK_SLOTS = SELECT_SCREEN_MARKS

# Settings hub page (996): scrolling list (up to 10 items, 8/screen)
SETTINGS_TITLE_SLOT = _CHOICE[0]
SETTINGS_LABEL_SLOTS = SELECT_SCREEN_LABELS
SETTINGS_MARK_SLOTS = SELECT_SCREEN_MARKS
SETTINGS_ROW_SLOTS = tuple(
    (SELECT_SCREEN_LABELS[i % VISIBLE], EMPTY_SLOT)
    for i in range(len(SETTINGS_CANDIDATES))
)

# Save-to-Custom picker page (997): 5 rows on choice6.
SAVE_TITLE_SLOT = _CHOICE[0]
SAVE_LABEL_SLOTS = _CHOICE[1:1 + SAVE_ROWS]
SAVE_MARK_SLOTS = _CHOICE[7:7 + SAVE_ROWS]

# Watermark Position picker page (998): 8 rows on one screen.
WMPOS_TITLE_SLOT = _CHOICE[0]
WMPOS_LABEL_SLOTS = SELECT_SCREEN_LABELS
WMPOS_MARK_SLOTS = SELECT_SCREEN_MARKS

MAGIC = host.MAGIC
MAGIC2 = host.MAGIC2
MAGIC3 = host.MAGIC3
FD_FIELD = 4
STATUS_FIELD = 16
APPLIED_FIELD = 20
WM_FIELD = 24
WM_W3_FIELD = 28
WM_POS_FIELD = 32
CUSTOM_WORDS_FIELD = 36     # 5 x (w1, w2) = 40 bytes (+36..+75)
NAMES_BUF_FIELD = 76        # char[11][20] = 220 bytes (+76..+295)
VIGNETTE_FIELD = 296        # word 74 (read by film_finish.c)
LEAK_FIELD = 300            # word 75 (read by film_finish.c)
FRAME_FIELD = 304           # word 76 (read by film_finish.c & cam_watermark.c)
IO_SCRATCH_FIELD = 308      # 1024 bytes DMA-safe buffer for CAM_NAMES.TXT (+308..+1331)
NAMES_MAX_BYTES = 1024
WM_VALID_BIT = host.WM_VALID_BIT
FF_VALID_BIT = host.FF_VALID_BIT
STATE_BYTES = IO_SCRATCH_FIELD + NAMES_MAX_BYTES
TITLE = 'Film Camera'

SIZES = dict(
    cam_get=96,
    cam_labels=160,
    cam_name_ptr=128,
    cam_load_names_file=320,
    cam_page_labels=1024,
    cam_open=160,
    cam_action=512,
    cam_restore=1024,
    cam_save_w3=256,
    cam_toggle_wm=256,
    cam_set_wm_pos=256,
    cam_apply=128,
    cam_capture=64,
    cam_check_mod=64,
    cam_parse_names=64,
    camsel_labels=16,
    camsel_rows=448,
    camsel_open=224,
    camsel_action=224,
    camset_labels=16,
    camset_rows=384,
    camset_open=192,
    camset_action=256,
    camsave_labels=16,
    camsave_page_labels=320,
    camsave_open=192,
    camsave_action=256,
    camwmpos_labels=16,
    camwmpos_page_labels=384,
    camwmpos_open=192,
    camwmpos_action=256,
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
SELECT = _PageMeta(
    SELECT_PAGE_INDEX, SELECT_ROWS, SELECT_TITLE_SLOT, SELECT_SCREEN_LABELS[0], SELECT_SCREEN_MARKS[0],
    EMPTY_SLOT, EMPTY_SLOT,
)
SETTINGS = _PageMeta(
    SETTINGS_PAGE_INDEX, len(SETTINGS_CANDIDATES), SETTINGS_TITLE_SLOT,
    SETTINGS_LABEL_SLOTS[0], EMPTY_SLOT, EMPTY_SLOT, EMPTY_SLOT, wide_values=True,
)
SAVE = _PageMeta(
    SAVE_PAGE_INDEX, SAVE_ROWS, SAVE_TITLE_SLOT, SAVE_LABEL_SLOTS[0], SAVE_MARK_SLOTS[0],
    EMPTY_SLOT, EMPTY_SLOT, label_slots=SAVE_LABEL_SLOTS, mark_slots=SAVE_MARK_SLOTS,
)
WMPOS = _PageMeta(
    WMPOS_PAGE_INDEX, WMPOS_ROWS, WMPOS_TITLE_SLOT, WMPOS_LABEL_SLOTS[0], WMPOS_MARK_SLOTS[0],
    EMPTY_SLOT, EMPTY_SLOT, label_slots=WMPOS_LABEL_SLOTS, mark_slots=WMPOS_MARK_SLOTS,
)


def prepare(plan, f, resources, allocation_size, available_settings):
    """Prepare ROOT (994), SELECT (995), SETTINGS (996), SAVE (997), and WMPOS (998)."""
    for name, size in SIZES.items():
        f[name] = plan.alloc(bytes(size))

    root_page_off = allocation_size
    state_off = allocation_size + 44
    sel_page_off = state_off + STATE_BYTES
    set_page_off = sel_page_off + 48
    save_page_off = set_page_off + 48
    wmpos_page_off = save_page_off + 48
    end_off = wmpos_page_off + 48

    ops_cell = plan.alloc(bytes(16))
    f['cam_ops_cell'] = ops_cell

    title = resources.alloc(TITLE, ('虚拟胶片相机', '虛擬膠片相機'))
    sel_title = resources.alloc('Select Camera', ('选择相机', '選擇相機'))
    set_title = resources.alloc('Camera Settings', ('相机参数', '相機參數'))
    wmpos_title = resources.alloc('Logo Position', ('水印位置', '水印位置'))
    save_title = resources.alloc('Save to Custom', ('保存到自定义', '儲存到自訂'))
    s_empty = resources.alloc('')
    s_mark = resources.alloc('*')
    s_none = resources.alloc('None', ('未选择', '未選擇'))
    s_on = resources.alloc('ON', ('开启', '開啟'))
    s_off = resources.alloc('OFF', ('关闭', '關閉'))

    root_label_ptrs = [
        resources.alloc('Camera', ('当前相机', '目前相機')),
        set_title,
        resources.alloc('Vignette', ('光学暗角', '光學暗角')),
        resources.alloc('Light Leak', ('胶片烧边', '膠片燒邊')),
        resources.alloc('White Frame', ('白边相框', '白邊相框')),
        resources.alloc('Logo Mark', ('品牌水印', '品牌水印')),
        resources.alloc('Shutter Vol', ('快门音量', '快門音量')),
        save_title,
    ]
    root_labels = plan.alloc(struct.pack(f'<{ROOT_ROWS}I', *root_label_ptrs))
    root_slot_tbl = plan.alloc(struct.pack(f'<{2 * ROOT_ROWS}H', *ROOT_LABEL_SLOTS, *ROOT_MARK_SLOTS))

    has_sound = ('rescale' in f and 'save_settings' in f)
    vol_labels = plan.alloc(struct.pack(
        f'<{len(VOLUME_LEVELS)}I',
        *(resources.alloc(f'{lvl}%') for lvl in VOLUME_LEVELS),
    ))

    vig_labels = plan.alloc(struct.pack('<4I', *(resources.alloc(en, (zh, zh)) for en, zh in zip(ff_host.VIGNETTE_NAMES, ff_host.VIGNETTE_ZH))))
    leak_labels = plan.alloc(struct.pack('<4I', *(resources.alloc(en, (zh, zh)) for en, zh in zip(ff_host.LEAK_NAMES, ff_host.LEAK_ZH))))
    frame_labels = plan.alloc(struct.pack('<3I', *(resources.alloc(en, (zh, zh)) for en, zh in zip(ff_host.FRAME_NAMES, ff_host.FRAME_ZH))))

    wmpos_label_ptrs = [resources.alloc(en, zh) for en, zh in host.WM_POS_LABELS]
    wmpos_labels = plan.alloc(struct.pack(f'<{WMPOS_ROWS}I', *wmpos_label_ptrs))
    wmpos_slot_tbl = plan.alloc(struct.pack(f'<{2 * WMPOS_ROWS}H', *WMPOS_LABEL_SLOTS, *WMPOS_MARK_SLOTS))

    # Default ASCII names blob for the 11 renamable slots (5 Custom + 6 Cloud)
    def_renamable = bytearray()
    for nm in host.PROFILE_NAMES[:host.RENAMABLE_COUNT]:
        b = nm.encode('ascii')[:host.CUSTOM_NAME_MAX_LEN]
        def_renamable.extend(b + bytes(host.CUSTOM_NAME_STRIDE - len(b)))
    def_renamable_addr = plan.alloc(bytes(def_renamable))

    # Static ASCII names for the 7 Virtual Film Camera presets (IDs 11..17).
    film_name_ptrs = [plan.alloc(p.name.encode('ascii') + b'\0') for p in host.FILM_PROFILES]
    film_name_table = plan.alloc(struct.pack(f'<{len(film_name_ptrs)}I', *film_name_ptrs))

    names_primary_path = plan.alloc(host.NAMES_CAMERA_PATH.encode('ascii') + b'\0')
    names_fallback_path = plan.alloc(host.NAMES_FALLBACK_PATH.encode('ascii') + b'\0')

    empty_ascii = plan.alloc(b'\0')
    mark_ascii = plan.alloc(b'*\0')
    sel_slots_tbl = plan.alloc(struct.pack(f'<{2 * VISIBLE}H', *SELECT_SCREEN_LABELS, *SELECT_SCREEN_MARKS))

    # Packed defaults for Custom 1..5
    def_custom_words = []
    for p in host.DEFAULT_CUSTOMS:
        def_custom_words.extend(host.pack_profile_words(p))
    def_custom_addr = plan.alloc(struct.pack(f'<{len(def_custom_words)}I', *def_custom_words))

    # Packed (w1, w2) words for built-in presets (IDs 5..17) so legacy v3 records without FF_VALID_BIT restore vig/leak/frame.
    builtin_words = []
    for p in host.BUILTIN_PROFILES:
        builtin_words.extend(host.pack_profile_words(p))
    builtin_ff_addr = plan.alloc(struct.pack(f'<{len(builtin_words)}I', *builtin_words))

    active_settings = [item for item in SETTINGS_CANDIDATES if item[0] in available_settings]
    if not active_settings:
        active_settings = [('__none__', 'No modules', ('无可用参数', '無可用參數'), None)]
    set_count = len(active_settings)
    set_label_ptrs = [resources.alloc(en, zh) for _, en, zh, _ in active_settings]
    set_labels = plan.alloc(struct.pack(f'<{set_count}I', *set_label_ptrs))
    set_targets_addr = plan.alloc(bytes(set_count * 12))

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
    codes['camset_labels'] = 'movs r0,#0;bx lr;'
    codes['camsave_labels'] = 'movs r0,#0;bx lr;'
    codes['camwmpos_labels'] = 'movs r0,#0;bx lr;'

    # cam_name_ptr(r0=profile_id): 0..10 read live from NAMES_BUF; 11..17 static Film Camera names.
    codes['cam_name_ptr'] = (
        f'push {{r4,lr}};mov r4,r0;cmp r4,#{host.RENAMABLE_COUNT};bhs preset;'
        f'{call("cam_get")}cmp r0,#0;beq fallback;'
        f'add r0,r0,#{NAMES_BUF_FIELD};movs r1,#{host.CUSTOM_NAME_STRIDE};mla r0,r4,r1,r0;pop {{r4,pc}};'
        f'preset:subs r4,#{host.FILM_START};cmp r4,#{host.FILM_COUNT};bhs fallback;'
        f'{c("r0", film_name_table)}ldr r0,[r0,r4,lsl #2];pop {{r4,pc}};'
        f'fallback:{c("r0", empty_ascii)}pop {{r4,pc}};'
    )

    codes['cam_load_names_file'] = f'''
        push {{r4-r7,lr}};sub sp,#64;mov r4,r0;mov r5,r1;
        mov r0,sp;movs r1,#48;{n(MEMSET)}
        mvn r0,#0;str r0,[sp,#8];mov r0,sp;mov r1,r4;{n(SET_PATH)}
        mov r0,sp;movs r1,#0;movs r2,#0;{n(OPEN)}
        {c('r1', SUCCESS)}cmp r0,r1;bne nf_open_fail;
        mov r0,r5;{c('r1', NAMES_MAX_BYTES)}{n(CACHE_CLEAN_INVALIDATE)}
        movs r6,#0;
        nf_loop:{c('r2', NAMES_MAX_BYTES)}subs r2,r2,r6;beq nf_close;
        movs r0,#0;str r0,[sp,#48];
        mov r0,sp;add r1,r5,r6;add r3,sp,#48;{n(READ)}
        {c('r1', SUCCESS)}cmp r0,r1;bne nf_close_fail;
        ldr r0,[sp,#48];cmp r0,#0;beq nf_close;
        add r6,r6,r0;b nf_loop;
        nf_close:mov r0,sp;{n(CLOSE)}
        mov r0,r5;{c('r1', NAMES_MAX_BYTES)}{n(CACHE_CLEAN_INVALIDATE)}
        mov r0,r6;b nf_out;
        nf_close_fail:mov r0,sp;{n(CLOSE)}movs r0,#0;b nf_out;
        nf_open_fail:ldr r0,[sp,#8];cmp r0,#0;blt nf_zero;{n(FD_CLOSE)}
        nf_zero:movs r0,#0;
        nf_out:add sp,#64;pop {{r4-r7,pc}};
    '''

    codes['cam_apply'] = (
        f'push {{r4-r5,lr}};{c("r2", ops_cell)}ldr r2,[r2,#0];cmp r2,#0;beq fail;'
        f'blx r2;mov r4,r0;cmp r4,#1;bne ca_ret;'
        f'{call("get")}cmp r0,#0;beq ca_ret;'
        f'ldr r1,[r0,#{SND_EN}];cmp r1,#1;bne ca_ret;'
        f'{c("r0", 0x57B)}{n(0x10465984)}cmp r0,#1;beq ca_ret;'
        f'{c("r0", 0x57B)}movs r1,#1;{n(0x10465990)}'
        'ca_ret:mov r0,r4;pop {r4-r5,pc};fail:movs r0,#3;pop {r4-r5,pc};'
    )
    codes['cam_capture'] = (
        f'push {{r4,lr}};{c("r2", ops_cell)}ldr r2,[r2,#4];cmp r2,#0;beq fail;'
        'blx r2;pop {r4,pc};fail:movs r0,#3;pop {r4,pc};'
    )
    codes['cam_check_mod'] = (
        f'push {{r4,lr}};{c("r2", ops_cell)}ldr r2,[r2,#8];cmp r2,#0;beq zero;'
        'blx r2;pop {r4,pc};zero:movs r0,#0;pop {r4,pc};'
    )
    codes['cam_parse_names'] = (
        f'push {{r4,lr}};{c("r2", ops_cell)}ldr r2,[r2,#12];cmp r2,#0;beq zero;'
        'blx r2;pop {r4,pc};zero:movs r0,#0;pop {r4,pc};'
    )

    # Restore defaults for 5 customs + 11 renamable names, read WCP1..3 (migrating v1/v2), sync vig/leak/frame, load CAM_NAMES.TXT.
    codes['cam_restore'] = (
        f'push {{r4-r7,lr}};sub sp,#16;{call("cam_get")}mov r4,r0;cmp r4,#0;beq done;'
        # Init Custom 1..5 defaults
        f'{c("r1", def_custom_addr)}add r2,r4,#{CUSTOM_WORDS_FIELD};movs r5,#{host.CUSTOM_COUNT * 2};'
        'cp_def:ldr r0,[r1],#4;str r0,[r2],#4;subs r5,#1;bne cp_def;'
        # Init 11 renamable default names
        f'{c("r1", def_renamable_addr)}add r2,r4,#{NAMES_BUF_FIELD};movs r5,#{(host.RENAMABLE_COUNT * host.CUSTOM_NAME_STRIDE) // 4};'
        'cp_nm:ldr r0,[r1],#4;str r0,[r2],#4;subs r5,#1;bne cp_nm;'
        # Clear vig/leak/frame defaults
        f'movs r0,#0;str r0,[r4,#{VIGNETTE_FIELD}];str r0,[r4,#{LEAK_FIELD}];str r0,[r4,#{FRAME_FIELD}];'
        # Read WCP1
        f'{c("r0", MAGIC)}mov r1,sp;{call("cfg_read")}cmp r0,#1;bne none;'
        'ldr r1,[sp];ubfx r2,r1,#16,#8;cmp r2,#3;bhi none;'
        'cmp r2,#3;blo mig_old;'
        f'and r3,r1,#0xFF;cmp r3,#{host.TOTAL_PROFILES};blo keep_id;cmp r3,#0xFF;bne none;'
        'keep_id:str r1,[r4];'
        f'ldr r1,[sp,#4];str r1,[r4,#{CUSTOM_WORDS_FIELD}];'
        f'ldr r1,[sp,#8];str r1,[r4,#{CUSTOM_WORDS_FIELD + 4}];'
        'b load_wm;'
        # Legacy v1/v2 migration: keep Custom 1 words and watermark config, reset active_id to NONE.
        f'mig_old:{c("r1", (host.SCHEMA_VERSION << 16) | host.PROFILE_NONE)}str r1,[r4];'
        f'ldr r1,[sp,#4];str r1,[r4,#{CUSTOM_WORDS_FIELD}];'
        f'ldr r1,[sp,#8];str r1,[r4,#{CUSTOM_WORDS_FIELD + 4}];'
        f'load_wm:ldr r1,[sp,#12];tst r1,#{WM_VALID_BIT};bne wm_saved;'
        f'movs r1,#{WM_VALID_BIT | 1};wm_saved:str r1,[r4,#{WM_W3_FIELD}];'
        f'and r2,r1,#1;str r2,[r4,#{WM_FIELD}];'
        f'ubfx r2,r1,#{host.WM_POS_SHIFT},#4;cmp r2,#{host.WM_POS_COUNT};it hs;movhs r2,#0;'
        f'str r2,[r4,#{WM_POS_FIELD}];'
        # Read WCP2 (Custom 2 & 3)
        f'{c("r0", MAGIC2)}mov r1,sp;{call("cfg_read")}cmp r0,#1;bne try_c3;'
        f'ldr r1,[sp];str r1,[r4,#{CUSTOM_WORDS_FIELD + 8}];'
        f'ldr r1,[sp,#4];str r1,[r4,#{CUSTOM_WORDS_FIELD + 12}];'
        f'ldr r1,[sp,#8];str r1,[r4,#{CUSTOM_WORDS_FIELD + 16}];'
        f'ldr r1,[sp,#12];str r1,[r4,#{CUSTOM_WORDS_FIELD + 20}];'
        # Read WCP3 (Custom 4 & 5)
        f'try_c3:{c("r0", MAGIC3)}mov r1,sp;{call("cfg_read")}cmp r0,#1;bne sync_ff;'
        f'ldr r1,[sp];str r1,[r4,#{CUSTOM_WORDS_FIELD + 24}];'
        f'ldr r1,[sp,#4];str r1,[r4,#{CUSTOM_WORDS_FIELD + 28}];'
        f'ldr r1,[sp,#8];str r1,[r4,#{CUSTOM_WORDS_FIELD + 32}];'
        f'ldr r1,[sp,#12];str r1,[r4,#{CUSTOM_WORDS_FIELD + 36}];'
        # Sync Film Finish RAM words (vig, leak, frame):
        # Prefer explicit FF_VALID_BIT in WCP1.w3 (preserves user tweaks and built-in presets on reboot).
        # Otherwise fallback to active profile words (Custom 0..4 or built-in 5..17).
        f'sync_ff:ldr r1,[r4,#{WM_W3_FIELD}];tst r1,#{FF_VALID_BIT};beq sync_ff_prof;'
        f'ubfx r0,r1,#{host.FF_VIG_SHIFT},#2;str r0,[r4,#{VIGNETTE_FIELD}];'
        f'ubfx r0,r1,#{host.FF_LEAK_SHIFT},#2;str r0,[r4,#{LEAK_FIELD}];'
        f'ubfx r0,r1,#{host.FF_FRAME_SHIFT},#2;cmp r0,#2;it hi;movhi r0,#0;str r0,[r4,#{FRAME_FIELD}];'
        'b load_names;'
        'sync_ff_prof:ldr r1,[r4];and r2,r1,#0xFF;cmp r2,#5;bhs sync_ff_bi;'
        f'add r3,r4,#{CUSTOM_WORDS_FIELD};add r3,r3,r2,lsl #3;b sync_ff_ld;'
        f'sync_ff_bi:cmp r2,#{host.TOTAL_PROFILES};bhs load_names;subs r2,r2,#5;'
        f'{c("r3", builtin_ff_addr)}add r3,r3,r2,lsl #3;'
        'sync_ff_ld:ldr r5,[r3];ldr r6,[r3,#4];'
        f'ubfx r0,r5,#29,#2;str r0,[r4,#{VIGNETTE_FIELD}];'
        f'ubfx r0,r6,#13,#2;str r0,[r4,#{LEAK_FIELD}];'
        f'ubfx r0,r6,#15,#2;cmp r0,#2;it hi;movhi r0,#0;str r0,[r4,#{FRAME_FIELD}];'
        'b load_names;'
        f'none:{c("r1", (host.SCHEMA_VERSION << 16) | host.PROFILE_NONE)}str r1,[r4];'
        f'movs r1,#1;str r1,[r4,#{WM_FIELD}];movs r1,#0;str r1,[r4,#{WM_POS_FIELD}];'
        f'movs r1,#{WM_VALID_BIT | 1};str r1,[r4,#{WM_W3_FIELD}];'
        # Load Z30/CAM_NAMES.TXT (fallback A:\CAM_NAMES.TXT)
        f'load_names:{c("r0", names_primary_path)}add r5,r4,#{IO_SCRATCH_FIELD};mov r1,r5;'
        f'{call("cam_load_names_file")}mov r6,r0;cmp r6,#0;bgt parse_it;'
        f'{c("r0", names_fallback_path)}mov r1,r5;{call("cam_load_names_file")}mov r6,r0;'
        f'parse_it:mov r0,r5;mov r1,r6;{call("cam_parse_names")}'
        'done:movs r0,#0;add sp,#16;pop {r4-r7,pc};'
    )

    # Pack current (wm_en, wm_pos, vig, leak, frame) into WCP1.w3 and save via cfg_write; returns 1 on success.
    codes['cam_save_w3'] = (
        f'push {{r4-r6,lr}};sub sp,#16;{call("cam_get")}mov r4,r0;cmp r4,#0;beq sw_fail;'
        f'ldr r5,[r4,#{WM_W3_FIELD}];'
        f'ldr r0,[r4,#{WM_FIELD}];and r0,r0,#1;orr r1,r0,#{WM_VALID_BIT | FF_VALID_BIT};'
        f'ldr r0,[r4,#{WM_POS_FIELD}];and r0,r0,#0xF;orr r1,r1,r0,lsl #{host.WM_POS_SHIFT};'
        f'ldr r0,[r4,#{VIGNETTE_FIELD}];and r0,r0,#3;orr r1,r1,r0,lsl #{host.FF_VIG_SHIFT};'
        f'ldr r0,[r4,#{LEAK_FIELD}];and r0,r0,#3;orr r1,r1,r0,lsl #{host.FF_LEAK_SHIFT};'
        f'ldr r0,[r4,#{FRAME_FIELD}];and r0,r0,#3;orr r1,r1,r0,lsl #{host.FF_FRAME_SHIFT};'
        f'str r1,[r4,#{WM_W3_FIELD}];dmb ish;'
        f'ldr r2,[r4];str r2,[sp];ldr r2,[r4,#{CUSTOM_WORDS_FIELD}];str r2,[sp,#4];'
        f'ldr r2,[r4,#{CUSTOM_WORDS_FIELD + 4}];str r2,[sp,#8];str r1,[sp,#12];'
        f'{c("r0", MAGIC)}mov r1,sp;{call("cfg_write")}cmp r0,#1;beq sw_ok;'
        f'str r5,[r4,#{WM_W3_FIELD}];dmb ish;'
        'sw_fail:movs r0,#0;add sp,#16;pop {r4-r6,pc};'
        'sw_ok:movs r0,#1;add sp,#16;pop {r4-r6,pc};'
    )

    codes['cam_toggle_wm'] = (
        f'push {{r4-r5,lr}};{call("cam_get")}mov r4,r0;cmp r4,#0;beq tw_fail;'
        f'ldr r5,[r4,#{WM_FIELD}];eor r0,r5,#1;and r0,r0,#1;str r0,[r4,#{WM_FIELD}];dmb ish;'
        f'{call("cam_save_w3")}cmp r0,#1;beq tw_ok;'
        f'str r5,[r4,#{WM_FIELD}];dmb ish;'
        'tw_fail:movs r0,#0;pop {r4-r5,pc};'
        'tw_ok:movs r0,#1;pop {r4-r5,pc};'
    )

    codes['cam_set_wm_pos'] = (
        f'push {{r4-r6,lr}};mov r6,r0;cmp r6,#{host.WM_POS_COUNT};bhs sp_fail;'
        f'{call("cam_get")}mov r4,r0;cmp r4,#0;beq sp_fail;'
        f'ldr r5,[r4,#{WM_POS_FIELD}];str r6,[r4,#{WM_POS_FIELD}];dmb ish;'
        f'{call("cam_save_w3")}cmp r0,#1;beq sp_ok;'
        f'str r5,[r4,#{WM_POS_FIELD}];dmb ish;'
        'sp_fail:movs r0,#0;pop {r4-r6,pc};'
        'sp_ok:movs r0,#1;pop {r4-r6,pc};'
    )

    # Root page draw (994): 8 rows using SELECT_SCREEN_LABELS/MARKS via root_slot_tbl.
    codes['cam_page_labels'] = (
        f'push {{r4-r8,lr}};sub sp,#32;{c("r0", title)}{c("r1", ROOT_TITLE_SLOT)}movs r2,#0;{call("text")}'
        f'movs r5,#0;{c("r8", root_slot_tbl)}'
        f'lbl_loop:{c("r0", root_labels)}ldr r0,[r0,r5,lsl #2];ldrh r1,[r8,r5,lsl #1];movs r2,#0;{call("text")}'
        f'adds r5,#1;cmp r5,#{ROOT_ROWS};blo lbl_loop;'
        'movs r5,#0;'
        f'clr_loop:{c("r0", s_empty)}adds r1,r5,#{ROOT_ROWS};ldrh r1,[r8,r1,lsl #1];movs r2,#0;{call("text")}'
        f'adds r5,#1;cmp r5,#{ROOT_ROWS};blo clr_loop;'
        f'{call("cam_get")}mov r7,r0;cmp r7,#0;beq show_none;'
        # Row 2: Vignette
        f'ldr r1,[r7,#{VIGNETTE_FIELD}];and r1,r1,#3;{c("r0", vig_labels)}ldr r0,[r0,r1,lsl #2];'
        f'ldrh r1,[r8,#{(ROOT_ROWS + 2) * 2}];movs r2,#0;{call("text")}'
        # Row 3: Light Leak
        f'ldr r1,[r7,#{LEAK_FIELD}];and r1,r1,#3;{c("r0", leak_labels)}ldr r0,[r0,r1,lsl #2];'
        f'ldrh r1,[r8,#{(ROOT_ROWS + 3) * 2}];movs r2,#0;{call("text")}'
        # Row 4: White Frame
        f'ldr r1,[r7,#{FRAME_FIELD}];cmp r1,#2;it hi;movhi r1,#0;{c("r0", frame_labels)}ldr r0,[r0,r1,lsl #2];'
        f'ldrh r1,[r8,#{(ROOT_ROWS + 4) * 2}];movs r2,#0;{call("text")}'
        # Row 5: Logo Mark ON/OFF
        f'ldr r1,[r7,#{WM_FIELD}];cmp r1,#0;{c("r0", s_on)}bne put_wm;{c("r0", s_off)}'
        f'put_wm:ldrh r1,[r8,#{(ROOT_ROWS + 5) * 2}];movs r2,#0;{call("text")}'
        # Row 6: Shutter Volume (replaces Logo Position)
        + (
            f'{call("get")}movs r1,#0;cmp r0,#0;beq put_vol;'
            f'ldr r1,[r0,#{SND_VOL}];cmp r1,#{len(VOLUME_LEVELS) - 1};it hi;movhi r1,#0;'
            f'put_vol:{c("r0", vol_labels)}ldr r0,[r0,r1,lsl #2];ldrh r1,[r8,#{(ROOT_ROWS + 6) * 2}];movs r2,#0;{call("text")}'
            if has_sound else
            f'{c("r0", s_off)}ldrh r1,[r8,#{(ROOT_ROWS + 6) * 2}];movs r2,#0;{call("text")}'
        )
        # Row 0: Current camera name (+ ' *' if modified)
        + f'ldr r1,[r7];and r4,r1,#0xFF;cmp r4,#{SELECT_ROWS};bhs show_none;'
        f'{call("cam_check_mod")}mov r6,r0;'
        f'mov r0,r4;{call("cam_name_ptr")}mov r1,r0;mov r2,sp;movs r3,#0;'
        'cp:ldrb r0,[r1,r3];cmp r0,#0;beq cp_end;strb r0,[r2,r3];adds r3,#1;cmp r3,#21;blo cp;'
        'cp_end:cmp r6,#0;beq term;movs r0,#32;strb r0,[r2,r3];adds r3,#1;movs r0,#42;strb r0,[r2,r3];adds r3,#1;'
        'term:movs r0,#0;strb r0,[r2,r3];'
        f'mov r0,sp;ldrh r1,[r8,#{ROOT_ROWS * 2}];movs r2,#0;{call("text_ascii")}b done;'
        f'show_none:{c("r0", s_none)}ldrh r1,[r8,#{ROOT_ROWS * 2}];movs r2,#0;{call("text")}'
        'done:movs r0,#0;add sp,#32;pop {r4-r8,pc};'
    )

    codes['cam_open'] = (
        f'push {{r4,lr}};{call("ensure")}cmp r0,#0;beq done;{list_top(root_page_off)}'
        f'{call("cam_page_labels")}movs r0,#2;{c("r1", ROOT_PAGE_INDEX)}{n(0x1045f732)}'
        f'{call("get")}{c("r1", root_page_off)}add r0,r0,r1;'
        'CAM_ROOT_IDS;ldr r1,[r1];'
        f'{n(0x1045d54c)}done:movs r0,#0;pop {{r4,pc}};'
    )

    codes['cam_action'] = (
        'push {r4-r6,lr};mov r4,r0;'
        f'ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{ROOT_ROWS};bhs done;'
        'cmp r5,#0;beq open_sel;cmp r5,#1;beq open_set;'
        'cmp r5,#2;beq cyc_vig;cmp r5,#3;beq cyc_leak;cmp r5,#4;beq cyc_frame;'
        'cmp r5,#5;beq do_wm;cmp r5,#6;beq cyc_vol;'
        f'{call("camsave_open")}b done;'
        f'cyc_vig:{call("cam_get")}cmp r0,#0;beq done;mov r6,r0;ldr r5,[r6,#{VIGNETTE_FIELD}];'
        f'adds r1,r5,#1;and r1,r1,#3;str r1,[r6,#{VIGNETTE_FIELD}];dmb ish;'
        f'{call("cam_save_w3")}cmp r0,#1;beq refresh;str r5,[r6,#{VIGNETTE_FIELD}];dmb ish;b err_pop;'
        f'cyc_leak:{call("cam_get")}cmp r0,#0;beq done;mov r6,r0;ldr r5,[r6,#{LEAK_FIELD}];'
        f'adds r1,r5,#1;and r1,r1,#3;str r1,[r6,#{LEAK_FIELD}];dmb ish;'
        f'{call("cam_save_w3")}cmp r0,#1;beq refresh;str r5,[r6,#{LEAK_FIELD}];dmb ish;b err_pop;'
        f'cyc_frame:{call("cam_get")}cmp r0,#0;beq done;mov r6,r0;ldr r5,[r6,#{FRAME_FIELD}];'
        f'adds r1,r5,#1;cmp r1,#3;it hs;movhs r1,#0;str r1,[r6,#{FRAME_FIELD}];dmb ish;'
        f'{call("cam_save_w3")}cmp r0,#1;beq refresh;str r5,[r6,#{FRAME_FIELD}];dmb ish;b err_pop;'
        f'do_wm:{call("cam_toggle_wm")}cmp r0,#1;beq refresh;'
        f'err_pop:{call("get")}cmp r0,#0;beq popup;movs r1,#8;str r1,[r0,#{RESULT}];'
        f'popup:mov r0,r4;{call("show_error")}b done;'
        f'refresh:{call("cam_page_labels")}movs r0,#2;{c("r1", ROOT_PAGE_INDEX)}{n(0x1045f732)}b done;'
        f'open_sel:{call("camsel_open")}b done;'
        f'open_set:{call("camset_open")}b done;'
        + (
            f'cyc_vol:{call("get")}cmp r0,#0;beq done;mov r6,r0;ldr r5,[r6,#{SND_VOL}];'
            f'cmp r5,#{len(VOLUME_LEVELS) - 1};it hi;movhi r5,#0;'
            f'adds r1,r5,#1;cmp r1,#{len(VOLUME_LEVELS) - 1};it hi;movhi r1,#0;'
            f'str r1,[r6,#{SND_VOL}];movs r0,#0;str r0,[r6,#{RESULT}];'
            f'{call("rescale")}cmp r0,#1;beq cv_save;'
            f'str r5,[r6,#{SND_VOL}];b popup;'
            f'cv_save:{call("save_settings")}cmp r0,#1;beq refresh;b popup;'
            if has_sound else
            'cyc_vol:b done;'
        )
        + 'done:movs r0,#0;pop {r4-r6,pc};'
    )

    codes['camsel_rows'] = (
        'push {r4-r11,lr};mov r5,r0;'
        f'{c("r0", sel_title)}{c("r1", SELECT_TITLE_SLOT)}movs r2,#0;{call("text")}'
        f'{call("cam_get")}movs r4,#{host.PROFILE_NONE};cmp r0,#0;beq ready;'
        'ldr r1,[r0];and r4,r1,#0xFF;'
        f'ready:ldrh r9,[r5,#24];movs r7,#0;{c("r11", sel_slots_tbl)}'
        f'row:add r10,r9,r7;cmp r10,#{SELECT_ROWS};bhs blank;'
        f'mov r0,r10;{call("cam_name_ptr")}'
        f'and r1,r10,#{VISIBLE - 1};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text_ascii")}'
        f'{c("r0", empty_ascii)}cmp r10,r4;bne put_mark;{c("r0", mark_ascii)}'
        f'put_mark:and r1,r10,#{VISIBLE - 1};adds r1,#{VISIBLE};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text_ascii")}b next_row;'
        f'blank:{c("r0", empty_ascii)}add r1,r9,r7;and r1,r1,#{VISIBLE - 1};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text_ascii")}'
        f'{c("r0", empty_ascii)}add r1,r9,r7;and r1,r1,#{VISIBLE - 1};adds r1,#{VISIBLE};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text_ascii")}'
        f'next_row:adds r7,#1;cmp r7,#{VISIBLE};blo row;'
        'movs r0,#0;pop {r4-r11,pc};'
    )

    codes['camsel_open'] = (
        f'push {{r4-r6,lr}};{call("ensure")}cmp r0,#0;beq done;'
        f'{c("r5", sel_page_off)}add r5,r0,r5;'
        f'{call("cam_get")}movs r4,#0;cmp r0,#0;beq pos;'
        f'ldr r1,[r0];and r1,r1,#0xFF;cmp r1,#{SELECT_ROWS};it lo;movlo r4,r1;'
        f'pos:bic r0,r4,#{VISIBLE - 1};strh r0,[r5,#24];subs r1,r4,r0;strh r1,[r5,#22];'
        f'mov r0,r5;{call("camsel_rows")}'
        f'movs r0,#2;{c("r1", SELECT_PAGE_INDEX)}{n(0x1045f732)}'
        f'mov r0,r5;CAM_SEL_IDS;ldr r1,[r1,r4,lsl #2];{n(0x1045d54c)}'
        'done:movs r0,#0;pop {r4-r6,pc};'
    )

    codes['camsel_action'] = (
        'push {r4-r6,lr};mov r4,r0;'
        f'ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{SELECT_ROWS};bhs done;'
        f'mov r0,r5;movs r1,#0;{call("cam_apply")}'
        'cmp r0,#1;beq ok;cmp r0,#2;beq ok;'
        f'mov r6,r0;{call("get")}cmp r0,#0;beq popup;'
        f'movs r1,#8;cmp r6,#4;it eq;moveq r1,#5;str r1,[r0,#{RESULT}];'
        f'popup:mov r0,r4;{call("show_error")}b done;'
        f'ok:mov r0,r4;{call("page_return")}'
        'done:movs r0,#0;pop {r4-r6,pc};'
    )

    # Scrolling settings hub page (996): up to 10 modules, 8 visible per screen.
    codes['camset_rows'] = (
        'push {r4-r11,lr};mov r5,r0;'
        f'{c("r0", set_title)}{c("r1", SETTINGS_TITLE_SLOT)}movs r2,#0;{call("text")}'
        f'ldrh r9,[r5,#24];movs r7,#0;{c("r11", sel_slots_tbl)}'
        f'srow:add r10,r9,r7;cmp r10,#{set_count};bhs sblank;'
        f'{c("r0", set_labels)}ldr r0,[r0,r10,lsl #2];'
        f'and r1,r10,#{VISIBLE - 1};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text")}'
        f'{c("r0", s_empty)}and r1,r10,#{VISIBLE - 1};adds r1,#{VISIBLE};ldrh r1,[r11,r1,lsl #1];movs r2,#0;{call("text")}b snext;'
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
        f'{call("get")}cmp r0,#0;beq done;mov r6,r0;'
        f'add r0,r5,r5,lsl #1;{c("r1", set_targets_addr)}add r7,r1,r0,lsl #2;'
        'ldr r1,[r7,#0];cmp r1,#0;beq done;'
        'add r2,r6,r1;str r4,[r2,#4];'
        'ldr r3,[r7,#4];cmp r3,#0;beq open_raw;'
        'blx r3;b done;'
        'open_raw:movs r0,#0;strh r0,[r2,#22];strh r0,[r2,#24];'
        f'movs r0,#2;ldr r1,[r7,#8];{n(0x1045f732)}'
        'done:movs r0,#0;pop {r4-r7,pc};'
    )

    codes['camsave_page_labels'] = (
        f'push {{r4-r6,lr}};{c("r0", save_title)}{c("r1", SAVE_TITLE_SLOT)}movs r2,#0;{call("text")}'
        f'{call("cam_get")}movs r4,#{host.PROFILE_NONE};cmp r0,#0;beq sv_loop_init;'
        'ldr r1,[r0];and r4,r1,#0xFF;'
        'sv_loop_init:movs r5,#0;'
        f'sv_loop:mov r0,r5;{call("cam_name_ptr")}'
        f'{c("r1", SAVE_LABEL_SLOTS[0])}add r1,r1,r5;movs r2,#0;{call("text_ascii")}'
        f'{c("r0", empty_ascii)}cmp r5,r4;bne sv_put;{c("r0", mark_ascii)}'
        f'sv_put:{c("r1", SAVE_MARK_SLOTS[0])}add r1,r1,r5;movs r2,#0;{call("text_ascii")}'
        f'adds r5,#1;cmp r5,#{SAVE_ROWS};blo sv_loop;'
        'movs r0,#0;pop {r4-r6,pc};'
    )

    codes['camsave_open'] = (
        f'push {{r4-r5,lr}};{call("ensure")}cmp r0,#0;beq done;{list_top(save_page_off)}'
        f'{call("camsave_page_labels")}movs r0,#2;{c("r1", SAVE_PAGE_INDEX)}{n(0x1045f732)}'
        f'{call("get")}{c("r1", save_page_off)}add r0,r0,r1;'
        'CAM_SAVE_IDS;ldr r1,[r1];'
        f'{n(0x1045d54c)}done:movs r0,#0;pop {{r4-r5,pc}};'
    )

    codes['camsave_action'] = (
        'push {r4-r6,lr};mov r4,r0;'
        f'ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{SAVE_ROWS};bhs done;'
        f'mov r0,r5;movs r1,#0;{call("cam_capture")}cmp r0,#1;beq sv_ok;'
        f'{call("get")}cmp r0,#0;beq popup;movs r1,#8;str r1,[r0,#{RESULT}];'
        f'popup:mov r0,r4;{call("show_error")}b done;'
        f'sv_ok:mov r0,r4;{call("page_return")}'
        'done:movs r0,#0;pop {r4-r6,pc};'
    )

    codes['camwmpos_page_labels'] = (
        f'push {{r4-r7,lr}};{c("r0", wmpos_title)}{c("r1", WMPOS_TITLE_SLOT)}movs r2,#0;{call("text")}'
        f'{call("cam_get")}movs r4,#0;cmp r0,#0;beq wp_init;'
        f'ldr r4,[r0,#{WM_POS_FIELD}];cmp r4,#{WMPOS_ROWS};it hs;movhs r4,#0;'
        f'wp_init:movs r5,#0;{c("r6", wmpos_slot_tbl)}'
        f'wp_loop:{c("r0", wmpos_labels)}ldr r0,[r0,r5,lsl #2];ldrh r1,[r6,r5,lsl #1];movs r2,#0;{call("text")}'
        f'{c("r0", s_empty)}cmp r5,r4;bne wp_mark;{c("r0", s_mark)}'
        f'wp_mark:adds r1,r5,#{WMPOS_ROWS};ldrh r1,[r6,r1,lsl #1];movs r2,#0;{call("text")}'
        f'adds r5,#1;cmp r5,#{WMPOS_ROWS};blo wp_loop;'
        'movs r0,#0;pop {r4-r7,pc};'
    )

    codes['camwmpos_open'] = (
        f'push {{r4-r6,lr}};{call("ensure")}cmp r0,#0;beq done;'
        f'{c("r5", wmpos_page_off)}add r5,r0,r5;'
        f'{call("cam_get")}movs r4,#0;cmp r0,#0;beq wp_pos;'
        f'ldr r4,[r0,#{WM_POS_FIELD}];cmp r4,#{WMPOS_ROWS};it hs;movhs r4,#0;'
        'wp_pos:movs r0,#0;strh r0,[r5,#24];strh r4,[r5,#22];'
        f'{call("camwmpos_page_labels")}movs r0,#2;{c("r1", WMPOS_PAGE_INDEX)}{n(0x1045f732)}'
        f'mov r0,r5;CAM_WMPOS_IDS;ldr r1,[r1,r4,lsl #2];{n(0x1045d54c)}'
        'done:movs r0,#0;pop {r4-r6,pc};'
    )

    codes['camwmpos_action'] = (
        'push {r4-r6,lr};mov r4,r0;'
        f'ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{WMPOS_ROWS};bhs done;'
        f'mov r0,r5;{call("cam_set_wm_pos")}cmp r0,#1;beq wp_ok;'
        f'{call("get")}cmp r0,#0;beq popup;movs r1,#8;str r1,[r0,#{RESULT}];'
        f'popup:mov r0,r4;{call("show_error")}b done;'
        f'wp_ok:mov r0,r4;{call("page_return")}'
        'done:movs r0,#0;pop {r4-r6,pc};'
    )

    root_ext = dict(
        page_offset=root_page_off, state_offset=state_off, fd_offset=FD_FIELD,
        allocation_size=end_off, codes=codes,
        sel_page_offset=sel_page_off, set_page_offset=set_page_off,
        save_page_offset=save_page_off, wmpos_page_offset=wmpos_page_off,
        active_settings=active_settings, set_targets_addr=set_targets_addr,
    )
    sel_ext = dict(page_offset=sel_page_off, state_offset=state_off, fd_offset=FD_FIELD, allocation_size=end_off)
    set_ext = dict(page_offset=set_page_off, state_offset=state_off, fd_offset=FD_FIELD, allocation_size=end_off,
                   rows=set_count)
    save_ext = dict(page_offset=save_page_off, state_offset=state_off, fd_offset=FD_FIELD, allocation_size=end_off)
    wmpos_ext = dict(page_offset=wmpos_page_off, state_offset=state_off, fd_offset=FD_FIELD, allocation_size=end_off)
    return root_ext, sel_ext, set_ext, save_ext, wmpos_ext


def finish(plan, f, root_ext, root_ids, sel_ids, set_ids, save_ids, wmpos_ids, by_key, group):
    root_ext['codes']['cam_open'] = root_ext['codes']['cam_open'].replace('CAM_ROOT_IDS;', c('r1', plan.alloc(struct.pack(f'<{ROOT_ROWS}I', *root_ids))))
    root_ext['codes']['camsel_open'] = root_ext['codes']['camsel_open'].replace('CAM_SEL_IDS;', c('r1', plan.alloc(struct.pack(f'<{SELECT_ROWS}I', *sel_ids))))
    set_count = len(root_ext['active_settings'])
    root_ext['codes']['camset_open'] = root_ext['codes']['camset_open'].replace('CAM_SET_IDS;', c('r1', plan.alloc(struct.pack(f'<{set_count}I', *set_ids))))
    root_ext['codes']['camsave_open'] = root_ext['codes']['camsave_open'].replace('CAM_SAVE_IDS;', c('r1', plan.alloc(struct.pack(f'<{SAVE_ROWS}I', *save_ids))))
    root_ext['codes']['camwmpos_open'] = root_ext['codes']['camwmpos_open'].replace('CAM_WMPOS_IDS;', c('r1', plan.alloc(struct.pack(f'<{WMPOS_ROWS}I', *wmpos_ids))))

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
        select_page_index=SELECT_PAGE_INDEX,
        settings_page_index=SETTINGS_PAGE_INDEX,
        save_page_index=SAVE_PAGE_INDEX,
        wmpos_page_index=WMPOS_PAGE_INDEX,
        page_offset=root_ext['page_offset'],
        select_page_offset=root_ext['sel_page_offset'],
        settings_page_offset=root_ext['set_page_offset'],
        save_page_offset=root_ext['save_page_offset'],
        wmpos_page_offset=root_ext['wmpos_page_offset'],
        state_offset=root_ext['state_offset'],
        custom_words_offset=root_ext['state_offset'] + CUSTOM_WORDS_FIELD,
        custom_names_offset=root_ext['state_offset'] + NAMES_BUF_FIELD,
        vignette_offset=root_ext['state_offset'] + VIGNETTE_FIELD,
        leak_offset=root_ext['state_offset'] + LEAK_FIELD,
        frame_offset=root_ext['state_offset'] + FRAME_FIELD,
        ops_cell=hex(f['cam_ops_cell']),
        settings_file='Z30/WL.CFG (tags WCP1..WCP3, SCHEMA_VERSION=3)',
        names_file='Z30/CAM_NAMES.TXT',
        magic=hex(MAGIC),
        custom_count=host.CUSTOM_COUNT,
        cloud_count=host.CLOUD_COUNT,
        film_count=host.FILM_COUNT,
        preset_count=host.PROFILE_COUNT,
        total_profiles=host.TOTAL_PROFILES,
        profiles=list(host.PROFILE_NAMES),
        settings_items=[item[0] for item in root_ext['active_settings']],
        wm_positions=[en for en, _ in host.WM_POS_LABELS],
        text_slots=dict(root=ROOT_SLOT, title=ROOT_TITLE_SLOT, select_labels=list(SELECT_SCREEN_LABELS)),
        functions={k: hex(f[k] | 1) for k in SIZES},
        physical_verified=False,
    )
