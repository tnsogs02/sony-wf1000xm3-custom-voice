# Sony WF-1000XM3 純 PC（Windows Bluetooth RFCOMM）TWS 雙耳 FOTA 協定規格研究

> **狀態**：已於 Sony WF-1000XM3（FW `3.1.2`）實機完整驗證通過（全程 2 分 52 秒，雙耳同步寫入、RHO 切換與 `TwsCommit` 重啟驗收成功）。
> **來源**：反編譯 Sony 官方 `sound_connect_v13.4.0.apk`（`com.airoha.project.sony.FotaControl2811`、`AirohaRaceOtaMgrS` Ver `1.5.8`），並交叉比對 `aaron-p1/fix-whxm4-voice` 與 Windows Bluetooth Classic 實機驗證。

---

## 1. 傳輸層（Windows 原生 Python 3.13 `AF_BLUETOOTH`）

WF-1000XM3（MT2811 / Airoha AB155x）的語音更新走 **Bluetooth Classic RFCOMM（非 BLE）**。Windows PnP 已確認耳機暴露以下兩個核心 SPP/RFCOMM 服務，且 Python 3.13 原生支援 `socket.AF_BLUETOOTH` + `socket.BTPROTO_RFCOMM`：

| 服務名稱 | SDP UUID | RFCOMM Channel | 用途 |
| :--- | :--- | :---: | :--- |
| **`Serial HPC`** | `96cc203e-5068-46ad-b32d-e316f5e069ba` | `9`（腳本自動由 SDP 解析） | Sony MDR 控制通道（查詢型號／韌體／目前語言、切換「語言更新模式 ON/OFF」） |
| **`Airoha_APP`** | `8901dfa8-5c7e-4d8f-9f0c-c2b70683f5f0` | `21`（腳本自動由 SDP 解析） | Airoha RACE 雙耳 TWS FOTA 引擎通道 |

> **注意**：WF-1000XM3 的 Bluetooth Classic 為單點連線，PC 執行探測或刷寫時需先中斷手機與耳機的藍牙連線，並確保**左右兩耳皆從充電盒取出**且連上電腦。

---

## 2. 核心架構揭密：雙耳 TWS 如何完成同步刷寫？

反編譯 `AirohaRaceOtaMgrS`（`startTwsResumableEraseFotaV2StorageExt` 與 `handleTwsQueriedStates`）後，確認 MT2811 並非透過中繼指令將完整音訊檔逐頁轉發給副耳，而是採用 **兩階段＋角色互換（RHO, Role Handover）＋單次雙邊 Commit** 機制：

```text
[MDR: 語言更新模式 ON]
        │
        ▼
[Phase 1: Dual Query] ── 查詢主耳 L/R、雙耳 FOTA 分區位址、雙耳 FW 版本與狀態
        │
        ▼
[Phase 2: Pass 1 (主耳 Agent)]
  ├─ 0x0433 / 0x0431：檢查雙耳 FOTA 暫存區已擦除點陣圖與 SHA-256
  ├─ 0x0432 Dual Erase：單指令同時擦除主副耳 4 KB 差異區塊
  ├─ 0x0402 Page Program：寫入 256-byte 分頁至目前主耳（跳過全 0xFF 頁）
  ├─ 0x1C01 Integrity Check：主耳驗證外層 SHA-256
  └─ 0x1C06 Write State 0x0311：標記主耳已完成校驗
        │
        ▼
[Phase 3: Role Switch (RHO)] ── 0x1C12 查得 Agent=0x0311, Partner!=0x0311
  └─ 發送 0x0CD7 (FotaStageRoleSwitch) → 左右耳互換主副角色！
        │
        ▼
[Phase 4: Pass 2 (原副耳已接棒為新主耳)]
  ├─ 重新 Dual Query（此時新副耳已為 0x0311，且 Pass 1 已預擦除新主耳！）
  ├─ 0x0402 Page Program：寫入 256-byte 分頁至新主耳
  ├─ 0x1C01 Integrity Check → 0x1C06 Write State 0x0311
  └─ 0x1C12 查得 Agent == 0x0311 且 Partner == 0x0311！
        │
        ▼
[Phase 5: Dual Commit]
  ├─ MDR: 更新模式 OFF → ON
  └─ 發送 0x1C11 (TwsCommit) → 雙耳同時解密、寫入 0x5a5000 並重啟（斷線即成功）
        │
        ▼
[Phase 6: 驗證] ── 重連 MDR 查詢 46 01 02 確認目前語言碼，並關閉更新模式
```

---

## 3. 完整封包指令表（位元組級已確認）

### A. Sony MDR 控制封包（`Serial HPC`，Framing：`3E <escaped: type, seq, u32_be_len, payload, sum> 3C`）
- `DATA_MDR` (`0x0C`)：
  - `00 00` → Protocol Info
  - `04 01` → Model Name (`WF-1000XM3`)
  - `04 02` → Firmware Version (`3.1.2`)
- `DATA_MDR_NO2` (`0x0E`)：
  - `40 01` → Voice Guidance Capability（15 種語言碼）
  - `42 01 02` → 查詢語言更新模式（`01`=OFF、`00`=ON）
  - `44 01 02 00` → **開啟**語言更新模式（回覆 `45 01 02 00`）
  - `44 01 02 01` → **關閉**語言更新模式（回覆 `45 01 02 01`）
  - `46 01 02` → 查詢目前啟用語言（例如 `0x0B` = Japanese、`0x01` = English）
  - `46 01 04` → 查詢 Category ID (`HP001`) 與 15 個 Service ID (`VGIDLPB00xx`)

### B. Airoha RACE TWS FOTA 封包（`Airoha_APP`，Head=`0x15`、Little-Endian：`<BBHH>` = `head, type, len(2+payload), id`）

| 指令／階段 | Command ID | Hex ID | Payload | 完成回覆 Type | 說明 |
| :--- | :---: | :---: | :--- | :---: | :--- |
| FOTA Start (TWS) | `7176` | `0x1C08` | `03`（單耳為 `01`） | `0x5D` | 開啟雙耳 FOTA 工作階段 |
| Query Transmit Interval | `7196` | `0x1C1C` | `01 00` | `0x5D` | 查詢傳輸間隔（逾時可略過） |
| Check Agent Channel | `3284` | `0x0CD4` | *(空)* | `0x5B` | 查詢主耳聲道資訊 |
| TWS Query Partition | `7188` | `0x1C14` | `00` | `0x5D` | 查詢主／副耳 FOTA 分區 `storageType`、位址與長度 |
| Get Agent/Client Version | `7175` | `0x1C07` | `00`（主）/`01`（副） | `0x5D` | 查詢主副耳韌體版本 |
| TWS Query State | `7186` | `0x1C12` | *(空)* | `0x5D` | `b[7..9]` 主耳狀態、`b[9..11]` 副耳狀態（`0x0311` = 已校驗） |
| Active FOTA | `7193` | `0x1C19` | `00` 後再送 `01` | `0x5D` | 啟用前景主動 FOTA（主／副耳） |
| Get Erase Status | `1075` | `0x0433` | `storage, role(0/1), u32 addr, u32 len` | `0x5D` | 回傳每 4 KB 區塊是否已擦除的位元點陣圖 |
| Compare Partition | `1073` | `0x0431` | `storage, role(0/1), u32 addr, u32 len` | `0x5D` | 回傳該區段 SHA-256（供斷點續傳與略過相同區塊） |
| Start Transaction (Single / TWS) | `7178` / `7184` | `0x1C0A` / `0x1C10` | *(空)* | `0x5B` / `0x5D` | 開啟單邊與雙邊寫入交易 |
| Write Agent State | `7174` | `0x1C06` | `u16 state` | `0x5B` | 寫入主耳狀態：`0x0300` / `0x0301` / `0x0310` / `0x0311` |
| TWS Write State | `7187` | `0x1C13` | `u16 state, u16 state` | `0x5D` | 同時寫入雙耳狀態 |
| **Dual Erase (4 KB)** | `1074` | `0x0432` | `stA, u32 lenA, u32 addrA, stP, u32 lenP, u32 addrP` | `0x5D` | 單指令同時擦除雙耳 4 KB 區塊（不需擦的邊填 `len=0`） |
| **Page Program (256 B)** | `1026` | `0x0402` | `storage, 1, u8 crc8, u32 addr, 256B page` | `0x5B` | 寫入 256-byte 分頁至主耳（CRC-8 poly `0x31` bit-reversed；跳過全 `0xFF` 頁） |
| Integrity Check | `7169` | `0x1C01` | `01, role(0/1), storage` | `0x5D` | 校驗已寫入 FOTA 映像之外層 SHA-256 |
| **Role Switch (RHO)** | `3287` | `0x0CD7` | *(空)* | `0x5D` | 觸發 TWS 主副耳角色互換，讓副耳接棒寫入 |
| **TWS Commit** | `7185` | `0x1C11` | *(空)* | `0x5B` + 斷線 | 雙耳同時套用更新並重啟（15 秒內斷線視為成功） |
| Cancel FOTA | `7171` | `0x1C03` | `07 03 <reason>` | `0x5D` | 中止並退出 FOTA 狀態（乾跑收尾用） |

---

## 4. 對應工具與操作方式

1. **零寫入乾跑驗證（[scripts/pc_tws_fota_dryrun.py](../scripts/pc_tws_fota_dryrun.py)）**：
   - 確認 WF-1000XM3 斷開手機、雙耳取出連上 Windows 電腦後執行：
     ```powershell
     .\.venv\Scripts\python.exe scripts\pc_tws_fota_dryrun.py --dry-run
     ```
   - 透過 Windows SDP 自動解析 `ch 9` 與 `ch 21`（不掃描無關埠口），開啟更新模式查詢雙耳分區位址、版本、狀態與擦除點陣圖後，自動發送 `0x1C03` Cancel 並關閉更新模式。
2. **完整雙耳刷寫（[scripts/pc_tws_fota_flash.py](../scripts/pc_tws_fota_flash.py)）**：
   - 執行全自動 Pass 1 → RHO 主副切換重連 → Pass 2 → 雙耳 `0x0311` 確認 → MDR 重連 → `0x1C11` `TwsCommit` → 重啟後自動驗證語言：
     ```powershell
     .\.venv\Scripts\python.exe scripts\pc_tws_fota_flash.py --bin data\custom\0B_japanese_custom.bin
     ```
   - 若僅想測試雙耳傳輸與完整性校驗而不套用，可附加 `--stage-only`。
