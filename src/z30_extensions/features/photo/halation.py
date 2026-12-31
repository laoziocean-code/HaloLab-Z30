# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""In-camera highlight soft-glow & warm halation before the stock JPEG encoder.

Hooks the stock JPEG encode gateway 0x10096EE6 via plan.jpeg_encode_post_hooks
so it runs strictly after the fused dual-core pipeline stages (skin-soften ->
soft-focus -> photo-lut -> film-grain) and before date-stamp.
"""
from ...assembly import assemble, constant as c, invoke as n, jump
from ...host import halation as host
from . import date_stamp, parallel, pipeline
from .halation_payload import CODE, SHA256, SIZE

HOOK_BYTES = 256
GATE_BYTES = 288


def _hook(ensure, state_offset, buf, code, par_for=0, alias_fn=0, busy=0):
    """halation_hook(args, ctx, lr): fast-path return when strength == OFF."""
    return (f'push {{r4-r7,lr}};sub sp,#28;mov r4,r0;mov r5,r1;mov r6,r2;'
            f'{n(ensure)}cmp r0,#0;beq out;'
            + c('r1', state_offset) + 'add r7,r0,r1;'
            'ldr r0,[r7];cmp r0,#0;beq out;'
            'str r4,[sp];str r5,[sp,#4];str r6,[sp,#8];str r7,[sp,#12];'
            + c('r0', buf) + 'str r0,[sp,#16];'
            + c('r0', (par_for | 1) if par_for else 0) + 'str r0,[sp,#20];'
            + c('r0', (alias_fn | 1) if alias_fn else 0) + 'str r0,[sp,#24];'
            + parallel.busy_open(busy) + 'mov r0,sp;'
            + c('r12', code | 1) + 'blx r12;'
            + parallel.busy_close(busy) +
            'out:add sp,#28;pop {r4-r7,pc};')


def gate_call(hook):
    """Gate fragment: r4 = capture context, r5 = lr of the encode call, [sp] = saved r0."""
    return f'ldr r0,[sp];mov r1,r4;mov r2,r5;{n(hook)}'


def _gate(hooks):
    sites = ''.join(c('r1', site + 5) + 'cmp r5,r1;beq gate_hit;' for site in date_stamp.CALL_SITES)
    calls = ''.join(gate_call(h) for h in hooks)
    return (f'push {{r0-r3,r5,lr}};mov r5,lr;{sites}b gate_out;'
            f'gate_hit:{calls}'
            f'gate_out:pop {{r0-r3,r5,lr}};push.w {{r4-r8,lr}};movs r6,#1;mov r5,r0;movs r1,#0;'
            f'.balign 4;ldr.w pc,[pc,#0];.word {date_stamp.RESUME | 1};')


def add(plan, downstream=False):
    """downstream=True: date-stamp follows and installs the shared gate."""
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
    busy = parallel.busy(plan)
    par_for = parallel.ensure(plan)
    alias_fn = pipeline.alias_fn(plan)
    plan.put(hook, assemble(_hook(ensure, control['state_offset'], buf, code, par_for, alias_fn, busy), hook, HOOK_BYTES))
    plan.jpeg_encode_post_hooks = list(getattr(plan, 'jpeg_encode_post_hooks', ())) + [hook]
    upstream_pre = list(getattr(plan, 'jpeg_encode_hooks', ()))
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
        pipeline_stage='post_hooks (after fused pipeline, before date-stamp)',
        photo_lut_first='photo_lut' in plan.features,
        film_grain_first='film_grain' in plan.features,
        limitations=[
            'Main JPEG image only (JPEG or RAW+JPEG); NEF sensor data is never altered.',
            'Auto-restores saved WL.CFG (tag WLG1) on first extension-menu open or first photo after power-on.',
            'Skips frames whose 1/16 highlight grid exceeds 81,920 bytes.',
            'Fixed warm highlight glow (Cb-, Cr+); disable for monochrome profiles such as HP5 400.',
        ],
    )
    from ..card.core_api import owns_gates
    if owns_gates(plan):
        report['gate'] = 'Core pre-JPEG bus (post-pipeline; pending bus slot)'
    elif downstream:
        report['gate'] = 'shared with date-stamp (halation before stamp)'
    else:
        hooks = list(pipeline.gate_hooks(plan, upstream_pre)) + list(plan.jpeg_encode_post_hooks)
        entry = plan.alloc(bytes(GATE_BYTES))
        plan.put(entry, assemble(_gate(hooks), entry, GATE_BYTES))
        address, expected, _ = date_stamp.GATE
        plan.edit(address, jump(address, entry, len(expected)),
                  'Halation gate at the stock JPEG encode gateway', expected)
        report.update(gate=hex(address), gate_entry=hex(entry | 1), resume=hex(date_stamp.RESUME | 1))
    plan.features['halation'] = report
    return report
