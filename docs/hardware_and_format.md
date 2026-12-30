# Sony WF-1000XM3 硬體架構、分區表與語音包二進位規格參考

本文件彙整 **Sony WF-1000XM3（產品代碼 `2931`、韌體 `3.1.2`）** 實機驗證完成之硬體晶片資訊、Flash 分區佈局、Sony CDN 官方語音清單與 FOTA 容器格式。

---

## 1. 硬體架構（基於拆解資料與實機確認）

- **藍牙主控 SoC**：MediaTek **MT2811**（隸屬 MediaTek / Airoha **AB155x** 平台家族，ARM Cortex-M4 核心，支援 XIP 與硬體 AES）
- **降噪處理器**：Sony **QN1e**
- **電源管理 IC**：MediaTek **MT6388P**
- **外部快閃記憶體**：128 Mb（16 MB）SPI NOR Flash（如 `Q128FWY`）
- **TWS 雙耳架構**：左右耳各自具備獨立主控晶片與 SPI Flash，透過 Airoha MCSync 同步，**雙耳皆存有完整語音提示映像**，更新時由 RHO（Role Handover）主副切換完成雙邊寫入並同步提交。

---

## 2. 實機 Flash 分區表（唯讀傾印自 FW `3.1.2`）

透過純唯讀 BLE `RACE_STORAGE_PAGE_READ`（`0x0403`）自 `0x000000` 讀出之 10 組分區定義（XIP 映射基底 `0x08000000`）：

| Partition | XIP 位址 | 大小 | 用途備註 |
| :---: | :---: | ---: | :--- |
| 0 | `0x08001000` | `0x001000` (4 KiB) | Security / Header |
| 1 | `0x08002000` | `0x010000` (64 KiB) | **CM4 Bootloader / FOTA 解密程式**（AES S-box @ `0x7328`、IV @ `0x0D274`、Key @ `0x0D285`） |
| 2 | `0x08012000` | `0x020000` (128 KiB) | NVDM（系統設定與校準參數） |
| 3 | `0x0822b000` | `0x27a000` (~2.48 MiB) | 主系統韌體區段 |
| 4 | `0x0812c000` | `0x0a7000` (668 KiB) | DSP / 韌體區段 |
| 5 | `0x081d3000` | `0x058000` (352 KiB) | 韌體／資源區段 |
| 6 | `0x08625000` | `0x400000` (4 MiB) | **FOTA 暫存分區**（`0x1C14` 回報可用區段 `0x00625000`、長度 `0x3FF000`） |
| 7 | `0x08032000` | `0x07a000` (488 KiB) | 系統區段 |
| 8 | `0x080ac000` | `0x080000` (512 KiB) | 系統區段 |
| 9 | `0x084a5000` | `0x180000` (1.5 MiB) | **語音提示總區（3 × 512 KiB）**：`0x084a5000`（英文）、`0x08525000`（中文）、**`0x085a5000`（可替換 OTA 語言槽位）** |

---

## 3. Sony 官方 CDN 清單與 15 種語音包

Sony 更新伺服器清單採 `ENC0003`（AES-128-ECB + `HAS0003` SHA-1 校驗，對應腳本：[fetch_sony_info.py](../scripts/fetch_sony_info.py)）：

- **主韌體（不含語音）**：`https://info.update.sony.net/HP001/MDRID293100/info/info.xml` → `UPG_NOVP_2931_3.1.2_enc.bin`（`3.1.2`，1,022,160 bytes）
- **語音包清單規則**：`https://info.update.sony.net/HP001/VGIDLPB00{XX}/info/info.xml`（版本皆為 `0.0.2`，免責檔名含產品碼 `HDX-2931`）

| Service ID | `MdrLanguage` | 語言 | 檔名 | 大小 (Bytes) |
| :--- | :---: | :--- | :--- | ---: |
| `VGIDLPB0001` | `0x01` | English | `01_english_OTA_V0002.bin` | 433,056 |
| `VGIDLPB0002` | `0x02` | French | `02_french_OTA_V0002.bin` | 442,416 |
| `VGIDLPB0003` | `0x03` | German | `03_german_OTA_V0002.bin` | 434,880 |
| `VGIDLPB0004` | `0x04` | Spanish | `04_spanish_OTA_V0002.bin` | 423,952 |
| `VGIDLPB0005` | `0x05` | Italian | `05_italian_OTA_V0002.bin` | 442,384 |
| `VGIDLPB0006` | `0x06` | Portuguese | `06_portuguese_OTA_V0002.bin` | 464,880 |
| `VGIDLPB0007` | `0x07` | Dutch | `07_dutch_OTA_V0002.bin` | 427,664 |
| `VGIDLPB0008` | `0x08` | Swedish | `08_swedish_OTA_V0002.bin` | 462,352 |
| `VGIDLPB0009` | `0x09` | Finnish | `09_finnish_OTA_V0002.bin` | 454,464 |
| `VGIDLPB000A` | `0x0A` | Russian | `0A_russian_OTA_V0002.bin` | 451,040 |
| `VGIDLPB000B` | `0x0B` | Japanese | `0B_japanese_OTA_V0002.bin` | 467,264 |
| `VGIDLPB000D` | `0x0D` | Brazilian Portuguese | `0D_brazilian_portuguese_OTA_V0002.bin` | 454,400 |
| `VGIDLPB000F` | `0x0F` | Korean | `0F_korean_OTA_V0002.bin` | 438,352 |
| `VGIDLPB0010` | `0x10` | Turkish | `10_turkish_OTA_V0002.bin` | 447,104 |
| `VGIDLPB00F0` | `0xF0` | Chinese | `F0_chinese_OTA_V0002.bin` | 454,608 |

---

## 4. 語音包 FOTA 容器結構與加解密參數

```text
0x0000 - 0x001F (32 B)   : 外層 SHA-256(file[0x100 : end])
0x0020 - 0x00FF (224 B)  : 0xFF 填充
0x0100 - 0x0FFF          : TLV Metadata Block（剩餘空間填 0xFF）
  ├─ Tag 0x0011 (10 B)   : comp=2 (LZMA+AES), flag=1, body_offset=0x1000, body_size (16B 對齊)
  ├─ Tag 0x0013 (28 B)   : "verion_string\0" + 0xFF（原廠即為此拼字）
  ├─ Tag 0x0012 (16 B)   : count=1, offset=0x1000, size=0x80000 (512 KiB), addr=0x5a5000
  └─ Tag 0x0014 (36 B)   : algo=1, 內層 SHA-256(解壓後的 512 KiB 原始語音映像)
0x1000 - end             : AES-128-CBC( LZMA1_alone(512 KiB image) + 0xFF 補齊至 16B 倍數 )
```

- **LZMA1 參數**：`props=0x5D`（`lc=3, lp=0, pb=2`）、`dict_size=0x4000`（16 KiB）、未壓縮長度固定 `0x80000`（512 KiB）。
- **AES-128-CBC 補齊規則**：若 LZMA1 串流非 16 的倍數，尾端以 **`0xFF`** 補齊至 16-byte 邊界（已為 16 倍數時不額外補塊）。
- **512 KiB 語音映像內部佈局**：
  - `0x0000..0x0007`：`u32 lang_code` + `u32 num_entries`（`29`）
  - `0x0008..0x00EF`：`29 × (u32 size, u32 abs_xip_offset)`（OTA 槽位基底 `base_offset = 0x085a5000`）
  - `0x00F0..end`：29 段 MPEG-1 Layer 3 (MP3) 音訊（48,000 Hz / Mono / 64・48・32 kbps CBR，尾端未用區填 `0x00`）

### 與 WH-1000XM4（同屬 MT2811 平台）差異對照

| 項目 | WH-1000XM4 | WF-1000XM3 |
| :--- | :--- | :--- |
| 藍牙 SoC | MediaTek MT2811 (Airoha) | MediaTek MT2811 (Airoha) |
| 外層驗證 | 無非對稱簽章，純 `SHA-256` | 無非對稱簽章，純 `SHA-256` |
| 語音映像大小與目標位址 | `0x100000` (1 MiB) @ `0x0C380000` | `0x80000` (512 KiB) @ `0x5a5000` (`0x085a5000`) |
| 槽位數 | 54 槽位 | **29 槽位**（17 語音 + 12 共用純音效） |
| 刷寫拓撲 | 單裝置（Single FOTA） | **TWS 雙耳（Dual Erase + RHO 互換 + `TwsCommit`）** |
| RFCOMM 服務 | `Serial HPC` (ch 9) + `Airoha_APP` (ch 21) | `Serial HPC` (ch 9) + `Airoha_APP` (ch 21) |

---

## 5. 安全設計原則（零硬體救磚前提）
- 嚴禁對主韌體（Main FW）、Bootloader、分區表或 NVDM 進行任何寫入。
- 嚴禁直接以底層 RACE Flash 寫入指令覆寫運行中語音分區；所有刷寫皆透過耳機原生 FOTA 暫存分區（`0x00625000`）並交由原廠 Bootloader 驗證後才套用。
- 優先使用非預設 OTA 語言槽位（如日語 `0x0B` 或德語 `0x03`），確保隨時可透過官方 App 切回其他原廠語言還原。
