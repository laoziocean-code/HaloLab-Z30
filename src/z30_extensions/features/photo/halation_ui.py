# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
"""Halation menu page: highlight-glow strengths (OFF / Low / Medium / High); WL-GLOW.CFG persistence."""
import struct

from ...assembly import assemble, constant as c, invoke as n
from ...host import halation as host
from ..menu.slots import BLOCKS
from ..menu.ui import list_top

PAGE_INDEX = 981
ROWS = 1
STRENGTH_ROW = 0

TITLE_SLOT = BLOCKS['hal_t'][0]
ROOT_SLOT = TITLE_SLOT            # 标题与根页/分类页行标签共用同槽，省出 1 槽
LABEL_SLOT = BLOCKS['hal_l'][0]
MARK_SLOT = BLOCKS['hal_v'][0]
CURRENT_SLOT = BLOCKS['hal_c'][0]

MAGIC = 0x31474C57  # WLG1
STRENGTH_FIELD = 0
FD_FIELD = 4
CODE_FIELD = 8
MS_FIELD = 12
COUNT_FIELD = 16
PAR_FIELD = 20
CALLS_FIELD = 24
SIZE_FIELD = 28
SITE_FIELD = 32
CFG_PAD_FIELD = 36   # always 0 so settings_code enabled_offset check never clashes with ST_CODE
STATE_BYTES = 40

SIZES = dict(
    halation_get=96,
    halation_labels=384,
    halation_open=192,
    halation_action=448,
    halation_select=160,
    halation_save=832,
    halation_restore=768,
    halation_restore_legacy=384,
    halation_close=128,
)

STRENGTH_LABELS = (
    ('OFF', '关闭', '關閉'),
    ('Low', '弱', '弱'),
    ('Medium', '中', '中'),
    ('High', '强', '強'),
)
TITLE = ('高光柔光', '高光柔光')


def prepare(plan, f, resources, allocation_size):
    for name, size in SIZES.items():
        f[name] = plan.alloc(bytes(size))
    page_offset, state_offset = allocation_size, allocation_size + 44
    title = resources.alloc('Halation', TITLE)
    strength_label = resources.alloc('Strength')
    labels = plan.alloc(struct.pack('<1I', strength_label))
    strengths = plan.alloc(struct.pack(
        f'<{len(STRENGTH_LABELS)}I',
        *(resources.alloc(en, (zh_s, zh_t)) for en, zh_s, zh_t in STRENGTH_LABELS),
    ))
    cfg_path = plan.alloc(b'A:\\WL-GLOW.CFG\0')
    call = lambda name: n(f[name])

    from ..sound.settings import settings_code
    persistence = settings_code(
        f, cfg_path,
        state_get='halation_get',
        close='halation_close',
        magic=MAGIC,
        enabled_offset=CFG_PAD_FIELD,
        selected_offset=STRENGTH_FIELD,
        fd_offset=FD_FIELD,
        enabled_max=0,
        selected_max=len(host.STRENGTHS) - 1,
        load_sound=False,
        restore_enabled=True,
    )
    codes = {
        'halation_save': persistence['save_settings'],
        'halation_restore': persistence['restore_settings'],
        'halation_close': persistence['settings_close'],
    }
    codes['halation_get'] = f'''
        push {{r4,lr}};{call('get')}cmp r0,#0;beq done;
        {c('r1', state_offset)}add r0,r0,r1;done:pop {{r4,pc}};
    '''
    codes['halation_labels'] = f'''
        push {{r4-r6,lr}};
        {c('r0', title)}movs r1,#{TITLE_SLOT};movs r2,#0;{call('text')}
        {c('r0', title)}movs r1,#{ROOT_SLOT};movs r2,#0;{call('text')}
        {call('halation_get')}movs r4,#0;cmp r0,#0;beq ready;
        ldr r4,[r0,#{STRENGTH_FIELD}];cmp r4,#{len(host.STRENGTHS) - 1};bhi z4;b c4;z4:movs r4,#0;c4:
      ready:
        {c('r0', labels)}ldr r0,[r0];movs r1,#{LABEL_SLOT};movs r2,#0;{call('text')}
        {c('r0', strengths)}ldr r0,[r0,r4,lsl #2];movs r1,#{MARK_SLOT};movs r2,#0;{call('text')}
        {c('r0', strengths)}ldr r0,[r0,r4,lsl #2];movs r1,#{CURRENT_SLOT};movs r2,#0;{call('text')}
        movs r0,#0;pop {{r4-r6,pc}};
    '''
    codes['halation_open'] = f'''
        push {{r4,lr}};{call('ensure')}cmp r0,#0;beq done;
        {list_top(page_offset)}
        movs r0,#2;{c('r1', PAGE_INDEX)}{n(0x1045F732)}
        {call('get')}{c('r1', page_offset)}add r0,r0,r1;
        HALATION_IDS;ldr r1,[r1];{n(0x1045D54C)}
      done:movs r0,#0;pop {{r4,pc}};
    '''
    codes['halation_action'] = f'''
        push {{r4-r6,lr}};mov r4,r0;
        ldrh r5,[r4,#22];ldrh r0,[r4,#24];add r5,r5,r0;cmp r5,#{STRENGTH_ROW};bhi done;
        {call('halation_get')}cmp r0,#0;beq done;
        ldr r1,[r0,#{STRENGTH_FIELD}];adds r1,#1;cmp r1,#{len(host.STRENGTHS) - 1};bhi z1;b c1;z1:movs r1,#0;c1:str r1,[r0,#{STRENGTH_FIELD}];dmb ish;
        {call('halation_save')}cmp r0,#1;beq redraw;
        mov r0,r4;{call('show_error')}b done;
      redraw:
        {call('halation_labels')}movs r0,#2;{c('r1', PAGE_INDEX)}{n(0x1045F732)}
        mov r0,r4;HALATION_IDS;ldr r1,[r1,r5,lsl #2];{n(0x1045D54C)}
      done:movs r0,#0;pop {{r4-r6,pc}};
    '''
    codes['halation_select'] = f'''
        push {{r4-r6,lr}};mov r5,r0;movs r4,#0;cmp r5,#{len(host.STRENGTHS) - 1};bhi done;
        {call('halation_get')}cmp r0,#0;beq done;mov r6,r0;str r5,[r6,#{STRENGTH_FIELD}];dmb ish;
        {call('halation_save')}movs r4,#1;
      done:mov r0,r4;pop {{r4-r6,pc}};
    '''
    return dict(
        page_offset=page_offset,
        state_offset=state_offset,
        allocation_size=state_offset + STATE_BYTES,
        codes=codes,
    )


def finish(plan, f, extension, identifiers):
    ids = plan.alloc(struct.pack(f'<{ROWS}I', *identifiers))
    for name in ('halation_open', 'halation_action'):
        extension['codes'][name] = extension['codes'][name].replace('HALATION_IDS;', c('r1', ids))
    for name, source in extension['codes'].items():
        plan.put(f[name], assemble(source, f[name], SIZES[name]))
    plan.features['halation_control'] = dict(
        default=0,
        page_index=PAGE_INDEX,
        page_offset=extension['page_offset'],
        state_offset=extension['state_offset'],
        strength_offset=extension['state_offset'] + STRENGTH_FIELD,
        settings_file='WL-GLOW.CFG',
        strength_labels=list(host.STRENGTHS),
        rows=['Strength'],
        restore_policy='First extension-menu initialisation or first photo after power-on; auto-loads WL-GLOW.CFG',
        functions={k: hex(f[k] | 1) for k in SIZES},
        physical_verified=False,
    )
