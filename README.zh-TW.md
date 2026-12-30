# Sony WF-1000XM3 自訂提示語音工具組

[English](README.md) | **繁體中文** | [简体中文](README.zh-CN.md) | [日本語](README.ja.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Device: Sony WF-1000XM3](https://img.shields.io/badge/Device-Sony%20WF--1000XM3%20(FW%203.1.2)-black.svg)](#技術規格已實機驗證)
[![Flash Time: ~3 min](https://img.shields.io/badge/PC%20TWS%20FOTA-~3%20min%20(免手機)-brightgreen.svg)](#方案一windows-pc-藍牙直連雙耳刷寫推薦約-3-分鐘)

一套安全、可逆、免拆機、免 Root 的 **Sony WF-1000XM3（韌體 3.1.2）** 內建語音提示（Voice Guidance）**解包、音訊品管、轉碼、重打包與實機雙耳刷寫工具鏈**。

本專案已於實機 **WF-1000XM3（FW 3.1.2）** 完整驗證通過以下兩種刷寫路線：
1. **Windows PC 藍牙直連 TWS FOTA（推薦，實測 2 分 52 秒）**：免手機、免重簽 APK、免憑證、免代理，一條指令完成雙耳刷寫與驗收。
2. **無 Root Android 單域 HTTPS 代理（備案）**：由 Sony 原廠 Sound Connect App 執行傳輸，僅在暫時性 APK 內綁定單一網域 `info.update.sony.net` 憑證，不在手機安裝任何系統憑證。

---

## 核心特色

- **純 PC 雙耳 TWS 一鍵刷寫（約 3 分鐘）**：透過 Windows 原生 Bluetooth Classic RFCOMM 直連 `Serial HPC`（Sony MDR）與 `Airoha_APP`（Airoha RACE），完整實作雙耳同步擦除（`0x0432`）、分頁寫入（`0x0402`）、完整性校驗（`0x1C01`）、RHO 主副角色互換（`0x0CD7`）與雙耳同步提交（`0x1C11`）。
- **原廠 Bootloader 安全護城河**：絕不直接覆寫運行中的語音分區或主韌體。所有資料一律寫入耳機回報的 FOTA 暫存區（`0x00625000`），由原廠 Bootloader 驗證內外層 SHA-256 後才套用；隨時可透過原廠 App 切回官方語言還原。
- **純唯讀 BLE 金鑰重現（免拆機）**：透過純唯讀 `RACE_STORAGE_PAGE_READ`（`0x0403`）傾印 64 KB Bootloader 並驗證 WF-1000XM3 專屬 AES-128-CBC 金鑰與 IV，零寫入操作。
- **100% 位元級 Round-Trip 打包器**：完整支援 512 KiB 映像（29 槽位）、LZMA1 壓縮（`props=0x5D`、`dict=16 KiB`）、`0xFF` AES 區塊補齊、AES-128-CBC 加密與內外層 SHA-256 自動雙重校驗。
- **內建音訊品管與實戰語音 AI 提示詞**：提供 WAV 品管腳本（`audit_custom_audio.py`，檢查前後靜音、尾音斷崖衰減、LUFS 響度與 512 KiB 容量）以及實機驗證過的外部語音 AI 提示詞模板（[docs/japanese_voice_prompts.md](docs/japanese_voice_prompts.md)）。

---

## 技術規格（已實機驗證）

| 項目 | 實測確認值 |
| :--- | :--- |
| 硬體晶片架構 | 藍牙主控：**MediaTek MT2811**（Airoha AB155x / ARM Cortex-M4）· 降噪：**Sony QN1e** · 電源管理：**MediaTek MT6388P** · 快閃記憶體：雙耳各 128 Mb (16 MB) SPI NOR（`Q128FWY`），TWS MCSync 同步（詳見 [docs/hardware_and_format.md](docs/hardware_and_format.md)） |
| 驗證韌體版本 | `3.1.2`（`HP001/MDRID293100`，產品代碼 `2931`） |
| 官方語音包清單 | `https://info.update.sony.net/HP001/VGIDLPB00{XX}/info/info.xml`（共 15 種語言） |
| 驗證機制 | 外層 `SHA-256(file[0x100:])` + 內層 `SHA-256(512 KiB image)`（無非對稱簽章） |
| 壓縮與加密 | 原始 LZMA1（`lc=3, lp=0, pb=2, dict=0x4000`）→ `0xFF` 補齊至 16B 倍數 → AES-128-CBC |
| 語音分區 | `0x80000`（512 KiB）@ `0x5a5000`（Flash XIP `0x085a5000`，位於 1.5 MiB Partition 9 內） |
| FOTA 暫存分區 | `0x00625000`，長度 `0x3FF000`（約 4 MiB，Partition 6） |
| 槽位與音訊格式 | **29 槽位**（17 段語音 + 12 段共用純音效）；MPEG-1 Layer 3 (MP3)、`48,000 Hz`、單聲道 Mono、`64 / 48 / 32 kbps` CBR（無 Xing 標頭） |
| Classic RFCOMM 服務 | `Serial HPC`（`96cc203e-...`，ch 9）+ `Airoha_APP`（`8901dfa8-...`，ch 21） |

---

## 專案目錄結構

```text
.
├── README.md                               # 英文說明（預設）
├── README.zh-TW.md                         # 繁體中文說明
├── README.zh-CN.md                         # 簡體中文說明
├── README.ja.md                            # 日文說明
├── LICENSE                                 # MIT License
├── requirements.txt                        # 跨平台 Python 相依套件
├── docs/
│   ├── hardware_and_format.md              # 硬體晶片、10 組 Flash 分區表、15 語言清單與 FOTA 格式規格
│   ├── japanese_voice_prompts.md           # 29 槽位實聽對照表 + 外部語音 AI 提示詞
│   ├── pc_tws_fota_protocol.md             # Airoha TWS 雙耳 RFCOMM FOTA 位元組級協定規格
│   └── android_proxy_guide.md              # 無 Root Android 單域 HTTPS 代理刷寫指南（備案）
└── scripts/
    ├── fetch_sony_info.py                  # 下載並解密 Sony ENC0003 info.xml 清單
    ├── inspect_vp.py                       # 下載官方 WF-1000XM3 語音包並檢驗標頭
    ├── extract_wf1kxm3_key.py              # 純唯讀 64 KB Bootloader 傾印與金鑰驗證
    ├── unpack_wf1kxm3_vp.py                # 解密並解包官方語音包為 29 個 MP3
    ├── audit_custom_audio.py               # 自訂 WAV 品管健檢（靜音/尾音衰減/LUFS/容量）
    ├── repack_wf1kxm3_vp.py                # 轉碼、重打包、Round-trip 與 SHA-256 驗證
    ├── probe_rfcomm_readonly.py            # 純唯讀 Windows RFCOMM 探測與 MDR 函式庫
    ├── pc_tws_fota_dryrun.py               # 零寫入 TWS Dual Query 乾跑驗證工具
    ├── pc_tws_fota_flash.py                # 獨立 Windows PC 雙耳 TWS 語音包刷寫器
    ├── sony_vp_https_proxy.py              # 單域精準 HTTPS 代理（Android 備案）
    └── build_scoped_soundconnect_apk.py    # 建置單域憑證暫時性 Sound Connect APK（Android 備案）
```

> **著作權說明**：本儲存庫不包含任何 Sony 韌體、語音包（`.bin`）、解包 MP3、APK、私鑰或個人音訊檔（`data/` 已列入 `.gitignore`），官方檔案由腳本於執行時直接從 Sony 公開 CDN 下載。

---

## 快速開始

### 環境需求
- **Python 3.10+**
- **具備藍牙的 Windows 10/11**（方案一：PC 藍牙直連刷寫）
- *（選用）* **JDK 17+**（僅方案二建立 Android 暫時性 APK 時需要）

### 1. 建立虛擬環境並安裝套件
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

### 2. 下載官方語音包並驗證 Round-Trip
```powershell
# 從 Sony 公開 CDN 下載官方 WF-1000XM3 語音包
.\.venv\Scripts\python.exe scripts\inspect_vp.py

# 解密並解包 29 個官方提示音 MP3 至 data/unpacked/
.\.venv\Scripts\python.exe scripts\unpack_wf1kxm3_vp.py

# 執行 100% 位元級 Round-trip 打包器驗證
.\.venv\Scripts\python.exe scripts\repack_wf1kxm3_vp.py --roundtrip
```

*（選用）* 如需自行從手邊耳機透過 BLE 唯讀重現金鑰提取：
```powershell
.\.venv\Scripts\python.exe scripts\extract_wf1kxm3_key.py
```

### 3. 產出並品管自訂語音素材
1. 參考 [docs/japanese_voice_prompts.md](docs/japanese_voice_prompts.md)（含 29 槽位實聽對照表與可直接複製給外部語音 AI 的提示詞），產出 17 個日語 WAV 檔（`prompt_00.wav`～`prompt_28.wav`，48 kHz 單聲道 16-bit PCM）放入 `data/custom/jp/`；其餘 12 個原廠純音效會自動沿用。
2. 執行音訊品管健檢（格式、前後靜音、尾音衰減包絡、LUFS 響度與 512 KiB 容量）：
```powershell
.\.venv\Scripts\python.exe scripts\audit_custom_audio.py data\custom\jp
```

### 4. 封裝並自動驗證自訂語音包
```powershell
.\.venv\Scripts\python.exe scripts\repack_wf1kxm3_vp.py `
  --template data\official\vp\0B_japanese_OTA_V0002.bin `
  --custom-dir data\custom\jp `
  -o data\custom\0B_japanese_custom.bin `
  --bitrate 64
```

---

## 刷寫至 WF-1000XM3

> **刷前檢查**：請確認**左右兩耳皆已取出充電盒**、電量皆 **> 70%**，傳輸過程中請勿放回充電盒或斷線。

### 方案一：Windows PC 藍牙直連雙耳刷寫（推薦，約 3 分鐘）
1. 先斷開手機藍牙連線，將 **WF-1000XM3 雙耳連上 Windows 電腦**。
2. *（建議先執行）* 零寫入乾跑驗證雙耳 RFCOMM 通訊與分區位址：
   ```powershell
   .\.venv\Scripts\python.exe scripts\pc_tws_fota_dryrun.py --dry-run
   ```
3. 執行雙耳刷寫（自動完成雙耳擦除 → 第 1 耳寫入校驗 → RHO 主副切換 → 第 2 耳寫入校驗 → `TwsCommit` 重啟並自動驗證目前語言）：
   ```powershell
   .\.venv\Scripts\python.exe scripts\pc_tws_fota_flash.py --bin data\custom\0B_japanese_custom.bin
   ```
   *（提示：加上 `--stage-only` 可完整測試雙耳上傳、RHO 切換與 SHA-256 校驗但不執行 Commit。）*

### 方案二：無 Root Android 單域 HTTPS 代理（備案）
若偏好由 Sony 官方 Sound Connect App 執行傳輸，請參考 [docs/android_proxy_guide.md](docs/android_proxy_guide.md)。

---

## 同 SoC 其他 Sony 耳機適用性與金鑰提取思路

其他同樣採用 **MediaTek MT2811 / Airoha AB155x**（及相近 AB156x）平台的 Sony 耳機（例如 `HP001` 的 WF-H800／WH-H910N／WH-H810，或 `HP002` 的 WH-1000XM4／WF-SP800N 等）在 FOTA 容器、CDN `ENC0003` 清單與 RFCOMM MDR + Airoha FOTA 協定上高度共通，本專案架構具備跨機型移植潛力（**切勿直接將 WF-1000XM3 的 `.bin` 刷入其他機型**）。

詳細技術方法已完整收錄於 [docs/hardware_and_format.md](docs/hardware_and_format.md) 第 5、6 節：
- **取得機型專屬 AES Key / IV 的完整思路**：兩層金鑰架構、BLE `0x0403` 無缺口唯讀傾印 64 KiB Bootloader、AES S-box 定位、16-byte ASCII 配對搜尋並以完整 LZMA1 解壓比對 `TLV 0x0014` SHA-256 達成 100% 數學驗證（含新版韌體修補限制說明）。
- **跨機型移植 6 項必檢清單**：MDR `46 01 04` 查 Service ID、金鑰或未加密 `comp=1` 確認、語音分區大小與基底位址、槽位數、單裝置 vs TWS 雙耳 FOTA 指令集差異，以及零寫入乾跑驗證。

---

## 安全聲明與免責條款

- 本專案僅供個人合法持有硬體之學習研究、互通性測試與個人化使用。
- **嚴禁使用本工具刷寫主韌體、Bootloader 或對 Flash 進行原始寫入**；`pc_tws_fota_flash.py` 內建嚴格檢查，會拒絕任何非 `0x5a5000 / 512 KiB` 語音分區的映像檔。
- 本儲存庫不含任何 Sony 著作權檔案與個人私鑰；刷寫操作風險由使用者自行承擔。

## 致謝與授權

致謝 [HelgeSverre/sony-vp-extract](https://github.com/HelgeSverre/sony-vp-extract)、[aaron-p1/fix-whxm4-voice](https://github.com/aaron-p1/fix-whxm4-voice)、[lzghzr/MDR_Proxy](https://github.com/lzghzr/MDR_Proxy)、[Plutoberth/SonyHeadphonesClient](https://github.com/Plutoberth/SonyHeadphonesClient)、[REAndroid/APKEditor](https://github.com/REAndroid/APKEditor) 與 [patrickfav/uber-apk-signer](https://github.com/patrickfav/uber-apk-signer)。

本專案採用 [MIT License](LICENSE) 授權釋出。
