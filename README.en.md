# HaloLab Z30

[简体中文](README.md) · **English**

**Based on Wonder Lantern Z30. This is not an official Wonder Lantern release.**  
Upstream repository: <https://github.com/WonderLantern/wonder-lantern-z30>

<p align="left">
  <a href="https://github.com/laoziocean-code/HaloLab-Z30/releases"><img src="https://img.shields.io/github/v/release/laoziocean-code/HaloLab-Z30?style=for-the-badge&labelColor=0b3f46&color=d9822b&label=HaloLab%20Release" alt="HaloLab Latest Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-WLCL%202.0-177a7c?style=for-the-badge&labelColor=0b3f46" alt="License: WLCL 2.0"></a>
  <a href="https://github.com/laoziocean-code/halolab-z30-studio"><img src="https://img.shields.io/badge/Companion%20App-HaloLab%20Z30%20Studio%20(MIT)-0b3f46?style=for-the-badge&color=2b6cb0" alt="HaloLab Z30 Studio"></a>
</p>

**HaloLab Z30** is an unofficial community third-party derivative for the **Nikon Z30 (stock firmware C 1.20)** built on top of **[WonderLantern/wonder-lantern-z30](https://github.com/WonderLantern/wonder-lantern-z30)**. It is not affiliated with, endorsed by, or officially released by Wonder Lantern or Nikon Corporation.

- **Latest Release**: **[v6.0-halolab](https://github.com/laoziocean-code/HaloLab-Z30/releases/tag/v6.0-halolab)** (firmware build `halolab-v23`, matched to tag `v6.0-halolab` in this repository)
- **Independent Companion App (MIT)**: **[laoziocean-code/halolab-z30-studio](https://github.com/laoziocean-code/halolab-z30-studio)** (latest **[v0.4.0](https://github.com/laoziocean-code/halolab-z30-studio/releases/tag/v0.4.0)** — Windows desktop darkroom & Android arm64 companion app, decoupled over public PTP/IP and file contracts)
- **License**: Distributed free of charge under **[Wonder Lantern Community License 2.0 (WLCL 2.0)](LICENSE)**. No paywalls, no accounts, no paid distribution.

> [!WARNING]
> Modifying camera firmware carries risk; use at your own risk. Neither this repository nor its releases bundle or distribute Nikon stock firmware (`Z_30_0120.bin`) or patched full loader images (`EG209020.BIN`). Always keep an unmodified `Z_30_0120.bin` on hand. Removing the SD card or deleting `Z30/` immediately restores stock camera behavior.

---

## Attribution & Feature Breakdown

Per Section 6 of [WLCL 2.0](LICENSE), features in this third-party version are explicitly categorized into **Inherited Upstream Work**, **Improvements on Upstream**, and **Independent HaloLab Additions**:

### 1. Inherited from Upstream Wonder Lantern Z30

All core firmware infrastructure and base features come directly from **[WonderLantern/wonder-lantern-z30](https://github.com/WonderLantern/wonder-lantern-z30)** and its credited upstream projects (`wonder-lantern-z5`, `z7ii-extensions`, `z30-direct-isp-tool`, etc.):

- **Core Loader & Framework**: SD card loader architecture (Loader v2.5 + `Z30/WL.PATCH`), Core API bus, extension menu framework, Noto CJK font atlas (8,980 glyphs), diagnostic & crash-log export.
- **Photo & Color Engines**: Photo 3D LUT engine (`DLTP v5` 16.5 MiB / 64 MiB live-view preview), Cloud Color (`.NP3` → 1 KiB Direct-ISP hardware pipeline), base film grain, soft focus, skin soften, date stamp.
- **Photo & Video Capabilities**: Pre-capture, Live Photo, six aspect ratio masks, 900s Bulb/M exposure, NEF compression selection, Open Gate 3:2, oversampled 1080p, bitrate & slow-mo uncap, Gyroflow IMU embedding & e-VR, video rotation metadata.
- **AF, Live View & Connectivity**: 3D tracking, Flow bird AF & shared face/bird QNN inference, AF-C enhancements (subject shield & track recover), MF green focus confirmation & focus range lock, custom DISP & live waveform scopes, photo zebra, portrait UI, starlight & red-night view, focal length HUD, double-click ISO, 2-page `i`-menu base, custom shutter sound, half-press focus cue base (`HALF.WAV`), 5 GHz Wi-Fi, faster MTP.

See [docs/features.md](docs/features.md) for full upstream feature documentation.

### 2. Improvements on Upstream Features in HaloLab Z30

- **Expanded 64 Camera Profile Slots**: Scaled in-camera look slots to **64** (`C01..C32` zero-latency Cloud Direct-ISP + `F01..F32` `DLTP v5` film 3D LUTs) with unified `Z30/CAM_NAMES.TXT` naming.
- **Fn1 / Fn2 Dual-Dial 2-Row Strip**: Rear command dial switches among 32 film LUTs while the front dial adjusts LUT strength (`10%–100%`) live.
- **Extended Film Grain & Portrait Polish**: Added 4 curated grain presets (Fuji 400 / HP5 / Tri-X 400 / Cine 500) on top of upstream `film-grain` and refined portrait OSD layering.
- **Live Photo Compatibility Fix**: Normalized Motion Photo container output for broader Google / OPPO / Douyin compatibility.
- **Remote 2-Page `i`-Menu Sync**: Extended the 2-page `i`-menu with remote read/write support for visual editing in `halolab-z30-studio`.

### 3. Independent Additions by HaloLab Z30

- **5 GHz STA Wi-Fi Module (`modules/halolab_sta/`)**: Connects the Z30 directly to a phone hotspot or router as a Wi-Fi client for seamless companion app auto-discovery without cutting cellular internet.
- **Bidirectional PTP/IP Extension Protocol (`modules/ptp_ext/`, `0x9F80..0x9F87`)**: Capability discovery, camera look/setting control, shutter/half-press sound & pose table transfer, wireless `WL.PATCH` hot-update, and live-view helper transport.
- **One-Click Portrait Profile Shortcut (`modules/camera_profile/`)**: Switches LUT, AF mode, face AF, skin soften, and soft focus together.
- **In-Camera Video Tone Modes (`src/z30_extensions/features/video/tone_mode.py`)**: SDR / HLG / N-Log tone switching (verified 4K HLG recording, isolated from photo LUTs).
- **150-Pose Vector Library Interface**: Supports 30 on-camera poses (6×5 grid) with vertical feet-flush composition framing (OSD overlay only, never baked into images).
- **11 Brand EXIF Watermarks & In-Camera Frames**: Polaroid border, 35mm sprocket frame, and 11 classic camera brand badges with adaptive light/dark inversion and dual-line EXIF.
- **Neutral-Gain Calibrated SpektraFilm LUTs**: 10 physical film print LUTs adapted from `andreavolpato/spektrafilm` (CC BY-SA 4.0) calibrated for in-camera neutral exposure.

---

## Quick Start (No Stock Firmware Bundled)

> Requires **Nikon Z30 stock firmware C 1.20**. Prepare your own official `Z_30_0120.bin` (34,496,798 bytes, SHA-256 `1a5449ef505f1f347ed4e066a6a3f588ea542240680e83f4ebcae3b16da3434a`).

1. **Flash Loader v2.5 Once** *(skip if already on Loader v2.5)*:
   - Use the upstream **[WonderLantern/wonder-lantern-z30 GUI Builder](https://github.com/WonderLantern/wonder-lantern-z30/releases/latest)** (or build locally from this repository's source) together with your own `Z_30_0120.bin` to generate `EG209020.BIN`.
   - Flash `EG209020.BIN` via **Setup menu → Firmware version → Update**, power off, and **delete `EG209020.BIN` from the SD card**.
2. **Copy HaloLab v6.0 SD Pack**:
   - Download `HaloLab-Z30-v6.0-SD-Pack.zip` from **[Releases · v6.0-halolab](https://github.com/laoziocean-code/HaloLab-Z30/releases/tag/v6.0-halolab)** and copy `Z30/`, `SHUTTER/`, and `SHUTTER.WAV` to the root of your SD card.
   - Optionally install the companion desktop & Android app from **[halolab-z30-studio v0.4.0](https://github.com/laoziocean-code/halolab-z30-studio/releases/tag/v0.4.0)**.
3. **Revert to Stock**:
   - Temporarily: remove the SD card or delete `Z30/`.
   - Permanently: flash your original unmodified `Z_30_0120.bin` via **Setup menu → Firmware version**.

---

## License & Notices

- This repository is licensed under **[Wonder Lantern Community License 2.0 (WLCL 2.0)](LICENSE)**, aligned with upstream.
- Every public binary release corresponds to a tagged public commit in this repository and bundles full license texts. Paid distribution is strictly prohibited.
- See **[NOTICE](NOTICE)**, **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**, and **[licenses/](licenses/)** for prior MIT/WLCL 1.0 records and all third-party notices (including `z30-direct-isp-tool` MIT / MIT-NC and its 2026-12-30 license update notice, Noto CJK OFL 1.1, SpektraFilm CC BY-SA 4.0, and LUT-Studio MIT).
- No rights to Nikon firmware, assets, patents, or trademarks are granted.
