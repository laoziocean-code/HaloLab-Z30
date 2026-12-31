# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
"""Offline Unicorn tests for the MF07 non-CPU lens focus-green hook (0x1039CB18)."""

import struct
import unittest

try:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_SP
    HAS_UNICORN = True
except ImportError:
    HAS_UNICORN = False

from z30_extensions.assembly import assemble
from z30_extensions.features.photo import mf_focus_green as fg, mf_rangefinder as mf


def _stub_return(addr, code):
    return assemble(code, addr, 64)


@unittest.skipUnless(HAS_UNICORN, 'unicorn not installed')
class TestMfFocusGreenHook(unittest.TestCase):
    def _run_case(
        self,
        *,
        enabled=1,
        focus_mode=0,
        orig_style=1,
        box_kind=1,
        af_mode=26,
        frame_type=0,
        info_flag=0,
        playback=0,
        menu=0,
        ui_phase=1,
        status=mf.CONFIRMED,
        now_ms=1000,
        sample_ms=950,
        sample_xy=(10 | (5 << 16)),
        point_xy=(10 | (5 << 16)),
    ):
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        code_base = 0x20000000
        data_base = 0xC1800000
        tail_base = 0x1039D000
        stack_top = 0x30001000
        uc.mem_map(code_base, 0x10000)
        uc.mem_map(data_base, 0x01000000)
        uc.mem_map(tail_base, 0x1000)
        uc.mem_map(0x30000000, 0x4000)

        state_addr = code_base + 0x4000
        frame_addr = code_base + 0x4100
        get_state_fn = code_base + 0x1000
        read_fn = code_base + 0x1100
        hook_fn = code_base + 0x1200

        # State: enabled flag at +0.
        uc.mem_write(state_addr, struct.pack('<I', enabled))
        # Frame struct: [10] = orig_style, [11] = box_kind.
        frame = bytearray(32)
        frame[10] = orig_style
        frame[11] = box_kind
        uc.mem_write(frame_addr, bytes(frame))

        # Stock global flags.
        info = bytearray(0x60)
        info[2] = frame_type
        info[9] = af_mode
        struct.pack_into('<I', info, 0x54, info_flag)
        uc.mem_write(fg.FRAME_INFO, bytes(info))
        uc.mem_write(fg.FOCUS_MODE, bytes([focus_mode]))
        uc.mem_write(fg.PLAYBACK_FLAG, struct.pack('<H', playback))
        uc.mem_write(fg.MENU_FLAG, bytes([menu]))
        uc.mem_write(fg.UI_PHASE, bytes([ui_phase]))
        uc.mem_write(fg.CLOCK, struct.pack('<I', now_ms))
        uc.mem_write(fg.POINT_XY, struct.pack('<HH', point_xy & 0xFFFF, point_xy >> 16))

        # get_state_fn returns state_addr.
        uc.mem_write(get_state_fn, _stub_return(get_state_fn, f'ldr r0,={state_addr};bx lr;'))
        # read_fn writes struct mf_sample to *r0 and returns status.
        sample_bytes = struct.pack('<6I', 1, sample_ms, sample_xy, 0, 0, status)
        sample_addr = code_base + 0x4200
        uc.mem_write(sample_addr, sample_bytes)
        uc.mem_write(
            read_fn,
            _stub_return(
                read_fn,
                f'ldr r1,={sample_addr};movs r2,#0;'
                'cp:ldr r3,[r1,r2];str r3,[r0,r2];adds r2,#4;cmp r2,#24;blo cp;'
                f'movs r0,#{status};bx lr;',
            ),
        )

        # Hook code.
        hook_bin = assemble(fg.build_hook_asm(read_fn, get_state_fn), hook_fn, fg.HOOK_BYTES)
        uc.mem_write(hook_fn, hook_bin)

        # Tail sentinel: bx lr (so emu stops at end_addr).
        tail_addr = fg.TAIL & ~1
        end_addr = 0x30003000
        uc.mem_write(tail_addr, b'\x00\xbf')  # nop

        # Pre-push caller saved frame {r4-r12, lr} (10 words).
        sp = stack_top - 40
        uc.mem_write(sp, struct.pack('<10I', 4, 5, 6, 7, 8, 9, 10, 11, 12, end_addr | 1))
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_R0, frame_addr)
        uc.reg_write(UC_ARM_REG_LR, end_addr | 1)

        uc.emu_start(hook_fn | 1, tail_addr, timeout=1_000_000)

        out_style = uc.mem_read(frame_addr + 10, 1)[0]
        tail_r0 = uc.reg_read(UC_ARM_REG_R0)
        restored_r4 = uc.reg_read(UC_ARM_REG_R4)
        final_sp = uc.reg_read(UC_ARM_REG_SP)
        self.assertEqual(restored_r4, 4)
        self.assertEqual(final_sp, stack_top)
        return out_style, tail_r0

    def test_confirmed_mf_turns_green_and_preserves_tail_r0(self):
        style, tail_r0 = self._run_case(enabled=1, focus_mode=0, orig_style=1, status=mf.CONFIRMED)
        self.assertEqual(style, 2)
        self.assertEqual(tail_r0, 1)

    def test_disabled_switch_leaves_style_untouched(self):
        style, tail_r0 = self._run_case(enabled=0, focus_mode=0, orig_style=1, status=mf.CONFIRMED)
        self.assertEqual(style, 1)
        self.assertEqual(tail_r0, 1)

    def test_autofocus_mode_leaves_style_untouched(self):
        style, tail_r0 = self._run_case(enabled=1, focus_mode=2, orig_style=1, status=mf.CONFIRMED)
        self.assertEqual(style, 1)
        self.assertEqual(tail_r0, 1)

    def test_stale_sample_leaves_style_untouched(self):
        style, _ = self._run_case(enabled=1, now_ms=1000, sample_ms=800, status=mf.CONFIRMED)
        self.assertEqual(style, 1)

    def test_mismatched_point_xy_leaves_style_untouched(self):
        style, _ = self._run_case(enabled=1, sample_xy=(10 | (5 << 16)), point_xy=(11 | (5 << 16)), status=mf.CONFIRMED)
        self.assertEqual(style, 1)

    def test_weak_status_leaves_style_untouched(self):
        style, _ = self._run_case(enabled=1, status=mf.WEAK)
        self.assertEqual(style, 1)


if __name__ == '__main__':
    unittest.main()
