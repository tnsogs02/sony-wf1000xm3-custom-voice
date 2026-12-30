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

## 5. 取得機型專屬 AES-128-CBC Key / IV 的逆向思路

Sony 語音更新採用**兩層獨立加密架構**，兩把金鑰來源完全不同：
1. **CDN 清單層（`info.xml`）**：全系列共用同一套公開的 AES-128-ECB 金鑰（來自官方 Companion App，見 [fetch_sony_info.py](../scripts/fetch_sony_info.py)）。
2. **語音包主體層（`.bin` 之 `0x1000+`）**：每個機型各自使用獨立的 16-byte AES-128-CBC **Key** 與 **IV**，硬編碼於耳機 CM4 Bootloader 的 `.rodata` 區段中。

在**不拆機、不寫入任何位元組**的前提下，重現或為同平台新機型提取 Key / IV 的完整思路如下（對應實作：[extract_wf1kxm3_key.py](../scripts/extract_wf1kxm3_key.py)）：

1. **純唯讀 BLE 傾印 CM4 Bootloader**：
   - 連線至耳機開放之 Sony RACE GATT 服務（`dc405470-a351-4a59-97d8-2e2e3b207fbb`）。
   - 僅發送唯讀指令 `RACE_STORAGE_PAGE_READ`（`0x0403`，`storage_type=0x00`），先從 `0x000000` 讀出 Flash 分區表，確認 Partition 1（CM4 Bootloader / FOTA 解密程式）的起始位址與長度（MT2811 典型為 `0x08002000`、64 KiB）。
   - 由於 BLE ATT MTU 限制（如 MTU 242 時單次通知實際回傳 225 bytes payload），每次讀取必須依**實際收到的位元組數**推進位址，才能傾印出完整無缺口的 64 KiB 映像。
2. **確認軟體 AES 與 FOTA 解密流程存在**：
   - 在 64 KiB 映像中搜尋標準 AES Forward S-box 前 16 bytes（`63 7C 77 7B F2 6B 6F C5 30 01 67 2B FE D7 AB 76`；WF-1000XM3 位於 `0x7328`）以及除錯字串 `"lzma start"` / `"AES init"`（WF-1000XM3 位於 `0x0A2E7`）。
3. **無須人工反組譯的自動化金鑰搜尋與 100% 數學驗證**：
   - 實務上 Sony MT2811 Bootloader 的 Key 與 IV 會相鄰存放於 `.rodata` 中，皆為 16-byte NUL 結尾的可列印 ASCII 字串（WF-1000XM3 實測：IV 於 `0x0D274`，後接 `0x00`，Key 於 `0x0D285`）。
   - 掃描映像中所有 16-byte NUL 結尾 ASCII 字串，兩兩配對嘗試解密官方 `.bin` 主體前 16 bytes（`file[0x1000:0x1010]`）：
     - **快速過濾**：檢查明文第 0 byte 是否為 LZMA1 屬性 `0x5D`（`lc=3, lp=0, pb=2`），且第 1–4 bytes 為合法字典大小（如 `0x4000` = 16 KiB）。
     - **絕對驗證**：對通過初篩的配對執行**完整 AES-128-CBC 解密 + 原始 LZMA1 解壓**，並將解壓後的完整映像計算 SHA-256，與 `.bin` 標頭 `TLV 0x0014` 內的 32-byte 雜湊值比對——完全吻合即 100% 確定為正確 Key 與 IV。
4. **資安背景與已知限制（CVE-2025-20700 / CVE-2025-20702）**：
   - 此純軟體唯讀提取依賴 Airoha SDK 遺留於量產韌體的 BLE RACE 介面與 `RACE_STORAGE_PAGE_READ`（`0x0403`）指令；該暴露機制已於 2025 年由 ERNW 正式揭露並編號為 **`CVE-2025-20700`**（BLE GATT 缺少驗證）與 **`CVE-2025-20702`**（量產韌體暴露低階 RACE 記憶體／Flash 介面）。
   - WF-1000XM3 終版韌體停在 2021 年的 `3.1.2` 而未獲後續修補，因此仍可透過純唯讀指令取得 Bootloader；若目標機型的較新韌體已修補此漏洞（例如部分較新版 WH-1000XM4 韌體會回傳 status `0x03` 拒絕讀取），則無法單靠 BLE 讀出 Bootloader，需仰賴公開研究或舊版未修補韌體。
   - 本專案工具僅針對個人合法持有硬體進行純唯讀 Bootloader 讀取以驗證語音包對稱金鑰，絕不包含任何讀取 Link Key、寫入記憶體或劫持連線之功能。

---

## 6. 同 SoC（MediaTek MT2811 / Airoha AB155x）其他 Sony 耳機移植參考

本專案的工具鏈架構（CDN 清單解析、FOTA 容器與 TLV 打包、BLE 唯讀金鑰提取、Windows Bluetooth Classic RFCOMM MDR + Airoha FOTA 刷寫）在底層協定上對**同屬 MediaTek MT2811 / Airoha AB155x（以及相近的 AB156x）平台之 Sony 耳機**具有高度共通性，例如：
- 同代 `HP001` 家族：WF-H800、WH-H910N、WH-H810 等
- 相鄰 `HP002` 家族：WH-1000XM4、WF-SP800N 等

> [!WARNING]
> **嚴禁直接將 WF-1000XM3 的語音包 `.bin` 或寫死的分區位址刷入其他型號！** 不同機型的語音分區大小、目標位址、槽位數與 AES 金鑰皆不相同。

若欲將本專案移植至其他同 SoC Sony 機型，請先透過唯讀查詢逐一確認以下 6 項機型專屬參數：
1. **Category ID 與 Service ID**：透過 MDR `46 01 04`（[probe_rfcomm_readonly.py](../scripts/probe_rfcomm_readonly.py)）直接從耳機讀出該機型的 `HP001`/`HP002` 與 15 個 `VGIDLPBxxxx` 代碼。
2. **AES-128-CBC Key / IV**：依第 5 節思路唯讀提取（或確認該機型語音包是否為未加密的 `comp=1` 原始 LZMA1，部分 `HP001` 機型不需解密）。
3. **語音分區大小與基底位址**：從該機型官方 `.bin` 的 `TLV 0x0012` 讀取目標大小（如 `512 KiB` vs `1 MiB`）與目標位址，並確認 OTA 可替換語言的內部 `base_offset`（避免誤用出廠內建語音槽位）。
4. **Prompt 槽位數與編碼格式**：解包官方 `.bin` 確認實際 Slot 總數（WF-1000XM3 為 29 個，WH-1000XM4 為 54 個）及各槽位 MP3 取樣率／碼率。
5. **單耳 vs TWS 雙耳 FOTA 模式**：頭戴式／頸掛式單裝置需改用單邊 FOTA（`0x1C08` payload `01`、`0x1C00`/`0x1C04`/`0x0404`/`0x1C02`）；真無線 TWS 雙耳則使用本專案實作的雙邊 FOTA（`0x1C08` payload `03`、`0x1C14`/`0x1C12`/`0x0432`/`0x0CD7` RHO/`0x1C11`）。
6. **先跑零寫入乾跑**：修改型號檢核後，務必先執行 `--dry-run`（與 `--stage-only`）驗證分區回報與雙耳校驗正常，再執行正式 Commit。

---

## 7. 安全設計原則（零硬體救磚前提）
- 嚴禁對主韌體（Main FW）、Bootloader、分區表或 NVDM 進行任何寫入。
- 嚴禁直接以底層 RACE Flash 寫入指令覆寫運行中語音分區；所有刷寫皆透過耳機原生 FOTA 暫存分區（`0x00625000`）並交由原廠 Bootloader 驗證後才套用。
- 優先使用非預設 OTA 語言槽位（如日語 `0x0B` 或德語 `0x03`），確保隨時可透過官方 App 切回其他原廠語言還原。
