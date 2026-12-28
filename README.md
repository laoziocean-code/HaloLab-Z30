<p align="center">
  <img src="docs/assets/header.svg" alt="Wonder Lantern Z30" width="100%">
</p>

<p align="center">
  <a href="https://github.com/WonderLantern/wonder-lantern-z30/releases"><img src="https://img.shields.io/github/v/release/WonderLantern/wonder-lantern-z30?style=for-the-badge&labelColor=0b3f46&color=d9822b&filter=builder-v*&label=release" alt="Latest builder release"></a>
  <a href="https://github.com/WonderLantern/wonder-lantern-z30/tags"><img src="https://img.shields.io/github/v/tag/WonderLantern/wonder-lantern-z30?style=for-the-badge&labelColor=0b3f46&color=d9822b&filter=v*&sort=semver&label=firmware" alt="Latest firmware version"></a>
  <a href="https://github.com/WonderLantern/wonder-lantern-z30/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/WonderLantern/wonder-lantern-z30/ci.yml?style=for-the-badge&labelColor=0b3f46&branch=main&label=CI" alt="CI"></a>
  <a href="https://github.com/WonderLantern/wonder-lantern-z30/stargazers"><img src="https://img.shields.io/github/stars/WonderLantern/wonder-lantern-z30?style=for-the-badge&labelColor=0b3f46&color=177a7c" alt="Stars"></a>
  <a href="NOTICE"><img src="https://img.shields.io/badge/license-MIT%20and%20others-177a7c?style=for-the-badge&labelColor=0b3f46" alt="License: MIT and others, see NOTICE"></a>
</p>

# HaloLab Z30（基于 Wonder Lantern Z30 的衍生扩展版）

> [!NOTE]
> **HaloLab Z30 v5.0** 是基于上游开源项目 **[WonderLantern/wonder-lantern-z30](https://github.com/WonderLantern/wonder-lantern-z30)** 深度扩展的衍生分支，面向 **Nikon Z30（原厂固件 C 1.20）** 新增：
> - **32 款双引擎模拟相机**（16 云创 0ms Direct-ISP + 16 真 3D LUT `DLTP v5`）与 **11 大品牌 EXIF 水印**（含斜体哈苏 H 与 Kodak 红标）
> - **光晕（Halation）· 双边琥珀漏光 · 4 种胶片颗粒（Fuji 400 / HP5 / Tri-X 400 / Cine 500）· 拍立得/胶片齿孔相框**
> - **150 套矢量人像姿势库接口**（机内预装 30 套，支持 `i` 键双行波轮与竖拍脚底贴边）
> - **PTP/IP 无线双向扩展协议（`0x9F80..0x9F87`）**：配合开源跨平台客户端 **[halolab-z30-studio](https://github.com/laoziocean-code/halolab-z30-studio)**（Windows 桌面暗房 + Android 手机伴侣），支持手机无线实时监看、实况照片直存、AI 识图调色与参数秒推。
> - **📦 小白傻瓜包直接下载**：前往 **[Releases · v5.0-halolab](https://github.com/laoziocean-code/HaloLab-Z30/releases/tag/v5.0-halolab)** 获取开箱即用全套压缩包（`HaloLab-Z30-v5.0-AllInOne.zip`）。

---

# Wonder Lantern Z30（上游原版完整说明）

**简体中文** · [English](README.en.md)

**Nikon Z30（固件 C 1.20）** 的非官方固件扩展，给相机加上照片 LUT、实时示波器、3D 跟踪、预拍摄等 31 项功能。只适用于 Z30，与 Nikon 无关。

加载器固件**只需刷一次**。之后所有功能都在存储卡的 `Z30/WL.PATCH` 里，换功能就是换这个文件；拔掉卡，相机就恢复原厂行为。

> [!WARNING]
> 修改固件有风险。刷入前请保留未修改的 `Z_30_0120.bin`，并确认自己知道怎样从 **设定菜单 → 固件版本** 升级：只要能进入这个页面，就能刷回原厂固件。

## 功能

| 类别 | 功能 |
| --- | --- |
| 色彩与效果 | [照片 LUT](docs/lut-tutorial.md)（16 个槽位，取景实时预览）、[云创色彩](docs/cloud-color.md)（`.NP3` 配方）、[胶片颗粒](docs/film-grain.md)、柔焦、磨皮、[日期水印](docs/date-stamp.md) |
| 照片 | [预拍摄](docs/jpeg-precapture-queue.md)、[实况照片](docs/live-photo.md)、[六种画幅](docs/aspect-profiles.md)、M 档最长 900 秒曝光、[NEF 压缩选择](docs/nef-compression.md) |
| 视频 | [Open Gate 3:2](docs/open-gate-32-readout.md)、[1080p 超采样](docs/oversampled-1080p.md)、[更高码率与更长慢动作](docs/bitrate-slowmo-uncap.md)、[陀螺仪防抖](docs/gyro-evr.md)、[Gyroflow 元数据](docs/imu-embedding.md)、[方向元数据](docs/video-rotation.md) |
| 对焦 | [3D 跟踪](docs/3d-tracking.md)、[AF-C 增强](docs/af-tracker.md)、[对焦范围锁与距离标尺](docs/lens-focus-lock.md)、[对焦框颜色](docs/af-frame-colour.md)、[对焦跳变确认](docs/af-jump-confirm.md) |
| 取景与操作 | [自定义 DISP 与示波器](docs/custom-disp.md)、[照片斑马纹](docs/photo-zebra.md)、[竖拍界面](docs/portrait-ui.md)、[星光视图](docs/starlight.md)、星空红光模式、[焦距显示](docs/focal-length.md)、[双击 ISO](docs/iso-double-click.md)、两页 `i` 菜单 |
| 声音与连接 | [自定义快门声音](docs/shutter-sound-tutorial.md)、半按合焦音（实验性，默认关闭）、5 GHz Wi-Fi、更快的 MTP |

每项功能的说明、限制、菜单位置和实机验证情况见 **[功能与使用说明](docs/features.md)**。

## 快速开始

### 准备原厂固件

仓库不提供原厂固件，请自行准备。打包工具只接受这个文件：`Z_30_0120.bin`，34,496,798 字节，SHA-256 `1a5449ef505f1f347ed4e066a6a3f588ea542240680e83f4ebcae3b16da3434a`。

### 图形界面（Windows / macOS，推荐）

1. 从 [Releases](https://github.com/WonderLantern/wonder-lantern-z30/releases/latest) 下载程序，**完整解压**，把 `Z_30_0120.bin` 放进解压后的文件夹，再打开程序。
2. **刷入加载器（只需一次）。** 选择存储卡，点“开始：生成加载器”，然后在相机的 **设定菜单 → 固件版本** 里刷入。先不放功能文件，确认相机和原厂一样、固件版本页能正常打开。
3. **写入功能。** 把卡插回电脑，勾选功能，点“写入功能”，再插回相机开机。

以后换功能或更新版本只做第 3 步；需要更新加载器时，程序会提示。

截图、系统安全提示和常见问题见 **[图形界面打包教程](docs/gui-tutorial.md)**。程序没有代码签名，可以先核对 Release 页面的 SHA-256。Linux 暂时没有打包版，请[从源码构建](docs/source-build-tutorial.md)或用[命令行](docs/command-line.md)。

> [!NOTE]
> - 存储卡用 exFAT 或 FAT32 都可以；v2.2 及更早的加载器只支持 exFAT。
> - 程序（`builder-vX.Y.Z`）和固件功能（`vX.Y.Z`）各有版本号。程序会自动取最新的固件功能，只有它自己更新时才需要重新下载。v0.8.x 及更早的程序请重新下载一次。

## 文档

| 想做什么 | 看哪里 |
| --- | --- |
| 安装和换功能 | [图形界面打包教程](docs/gui-tutorial.md) · [命令行打包](docs/command-line.md) · [从源码构建](docs/source-build-tutorial.md) · [离线构建指引](PATCH_GUIDE.md) |
| 使用功能 | [功能与使用说明](docs/features.md) · [照片 LUT](docs/lut-tutorial.md) · [云创色彩](docs/cloud-color.md) · [快门声音](docs/shutter-sound-tutorial.md) |
| 解决问题 | [获取支持](SUPPORT.md) · [诊断日志](docs/diagnostic-log.md) · [加载日志代码](docs/card-loader.md) |
| 开发调试 | [Z30 USB 直连调试与 Agent 指南（菜单遥控、截图、拍摄与成片读取）](docs/usb-remote-debug.md) |
| 参与开发 | [贡献指南](CONTRIBUTING.md) · [行为准则](CODE_OF_CONDUCT.md) · [安全政策](SECURITY.md) · [更新日志](CHANGELOG.md) |
| 了解原理 | [SD 卡加载](docs/card-loader.md) · [构建流程](docs/build.md) · [验证说明](docs/verification.md) · [菜单框架](docs/menu-framework.md) · [z30-sapp](https://github.com/WonderLantern/z30-sapp)（引导区与恢复通道） |

其他专题文档都在 [docs](docs/) 里，以中文为主。

## 鸣谢

首先衷心感谢所有核心上游开源项目与创作者（没有上游扎实精妙的底层逆向与固件架构，就没有 HaloLab Z30 衍生版）：

- **[WonderLantern/wonder-lantern-z30](https://github.com/WonderLantern/wonder-lantern-z30)**：本项目核心上游底座（提供 SD 卡加载框架、Core API 总线、64 MiB / DLTP v5 3D LUT 引擎、云创 Direct-ISP、电影宽幅、Gyroflow、实况照片、预拍摄、Open Gate、对焦增强与全部 CJK 字库等基础设施）。
- **[vic2349/Wonder-Lantern](https://github.com/vic2349/Wonder-Lantern)**：最初开辟 Nikon Z 系列自定义电子快门音与 SD 卡补丁思路的先驱项目。
- **[WonderLantern/wonder-lantern-z5](https://github.com/WonderLantern/wonder-lantern-z5)**：提供胶片颗粒（`film-grain`）、柔焦（`soft-focus`）、磨皮（`skin-soften`）与 NEF XMP 写入等核心算法设计。
- **[Miku-Z/z30-direct-isp-tool](https://github.com/Miku-Z/z30-direct-isp-tool)**：EXPEED 6 Direct-ISP 1 KB 硬件直出编译算法参考。
- **[andreavolpato/spektrafilm](https://github.com/andreavolpato/spektrafilm)**：提供高质量物理胶片模拟 LUT 开源资产（CC BY-SA 4.0）。

同时感谢上游所有[贡献代码](https://github.com/WonderLantern/wonder-lantern-z30/graphs/contributors)、[提交问题与建议](https://github.com/WonderLantern/wonder-lantern-z30/issues?q=is%3Aissue)以及参与实机测试的朋友！

<a href="https://github.com/WonderLantern/wonder-lantern-z30/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=wonderlantern/wonder-lantern-z30&max=100" alt="代码贡献者头像">
</a>

## 开源声明与自愿赞赏

本项目衍生代码与配套全能傻瓜安装包**永久完全免费开源**，无任何付费墙或功能限制，亦严格遵守 `Wonder Lantern Community License`（禁止任何形式的收费分发与商业倒卖）。

如果这套工具帮你的 Z30 拍出了满意的照片，欢迎自愿请作者喝一杯蜜雪冰城 🧋（纯粹自愿支持，不影响任何免费使用）：

<p align="center">
  <img src="docs/images/sponsor/wechat_pay.png" alt="微信赞赏码" width="240" />
  &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;
  <img src="docs/images/sponsor/alipay.jpg" alt="支付宝赞赏码" width="240" />
</p>

## 许可

原创代码和文档以 [MIT](LICENSE) 为主。菜单框架、照片 LUT 与效果、画幅、对焦、声音等文件采用 [Wonder Lantern Community License](licenses/Wonder-Lantern.txt)，**禁止收费分发**；云创色彩的白盒引擎**仅限非商业用途**。各文件以开头的 SPDX 标记为准，范围见 [NOTICE](NOTICE)，清单与第三方来源见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。这些许可证不授予 Nikon 固件、资源或商标的任何权利。

## Star 走势

<a href="https://star-history.com/#WonderLantern/wonder-lantern-z30&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=WonderLantern/wonder-lantern-z30&type=Date&theme=dark">
    <img src="https://api.star-history.com/svg?repos=WonderLantern/wonder-lantern-z30&type=Date" alt="Star 走势图" width="600">
  </picture>
</a>
