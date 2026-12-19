# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host schema, 5-custom + 6-cloud + 7-film-camera preset library, and WL.CFG codec.

Profile IDs (zero-gap, displayed in exact order):
  0..4   : Custom 1..Custom 5 (renamable via Z30/CAM_NAMES.TXT; choose Photo LUT or NP3)
  5..10  : 6 Nikon Imaging Cloud (.NP3 Direct-ISP) presets (Z30/NP3/B01..B06.YF4)
  11..17 : 7 Curated Virtual Film Camera presets (Z30/LUT/LUT01..16.YF4)

Mutual exclusion rule:
  A profile uses EITHER Photo LUT (lut_slot 1..16, np3_slot == 0)
  OR Cloud Color NP3 (np3_slot 1..16, lut_slot == 0), never both.

WL.CFG layout (SCHEMA_VERSION = 3):
  WCP1 (0x31504357): w0 = active_id | FLAG_MODIFIED | (version << 16),
                     w1,w2 = Custom 1,
                     w3 = wm_enabled | WM_VALID_BIT | (wm_pos << 2)
  WCP2 (0x32504357): w0,w1 = Custom 2, w2,w3 = Custom 3
  WCP3 (0x33504357): w0,w1 = Custom 4, w2,w3 = Custom 5

Bit packing (w1, w2):
  w1: [4:0]   lut_slot (0..16)
      [6:5]   lut_strength (0..3)
      [8:7]   halation (0..3)
      [10:9]  grain_style (0..2)
      [13:11] grain_strength_code (0..5)
      [14]    grain_nef (0..1)
      [16:15] soft_style (0..2)
      [18:17] soft_level (0..2)
      [23:19] np3_slot (0..16)
      [25:24] skin_level (0..3)
      [28:26] aspect_idx (0..6)
      [30:29] vignette (0..3)
  w2: [2:0]   stamp_mode (0..5)
      [5:3]   stamp_style (0..7)
      [6]     shutter_en (0..1)
      [9:7]   shutter_idx (0..4)
      [12:10] shutter_volume (0..5)
      [14:13] leak_mode (0..3)
      [16:15] frame_mode (0..2)
"""
from __future__ import annotations

from dataclasses import dataclass

from .date_stamp import COLORS as STAMP_COLORS, FORMATS as STAMP_FORMATS, GLOW_FLAG as STAMP_GLOW_FLAG, STYLE_MAX as STAMP_STYLE_MAX
from .film_finish import FRAME_NAMES, LEAK_NAMES, VIGNETTE_NAMES
from .film_grain import STRENGTH_ORDER as GRAIN_STRENGTH_ORDER, STRENGTHS as GRAIN_STRENGTHS, STYLES as GRAIN_STYLES
from .halation import STRENGTHS as HALATION_STRENGTHS
from .skin_soften import LEVELS as SKIN_LEVELS
from .soft_focus import LEVELS as SOFT_LEVELS, STYLES as SOFT_STYLES

MAGIC = 0x31504357   # 'WCP1'
MAGIC2 = 0x32504357  # 'WCP2'
MAGIC3 = 0x33504357  # 'WCP3'
SCHEMA_VERSION = 3

CUSTOM_COUNT = 5
CLOUD_COUNT = 6
FILM_COUNT = 7
CLOUD_START = CUSTOM_COUNT                   # 5
FILM_START = CUSTOM_COUNT + CLOUD_COUNT      # 11
PRESET_START = CLOUD_START                   # 5
RENAMABLE_COUNT = CUSTOM_COUNT + CLOUD_COUNT # 11 (Custom 1..5 + Cloud 1..6 via Z30/CAM_NAMES.TXT)

PROFILE_CUSTOM_1 = 0
PROFILE_CUSTOM_2 = 1
PROFILE_CUSTOM_3 = 2
PROFILE_CUSTOM_4 = 3
PROFILE_CUSTOM_5 = 4
PROFILE_CUSTOM = PROFILE_CUSTOM_1

PROFILE_CLOUD_PORTRAIT = 5
PROFILE_CLOUD_STREET = 6
PROFILE_CLOUD_VIVID = 7
PROFILE_CLOUD_CINE = 8
PROFILE_CLOUD_NIGHT = 9
PROFILE_CLOUD_MONO = 10

PROFILE_PORTRA_400 = 11
PROFILE_GOLD_200 = 12
PROFILE_V3_500T = 13
PROFILE_CLASSIC_NEG = 14
PROFILE_VELVIA_100 = 15
PROFILE_HP5_400 = 16
PROFILE_GR3_POS = 17
PROFILE_NONE = 0xFF

FLAG_MODIFIED = 1 << 8
WM_VALID_BIT = 1 << 1
WM_POS_SHIFT = 2
WM_POS_MASK = 0xF
FF_VALID_BIT = 1 << 6
FF_VIG_SHIFT = 7
FF_LEAK_SHIFT = 9
FF_FRAME_SHIFT = 11

WM_POS_BL = 0
WM_POS_BC = 1
WM_POS_BR = 2
WM_POS_TL = 3
WM_POS_TC = 4
WM_POS_TR = 5
WM_POS_ML = 6
WM_POS_MR = 7
WM_POS_COUNT = 8

WM_POS_LABELS: tuple[tuple[str, tuple[str, str]], ...] = (
    ('Bottom-Left',   ('左下角', '左下角')),
    ('Bottom-Center', ('底部居中', '底部居中')),
    ('Bottom-Right',  ('右下角', '右下角')),
    ('Top-Left',      ('左上角', '左上角')),
    ('Top-Center',    ('顶部居中', '頂部居中')),
    ('Top-Right',     ('右上角', '右上角')),
    ('Mid-Left',      ('左侧居中', '左側居中')),
    ('Mid-Right',     ('右侧居中', '右側居中')),
)

ASPECT_COUNT = 7
ASPECT_NAMES = ('3:2', '4:3', '5:4', '2:1', '2.35:1', '2.39:1', '65:24')

CUSTOM_NAME_MAX_LEN = 16
CUSTOM_NAME_STRIDE = 20
NAMES_CAMERA_PATH = 'A:\\Z30\\CAM_NAMES.TXT'
NAMES_FALLBACK_PATH = 'A:\\CAM_NAMES.TXT'

# Shutter volume index -> percentage (matches features/sound/layout.py).
SHUTTER_VOLUMES = (100, 150, 200, 25, 50, 75)
SHUTTER_VOL_BY_PCT = {pct: idx for idx, pct in enumerate(SHUTTER_VOLUMES)}

# Film grain strength code (0..5) -> physical strength (1..6).
GRAIN_CODE_BY_STRENGTH = {s: idx for idx, s in enumerate(GRAIN_STRENGTH_ORDER)}

LUT_STRENGTH_PCTS = (100, 75, 50, 25)
SHUTTER_SLOTS = 5
LUT_SLOTS = 16
NP3_SLOTS = 16

DEFAULT_CUSTOM_NAMES = tuple(f'Custom {i + 1}' for i in range(CUSTOM_COUNT))
DEFAULT_CUSTOM_ZH = tuple(f'自定义 {i + 1}' for i in range(CUSTOM_COUNT))


@dataclass(frozen=True)
class CameraProfile:
    id: int
    slug: str
    name: str
    zh: str
    lut_slot: int = 0             # 0=OFF, 1..16 (mutually exclusive with np3_slot)
    lut_strength: int = 0         # 0=100%, 1=75%, 2=50%, 3=25%
    np3_slot: int = 0             # 0=OFF, 1..16 (mutually exclusive with lut_slot)
    skin_level: int = 0           # 0=OFF, 1=Low, 2=Mid, 3=Strong
    aspect_idx: int = 0           # 0=3:2, 1=4:3, 2=5:4, 3=2:1, 4=2.35:1, 5=2.39:1, 6=65:24
    halation: int = 0             # 0=OFF, 1=Low, 2=Medium, 3=High
    grain_style: int = 0          # 0=OFF, 1=FUJI400, 2=HP5
    grain_strength_code: int = 0  # 0..5 -> STRENGTH_ORDER (3,4,5,6,1,2)
    grain_nef: int = 0            # 0/1
    soft_style: int = 0           # 0=OFF, 1=White, 2=Black
    soft_level: int = 0           # 0=Low, 1=Mid, 2=High
    vignette: int = 0             # 0=OFF, 1=Low, 2=Mid, 3=High
    leak_mode: int = 0            # 0=OFF, 1=Subtle, 2=Warm, 3=Random
    frame_mode: int = 0           # 0=OFF, 1=Bar, 2=Polaroid
    stamp_mode: int = 0           # 0=OFF, 1=Y M D, 2=Y M D H:M, 3=M D Y, 4=D M Y, 5=D H:M
    stamp_style: int = 0          # color index | STAMP_GLOW_FLAG
    shutter_en: int = 1           # 0/1
    shutter_idx: int = 0          # 0..4
    shutter_volume: int = 0       # 0..5 (0=100%, 5=75%)
    lut_hint: str = ''            # informational builtin LUT / NP3 recipe hint


def validate_profile(p: CameraProfile) -> CameraProfile:
    if not (0 <= p.lut_slot <= LUT_SLOTS):
        raise ValueError(f'lut_slot out of range: {p.lut_slot}')
    if not (0 <= p.np3_slot <= NP3_SLOTS):
        raise ValueError(f'np3_slot out of range: {p.np3_slot}')
    if p.lut_slot and p.np3_slot:
        raise ValueError(f'lut_slot ({p.lut_slot}) and np3_slot ({p.np3_slot}) are mutually exclusive')
    if not (0 <= p.lut_strength < len(LUT_STRENGTH_PCTS)):
        raise ValueError(f'lut_strength out of range: {p.lut_strength}')
    if not (0 <= p.skin_level < len(SKIN_LEVELS)):
        raise ValueError(f'skin_level out of range: {p.skin_level}')
    if not (0 <= p.aspect_idx < ASPECT_COUNT):
        raise ValueError(f'aspect_idx out of range: {p.aspect_idx}')
    if not (0 <= p.halation < len(HALATION_STRENGTHS)):
        raise ValueError(f'halation out of range: {p.halation}')
    if not (0 <= p.grain_style < len(GRAIN_STYLES)):
        raise ValueError(f'grain_style out of range: {p.grain_style}')
    if not (0 <= p.grain_strength_code < GRAIN_STRENGTHS):
        raise ValueError(f'grain_strength_code out of range: {p.grain_strength_code}')
    if p.grain_nef not in (0, 1):
        raise ValueError(f'grain_nef out of range: {p.grain_nef}')
    if not (0 <= p.soft_style < len(SOFT_STYLES)):
        raise ValueError(f'soft_style out of range: {p.soft_style}')
    if not (0 <= p.soft_level < len(SOFT_LEVELS)):
        raise ValueError(f'soft_level out of range: {p.soft_level}')
    if not (0 <= p.vignette < len(VIGNETTE_NAMES)):
        raise ValueError(f'vignette out of range: {p.vignette}')
    if not (0 <= p.leak_mode < len(LEAK_NAMES)):
        raise ValueError(f'leak_mode out of range: {p.leak_mode}')
    if not (0 <= p.frame_mode < len(FRAME_NAMES)):
        raise ValueError(f'frame_mode out of range: {p.frame_mode}')
    if not (0 <= p.stamp_mode <= len(STAMP_FORMATS)):
        raise ValueError(f'stamp_mode out of range: {p.stamp_mode}')
    if not (0 <= p.stamp_style <= STAMP_STYLE_MAX):
        raise ValueError(f'stamp_style out of range: {p.stamp_style}')
    if p.shutter_en not in (0, 1):
        raise ValueError(f'shutter_en out of range: {p.shutter_en}')
    if not (0 <= p.shutter_idx < SHUTTER_SLOTS):
        raise ValueError(f'shutter_idx out of range: {p.shutter_idx}')
    if not (0 <= p.shutter_volume < len(SHUTTER_VOLUMES)):
        raise ValueError(f'shutter_volume out of range: {p.shutter_volume}')
    return p


DEFAULT_CUSTOMS: tuple[CameraProfile, ...] = (
    CameraProfile(id=0, slug='custom-1', name='Custom 1', zh='自定义 1', lut_slot=16, lut_hint='airy-day'),
    CameraProfile(id=1, slug='custom-2', name='Custom 2', zh='自定义 2', lut_slot=3,  lut_hint='spektra-pro400h'),
    CameraProfile(id=2, slug='custom-3', name='Custom 3', zh='自定义 3', lut_slot=4,  lut_hint='spektra-v3-250d'),
    CameraProfile(id=3, slug='custom-4', name='Custom 4', zh='自定义 4', lut_slot=14, lut_hint='cold-white-portrait'),
    CameraProfile(id=4, slug='custom-5', name='Custom 5', zh='自定义 5', lut_slot=15, lut_hint='cinema-teal'),
)
DEFAULT_CUSTOM = DEFAULT_CUSTOMS[0]

# 6 Nikon Imaging Cloud (.NP3 Direct-ISP) presets (IDs 5..10): lut_slot=0, np3_slot=1..6
CLOUD_PROFILES: tuple[CameraProfile, ...] = (
    CameraProfile(
        id=PROFILE_CLOUD_PORTRAIT, slug='cloud-portrait', name='Cloud Portrait', zh='云创 清透人像',
        np3_slot=1, skin_level=1, soft_style=1, soft_level=0, halation=1,
        shutter_en=1, shutter_idx=2, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='ClrPortrait_TSakai.NP3',
    ),
    CameraProfile(
        id=PROFILE_CLOUD_STREET, slug='cloud-street', name='Cloud Street', zh='云创 复古街拍',
        np3_slot=2, aspect_idx=1, vignette=1,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
        shutter_en=1, shutter_idx=3, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='FilmPop_Leno.NP3',
    ),
    CameraProfile(
        id=PROFILE_CLOUD_VIVID, slug='cloud-vivid', name='Cloud Vivid', zh='云创 极清直出',
        np3_slot=3,  # Pure 0 ms hardware Direct-ISP: all post-hooks OFF
        shutter_en=1, shutter_idx=0, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='CRYSClear_Eisuke.NP3',
    ),
    CameraProfile(
        id=PROFILE_CLOUD_CINE, slug='cloud-cine', name='Cloud Cine', zh='云创 电影青橙',
        np3_slot=4, aspect_idx=5, soft_style=2, soft_level=0, halation=2, vignette=1,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
        shutter_en=1, shutter_idx=4, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='CineBias-TC.NP3',
    ),
    CameraProfile(
        id=PROFILE_CLOUD_NIGHT, slug='cloud-night', name='Cloud Night', zh='云创 霓虹夜景',
        np3_slot=5, aspect_idx=3, soft_style=2, soft_level=0, halation=2, vignette=2,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        shutter_en=1, shutter_idx=4, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='NeonGlow_BrandonW.NP3',
    ),
    CameraProfile(
        id=PROFILE_CLOUD_MONO, slug='cloud-mono', name='Cloud Mono', zh='云创 纪实黑白',
        np3_slot=6, aspect_idx=6, halation=0, vignette=2,
        grain_style=2, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        shutter_en=1, shutter_idx=3, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='BritFilmBW_Vincent.NP3',
    ),
)

# 7 Curated Virtual Film Camera presets (IDs 11..17): np3_slot=0, full 65^3 DLTP v5 LUT
FILM_PROFILES: tuple[CameraProfile, ...] = (
    CameraProfile(
        id=PROFILE_PORTRA_400, slug='portra-400', name='Portra 400', zh='柯达 Portra 400',
        lut_slot=1, lut_strength=0, skin_level=1, soft_style=1, soft_level=0, halation=1,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        vignette=0, leak_mode=0, frame_mode=1,  # Gallery white bottom bar
        shutter_en=1, shutter_idx=2, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='spektra-portra-400',
    ),
    CameraProfile(
        id=PROFILE_GOLD_200, slug='gold-200', name='Gold 200', zh='柯达 Gold 200',
        lut_slot=2, lut_strength=0, halation=2,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
        vignette=1, leak_mode=1, frame_mode=2,  # Subtle leak + Polaroid frame
        stamp_mode=1, stamp_style=0 | STAMP_GLOW_FLAG,
        shutter_en=1, shutter_idx=1, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='spektra-gold-200',
    ),
    CameraProfile(
        id=PROFILE_V3_500T, slug='v3-500t', name='Vision3 500T', zh='柯达 Vision3 500T',
        lut_slot=6, lut_strength=0, aspect_idx=5, soft_style=2, soft_level=0, halation=3,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[3],
        vignette=1, leak_mode=2, frame_mode=0,  # Warm film burn + full 2.39:1 frame
        shutter_en=1, shutter_idx=4, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='spektra-v3-500t',
    ),
    CameraProfile(
        id=PROFILE_CLASSIC_NEG, slug='classic-neg', name='Classic Neg', zh='富士 Classic Neg',
        lut_slot=11, lut_strength=0, aspect_idx=1, halation=1,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        vignette=2, leak_mode=0, frame_mode=1,  # Mid vignette + gallery white bar
        stamp_mode=3, stamp_style=1,  # M D Y, Red
        shutter_en=1, shutter_idx=3, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='fuji-nc',
    ),
    CameraProfile(
        id=PROFILE_VELVIA_100, slug='velvia-100', name='Velvia 100', zh='富士 Velvia 100',
        lut_slot=5, lut_strength=0, halation=0,
        grain_style=0, grain_strength_code=0,
        vignette=0, leak_mode=0, frame_mode=0,  # Clean slide film
        shutter_en=1, shutter_idx=0, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='spektra-velvia-100',
    ),
    CameraProfile(
        id=PROFILE_HP5_400, slug='hp5-400', name='HP5 400', zh='伊尔福 HP5 400',
        lut_slot=13, lut_strength=0, aspect_idx=2, halation=0,  # Force-OFF warm halation on B&W
        grain_style=2, grain_strength_code=GRAIN_CODE_BY_STRENGTH[3],
        vignette=2, leak_mode=0, frame_mode=1,  # 5:4 silver-gelatin gallery bar
        shutter_en=1, shutter_idx=3, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='ricoh-gr3-hibw',
    ),
    CameraProfile(
        id=PROFILE_GR3_POS, slug='gr3-positive', name='GR3 Positive', zh='理光 GR3 正片',
        lut_slot=12, lut_strength=0, aspect_idx=1, halation=0,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
        vignette=1, leak_mode=0, frame_mode=0,  # Crisp street positive
        shutter_en=1, shutter_idx=3, shutter_volume=SHUTTER_VOL_BY_PCT[100],
        lut_hint='ricoh-gr3-p',
    ),
)

BUILTIN_PROFILES: tuple[CameraProfile, ...] = CLOUD_PROFILES + FILM_PROFILES

for _prof in (*DEFAULT_CUSTOMS, *BUILTIN_PROFILES):
    validate_profile(_prof)

PROFILE_COUNT = len(BUILTIN_PROFILES)          # 13 (6 cloud + 7 film)
TOTAL_PROFILES = CUSTOM_COUNT + PROFILE_COUNT  # 18
PROFILE_NAMES = DEFAULT_CUSTOM_NAMES + tuple(p.name for p in BUILTIN_PROFILES)
VALID_ACTIVE_IDS = frozenset((*range(TOTAL_PROFILES), PROFILE_NONE))


def pack_profile_words(p: CameraProfile) -> tuple[int, int]:
    """Pack a CameraProfile into the two uint32 payload words (w1, w2)."""
    validate_profile(p)
    w1 = (
        (p.lut_slot & 0x1F)
        | ((p.lut_strength & 0x3) << 5)
        | ((p.halation & 0x3) << 7)
        | ((p.grain_style & 0x3) << 9)
        | ((p.grain_strength_code & 0x7) << 11)
        | ((p.grain_nef & 0x1) << 14)
        | ((p.soft_style & 0x3) << 15)
        | ((p.soft_level & 0x3) << 17)
        | ((p.np3_slot & 0x1F) << 19)
        | ((p.skin_level & 0x3) << 24)
        | ((p.aspect_idx & 0x7) << 26)
        | ((p.vignette & 0x3) << 29)
    )
    w2 = (
        (p.stamp_mode & 0x7)
        | ((p.stamp_style & 0x7) << 3)
        | ((p.shutter_en & 0x1) << 6)
        | ((p.shutter_idx & 0x7) << 7)
        | ((p.shutter_volume & 0x7) << 10)
        | ((p.leak_mode & 0x3) << 13)
        | ((p.frame_mode & 0x3) << 15)
    )
    return w1, w2


def unpack_profile_words(w1: int, w2: int, *, profile_id: int = PROFILE_CUSTOM_1) -> CameraProfile:
    """Decode (w1, w2) into a validated CameraProfile."""
    is_custom = 0 <= profile_id < CUSTOM_COUNT
    lut_slot = w1 & 0x1F
    np3_slot = (w1 >> 19) & 0x1F
    if lut_slot and np3_slot:
        np3_slot = 0  # safety: Photo LUT takes precedence if corrupt record sets both
    p = CameraProfile(
        id=profile_id,
        slug=f'custom-{profile_id + 1}' if is_custom else f'profile-{profile_id}',
        name=f'Custom {profile_id + 1}' if is_custom else f'Profile {profile_id}',
        zh=f'自定义 {profile_id + 1}' if is_custom else f'相机 {profile_id}',
        lut_slot=lut_slot,
        lut_strength=(w1 >> 5) & 0x3,
        halation=(w1 >> 7) & 0x3,
        grain_style=(w1 >> 9) & 0x3,
        grain_strength_code=(w1 >> 11) & 0x7,
        grain_nef=(w1 >> 14) & 0x1,
        soft_style=(w1 >> 15) & 0x3,
        soft_level=(w1 >> 17) & 0x3,
        np3_slot=np3_slot,
        skin_level=(w1 >> 24) & 0x3,
        aspect_idx=(w1 >> 26) & 0x7,
        vignette=(w1 >> 29) & 0x3,
        stamp_mode=w2 & 0x7,
        stamp_style=(w2 >> 3) & 0x7,
        shutter_en=(w2 >> 6) & 0x1,
        shutter_idx=(w2 >> 7) & 0x7,
        shutter_volume=(w2 >> 10) & 0x7,
        leak_mode=(w2 >> 13) & 0x3,
        frame_mode=(w2 >> 15) & 0x3,
    )
    validate_profile(p)
    return p


def pack_wm_word(enabled: bool = True, pos: int = WM_POS_BL,
                 *, vig: int | None = None, leak: int | None = None, frame: int | None = None) -> int:
    if not (0 <= pos < WM_POS_COUNT):
        raise ValueError(f'Invalid watermark position: {pos}')
    w = (1 if enabled else 0) | WM_VALID_BIT | (pos << WM_POS_SHIFT)
    if vig is not None and leak is not None and frame is not None:
        w |= FF_VALID_BIT | ((vig & 3) << FF_VIG_SHIFT) | ((leak & 3) << FF_LEAK_SHIFT) | ((frame & 3) << FF_FRAME_SHIFT)
    return w


def unpack_wm_word(w3: int) -> tuple[bool, int]:
    if not (w3 & WM_VALID_BIT):
        return True, WM_POS_BL
    pos = (w3 >> WM_POS_SHIFT) & WM_POS_MASK
    if pos >= WM_POS_COUNT:
        pos = WM_POS_BL
    return bool(w3 & 1), pos


def unpack_ff_from_w3(w3: int) -> tuple[int, int, int] | None:
    if not (w3 & FF_VALID_BIT):
        return None
    vig = (w3 >> FF_VIG_SHIFT) & 3
    leak = (w3 >> FF_LEAK_SHIFT) & 3
    frame = (w3 >> FF_FRAME_SHIFT) & 3
    if frame > 2:
        frame = 0
    return vig, leak, frame


def pack_record(active_id: int, custom: CameraProfile = DEFAULT_CUSTOM, *, modified: bool = False,
                wm_enabled: bool = True, wm_pos: int = WM_POS_BL) -> tuple[int, int, int, int]:
    if active_id not in VALID_ACTIVE_IDS:
        raise ValueError(f'Invalid active_id: {active_id}')
    w0 = (active_id & 0xFF) | (FLAG_MODIFIED if modified else 0) | (SCHEMA_VERSION << 16)
    w1, w2 = pack_profile_words(custom)
    w3 = pack_wm_word(wm_enabled, wm_pos)
    return w0, w1, w2, w3


def pack_records(active_id: int, customs: tuple[CameraProfile, ...] = DEFAULT_CUSTOMS, *,
                 modified: bool = False, wm_enabled: bool = True,
                 wm_pos: int = WM_POS_BL) -> dict[int, tuple[int, int, int, int]]:
    if len(customs) != CUSTOM_COUNT:
        raise ValueError(f'Expected {CUSTOM_COUNT} custom profiles, got {len(customs)}')
    wcp1 = pack_record(active_id, customs[0], modified=modified, wm_enabled=wm_enabled, wm_pos=wm_pos)
    c2w1, c2w2 = pack_profile_words(customs[1])
    c3w1, c3w2 = pack_profile_words(customs[2])
    c4w1, c4w2 = pack_profile_words(customs[3])
    c5w1, c5w2 = pack_profile_words(customs[4])
    return {
        MAGIC: wcp1,
        MAGIC2: (c2w1, c2w2, c3w1, c3w2),
        MAGIC3: (c4w1, c4w2, c5w1, c5w2),
    }


def unpack_record(words: tuple[int, int, int, int]) -> tuple[int, bool, CameraProfile]:
    """Decode WCP1; transparently accepts legacy v1/v2 records."""
    w0, w1, w2, _w3 = words
    version = (w0 >> 16) & 0xFFFF
    if version not in (1, 2, SCHEMA_VERSION):
        raise ValueError(f'Unsupported camera profile schema version: {version}')
    active_id = w0 & 0xFF
    if version == 1:
        active_id = PROFILE_CUSTOM_1 if active_id == 15 else (active_id if active_id in VALID_ACTIVE_IDS else PROFILE_NONE)
    if active_id not in VALID_ACTIVE_IDS:
        raise ValueError(f'Invalid active_id: {active_id}')
    modified = bool(w0 & FLAG_MODIFIED)
    custom = unpack_profile_words(w1, w2, profile_id=PROFILE_CUSTOM_1)
    return active_id, modified, custom


def parse_cam_names(raw: bytes | str) -> list[str]:
    """Parse Z30/CAM_NAMES.TXT matching modules/camera_profile/camera_profile.c.

    Supports UTF-8 BOM, CRLF/LF, '#' comment lines, '1=Name' / '1:Name' (1..11)
    and positional non-empty lines for Custom 1..5 + Cloud 1..6.
    """
    if isinstance(raw, bytes):
        if raw.startswith(b'\xef\xbb\xbf'):
            raw = raw[3:]
        text = raw.decode('latin-1')
    else:
        text = raw.lstrip('\ufeff')
    names = list(PROFILE_NAMES[:RENAMABLE_COUNT])
    seq = 0
    for line in text.replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        idx = None
        val = s
        for sep in ('=', ':'):
            if sep in s:
                left, right = s.split(sep, 1)
                left_s = left.strip()
                if left_s.isdigit():
                    n = int(left_s)
                    if 1 <= n <= RENAMABLE_COUNT:
                        idx = n - 1
                        val = right.strip()
                        break
        if idx is None:
            if seq >= RENAMABLE_COUNT:
                continue
            idx = seq
            seq += 1
        cleaned = ''.join(ch for ch in val if 0x20 <= ord(ch) <= 0x7E).strip()
        if cleaned:
            names[idx] = cleaned[:CUSTOM_NAME_MAX_LEN]
    return names


def default_cam_names_template() -> str:
    """Human-friendly starter template written to Z30/CAM_NAMES.TXT."""
    lines = [
        '# HaloLab Z30 Camera Profile Names (Custom 1..5 + Cloud 1..6)',
        '# Edit after "=" using printable ASCII (max 16 chars).',
        '# Delete a line or leave blank to keep the default name.',
        '# Custom slots 1..5:',
    ]
    for i in range(CUSTOM_COUNT):
        lines.append(f'{i + 1}={DEFAULT_CUSTOM_NAMES[i]}')
    lines.append('# Nikon Imaging Cloud (.NP3) slots 6..11 (B01..B06.YF4):')
    for j, p in enumerate(CLOUD_PROFILES):
        lines.append(f'{CUSTOM_COUNT + j + 1}={p.name}')
    return '\n'.join(lines) + '\n'


def summary_line(p: CameraProfile) -> str:
    color = f'LUT{p.lut_slot:02d}@{LUT_STRENGTH_PCTS[p.lut_strength]}%' if p.lut_slot else (
        f'NP3 B{p.np3_slot:02d}' if p.np3_slot else 'Stock'
    )
    skin = f'Skin={SKIN_LEVELS[p.skin_level]}'
    asp = f'Asp={ASPECT_NAMES[p.aspect_idx]}'
    vig = f'Vig={VIGNETTE_NAMES[p.vignette]}'
    lk = f'Leak={LEAK_NAMES[p.leak_mode]}'
    fr = f'Frm={FRAME_NAMES[p.frame_mode]}'
    hal = f'Hal={HALATION_STRENGTHS[p.halation]}'
    return f'{p.name}: {color} | {asp} | {skin} | {hal} | {vig} | {lk} | {fr}'
