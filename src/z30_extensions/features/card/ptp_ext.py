# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 HaloLab Z30 contributors
"""HaloLab Z30 PTP extension handler (0x9F80..0x9F84) & safe POSE.BIN loader.

Hooks into Core API's `core_ptp_register` (before `core_init` seals the bus) on
`core_api=True` card builds, or chains directly onto `debug_ptp.S_EXT_HANDLER`
(+0x60) on non-`core_api` card builds. Never modifies the resident loader.
"""
import struct

from ...assembly import assemble, constant as c
from . import debug_ptp, loader as cl
from .ptp_ext_payload import CODE, SHA256, SIZE

OP_CAPS = 0x9F80
OP_BEGIN = 0x9F81
OP_CHUNK = 0x9F82
OP_COMMIT = 0x9F83
OP_ABORT = 0x9F84
OP_RELOAD = 0x9F85
OP_STAT_LIVE = 0x9F86
OP_READ_LIVE = 0x9F87
OP_PARAM_GET = 0x9F88
OP_PARAM_SET = 0x9F89
OP_IMENU_GET = 0x9F8A
OP_IMENU_SET = 0x9F8B
OP_SLOT_OP = 0x9F8C
OP_MODELOOK_GET = 0x9F8D

OPCODES = (
    OP_CAPS, OP_BEGIN, OP_CHUNK, OP_COMMIT, OP_ABORT,
    OP_RELOAD, OP_STAT_LIVE, OP_READ_LIVE,
    OP_PARAM_GET, OP_PARAM_SET, OP_IMENU_GET, OP_IMENU_SET,
    OP_SLOT_OP, OP_MODELOOK_GET,
)

ACT_INIT = 0
ACT_LOOKUP = 1
ACT_CAPS = 2
ACT_BEGIN = 3
ACT_CHUNK_PRE = 4
ACT_CHUNK_DATA = 5
ACT_COMMIT = 6
ACT_ABORT = 7
ACT_POSE_LOAD = 8
ACT_RELOAD = 10
ACT_STAT_LIVE = 11
ACT_READ_LIVE = 12
ACT_PARAM_GET = 13
ACT_PARAM_SET = 14
ACT_IMENU_GET = 15
ACT_IMENU_PRE = 16
ACT_IMENU_DATA = 17
ACT_SLOT_OP = 18
ACT_MODELOOK_GET = 19

FS_SEEK = 0x102C8A98

ENV_FLAG_HAS_CORE_API = 1

KIND_NP3 = 1
KIND_LUT = 2
KIND_NAMES = 3
KIND_POSE = 4
KIND_SHUTTER = 5
KIND_POSE_NAMES = 6
KIND_CAMS_CFG = 7
KIND_STA_WIFI = 8
KIND_QS_PHONES = 9

MAX_FILE_BYTES = 80 * 1024 * 1024
POSE_MIN_BYTES = 8
POSE_MAX_BYTES = 65536
POSE_NAMES_MAX_BYTES = 4096


def _entry_stub(entry_addr, env_addr, action, *, forward_args=False, always_one=False):
    if always_one:
        return (
            f'push {{r4, lr}};'
            f'movs r0, #{action}; movs r1, #0; movs r2, #0;'
            f'{c("r3", env_addr)} {c("r12", entry_addr | 1)} blx r12;'
            f'movs r0, #1; pop {{r4, pc}};'
        )
    if forward_args:
        return (
            f'mov r2, r1; mov r1, r0; movs r0, #{action};'
            f'{c("r3", env_addr)} {c("r12", entry_addr | 1)} bx r12;'
        )
    return (
        f'movs r0, #{action}; movs r1, #0; movs r2, #0;'
        f'{c("r3", env_addr)} {c("r12", entry_addr | 1)} bx r12;'
    )


def add(plan, *, build_tag='dev', resident_id=0):
    """Install `ptp_ext` (0x9F80..0x9F84) and optional `A:\\Z30\\POSE.BIN` override."""
    if not getattr(plan, 'card', False):
        raise ValueError('ptp_ext is only available in SD card builds')
    if len(CODE) != SIZE or SIZE % 4:
        raise ValueError('ptp_ext payload is truncated')

    has_core_api = getattr(plan, 'core_api', None) is not None
    core_api_table = plan.core_api['api_table'] if has_core_api else 0
    pose_tpl_cell = getattr(plan, 'pose_tpl_cell', 0)
    pose_names_cell = getattr(plan, 'pose_names_cell', 0)

    p = plan.profile
    nat = p.natives
    data = p.data

    plan.alloc(bytes(-plan.address % 4))
    code_addr = plan.alloc(CODE)
    state_cell = plan.alloc(bytes(4))
    tag_bytes = (build_tag or 'dev').encode('ascii', 'replace')[:31] + b'\x00'
    tag_addr = plan.alloc(tag_bytes + bytes(-len(tag_bytes) % 4))
    recs_addr = plan.alloc(bytes(len(OPCODES) * 28))
    env_addr = plan.alloc(bytes(41 * 4))

    def alloc_stub(name, asm, cap=64):
        addr = plan.alloc(bytes(cap))
        plan.put(addr, assemble(asm, addr, cap))
        return addr

    idle_addr = alloc_stub('idle', 'movs r0, #0; bx lr;', 16)
    init_addr = alloc_stub('init', _entry_stub(code_addr, env_addr, ACT_INIT), 48)
    lookup_addr = alloc_stub('lookup', _entry_stub(code_addr, env_addr, ACT_LOOKUP, forward_args=True), 48)
    dispatch_addr = alloc_stub(
        'dispatch',
        f'mov r1, r0; movs r0, #{ACT_LOOKUP}; movs r2, #0;'
        f'{c("r3", env_addr)} {c("r12", code_addr | 1)} bx r12;',
        48,
    )
    caps_addr = alloc_stub('caps', _entry_stub(code_addr, env_addr, ACT_CAPS, forward_args=True), 48)
    begin_addr = alloc_stub('begin', _entry_stub(code_addr, env_addr, ACT_BEGIN, forward_args=True), 48)
    chunk_pre_addr = alloc_stub('chunk_pre', _entry_stub(code_addr, env_addr, ACT_CHUNK_PRE, forward_args=True), 48)
    chunk_data_addr = alloc_stub('chunk_data', _entry_stub(code_addr, env_addr, ACT_CHUNK_DATA, forward_args=True), 48)
    commit_addr = alloc_stub('commit', _entry_stub(code_addr, env_addr, ACT_COMMIT, forward_args=True), 48)
    abort_addr = alloc_stub('abort', _entry_stub(code_addr, env_addr, ACT_ABORT, forward_args=True), 48)
    reload_addr = alloc_stub('reload', _entry_stub(code_addr, env_addr, ACT_RELOAD, forward_args=True), 48)
    stat_live_addr = alloc_stub('stat_live', _entry_stub(code_addr, env_addr, ACT_STAT_LIVE, forward_args=True), 48)
    read_live_addr = alloc_stub('read_live', _entry_stub(code_addr, env_addr, ACT_READ_LIVE, forward_args=True), 48)
    param_get_addr = alloc_stub('param_get', _entry_stub(code_addr, env_addr, ACT_PARAM_GET, forward_args=True), 48)
    param_set_addr = alloc_stub('param_set', _entry_stub(code_addr, env_addr, ACT_PARAM_SET, forward_args=True), 48)
    imenu_get_addr = alloc_stub('imenu_get', _entry_stub(code_addr, env_addr, ACT_IMENU_GET, forward_args=True), 48)
    imenu_pre_addr = alloc_stub('imenu_pre', _entry_stub(code_addr, env_addr, ACT_IMENU_PRE, forward_args=True), 48)
    imenu_data_addr = alloc_stub('imenu_data', _entry_stub(code_addr, env_addr, ACT_IMENU_DATA, forward_args=True), 48)
    slot_op_addr = alloc_stub('slot_op', _entry_stub(code_addr, env_addr, ACT_SLOT_OP, forward_args=True), 48)
    modelook_get_addr = alloc_stub('modelook_get', _entry_stub(code_addr, env_addr, ACT_MODELOOK_GET, forward_args=True), 48)
    pose_load_addr = alloc_stub(
        'pose_load', _entry_stub(code_addr, env_addr, ACT_POSE_LOAD, always_one=True), 48
    ) if (pose_tpl_cell or pose_names_cell) else 0

    # Live-reload stubs (zero-reboot refresh after 0x9F81..0x9F83 writes)
    fw = plan.features.get('menu_framework')
    fw_ensure = int(fw['functions']['ensure'], 16) if fw else 0

    reload_cams_addr = 0
    cam_ctrl = plan.features.get('camera_profile_control')
    cam_feat = plan.features.get('camera_profile')
    if fw_ensure and cam_ctrl and cam_feat:
        cam_restore = int(cam_ctrl['functions']['cam_restore'], 16)
        cam_apply = int(cam_feat['apply'], 16)
        cam_state_off = cam_ctrl['state_offset']
        from ...host import camera_profiles as cp_host
        reload_cams_addr = alloc_stub(
            'reload_cams',
            f'push {{r4-r5,lr}};'
            f'{c("r12", fw_ensure | 1)}blx r12;cmp r0,#0;beq rc_fail;mov r5,r0;'
            f'{c("r12", cam_restore | 1)}blx r12;'
            f'{c("r1", cam_state_off)}add r4,r5,r1;ldr r0,[r4];'
            f'{c("r1", cp_host.FLAG_PAUSED)}tst r0,r1;bne rc_ok;'
            f'and r0,r0,#0xFF;cmp r0,#{cp_host.TOTAL_PROFILES};bhs rc_ok;'
            f'movs r1,#0;{c("r12", cam_apply | 1)}blx r12;'
            'rc_ok:movs r0,#1;pop {r4-r5,pc};'
            'rc_fail:movs r0,#0;pop {r4-r5,pc};',
            96,
        )

    reload_np3_addr = 0
    np3_ctrl = plan.features.get('cloud_np3_control')
    if np3_ctrl and 'core_cell' in np3_ctrl:
        np3_cell = int(np3_ctrl['core_cell'], 16)
        reload_np3_addr = alloc_stub(
            'reload_np3',
            f'push {{r4,lr}};{c("r3", np3_cell)}ldr r3,[r3];cmp r3,#0;beq rn_done;'
            'movs r0,#1;adds r3,#1;blx r3;'
            'rn_done:movs r0,#1;pop {r4,pc};',
            48,
        )

    reload_lut_addr = 0
    plut_ctrl = plan.features.get('photo_lut_control')
    if plut_ctrl and 'core_cell' in plut_ctrl:
        plut_cell = int(plut_ctrl['core_cell'], 16)
        reload_lut_addr = alloc_stub(
            'reload_lut',
            f'push {{r4,lr}};{c("r3", plut_cell)}ldr r3,[r3];cmp r3,#0;beq rl_done;'
            'movs r0,#1;adds r3,#13;blx r3;'
            'rl_done:movs r0,#1;pop {r4,pc};',
            48,
        )

    reload_sound_addr = 0
    sound_feat = plan.features.get('shutter_sound')
    if fw_ensure and sound_feat and 'load' in sound_feat.get('functions', {}):
        sound_load = int(sound_feat['functions']['load'], 16)
        half_sel_fn = sound_feat['functions'].get('half_select')
        from ..menu.layout import ENABLED as SND_EN, HALF_BUFFER as SND_HALF_BUF, SELECTED as SND_SEL
        half_reload = ''
        if half_sel_fn:
            half_sel_addr = int(half_sel_fn, 16)
            half_reload = (
                f'ldr r1,[r4,#{SND_HALF_BUF}];cmp r1,#0;beq rs_done;'
                f'ldr r0,[r1,#{SND_EN}];cmp r0,#0;beq rs_done;'
                f'mov r1,r4;{c("r12", half_sel_addr | 1)}blx r12;'
            )
        reload_sound_addr = alloc_stub(
            'reload_sound',
            f'push {{r4,lr}};{c("r12", fw_ensure | 1)}blx r12;cmp r0,#0;beq rs_done;mov r4,r0;'
            f'ldr r0,[r4,#{SND_SEL}];{c("r12", sound_load | 1)}blx r12;'
            f'{half_reload}'
            'rs_done:movs r0,#1;pop {r4,pc};',
            96,
        )

    recs = b''.join([
        struct.pack('<7I', OP_CAPS, 1, 0, 0, caps_addr | 1, idle_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_BEGIN, 1, 0, 0, begin_addr | 1, idle_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_CHUNK, 0, 0, debug_ptp.DATA_OUT_GETTER,
                    chunk_pre_addr | 1, chunk_data_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_COMMIT, 1, 0, 0, commit_addr | 1, idle_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_ABORT, 1, 0, 0, abort_addr | 1, idle_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_RELOAD, 1, 0, 0, reload_addr | 1, idle_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_STAT_LIVE, 1, 0, 0, stat_live_addr | 1, idle_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_READ_LIVE, 1, 0, 0, read_live_addr | 1, idle_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_PARAM_GET, 1, 0, 0, param_get_addr | 1, idle_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_PARAM_SET, 1, 0, 0, param_set_addr | 1, idle_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_IMENU_GET, 1, 0, 0, imenu_get_addr | 1, idle_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_IMENU_SET, 0, 0, debug_ptp.DATA_OUT_GETTER,
                    imenu_pre_addr | 1, imenu_data_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_SLOT_OP, 1, 0, 0, slot_op_addr | 1, idle_addr | 1, idle_addr | 1),
        struct.pack('<7I', OP_MODELOOK_GET, 1, 0, 0, modelook_get_addr | 1, idle_addr | 1, idle_addr | 1),
    ])
    plan.put(recs_addr, recs)

    pfns = getattr(plan, 'halolab_param_fns', None) or {}
    flags = ENV_FLAG_HAS_CORE_API if has_core_api else 0
    env = struct.pack(
        '<41I',
        flags,
        debug_ptp.DEBUG_STATE_CELL,
        core_api_table,
        state_cell,
        pose_tpl_cell,
        int(resident_id) & 0xFFFFFFFF,
        tag_addr,
        recs_addr,
        lookup_addr | 1,
        dispatch_addr | 1,
        nat['pool_alloc'] | 1,
        nat['pool_free'] | 1,
        nat['memset'] | 1,
        cl.SET_PATH | 1,
        cl.OPEN | 1,
        cl.READ | 1,
        cl.CLOSE | 1,
        cl.FD_WRITE | 1,
        cl.FD_CLOSE | 1,
        nat['file_delete'] | 1,
        nat['file_rename'] | 1,
        nat['cache_clean'] | 1,
        debug_ptp.DATA_BUFFER | 1,
        debug_ptp.DATA_CAPACITY | 1,
        debug_ptp.DATA_HEADER | 1,
        debug_ptp.SEND_DATA | 1,
        debug_ptp.RESPOND | 1,
        data['fs_success'],
        data['fs_create'],
        pose_names_cell,
        (reload_cams_addr | 1) if reload_cams_addr else 0,
        (reload_np3_addr | 1) if reload_np3_addr else 0,
        (reload_lut_addr | 1) if reload_lut_addr else 0,
        (reload_sound_addr | 1) if reload_sound_addr else 0,
        FS_SEEK | 1,
        (pfns['param_get'] | 1) if pfns.get('param_get') else 0,
        (pfns['param_set'] | 1) if pfns.get('param_set') else 0,
        (pfns['imenu_get'] | 1) if pfns.get('imenu_get') else 0,
        (pfns['imenu_set'] | 1) if pfns.get('imenu_set') else 0,
        (pfns['slot_op'] | 1) if pfns.get('slot_op') else 0,
        (pfns['modelook_get'] | 1) if pfns.get('modelook_get') else 0,
    )
    plan.put(env_addr, env)

    plan.on_load(init_addr)
    if pose_load_addr:
        plan.on_load(pose_load_addr)

    plan.ptp_ext_reload_fns = dict(
        pose=pose_load_addr,
        cams=reload_cams_addr,
        np3=reload_np3_addr,
        lut=reload_lut_addr,
        sound=reload_sound_addr,
    )

    info = dict(
        payload=hex(code_addr | 1),
        payload_bytes=SIZE,
        payload_sha256=SHA256,
        env=hex(env_addr),
        state_cell=hex(state_cell),
        records=hex(recs_addr),
        core_api_registered=has_core_api,
        pose_override=bool(pose_tpl_cell),
        pose_tpl_cell=hex(pose_tpl_cell) if pose_tpl_cell else None,
        pose_names_cell=hex(pose_names_cell) if pose_names_cell else None,
        max_file_bytes=MAX_FILE_BYTES,
        opcodes=dict(
            caps=hex(OP_CAPS),
            begin=hex(OP_BEGIN),
            chunk=hex(OP_CHUNK),
            commit=hex(OP_COMMIT),
            abort=hex(OP_ABORT),
            reload=hex(OP_RELOAD),
            stat_live=hex(OP_STAT_LIVE),
            read_live=hex(OP_READ_LIVE),
            param_get=hex(OP_PARAM_GET),
            param_set=hex(OP_PARAM_SET),
            imenu_get=hex(OP_IMENU_GET),
            imenu_set=hex(OP_IMENU_SET),
            slot_op=hex(OP_SLOT_OP),
            modelook_get=hex(OP_MODELOOK_GET),
        ),
        slot_op=bool(pfns.get('slot_op')),
        mode_look=bool(pfns.get('modelook_get')),
        pose_style=True,
        param_ctrl=bool(pfns.get('param_get')),
        live_read=True,
        live_reload=dict(
            cams=bool(reload_cams_addr),
            np3=bool(reload_np3_addr),
            lut=bool(reload_lut_addr),
            sound=bool(reload_sound_addr),
            pose=bool(pose_tpl_cell or pose_names_cell),
        ),
        functions=dict(
            init=hex(init_addr | 1),
            lookup=hex(lookup_addr | 1),
            dispatch=hex(dispatch_addr | 1),
            caps=hex(caps_addr | 1),
            begin=hex(begin_addr | 1),
            chunk_pre=hex(chunk_pre_addr | 1),
            chunk_data=hex(chunk_data_addr | 1),
            commit=hex(commit_addr | 1),
            abort=hex(abort_addr | 1),
            reload=hex(reload_addr | 1),
            pose_load=hex(pose_load_addr | 1) if pose_load_addr else None,
        ),
    )
    plan.features['ptp_ext'] = info
    return info
