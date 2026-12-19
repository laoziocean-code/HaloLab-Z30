# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Virtual Film Camera Profile Manager runtime wiring.

Mounts the position-independent C payload (modules/camera_profile/camera_profile.c)
and binds it to whichever optional photo/sound modules are present in this build:
Photo LUT, Halation, Soft Focus, Film Grain, Date Stamp, and Shutter Sound (+ volume).
"""
import struct
from ...assembly import assemble, constant as c, invoke as n, jump
from ...host import camera_profiles as host
from . import date_stamp, pipeline
from .camera_profile_payload import CODE, SHA256, SIZE

TRAMP_BYTES = 576
PREVIEW_BYTES = 48
WM_HOOK_BYTES = 288
WM_GATE_BYTES = 288


def _wm_hook_asm(ensure, state_offset, atlas_addr, code_addr):
    """wm_hook(r0=args, r1=ctx, r2=lr): fast-path skip + safe live EXIF gather for v2 watermark."""
    return (
        'push {r4-r8,lr};sub sp,#64;mov r4,r0;mov r5,r1;mov r6,r2;'
        f'{n(ensure)}cmp r0,#0;beq out;'
        f'{c("r1", state_offset)}add r7,r0,r1;'
        f'ldr r0,[r7,#24];cmp r0,#0;beq out;'
        f'ldr r0,[r7,#0];and r0,r0,#0xFF;cmp r0,#{host.TOTAL_PROFILES - 1};bhi out;'
        'str r4,[sp];str r5,[sp,#4];str r6,[sp,#8];str r7,[sp,#12];'
        f'{c("r0", atlas_addr)}str r0,[sp,#16];'
        'movs r0,#0;str r0,[sp,#20];str r0,[sp,#24];str r0,[sp,#28];'
        'str r0,[sp,#32];str r0,[sp,#36];str r0,[sp,#40];str r0,[sp,#44];'
        'cmp r5,#0;beq call_wm;'
        f'ldr.w r8,[r5,#{date_stamp.INFO_FIELD}];cmp r8,#0;beq call_wm;'
        # Focal length: info + 0x2484 (num), + 0x2488 (den)
        f'{c("r0", 0x2484)}add r0,r8,r0;ldr r1,[r0];ldr r2,[r0,#4];'
        'str r1,[sp,#20];str r2,[sp,#24];'
        # FNumber: 0x102D4EF5(0, info, rat2, &cnt)
        'movs r0,#0;str r0,[sp,#48];str r0,[sp,#52];str r0,[sp,#56];'
        f'mov r1,r8;add r2,sp,#48;add r3,sp,#56;{n(0x102D4EF4)}'
        'ldr r0,[sp,#56];cmp r0,#0;beq skip_f;'
        'ldr r0,[sp,#48];str r0,[sp,#28];ldr r0,[sp,#52];str r0,[sp,#32];'
        # ExposureTime: 0x102D4E93(0, info, rat2, &cnt)
        'skip_f:movs r0,#0;str r0,[sp,#48];str r0,[sp,#52];str r0,[sp,#56];'
        f'mov r1,r8;add r2,sp,#48;add r3,sp,#56;{n(0x102D4E92)}'
        'ldr r0,[sp,#56];cmp r0,#0;beq skip_e;'
        'ldr r0,[sp,#48];str r0,[sp,#36];ldr r0,[sp,#52];str r0,[sp,#40];'
        # ISO: 0x101DC803(info + 0x13C)
        f'skip_e:{c("r0", 0x13C)}add r0,r8,r0;{n(0x101DC802)}str r0,[sp,#44];'
        f'call_wm:mov r0,sp;{c("r12", code_addr | 1)}blx r12;'
        'out:add sp,#64;pop {r4-r8,pc};'
    )


def _wm_gate_asm(hooks):
    sites = ''.join(c('r1', site + 5) + 'cmp r5,r1;beq gate_hit;' for site in date_stamp.CALL_SITES)
    calls = ''.join(f'ldr r0,[sp];mov r1,r4;mov r2,r5;{n(h)}' for h in hooks)
    return (f'push {{r0-r3,r5,lr}};mov r5,lr;{sites}b gate_out;'
            f'gate_hit:{calls}'
            f'gate_out:pop {{r0-r3,r5,lr}};push.w {{r4-r8,lr}};movs r6,#1;mov r5,r0;movs r1,#0;'
            f'.balign 4;ldr.w pc,[pc,#0];.word {date_stamp.RESUME | 1};')


def install_watermark(plan, downstream=False):
    """Attach the lower-left brand logo & model watermark hook to plan.jpeg_encode_post_hooks."""
    from .cam_watermark_atlas import DATA as ATLAS_DATA, SHA256 as ATLAS_SHA256, SIZE as ATLAS_SIZE
    from .cam_watermark_payload import CODE as WM_CODE, SHA256 as WM_SHA256, SIZE as WM_SIZE

    if len(WM_CODE) != WM_SIZE or len(ATLAS_DATA) != ATLAS_SIZE:
        raise ValueError('cam_watermark payload or atlas is truncated')
    ctrl = plan.features['camera_profile_control']
    ensure = int(plan.features['menu_framework']['functions']['ensure'], 16)
    for site in date_stamp.CALL_SITES:
        if plan.image.read(site, 4) != date_stamp._thumb_bl(site, date_stamp.ENCODE_GATEWAY):
            raise ValueError(f'Unexpected stock encode call at {site:#x}')
    atlas_addr = plan.alloc(ATLAS_DATA)
    code_addr = plan.alloc(WM_CODE)
    hook_addr = plan.alloc(bytes(WM_HOOK_BYTES))
    plan.put(hook_addr, assemble(_wm_hook_asm(ensure, ctrl['state_offset'], atlas_addr, code_addr),
                                 hook_addr, WM_HOOK_BYTES))
    plan.jpeg_encode_post_hooks = list(getattr(plan, 'jpeg_encode_post_hooks', ())) + [hook_addr]
    info = dict(
        hook=hex(hook_addr | 1),
        payload=hex(code_addr | 1),
        payload_bytes=WM_SIZE,
        payload_sha256=WM_SHA256,
        atlas=hex(atlas_addr),
        atlas_bytes=ATLAS_SIZE,
        atlas_sha256=ATLAS_SHA256,
        position='fixed bottom-left brand logo + bottom-right live EXIF',
        camera_verified=False,
    )
    from ..card.core_api import owns_gates
    if owns_gates(plan):
        info['gate'] = 'Core pre-JPEG bus (post-pipeline; pending bus slot)'
    elif downstream:
        info['gate'] = 'shared with date-stamp (brand watermark before stamp)'
    else:
        upstream_pre = list(getattr(plan, 'jpeg_encode_hooks', ()))
        hooks = list(pipeline.gate_hooks(plan, upstream_pre)) + list(plan.jpeg_encode_post_hooks)
        entry = plan.alloc(bytes(WM_GATE_BYTES))
        plan.put(entry, assemble(_wm_gate_asm(hooks), entry, WM_GATE_BYTES))
        address, expected, _ = date_stamp.GATE
        plan.edit(address, jump(address, entry, len(expected)),
                  'Camera brand watermark gate at the stock JPEG encode gateway', expected)
        info.update(gate=hex(address), gate_entry=hex(entry | 1), resume=hex(date_stamp.RESUME | 1))
    plan.features['cam_watermark'] = info
    return info


def _preview_stub(core_cell):
    """plut_preview(r0=plut_state, r1=slot, r2=flags): safe no-op if photo_lut core isn't bound."""
    return (
        f'push {{r4,lr}};{c("r3", core_cell)}ldr r3,[r3];cmp r3,#0;beq out;'
        'adds r3,#17;blx r3;'
        'out:pop {r4,pc};'
    )


def _tramp_asm(op, get, code, presets_addr, preset_count, cfg_write_batch,
               preview_addr, np3_preview_addr, sound_load, aspect_select, offsets, write_sound_cfg):
    """Stack-allocated cp_env (108B) + cp_call (16B), then call camera_profile_entry(&call)."""
    def put_state(env_off, state_off):
        if state_off is None:
            return f'movs r2,#0;str r2,[sp,#{env_off}];'
        return f'{c("r2", state_off)}add r2,r4,r2;str r2,[sp,#{env_off}];'

    def put_u32(env_off, val):
        return f'{c("r2", val)}str r2,[sp,#{env_off}];'

    def put_fn(env_off, addr):
        return put_u32(env_off, (addr | 1) if addr else 0)

    head = (
        'push {r4-r6,lr};sub sp,#128;mov r5,r0;mov r6,r1;'
        f'{n(get)}movs r4,r0;bne have_state;movs r0,#3;b done;'
        'have_state:'
    )
    env_init = (
        put_u32(0, preset_count)
        + put_u32(4, presets_addr)
        + put_fn(8, cfg_write_batch)
        + put_fn(12, preview_addr)
        + put_fn(16, sound_load)
        + put_state(20, offsets['cam'])
        + put_state(24, offsets['plut'])
        + put_u32(28, offsets['plut_str_word'])
        + put_state(32, offsets['hal'])
        + put_state(36, offsets['grain'])
        + put_u32(40, offsets['grain_str_word'])
        + put_u32(44, offsets['grain_nef_word'])
        + put_state(48, offsets['stamp'])
        + put_u32(52, offsets['stamp_style_word'])
        + put_state(56, offsets['sound'])
        + put_u32(60, offsets['sound_busy_word'])
        + put_u32(64, offsets['sound_en_word'])
        + put_u32(68, offsets['sound_sel_word'])
        + put_u32(72, offsets['sound_vol_word'])
        + put_u32(76, 1 if write_sound_cfg else 0)
        + put_state(80, offsets['soft'])
        + put_u32(84, offsets['soft_level_word'])
        + put_state(88, offsets['np3'])
        + put_fn(92, np3_preview_addr)
        + put_state(96, offsets['skin'])
        + put_state(100, offsets['aspect'])
        + put_fn(104, aspect_select)
    )
    call_init = (
        'mov r2,sp;str r2,[sp,#112];'
        f'movs r2,#{op};str r2,[sp,#116];'
        'str r5,[sp,#120];str r6,[sp,#124];'
        f'add r0,sp,#112;{c("r12", code | 1)}blx r12;'
    )
    return head + env_init + call_init + 'done:add sp,#128;pop {r4-r6,pc};'


def add(plan):
    if len(CODE) != SIZE:
        raise ValueError('camera_profile payload is truncated')
    ctrl = plan.features['camera_profile_control']
    fw = plan.features['menu_framework']
    get = int(fw['functions']['get'], 16)
    cfg_write_batch = int(fw['functions']['cfg_write_batch'], 16)

    plut_ctrl = plan.features.get('photo_lut_control')
    np3_ctrl = plan.features.get('cloud_np3_control')
    skin_ctrl = plan.features.get('skin_soften_control')
    aspect_feat = plan.features.get('aspect_profiles')
    hal_ctrl = plan.features.get('halation_control')
    soft_ctrl = plan.features.get('soft_focus_control')
    grain_ctrl = plan.features.get('film_grain_control')
    stamp_ctrl = plan.features.get('date_stamp_control')
    sound_feat = plan.features.get('shutter_sound')

    from .photo_lut_ui import STRENGTH as PLUT_STRENGTH
    from .soft_focus_ui import LEVEL_FIELD as SOFT_LEVEL_FIELD
    from .film_grain_ui import NEF_FIELD as GRAIN_NEF_FIELD, STRENGTH_FIELD as GRAIN_STR_FIELD
    from .date_stamp import COLOR_FIELD as STAMP_COLOR_FIELD
    from ..menu.layout import BUSY as SND_BUSY, CONFIG_MAGIC as SOUND_MAGIC, ENABLED as SND_EN, SELECTED as SND_SEL, VOLUME as SND_VOL

    soft_conflict = False
    if soft_ctrl is not None and sound_feat is not None:
        from .soft_focus_ui import MAGIC as SOFT_MAGIC
        soft_conflict = (SOFT_MAGIC == SOUND_MAGIC)
    write_sound_cfg = sound_feat is not None and not soft_conflict

    offsets = dict(
        cam=ctrl['state_offset'],
        plut=plut_ctrl['state_offset'] if plut_ctrl else None,
        plut_str_word=PLUT_STRENGTH // 4,
        np3=np3_ctrl['state_offset'] if np3_ctrl else None,
        skin=skin_ctrl['state_offset'] if skin_ctrl else None,
        aspect=aspect_feat['state_offset'] if aspect_feat else None,
        hal=hal_ctrl['state_offset'] if hal_ctrl else None,
        soft=soft_ctrl['state_offset'] if soft_ctrl else None,
        soft_level_word=SOFT_LEVEL_FIELD // 4,
        grain=grain_ctrl['state_offset'] if grain_ctrl else None,
        grain_str_word=GRAIN_STR_FIELD // 4,
        grain_nef_word=GRAIN_NEF_FIELD // 4,
        stamp=stamp_ctrl['state_offset'] if stamp_ctrl else None,
        stamp_style_word=STAMP_COLOR_FIELD // 4,
        sound=0 if sound_feat is not None else None,
        sound_busy_word=SND_BUSY // 4,
        sound_en_word=SND_EN // 4,
        sound_sel_word=SND_SEL // 4,
        sound_vol_word=SND_VOL // 4,
    )

    preset_words = []
    for p in host.BUILTIN_PROFILES:
        w1, w2 = host.pack_profile_words(p)
        preset_words.extend((w1, w2))
    presets_addr = plan.alloc(struct.pack(f'<{len(preset_words)}I', *preset_words))

    code = plan.alloc(CODE)
    preview_addr = 0
    if plut_ctrl:
        core_cell = int(plut_ctrl['core_cell'], 16)
        preview_addr = plan.alloc(bytes(PREVIEW_BYTES))
        plan.put(preview_addr, assemble(_preview_stub(core_cell), preview_addr, PREVIEW_BYTES))
    np3_preview_addr = 0
    if np3_ctrl and 'core_cell' in np3_ctrl:
        np3_core_cell = int(np3_ctrl['core_cell'], 16)
        np3_preview_addr = plan.alloc(bytes(PREVIEW_BYTES))
        np3_stub = (
            f'push {{r4,lr}};{c("r3", np3_core_cell)}ldr r3,[r3];cmp r3,#0;beq out;'
            'adds r3,#5;blx r3;'
            'out:pop {r4,pc};'
        )
        plan.put(np3_preview_addr, assemble(np3_stub, np3_preview_addr, PREVIEW_BYTES))
    aspect_select = int(aspect_feat['functions']['aspect_select'], 16) if aspect_feat and 'aspect_select' in aspect_feat.get('functions', {}) else 0
    sound_load = int(sound_feat['functions']['load'], 16) if sound_feat else 0

    tramps = []
    for op in (0, 1, 2, 3):
        addr = plan.alloc(bytes(TRAMP_BYTES))
        plan.put(addr, assemble(
            _tramp_asm(op, get, code, presets_addr, len(host.BUILTIN_PROFILES), cfg_write_batch,
                       preview_addr, np3_preview_addr, sound_load, aspect_select, offsets, write_sound_cfg),
            addr, TRAMP_BYTES))
        tramps.append(addr)

    ops_cell = int(ctrl['ops_cell'], 16)
    plan.put(ops_cell, struct.pack('<4I', *(a | 1 for a in tramps)))

    report = dict(
        payload=hex(code | 1),
        payload_bytes=SIZE,
        payload_sha256=SHA256,
        presets_table=hex(presets_addr),
        custom_count=host.CUSTOM_COUNT,
        cloud_count=host.CLOUD_COUNT,
        film_count=host.FILM_COUNT,
        preset_count=len(host.BUILTIN_PROFILES),
        total_profiles=host.TOTAL_PROFILES,
        preset_names=[p.name for p in host.BUILTIN_PROFILES],
        apply=hex(tramps[0] | 1),
        capture_custom=hex(tramps[1] | 1),
        check_modified=hex(tramps[2] | 1),
        parse_names=hex(tramps[3] | 1),
        preview_stub=hex(preview_addr | 1) if preview_addr else None,
        np3_preview_stub=hex(np3_preview_addr | 1) if np3_preview_addr else None,
        bound_modules=[k for k in ('plut', 'np3', 'skin', 'aspect', 'hal', 'soft', 'grain', 'stamp', 'sound') if offsets[k] is not None],
        write_sound_cfg=write_sound_cfg,
        soft_focus_wls1_conflict=soft_conflict,
        settings_tag='WCP1..WCP3 (SCHEMA_VERSION=3)',
        names_file='Z30/CAM_NAMES.TXT',
        camera_verified=False,
    )
    plan.features['camera_profile'] = report
    return report
