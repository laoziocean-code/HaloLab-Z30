# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 HaloLab Z30 contributors
import hashlib
import unittest
from pathlib import Path

from z30_extensions.host import halation as host

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'Z_30_0120.bin'


class HostHalationTests(unittest.TestCase):
    def test_midtones_untouched_and_highlight_halo_warm(self):
        w, h = 96, 64
        y_mid = bytes([180]) * (w * h)
        c_mid = bytes([128]) * (w * h)
        for sc in (0, 1, 2, 3):
            yo, co = host.apply_frame_int(y_mid, c_mid, w, h, w, w, image_format=1, strength_code=sc)
            self.assertEqual((yo, co), (y_mid, c_mid))

        y_spot = bytearray([40]) * (w * h)
        for r in range(24, 40):
            for x in range(40, 56):
                y_spot[r * w + x] = 255
        c_spot = bytes([128]) * (w * h)
        for fmt in (1, 2):
            c_in = c_spot if fmt == 1 else bytes([128]) * (w * (h // 2))
            yo, co = host.apply_frame_int(bytes(y_spot), c_in, w, h, w, w, image_format=fmt, strength_code=2)
            # Core stays neutral (no pink highlight core)
            c_row = (32 // 2) * w if fmt == 2 else 32 * w
            self.assertEqual((co[c_row + 48], co[c_row + 49]), (128, 128))
            # Halo outside highlight shifts warm red-orange (Cb down, Cr up, Y up)
            self.assertGreater(yo[32 * w + 32], 40)
            self.assertLess(co[c_row + 32], 128)
            self.assertGreater(co[c_row + 33], 128)


class PayloadHalationTests(unittest.TestCase):
    def test_payload_hash_and_state_layout(self):
        from z30_extensions.features.photo import halation_ui
        from z30_extensions.features.photo.halation_payload import CODE, SHA256, SIZE
        self.assertEqual(len(CODE), SIZE)
        self.assertEqual(hashlib.sha256(CODE).hexdigest(), SHA256)
        src = (ROOT / 'modules' / 'halation' / 'halation.c').read_text(encoding='utf-8')
        self.assertIn(f'ST_STRENGTH = {halation_ui.STRENGTH_FIELD // 4}', src)
        self.assertEqual(halation_ui.STATE_BYTES, 40)
        self.assertEqual(halation_ui.CFG_PAD_FIELD, 36)


@unittest.skipUnless(SOURCE.is_file(), 'stock firmware not present')
class BuildHalationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from z30_extensions.container import extract_eg
        cls.stock = extract_eg(SOURCE.read_bytes())

    def test_pipeline_order_and_card_patch(self):
        from z30_extensions import card
        from z30_extensions.build import build, resolve_presets
        self.assertIn('halation', resolve_presets('halolab')[1])

        _, alone = build(self.stock, 'halation')
        self.assertEqual(alone['features']['halation']['gate'], '0x10096ee6')

        _, lut_hal = build(self.stock, ['photo-lut', 'halation'])
        self.assertNotIn('gate_entry', lut_hal['features']['photo_lut'])
        self.assertEqual(lut_hal['features']['halation']['gate'], '0x10096ee6')
        self.assertTrue(lut_hal['features']['halation']['photo_lut_first'])

        _, hal_grain = build(self.stock, ['film-grain', 'halation'])
        self.assertNotIn('gate_entry', hal_grain['features']['film_grain'])
        self.assertEqual(hal_grain['features']['halation']['gate'], '0x10096ee6')
        self.assertTrue(hal_grain['features']['halation']['film_grain_first'])

        _, combo = build(self.stock, ['photo-lut', 'film-grain', 'halation', 'date-stamp'])
        self.assertTrue(combo['features']['halation']['gate'].startswith('shared'))
        self.assertTrue(combo['features']['halation']['photo_lut_first'])
        self.assertTrue(combo['features']['halation']['film_grain_first'])
        self.assertIn('date_stamp', combo['features'])

        resident = card.build_resident(self.stock)
        patch, report = card.build_card(self.stock, ['photo-zebra', 'photo-lut', 'film-grain', 'halation'], resident, menu_tab=True)
        self.assertGreater(len(card.pack(patch)), 0)
        self.assertIn('halation', report['features'])
        self.assertIn('halation_control', report['features'])


if __name__ == '__main__':
    unittest.main()
