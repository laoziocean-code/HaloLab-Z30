"""Unit and Unicorn emulation tests for the 5-Custom + 6-Cloud + 7-Film-Camera v3 system."""
import hashlib
import struct
import sys
import unittest
from pathlib import Path

from z30_extensions.build import build, resolve_presets
from z30_extensions.host import camera_profiles as host
from z30_extensions.host.config import (
    CFG_CAMERA_PATH,
    MAX_RECORDS,
    pack_config,
    unpack_config,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'Z_30_0120.bin'
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

try:
    from unicorn import Uc  # noqa: F401
except ImportError:  # pragma: no cover
    Uc = None


class HostCameraProfileTests(unittest.TestCase):
    def test_five_custom_six_cloud_seven_film_and_mutual_exclusion(self):
        self.assertEqual(host.CUSTOM_COUNT, 5)
        self.assertEqual(host.CLOUD_COUNT, 6)
        self.assertEqual(host.FILM_COUNT, 7)
        self.assertEqual(host.RENAMABLE_COUNT, 11)
        self.assertEqual(host.TOTAL_PROFILES, 18)
        self.assertEqual([p.id for p in host.CLOUD_PROFILES], list(range(5, 11)))
        self.assertEqual([p.id for p in host.FILM_PROFILES], list(range(11, 18)))

        for p in host.CLOUD_PROFILES:
            self.assertEqual(p.lut_slot, 0, p.name)
            self.assertTrue(1 <= p.np3_slot <= 6, p.name)
        for p in host.FILM_PROFILES:
            self.assertEqual(p.np3_slot, 0, p.name)
            self.assertTrue(1 <= p.lut_slot <= 16, p.name)

        by_id = {p.id: p for p in host.BUILTIN_PROFILES}
        portra = by_id[host.PROFILE_PORTRA_400]
        self.assertEqual((portra.lut_slot, portra.skin_level, portra.frame_mode), (1, 1, 1))
        gold = by_id[host.PROFILE_GOLD_200]
        self.assertEqual((gold.lut_slot, gold.vignette, gold.leak_mode, gold.frame_mode), (2, 1, 1, 2))
        hp5 = by_id[host.PROFILE_HP5_400]
        self.assertEqual((hp5.lut_slot, hp5.halation, hp5.aspect_idx, hp5.vignette, hp5.frame_mode), (13, 0, 2, 2, 1))
        v500t = by_id[host.PROFILE_V3_500T]
        self.assertEqual((v500t.lut_slot, v500t.aspect_idx, v500t.leak_mode, v500t.frame_mode), (6, 5, 2, 0))
        cmono = by_id[host.PROFILE_CLOUD_MONO]
        self.assertEqual((cmono.name, cmono.np3_slot, cmono.aspect_idx, cmono.halation, cmono.vignette),
                         ('C-Leica-MTone', 6, 0, 0, 0))
        cvivid = by_id[host.PROFILE_CLOUD_VIVID]
        self.assertEqual((cvivid.np3_slot, cvivid.vignette, cvivid.leak_mode, cvivid.frame_mode, cvivid.skin_level),
                         (3, 0, 0, 0, 0))
        # All 6 Cloud presets are pure Direct-ISP filters paired with matching brand shutter sounds
        for cp in host.CLOUD_PROFILES:
            self.assertEqual((cp.aspect_idx, cp.skin_level, cp.soft_style, cp.halation,
                              cp.grain_style, cp.vignette, cp.leak_mode, cp.frame_mode,
                              cp.stamp_mode, cp.shutter_en, cp.shutter_volume),
                             (0, 0, 0, 0, 0, 0, 0, 0, 0, 1, host.SHUTTER_VOL_BY_PCT[100]), cp.name)

        for p in (*host.DEFAULT_CUSTOMS, *host.BUILTIN_PROFILES):
            w1, w2 = host.pack_profile_words(p)
            dec = host.unpack_profile_words(w1, w2, profile_id=p.id)
            self.assertEqual(host.pack_profile_words(dec), (w1, w2))

    def test_validation_guards(self):
        with self.assertRaises(ValueError):
            host.validate_profile(host.CameraProfile(
                id=99, slug='both', name='Both', zh='Both', lut_slot=1, np3_slot=1))
        with self.assertRaises(ValueError):
            host.validate_profile(host.CameraProfile(
                id=99, slug='bad-np3', name='Bad', zh='Bad', np3_slot=17))
        with self.assertRaises(ValueError):
            host.validate_profile(host.CameraProfile(
                id=99, slug='bad-asp', name='Bad', zh='Bad', aspect_idx=7))
        with self.assertRaises(ValueError):
            host.validate_profile(host.CameraProfile(
                id=99, slug='bad-frm', name='Bad', zh='Bad', frame_mode=3))
        with self.assertRaises(ValueError):
            host.pack_wm_word(True, 8)

    def test_parse_names_for_11_slots(self):
        raw = (
            b'\xef\xbb\xbf# test\r\n'
            b'1=MY DAILY\r\n'
            b'6=Nikon Portrait\r\n'
            b'11=Leica Mono\r\n'
            b'5=SuperLongCustomNameExceeding16Chars\n'
        )
        names = host.parse_cam_names(raw)
        self.assertEqual(len(names), 11)
        self.assertEqual(names[0], 'MY DAILY')
        self.assertEqual(names[4], 'SuperLongCustomN')
        self.assertEqual(names[5], 'Nikon Portrait')
        self.assertEqual(names[10], 'Leica Mono')

    def test_cam_names_template_fits_buffer(self):
        from z30_extensions.features.photo.camera_profile_ui import NAMES_MAX_BYTES
        tpl = host.default_cam_names_template().replace('\n', '\r\n').encode('utf-8')
        self.assertLess(len(tpl), NAMES_MAX_BYTES)
        self.assertEqual(len(host.parse_cam_names(tpl)), 11)

    def test_w3_ff_roundtrip(self):
        w3 = host.pack_wm_word(False, host.WM_POS_TR, vig=2, leak=3, frame=1)
        self.assertEqual(host.unpack_wm_word(w3), (False, host.WM_POS_TR))
        self.assertEqual(host.unpack_ff_from_w3(w3), (2, 3, 1))
        self.assertIsNone(host.unpack_ff_from_w3(host.pack_wm_word(True, host.WM_POS_BL)))

    def test_payload_hash_matches(self):
        from z30_extensions.features.photo.camera_profile_payload import CODE, SHA256, SIZE
        self.assertEqual(len(CODE), SIZE)
        self.assertEqual(hashlib.sha256(CODE).hexdigest(), SHA256)

    def test_preset_bundles(self):
        _, full = resolve_presets('halolab-full')
        for name in ('custom-disp', 'red-night', 'aspect-profiles', 'skin-soften',
                     'soft-focus', 'photo-lut', 'halation', 'film-grain', 'date-stamp', 'camera-profile'):
            self.assertIn(name, full)


@unittest.skipUnless(Uc and SOURCE.is_file(), 'requires Unicorn and stock Z_30_0120.bin')
class CameraProfileEmulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from z30_extensions.container import extract_eg
        cls.stock = extract_eg(SOURCE.read_bytes())
        cls.image, cls.report = build(cls.stock, 'halolab-full')
        cls.fw = cls.report['features']['menu_framework']
        cls.cam = cls.report['features']['camera_profile_control']
        cls.cam_rt = cls.report['features']['camera_profile']
        cls.plut = cls.report['features']['photo_lut_control']
        cls.np3 = cls.report['features']['cloud_np3_control']
        cls.skin = cls.report['features']['skin_soften_control']
        cls.hal = cls.report['features']['halation_control']
        cls.soft = cls.report['features']['soft_focus_control']
        cls.grain = cls.report['features']['film_grain_control']
        cls.aspect = cls.report['features']['aspect_profiles']
        cls.stamp = cls.report['features']['date_stamp_control']
        cls.cfg_write_batch = int(cls.fw['functions']['cfg_write_batch'], 16)
        cls.cam_apply = int(cls.cam['functions']['cam_apply'], 16)
        cls.cam_capture = int(cls.cam['functions']['cam_capture'], 16)
        cls.cam_check_mod = int(cls.cam['functions']['cam_check_mod'], 16)
        cls.cam_name_ptr = int(cls.cam['functions']['cam_name_ptr'], 16)

    def _fixture(self, files, *, short_write=False, close_error=False):
        from verify_sound_settings import Fixture
        fx = Fixture(self.stock, self.image, self.report, files,
                     short_write=short_write, close_error=close_error, properties={})
        fx.call(int(self.fw['functions']['ensure'], 16))
        return fx

    def _stub_hooks(self, fx, sound_ret=1):
        """Stub sound_load, aspect_select, and preview stubs (no real HW/SD in Fixture)."""
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1
        load_addr = int(self.report['features']['shutter_sound']['functions']['load'], 16) & ~1
        asp_addr = int(self.aspect['functions']['aspect_select'], 16) & ~1
        asp_state = self.aspect['state_offset']
        p1_addr = int(self.cam_rt['preview_stub'], 16) & ~1
        p2_addr = int(self.cam_rt['np3_preview_stub'], 16) & ~1
        calls = []

        def on_sound(uc, address, size, user_data):
            if (address & ~1) == load_addr:
                calls.append(uc.reg_read(UC_ARM_REG_R0))
                uc.reg_write(UC_ARM_REG_R0, sound_ret)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        def on_aspect(uc, address, size, user_data):
            if (address & ~1) == asp_addr:
                prof = uc.reg_read(UC_ARM_REG_R0)
                uc.mem_write(fx.state + asp_state, struct.pack('<I', prof))
                uc.reg_write(UC_ARM_REG_R0, 1)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        def on_prev(uc, address, size, user_data):
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        h1 = fx.u.hook_add(UC_HOOK_CODE, on_sound, begin=load_addr, end=load_addr + 4)
        h2 = fx.u.hook_add(UC_HOOK_CODE, on_aspect, begin=asp_addr, end=asp_addr + 4)
        h3 = fx.u.hook_add(UC_HOOK_CODE, on_prev, begin=p1_addr, end=p1_addr + 4)
        h4 = fx.u.hook_add(UC_HOOK_CODE, on_prev, begin=p2_addr, end=p2_addr + 4)
        return calls, (h1, h2, h3, h4)

    def _read_cstr(self, fx, addr):
        return bytes(fx.u.mem_read(addr, 32)).split(b'\0', 1)[0].decode('ascii', errors='replace')

    def _read_all_state(self, fx):
        from z30_extensions.features.menu.layout import ENABLED, SELECTED, VOLUME
        from z30_extensions.features.photo.date_stamp import COLOR_FIELD
        from z30_extensions.features.photo.film_grain_ui import NEF_FIELD, STRENGTH_FIELD
        from z30_extensions.features.photo.photo_lut_ui import STRENGTH as PLUT_STR
        from z30_extensions.features.photo.soft_focus_ui import LEVEL_FIELD as SOFT_LVL
        cbase = self.cam['state_offset']
        return dict(
            cam_ctrl=fx.word(cbase),
            vig=fx.word(cbase + 296),
            leak=fx.word(cbase + 300),
            frame=fx.word(cbase + 304),
            lut_slot=fx.word(self.plut['state_offset']),
            lut_str=fx.word(self.plut['state_offset'] + PLUT_STR),
            np3_slot=fx.word(self.np3['state_offset']),
            skin=fx.word(self.skin['state_offset']),
            aspect=fx.word(self.aspect['state_offset']),
            hal=fx.word(self.hal['state_offset']),
            soft_style=fx.word(self.soft['state_offset']),
            soft_level=fx.word(self.soft['state_offset'] + SOFT_LVL),
            grain_style=fx.word(self.grain['state_offset']),
            grain_code=fx.word(self.grain['state_offset'] + STRENGTH_FIELD),
            grain_nef=fx.word(self.grain['state_offset'] + NEF_FIELD),
            stamp_mode=fx.word(self.stamp['state_offset']),
            stamp_style=fx.word(self.stamp['state_offset'] + COLOR_FIELD),
            sound_en=fx.word(ENABLED),
            sound_sel=fx.word(SELECTED),
            sound_vol=fx.word(VOLUME),
        )

    def test_binds_all_nine_modules_and_film_finish(self):
        self.assertEqual(self.cam_rt['bound_modules'],
                         ['plut', 'np3', 'skin', 'aspect', 'hal', 'soft', 'grain', 'stamp', 'sound'])
        self.assertIn('film_finish', self.report['features'])
        self.assertIn('cam_watermark', self.report['features'])
        self.assertFalse(self.cam_rt['soft_focus_wls1_conflict'])
        self.assertEqual(len(self.cam['settings_items']), 10)

        # Also check that full 411-byte default CAM_NAMES.TXT template parses all 11 entries cleanly!
        full_tpl = host.default_cam_names_template().replace('\n', '\r\n').encode('utf-8')
        fx_tpl = self._fixture({host.NAMES_CAMERA_PATH: full_tpl})
        self.assertEqual(self._read_cstr(fx_tpl, fx_tpl.call(self.cam_name_ptr, (10,))), 'C-Leica-MTone')

    def test_all_5c_6n_7f_apply_names_mutual_exclusion_and_reboot(self):
        names_file = (
            b'\xef\xbb\xbf# names\r\n'
            b'1=DAILY GOLD\r\n'
            b'6=TSakai Portrait\r\n'
            b'11=Vincent Mono\r\n'
        )
        files = {host.NAMES_CAMERA_PATH: names_file}
        fx = self._fixture(files)
        snd_calls, hooks = self._stub_hooks(fx, 1)
        try:
            self.assertEqual(self._read_cstr(fx, fx.call(self.cam_name_ptr, (0,))), 'DAILY GOLD')
            self.assertEqual(self._read_cstr(fx, fx.call(self.cam_name_ptr, (5,))), 'TSakai Portrait')
            self.assertEqual(self._read_cstr(fx, fx.call(self.cam_name_ptr, (10,))), 'Vincent Mono')
            self.assertEqual(self._read_cstr(fx, fx.call(self.cam_name_ptr, (host.PROFILE_GOLD_200,))), 'Gold 200')

            for p in host.BUILTIN_PROFILES:
                self.assertEqual(fx.call(self.cam_apply, (p.id, 0)), 1, p.name)
                st = self._read_all_state(fx)
                self.assertEqual((st['lut_slot'], st['np3_slot']), (p.lut_slot, p.np3_slot), p.name)
                self.assertEqual((st['skin'], st['aspect']), (p.skin_level, p.aspect_idx), p.name)
                self.assertEqual((st['vig'], st['leak'], st['frame']), (p.vignette, p.leak_mode, p.frame_mode), p.name)
                self.assertEqual(st['hal'], p.halation, p.name)
                self.assertEqual((st['soft_style'], st['soft_level']), (p.soft_style, p.soft_level), p.name)
                self.assertEqual(fx.call(self.cam_check_mod, ()), 0, f'{p.name} should match cleanly')
            self.assertEqual(len(snd_calls), len(host.CLOUD_PROFILES) + len(host.FILM_PROFILES))

            # Tweak vignette on top of GR3 Positive -> modified must report 1.
            fx.u.mem_write(fx.state + self.cam['state_offset'] + 296, struct.pack('<I', 3))
            self.assertEqual(fx.call(self.cam_check_mod, ()), 1)

            # Capture Cloud Mono into Custom 1 (0) and Gold 200 into Custom 2 (1) -> verify reboot!
            self.assertEqual(fx.call(self.cam_apply, (host.PROFILE_CLOUD_MONO, 0)), 1)
            self.assertEqual(fx.call(self.cam_capture, (0, 0)), 1)
            self.assertEqual(fx.call(self.cam_apply, (host.PROFILE_GOLD_200, 0)), 1)
            self.assertEqual(fx.call(self.cam_capture, (1, 0)), 1)

            recs = unpack_config(files[CFG_CAMERA_PATH])
            for tag in (host.MAGIC, host.MAGIC2, host.MAGIC3,
                        0x324C5057, 0x31504E57, 0x314B4C57, 0x32414C57,
                        0x31474C57, 0x314D5357, 0x31464C57, 0x31544457, 0x31534C57):
                self.assertIn(tag, recs)

            fx2 = self._fixture(dict(files))
            _, hooks2 = self._stub_hooks(fx2, 1)
            try:
                self.assertEqual(fx2.word(self.cam['state_offset']) & 0xFF, 1)
                self.assertEqual(fx2.word(self.cam['state_offset'] + 296), 1)  # Gold vig
                self.assertEqual(fx2.word(self.cam['state_offset'] + 300), 1)  # Gold leak
                self.assertEqual(fx2.word(self.cam['state_offset'] + 304), 2)  # Gold Polaroid
                self.assertEqual(fx2.call(self.cam_apply, (0, 0)), 1)          # Custom 1 = Cloud Mono
                self.assertEqual(fx2.word(self.plut['state_offset']), 0)
                self.assertEqual(fx2.word(self.np3['state_offset']), 6)
                self.assertEqual(fx2.word(self.aspect['state_offset']), 0)
            finally:
                for h in hooks2:
                    fx2.u.hook_del(h)
        finally:
            for h in hooks:
                fx.u.hook_del(h)

    def test_save_failure_rolls_back_all_modules(self):
        for mode in ('short_write', 'close_error'):
            with self.subTest(mode=mode):
                files = {}
                fx = self._fixture(files)
                _, hooks = self._stub_hooks(fx, 1)
                try:
                    self.assertEqual(fx.call(self.cam_apply, (host.PROFILE_GOLD_200, 0)), 1)
                    before = self._read_all_state(fx)
                    setattr(fx, mode, True)
                    self.assertEqual(fx.call(self.cam_apply, (host.PROFILE_CLOUD_MONO, 0)), 6)
                    self.assertEqual(self._read_all_state(fx), before)
                finally:
                    for h in hooks:
                        fx.u.hook_del(h)

    def test_v1_migration_and_builtin_reboot_restores_ff(self):
        # 1) Legacy v1 WCP1 (active=15, custom=Gold 200, wm OFF)
        gold = next(p for p in host.BUILTIN_PROFILES if p.id == host.PROFILE_GOLD_200)
        w1, w2 = host.pack_profile_words(gold)
        files = {CFG_CAMERA_PATH: pack_config({host.MAGIC: ((1 << 16) | 15, w1, w2, 2)})}
        fx = self._fixture(files)
        _, hooks = self._stub_hooks(fx, 1)
        try:
            self.assertEqual(fx.word(self.cam['state_offset']) & 0xFF, host.PROFILE_NONE)
            self.assertEqual(fx.word(self.cam['state_offset'] + 24), 0)
            self.assertEqual(fx.call(self.cam_apply, (0, 0)), 1)
            self.assertEqual(fx.word(self.plut['state_offset']), 2)
        finally:
            for h in hooks:
                fx.u.hook_del(h)

        # 2) Legacy v3 WCP1 WITHOUT FF_VALID_BIT on built-in Gold 200 (ID 12) -> restores from preset table!
        legacy_w3 = host.pack_wm_word(True, host.WM_POS_BL)
        files2 = {CFG_CAMERA_PATH: pack_config({host.MAGIC: ((3 << 16) | host.PROFILE_GOLD_200, w1, w2, legacy_w3)})}
        fx2 = self._fixture(files2)
        self.assertEqual(fx2.word(self.cam['state_offset'] + 296), 1)  # vignette=Low
        self.assertEqual(fx2.word(self.cam['state_offset'] + 300), 1)  # leak=Subtle
        self.assertEqual(fx2.word(self.cam['state_offset'] + 304), 2)  # frame=Polaroid

        # 3) Explicit FF tweak saved via cam_save_w3 survives cam_toggle_wm & reboot!
        fx2.u.mem_write(fx2.state + self.cam['state_offset'] + 296, struct.pack('<I', 3))
        fx2.u.mem_write(fx2.state + self.cam['state_offset'] + 300, struct.pack('<I', 2))
        fx2.u.mem_write(fx2.state + self.cam['state_offset'] + 304, struct.pack('<I', 1))
        self.assertEqual(fx2.call(int(self.cam['functions']['cam_save_w3'], 16), ()), 1)
        self.assertEqual(fx2.call(int(self.cam['functions']['cam_toggle_wm'], 16), ()), 1)
        fx3 = self._fixture(dict(files2))
        self.assertEqual(fx3.word(self.cam['state_offset'] + 24), 0)   # wm OFF preserved
        self.assertEqual(fx3.word(self.cam['state_offset'] + 296), 3)  # vig=High preserved
        self.assertEqual(fx3.word(self.cam['state_offset'] + 300), 2)  # leak=Warm preserved
        self.assertEqual(fx3.word(self.cam['state_offset'] + 304), 1)  # frame=Bar preserved

    def test_cfg_write_batch_capacity_guard(self):
        full_recs = {0x40000000 + i: (i, 0, 0, 0) for i in range(MAX_RECORDS)}
        files = {CFG_CAMERA_PATH: pack_config(full_recs)}
        original = files[CFG_CAMERA_PATH]
        fx = self._fixture(files)
        buf = 0x50004000
        fx.u.mem_write(buf, struct.pack('<5I', host.MAGIC, 1, 2, 3, 0))
        self.assertEqual(fx.call(self.cfg_write_batch, (buf, 1)), 0)
        self.assertEqual(files[CFG_CAMERA_PATH], original)

    def test_halolab_full_v4_card_patch_builds(self):
        from z30_extensions import card
        resident = card.build_resident(self.stock)
        patch, report = card.build_card(self.stock, 'halolab-full', resident, menu_tab=True)
        self.assertGreater(len(card.pack(patch)), 0)
        self.assertEqual(report['features']['camera_profile']['custom_count'], 5)
        self.assertEqual(report['features']['camera_profile']['cloud_count'], 6)
        self.assertEqual(report['features']['camera_profile']['film_count'], 7)
        self.assertEqual(len(report['features']['camera_profile']['bound_modules']), 9)


if __name__ == '__main__':
    unittest.main()
