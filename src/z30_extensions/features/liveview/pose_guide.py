# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Pose Guide live-view overlay hook at GPU submit boundary 0x1055D112.

Draws crisp dashed human-pose guides onto the 720x480 RGBA live-view image
surface (IMAGE_SLOT = 0xC18200C0, below native UI & AF boxes). Never modifies
JPEG or NEF files. Retires and erases its exact pixels immediately whenever
live view is not active or pose is turned OFF.
"""
import struct

from ...assembly import assemble, constant as c, invoke as n, jump
from ...host import pose_guide as host
from ..aspect.mask import (
    IMAGE_SLOT,
    OVERLAY_BUSY,
    PHOTO_BACKEND,
    SNAPSHOT,
    SUBMIT_CONTINUE,
    SUBMIT_EXPECTED,
    SUBMIT_SITE,
    SUBMIT_SIZE,
    UI_SERVICE_PHASE,
    VIEW_KIND,
)
from ..portrait.layout import POSE_BYTE
from .pose_guide_payload import CODE, SHA256, SIZE

ST_LOCK = 12
ST_DRAWN = 16
HOOK_BYTES = 352


def _submit_asm(pose_get, aspect_get, code_addr, tpl_cell):
    asp_load = (
        f'{n(aspect_get)}movs r3,#0;cmp r0,#0;beq pg_asp_ok;'
        f'ldr r3,[r0];cmp r3,#6;it hi;movhi r3,#0;pg_asp_ok:'
        if aspect_get else 'movs r3,#0;'
    )
    return f'''push {{r0-r3,r4-r6,lr}};sub sp,#32;
        {n(pose_get)}cmp r0,#0;beq pg_out;mov r4,r0;
        add r2,r4,#{ST_LOCK};movs r3,#4;
        pg_claim:ldrex r1,[r2];cmp r1,#0;bne pg_busy;
        movs r1,#1;strex r0,r1,[r2];cmp r0,#0;beq pg_claimed;
        subs r3,#1;bne pg_claim;clrex;b pg_out;
        pg_busy:clrex;b pg_out;
        pg_claimed:dmb ish;
        {c('r0', IMAGE_SLOT)}ldr r5,[r0];
        movs r6,#0;
        {c('r1', UI_SERVICE_PHASE)}ldrb r0,[r1];cmp r0,#1;beq pg_ph_ok;cmp r0,#2;bne pg_ctx_done;
        pg_ph_ok:{c('r1', VIEW_KIND)}ldrb r0,[r1];cmp r0,#0;beq pg_vk_ok;cmp r0,#6;bne pg_ctx_done;
        pg_vk_ok:{c('r1', OVERLAY_BUSY[0])}ldr r0,[r1];cmp r0,#0;bne pg_ctx_done;
        {c('r1', OVERLAY_BUSY[1])}ldr r0,[r1];cmp r0,#0;bne pg_ctx_done;
        {c('r1', PHOTO_BACKEND)}ldr r0,[r1];cmp r0,#1;bne pg_ctx_done;
        {c('r1', SNAPSHOT)}ldr r0,[r1];tst r0,#1;beq pg_ctx_done;
        movs r6,#1;
        pg_ctx_done:
        ldr r0,[r4,#{ST_DRAWN}];cmp r0,#0;bne pg_call;
        cmp r6,#0;beq pg_unlock;
        ldr r0,[r4];cmp r0,#0;beq pg_unlock;
        pg_call:
        {asp_load}
        str r4,[sp];
        {c('r1', tpl_cell)}ldr r1,[r1];str r1,[sp,#4];
        str r5,[sp,#8];
        str r3,[sp,#12];
        str r6,[sp,#16];
        movw r1,#{host.CANVAS_W};str r1,[sp,#20];
        movw r1,#{host.CANVAS_H};str r1,[sp,#24];
        {c('r1', POSE_BYTE)}ldrb r1,[r1];and r1,r1,#3;str r1,[sp,#28];
        mov r0,sp;{c('r12', code_addr | 1)}blx r12;
        pg_unlock:movs r0,#0;dmb ish;str r0,[r4,#{ST_LOCK}];
        pg_out:add sp,#32;pop {{r0-r3,r4-r6,lr}};
        push {{r4,r5,r6,lr}};mov r4,r1;mov r5,r0;{n(0x1058217E)}
        {c('r12', SUBMIT_CONTINUE | 1)}bx r12;'''


def add(plan):
    if len(CODE) != SIZE:
        raise ValueError('pose_guide payload is truncated')
    if 'pose_guide_control' not in plan.features:
        raise ValueError('pose-guide requires its menu page (menu_framework)')
    aspect = plan.features.get('aspect_profiles')
    if aspect and (aspect.get('soft_mask') or aspect.get('mask_trial')):
        raise ValueError('pose-guide conflicts with aspect_mask at GPU submit 0x1055D112')
    expected = bytes.fromhex(SUBMIT_EXPECTED)
    if plan.image.read(SUBMIT_SITE, SUBMIT_SIZE) != expected:
        raise ValueError(f'Unexpected stock code at GPU submit {SUBMIT_SITE:#x}')

    pose_get = int(plan.features['pose_guide_control']['functions']['pose_get'], 16) & ~1
    aspect_get = (int(aspect['functions']['aspect_get'], 16) & ~1) if aspect else 0

    tpl_bytes = host.pack_templates()
    plan.alloc(bytes(-plan.address % 4))
    tpl_addr = plan.alloc(tpl_bytes)
    plan.alloc(bytes(-plan.address % 4))
    tpl_cell = plan.alloc(struct.pack('<I', tpl_addr))
    plan.pose_tpl_cell = tpl_cell
    code_addr = plan.alloc(CODE)
    hook_addr = plan.alloc(bytes(HOOK_BYTES))
    plan.put(hook_addr, assemble(_submit_asm(pose_get, aspect_get, code_addr, tpl_cell),
                                 hook_addr, HOOK_BYTES))
    plan.edit(SUBMIT_SITE, jump(SUBMIT_SITE, hook_addr, SUBMIT_SIZE),
              'Pose Guide live-view overlay at GPU submit boundary', expected)

    plan.features['pose_guide'] = dict(
        submit_site=hex(SUBMIT_SITE),
        submit_hook=hex(hook_addr | 1),
        payload=hex(code_addr | 1),
        payload_bytes=SIZE,
        payload_sha256=SHA256,
        template_table=hex(tpl_addr),
        template_cell=hex(tpl_cell),
        template_bytes=len(tpl_bytes),
        image_slot=hex(IMAGE_SLOT),
        poses=list(host.POSE_NAMES),
        orientations=list(host.ORIENT_NAMES),
        camera_verified=False,
        limitations=[
            'Live-view RGBA overlay only; never modifies JPEG or NEF output.',
            'Experimental IMAGE_SLOT surface ownership; physical Z30 flicker/lifecycle check pending.',
        ],
    )
    return plan.features['pose_guide']
