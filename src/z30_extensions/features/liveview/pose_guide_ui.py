# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Pose Guide settings page: 6 categories x 5 Xiaohongshu female poses (30 total + OFF).

Uses PAGE_INDEX = 1006, dedicated low slots pose_root/pose_value (120..121),
and the shared choice6 text-slot pool:
  - Rows 0..5: 6 categories (Cute / Mood / Stand / Cafe / Street / Beach).
  - Right mark of each row shows the active pose name if that category is selected, else '---'.
  - Tapping a category opens the shared choice picker with [OFF, pose1..pose5].
  - Persisted in Z30/WL.CFG under tag WPG1 (pose_id 0..30, forced Auto gravity orientation).

State after the 44-byte page object (64 bytes, 16 words, matching modules/pose_guide/pose_guide.c):
  +0  pose_id (0=OFF, 1..30 active poses)
  +4  settings fd
  +8  style   (WPG1 w1: bit0=mirror, bits1..2=color 0..3, bits3..4=scale 0..2)
  +12 lock    (try-lock for GPU submit hook)
  +16 drawn   (1 if pixels currently owned on live-view RGBA surface)
  +20 last_img
  +24 last_pose
  +28 last_ori
  +32 last_asp
  +36 last_w
  +40 last_h
  +44 cand_ori
  +48 cand_cnt
  +52 cur_ori
  +56 last_style (previous rendered style flags for zero-ghost erase)
"""
import struct
from ...assembly import assemble, constant as c, invoke as n
from ...host import pose_guide as host
from ..menu.picker import PAGE_INDEX as PICKER_PAGE_INDEX
from ..menu.slots import BLOCKS, shared
from ..menu.ui import list_top

ACTIVE_PAGE = 0x1046109A
PAGE_INDEX = 1006
CAT_ROWS = host.POSE_CAT_COUNT  # 6 categories
STYLE_ROWS = 3                  # Mirror, Color, Scale
ROWS = CAT_ROWS + STYLE_ROWS    # 9 rows total (8 visible per screen, scrolling via shared pools)
VISIBLE_ROWS = 8
_POOL = shared('choice6', 'pose')
_ROWS_BASE = shared('plut_rows', 'pose')[0]
TITLE_SLOT = _POOL[0]
LABEL_SLOTS = (_POOL[0], *range(_ROWS_BASE, _ROWS_BASE + 7))
MARK_SLOTS = (*range(_ROWS_BASE + 7, _ROWS_BASE + 11), *_POOL[-4:])
ROW_SLOTS = tuple((LABEL_SLOTS[i % VISIBLE_ROWS], MARK_SLOTS[i % VISIBLE_ROWS]) for i in range(ROWS))
LABEL_SLOT = LABEL_SLOTS[0]
MARK_SLOT = MARK_SLOTS[0]
ROOT_SLOT, CURRENT_SLOT = BLOCKS['pose_root'][0], BLOCKS['pose_value'][0]

MAGIC = 0x31475057  # 'WPG1'
POSE_FIELD = 0
FD_FIELD = 4
ORIENT_FIELD = 8
STYLE_FIELD = ORIENT_FIELD
STATE_BYTES = 64
LAST_STYLE_FIELD = 56

TITLE = 'Pose guide'
TITLE_ZH = ('人像姿势框', '人像姿勢框')
POSE_NAMES_STRIDE = 48

SIZES = dict(
    pose_get=96,
    pose_labels=448,
    pose_page_labels=1152,
    pose_open=160,
    pose_action=832,
    pose_pick_id=320,
    pose_pick_c0=32,
    pose_pick_c1=32,
    pose_pick_c2=32,
    pose_pick_c3=32,
    pose_pick_c4=32,
    pose_pick_c5=32,
    pose_save=640,
    pose_restore=640,
    pose_close=128,
)


def prepare(plan, f, resources, allocation_size):
    for name, size in SIZES.items():
        f[name] = plan.alloc(bytes(size))
    page_offset, state_offset = allocation_size, allocation_size + 44
    title = resources.alloc(TITLE, TITLE_ZH)
    dash = resources.alloc('---', ('---', '---'))
    cat_ptrs = [resources.alloc(en, zh) for en, zh in zip(host.POSE_CAT_NAMES, host.POSE_CAT_LABELS_ZH)]
    cats_tbl = plan.alloc(struct.pack(f'<{CAT_ROWS}I', *cat_ptrs))
    style_lbl_ptrs = [
        resources.alloc('Mirror', ('水平镜像', '水平鏡像')),
        resources.alloc('Color', ('线框配色', '線框配色')),
        resources.alloc('Scale', ('线框缩放', '線框縮放')),
    ]
    style_lbl_tbl = plan.alloc(struct.pack('<3I', *style_lbl_ptrs))
    mirror_val_ptrs = [resources.alloc('OFF', ('关闭', '關閉')), resources.alloc('ON', ('开启', '開啟'))]
    mirror_val_tbl = plan.alloc(struct.pack('<2I', *mirror_val_ptrs))
    color_val_ptrs = [resources.alloc(en, zh) for en, zh in zip(host.STYLE_COLOR_NAMES, host.STYLE_COLOR_LABELS_ZH)]
    color_val_tbl = plan.alloc(struct.pack('<4I', *color_val_ptrs))
    scale_val_ptrs = [resources.alloc(en, (en, en)) for en in host.STYLE_SCALE_NAMES]
    scale_val_tbl = plan.alloc(struct.pack(f'<{len(scale_val_ptrs)}I', *scale_val_ptrs))
    pose_ptrs = [resources.alloc(en, zh) for en, zh in zip(host.POSE_NAMES, host.POSE_LABELS_ZH)]
    poses = plan.alloc(struct.pack(f'<{len(pose_ptrs)}I', *pose_ptrs))

    # Optional dynamic UTF-8 POSE_NAMES.TXT override table cell populated by ptp_ext at load time.
    plan.alloc(bytes(-plan.address % 4))
    pose_names_cell = plan.alloc(bytes(4))
    plan.pose_names_cell = pose_names_cell
    off_utf8 = plan.alloc('关闭\0'.encode('utf-8'))
    cat_utf8_ptrs = [plan.alloc((zh[0] + '\0').encode('utf-8')) for zh in host.POSE_CAT_LABELS_ZH]
    cats_utf8_tbl = plan.alloc(struct.pack(f'<{CAT_ROWS}I', *cat_utf8_ptrs))
    pose_utf8_ptrs = [plan.alloc((zh[0] + '\0').encode('utf-8')) for zh in host.POSE_LABELS_ZH]
    poses_utf8_tbl = plan.alloc(struct.pack(f'<{len(pose_utf8_ptrs)}I', *pose_utf8_ptrs))
    dyn_opts_tbl = plan.alloc(bytes((host.POSES_PER_CAT + 1) * 4))
    dyn_desc = plan.alloc(bytes(16))

    # Build 6 per-category picker descriptors: [OFF, p1, p2, p3, p4, p5]
    cat_descs = []
    cb_addrs = []
    for cat in range(CAT_ROWS):
        base = cat * host.POSES_PER_CAT + 1
        opts = [pose_ptrs[0]] + pose_ptrs[base:base + host.POSES_PER_CAT]
        opts_tbl = plan.alloc(struct.pack(f'<{len(opts)}I', *opts))
        cb = f[f'pose_pick_c{cat}'] | 1
        cb_addrs.append(cb)
        desc = plan.alloc(struct.pack('<4I', len(opts), cat_ptrs[cat], opts_tbl, cb))
        cat_descs.append(desc)
    cat_descs_tbl = plan.alloc(struct.pack(f'<{CAT_ROWS}I', *cat_descs))
    cb_tbl = plan.alloc(struct.pack(f'<{CAT_ROWS}I', *cb_addrs))

    label_slots_tbl = plan.alloc(struct.pack(f'<{VISIBLE_ROWS}H', *LABEL_SLOTS))
    mark_slots_tbl = plan.alloc(struct.pack(f'<{VISIBLE_ROWS}H', *MARK_SLOTS))

    path = plan.alloc(b'A:\\WL-POSE.CFG\0')
    call = lambda name: n(f[name])
    from ..sound.settings import settings_code
    persistence = settings_code(
        f, path, state_get='pose_get', close='pose_close',
        magic=MAGIC, enabled_offset=POSE_FIELD, selected_offset=ORIENT_FIELD, fd_offset=FD_FIELD,
        enabled_max=host.POSE_COUNT - 1, selected_max=host.STYLE_MASK,
        load_sound=False, restore_enabled=True,
    )
    codes = {new: persistence[old] for old, new in (
        ('save_settings', 'pose_save'), ('restore_settings', 'pose_restore'),
        ('settings_close', 'pose_close'))}
    codes['pose_get'] = f'''push {{r4,lr}};{call('get')}cmp r0,#0;beq done;
        {c('r1', state_offset)}add r0,r0,r1;done:pop {{r4,pc}};'''
    codes['pose_labels'] = f'''push {{r4-r6,lr}};
        {c('r0', title)}{c('r1', ROOT_SLOT)};movs r2,#0;{call('text')}
        {call('pose_get')}movs r4,#0;cmp r0,#0;beq ready;
        ldr r4,[r0,#{POSE_FIELD}];cmp r4,#{host.POSE_COUNT - 1};it hi;movhi r4,#0;
        ready:{c('r6', pose_names_cell)}ldr r6,[r6];cmp r6,#0;beq pl_def;
        cmp r4,#0;beq pl_def;
        adds r0,r4,#5;movs r1,#{POSE_NAMES_STRIDE};mla r0,r0,r1,r6;ldrb r1,[r0];cmp r1,#0;beq pl_def;
        {c('r1', CURRENT_SLOT)};movs r2,#0;{call('text_ascii')}b pl_done;
        pl_def:{c('r0', poses)}ldr r0,[r0,r4,lsl #2];{c('r1', CURRENT_SLOT)};movs r2,#0;{call('text')}
        pl_done:movs r0,#0;pop {{r4-r6,pc}};'''
    codes['pose_page_labels'] = f'''push {{r4-r10,lr}};
        {call('pose_get')}movs r4,#0;movs r10,#0;cmp r0,#0;beq ready;
        ldr r4,[r0,#{POSE_FIELD}];cmp r4,#{host.POSE_COUNT - 1};it hi;movhi r4,#0;
        ldr r10,[r0,#{STYLE_FIELD}];and r10,r10,#{host.STYLE_MASK};
        ready:{c('r9', pose_names_cell)}ldr r9,[r9];
        {c('r0', title)}{c('r1', ROOT_SLOT)};movs r2,#0;{call('text')}
        cmp r9,#0;beq ppl_cur_def;cmp r4,#0;beq ppl_cur_def;
        adds r0,r4,#5;movs r1,#{POSE_NAMES_STRIDE};mla r0,r0,r1,r9;ldrb r1,[r0];cmp r1,#0;beq ppl_cur_def;
        {c('r1', CURRENT_SLOT)};movs r2,#0;{call('text_ascii')}b ppl_chk_act;
        ppl_cur_def:{c('r0', poses)}ldr r0,[r0,r4,lsl #2];{c('r1', CURRENT_SLOT)};movs r2,#0;{call('text')}
        ppl_chk_act:{n(ACTIVE_PAGE)}cmp r0,#0;beq draw_pool;
        ldrh r0,[r0,#2];{c('r1', PICKER_PAGE_INDEX)}cmp r0,r1;beq done;
        draw_pool:{c('r0', title)}{c('r1', TITLE_SLOT)};movs r2,#0;{call('text')}
        mov r6,#{CAT_ROWS};
        cmp r4,#0;beq no_act;
        subs r0,r4,#1;movs r1,#{host.POSES_PER_CAT};udiv r6,r0,r1;
        no_act:
        {call('get')}movs r8,#0;cmp r0,#0;beq ppl_loop_init;
        {c('r1', page_offset)}add r0,r0,r1;ldrh r8,[r0,#24];
        cmp r8,#{ROWS - VISIBLE_ROWS};it hi;movhi r8,#0;
        ppl_loop_init:movs r5,#0;
        loop:
        add r7,r5,r8;
        {c('r1', label_slots_tbl)}and r12,r7,#7;ldrh r1,[r1,r12,lsl #1];
        cmp r7,#{CAT_ROWS};bhs row_style_lbl;
        cmp r9,#0;beq row_lbl_def;
        movs r2,#{POSE_NAMES_STRIDE};mla r0,r7,r2,r9;ldrb r2,[r0];cmp r2,#0;beq row_lbl_def;
        movs r2,#0;{call('text_ascii')}b row_lbl_done;
        row_lbl_def:{c('r0', cats_tbl)}ldr r0,[r0,r7,lsl #2];movs r2,#0;{call('text')}b row_lbl_done;
        row_style_lbl:subs r0,r7,#{CAT_ROWS};{c('r2', style_lbl_tbl)}ldr r0,[r2,r0,lsl #2];movs r2,#0;{call('text')}
        row_lbl_done:
        {c('r1', mark_slots_tbl)}and r12,r7,#7;ldrh r1,[r1,r12,lsl #1];
        cmp r7,#{CAT_ROWS};bhs row_style_mk;
        cmp r7,r6;bne row_dash;
        cmp r9,#0;beq row_mk_def;cmp r4,#0;beq row_mk_def;
        adds r0,r4,#5;movs r2,#{POSE_NAMES_STRIDE};mla r0,r0,r2,r9;ldrb r2,[r0];cmp r2,#0;beq row_mk_def;
        movs r2,#0;{call('text_ascii')}b row_next;
        row_mk_def:{c('r0', poses)}ldr r0,[r0,r4,lsl #2];movs r2,#0;{call('text')}b row_next;
        row_dash:{c('r0', dash)}movs r2,#0;{call('text')}b row_next;
        row_style_mk:
        subs r0,r7,#{CAT_ROWS};cmp r0,#0;bne row_chk_col;
        and r0,r10,#1;{c('r2', mirror_val_tbl)}ldr r0,[r2,r0,lsl #2];movs r2,#0;{call('text')}b row_next;
        row_chk_col:cmp r0,#1;bne row_chk_scl;
        ubfx r0,r10,#1,#2;{c('r2', color_val_tbl)}ldr r0,[r2,r0,lsl #2];movs r2,#0;{call('text')}b row_next;
        row_chk_scl:
        ubfx r0,r10,#3,#5;cmp r0,#{host.STYLE_SCALE_MAX};it hi;movhi r0,#0;
        {c('r2', scale_val_tbl)}ldr r0,[r2,r0,lsl #2];movs r2,#0;{call('text')}
        row_next:adds r5,#1;cmp r5,#{VISIBLE_ROWS};blo loop;
        done:movs r0,#0;pop {{r4-r10,pc}};'''
    codes['pose_open'] = f'''push {{r4,lr}};{call('ensure')}cmp r0,#0;beq done;{list_top(page_offset)}
        {call('pose_page_labels')}movs r0,#2;{c('r1', PAGE_INDEX)}{n(0x1045f732)}
        {call('get')}{c('r1', page_offset)}add r0,r0,r1;
        POSE_IDS;ldr r1,[r1];{n(0x1045d54c)}
        done:movs r0,#0;pop {{r4,pc}};'''
    codes['pose_action'] = f'''push {{r4-r9,lr}};mov r4,r0;
        ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{ROWS - 1};bhi done;
        {call('pose_get')}cmp r0,#0;beq done;mov r6,r0;
        cmp r5,#{CAT_ROWS};bhs act_style;
        ldr r7,[r6,#{POSE_FIELD}];cmp r7,#{host.POSE_COUNT - 1};it hi;movhi r7,#0;
        movs r1,#0;
        cmp r7,#0;beq chk_dyn;
        subs r0,r7,#1;movs r2,#{host.POSES_PER_CAT};udiv r3,r0,r2;mls r0,r3,r2,r0;
        cmp r3,r5;it eq;addeq r1,r0,#1;
        chk_dyn:{c('r9', pose_names_cell)}ldr r9,[r9];cmp r9,#0;beq open_static;
        mov r8,r1;
        {c('r0', dyn_opts_tbl)}{c('r1', off_utf8)}str r1,[r0];
        movs r2,#{host.POSES_PER_CAT};mla r3,r5,r2,r2;subs r3,r3,#4;
        movs r1,#1;
        dyn_lp:
        adds r2,r3,#5;movs r12,#{POSE_NAMES_STRIDE};mla r2,r2,r12,r9;ldrb r12,[r2];cmp r12,#0;bne dyn_put;
        {c('r2', poses_utf8_tbl)}ldr r2,[r2,r3,lsl #2];
        dyn_put:str r2,[r0,r1,lsl #2];
        adds r3,#1;adds r1,#1;cmp r1,#{host.POSES_PER_CAT + 1};blo dyn_lp;
        movs r12,#{POSE_NAMES_STRIDE};mla r2,r5,r12,r9;ldrb r12,[r2];cmp r12,#0;bne dyn_ttl;
        {c('r2', cats_utf8_tbl)}ldr r2,[r2,r5,lsl #2];
        dyn_ttl:{c('r3', dyn_desc)}
        movs r1,#{0x80 | (host.POSES_PER_CAT + 1)};str r1,[r3,#0];
        str r2,[r3,#4];str r0,[r3,#8];
        {c('r2', cb_tbl)}ldr r2,[r2,r5,lsl #2];str r2,[r3,#12];
        mov r0,r3;mov r1,r8;mov r2,r4;{call('picker_show')}b done;
        open_static:{c('r0', cat_descs_tbl)}ldr r0,[r0,r5,lsl #2];mov r2,r4;{call('picker_show')}b done;
        act_style:
        ldr r7,[r6,#{STYLE_FIELD}];and r7,r7,#{host.STYLE_MASK};mov r8,r7;
        subs r0,r5,#{CAT_ROWS};cmp r0,#0;bne st_chk_col;
        eor r7,r7,#1;b st_save;
        st_chk_col:cmp r0,#1;bne st_chk_scl;
        ubfx r1,r7,#1,#2;adds r1,#1;and r1,r1,#3;bfi r7,r1,#1,#2;b st_save;
        st_chk_scl:
        ubfx r1,r7,#3,#5;adds r1,#1;cmp r1,#{host.STYLE_SCALE_MAX};it hi;movhi r1,#0;bfi r7,r1,#3,#5;
        st_save:str r7,[r6,#{STYLE_FIELD}];dmb ish;
        {call('pose_save')}cmp r0,#1;beq st_redraw;
        str r8,[r6,#{STYLE_FIELD}];dmb ish;
        st_redraw:{call('pose_page_labels')}
        done:movs r0,#0;pop {{r4-r9,pc}};'''
    # Shared callback: r0=choice (0=OFF, 1..5=pose within category), r1=picker page, r2=cat (0..5)
    codes['pose_pick_id'] = f'''push {{r4-r8,lr}};mov r4,r0;mov r5,r1;mov r8,r2;
        cmp r4,#{host.POSES_PER_CAT};bhi fail;
        cmp r8,#{CAT_ROWS - 1};bhi fail;
        cmp r4,#0;beq calc_ok;
        movs r3,#{host.POSES_PER_CAT};mla r4,r8,r3,r4;
        calc_ok:{call('pose_get')}cmp r0,#0;beq fail;mov r6,r0;
        ldr r7,[r6,#{POSE_FIELD}];str r4,[r6,#{POSE_FIELD}];dmb ish;
        {call('pose_save')}cmp r0,#1;beq ok;
        str r7,[r6,#{POSE_FIELD}];dmb ish;
        cmp r5,#0;beq fail;mov r0,r5;{call('show_error')}
        fail:movs r0,#0;pop {{r4-r8,pc}};
        ok:movs r0,#1;pop {{r4-r8,pc}};'''
    for cat in range(CAT_ROWS):
        codes[f'pose_pick_c{cat}'] = f'''movs r2,#{cat};{c('r12', f['pose_pick_id'] | 1)}bx r12;'''
    return dict(page_offset=page_offset, state_offset=state_offset, fd_offset=FD_FIELD,
                allocation_size=state_offset + STATE_BYTES, codes=codes, pose_ptrs=poses,
                pose_names_cell=pose_names_cell)


def finish(plan, f, extension, identifiers):
    ids = plan.alloc(struct.pack(f'<{ROWS}I', *identifiers))
    extension['codes']['pose_open'] = extension['codes']['pose_open'].replace('POSE_IDS;', c('r1', ids))
    for name, source in extension['codes'].items():
        plan.put(f[name], assemble(source, f[name], SIZES[name]))
    plan.features['pose_guide_control'] = dict(
        default=0, page_index=PAGE_INDEX, page_offset=extension['page_offset'],
        state_offset=extension['state_offset'],
        pose_offset=extension['state_offset'] + POSE_FIELD,
        orient_offset=extension['state_offset'] + ORIENT_FIELD,
        orient_mode='forced-auto',
        settings_file='Z30/WL.CFG (tag WPG1)', magic=hex(MAGIC),
        categories=list(host.POSE_CAT_NAMES),
        poses=list(host.POSE_NAMES), orientations=['Auto'],
        pose_ptrs=hex(extension['pose_ptrs']),
        pose_names_cell=hex(extension['pose_names_cell']),
        pose_names_file='Z30/POSE_NAMES.TXT',
        rows=[*host.POSE_CAT_NAMES, 'Mirror', 'Color', 'Scale'],
        style_offset=extension['state_offset'] + STYLE_FIELD,
        last_style_offset=extension['state_offset'] + LAST_STYLE_FIELD,
        state_bytes=STATE_BYTES,
        text_slots=dict(title=TITLE_SLOT, root=ROOT_SLOT, labels=list(LABEL_SLOTS),
                        marks=list(MARK_SLOTS), current=CURRENT_SLOT),
        functions={k: hex(f[k] | 1) for k in SIZES},
        physical_verified=False,
    )
