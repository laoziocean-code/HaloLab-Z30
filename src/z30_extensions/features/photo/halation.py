# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
"""In-camera highlight soft-glow & warm halation before the stock JPEG encoder.

Hooks the stock JPEG encode gateway 0x10096EE6 at its five capture-context
call sites (shared with photo-lut, film-grain and date-stamp in strict order:
photo-lut -> halation -> film-grain -> date-stamp).
"""
from ...assembly import assemble, constant as c, invoke as n, jump
from ...host import halation as host
from . import date_stamp
from .halation_payload import CODE, SHA256, SIZE

MS_CLOCK = 0xC18EB098
HOOK_BYTES = 256
GATE_BYTES = 288


def _hook(ensure, state_offset, buf, code, popup_state=None):
    """halation_hook(args, ctx, lr): ensure state restored on first shot, skip fast when OFF."""
    pop_refresh = (
        f'{c("r0", popup_state)}ldr r1,[r0];cmp r1,#0;beq out;'
        f'{c("r1", MS_CLOCK)}ldr r1,[r1];str r1,[r0,#4];'
        if popup_state else ''
    )
    return (f'push {{r4-r7,lr}};sub sp,#20;mov r4,r0;mov r5,r1;mov r6,r2;'
            f'{n(ensure)}cmp r0,#0;beq out;'
            + c('r1', state_offset) + 'add r7,r0,r1;'
            'ldr r0,[r7];cmp r0,#0;beq out;'
            'str r4,[sp];str r5,[sp,#4];str r6,[sp,#8];str r7,[sp,#12];'
            + c('r0', buf) + 'str r0,[sp,#16];'
            'mov r0,sp;' + c('r12', code | 1) + 'blx r12;'
            + pop_refresh
            + 'out:add sp,#20;pop {r4-r7,pc};')


def gate_call(hook):
    """Gate fragment: r4 = capture context, r5 = lr of the encode call, [sp] = saved r0."""
    return f'ldr r0,[sp];mov r1,r4;mov r2,r5;{n(hook)}'


def _gate(hook, upstream_hooks=()):
    sites = ''.join(c('r1', site + 5) + 'cmp r5,r1;beq gate_hit;' for site in date_stamp.CALL_SITES)
    before = ''.join(date_stamp.gate_call(u) for u in upstream_hooks)
    return (f'push {{r0-r3,r5,lr}};mov r5,lr;{sites}b gate_out;'
            f'gate_hit:{before}{gate_call(hook)}'
            f'gate_out:pop {{r0-r3,r5,lr}};push.w {{r4-r8,lr}};movs r6,#1;mov r5,r0;movs r1,#0;'
            f'.balign 4;ldr.w pc,[pc,#0];.word {date_stamp.RESUME | 1};')


def add(plan, downstream=False):
    """downstream=True: film-grain or date-stamp follows and installs the shared gate."""
    if len(CODE) != SIZE:
        raise ValueError('halation payload is truncated')
    control = plan.features['halation_control']
    ensure = int(plan.features['menu_framework']['functions']['ensure'], 16)
    for site in date_stamp.CALL_SITES:
        if plan.image.read(site, 4) != date_stamp._thumb_bl(site, date_stamp.ENCODE_GATEWAY):
            raise ValueError(f'Unexpected stock encode call at {site:#x}')
    buf = plan.alloc(bytes(host.MAX_GRID_BYTES))
    code = plan.alloc(CODE)
    hook = plan.alloc(bytes(HOOK_BYTES))
    plut = plan.features.get('photo_lut')
    popup_state = int(plut['popup_state'], 16) if plut and 'popup_state' in plut else None
    plan.put(hook, assemble(_hook(ensure, control['state_offset'], buf, code, popup_state), hook, HOOK_BYTES))
    report = dict(
        hook=hex(hook | 1),
        payload=hex(code | 1),
        payload_bytes=SIZE,
        payload_sha256=SHA256,
        buffer=hex(buf),
        buffer_bytes=host.MAX_GRID_BYTES,
        strength_levels=list(host.STRENGTHS[1:]),
        call_sites=[hex(site) for site in date_stamp.CALL_SITES],
        source='modules/halation/halation.c (1/16 downsampled 2-pass symmetric EMA + 5x5 YCbCr soft glow)',
        camera_verified=False,
        limitations=[
            'Main JPEG image only (JPEG or RAW+JPEG); NEF sensor data is never altered.',
            'Auto-restores saved WL-GLOW.CFG on first extension-menu open or first photo after power-on.',
            'Skips frames whose 1/16 highlight grid exceeds 81,920 bytes.',
        ],
    )
    if downstream:
        report['gate'] = 'shared with downstream pixel hook (halation before grain/stamp)'
    else:
        upstream = date_stamp.upstream_gate_hooks(plan, 'photo_lut')
        entry = plan.alloc(bytes(GATE_BYTES))
        plan.put(entry, assemble(_gate(hook, upstream), entry, GATE_BYTES))
        address, expected, _ = date_stamp.GATE
        plan.edit(address, jump(address, entry, len(expected)),
                  'Halation gate at the stock JPEG encode gateway', expected)
        report.update(gate=hex(address), gate_entry=hex(entry | 1), resume=hex(date_stamp.RESUME | 1),
                      photo_lut_first=bool(upstream))
    plan.features['halation'] = report
    return report
