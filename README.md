# HaloLab Z30

**简体中文** · [English](README.en.md)

**本版本基于 Wonder Lantern Z30 二次开发，并非 Wonder Lantern 官方发布。**  
上游项目地址：<https://github.com/WonderLantern/wonder-lantern-z30>

<p align="left">
  <a href="https://github.com/laoziocean-code/HaloLab-Z30/releases"><img src="https://img.shields.io/github/v/release/laoziocean-code/HaloLab-Z30?style=for-the-badge&labelColor=0b3f46&color=d9822b&label=HaloLab%20Release" alt="HaloLab Latest Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-WLCL%202.0-177a7c?style=for-the-badge&labelColor=0b3f46" alt="License: WLCL 2.0"></a>
  <a href="https://github.com/laoziocean-code/halolab-z30-studio"><img src="https://img.shields.io/badge/Companion%20App-HaloLab%20Z30%20Studio%20(MIT)-0b3f46?style=for-the-badge&color=2b6cb0" alt="HaloLab Z30 Studio"></a>
</p>

**HaloLab Z30** 是面向 **Nikon Z30（原厂固件 C 1.20）** 的第三方非官方社区衍生固件扩展，基于 **[WonderLantern/wonder-lantern-z30](https://github.com/WonderLantern/wonder-lantern-z30)** 底座开发，与 Nikon 公司及 Wonder Lantern 官方均无隶属或背书关系。

- **当前最新版本**：**[v6.1-halolab](https://github.com/laoziocean-code/HaloLab-Z30/releases/tag/v6.1-halolab)**（固件构建 `halolab-v28` · 对应本仓库 Tag `v6.1-halolab` 完整源码）
- **配套跨平台客户端（MIT 独立仓）**：**[laoziocean-code/halolab-z30-studio](https://github.com/laoziocean-code/halolab-z30-studio)**（当前 **[v0.5.4](https://github.com/laoziocean-code/halolab-z30-studio/releases/tag/v0.5.4)**，包含 Android arm64 手机伴侣 App 与 Windows 桌面暗房，通过公开 PTP/IP 协议与文件契约解耦）
- **免费开源原则**：遵循 **[Wonder Lantern 社区许可证 2.0（WLCL 2.0）](LICENSE)**，永久免费分发、零账号、无后台，严禁任何形式的付费墙、收费入群或商用倒卖。

> [!WARNING]
> 修改固件有风险，请自担风险。本仓库及 Release **绝不提供也不分发**尼康原厂固件 `Z_30_0120.bin` 或包含原厂字节的加载器镜像 `EG209020.BIN`。刷入前请自行保留未修改的官方 `Z_30_0120.bin`，只要相机仍能进入 **设定菜单 → 固件版本**，即可随时刷回原厂；拔掉 SD 卡或删除卡内 `Z30/` 文件夹重启，相机即恢复纯原厂行为。

---

## 贡献与功能来源说明（清晰区分上游与衍生）

遵循 [WLCL 2.0 第 6 条](LICENSE)，下文按 **「沿用上游实现 / 对上游的改进 / HaloLab 独立新增」** 三类清晰列出本版本全部功能归属：

### 1. 沿用自上游 Wonder Lantern Z30 的核心底座

以下底层框架与核心功能均继承自 **[WonderLantern/wonder-lantern-z30](https://github.com/WonderLantern/wonder-lantern-z30)** 及上游致谢的开源项目（`wonder-lantern-z5`、`z7ii-extensions`、`z30-direct-isp-tool` 等）：

| 类别 | 上游已提供的核心能力 |
| --- | --- |
| 加载与系统底座 | SD 卡动态加载框架（Loader v2.5 + `Z30/WL.PATCH`）、Core API 总线、多页扩展菜单框架、Noto CJK 全字库（8,980 字形）、诊断日志与异常记录导出 |
| 色彩与胶片基础引擎 | 照片 3D LUT 引擎（`DLTP v5` 16.5 MiB / 64 MiB 实时取景预览）、云创色彩（`.NP3` → 1 KiB Direct-ISP 硬件管线）、胶片颗粒基础引擎、柔焦、磨皮、日期水印 |
| 拍摄与视频能力 | 预拍摄（Pre-capture）、实况照片（Live Photo）、六种画幅与遮幅、M 档 900 秒长曝、NEF 压缩选择、Open Gate 3:2、1080p 超采样、码率与慢动作解锁、陀螺仪防抖与 Gyroflow IMU 嵌入、视频方向元数据 |
| 对焦与取景辅助 | 3D 跟踪、Flow 鸟眼 AF 与共享人脸/鸟眼 QNN 推理、AF-C 增强（主体防遮挡/跟踪找回）、手动镜合焦绿点提示与对焦范围锁、对焦框颜色、自定义 DISP 与实时示波器、照片斑马纹、竖拍界面、星光视图、星空红光模式、焦距显示、双击 ISO、两页 `i` 菜单底座 |
| 声音与连接 | 自定义电子快门声音、半按合焦音底座（`HALF.WAV`）、5 GHz Wi-Fi、更快 MTP |

上游各功能的完整技术说明与原文档可查阅仓库内 [docs/features.md](docs/features.md) 与 [docs/](docs/) 目录。

### 2. 在 HaloLab Z30 中对上游功能的改进与扩展

在沿用上述上游实现的基础上，HaloLab 对以下体验与规格进行了扩展与适配：

- **模拟相机槽位翻倍至 64 款**：将机内色彩配置槽从 32 款扩展至 **64 款**（`C01..C32` 共 32 款 0ms 云创 Direct-ISP + `F01..F32` 共 32 款 `DLTP v5` 胶片 3D LUT），支持 `Z30/CAM_NAMES.TXT` 自定义命名与统一管理。
- **Fn1 / Fn2 双拨盘两行切换条**：改进机内快捷切换交互，后拨盘直接切换 32 款胶片 LUT，前拨盘实时调节 LUT 浓度（`10%–100%`）。
- **胶片颗粒与相框质感扩展**：在沿用上游 `film-grain` 管线基础上扩展 4 种胶片颗粒预设（Fuji 400 / HP5 / Tri-X 400 / Cine 500），并优化竖拍直方图与取景层级显示。
- **实况照片导出兼容性修复**：优化 LVP / Motion Photo 封装格式以兼容 Google / OPPO 标准动态照片与抖音直发。
- **`i` 菜单两页扩展集成**：结合 `halolab-z30-studio` 开放两页 `i` 菜单布局的远程读写与可视化编辑。

### 3. HaloLab Z30 独立新增实现

以下模块为 HaloLab Z30 在本仓库中独立新增（均随本仓库以 WLCL 2.0 完整开源）：

- **5 GHz STA 无线联网模块（`modules/halolab_sta/`）**：支持 Z30 主动连接手机热点或家庭路由器，摆脱相机热点单向断网限制，配合 App 自动发现设备。
- **PTP/IP 双向扩展协议（`modules/ptp_ext/`，`0x9F80..0x9F87`）**：开放无线能力查询、相机参数与配方状态读写、快门/半按音与姿势表同步、`WL.PATCH` 无线热更及实时取景辅助传输。
- **一键人像配方快捷键（`modules/camera_profile/`）**：一键联动切换指定 LUT、对焦模式、人脸 AF、磨皮与柔焦组合。
- **机内视频 SDR / HLG / N-Log 三档色调（`src/z30_extensions/features/video/tone_mode.py`）**：支持 4K HLG 直录与拍照 LUT 彻底隔离不串台。
- **150 套矢量人像姿势库接口**：支持机内预装 30 套（6×5 装配板）与竖拍脚底贴边构图参考（仅显示在取景 OSD 层，不写入成片）。
- **11 款经典品牌 EXIF 水印与机内相框**：内置 11 枚经典品牌水印（含斜体哈苏 H、Kodak 红标等，白框/暗底自动反色，带双行 EXIF 与日期独立开关）以及拍立得留白框、模拟胶片齿孔框。
- **64 款模拟相机 SD 卡包（v6.1 重大修复）**：彻底剔除旧版 10 款 CC BY-SA 错域 `sp_*`（Linear 当 sRGB 用导致中灰爆亮与白点封顶 0.85）及 4 款重裁切电影 LUT，全部替换为 MIT / 原创高宽容度源（含 10 款 `33³` 源），`build_64_card_pack.py` 支持直读 `builtin_luts.zip` 中的 `33³` LUT。
- **按模式记忆风格 & PTP/IP / STA 扩展（v24–v28）**：新增 `mode-look-memory`（`WML0..2` / `WMC0`）、`pose_guide` 样式位图（镜像/线框色/缩放）、`0x9F8C` 槽位删除与交换、`0x9F8D` 模式记忆查询，并同步合并上游最新改动。

---

## 快速开始（无原厂固件合规安装指南）

> 仅限 **Nikon Z30 原厂固件 C 1.20**（请先在相机 **设定菜单 → 固件版本** 核对）。  
> 原厂固件 `Z_30_0120.bin` 须由使用者自行从尼康官网下载并核验：34,496,798 字节，SHA-256 `1a5449ef505f1f347ed4e066a6a3f588ea542240680e83f4ebcae3b16da3434a`。

### 第一步：首次刷入加载器 Loader v2.5（仅需一次；已刷过 v5.0 / Loader v2.5 请跳过）

因为本仓库及 Release 不分发任何包含尼康原厂固件字节的 `EG209020.BIN`，首次刷机请用以下任一方式在本地生成加载器：

- **方式 A（推荐，最省心）**：从上游 **[WonderLantern/wonder-lantern-z30 Releases](https://github.com/WonderLantern/wonder-lantern-z30/releases/latest)** 下载官方图形界面打包器，放入你自备的 `Z_30_0120.bin`，点 **「开始：生成加载器」** 写入 SD 卡（Loader v2.5 架构与 HaloLab 完全兼容）。
- **方式 B（从本仓库源码生成）**：克隆本仓库，放入自备的 `Z_30_0120.bin`，按 [docs/source-build-tutorial.md](docs/source-build-tutorial.md) 或 [docs/command-line.md](docs/command-line.md) 在本机生成加载器。

将生成的 `EG209020.BIN` 放入 SD 卡根目录 → 相机进 **设定菜单 → 固件版本 → 更新** → 完成后关机，**务必删掉 SD 卡根目录的 `EG209020.BIN`**。

### 第二步：写入 HaloLab Z30 v6.1 扩展包（老用户直接从此步升级）

1. 前往 **[Releases · v6.1-halolab](https://github.com/laoziocean-code/HaloLab-Z30/releases/tag/v6.1-halolab)** 下载 `HaloLab-Z30-v6.1-SD-Pack.zip`（内含 `Z30/WL.PATCH`、修复版 64 款模拟相机 `.YF4`、快门音效与全部开源许可证，不含原厂固件）。
2. 将压缩包中 `SD卡根目录文件/` 内的 `Z30/`、`SHUTTER/` 与 `SHUTTER.WAV` 直接复制到 SD 卡根目录覆盖（老用户强烈建议同步覆盖 `Z30/LUT/` 以获取修复后的高宽容度 LUT；自定义 `Z30/CAM_NAMES.TXT` 或快门声可提前备份）。
3. 插卡开机看到加载成功提示即可使用；如需无线连接与手机伴侣，前往 **[halolab-z30-studio v0.5.4](https://github.com/laoziocean-code/halolab-z30-studio/releases/tag/v0.5.4)** 下载最新 Android 手机伴侣 APK（Windows 桌面版见 `v0.4.0`）。

### 恢复原厂
- **临时恢复原厂**：拔出 SD 卡，或删除 SD 卡中的 `Z30/` 文件夹后重启，相机立即回到 100% 原厂行为。
- **彻底卸载加载器**：将尼康官网下载的未修改原厂 `Z_30_0120.bin` 放入 SD 卡根目录，进入 **设定菜单 → 固件版本** 覆盖升级一次即可。

---

## 文档导航

| 主题 | 文档链接 |
| --- | --- |
| 源码构建与命令行 | [从源码构建](docs/source-build-tutorial.md) · [命令行打包](docs/command-line.md) · [离线构建指引](PATCH_GUIDE.md) |
| 上游底座功能说明 | [功能与使用说明](docs/features.md) · [照片 LUT](docs/lut-tutorial.md) · [云创色彩](docs/cloud-color.md) · [快门声音](docs/shutter-sound-tutorial.md) |
| 诊断与排障 | [获取支持](SUPPORT.md) · [诊断日志](docs/diagnostic-log.md) · [加载日志代码](docs/card-loader.md) |
| 配套客户端（MIT） | [laoziocean-code/halolab-z30-studio](https://github.com/laoziocean-code/halolab-z30-studio)（Windows 桌面暗房 + Android 手机伴侣） |
| 原理与参与 | [SD 卡加载](docs/card-loader.md) · [构建流程](docs/build.md) · [菜单框架](docs/menu-framework.md) · [更新日志](CHANGELOG.md) |

---

## 致谢上游与开源生态

没有上游扎实精妙的逆向工程与固件架构，就没有 HaloLab Z30 衍生版。衷心感谢所有上游项目与贡献者：

- **[WonderLantern/wonder-lantern-z30](https://github.com/WonderLantern/wonder-lantern-z30)**：核心上游底座与全部基础设施
- **[vic2349/Wonder-Lantern](https://github.com/vic2349/Wonder-Lantern)**：开创 Nikon Z 系列自定义电子快门音与 SD 卡补丁思路的先驱
- **[WonderLantern/wonder-lantern-z5](https://github.com/WonderLantern/wonder-lantern-z5)**：胶片颗粒（`film-grain`）、实况照片（Live Photo）、柔焦与磨皮等核心算法来源
- **[JKWTCN/z7ii-extensions](https://github.com/JKWTCN/z7ii-extensions)**：示波器架构、主体防遮挡、跟踪找回与异常日志导出参考
- **[Miku-Z/z30-direct-isp-tool](https://github.com/Miku-Z/z30-direct-isp-tool)**：EXPEED 6 Direct-ISP 1 KiB 硬件色彩管线编译与校准引擎
- **[shisongsong/lut-studio](https://github.com/shisongsong/lut-studio)**（v1.1.0 MIT）与 **[andreavolpato/spektrafilm](https://github.com/andreavolpato/spektrafilm)**（CC BY-SA 4.0）：内置 LUT 与物理胶片色彩资产

---

## 许可证与合规声明

- 本仓库（`HaloLab-Z30`）采用 **[Wonder Lantern 社区许可证 2.0（WLCL 2.0）](LICENSE)**，与上游项目最新许可证保持一致。
- 每次公开分发的构建均对应本仓库公开源码提交与 Tag，并随附完整许可文本；严禁任何形式的收费分发、付费解锁、付费入群或商业倒卖。
- 既有 MIT / 旧版社区许可说明、第三方组件（包括 `z30-direct-isp-tool` MIT / MIT-NC 白盒引擎及 2026-12-30 上游换证说明、Noto CJK 字形 OFL 1.1、SpektraFilm CC BY-SA 4.0、LUT-Studio MIT 等）详见 **[NOTICE](NOTICE)**、**[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)** 及 **[licenses/](licenses/)** 目录。
- 这些许可证不授予任何 Nikon 固件、资源、专利或商标权利。

## 免费声明与自愿赞赏

本项目衍生源码与发布包**永久完全免费开源**，无任何付费墙或功能限制。自愿赞赏完全不影响免费获取同一版本与全部功能。如果这套工具帮你的 Z30 拍出了满意的照片，欢迎自愿请作者喝一杯蜜雪冰城 🧋：

<p align="center">
  <img src="docs/images/sponsor/wechat_pay.png" alt="微信赞赏码" width="240" />
  &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;
  <img src="docs/images/sponsor/alipay.jpg" alt="支付宝赞赏码" width="240" />
</p>
