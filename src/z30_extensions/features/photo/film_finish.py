# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Film Finish (vignette, light leak, white frame) JPEG post-hook wiring."""
from ...assembly import assemble, constant as c, invoke as n, jump
from . import date_stamp, parallel, pipeline
from .film_finish_payload import CODE, SHA256, SIZE

HOOK_BYTES = 192
GATE_BYTES = 288

# Word offsets inside camera_profile state block (must match camera_profile.c v4).
CS_VIGNETTE_BYTE = 74 * 4  # +296
CS_LEAK_BYTE = 75 * 4      # +300
CS_FRAME_BYTE = 76 * 4     # +304


def _hook_asm(ensure, state_offset, code_addr, par_for=0, alias_fn=0):
    return (
        'push {r4-r7,lr};sub sp,#24;mov r4,r0;mov r5,r1;mov r6,r2;'
        f'{n(ensure)}cmp r0,#0;beq out;'
        f'{c("r1", state_offset)}add r7,r0,r1;'
        f'ldr r0,[r7,#{CS_VIGNETTE_BYTE}];'
        f'ldr r1,[r7,#{CS_LEAK_BYTE}];orr r0,r0,r1;'
        f'ldr r1,[r7,#{CS_FRAME_BYTE}];orr r0,r0,r1;'
        'cmp r0,#0;beq out;'
        'str r4,[sp];str r5,[sp,#4];str r6,[sp,#8];str r7,[sp,#12];'
        + c('r0', (par_for | 1) if par_for else 0) + 'str r0,[sp,#16];'
        + c('r0', (alias_fn | 1) if alias_fn else 0) + 'str r0,[sp,#20];'
        f'mov r0,sp;{c("r12", code_addr | 1)}blx r12;'
        'out:add sp,#24;pop {r4-r7,pc};'
    )


def _gate_asm(hooks):
    sites = ''.join(c('r1', site + 5) + 'cmp r5,r1;beq gate_hit;' for site in date_stamp.CALL_SITES)
    calls = ''.join(f'ldr r0,[sp];mov r1,r4;mov r2,r5;{n(h)}' for h in hooks)
    return (f'push {{r0-r3,r5,lr}};mov r5,lr;{sites}b gate_out;'
            f'gate_hit:{calls}'
            f'gate_out:pop {{r0-r3,r5,lr}};push.w {{r4-r8,lr}};movs r6,#1;mov r5,r0;movs r1,#0;'
            f'.balign 4;ldr.w pc,[pc,#0];.word {date_stamp.RESUME | 1};')


def install_film_finish(plan, downstream=False):
    if len(CODE) != SIZE:
        raise ValueError('film_finish payload is truncated')
    ctrl = plan.features['camera_profile_control']
    ensure = int(plan.features['menu_framework']['functions']['ensure'], 16)
    for site in date_stamp.CALL_SITES:
        if plan.image.read(site, 4) != date_stamp._thumb_bl(site, date_stamp.ENCODE_GATEWAY):
            raise ValueError(f'Unexpected stock encode call at {site:#x}')
    code_addr = plan.alloc(CODE)
    hook_addr = plan.alloc(bytes(HOOK_BYTES))
    par_for = parallel.ensure(plan)
    alias_fn = pipeline.alias_fn(plan)
    plan.put(hook_addr, assemble(_hook_asm(ensure, ctrl['state_offset'], code_addr, par_for, alias_fn),
                                 hook_addr, HOOK_BYTES))
    plan.jpeg_encode_post_hooks = list(getattr(plan, 'jpeg_encode_post_hooks', ())) + [hook_addr]
    info = dict(
        hook=hex(hook_addr | 1),
        payload=hex(code_addr | 1),
        payload_bytes=SIZE,
        payload_sha256=SHA256,
        effects=['vignette', 'light_leak', 'white_frame'],
        pipeline_stage='post_hooks (after halation, before cam-watermark & date-stamp)',
        camera_verified=False,
    )
    from ..card.core_api import owns_gates
    if owns_gates(plan):
        info['gate'] = 'Core pre-JPEG bus (post-pipeline; pending bus slot)'
    elif downstream:
        info['gate'] = 'shared with date-stamp (film-finish before watermark & stamp)'
    else:
        upstream_pre = list(getattr(plan, 'jpeg_encode_hooks', ()))
        hooks = list(pipeline.gate_hooks(plan, upstream_pre)) + list(plan.jpeg_encode_post_hooks)
        entry = plan.alloc(bytes(GATE_BYTES))
        plan.put(entry, assemble(_gate_asm(hooks), entry, GATE_BYTES))
        address, expected, _ = date_stamp.GATE
        plan.edit(address, jump(address, entry, len(expected)),
                  'Film Finish gate at the stock JPEG encode gateway', expected)
        info.update(gate=hex(address), gate_entry=hex(entry | 1), resume=hex(date_stamp.RESUME | 1))
    plan.features['film_finish'] = info
    return info
