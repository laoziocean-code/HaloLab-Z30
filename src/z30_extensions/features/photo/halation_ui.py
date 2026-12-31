# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Halation (highlight soft-glow) page, saved in Z30/WL.CFG (tag WLG1).

Row: Strength (OFF / Low / Medium / High) opens the shared choice picker subpage.
State after the 44-byte page object (40 bytes, 10 words, matching modules/halation/halation.c):
  +0  strength (0 OFF, 1 Low, 2 Medium, 3 High)
  +4  settings fd
  +8..32 runtime diagnostics written by modules/halation/halation.c
  +36 cfg padding word (always 0, kept for settings_code selected_offset)

Text slots:
  - hal_root (284) and hal_value (285) stay dedicated (global refresh writes only these).
  - title, row label and row mark borrow shared_choice_multi('halation') (choice6 pool,
    rewritten only on page open / draw).
"""
import struct
from ...assembly import assemble, constant as c, invoke as n
from ...host import halation as host
from ..menu.slots import BLOCKS, shared_choice_multi
from ..menu.ui import list_top

PAGE_INDEX = 1000  # 992 = cloud_np3_ui, 993..996 = star/precap/live/og, 999 = pose
ROWS = 1
STRENGTH_ROW = 0
TITLE_SLOT, LABEL_SLOT, MARK_SLOT = shared_choice_multi('halation')
ROOT_SLOT, CURRENT_SLOT = BLOCKS['hal_root'][0], BLOCKS['hal_value'][0]
MAGIC = 0x31474C57  # WLG1
STRENGTH_FIELD = 0
FD_FIELD = 4
CFG_PAD_FIELD = 36
STATE_BYTES = 40
TITLE = 'Halation'
STRENGTH_TEXTS = (
    ('OFF', ('关闭', '關閉')),
    ('Low', ('弱', '弱')),
    ('Medium', ('中', '中')),
    ('High', ('强', '強')),
)
SIZES = dict(hal_get=96, hal_labels=320, hal_page_labels=384, hal_open=160,
             hal_action=192, hal_pick_strength=160,
             hal_save=640, hal_restore=640, hal_close=128)


def prepare(plan, f, resources, allocation_size):
    for name, size in SIZES.items():
        f[name] = plan.alloc(bytes(size))
    page_offset, state_offset = allocation_size, allocation_size + 44
    title = resources.alloc(TITLE, ('高光柔光', '高光柔光'))
    s_strength = resources.alloc('Strength', ('强度', '強度'))
    labels = plan.alloc(struct.pack(f'<{ROWS}I', s_strength))
    # Build strength text pointers without colliding with stock 'High' ('较高'/'較高').
    strength_ptrs = []
    for en, zh in STRENGTH_TEXTS:
        if en == 'High':
            # Build a private 4-pointer TextResources record whose English text is 'High' and CJK is '强'/'強'.
            from ..menu.text import check_glyphs, utf16_label
            hans, hant = zh
            check_glyphs(en, hans, hant)
            ptrs = [plan.alloc(en.encode('ascii') + b'\0'),
                    plan.alloc(utf16_label(hans)),
                    plan.alloc(utf16_label(hant)),
                    plan.alloc(utf16_label(en))]
            strength_ptrs.append(plan.alloc(struct.pack('<4I', *ptrs)))
        else:
            strength_ptrs.append(resources.alloc(en, zh))
    strengths = plan.alloc(struct.pack(f'<{len(strength_ptrs)}I', *strength_ptrs))
    strength_desc = plan.alloc(struct.pack('<4I', len(STRENGTH_TEXTS), title, strengths, f['hal_pick_strength'] | 1))
    path = plan.alloc(b'A:\\WL-GLOW.CFG\0')
    call = lambda name: n(f[name])
    from ..sound.settings import settings_code
    persistence = settings_code(
        f, path, state_get='hal_get', close='hal_close',
        magic=MAGIC, enabled_offset=STRENGTH_FIELD, selected_offset=CFG_PAD_FIELD, fd_offset=FD_FIELD,
        enabled_max=len(host.STRENGTHS) - 1, selected_max=0,
        load_sound=False, restore_enabled=True,
    )
    codes = {new: persistence[old] for old, new in (
        ('save_settings', 'hal_save'), ('restore_settings', 'hal_restore'),
        ('settings_close', 'hal_close'))}
    codes['hal_get'] = f'''push {{r4,lr}};{call('get')}cmp r0,#0;beq done;
        {c('r1', state_offset)}add r0,r0,r1;done:pop {{r4,pc}};'''
    # Global refresh only touches dedicated root label + current value slots.
    codes['hal_labels'] = f'''push {{r4-r5,lr}};
        {c('r0', title)}{c('r1', ROOT_SLOT)};movs r2,#0;{call('text')}
        {call('hal_get')}movs r4,#0;cmp r0,#0;beq ready;
        ldr r4,[r0,#{STRENGTH_FIELD}];cmp r4,#{len(host.STRENGTHS) - 1};it hi;movhi r4,#0;
        ready:{c('r0', strengths)}ldr r0,[r0,r4,lsl #2];{c('r1', CURRENT_SLOT)};movs r2,#0;{call('text')}
        movs r0,#0;pop {{r4-r5,pc}};'''
    codes['hal_page_labels'] = f'''push {{r4-r5,lr}};
        {c('r0', title)}{c('r1', TITLE_SLOT)};movs r2,#0;{call('text')}
        {c('r0', title)}{c('r1', ROOT_SLOT)};movs r2,#0;{call('text')}
        {call('hal_get')}movs r4,#0;cmp r0,#0;beq ready;
        ldr r4,[r0,#{STRENGTH_FIELD}];cmp r4,#{len(host.STRENGTHS) - 1};it hi;movhi r4,#0;
        ready:{c('r0', labels)}ldr r0,[r0];{c('r1', LABEL_SLOT)};movs r2,#0;{call('text')}
        {c('r0', strengths)}ldr r0,[r0,r4,lsl #2];{c('r1', MARK_SLOT)};movs r2,#0;{call('text')}
        {c('r0', strengths)}ldr r0,[r0,r4,lsl #2];{c('r1', CURRENT_SLOT)};movs r2,#0;{call('text')}
        movs r0,#0;pop {{r4-r5,pc}};'''
    codes['hal_open'] = f'''push {{r4,lr}};{call('ensure')}cmp r0,#0;beq done;{list_top(page_offset)}
        {call('hal_page_labels')}movs r0,#2;{c('r1', PAGE_INDEX)}{n(0x1045f732)}
        {call('get')}{c('r1', page_offset)}add r0,r0,r1;
        HAL_IDS;ldr r1,[r1];{n(0x1045d54c)}
        done:movs r0,#0;pop {{r4,pc}};'''
    codes['hal_action'] = f'''push {{r4-r6,lr}};mov r4,r0;
        ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{STRENGTH_ROW};bhi done;
        {call('hal_get')}cmp r0,#0;beq done;
        ldr r1,[r0,#{STRENGTH_FIELD}];cmp r1,#{len(host.STRENGTHS) - 1};it hi;movhi r1,#0;
        {c('r0', strength_desc)}mov r2,r4;{call('picker_show')}
        done:movs r0,#0;pop {{r4-r6,pc}};'''
    # Roll back RAM value if hal_save fails (fixes halolab-v2 silent mismatch bug).
    codes['hal_pick_strength'] = f'''push {{r4-r7,lr}};mov r4,r0;mov r5,r1;
        cmp r4,#{len(host.STRENGTHS) - 1};bhi fail;
        {call('hal_get')}cmp r0,#0;beq fail;mov r6,r0;
        ldr r7,[r6,#{STRENGTH_FIELD}];str r4,[r6,#{STRENGTH_FIELD}];dmb ish;
        {call('hal_save')}cmp r0,#1;beq ok;
        str r7,[r6,#{STRENGTH_FIELD}];dmb ish;
        cmp r5,#0;beq fail;mov r0,r5;{call('show_error')}
        fail:movs r0,#0;pop {{r4-r7,pc}};
        ok:movs r0,#1;pop {{r4-r7,pc}};'''
    return dict(page_offset=page_offset, state_offset=state_offset, fd_offset=FD_FIELD,
                allocation_size=state_offset + STATE_BYTES, codes=codes)


def finish(plan, f, extension, identifiers):
    ids = plan.alloc(struct.pack(f'<{ROWS}I', *identifiers))
    extension['codes']['hal_open'] = extension['codes']['hal_open'].replace('HAL_IDS;', c('r1', ids))
    for name, source in extension['codes'].items():
        plan.put(f[name], assemble(source, f[name], SIZES[name]))
    plan.features['halation_control'] = dict(
        default=0, page_index=PAGE_INDEX, page_offset=extension['page_offset'],
        state_offset=extension['state_offset'], strength_offset=extension['state_offset'] + STRENGTH_FIELD,
        settings_file='Z30/WL.CFG (tag WLG1)', magic=hex(MAGIC),
        strengths=list(host.STRENGTHS), rows=['Strength'],
        text_slots=dict(title=TITLE_SLOT, root=ROOT_SLOT, labels=LABEL_SLOT, marks=MARK_SLOT, current=CURRENT_SLOT),
        functions={k: hex(f[k] | 1) for k in SIZES}, physical_verified=False)
