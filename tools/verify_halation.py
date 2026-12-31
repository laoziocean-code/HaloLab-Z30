# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 HaloLab Z30 contributors
"""Execute the halation gate, hook, C payload, 4-stage pipeline, and WL-GLOW.CFG under Unicorn."""
import argparse
import json
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tools')]

Y_BASE, C_BASE, POOL_BUF = 0x70000000, 0x74000000, 0x8A600000
DESCRIPTOR, ARGS, CTX, INFO, FAKE_STATE = 0x50000000, 0x50000100, 0x50000200, 0x50010000, 0x50020000
POOL_WRAPPER, POOL_DESC = 0x50030000, 0x50030040
MS_CLOCK = 0xC18EB098
CLOCK = 0x0012D687
FLUSH, CLEAN = 0x10204B7C, 0x10204B0C
KIND_OFFSET = 0x228
UNCACHED, CACHED, DEVICE = 0x000, 0x05 << 4 | 1 << 2, 0x03 << 4
SITE_MAIN, SITE_SECOND, PREVIEW_A = 0x100A6198, 0x100A6304, 0x100A6540


def make_highlight_planes(stride_y: int, stride_c: int, height: int, image_format: int) -> tuple[bytes, bytes]:
    y_rows = []
    for r in range(height):
        row = bytearray(((r * 7 + c * 5) % 160) for c in range(stride_y))
        if height // 4 <= r < min(height, height // 4 + 20):
            for c in range(stride_y // 3, min(stride_y, stride_y // 3 + 20)):
                row[c] = 255 if r < height // 4 + 12 else 225
        y_rows.append(bytes(row))
    c_rows_count = (height + 1) // 2 if image_format == 2 else height
    c_rows = [bytes(128 if (c & 1) == 0 else 128 for c in range(stride_c)) for _ in range(c_rows_count)]
    return b''.join(y_rows), b''.join(c_rows)


class Frame:
    def __init__(self, stock, image, report):
        from native_runtime import Context
        from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1
        from z30_extensions.features.photo import date_stamp

        self.date_stamp = date_stamp
        self.report = report
        self.hal = report['features']['halation']
        self.control = report['features']['halation_control']
        self.lut_info = report['features'].get('photo_lut')
        self.lut_control = report['features'].get('photo_lut_control')
        self.grain_control = report['features'].get('film_grain_control')
        self.stamp_control = report['features'].get('date_stamp_control')
        self.context = Context(stock, image)
        self.u = u = self.context.u
        u.mem_map(Y_BASE, 0x2000000)
        u.mem_map(C_BASE, 0x2000000)
        if self.lut_info:
            from z30_extensions.features.photo import photo_lut
            u.mem_map(POOL_BUF, 0x400000)
            u.mem_map(0x20146000, 0x1000)
            u.mem_write(photo_lut.LCD_OVERLAY_EN, struct.pack('<I', 0))
            u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: leave(0),
                       begin=photo_lut.RTOS_SLEEP, end=photo_lut.RTOS_SLEEP)
        get = int(report['features']['menu_framework']['functions']['get'], 16)
        ensure = int(report['features']['menu_framework']['functions']['ensure'], 16)
        self.state = FAKE_STATE
        self.cache, self.writes = [], []
        self.par_attributes = UNCACHED
        self.par_override = {}
        self.ats = None
        self.payload = int(self.hal['payload'], 16) & ~1
        self.payload_end = self.payload + self.hal['payload_bytes']

        def leave(value):
            u.reg_write(UC_ARM_REG_R0, value)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: leave(self.state), begin=get & ~1, end=get & ~1)
        u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: leave(self.state), begin=ensure & ~1, end=ensure & ~1)
        for address in {FLUSH, CLEAN, date_stamp.CACHE_INVALIDATE, date_stamp.CACHE_CLEAN}:
            u.hook_add(UC_HOOK_CODE,
                       lambda uc, a, s, d: (self.cache.append((a, u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1))), leave(0)),
                       begin=address, end=address)
        u.hook_add(UC_HOOK_MEM_WRITE, lambda uc, ac, a, s, v, d: self.writes.append((a, s)),
                   begin=Y_BASE, end=C_BASE + 0x2000000)
        self._coprocessor_hooks()

    def _coprocessor_hooks(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0
        u = self.u
        sites = {}
        regions = [(self.payload, self.payload_end)]
        if self.lut_info:
            core_addr = int(self.lut_info['hook'], 16) & ~1
            regions.append((core_addr, core_addr + self.lut_info['core_bytes']))
        for feat in ('film_grain',):
            if feat in self.report['features']:
                p = int(self.report['features'][feat]['payload'], 16) & ~1
                regions.append((p, p + self.report['features'][feat]['payload_bytes']))
        for start, end in regions:
            code = bytes(u.mem_read(start, end - start))
            for offset in range(0, len(code) - 3, 2):
                first, second = struct.unpack_from('<2H', code, offset)
                if (first & 0xFF10 == 0xEE10 or first & 0xFF10 == 0xEE00) and (second >> 8) & 15 == 15 and second & 0x10:
                    sites[start + offset] = (first & 0xFFFF, second)
        assert sites

        def emulate(unicorn, address, size, data):
            first, second = sites[address]
            load = bool(first & 0x10)
            crn, opc1 = first & 15, (first >> 5) & 7
            rt, crm, opc2 = second >> 12, second & 15, (second >> 5) & 7
            key = (opc1, crn, crm, opc2)
            if load:
                if key == (0, 1, 0, 0):
                    value = 0x00C5187D
                elif key == (0, 2, 0, 2):
                    value = 0
                elif key == (0, 7, 4, 0):
                    va = self.ats
                    value = self.par_override.get(va, (va & 0xFFFFF000) | self.par_attributes)
                else:
                    raise AssertionError(f'unexpected CP15 read {key} at {address:#x}')
                u.reg_write(UC_ARM_REG_R0 + rt, value)
            else:
                if key != (0, 7, 8, 1):
                    raise AssertionError(f'unexpected CP15 write {key} at {address:#x}')
                self.ats = u.reg_read(UC_ARM_REG_R0 + rt)
            u.reg_write(UC_ARM_REG_PC, (address + 4) | 1)

        for address in sites:
            u.hook_add(UC_HOOK_CODE, emulate, begin=address, end=address)

    def setup(self, width, height, stride_y, stride_c, image_format, strength_code, kind,
              yf4_table=None, grain_style=0, stamp_mode=0, yb=Y_BASE, cb=C_BASE):
        from z30_extensions.features.photo import halation_ui as hal_ui, photo_lut as plut, photo_lut_ui as plut_ui
        u = self.u
        self.width, self.height = width, height
        self.stride_y, self.stride_c = stride_y, stride_c
        self.image_format = image_format
        self.yb_addr, self.cb_addr = yb, cb
        self.y_before, self.c_before = make_highlight_planes(stride_y, stride_c, height, image_format)
        u.mem_write(yb, self.y_before)
        u.mem_write(cb, self.c_before)

        descriptor = bytearray(0x20)
        descriptor[0] = image_format
        struct.pack_into('<3H', descriptor, 2, stride_y, stride_c, stride_c)
        struct.pack_into('<2H', descriptor, 0xA, width, height)
        struct.pack_into('<2I', descriptor, 0x14, yb, cb)
        u.mem_write(DESCRIPTOR, bytes(descriptor))
        u.mem_write(ARGS, struct.pack('<I', DESCRIPTOR))
        u.mem_write(CTX + self.date_stamp.INFO_FIELD, struct.pack('<I', INFO))
        u.mem_write(INFO + KIND_OFFSET, bytes((kind,)))
        u.mem_write(INFO + self.date_stamp.DATE_OFFSET, struct.pack('<H5B', 2026, 12, 3, 23, 20, 0))

        u.mem_write(FAKE_STATE + self.control['state_offset'], bytes(hal_ui.STATE_BYTES))
        u.mem_write(FAKE_STATE + self.control['state_offset'] + hal_ui.STRENGTH_FIELD,
                    struct.pack('<I', strength_code))
        if self.lut_control:
            base = FAKE_STATE + self.lut_control['state_offset']
            u.mem_write(base, bytes(plut_ui.STATE_BYTES))
            if yf4_table is not None:
                u.mem_write(base + plut.ST_SLOT, struct.pack('<I', 1))
                u.mem_write(base + plut.ST_LOADED_SLOT, struct.pack('<I', 1))
                u.mem_write(base + plut.ST_TABLE, struct.pack('<I', POOL_BUF))
                u.mem_write(base + plut.ST_WRAPPER, struct.pack('<I', POOL_WRAPPER))
                u.mem_write(base + plut.ST_SHIFT, struct.pack('<I', 2))
                u.mem_write(POOL_BUF, yf4_table)
        if self.grain_control:
            u.mem_write(FAKE_STATE + self.grain_control['state_offset'], struct.pack('<I', grain_style))
            u.mem_write(FAKE_STATE + self.grain_control['strength_offset'], struct.pack('<I', 0))
        if self.stamp_control:
            u.mem_write(FAKE_STATE + self.stamp_control['state_offset'], struct.pack('<I', stamp_mode))
            u.mem_write(FAKE_STATE + self.stamp_control['color_offset'], struct.pack('<I', 0))
        u.mem_write(MS_CLOCK, struct.pack('<I', CLOCK))
        self.par_attributes, self.par_override = UNCACHED, {}

    def run(self, site):
        from native_runtime import STACK
        from unicorn.arm_const import (
            UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
            UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8,
            UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_SP,
        )
        u = self.u
        lr = site + 5
        saved = {
            UC_ARM_REG_R7: 0x77770007, UC_ARM_REG_R8: 0x77770008, UC_ARM_REG_R9: 0x77770009,
            UC_ARM_REG_R10: 0x7777000A, UC_ARM_REG_R11: 0x7777000B, UC_ARM_REG_R4: CTX,
        }
        for reg, val in saved.items():
            u.reg_write(reg, val)
        top = STACK + 0xF0000
        u.reg_write(UC_ARM_REG_SP, top)
        u.reg_write(UC_ARM_REG_R0, ARGS)
        u.reg_write(UC_ARM_REG_LR, lr)
        self.cache.clear()
        self.writes.clear()
        resume = self.date_stamp.RESUME
        masked = u.reg_read(UC_ARM_REG_CPSR) & 0x80
        start = time.time()
        u.emu_start(self.date_stamp.ENCODE_GATEWAY | 1, resume, timeout=0, count=2_000_000_000)
        self.seconds = time.time() - start
        assert u.reg_read(UC_ARM_REG_PC) == resume
        assert u.reg_read(UC_ARM_REG_SP) == top - 24
        assert u.reg_read(UC_ARM_REG_R0) == ARGS and u.reg_read(UC_ARM_REG_R5) == ARGS
        assert u.reg_read(UC_ARM_REG_R6) == 1 and u.reg_read(UC_ARM_REG_R1) == 0
        for reg, val in saved.items():
            assert u.reg_read(reg) == val
        assert u.reg_read(UC_ARM_REG_CPSR) & 0x80 == masked

    def planes(self):
        c_rows = (self.height + 1) // 2 if self.image_format == 2 else self.height
        return (
            bytes(self.u.mem_read(self.yb_addr, self.stride_y * self.height)),
            bytes(self.u.mem_read(self.cb_addr, self.stride_c * c_rows)),
        )

    def state_words(self):
        return struct.unpack('<10I', bytes(self.u.mem_read(FAKE_STATE + self.control['state_offset'], 40)))


def check_pixels(frame):
    from z30_extensions.host import halation as host
    cases = []
    configs = [
        (64, 48, 64, 64, 1, 1, SITE_MAIN, 3),
        (97, 65, 100, 100, 1, 2, SITE_MAIN, 0),
        (64, 48, 64, 64, 2, 3, SITE_MAIN, 3),
        (97, 65, 100, 100, 2, 2, SITE_MAIN, 3),
    ]
    for w, h, sy, sc, fmt, scode, site, kind in configs:
        frame.setup(w, h, sy, sc, fmt, strength_code=scode, kind=kind)
        frame.run(site)
        got_y, got_c = frame.planes()
        want_y, want_c = host.apply_frame_int(frame.y_before, frame.c_before, w, h, sy, sc,
                                              image_format=fmt, strength_code=scode)
        assert got_y == want_y, f'Y mismatch for {(w, h, sy, sc, fmt, scode)}'
        assert got_c == want_c, f'C mismatch for {(w, h, sy, sc, fmt, scode)}'
        assert (got_y, got_c) != (frame.y_before, frame.c_before)
        assert not frame.cache
        cases.append(dict(width=w, height=h, fmt=fmt, strength=scode))

    # Cacheable plane verification (row-by-row <= 0x45000)
    frame.setup(64, 48, 64, 64, 2, strength_code=2, kind=3)
    frame.par_attributes = CACHED
    frame.run(SITE_MAIN)
    got_y, got_c = frame.planes()
    want_y, want_c = host.apply_frame_int(frame.y_before, frame.c_before, 64, 48, 64, 64,
                                          image_format=2, strength_code=2)
    assert got_y == want_y and got_c == want_c
    assert len(frame.cache) > 0
    assert all(length <= 0x45000 for _, _, length in frame.cache)
    cases.append(dict(cacheable_420=True, cache_calls=len(frame.cache)))
    return cases


def check_passthrough(frame):
    from unicorn.arm_const import UC_ARM_REG_CPSR
    cases = []

    def untouched(name, site=SITE_MAIN, strength=2, kind=3, before=None, fmt=1, code=None):
        frame.state = FAKE_STATE
        frame.setup(64, 48, 64, 64, fmt, strength_code=strength, kind=kind)
        if before:
            before()
        frame.run(site)
        got_y, got_c = frame.planes()
        assert not frame.writes and not frame.cache, name
        assert got_y == frame.y_before and got_c == frame.c_before, name
        if code is not None:
            assert frame.state_words()[2] == code, (name, frame.state_words()[2])
        cases.append(dict(passthrough=name))

    untouched('OFF', strength=0)
    untouched('strength out of range', strength=4)
    untouched('RAW only main', kind=1)
    untouched('NEF preview', site=SITE_SECOND, kind=0)
    untouched('preview A', site=PREVIEW_A, kind=3)

    def clear_state():
        frame.state = 0
    untouched('framework uninit', before=clear_state)
    frame.state = FAKE_STATE
    untouched('bad format', fmt=3, code=3)
    untouched('page fault', before=lambda: setattr(frame, 'par_override', {Y_BASE: 1}), code=5)
    untouched('device memory', before=lambda: setattr(frame, 'par_attributes', DEVICE), code=6)

    def user_mode():
        cpsr = frame.u.reg_read(UC_ARM_REG_CPSR)
        frame.u.reg_write(UC_ARM_REG_CPSR, (cpsr & ~31) | 0x10)
    try:
        untouched('user mode', before=user_mode, code=4)
    finally:
        cpsr = frame.u.reg_read(UC_ARM_REG_CPSR)
        frame.u.reg_write(UC_ARM_REG_CPSR, (cpsr & ~31) | 0x13)
    return cases


def _make_shift2_yf4_table():
    import numpy as np
    cr = np.arange(64, dtype=np.uint32)[:, None, None] * 4
    cb = np.arange(64, dtype=np.uint32)[None, :, None] * 4
    y = np.arange(256, dtype=np.uint32)[None, None, :]
    oy = np.clip((y * 235) // 255 + 6, 0, 255)
    ocb = np.clip(cb.astype(np.int32) - 8, 0, 255).astype(np.uint32)
    ocr = np.clip(cr.astype(np.int32) + 10, 0, 255).astype(np.uint32)
    arr = (oy | (ocb << 8) | (ocr << 16)).reshape(-1)
    return arr, arr.tobytes()


def check_pipeline_order(frame):
    from z30_extensions.host import date_stamp as stamp_host, film_grain as grain_host, halation as hal_host, photo_lut as lut_host
    if not frame.lut_control and not frame.grain_control and not frame.stamp_control:
        return []
    yf4_arr, yf4_bytes = (_make_shift2_yf4_table() if frame.lut_control else (None, None))
    w, h, sy, sc = 1280, 720, 1296, 1296
    grain_style = grain_host.STYLE_FUJI400 if frame.grain_control else 0
    stamp_mode = stamp_host.MODE_DATE if frame.stamp_control else 0
    frame.setup(w, h, sy, sc, 1, strength_code=2, kind=3,
                yf4_table=yf4_bytes, grain_style=grain_style, stamp_mode=stamp_mode)
    frame.run(SITE_MAIN)
    got_y, got_c = frame.planes()

    # Expected: 1) (photo-lut) -> 2) halation -> 3) (film-grain) -> 4) (date-stamp)
    y_exp, c_exp = bytearray(frame.y_before), bytearray(frame.c_before)
    stages = []
    if frame.lut_control:
        def lookup(key):
            y = key & 0xFF
            cb = (key >> 10) & 0x3F
            cr = (key >> 18) & 0x3F
            return int(yf4_arr[(cr << 14) | (cb << 8) | y])
        lut_host.apply_yf4_plane(y_exp, c_exp, w, h, sy, sc, 1, lookup)
        stages.append('photo-lut')
    y_exp, c_exp = hal_host.apply_frame_int(bytes(y_exp), bytes(c_exp), w, h, sy, sc, image_format=1, strength_code=2)
    stages.append('halation')
    if grain_style:
        seed = (CLOCK ^ Y_BASE ^ ((1 * grain_host.SEED_ROW) & grain_host.M32)) | 1
        y_exp = grain_host.grain_plane(y_exp, sy, w, h, grain_style, grain_host.STRENGTH_ORDER[0], False, seed)
        stages.append('film-grain')
    if stamp_mode:
        yb_arr, cb_arr = bytearray(y_exp), bytearray(c_exp)
        assert stamp_host.stamp_frame(yb_arr, cb_arr, w, h, sy, sc, 1, (2026, 12, 3, 23, 20, 0), stamp_mode, 0, 0)
        y_exp, c_exp = bytes(yb_arr), bytes(cb_arr)
        stages.append('date-stamp')
    assert got_y == y_exp
    assert got_c == c_exp
    return [dict(pipeline=' -> '.join(stages), width=w, height=h)]


def check_menu_cfg(stock, image, report):
    from verify_sound_settings import Fixture
    from unicorn import UC_HOOK_CODE
    from z30_extensions.features.photo import halation_ui as ui
    from z30_extensions.host.config import CFG_CAMERA_PATH

    rep = dict(report, features=dict(report['features'], shutter_sound=report['features']['menu_framework']))
    control = rep['features']['halation_control']
    off = control['state_offset']
    funcs = {k: int(v, 16) for k, v in control['functions'].items()}
    legacy_path = 'A:\\' + control['settings_file']
    files = {}

    fx = Fixture(stock, image, rep, files, properties={})
    for addr in (fx.f['labels'] & ~1, funcs['halation_labels'] & ~1, 0x1045F732, 0x1045D54C, 0x10453FAC):
        fx.u.hook_add(UC_HOOK_CODE, lambda u, a, s, d: fx.ret(0), begin=addr, end=addr)
    page = fx.state + control['page_offset']
    fx.u.mem_write(page + 22, struct.pack('<2H', ui.STRENGTH_ROW, 0))
    for expected in (1, 2, 3, 0, 2):
        if expected == 2 and fx.word(off + ui.STRENGTH_FIELD) == 0:
            fx.call(funcs['halation_action'], (page,))
            fx.call(funcs['halation_action'], (page,))
        else:
            fx.call(funcs['halation_action'], (page,))
        assert fx.word(off + ui.STRENGTH_FIELD) == expected
    assert CFG_CAMERA_PATH in files

    # Simulate shot having written non-zero ST_CODE, then save and restore on fresh boot
    fx.set(off + ui.CODE_FIELD, 1)
    assert fx.call(funcs['halation_save']) == 1
    fx2 = Fixture(stock, image, rep, files, properties={})
    assert fx2.word(off + ui.STRENGTH_FIELD) == 2

    # Legacy WL-GLOW.CFG fallback when WL.CFG has no WLG1 entry
    legacy_record = struct.pack('<4I', ui.MAGIC, 0, 3, ~(ui.MAGIC ^ 0 ^ 3) & 0xFFFFFFFF)
    fx3 = Fixture(stock, image, rep, {legacy_path: legacy_record}, properties={})
    assert fx3.word(off + ui.STRENGTH_FIELD) == 3
    return [dict(cfg_roundtrip_after_shot_ok=True, legacy_cfg_fallback_ok=True)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--preset', nargs='+', default=['full'])
    parser.add_argument('--output', type=Path, default=ROOT / 'build/research/halation/verify.json')
    args = parser.parse_args()

    from z30_extensions.build import build
    from z30_extensions.container import extract_eg

    stock = extract_eg(args.source.read_bytes())
    image, report = build(stock, args.preset)
    frame = Frame(stock, image, report)

    pixels = check_pixels(frame)
    passthrough = check_passthrough(frame)
    pipeline = check_pipeline_order(frame)
    menu = check_menu_cfg(stock, image, report)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(dict(
        presets=args.preset, pixels=pixels, passthrough=passthrough,
        pipeline=pipeline, menu=menu, physical_verified=False,
    ), indent=2) + '\n', encoding='utf-8')
    print(f'PASS halation Unicorn: {len(pixels)} pixel, {len(passthrough)} gate, '
          f'{len(pipeline)} pipeline, {len(menu)} menu/CFG cases ({args.preset})')


if __name__ == '__main__':
    main()
