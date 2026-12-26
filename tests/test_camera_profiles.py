"""Unit and Unicorn emulation tests for Dual Simulated Cameras v4 (16 Cloud + 16 Film)."""
import hashlib
import struct
import sys
import unittest
from pathlib import Path

from z30_extensions.build import build, resolve_presets
from z30_extensions.host import cam_watermark as wm_host
from z30_extensions.host import camera_profiles as host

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
    def test_16_cloud_16_film_and_mutual_exclusion(self):
        self.assertEqual(host.CLOUD_COUNT, 16)
        self.assertEqual(host.FILM_COUNT, 16)
        self.assertEqual(host.TOTAL_PROFILES, 32)
        self.assertEqual([p.id for p in host.CLOUD_PROFILES], list(range(16)))
        self.assertEqual([p.id for p in host.FILM_PROFILES], list(range(16, 32)))

        # Cloud 16: 1:1 B01..B16, zero CPU post-FX & watermark OFF, only brand recipes enable shutter.
        self.assertEqual([p.np3_slot for p in host.CLOUD_PROFILES], list(range(1, 17)))
        brand_shutter_on = {2, 5, 6, 10, 11, 12, 13, 14}
        for p in host.CLOUD_PROFILES:
            self.assertEqual(p.lut_slot, 0, p.name)
            self.assertEqual((p.aspect_idx, p.skin_level, p.soft_style, p.halation,
                              p.grain_style, p.vignette, p.leak_mode, p.frame_mode,
                              p.wm_style, p.stamp_mode),
                             (0, 0, 0, 0, 0, 0, 0, 0, 0, 0), p.name)
            self.assertEqual(p.shutter_en, 1 if p.id in brand_shutter_on else 0, p.name)

        # Film 16: strictly ordered LUT01..LUT16, watermark ON & shutter ON.
        self.assertEqual([p.lut_slot for p in host.FILM_PROFILES], list(range(1, 17)))
        for p in host.FILM_PROFILES:
            self.assertEqual(p.np3_slot, 0, p.name)
            self.assertEqual(p.wm_style, p.default_wm_style, p.name)
            self.assertEqual(p.shutter_en, 1, p.name)

        # Round-trip packing for all 32 profiles including wm_style.
        for p in host.BUILTIN_PROFILES:
            w1, w2 = host.pack_profile_words(p)
            dec = host.unpack_profile_words(w1, w2, profile_id=p.id)
            self.assertEqual(host.pack_profile_words(dec), (w1, w2))
            self.assertEqual(dec.wm_style, p.wm_style)

    def test_validation_guards(self):
        with self.assertRaises(ValueError):
            host.validate_profile(host.CameraProfile(
                id=99, slug='both', name='Both', zh='Both', lut_slot=1, np3_slot=1))
        with self.assertRaises(ValueError):
            host.validate_profile(host.CameraProfile(
                id=99, slug='bad-wm', name='Bad', zh='Bad', wm_style=11))
        with self.assertRaises(ValueError):
            host.validate_profile(host.CameraProfile(
                id=99, slug='bad-dwm', name='Bad', zh='Bad', default_wm_style=0))

    def test_decision3_watermark_cycle(self):
        # Fuji default (5): OFF -> 5 -> 6 -> 7 -> 8 -> 9 -> 10 -> 1 -> 2 -> 3 -> 4 -> OFF
        cur = 0
        seq = []
        for _ in range(11):
            cur = host.next_wm_style(cur, wm_host.WM_STYLE_FUJI)
            seq.append(cur)
        self.assertEqual(seq, [5, 6, 7, 8, 9, 10, 1, 2, 3, 4, 0])

    def test_cams_cfg_codec_and_corruption(self):
        raw = host.pack_cams_cfg(
            active_id=18, paused=False, silent_tracked=True, silent_prev=0, silent_owned=True,
            last_cloud_id=5, last_film_id=18, pause_snap=(1, 2, 18, host.PAUSE_VALID_MAGIC),
        )
        self.assertEqual(len(raw), host.CAMS_CFG_BYTES)
        dec = host.unpack_cams_cfg(raw)
        self.assertEqual(dec['active_id'], 18)
        self.assertFalse(dec['paused'])
        self.assertTrue(dec['silent_owned'])
        self.assertEqual((dec['last_cloud_id'], dec['last_film_id']), (5, 18))
        # Flip one bit -> checksum error
        bad = bytearray(raw)
        bad[40] ^= 0x10
        with self.assertRaises(ValueError):
            host.unpack_cams_cfg(bytes(bad))

    def test_parse_names_32_slots_and_template(self):
        raw = (
            b'\xef\xbb\xbf# test\r\n'
            b'C01=MY FILMIC\r\n'
            b'C16=NIGHT BLUE\r\n'
            b'F01=MY PORTRA\r\n'
            b'F16=SUNNY AIRY\r\n'
            b'6=HONG KONG\r\n'
            b'29=SuperLongIlfordName123456\n'
        )
        names = host.parse_cam_names(raw)
        self.assertEqual(len(names), 32)
        self.assertEqual(names[0], 'MY FILMIC')
        self.assertEqual(names[5], 'HONG KONG')
        self.assertEqual(names[15], 'NIGHT BLUE')
        self.assertEqual(names[16], 'MY PORTRA')
        self.assertEqual(names[28], 'SuperLongIlfordN')
        self.assertEqual(names[31], 'SUNNY AIRY')

        from z30_extensions.features.photo.camera_profile_ui import IO_MAX_BYTES
        tpl = host.default_cam_names_template().replace('\n', '\r\n').encode('utf-8')
        self.assertLess(len(tpl), IO_MAX_BYTES)
        self.assertEqual(len(host.parse_cam_names(tpl)), 32)

    def test_payload_hash_matches(self):
        from z30_extensions.features.photo.camera_profile_payload import CODE, SHA256, SIZE
        self.assertEqual(len(CODE), SIZE)
        self.assertEqual(hashlib.sha256(CODE).hexdigest(), SHA256)

    def test_preset_bundles(self):
        _, full = resolve_presets('halolab-full')
        for name in ('custom-disp', 'red-night', 'aspect-profiles', 'skin-soften',
                     'soft-focus', 'photo-lut', 'halation', 'film-grain', 'date-stamp',
                     'camera-profile', 'pose-guide', 'starlight', 'pre-capture', 'live-photo', 'open-gate'):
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
        cls.aspect = cls.report['features']['aspect_profiles']
        cls.grain = cls.report['features']['film_grain_control']
        cls.cam_apply = int(cls.cam['functions']['cam_apply'], 16)
        cls.cam_pause = int(cls.cam['functions']['cam_pause'], 16)
        cls.cam_resume = int(cls.cam['functions']['cam_resume'], 16)
        cls.cam_sync = int(cls.cam['functions']['cam_sync_current'], 16)
        cls.cam_reset = int(cls.cam['functions']['cam_reset_current'], 16)
        cls.cam_cycle_wm = int(cls.cam['functions']['cam_cycle_wm'], 16)
        cls.cam_name_ptr = int(cls.cam['functions']['cam_name_ptr'], 16)

    def _fixture(self, files, properties=None):
        from verify_sound_settings import Fixture
        fx = Fixture(self.stock, self.image, self.report, files, properties=properties if properties is not None else {0x57B: 0})
        fx.call(int(self.fw['functions']['ensure'], 16))
        return fx

    def _stub_hooks(self, fx, sound_ret=1):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0
        load_addr = int(self.report['features']['shutter_sound']['functions']['load'], 16) & ~1
        asp_addr = int(self.aspect['functions']['aspect_select'], 16) & ~1
        asp_state = self.aspect['state_offset']
        p1_addr = int(self.cam_rt['preview_stub'], 16) & ~1
        p2_addr = int(self.cam_rt['np3_preview_stub'], 16) & ~1

        def on_sound(uc, a, s, u):
            uc.reg_write(UC_ARM_REG_R0, sound_ret)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        def on_aspect(uc, a, s, u):
            prof = uc.reg_read(UC_ARM_REG_R0)
            uc.mem_write(fx.state + asp_state, struct.pack('<I', prof))
            uc.reg_write(UC_ARM_REG_R0, 1)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        def on_prev(uc, a, s, u):
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        return (
            fx.u.hook_add(UC_HOOK_CODE, on_sound, begin=load_addr, end=load_addr + 4),
            fx.u.hook_add(UC_HOOK_CODE, on_aspect, begin=asp_addr, end=asp_addr + 4),
            fx.u.hook_add(UC_HOOK_CODE, on_prev, begin=p1_addr, end=p1_addr + 4),
            fx.u.hook_add(UC_HOOK_CODE, on_prev, begin=p2_addr, end=p2_addr + 4),
        )

    def _read_cstr(self, fx, addr):
        return bytes(fx.u.mem_read(addr, 32)).split(b'\0', 1)[0].decode('ascii', errors='replace')

    def test_binds_all_nine_modules_and_32_profiles(self):
        self.assertEqual(self.cam_rt['bound_modules'],
                         ['plut', 'np3', 'skin', 'aspect', 'hal', 'soft', 'grain', 'stamp', 'sound'])
        self.assertEqual(self.cam_rt['total_profiles'], 32)
        self.assertEqual(len(self.cam['settings_items']), 12)
        self.assertIn('reset_defaults', self.cam['settings_items'])
        self.assertIn('shutter_vol', self.cam['settings_items'])

    def test_autosave_pause_resume_silent_ownership_wm_cycle_and_boundary_guard(self):
        files = {host.NAMES_CAMERA_PATH: b'C01=DAILY\r\nF01=MYPORTRA\r\n'}
        props = {0x57B: 0}
        fx = self._fixture(files, properties=props)
        hooks = self._stub_hooks(fx)
        cbase = self.cam['state_offset']
        try:
            self.assertEqual(self._read_cstr(fx, fx.call(self.cam_name_ptr, (0,))), 'DAILY')
            self.assertEqual(self._read_cstr(fx, fx.call(self.cam_name_ptr, (16,))), 'MYPORTRA')

            # 1) Apply Cloud 0 (Filmic, shutter_en=0) -> silent 0x57B stays 0, wm_style=0
            self.assertEqual(fx.call(self.cam_apply, (0, 0)), 1)
            self.assertEqual(fx.word(cbase) & 0xFF, 0)
            self.assertEqual(fx.word(self.np3['state_offset']), 1)
            self.assertEqual(fx.word(self.plut['state_offset']), 0)
            self.assertEqual(fx.word(cbase + 24), 0)
            self.assertEqual(props[0x57B], 0)
            self.assertIn(host.CAMS_CFG_CAMERA_PATH, files)

            # 2) Decision 3 WM cycle on Cloud 0 (default_wm_style = 2 = Cloud)
            fx.call(self.cam_cycle_wm, ())
            self.assertEqual(fx.word(cbase + 24), wm_host.WM_STYLE_CLOUD)
            fx.call(self.cam_cycle_wm, ())
            self.assertEqual(fx.word(cbase + 24), wm_host.WM_STYLE_LEICA)

            # 3) Apply Film 16 (Portra 400, shutter_en=1) -> auto-saves Cloud 0 wm_style=Leica, sets silent=1 & owns it
            self.assertEqual(fx.call(self.cam_apply, (16, 0)), 1)
            self.assertEqual(fx.word(cbase) & 0xFF, 16)
            self.assertEqual(fx.word(self.plut['state_offset']), 1)
            self.assertEqual(fx.word(self.np3['state_offset']), 0)
            self.assertEqual(fx.word(cbase + 24), wm_host.WM_STYLE_KODAK)
            self.assertEqual(props[0x57B], 0)

            # 4) WYSIWYG tweak on Film 16: change vignette to 3, sync -> persists across switch & reboot
            fx.u.mem_write(fx.state + cbase + 296, struct.pack('<I', 3))
            self.assertEqual(fx.call(self.cam_sync, ()), 1)
            saved_cfg = host.unpack_cams_cfg(files[host.CAMS_CFG_CAMERA_PATH])
            p16 = host.unpack_profile_words(*saved_cfg['profiles_words'][16], profile_id=16)
            self.assertEqual(p16.vignette, 3)

            # 5) Pause -> clears all effects & restores silent 0x57B back to 0 (owned)
            self.assertEqual(fx.call(self.cam_pause, (0, 0)), 1)
            self.assertTrue(fx.word(cbase) & host.FLAG_PAUSED)
            self.assertEqual(fx.word(self.plut['state_offset']), 0)
            self.assertEqual(fx.word(self.np3['state_offset']), 0)
            self.assertEqual(fx.word(cbase + 24), 0)
            self.assertEqual(fx.word(cbase + 296), 0)
            self.assertEqual(props[0x57B], 0)

            # 6) Resume -> restores Film 16 with vignette=3 and keeps silent=0 (hotshoe flash unlocked)
            self.assertEqual(fx.call(self.cam_resume, (0, 0)), 1)
            self.assertEqual(fx.word(cbase) & 0xFF, 16)
            self.assertEqual(fx.word(cbase + 296), 3)
            self.assertEqual(props[0x57B], 0)

            # 7) Reset current -> restores Film 16 vignette back to factory default 0
            self.assertEqual(fx.call(self.cam_reset, (0, 0)), 1)
            self.assertEqual(fx.word(cbase + 296), 0)

            # 8) Decision 4 boundary guard: on Film 16, manually turn off LUT -> auto-exits without corrupting slot 16
            fx.u.mem_write(fx.state + self.plut['state_offset'], struct.pack('<I', 0))
            self.assertEqual(fx.call(self.cam_sync, ()), 2)
            self.assertEqual(fx.word(cbase) & 0xFF, host.PROFILE_NONE)
            after_cfg = host.unpack_cams_cfg(files[host.CAMS_CFG_CAMERA_PATH])
            p16_after = host.unpack_profile_words(*after_cfg['profiles_words'][16], profile_id=16)
            self.assertEqual(p16_after.lut_slot, 1)

            # 9) User-owned silent mode: if user already had 0x57B=1, pause must NOT turn it off
            props2 = {0x57B: 1}
            fx2 = self._fixture({}, properties=props2)
            hooks2 = self._stub_hooks(fx2)
            try:
                self.assertEqual(fx2.call(self.cam_apply, (16, 0)), 1)
                self.assertEqual(props2[0x57B], 1)
                self.assertEqual(fx2.call(self.cam_pause, (0, 0)), 1)
                self.assertEqual(props2[0x57B], 1)
            finally:
                for h in hooks2:
                    fx2.u.hook_del(h)
        finally:
            for h in hooks:
                fx.u.hook_del(h)


if __name__ == '__main__':
    unittest.main()
