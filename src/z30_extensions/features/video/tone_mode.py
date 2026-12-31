# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Runtime MIPU tone-bundle switch (SDR / HLG / N-Log) for Z30 C 1.20 movie mode.

Reads the live Tone mode option lock-free via plan.tonemode_get (zero SD I/O):
  UI choice 0 = SDR   -> MIPU bundle selector 0 (stock)
  UI choice 1 = HLG   -> MIPU bundle selector 2 (0x11801170, BT.2020)
  UI choice 2 = N-Log -> MIPU bundle selector 1 (0x11801130, BT.2020)

# Only enables a non-SDR bundle in movie mode. When leaving movie mode or returning to SDR
# from HLG or N-Log, forces one clean rebuild ([r4+0x14]=1, [r4+0x15]=0) so the
# stock SDR tables are restored immediately without leaving stale log tables.
"""

import struct
from ...assembly import assemble, constant as c, invoke

MOVIE_MODE_RAM = 0xC2501718
# Property 0x181e can still be 2 in photo mode. Check the shooting-mode byte
# used by the stock button dispatcher as well (also used by fn_zebra).
SHOOT_MOVIE = 0xC2016A68 + 0x44
JOB_PREP_SITE = 0x10139A40
JOB_PREP_RESUME = 0x10139A48
JOB_PREP_STOCK = bytes.fromhex('046a054603682360')
MIPU_TBL_SITE = 0x101C046C
MIPU_TBL_RESUME = 0x101C0474
MIPU_TBL_STOCK = bytes.fromhex('0446806a04f1a403')
JUMP_PREFIX = bytes.fromhex('dff800f0')
HOOK_SIZE = 160
PC_GUARD_SIZE = 384
LAST_SEL = 12   # volatile word in menu RAM block, outside WTM1
SAVED_PC = 16   # volatile word: bit0=valid, bits8..15=orig_0c20, bits16..23=orig_0c1f

# Stock Z30 C 1.20 Movie Picture Control & UI readiness addresses.
# Movie Picture Control = AUTO (via 0x0C20=1 Same as photo when photo PC is AUTO)
# conflicts with the stock N-Log/HLG MIPU tone bundle and compresses Y to 1/4.
# Locking 0x0C20=0 (independent movie PC) + 0x0C1F=1 (STANDARD) fixes movie N-Log/HLG
# without touching photo Picture Control (0x0526).
MS_CLOCK = 0xC18EB098
VG_UI_PHASE = 0xC181F6FC
VG_VIEW_KIND = 0xC18292AC
AF_WORKING = 0xC237F680
PROP_GET = 0x10465984
PROP_SET = 0x10465990
MOVIE_PC_SAME_KEY = 0x0C20
MOVIE_PC_KEY = 0x0C1F
MOVIE_PC_STANDARD = 1
BOOT_GUARD_MS = 2500


def add(plan):
    if not hasattr(plan, 'tonemode_get'):
        raise ValueError('tone-mode hooks require the tone_mode_ui menu page')
    im = plan.image
    if im.read(JOB_PREP_SITE, len(JOB_PREP_STOCK)) != JOB_PREP_STOCK:
        raise ValueError(f'Unexpected stock MIPU job prep at {JOB_PREP_SITE:#x}')
    if im.read(MIPU_TBL_SITE, len(MIPU_TBL_STOCK)) != MIPU_TBL_STOCK:
        raise ValueError(f'Unexpected stock MIPU table entry at {MIPU_TBL_SITE:#x}')

    hook1 = plan.alloc(bytes(HOOK_SIZE))
    hook2 = plan.alloc(bytes(HOOK_SIZE))
    pc_guard = plan.alloc(bytes(PC_GUARD_SIZE))

    # Hook 1 (JOB_PREP_SITE 0x10139A40): set [job[0]+0x7b]=1 when movie && choice in {1, 2}.
    # Strictly matches upstream 4b71619 (refs #163): gate on BOTH MOVIE_MODE_RAM==2 and SHOOT_MOVIE!=0.
    src1 = (
        'ldr r4,[r0,#0x20];mov r5,r0;ldr r3,[r0];str r3,[r4];'
        'cbz r3,jp_done;'
        'push {r0-r3,r12,lr};'
        f'ldr r1,={MOVIE_MODE_RAM};ldr r2,[r1];cmp r2,#2;bne jp_sdr;'
        f'ldr r1,={SHOOT_MOVIE};ldrb r2,[r1];cbz r2,jp_sdr;'
        f'{invoke(plan.tonemode_get)}'
        'cbz r0,jp_sdr;ldr r1,[r0];subs r1,#1;cmp r1,#1;bhi jp_sdr;'
        'ldr r3,[sp,#12];movs r2,#1;b jp_write;'
        # Reused jobs can still carry our movie flag. Preserve other stock values.
        'jp_sdr:ldr r3,[sp,#12];ldrb.w r2,[r3,#0x7b];cmp r2,#1;bne jp_pop;movs r2,#0;'
        'jp_write:strb.w r2,[r3,#0x7b];'
        f'jp_pop:pop {{r0-r3,r12,lr}};jp_done:ldr.w pc,={JOB_PREP_RESUME | 1};'
    )

    # Hook 2 (MIPU_TBL_SITE 0x101C046C): map UI (0=SDR, 1=HLG, 2=N-Log) -> selector (0, 2, 1).
    # Strictly matches upstream 4b71619 (refs #163):
    # - Keep stock SDR completely untouched while last_sel == 0.
    # - While active in movie mode (HLG/N-Log), write [ctx+8]=sel and [r4+0x14]=1, [r4+0x15]=0
    #   on every call (matching device-verified v9/v10b) so re-init never misses a full rebuild.
    # - When leaving movie mode or returning to SDR with last_sel != 0, force ONE clean rebuild
    #   to selector 0 and clear last_sel=0 so photo mode immediately restores stock SDR tables.
    src2 = (
        'mov r4,r0;ldr r0,[r0,#0x28];'
        'cbz r0,mt_done;'
        'push {r0-r2,r12,lr};'
        f'{invoke(plan.tonemode_get)}cbz r0,mt_pop;'
        f'ldr r1,={MOVIE_MODE_RAM};ldr r1,[r1];movs r2,#0;cmp r1,#2;bne mt_sel;'
        f'ldr r1,={SHOOT_MOVIE};ldrb r1,[r1];cbz r1,mt_sel;'
        'ldr r2,[r0];cmp r2,#2;it hi;movhi r2,#0;'
        'cbz r2,mt_sel;eor r2,r2,#3;'
        f'mt_sel:ldr r1,[r0,#{LAST_SEL}];cmp r2,#0;bne mt_apply;cbz r1,mt_pop;'
        'mt_apply:ldr r1,[sp,#0];strb r2,[r1,#8];'
        f'str r2,[r0,#{LAST_SEL}];'
        'movs r2,#1;strh r2,[r4,#0x14];'
        f'mt_pop:pop {{r0-r2,r12,lr}};mt_done:add.w r3,r4,#0xa4;ldr.w pc,={MIPU_TBL_RESUME | 1};'
    )

    # Periodic IMU-task guard: when HLG/N-Log is active in movie mode, force independent
    # movie Picture Control (0x0C20=0, 0x0C1F=1 STANDARD) so photo PC=AUTO never crushes
    # N-Log/HLG luminance by 4x. Saves original (0x0C20, 0x0C1F) in tm[SAVED_PC] and
    # restores them automatically when returning to SDR (0). Never touches photo PC 0x0526.
    src_guard = (
        'push {r4-r6,lr};'
        f'{c("r0", MS_CLOCK)}ldr r0,[r0];{c("r1", BOOT_GUARD_MS)}cmp r0,r1;blo pg_done;'
        f'{c("r0", VG_UI_PHASE)}ldrb r0,[r0];cmp r0,#1;beq pg_ph;cmp r0,#2;bne pg_done;'
        f'pg_ph:{c("r0", VG_VIEW_KIND)}ldrb r0,[r0];cmp r0,#0;bne pg_done;'
        f'{c("r0", AF_WORKING)}ldr r0,[r0];cmp r0,#0;bne pg_done;'
        f'{invoke(plan.tonemode_get)}cmp r0,#0;beq pg_done;mov r4,r0;'
        'ldr r5,[r4,#0];cmp r5,#0;beq pg_sdr;cmp r5,#2;bhi pg_done;'
        f'{c("r0", MOVIE_MODE_RAM)}ldr r0,[r0];cmp r0,#2;bne pg_done;'
        f'{c("r0", SHOOT_MOVIE)}ldrb r0,[r0];cmp r0,#0;beq pg_done;'
        f'movw r0,#{MOVIE_PC_SAME_KEY};{invoke(PROP_GET)}mov r5,r0;'
        f'movw r0,#{MOVIE_PC_KEY};{invoke(PROP_GET)}mov r6,r0;'
        f'ldr r0,[r4,#{SAVED_PC}];tst r0,#1;bne pg_enforce;'
        'uxtb r1,r5;uxtb r2,r6;lsls r1,r1,#8;lsls r2,r2,#16;orr r0,r1,r2;orr r0,r0,#1;'
        f'str r0,[r4,#{SAVED_PC}];'
        'pg_enforce:cmp r5,#0;beq pg_chk_pc;'
        f'movw r0,#{MOVIE_PC_SAME_KEY};movs r1,#0;{invoke(PROP_SET)}'
        f'movw r0,#{MOVIE_PC_KEY};movs r1,#{MOVIE_PC_STANDARD};{invoke(PROP_SET)}b pg_done;'
        f'pg_chk_pc:cmp r6,#{MOVIE_PC_STANDARD};beq pg_done;'
        f'movw r0,#{MOVIE_PC_KEY};movs r1,#{MOVIE_PC_STANDARD};{invoke(PROP_SET)}b pg_done;'
        f'pg_sdr:ldr r5,[r4,#{SAVED_PC}];tst r5,#1;beq pg_done;'
        f'movs r0,#0;str r0,[r4,#{SAVED_PC}];'
        f'ubfx r1,r5,#16,#8;movw r0,#{MOVIE_PC_KEY};{invoke(PROP_SET)}'
        f'ubfx r1,r5,#8,#8;movw r0,#{MOVIE_PC_SAME_KEY};{invoke(PROP_SET)}'
        'pg_done:pop {r4-r6,pc};'
    )

    plan.put(hook1, assemble(src1, hook1, HOOK_SIZE))
    plan.put(hook2, assemble(src2, hook2, HOOK_SIZE))
    plan.put(pc_guard, assemble(src_guard, pc_guard, PC_GUARD_SIZE))
    plan.imu_extras = list(getattr(plan, 'imu_extras', ())) + [pc_guard]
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
        pc_guard=hex(pc_guard | 1),
        last_sel_offset=LAST_SEL,
        saved_pc_offset=SAVED_PC,
        tonemode_get=hex(plan.tonemode_get | 1),
        movie_mode_ram=hex(MOVIE_MODE_RAM),
        selector_map={'0': '0 (SDR)', '1': '2 (HLG)', '2': '1 (N-Log)'},
    )
