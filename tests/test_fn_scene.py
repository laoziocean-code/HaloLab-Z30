# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 HaloLab Z30 contributors
"""End-to-end Unicorn verification for T1.4 Fn1/Fn2 Portrait Scene (WL.CFG 'HFC1' + fn_zebra wiring)."""
import struct
import unittest
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

from z30_extensions import card
from z30_extensions.build import build
from z30_extensions.container import extract_eg
from z30_extensions.features.menu.layout import SUCCESS
from z30_extensions.features.photo import fn_scene as fs, fn_zebra as fz, photo_lut_ui as plu, soft_focus_ui as sfu
from z30_extensions.host.config import CFG_CAMERA_PATH, unpack_config
from z30_extensions.platform.z30_120 import BASE

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'Z_30_0120.bin'
STACK = 0xD0008000
RETURN = 0xD000F000
HEAP = 0xD0020000


class CardVm:
    """Minimal Unicorn VM for card-build Thumb code with RAM-backed SD files & stock property stubs."""

    def __init__(self, stock, plan, report, files, properties):
        self.files = files
        self.props = dict(properties)
        self.opened = {}
        self.next_fd = 3
        self.af_calls = []
        self.lv_calls = []
        self.preview_calls = []

        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        rom = bytearray(stock)
        for edit in plan.edits:
            rom[edit.offset:edit.offset + len(edit.replacement)] = edit.replacement
        rom_size = (len(rom) + 0x20000 + 0xFFFF) & ~0xFFFF
        u.mem_map(0x10000000, rom_size)
        u.mem_write(BASE, bytes(rom))

        tail = bytes(plan.tail)
        tail_size = (len(tail) + 0x10000 + 0xFFF) & ~0xFFF
        u.mem_map(card.LINK_BASE, tail_size)
        u.mem_write(card.LINK_BASE, tail)

        u.mem_map(0xC1800000, 0x00A00000)   # stock RAM (MENU_BLOCK_CELL, MODE, etc.)
        u.mem_map(0xD0000000, 0x00100000)   # stack, return sentinel, heap
        u.mem_write(fz.MODE + 0x44, b'\x00')  # photo mode

        # Stub stock services used by menu_framework, config_store, fn_zebra, fn_scene.
        for addr in (0x10211F4C, 0x103382A2, 0x10338414, 0x102C8A6A, 0x1033832E, 0x102C89EE,
                     0x10204B0C, 0x10204B7C, 0x1021994A, 0x10199C40, 0x10199CF0):
            u.hook_add(UC_HOOK_CODE, self._service, begin=addr, end=addr)
        for addr in (fz.GET, fz.SET, 0x101993DE):
            u.hook_add(UC_HOOK_CODE, self._prop_api, begin=addr, end=addr)
        u.hook_add(UC_HOOK_CODE, self._af_set, begin=fs.AF_AREA_SET, end=fs.AF_AREA_SET)
        u.hook_add(UC_HOOK_CODE, self._photo_af_set, begin=fs.PHOTO_AF_AREA_SET, end=fs.PHOTO_AF_AREA_SET)
        u.hook_add(UC_HOOK_CODE, self._lv_refresh, begin=fs.LV_REFRESH, end=fs.LV_REFRESH)
        plut_core = int(report['features']['photo_lut']['core_address'], 16)
        u.hook_add(UC_HOOK_CODE, self._plut_preview, begin=plut_core + 16, end=plut_core + 16)
        for b in fz.BUTTONS:
            u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d, key=b['key']: (self.props.__setitem__(key, 0), self.ret(1)),
                       begin=b['none'], end=b['none'])

        self.menu_fns = {k: int(v, 16) & ~1 for k, v in report['features']['menu_framework']['functions'].items()}
        self.state = self.call(self.menu_fns['ensure'])

    def ret(self, value):
        self.u.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        self.u.reg_write(UC_ARM_REG_PC, self.u.reg_read(UC_ARM_REG_LR))

    def call(self, addr, args=()):
        u = self.u
        u.reg_write(UC_ARM_REG_SP, STACK)
        u.reg_write(UC_ARM_REG_LR, RETURN | 1)
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            u.reg_write(reg, val & 0xFFFFFFFF)
        u.emu_start((addr & ~1) | 1, RETURN, count=200000)
        assert u.reg_read(UC_ARM_REG_PC) == RETURN, hex(u.reg_read(UC_ARM_REG_PC))
        return u.reg_read(UC_ARM_REG_R0)

    def word(self, off):
        return struct.unpack('<I', self.u.mem_read(self.state + off, 4))[0]

    def set(self, off, val):
        self.u.mem_write(self.state + off, struct.pack('<I', val & 0xFFFFFFFF))

    def _prop_api(self, u, a, n, d):
        key = u.reg_read(UC_ARM_REG_R0)
        if a == fz.SET:
            self.props[key] = u.reg_read(UC_ARM_REG_R1)
            self.ret(1)
        else:
            self.ret(self.props.get(key, 0))

    def _af_set(self, u, a, n, d):
        val = u.reg_read(UC_ARM_REG_R0)
        self.af_calls.append(('movie', val))
        base, sub = divmod(val, 100)
        self.props[0x0C2B] = base
        if base == 6:
            self.props[0x0C3D] = sub
        elif base == 4:
            self.props[0x0C3C] = sub
        self.ret(0)

    def _photo_af_set(self, u, a, n, d):
        val = u.reg_read(UC_ARM_REG_R0)
        self.af_calls.append(('photo', val))
        base, sub = divmod(val, 100)
        self.props[0x056D] = base
        if base == 6:
            self.props[0x058C] = sub
        elif base == 4:
            self.props[0x058B] = sub
        self.ret(0)

    def _lv_refresh(self, u, a, n, d):
        self.lv_calls.append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)))
        self.ret(0)

    def _plut_preview(self, u, a, n, d):
        self.preview_calls.append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)))
        self.ret(1)

    def _service(self, u, a, n, d):
        r = [u.reg_read(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        if a in (0x10204B0C, 0x10204B7C, 0x1021994A):
            return self.ret(0)
        if a == 0x10199C40:
            u.mem_write(r[0], bytes(r[1]))
            return self.ret(r[0])
        if a == 0x10199CF0:
            u.mem_write(r[0], bytes(u.mem_read(r[1], r[2])))
            return self.ret(r[0])
        if a == 0x10211F4C:
            return self.ret(HEAP)
        if a == 0x103382A2:
            ptr = struct.unpack('<I', u.mem_read(r[0], 4))[0]
            path = bytes(u.mem_read(ptr, 64)).split(b'\0')[0].decode()
            if r[1] == 0x301:
                self.files[path] = b''
            elif path not in self.files:
                return self.ret(SUCCESS + 1)
            self.next_fd += 1
            self.opened[self.next_fd] = (path, 0)
            u.mem_write(r[0] + 8, struct.pack('<I', self.next_fd))
            return self.ret(SUCCESS)
        if a == 0x10338414:
            fd = struct.unpack('<I', u.mem_read(r[0] + 8, 4))[0]
            path, pos = self.opened[fd]
            data = self.files[path][pos:pos + r[2]]
            if data:
                u.mem_write(r[1], data)
            u.mem_write(r[3], struct.pack('<I', len(data)))
            self.opened[fd] = (path, pos + len(data))
            return self.ret(SUCCESS)
        if a == 0x102C8A6A:
            path, pos = self.opened[r[0]]
            self.files[path] = bytes(u.mem_read(r[1], r[2]))
            u.mem_write(r[3], struct.pack('<I', r[2]))
            return self.ret(0)
        fd = r[0] if a == 0x102C89EE else struct.unpack('<I', u.mem_read(r[0] + 8, 4))[0]
        self.opened.pop(fd, None)
        if a == 0x1033832E:
            u.mem_write(r[0] + 8, struct.pack('<i', -1))
        return self.ret(0 if a == 0x102C89EE else SUCCESS)


@unittest.skipUnless(SOURCE.is_file(), 'requires Z_30_0120.bin')
class FnSceneEndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stock = extract_eg(SOURCE.read_bytes())
        cls.resident = card.build_resident(cls.stock)
        cls.plan, cls.report = build(
            cls.stock,
            ['photo-zebra', 'photo-lut', 'skin-soften', 'soft-focus', 'halolab-sta'],
            card=True,
            menu_tab=True,
            ready_banner=True,
            resident=cls.resident.symbols,
            tail_base=card.LINK_BASE,
        )

    def test_metadata_and_fn_zebra_registration(self):
        sc = self.report['features']['fn_scene_control']
        fz_feat = self.report['features']['fn_zebra']
        self.assertEqual(sc['tag'], hex(fs.TAG))
        self.assertEqual(sc['pseudo_code'], hex(fs.SCENE_PSEUDO))
        self.assertEqual(fz_feat['scene_pseudo_code'], hex(fs.SCENE_PSEUDO))
        scene_rows = [r for r in fz_feat['rows'] if r['key'] == 'scene']
        self.assertEqual({r['button'] for r in scene_rows}, {'Fn1', 'Fn2'})

    def test_choose_persist_reboot_toggle_restore_and_clear(self):
        fz_feat = self.report['features']['fn_zebra']
        fz_fns = fz_feat['functions']
        sc = self.report['features']['fn_scene_control']
        sc_fns = sc['functions']
        choose_fn1 = int(next(r for r in fz_feat['rows'] if r['key'] == 'scene' and r['button'] == 'Fn1')['choose'], 16)

        # 1. Choose "Portrait Fn" for Fn1 and verify WL.CFG tag 'HFC1' persists w3 = 1.
        files = {}
        vm = CardVm(self.stock, self.plan, self.report, files, {0x1141: 9})
        self.assertEqual(vm.call(choose_fn1), 1)
        self.assertEqual(vm.props[0x1141], 0)
        cfg = unpack_config(files[CFG_CAMERA_PATH])
        self.assertIn(fs.TAG, cfg)
        self.assertEqual(cfg[fs.TAG], (fs.DEFAULT_W0, fs.DEFAULT_W1, fs.DEFAULT_W2, 1))

        # Customize recipe in WL.CFG via scene state + save(): LUT 24, strength 5 (50%), AF 601, FaceV2 on, skin 2, soft 5 (Black M).
        sc_state = int(sc['state'], 16)
        w0 = 24 | (5 << 8) | (1 << 16) | (1 << 24)
        w1 = 6 | (1 << 8) | (2 << 16) | (5 << 24)
        vm.u.mem_write(sc_state, struct.pack('<4I', w0, w1, 1, 1))
        self.assertEqual(vm.call(int(sc_fns['save'], 16)), 1)
        self.assertEqual(unpack_config(files[CFG_CAMERA_PATH])[fs.TAG], (w0, w1, 1, 1))

        # 2. Fresh reboot VM: fn_key_shadow recognizes Fn1 -> SCENE_PSEUDO (0x63) from WL.CFG!
        vm2 = CardVm(
            self.stock, self.plan, self.report, files,
            {0x1141: 0, 0x056C: 1, 0x056D: 1, 0x058B: 0, 0x058C: 0},  # Photo AF-S + Single-point AF (100) before toggle
        )
        self.assertEqual(vm2.call(int(fz_fns['fn_key_shadow'], 16), (0x1141,)), fs.SCENE_PSEUDO)
        self.assertEqual(vm2.call(int(fz_fns['fn_key_shadow'], 16), (0x1144,)), 0)

        # Seed pre-toggle states: LUT 3 @ strength 1 (90%), Skin 0, Soft White Low (1, 0).
        plut_off = self.report['features']['photo_lut_control']['state_offset']
        skin_off = self.report['features']['skin_soften_control']['state_offset']
        soft_off = self.report['features']['soft_focus_control']['state_offset']
        vm2.set(plut_off, 3)
        vm2.set(plut_off + plu.STRENGTH, 1)
        vm2.set(skin_off, 0)
        vm2.set(soft_off, 1)
        vm2.set(soft_off + sfu.LEVEL_FIELD, 0)

        # 3. First press of Fn1 (fn_take(1)): activates custom Portrait Scene recipe (Photo AF-C + 601!).
        self.assertEqual(vm2.call(int(fz_fns['fn_take'], 16), (1,)), 1)
        self.assertEqual((vm2.word(plut_off), vm2.word(plut_off + plu.STRENGTH)), (24, 5))
        self.assertEqual(vm2.props[0x056C], 2)  # AF-C
        self.assertEqual(vm2.af_calls[-1], ('photo', 601))
        self.assertEqual((vm2.props[0x056D], vm2.props[0x058C]), (6, 1))
        self.assertEqual(vm2.word(skin_off), 2)
        self.assertEqual((vm2.word(soft_off), vm2.word(soft_off + sfu.LEVEL_FIELD)), (2, 1))  # soft=5 -> Black(2) Mid(1)
        self.assertEqual(len(vm2.lv_calls), 1)
        self.assertEqual(vm2.preview_calls[-1][1], 24)

        # 4. Second press of Fn1: restores exact pre-toggle snapshot (AF-S + Single-point AF 100!).
        self.assertEqual(vm2.call(int(fz_fns['fn_take'], 16), (1,)), 1)
        self.assertEqual((vm2.word(plut_off), vm2.word(plut_off + plu.STRENGTH)), (3, 1))
        self.assertEqual(vm2.props[0x056C], 1)  # restored AF-S
        self.assertEqual(vm2.af_calls[-1], ('photo', 100))
        self.assertEqual(vm2.word(skin_off), 0)
        self.assertEqual((vm2.word(soft_off), vm2.word(soft_off + sfu.LEVEL_FIELD)), (1, 0))
        self.assertEqual(len(vm2.lv_calls), 2)
        self.assertEqual(preview_calls := vm2.preview_calls, preview_calls)
        self.assertEqual(vm2.preview_calls[-1][1], 3)

        # 5. Selecting a stock function (fn_clear(1)) clears the scene shadow and saves to WL.CFG.
        vm2.call(int(fz_fns['fn_clear'], 16), (1,))
        self.assertEqual(vm2.call(int(fz_fns['fn_key_shadow'], 16), (0x1141,)), 0)
        self.assertEqual(unpack_config(files[CFG_CAMERA_PATH])[fs.TAG][3], 0)

    def test_dirty_af_word1_auto_sanitizes_to_601(self):
        fz_feat = self.report['features']['fn_zebra']
        fz_fns = fz_feat['functions']
        sc = self.report['features']['fn_scene_control']
        sc_fns = sc['functions']
        sc_state = int(sc['state'], 16)

        files = {}
        vm = CardVm(self.stock, self.plan, self.report, files, {0x1144: 0, 0x056C: 1, 0x056D: 1, 0x058B: 0, 0x058C: 0})
        # Reproduce real-camera dirty HFC1 record: w1 = 0x01014100 (af_base=0, af_sub=65 -> invalid 65)
        w0 = 9 | (3 << 8) | (1 << 16) | (1 << 24)
        dirty_w1 = 0x01014100
        vm.u.mem_write(sc_state, struct.pack('<4I', w0, dirty_w1, 1, 2))
        self.assertEqual(vm.call(int(sc_fns['save'], 16)), 1)

        vm2 = CardVm(self.stock, self.plan, self.report, files, {0x1144: 0, 0x056C: 1, 0x056D: 1, 0x058B: 0, 0x058C: 0})
        self.assertEqual(vm2.call(int(fz_fns['fn_take'], 16), (2,)), 1)
        self.assertEqual(vm2.props[0x056C], 2)  # AF-C
        self.assertEqual(vm2.af_calls[-1], ('photo', 601))
        self.assertEqual(vm2.props[0x056D], 6)
        self.assertEqual(vm2.props[0x058C], 1)


if __name__ == '__main__':
    unittest.main()
