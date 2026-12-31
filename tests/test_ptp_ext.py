# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 HaloLab Z30 contributors
"""Unit, Unicorn execution, and card-link tests for ptp_ext (0x9F80..0x9F84) & POSE.BIN override."""
import hashlib
import json
import struct
import sys
import unittest
import zlib
from pathlib import Path

from z30_extensions.build import build
from z30_extensions.card import CHECK_BASES, build_card, build_resident
from z30_extensions.container import extract_eg
from z30_extensions.features.card import debug_ptp, ptp_ext
from z30_extensions.features.card import ptp_ext_payload as payload
from z30_extensions.host import pose_guide as pose_host

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'Z_30_0120.bin'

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


class PtpExtPayloadTests(unittest.TestCase):
    def test_payload_hash_matches(self):
        self.assertEqual(len(payload.CODE), payload.SIZE)
        self.assertEqual(hashlib.sha256(payload.CODE).hexdigest(), payload.SHA256)
        self.assertEqual(payload.SIZE % 4, 0)

    def test_halolab_card_build_links_ptp_ext_and_pose_override(self):
        if not SOURCE.is_file():
            self.skipTest('needs Z_30_0120.bin')
        stock = extract_eg(SOURCE.read_bytes())
        resident = build_resident(stock)
        patch, report = build_card(
            stock, 'halolab-full', resident,
            menu_tab=True, build_tag='m1-test', ready_banner=True, core_api=True,
        )
        self.assertGreater(len(patch.tail), 0)
        feats = report['features']
        self.assertIn('ptp_ext', feats)
        ext = feats['ptp_ext']
        self.assertTrue(ext['core_api_registered'])
        self.assertTrue(ext['pose_override'])
        self.assertEqual(ext['opcodes']['caps'], '0x9f80')
        self.assertEqual(ext['opcodes']['abort'], '0x9f84')
        self.assertEqual(ext['opcodes']['reload'], '0x9f85')
        self.assertTrue(ext['live_reload']['cams'])
        self.assertTrue(ext['live_reload']['pose'])
        self.assertEqual(feats['pose_guide']['template_cell'], ext['pose_tpl_cell'])
        # Ensure ptp_ext init runs BEFORE core_init() seals the PTP bus.
        # `build_card` returns the report from the last link check base (`CHECK_BASES[-1]`).
        base = CHECK_BASES[-1]
        init_off = (int(ext['functions']['init'], 16) & ~1) - base
        pose_off = (int(ext['functions']['pose_load'], 16) & ~1) - base
        core_init_off = (int(feats['core_api']['functions']['init'], 16) & ~1) - base
        self.assertLess(patch.init.index(init_off), patch.init.index(core_init_off))
        self.assertLess(patch.init.index(pose_off), patch.init.index(core_init_off))


@unittest.skipUnless(Uc, 'requires Unicorn')
class PtpExtUnicornTests(unittest.TestCase):
    CODE_BASE = 0x10000000
    DATA_BASE = 0x20000000
    STACK_TOP = 0x20040000
    STUB_BASE = 0x10020000
    HEAP_BASE = 0x20050000
    STOP_ADDR = 0x10040000

    def _make_vm(self):
        u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        u.mem_map(self.CODE_BASE, 0x00100000, UC_PROT_ALL)
        u.mem_map(self.DATA_BASE, 0x00200000, UC_PROT_ALL)
        u.mem_write(self.CODE_BASE, payload.CODE)

        state = {
            'heap': self.HEAP_BASE,
            'freed': [],
            'files': {},        # path -> bytearray
            'open_handles': {}, # fd -> (path, buf, pos, mode)
            'next_fd': 3,
            'deleted': [],
            'renamed': [],
            'ptp_regs': [],
            'last_resp': None,
            'sent': b'',
            'data_buf': self.DATA_BASE + 0x10000,
            'data_hdr': self.DATA_BASE + 0x0F000,
            'data_cap': 0x10000,
            'debug_cell': self.DATA_BASE + 0x00100,
            'api_table': self.DATA_BASE + 0x00200,
            'state_cell': self.DATA_BASE + 0x00300,
            'pose_tpl_cell': self.DATA_BASE + 0x00310,
            'pose_names_cell': self.DATA_BASE + 0x00318,
            'default_pose_tpl': 0xDEAD0000,
            'tag_ptr': self.DATA_BASE + 0x00340,
            'recs_ptr': self.DATA_BASE + 0x00400,
            'env_ptr': self.DATA_BASE + 0x00500,
            'cmd_ptr': self.DATA_BASE + 0x00600,
        }
        u.mem_write(state['pose_tpl_cell'], struct.pack('<I', state['default_pose_tpl']))
        u.mem_write(state['pose_names_cell'], struct.pack('<I', 0))
        u.mem_write(state['tag_ptr'], b'm1-ut\x00')

        stubs = {}
        stub_cursor = [self.STUB_BASE]

        def reg_stub(name, fn):
            addr = stub_cursor[0]
            stub_cursor[0] += 4
            u.mem_write(addr, b'\x70\x47')  # bx lr
            stubs[name] = addr | 1

            def hook_clean(uc, _a, _s, _d):
                ret = fn(uc)
                uc.reg_write(UC_ARM_REG_R0, (ret or 0) & 0xFFFFFFFF)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

            u.hook_add(UC_HOOK_CODE, hook_clean, begin=addr, end=addr)
            return stubs[name]

        def read_cstr(ptr):
            raw = bytes(u.mem_read(ptr, 64))
            return raw.split(b'\x00', 1)[0].decode('ascii')

        def fn_pool_alloc(uc):
            sz = uc.reg_read(UC_ARM_REG_R0)
            ptr = state['heap']
            state['heap'] += (sz + 15) & ~15
            return ptr

        def fn_pool_free(uc):
            state['freed'].append(uc.reg_read(UC_ARM_REG_R0))
            return 0

        def fn_memset(uc):
            p, v, n = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1) & 0xFF, uc.reg_read(UC_ARM_REG_R2)
            u.mem_write(p, bytes([v]) * n)
            return p

        def fn_set_path(uc):
            obj, p_str = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
            path = read_cstr(p_str).encode('ascii') + b'\x00'
            slot = state['heap']
            state['heap'] += 64
            u.mem_write(slot, path)
            u.mem_write(obj, struct.pack('<I', slot))
            return 0

        def fn_open(uc):
            obj, mode = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
            p_ptr = struct.unpack('<I', u.mem_read(obj, 4))[0]
            path = read_cstr(p_ptr)
            if mode == 1:
                state['files'][path] = bytearray()
            elif path not in state['files']:
                return 0xFFFFFFFF
            fd = state['next_fd']
            state['next_fd'] += 1
            state['open_handles'][fd] = [path, state['files'][path], 0, mode]
            u.mem_write(obj + 8, struct.pack('<I', fd))
            return 0  # fs_success

        def fn_read(uc):
            obj, buf, req, got_ptr = (
                uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3),
            )
            fd = struct.unpack('<I', u.mem_read(obj + 8, 4))[0]
            h = state['open_handles'][fd]
            chunk = bytes(h[1][h[2]:h[2] + req])
            h[2] += len(chunk)
            if chunk:
                u.mem_write(buf, chunk)
            u.mem_write(got_ptr, struct.pack('<I', len(chunk)))
            return 0

        def fn_close(uc):
            obj = uc.reg_read(UC_ARM_REG_R0)
            fd = struct.unpack('<I', u.mem_read(obj + 8, 4))[0]
            state['open_handles'].pop(fd, None)
            u.mem_write(obj + 8, struct.pack('<I', 0xFFFFFFFF))
            return 0

        def fn_fd_write(uc):
            fd, buf, n, cnt_ptr = (
                uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3),
            )
            h = state['open_handles'][fd]
            data = bytes(u.mem_read(buf, n))
            h[1].extend(data)
            u.mem_write(cnt_ptr, struct.pack('<I', len(data)))
            return 0

        def fn_fd_close(uc):
            fd = uc.reg_read(UC_ARM_REG_R0)
            state['open_handles'].pop(fd, None)
            return 0

        def fn_file_delete(uc):
            path = read_cstr(uc.reg_read(UC_ARM_REG_R0))
            state['deleted'].append(path)
            state['files'].pop(path, None)
            return 0

        def fn_file_rename(uc):
            src = read_cstr(uc.reg_read(UC_ARM_REG_R0))
            dst = read_cstr(uc.reg_read(UC_ARM_REG_R1))
            state['renamed'].append((src, dst))
            if src not in state['files']:
                return 0xFFFFFFFF
            state['files'][dst] = state['files'].pop(src)
            return 0

        def fn_send_data(uc):
            buf, n = uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)
            state['sent'] = bytes(u.mem_read(buf, n))
            return 1

        def fn_respond(uc):
            state['last_resp'] = uc.reg_read(UC_ARM_REG_R1)
            return 0

        def fn_ptp_reg(uc):
            state['ptp_regs'].append(uc.reg_read(UC_ARM_REG_R0))
            return 1

        reg_stub('ptp_reg', fn_ptp_reg)
        u.mem_write(state['api_table'] + 8 * 4, struct.pack('<I', stubs['ptp_reg']))
        for i, op in enumerate(ptp_ext.OPCODES):
            u.mem_write(state['recs_ptr'] + i * 28, struct.pack('<7I', op, 1, 0, 0, 0x1111, 0x2222, 0x3333))

        state['reloaded'] = []

        def fn_fd_seek(uc):
            fd, off, whence, out_ptr = (
                uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3),
            )
            h = state['open_handles'][fd]
            if whence == 2:
                pos = len(h[1]) + off
            elif whence == 1:
                pos = h[2] + off
            else:
                pos = off
            pos = max(0, min(len(h[1]), pos))
            h[2] = pos
            if out_ptr:
                u.mem_write(out_ptr, struct.pack('<I', pos))
            return 0

        env = struct.pack(
            '<35I',
            ptp_ext.ENV_FLAG_HAS_CORE_API,
            state['debug_cell'],
            state['api_table'],
            state['state_cell'],
            state['pose_tpl_cell'],
            0x6926A9DF,
            state['tag_ptr'],
            state['recs_ptr'],
            0x10030001,
            0x10030011,
            reg_stub('pool_alloc', fn_pool_alloc),
            reg_stub('pool_free', fn_pool_free),
            reg_stub('memset', fn_memset),
            reg_stub('set_path', fn_set_path),
            reg_stub('open', fn_open),
            reg_stub('read', fn_read),
            reg_stub('close', fn_close),
            reg_stub('fd_write', fn_fd_write),
            reg_stub('fd_close', fn_fd_close),
            reg_stub('file_delete', fn_file_delete),
            reg_stub('file_rename', fn_file_rename),
            reg_stub('cache_clean', lambda _u: 0),
            reg_stub('data_buf', lambda _u: state['data_buf']),
            reg_stub('data_cap', lambda _u: state['data_cap']),
            reg_stub('data_hdr', lambda _u: state['data_hdr']),
            reg_stub('send_data', fn_send_data),
            reg_stub('respond', fn_respond),
            0,  # fs_success
            1,  # fs_create
            state['pose_names_cell'],
            reg_stub('reload_cams', lambda _u: (state['reloaded'].append('cams'), 1)[1]),
            reg_stub('reload_np3', lambda _u: (state['reloaded'].append('np3'), 1)[1]),
            reg_stub('reload_lut', lambda _u: (state['reloaded'].append('lut'), 1)[1]),
            reg_stub('reload_sound', lambda _u: (state['reloaded'].append('sound'), 1)[1]),
            reg_stub('fd_seek', fn_fd_seek),
        )
        u.mem_write(state['env_ptr'], env)

        def call(action, a=0, b=0):
            state['last_resp'] = None
            u.reg_write(UC_ARM_REG_SP, self.STACK_TOP)
            u.reg_write(UC_ARM_REG_LR, self.STOP_ADDR | 1)
            u.reg_write(UC_ARM_REG_R0, action)
            u.reg_write(UC_ARM_REG_R1, a)
            u.reg_write(UC_ARM_REG_R2, b)
            u.reg_write(UC_ARM_REG_R3, state['env_ptr'])
            u.emu_start(self.CODE_BASE | 1, self.STOP_ADDR, count=10_000_000)
            return u.reg_read(UC_ARM_REG_R0)

        def set_cmd(params):
            raw = struct.pack(f'<{3 + len(params)}I', 12 + 4 * len(params), 0, 0, *params)
            u.mem_write(state['cmd_ptr'], raw)
            return state['cmd_ptr']

        def send_chunk(offset, data):
            cmd = set_cmd((offset,))
            self.assertEqual(call(ptp_ext.ACT_CHUNK_PRE, 0, cmd), 1)
            u.mem_write(state['data_hdr'], struct.pack('<I', 12 + len(data)))
            u.mem_write(state['data_buf'], data)
            call(ptp_ext.ACT_CHUNK_DATA, 0, cmd)
            self.assertEqual(state['last_resp'], 0x2001)

        return u, state, call, set_cmd, send_chunk

    def test_init_registers_all_five_opcodes_and_caps_json(self):
        _, st, call, set_cmd, _ = self._make_vm()
        self.assertEqual(call(ptp_ext.ACT_INIT), 1)
        self.assertEqual(st['ptp_regs'], list(ptp_ext.OPCODES))
        call(ptp_ext.ACT_CAPS, 0, set_cmd(()))
        self.assertEqual(st['last_resp'], 0x2001)
        caps = json.loads(st['sent'].decode('utf-8'))
        self.assertEqual(caps['protocol'], 1)
        self.assertEqual(caps['resident_id'], '0x6926a9df')
        self.assertEqual(caps['tag'], 'm1-ut')
        self.assertEqual(caps['max_file_bytes'], 80 * 1024 * 1024)
        self.assertTrue(caps['pose_override'])
        self.assertTrue(caps['live_reload'])
        self.assertTrue(caps['sta_wifi'])
        self.assertTrue(caps['qs_phones'])
        self.assertFalse(caps['pose_active'])
        self.assertFalse(caps['pose_names_active'])
        self.assertEqual(caps['kinds'], [1, 2, 3, 4, 5, 6, 7, 8, 9])
        # Verify 0x9F85 live-reload invokes callbacks in dependency order: np3 -> lut -> sound -> cams
        call(ptp_ext.ACT_RELOAD, 0, set_cmd((0x1E,)))
        self.assertEqual(st['last_resp'], 0x2001)
        self.assertEqual(st['reloaded'], ['np3', 'lut', 'sound', 'cams'])

    def test_whitelist_atomic_write_crc_abort_and_mutex(self):
        u, st, call, set_cmd, send_chunk = self._make_vm()
        self.assertEqual(call(ptp_ext.ACT_INIT), 1)

        # Reject out-of-range slot (>32 for NP3, >5 for shutter) and > 80 MiB and > 64 KiB POSE.BIN
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((1, 33, 16, 0)))
        self.assertEqual(st['last_resp'], 0x201D)
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((5, 6, 16, 0)))
        self.assertEqual(st['last_resp'], 0x201D)
        # Allow shutter slot 5 -> A:\SHUTTER\HALF.WAV
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((5, 5, 64, 0x12345678)))
        self.assertEqual(st['last_resp'], 0x2001)
        call(ptp_ext.ACT_ABORT, 0, set_cmd(()))
        self.assertEqual(st['last_resp'], 0x2001)
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((2, 1, 80 * 1024 * 1024 + 1, 0)))
        self.assertEqual(st['last_resp'], 0x201D)
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((4, 0, 65537, 0)))
        self.assertEqual(st['last_resp'], 0x201D)

        # Allow full 67,109,376 B LUT01.YF4 (exceeds legacy 64 MiB limit)
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((2, 1, 67109376, 0x12345678)))
        self.assertEqual(st['last_resp'], 0x2001)
        call(ptp_ext.ACT_ABORT, 0, set_cmd(()))
        self.assertEqual(st['last_resp'], 0x2001)
        self.assertIn(r'A:\Z30\LUT\WL-XFER.TMP', st['deleted'])

        # Mutex check with resident 0x9FF2 S_STATE != 0
        res_state = self.DATA_BASE + 0x00800
        u.mem_write(st['debug_cell'], struct.pack('<I', res_state))
        u.mem_write(res_state, struct.pack('<I', 1))
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((1, 1, 10, 0)))
        self.assertEqual(st['last_resp'], 0x2002)
        u.mem_write(res_state, struct.pack('<I', 0))

        # Full successful write of POSE.BIN in 2 chunks -> sets pose_reload: true
        pose = pose_host.pack_templates()
        crc = zlib.crc32(pose) & 0xFFFFFFFF
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((4, 0, len(pose), crc)))
        self.assertEqual(st['last_resp'], 0x2001)
        send_chunk(0, pose[:1000])
        # Wrong offset must fail INVALID_PARAMETER
        self.assertEqual(call(ptp_ext.ACT_CHUNK_PRE, 0, set_cmd((999,))), 0)
        self.assertEqual(st['last_resp'], 0x201D)
        send_chunk(1000, pose[1000:])
        call(ptp_ext.ACT_COMMIT, 0, set_cmd(()))
        self.assertEqual(st['last_resp'], 0x2001)
        self.assertEqual(bytes(st['files'][r'A:\Z30\POSE.BIN']), pose)
        self.assertIn((r'A:\Z30\WL-POSE.TMP', r'A:\Z30\POSE.BIN'), st['renamed'])

        call(ptp_ext.ACT_CAPS, 0, set_cmd(()))
        caps = json.loads(st['sent'].decode('utf-8'))
        self.assertTrue(caps['pose_reload'])

        # Bad CRC must abort and delete TMP without replacing destination
        bad_data = b'0123456789abcdef'
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((1, 16, len(bad_data), 0xDEADBEEF)))
        send_chunk(0, bad_data)
        call(ptp_ext.ACT_COMMIT, 0, set_cmd(()))
        self.assertEqual(st['last_resp'], 0x2002)
        self.assertNotIn(r'A:\Z30\NP3\B16.YF4', st['files'])

    def test_pose_override_loader_valid_and_fallback(self):
        u, st, call, set_cmd, _ = self._make_vm()
        tpl = pose_host.pack_templates()

        # Missing file -> stays at default embedded pointer
        self.assertEqual(call(ptp_ext.ACT_POSE_LOAD), 0)
        self.assertEqual(struct.unpack('<I', u.mem_read(st['pose_tpl_cell'], 4))[0], st['default_pose_tpl'])

        # Corrupt magic -> falls back cleanly and frees buffer
        bad = bytearray(tpl)
        bad[0:2] = b'\x34\x12'
        st['files'][r'A:\Z30\POSE.BIN'] = bad
        self.assertEqual(call(ptp_ext.ACT_POSE_LOAD), 0)
        self.assertEqual(struct.unpack('<I', u.mem_read(st['pose_tpl_cell'], 4))[0], st['default_pose_tpl'])

        # Valid magic, out-of-range coordinate (>1000) -> falls back & frees buffer
        bad_coord = bytearray(tpl)
        first_off = struct.unpack_from('<H', bad_coord, 4)[0]
        struct.pack_into('<H', bad_coord, first_off + 4, 1001)
        st['files'][r'A:\Z30\POSE.BIN'] = bad_coord
        self.assertEqual(call(ptp_ext.ACT_POSE_LOAD), 0)
        self.assertGreater(len(st['freed']), 0)
        self.assertEqual(struct.unpack('<I', u.mem_read(st['pose_tpl_cell'], 4))[0], st['default_pose_tpl'])

        # Valid table -> swaps template cell and reports pose_active: true
        st['files'][r'A:\Z30\POSE.BIN'] = bytearray(tpl)
        self.assertEqual(call(ptp_ext.ACT_POSE_LOAD), 1)
        loaded_ptr = struct.unpack('<I', u.mem_read(st['pose_tpl_cell'], 4))[0]
        self.assertNotEqual(loaded_ptr, st['default_pose_tpl'])
        self.assertEqual(bytes(u.mem_read(loaded_ptr, len(tpl))), tpl)
        call(ptp_ext.ACT_CAPS, 0, set_cmd(()))
        caps = json.loads(st['sent'].decode('utf-8'))
        self.assertTrue(caps['pose_active'])
        self.assertFalse(caps['pose_reload'])

    def test_pose_names_txt_wifi_write_and_utf8_loader(self):
        u, st, call, set_cmd, send_chunk = self._make_vm()
        self.assertEqual(call(ptp_ext.ACT_INIT), 1)
        # Reject oversize POSE_NAMES.TXT (> 4096 B)
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((6, 0, 4097, 0)))
        self.assertEqual(st['last_resp'], 0x201D)

        txt = ('\ufeff# HaloLab Z30 Studio POSE_NAMES\n'
               'C1=男生怼脸\n'
               'C2=双人互动\n'
               'P01=抵住下颌线\n'
               'P06=额头相抵\n').encode('utf-8')
        crc = zlib.crc32(txt) & 0xFFFFFFFF
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((6, 0, len(txt), crc)))
        self.assertEqual(st['last_resp'], 0x2001)
        send_chunk(0, txt)
        call(ptp_ext.ACT_COMMIT, 0, set_cmd(()))
        self.assertEqual(st['last_resp'], 0x2001)
        self.assertEqual(bytes(st['files'][r'A:\Z30\POSE_NAMES.TXT']), txt)

        self.assertEqual(call(ptp_ext.ACT_POSE_LOAD), 1)
        tbl_ptr = struct.unpack('<I', u.mem_read(st['pose_names_cell'], 4))[0]
        self.assertNotEqual(tbl_ptr, 0)
        read_slot = lambda idx: bytes(u.mem_read(tbl_ptr + idx * 48, 48)).split(b'\x00', 1)[0].decode('utf-8')
        self.assertEqual(read_slot(0), '男生怼脸')
        self.assertEqual(read_slot(1), '双人互动')
        self.assertEqual(read_slot(2), '')
        self.assertEqual(read_slot(6), '抵住下颌线')
        self.assertEqual(read_slot(11), '额头相抵')
        call(ptp_ext.ACT_CAPS, 0, set_cmd(()))
        caps = json.loads(st['sent'].decode('utf-8'))
        self.assertTrue(caps['pose_names_active'])

    def test_sta_wifi_and_qs_phones_writes(self):
        _, st, call, set_cmd, send_chunk = self._make_vm()
        self.assertEqual(call(ptp_ext.ACT_INIT), 1)

        # Reject oversize (> 4096 B) for kind 8 and 9
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((ptp_ext.KIND_STA_WIFI, 0, 4097, 0)))
        self.assertEqual(st['last_resp'], 0x201D)
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((ptp_ext.KIND_QS_PHONES, 0, 4097, 0)))
        self.assertEqual(st['last_resp'], 0x201D)

        sta_txt = b'SSID=MyPhone5G\tPSK=12345678\tNAME=Meizu21\n'
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((ptp_ext.KIND_STA_WIFI, 0, len(sta_txt), zlib.crc32(sta_txt) & 0xFFFFFFFF)))
        self.assertEqual(st['last_resp'], 0x2001)
        send_chunk(0, sta_txt)
        call(ptp_ext.ACT_COMMIT, 0, set_cmd(()))
        self.assertEqual(st['last_resp'], 0x2001)
        self.assertEqual(bytes(st['files'][r'A:\Z30\STA_WIFI.CONF']), sta_txt)

        phone_txt = b'AA:BB:CC:DD:EE:FF Meizu21\n'
        call(ptp_ext.ACT_BEGIN, 0, set_cmd((ptp_ext.KIND_QS_PHONES, 0, len(phone_txt), zlib.crc32(phone_txt) & 0xFFFFFFFF)))
        self.assertEqual(st['last_resp'], 0x2001)
        send_chunk(0, phone_txt)
        call(ptp_ext.ACT_COMMIT, 0, set_cmd(()))
        self.assertEqual(st['last_resp'], 0x2001)
        self.assertEqual(bytes(st['files'][r'A:\Z30\PHONE.TXT']), phone_txt)


if __name__ == '__main__':
    unittest.main()
