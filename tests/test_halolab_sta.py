# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 HaloLab Z30 contributors
"""Unit, Unicorn execution, and card-link tests for halolab_sta (5 GHz STA TCP/UDP service)."""
import hashlib
import json
import struct
import unittest
import zlib
from pathlib import Path

from z30_extensions.card import build_card, build_resident
from z30_extensions.container import extract_eg
from z30_extensions.features.connect import halolab_sta as sta
from z30_extensions.features.connect import halolab_sta_payload as payload

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'Z_30_0120.bin'

HL_REQ_MAGIC = 0x31534C48
HL_RESP_MAGIC = 0x31524C48
HL_BEACON_MAGIC = 0x335A4C48

CMD_PING = 0x01
CMD_LIST_PHOTOS = 0x02
CMD_READ_THUMB = 0x03
CMD_READ_FILE = 0x04
CMD_BEGIN_WRITE = 0x05
CMD_WRITE_CHUNK = 0x06
CMD_COMMIT_WRITE = 0x07
CMD_ABORT_WRITE = 0x08
CMD_RELOAD_MASK = 0x09
CMD_STAT_LIVE_BATCH = 0x0A
CMD_READ_LIVE_CHUNK = 0x0B
CMD_SHUTDOWN_STA = 0x0C
CMD_GRAB_LV = 0x0D
CMD_LV_JPEG_START = 0x0E
CMD_LV_JPEG_STOP = 0x0F
CMD_LV_JPEG_GRAB = 0x10
CMD_AF_DRIVE = 0x11
CMD_CAPTURE = 0x12

try:
    from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, UC_PROT_ALL
    from unicorn.arm_const import (
        UC_ARM_REG_LR,
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_R1,
        UC_ARM_REG_R2,
        UC_ARM_REG_R3,
        UC_ARM_REG_SP,
    )
except ImportError:
    Uc = None


def req_pkt(cmd, p0=0, p1=0, data=b''):
    return struct.pack('<IHHIII', HL_REQ_MAGIC, cmd, 0, p0, p1, len(data)) + data


def parse_resps(raw):
    out = []
    pos = 0
    while pos + 16 <= len(raw):
        magic, status, flags, aux, plen = struct.unpack_from('<IHHII', raw, pos)
        assert magic == HL_RESP_MAGIC, f'bad resp magic {magic:#x} at {pos}'
        pos += 16
        assert pos + plen <= len(raw), f'truncated payload at {pos}'
        out.append((status, flags, aux, raw[pos:pos + plen]))
        pos += plen
    assert pos == len(raw), f'trailing bytes {len(raw) - pos}'
    return out


class HalolabStaPayloadTests(unittest.TestCase):
    def test_payload_hash_and_alignment(self):
        self.assertEqual(len(payload.CODE), payload.SIZE)
        self.assertEqual(hashlib.sha256(payload.CODE).hexdigest(), payload.SHA256)
        self.assertEqual(payload.SIZE % 4, 0)

    def test_card_build_links_halolab_sta_and_reloads(self):
        if not SOURCE.is_file():
            self.skipTest('needs Z_30_0120.bin')
        stock = extract_eg(SOURCE.read_bytes())
        resident = build_resident(stock)
        patch, report = build_card(
            stock, ['halolab-full'], resident,
            menu_tab=True, build_tag='m2-ut', ready_banner=True, core_api=True,
        )
        self.assertGreater(len(patch.tail), 0)
        feats = report['features']
        self.assertIn('halolab_sta', feats)
        self.assertIn('halolab_sta_control', feats)
        hs = feats['halolab_sta']
        self.assertEqual(hs['payload_sha256'], payload.SHA256)
        self.assertTrue(hs['qs_mutex'])
        for key in ('cams', 'np3', 'lut', 'sound', 'pose'):
            self.assertTrue(hs['live_reload'][key], f'missing reload fn {key}')
        self.assertEqual(feats['halolab_sta_control']['page_index'], 1010)
        self.assertIn('boot_hook', hs)
        self.assertEqual(feats['quick_share_playback']['hlsta_row'], 14)
        self.assertIsNotNone(feats['quick_share_playback']['hlsta_wake'])


@unittest.skipUnless(Uc, 'requires Unicorn')
class HalolabStaUnicornTests(unittest.TestCase):
    CODE_BASE = 0x10000000
    DATA_BASE = 0x20000000
    STATE_ADDR = 0x20010000  # 64B aligned
    ENV_ADDR = 0x20008000
    TAG_ADDR = 0x20004000
    STACK_TOP = 0x20040000
    STUB_BASE = 0x10020000
    STOP_ADDR = 0x10040000

    def _make_vm(self, *, files=None, radio_running=0, qs_busy=0, join_ok=True, fail_joins=0,
                 join_err_code=1, tcp_rx=b'', idle_after_clients=True, idle_select_zeros=0, sendto_fail=False):
        u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        u.mem_map(self.CODE_BASE, 0x00100000, UC_PROT_ALL)
        u.mem_map(self.DATA_BASE, 0x00300000, UC_PROT_ALL)
        u.mem_write(self.CODE_BASE, payload.CODE)
        u.mem_write(self.TAG_ADDR, b'm2-ut\x00')

        radio_ptr = self.DATA_BASE + 0x01000
        wifi_events_ptr = self.DATA_BASE + 0x01100
        ms_clock_ptr = self.DATA_BASE + 0x01200
        qs_busy_ptr = self.DATA_BASE + 0x01300
        photo_path_buf = self.DATA_BASE + 0x01400
        lcd_base = self.DATA_BASE + 0x050000
        lv_y_buf = self.DATA_BASE + 0x060000
        lv_uv_buf = self.DATA_BASE + 0x0E0000
        u.mem_write(radio_ptr, bytes([radio_running, 0, 0, 0]))
        u.mem_write(qs_busy_ptr, struct.pack('<I', qs_busy))
        u.mem_write(ms_clock_ptr, struct.pack('<I', 1000))
        # Seed LCD registers (720x480, pitch 768, slot 0)
        u.mem_write(lcd_base + 0x204, struct.pack('<I', 720 | (480 << 16)))
        u.mem_write(lcd_base + 0x210, struct.pack('<I', lv_y_buf))
        u.mem_write(lcd_base + 0x220, struct.pack('<I', lv_uv_buf))
        u.mem_write(lcd_base + 0x240, struct.pack('<I', 768))
        u.mem_write(lcd_base + 0x250, struct.pack('<I', 768))
        u.mem_write(lcd_base + 0x260, struct.pack('<I', 0))

        st = {
            'files': {k: bytearray(v) for k, v in (files or {}).items()},
            'open_objs': {},
            'open_raws': {},
            'next_fd': 3,
            'ms': 1000,
            'awake_held': [],
            'awake_released': [],
            'wifi_ssids': [],
            'join_calls': 0,
            'event_posts': 0,
            'wifi_power_calls': [],
            'beacons': [],
            'bound_ports': [],
            'select_masks': [],
            'closed_fds': [],
            'sendto_fail': sendto_fail,
            'tx': bytearray(),
            'rx': bytearray(tcp_rx),
            'idle_select_zeros': idle_select_zeros,
            'client_statuses': [],
            'status_at_ping': None,
            'listen_fd': None,
            'connect_targets': [],
            'client_served': False,
            'reloaded': [],
            'deleted': [],
            'renamed': [],
            'photos': [
                (0x00200001, r'A:\DCIM\100NZ_30\DSC_0001.JPG'),
                (0x00200002, r'A:\DCIM\100NZ_30\DSC_0002.NEF'),
            ],
            'photo_step_idx': 0,
            'photo_filter_kinds': [],
            'range_inv_calls': 0,
            'lcd_base': lcd_base,
            'lv_y_buf': lv_y_buf,
            'lv_uv_buf': lv_uv_buf,
            'lv_calls': [],
            'lv_desc_addr': self.DATA_BASE + 0x160000,
            'lv_jpeg_addr': self.DATA_BASE + 0x170000,
            'lv_jpeg_data': b'\xff\xd8\xff\xe0' + b'L' * 1020 + b'\xff\xd9',
            'flag_offsets': {},
        }

        def read_cstr(ptr, max_len=128):
            raw = bytes(u.mem_read(ptr, max_len))
            return raw.split(b'\x00', 1)[0].decode('ascii', 'replace')

        def read_u32(addr):
            return struct.unpack('<I', u.mem_read(addr, 4))[0]

        def set_state_str(off, text):
            raw = text.encode('ascii')[:27] + b'\x00'
            u.mem_write(self.STATE_ADDR + off, raw)

        stubs = {}
        cursor = [self.STUB_BASE]

        def reg(name, fn):
            addr = cursor[0]
            cursor[0] += 4
            u.mem_write(addr, b'\x70\x47')  # bx lr
            stubs[name] = addr | 1

            def hook(uc, _a, _s, _d):
                ret = fn(uc)
                uc.reg_write(UC_ARM_REG_R0, (ret or 0) & 0xFFFFFFFF)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

            u.hook_add(UC_HOOK_CODE, hook, begin=addr, end=addr)
            return stubs[name]

        def fn_sleep(uc):
            ms = uc.reg_read(UC_ARM_REG_R0)
            st['ms'] += ms
            u.mem_write(ms_clock_ptr, struct.pack('<I', st['ms'] & 0xFFFFFFFF))
            return 0

        def fn_set_path(uc):
            obj, p = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
            path = read_cstr(p)
            slot = self.DATA_BASE + 0x02000 + (st['next_fd'] % 8) * 128
            u.mem_write(slot, path.encode('ascii') + b'\x00')
            u.mem_write(obj, struct.pack('<I', slot))
            return 0

        def fn_file_open(uc):
            obj, mode = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
            path = read_cstr(read_u32(obj))
            if mode == 1:
                st['files'][path] = bytearray()
            elif path not in st['files']:
                return 0xFFFFFFFF
            fd = st['next_fd']
            st['next_fd'] += 1
            st['open_objs'][fd] = [path, st['files'][path], 0]
            u.mem_write(obj + 8, struct.pack('<I', fd))
            return 0

        def fn_file_read(uc):
            obj, buf, req, got_ptr = (
                uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3),
            )
            h = st['open_objs'][read_u32(obj + 8)]
            chunk = bytes(h[1][h[2]:h[2] + req])
            h[2] += len(chunk)
            if chunk:
                u.mem_write(buf, chunk)
            u.mem_write(got_ptr, struct.pack('<I', len(chunk)))
            return 0

        def fn_file_close(uc):
            obj = uc.reg_read(UC_ARM_REG_R0)
            st['open_objs'].pop(read_u32(obj + 8), None)
            u.mem_write(obj + 8, struct.pack('<I', 0xFFFFFFFF))
            return 0

        def fn_fd_write(uc):
            fd, buf, n, cnt_ptr = (
                uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3),
            )
            data = bytes(u.mem_read(buf, n))
            st['open_objs'][fd][1].extend(data)
            u.mem_write(cnt_ptr, struct.pack('<I', len(data)))
            return 0

        def fn_file_delete(uc):
            path = read_cstr(uc.reg_read(UC_ARM_REG_R0))
            st['deleted'].append(path)
            st['files'].pop(path, None)
            return 0

        def fn_file_rename(uc):
            src, dst = read_cstr(uc.reg_read(UC_ARM_REG_R0)), read_cstr(uc.reg_read(UC_ARM_REG_R1))
            st['renamed'].append((src, dst))
            if src not in st['files']:
                return 0xFFFFFFFF
            st['files'][dst] = st['files'].pop(src)
            return 0

        def fn_raw_open(uc):
            path = read_cstr(uc.reg_read(UC_ARM_REG_R0))
            if path not in st['files']:
                return 0xFFFFFFFF
            fd = st['next_fd']
            st['next_fd'] += 1
            st['open_raws'][fd] = [st['files'][path], 0]
            return fd

        def fn_raw_read(uc):
            fd, buf, want, got_ptr = (
                uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3),
            )
            h = st['open_raws'][fd]
            chunk = bytes(h[0][h[1]:h[1] + want])
            h[1] += len(chunk)
            if chunk:
                u.mem_write(buf, chunk)
            u.mem_write(got_ptr, struct.pack('<I', len(chunk)))
            return 0

        def fn_raw_seek(uc):
            # AAPCS: (fd=r0, pad=r1, u64 off=r2:r3, whence=[sp], out_ptr=[sp+4])
            fd = uc.reg_read(UC_ARM_REG_R0)
            off = uc.reg_read(UC_ARM_REG_R2) | (uc.reg_read(UC_ARM_REG_R3) << 32)
            sp = uc.reg_read(UC_ARM_REG_SP)
            whence, out_ptr = struct.unpack('<II', u.mem_read(sp, 8))
            h = st['open_raws'][fd]
            if whence == 2:
                pos = len(h[0]) + off
            elif whence == 1:
                pos = h[1] + off
            else:
                pos = off
            pos = max(0, min(len(h[0]), pos))
            h[1] = pos
            if out_ptr:
                u.mem_write(out_ptr, struct.pack('<Q', pos))
            return 0

        def fn_raw_close(uc):
            st['open_raws'].pop(uc.reg_read(UC_ARM_REG_R0), None)
            return 0

        def fn_wifi_init(uc):
            if 'init_res' in st['flag_offsets']:
                u.mem_write(self.STATE_ADDR + st['flag_offsets']['init_res'], struct.pack('<I', 1))
            return 2

        def fn_wifi_connect(uc):
            cfg_ptr = uc.reg_read(UC_ARM_REG_R0)
            ssid = read_cstr(cfg_ptr, 36)
            st['wifi_ssids'].append(ssid)
            st['join_calls'] += 1
            ok = join_ok and (st['join_calls'] > fail_joins)
            err = 0 if ok else (join_err_code & 0xFFFFFFFF)
            if 'joined_err' in st['flag_offsets']:
                u.mem_write(self.STATE_ADDR + st['flag_offsets']['joined_err'], struct.pack('<I', err))
            if 'joined_done' in st['flag_offsets']:
                u.mem_write(self.STATE_ADDR + st['flag_offsets']['joined_done'], struct.pack('<I', 1))
            return 2

        def fn_wifi_netif_up(uc):
            if 'addr_res' in st['flag_offsets']:
                u.mem_write(self.STATE_ADDR + st['flag_offsets']['addr_res'], struct.pack('<I', 1))
            return 2

        def fn_sock_socket(uc):
            fd = st['next_fd']
            st['next_fd'] += 1
            return fd if fd <= 32 else 3

        def fn_sock_getsockname(uc):
            baddr = uc.reg_read(UC_ARM_REG_R1)
            u.mem_write(baddr, bytes([16, 2, 0, 0, 192, 168, 43, 88]))
            return 0

        def fn_sock_sendto(uc):
            if st['sendto_fail']:
                return 0xFFFFFFFF
            buf, n = uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)
            pkt = bytes(u.mem_read(buf, n))
            st['beacons'].append(pkt)
            return n

        def fn_sock_send(uc):
            buf, n = uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)
            st['tx'].extend(u.mem_read(buf, n))
            if st['status_at_ping'] is None:
                st['status_at_ping'] = read_cstr(self.STATE_ADDR + sta.OFF_STATUS, 28)
            return n

        def fn_sock_bind(uc):
            fd = uc.reg_read(UC_ARM_REG_R0)
            addr_ptr = uc.reg_read(UC_ARM_REG_R1)
            raw = bytes(u.mem_read(addr_ptr, 8))
            port = (raw[2] << 8) | raw[3]
            st['bound_ports'].append(port)
            if port == 15741:
                st['listen_fd'] = fd
            return 0

        def fn_sock_connect(uc):
            addr_ptr = uc.reg_read(UC_ARM_REG_R1)
            raw = bytes(u.mem_read(addr_ptr, 8))
            port = (raw[2] << 8) | raw[3]
            ip = '.'.join(str(b) for b in raw[4:8])
            st['connect_targets'].append((ip, port))
            return 0

        def fn_sock_recv(uc):
            buf, want = uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)
            if not st['rx']:
                return 0
            chunk = bytes(st['rx'][:want])
            del st['rx'][:len(chunk)]
            u.mem_write(buf, chunk)
            return len(chunk)

        def fn_sock_select(uc):
            ready_ptr = uc.reg_read(UC_ARM_REG_R1)
            req_mask = read_u32(ready_ptr)
            listen_bit = (1 << (st['listen_fd'] - 1)) if st['listen_fd'] else 0
            # serve_client() polls only the active client fd (accepted fd=20).
            if req_mask and req_mask != listen_bit:
                st['client_statuses'].append(read_cstr(self.STATE_ADDR + sta.OFF_STATUS, 28))
                if st['idle_select_zeros'] > 0:
                    st['idle_select_zeros'] -= 1
                    st['ms'] += 1000
                    u.mem_write(ms_clock_ptr, struct.pack('<I', st['ms'] & 0xFFFFFFFF))
                    return 0
                u.mem_write(ready_ptr, struct.pack('<I', req_mask))
                return 1
            st['select_masks'].append(req_mask)
            if st['rx'] and not st['client_served'] and listen_bit:
                u.mem_write(ready_ptr, struct.pack('<I', listen_bit))
                return 1
            if idle_after_clients:
                st['ms'] += 120001
                u.mem_write(ms_clock_ptr, struct.pack('<I', st['ms'] & 0xFFFFFFFF))
            return 0

        def fn_sock_accept(uc):
            st['client_served'] = True
            return 20

        def fn_photo_folder(uc):
            folder_ptr = uc.reg_read(UC_ARM_REG_R1)
            cur = struct.unpack('<H', u.mem_read(folder_ptr, 2))[0]
            if cur == 1000:
                u.mem_write(folder_ptr, struct.pack('<H', 100))
                return 0x04370080
            return 0

        def fn_photo_step(uc):
            filter_ptr = uc.reg_read(UC_ARM_REG_R0)
            kinds = struct.unpack('<I', u.mem_read(filter_ptr + 12, 4))[0]
            st['photo_filter_kinds'].append(kinds)
            assert kinds == 0xEF, f'expected filter.kinds == 0xEF, got {kinds:#x}'
            assert (kinds & 0x0F00) == 0, f'invalid kinds bits set: {kinds:#x}'
            out_ptr = uc.reg_read(UC_ARM_REG_R2)
            if st['photo_step_idx'] < len(st['photos']):
                pid = st['photos'][st['photo_step_idx']][0]
                st['photo_step_idx'] += 1
                u.mem_write(out_ptr, struct.pack('<I', pid))
                return 0x04370080
            return 0

        def fn_photo_record(uc):
            pid = uc.reg_read(UC_ARM_REG_R0)
            for idx, (cand, _) in enumerate(st['photos']):
                if cand == pid:
                    return 0x5000 + idx
            return 0

        def fn_photo_path(uc):
            rec = uc.reg_read(UC_ARM_REG_R0)
            path = st['photos'][rec - 0x5000][1]
            u.mem_write(photo_path_buf, path.encode('ascii') + b'\x00')
            return photo_path_buf

        def fn_lv_get_frame(uc):
            pair_ptr = uc.reg_read(UC_ARM_REG_R0)
            st['lv_calls'].append('get_frame')
            jp = st['lv_jpeg_addr']
            jd = st['lv_jpeg_data']
            u.mem_write(jp, jd)
            desc = st['lv_desc_addr']
            u.mem_write(desc, bytes(32))
            u.mem_write(desc + 0x18, struct.pack('<II', jp, len(jd)))
            u.mem_write(pair_ptr, struct.pack('<II', 0, desc))
            return 0

        def fn_shutter(uc):
            p_ptr = uc.reg_read(UC_ARM_REG_R0)
            af = u.mem_read(p_ptr, 1)[0]
            st['lv_calls'].append(('shutter', af))
            return 0

        env_vals = dict(
            resident_id=0x6926A9DF,
            build_tag_ptr=self.TAG_ADDR,
            qs_busy_ptr=qs_busy_ptr,
            fn_reload_cams=reg('rcams', lambda _u: (st['reloaded'].append('cams'), 1)[1]),
            fn_reload_np3=reg('rnp3', lambda _u: (st['reloaded'].append('np3'), 1)[1]),
            fn_reload_lut=reg('rlut', lambda _u: (st['reloaded'].append('lut'), 1)[1]),
            fn_reload_sound=reg('rsnd', lambda _u: (st['reloaded'].append('sound'), 1)[1]),
            fn_pose_load=reg('rpose', lambda _u: (st['reloaded'].append('pose'), 1)[1]),
            fs_success=0,
            fs_create=1,
            radio_running_ptr=radio_ptr,
            wifi_events_ptr=wifi_events_ptr,
            ms_clock_ptr=ms_clock_ptr,
            core_connect_ptr=0,
            core_forget_fn=0,
            fn_sleep_ms=reg('sleep', fn_sleep),
            fn_awake_hold=reg('ahold', lambda uc: (st['awake_held'].append(uc.reg_read(UC_ARM_REG_R0)), 0)[1]),
            fn_awake_release=reg('arel', lambda uc: (st['awake_released'].append(uc.reg_read(UC_ARM_REG_R0)), 0)[1]),
            fn_event_create=reg('ecreate', lambda uc: (u.mem_write(uc.reg_read(UC_ARM_REG_R0), struct.pack('<I', 1)), 0)[1]),
            fn_event_post=reg('epost', lambda _u: (st.__setitem__('event_posts', st['event_posts'] + 1), 0)[1]),
            fn_event_dispatch=reg('edisp', lambda _u: 0),
            fn_task_build=reg('tbuild', lambda uc: (u.mem_write(uc.reg_read(UC_ARM_REG_R0), struct.pack('<I', 1)), 0)[1]),
            fn_task_start=reg('tstart', lambda _u: 0),
            fn_wifi_boot=reg('wboot', lambda _u: 0),
            fn_wifi_power=reg('wpow', lambda uc: (st['wifi_power_calls'].append(uc.reg_read(UC_ARM_REG_R0)), 0)[1]),
            fn_wifi_country=reg('wctry', lambda _u: 2),
            fn_wifi_init=reg('winit', fn_wifi_init),
            fn_wifi_deinit=reg('wdeinit', lambda _u: 2),
            fn_wifi_connect=reg('wconn', fn_wifi_connect),
            fn_wifi_disconnect=reg('wdisc', lambda _u: 2),
            fn_wifi_netif_up=reg('wnet', fn_wifi_netif_up),
            fn_sock_socket=reg('ssock', fn_sock_socket),
            fn_sock_bind=reg('sbind', fn_sock_bind),
            fn_sock_listen=reg('slisten', lambda _u: 0),
            fn_sock_accept=reg('sacc', fn_sock_accept),
            fn_sock_connect=reg('sconn', fn_sock_connect),
            fn_sock_send=reg('ssend', fn_sock_send),
            fn_sock_sendto=reg('ssendto', fn_sock_sendto),
            fn_sock_recv=reg('srecv', fn_sock_recv),
            fn_sock_close=reg('sclose', lambda uc: (st['closed_fds'].append(uc.reg_read(UC_ARM_REG_R0)), 0)[1]),
            fn_sock_setopt=reg('ssetopt', lambda _u: 0),
            fn_sock_getsockname=reg('sgsn', fn_sock_getsockname),
            fn_sock_select=reg('sselect', fn_sock_select),
            fn_sock_errno=reg('serrno', lambda _u: 0),
            fn_cache_clean=reg('cclean', lambda _u: 0),
            fn_cache_discard=reg('cdisc', lambda _u: 0),
            fn_file_set_path=reg('fsp', fn_set_path),
            fn_file_open=reg('fo', fn_file_open),
            fn_file_read=reg('fr', fn_file_read),
            fn_file_close=reg('fc', fn_file_close),
            fn_fd_write=reg('fw', fn_fd_write),
            fn_fd_close=reg('fdc', lambda uc: (st['open_objs'].pop(uc.reg_read(UC_ARM_REG_R0), None), 0)[1]),
            fn_file_delete=reg('fdel', fn_file_delete),
            fn_file_rename=reg('fren', fn_file_rename),
            fn_raw_open=reg('ro', fn_raw_open),
            fn_raw_read=reg('rr', fn_raw_read),
            fn_raw_seek=reg('rs', fn_raw_seek),
            fn_raw_close=reg('rc', fn_raw_close),
            fn_photo_folder=reg('pf', fn_photo_folder),
            fn_photo_step=reg('ps', fn_photo_step),
            fn_photo_record=reg('pr', fn_photo_record),
            fn_photo_path=reg('pp', fn_photo_path),
            fn_photo_release=reg('prel', lambda _u: 0),
            no_cb_ptr=reg('nocb', lambda _u: 0),
            lcd_base=lcd_base,
            fn_range_service=reg('rsvc', lambda _u: (st.__setitem__('range_inv_calls', st['range_inv_calls'] + 1), 1)[1]),
            fn_lv_prep=reg('lvprep', lambda _u: (st['lv_calls'].append('prep'), 0)[1]),
            fn_lv_start=reg('lvstart', lambda _u: (st['lv_calls'].append('start'), 0)[1]),
            fn_lv_stop=reg('lvstop', lambda _u: (st['lv_calls'].append('stop'), 0)[1]),
            fn_lv_stop_tail=reg('lvstopt', lambda _u: (st['lv_calls'].append('stop_tail'), 0)[1]),
            fn_lv_get_frame=reg('lvget', fn_lv_get_frame),
            fn_af_drive=reg('afdrv', lambda _u: (st['lv_calls'].append('af'), 0)[1]),
            fn_shutter=reg('shut', fn_shutter),
            lv_cb_cell=0,
            af_cb_cell=0,
            shutter_cb_cell=0,
        )
        u.mem_write(self.ENV_ADDR, sta.pack_env(env_vals))
        u.mem_write(self.STATE_ADDR, bytes(sta.STATE_BYTES))
        set_state_str(sta.OFF_STATUS, 'OFF')

        def call(cmd, a=0, b=0):
            u.reg_write(UC_ARM_REG_SP, self.STACK_TOP - 8)
            u.mem_write(self.STACK_TOP - 8, struct.pack('<I', b))
            u.reg_write(UC_ARM_REG_LR, self.STOP_ADDR | 1)
            u.reg_write(UC_ARM_REG_R0, cmd)
            u.reg_write(UC_ARM_REG_R1, self.STATE_ADDR)
            u.reg_write(UC_ARM_REG_R2, self.ENV_ADDR)
            u.reg_write(UC_ARM_REG_R3, a)
            u.emu_start(self.CODE_BASE | 1, self.STOP_ADDR, count=20_000_000)
            return u.reg_read(UC_ARM_REG_R0)

        # Discover exact offsets of init_res / joined_done / joined_err / addr_res via ENT_WIFI_EVT diff.
        for label, ev in (('init_res', 0x7000), ('joined_done', 0x900E), ('addr_res', 0x900B)):
            before = bytes(u.mem_read(self.STATE_ADDR, 256))
            call(sta.ENT_WIFI_EVT, ev, 0)
            after = bytes(u.mem_read(self.STATE_ADDR, 256))
            diffs = [i for i in range(0, 256, 4) if before[i:i + 4] != after[i:i + 4]]
            self.assertEqual(len(diffs), 1, f'expected 1 diff for {label}, got {diffs}')
            st['flag_offsets'][label] = diffs[0]
            u.mem_write(self.STATE_ADDR + diffs[0], struct.pack('<I', 0))
        before = bytes(u.mem_read(self.STATE_ADDR, 256))
        call(sta.ENT_WIFI_EVT, 0x900E, 0x1234)
        after = bytes(u.mem_read(self.STATE_ADDR, 256))
        err_diffs = [
            i for i in range(0, 256, 4)
            if before[i:i + 4] != after[i:i + 4] and i != st['flag_offsets']['joined_done']
        ]
        self.assertEqual(len(err_diffs), 1, f'expected 1 diff for joined_err, got {err_diffs}')
        st['flag_offsets']['joined_err'] = err_diffs[0]
        u.mem_write(self.STATE_ADDR + st['flag_offsets']['joined_done'], struct.pack('<I', 0))
        u.mem_write(self.STATE_ADDR + st['flag_offsets']['joined_err'], struct.pack('<I', 0))

        return u, st, call, read_cstr

    def test_mutex_rejects_stock_radio_and_quickshare(self):
        _, st, call, read_cstr = self._make_vm(radio_running=1)
        call(sta.ENT_RUN)
        self.assertEqual(read_cstr(self.STATE_ADDR + sta.OFF_STATUS, 28), 'Radio in use')
        self.assertEqual(st['awake_held'], [])

        _, st2, call2, read_cstr2 = self._make_vm(qs_busy=1)
        call2(sta.ENT_RUN)
        self.assertEqual(read_cstr2(self.STATE_ADDR + sta.OFF_STATUS, 28), 'Radio in use')
        self.assertEqual(st2['awake_held'], [])

    def test_cycle_controls_and_fallback_wifi_conf(self):
        _, st, call, read_cstr = self._make_vm(
            files={r'A:\Z30\LINUX\WIFI.CONF': b'LegacyHotspot\nsecret123\n'},
            idle_after_clients=True,
        )
        self.assertEqual(call(sta.ENT_CYCLE_NET), 1)
        self.assertEqual(read_cstr(self.STATE_ADDR + sta.OFF_NET_TXT, 28), 'Net 1')
        self.assertEqual(call(sta.ENT_CYCLE_IDLE), 1)
        self.assertEqual(read_cstr(self.STATE_ADDR + sta.OFF_IDLE_TXT, 28), '5 min')
        self.assertEqual(call(sta.ENT_CYCLE_IDLE), 2)
        self.assertEqual(read_cstr(self.STATE_ADDR + sta.OFF_IDLE_TXT, 28), 'Always ON')
        # Set back to 2 min so idle timeout triggers cleanly
        self.assertEqual(call(sta.ENT_CYCLE_IDLE), 0)
        call(sta.ENT_RUN)
        self.assertEqual(st['wifi_ssids'], ['LegacyHotspot'])
        self.assertEqual(st['awake_held'], [5])
        self.assertEqual(st['awake_released'], [5])
        self.assertEqual(st['wifi_power_calls'], [0])

    def test_full_protocol_commands_and_beacon(self):
        jpg_data = b'\xff\xd8\xff\xe0' + b'J' * 2044 + b'\xff\xd9'
        nef_data = b'MM\x00*' + b'N' * 4092
        lvp_data = b'\xff\xd8LVPDATA\xff\xd9'
        good_file = b'SSID=NewPhone\tPSK=pass9999\tNAME=New\n'
        good_crc = zlib.crc32(good_file) & 0xFFFFFFFF
        bad_file = b'BADDATA!'

        rx = b''.join([
            req_pkt(CMD_PING),
            req_pkt(CMD_LIST_PHOTOS, 0, 10),
            req_pkt(CMD_READ_THUMB, data=rb'A:\DCIM\100NZ_30\DSC_0001.JPG'),
            req_pkt(CMD_READ_FILE, data=struct.pack('<Q', 100) + struct.pack('<I', 50) + rb'A:\DCIM\100NZ_30\DSC_0002.NEF'),
            req_pkt(CMD_BEGIN_WRITE, data=struct.pack('<IIII', 8, 0, len(good_file), good_crc)),
            req_pkt(CMD_WRITE_CHUNK, 0, 0, good_file[:12]),
            req_pkt(CMD_WRITE_CHUNK, 12, 0, good_file[12:]),
            req_pkt(CMD_COMMIT_WRITE),
            req_pkt(CMD_BEGIN_WRITE, data=struct.pack('<IIII', 9, 0, len(bad_file), 0xDEADBEEF)),
            req_pkt(CMD_WRITE_CHUNK, 0, 0, bad_file),
            req_pkt(CMD_COMMIT_WRITE),
            req_pkt(CMD_RELOAD_MASK, 0x1F),
            req_pkt(CMD_STAT_LIVE_BATCH, 100, (1 << 16) | 2),
            req_pkt(CMD_READ_LIVE_CHUNK, (100 << 16) | 1, 2, struct.pack('<I', 6)),
            req_pkt(CMD_SHUTDOWN_STA),
        ])

        _, st, call, _ = self._make_vm(
            files={
                r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n',
                r'A:\DCIM\100NZ_30\DSC_0001.JPG': jpg_data,
                r'A:\DCIM\100NZ_30\DSC_0002.NEF': nef_data,
                r'A:\DCIM\100NZ_30\LVP_0001.JPG': lvp_data,
            },
            tcp_rx=rx,
        )
        call(sta.ENT_RUN)

        self.assertEqual(st['wifi_ssids'], ['Meizu5G'])
        self.assertEqual(st['awake_held'], [5])
        self.assertEqual(st['awake_released'], [5])
        self.assertGreaterEqual(len(st['beacons']), 1)
        b_magic, b_ver, b_cli, b_port = struct.unpack_from('<IBBH', st['beacons'][0], 0)
        self.assertEqual((b_magic, b_ver, b_cli, b_port), (HL_BEACON_MAGIC, 1, 0, 15741))
        self.assertEqual(st['beacons'][0][8:12], bytes([192, 168, 43, 88]))

        resps = parse_resps(bytes(st['tx']))
        self.assertEqual(len(resps), 15)

        # PING
        self.assertEqual(resps[0][0], 0)
        ping = json.loads(resps[0][3].decode('utf-8'))
        self.assertEqual(ping['ip'], '192.168.43.88')
        self.assertEqual(ping['ssid'], 'Meizu5G')
        self.assertTrue(ping['live_reload'])
        self.assertTrue(ping['live_read'])
        self.assertTrue(ping['lv_mirror'])
        self.assertTrue(ping['lv_jpeg'])
        self.assertTrue(ping['remote_ctrl'])
        self.assertEqual(ping['kinds'], [1, 2, 3, 4, 5, 6, 7, 8, 9])

        # LIST_PHOTOS
        self.assertEqual(resps[1][0], 0)
        self.assertTrue(all(k == 0xEF for k in st['photo_filter_kinds']))
        self.assertIn(b'DSC_0001.JPG', resps[1][3])
        self.assertIn(b'DSC_0002.NEF', resps[1][3])

        # READ_THUMB
        self.assertEqual(resps[2][0], 0)
        self.assertEqual(resps[2][3], jpg_data)

        # READ_FILE with offset=100, max_len=50
        self.assertEqual(resps[3][0], 0)
        self.assertEqual(resps[3][2], len(nef_data))
        self.assertEqual(resps[3][3], nef_data[100:150])

        # WRITE STA_WIFI.CONF (good CRC)
        self.assertEqual((resps[4][0], resps[5][0], resps[6][0], resps[7][0]), (0, 0, 0, 0))
        self.assertEqual(bytes(st['files'][r'A:\Z30\STA_WIFI.CONF']), good_file)

        # WRITE PHONE.TXT (bad CRC -> status 3 HL_ST_CRC, file not created)
        self.assertEqual((resps[8][0], resps[9][0]), (0, 0))
        self.assertEqual(resps[10][0], 3)
        self.assertNotIn(r'A:\Z30\PHONE.TXT', st['files'])

        # RELOAD_MASK
        self.assertEqual(resps[11][0], 0)
        self.assertEqual(st['reloaded'], ['np3', 'lut', 'sound', 'cams', 'pose'])

        # STAT_LIVE_BATCH (LVP_0001 exists, LVP_0002 absent)
        self.assertEqual(resps[12][0], 0)
        self.assertEqual(struct.unpack('<II', resps[12][3]), (len(lvp_data), 0))

        # READ_LIVE_CHUNK (offset=2, len=6)
        self.assertEqual(resps[13][0], 0)
        self.assertEqual(resps[13][3], lvp_data[2:8])

        # SHUTDOWN_STA
        self.assertEqual(resps[14][0], 0)

    def test_listen_only_select_and_status_progression(self):
        # Verify udp_fd is never bound, select only watches listen_fd, sendto failure
        # disables UDP gracefully, and status progresses AC <ip> -> OK <ip>.
        rx = req_pkt(CMD_PING) + req_pkt(CMD_SHUTDOWN_STA)
        _, st, call, _ = self._make_vm(
            files={r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n'},
            tcp_rx=rx,
            sendto_fail=True,
        )
        call(sta.ENT_RUN)
        self.assertEqual(st['bound_ports'], [15741])
        self.assertNotIn(15742, st['bound_ports'])
        listen_bit = 1 << (st['listen_fd'] - 1)
        self.assertTrue(st['select_masks'])
        self.assertTrue(all(m == listen_bit for m in st['select_masks']))
        self.assertEqual(st['connect_targets'], [('8.8.8.8', 53)])
        self.assertEqual(st['beacons'], [])
        # First status inside serve_client() before PING is AC <ip>.
        self.assertEqual(st['client_statuses'][0], 'AC 192.168.43.88')
        # After PING completes, subsequent poll shows OK <ip>.
        self.assertIn('OK 192.168.43.88', st['client_statuses'])
        resps = parse_resps(bytes(st['tx']))
        self.assertEqual(len(resps), 2)
        ping = json.loads(resps[0][3].decode('utf-8'))
        self.assertEqual(ping['ip'], '192.168.43.88')
        self.assertEqual(resps[1][0], 0)
        self.assertEqual(st['awake_held'], [5])
        self.assertEqual(st['awake_released'], [5])

    def test_boot_tick_autoboot_toggle_start_guard_and_join_retry(self):
        # 1. Default (no WL-STA.CFG) -> auto_boot=1, ENT_BOOT_TICK posts worker once.
        u0, st0, call0, read0 = self._make_vm(
            files={r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n'},
        )
        self.assertEqual(call0(sta.ENT_BOOT_TICK), 1)
        self.assertEqual(st0['event_posts'], 1)
        self.assertEqual(read0(self.STATE_ADDR + sta.OFF_AUTOBOOT_TXT, 28), 'ON')
        # Second call is a no-op because boot_done is already set.
        self.assertEqual(call0(sta.ENT_BOOT_TICK), 0)
        self.assertEqual(st0['event_posts'], 1)

        # 2. Toggle auto-boot OFF -> persisted to WL-STA.CFG -> fresh boot does not start.
        self.assertEqual(call0(sta.ENT_TOGGLE_AUTOBOOT), 0)
        self.assertEqual(bytes(st0['files'][r'A:\Z30\WL-STA.CFG']), b'0')
        self.assertEqual(read0(self.STATE_ADDR + sta.OFF_AUTOBOOT_TXT, 28), 'OFF')

        u, st, call, read_cstr = self._make_vm(
            files={
                r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n',
                r'A:\Z30\WL-STA.CFG': b'0',
            },
            fail_joins=1,
        )
        self.assertEqual(call(sta.ENT_BOOT_TICK), 0)
        self.assertEqual(st['event_posts'], 0)
        self.assertEqual(read_cstr(self.STATE_ADDR + sta.OFF_AUTOBOOT_TXT, 28), 'OFF')

        # 3. Retry verification: 1st join fails (2), 2nd join succeeds (1).
        call(sta.ENT_RUN)
        self.assertEqual(st['join_calls'], 2)
        self.assertEqual(st['awake_held'], [5])
        self.assertEqual(st['awake_released'], [5])

        # 4. ENT_TOGGLE refuses cancelling within 6 s while still joining; ENT_START never cancels.
        u.mem_write(self.STATE_ADDR + sta.OFF_BUSY, struct.pack('<I', 1))
        u.mem_write(self.STATE_ADDR + sta.OFF_CONNECTED, struct.pack('<I', 0))
        u.mem_write(self.STATE_ADDR + 204, struct.pack('<I', st['ms']))
        self.assertEqual(call(sta.ENT_TOGGLE), 0)
        self.assertEqual(struct.unpack('<I', u.mem_read(self.STATE_ADDR + sta.OFF_STOP_REQ, 4))[0], 0)
        self.assertEqual(call(sta.ENT_START), 0)
        self.assertEqual(struct.unpack('<I', u.mem_read(self.STATE_ADDR + sta.OFF_STOP_REQ, 4))[0], 0)

    def test_negative_join_error_formatted_signed(self):
        _, st, call, read_cstr = self._make_vm(
            files={r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n'},
            join_ok=False,
            join_err_code=-8,
        )
        call(sta.ENT_RUN)
        self.assertEqual(st['join_calls'], 2)
        self.assertEqual(read_cstr(self.STATE_ADDR + sta.OFF_STATUS, 28), 'Fail: join -8')

    def test_serve_client_survives_idle_select_timeouts(self):
        rx = req_pkt(CMD_PING) + req_pkt(CMD_SHUTDOWN_STA)
        _, st, call, _ = self._make_vm(
            files={r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n'},
            tcp_rx=rx,
            idle_select_zeros=20,
        )
        call(sta.ENT_RUN)
        self.assertEqual(st['idle_select_zeros'], 0)
        resps = parse_resps(bytes(st['tx']))
        self.assertEqual(len(resps), 2)
        ping = json.loads(resps[0][3].decode('utf-8'))
        self.assertEqual(ping['ip'], '192.168.43.88')
        self.assertEqual(resps[1][0], 0)

    def test_thumb_extracts_exif_and_tiff_previews(self):
        # 1. Large JPEG (>32 KiB) with APP1 Exif embedded JPEG thumbnail.
        emb_jpg = b'\xff\xd8\xff\xe0' + b'T' * 200 + b'\xff\xd9'
        app1_body = b'Exif\x00\x00' + b'MM\x00*\x00\x00\x00\x08' + b'\x00' * 16 + emb_jpg
        app1 = b'\xff\xe1' + struct.pack('>H', len(app1_body) + 2) + app1_body
        big_jpg = b'\xff\xd8' + app1 + b'\xff\xda' + b'\x00' * 40000 + b'\xff\xd9'

        # 2. NEF (big-endian TIFF) with IFD0 SubIFD containing tags 0x0201 / 0x0202.
        nef_thumb = b'\xff\xd8\xff\xe0' + b'R' * 300 + b'\xff\xd9'
        nef_thumb_off = 0x1000
        # IFD0 at 8: 1 entry (SubIFD 0x014A -> 0x40), next_ifd=0
        ifd0 = struct.pack('>H', 1) + struct.pack('>HHII', 0x014A, 4, 1, 0x40) + struct.pack('>I', 0)
        # SubIFD at 0x40: 2 entries (0x0201 off, 0x0202 len), next_ifd=0
        subifd = (
            struct.pack('>H', 2)
            + struct.pack('>HHII', 0x0201, 4, 1, nef_thumb_off)
            + struct.pack('>HHII', 0x0202, 4, 1, len(nef_thumb))
            + struct.pack('>I', 0)
        )
        nef_buf = bytearray(nef_thumb_off + len(nef_thumb) + 64)
        nef_buf[0:8] = b'MM\x00*\x00\x00\x00\x08'
        nef_buf[8:8 + len(ifd0)] = ifd0
        nef_buf[0x40:0x40 + len(subifd)] = subifd
        nef_buf[nef_thumb_off:nef_thumb_off + len(nef_thumb)] = nef_thumb

        rx = b''.join([
            req_pkt(CMD_READ_THUMB, data=rb'A:\DCIM\100NZ_30\DSC_0100.JPG'),
            req_pkt(CMD_READ_THUMB, data=rb'A:\DCIM\100NZ_30\DSC_0101.NEF'),
            req_pkt(CMD_SHUTDOWN_STA),
        ])
        _, st, call, _ = self._make_vm(
            files={
                r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n',
                r'A:\DCIM\100NZ_30\DSC_0100.JPG': big_jpg,
                r'A:\DCIM\100NZ_30\DSC_0101.NEF': bytes(nef_buf),
            },
            tcp_rx=rx,
        )
        call(sta.ENT_RUN)
        resps = parse_resps(bytes(st['tx']))
        self.assertEqual(len(resps), 3)
        self.assertEqual(resps[0][0], 0)
        self.assertEqual(resps[0][3], emb_jpg)
        self.assertEqual(resps[1][0], 0)
        self.assertEqual(resps[1][3], nef_thumb)
        self.assertEqual(resps[2][0], 0)

    def test_grab_lv_mirror_scales_and_busy(self):
        rx = b''.join([
            req_pkt(CMD_GRAB_LV, 2),
            req_pkt(CMD_GRAB_LV, 1),
            req_pkt(CMD_SHUTDOWN_STA),
        ])
        u, st, call, _ = self._make_vm(
            files={r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n'},
            tcp_rx=rx,
        )
        # Fill simulated 720x480 Y (pitch 768) and UV (pitch 768) planes with deterministic pattern
        y_data = bytearray(768 * 480)
        for r in range(480):
            base = r * 768
            for x in range(720):
                y_data[base + x] = (r + x) & 0xFF
        uv_data = bytearray(768 * 240)
        for ur in range(240):
            base = ur * 768
            for px in range(360):
                uv_data[base + px * 2] = (ur * 3 + px) & 0xFF
                uv_data[base + px * 2 + 1] = (128 + px) & 0xFF
        u.mem_write(st['lv_y_buf'], bytes(y_data))
        u.mem_write(st['lv_uv_buf'], bytes(uv_data))
        call(sta.ENT_RUN)
        resps = parse_resps(bytes(st['tx']))
        self.assertEqual(len(resps), 3)

        # scale=2 -> 360x240 NV12
        st2, _, aux2, body2 = resps[0]
        self.assertEqual(st2, 0)
        self.assertEqual(aux2, (240 << 16) | 360)
        self.assertEqual(len(body2), 8 + 360 * 240 * 3 // 2)
        ow2, oh2, fmt2, sc2 = struct.unpack_from('<HHBB', body2, 0)
        self.assertEqual((ow2, oh2, fmt2, sc2), (360, 240, 1, 2))
        y2_off = 8
        uv2_off = 8 + 360 * 240
        # Verify sampled pixels: r=10, x=20 -> src row 20, col 40
        self.assertEqual(body2[y2_off + 10 * 360 + 20], (20 + 40) & 0xFF)
        # UV: ur=5, px=10 -> src ur=10, px=20
        self.assertEqual(body2[uv2_off + 5 * 360 + 20], (10 * 3 + 20) & 0xFF)
        self.assertEqual(body2[uv2_off + 5 * 360 + 21], (128 + 20) & 0xFF)

        # scale=1 -> 720x480 NV12
        st1, _, aux1, body1 = resps[1]
        self.assertEqual(st1, 0)
        self.assertEqual(aux1, (480 << 16) | 720)
        self.assertEqual(len(body1), 8 + 720 * 480 * 3 // 2)
        ow1, oh1, fmt1, sc1 = struct.unpack_from('<HHBB', body1, 0)
        self.assertEqual((ow1, oh1, fmt1, sc1), (720, 480, 1, 1))
        self.assertEqual(body1[8 + 33 * 720 + 44], (33 + 44) & 0xFF)
        self.assertEqual(body1[8 + 720 * 480 + 12 * 720 + 30], (12 * 3 + 15) & 0xFF)
        self.assertEqual(body1[8 + 720 * 480 + 12 * 720 + 31], (128 + 15) & 0xFF)

        # Invalid LCD dimensions -> HL_ST_BUSY (4)
        rx_busy = req_pkt(CMD_GRAB_LV, 2) + req_pkt(CMD_SHUTDOWN_STA)
        ub, stb, callb, _ = self._make_vm(
            files={r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n'},
            tcp_rx=rx_busy,
        )
        ub.mem_write(stb['lcd_base'] + 0x204, struct.pack('<I', 0))
        callb(sta.ENT_RUN)
        resps_b = parse_resps(bytes(stb['tx']))
        self.assertEqual(resps_b[0][0], 4)

    def test_streaming_live_and_scale3_fast_mirror(self):
        big_lvp = bytes((i * 7 + 3) & 0xFF for i in range(80000))
        rx = b''.join([
            req_pkt(CMD_READ_LIVE_CHUNK, (100 << 16) | 9, 1000, struct.pack('<I', 70000)),
            req_pkt(CMD_GRAB_LV, 3),
            req_pkt(CMD_SHUTDOWN_STA),
        ])
        u, st, call, _ = self._make_vm(
            files={
                r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n',
                r'A:\DCIM\100NZ_30\LVP_0009.JPG': big_lvp,
            },
            tcp_rx=rx,
        )
        y_data = bytearray(768 * 480)
        for r in range(480):
            base = r * 768
            for x in range(720):
                y_data[base + x] = (r + x) & 0xFF
        uv_data = bytearray(768 * 240)
        for ur in range(240):
            base = ur * 768
            for px in range(360):
                uv_data[base + px * 2] = (ur * 2 + px) & 0xFF
                uv_data[base + px * 2 + 1] = (100 + px) & 0xFF
        u.mem_write(st['lv_y_buf'], bytes(y_data))
        u.mem_write(st['lv_uv_buf'], bytes(uv_data))
        call(sta.ENT_RUN)
        resps = parse_resps(bytes(st['tx']))
        self.assertEqual(len(resps), 3)
        # Streaming LVP read returns full 70,000 bytes in ONE response
        self.assertEqual(resps[0][0], 0)
        self.assertEqual(resps[0][2], len(big_lvp))
        self.assertEqual(resps[0][3], big_lvp[1000:71000])
        # scale=3 -> 240x160 NV12
        self.assertEqual(resps[1][0], 0)
        self.assertEqual(resps[1][2], (160 << 16) | 240)
        body3 = resps[1][3]
        self.assertEqual(len(body3), 8 + 240 * 160 * 3 // 2)
        ow3, oh3, fmt3, sc3 = struct.unpack_from('<HHBB', body3, 0)
        self.assertEqual((ow3, oh3, fmt3, sc3), (240, 160, 1, 3))
        # r=10, x=20 -> src row 30, col 60
        self.assertEqual(body3[8 + 10 * 240 + 20], (30 + 60) & 0xFF)
        # UV: ur=5, pair=10 -> src ur=15, pair=30 (byte 60/61)
        uv3_off = 8 + 240 * 160
        self.assertEqual(body3[uv3_off + 5 * 240 + 20], (15 * 2 + 30) & 0xFF)
        self.assertEqual(body3[uv3_off + 5 * 240 + 21], (100 + 30) & 0xFF)

    def test_hw_jpeg_lv_and_auto_stop_on_disconnect(self):
        # 1. Full flow with explicit STOP
        rx = b''.join([
            req_pkt(CMD_LV_JPEG_START),
            req_pkt(CMD_LV_JPEG_GRAB),
            req_pkt(CMD_AF_DRIVE),
            req_pkt(CMD_CAPTURE, 1),
            req_pkt(CMD_LV_JPEG_STOP),
            req_pkt(CMD_SHUTDOWN_STA),
        ])
        u, st, call, _ = self._make_vm(
            files={r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n'},
            tcp_rx=rx,
        )
        u.mem_map(0xC2501000, 0x1000)
        call(sta.ENT_RUN)
        resps = parse_resps(bytes(st['tx']))
        self.assertEqual(len(resps), 6)
        self.assertEqual([r[0] for r in resps], [0, 0, 0, 0, 0, 0])
        self.assertEqual(resps[1][3], st['lv_jpeg_data'])
        self.assertEqual(st['lv_calls'], ['prep', 'start', 'get_frame', 'af', ('shutter', 1), 'stop', 'stop_tail'])

        # 2. Abrupt disconnect without STOP must auto-call stop + stop_tail
        rx2 = req_pkt(CMD_LV_JPEG_START)
        u2, st2, call2, _ = self._make_vm(
            files={r'A:\Z30\STA_WIFI.CONF': b'SSID=Meizu5G\tPSK=12345678\tNAME=Meizu21\n'},
            tcp_rx=rx2,
        )
        u2.mem_map(0xC2501000, 0x1000)
        call2(sta.ENT_RUN)
        self.assertEqual(st2['lv_calls'], ['prep', 'start', 'stop', 'stop_tail'])


if __name__ == '__main__':
    unittest.main()
