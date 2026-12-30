# 無 Root Android 單域 HTTPS 代理安全刷寫指南（備選方案）

> 若使用具備藍牙的 Windows 電腦，建議優先採用免手機、免重簽 APK 的 **PC 藍牙直連 TWS FOTA 方案**（約 3 分鐘，見 [pc_tws_fota_protocol.md](pc_tws_fota_protocol.md) 與根目錄 README）。本指南保留作為透過 Sony 官方 Sound Connect App 傳輸的備選方案。

本流程全程透過 **Sony 原廠 Sound Connect App** 執行雙耳（TWS）原生 FOTA 同步更新，並將自訂語音包掛在**日語槽位（`VGIDLPB000B`）**，同時保留所有其他官方語言（英文、德文等）直連 Sony 伺服器作為隨時可還原的回滾保險。

---

## 為什麼採用「APK 單域憑證綁定」而非安裝系統憑證？
1. **無需 Root**，適用於一般無 Root 的 Android 7.0+ 裝置。
2. **不在手機安裝任何系統／使用者 CA 憑證**：對銀行、行動支付或其他 App **零影響、零監聽風險**。
3. **憑證私鑰僅存在本機電腦**：暫時性 APK 內的 `network_security_config.xml` 僅對單一網域 `info.update.sony.net` 信任由本機腳本生成的一次性憑證（`data/certs/info_update_sony_net_cert.pem`）。
4. 刷完語音包後，移除暫時性 APK 並從 Google Play 裝回原廠 Sound Connect，手機不留任何痕跡。

---

## 步驟 1：生成本機憑證並建置單域 Sound Connect APK（只需執行一次）

在專案根目錄依序執行：
```powershell
# 1. 生成一次性本機憑證並預先驗證自訂 ENC0003 info.xml
.\.venv\Scripts\python.exe scripts\sony_vp_https_proxy.py --prepare-only

# 2. 下載 Sony 官方獨立版 APK 並注入單域憑證設定與簽名
.\.venv\Scripts\python.exe scripts\build_scoped_soundconnect_apk.py
```
腳本會自動：
- 下載 Sony 官方獨立版 `SoundConnect.apk`，以及開源工具 `APKEditor.jar`、`uber-apk-signer.jar`（不改動任何 DEX 程式碼）；
- 僅注入 `network_security_config.xml`（限定只對 `info.update.sony.net` 信任本機憑證）並重新簽名；
- 產出 `data\apk\SoundConnect_local_vp.apk`。

---

## 步驟 2：在 Android 手機安裝暫時性 APK

1. 先移除手機上原本的 Sony Sound Connect App（因簽名不同無法直接覆蓋；耳機藍牙配對本身不受影響）。
2. 將 `data\apk\SoundConnect_local_vp.apk` 傳至 Android 手機安裝（或透過 USB 執行 `adb install data\apk\SoundConnect_local_vp.apk`）。

---

## 步驟 3：啟動本機精準 HTTPS 代理並設定手機 Wi-Fi

1. 在專案根目錄啟動 [sony_vp_https_proxy.py](../scripts/sony_vp_https_proxy.py)：
   ```powershell
   .\.venv\Scripts\python.exe scripts\sony_vp_https_proxy.py
   ```
   - 僅攔截 `info.update.sony.net` 的 **`/HP001/VGIDLPB000B/info/info.xml`** 與 **`0B_japanese_OTA_V0002.bin`**（下發已通過完整 SHA-256 自檢的 `data\custom\0B_japanese_custom.bin`）。
   - 其他所有網域與其他語言（例如英語 `VGIDLPB0001`）一律透明直連原廠伺服器。
2. 在 Android 手機設定 Wi-Fi 手動代理：
   - 伺服器：`<電腦區網 IP>`（例如 `192.168.x.x`，Windows 可於終端機執行 `ipconfig` 查詢）
   - 連接埠：`8888`

---

## 步驟 4：刷前安全檢查與執行語音切換

1. **刷前檢查清單**：
   - WF-1000XM3 左右耳電量皆 **> 70%**，兩耳皆從充電盒取出並連上手機。
   - 目前語音語言應為 **English（英語）**（或其他非日語語言，切換至 **日本語** 時才會觸發完整下載與更新）。
2. 開啟手機上的 Sound Connect：
   - 進入 **系統 → 通知與語音指引 → 語言 → 選擇「日本語」** 並確認更新。
   - 觀察電腦終端機：確認出現
     - `>>> INTERCEPTED MANIFEST GET /HP001/VGIDLPB000B/info/info.xml`
     - `>>> INTERCEPTED VOICE BIN GET /HP001/VGIDLPB000B/contents/0002/0B_japanese_OTA_V0002.bin`
   - 等待 App 完成雙耳傳輸與更新（約 7–10 分鐘，期間請勿放回充電盒或斷線）。

---

## 步驟 5：收尾與驗收

1. 更新完成後，測試降噪切換、開關機與藍牙連線提示音，確認已正確播放自訂日語語音。
2. **收尾清理**：
   - 關閉電腦代理（`Ctrl+C`）。
   - 將手機 Wi-Fi 代理改回「無」。
   - 移除暫時性 Sound Connect，從 Google Play 裝回原廠 Sony Sound Connect（耳機內建語音會永久保留在 Flash 中，不會因重裝 App 消失）。
3. **隨時回滾**：未來若想還原原廠語音，直接在原廠 Play Store 版 Sound Connect 切換語言即可。
