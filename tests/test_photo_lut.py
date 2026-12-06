"""Unicorn instruction-level tests for Photo LUT 4-step strength & MIPU live-view blending."""
import random
import struct
import sys
import unittest
from pathlib import Path

from z30_extensions.assembly import assemble
from z30_extensions.features.photo import photo_lut as pl, photo_lut_ui as plut_ui
from z30_extensions.host import photo_lut as hl

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'Z_30_0120.bin'

try:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_CPSR,
        UC_ARM_REG_LR,
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_R1,
        UC_ARM_REG_R2,
        UC_ARM_REG_R3,
        UC_ARM_REG_R4,
        UC_ARM_REG_R5,
        UC_ARM_REG_R6,
        UC_ARM_REG_R7,
        UC_ARM_REG_R8,
        UC_ARM_REG_R9,
        UC_ARM_REG_R10,
        UC_ARM_REG_R11,
        UC_ARM_REG_SP,
    )
except ImportError:  # pragma: no cover
    Uc = None

CORE = 0x20000000
HDR_BUF = 0x20010000
MIPU_BUF = 0x20011000
MIPU_RAW = 0x20012000
CACHE = 0x20013000
STATE = 0x20016000
OFF_STR = 0x20017000
EMPTY_STR = 0x20017020
FONT = 0x20018000
HUD_STATE = 0x2001A000
STOCK_SNAP = 0x2001B000
BITMAP = 0x2001E000
PALETTE = 0x20022000
BANKS = 0x20022100
POPUP_STATE = 0x20022200
GET_FN, ENSURE_FN, PLUT_GET_FN = 0x20030000, 0x20030100, 0x20030200
STOP = 0x20038000
STACK = 0x2003F000

Y_BASE = 0x70000000
C_BASE = 0x74000000
POOL_BUF = 0x8A600000
POOL_WRAPPER = 0x50030000
DESCRIPTOR = 0x50000000
ARGS = 0x50000100
CTX = 0x50000200
INFO = 0x50010000


def _make_reduced_table(shift):
    """Build a compact deterministic YUV lookup table for shift in (0, 1, 2)."""
    import numpy as np
    c_steps = 256 >> shift
    cr = (np.arange(c_steps, dtype=np.uint32)[:, None, None] << shift)
    cb = (np.arange(c_steps, dtype=np.uint32)[None, :, None] << shift)
    y = np.arange(256, dtype=np.uint32)[None, None, :]
    oy = np.clip((y * 220) // 255 + 18, 0, 255)
    ocb = np.clip(cb.astype(np.int32) - 14 + ((y.astype(np.int32) - 128) >> 4), 0, 255).astype(np.uint32)
    ocr = np.clip(cr.astype(np.int32) + 16 - ((y.astype(np.int32) - 128) >> 4), 0, 255).astype(np.uint32)
    arr = (oy | (ocb << 8) | (ocr << 16)).reshape(-1)
    return arr, arr.tobytes()


class HostStrengthTests(unittest.TestCase):
    def test_blend_channel_and_mipu_blob_identity(self):
        self.assertEqual(hl.blend_channel(100, 200, 0), 200)
        self.assertEqual(hl.blend_channel(100, 200, 1), 175)
        self.assertEqual(hl.blend_channel(100, 200, 2), 150)
        self.assertEqual(hl.blend_channel(100, 200, 3), 125)

        mp01 = hl.pack_mipu_block(dict(
            flags=hl.MIPU_FLAG_VALID | hl.MIPU_FLAG_BW,
            cmat=[1024, 0, 0, 0, 1024, 0, 0, 0, 1024],
            tone_r=[i * 256 for i in range(17)],
            tone_g=[i * 256 for i in range(17)],
            tone_b=[i * 256 for i in range(17)],
            y2c=[0, 0, 0, 0, 0],
        ))
        raw = mp01 + (b'\0' * hl.HSL_BLOCK_BYTES)
        # 100% keeps BW flag and y2c=0
        b0 = hl.blend_mipu_blob(raw, 0)
        self.assertEqual(b0, raw)
        # 50% clears BW flag and blends y2c halfway to 1024 -> 512
        b2 = hl.blend_mipu_blob(raw, 2)
        flags2 = struct.unpack_from('<I', b2, 4)[0]
        self.assertFalse(flags2 & hl.MIPU_FLAG_BW)
        self.assertEqual(struct.unpack_from('<5H', b2, 130), (512, 512, 512, 512, 512))


@unittest.skipUnless(Uc, 'needs unicorn')
class UnicornStrengthTests(unittest.TestCase):
    def _make_vm(self):
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        # Cortex-A15 with VFP/NEON off or standard ARMv7-A
        uc.mem_map(0x10000000, 0x01000000)
        uc.mem_map(0x20000000, 0x00080000)
        uc.mem_map(0x20146000, 0x1000)
        uc.mem_map(0x50000000, 0x00100000)
        uc.mem_map(0xC1800000, 0x00100000)
        uc.mem_map(Y_BASE, 0x200000)
        uc.mem_map(C_BASE, 0x200000)

        core = pl.build_core(
            CORE, GET_FN, 0, BITMAP, PALETTE, BANKS, MIPU_BUF,
            CACHE, HDR_BUF, OFF_STR, EMPTY_STR, FONT, HUD_STATE,
            ENSURE_FN, PLUT_GET_FN, is_card=True, stock_snap=STOCK_SNAP,
            popup_state=POPUP_STATE, mipu_raw_buf=MIPU_RAW,
        )
        uc.mem_write(CORE, core)
        uc.mem_write(OFF_STR, b'OFF\0')
        uc.mem_write(EMPTY_STR, b'(Empty)\0')
        uc.mem_write(pl.LCD_OVERLAY_EN, struct.pack('<I', 0))

        calls = []
        par_attr = 0x000
        ats_va = 0

        # Scan core for CP15 instructions (plut_check_pages)
        cp15_sites = {}
        for off in range(0, len(core) - 3, 2):
            first, second = struct.unpack_from('<2H', core, off)
            if (first & 0xFF10 == 0xEE10 or first & 0xFF10 == 0xEE00) and (second >> 8) & 15 == 15 and second & 0x10:
                cp15_sites[CORE + off] = (first & 0xFFFF, second)

        def ret(val):
            uc.reg_write(UC_ARM_REG_R0, val & 0xFFFFFFFF)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        def hook(u, addr, size, _):
            nonlocal ats_va
            if addr == STOP:
                u.emu_stop()
            elif addr in (GET_FN, ENSURE_FN, PLUT_GET_FN):
                ret(STATE)
            elif addr == pl.POOL_INACTIVE:
                ret(0)
            elif addr in (pl.CACHE_CLEAN_INVALIDATE, pl.CACHE_CLEAN, pl.RTOS_SLEEP):
                ret(0)
            elif addr == pl.PROP_GET:
                calls.append(('prop_get', u.reg_read(UC_ARM_REG_R0)))
                ret(1)
            elif addr == pl.PROP_SET:
                calls.append(('prop_set', u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)))
                ret(0)
            elif addr in cp15_sites:
                first, second = cp15_sites[addr]
                load = bool(first & 0x10)
                crn, opc1 = first & 15, (first >> 5) & 7
                rt, crm, opc2 = second >> 12, second & 15, (second >> 5) & 7
                key = (opc1, crn, crm, opc2)
                if load:
                    if key == (0, 1, 0, 0):
                        val = 0x00C5187D
                    elif key == (0, 2, 0, 2):
                        val = 0
                    elif key == (0, 7, 4, 0):
                        val = (ats_va & 0xFFFFF000) | par_attr
                    else:
                        raise AssertionError(f'unexpected CP15 read {key}')
                    u.reg_write(UC_ARM_REG_R0 + rt, val)
                else:
                    ats_va = u.reg_read(UC_ARM_REG_R0 + rt)
                u.reg_write(UC_ARM_REG_PC, (addr + 4) | 1)

        uc.hook_add(UC_HOOK_CODE, hook)
        return uc, calls

    def _call(self, uc, addr, *args):
        uc.reg_write(UC_ARM_REG_CPSR, 0x33)  # Supervisor Thumb mode (matches stock kernel!)
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            uc.reg_write(reg, val & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_SP, STACK)
        uc.reg_write(UC_ARM_REG_LR, STOP | 1)
        uc.emu_start(addr | 1, STOP, count=5_000_000)
        self.assertEqual((uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_SP)), (STOP, STACK))
        return uc.reg_read(UC_ARM_REG_R0)

    def test_mipu_blend_parity_and_apply_strength(self):
        uc, calls = self._make_vm()
        mp01 = hl.pack_mipu_block(dict(
            flags=hl.MIPU_FLAG_VALID,
            cmat=[1200, -120, -56, -80, 1140, -36, 40, -180, 1164],
            tone_r=[min(4096, int(round((i / 16) ** 0.85 * 4096))) for i in range(17)],
            tone_g=[min(4096, int(round((i / 16) ** 1.05 * 4096))) for i in range(17)],
            tone_b=[min(4096, int(round((i / 16) ** 1.2 * 4096))) for i in range(17)],
            y2c=[800, 960, 1400, 1200, 900],
        ))
        hs01 = hl.pack_hs01_block(dict(
            flags=hl.HSL_FLAG_VALID,
            sectors=[(320 - k * 3, -40 + k * 2, 24 - k, -16 + k) for k in range(hl.HSL_SECTORS)],
        ))
        raw_color = mp01 + hs01
        uc.mem_write(MIPU_RAW, raw_color)

        for s_idx in (0, 1, 2, 3):
            self._call(uc, CORE + pl.ENTRY_BLEND, s_idx)
            got = bytes(uc.mem_read(MIPU_BUF, hl.MIPU_TOTAL_BYTES))
            want = hl.blend_mipu_blob(raw_color, s_idx)
            self.assertEqual(got, want, f'MIPU blend mismatch for strength_idx={s_idx}')

        # B&W LUT: <100% clears MIPU_FLAG_BW and blends y2c towards 1024
        mp01_bw = hl.pack_mipu_block(dict(
            flags=hl.MIPU_FLAG_VALID | hl.MIPU_FLAG_BW,
            cmat=[1024, 0, 0, 0, 1024, 0, 0, 0, 1024],
            tone_r=[i * 256 for i in range(17)],
            tone_g=[i * 256 for i in range(17)],
            tone_b=[i * 256 for i in range(17)],
            y2c=[0, 0, 0, 0, 0],
        ))
        raw_bw = mp01_bw + (b'\0' * hl.HSL_BLOCK_BYTES)
        uc.mem_write(MIPU_RAW, raw_bw)
        self._call(uc, CORE + pl.ENTRY_BLEND, 2)
        self.assertEqual(bytes(uc.mem_read(MIPU_BUF, hl.MIPU_TOTAL_BYTES)), hl.blend_mipu_blob(raw_bw, 2))

        # ENTRY_STRENGTH refreshes live view when slot != 0, skips when slot == 0
        uc.mem_write(MIPU_RAW, raw_color)
        uc.mem_write(STATE, bytes(plut_ui.STATE_BYTES))
        uc.mem_write(STATE + pl.ST_SLOT, struct.pack('<I', 0))
        uc.mem_write(STATE + pl.ST_STRENGTH, struct.pack('<I', 2))
        calls.clear()
        self.assertEqual(self._call(uc, CORE + pl.ENTRY_STRENGTH, STATE), 0)
        self.assertEqual(calls, [])

        uc.mem_write(STATE + pl.ST_SLOT, struct.pack('<I', 1))
        uc.mem_write(STOCK_SNAP + pl.SNAP_GEN, struct.pack('<I', 5))
        self.assertEqual(self._call(uc, CORE + pl.ENTRY_STRENGTH, STATE), 1)
        self.assertEqual(bytes(uc.mem_read(MIPU_BUF, hl.MIPU_TOTAL_BYTES)), hl.blend_mipu_blob(raw_color, 2))
        self.assertEqual(struct.unpack('<I', bytes(uc.mem_read(STOCK_SNAP + pl.SNAP_GEN, 4)))[0], 6)
        self.assertIn(('prop_set', pl.PICTURE_CONTROL_KEY, 2), calls)
        self.assertIn(('prop_set', pl.PICTURE_CONTROL_KEY, 1), calls)

    def test_yf4_strength_pixel_parity_nv16_and_nv12(self):
        uc, _ = self._make_vm()
        # Map 64 MiB pool buffer once and test shift=0, 1, 2 across all 4 strengths
        uc.mem_map(POOL_BUF, hl.YF4_PAYLOAD_BYTES)
        rng = random.Random(20261206)

        for shift in (0, 1, 2):
            arr, raw_bytes = _make_reduced_table(shift)
            uc.mem_write(POOL_BUF, raw_bytes)

            def make_lookup(s, table_arr):
                def fn(key):
                    y = key & 0xFF
                    cb = (key >> (8 + s)) & ((1 << (8 - s)) - 1)
                    cr = (key >> (16 + s)) & ((1 << (8 - s)) - 1)
                    return int(table_arr[(cr << (16 - s)) | (cb << 8) | y])
                return fn

            lookup = make_lookup(shift, arr)
            for fmt in (1, 2):
                w, h, sy, sc = (38, 14, 44, 44) if fmt == 1 else (38, 16, 44, 44)
                c_rows = h if fmt == 1 else h // 2
                y_in = bytes(rng.randrange(256) for _ in range(sy * h))
                c_in = bytes(rng.randrange(256) for _ in range(sc * c_rows))

                for strength_idx in (0, 1, 2, 3):
                    uc.mem_write(Y_BASE, y_in)
                    uc.mem_write(C_BASE, c_in)
                    desc = bytearray(0x20)
                    desc[0] = fmt
                    struct.pack_into('<3H', desc, 2, sy, sc, sc)
                    struct.pack_into('<2H', desc, 0xA, w, h)
                    struct.pack_into('<2I', desc, 0x14, Y_BASE, C_BASE)
                    uc.mem_write(DESCRIPTOR, bytes(desc))
                    uc.mem_write(ARGS, struct.pack('<I', DESCRIPTOR))
                    uc.mem_write(CTX + 0x3A4, struct.pack('<I', INFO))
                    uc.mem_write(INFO + 0x228, bytes((3,)))  # KIND_JPEG

                    uc.mem_write(STATE, bytes(plut_ui.STATE_BYTES))
                    uc.mem_write(STATE + pl.ST_SLOT, struct.pack('<I', 1))
                    uc.mem_write(STATE + pl.ST_LOADED_SLOT, struct.pack('<I', 1))
                    uc.mem_write(STATE + pl.ST_TABLE, struct.pack('<I', POOL_BUF))
                    uc.mem_write(STATE + pl.ST_WRAPPER, struct.pack('<I', POOL_WRAPPER))
                    uc.mem_write(STATE + pl.ST_SHIFT, struct.pack('<I', shift))
                    uc.mem_write(STATE + pl.ST_STRENGTH, struct.pack('<I', strength_idx))

                    self._call(uc, CORE + pl.ENTRY_HOOK, ARGS, CTX, pl.SITE_MAIN)
                    got_y = bytes(uc.mem_read(Y_BASE, sy * h))
                    got_c = bytes(uc.mem_read(C_BASE, sc * c_rows))

                    want_y, want_c = bytearray(y_in), bytearray(c_in)
                    hl.apply_yf4_plane(want_y, want_c, w, h, sy, sc, fmt, lookup, strength_idx=strength_idx)
                    self.assertEqual(got_y, bytes(want_y), f'Y mismatch shift={shift} fmt={fmt} s={strength_idx}')
                    self.assertEqual(got_c, bytes(want_c), f'C mismatch shift={shift} fmt={fmt} s={strength_idx}')
                    self.assertEqual(struct.unpack('<I', bytes(uc.mem_read(STATE + pl.ST_CODE, 4)))[0], pl.R_OK)


if __name__ == '__main__':
    unittest.main()
