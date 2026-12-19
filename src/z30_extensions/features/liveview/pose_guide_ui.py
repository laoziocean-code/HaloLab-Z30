# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Pose Guide settings page (OFF / 6 poses, always Auto gravity orientation), saved in WPG1.

State after the 44-byte page object (56 bytes, 14 words, matching modules/pose_guide/pose_guide.c):
  +0  pose_id (0=OFF, 1..6 active poses)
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
ROWS = 1
POSE_ROW = 0
_POOL = shared('choice6', 'pose')
TITLE_SLOT = _POOL[0]
LABEL_SLOT = _POOL[1]
MARK_SLOT = _POOL[7]
LABEL_SLOTS = (_POOL[1],)
MARK_SLOTS = (_POOL[7],)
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
    pose_page_labels=384,
    pose_open=160,
    pose_action=192,
    pose_pick_id=192,
    pose_save=640,
    pose_restore=640,
    pose_close=128,
)


def prepare(plan, f, resources, allocation_size):
    for name, size in SIZES.items():
        f[name] = plan.alloc(bytes(size))
    page_offset, state_offset = allocation_size, allocation_size + 44
    title = resources.alloc(TITLE, TITLE_ZH)
    s_pose = resources.alloc('Pose (Auto)', ('姿势 (自动)', '姿勢 (自動)'))
    pose_ptrs = [resources.alloc(en, zh) for en, zh in zip(host.POSE_NAMES, host.POSE_LABELS_ZH)]
    poses = plan.alloc(struct.pack(f'<{len(pose_ptrs)}I', *pose_ptrs))
    pose_desc = plan.alloc(struct.pack('<4I', len(pose_ptrs), title, poses, f['pose_pick_id'] | 1))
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
    codes['pose_page_labels'] = f'''push {{r4-r5,lr}};
        {c('r0', title)}{c('r1', TITLE_SLOT)};movs r2,#0;{call('text')}
        {c('r0', title)}{c('r1', ROOT_SLOT)};movs r2,#0;{call('text')}
        {call('pose_get')}movs r4,#0;cmp r0,#0;beq ready;
        ldr r4,[r0,#{POSE_FIELD}];cmp r4,#{host.POSE_COUNT - 1};it hi;movhi r4,#0;
        ready:{c('r0', s_pose)}{c('r1', LABEL_SLOTS[0])};movs r2,#0;{call('text')}
        {c('r0', poses)}ldr r0,[r0,r4,lsl #2];{c('r1', MARK_SLOTS[0])};movs r2,#0;{call('text')}
        {c('r0', poses)}ldr r0,[r0,r4,lsl #2];{c('r1', CURRENT_SLOT)};movs r2,#0;{call('text')}
        movs r0,#0;pop {{r4-r5,pc}};'''
    codes['pose_open'] = f'''push {{r4,lr}};{call('ensure')}cmp r0,#0;beq done;{list_top(page_offset)}
        {call('pose_page_labels')}movs r0,#{ROWS};{c('r1', PAGE_INDEX)}{n(0x1045f732)}
        {call('get')}{c('r1', page_offset)}add r0,r0,r1;
        POSE_IDS;ldr r1,[r1];{n(0x1045d54c)}
        done:movs r0,#0;pop {{r4,pc}};'''
    codes['pose_action'] = f'''push {{r4-r6,lr}};mov r4,r0;
        {call('pose_get')}cmp r0,#0;beq done;mov r6,r0;
        ldr r1,[r6,#{POSE_FIELD}];cmp r1,#{host.POSE_COUNT - 1};it hi;movhi r1,#0;
        {c('r0', pose_desc)}mov r2,r4;{call('picker_show')}
        done:movs r0,#0;pop {{r4-r6,pc}};'''
    codes['pose_pick_id'] = f'''push {{r4-r7,lr}};mov r4,r0;mov r5,r1;
        cmp r4,#{host.POSE_COUNT - 1};bhi fail;
        {call('pose_get')}cmp r0,#0;beq fail;mov r6,r0;
        ldr r7,[r6,#{POSE_FIELD}];str r4,[r6,#{POSE_FIELD}];movs r0,#0;str r0,[r6,#{ORIENT_FIELD}];dmb ish;
        {call('pose_save')}cmp r0,#1;beq ok;
        str r7,[r6,#{POSE_FIELD}];dmb ish;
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
        orient_mode='forced-auto',
        settings_file='Z30/WL.CFG (tag WPG1)', magic=hex(MAGIC),
        poses=list(host.POSE_NAMES), orientations=['Auto'],
        rows=['Pose (Auto)'],
        text_slots=dict(title=TITLE_SLOT, root=ROOT_SLOT, labels=list(LABEL_SLOTS),
                        marks=list(MARK_SLOTS), current=CURRENT_SLOT),
        functions={k: hex(f[k] | 1) for k in SIZES},
        physical_verified=False,
    )
