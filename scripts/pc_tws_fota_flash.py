"""Standalone Windows PC TWS Dual-Device Voice Pack Flasher for Sony WF-1000XM3.

Implements Sony Sound Connect 13.4.0's exact Airoha MT2811/AB155x TWS Dual-Device FOTA
engine (`FotaControl2811` / `AirohaRaceOtaMgrS`) directly over Bluetooth Classic RFCOMM:
  1. Strict offline pre-flight verification of the custom 512 KiB voice pack `.bin`.
  2. MDR Language Update Mode ENABLE (`Serial HPC`).
  3. Pass 1 (Agent): Dual Erase (`0x0432`) -> Program 256B pages (`0x0402`) -> Integrity Check (`0x1C01`) -> `0x0311`.
  4. Role Handover / RHO (`0x0CD7`) -> RFCOMM reconnect -> Agent/Partner roles swap.
  5. Pass 2 (Partner, now Agent): Program 256B pages (`0x0402`) -> Integrity Check (`0x1C01`) -> `0x0311`.
  6. Verify BOTH earbuds report state `0x0311`, then issue single `TwsCommit` (`0x1C11`).
  7. Wait for dual-earbud reboot & verify active language via MDR (`46 01 02`).

SAFETY GUARANTEES:
- Strictly refuses non-voice-pack `.bin` files (TLV 0x0012 MUST target 0x5a5000, size 0x80000).
- NEVER writes directly to the running voice partition; writes ONLY to the FOTA staging
  partition reported by the earbuds (`0x1C14`: 0x00625000) and lets the factory Bootloader
  verify outer + inner SHA-256 before installing.
- Supports `--stage-only` to test the full dual-earbud upload + RHO + integrity check without committing.
"""
import argparse
import hashlib
import os
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pc_tws_fota_dryrun import (
    RACE_CMD,
    RACE_HEAD_FOTA,
    RACE_IND,
    RACE_RESP,
    RaceRfcommClient,
    lookup_sdp_channels_winrt,
    set_mdr_update_mode,
)
from probe_rfcomm_readonly import (
    MDR_DATA_V1,
    MDR_DATA_V2,
    MDR_LANG_NAMES,
    MdrClient,
    find_paired_wf1kxm3_mac,
    race_pack,
)
from repack_wf1kxm3_vp import IMAGE_SIZE, TARGET_ADDR, verify_bin_file

BLOCK_SIZE = 0x1000  # 4 KiB erase block
PAGE_SIZE = 0x100  # 256 B program page

STATE_TWS_ERASING = 0x0300
STATE_TWS_ERASED = 0x0301
STATE_TWS_PROGRAMMING = 0x0310
STATE_TWS_CHECKED = 0x0311


def page_crc8(data: bytes) -> int:
    """Airoha CRC-8: poly 0x31, init 0x00, MSB-first, then bit-reversed."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x31) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    # Bit-reverse 8-bit result
    rev = 0
    for _ in range(8):
        rev = (rev << 1) | (crc & 1)
        crc >>= 1
    return rev


def connect_rfcomm(mac: str, channel: int, timeout: float = 10.0) -> socket.socket:
    s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    s.settimeout(timeout)
    s.connect((mac, channel))
    return s


def dual_query(race: RaceRfcommClient) -> dict:
    """Execute Phase 1 Dual Query (matches AirohaRaceOtaMgrS.queryDualFotaInfo)."""
    p_start = race.send_and_wait(RACE_HEAD_FOTA, 0x1C08, b"\x03", RACE_IND, timeout=8.0)
    if p_start[0] != 0:
        raise RuntimeError(f"0x1C08 TWS FOTA Start failed: status=0x{p_start[0]:02X}")

    try:
        race.send_and_wait(RACE_HEAD_FOTA, 0x1C1C, b"\x01\x00", RACE_IND, timeout=2.5)
    except TimeoutError:
        pass

    p_ch = race.send_and_wait(RACE_HEAD_FOTA, 0x0CD4, b"", RACE_RESP, timeout=5.0)
    if p_ch[0] != 0:
        raise RuntimeError(f"0x0CD4 CheckAgentChannel failed: status=0x{p_ch[0]:02X}")
    agent_is_right = (len(p_ch) > 1 and p_ch[1] == 1)

    p_part = race.send_and_wait(RACE_HEAD_FOTA, 0x1C14, b"\x00", RACE_IND, timeout=8.0)
    if p_part[0] != 0 or len(p_part) < 20:
        raise RuntimeError(f"0x1C14 TWS Query Partition failed: {p_part.hex()}")
    st_a = p_part[2]
    addr_a, len_a = struct.unpack_from("<II", p_part, 3)
    st_p = p_part[11]
    addr_p, len_p = struct.unpack_from("<II", p_part, 12)
    if st_a != st_p or addr_a != addr_p:
        raise RuntimeError(
            f"Agent/Partner FOTA partition mismatch: Agent=({st_a}, 0x{addr_a:X}) vs Partner=({st_p}, 0x{addr_p:X})"
        )

    for role in (0, 1):
        p_ver = race.send_and_wait(RACE_HEAD_FOTA, 0x1C07, bytes([role]), RACE_IND, timeout=8.0)
        if p_ver[0] != 0:
            raise RuntimeError(f"0x1C07 GetVersion(role={role}) failed: status=0x{p_ver[0]:02X}")

    p_st = race.send_and_wait(RACE_HEAD_FOTA, 0x1C12, b"", RACE_IND, timeout=8.0)
    if p_st[0] != 0 or len(p_st) < 5:
        raise RuntimeError(f"0x1C12 TWS Query State failed: {p_st.hex()}")
    state_a, state_p = struct.unpack_from("<HH", p_st, 1)

    info = {
        "agent_side": "RIGHT" if agent_is_right else "LEFT",
        "storage": st_a,
        "addr": addr_a,
        "length": min(len_a, len_p),
        "state_agent": state_a,
        "state_partner": state_p,
    }
    print(
        f"  [QUERY] Agent={info['agent_side']:5s} | FOTA=0x{addr_a:06X} (storage={st_a}, len=0x{info['length']:X}) "
        f"| State: Agent=0x{state_a:04X}, Partner=0x{state_p:04X}"
    )
    return info


def get_erase_bitmap(race: RaceRfcommClient, storage: int, role: int, addr: int, total_len: int) -> list[bool]:
    """Query 0x0433 erase bitmap (True = 4KB block is already erased)."""
    num_blocks = total_len // BLOCK_SIZE
    erased = []
    offset = 0
    while offset < total_len:
        chunk_len = min(0x200000, total_len - offset)
        req = struct.pack("<BBII", storage, role, addr + offset, chunk_len)
        resp = race.send_and_wait(RACE_HEAD_FOTA, 0x0433, req, RACE_IND, timeout=10.0)
        if resp[0] != 0 or len(resp) < 13:
            raise RuntimeError(f"0x0433 GetEraseStatus(role={role}) failed: {resp.hex()}")
        bmap_len = struct.unpack_from("<H", resp, 11)[0]
        bmap = resp[13 : 13 + bmap_len]
        n = chunk_len // BLOCK_SIZE
        for i in range(n):
            bit = 0x80 >> (i % 8)
            erased.append((bmap[i // 8] & bit) == bit)
        offset += chunk_len
    return erased[:num_blocks]


def compare_block_sha(race: RaceRfcommClient, storage: int, role: int, addr: int, length: int) -> bytes:
    """Query 0x0431 SHA-256 of flash range on given role."""
    req = struct.pack("<BBII", storage, role, addr, length)
    resp = race.send_and_wait(RACE_HEAD_FOTA, 0x0431, req, RACE_IND, timeout=15.0)
    if resp[0] != 0 or len(resp) < 43:
        raise RuntimeError(f"0x0431 Compare(role={role}) failed: {resp.hex()}")
    return resp[11:43]


def write_agent_state(race: RaceRfcommClient, state: int):
    resp = race.send_and_wait(RACE_HEAD_FOTA, 0x1C06, struct.pack("<H", state), RACE_RESP, timeout=8.0)
    if resp[0] != 0:
        raise RuntimeError(f"0x1C06 WriteAgentState(0x{state:04X}) failed: status=0x{resp[0]:02X}")


def write_tws_state(race: RaceRfcommClient, state: int):
    resp = race.send_and_wait(RACE_HEAD_FOTA, 0x1C13, struct.pack("<HH", state, state), RACE_IND, timeout=8.0)
    if resp[0] != 0:
        raise RuntimeError(f"0x1C13 TwsWriteState(0x{state:04X}) failed: status=0x{resp[0]:02X}")


def program_current_agent(race: RaceRfcommClient, info: dict, bin_bytes: bytes, pass_label: str):
    """Run one complete staging pass on the current Agent (plus Dual Erase on Pass 1)."""
    storage = info["storage"]
    base_addr = info["addr"]
    num_blocks = (len(bin_bytes) + BLOCK_SIZE - 1) // BLOCK_SIZE
    rounded_len = num_blocks * BLOCK_SIZE

    print(f"\n=== {pass_label} (Current Agent = {info['agent_side']}) ===")
    # Active FOTA (0x1C19) for Agent & Partner
    for role in (0, 1):
        r = race.send_and_wait(RACE_HEAD_FOTA, 0x1C19, bytes([role]), RACE_IND, timeout=8.0)
        if r[0] != 0:
            raise RuntimeError(f"0x1C19 ActiveFota(role={role}) failed: status=0x{r[0]:02X}")

    # Check erase status on BOTH Agent and Partner
    erased_a = get_erase_bitmap(race, storage, 0, base_addr, rounded_len)
    erased_p = get_erase_bitmap(race, storage, 1, base_addr, rounded_len)
    print(
        f"  Erase status ({num_blocks} x 4KB blocks): "
        f"Agent erased={sum(erased_a)}/{num_blocks}, Partner erased={sum(erased_p)}/{num_blocks}"
    )

    # Split bin into 4 KB blocks
    blocks = []
    for k in range(num_blocks):
        chunk = bin_bytes[k * BLOCK_SIZE : (k + 1) * BLOCK_SIZE]
        blocks.append((base_addr + k * BLOCK_SIZE, chunk))

    # Determine which blocks need write / erase on Agent and Partner
    need_write_a = [True] * num_blocks
    need_erase_a = [not e for e in erased_a]
    # Only erase Partner blocks if Partner is NOT already checked (0x0311)!
    partner_done = info["state_partner"] == STATE_TWS_CHECKED
    need_erase_p = [False] * num_blocks if partner_done else [not e for e in erased_p]

    # Quick whole-image SHA compare if first block on Agent is NOT erased (resumable / re-flash optimization)
    if not erased_a[0]:
        non_erased_cnt = 0
        while non_erased_cnt < num_blocks and not erased_a[non_erased_cnt]:
            non_erased_cnt += 1
        if non_erased_cnt > 0:
            cmp_len = sum(len(blocks[i][1]) for i in range(non_erased_cnt))
            want_sha = hashlib.sha256(bin_bytes[:cmp_len]).digest()
            got_sha = compare_block_sha(race, storage, 0, base_addr, cmp_len)
            if got_sha == want_sha:
                print(f"  [SKIP] Agent first {non_erased_cnt} blocks already match SHA-256!")
                for i in range(non_erased_cnt):
                    need_write_a[i] = False
                    need_erase_a[i] = False

    # Start Transaction (Agent 0x1C0A + TWS 0x1C10)
    r_tx1 = race.send_and_wait(RACE_HEAD_FOTA, 0x1C0A, b"", RACE_RESP, timeout=8.0)
    if r_tx1[0] != 0:
        raise RuntimeError(f"0x1C0A StartTransaction failed: status=0x{r_tx1[0]:02X}")
    if not partner_done:
        r_tx2 = race.send_and_wait(RACE_HEAD_FOTA, 0x1C10, b"", RACE_IND, timeout=8.0)
        if r_tx2[0] != 0:
            raise RuntimeError(f"0x1C10 TwsStartTransaction failed: status=0x{r_tx2[0]:02X}")

    # Dual Erase any blocks that need erasing
    erase_addrs_a = [blocks[i][0] for i in range(num_blocks) if need_erase_a[i]]
    erase_addrs_p = [blocks[i][0] for i in range(num_blocks) if need_erase_p[i]]
    total_erases = max(len(erase_addrs_a), len(erase_addrs_p))
    if total_erases > 0:
        print(f"  Erasing blocks via 0x0432 Dual Erase (Agent={len(erase_addrs_a)}, Partner={len(erase_addrs_p)})...")
        write_agent_state(race, STATE_TWS_ERASING)
        if not partner_done:
            write_tws_state(race, STATE_TWS_ERASING)
        for idx in range(total_erases):
            a_addr = erase_addrs_a[idx] if idx < len(erase_addrs_a) else 0
            a_len = BLOCK_SIZE if idx < len(erase_addrs_a) else 0
            p_addr = erase_addrs_p[idx] if idx < len(erase_addrs_p) else 0
            p_len = BLOCK_SIZE if idx < len(erase_addrs_p) else 0
            payload = struct.pack("<BIIBII", storage, a_len, a_addr, storage, p_len, p_addr)
            r_er = race.send_and_wait(RACE_HEAD_FOTA, 0x0432, payload, RACE_IND, timeout=15.0)
            if r_er[0] != 0:
                raise RuntimeError(f"0x0432 DualErase failed at step {idx}: status=0x{r_er[0]:02X}")
            if (idx + 1) % 16 == 0 or (idx + 1) == total_erases:
                print(f"    Erased {idx + 1}/{total_erases} blocks", flush=True)
        write_agent_state(race, STATE_TWS_ERASED)
        if not partner_done:
            write_tws_state(race, STATE_TWS_ERASED)

    # Program 256-byte pages to current Agent
    pages_to_write = []
    for k in range(num_blocks):
        if not need_write_a[k]:
            continue
        blk_addr, blk_data = blocks[k]
        for off in range(0, len(blk_data), PAGE_SIZE):
            raw_page = blk_data[off : off + PAGE_SIZE]
            if len(raw_page) < PAGE_SIZE:
                raw_page = raw_page + b"\xff" * (PAGE_SIZE - len(raw_page))
            if all(b == 0xFF for b in raw_page):
                continue
            pages_to_write.append((blk_addr + off, raw_page))

    if pages_to_write:
        write_agent_state(race, STATE_TWS_PROGRAMMING)
        print(f"  Programming {len(pages_to_write)} pages ({len(pages_to_write) * 256 // 1024} KB) to {info['agent_side']}...")
        t0 = time.time()
        for i, (p_addr, p_data) in enumerate(pages_to_write):
            crc = page_crc8(p_data)
            payload = struct.pack("<BBBI", storage, 1, crc, p_addr) + p_data
            ok = False
            for attempt in range(3):
                r_pg = race.send_and_wait(RACE_HEAD_FOTA, 0x0402, payload, RACE_RESP, timeout=8.0)
                if r_pg[0] == 0:
                    ok = True
                    break
                print(f"    WARN: page 0x{p_addr:06X} status=0x{r_pg[0]:02X}, retry {attempt + 1}/3")
            if not ok:
                raise RuntimeError(f"0x0402 PageProgram failed at 0x{p_addr:06X}")
            if (i + 1) % 128 == 0 or (i + 1) == len(pages_to_write):
                elapsed = time.time() - t0
                pct = (i + 1) * 100.0 / len(pages_to_write)
                kbps = ((i + 1) * 256 / 1024) / elapsed if elapsed > 0 else 0
                eta = (len(pages_to_write) - i - 1) * (elapsed / (i + 1)) if i > 0 else 0
                print(f"    [{pct:5.1f}%] {i + 1}/{len(pages_to_write)} pages | {kbps:.1f} KB/s | ETA {eta:.0f}s", flush=True)

    # Integrity Check on current Agent (0x1C01)
    print(f"  Running 0x1C01 Integrity Check on {info['agent_side']}...")
    r_chk = race.send_and_wait(RACE_HEAD_FOTA, 0x1C01, bytes([0x01, 0x00, storage]), RACE_IND, timeout=20.0)
    if r_chk[0] != 0:
        raise RuntimeError(f"0x1C01 Integrity Check FAILED on {info['agent_side']}: status=0x{r_chk[0]:02X}")
    print(f"  >>> {info['agent_side']} INTEGRITY CHECK PASSED! <<<")

    # Mark Agent state = 0x0311 (checked)
    write_agent_state(race, STATE_TWS_CHECKED)

    # Re-query TWS state
    p_st = race.send_and_wait(RACE_HEAD_FOTA, 0x1C12, b"", RACE_IND, timeout=8.0)
    st_a, st_p = struct.unpack_from("<HH", p_st, 1)
    print(f"  Post-pass TWS State: Agent=0x{st_a:04X}, Partner=0x{st_p:04X}")
    return st_a, st_p


def trigger_rho_and_reconnect(mac: str, airoha_ch: int, race_sock: socket.socket, race: RaceRfcommClient) -> tuple[socket.socket, RaceRfcommClient]:
    """Trigger TWS Role Handover (0x0CD7), close socket, wait, and reconnect Airoha_APP."""
    print("\n=== Phase 3: Triggering TWS Role Handover (0x0CD7) ===")
    r_rho = race.send_and_wait(RACE_HEAD_FOTA, 0x0CD7, b"", RACE_IND, timeout=15.0)
    if r_rho[0] != 0:
        raise RuntimeError(f"0x0CD7 Role Switch (RHO) failed: status=0x{r_rho[0]:02X}")
    print("  RHO accepted (status=0); closing RFCOMM socket and waiting for role swap...")
    try:
        race_sock.close()
    except OSError:
        pass
    time.sleep(3.5)

    for attempt in range(15):
        try:
            new_sock = connect_rfcomm(mac, airoha_ch, timeout=8.0)
            print(f"  Reconnected Airoha_APP RFCOMM after RHO (attempt {attempt + 1})!")
            return new_sock, RaceRfcommClient(new_sock)
        except OSError as e:
            print(f"  Waiting for RHO reconnect ({attempt + 1}/15): {e}")
            time.sleep(2.0)
    raise RuntimeError("Failed to reconnect Airoha_APP RFCOMM after RHO!")


def wait_post_commit_verify(mac: str, hpc_ch: int, expected_lang: int):
    print("\n=== Phase 6: Waiting for WF-1000XM3 Reboot & Verifying Active Language ===")
    time.sleep(8.0)
    for attempt in range(25):
        try:
            s = connect_rfcomm(mac, hpc_ch, timeout=6.0)
            try:
                mdr = MdrClient(s)
                r_lang = mdr.request(MDR_DATA_V2, b"\x46\x01\x02")
                lcode = r_lang[3] if len(r_lang) > 3 else -1
                print(
                    f"  Reconnected MDR! ActiveLang = 0x{lcode:02X} ({MDR_LANG_NAMES.get(lcode, '?')}) "
                    f"(expected 0x{expected_lang:02X})"
                )
                set_mdr_update_mode(mdr, enable=False)
                if lcode == expected_lang:
                    print("\n>>> SUCCESS! WF-1000XM3 CUSTOM VOICE PACK INSTALLED & VERIFIED ON BOTH EARBUDS! <<<")
                    return
                print("  WARN: Active language differs from expected; check earbuds audio prompts.")
                return
            finally:
                s.close()
        except Exception:
            if (attempt + 1) % 5 == 0:
                print(f"  Still waiting for earbuds to finish installing & reconnect ({attempt + 1}/25)...")
            time.sleep(3.0)
    print("  NOTE: Earbuds did not auto-reconnect to Windows within 75s; reconnect them in Bluetooth settings to test.")


def main():
    parser = argparse.ArgumentParser(description="Standalone Windows PC TWS Voice Pack Flasher for Sony WF-1000XM3")
    parser.add_argument("--bin", required=True, help="Path to verified WF-1000XM3 custom voice pack .bin")
    parser.add_argument("--mac", help="Bluetooth Classic MAC (auto-detected from Windows registry if omitted)")
    parser.add_argument("--hpc-ch", type=int, default=0, help="RFCOMM channel for Serial HPC (0 = auto via SDP)")
    parser.add_argument("--airoha-ch", type=int, default=0, help="RFCOMM channel for Airoha_APP (0 = auto via SDP)")
    parser.add_argument("--stage-only", action="store_true", help="Upload & verify both earbuds WITHOUT committing")
    parser.add_argument("--force", action="store_true", help="Allow flashing English (0x01) / Chinese (0xF0) slots")
    args = parser.parse_args()

    # 1. Strict offline pre-flight verification
    print(f"=== Pre-Flight Verification: {args.bin} ===")
    v = verify_bin_file(args.bin)
    if v["target_addr"] != TARGET_ADDR or len(v["raw_img"]) != IMAGE_SIZE:
        sys.exit(
            f"SAFETY ABORT: Refusing to flash non-voice-pack binary! "
            f"(target_addr=0x{v['target_addr']:X}, img_size=0x{len(v['raw_img']):X})"
        )
    if v["lang_code"] in (0x01, 0xF0) and not args.force:
        sys.exit(
            f"SAFETY ABORT: lang_code=0x{v['lang_code']:02X} uses a factory bank base offset. "
            f"Use an OTA language slot (e.g. Japanese 0x0B or German 0x03), or pass --force."
        )
    bin_bytes = v["raw_bin"]
    expected_lang = v["lang_code"]
    print(
        f"  VERIFIED PASS: {len(bin_bytes)} B | lang=0x{expected_lang:02X} ({MDR_LANG_NAMES.get(expected_lang, '?')}) "
        f"| target=0x{v['target_addr']:X} | 29 MP3 slots OK"
    )

    mac = args.mac or find_paired_wf1kxm3_mac()
    if not mac:
        sys.exit("Could not auto-detect WF-1000XM3 MAC; pass --mac XX:XX:XX:XX:XX:XX")
    sdp = lookup_sdp_channels_winrt(mac)
    hpc_ch = args.hpc_ch or sdp.get("96cc203e-5068-46ad-b32d-e316f5e069ba", 9)
    airoha_ch = args.airoha_ch or sdp.get("8901dfa8-5c7e-4d8f-9f0c-c2b70683f5f0", 21)
    print(f"  Target: {mac} (Serial HPC ch={hpc_ch}, Airoha_APP ch={airoha_ch})")

    # 2. Connect MDR & verify model
    mdr_sock = connect_rfcomm(mac, hpc_ch, timeout=10.0)
    mdr = MdrClient(mdr_sock)
    race_sock = None
    update_mode_on = False
    fota_active = False
    committed = False

    try:
        r_model = mdr.request(MDR_DATA_V1, b"\x04\x01")
        model = r_model[3 : 3 + r_model[2]].decode("ascii", errors="replace")
        r_fw = mdr.request(MDR_DATA_V1, b"\x04\x02")
        fw = r_fw[3 : 3 + r_fw[2]].decode("ascii", errors="replace")
        r_lang = mdr.request(MDR_DATA_V2, b"\x46\x01\x02")
        cur_lang = r_lang[3] if len(r_lang) > 3 else -1
        print(f"  Connected: Model={model!r}, FW={fw!r}, CurrentLang=0x{cur_lang:02X} ({MDR_LANG_NAMES.get(cur_lang, '?')})")
        if model != "WF-1000XM3":
            raise RuntimeError(f"SAFETY ABORT: Expected 'WF-1000XM3', got {model!r}")

        set_mdr_update_mode(mdr, enable=True)
        update_mode_on = True

        race_sock = connect_rfcomm(mac, airoha_ch, timeout=10.0)
        race = RaceRfcommClient(race_sock)
        fota_active = True

        info = dual_query(race)
        if len(bin_bytes) > info["length"]:
            raise RuntimeError(f"Pack size {len(bin_bytes)} exceeds FOTA partition {info['length']}")

        # Up to 2 staging passes + 1 RHO
        pass_num = 0
        for _ in range(3):
            st_a, st_p = info["state_agent"], info["state_partner"]
            if st_a == STATE_TWS_CHECKED and st_p == STATE_TWS_CHECKED:
                print("\n>>> BOTH AGENT AND PARTNER VERIFIED (0x0311)! <<<")
                break
            if st_a == STATE_TWS_CHECKED and st_p != STATE_TWS_CHECKED:
                race_sock, race = trigger_rho_and_reconnect(mac, airoha_ch, race_sock, race)
                info = dual_query(race)
                if info["state_partner"] != STATE_TWS_CHECKED:
                    raise RuntimeError(
                        f"RHO did not hand over verified earbud to Partner "
                        f"(Agent=0x{info['state_agent']:04X}, Partner=0x{info['state_partner']:04X})!"
                    )
                continue
            pass_num += 1
            st_a, st_p = program_current_agent(race, info, bin_bytes, f"Earbud Pass {pass_num}")
            info["state_agent"], info["state_partner"] = st_a, st_p

        if info["state_agent"] != STATE_TWS_CHECKED or info["state_partner"] != STATE_TWS_CHECKED:
            raise RuntimeError(
                f"Did not reach dual 0x0311 state (Agent=0x{info['state_agent']:04X}, Partner=0x{info['state_partner']:04X})"
            )

        if args.stage_only:
            print("\n=== --stage-only COMPLETE (Both earbuds staged & integrity-checked, NOT committed) ===")
            return

        # Commit phase (matches MtkUpdateController: MDR OFF -> ON -> 0x1C11 TwsCommit)
        print("\n=== Phase 5: Committing Dual-Earbud Voice Pack (0x1C11 TwsCommit) ===")
        try:
            set_mdr_update_mode(mdr, enable=False)
            set_mdr_update_mode(mdr, enable=True)
        except OSError as e:
            print(f"  MDR socket dropped during RHO ({e}); reconnecting Serial HPC...")
            try:
                mdr_sock.close()
            except OSError:
                pass
            mdr_sock = connect_rfcomm(mac, hpc_ch, timeout=10.0)
            mdr = MdrClient(mdr_sock)
            set_mdr_update_mode(mdr, enable=False)
            set_mdr_update_mode(mdr, enable=True)

        committed = True
        race_sock.sendall(race_pack(RACE_HEAD_FOTA, RACE_CMD, 0x1C11, b""))
        print("  Sent 0x1C11 TwsCommit! Waiting up to 15s for earbuds to apply & reboot...")
        res = race.recv_packet(timeout=15.0)
        if res is not None:
            _, rtype, rid, rpay = res
            if rid == 0x1C11 and len(rpay) > 0 and rpay[0] != 0:
                committed = False
                raise RuntimeError(f"0x1C11 TwsCommit rejected: status=0x{rpay[0]:02X}")
            print(f"  TwsCommit reply: id=0x{rid:04X} type=0x{rtype:02X} payload={rpay.hex()} (waiting for reboot disconnect)")
            time.sleep(5.0)
    finally:
        if race_sock:
            if fota_active and not committed:
                try:
                    race_sock.sendall(race_pack(RACE_HEAD_FOTA, RACE_CMD, 0x1C03, b"\x07\x03\x00"))
                    print("  [0x1C03] Sent clean FOTA Cancel")
                except OSError:
                    pass
            try:
                race_sock.close()
            except OSError:
                pass
        if update_mode_on and not committed:
            try:
                set_mdr_update_mode(mdr, enable=False)
            except Exception:
                pass
        try:
            mdr_sock.close()
        except OSError:
            pass

    if committed:
        wait_post_commit_verify(mac, hpc_ch, expected_lang)


if __name__ == "__main__":
    main()
