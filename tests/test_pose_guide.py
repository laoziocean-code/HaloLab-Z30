# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 HaloLab Z30 contributors
"""Unit and Unicorn byte-parity tests for Pose Guide live-view overlay."""
import hashlib
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from z30_extensions.build import build, resolve_presets
from z30_extensions.host import pose_guide as host
from z30_extensions.features.liveview import pose_guide_payload as payload

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

try:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_SP
except ImportError:
    Uc = None

SOURCE = ROOT / 'Z_30_0120.bin'


class HostPoseGuideTests(unittest.TestCase):
    def test_template_table_compact_and_valid(self):
        blob = host.pack_templates()
        info = host.verify_template_table(blob)
        self.assertEqual(info['poses'], 30)
        self.assertLess(info['bytes'], 40000)
        self.assertTrue(all(c >= 12 for c in info['segment_counts']))

    def test_payload_hash_matches(self):
        self.assertEqual(len(payload.CODE), payload.SIZE)
        self.assertEqual(hashlib.sha256(payload.CODE).hexdigest(), payload.SHA256)

    def test_draw_and_erase_preserve_stock_pixels(self):
        buf = bytearray(host.CANVAS_W * host.CANVAS_H * 4)
        sentinel = 0xFF112233
        s_off = (10 * host.CANVAS_W + 10) * 4
        struct.pack_into('<I', buf, s_off, sentinel)
        rect = host.draw_pose(buf, host.POSE_HALF, host.ORIENT_HORIZONTAL, aspect_idx=0)
        self.assertEqual(rect, (0, 0, 720, 480))
        self.assertEqual(struct.unpack_from('<I', buf, s_off)[0], sentinel)
        words = struct.unpack(f'<{host.CANVAS_W * host.CANVAS_H}I', buf)
        self.assertIn(host.COLOR_WHITE, words)
        self.assertIn(host.COLOR_SHADOW, words)
        host.draw_pose(buf, host.POSE_HALF, host.ORIENT_HORIZONTAL, aspect_idx=0, erase=True)
        words2 = struct.unpack(f'<{host.CANVAS_W * host.CANVAS_H}I', buf)
        self.assertNotIn(host.COLOR_WHITE, words2)
        self.assertNotIn(host.COLOR_SHADOW, words2)
        self.assertEqual(struct.unpack_from('<I', buf, s_off)[0], sentinel)

    def test_aspect_ratios_produce_fitted_rects(self):
        r_32 = host.active_viewport_rect(0)
        r_43 = host.active_viewport_rect(1)
        r_239 = host.active_viewport_rect(5)
        r_xpan = host.active_viewport_rect(6)
        self.assertEqual(r_32, (0, 0, 720, 480))
        self.assertGreater(r_43[0], 0)
        self.assertEqual(r_43[1], 0)
        self.assertEqual(r_239[0], 0)
        self.assertGreater(r_239[1], 0)
        self.assertGreater(r_xpan[1], r_239[1])

    def test_rgba_little_endian_color_bytes(self):
        # Z30 IMAGE_SLOT is [R, G, B, A] in memory (little-endian u32 = 0xAABBGGRR)
        self.assertEqual(struct.pack('<I', host.COLOR_GOLD), bytes([0xFF, 0xD1, 0x66, 0xE0]))
        self.assertEqual(struct.pack('<I', host.COLOR_CYAN), bytes([0x28, 0xE8, 0xD8, 0xE0]))
        self.assertEqual(struct.pack('<I', host.COLOR_RED), bytes([0xFF, 0x52, 0x52, 0xD8]))

    def test_presets_include_pose_guide(self):
        self.assertIn('pose-guide', resolve_presets('halolab')[1])
        self.assertIn('pose-guide', resolve_presets('halolab-full')[1])
        self.assertNotIn('pose-guide', resolve_presets('full')[1])


@unittest.skipUnless(Uc, 'requires Unicorn')
class NativePoseGuideParityTests(unittest.TestCase):
    @staticmethod
    def _build_host_test_bin(tmp_dir: Path) -> bytes:
        from build_pose_guide import find_tool
        gcc = find_tool('arm-none-eabi-gcc')
        objcopy = find_tool('arm-none-eabi-objcopy')
        elf = tmp_dir / 'pg_test.elf'
        bin_p = tmp_dir / 'pg_test.bin'
        ld = tmp_dir / 'pg_test.ld'
        ld.write_text((ROOT / 'modules' / 'pose_guide' / 'module.ld').read_text(encoding='utf-8'), encoding='utf-8')
        subprocess.run([
            gcc, '-mthumb', '-mcpu=cortex-a7', '-mfloat-abi=soft', '-O2', '-std=c11',
            '-DHOST_TEST', '-Wall', '-Wextra', '-Werror',
            '-ffreestanding', '-fno-builtin', '-fPIE', '-fno-common', '-fno-jump-tables',
            '-ffunction-sections', '-nostdlib', '-nostartfiles', '-static',
            '-Wl,--no-dynamic-linker', f'-Wl,-T,{ld}', '-o', str(elf),
            str(ROOT / 'modules' / 'pose_guide' / 'pose_guide.c'), '-lgcc',
        ], check=True)
        subprocess.run([objcopy, '-O', 'binary', '-j', '.text', str(elf), str(bin_p)], check=True)
        return bin_p.read_bytes()

    def test_c_kernel_byte_parity_and_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = self._build_host_test_bin(Path(tmp))
        tpl = host.pack_templates()
        code_addr = 0x10000000
        data_addr = 0x20000000
        tpl_addr = data_addr
        st_addr = (tpl_addr + len(tpl) + 63) & ~63
        call_addr = st_addr + 64
        surf1_addr = (call_addr + 64 + 0xFFF) & ~0xFFF
        surf_sz = host.CANVAS_W * host.CANVAS_H * 4
        surf2_addr = (surf1_addr + surf_sz + 0xFFF) & ~0xFFF
        stack_top = 0x22008000
        stop_addr = 0x1000FFF0

        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(code_addr, 0x20000, UC_PROT_ALL)
        uc.mem_map(data_addr, (surf2_addr + surf_sz + 0x10000 - data_addr + 0xFFF) & ~0xFFF, UC_PROT_ALL)
        uc.mem_map(0x22000000, 0x10000, UC_PROT_ALL)
        uc.mem_write(code_addr, code)
        uc.mem_write(tpl_addr, tpl)

        def call_pg(pose_id, style, asp, active, surf_addr, sensor_pose=0):
            uc.mem_write(st_addr + 0, struct.pack('<I', pose_id))
            uc.mem_write(st_addr + 8, struct.pack('<I', style))
            uc.mem_write(call_addr, struct.pack('<8I', st_addr, tpl_addr, surf_addr, asp, active, host.CANVAS_W, host.CANVAS_H, sensor_pose))
            uc.reg_write(UC_ARM_REG_R0, call_addr)
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_LR, stop_addr | 1)
            uc.emu_start(code_addr | 1, stop_addr)
            return uc.reg_read(UC_ARM_REG_R0)

        cases = (
            (1, 0, 0, 0),    # 1-1 Cute Chin Rest, Horizontal, 3:2, white 100%
            (1, 0, 0, 1),    # 1-1 Cute Chin Rest, Vertical CCW, 3:2
            (12, 0, 0, 1),   # 3-2 Stand Cross Step, Vertical CCW (feet flush)
            (12, 0, 0, 2),   # 3-2 Stand Cross Step, Vertical CW (feet flush)
            (15, 0, 1, 0),   # 3-5 Stand Lean Forward, Horizontal, 4:3
            (19, 0, 5, 2),   # 4-4 Cafe Chair Stretch, Auto CW, 2.39:1
            (21, 0, 6, 0),   # 5-1 Street Crosswalk, Auto Horiz, 65:24
            (30, 0, 2, 2),   # 6-5 Beach Sun Stretch, Vertical CW, 5:4
            (12, 1 | (1 << 1) | (1 << 3), 0, 0),  # mirror + gold + 115%
            (12, (2 << 1) | (2 << 3), 0, 1),      # cyan + 85% vertical CCW
            (1,  1 | (3 << 1) | (2 << 3), 0, 0),  # mirror + red + 85%
            (12, (1 << 1) | (3 << 3), 0, 0),      # gold + 70%
            (12, (2 << 1) | (7 << 3), 0, 1),      # cyan + 95% vertical CCW
            (1,  1 | (3 << 1) | (12 << 3), 0, 0), # mirror + red + 130%
        )
        empty = bytes(surf_sz)
        for pose_id, style, asp, spose in cases:
            uc.mem_write(surf1_addr, empty)
            uc.mem_write(st_addr, bytes(64))
            ret = call_pg(pose_id, style, asp, 1, surf1_addr, sensor_pose=spose)
            self.assertEqual(ret, 1)
            c_rgba = bytes(uc.mem_read(surf1_addr, surf_sz))
            h_rgba = bytearray(surf_sz)
            host.draw_pose(h_rgba, pose_id, host.ORIENT_AUTO, asp, sensor_pose=spose, style_flags=style)
            self.assertEqual(c_rgba, bytes(h_rgba), f'Mismatch on case {(pose_id, style, asp, spose)}')

        # Zero-ghost style switch test: Gold + Mirror + 115% -> White + Normal + 100% -> OFF => ALL 720x480 pixels ZERO
        uc.mem_write(surf1_addr, empty)
        uc.mem_write(st_addr, bytes(64))
        style_gold_mir_115 = 1 | (1 << 1) | (1 << 3)
        self.assertEqual(call_pg(12, style_gold_mir_115, 0, 1, surf1_addr, sensor_pose=0), 1)
        self.assertNotEqual(bytes(uc.mem_read(surf1_addr, surf_sz)), empty)
        self.assertEqual(call_pg(12, 0, 0, 1, surf1_addr, sensor_pose=0), 1)
        expected_white = bytearray(surf_sz)
        host.draw_pose(expected_white, 12, host.ORIENT_AUTO, 0, sensor_pose=0, style_flags=0)
        self.assertEqual(bytes(uc.mem_read(surf1_addr, surf_sz)), bytes(expected_white))
        self.assertEqual(call_pg(12, 0, 0, 0, surf1_addr, sensor_pose=0), 0)
        self.assertEqual(bytes(uc.mem_read(surf1_addr, surf_sz)), empty)

        # Auto gravity debounce: 5 frames of CCW keep Horizontal; 6th frame switches to CCW.
        uc.mem_write(surf1_addr, empty)
        uc.mem_write(st_addr, bytes(64))
        self.assertEqual(call_pg(1, 0, 0, 1, surf1_addr, sensor_pose=0), 1)
        for _ in range(5):
            call_pg(1, 0, 0, 1, surf1_addr, sensor_pose=1)
        self.assertEqual(struct.unpack('<I', uc.mem_read(st_addr + 52, 4))[0], host.RENDER_HORIZ)
        call_pg(1, 0, 0, 1, surf1_addr, sensor_pose=1)
        self.assertEqual(struct.unpack('<I', uc.mem_read(st_addr + 52, 4))[0], host.RENDER_CCW)

        # Switching pose erases old pixels cleanly; deactivating erases remaining pixels
        uc.mem_write(surf1_addr, empty)
        uc.mem_write(st_addr, bytes(64))
        sentinel_off = (20 * host.CANVAS_W + 20) * 4
        uc.mem_write(surf1_addr + sentinel_off, struct.pack('<I', 0xFFAA5500))
        self.assertEqual(call_pg(1, 0, 0, 1, surf1_addr), 1)
        expected_1 = bytearray(surf_sz)
        host.draw_pose(expected_1, 1, host.ORIENT_HORIZONTAL, 0)
        struct.pack_into('<I', expected_1, sentinel_off, 0xFFAA5500)
        self.assertEqual(bytes(uc.mem_read(surf1_addr, surf_sz)), bytes(expected_1))

        # Retire (active=0): clears pose pixels while leaving sentinel intact
        self.assertEqual(call_pg(1, 0, 0, 0, surf1_addr), 0)
        cleared = bytes(uc.mem_read(surf1_addr, surf_sz))
        self.assertEqual(struct.unpack_from('<I', cleared, sentinel_off)[0], 0xFFAA5500)
        self.assertEqual(cleared.count(struct.pack('<I', host.COLOR_WHITE)), 0)
        self.assertEqual(cleared.count(struct.pack('<I', host.COLOR_SHADOW)), 0)

        # Changing surface pointer draws on surf2 without touching surf1
        self.assertEqual(call_pg(2, 0, 0, 1, surf1_addr), 1)
        uc.mem_write(surf2_addr, empty)
        self.assertEqual(call_pg(2, 0, 0, 1, surf2_addr), 1)
        self.assertEqual(struct.unpack('<I', uc.mem_read(surf1_addr + sentinel_off, 4))[0], 0xFFAA5500)


@unittest.skipUnless(SOURCE.is_file(), 'requires stock Z_30_0120.bin')
class PoseGuideBuildTests(unittest.TestCase):
    def test_halolab_full_builds_with_pose_guide_and_imenu(self):
        from z30_extensions.container import extract_eg
        stock = extract_eg(SOURCE.read_bytes())
        _image, report = build(stock, 'halolab-full')
        self.assertIn('pose_guide', report['features'])
        self.assertIn('pose_guide_control', report['features'])
        pg = report['features']['pose_guide']
        self.assertEqual(pg['payload_bytes'], payload.SIZE)
        self.assertEqual(pg['payload_sha256'], payload.SHA256)
        self.assertLess(pg['template_bytes'], 40000)
        pgc = report['features']['pose_guide_control']
        self.assertEqual(len(pgc['categories']), 6)
        self.assertEqual(len(pgc['poses']), 31)
        self.assertIn('pose_ptrs', pgc)
        imenu = report['features']['imenu_page2']
        keys = [item['key'] for item in imenu['items']]
        self.assertIn('pose', keys)
        self.assertIn('pose', imenu['borrows'])

    def test_conflict_with_aspect_mask_is_rejected(self):
        from z30_extensions.container import extract_eg
        stock = extract_eg(SOURCE.read_bytes())
        with self.assertRaisesRegex(ValueError, 'aspect_mask'):
            build(stock, 'halolab-full', aspect_mask=True)

    @unittest.skipUnless(Uc, 'requires Unicorn')
    def test_pose_picker_not_overwritten_by_parent_render(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R1
        from z30_extensions.container import extract_eg
        from z30_extensions.features.liveview import pose_guide_ui as pgu
        from z30_extensions.features.liveview.custom_disp_ui import HIST_MASKS
        from z30_extensions.features.menu import diag
        from verify_sound_settings import Fixture

        stock = extract_eg(SOURCE.read_bytes())
        image, report = build(stock, 'halolab-full', menu_tab=True)
        feats = report['features']
        menu = feats['menu_framework']
        fn = {k: int(v, 16) & ~1 for k, v in menu['functions'].items()}
        pk = feats['choice_picker']
        pg = feats['pose_guide_control']
        pgfn = {k: int(v, 16) & ~1 for k, v in pg['functions'].items()}

        fx = Fixture(stock, image, report, {}, properties={})
        u = fx.u
        fx.slots = {}
        fx.opened = []
        active = [0]

        def read_text_res(ptr):
            ascii_ptr = struct.unpack('<I', u.mem_read(ptr, 4))[0]
            return bytes(u.mem_read(ascii_ptr, 64)).split(b'\0')[0].decode('ascii', 'replace')

        u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: (fx.slots.__setitem__(u.reg_read(UC_ARM_REG_R1), read_text_res(u.reg_read(UC_ARM_REG_R0))), fx.ret(0)),
                   begin=fn['text'], end=fn['text'])
        u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: fx.ret(0), begin=fn['text_bind'], end=fn['text_bind'])
        u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: fx.ret(0), begin=fn['text_ascii'], end=fn['text_ascii'])
        u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: (fx.opened.append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1))), fx.ret(0)),
                   begin=0x1045F732, end=0x1045F732)
        u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: fx.ret(0), begin=0x1045D54C, end=0x1045D54C)
        u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: fx.ret(1), begin=pgfn['pose_save'], end=pgfn['pose_save'])
        u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: fx.ret(active[0]), begin=pgu.ACTIVE_PAGE, end=pgu.ACTIVE_PAGE)
        fx.map(HIST_MASKS & ~0xFFF, 0x1000)
        fx.map(0xC2502000, 0x1000)
        for addr in (diag.BATTERY_MV, diag.FOCAL_TENTHS, diag.TEMP_SZ, diag.TEMP_MAIN, diag.TEMP_WIFI):
            fx.map(addr, 16)
        for addr, val in ((diag.IMAGE_POOL_INACTIVE, 1), (diag.IMAGE_POOL_AVAIL, 0), (0x102C89C4, 0xFFFFFFFF)):
            u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d, v=val: fx.ret(v), begin=addr, end=addr)
        bump = [fx.alloc + ((menu['persistent_state_size'] + 0xFFF) & ~0xFFF)]
        u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: (
            ptr := bump[0],
            bump.__setitem__(0, bump[0] + ((u.reg_read(UC_ARM_REG_R0) + 63) & ~63)),
            fx.ret(ptr),
        ), begin=0x10211F4C, end=0x10211F4C)

        state = fx.call(fn['ensure'])
        pose_page = state + pg['page_offset']
        pose_st = state + pg['state_offset']
        picker_page = state + pk['page_offset']

        # Open pose page (1006) from Photo category page (active != 990)
        active[0] = state + menu['category_pages']['photo']['page_offset']
        fx.call(pgfn['pose_open'], ())
        self.assertEqual(fx.slots[pgu.ROOT_SLOT], 'Pose guide')
        self.assertEqual([fx.slots[s] for s in pgu.LABEL_SLOTS[:6]], list(host.POSE_CAT_NAMES))
        self.assertEqual([fx.slots[s] for s in pgu.LABEL_SLOTS[6:8]], ['Mirror', 'Color'])

        # Enter category 1 (Mood) -> opens picker (990)
        u.mem_write(pose_page + 22, struct.pack('<HH', 1, 0))
        fx.call(pgfn['pose_action'], (pose_page,))
        active[0] = picker_page
        expected_opts = ['OFF', *host.POSE_NAMES[6:11]]
        self.assertEqual(fx.slots[263], 'Mood')
        self.assertEqual([fx.slots[s] for s in range(266, 272)], expected_opts)
        self.assertEqual([fx.slots[s] for s in range(272, 278)], ['*', '', '', '', '', ''])

        # Re-rendering parent pose page while picker is active must not clobber choice6
        fx.call(fn['render'], (pose_page,))
        self.assertEqual(fx.slots[263], 'Mood')
        self.assertEqual([fx.slots[s] for s in range(266, 272)], expected_opts)
        self.assertEqual([fx.slots[s] for s in range(272, 278)], ['*', '', '', '', '', ''])
        self.assertEqual(fx.slots[pgu.ROOT_SLOT], 'Pose guide')

        # Select row 3 (Tuck Hair -> pose_id 8) via route and return to pose page
        fx.opened.clear()
        u.mem_write(picker_page + 22, struct.pack('<HH', 3, 0))
        self.assertEqual(fx.call(fn['route'], (picker_page, 0x256)), 0x3BB)
        self.assertEqual(struct.unpack('<I', u.mem_read(pose_st, 4))[0], 8)
        self.assertEqual(fx.opened[-1], (2, pg['page_index']))

        # Once active page returns to pose (1006), render restores categories and active mark
        active[0] = pose_page
        fx.call(fn['render'], (pose_page,))
        self.assertEqual(fx.slots[pgu.ROOT_SLOT], 'Pose guide')
        self.assertEqual([fx.slots[s] for s in pgu.LABEL_SLOTS[:6]], list(host.POSE_CAT_NAMES))
        self.assertEqual([fx.slots[s] for s in pgu.MARK_SLOTS[:6]], ['---', 'Tuck Hair', '---', '---', '---', '---'])
        # Clicking row 6 (Mirror), row 7 (Color), row 8 (Scale) toggles WPG1 style flags in-place
        u.mem_write(pose_page + 22, struct.pack('<HH', 6, 0))
        fx.call(pgfn['pose_action'], (pose_page,))
        u.mem_write(pose_page + 22, struct.pack('<HH', 7, 0))
        fx.call(pgfn['pose_action'], (pose_page,))
        u.mem_write(pose_page + 22, struct.pack('<HH', 8, 0))
        fx.call(pgfn['pose_action'], (pose_page,))
        self.assertEqual(struct.unpack('<I', u.mem_read(pose_st + pgu.STYLE_FIELD, 4))[0], 1 | (1 << 1) | (1 << 3))


if __name__ == '__main__':
    unittest.main()
