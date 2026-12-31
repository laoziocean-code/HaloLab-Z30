# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 HaloLab Z30 contributors
"""HaloLab Z30 5 GHz Wi-Fi STA high-speed TCP/UDP service loader & env binding."""

import struct

from ...assembly import assemble, constant as c, invoke as n
from . import halolab_sta_payload

# Entry commands (must match enum in modules/halolab_sta/halolab_sta.c)
ENT_TOGGLE = 0
ENT_RUN = 1
ENT_TASK = 2
ENT_WIFI_EVT = 3
ENT_STOP = 4
ENT_CYCLE_NET = 5
ENT_CYCLE_IDLE = 6
ENT_REFRESH_UI = 7
ENT_START = 8
ENT_BOOT_TICK = 9
ENT_TOGGLE_AUTOBOOT = 10
ENT_PARAM_GET = 11
ENT_PARAM_SET = 12
ENT_IMENU_GET = 13
ENT_IMENU_SET = 14
ENT_SLOT_OP = 15
ENT_MODELOOK_GET = 16

# Offsets in struct sta_state
OFF_ON_EVENT = 0
OFF_TASK_ENTRY = 4
OFF_ON_WIFI = 8
OFF_BUSY = 12
OFF_STOP_REQ = 16
OFF_TASK_STATE = 20
OFF_NET_CHOICE = 24
OFF_IDLE_MODE = 28
OFF_STATUS = 32
OFF_SWITCH_TXT = 60
OFF_NET_TXT = 88
OFF_IDLE_TXT = 116
OFF_LOCAL_IP = 144
OFF_CONNECTED = 148
OFF_AUTOBOOT_TXT = 164
OFF_AUTO_BOOT = 192
OFF_BOOT_DONE = 196
STATE_BYTES = 45056  # >= sizeof(struct sta_state) with 2 KiB head_buf + 32 KiB io_buf + alignment

COMMANDS = (
    ('toggle', ENT_TOGGLE),
    ('run', ENT_RUN),
    ('task', ENT_TASK),
    ('wifi_evt', ENT_WIFI_EVT),
    ('stop', ENT_STOP),
    ('cycle_net', ENT_CYCLE_NET),
    ('cycle_idle', ENT_CYCLE_IDLE),
    ('refresh_ui', ENT_REFRESH_UI),
    ('start', ENT_START),
    ('boot_tick', ENT_BOOT_TICK),
    ('toggle_autoboot', ENT_TOGGLE_AUTOBOOT),
)

# Stock Z30 C 1.20 addresses (verified in docs/wireless-entry-points.md & tcp_test.c)
ROM_ADDRS = dict(
    radio_running_ptr=0xC1811A30,
    wifi_events_ptr=0xC1D80BBC,
    ms_clock_ptr=0xC18EB098,
    core_connect_ptr=0xC1093490,
    core_forget_fn=0xC107CF5F,
    fn_sleep_ms=0x1021994B,
    fn_awake_hold=0x10357623,
    fn_awake_release=0x1035764F,
    fn_event_create=0x10199D79,
    fn_event_post=0x10199CDD,
    fn_event_dispatch=0x10199C91,
    fn_task_build=0x10219877,
    fn_task_start=0x10199CD7,
    fn_wifi_boot=0x103C7D05,
    fn_wifi_power=0x103C7D23,
    fn_wifi_country=0x10482DA7,
    fn_wifi_init=0x10482CA5,
    fn_wifi_deinit=0x10482CC5,
    fn_wifi_connect=0x10482E09,
    fn_wifi_disconnect=0x10482E29,
    fn_wifi_netif_up=0x10482E41,
    fn_sock_socket=0x104831E9,
    fn_sock_bind=0x104831FF,
    fn_sock_listen=0x10483227,
    fn_sock_accept=0x1048329D,
    fn_sock_connect=0x104832D5,
    fn_sock_send=0x104832FD,
    fn_sock_sendto=0x1048332F,
    fn_sock_recv=0x104833B5,
    fn_sock_close=0x10483443,
    fn_sock_setopt=0x104834B9,
    fn_sock_getsockname=0x104834FB,
    fn_sock_select=0x1048355B,
    fn_sock_errno=0x10483655,
    fn_cache_clean=0x10204B0D,
    fn_cache_discard=0x104836A9,
    fn_file_set_path=0x1033829F,
    fn_file_open=0x103382A3,
    fn_file_read=0x10338415,
    fn_file_close=0x1033832F,
    fn_fd_write=0x102C8A6B,
    fn_fd_close=0x102C89EF,
    fn_raw_open=0x102C89C5,
    fn_raw_read=0x102C8A3B,
    fn_raw_seek=0x102C8AC7,
    fn_raw_close=0x102C89EF,
    fn_photo_folder=0x10362E11,
    fn_photo_step=0x104623F7,
    fn_photo_record=0x10461E41,
    fn_photo_path=0x104621C9,
    fn_photo_release=0x10461B21,
    lcd_base=0x20144000,
    fn_range_service=0x10035AAC,  # ARM mode (even address, never | 1)
    fn_lv_prep=0x1020A523,
    fn_lv_start=0x1020A47B,
    fn_lv_stop=0x1020A54D,
    fn_lv_stop_tail=0x1020B571,
    fn_lv_get_frame=0x1020B2C1,
    fn_af_drive=0x1020AD39,
    fn_shutter=0x1020A631,
    lv_cb_cell=0xC18CACA0,
    af_cb_cell=0xC18CAA00,
    shutter_cb_cell=0xC18CA9E4,
    fn_setting_get=0x10465985,
    fn_setting_set=0x10465991,
    fn_af_area_set=0x1042B2D9,
    fn_lv_refresh=0x100AA665,
)

# Order of fields in struct sta_env (must match halolab_sta.c exactly)
ENV_FIELDS = (
    'resident_id', 'build_tag_ptr', 'qs_busy_ptr',
    'fn_reload_cams', 'fn_reload_np3', 'fn_reload_lut', 'fn_reload_sound', 'fn_pose_load',
    'fs_success', 'fs_create',
    'radio_running_ptr', 'wifi_events_ptr', 'ms_clock_ptr',
    'core_connect_ptr', 'core_forget_fn',
    'fn_sleep_ms', 'fn_awake_hold', 'fn_awake_release',
    'fn_event_create', 'fn_event_post', 'fn_event_dispatch', 'fn_task_build', 'fn_task_start',
    'fn_wifi_boot', 'fn_wifi_power', 'fn_wifi_country', 'fn_wifi_init', 'fn_wifi_deinit',
    'fn_wifi_connect', 'fn_wifi_disconnect', 'fn_wifi_netif_up',
    'fn_sock_socket', 'fn_sock_bind', 'fn_sock_listen', 'fn_sock_accept', 'fn_sock_connect',
    'fn_sock_send', 'fn_sock_sendto', 'fn_sock_recv', 'fn_sock_close', 'fn_sock_setopt',
    'fn_sock_getsockname', 'fn_sock_select', 'fn_sock_errno',
    'fn_cache_clean', 'fn_cache_discard',
    'fn_file_set_path', 'fn_file_open', 'fn_file_read', 'fn_file_close',
    'fn_fd_write', 'fn_fd_close', 'fn_file_delete', 'fn_file_rename',
    'fn_raw_open', 'fn_raw_read', 'fn_raw_seek', 'fn_raw_close',
    'fn_photo_folder', 'fn_photo_step', 'fn_photo_record', 'fn_photo_path', 'fn_photo_release',
    'no_cb_ptr',
    'lcd_base', 'fn_range_service',
    'fn_lv_prep', 'fn_lv_start', 'fn_lv_stop', 'fn_lv_stop_tail', 'fn_lv_get_frame',
    'fn_af_drive', 'fn_shutter',
    'lv_cb_cell', 'af_cb_cell', 'shutter_cb_cell',
    'fn_setting_get', 'fn_setting_set', 'fn_af_area_set', 'fn_lv_refresh',
    'ptr_plut_state', 'fn_plut_get', 'fn_plut_save', 'fn_plut_preview',
    'fn_tonemode_get', 'fn_face_v2_get', 'fn_bird_v1_get',
    'fn_live_photo_get', 'fn_cam_state_get',
    'fn_fn_scene_get', 'fn_fn_scene_save',
    'fn_fnkey_get', 'fn_fnkey_save',
    'fn_cam_apply', 'fn_cam_pause', 'fn_live_photo_save', 'fn_tonemode_save',
    'fn_pose_get', 'fn_pose_save', 'fn_imenu_state', 'fn_imenu_save', 'fn_imenu_save1',
    'fn_sound_get', 'fn_half_select', 'fn_sound_save',
    'fn_modelook_get', 'fn_modelook_save', 'fn_modelook_apply',
    'fn_np3_get', 'fn_np3_preview',
)


def pack_env(values):
    return struct.pack(f'<{len(ENV_FIELDS)}I', *(values.get(k, 0) & 0xFFFFFFFF for k in ENV_FIELDS))


def add(plan, *, build_tag='dev', resident_id=0):
    """Install the HaloLab 5 GHz STA service before the menu framework builds its page."""
    if not getattr(plan, 'card', False):
        raise ValueError('halolab-sta requires an SD card build')
    code = halolab_sta_payload.CODE
    plan.alloc(bytes(-plan.address % 8))
    payload = plan.alloc(code)
    no_cb = plan.alloc(b'\x70\x47\x00\xbf')  # bx lr; nop
    tag_bytes = (build_tag or 'dev').encode('ascii', 'replace')[:23] + b'\x00'
    tag_addr = plan.alloc(tag_bytes + bytes(-len(tag_bytes) % 4))
    stubs = {name: plan.alloc(bytes(64)) for name, _ in COMMANDS}
    plan.alloc(bytes(-plan.address % 4))
    env_addr = plan.alloc(bytes(len(ENV_FIELDS) * 4))

    # Align struct sta_state to a 64-byte cache line boundary.
    plan.alloc(bytes(-plan.address % 64))
    head = bytearray(208)
    struct.pack_into('<3I', head, 0, stubs['run'] | 1, stubs['task'] | 1, stubs['wifi_evt'] | 1)
    head[OFF_STATUS:OFF_STATUS + 4] = b'OFF\0'
    head[OFF_SWITCH_TXT:OFF_SWITCH_TXT + 12] = b'OFF (Start)\0'
    head[OFF_NET_TXT:OFF_NET_TXT + 11] = b'Auto (1-4)\0'
    head[OFF_IDLE_TXT:OFF_IDLE_TXT + 6] = b'2 min\0'
    head[OFF_AUTOBOOT_TXT:OFF_AUTOBOOT_TXT + 3] = b'ON\0'
    struct.pack_into('<I', head, OFF_AUTO_BOOT, 1)
    state = plan.alloc(bytes(head) + bytes(STATE_BYTES - len(head)))

    qs_info = plan.features.get('quick_share')
    qs_busy_ptr = (int(qs_info['state'], 16) + 12) if qs_info else 0

    nat = plan.profile.natives
    data = plan.profile.data
    env_vals = dict(ROM_ADDRS)
    env_vals.update(
        resident_id=int(resident_id) & 0xFFFFFFFF,
        build_tag_ptr=tag_addr,
        qs_busy_ptr=qs_busy_ptr,
        fn_reload_cams=0,
        fn_reload_np3=0,
        fn_reload_lut=0,
        fn_reload_sound=0,
        fn_pose_load=0,
        fs_success=data['fs_success'],
        fs_create=data['fs_create'],
        fn_file_delete=nat['file_delete'] | 1,
        fn_file_rename=nat['file_rename'] | 1,
        no_cb_ptr=no_cb | 1,
        ptr_plut_state=0,
        fn_plut_get=0,
        fn_plut_save=0,
        fn_plut_preview=0,
        fn_tonemode_get=0,
        fn_face_v2_get=0,
        fn_bird_v1_get=0,
        fn_live_photo_get=0,
        fn_cam_state_get=0,
        fn_fn_scene_get=0,
        fn_fn_scene_save=0,
        fn_fnkey_get=0,
        fn_fnkey_save=0,
        fn_cam_apply=0,
        fn_cam_pause=0,
        fn_live_photo_save=0,
        fn_tonemode_save=0,
        fn_pose_get=0,
        fn_pose_save=0,
        fn_imenu_state=0,
        fn_imenu_save=0,
        fn_imenu_save1=0,
        fn_sound_get=0,
        fn_half_select=0,
        fn_sound_save=0,
        fn_modelook_get=0,
        fn_modelook_save=0,
        fn_modelook_apply=0,
        fn_np3_get=0,
        fn_np3_preview=0,
    )
    plan.put(env_addr, pack_env(env_vals))
    plan.halolab_sta_env_addr = env_addr
    plan.halolab_sta_env_vals = env_vals

    # Stub ABI: halolab_sta(cmd, s, env, a, b)
    for name, cmd in COMMANDS:
        if cmd == ENT_WIFI_EVT:
            # Stock callback passes (event=r0, result=r1).
            asm = (
                f'push {{r4, lr}}; sub sp, #8; movs r4, #0; str r4, [sp];'
                f'mov r3, r0; str r1, [sp];'  # a=event (r3), b=result ([sp])
                f'movs r0, #{cmd}; {c("r1", state)} {c("r2", env_addr)}'
                f'{n(payload)} add sp, #8; pop {{r4, pc}};'
            )
        else:
            asm = (
                f'push {{r4, lr}}; sub sp, #8; movs r4, #0; str r4, [sp];'
                f'movs r3, #0; movs r0, #{cmd}; {c("r1", state)} {c("r2", env_addr)}'
                f'{n(payload)} add sp, #8; pop {{r4, pc}};'
            )
        plan.put(stubs[name], assemble(asm, stubs[name], 64))

    # Direct-call stubs shared with ptp_ext (USB-C / Camera AP) for unified param/imenu control.
    # Signature: u32 stub(r0=ptr) -> calls halolab_sta(ent_cmd, state, env, a=ptr, b=0).
    param_stubs = {}
    for pname, pcmd in (
        ('param_get', ENT_PARAM_GET),
        ('param_set', ENT_PARAM_SET),
        ('imenu_get', ENT_IMENU_GET),
        ('imenu_set', ENT_IMENU_SET),
        ('slot_op', ENT_SLOT_OP),
        ('modelook_get', ENT_MODELOOK_GET),
    ):
        pstub = plan.alloc(bytes(64))
        pasm = (
            f'push {{r4, lr}}; sub sp, #8; movs r4, #0; str r4, [sp];'
            f'mov r3, r0; movs r0, #{pcmd}; {c("r1", state)} {c("r2", env_addr)}'
            f'{n(payload)} add sp, #8; pop {{r4, pc}};'
        )
        plan.put(pstub, assemble(pasm, pstub, 64))
        param_stubs[pname] = pstub
    plan.halolab_param_fns = param_stubs

    # Auto-boot tick hooked into ready_banner's 0x103BC4D0 overlay_draw_extras (runs once at >= 3 s).
    boot_hook = plan.alloc(bytes(64))
    boot_asm = (
        f'push {{r4, lr}};'
        f'{c("r0", state + OFF_BOOT_DONE)}ldr r0,[r0];cmp r0,#0;bne bh_done;'
        f'{c("r0", ROM_ADDRS["ms_clock_ptr"])}ldr r0,[r0];{c("r1", 3000)}cmp r0,r1;blo bh_done;'
        f'{n(stubs["boot_tick"])}'
        f'bh_done:pop {{r4, pc}};'
    )
    plan.put(boot_hook, assemble(boot_asm, boot_hook, 64))
    plan.overlay_draw_extras = list(getattr(plan, 'overlay_draw_extras', ())) + [boot_hook]

    plan.features['halolab_sta'] = dict(
        state=hex(state),
        env=hex(env_addr),
        status=hex(state + OFF_STATUS),
        payload=hex(payload),
        payload_bytes=len(code),
        payload_sha256=halolab_sta_payload.SHA256,
        boot_hook=hex(boot_hook | 1),
        qs_mutex=bool(qs_busy_ptr),
        functions={k: hex(v | 1) for k, v in stubs.items()},
        camera_verified=False,
    )


def bind_reload_fns(plan):
    """Patch live-reload function pointers exported by ptp_ext into halolab_sta's env."""
    env_addr = getattr(plan, 'halolab_sta_env_addr', None)
    reloads = getattr(plan, 'ptp_ext_reload_fns', None)
    if not env_addr or not reloads:
        return
    vals = dict(plan.halolab_sta_env_vals)
    vals['fn_reload_cams'] = (reloads.get('cams', 0) | 1) if reloads.get('cams') else 0
    vals['fn_reload_np3'] = (reloads.get('np3', 0) | 1) if reloads.get('np3') else 0
    vals['fn_reload_lut'] = (reloads.get('lut', 0) | 1) if reloads.get('lut') else 0
    vals['fn_reload_sound'] = (reloads.get('sound', 0) | 1) if reloads.get('sound') else 0
    vals['fn_pose_load'] = (reloads.get('pose', 0) | 1) if reloads.get('pose') else 0
    # Bind optional param-control getters built after halolab_sta.add().
    plut_ctrl = plan.features.get('photo_lut_control') or {}
    plut_fns = plut_ctrl.get('functions') or {}
    vals['fn_plut_get'] = (int(plut_fns['plut_get'], 16) | 1) if 'plut_get' in plut_fns else 0
    vals['fn_plut_save'] = (int(plut_fns['plut_save'], 16) | 1) if 'plut_save' in plut_fns else 0
    plut_feat = plan.features.get('photo_lut') or {}
    core_addr = plut_feat.get('core_address')
    if core_addr:
        vals['fn_plut_preview'] = ((int(core_addr, 16) if isinstance(core_addr, str) else int(core_addr)) + 16) | 1
    tm_get = getattr(plan, 'tonemode_get', 0)
    vals['fn_tonemode_get'] = (int(tm_get) | 1) if tm_get else 0
    tm_ctrl = plan.features.get('tone_mode_control') or {}
    tm_fns = tm_ctrl.get('functions') or {}
    vals['fn_tonemode_save'] = (int(tm_fns['tonemode_save'], 16) | 1) if 'tonemode_save' in tm_fns else 0
    fv_ctrl = plan.features.get('face_v2_control') or {}
    fv_fns = fv_ctrl.get('functions') or {}
    vals['fn_face_v2_get'] = (int(fv_fns['facev2_get'], 16) | 1) if 'facev2_get' in fv_fns else 0
    bv_ctrl = plan.features.get('bird_v1_control') or {}
    bv_fns = bv_ctrl.get('functions') or {}
    vals['fn_bird_v1_get'] = (int(bv_fns['birdv1_get'], 16) | 1) if 'birdv1_get' in bv_fns else 0
    lp_ctrl = plan.features.get('live_photo_control') or {}
    lp_fns = lp_ctrl.get('functions') or {}
    vals['fn_live_photo_get'] = (int(lp_fns['live_get'], 16) | 1) if 'live_get' in lp_fns else 0
    vals['fn_live_photo_save'] = (int(lp_fns['live_save'], 16) | 1) if 'live_save' in lp_fns else 0
    cam_ctrl = plan.features.get('camera_profile_control') or {}
    cam_fns = cam_ctrl.get('functions') or {}
    vals['fn_cam_state_get'] = (int(cam_fns['cam_get'], 16) | 1) if 'cam_get' in cam_fns else 0
    cam_feat = plan.features.get('camera_profile') or {}
    vals['fn_cam_apply'] = (int(cam_feat['apply'], 16) | 1) if 'apply' in cam_feat else 0
    vals['fn_cam_pause'] = (int(cam_feat['pause'], 16) | 1) if 'pause' in cam_feat else 0
    fn_scene = plan.features.get('fn_scene_control') or {}
    fn_scene_fns = fn_scene.get('functions') or {}
    scene_getter = fn_scene_fns.get('load') or fn_scene_fns.get('get')
    vals['fn_fn_scene_get'] = (int(scene_getter, 16) | 1) if scene_getter else 0
    vals['fn_fn_scene_save'] = (int(fn_scene_fns['save'], 16) | 1) if 'save' in fn_scene_fns else 0
    fn_zebra = plan.features.get('fn_zebra_control') or {}
    fn_zebra_fns = fn_zebra.get('functions') or {}
    vals['fn_fnkey_get'] = (int(fn_zebra_fns['fnkey_get'], 16) | 1) if 'fnkey_get' in fn_zebra_fns else 0
    vals['fn_fnkey_save'] = (int(fn_zebra_fns['fnkey_save'], 16) | 1) if 'fnkey_save' in fn_zebra_fns else 0
    pose_ctrl = plan.features.get('pose_guide_control') or {}
    pose_fns = pose_ctrl.get('functions') or {}
    vals['fn_pose_get'] = (int(pose_fns['pose_get'], 16) | 1) if 'pose_get' in pose_fns else 0
    vals['fn_pose_save'] = (int(pose_fns['pose_save'], 16) | 1) if 'pose_save' in pose_fns else 0
    imenu_st = plan.features.get('imenu_page2_state') or {}
    imenu_fns = imenu_st.get('functions') or {}
    vals['fn_imenu_state'] = (int(imenu_fns['imenu_state'], 16) | 1) if 'imenu_state' in imenu_fns else 0
    vals['fn_imenu_save'] = (int(imenu_fns['imenu_save'], 16) | 1) if 'imenu_save' in imenu_fns else 0
    vals['fn_imenu_save1'] = (int(imenu_fns['imenu_save1'], 16) | 1) if 'imenu_save1' in imenu_fns else 0
    snd_feat = plan.features.get('shutter_sound') or {}
    snd_fns = snd_feat.get('functions') or {}
    snd_ensure = snd_fns.get('ensure') or snd_fns.get('get')
    vals['fn_sound_get'] = (int(snd_ensure, 16) | 1) if snd_ensure else 0
    vals['fn_half_select'] = (int(snd_fns['half_select'], 16) | 1) if 'half_select' in snd_fns else 0
    vals['fn_sound_save'] = (int(snd_fns['save_settings'], 16) | 1) if 'save_settings' in snd_fns else 0
    ml_ctrl = plan.features.get('mode_look_memory_control') or {}
    ml_fns = ml_ctrl.get('functions') or {}
    ml_feat = plan.features.get('mode_look_memory') or {}
    vals['fn_modelook_get'] = (int(ml_fns['modelook_get'], 16) | 1) if 'modelook_get' in ml_fns else 0
    vals['fn_modelook_save'] = (int(ml_fns['modelook_save'], 16) | 1) if 'modelook_save' in ml_fns else 0
    vals['fn_modelook_apply'] = (int(ml_feat['apply_mode'], 16) | 1) if 'apply_mode' in ml_feat else 0
    np3_ctrl = plan.features.get('cloud_np3_control') or {}
    np3_fns = np3_ctrl.get('functions') or {}
    vals['fn_np3_get'] = (int(np3_fns['np3_get'], 16) | 1) if 'np3_get' in np3_fns else 0
    np3_feat = plan.features.get('cloud_np3') or {}
    np3_core = np3_feat.get('core')
    vals['fn_np3_preview'] = ((int(np3_core, 16) & ~1) + 5) if np3_core else 0
    plan.put(env_addr, pack_env(vals))
    plan.features['halolab_sta']['live_reload'] = {
        k: bool(vals[v])
        for k, v in (
            ('cams', 'fn_reload_cams'),
            ('np3', 'fn_reload_np3'),
            ('lut', 'fn_reload_lut'),
            ('sound', 'fn_reload_sound'),
            ('pose', 'fn_pose_load'),
        )
    }
