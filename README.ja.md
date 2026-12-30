# Sony WF-1000XM3 カスタム音声ガイダンス ツールキット

[English](README.md) | [繁體中文](README.zh-TW.md) | [简体中文](README.zh-CN.md) | **日本語**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Device: Sony WF-1000XM3](https://img.shields.io/badge/Device-Sony%20WF--1000XM3%20(FW%203.1.2)-black.svg)](#技術仕様実機検証済み)
[![Flash Time: ~3 min](https://img.shields.io/badge/PC%20TWS%20FOTA-~3%20min%20(スマホ不要)-brightgreen.svg)](#方法1windows-pc-bluetooth-直接書き込み推奨約3分)

**Sony WF-1000XM3（ファームウェア 3.1.2）** の内蔵音声ガイダンス（Voice Guidance）を、分解なし・Root 不要・安全かつ復元可能な手順で **展開・音質検査・変換・再パック・左右同時書き込み** するためのツールチェーンです。

実機 **WF-1000XM3（FW 3.1.2）** にて以下の2つの書き込み方式を検証済みです：
1. **Windows PC Bluetooth Classic TWS FOTA 直接書き込み（推奨・実測 2分52秒）**：スマートフォン不要、改造 APK 不要、プロキシ・証明書設定不要。
2. **非 Root Android 単一ドメイン HTTPS プロキシ（代替手段）**：一時的な Sound Connect APK に `info.update.sony.net` 限定のローカル証明書のみを埋め込み、端末にシステム証明書を追加せずに公式アプリ経由で書き込み。

---

## 主な特徴

- **PC 単体での TWS 左右同時書き込み（約3分）**：Windows 標準の Bluetooth Classic RFCOMM 経由で `Serial HPC`（Sony MDR）および `Airoha_APP`（Airoha RACE）と通信し、左右同時消去（`0x0432`）、ページ書き込み（`0x0402`）、整合性検証（`0x1C01`）、RHO ロールハンドオーバー（`0x0CD7`）、左右同時コミット（`0x1C11`）を自動実行します。
- **純正ブートローダーによる安全検証**：動作中の音声パーティションやメインファームウェアを直接書き換えることはありません。すべてのデータは FOTA ステージング領域（`0x00625000`）に書き込まれ、純正ブートローダーが外側・内側の SHA-256 を検証した後にのみ適用されます。いつでも公式アプリから純正言語へ戻せます。
- **読み取り専用の鍵抽出再現**：BLE の読み取り専用コマンド `RACE_STORAGE_PAGE_READ`（`0x0403`）のみで 64 KB ブートローダーを読み出し、WF-1000XM3 専用の AES-128-CBC 鍵・IV を検証できます（書き込み一切なし）。
- **ビット完全一致のラウンドトリップ再パッカー**：512 KiB 音声イメージ（29 スロット）、LZMA1 圧縮（`props=0x5D`、`dict=16 KiB`）、`0xFF` ブロックパディング、AES-128-CBC 暗号化、FOTA TLV ヘッダー、内外 SHA-256 検証を完全実装しています。
- **音声品質検査スクリプト＆実績済み AI 音声プロンプト**：前後無音・語尾フェードアウト断崖・LUFS ラウドネス・512 KiB 容量制限を自動検査する `audit_custom_audio.py` と、実機テスト済みの日本語 TTS／音声 AI 用プロンプト（[docs/japanese_voice_prompts.md](docs/japanese_voice_prompts.md)）を収録しています。

---

## 技術仕様（実機検証済み）

| 項目 | 検証結果 |
| :--- | :--- |
| ハードウェア構成 | Bluetooth SoC：**MediaTek MT2811**（Airoha AB155x / ARM Cortex-M4）・ANC：**Sony QN1e**・PMIC：**MediaTek MT6388P**・Flash：左右各 128 Mb (16 MB) SPI NOR（`Q128FWY`）、TWS MCSync 同期（詳細：[docs/hardware_and_format.md](docs/hardware_and_format.md)） |
| 検証ファームウェア | `3.1.2`（`HP001/MDRID293100`、製品コード `2931`） |
| 公式音声パック URL | `https://info.update.sony.net/HP001/VGIDLPB00{XX}/info/info.xml`（全15言語） |
| 整合性検証 | 外側 `SHA-256(file[0x100:])` + 内側 `SHA-256(512 KiB image)`（非対称署名なし） |
| 圧縮・暗号化 | Raw LZMA1（`lc=3, lp=0, pb=2, dict=0x4000`）→ `0xFF` で16B境界パディング → AES-128-CBC |
| 音声パーティション | `0x80000`（512 KiB）@ `0x5a5000`（Flash XIP `0x085a5000`、1.5 MiB Partition 9 内） |
| FOTA ステージング領域 | `0x00625000`、サイズ `0x3FF000`（約 4 MiB、Partition 6） |
| スロット・音声形式 | **全29スロット**（音声17個＋共通効果音12個）；MPEG-1 Layer 3 (MP3)、`48,000 Hz`、モノラル、`64 / 48 / 32 kbps` CBR（Xing ヘッダーなし） |
| Classic RFCOMM サービス | `Serial HPC`（`96cc203e-...`、ch 9）+ `Airoha_APP`（`8901dfa8-...`、ch 21） |

---

## クイックスタート

### 動作環境
- **Python 3.10 以上**
- **Bluetooth 搭載の Windows 10/11**（方法1：PC 直接書き込み）
- *（任意）* **JDK 17 以上**（方法2：一時 Android APK 作成時のみ）

### 1. 仮想環境の作成と依存パッケージの導入
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

### 2. 公式音声パックの取得とラウンドトリップ検証
```powershell
.\.venv\Scripts\python.exe scripts\inspect_vp.py
.\.venv\Scripts\python.exe scripts\unpack_wf1kxm3_vp.py
.\.venv\Scripts\python.exe scripts\repack_wf1kxm3_vp.py --roundtrip
```

### 3. カスタム日本語音声の生成と品質検査
1. [docs/japanese_voice_prompts.md](docs/japanese_voice_prompts.md)（全29スロット一覧と外部音声 AI 用プロンプトを記載）を参考に、17個の日本語 WAV ファイル（`prompt_00.wav`〜`prompt_28.wav`、48 kHz モノラル 16-bit PCM）を作成し `data/custom/jp/` に配置します。共通の効果音12個は公式パックから自動的に引き継がれます。
2. 品質検査を実行します：
```powershell
.\.venv\Scripts\python.exe scripts\audit_custom_audio.py data\custom\jp
```

### 4. カスタム音声パックの再パックと自動検証
```powershell
.\.venv\Scripts\python.exe scripts\repack_wf1kxm3_vp.py `
  --template data\official\vp\0B_japanese_OTA_V0002.bin `
  --custom-dir data\custom\jp `
  -o data\custom\0B_japanese_custom.bin `
  --bitrate 64
```

---

## WF-1000XM3 への書き込み

> **書き込み前チェック**：**左右両方のイヤホンを充電ケースから取り出し**、バッテリー残量が **70% 以上** であることを確認してください。転送中はケースに戻したり接続を切ったりしないでください。

### 方法1：Windows PC Bluetooth 直接書き込み（推奨・約3分）
1. スマートフォンとの Bluetooth 接続を切り、**WF-1000XM3 の左右両方を Windows PC に接続**します。
2. *（事前確認を推奨）* 書き込みを行わないドライランで RFCOMM 通信とパーティション情報を確認します：
   ```powershell
   .\.venv\Scripts\python.exe scripts\pc_tws_fota_dryrun.py --dry-run
   ```
3. 左右同時書き込みを実行します（左右同時消去 → 片耳書き込み＆検証 → RHO ロール切替 → もう片耳書き込み＆検証 → `TwsCommit` 再起動＆言語確認まで全自動）：
   ```powershell
   .\.venv\Scripts\python.exe scripts\pc_tws_fota_flash.py --bin data\custom\0B_japanese_custom.bin
   ```
   *（`--stage-only` を付けると、コミットせずに左右転送・RHO・SHA-256 検証までを安全にテストできます。）*

### 方法2：非 Root Android + 単一ドメイン HTTPS プロキシ（代替手段）
公式 Sound Connect アプリ経由で転送したい場合は、[docs/android_proxy_guide.md](docs/android_proxy_guide.md) を参照してください。

---

## 同一 SoC 搭載の他機種への応用と鍵抽出アプローチ

同じ **MediaTek MT2811 / Airoha AB155x**（および近縁の AB156x）プラットフォームを採用する他の Sony 製イヤホン・ヘッドホン（`HP001` の WF-H800 / WH-H910N / WH-H810、`HP002` の WH-1000XM4 / WF-SP800N など）は、FOTA コンテナ構造・CDN `ENC0003` マニフェスト・RFCOMM MDR + Airoha FOTA プロトコルに高い共通性があり、本ツールチェーンの手法を応用できる可能性があります（**WF-1000XM3 用の `.bin` を他機種へ直接書き込まないでください**）。

詳細な手順とチェックリストは [docs/hardware_and_format.md](docs/hardware_and_format.md) 第5・6章にまとめています：
- **機種固有 AES Key / IV の抽出アプローチ**：2階層暗号化構造、BLE 読み取り専用 `0x0403` による 64 KiB ブートローダーの欠損なしダンプ、AES S-box 検出、16 バイト ASCII ペア総当たり＋完全 LZMA1 展開および `TLV 0x0014` SHA-256 照合による検証（対策済みファームウェアの制限事項を含む）。
- **他機種移植時の6項目チェックリスト**：MDR `46 01 04` による Service ID 取得、鍵または非暗号化 `comp=1` の確認、音声パーティションサイズ・ベースアドレス、スロット数、単体／TWS 双方の FOTA コマンド差異、書き込みなしのドライラン検証。

---

## 安全上の注意・免責事項

- 本プロジェクトは、ご自身が合法的に所有する機器の研究・相互運用性検証および個人的なカスタマイズのみを目的としています。
- **メインファームウェア、ブートローダー、または生の Flash 書き込みには絶対に使用しないでください。** `pc_tws_fota_flash.py` は `0x5a5000 / 512 KiB` の音声パーティション向け以外のバイナリを自動的に拒否します。
- 本リポジトリにはソニーの著作権物（`.bin`、`.apk`、抽出 MP3 等）や秘密鍵は一切含まれていません。すべての操作は自己責任で行ってください。

## 謝辞・ライセンス

[HelgeSverre/sony-vp-extract](https://github.com/HelgeSverre/sony-vp-extract)、[aaron-p1/fix-whxm4-voice](https://github.com/aaron-p1/fix-whxm4-voice)、[lzghzr/MDR_Proxy](https://github.com/lzghzr/MDR_Proxy)、[Plutoberth/SonyHeadphonesClient](https://github.com/Plutoberth/SonyHeadphonesClient)、[REAndroid/APKEditor](https://github.com/REAndroid/APKEditor)、[patrickfav/uber-apk-signer](https://github.com/patrickfav/uber-apk-signer) の先行研究・ツールに感謝します。

本プロジェクトは [MIT License](LICENSE) の下で公開されています。
