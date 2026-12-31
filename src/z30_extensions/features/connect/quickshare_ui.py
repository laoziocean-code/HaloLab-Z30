# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Production Quick Share menu pages (no research/debug rows).

  - qshare (1007): 3 clean rows — Phone, Send newest, Result
  - qsph   (1008): 7 saved phone slots read from Z30/PHONE.TXT
  - Playback i-menu row: sends the photo currently displayed in playback.
"""

import struct
from types import SimpleNamespace

from ...assembly import assemble, constant as c, invoke as n
from ..menu.layout import EMPTY_SLOT
from ..menu.page import ListPage, Row, own_slots
from ..menu.slots import shared
from . import quickshare as qs

PAGE_INDEX, PHONES_INDEX = 1007, 1008
PAGE = ListPage(
    'qshare',
    PAGE_INDEX,
    'Quick Share',
    [
        Row('Phone'),
        Row('Send newest'),
        Row('Result'),
    ],
    slots=own_slots('quickshare'),
    wide=True,
)
PHONES = ListPage(
    'qsph',
    PHONES_INDEX,
    'Phone',
    [Row(str(i + 1)) for i in range(qs.PHONE_ROWS)],
    slots=(EMPTY_SLOT, EMPTY_SLOT),
    wide=True,
    ring_slots=shared('page_rows2', 'qsph'),
)

PLAYBACK_MENU, PLAYBACK_ROWS = 0xC183F468 + 0x2D * 44, 13
PLAYBACK_BACK, PLAYBACK_BACK_EVENT, PLAYBACK_OK = 0x1051DDA6, 0x24F, {0x256, 0x25B, 0x27E}
TEXT_ROW, UTF16_ROW = 0x1200, 0x3000


def _call(plan, name):
    return n(int(plan.features['quick_share']['functions'][name], 16))


def prepare_phones(plan, f, resources, allocation_size):
    state, sizes = int(plan.features['quick_share']['state'], 16), PHONES.reserve(plan, f)
    text = lambda row: c('r0', state + qs.PHONE_LIST + row * qs.ROW_BYTES)
    return PHONES.prepare(
        plan,
        f,
        resources,
        allocation_size,
        sizes=sizes,
        summary=text(0),
        before_open=f'push {{r0,r1}};{_call(plan, "start_phones")}pop {{r0,r1}};',
        guard=f'mov r0,r5;{_call(plan, "pick_phone")}cmp r0,#0;beq done;',
        commit='movs r0,#1;',
        rows={row: dict(value=text(row), ascii=True) for row in range(PHONES.ROWS)},
    )


def prepare(plan, f, resources, allocation_size):
    info = plan.features['quick_share']
    sizes = PAGE.reserve(plan, f)
    redraw = f'mov r0,r4;{n(f["render"])}{c("r0", 0x10453AC3)}movs r1,#3;movs r2,#7;{n(0x10453FAC)}'
    ok = resources.alloc('OK')
    return PAGE.prepare(
        plan,
        f,
        resources,
        allocation_size,
        sizes=sizes,
        summary=c('r0', ok),
        rows={
            0: dict(
                value=c('r0', int(info['state'], 16) + qs.PHONE_TEXT),
                ascii=True,
                action=n(f['qsph_open']),
            ),
            1: dict(action=_call(plan, 'start_connect') + redraw),
            2: dict(value=c('r0', int(info['status'], 16)), ascii=True, action=redraw),
        },
    )


def install_playback_row(plan, f, page, menu, extra_page=None, extra_fn=None):
    """Append Quick Share (and optionally HaloLab 5G STA wake-up) to the stock playback i menu."""
    from ..menu import text as ui_text

    im = plan.image
    source = im.rom(im.words(PLAYBACK_MENU + 40, 1)[0])
    header = im.words(source, 7)
    if im.words(PLAYBACK_MENU, 1)[0] != 0x2D0003 or header[5] != 7 << 16 | PLAYBACK_ROWS:
        raise ValueError('Unexpected stock playback i menu')
    stock = im.read(header[3], PLAYBACK_ROWS * 28)
    table = im.words(header[4], 1)[0]

    def make_events(target_fn_call):
        stub = plan.alloc(bytes(48))
        plan.put(
            stub,
            assemble(
                f'push {{r3,lr}};{target_fn_call}pop {{r3,lr}};{c("r12", PLAYBACK_BACK | 1)}bx r12;',
                stub,
                48,
            ),
        )
        words, seen = [], set()
        for k in range(64):
            event, handler, predicate, destination = im.words(table + 16 * k, 4)
            if event in PLAYBACK_OK:
                handler, predicate = stub | 1, 0
                seen.add(event)
            elif event == PLAYBACK_BACK_EVENT and handler == PLAYBACK_BACK | 1:
                seen.add(event)
            words += (event, handler, predicate, destination)
            if event == 0x31E:
                break
        if words[-4] != 0x31E or seen != PLAYBACK_OK | {PLAYBACK_BACK_EVENT}:
            raise ValueError('Unexpected stock playback i menu events')
        return stub, plan.alloc(struct.pack(f'<{len(words)}I', *words))

    send, events = make_events(_call(plan, 'playback'))
    added_slots = [(page['root_slot'], menu['ids'][0])]
    dispatch_entries = [events]
    extra_stub = None
    if extra_page is not None and extra_fn is not None and len(menu['ids']) >= 2:
        extra_stub, extra_events = make_events(n(extra_fn))
        added_slots.append((extra_page['root_slot'], menu['ids'][1]))
        dispatch_entries.append(extra_events)

    rows = [
        plan.alloc(
            stock
            + b''.join(
                struct.pack('<7I', slot, 0xFFFF, 0xFFFF, 3, flags, 0xFFFF, ident)
                for slot, ident in added_slots
            )
        )
        for flags in (TEXT_ROW, UTF16_ROW)
    ]
    ui_text.configure_entry(plan, f, *rows, menu['select'])
    dispatch = plan.alloc(im.read(header[4], PLAYBACK_ROWS * 4) + struct.pack(f'<{len(dispatch_entries)}I', *dispatch_entries))
    plan.edit(source + 12, struct.pack('<2I', rows[0], dispatch), 'Quick Share: playback i menu rows')
    plan.edit(source + 20, struct.pack('<I', header[5] + len(added_slots)), 'Quick Share: playback i menu row count')
    plan.features['quick_share_playback'] = dict(
        page=hex(PLAYBACK_MENU),
        row=PLAYBACK_ROWS,
        control_id=menu['ids'][0],
        label_slot=page['root_slot'],
        events=hex(events),
        send=hex(send | 1),
        hlsta_row=(PLAYBACK_ROWS + 1) if extra_stub else None,
        hlsta_wake=hex(extra_stub | 1) if extra_stub else None,
        camera_verified=False,
    )


def finish(plan, f, extension, identifiers):
    plan.features['quick_share_control'] = dict(PAGE.finish(plan, f, extension, identifiers), camera_verified=False)


def finish_phones(plan, f, extension, identifiers):
    plan.features['quick_share_phones'] = dict(PHONES.finish(plan, f, extension, identifiers), camera_verified=False)


PHONES_PAGE = SimpleNamespace(PAGE_INDEX=PHONES_INDEX, PAGE=PHONES, prepare=prepare_phones, finish=finish_phones)
