# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""MF07 non-CPU lens stock focus-point colour feedback (green when confirmed).

Hooks the final AF/MF frame style tail call at 0x1039CB18 (verified in upstream
tools/build_mf_log.py on Nikon Z30 C 1.20) and reads the shared rangefinder
interface (features/photo/mf_rangefinder.py). Leaves autofocus modes and the
original style argument passed to 0x1039D517 completely untouched.
"""

from ...assembly import assemble, constant as c, invoke as n, jump
from . import mf_rangefinder as mf

SITE = 0x1039CB18
STOCK = bytes.fromhex('807abde8f05f00f0fabc')
TAIL = 0x1039D517
FRAME_INFO = 0xC181A27C
FOCUS_MODE = 0xC237C7F9
PLAYBACK_FLAG = 0xC2502438
MENU_FLAG = 0xC18292AC
UI_PHASE = 0xC181F6FC
CLOCK = 0xC18EB098
POINT_XY = 0xC21A243E
FRESH_MS = 120
HOOK_BYTES = 288


def build_hook_asm(read_fn, get_state_fn):
    """Build Thumb-2 assembly for the 0x1039CB18 focus-point colour hook."""
    return f"""
        mov r4,r0;ldrb r0,[r4,#10];
        push {{r0,r1}};
        {n(get_state_fn)}
        cmp r0,#0;beq skip_off;
        ldr r1,[r0,#0];cmp r1,#1;bne skip_off;
        pop {{r0,r1}};
        {c('r1', FRAME_INFO)}ldrb r2,[r1,#9];ldrb r3,[r1,#2];
        cmp r3,#7;bhi done;cmp r2,#26;blo done;cmp r2,#27;bhi done;
        ldr r2,[r1,#0x54];cmp r2,#0;bne done;
        ldrb r2,[r4,#11];cmp r2,#1;bne done;
        cmp r0,#1;beq style_ok;cmp r0,#4;bne done;
        style_ok:
        {c('r1', FOCUS_MODE)}ldrb r1,[r1];cmp r1,#0;bne done;
        {c('r1', PLAYBACK_FLAG)}ldrh r1,[r1];cmp r1,#0;bne done;
        {c('r1', MENU_FLAG)}ldrb r1,[r1];cmp r1,#0;bne done;
        {c('r1', UI_PHASE)}ldrb r1,[r1];subs r1,#1;cmp r1,#1;bhi done;
        sub sp,#{mf.SAMPLE_BYTES + 4};
        str r0,[sp,#{mf.SAMPLE_BYTES}];
        mov r0,sp;{n(read_fn)}
        cmp r0,#{mf.CONFIRMED};bne restore_sp;
        {c('r1', CLOCK)}ldr r1,[r1];ldr r2,[sp,#{mf.MS}];subs r2,r1,r2;cmp r2,#{FRESH_MS};bhi restore_sp;
        ldr r1,[sp,#{mf.XY}];{c('r2', POINT_XY)}ldrh r3,[r2];ldrh r2,[r2,#2];
        orr r3,r3,r2,lsl #16;cmp r1,r3;bne restore_sp;
        movs r1,#2;strb r1,[r4,#10];
        restore_sp:
        ldr r0,[sp,#{mf.SAMPLE_BYTES}];
        add sp,#{mf.SAMPLE_BYTES + 4};
        b done;
        skip_off:
        pop {{r0,r1}};
        done:
        pop.w {{r4-r12,lr}};
        {c('r3', TAIL)}bx r3;
    """


def add(plan):
    """Install the MF07 focus-green hook after the menu framework."""
    if not getattr(plan, 'card', False):
        raise ValueError('mf-focus-green requires an SD card build')
    if not hasattr(plan, 'mfgreen_get'):
        raise ValueError('mf-focus-green menu page was not registered')
    if plan.image.read(SITE, len(STOCK)) != STOCK:
        raise ValueError('Unexpected stock instructions at 0x1039CB18')
    read_fn = mf.add(plan)
    hook = plan.alloc(bytes(HOOK_BYTES))
    plan.put(hook, assemble(build_hook_asm(read_fn, plan.mfgreen_get), hook, HOOK_BYTES))
    plan.edit(SITE, jump(SITE, hook, len(STOCK)), 'MF07 stock MF focus-point green feedback', STOCK)
    plan.features['mf_focus_green'] = dict(
        site=hex(SITE),
        hook=hex(hook | 1),
        read_fn=hex(read_fn | 1),
        fresh_ms=FRESH_MS,
        camera_verified=False,
    )
    return hook
