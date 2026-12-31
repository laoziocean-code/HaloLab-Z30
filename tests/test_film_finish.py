# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 HaloLab Z30 contributors
"""Unit and Unicorn byte-parity tests for Film Finish (vignette, light leak, white frame)."""
import hashlib
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from z30_extensions.host import film_finish as host

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

try:
    from unicorn import UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL, Uc
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_SP
except ImportError:  # pragma: no cover
    Uc = None


class HostFilmFinishTests(unittest.TestCase):
    def test_payload_hash_matches(self):
        from z30_extensions.features.photo.film_finish_payload import CODE, SHA256, SIZE
        self.assertEqual(len(CODE), SIZE)
        self.assertEqual(hashlib.sha256(CODE).hexdigest(), SHA256)

    def test_effects_produce_expected_changes(self):
        w, h = 200, 160
        y_in = bytes([120]) * (w * h)
        c_in = bytes([128]) * (w * h)
        # Vignette darkens corners but preserves exact center pixel.
        yv, cv = host.apply_film_finish(y_in, c_in, w, h, w, w, 1, vignette=3)
        self.assertEqual(yv[(h // 2) * w + (w // 2)], 120)
        self.assertLess(yv[0], 100)
        self.assertEqual(cv, c_in)
        # Light leak warms & brightens left edge for Subtle (mode=1).
        yl, cl = host.apply_film_finish(y_in, c_in, w, h, w, w, 1, leak=1, seed=0)
        self.assertGreater(yl[(h // 2) * w], 120)
        self.assertGreater(cl[(h // 2) * w + 1], 128)  # Cr warmed
        # White bar sets bottom strip to warm white (Y=248, Cb=128, Cr=128).
        yf, cf = host.apply_film_finish(y_in, c_in, w, h, w, w, 1, frame=1, orientation=host.ORIENT_LANDSCAPE)
        self.assertEqual(yf[-1], host.FRAME_Y)
        self.assertEqual(cf[-2], host.FRAME_CB)
        self.assertEqual(cf[-1], host.FRAME_CR)
        self.assertEqual(yf[0], 120)
        # Portrait CCW (EXIF ori=8) puts bottom bar on stored left edge.
        yp, _ = host.apply_film_finish(y_in, c_in, w, h, w, w, 1, frame=1, orientation=host.ORIENT_CCW)
        self.assertEqual(yp[0], host.FRAME_Y)
        self.assertEqual(yp[w - 1], 120)
        # Portrait CW (EXIF ori=6) puts bottom bar on stored right edge.
        yp2, _ = host.apply_film_finish(y_in, c_in, w, h, w, w, 1, frame=1, orientation=host.ORIENT_CW)
        self.assertEqual(yp2[w - 1], host.FRAME_Y)
        self.assertEqual(yp2[0], 120)


@unittest.skipUnless(Uc, 'requires Unicorn')
class NativeFilmFinishParityTests(unittest.TestCase):
    def test_c_kernel_byte_parity(self):
        from tools.build_film_finish import find_tool
        gcc = find_tool('arm-none-eabi-gcc')
        objcopy = find_tool('arm-none-eabi-objcopy')
        if not Path(gcc).is_file():
            self.skipTest('arm-none-eabi-gcc not available')

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            ld_p = td / 'm.ld'
            ld_p.write_text((ROOT / 'modules' / 'film_finish' / 'module.ld').read_text(encoding='utf-8'),
                            encoding='utf-8')
            elf_p = td / 'm.elf'
            bin_p = td / 'm.bin'
            flags = [
                '-mthumb', '-mcpu=cortex-a7', '-mfloat-abi=soft', '-O2', '-std=c11',
                '-DHOST_TEST', '-ffreestanding', '-fno-builtin', '-fPIE', '-fno-common',
                '-fno-jump-tables', '-ffunction-sections', '-nostdlib', '-nostartfiles',
                '-static', '-Wl,--no-dynamic-linker', f'-I{ROOT / "modules" / "film_finish"}',
            ]
            subprocess.run([gcc, *flags, f'-Wl,-T,{ld_p}', '-o', str(elf_p),
                            str(ROOT / 'modules' / 'film_finish' / 'film_finish.c'), '-lgcc'], check=True)
            subprocess.run([objcopy, '-O', 'binary', '-j', '.text', str(elf_p), str(bin_p)], check=True)
            code = bin_p.read_bytes()

            code_addr = 0x20000000
            data_addr = 0x21000000
            stack_top = 0x220FF000
            stop_addr = 0x200F0000

            cases = [
                (160, 120, 1, 2, 0, 0, host.ORIENT_LANDSCAPE, 0),  # vignette mid NV16
                (160, 120, 2, 3, 0, 0, host.ORIENT_LANDSCAPE, 0),  # vignette high NV12
                (160, 120, 1, 0, 1, 0, host.ORIENT_LANDSCAPE, 0),  # leak subtle
                (160, 120, 2, 0, 2, 0, host.ORIENT_CCW,       0),  # leak warm CCW NV12
                (160, 120, 1, 0, 3, 0, host.ORIENT_CW,        2),  # leak random top/bottom CW
                (160, 120, 1, 0, 3, 0, host.ORIENT_LANDSCAPE, 7),  # leak random bottom + alt center
                (160, 120, 2, 0, 0, 1, host.ORIENT_LANDSCAPE, 0),  # Bar landscape NV12
                (160, 120, 1, 0, 0, 2, host.ORIENT_CCW,       0),  # Polaroid CCW NV16
                (160, 120, 2, 2, 1, 2, host.ORIENT_CW,        0),  # Combined vig+leak+Polaroid CW
            ]
            for width, height, fmt, vig, leak, frame, ori, seed in cases:
                ysz = width * height
                csz = (width * ((height + 1) // 2)) if fmt == 2 else ysz
                y_in = bytes(((i * 37) & 255) for i in range(ysz))
                c_in = bytes((112 + ((i * 19) & 31)) for i in range(csz))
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
                uc.mem_map(data_addr, mem_sz, UC_PROT_ALL)
                uc.mem_map(0x22000000, 0x100000, UC_PROT_ALL)
                uc.mem_write(code_addr, code)
                uc.mem_write(yb, y_in)
                uc.mem_write(cb, c_in)
                uc.mem_write(info + 0x228, bytes([3]))
                uc.mem_write(info + 0x2615, bytes([ori]))
                uc.mem_write(ctx + 0x3A4, struct.pack('<I', info))
                desc_bytes = bytearray(28)
                desc_bytes[0] = fmt
                # Real Z30 stock JPEG encode descriptor layout (matches date_stamp.py & halation.c).
                struct.pack_into('<HH', desc_bytes, 2, width, width)
                struct.pack_into('<HH', desc_bytes, 10, width, height)
                struct.pack_into('<II', desc_bytes, 20, yb, cb)
                uc.mem_write(desc, bytes(desc_bytes))
                uc.mem_write(args, struct.pack('<I', desc))

                st_words = [0] * 80
                st_words[0] = (seed << 16) | 12
                st_words[74] = vig
                st_words[75] = leak
                st_words[76] = frame
                uc.mem_write(st, struct.pack(f'<{len(st_words)}I', *st_words))
                uc.mem_write(call, struct.pack('<6I', args, ctx, 0x100A619D, st, 0, 0))

                uc.reg_write(UC_ARM_REG_R0, call)
                uc.reg_write(UC_ARM_REG_SP, stack_top)
                uc.reg_write(UC_ARM_REG_LR, stop_addr | 1)
                uc.emu_start(code_addr | 1, stop_addr)
                self.assertEqual(uc.reg_read(UC_ARM_REG_R0), 1)
                cy = bytes(uc.mem_read(yb, ysz))
                cc = bytes(uc.mem_read(cb, csz))
                hy, hc = host.apply_film_finish(
                    y_in, c_in, width, height, width, width, fmt,
                    vignette=vig, leak=leak, frame=frame, orientation=ori, seed=seed,
                )
                self.assertEqual(cy, hy, f'Y mismatch {(width, height, fmt, vig, leak, frame, ori, seed)}')
                self.assertEqual(cc, hc, f'C mismatch {(width, height, fmt, vig, leak, frame, ori, seed)}')

    def test_date_stamp_centers_dark_ink_inside_white_bar(self):
        from z30_extensions.features.photo import date_stamp as ds
        from z30_extensions.host import date_stamp as ds_host
        from z30_extensions.assembly import assemble

        code_addr = 0x20000000
        table_addr = 0x20100000
        state_addr = 0x20200000
        get_addr = 0x20300000
        data_addr = 0x21000000
        stack_top = 0x220FF000
        stop_addr = 0x200F0000
        cam_frame_off = 304

        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(code_addr, 0x100000, UC_PROT_ALL)
        uc.mem_map(table_addr, 0x100000, UC_PROT_ALL)
        uc.mem_map(state_addr, 0x100000, UC_PROT_ALL)
        uc.mem_map(get_addr, 0x100000, UC_PROT_ALL)
        uc.mem_map(data_addr, 0x800000, UC_PROT_ALL)
        uc.mem_map(0x22000000, 0x100000, UC_PROT_ALL)

        # Tiny get() returning state_addr
        uc.mem_write(get_addr, assemble(f'movw r0,#{state_addr & 0xFFFF};movt r0,#{state_addr >> 16};bx lr;', get_addr, 32))
        uc.mem_write(table_addr, ds_host.font_table())
        core = ds.build_bus_core(code_addr, table_addr, get_addr, 0, cam_frame_off)
        uc.mem_write(code_addr, core)

        # Stub CACHE_INVALIDATE / CACHE_CLEAN calls inside date_stamp
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC
        mapped = set()
        for fn in (ds.CACHE_INVALIDATE, ds.CACHE_CLEAN):
            page = fn & ~0xFFF
            if page not in mapped:
                uc.mem_map(page, 0x1000, UC_PROT_ALL)
                mapped.add(page)
            uc.hook_add(UC_HOOK_CODE, lambda u, a, s, d: u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR)),
                        begin=fn, end=fn + 2)

        for frame_mode, ori in ((1, ds_host.ORIENT_LANDSCAPE), (2, ds_host.ORIENT_LANDSCAPE), (1, ds_host.ORIENT_CCW), (2, ds_host.ORIENT_CW)):
            w, h = 1600, 1200
            ysz = w * h
            y_in = bytes([host.FRAME_Y]) * ysz
            c_in = bytes([host.FRAME_CB]) * ysz
            yb = data_addr
            cb = yb + ysz + 0x1000
            info = cb + ysz + 0x1000
            ctx = info + 0x3000
            desc = ctx + 0x500
            args = desc + 0x40
            uc.mem_write(yb, y_in)
            uc.mem_write(cb, c_in)
            uc.mem_write(state_addr + 0, struct.pack('<III', 1, 0, 0 | ds_host.GLOW_FLAG))  # Y M D, orange+glow
            uc.mem_write(state_addr + cam_frame_off, struct.pack('<I', frame_mode))
            uc.mem_write(info + ds.ORIENTATION_OFFSET, bytes([ori]))
            uc.mem_write(info + ds.DATE_OFFSET, struct.pack('<HBBBBB', 2026, 12, 19, 14, 10, 0))
            uc.mem_write(ctx + ds.INFO_FIELD, struct.pack('<I', info))
            desc_b = bytearray(0x20)
            desc_b[0] = 1  # NV16
            struct.pack_into('<HH', desc_b, 2, w, w)
            struct.pack_into('<HH', desc_b, 4, w, h)
            struct.pack_into('<HH', desc_b, 0xA, w, h)
            struct.pack_into('<II', desc_b, 0x14, yb, cb)
            uc.mem_write(desc, bytes(desc_b))
            uc.mem_write(args, struct.pack('<I', desc))

            uc.reg_write(UC_ARM_REG_R0, args)
            from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R2
            uc.reg_write(UC_ARM_REG_R1, ctx)
            uc.reg_write(UC_ARM_REG_R2, ds.CALL_SITES[0] + 5)
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_LR, stop_addr | 1)
            uc.emu_start(code_addr | 1, stop_addr)

            out_y = bytes(uc.mem_read(yb, ysz))
            short = min(w, h)
            bot = (short // 11 if frame_mode == 1 else short // 9) & ~1
            # Assert dark ink (Y=44) exists CENTERED inside the white bottom bar, nowhere else!
            dark_xs = []
            dark_ys = []
            for y in range(h):
                row = out_y[y * w:(y + 1) * w]
                if ds.DARK_INK_Y in row:
                    dark_ys.append(y)
                    for x, val in enumerate(row):
                        if val == ds.DARK_INK_Y:
                            dark_xs.append(x)
            self.assertTrue(dark_xs, f'No dark ink stamped for mode={frame_mode} ori={ori}')
            avg_x = sum(dark_xs) / len(dark_xs)
            avg_y = sum(dark_ys) / len(dark_ys)
            if ori == ds_host.ORIENT_LANDSCAPE:
                self.assertAlmostEqual(avg_x, w / 2, delta=40)
                self.assertGreater(avg_y, h - bot)
                self.assertLess(avg_y, h)
            elif ori == ds_host.ORIENT_CCW:
                self.assertLess(avg_x, bot)
                self.assertAlmostEqual(avg_y, h / 2, delta=40)
            else:
                self.assertGreater(avg_x, w - bot)
                self.assertAlmostEqual(avg_y, h / 2, delta=40)


if __name__ == '__main__':
    unittest.main()
