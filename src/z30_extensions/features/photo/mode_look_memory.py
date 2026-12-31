# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Remember image-effect settings per exposure mode dial position (docs/mode-look-memory.md).

The compact snapshot of one mode is one uint32_t (29 bits):
  bit 0      valid
  bits 1..6  Photo LUT slot (0 OFF, 1..32)
  bits 7..10 Photo LUT strength index (0..9 -> 100%..10%)
  bits 11..16 Cloud Color NP3 slot (0 OFF, 1..32)
  bits 17..20 Film grain style (0 OFF, 1..15; currently 1..4)
  bits 21..23 Film grain strength code (0..5)
  bit 24     Film grain Write to NEF (0/1)
  bits 25..26 Soft focus style (0 OFF, 1 White Mist, 2 Black Mist)
  bits 27..28 Soft focus level (0 Low, 1 Mid, 2 Strong)

Eleven dial modes (0 P, 1 S, 2 A, 3 M, 4 AUTO, 5 SCENE, 6 U1 legacy, 7 U1, 8 U2,
9 U3, 10 U2 legacy) plus the enable flag fill four WL.CFG records:
  WML0 [enabled, slot[0], slot[1], slot[2]]
  WML1 [slot[3], slot[4], slot[5], slot[6]]
  WML2 [slot[7], slot[8], slot[9], slot[10]]
  WMC0 16 bytes: u8 cam_id[0..10] (0=standalone filters, 1..64=HaloLab cam_id+1), 5 pad bytes

The IMU hook only starts the worker once when enabled. The worker reads the dial
and services previews and changed records away from the IMU sampling loop.
"""

from ...assembly import assemble, constant as c, invoke as n
from ...host.config import MAX_RECORDS
from ...host.film_grain import STYLES as GRAIN_STYLES
from ...host.photo_lut import LUT_SLOTS

MODE_KEY = 0x1901
PROP_GET = 0x10465984
PROP_SET = 0x10465990
PHOTO_AF_AREA_SET = 0x1042B30E
QUALITY_SET = 0x1042B344
SHOOT_MOVIE = 0xC2016A68 + 0x44
MODE_COUNT = 11
AUTO_MODE = 4
MODE_NAMES = ('P', 'S', 'A', 'M', 'AUTO', 'SCENE', 'U1_legacy', 'U1', 'U2', 'U3', 'U2_legacy')
# U1 legacy (6) and U2 legacy (10) are the two low dial codes stock maps through 0x105A6BCE.
TAG_WML0 = int.from_bytes(b'WML0', 'little')
TAG_WML1 = int.from_bytes(b'WML1', 'little')
TAG_WML2 = int.from_bytes(b'WML2', 'little')
TAG_WMC0 = int.from_bytes(b'WMC0', 'little')
TAG_WMP1 = int.from_bytes(b'WMP1', 'little')
TAG_WMP2 = int.from_bytes(b'WMP2', 'little')
TAG_WMP3 = int.from_bytes(b'WMP3', 'little')
CORE_TAGS = (TAG_WML0, TAG_WML1, TAG_WML2, TAG_WMC0)
UPROF_TAGS = (TAG_WMP1, TAG_WMP2, TAG_WMP3)
TAGS = CORE_TAGS + UPROF_TAGS

MAX_STRENGTH = 9
MAX_CAM_ID = 64
MAX_GRAIN_STYLE = len(GRAIN_STYLES) - 1  # 4 (OFF, FUJI400, HP5, TRIX400, CINE500)

ENABLED = 0
SLOTS = 4
LOCK, DIRTY = 56, 60
TASK, CONFIG, STARTED = 64, 96, 124
CAM_IDS = 128
U_PROFILES = 144  # 3 x 16 bytes: U1 (+144), U2 (+160), U3 (+176)
STATE_BYTES = 192
FD_OFFSET = 52
LAST_MODE = 48
INITIAL_LAST_MODE = 0xFF
VALID = 1
SLOT_MASK = 0x1FFFFFFF
CODE_BYTES = 2688
UPROF_CODE_BYTES = 896
CAP = 0xC18A6FE8
BOOT_MS = 2000


def try_lock(base, fail):
    return f"""
        add r3,{base},#{LOCK};ldrex r0,[r3];cmp r0,#0;beq lock_free;
        clrex;b {fail};
        lock_free:movs r0,#1;strex r1,r0,[r3];cmp r1,#0;bne {fail};dmb ish;
    """


def unlock(base):
    return f'dmb ish;movs r1,#0;str r1,[{base},#{LOCK}];'


def _scheduler(get, state_offset, tick):
    from .parallel import TASK_BUILD, TASK_START
    from .photo_lut import MS_CLOCK, RTOS_SLEEP

    return f"""
        push {{r4-r6,lr}};{n(get)}cmp r0,#0;beq done;
        {c('r4', state_offset)}add r4,r0,r4;
        ldr r0,[r4,#{STARTED}];cmp r0,#0;bne done;
        ldr r0,[r4];cmp r0,#1;bne done;
        {c('r0', MS_CLOCK)}ldr r0,[r0];cmp r0,#{BOOT_MS};blo done;
        {try_lock('r4', 'done')}
        ldr r0,[r4,#{STARTED}];cmp r0,#0;bne release;
        ldr r0,[r4];cmp r0,#1;bne release;
        movs r0,#1;str r0,[r4,#{STARTED}];
        add r5,r4,#{TASK};add r6,r4,#{CONFIG};
        str r0,[r6];movs r0,#50;str r0,[r6,#4];movw r0,#16384;str r0,[r6,#8];
        {c('r0', int.from_bytes(b'WL-M', 'little'))}str r0,[r6,#16];movw r0,#0x4d4c;str r0,[r6,#20];
        mov r0,r5;adr.w r1,worker;adds r1,#1;mov r2,r6;{n(TASK_BUILD)}
        cmp r0,#0;bne failed;ldr r0,[r5];cmp r0,#0;ble failed;
        mov r0,r5;{n(TASK_START)}cmp r0,#0;bne failed;
        movs r0,#2;b status;
        failed:movs r0,#3;
        status:str r0,[r4,#{STARTED}];
        release:{unlock('r4')}
        done:pop {{r4-r6,pc}};
        worker:movs r0,#100;{n(RTOS_SLEEP)}{n(tick)}b worker;
    """


def _pack_asm(plut, np3, grain, soft):
    out = ['mlm_pack:mov r2,r0;movs r3,#0;']
    if plut is not None:
        out += [
            c('r1', plut) + 'add r1,r2,r1;',
            'ldr r0,[r1,#0];and r0,r0,#63;lsls r0,r0,#1;orrs r3,r3,r0;',
            'ldr r0,[r1,#64];and r0,r0,#15;lsls r0,r0,#7;orrs r3,r3,r0;',
        ]
    if np3 is not None:
        out += [c('r1', np3) + 'add r1,r2,r1;', 'ldr r0,[r1,#0];and r0,r0,#63;lsls r0,r0,#11;orrs r3,r3,r0;']
    if grain is not None:
        style, strength, nef = grain
        out += [
            c('r1', style) + 'add r1,r2,r1;',
            'ldr r0,[r1,#0];and r0,r0,#15;lsls r0,r0,#17;orrs r3,r3,r0;',
            c('r1', strength) + 'add r1,r2,r1;',
            'ldr r0,[r1,#0];and r0,r0,#7;lsls r0,r0,#21;orrs r3,r3,r0;',
            c('r1', nef) + 'add r1,r2,r1;',
            'ldr r0,[r1,#0];and r0,r0,#1;lsls r0,r0,#24;orrs r3,r3,r0;',
        ]
    if soft is not None:
        style, level = soft
        out += [
            c('r1', style) + 'add r1,r2,r1;',
            'ldr r0,[r1,#0];and r0,r0,#3;lsls r0,r0,#25;orrs r3,r3,r0;',
            c('r1', level) + 'add r1,r2,r1;',
            'ldr r0,[r1,#0];and r0,r0,#3;lsls r0,r0,#27;orrs r3,r3,r0;',
        ]
    if plut is not None and np3 is not None:
        out += ['tst r3,#0x7e;it ne;bicne r3,r3,#0x1f800;']  # as in color_mode.restore, LUT wins a tie
    out += ['mov r0,r3;bx lr;']
    return ''.join(out)


def _apply_asm(plut, np3, grain, soft):
    """Unpack a saved word into the installed effect states; returns changed pointer bits.

    r0 = menu state base, r1 = packed word; result bits: 1 LUT slot, 2 LUT strength,
    4 Cloud Color slot. Grain and soft focus have no live-view preview.
    """

    def clamp(shift, width, maximum, label):
        return f'ubfx r1,r5,#{shift},#{width};cmp r1,#{maximum};bls mlm_ap_{label}_ok;movs r1,#0;mlm_ap_{label}_ok:'

    def compare(offset, label, bit):
        return (
            f'ldr r0,[r7,#{offset}];cmp r0,r1;beq mlm_ap_{label}_same;'
            f'orr r6,r6,#{bit};mlm_ap_{label}_same:str r1,[r7,#{offset}];'
        )

    out = ['mlm_apply:push {r4-r7,lr};mov r4,r0;mov r5,r1;movs r6,#0;']
    if plut is not None:
        out += [
            c('r7', plut) + 'add r7,r4,r7;',
            clamp(1, 6, LUT_SLOTS, 'plut') + compare(0, 'plut', 1),
            clamp(7, 4, MAX_STRENGTH, 'pstr') + compare(64, 'pstr', 2),
        ]
    if plut is not None and np3 is not None:
        out += ['ldr r0,[r7];cmp r0,#0;it ne;bicne r5,r5,#0x1f800;']
    if np3 is not None:
        out += [c('r7', np3) + 'add r7,r4,r7;', clamp(11, 6, LUT_SLOTS, 'np3') + compare(0, 'np3', 4)]
    if grain is not None:
        style, strength, nef = grain
        out += [
            c('r7', style) + 'add r7,r4,r7;',
            clamp(17, 4, MAX_GRAIN_STYLE, 'gs') + 'str r1,[r7,#0];',
            c('r7', strength) + 'add r7,r4,r7;',
            clamp(21, 3, 5, 'gl') + 'str r1,[r7,#0];',
            c('r7', nef) + 'add r7,r4,r7;',
            'ubfx r1,r5,#24,#1;str r1,[r7,#0];',
        ]
    if soft is not None:
        style, level = soft
        out += [
            c('r7', style) + 'add r7,r4,r7;',
            clamp(25, 2, 2, 'ss') + 'str r1,[r7,#0];',
            c('r7', level) + 'add r7,r4,r7;',
            clamp(27, 2, 2, 'sl') + 'str r1,[r7,#0];',
        ]
    out += ['mov r0,r6;pop {r4-r7,pc};']
    return ''.join(out)


def _preview_asm(plut, np3, plut_preview, np3_preview):
    """Trigger Photo LUT / Cloud Color live-view preview for changed pointer fields.

    r0 = menu state base, r1 = changed bits (1 LUT slot, 2 strength, 4 NP3 slot).
    Passes flags=0 (task context: allows on-demand slot scan right after boot) and
    orders a cleared (slot==0) preview ahead of an active (slot!=0) one so turning
    Cloud Color OFF does not clobber a newly restored Photo LUT preview.
    """
    from .color_mode import ACTIVE, PREVIOUS

    # Clear the departing engine first. A failed load must also clear its
    # stale MIPU buffer via the normal OFF path before reporting stock.
    out = ['mlm_preview:push {r4-r8,lr};mov r4,r0;mov r5,r1;']
    engines = [('lut', plut, plut_preview, 3), ('cloud', np3, np3_preview, 4)]
    for active in (False, True):
        for name, offset, preview, mask in engines:
            if offset is None or not preview:
                continue
            end = f'mlm_{name}_{int(active)}'
            skip = 'beq' if active else 'bne'
            out += [
                f'tst r5,#{mask};beq {end};',
                c('r6', offset) + 'add r6,r4,r6;ldr r1,[r6];',
                f'cmp r1,#0;{skip} {end};mov r0,r6;movs r2,#0;' + n(preview),
            ]
            if active:
                out += [
                    f'cmp r0,#0;bne {end};movs r1,#0;str r1,[r6];dmb ish;mov r0,r6;movs r2,#0;',
                    n(preview),
                ]
            out += [end + ':']
    if plut is not None and np3 is not None:
        out += [
            c('r6', np3) + 'add r6,r4,r6;ldr r1,[r6];',
            c('r2', plut) + f'ldr r0,[r4,r2];cmp r1,#0;it ne;addne r0,r1,#{LUT_SLOTS};',
            f'ldr r1,[r6,#{ACTIVE}];cmp r0,r1;beq mlm_prev_done;',
            f'str r1,[r6,#{PREVIOUS}];str r0,[r6,#{ACTIVE}];dmb ish;',
        ]
    out += ['mlm_prev_done:pop {r4-r8,pc};']
    return ''.join(out)


def _store_asm(cam_state_off=None):
    if cam_state_off is None:
        cam_chk = 'movs r5,#0;'
    else:
        cam_chk = (
            f'{c("r0", cam_state_off)}ldr r0,[r1,r0];'
            'tst r0,#512;bne mlm_st_nocam;'
            f'and r5,r0,#255;adds r5,#1;cmp r5,#{MAX_CAM_ID};bls mlm_st_camok;'
            'mlm_st_nocam:movs r5,#0;'
            'mlm_st_camok:'
        )
    return f"""
        mlm_store:push {{r4-r6,lr}};mov r4,r0;mov r6,r2;
        {cam_chk}
        cmp r5,#0;beq mlm_st_pack;
        movs r0,#{VALID};b mlm_st_save;
        mlm_st_pack:mov r0,r1;bl mlm_pack;orr r0,r0,#{VALID};
        mlm_st_save:
        add r2,r4,#{CAM_IDS};ldrb r3,[r2,r6];cmp r3,r5;beq mlm_st_samecam;
        strb r5,[r2,r6];ldr r3,[r4,#{DIRTY}];orr r3,r3,#8;str r3,[r4,#{DIRTY}];
        mlm_st_samecam:
        adds r6,#1;ldr r1,[r4,r6,lsl #2];cmp r0,r1;beq mlm_stored;
        str r0,[r4,r6,lsl #2];lsrs r6,r6,#2;movs r1,#1;lsls r1,r1,r6;
        ldr r0,[r4,#{DIRTY}];orrs r0,r1;str r0,[r4,#{DIRTY}];
        mlm_stored:pop {{r4-r6,pc}};
    """


def _persist_asm(cfg_write):
    # A failed write (including cfg_write contention) retains its dirty bit.
    offsets = (0, 16, 32, CAM_IDS)
    return ''.join(
        f"""
        ldr r0,[r4,#{DIRTY}];tst r0,#{1 << i};beq mlm_next_{i};
        {c('r0', tag)}add r1,r4,#{offsets[i]};{n(cfg_write)}
        cmp r0,#1;bne mlm_unlock;ldr r0,[r4,#{DIRTY}];bic r0,r0,#{1 << i};str r0,[r4,#{DIRTY}];
        mlm_next_{i}:
    """
        for i, tag in enumerate(CORE_TAGS)
    )


def _uprofile_apply_asm(skin_off=None, soft=None, grain=None):
    """Apply U1/U2/U3 custom photo shooting recipe (WMP1/2/3) when dial is U1/U2/U3.

    r0 = menu state base, r1 = mlm state ptr, r2 = dial_mode (0..10).
    Returns r0 = 1 if recipe applied, 0 if skipped (P/S/A/M or disabled or movie mode).
    Never touches P/S/A/M dial positions.
    """
    skin_code = ''
    if skin_off is not None:
        skin_code = (
            'ubfx r1,r7,#8,#8;cmp r1,#0;beq up_soft;cmp r1,#4;bhi up_soft;'
            f'subs r1,#1;{c("r2", skin_off)}str r1,[r4,r2];'
        )
    soft_code = ''
    if soft is not None:
        s_style, s_level = soft
        soft_code = (
            'ubfx r1,r7,#16,#8;cmp r1,#0;beq up_grain;cmp r1,#7;bhi up_grain;'
            'cmp r1,#1;beq up_sf_off;cmp r1,#4;bhi up_sf_blk;'
            'movs r2,#1;subs r3,r1,#2;b up_sf_wr;'
            'up_sf_blk:movs r2,#2;subs r3,r1,#5;b up_sf_wr;'
            'up_sf_off:movs r2,#0;movs r3,#0;'
            f'up_sf_wr:{c("r0", s_style)}str r2,[r4,r0];{c("r0", s_level)}str r3,[r4,r0];'
        )
    grain_code = ''
    if grain is not None:
        g_style = grain[0]
        grain_code = (
            'ubfx r1,r7,#24,#8;cmp r1,#0;beq up_done;cmp r1,#5;bhi up_done;'
            f'subs r1,#1;{c("r2", g_style)}str r1,[r4,r2];'
        )

    return f"""
        mlm_apply_uprof:push {{r4-r8,lr}};mov r4,r0;mov r5,r1;mov r6,r2;
        # Map dial_mode to u_idx: 6/7 -> 0 (U1), 8/10 -> 1 (U2), 9 -> 2 (U3); all others skip!
        cmp r6,#6;beq up_u0;cmp r6,#7;beq up_u0;
        cmp r6,#8;beq up_u1;cmp r6,#10;beq up_u1;
        cmp r6,#9;beq up_u2;
        movs r0,#0;pop {{r4-r8,pc}};
        up_u0:movs r0,#0;b up_chk;
        up_u1:movs r0,#1;b up_chk;
        up_u2:movs r0,#2;
        up_chk:
        {c('r1', SHOOT_MOVIE)}ldrb r1,[r1];cmp r1,#0;bne up_skip;
        lsls r0,r0,#4;add r5,r5,#{U_PROFILES};add r5,r5,r0;
        ldr r0,[r5,#12];tst r0,#1;beq up_skip;
        ldr r6,[r5,#0];ldr r7,[r5,#4];ldr r8,[r5,#8];

        # p0.b0: focus_mode 0x056C (1=AF-S, 2=AF-C, 3=AF-A, 4->0=MF)
        uxtb r1,r6;cmp r1,#0;beq up_af;cmp r1,#4;bhi up_af;
        cmp r1,#4;it eq;moveq r1,#0;
        movw r0,#0x056C;{n(PROP_SET)}

        # p0.b1: photo AF-area 0x1042B30E (1..9 -> 100,200,300,400,401,402,600,601,602)
        up_af:ubfx r1,r6,#8,#8;cmp r1,#0;beq up_rel;cmp r1,#9;bhi up_rel;
        cmp r1,#1;beq up_af1;cmp r1,#2;beq up_af2;cmp r1,#3;beq up_af3;
        cmp r1,#4;beq up_af4;cmp r1,#5;beq up_af5;cmp r1,#6;beq up_af6;
        cmp r1,#7;beq up_af7;cmp r1,#8;beq up_af8;
        movw r0,#602;b up_af_go;
        up_af1:movs r0,#100;b up_af_go;
        up_af2:movs r0,#200;b up_af_go;
        up_af3:movw r0,#300;b up_af_go;
        up_af4:movw r0,#400;b up_af_go;
        up_af5:movw r0,#401;b up_af_go;
        up_af6:movw r0,#402;b up_af_go;
        up_af7:movw r0,#600;b up_af_go;
        up_af8:movw r0,#601;
        up_af_go:{n(PHOTO_AF_AREA_SET)}

        # p0.b2: release_mode 0x0570 (1..5 -> 0..4)
        up_rel:ubfx r1,r6,#16,#8;cmp r1,#0;beq up_sil;cmp r1,#5;bhi up_sil;
        subs r1,#1;movw r0,#0x0570;{n(PROP_SET)}

        # p0.b3: silent_photo 0x057B (1..2 -> 0..1)
        up_sil:ubfx r1,r6,#24,#8;cmp r1,#0;beq up_mtr;cmp r1,#2;bhi up_mtr;
        subs r1,#1;movw r0,#0x057B;{n(PROP_SET)}

        # p1.b0: metering 0x052F (1..4 -> 0..3)
        up_mtr:uxtb r1,r7;cmp r1,#0;beq up_iso;cmp r1,#4;bhi up_iso;
        subs r1,#1;movw r0,#0x052F;{n(PROP_SET)}

        # p1.b1: auto_iso 0x0509 (1..2 -> 0..1)
        up_iso:ubfx r1,r7,#8,#8;cmp r1,#0;beq up_adl;cmp r1,#2;bhi up_adl;
        subs r1,#1;movw r0,#0x0509;{n(PROP_SET)}

        # p1.b2: Active D-Lighting 0x0528 (1=0, 2=10 Auto, 3=2 Low, 4=3 Norm, 5=4 High, 6=5 Extra)
        up_adl:ubfx r1,r7,#16,#8;cmp r1,#0;beq up_qual;cmp r1,#6;bhi up_qual;
        cmp r1,#1;beq up_adl0;cmp r1,#2;beq up_adl10;subs r1,#1;b up_adl_go;
        up_adl0:movs r1,#0;b up_adl_go;
        up_adl10:movs r1,#10;
        up_adl_go:movw r0,#0x0528;{n(PROP_SET)}

        # p1.b3: image quality 0x1042B344(code, 1) (1=0 Fine, 2=1 Norm, 3=3 RAW, 4=4 RAW+Fine, 5=5 RAW+Norm)
        up_qual:ubfx r0,r7,#24,#8;cmp r0,#0;beq up_wb;cmp r0,#5;bhi up_wb;
        cmp r0,#1;beq up_q0;cmp r0,#2;beq up_q1;cmp r0,#3;beq up_q3;cmp r0,#4;beq up_q4;
        movs r0,#5;b up_q_go;
        up_q0:movs r0,#0;b up_q_go;
        up_q1:movs r0,#1;b up_q_go;
        up_q3:movs r0,#3;b up_q_go;
        up_q4:movs r0,#4;
        up_q_go:movs r1,#1;{n(QUALITY_SET)}

        # p2.b0: white balance 0x0510 (1=0 Auto, 2=9 NatAuto, 3=3 Sun, 4=5 Cloud, 5=6 Shade, 6=1 Incand, 7=2 Fluor)
        up_wb:mov r7,r8;uxtb r1,r7;cmp r1,#0;beq up_skin;cmp r1,#7;bhi up_skin;
        cmp r1,#1;beq up_wb0;cmp r1,#2;beq up_wb9;cmp r1,#3;beq up_wb3;
        cmp r1,#4;beq up_wb5;cmp r1,#5;beq up_wb6;cmp r1,#6;beq up_wb1;
        movs r1,#2;b up_wb_go;
        up_wb0:movs r1,#0;b up_wb_go;
        up_wb9:movs r1,#9;b up_wb_go;
        up_wb3:movs r1,#3;b up_wb_go;
        up_wb5:movs r1,#5;b up_wb_go;
        up_wb6:movs r1,#6;b up_wb_go;
        up_wb1:movs r1,#1;
        up_wb_go:movw r0,#0x0510;{n(PROP_SET)}

        # p2.b1..b3: skin / soft / grain
        up_skin:{skin_code}
        up_soft:{soft_code}
        up_grain:{grain_code}
        up_done:dmb ish;movs r0,#1;pop {{r4-r8,pc}};
        up_skip:movs r0,#0;pop {{r4-r8,pc}};
    """


def _apply_mode_asm(get, state_offset, uprof_fn, cam_state_off=None, cam_apply=0, cam_pause=0):
    """Callable helper: mlm_apply_mode(r0=dial_mode 0..10) -> 1 if applied else 0."""
    cam_branch = ''
    pause_before = ''
    if cam_state_off is not None and cam_apply:
        cam_branch = (
            f'cmp r1,#1;blo mlm_am_filt;cmp r1,#{MAX_CAM_ID};bhi mlm_am_filt;'
            f'subs r0,r1,#1;movs r1,#0;{n(cam_apply)}movs r6,#1;b mlm_am_uprof;'
        )
    if cam_state_off is not None and cam_pause:
        pause_before = (
            f'{c("r0", cam_state_off)}ldr r0,[r7,r0];tst r0,#512;bne mlm_am_nopause;'
            f'movs r0,#0;movs r1,#0;{n(cam_pause)}'
            'mlm_am_nopause:'
        )
    return f"""
        mlm_apply_mode_pub:push {{r4-r7,lr}};mov r5,r0;movs r6,#0;
        cmp r5,#{MODE_COUNT};bhs mlm_am_fail;cmp r5,#{AUTO_MODE};beq mlm_am_fail;
        {n(get)}cmp r0,#0;beq mlm_am_fail;mov r7,r0;
        {c('r0', state_offset)}add r4,r7,r0;
        add r0,r4,#{CAM_IDS};ldrb r1,[r0,r5];
        {cam_branch}
        mlm_am_filt:add r1,r4,#{SLOTS};ldr r0,[r1,r5,lsl #2];tst r0,#1;beq mlm_am_uprof;
        mov r6,r0;
        {pause_before}
        mov r0,r7;mov r1,r6;bl mlm_apply;mov r1,r0;mov r0,r7;bl mlm_preview;
        movs r6,#1;
        mlm_am_uprof:mov r0,r7;mov r1,r4;mov r2,r5;{n(uprof_fn)}
        orrs r0,r0,r6;pop {{r4-r7,pc}};
        mlm_am_fail:movs r0,#0;pop {{r4-r7,pc}};
    """


def _tick_asm(state_offset, get, prop_get, plut, np3, grain, soft, plut_preview, np3_preview, cfg_write,
              uprof_fn, cam_state_off=None, cam_apply=0, cam_pause=0):
    from .photo_lut import AF_WORKING, MS_CLOCK, ST_BUSY, VG_UI_PHASE, VG_VIEW_KIND
    from .photo_lut_ui import PENDING as lut_pending
    from .cloud_np3_ui import PENDING as cloud_pending

    guard = ''.join(
        c('r0', offset + field) + 'ldr r0,[r7,r0];cmp r0,#0;bne mlm_unlock;'
        for offset, field in ((plut, ST_BUSY), (plut, lut_pending), (np3, cloud_pending))
        if offset is not None
    )
    cam_switch = ''
    pause_before = ''
    if cam_state_off is not None and cam_apply:
        cam_switch = (
            f'add r0,r4,#{CAM_IDS};ldrb r0,[r0,r5];'
            f'cmp r0,#1;blo mlm_sw_filt;cmp r0,#{MAX_CAM_ID};bhi mlm_sw_filt;'
            f'subs r0,r0,#1;movs r1,#0;{n(cam_apply)}b mlm_sw_uprof;'
        )
    if cam_state_off is not None and cam_pause:
        pause_before = (
            f'{c("r0", cam_state_off)}ldr r0,[r7,r0];tst r0,#512;bne mlm_sw_nopause;'
            f'movs r0,#0;movs r1,#0;{n(cam_pause)}'
            'mlm_sw_nopause:'
        )
    return f"""
        modelook_tick:push {{r4-r8,lr}};
        {n(get)}cmp r0,#0;beq mlm_out;mov r7,r0;
        {c('r0', state_offset)}add r4,r7,r0;
        {try_lock('r4', 'mlm_out')}
        ldr r0,[r4,#{ENABLED}];cmp r0,#1;beq mlm_on;
        movs r0,#{INITIAL_LAST_MODE};str r0,[r4,#{LAST_MODE}];b mlm_unlock;
        mlm_on:
        {c('r0', MS_CLOCK)}ldr r0,[r0];cmp r0,#{BOOT_MS};blo mlm_unlock;
        {c('r0', VG_UI_PHASE)}ldrb r0,[r0];subs r0,#1;cmp r0,#1;bhi mlm_unlock;
        {c('r0', VG_VIEW_KIND)}ldrb r0,[r0];cmp r0,#0;bne mlm_unlock;
        {c('r0', AF_WORKING)}ldr r0,[r0];cmp r0,#0;bne mlm_unlock;
        {c('r0', CAP)}ldrb r1,[r0,#1];ldrh r2,[r0,#8];orrs r1,r2;bne mlm_unlock;
        {guard}
        {c('r0', MODE_KEY)}{n(prop_get)}cmp r0,#{MODE_COUNT};bhs mlm_unlock;mov r5,r0;
        ldr r6,[r4,#{LAST_MODE}];str r5,[r4,#{LAST_MODE}];
        cmp r5,#{AUTO_MODE};beq mlm_persist;
        cmp r6,r5;beq mlm_seed;
        cmp r6,#{INITIAL_LAST_MODE};beq mlm_switch;cmp r6,#{AUTO_MODE};beq mlm_switch;
        mov r0,r4;mov r1,r7;mov r2,r6;bl mlm_store;
        mlm_switch:
        {cam_switch}
        mlm_sw_filt:add r1,r4,#{SLOTS};ldr r6,[r1,r5,lsl #2];tst r6,#1;beq mlm_sw_no_filt;
        {pause_before}
        mov r0,r7;mov r1,r6;bl mlm_apply;mov r1,r0;mov r0,r7;bl mlm_preview;b mlm_sw_uprof;
        mlm_sw_no_filt:mov r0,r7;mov r1,r4;mov r2,r5;{n(uprof_fn)}b mlm_seed;
        mlm_sw_uprof:mov r0,r7;mov r1,r4;mov r2,r5;{n(uprof_fn)}b mlm_persist;
        mlm_seed:mov r0,r4;mov r1,r7;mov r2,r5;bl mlm_store;
        mlm_persist:{_persist_asm(cfg_write)}
        mlm_unlock:{unlock('r4')}
        mlm_out:pop {{r4-r8,pc}};
        {_store_asm(cam_state_off)}
        {_pack_asm(plut, np3, grain, soft)}
        {_apply_asm(plut, np3, grain, soft)}
        {_preview_asm(plut, np3, plut_preview, np3_preview)}
    """


def add(plan):
    """Install the per-mode look-memory worker and its lazy starter."""
    control = plan.features.get('mode_look_memory_control')
    if not control:
        raise ValueError('mode-look-memory needs its menu page (the menu framework)')
    if len(TAGS) > MAX_RECORDS:
        raise ValueError('mode-look-memory records exceed WL.CFG capacity')
    base_get = int(plan.features['menu_framework']['functions']['get'], 16) & ~1
    cfg_write = int(plan.features['menu_framework']['functions']['cfg_write'], 16) & ~1
    plut = np3 = grain = soft = None
    plut_preview = np3_preview = 0
    plut_state = plan.features.get('photo_lut_control')
    if plut_state:
        from .photo_lut import ST_SLOT, ST_STRENGTH

        if ST_SLOT != 0:
            raise ValueError('Unexpected Photo LUT slot layout')
        plut = int(plut_state['state_offset']) + ST_SLOT
        if int(plut_state['state_offset']) + ST_STRENGTH != plut + 64:
            raise ValueError('Unexpected Photo LUT strength layout')
        info = plan.features.get('photo_lut')
        if info and info.get('preview'):
            plut_preview = int(info['preview'], 16) & ~1
    np3_state = plan.features.get('cloud_np3_control')
    if np3_state:
        np3 = int(np3_state['state_offset'])
        info = plan.features.get('cloud_np3')
        if info and info.get('core'):
            np3_preview = (int(info['core'], 16) & ~1) + 4
    grain_state = plan.features.get('film_grain_control')
    if grain_state:
        grain = (int(grain_state['state_offset']), int(grain_state['strength_offset']), int(grain_state['nef_offset']))
    soft_state = plan.features.get('soft_focus_control')
    if soft_state:
        soft = (int(soft_state['state_offset']), int(soft_state['level_offset']))
    skin_off = None
    skin_state = plan.features.get('skin_soften_control')
    if skin_state:
        skin_off = int(skin_state['state_offset'])
    cam_state_off = None
    cam_apply = cam_pause = 0
    cam_ctrl = plan.features.get('camera_profile_control')
    cam_feat = plan.features.get('camera_profile')
    if cam_ctrl and cam_feat:
        cam_state_off = int(cam_ctrl['state_offset'])
        cam_apply = int(cam_feat['apply'], 16) & ~1
        cam_pause = int(cam_feat['pause'], 16) & ~1
    state_offset = int(control['state_offset'])
    uprof_addr = plan.alloc(bytes(UPROF_CODE_BYTES))
    uprof_src = _uprofile_apply_asm(skin_off=skin_off, soft=soft, grain=grain)
    plan.put(uprof_addr, assemble(uprof_src, uprof_addr, UPROF_CODE_BYTES))
    code = plan.alloc(bytes(CODE_BYTES))
    tick_src = _tick_asm(state_offset, base_get, PROP_GET, plut, np3, grain, soft, plut_preview, np3_preview, cfg_write,
                         uprof_addr, cam_state_off=cam_state_off, cam_apply=cam_apply, cam_pause=cam_pause)
    plan.put(code, assemble(tick_src, code, CODE_BYTES))
    am_src = (
        _apply_mode_asm(base_get, state_offset, uprof_addr, cam_state_off=cam_state_off, cam_apply=cam_apply, cam_pause=cam_pause)
        + _apply_asm(plut, np3, grain, soft)
        + _preview_asm(plut, np3, plut_preview, np3_preview)
    )
    am_bytes = 1024
    apply_mode_addr = plan.alloc(bytes(am_bytes))
    plan.put(apply_mode_addr, assemble(am_src, apply_mode_addr, am_bytes))
    scheduler = plan.alloc(bytes(256))
    plan.put(scheduler, assemble(_scheduler(base_get, state_offset, code), scheduler, 256))
    plan.imu_extras = list(getattr(plan, 'imu_extras', ())) + [scheduler]
    ctrl_funcs = control.get('functions', {})
    plan.features['mode_look_memory'] = dict(
        tick=hex(code | 1),
        hook=hex(scheduler | 1),
        apply_mode=hex(apply_mode_addr | 1),
        state_get=ctrl_funcs.get('modelook_get', hex(base_get | 1)),
        save_all=ctrl_funcs.get('modelook_save', hex(0)),
        state_offset=state_offset,
        cam_ids_offset=CAM_IDS,
        tag_wmc0=hex(TAG_WMC0),
        mode_key=hex(MODE_KEY),
        mode_count=MODE_COUNT,
        tags=[hex(tag) for tag in TAGS],
        tags_ascii=['WML0', 'WML1', 'WML2', 'WMC0'],
        last_mode_offset=LAST_MODE,
        slot_offsets=list(range(SLOTS, SLOTS + 4 * MODE_COUNT, 4)),
        modes=list(MODE_NAMES),
        state_bytes=STATE_BYTES,
        effects=dict(
            photo_lut=plut is not None,
            cloud_np3=np3 is not None,
            film_grain=grain is not None,
            soft_focus=soft is not None,
            camera_profile=cam_state_off is not None,
        ),
        preview=dict(
            photo_lut=hex(plut_preview | 1) if plut_preview else None,
            cloud_np3=hex(np3_preview | 1) if np3_preview else None,
            camera_profile=hex(cam_apply | 1) if cam_apply else None,
        ),
        scheduler='WL-MLM worker, 100 ms, changed records only',
        settings_file='Z30/WL.CFG (tags WML0/WML1/WML2/WMC0)',
        camera_verified=False,
    )
    return code
