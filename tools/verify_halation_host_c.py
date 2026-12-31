# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 HaloLab Z30 contributors
"""Host C numerical parity verification for modules/halation/halation.c.

Compiles the exact C source with zig cc (32-bit x86 target so 32-bit pointer layout
matches ARM) and verifies bit-exact parity against host.halation.apply_frame_int.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from z30_extensions.host import halation as host

RUNNER_C = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define HOST_TEST 1
#include "halation.c"

int main(int argc, char **argv) {
    if (argc != 7) return 2;
    const char *yin_path = argv[1];
    const char *cin_path = argv[2];
    const char *yout_path = argv[3];
    const char *cout_path = argv[4];
    u32 width = (u32)atoi(argv[5]);
    u32 packed = (u32)atoi(argv[6]);
    u32 height = packed & 0xFFFFu;
    u32 fmt = (packed >> 16) & 0xFFu;
    u32 scode = (packed >> 24) & 0xFFu;

    u8 *buf = (u8 *)calloc(1, MAX_GRID_BYTES);
    u32 *state = (u32 *)calloc(1, 64);
    state[ST_STRENGTH] = scode;

    u32 y_size = width * height;
    u32 c_rows = (fmt == 2u) ? ((height + 1u) >> 1) : height;
    u32 c_stride = (width + 1u) & ~1u;
    u32 c_size = c_stride * c_rows;

    u8 *yb = (u8 *)malloc(y_size);
    u8 *cb = (u8 *)malloc(c_size);
    FILE *f;
    f = fopen(yin_path, "rb"); if (fread(yb, 1, y_size, f) != y_size) return 5; fclose(f);
    f = fopen(cin_path, "rb"); if (fread(cb, 1, c_size, f) != c_size) return 6; fclose(f);

    u8 desc[32];
    memset(desc, 0, sizeof(desc));
    desc[0] = (u8)fmt;
    desc[2] = (u8)(width & 0xFFu); desc[3] = (u8)(width >> 8);
    desc[4] = (u8)(c_stride & 0xFFu); desc[5] = (u8)(c_stride >> 8);
    desc[10] = (u8)(width & 0xFFu); desc[11] = (u8)(width >> 8);
    desc[12] = (u8)(height & 0xFFu); desc[13] = (u8)(height >> 8);
    u32 yb_u = (u32)(size_t)yb;
    u32 cb_u = (u32)(size_t)cb;
    memcpy(desc + 20, &yb_u, 4);
    memcpy(desc + 24, &cb_u, 4);

    u32 args[1] = { (u32)(size_t)desc };
    u8 info[0x230];
    memset(info, 0, sizeof(info));
    info[KIND_OFFSET] = KIND_JPEG;
    u8 ctx[0x3B0];
    memset(ctx, 0, sizeof(ctx));
    u32 info_u = (u32)(size_t)info;
    memcpy(ctx + INFO_FIELD, &info_u, 4);

    struct halation_call call = { args, ctx, SITE_MAIN, state, buf };
    u32 res = halation(&call);
    if (res != R_OK) {
        fprintf(stderr, "halation returned %u\n", res);
        return 7;
    }

    f = fopen(yout_path, "wb"); fwrite(yb, 1, y_size, f); fclose(f);
    f = fopen(cout_path, "wb"); fwrite(cb, 1, c_size, f); fclose(f);
    free(yb); free(cb); free(state); free(buf);
    return 0;
}
'''


def _pattern(w: int, h: int, fmt: int) -> tuple[bytes, bytes]:
    c_stride = (w + 1) & ~1
    c_rows = (h + 1) // 2 if fmt == 2 else h
    y = bytearray(((r * 13 + c * 7) % 190) for r in range(h) for c in range(w))
    # Inject a bright highlight island and a 255 core
    for r in range(h // 4, min(h, h // 4 + 20)):
        for c in range(w // 3, min(w, w // 3 + 20)):
            y[r * w + c] = 255 if (r - h // 4) < 12 else 225
    c_in = bytes(((r * 19 + c * 11) & 255) for r in range(c_rows) for c in range(c_stride))
    return bytes(y), c_in


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        runner_c = tmp_dir / 'runner.c'
        runner_exe = tmp_dir / 'runner.exe'
        runner_c.write_text(RUNNER_C, encoding='utf-8')
        mod_dir = ROOT / 'modules' / 'halation'
        subprocess.run(
            [sys.executable, '-m', 'ziglang', 'cc', '-target', 'x86-windows-gnu',
             '-O2', '-Wall', '-Wextra', '-Werror', f'-I{mod_dir}',
             str(runner_c), '-o', str(runner_exe)],
            check=True,
        )
        cases = [
            (64, 32, 1, 1),
            (64, 32, 2, 2),
            (97, 65, 1, 3),
            (97, 65, 2, 1),
            (192, 128, 1, 2),
            (192, 128, 2, 3),
        ]
        for w, h, fmt, scode in cases:
            c_stride = (w + 1) & ~1
            y_in, c_in = _pattern(w, h, fmt)
            yin_p, cin_p = tmp_dir / 'y.in', tmp_dir / 'c.in'
            yout_p, cout_p = tmp_dir / 'y.out', tmp_dir / 'c.out'
            yin_p.write_bytes(y_in)
            cin_p.write_bytes(c_in)
            packed = (scode << 24) | (fmt << 16) | h
            subprocess.run([str(runner_exe), str(yin_p), str(cin_p),
                            str(yout_p), str(cout_p), str(w), str(packed)], check=True)
            want_y, want_c = host.apply_frame_int(y_in, c_in, w, h, w, c_stride,
                                                  image_format=fmt, strength_code=scode)
            assert yout_p.read_bytes() == want_y, f'Host C Y mismatch on {(w, h, fmt, scode)}'
            assert cout_p.read_bytes() == want_c, f'Host C C mismatch on {(w, h, fmt, scode)}'
        print(f'PASS halation host C parity: {len(cases)} cases, compiled from modules/halation/halation.c')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
