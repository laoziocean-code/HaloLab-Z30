# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 HaloLab Z30 contributors
"""Fn1/Fn2 one-tap Portrait Scene recipe & toggle state (WL.CFG tag 'HFC1').

Provides position-independent Thumb helpers exported via plan.features['fn_scene_control']:
  - get()    -> pointer to state block (first 16 bytes are WL.CFG words [w0, w1, w2, w3])
  - load()   -> lazily restores [w0, w1, w2, w3] from WL.CFG tag 'HFC1' once per boot
  - save()   -> persists [w0, w1, w2, w3] to WL.CFG tag 'HFC1' via cfg_write (1 on success)
  - toggle() -> toggles active state between snapshot and recipe, updating Photo LUT,
                AF-area (0x1042B2D8), FaceNetV2, Skin softening, Soft focus, and LV_REFRESH.
"""
import struct
from ...assembly import assemble, constant as c, invoke as n

TAG = 0x31434648          # 'HFC1'
SETTING_GET = 0x10465984
SETTING_SET = 0x10465990
SHOOT_MOVIE = 0xC2016A68 + 0x44
PHOTO_AF_MODE_KEY = 0x056C
PHOTO_AF_AREA_KEY = 0x056D
PHOTO_AF_WIDE_SUB_KEY = 0x058B
PHOTO_AF_AUTO_SUB_KEY = 0x058C
PHOTO_AF_AREA_SET = 0x1042B30E
MOVIE_AF_AREA_SET = 0x1042B2D8
AF_AREA_SET = MOVIE_AF_AREA_SET  # backward-compat alias for tests
LV_REFRESH = 0x100AA664
LV_REFRESH_CTX = 0xC23469BC
SCENE_PSEUDO = 0x63       # avoids STAR_PSEUDO (0x62)

# Default "One-Tap Portrait" recipe:
#   w0: lut_slot=1 | strength_idx=2 (80%) << 8 | enable_af=1 << 16 | enable_face_v2=1 << 24
#   w1: af_base=6 | af_sub=1 (Auto-area AF People -> 601) << 8 | skin=1 << 16 | soft=1 << 24
#   w2: flags=1 (bit0 = link beauty/soft-focus)
#   w3: fn_button in [7:0] (0=OFF, 1=Fn1, 2=Fn2), upper bits reserved 0
DEFAULT_W0 = 1 | (2 << 8) | (1 << 16) | (1 << 24)
DEFAULT_W1 = 6 | (1 << 8) | (1 << 16) | (1 << 24)
DEFAULT_W2 = 1
DEFAULT_W3 = 0

# State layout (64 bytes total, aligned to 4):
#   +0..+15:  recipe [w0, w1, w2, w3] (persisted verbatim in WL.CFG tag 'HFC1')
#   +16:      active (0 or 1)
#   +20:      prev_lut
#   +24:      prev_str
#   +28:      prev_af_code
#   +32:      prev_face_v2
#   +36:      prev_skin
#   +40:      prev_soft_style
#   +44:      prev_soft_level
#   +48:      loaded (0 = not yet read from WL.CFG, 1 = loaded or saved)
#   +52:      prev_af_mode (photo 0x056C snapshot)
#   +56:      prev_is_movie (0 = photo snapshot, 1 = movie snapshot)
#   +60:      prev_af_saved (1 when AF snapshot is valid)
STATE_BYTES = 64


def add(plan):
    """Install HaloLab Fn Portrait Scene state, WL.CFG persistence & toggle helpers."""
    init = struct.pack('<16I', DEFAULT_W0, DEFAULT_W1, DEFAULT_W2, DEFAULT_W3,
                       0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    state = plan.alloc(init)

    menu_fns = (plan.features.get('menu_framework') or {}).get('functions') or {}
    ensure_fn = int(menu_fns['ensure'], 16) & ~1 if 'ensure' in menu_fns else 0
    cfg_read = int(menu_fns['cfg_read'], 16) & ~1 if 'cfg_read' in menu_fns else 0
    cfg_write = int(menu_fns['cfg_write'], 16) & ~1 if 'cfg_write' in menu_fns else 0

    plut_ctrl = plan.features.get('photo_lut_control') or {}
    plut_fns = plut_ctrl.get('functions') or {}
    plut_get = int(plut_fns['plut_get'], 16) & ~1 if 'plut_get' in plut_fns else 0
    plut_save = int(plut_fns['plut_save'], 16) & ~1 if 'plut_save' in plut_fns else 0
    plut_feat = plan.features.get('photo_lut') or {}
    plut_core = int(plut_feat['core_address'], 16) if 'core_address' in plut_feat else 0
    plut_preview = (plut_core + 16) if plut_core else 0

    fv_ctrl = plan.features.get('face_v2_control') or {}
    fv_fns = fv_ctrl.get('functions') or {}
    fv_get = int(fv_fns['facev2_get'], 16) & ~1 if 'facev2_get' in fv_fns else 0

    skin_ctrl = plan.features.get('skin_soften_control') or {}
    skin_fns = skin_ctrl.get('functions') or {}
    skin_get = int(skin_fns['skin_get'], 16) & ~1 if 'skin_get' in skin_fns else 0

    soft_ctrl = plan.features.get('soft_focus_control') or {}
    soft_fns = soft_ctrl.get('functions') or {}
    soft_get = int(soft_fns['soft_get'], 16) & ~1 if 'soft_get' in soft_fns else 0

    fn_get = plan.alloc(bytes(24))
    fn_load = plan.alloc(bytes(96))
    fn_save = plan.alloc(bytes(96))
    fn_toggle = plan.alloc(bytes(896))

    get_asm = f"{c('r0', state)}bx lr;"

    call_ensure = f"{n(ensure_fn)}" if ensure_fn else ""
    if cfg_read:
        load_asm = f"""
            push {{r4,lr}};
            {c('r4', state)}
            ldr r0,[r4,#48];cmp r0,#0;bne ld_done;
            movs r0,#1;str r0,[r4,#48];
            {call_ensure}
            {c('r0', TAG)}mov r1,r4;{n(cfg_read)}
            ld_done:mov r0,r4;pop {{r4,pc}};
        """
    else:
        load_asm = f"""
            {c('r0', state)}movs r1,#1;str r1,[r0,#48];bx lr;
        """

    if cfg_write:
        save_asm = f"""
            push {{r4,lr}};
            {c('r4', state)}
            movs r0,#1;str r0,[r4,#48];
            {call_ensure}
            {c('r0', TAG)}mov r1,r4;{n(cfg_write)}
            pop {{r4,pc}};
        """
    else:
        save_asm = f"""
            {c('r0', state)}movs r1,#1;str r1,[r0,#48];movs r0,#1;bx lr;
        """

    # toggle() -> active (0 or 1)
    call_plut_get = f"{n(plut_get)}" if plut_get else "movs r0,#0;"
    call_fv_get = f"{n(fv_get)}" if fv_get else "movs r0,#0;"
    call_skin_get = f"{n(skin_get)}" if skin_get else "movs r0,#0;"
    call_soft_get = f"{n(soft_get)}" if soft_get else "movs r0,#0;"
    call_plut_save = f"{n(plut_save)}" if plut_save else ""
    call_plut_prev = (
        f"ldr r1,[r0];movs r2,#1;{n(plut_preview)}" if plut_preview else ""
    )

    toggle_asm = f"""
        push {{r4-r7,lr}};
        {n(fn_load)}
        {c('r4', state)}
        ldr r5,[r4,#16];
        cmp r5,#0;bne sc_restore;
        # --- Activate recipe: snapshot current state first ---
        {call_plut_get}cmp r0,#0;beq sc_s1;
        ldr r1,[r0,#0];str r1,[r4,#20];
        ldr r1,[r0,#64];str r1,[r4,#24];
        sc_s1:
        {c('r0', SHOOT_MOVIE)}ldrb r0,[r0];cmp r0,#0;bne sc_s1_mov;
        movs r0,#0;str r0,[r4,#56];
        movw r0,#{PHOTO_AF_MODE_KEY};{n(SETTING_GET)}str r0,[r4,#52];
        movw r0,#{PHOTO_AF_AREA_KEY};{n(SETTING_GET)}mov r6,r0;
        movs r7,#0;
        cmp r6,#6;bne sc_paf_4;
        movw r0,#{PHOTO_AF_AUTO_SUB_KEY};{n(SETTING_GET)}mov r7,r0;b sc_af_sv;
        sc_paf_4:cmp r6,#4;bne sc_af_sv;
        movw r0,#{PHOTO_AF_WIDE_SUB_KEY};{n(SETTING_GET)}mov r7,r0;b sc_af_sv;
        sc_s1_mov:
        movs r0,#1;str r0,[r4,#56];
        movw r0,#0x0C2B;{n(SETTING_GET)}mov r6,r0;
        movs r7,#0;
        cmp r6,#6;bne sc_maf_4;
        movw r0,#0x0C3D;{n(SETTING_GET)}mov r7,r0;b sc_af_sv;
        sc_maf_4:cmp r6,#4;bne sc_af_sv;
        movw r0,#0x0C3C;{n(SETTING_GET)}mov r7,r0;
        sc_af_sv:movs r1,#100;mla r0,r6,r1,r7;str r0,[r4,#28];
        movs r0,#1;str r0,[r4,#60];
        {call_fv_get}cmp r0,#0;beq sc_s2;
        ldr r1,[r0,#0];str r1,[r4,#32];
        sc_s2:
        {call_skin_get}cmp r0,#0;beq sc_s3;
        ldr r1,[r0,#0];str r1,[r4,#36];
        sc_s3:
        {call_soft_get}cmp r0,#0;beq sc_s4;
        ldr r1,[r0,#0];str r1,[r4,#40];
        ldr r1,[r0,#8];str r1,[r4,#44];
        sc_s4:
        # Apply LUT slot & strength
        ldr r5,[r4,#0];
        {call_plut_get}cmp r0,#0;beq sc_ap_af;
        mov r6,r0;
        uxtb r1,r5;cmp r1,#32;it hi;movhi r1,#0;str r1,[r6,#0];
        ubfx r1,r5,#8,#8;cmp r1,#9;it hi;movhi r1,#0;str r1,[r6,#64];
        dmb ish;
        {call_plut_save}
        mov r0,r6;{call_plut_prev}
        sc_ap_af:
        ubfx r1,r5,#16,#8;cmp r1,#0;beq sc_ap_fv;
        ldr r6,[r4,#4];uxtb r0,r6;ubfx r1,r6,#8,#8;
        cmp r0,#6;beq sc_af_sub;cmp r0,#4;beq sc_af_sub;
        sc_af_fix:movs r0,#6;movs r1,#1;b sc_af_go;
        sc_af_sub:cmp r1,#2;bhi sc_af_fix;
        sc_af_go:movs r2,#100;mla r6,r0,r2,r1;
        ldr r0,[r4,#56];cmp r0,#0;bne sc_ap_af_mov;
        # Photo mode: force AF-C (0x056C=2) first, then call photo AF-area setter 0x1042B30E!
        movw r0,#{PHOTO_AF_MODE_KEY};movs r1,#2;{n(SETTING_SET)}
        mov r0,r6;{n(PHOTO_AF_AREA_SET)}b sc_ap_fv;
        sc_ap_af_mov:
        mov r0,r6;{n(MOVIE_AF_AREA_SET)}
        sc_ap_fv:
        ubfx r1,r5,#24,#8;cbz r1,sc_ap_beauty;
        {call_fv_get}cmp r0,#0;beq sc_ap_beauty;
        movs r1,#1;str r1,[r0,#0];dmb ish;
        sc_ap_beauty:
        ldr r7,[r4,#8];tst r7,#1;beq sc_act_done;
        ldr r6,[r4,#4];
        {call_skin_get}cmp r0,#0;beq sc_ap_soft;
        ubfx r1,r6,#16,#8;cmp r1,#3;it hi;movhi r1,#3;str r1,[r0,#0];dmb ish;
        sc_ap_soft:
        {call_soft_get}cmp r0,#0;beq sc_act_done;
        ubfx r1,r6,#24,#8;cmp r1,#6;it hi;movhi r1,#0;
        cmp r1,#0;beq sc_sf_off;
        cmp r1,#3;bhi sc_sf_blk;
        movs r2,#1;subs r3,r1,#1;b sc_sf_wr;
        sc_sf_blk:movs r2,#2;subs r3,r1,#4;b sc_sf_wr;
        sc_sf_off:movs r2,#0;ldr r3,[r0,#8];
        sc_sf_wr:str r2,[r0,#0];str r3,[r0,#8];dmb ish;
        sc_act_done:
        movs r0,#1;str r0,[r4,#16];b sc_refresh;

        # --- Restore snapshot ---
        sc_restore:
        {call_plut_get}cmp r0,#0;beq sc_r_af;
        mov r6,r0;
        ldr r1,[r4,#20];str r1,[r6,#0];
        ldr r1,[r4,#24];str r1,[r6,#64];
        dmb ish;
        {call_plut_save}
        mov r0,r6;{call_plut_prev}
        sc_r_af:
        ldr r0,[r4,#60];cmp r0,#0;beq sc_r_fv;
        movs r0,#0;str r0,[r4,#60];
        ldr r0,[r4,#56];cmp r0,#0;bne sc_r_af_mov;
        ldr r1,[r4,#52];cmp r1,#3;bhi sc_r_parea;
        movw r0,#{PHOTO_AF_MODE_KEY};{n(SETTING_SET)}
        sc_r_parea:
        ldr r0,[r4,#28];movw r1,#702;cmp r0,r1;bhi sc_r_fv;
        {n(PHOTO_AF_AREA_SET)}b sc_r_fv;
        sc_r_af_mov:
        ldr r0,[r4,#28];movw r1,#702;cmp r0,r1;bhi sc_r_fv;
        {n(MOVIE_AF_AREA_SET)}
        sc_r_fv:
        {call_fv_get}cmp r0,#0;beq sc_r_beauty;
        ldr r1,[r4,#32];str r1,[r0,#0];dmb ish;
        sc_r_beauty:
        ldr r7,[r4,#8];tst r7,#1;beq sc_r_done;
        {call_skin_get}cmp r0,#0;beq sc_r_soft;
        ldr r1,[r4,#36];str r1,[r0,#0];dmb ish;
        sc_r_soft:
        {call_soft_get}cmp r0,#0;beq sc_r_done;
        ldr r1,[r4,#40];str r1,[r0,#0];
        ldr r1,[r4,#44];str r1,[r0,#8];dmb ish;
        sc_r_done:
        movs r0,#0;str r0,[r4,#16];

        sc_refresh:
        movs r0,#0;{c('r1', LV_REFRESH_CTX)}{n(LV_REFRESH)}
        ldr r0,[r4,#16];pop {{r4-r7,pc}};
    """

    plan.put(fn_get, assemble(get_asm, fn_get, 24))
    plan.put(fn_load, assemble(load_asm, fn_load, 96))
    plan.put(fn_save, assemble(save_asm, fn_save, 96))
    plan.put(fn_toggle, assemble(toggle_asm, fn_toggle, 896))

    plan.features['fn_scene_control'] = dict(
        tag=hex(TAG),
        pseudo_code=hex(SCENE_PSEUDO),
        state=hex(state),
        state_bytes=STATE_BYTES,
        default_words=[DEFAULT_W0, DEFAULT_W1, DEFAULT_W2, DEFAULT_W3],
        functions=dict(
            get=hex(fn_get | 1),
            load=hex(fn_load | 1),
            save=hex(fn_save | 1),
            toggle=hex(fn_toggle | 1),
        ),
        camera_verified=False,
    )
    return plan.features['fn_scene_control']
