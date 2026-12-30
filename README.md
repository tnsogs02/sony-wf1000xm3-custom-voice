# Sony WF-1000XM3 Custom Voice Guidance Toolkit

**English** | [繁體中文](README.zh-TW.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Device: Sony WF-1000XM3](https://img.shields.io/badge/Device-Sony%20WF--1000XM3%20(FW%203.1.2)-black.svg)](#technical-specifications-hardware-verified)
[![Flash Time: ~3 min](https://img.shields.io/badge/PC%20TWS%20FOTA-~3%20min%20(No%20Phone)-brightgreen.svg)](#method-1-direct-windows-pc-tws-fota-recommended-3-min)

A safe, reversible, solderless, and root-free toolchain to **unpack, audit, transcode, repack, and flash custom Voice Guidance prompts** onto **Sony WF-1000XM3** earbuds (Firmware `3.1.2`).

Hardware-verified end-to-end on real **WF-1000XM3 (FW 3.1.2)** earbuds via **both**:
1. **Direct Windows PC Bluetooth Classic TWS FOTA (~2m 52s)** — no phone, no modified APK, no HTTPS proxy, no certificates.
2. **Unrooted Android Scoped HTTPS Proxy** — official Sony Sound Connect app with a single-domain certificate scoped strictly to `info.update.sony.net`.

---

## Highlights

- **Standalone PC Dual-Earbud TWS Flasher (~3 min)**: Speaks Sony's exact MDR (`Serial HPC`) + Airoha MT2811 Dual-Device FOTA (`Airoha_APP`) protocol over Windows Bluetooth Classic RFCOMM, including Dual Erase (`0x0432`), Page Program (`0x0402`), Integrity Check (`0x1C01`), Role Handover / RHO (`0x0CD7`), and Dual Commit (`0x1C11`).
- **Safe by Design (Bootloader-Verified)**: Never writes directly to the running voice partition or main firmware. All uploads go through the earbuds' FOTA staging partition (`0x00625000`) and are verified by the factory Bootloader (outer + inner SHA-256) before installation. You can roll back to any official Sony language at any time.
- **Read-Only Key Reproduction**: Reproduces the WF-1000XM3 AES-128-CBC key/IV extraction over BLE using strictly read-only `RACE_STORAGE_PAGE_READ` (`0x0403`) — zero writes, zero hardware modification.
- **Bit-Exact Round-Trip Repacker**: Unpacks and rebuilds all 29 slots inside the 512 KiB voice image with LZMA1 compression (`props=0x5D`, `dict=16 KiB`), `0xFF` AES block padding, AES-128-CBC encryption, FOTA TLV headers, and full outer/inner SHA-256 verification.
- **Built-In Audio QA & AI Prompt Template**: Includes a quantitative WAV QA script (`audit_custom_audio.py`) checking silence, tail-decay cliffs, LUFS consistency, and 512 KiB budget, plus a battle-tested Japanese TTS/Voice AI prompt guide ([docs/japanese_voice_prompts.md](docs/japanese_voice_prompts.md)).

---

## Technical Specifications (Hardware-Verified)

| Parameter | Verified Value |
| :--- | :--- |
| Hardware Architecture | Bluetooth SoC: **MediaTek MT2811** (Airoha AB155x / ARM Cortex-M4) · ANC: **Sony QN1e** · PMIC: **MediaTek MT6388P** · Flash: **128 Mb (16 MB) SPI NOR (`Q128FWY`)** per earbud (TWS MCSync) |
| Tested Firmware | `3.1.2` (`HP001/MDRID293100`, Product Code `2931`) |
| Official Voice Packs | `https://info.update.sony.net/HP001/VGIDLPB00{XX}/info/info.xml` (15 languages) |
| Integrity Verification | Outer `SHA-256(file[0x100:])` + Inner `SHA-256(512 KiB image)` (no asymmetric signature) |
| Compression & Encryption | Raw LZMA1 (`lc=3, lp=0, pb=2, dict=0x4000`) → `0xFF` pad to 16 B → AES-128-CBC |
| Voice Partition | `0x80000` (512 KiB) @ `0x5a5000` (Flash XIP `0x085a5000`, inside 1.5 MiB Partition 9) |
| FOTA Staging Partition | `0x00625000`, length `0x3FF000` (~4 MiB, Partition 6) |
| Audio Slots & Codec | **29 slots** (17 spoken prompts + 12 shared SFX/tones); MPEG-1 Layer 3 (MP3), `48,000 Hz`, Mono, `64 / 48 / 32 kbps` CBR (no Xing header) |
| Classic RFCOMM Services | `Serial HPC` (`96cc203e-...`, ch 9) + `Airoha_APP` (`8901dfa8-...`, ch 21) |

---

## Repository Structure

```text
.
├── README.md                               # English documentation (default)
├── README.zh-TW.md                         # Traditional Chinese documentation
├── README.zh-CN.md                         # Simplified Chinese documentation
├── README.ja.md                            # Japanese documentation
├── LICENSE                                 # MIT License
├── requirements.txt                        # Cross-platform Python dependencies
├── docs/
│   ├── hardware_and_format.md              # Hardware chips, 10-entry Flash partition table, 15 CDN packs & FOTA container spec
│   ├── japanese_voice_prompts.md           # 29-slot verified table + external Voice AI prompt template
│   ├── pc_tws_fota_protocol.md             # Byte-level Airoha TWS Dual-Device RFCOMM FOTA spec
│   └── android_proxy_guide.md              # Unrooted Android single-domain HTTPS proxy guide (fallback)
└── scripts/
    ├── fetch_sony_info.py                  # Fetch & decrypt Sony ENC0003 info.xml manifests
    ├── inspect_vp.py                       # Download official WF-1000XM3 voice packs & inspect headers
    ├── extract_wf1kxm3_key.py              # Read-only 64 KB bootloader dump & AES key verification
    ├── unpack_wf1kxm3_vp.py                # Decrypt & unpack official voice packs into 29 MP3 clips
    ├── audit_custom_audio.py               # Quantitative WAV QA (silence, tail decay, LUFS, 512 KiB fit)
    ├── repack_wf1kxm3_vp.py                # Transcode, repack, round-trip verify & SHA-256 check
    ├── probe_rfcomm_readonly.py            # Read-only Windows RFCOMM probe & MDR client library
    ├── pc_tws_fota_dryrun.py               # Zero-write TWS Dual Query RFCOMM dry-run validator
    ├── pc_tws_fota_flash.py                # Standalone Windows PC TWS dual-earbud voice pack flasher
    ├── sony_vp_https_proxy.py              # Targeted single-domain HTTPS proxy (Android fallback)
    └── build_scoped_soundconnect_apk.py    # Build domain-scoped Sound Connect APK (Android fallback)
```

> **Copyright Note**: No Sony firmware, voice packs (`.bin`), extracted MP3s, APKs, private keys, or personal audio assets are included in this repository (`data/` is gitignored). Official voice packs are downloaded directly from Sony's public CDN at runtime.

---

## Quick Start

### Prerequisites
- **Python 3.10+**
- **Windows 10/11 with Bluetooth** (for Method 1: Direct PC TWS FOTA)
- *(Optional)* **JDK 17+** (only required for Method 2: building a temporary Android APK)

### 1. Set Up Virtual Environment
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

### 2. Download Official Voice Packs & Verify Round-Trip
```powershell
# Download official WF-1000XM3 voice packs from Sony's public CDN
.\.venv\Scripts\python.exe scripts\inspect_vp.py

# Decrypt and extract all 29 official MP3 slots into data/unpacked/
.\.venv\Scripts\python.exe scripts\unpack_wf1kxm3_vp.py

# Run 100% bit-exact round-trip verification of the repacker
.\.venv\Scripts\python.exe scripts\repack_wf1kxm3_vp.py --roundtrip
```

*(Optional)* To independently reproduce the AES-128-CBC key extraction read-only from your own earbuds over BLE:
```powershell
.\.venv\Scripts\python.exe scripts\extract_wf1kxm3_key.py
```

### 3. Prepare & Audit Custom Audio Assets
1. Follow [docs/japanese_voice_prompts.md](docs/japanese_voice_prompts.md) (includes all 29 verified slots and a ready-to-paste external Voice AI / TTS prompt) to generate your 17 spoken WAV files (`prompt_00.wav` – `prompt_28.wav`, 48 kHz Mono 16-bit PCM) and place them in `data/custom/jp/`. The 12 shared sound effects/tones are automatically preserved from the official template.
2. Run the quantitative QA check (format, silence, tail-decay envelope, LUFS loudness, and 512 KiB budget):
```powershell
.\.venv\Scripts\python.exe scripts\audit_custom_audio.py data\custom\jp
```

### 4. Repack & Self-Verify Your Custom Voice Pack
```powershell
.\.venv\Scripts\python.exe scripts\repack_wf1kxm3_vp.py `
  --template data\official\vp\0B_japanese_OTA_V0002.bin `
  --custom-dir data\custom\jp `
  -o data\custom\0B_japanese_custom.bin `
  --bitrate 64
```
The script automatically transcodes WAVs to pure CBR 48 kHz Mono MP3 (no Xing header), packs the 512 KiB image, compresses with LZMA1, encrypts with AES-128-CBC, and re-decrypts the output to verify both outer and inner SHA-256 hashes.

---

## Flashing to WF-1000XM3

> **Pre-Flash Checklist**: Ensure **both earbuds are out of the charging case**, have **> 70% battery**, and stay connected throughout the transfer.

### Method 1: Direct Windows PC TWS FOTA (Recommended, ~3 min)
1. Disconnect the earbuds from your phone and connect **both WF-1000XM3 earbuds** to your Windows PC via Bluetooth.
2. *(Recommended first)* Run a zero-write dry-run to confirm both earbuds respond cleanly over RFCOMM:
   ```powershell
   .\.venv\Scripts\python.exe scripts\pc_tws_fota_dryrun.py --dry-run
   ```
3. Flash both earbuds directly (automatically handles Dual Erase → Pass 1 → RHO Role Handover → Pass 2 → Dual Integrity Check → `TwsCommit` → Reboot & Verification):
   ```powershell
   .\.venv\Scripts\python.exe scripts\pc_tws_fota_flash.py --bin data\custom\0B_japanese_custom.bin
   ```
   *(Tip: Pass `--stage-only` if you want to test full dual-earbud upload + RHO + integrity verification without committing.)*

### Method 2: Unrooted Android + Single-Domain HTTPS Proxy (Alternative)
If you prefer letting the official Sony Sound Connect app drive the transfer (e.g., on non-Windows hosts or as a fallback), see [docs/android_proxy_guide.md](docs/android_proxy_guide.md):
- Generates a one-time local cert scoped strictly to `info.update.sony.net` inside a temporary APK (no system/user CA installed on Android).
- Intercepts only `VGIDLPB000B` (Japanese) while passing all other domains and official languages through untouched.

---

## Porting to Other Sony MT2811 / Airoha Models & Key Extraction Methodology

Because other Sony headphones built on the same **MediaTek MT2811 / Airoha AB155x** (and related AB156x) platform share the same FOTA container structure, Sony CDN `ENC0003` manifest format, and RFCOMM MDR + Airoha FOTA protocols (for example `HP001` models such as WF-H800 / WH-H910N / WH-H810, or `HP002` models such as WH-1000XM4 / WF-SP800N), the same methodology can be adapted to other models — **never flash WF-1000XM3 binaries directly onto another model**.

See [docs/hardware_and_format.md](docs/hardware_and_format.md) (Sections 5 & 6) for:
- **Step-by-step read-only AES Key / IV extraction methodology**: two-tier key architecture, gapless 64 KiB Bootloader read via BLE `RACE_STORAGE_PAGE_READ` (`0x0403`), AES S-box anchoring, and automated 16-byte ASCII pair search verified mathematically via full LZMA1 decompression + `TLV 0x0014` SHA-256 matching (plus firmware patch caveats).
- **Cross-model porting checklist**: the 6 model-specific parameters to verify read-only before porting (Service IDs via MDR `46 01 04`, Key/IV or unencrypted `comp=1`, voice partition size/base offset, prompt slot count, Single vs. TWS Dual FOTA opcodes, and zero-write `--dry-run`).

---

## Safety & Disclaimer

- This project is provided solely for educational research, interoperability, and personal customization of hardware you legally own.
- **Never flash main firmware, bootloader, or raw flash writes with this tool.** `pc_tws_fota_flash.py` enforces strict pre-flight checks rejecting any binary that does not target the `0x5a5000` (512 KiB) voice partition.
- This repository contains **no copyrighted Sony binaries or audio files** and **no private keys**. Proceed at your own risk.

---

## Acknowledgements & References

- [HelgeSverre/sony-vp-extract](https://github.com/HelgeSverre/sony-vp-extract) — BLE RACE read-only key extraction & voice pack format documentation (MIT)
- [aaron-p1/fix-whxm4-voice](https://github.com/aaron-p1/fix-whxm4-voice) — Sony MT2811 RFCOMM MDR/FOTA protocol research
- [lzghzr/MDR_Proxy](https://github.com/lzghzr/MDR_Proxy) — Sony `ENC0003` manifest format & single-domain `network_security_config` reference
- [Plutoberth/SonyHeadphonesClient](https://github.com/Plutoberth/SonyHeadphonesClient) — Sony MDR Bluetooth RFCOMM reference
- [REAndroid/APKEditor](https://github.com/REAndroid/APKEditor) & [patrickfav/uber-apk-signer](https://github.com/patrickfav/uber-apk-signer) — APK resource repacking & signing tools (downloaded at runtime only)

## License

Released under the [MIT License](LICENSE).
