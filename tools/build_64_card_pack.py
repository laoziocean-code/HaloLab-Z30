# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 HaloLab Z30 contributors
#!/usr/bin/env python3
"""Build the complete 64-camera SD card pack (32 Cloud NP3 + 32 Film DLTP LUTs + WL-CAMS.CFG + CAM_NAMES.TXT).

Outputs into <out_dir>/Z30/:
  - NP3/B01.YF4 .. B32.YF4       (1 KiB Direct-ISP .YF4 copied from Studio presets_library with updated 32B title)
  - LUT/LUT01.YF4 .. LUT32.YF4   (DLTP v5 + MIPU/RG01/YS01 .YF4 compiled from Studio .cube library)
  - WL-CAMS.CFG                  (548 B v2 factory config for all 64 simulated cameras)
  - CAM_NAMES.TXT                (64-line editable camera name table)
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import os
from pathlib import Path
import struct
import sys
import time
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / 'src'
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from z30_extensions.host import camera_profiles as cp
from z30_extensions.host import photo_lut as plut

DEFAULT_LIBRARY = REPO_ROOT.parent / 'halolab-z30-studio' / 'app' / 'assets' / 'presets_library'
DEFAULT_BUILTIN_ZIP = SRC_DIR / 'z30_extensions' / 'builtin_luts.zip'
DEFAULT_OUT = REPO_ROOT / 'build' / 'halolab_64_pack'


def _compile_one_lut(task: tuple[int, str, str, str, bool, str]) -> tuple[int, str, int, float]:
    slot, hint, dst_str, title, skip_existing, lib_str = task
    dst = Path(dst_str)
    t0 = time.perf_counter()
    if skip_existing and dst.is_file() and dst.stat().st_size == plut.DLTP_RGB65_FILE_BYTES:
        # Still verify title header matches so stale files from old builds are never kept.
        hdr = dst.read_bytes()[:80]
        cur_title = hdr[48:80].split(b'\0', 1)[0].decode('ascii', errors='replace')
        if cur_title == title[:32]:
            return slot, title, dst.stat().st_size, time.perf_counter() - t0
    if hint.startswith('zip:'):
        member = hint[4:]
        with zipfile.ZipFile(DEFAULT_BUILTIN_ZIP, 'r') as zf:
            cube_text = zf.read(member).decode('utf-8-sig')
        res = plut.build_dltp_from_cube_text(cube_text, dst, title=title, source=f'builtin_luts.zip:{member}')
    else:
        src = Path(lib_str) / hint
        res = plut.build_yf4_file(src, dst, title=title)
    return slot, title, int(res['bytes']), time.perf_counter() - t0


def _patch_yf4_title(src: Path, dst: Path, title: str) -> int:
    data = bytearray(src.read_bytes())
    if len(data) < 80 or struct.unpack_from('<I', data, 0)[0] != plut.YF4_MAGIC:
        raise ValueError(f'Not a valid ZYF4 file: {src}')
    label = title.encode('ascii', 'replace')[:32].ljust(32, b'\0')
    data[48:80] = label
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(bytes(data))
    return len(data)


def main() -> int:
    ap = argparse.ArgumentParser(description='Build HaloLab Z30 64-camera SD card pack')
    ap.add_argument('--library', type=Path, default=DEFAULT_LIBRARY, help='Path to Studio presets_library')
    ap.add_argument('--out', type=Path, default=DEFAULT_OUT, help='Output root directory (creates Z30/ inside)')
    ap.add_argument('--workers', type=int, default=min(8, max(1, (os.cpu_count() or 4) // 2)),
                    help='Parallel worker processes for .cube -> DLTP .YF4 compilation')
    ap.add_argument('--skip-existing', action='store_true',
                    help='Reuse existing LUTxx.YF4 if size and embedded title already match')
    args = ap.parse_args()

    lib = args.library.resolve()
    z30 = args.out.resolve() / 'Z30'
    np3_dir = z30 / 'NP3'
    lut_dir = z30 / 'LUT'
    np3_dir.mkdir(parents=True, exist_ok=True)
    lut_dir.mkdir(parents=True, exist_ok=True)

    # 1) Verify every source file exists before doing heavy work.
    missing: list[str] = []
    zip_names: set[str] = set()
    if DEFAULT_BUILTIN_ZIP.is_file():
        with zipfile.ZipFile(DEFAULT_BUILTIN_ZIP, 'r') as zf:
            zip_names = set(zf.namelist())
    for p in cp.BUILTIN_PROFILES:
        if p.lut_hint.startswith('zip:'):
            member = p.lut_hint[4:]
            if member not in zip_names:
                missing.append(f'id={p.id} ({p.name}): builtin_luts.zip:{member}')
        else:
            src = lib / p.lut_hint
            if not src.is_file():
                missing.append(f'id={p.id} ({p.name}): {src}')
    if missing:
        print('ERROR: missing preset source files:', file=sys.stderr)
        for m in missing:
            print('  -', m, file=sys.stderr)
        return 1

    # 2) Build 32 Cloud NP3 .YF4 files (B01..B32.YF4).
    t_start = time.perf_counter()
    for p in cp.CLOUD_PROFILES:
        src = lib / p.lut_hint
        dst = np3_dir / f'B{p.np3_slot:02d}.YF4'
        _patch_yf4_title(src, dst, p.name)
    print(f'[OK] 32 Cloud NP3 .YF4 written to {np3_dir}')

    # 3) Compile 32 Film DLTP .YF4 files (LUT01..LUT32.YF4) in parallel.
    tasks = [
        (p.lut_slot, p.lut_hint, str(lut_dir / f'LUT{p.lut_slot:02d}.YF4'), p.name, args.skip_existing, str(lib))
        for p in cp.FILM_PROFILES
    ]
    done_cnt = 0
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(_compile_one_lut, t) for t in tasks]
        for fut in as_completed(futs):
            slot, title, nbytes, dt = fut.result()
            done_cnt += 1
            print(f'  [{done_cnt:02d}/32] LUT{slot:02d}.YF4 ({title:<16s}) {nbytes // (1024 * 1024)} MiB in {dt:.1f}s', flush=True)

    # 4) Write WL-CAMS.CFG (v2 548B) & CAM_NAMES.TXT (64 lines).
    cfg_bytes = cp.pack_cams_cfg(active_id=cp.PROFILE_NONE, paused=False, last_cloud_id=0, last_film_id=cp.FILM_START)
    (z30 / 'WL-CAMS.CFG').write_bytes(cfg_bytes)
    names_txt = cp.default_cam_names_template().replace('\n', '\r\n')
    (z30 / 'CAM_NAMES.TXT').write_text(names_txt, encoding='utf-8')
    print(f'[OK] WL-CAMS.CFG ({len(cfg_bytes)} B) & CAM_NAMES.TXT ({len(names_txt.encode("utf-8"))} B) written to {z30}')
    print(f'[DONE] 64-camera pack ready in {time.perf_counter() - t_start:.1f}s -> {z30}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
