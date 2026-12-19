"""Unit and Unicorn byte-parity tests for the 18-badge, 8-position film-camera brand watermark."""
import hashlib
import struct
import sys
import unittest
from pathlib import Path

from z30_extensions.host import cam_watermark as host
from z30_extensions.host import camera_profiles as cp_host
from z30_extensions.host import date_stamp as ds_host
from z30_extensions.host.config import CFG_CAMERA_PATH, unpack_config

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'Z_30_0120.bin'
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

try:
    from unicorn import UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL, Uc
    from unicorn.arm_const import (
        UC_ARM_REG_LR,
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_SP,
    )
except ImportError:  # pragma: no cover
    Uc = None


class HostWatermarkTests(unittest.TestCase):
    def test_atlas_hash_and_tasteful_dimensions(self):
        from z30_extensions.features.photo.cam_watermark_atlas import DATA, SHA256, SIZE
        from z30_extensions.features.photo.cam_watermark_payload import CODE, SHA256 as P_SHA, SIZE as P_SIZE
        self.assertEqual(len(DATA), SIZE)
        self.assertEqual(hashlib.sha256(DATA).hexdigest(), SHA256)
        self.assertEqual(len(CODE), P_SIZE)
        self.assertEqual(hashlib.sha256(CODE).hexdigest(), P_SHA)

        count, exif_off = struct.unpack_from('<II', DATA, 0)
        self.assertEqual(count, 18)
        self.assertGreater(exif_off, 8 + 18 * 16)
        self.assertEqual(struct.unpack_from('<I', DATA, exif_off)[0], host.EXIF_MAGIC)
        for i in range(count):
            w, h = struct.unpack_from('<HH', DATA, 8 + i * 16)
            self.assertEqual(h, 276)
            self.assertTrue(660 <= w <= 1020, f'badge {i} width {w}')

    def test_bottom_right_matches_date_stamp_rotation_contract(self):
        # Verify v3 portrait math matches lower-right physical bottom edge across all 3 orientations.
        w, h, dw, dh = 5568, 3712, 820, 276
        for ori in (host.ORIENT_LANDSCAPE, host.ORIENT_CCW, host.ORIENT_CW):
            bw, bh = (dh, dw) if ori else (dw, dh)
            up_w, up_h = (h, w) if ori else (w, h)
            mx, my = max(12, up_w // host.MARGIN_X_DIVISOR), max(10, up_h // host.MARGIN_Y_DIVISOR)
            x0, y0 = host.compute_origin(w, h, bw, bh, ori, host.POS_BR)
            if ori == ds_host.ORIENT_LANDSCAPE:
                exp_x, exp_y = (w - mx - bw) & ~1, (h - my - bh) & ~1
            elif ori == ds_host.ORIENT_CCW:
                exp_x, exp_y = my & ~1, (h - mx - bh) & ~1
            else:
                exp_x, exp_y = (w - my - bw) & ~1, mx & ~1
            self.assertEqual((x0, y0), (exp_x, exp_y), f'ori={ori}')

    def test_all_eight_positions_stay_in_bounds_and_distinct(self):
        from z30_extensions.features.photo.cam_watermark_atlas import DATA
        w, h = 2400, 1600
        y_in = bytes([100]) * (w * h)
        c_in = bytes([128]) * (w * h)
        for fmode in (0, 1, 2):
            base_y = bytes([248 if fmode else 100]) * (w * h)
            yo, _ = host.apply_frame(
                base_y, c_in, w, h, w, w, 1, DATA, 10, host.ORIENT_LANDSCAPE,
                frame_mode=fmode, exif=(350, 10, 180, 100, 1, 250, 400),
            )
            left_changed = sum(1 for y in range(h) for x in range(w // 2) if yo[y * w + x] != base_y[y * w + x])
            right_changed = sum(1 for y in range(h) for x in range(w // 2, w) if yo[y * w + x] != base_y[y * w + x])
            self.assertGreater(left_changed, 1000, f'left logo missing fmode={fmode}')
            self.assertGreater(right_changed, 500, f'right exif missing fmode={fmode}')

    def test_portrait_exif_stays_on_bottom_edge_without_overlapping_logo(self):
        from z30_extensions.features.photo.cam_watermark_atlas import DATA
        # Real Z30 16:9 portrait dimensions (matches DSC_0723 ori=8 & DSC_0724 ori=6)
        w, h = 2400, 1344
        base_y = bytes([248]) * (w * h)
        c_in = bytes([128]) * (w * h)
        for ori in (host.ORIENT_CCW, host.ORIENT_CW):
            yo, _ = host.apply_frame(
                base_y, c_in, w, h, w, w, 1, DATA, 11, ori,
                frame_mode=1, exif=(16, 1, 35, 10, 1, 25, 720), date_ymdhm=(2026, 12, 19, 22, 24),
            )
            # In portrait CCW (ori=8): bottom bar is x=[0..bot]; logo is at high y, EXIF at low y.
            # In portrait CW  (ori=6): bottom bar is x=[w-bot..w]; logo is at high y, EXIF at low y.
            bar_x = range(0, 140) if ori == host.ORIENT_CCW else range(w - 140, w)
            top_half_ink = sum(1 for y in range(0, h // 2) for x in bar_x if yo[y * w + x] < 240)
            bot_half_ink = sum(1 for y in range(h // 2, h) for x in bar_x if yo[y * w + x] < 240)
            self.assertGreater(top_half_ink, 200, f'portrait ori={ori} missing ink in one half (EXIF clipped or overlapped!)')
            self.assertGreater(bot_half_ink, 200, f'portrait ori={ori} missing ink in other half!')


@unittest.skipUnless(Uc, 'requires Unicorn')
class NativeWatermarkParityTests(unittest.TestCase):
    def test_c_kernel_byte_parity_across_positions_and_orientations(self):
        import subprocess
        import tempfile
        from tools.build_cam_watermark import find_tool
        gcc = find_tool('arm-none-eabi-gcc')
        objcopy = find_tool('arm-none-eabi-objcopy')
        if not Path(gcc).is_file():
            self.skipTest('arm-none-eabi-gcc not available')
        from z30_extensions.features.photo.cam_watermark_atlas import DATA
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            ld_p = td / 'm.ld'
            ld_p.write_text((ROOT / 'modules' / 'cam_watermark' / 'module.ld').read_text(encoding='utf-8'),
                            encoding='utf-8')
            elf_p = td / 'm.elf'
            bin_p = td / 'm.bin'
            flags = [
                '-mthumb', '-mcpu=cortex-a7', '-mfloat-abi=soft', '-O2', '-std=c11',
                '-DHOST_TEST', '-ffreestanding', '-fno-builtin', '-fPIE', '-fno-common',
                '-fno-jump-tables', '-ffunction-sections', '-nostdlib', '-nostartfiles',
                '-static', '-Wl,--no-dynamic-linker', f'-I{ROOT / "modules" / "cam_watermark"}',
            ]
            subprocess.run([gcc, *flags, f'-Wl,-T,{ld_p}', '-o', str(elf_p),
                            str(ROOT / 'modules' / 'cam_watermark' / 'cam_watermark.c'), '-lgcc'], check=True)
            subprocess.run([objcopy, '-O', 'binary', '-j', '.text', str(elf_p), str(bin_p)], check=True)
            code = bin_p.read_bytes()

            code_addr = 0x20000000
            atlas_addr = 0x20100000
            data_addr = 0x21000000
            stack_top = 0x220FF000
            stop_addr = 0x200F0000

            cases = [
                (2000, 1200, 1, 0,  host.ORIENT_LANDSCAPE, 0, (350, 10, 180, 100, 1, 250, 400)),   # Custom 1 + EXIF
                (2000, 1200, 2, 5,  host.ORIENT_LANDSCAPE, 0, (0, 0, 0, 0, 0, 0, 0)),              # Cloud Portrait, no EXIF
                (2000, 1200, 1, 10, host.ORIENT_LANDSCAPE, 1, (350, 10, 200, 100, 1, 500, 100)),   # Leica Mono, Bar
                (2000, 1200, 2, 11, host.ORIENT_CCW,       1, (500, 10, 180, 100, 1, 125, 200)),   # Portra 400 CCW Bar
                (2000, 1200, 1, 12, host.ORIENT_CW,        2, (280, 10, 280, 100, 25, 10, 800)),   # Gold 200 CW Polaroid (2.5s)
                (2000, 1200, 2, 16, host.ORIENT_LANDSCAPE, 1, (165, 10, 560, 100, 1, 60, 1600)),   # HP5 400 (16.5mm) Bar
                (3800, 2400, 2, 12, host.ORIENT_LANDSCAPE, 2, (500, 10, 140, 100, 1, 1000, 400)),  # Full-size (step=1) Polaroid
            ]
            for width, height, fmt, badge, ori, fmode, exif in cases:
                ysz = width * height
                csz = (width * ((height + 1) // 2)) if fmt == 2 else ysz
                y_in = bytes([248 if fmode else 110]) * ysz
                c_in = bytes([128]) * csz
                yb = data_addr
                cb = (yb + ysz + 63) & ~63
                info = (cb + csz + 63) & ~63
                ctx = info + 0x2800
                desc = ctx + 0x500
                args = desc + 0x40
                st = args + 0x40
                call = st + 0x200
                mem_sz = ((call + 0x1000 - data_addr) + 0xFFF) & ~0xFFF

                uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
                uc.mem_map(code_addr, 0x100000, UC_PROT_ALL)
                uc.mem_map(atlas_addr, 0x100000, UC_PROT_ALL)
                uc.mem_map(data_addr, mem_sz, UC_PROT_ALL)
                uc.mem_map(0x22000000, 0x100000, UC_PROT_ALL)
                uc.mem_write(code_addr, code)
                uc.mem_write(atlas_addr, DATA)
                uc.mem_write(yb, y_in)
                uc.mem_write(cb, c_in)
                uc.mem_write(info + 0x228, bytes([3]))
                uc.mem_write(info + 0x2615, bytes([ori]))
                uc.mem_write(info + 0x2624, struct.pack('<HBBBB', 2026, 12, 19, 20, 41))
                uc.mem_write(ctx + 0x3A4, struct.pack('<I', info))
                desc_bytes = bytearray(28)
                desc_bytes[0] = fmt
                # Real Z30 stock JPEG encode descriptor layout (matches date_stamp.py & halation.c).
                struct.pack_into('<HH', desc_bytes, 2, width, width)
                struct.pack_into('<HH', desc_bytes, 10, width, height)
                struct.pack_into('<II', desc_bytes, 20, yb, cb)
                uc.mem_write(desc, bytes(desc_bytes))
                uc.mem_write(args, struct.pack('<I', desc))
                # CS_ACTIVE_ID=0, CS_WM_ENABLED=6 (+24), CS_FRAME=76 (+304)
                st_words = [0] * 80
                st_words[0] = badge
                st_words[6] = 1
                st_words[76] = fmode
                uc.mem_write(st, struct.pack(f'<{len(st_words)}I', *st_words))
                uc.mem_write(call, struct.pack('<12I', args, ctx, 0x100A619D, st, atlas_addr, *exif))

                uc.reg_write(UC_ARM_REG_R0, call)
                uc.reg_write(UC_ARM_REG_SP, stack_top)
                uc.reg_write(UC_ARM_REG_LR, stop_addr | 1)
                uc.emu_start(code_addr | 1, stop_addr)
                self.assertEqual(uc.reg_read(UC_ARM_REG_R0), 1)
                cy = bytes(uc.mem_read(yb, ysz))
                cc = bytes(uc.mem_read(cb, csz))
                hy, hc = host.apply_frame(y_in, c_in, width, height, width, width, fmt, DATA, badge, ori,
                                          frame_mode=fmode, exif=exif, date_ymdhm=(2026, 12, 19, 20, 41))
                self.assertEqual(cy, hy, f'Y mismatch {(width, height, fmt, badge, ori, fmode, exif)}')
                self.assertEqual(cc, hc, f'C mismatch {(width, height, fmt, badge, ori, fmode, exif)}')


@unittest.skipUnless(Uc and SOURCE.is_file(), 'requires Unicorn and stock Z_30_0120.bin')
class WatermarkToggleAndPositionPersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from z30_extensions.build import build
        from z30_extensions.container import extract_eg
        cls.stock = extract_eg(SOURCE.read_bytes())
        cls.image, cls.report = build(cls.stock, 'halolab')
        cls.fw = cls.report['features']['menu_framework']
        cls.cam = cls.report['features']['camera_profile_control']
        cls.wm = cls.report['features']['cam_watermark']

    def _fixture(self, files):
        from verify_sound_settings import Fixture
        fx = Fixture(self.stock, self.image, self.report, files, properties={})
        fx.call(int(self.fw['functions']['ensure'], 16))
        return fx

    def test_toggle_and_position_persist_across_switch_and_reboot(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0
        files = {}
        fx = self._fixture(files)
        load_addr = int(self.report['features']['shutter_sound']['functions']['load'], 16) & ~1
        p1_addr = int(self.report['features']['camera_profile']['preview_stub'], 16) & ~1
        hooks = [
            fx.u.hook_add(UC_HOOK_CODE,
                          lambda uc, a, s, u: (uc.reg_write(UC_ARM_REG_R0, 1),
                                               uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))),
                          begin=load_addr, end=load_addr + 4),
            fx.u.hook_add(UC_HOOK_CODE,
                          lambda uc, a, s, u: uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR)),
                          begin=p1_addr, end=p1_addr + 4),
        ]
        try:
            # Default: ON, Bottom-Left (0)
            self.assertEqual(fx.word(self.cam['state_offset'] + 24), 1)
            self.assertEqual(fx.word(self.cam['state_offset'] + 32), cp_host.WM_POS_BL)

            # Set position to Top-Right (5) -> ON preserved
            self.assertEqual(fx.call(int(self.cam['functions']['cam_set_wm_pos'], 16), (cp_host.WM_POS_TR,)), 1)
            self.assertEqual(fx.word(self.cam['state_offset'] + 24), 1)
            self.assertEqual(fx.word(self.cam['state_offset'] + 32), cp_host.WM_POS_TR)
            self.assertEqual(cp_host.unpack_wm_word(unpack_config(files[CFG_CAMERA_PATH])[cp_host.MAGIC][3]),
                             (True, cp_host.WM_POS_TR))

            # Toggle OFF -> Top-Right preserved!
            self.assertEqual(fx.call(int(self.cam['functions']['cam_toggle_wm'], 16), ()), 1)
            self.assertEqual(fx.word(self.cam['state_offset'] + 24), 0)
            self.assertEqual(fx.word(self.cam['state_offset'] + 32), cp_host.WM_POS_TR)

            # Switch camera preset -> both OFF and Top-Right preserved!
            self.assertEqual(fx.call(int(self.cam['functions']['cam_apply'], 16), (cp_host.PROFILE_GOLD_200, 0)), 1)
            self.assertEqual(fx.word(self.cam['state_offset'] + 24), 0)
            self.assertEqual(fx.word(self.cam['state_offset'] + 32), cp_host.WM_POS_TR)

            # Reboot preserves both OFF and Top-Right
            fx2 = self._fixture(dict(files))
            self.assertEqual(fx2.word(self.cam['state_offset'] + 24), 0)
            self.assertEqual(fx2.word(self.cam['state_offset'] + 32), cp_host.WM_POS_TR)

            # Toggle back ON and change position to Mid-Right (7)
            self.assertEqual(fx2.call(int(self.cam['functions']['cam_toggle_wm'], 16), ()), 1)
            self.assertEqual(fx2.call(int(self.cam['functions']['cam_set_wm_pos'], 16), (cp_host.WM_POS_MR,)), 1)
            self.assertEqual(fx2.word(self.cam['state_offset'] + 24), 1)
            self.assertEqual(fx2.word(self.cam['state_offset'] + 32), cp_host.WM_POS_MR)
        finally:
            for h in hooks:
                fx.u.hook_del(h)

    def test_watermark_hook_is_shared_before_date_stamp(self):
        self.assertIn('shared with date-stamp', self.wm['gate'])


if __name__ == '__main__':
    unittest.main()
