# Sony WF-1000XM3 自定义提示语音工具集

[English](README.md) | [繁體中文](README.zh-TW.md) | **简体中文** | [日本語](README.ja.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Device: Sony WF-1000XM3](https://img.shields.io/badge/Device-Sony%20WF--1000XM3%20(FW%203.1.2)-black.svg)](#技术规格已实机验证)
[![Flash Time: ~3 min](https://img.shields.io/badge/PC%20TWS%20FOTA-~3%20min%20(免手机)-brightgreen.svg)](#方案一windows-pc-蓝牙直连双耳刷写推荐约-3-分钟)

一套安全、可逆、免拆机、免 Root 的 **Sony WF-1000XM3（固件 3.1.2）** 内置语音提示（Voice Guidance）**解包、音频质检、转码、重打包与实机双耳刷写工具链**。

本项目已在实机 **WF-1000XM3（FW 3.1.2）** 上完整验证通过以下两种刷写方案：
1. **Windows PC 蓝牙直连 TWS FOTA（推荐，实测 2 分 52 秒）**：无需手机、无需重签 APK、无需证书与代理，一条命令完成双耳刷写与验收。
2. **无 Root Android 单域 HTTPS 代理（备选）**：由 Sony 官方 Sound Connect App 执行传输，仅在临时 APK 中绑定单一域名 `info.update.sony.net` 证书，不在手机安装任何系统证书。

---

## 核心特性

- **纯 PC 双耳 TWS 一键刷写（约 3 分钟）**：通过 Windows 原生 Bluetooth Classic RFCOMM 直连 `Serial HPC`（Sony MDR）与 `Airoha_APP`（Airoha RACE），完整实现双耳同步擦除（`0x0432`）、分页写入（`0x0402`）、完整性校验（`0x1C01`）、RHO 主副角色互换（`0x0CD7`）与双耳同步提交（`0x1C11`）。
- **原厂 Bootloader 安全校验**：绝不直接覆盖运行中的语音分区或主固件。所有写入均经由耳机 FOTA 暂存分区（`0x00625000`），由原厂 Bootloader 校验内外层 SHA-256 后才应用；随时可通过官方 App 切回官方语言恢复。
- **纯只读 BLE 密钥复现（免拆机）**：通过纯只读 `RACE_STORAGE_PAGE_READ`（`0x0403`）转储 64 KB Bootloader 并验证 WF-1000XM3 专属 AES-128-CBC 密钥与 IV，全程零写入。
- **100% 字节级 Round-Trip 打包器**：完整支持 512 KiB 镜像（29 槽位）、LZMA1 压缩（`props=0x5D`、`dict=16 KiB`）、`0xFF` AES 块填充、AES-128-CBC 加密与内外层 SHA-256 双重自检。
- **内置音频质检与实战语音 AI 提示词**：附带 WAV 质检脚本（`audit_custom_audio.py`，检测前后静音、尾音衰减断崖、LUFS 响度与 512 KiB 容量）及实机验证过的外部语音 AI 提示词模板（[docs/japanese_voice_prompts.md](docs/japanese_voice_prompts.md)）。

---

## 技术规格（已实机验证）

| 项目 | 实测确认值 |
| :--- | :--- |
| 硬件芯片架构 | 蓝牙主控：**MediaTek MT2811**（Airoha AB155x / ARM Cortex-M4）· 降噪：**Sony QN1e** · 电源管理：**MediaTek MT6388P** · 闪存：双耳各 128 Mb (16 MB) SPI NOR（`Q128FWY`），TWS MCSync 同步（详见 [docs/hardware_and_format.md](docs/hardware_and_format.md)） |
| 验证固件版本 | `3.1.2`（`HP001/MDRID293100`，产品代码 `2931`） |
| 官方语音包清单 | `https://info.update.sony.net/HP001/VGIDLPB00{XX}/info/info.xml`（共 15 种语言） |
| 校验机制 | 外层 `SHA-256(file[0x100:])` + 内层 `SHA-256(512 KiB image)`（无非对称签名） |
| 压缩与加密 | 原始 LZMA1（`lc=3, lp=0, pb=2, dict=0x4000`）→ `0xFF` 补齐至 16B 倍数 → AES-128-CBC |
| 语音分区 | `0x80000`（512 KiB）@ `0x5a5000`（Flash XIP `0x085a5000`，位于 1.5 MiB Partition 9 内） |
| FOTA 暂存分区 | `0x00625000`，长度 `0x3FF000`（约 4 MiB，Partition 6） |
| 槽位与音频格式 | **29 槽位**（17 段语音 + 12 段共用纯音效）；MPEG-1 Layer 3 (MP3)、`48,000 Hz`、单声道 Mono、`64 / 48 / 32 kbps` CBR（无 Xing 头） |
| Classic RFCOMM 服务 | `Serial HPC`（`96cc203e-...`，ch 9）+ `Airoha_APP`（`8901dfa8-...`，ch 21） |

---

## 快速开始

### 环境要求
- **Python 3.10+**
- **带蓝牙的 Windows 10/11**（方案一：PC 蓝牙直连刷写）
- *（可选）* **JDK 17+**（仅方案二构建临时 Android APK 时需要）

### 1. 创建虚拟环境并安装依赖
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

### 2. 下载官方语音包并执行 Round-Trip 校验
```powershell
.\.venv\Scripts\python.exe scripts\inspect_vp.py
.\.venv\Scripts\python.exe scripts\unpack_wf1kxm3_vp.py
.\.venv\Scripts\python.exe scripts\repack_wf1kxm3_vp.py --roundtrip
```

### 3. 生成并质检自定义语音素材
1. 参考 [docs/japanese_voice_prompts.md](docs/japanese_voice_prompts.md) 中的 29 槽位对照表与外部语音 AI 提示词，生成 17 个日语 WAV 文件（`prompt_00.wav`～`prompt_28.wav`，48 kHz 单声道 16-bit PCM）放入 `data/custom/jp/`；12 个原厂纯音效会自动保留。
2. 运行音频质检脚本：
```powershell
.\.venv\Scripts\python.exe scripts\audit_custom_audio.py data\custom\jp
```

### 4. 封装并自检自定义语音包
```powershell
.\.venv\Scripts\python.exe scripts\repack_wf1kxm3_vp.py `
  --template data\official\vp\0B_japanese_OTA_V0002.bin `
  --custom-dir data\custom\jp `
  -o data\custom\0B_japanese_custom.bin `
  --bitrate 64
```

---

## 刷写到 WF-1000XM3

> **刷前检查**：确保**左右双耳均已取出充电盒**、电量均 **> 70%**，传输期间切勿放回充电盒或断连。

### 方案一：Windows PC 蓝牙直连双耳刷写（推荐，约 3 分钟）
1. 断开手机蓝牙连接，将 **WF-1000XM3 双耳连接至 Windows 电脑**。
2. *（推荐先运行）* 零写入干跑校验双耳 RFCOMM 通信与分区信息：
   ```powershell
   .\.venv\Scripts\python.exe scripts\pc_tws_fota_dryrun.py --dry-run
   ```
3. 执行双耳直刷（自动完成双耳擦除 → 主耳写入校验 → RHO 主副切换 → 副耳写入校验 → `TwsCommit` 重启并自动验证语言）：
   ```powershell
   .\.venv\Scripts\python.exe scripts\pc_tws_fota_flash.py --bin data\custom\0B_japanese_custom.bin
   ```
   *（提示：附加 `--stage-only` 可完整测试双耳上传、RHO 切换与 SHA-256 校验而不执行 Commit。）*

### 方案二：无 Root Android 单域 HTTPS 代理（备选）
如需由 Sony 官方 Sound Connect App 驱动传输，请参考 [docs/android_proxy_guide.md](docs/android_proxy_guide.md)。

---

## 同 SoC 其他 Sony 耳机适用性与密钥提取思路

其他同样采用 **MediaTek MT2811 / Airoha AB155x**（及相近 AB156x）平台的 Sony 耳机（如 `HP001` 的 WF-H800 / WH-H910N / WH-H810，或 `HP002` 的 WH-1000XM4 / WF-SP800N 等）共享高度一致的 FOTA 容器结构、CDN `ENC0003` 清单与 RFCOMM MDR + Airoha FOTA 协议，本项目架构可作为跨机型移植参考（**严禁直接将 WF-1000XM3 的 `.bin` 刷入其他型号**）。

完整技术思路详见 [docs/hardware_and_format.md](docs/hardware_and_format.md) 第 5、6 节：
- **AES Key / IV 逆向提取思路**：两层密钥架构、通过 BLE 只读指令 `0x0403` 无缺口转储 64 KiB Bootloader、定位 AES S-box 并自动匹配 16-byte ASCII 字符串对，以完整 LZMA1 解压对比 `TLV 0x0014` SHA-256 实现 100% 数学验证（含固件修补限制说明）。
- **跨机型移植 6 项检查清单**：通过 MDR `46 01 04` 查询 Service ID、确认密钥或未加密 `comp=1`、核对语音分区大小与基址、槽位数、单设备与 TWS 双耳 FOTA 指令差异及零写入干跑校验。

---

## 安全声明与免责条款

- 本项目仅用于个人合法持有硬件的学习研究、互操作性测试与个性化定制。
- **严禁用于刷写主固件、Bootloader 或原始 Flash 写入**；`pc_tws_fota_flash.py` 会强制拦截任何非 `0x5a5000 / 512 KiB` 语音分区的镜像。
- 本仓库不包含任何 Sony 版权文件（`.bin`、`.apk`、MP3）或个人私钥；刷写风险由使用者自行承担。

## 致谢与许可

致谢 [HelgeSverre/sony-vp-extract](https://github.com/HelgeSverre/sony-vp-extract)、[aaron-p1/fix-whxm4-voice](https://github.com/aaron-p1/fix-whxm4-voice)、[lzghzr/MDR_Proxy](https://github.com/lzghzr/MDR_Proxy)、[Plutoberth/SonyHeadphonesClient](https://github.com/Plutoberth/SonyHeadphonesClient)、[REAndroid/APKEditor](https://github.com/REAndroid/APKEditor) 与 [patrickfav/uber-apk-signer](https://github.com/patrickfav/uber-apk-signer)。

本项目基于 [MIT License](LICENSE) 开源。
