# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Runtime MIPU tone-bundle switch (SDR / HLG / N-Log) for Z30 C 1.20 movie mode.

Reads the live Tone mode option lock-free via plan.tonemode_get (zero SD I/O):
  UI choice 0 = SDR   -> MIPU bundle selector 0 (stock)
  UI choice 1 = HLG   -> MIPU bundle selector 2 (0x11801170, BT.2020)
  UI choice 2 = N-Log -> MIPU bundle selector 1 (0x11801130, BT.2020)

Only acts when movie mode RAM (0xC2501718) == 2 (2 = Movie, 1 = Photo).
Uses edge-triggered MIPU rebuilds ([r4+0x14]=1, [r4+0x15]=0) ONLY on actual
selector transitions (SDR <-> HLG <-> N-Log, or Movie -> Photo return to SDR)
so steady-state live view preserves stock ping-pong scheduling while photo mode
always gets one clean hardware SDR table reload with zero stale N-Log gamma lift.
"""

import struct
from ...assembly import assemble, invoke

MOVIE_MODE_RAM = 0xC2501718
JOB_PREP_SITE = 0x10139A40
JOB_PREP_RESUME = 0x10139A48
JOB_PREP_STOCK = bytes.fromhex('046a054603682360')
MIPU_TBL_SITE = 0x101C046C
MIPU_TBL_RESUME = 0x101C0474
MIPU_TBL_STOCK = bytes.fromhex('0446806a04f1a403')
JUMP_PREFIX = bytes.fromhex('dff800f0')
HOOK_SIZE = 160


def add(plan):
    if not hasattr(plan, 'tonemode_get'):
        raise ValueError('tone-mode hooks require the tone_mode_ui menu page')
    im = plan.image
    if im.read(JOB_PREP_SITE, len(JOB_PREP_STOCK)) != JOB_PREP_STOCK:
        raise ValueError(f'Unexpected stock MIPU job prep at {JOB_PREP_SITE:#x}')
    if im.read(MIPU_TBL_SITE, len(MIPU_TBL_STOCK)) != MIPU_TBL_STOCK:
        raise ValueError(f'Unexpected stock MIPU table entry at {MIPU_TBL_SITE:#x}')

    last_sel = plan.alloc(bytes(4))
    hook1 = plan.alloc(bytes(HOOK_SIZE))
    hook2 = plan.alloc(bytes(HOOK_SIZE))

    # Hook 1 (JOB_PREP_SITE 0x10139A40): set [job[0]+0x7b]=1 ONLY when in movie mode
    # (MOVIE_MODE_RAM == 2) and choice in {1, 2}. Otherwise explicitly clear [job[0]+0x7b]=0
    # so photo mode and SDR never leak stale log flags.
    src1 = (
        'ldr r4,[r0,#0x20];mov r5,r0;ldr r3,[r0];str r3,[r4];'
        'cbz r3,jp_done;'
        'push {r0-r3,r12,lr};'
        f'ldr r1,={MOVIE_MODE_RAM};ldr r2,[r1];cmp r2,#2;bne jp_clr;'
        f'{invoke(plan.tonemode_get)}'
        'cmp r0,#0;beq jp_clr;'
        'ldr r1,[r0];cmp r1,#0;beq jp_clr;cmp r1,#2;bhi jp_clr;'
        'ldr r3,[sp,#12];movs r2,#1;strb.w r2,[r3,#0x7b];b jp_pop;'
        'jp_clr:ldr r3,[sp,#12];movs r2,#0;strb.w r2,[r3,#0x7b];'
        f'jp_pop:pop {{r0-r3,r12,lr}};jp_done:ldr.w pc,={JOB_PREP_RESUME | 1};'
    )

    # Hook 2 (MIPU_TBL_SITE 0x101C046C): map UI (0=SDR, 1=HLG, 2=N-Log) -> selector (0, 2, 1).
    # Gated strictly on MOVIE_MODE_RAM (0xC2501718) == 2 (NOTE: PHOTO_BACKEND 0xC181B278 is
    # also 1 during movie live view, so NEVER gate on PHOTO_BACKEND here).
    # Edge-triggered rebuild:
    # - In movie steady state (sel == last_sel != 0): keep [ctx+8]=sel, leave [r4+0x14..0x15]
    #   untouched so stock ping-pong bank scheduling runs undisturbed (no blackouts).
    # - In movie mode on any real transition (sel != last_sel): write [ctx+8]=sel, update
    #   last_sel=sel, and force ONE clean full rebuild ([r4+0x14]=1, [r4+0x15]=0).
    # - When leaving movie mode for photo mode (MOVIE_MODE_RAM != 2): clear last_sel=0 and
    #   [ctx+8]=0 ONLY; NEVER touch [r4+0x14..0x15] in photo mode so stock photo ping-pong
    #   bank scheduling is never reset (prevents v8-like bright yellow/green bank mismatch).
    src2 = (
        'mov r4,r0;ldr r0,[r0,#0x28];'
        'cbz r0,mt_done;'
        'push {r0-r2,r12,lr};'
        f'ldr r1,={MOVIE_MODE_RAM};ldr r2,[r1];cmp r2,#2;bne mt_photo;'
        f'{invoke(plan.tonemode_get)}'
        'movs r2,#0;cbz r0,mt_have;'
        'ldr r2,[r0];cmp r2,#2;it hi;movhi r2,#0;'
        'mt_have:cbz r2,mt_sel;eor r2,r2,#3;'
        f'mt_sel:ldr r1,={last_sel};ldr r0,[r1];'
        'cmp r2,#0;bne mt_nonzero;cmp r0,#0;beq mt_pop;b mt_rebuild;'
        'mt_nonzero:cmp r2,r0;bne mt_rebuild;'
        'ldr r0,[sp,#0];strb r2,[r0,#8];b mt_pop;'
        'mt_rebuild:str r2,[r1];ldr r0,[sp,#0];strb r2,[r0,#8];'
        'movs r2,#1;strh r2,[r4,#0x14];b mt_pop;'
        f'mt_photo:ldr r1,={last_sel};ldr r0,[r1];cbz r0,mt_pop;'
        'movs r2,#0;str r2,[r1];ldr r0,[sp,#0];strb r2,[r0,#8];'
        f'mt_pop:pop {{r0-r2,r12,lr}};mt_done:add.w r3,r4,#0xa4;ldr.w pc,={MIPU_TBL_RESUME | 1};'
    )

    plan.put(hook1, assemble(src1, hook1, HOOK_SIZE))
    plan.put(hook2, assemble(src2, hook2, HOOK_SIZE))
    plan.edit(
        JOB_PREP_SITE,
        JUMP_PREFIX + struct.pack('<I', hook1 | 1),
        'tone-mode: set [job[0]+0x7b]=1 for HLG/N-Log in movie mode',
        JOB_PREP_STOCK,
    )
    plan.edit(
        MIPU_TBL_SITE,
        JUMP_PREFIX + struct.pack('<I', hook2 | 1),
        'tone-mode: apply SDR/HLG/N-Log MIPU bundle selector in movie mode',
        MIPU_TBL_STOCK,
    )
    plan.features['tone_mode'] = dict(
        job_prep=hex(hook1 | 1),
        mipu_tbl=hex(hook2 | 1),
        last_sel=hex(last_sel),
        tonemode_get=hex(plan.tonemode_get | 1),
        movie_mode_ram=hex(MOVIE_MODE_RAM),
        selector_map={'0': '0 (SDR)', '1': '2 (HLG)', '2': '1 (N-Log)'},
    )
