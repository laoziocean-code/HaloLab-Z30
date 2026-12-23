# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Pose Guide settings page: 6 categories x 5 Xiaohongshu female poses (30 total + OFF).

Reuses PAGE_INDEX = 999 and the shared choice6 text-slot pool (zero new pages/slots):
  - Rows 0..5: 6 categories (Cute / Mood / Stand / Cafe / Street / Beach).
  - Right mark of each row shows the active pose name if that category is selected, else '---'.
  - Tapping a category opens the shared choice picker with [OFF, pose1..pose5].
  - Persisted in Z30/WL.CFG under tag WPG1 (pose_id 0..30, forced Auto gravity orientation).

State after the 44-byte page object (56 bytes, 14 words, matching modules/pose_guide/pose_guide.c):
  +0  pose_id (0=OFF, 1..30 active poses)
  +4  settings fd
  +8  orient  (ignored at runtime; always forced to 0=Auto)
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
"""
import struct
from ...assembly import assemble, constant as c, invoke as n
from ...host import pose_guide as host
from ..menu.slots import BLOCKS, shared
from ..menu.ui import list_top

PAGE_INDEX = 999
ROWS = host.POSE_CAT_COUNT  # 6 categories
_POOL = shared('choice6', 'pose')
TITLE_SLOT = _POOL[0]
LABEL_SLOTS = _POOL[1:7]
MARK_SLOTS = _POOL[7:13]
LABEL_SLOT = LABEL_SLOTS[0]
MARK_SLOT = MARK_SLOTS[0]
ROOT_SLOT, CURRENT_SLOT = BLOCKS['netpr_root'][0], BLOCKS['netpr_value'][0]

MAGIC = 0x31475057  # 'WPG1'
POSE_FIELD = 0
FD_FIELD = 4
ORIENT_FIELD = 8
STATE_BYTES = 56

TITLE = 'Pose guide'
TITLE_ZH = ('人像姿势框', '人像姿勢框')
SIZES = dict(
    pose_get=96,
    pose_labels=320,
    pose_page_labels=640,
    pose_open=160,
    pose_action=320,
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
    cats_tbl = plan.alloc(struct.pack(f'<{ROWS}I', *cat_ptrs))
    pose_ptrs = [resources.alloc(en, zh) for en, zh in zip(host.POSE_NAMES, host.POSE_LABELS_ZH)]
    poses = plan.alloc(struct.pack(f'<{len(pose_ptrs)}I', *pose_ptrs))

    # Build 6 per-category picker descriptors: [OFF, p1, p2, p3, p4, p5]
    cat_descs = []
    for cat in range(ROWS):
        base = cat * host.POSES_PER_CAT + 1
        opts = [pose_ptrs[0]] + pose_ptrs[base:base + host.POSES_PER_CAT]
        opts_tbl = plan.alloc(struct.pack(f'<{len(opts)}I', *opts))
        desc = plan.alloc(struct.pack('<4I', len(opts), cat_ptrs[cat], opts_tbl, f[f'pose_pick_c{cat}'] | 1))
        cat_descs.append(desc)
    cat_descs_tbl = plan.alloc(struct.pack(f'<{ROWS}I', *cat_descs))

    label_slots_tbl = plan.alloc(struct.pack(f'<{ROWS}H', *LABEL_SLOTS))
    mark_slots_tbl = plan.alloc(struct.pack(f'<{ROWS}H', *MARK_SLOTS))

    path = plan.alloc(b'A:\\WL-POSE.CFG\0')
    call = lambda name: n(f[name])
    from ..sound.settings import settings_code
    persistence = settings_code(
        f, path, state_get='pose_get', close='pose_close',
        magic=MAGIC, enabled_offset=POSE_FIELD, selected_offset=ORIENT_FIELD, fd_offset=FD_FIELD,
        enabled_max=host.POSE_COUNT - 1, selected_max=0,
        load_sound=False, restore_enabled=True,
    )
    codes = {new: persistence[old] for old, new in (
        ('save_settings', 'pose_save'), ('restore_settings', 'pose_restore'),
        ('settings_close', 'pose_close'))}
    codes['pose_get'] = f'''push {{r4,lr}};{call('get')}cmp r0,#0;beq done;
        {c('r1', state_offset)}add r0,r0,r1;done:pop {{r4,pc}};'''
    codes['pose_labels'] = f'''push {{r4-r5,lr}};
        {c('r0', title)}{c('r1', ROOT_SLOT)};movs r2,#0;{call('text')}
        {call('pose_get')}movs r4,#0;cmp r0,#0;beq ready;
        ldr r4,[r0,#{POSE_FIELD}];cmp r4,#{host.POSE_COUNT - 1};it hi;movhi r4,#0;
        ready:{c('r0', poses)}ldr r0,[r0,r4,lsl #2];{c('r1', CURRENT_SLOT)};movs r2,#0;{call('text')}
        movs r0,#0;pop {{r4-r5,pc}};'''
    codes['pose_page_labels'] = f'''push {{r4-r8,lr}};
        {c('r0', title)}{c('r1', TITLE_SLOT)};movs r2,#0;{call('text')}
        {c('r0', title)}{c('r1', ROOT_SLOT)};movs r2,#0;{call('text')}
        {call('pose_get')}movs r4,#0;cmp r0,#0;beq ready;
        ldr r4,[r0,#{POSE_FIELD}];cmp r4,#{host.POSE_COUNT - 1};it hi;movhi r4,#0;
        ready:{c('r0', poses)}ldr r0,[r0,r4,lsl #2];{c('r1', CURRENT_SLOT)};movs r2,#0;{call('text')}
        mov r6,#{ROWS};
        cmp r4,#0;beq no_act;
        subs r0,r4,#1;movs r1,#{host.POSES_PER_CAT};udiv r6,r0,r1;
        no_act:
        movs r5,#0;
        loop:
        {c('r0', cats_tbl)}ldr r0,[r0,r5,lsl #2];
        {c('r1', label_slots_tbl)}ldrh r1,[r1,r5,lsl #1];movs r2,#0;{call('text')}
        cmp r5,r6;bne row_dash;
        {c('r0', poses)}ldr r0,[r0,r4,lsl #2];b row_mark;
        row_dash:{c('r0', dash)}
        row_mark:{c('r1', mark_slots_tbl)}ldrh r1,[r1,r5,lsl #1];movs r2,#0;{call('text')}
        adds r5,#1;cmp r5,#{ROWS};blo loop;
        movs r0,#0;pop {{r4-r8,pc}};'''
    codes['pose_open'] = f'''push {{r4,lr}};{call('ensure')}cmp r0,#0;beq done;{list_top(page_offset)}
        {call('pose_page_labels')}movs r0,#2;{c('r1', PAGE_INDEX)}{n(0x1045f732)}
        {call('get')}{c('r1', page_offset)}add r0,r0,r1;
        POSE_IDS;ldr r1,[r1];{n(0x1045d54c)}
        done:movs r0,#0;pop {{r4,pc}};'''
    codes['pose_action'] = f'''push {{r4-r7,lr}};mov r4,r0;
        ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{ROWS - 1};bhi done;
        {call('pose_get')}cmp r0,#0;beq done;mov r6,r0;
        ldr r7,[r6,#{POSE_FIELD}];cmp r7,#{host.POSE_COUNT - 1};it hi;movhi r7,#0;
        movs r1,#0;
        cmp r7,#0;beq open_p;
        subs r0,r7,#1;movs r2,#{host.POSES_PER_CAT};udiv r3,r0,r2;mls r0,r3,r2,r0;
        cmp r3,r5;it eq;addeq r1,r0,#1;
        open_p:{c('r0', cat_descs_tbl)}ldr r0,[r0,r5,lsl #2];mov r2,r4;{call('picker_show')}
        done:movs r0,#0;pop {{r4-r7,pc}};'''
    # Shared callback: r0=choice (0=OFF, 1..5=pose within category), r1=picker page, r2=cat (0..5)
    codes['pose_pick_id'] = f'''push {{r4-r8,lr}};mov r4,r0;mov r5,r1;mov r8,r2;
        cmp r4,#{host.POSES_PER_CAT};bhi fail;
        cmp r8,#{ROWS - 1};bhi fail;
        cmp r4,#0;beq calc_ok;
        movs r3,#{host.POSES_PER_CAT};mla r4,r8,r3,r4;
        calc_ok:{call('pose_get')}cmp r0,#0;beq fail;mov r6,r0;
        ldr r7,[r6,#{POSE_FIELD}];str r4,[r6,#{POSE_FIELD}];movs r0,#0;str r0,[r6,#{ORIENT_FIELD}];dmb ish;
        {call('pose_save')}cmp r0,#1;beq ok;
        str r7,[r6,#{POSE_FIELD}];dmb ish;
        cmp r5,#0;beq fail;mov r0,r5;{call('show_error')}
        fail:movs r0,#0;pop {{r4-r8,pc}};
        ok:movs r0,#1;pop {{r4-r8,pc}};'''
    for cat in range(ROWS):
        codes[f'pose_pick_c{cat}'] = f'''movs r2,#{cat};{c('r12', f['pose_pick_id'] | 1)}bx r12;'''
    return dict(page_offset=page_offset, state_offset=state_offset, fd_offset=FD_FIELD,
                allocation_size=state_offset + STATE_BYTES, codes=codes, pose_ptrs=poses)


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
        rows=list(host.POSE_CAT_NAMES),
        text_slots=dict(title=TITLE_SLOT, root=ROOT_SLOT, labels=list(LABEL_SLOTS),
                        marks=list(MARK_SLOTS), current=CURRENT_SLOT),
        functions={k: hex(f[k] | 1) for k in SIZES},
        physical_verified=False,
    )
