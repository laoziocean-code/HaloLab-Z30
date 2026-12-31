# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host schema, 32-cloud + 32-film (64 total) virtual camera library, and WL-CAMS.CFG codec (v5).

Profile IDs (zero-gap, 64 total, 4 groups x 8 per engine, mutually exclusive at runtime):
  0..31  : 32 Nikon Imaging Cloud (.NP3 Direct-ISP) cameras (Z30/NP3/B01..B32.YF4)
           Groups: [0..7] Film Texture, [8..15] JP Fresh, [16..23] Cinema, [24..31] Street & B&W
  32..63 : 32 Virtual Film Cameras (Z30/LUT/LUT01..32.YF4, strictly in physical slot order)
           Groups: [32..39] Kodak Warm, [40..47] Fuji JP, [48..55] Cinema & Wide, [56..63] B&W & Street

Bit packing (w1, w2) — 100% backward compatible with v4 when high w2 bits are 0:
  w1: [4:0]   lut_slot low 5 bits (bit 5 in w2[26] -> 0..63, valid 0..32)
      [6:5]   lut_strength low 2 bits (bits 3:2 in w2[30:29] -> 0..15, valid 0..9 = 100%..10%)
      [8:7]   halation (0..3)
      [10:9]  grain_style low 2 bits (bit 2 in w2[21] -> 0..4)
      [13:11] grain_strength_code (0..5)
      [14]    grain_nef (0..1)
      [16:15] soft_style (0..2)
      [18:17] soft_level (0..2)
      [23:19] np3_slot low 5 bits (bit 5 in w2[27] -> 0..63, valid 0..32)
      [25:24] skin_level (0..3)
      [28:26] aspect_idx (0..6)
      [30:29] vignette (0..3)
  w2: [2:0]   stamp_mode (0..5)
      [5:3]   stamp_style (0..7)
      [6]     shutter_en (0..1)
      [9:7]   shutter_idx (0..4)
      [12:10] shutter_volume (0..5)
      [14:13] leak_mode low 2 bits (bit 2 in w2[28] -> 0..4)
      [16:15] frame_mode low 2 bits (bit 2 in w2[25] -> 0..4)
      [20:17] wm_style (0..11)
      [21]    grain_style bit 2
      [22]    wm_exif_on
      [23]    wm_date_on
      [24]    wm_split_set
      [25]    frame_mode bit 2
      [26]    lut_slot bit 5 (for slot 32)
      [27]    np3_slot bit 5 (for slot 32)
      [28]    leak_mode bit 2 (for 4-mode 35mm organic burn)
      [30:29] lut_strength bits 3:2 (for 10-step strength 0..9)

Z30/WL-CAMS.CFG v2 layout (548 bytes, little-endian; v1 364-byte files auto-migrate):
  +0   (16 B): Header: magic='WLCM' (0x4D434C57), version=2, ctrl, last_ids
  +16  (16 B): Pause snapshot: saved_w1, saved_w2, saved_active_id, valid_magic='PAUS' (0x53554150)
  +32 (512 B): profiles[64] x (w1, w2)
  +544  (4 B): checksum (~xor of all preceding 136 u32 words) & 0xFFFFFFFF
"""
from __future__ import annotations

from dataclasses import dataclass
import struct

from .cam_watermark import (
    WM_STYLE_ARRI,
    WM_STYLE_CLOUD,
    WM_STYLE_COUNT,
    WM_STYLE_FUJI,
    WM_STYLE_HALOLAB,
    WM_STYLE_HASSY,
    WM_STYLE_ILFORD,
    WM_STYLE_KODAK,
    WM_STYLE_KODAK_RED,
    WM_STYLE_LEICA,
    WM_STYLE_NAMES,
    WM_STYLE_NIKON,
    WM_STYLE_OFF,
    WM_STYLE_RICOH,
    WM_STYLE_ZH,
)
from .date_stamp import FORMATS as STAMP_FORMATS, STYLE_MAX as STAMP_STYLE_MAX
from .film_finish import FRAME_NAMES, LEAK_NAMES, VIGNETTE_NAMES
from .film_grain import STRENGTH_ORDER as GRAIN_STRENGTH_ORDER, STRENGTHS as GRAIN_STRENGTHS, STYLES as GRAIN_STYLES
from .halation import STRENGTHS as HALATION_STRENGTHS
from .skin_soften import LEVELS as SKIN_LEVELS
from .soft_focus import LEVELS as SOFT_LEVELS, STYLES as SOFT_STYLES

# Legacy WL.CFG tag constants kept for migration compatibility.
MAGIC = 0x31504357   # 'WCP1'
MAGIC2 = 0x32504357  # 'WCP2'
MAGIC3 = 0x33504357  # 'WCP3'
SCHEMA_VERSION = 5

# Dedicated WL-CAMS.CFG format (v2 = 548 bytes; v1 = 364 bytes auto-migrated).
CAMS_CFG_MAGIC = 0x4D434C57    # 'WLCM'
CAMS_CFG_VERSION_V1 = 1
CAMS_CFG_BYTES_V1 = 364
CAMS_CFG_VERSION = 2
PAUSE_VALID_MAGIC = 0x53554150 # 'PAUS'
CAMS_CFG_BYTES = 548
CAMS_CFG_WORDS = CAMS_CFG_BYTES // 4
CAMS_CFG_CAMERA_PATH = 'A:\\Z30\\WL-CAMS.CFG'
CAMS_CFG_FALLBACK_PATH = 'A:\\WL-CAMS.CFG'

CLOUD_START = 0
CLOUD_COUNT = 32
FILM_START = 32
FILM_COUNT = 32
GROUP_COUNT = 4
GROUP_SIZE = 8
TOTAL_PROFILES = CLOUD_COUNT + FILM_COUNT  # 64
RENAMABLE_COUNT = TOTAL_PROFILES           # 64
PROFILE_NONE = 0xFF

CLOUD_GROUPS = ('胶片质感', '日系清新', '电影氛围', '街拍复古')
FILM_GROUPS = ('人像美颜', '经典胶片', '风光街拍', '电影氛围')

# Legacy aliases used in existing tests/docs where needed.
CUSTOM_COUNT = 0
PRESET_START = 0

# Control word flags (stored in CS_ACTIVE_ID / WL-CAMS.CFG header.ctrl).
FLAG_MODIFIED = 1 << 8
FLAG_PAUSED = 1 << 9
FLAG_SILENT_TRACKED = 1 << 10
FLAG_SILENT_PREV = 1 << 11
FLAG_SILENT_OWNED = 1 << 12

# Compatibility watermark constants (kept for any legacy import).
WM_VALID_BIT = 1 << 1
WM_POS_SHIFT = 2
WM_POS_MASK = 0xF
FF_VALID_BIT = 1 << 6
FF_VIG_SHIFT = 7
FF_LEAK_SHIFT = 9
FF_FRAME_SHIFT = 11
WM_POS_BL = 0
WM_POS_COUNT = 8

ASPECT_COUNT = 7
ASPECT_NAMES = ('3:2', '4:3', '5:4', '2:1', '2.35:1', '2.39:1', '65:24')

CUSTOM_NAME_MAX_LEN = 16
CUSTOM_NAME_STRIDE = 20
NAMES_CAMERA_PATH = 'A:\\Z30\\CAM_NAMES.TXT'
NAMES_FALLBACK_PATH = 'A:\\CAM_NAMES.TXT'

SHUTTER_VOLUMES = (100, 150, 200, 25, 50, 75)
SHUTTER_VOL_BY_PCT = {pct: idx for idx, pct in enumerate(SHUTTER_VOLUMES)}
GRAIN_CODE_BY_STRENGTH = {s: idx for idx, s in enumerate(GRAIN_STRENGTH_ORDER)}

LUT_STRENGTH_PCTS = (100, 90, 80, 70, 60, 50, 40, 30, 20, 10)
SHUTTER_SLOTS = 5
LUT_SLOTS = 32
NP3_SLOTS = 32


@dataclass(frozen=True)
class CameraProfile:
    id: int
    slug: str
    name: str
    zh: str
    lut_slot: int = 0             # 0=OFF, 1..32 (mutually exclusive with np3_slot)
    lut_strength: int = 0         # 0=100%, 1=90%, ..., 9=10%
    np3_slot: int = 0             # 0=OFF, 1..32 (mutually exclusive with lut_slot)
    skin_level: int = 0           # 0=OFF, 1=Low, 2=Mid, 3=Strong
    aspect_idx: int = 0           # 0=3:2, 1=4:3, 2=5:4, 3=2:1, 4=2.35:1, 5=2.39:1, 6=65:24
    halation: int = 0             # 0=OFF, 1=Low, 2=Medium, 3=High
    grain_style: int = 0          # 0=OFF, 1=FUJI400, 2=HP5, 3=TRIX400, 4=CINE500
    grain_strength_code: int = 0  # 0..5 -> STRENGTH_ORDER (3,4,5,6,1,2)
    grain_nef: int = 0            # 0/1
    soft_style: int = 0           # 0=OFF, 1=White, 2=Black
    soft_level: int = 0           # 0=Low, 1=Mid, 2=High
    vignette: int = 0             # 0=OFF, 1=Low, 2=Mid, 3=High
    leak_mode: int = 0            # 0=OFF, 1=WarmGlow, 2=CrimsonBurn, 3=DualCorner, 4=RandomFilm
    frame_mode: int = 0           # 0=OFF, 1=WhiteBar, 2=BlackBar, 3=Polaroid, 4=FilmFrame
    wm_style: int = WM_STYLE_OFF  # 0=OFF, 1..11=official brand badge
    wm_exif_on: int = 1           # default ON (independent toggle)
    wm_date_on: int = 1           # default ON (independent toggle)
    wm_split_set: int = 1         # 1 = independent badge/EXIF/date control
    default_wm_style: int = WM_STYLE_NIKON  # 1..11 recommended brand (first tap from OFF)
    stamp_mode: int = 0           # deprecated (removed from HaloLab builds)
    stamp_style: int = 0          # color index | STAMP_GLOW_FLAG
    shutter_en: int = 0           # 0/1
    shutter_idx: int = 0          # 0..4
    shutter_volume: int = 0       # 0..5 (0=100%, 5=75%)
    half_sound_mode: int = 0      # 0=follow global, 1=OFF, 2=HALF.WAV, 3=follow shutter_idx
    lut_hint: str = ''            # source asset rel_path inside Studio presets_library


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
    if not (0 <= p.wm_style <= WM_STYLE_COUNT):
        raise ValueError(f'wm_style out of range: {p.wm_style}')
    if not (1 <= p.default_wm_style <= WM_STYLE_COUNT):
        raise ValueError(f'default_wm_style out of range: {p.default_wm_style}')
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
    if not (0 <= p.half_sound_mode <= 3):
        raise ValueError(f'half_sound_mode out of range: {p.half_sound_mode}')
    return p


# 32 Cloud Color Simulated Cameras (IDs 0..31 <-> Z30/NP3/B01..B32.YF4), 4 groups x 8:
# Fast Direct-ISP color + matching shutter sounds + curated light touches / signature crops.
CLOUD_PROFILES: tuple[CameraProfile, ...] = (
    # --- Group 1 (0..7): 胶片质感 ---
    CameraProfile(id=0,  slug='filmic',           name='Filmic',         zh='经典胶片',      np3_slot=1,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_CLOUD,
                  shutter_en=1, shutter_idx=0, lut_hint='np3/B01.YF4'),
    CameraProfile(id=1,  slug='cloud-portra800',  name='Portra 800 C',   zh='云创 Portra 800', np3_slot=2,
                  skin_level=1, grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_KODAK,
                  shutter_en=1, shutter_idx=2, lut_hint='np3/NR_ARMITAGEKPORTRA800.YF4'),
    CameraProfile(id=2,  slug='cloud-gold200',    name='Gold 200 C',     zh='云创金 200',     np3_slot=3,
                  vignette=1,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_KODAK_RED,
                  shutter_en=1, shutter_idx=1, lut_hint='np3/NR_ARMITAGEKGOLD200.YF4'),
    CameraProfile(id=3,  slug='cloud-ektar100',   name='Ektar 100 C',    zh='云创 Ektar 100', np3_slot=4,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_KODAK,
                  shutter_en=1, shutter_idx=2, lut_hint='np3/NR_ARMITAGEEKTAR100.YF4'),
    CameraProfile(id=4,  slug='cloud-cc',         name='Classic Chrome', zh='经典正片 CC',    np3_slot=5,
                  aspect_idx=1,  # 4:3
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_FUJI,
                  shutter_en=1, shutter_idx=3, lut_hint='np3/NR_CLASSIC_CHROME.YF4'),
    CameraProfile(id=5,  slug='cloud-cneg',       name='Classic Neg C',  zh='云创经典负片',   np3_slot=6,
                  grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_FUJI,
                  shutter_en=1, shutter_idx=3, lut_hint='np3/NR_FILMSTILL_S_CLASSIC_NEG.YF4'),
    CameraProfile(id=6,  slug='cloud-nostneg',    name='Nostalgic Neg',  zh='怀旧负片 NN',    np3_slot=7,
                  soft_style=1, soft_level=0,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_FUJI,
                  shutter_en=1, shutter_idx=3, lut_hint='np3/NR_FILMSTILL_S_NOSTALGIC_NE.YF4'),
    CameraProfile(id=7,  slug='cloud-provia',     name='Provia 100F C',  zh='云创 Provia',    np3_slot=8,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_FUJI,
                  shutter_en=1, shutter_idx=0, lut_hint='np3/NR_ARMITAGEPROVIA100F.YF4'),

    # --- Group 2 (8..15): 日系清新 ---
    CameraProfile(id=8,  slug='japanesque',       name='Japanesque',     zh='和风胶片',       np3_slot=9,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_FUJI,
                  shutter_en=1, shutter_idx=3, lut_hint='np3/B03.YF4'),
    CameraProfile(id=9,  slug='hidamari',         name='Hidamari',       zh='向阳日系',       np3_slot=10,
                  skin_level=1, soft_style=1, soft_level=0,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_FUJI,
                  shutter_en=1, shutter_idx=3, lut_hint='np3/B11.YF4'),
    CameraProfile(id=10, slug='air-green',        name='Air Green',      zh='空气绿',         np3_slot=11,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_FUJI,
                  shutter_en=1, shutter_idx=3, lut_hint='np3/B12.YF4'),
    CameraProfile(id=11, slug='pale-tale',        name='Pale Tale',      zh='淡彩物语',       np3_slot=12,
                  skin_level=1, soft_style=1, soft_level=0,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_FUJI,
                  shutter_en=1, shutter_idx=3, lut_hint='np3/B13.YF4'),
    CameraProfile(id=12, slug='vitality-film',    name='Vitality Film',  zh='活力胶片',       np3_slot=13,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_CLOUD,
                  shutter_en=1, shutter_idx=0, lut_hint='np3/B02.YF4'),
    CameraProfile(id=13, slug='cloud-astia',      name='Astia Soft',     zh='柔和人像 Astia', np3_slot=14,
                  skin_level=2, soft_style=1, soft_level=0,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_FUJI,
                  shutter_en=1, shutter_idx=3, lut_hint='np3/NR_FILMSTILL_S_ASTIA.YF4'),
    CameraProfile(id=14, slug='clear-portrait',   name='Clear Portrait', zh='清透日系人像',   np3_slot=15,
                  skin_level=2,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_HASSY,
                  shutter_en=1, shutter_idx=4, lut_hint='np3/NR_CLRPORTRAIT_TSAKAI.YF4'),
    CameraProfile(id=15, slug='kota-green',       name='Kota Green',     zh='京都森绿',       np3_slot=16,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_FUJI,
                  shutter_en=1, shutter_idx=3, lut_hint='np3/NR_KOTA_GREEN_TAKASU.YF4'),

    # --- Group 3 (16..23): 电影氛围 ---
    CameraProfile(id=16, slug='vibrant-2383',     name='Vibrant 2383',   zh='鲜明 2383',      np3_slot=17,
                  aspect_idx=4, soft_style=2, soft_level=0,  # 2.35:1
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_ARRI,
                  shutter_en=1, shutter_idx=4, lut_hint='np3/B05.YF4'),
    CameraProfile(id=17, slug='teal-orange',      name='Teal&Orange',    zh='电影青橙',       np3_slot=18,
                  aspect_idx=5,  # 2.39:1
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_ARRI,
                  shutter_en=1, shutter_idx=4, lut_hint='np3/B08.YF4'),
    CameraProfile(id=18, slug='movie-grnorg',     name='Movie GrnOrg',   zh='电影绿橙',       np3_slot=19,
                  vignette=1,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_ARRI,
                  shutter_en=1, shutter_idx=4, lut_hint='np3/B09.YF4'),
    CameraProfile(id=19, slug='cine-nightred',    name='Cine NightRed',  zh='电影夜红',       np3_slot=20,
                  soft_style=2, soft_level=0,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_ARRI,
                  shutter_en=1, shutter_idx=4, lut_hint='np3/B10.YF4'),
    CameraProfile(id=20, slug='negative-cyan',    name='Negative Cyan',  zh='青调负片',       np3_slot=21,
                  grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_CLOUD,
                  shutter_en=1, shutter_idx=0, lut_hint='np3/B04.YF4'),
    CameraProfile(id=21, slug='cinebias-red',     name='CineBias Red',   zh='红偏电影',       np3_slot=22,
                  aspect_idx=4,  # 2.35:1
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_ARRI,
                  shutter_en=1, shutter_idx=4, lut_hint='np3/NR_CINEBIAS_RED.YF4'),
    CameraProfile(id=22, slug='blue-hour',        name='Blue Hour',      zh='蓝调时刻',       np3_slot=23,
                  vignette=1,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_LEICA,
                  shutter_en=1, shutter_idx=1, lut_hint='np3/NR_BLUEHOUR_LUNA.YF4'),
    CameraProfile(id=23, slug='golden-dusk',      name='Golden Dusk',    zh='落日余晖',       np3_slot=24,
                  halation=1,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_HASSY,
                  shutter_en=1, shutter_idx=4, lut_hint='np3/NR_GOLDENDUSK_EMILIEH.YF4'),

    # --- Group 4 (24..31): 街拍黑白与港风 ---
    CameraProfile(id=24, slug='vintage-port',     name='Vintage Port',   zh='复古港风',       np3_slot=25,
                  soft_style=2, soft_level=0,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_LEICA,
                  shutter_en=1, shutter_idx=1, lut_hint='np3/B06.YF4'),
    CameraProfile(id=25, slug='vintage-flash',    name='Vintage Flash',  zh='复古闪光',       np3_slot=26,
                  aspect_idx=1,  # 4:3
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_RICOH,
                  shutter_en=1, shutter_idx=3, lut_hint='np3/B07.YF4'),
    CameraProfile(id=26, slug='cafe-cat',         name='Cafe Cat',       zh='咖啡馆的猫',     np3_slot=27,
                  vignette=1,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_LEICA,
                  shutter_en=1, shutter_idx=1, lut_hint='np3/B14.YF4'),
    CameraProfile(id=27, slug='golden-brown',     name='Golden Brown',   zh='金棕质感',       np3_slot=28,
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_HASSY,
                  shutter_en=1, shutter_idx=4, lut_hint='np3/B15.YF4'),
    CameraProfile(id=28, slug='leica-vivid',      name='Leica Vivid',    zh='徕卡德味',       np3_slot=29,
                  aspect_idx=2, vignette=1,  # 5:4
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_LEICA,
                  shutter_en=1, shutter_idx=1, lut_hint='np3/NR_LEICAVIV.YF4'),
    CameraProfile(id=29, slug='faded-blue',       name='Faded Blue',     zh='褪色蓝调',       np3_slot=30,
                  grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_NIKON,
                  shutter_en=1, shutter_idx=0, lut_hint='np3/B16.YF4'),
    CameraProfile(id=30, slug='cloud-xpan-bw',    name='XPAN Ilford BW', zh='XPAN 宽幅黑白',  np3_slot=31,
                  aspect_idx=6, grain_style=2, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],  # 65:24 XPAN
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_ILFORD,
                  shutter_en=1, shutter_idx=3, lut_hint='np3/NR_SCOTT_S_ILFORD_400.YF4'),
    CameraProfile(id=31, slug='warm-autumn',      name='Warm Autumn',    zh='秋日暖枫',       np3_slot=32,
                  aspect_idx=1, vignette=1,  # 4:3
                  wm_style=WM_STYLE_OFF, wm_exif_on=0, wm_date_on=0, default_wm_style=WM_STYLE_HASSY,
                  shutter_en=1, shutter_idx=1, lut_hint='np3/NR_ARMITAGEWARMAUTUMN.YF4'),
)

# 32 LUT Simulated Cameras (IDs 32..63 <-> Z30/LUT/LUT01..32.YF4), 4 all-round scene groups x 8:
# Group 1: Portrait Beauty (8) | Group 2: Classic Film (8) | Group 3: Landscape & Street (8) | Group 4: Cinema + 2 B&W (8)
FILM_PROFILES: tuple[CameraProfile, ...] = (
    # --- Group 1 (32..39, LUT01..08): 人像美颜 ---
    CameraProfile(
        id=32, slug='astia-soft', name='Astia Soft', zh='日系清透人像',
        lut_slot=1, lut_strength=1, skin_level=2, soft_style=1, soft_level=0,
        frame_mode=1, wm_style=WM_STYLE_FUJI, default_wm_style=WM_STYLE_FUJI,
        shutter_en=1, shutter_idx=3, lut_hint='film/fl_colorslide_fuji_astia_100f_581bf9.cube',
    ),
    CameraProfile(
        id=33, slug='proneg-std', name='ProNeg Std', zh='韩系冷白皮',
        lut_slot=2, lut_strength=2, skin_level=2, soft_style=1, soft_level=0,
        frame_mode=1, wm_style=WM_STYLE_FUJI, default_wm_style=WM_STYLE_FUJI,
        shutter_en=1, shutter_idx=3, lut_hint='film/fl_fujixtransiii_fuji_xtrans_iii_pro_neg_std_d0ab63.cube',
    ),
    CameraProfile(
        id=34, slug='portra-160', name='Portra 160', zh='奶油肌人像',
        lut_slot=3, lut_strength=1, skin_level=2, soft_style=1, soft_level=0,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
        frame_mode=1, wm_style=WM_STYLE_HASSY, default_wm_style=WM_STYLE_HASSY,
        shutter_en=1, shutter_idx=4, lut_hint='film/fl_negative_new_kodak_portra_160_8cef88.cube',
    ),
    CameraProfile(
        id=35, slug='slay-portrait', name='Slay Portrait', zh='杂志氛围人像',
        lut_slot=4, lut_strength=1, skin_level=1, halation=1, vignette=1,
        frame_mode=1, wm_style=WM_STYLE_LEICA, default_wm_style=WM_STYLE_LEICA,
        shutter_en=1, shutter_idx=1, lut_hint='film/slay_slay_m05_mportrait_9cc715.cube',
    ),
    CameraProfile(
        id=36, slug='pro-400h', name='Pro 400H', zh='逆光温柔人像',
        lut_slot=5, lut_strength=1, skin_level=1, soft_style=1, soft_level=0, halation=1,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
        frame_mode=1, wm_style=WM_STYLE_FUJI, default_wm_style=WM_STYLE_FUJI,
        shutter_en=1, shutter_idx=3, lut_hint='film/hl_portrait_window_light.cube',
    ),
    CameraProfile(
        id=37, slug='proneg-hi', name='ProNeg Hi', zh='质感高级人像',
        lut_slot=6, lut_strength=1, skin_level=1, aspect_idx=1, vignette=1,  # 4:3
        frame_mode=2, wm_style=WM_STYLE_HASSY, default_wm_style=WM_STYLE_HASSY,
        shutter_en=1, shutter_idx=4, lut_hint='film/fl_fujixtransiii_fuji_xtrans_iii_pro_neg_hi_90ad7d.cube',
    ),
    CameraProfile(
        id=38, slug='portra-400nc', name='Portra 400NC', zh='清甜少女暖阳',
        lut_slot=7, lut_strength=2, skin_level=2, soft_style=1, soft_level=0, halation=1,
        frame_mode=1, wm_style=WM_STYLE_KODAK, default_wm_style=WM_STYLE_KODAK,
        shutter_en=1, shutter_idx=2, lut_hint='film/fl_negative_old_kodak_portra_400_nc_2b4bb3.cube',
    ),
    CameraProfile(
        id=39, slug='portra-800', name='Portra 800', zh='暗光闪光人像',
        lut_slot=8, lut_strength=0, skin_level=1, soft_style=1, soft_level=0, halation=2,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        vignette=1, frame_mode=2, wm_style=WM_STYLE_KODAK, default_wm_style=WM_STYLE_KODAK,
        shutter_en=1, shutter_idx=2, lut_hint='film/fl_negative_new_kodak_portra_800_baba46.cube',
    ),

    # --- Group 2 (40..47, LUT09..16): 经典胶片 ---
    CameraProfile(
        id=40, slug='portra-400', name='Portra 400', zh='柯达经典 400',
        lut_slot=9, lut_strength=1, skin_level=1, halation=1,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        frame_mode=1, wm_style=WM_STYLE_KODAK, default_wm_style=WM_STYLE_KODAK,
        shutter_en=1, shutter_idx=2, lut_hint='zip:kodak-portra-400.cube',
    ),
    CameraProfile(
        id=41, slug='gold-200', name='Gold 200', zh='柯达暖阳金 200',
        lut_slot=10, lut_strength=0, halation=2,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
        vignette=1, leak_mode=1, frame_mode=3, wm_style=WM_STYLE_KODAK_RED, default_wm_style=WM_STYLE_KODAK_RED,
        shutter_en=1, shutter_idx=1, lut_hint='zip:kodak-gold-200.cube',
    ),
    CameraProfile(
        id=42, slug='fuji-cc', name='Classic Chrome', zh='富士经典正片',
        lut_slot=11, lut_strength=0, aspect_idx=1,  # 4:3
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        vignette=1, frame_mode=1, wm_style=WM_STYLE_FUJI, default_wm_style=WM_STYLE_FUJI,
        shutter_en=1, shutter_idx=3, lut_hint='film/fl_fujixtransiii_fuji_xtrans_iii_classic_chrome_b5d772.cube',
    ),
    CameraProfile(
        id=43, slug='fuji-c200', name='Fuji C200', zh='富士日系 C200',
        lut_slot=12, lut_strength=0, aspect_idx=1, halation=1,  # 4:3
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        leak_mode=1, frame_mode=3, wm_style=WM_STYLE_FUJI, default_wm_style=WM_STYLE_FUJI,
        shutter_en=1, shutter_idx=3, lut_hint='zip:fuji-ra.cube',
    ),
    CameraProfile(
        id=44, slug='superia-400', name='Superia 400', zh='富士街头负片',
        lut_slot=13, lut_strength=1, halation=1,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        leak_mode=3, frame_mode=4, wm_style=WM_STYLE_FUJI, default_wm_style=WM_STYLE_FUJI,
        shutter_en=1, shutter_idx=3, lut_hint='film/fl_negative_old_fuji_superia_400_45393a.cube',
    ),
    CameraProfile(
        id=45, slug='kodachrome-64', name='Kodachrome 64', zh='柯达克罗姆 64',
        lut_slot=14, lut_strength=1, halation=1,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        vignette=1, leak_mode=1, frame_mode=2, wm_style=WM_STYLE_KODAK_RED, default_wm_style=WM_STYLE_KODAK_RED,
        shutter_en=1, shutter_idx=1, lut_hint='film/fl_colorslide_kodak_kodachrome_64_dc3db7.cube',
    ),
    CameraProfile(
        id=46, slug='agfa-vista200', name='Agfa Vista 200', zh='爱克发复古红',
        lut_slot=15, lut_strength=1, halation=1,
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        leak_mode=4, frame_mode=3, wm_style=WM_STYLE_KODAK_RED, default_wm_style=WM_STYLE_KODAK_RED,
        shutter_en=1, shutter_idx=3, lut_hint='film/fl_negative_color_agfa_vista_200_90e0ab.cube',
    ),
    CameraProfile(
        id=47, slug='polaroid-680', name='Polaroid 680', zh='宝丽来一次成像',
        lut_slot=16, lut_strength=1, aspect_idx=2, halation=1,  # 5:4
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        leak_mode=1, frame_mode=3, wm_style=WM_STYLE_HALOLAB, default_wm_style=WM_STYLE_HALOLAB,
        shutter_en=1, shutter_idx=3, lut_hint='film/fl_instant_consumer_polaroid_px_m680_5d6ff7.cube',
    ),

    # --- Group 3 (48..55, LUT17..24): 风光街拍 ---
    CameraProfile(
        id=48, slug='ektar-100', name='Ektar 100', zh='鲜艳风光 Ektar',
        lut_slot=17, lut_strength=0, vignette=1, frame_mode=4,
        wm_style=WM_STYLE_KODAK, default_wm_style=WM_STYLE_KODAK,
        shutter_en=1, shutter_idx=2, lut_hint='film/fl_negative_color_kodak_ektar_100_970540.cube',
    ),
    CameraProfile(
        id=49, slug='velvia-100', name='Velvia 100', zh='浓郁山海正片',
        lut_slot=18, lut_strength=0, frame_mode=2,
        wm_style=WM_STYLE_FUJI, default_wm_style=WM_STYLE_FUJI,
        shutter_en=1, shutter_idx=0, lut_hint='film/fl_fujixtransiii_fuji_xtrans_iii_velvia_96909c.cube',
    ),
    CameraProfile(
        id=50, slug='provia-100f', name='Provia 100F', zh='通透旅行标准',
        lut_slot=19, lut_strength=0, vignette=1, frame_mode=4,
        wm_style=WM_STYLE_FUJI, default_wm_style=WM_STYLE_FUJI,
        shutter_en=1, shutter_idx=0, lut_hint='film/fl_colorslide_fuji_provia_100f_539b03.cube',
    ),
    CameraProfile(
        id=51, slug='ektachrome-vs', name='Ektachrome VS', zh='湛蓝晴空海岛',
        lut_slot=20, lut_strength=1, vignette=1, frame_mode=1,
        wm_style=WM_STYLE_KODAK, default_wm_style=WM_STYLE_KODAK,
        shutter_en=1, shutter_idx=2, lut_hint='film/fl_colorslide_kodak_ektachrome_100_vs_8b544c.cube',
    ),
    CameraProfile(
        id=52, slug='reala-100', name='Superia Reala', zh='清新城市漫步',
        lut_slot=21, lut_strength=1, aspect_idx=1,  # 4:3
        frame_mode=1, wm_style=WM_STYLE_FUJI, default_wm_style=WM_STYLE_FUJI,
        shutter_en=1, shutter_idx=3, lut_hint='film/fl_negative_color_fuji_superia_reala_100_7f6c38.cube',
    ),
    CameraProfile(
        id=53, slug='slay-film', name='Slay Film', zh='德味街拍扫街',
        lut_slot=22, lut_strength=1, aspect_idx=2, vignette=1,  # 5:4
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[1],
        frame_mode=2, wm_style=WM_STYLE_LEICA, default_wm_style=WM_STYLE_LEICA,
        shutter_en=1, shutter_idx=1, lut_hint='film/slay_slay_m04_mfilm_43d600.cube',
    ),
    CameraProfile(
        id=54, slug='cinema-amber', name='Cinema Amber', zh='秋日金黄琥珀',
        lut_slot=23, lut_strength=1, soft_style=2, soft_level=0, halation=2,
        leak_mode=1, frame_mode=2, wm_style=WM_STYLE_HASSY, default_wm_style=WM_STYLE_HASSY,
        shutter_en=1, shutter_idx=4, lut_hint='film/hl_portrait_golden_sunset.cube',
    ),
    CameraProfile(
        id=55, slug='superia-1600', name='Superia 1600', zh='理光夜街快拍',
        lut_slot=24, lut_strength=1, aspect_idx=1, halation=2,  # 4:3
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[3],
        leak_mode=4, frame_mode=4, wm_style=WM_STYLE_RICOH, default_wm_style=WM_STYLE_RICOH,
        shutter_en=1, shutter_idx=3, lut_hint='film/fl_negative_color_fuji_superia_hg_1600_d49c85.cube',
    ),

    # --- Group 4 (56..63, LUT25..32): 电影氛围（6 电影 + 2 精选黑白） ---
    CameraProfile(
        id=56, slug='v3-250d', name='Vision3 250D', zh='日光电影 250D',
        lut_slot=25, lut_strength=0, aspect_idx=4, soft_style=2, soft_level=0, halation=2,  # 2.35:1
        grain_style=4, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        vignette=1, frame_mode=2, wm_style=WM_STYLE_ARRI, default_wm_style=WM_STYLE_ARRI,
        shutter_en=1, shutter_idx=4, lut_hint='zip:fuji-nn.cube',
    ),
    CameraProfile(
        id=57, slug='v3-500t', name='Vision3 500T', zh='钨丝夜景 500T',
        lut_slot=26, lut_strength=0, aspect_idx=5, soft_style=2, soft_level=0, halation=3,  # 2.39:1
        grain_style=4, grain_strength_code=GRAIN_CODE_BY_STRENGTH[3],
        vignette=1, leak_mode=2, frame_mode=4, wm_style=WM_STYLE_KODAK_RED, default_wm_style=WM_STYLE_KODAK_RED,
        shutter_en=1, shutter_idx=4, lut_hint='zip:kodak-5219t.cube',
    ),
    CameraProfile(
        id=58, slug='xpan-cinema', name='XPAN Cinema', zh='哈苏宽幅电影',
        lut_slot=27, lut_strength=1, aspect_idx=6, halation=2,  # 65:24 XPAN
        grain_style=4, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        vignette=1, frame_mode=2, wm_style=WM_STYLE_HASSY, default_wm_style=WM_STYLE_HASSY,
        shutter_en=1, shutter_idx=4, lut_hint='film/hl_portrait_hk_vintage.cube',
    ),
    CameraProfile(
        id=59, slug='slay-neon', name='Neon Night', zh='赛博霓虹暗夜',
        lut_slot=28, lut_strength=1, aspect_idx=5, soft_style=2, soft_level=1, halation=3,  # 2.39:1
        vignette=1, frame_mode=2, wm_style=WM_STYLE_ARRI, default_wm_style=WM_STYLE_ARRI,
        shutter_en=1, shutter_idx=4, lut_hint='film/hl_portrait_night_flash.cube',
    ),
    CameraProfile(
        id=60, slug='slay-fade', name='Vintage Fade', zh='文艺褪色电影',
        lut_slot=29, lut_strength=2, aspect_idx=3,  # 2:1
        grain_style=1, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        leak_mode=3, frame_mode=4, wm_style=WM_STYLE_LEICA, default_wm_style=WM_STYLE_LEICA,
        shutter_en=1, shutter_idx=1, lut_hint='film/slay_slay_m02_mfade_022a1a.cube',
    ),
    CameraProfile(
        id=61, slug='cinema-gtg', name='Cinema GTG', zh='好莱坞大银幕',
        lut_slot=30, lut_strength=1, aspect_idx=5, soft_style=2, soft_level=0, halation=2,  # 2.39:1
        vignette=1, frame_mode=2, wm_style=WM_STYLE_ARRI, default_wm_style=WM_STYLE_ARRI,
        shutter_en=1, shutter_idx=4, lut_hint='zip:ricoh-gr3-n.cube',
    ),
    CameraProfile(
        id=62, slug='xpan-acros-bw', name='XPAN Acros BW', zh='精选黑白·XPAN',
        lut_slot=31, lut_strength=0, aspect_idx=6,  # 65:24 XPAN
        grain_style=2, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        vignette=2, frame_mode=2, wm_style=WM_STYLE_HASSY, default_wm_style=WM_STYLE_HASSY,
        shutter_en=1, shutter_idx=4, lut_hint='film/fl_fujixtransiii_fuji_xtrans_iii_acros_pr_f69401.cube',
    ),
    CameraProfile(
        id=63, slug='acros-100-bw', name='Acros 100 BW', zh='精选黑白·纪实',
        lut_slot=32, lut_strength=0, aspect_idx=1,  # 4:3
        grain_style=2, grain_strength_code=GRAIN_CODE_BY_STRENGTH[2],
        vignette=1, frame_mode=2, wm_style=WM_STYLE_FUJI, default_wm_style=WM_STYLE_FUJI,
        shutter_en=1, shutter_idx=3, lut_hint='film/fl_bw_fuji_neopan_acros_100_f238cd.cube',
    ),
)

BUILTIN_PROFILES: tuple[CameraProfile, ...] = CLOUD_PROFILES + FILM_PROFILES
assert len(CLOUD_PROFILES) == CLOUD_COUNT
assert len(FILM_PROFILES) == FILM_COUNT
assert len(BUILTIN_PROFILES) == TOTAL_PROFILES
for _i, _prof in enumerate(BUILTIN_PROFILES):
    assert _prof.id == _i
    validate_profile(_prof)

PROFILE_COUNT = TOTAL_PROFILES
PROFILE_NAMES = tuple(p.name for p in BUILTIN_PROFILES)
DEFAULT_WM_STYLES = bytes(p.default_wm_style for p in BUILTIN_PROFILES)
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
        | ((p.half_sound_mode & 0x1) << 31)
    )
    w2 = (
        (p.stamp_mode & 0x7)
        | ((p.stamp_style & 0x7) << 3)
        | ((p.shutter_en & 0x1) << 6)
        | ((p.shutter_idx & 0x7) << 7)
        | ((p.shutter_volume & 0x7) << 10)
        | ((p.leak_mode & 0x3) << 13)
        | ((p.frame_mode & 0x3) << 15)
        | ((p.wm_style & 0xF) << 17)
        | (((p.grain_style >> 2) & 0x1) << 21)
        | ((p.wm_exif_on & 0x1) << 22)
        | ((p.wm_date_on & 0x1) << 23)
        | ((p.wm_split_set & 0x1) << 24)
        | (((p.frame_mode >> 2) & 0x1) << 25)
        | (((p.lut_slot >> 5) & 0x1) << 26)
        | (((p.np3_slot >> 5) & 0x1) << 27)
        | (((p.leak_mode >> 2) & 0x1) << 28)
        | (((p.lut_strength >> 2) & 0x3) << 29)
        | (((p.half_sound_mode >> 1) & 0x1) << 31)
    )
    return w1, w2


def unpack_profile_words(w1: int, w2: int, *, profile_id: int = 0) -> CameraProfile:
    """Decode (w1, w2) into a validated CameraProfile."""
    lut_slot = (w1 & 0x1F) | (((w2 >> 26) & 0x1) << 5)
    np3_slot = ((w1 >> 19) & 0x1F) | (((w2 >> 27) & 0x1) << 5)
    if lut_slot > LUT_SLOTS:
        lut_slot = 0
    if np3_slot > NP3_SLOTS:
        np3_slot = 0
    if lut_slot and np3_slot:
        np3_slot = 0
    lut_strength = ((w1 >> 5) & 0x3) | (((w2 >> 29) & 0x3) << 2)
    if lut_strength >= len(LUT_STRENGTH_PCTS):
        lut_strength = 0
    wm_style = (w2 >> 17) & 0xF
    if wm_style > WM_STYLE_COUNT:
        wm_style = 0
    def_wm = BUILTIN_PROFILES[profile_id].default_wm_style if 0 <= profile_id < TOTAL_PROFILES else WM_STYLE_NIKON
    frame = ((w2 >> 15) & 0x3) | (((w2 >> 25) & 0x1) << 2)
    if frame >= len(FRAME_NAMES):
        frame = 0
    leak = ((w2 >> 13) & 0x3) | (((w2 >> 28) & 0x1) << 2)
    if leak >= len(LEAK_NAMES):
        leak = 0
    wm_exif_on = (w2 >> 22) & 0x1
    wm_date_on = (w2 >> 23) & 0x1
    wm_split_set = (w2 >> 24) & 0x1
    p = CameraProfile(
        id=profile_id,
        slug=BUILTIN_PROFILES[profile_id].slug if 0 <= profile_id < TOTAL_PROFILES else f'profile-{profile_id}',
        name=BUILTIN_PROFILES[profile_id].name if 0 <= profile_id < TOTAL_PROFILES else f'Profile {profile_id}',
        zh=BUILTIN_PROFILES[profile_id].zh if 0 <= profile_id < TOTAL_PROFILES else f'相机 {profile_id}',
        lut_slot=lut_slot,
        lut_strength=lut_strength,
        halation=(w1 >> 7) & 0x3,
        grain_style=((w1 >> 9) & 0x3) | (((w2 >> 21) & 0x1) << 2),
        grain_strength_code=min((w1 >> 11) & 0x7, GRAIN_STRENGTHS - 1),
        grain_nef=(w1 >> 14) & 0x1,
        soft_style=min((w1 >> 15) & 0x3, len(SOFT_STYLES) - 1),
        soft_level=min((w1 >> 17) & 0x3, len(SOFT_LEVELS) - 1),
        np3_slot=np3_slot,
        skin_level=(w1 >> 24) & 0x3,
        aspect_idx=min((w1 >> 26) & 0x7, ASPECT_COUNT - 1),
        vignette=(w1 >> 29) & 0x3,
        stamp_mode=min(w2 & 0x7, len(STAMP_FORMATS)),
        stamp_style=(w2 >> 3) & 0x7,
        shutter_en=(w2 >> 6) & 0x1,
        shutter_idx=min((w2 >> 7) & 0x7, SHUTTER_SLOTS - 1),
        shutter_volume=min((w2 >> 10) & 0x7, len(SHUTTER_VOLUMES) - 1),
        half_sound_mode=((w1 >> 31) & 0x1) | (((w2 >> 31) & 0x1) << 1),
        leak_mode=leak,
        frame_mode=frame,
        wm_style=wm_style,
        wm_exif_on=wm_exif_on,
        wm_date_on=wm_date_on,
        wm_split_set=wm_split_set,
        default_wm_style=def_wm,
    )
    validate_profile(p)
    return p


def cams_cfg_checksum(words: tuple[int, ...] | list[int]) -> int:
    x = 0
    for w in words:
        x ^= (w & 0xFFFFFFFF)
    return (~x) & 0xFFFFFFFF


def pack_cams_cfg(
    *,
    active_id: int = PROFILE_NONE,
    paused: bool = False,
    silent_tracked: bool = False,
    silent_prev: int = 0,
    silent_owned: bool = False,
    last_cloud_id: int = 0,
    last_film_id: int = FILM_START,
    pause_snap: tuple[int, int, int, int] = (0, 0, PROFILE_NONE, 0),
    profiles_words: list[tuple[int, int]] | tuple[tuple[int, int], ...] | None = None,
) -> bytes:
    """Serialize Z30/WL-CAMS.CFG v2 (548 bytes, checksummed)."""
    if active_id not in VALID_ACTIVE_IDS:
        raise ValueError(f'Invalid active_id: {active_id}')
    ctrl = active_id & 0xFF
    if paused:
        ctrl |= FLAG_PAUSED
    if silent_tracked:
        ctrl |= FLAG_SILENT_TRACKED
    if silent_prev:
        ctrl |= FLAG_SILENT_PREV
    if silent_owned:
        ctrl |= FLAG_SILENT_OWNED
    last_ids = (last_cloud_id & 0xFF) | ((last_film_id & 0xFF) << 8)
    words: list[int] = [CAMS_CFG_MAGIC, CAMS_CFG_VERSION, ctrl, last_ids]
    words.extend(v & 0xFFFFFFFF for v in pause_snap)
    if profiles_words is None:
        profiles_words = [pack_profile_words(p) for p in BUILTIN_PROFILES]
    if len(profiles_words) != TOTAL_PROFILES:
        raise ValueError(f'Expected {TOTAL_PROFILES} profiles, got {len(profiles_words)}')
    for w1, w2 in profiles_words:
        words.extend((w1 & 0xFFFFFFFF, w2 & 0xFFFFFFFF))
    assert len(words) == CAMS_CFG_WORDS - 1
    words.append(cams_cfg_checksum(words))
    return struct.pack(f'<{CAMS_CFG_WORDS}I', *words)


def unpack_cams_cfg(raw: bytes) -> dict:
    """Validate and decode Z30/WL-CAMS.CFG (v2 548B or legacy v1 364B auto-migrated)."""
    if len(raw) == CAMS_CFG_BYTES:
        words = struct.unpack(f'<{CAMS_CFG_WORDS}I', raw)
        if words[0] != CAMS_CFG_MAGIC:
            raise ValueError(f'Bad WL-CAMS.CFG magic: {words[0]:#x}')
        if words[1] != CAMS_CFG_VERSION:
            raise ValueError(f'Unsupported WL-CAMS.CFG version: {words[1]}')
        if cams_cfg_checksum(words[:-1]) != words[-1]:
            raise ValueError('WL-CAMS.CFG checksum mismatch')
        ctrl = words[2]
        active_id = ctrl & 0xFF
        if active_id not in VALID_ACTIVE_IDS:
            raise ValueError(f'Invalid active_id in WL-CAMS.CFG: {active_id}')
        last_ids = words[3]
        last_cloud_id = last_ids & 0xFF
        last_film_id = (last_ids >> 8) & 0xFF
        if last_cloud_id >= CLOUD_COUNT:
            last_cloud_id = 0
        if not (FILM_START <= last_film_id < TOTAL_PROFILES):
            last_film_id = FILM_START
        profiles = [(words[8 + i * 2], words[8 + i * 2 + 1]) for i in range(TOTAL_PROFILES)]
        return dict(
            version=words[1],
            active_id=active_id,
            paused=bool(ctrl & FLAG_PAUSED),
            silent_tracked=bool(ctrl & FLAG_SILENT_TRACKED),
            silent_prev=1 if (ctrl & FLAG_SILENT_PREV) else 0,
            silent_owned=bool(ctrl & FLAG_SILENT_OWNED),
            last_cloud_id=last_cloud_id,
            last_film_id=last_film_id,
            pause_snap=words[4:8],
            profiles_words=profiles,
        )
    if len(raw) == CAMS_CFG_BYTES_V1:
        words = struct.unpack('<91I', raw)
        if words[0] != CAMS_CFG_MAGIC or words[1] != CAMS_CFG_VERSION_V1:
            raise ValueError('Bad legacy WL-CAMS.CFG v1 header')
        if cams_cfg_checksum(words[:-1]) != words[-1]:
            raise ValueError('WL-CAMS.CFG v1 checksum mismatch')
        ctrl = words[2]
        raw_id = ctrl & 0xFF
        active_id = PROFILE_NONE if raw_id == PROFILE_NONE else (raw_id if raw_id < 16 else (FILM_START + raw_id - 16 if raw_id < 32 else PROFILE_NONE))
        last_ids = words[3]
        last_cloud_id = last_ids & 0xFF
        if last_cloud_id >= 16:
            last_cloud_id = 0
        raw_lf = (last_ids >> 8) & 0xFF
        last_film_id = FILM_START + (raw_lf - 16) if 16 <= raw_lf < 32 else FILM_START
        profiles = [pack_profile_words(p) for p in BUILTIN_PROFILES]
        for i in range(16):
            profiles[i] = (words[8 + i * 2], words[8 + i * 2 + 1])
            profiles[FILM_START + i] = (words[8 + (16 + i) * 2], words[8 + (16 + i) * 2 + 1])
        return dict(
            version=CAMS_CFG_VERSION_V1,
            active_id=active_id,
            paused=bool(ctrl & FLAG_PAUSED),
            silent_tracked=bool(ctrl & FLAG_SILENT_TRACKED),
            silent_prev=1 if (ctrl & FLAG_SILENT_PREV) else 0,
            silent_owned=bool(ctrl & FLAG_SILENT_OWNED),
            last_cloud_id=last_cloud_id,
            last_film_id=last_film_id,
            pause_snap=words[4:8],
            profiles_words=profiles,
        )
    raise ValueError(f'Unexpected WL-CAMS.CFG size: {len(raw)} (expected {CAMS_CFG_BYTES} or {CAMS_CFG_BYTES_V1})')


def parse_cam_names(raw: bytes | str) -> list[str]:
    """Parse Z30/CAM_NAMES.TXT for all 64 cameras.

    Supports UTF-8 BOM, CRLF/LF, '#' comments, numeric '1..64=Name' / '1..64:Name',
    prefixed 'C01..C32=Name' (Cloud 0..31) / 'F01..F32=Name' (Film 32..63),
    and positional non-empty lines.
    """
    if isinstance(raw, bytes):
        if raw.startswith(b'\xef\xbb\xbf'):
            raw = raw[3:]
        text = raw.decode('latin-1')
    else:
        text = raw.lstrip('\ufeff')
    names = list(PROFILE_NAMES)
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
                lk = left.strip().upper()
                if lk.isdigit():
                    n = int(lk)
                    if 1 <= n <= TOTAL_PROFILES:
                        idx = n - 1
                        val = right.strip()
                        break
                elif len(lk) >= 2 and lk[0] in ('C', 'F') and lk[1:].isdigit():
                    n = int(lk[1:])
                    if 1 <= n <= CLOUD_COUNT:
                        idx = (n - 1) if lk[0] == 'C' else (FILM_START + n - 1)
                        val = right.strip()
                        break
        if idx is None:
            if seq >= TOTAL_PROFILES:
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
        '# HaloLab Z30 v17 Camera Names (32 Cloud + 32 Film = 64 Cameras)',
        '# Edit after "=" using printable ASCII (max 16 chars).',
        '# Use C01..C32 (or 1..32) for Cloud Color cameras (Z30/NP3/B01..B32.YF4).',
        '# Use F01..F32 (or 33..64) for Film cameras (Z30/LUT/LUT01..32.YF4).',
        '# Cloud Color Cameras (Direct-ISP):',
    ]
    for i, p in enumerate(CLOUD_PROFILES):
        lines.append(f'C{i + 1:02d}={p.name}')
    lines.append('# Virtual Film Cameras (65^3 3D LUT):')
    for j, p in enumerate(FILM_PROFILES):
        lines.append(f'F{j + 1:02d}={p.name}')
    return '\n'.join(lines) + '\n'


def next_wm_style(cur: int, default_style: int) -> int:
    """Decision 3 single-row cycle: OFF -> recommended brand -> remaining 10 -> OFF."""
    d = default_style if 1 <= default_style <= WM_STYLE_COUNT else WM_STYLE_NIKON
    if cur == 0:
        return d
    nxt = (cur % WM_STYLE_COUNT) + 1
    return 0 if nxt == d else nxt


def summary_line(p: CameraProfile) -> str:
    color = f'LUT{p.lut_slot:02d}@{LUT_STRENGTH_PCTS[p.lut_strength]}%' if p.lut_slot else (
        f'NP3 B{p.np3_slot:02d}' if p.np3_slot else 'Stock'
    )
    wm = WM_STYLE_NAMES[p.wm_style]
    return f'{p.name}: {color} | Asp={ASPECT_NAMES[p.aspect_idx]} | Hal={HALATION_STRENGTHS[p.halation]} | Vig={VIGNETTE_NAMES[p.vignette]} | Leak={LEAK_NAMES[p.leak_mode]} | Frm={FRAME_NAMES[p.frame_mode]} | WM={wm}'
