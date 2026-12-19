# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Pose Guide settings page (OFF / 6 poses + Orientation), saved in Z30/WL.CFG (tag WPG1).

State after the 44-byte page object (48 bytes, 12 words, matching modules/pose_guide/pose_guide.c):
  +0  pose_id (0=OFF, 1..6 active poses)
  +4  settings fd
  +8  orient  (0=Auto, 1=Horizontal, 2=Vertical)
  +12 lock    (try-lock for GPU submit hook)
  +16 drawn   (1 if pixels currently owned on live-view RGBA surface)
  +20 last_img
  +24 last_pose
  +28 last_ori
  +32 last_asp
  +36 last_w
  +40 last_h
  +44 reserved

Text slots:
  - pose_root (57) and pose_value (58) stay dedicated low slots (global refresh writes only these).
  - title, row labels and row marks borrow shared('choice6', 'pose') (rewritten only on open/draw).
"""
import struct
from ...assembly import assemble, constant as c, invoke as n
from ...host import pose_guide as host
from ..menu.slots import BLOCKS, shared
from ..menu.ui import list_top

PAGE_INDEX = 999
ROWS = 2
POSE_ROW = 0
ORIENT_ROW = 1
_POOL = shared('choice6', 'pose')
TITLE_SLOT = _POOL[0]
LABEL_SLOT = _POOL[1]
MARK_SLOT = _POOL[7]
LABEL_SLOTS = (_POOL[1], _POOL[2])
MARK_SLOTS = (_POOL[7], _POOL[8])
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
    pose_page_labels=448,
    pose_open=160,
    pose_action=256,
    pose_pick_id=192,
    pose_pick_orient=192,
    pose_save=640,
    pose_restore=640,
    pose_close=128,
)


def prepare(plan, f, resources, allocation_size):
    for name, size in SIZES.items():
        f[name] = plan.alloc(bytes(size))
    page_offset, state_offset = allocation_size, allocation_size + 44
    title = resources.alloc(TITLE, TITLE_ZH)
    s_pose = resources.alloc('Pose', ('姿势', '姿勢'))
    s_orient = resources.alloc('Orientation', ('方向', '方向'))
    pose_ptrs = [resources.alloc(en, zh) for en, zh in zip(host.POSE_NAMES, host.POSE_LABELS_ZH)]
    orient_ptrs = [resources.alloc(en, zh) for en, zh in zip(host.ORIENT_NAMES, host.ORIENT_LABELS_ZH)]
    poses = plan.alloc(struct.pack(f'<{len(pose_ptrs)}I', *pose_ptrs))
    orients = plan.alloc(struct.pack(f'<{len(orient_ptrs)}I', *orient_ptrs))
    pose_desc = plan.alloc(struct.pack('<4I', len(pose_ptrs), title, poses, f['pose_pick_id'] | 1))
    orient_desc = plan.alloc(struct.pack('<4I', len(orient_ptrs), s_orient, orients, f['pose_pick_orient'] | 1))
    path = plan.alloc(b'A:\\WL-POSE.CFG\0')
    call = lambda name: n(f[name])
    from ..sound.settings import settings_code
    persistence = settings_code(
        f, path, state_get='pose_get', close='pose_close',
        magic=MAGIC, enabled_offset=POSE_FIELD, selected_offset=ORIENT_FIELD, fd_offset=FD_FIELD,
        enabled_max=host.POSE_COUNT - 1, selected_max=len(host.ORIENT_NAMES) - 1,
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
    codes['pose_page_labels'] = f'''push {{r4-r6,lr}};
        {c('r0', title)}{c('r1', TITLE_SLOT)};movs r2,#0;{call('text')}
        {c('r0', title)}{c('r1', ROOT_SLOT)};movs r2,#0;{call('text')}
        {call('pose_get')}movs r4,#0;movs r5,#0;cmp r0,#0;beq ready;
        ldr r4,[r0,#{POSE_FIELD}];cmp r4,#{host.POSE_COUNT - 1};it hi;movhi r4,#0;
        ldr r5,[r0,#{ORIENT_FIELD}];cmp r5,#{len(host.ORIENT_NAMES) - 1};it hi;movhi r5,#0;
        ready:{c('r0', s_pose)}{c('r1', LABEL_SLOTS[0])};movs r2,#0;{call('text')}
        {c('r0', s_orient)}{c('r1', LABEL_SLOTS[1])};movs r2,#0;{call('text')}
        {c('r0', poses)}ldr r0,[r0,r4,lsl #2];{c('r1', MARK_SLOTS[0])};movs r2,#0;{call('text')}
        {c('r0', orients)}ldr r0,[r0,r5,lsl #2];{c('r1', MARK_SLOTS[1])};movs r2,#0;{call('text')}
        {c('r0', poses)}ldr r0,[r0,r4,lsl #2];{c('r1', CURRENT_SLOT)};movs r2,#0;{call('text')}
        movs r0,#0;pop {{r4-r6,pc}};'''
    codes['pose_open'] = f'''push {{r4,lr}};{call('ensure')}cmp r0,#0;beq done;{list_top(page_offset)}
        {call('pose_page_labels')}movs r0,#2;{c('r1', PAGE_INDEX)}{n(0x1045f732)}
        {call('get')}{c('r1', page_offset)}add r0,r0,r1;
        POSE_IDS;ldr r1,[r1];{n(0x1045d54c)}
        done:movs r0,#0;pop {{r4,pc}};'''
    codes['pose_action'] = f'''push {{r4-r6,lr}};mov r4,r0;
        ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;
        {call('pose_get')}cmp r0,#0;beq done;mov r6,r0;
        cmp r5,#{POSE_ROW};beq do_pose;
        cmp r5,#{ORIENT_ROW};beq do_ori;b done;
        do_pose:ldr r1,[r6,#{POSE_FIELD}];cmp r1,#{host.POSE_COUNT - 1};it hi;movhi r1,#0;
        {c('r0', pose_desc)}mov r2,r4;{call('picker_show')}b done;
        do_ori:ldr r1,[r6,#{ORIENT_FIELD}];cmp r1,#{len(host.ORIENT_NAMES) - 1};it hi;movhi r1,#0;
        {c('r0', orient_desc)}mov r2,r4;{call('picker_show')}
        done:movs r0,#0;pop {{r4-r6,pc}};'''
    for fn_name, field, max_val in (
        ('pose_pick_id', POSE_FIELD, host.POSE_COUNT - 1),
        ('pose_pick_orient', ORIENT_FIELD, len(host.ORIENT_NAMES) - 1),
    ):
        codes[fn_name] = f'''push {{r4-r7,lr}};mov r4,r0;mov r5,r1;
            cmp r4,#{max_val};bhi fail;
            {call('pose_get')}cmp r0,#0;beq fail;mov r6,r0;
            ldr r7,[r6,#{field}];str r4,[r6,#{field}];dmb ish;
            {call('pose_save')}cmp r0,#1;beq ok;
            str r7,[r6,#{field}];dmb ish;
            cmp r5,#0;beq fail;mov r0,r5;{call('show_error')}
            fail:movs r0,#0;pop {{r4-r7,pc}};
            ok:movs r0,#1;pop {{r4-r7,pc}};'''
    return dict(page_offset=page_offset, state_offset=state_offset, fd_offset=FD_FIELD,
                allocation_size=state_offset + STATE_BYTES, codes=codes)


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
        settings_file='Z30/WL.CFG (tag WPG1)', magic=hex(MAGIC),
        poses=list(host.POSE_NAMES), orientations=list(host.ORIENT_NAMES),
        rows=['Pose', 'Orientation'],
        text_slots=dict(title=TITLE_SLOT, root=ROOT_SLOT, labels=list(LABEL_SLOTS),
                        marks=list(MARK_SLOTS), current=CURRENT_SLOT),
        functions={k: hex(f[k] | 1) for k in SIZES},
        physical_verified=False,
    )
