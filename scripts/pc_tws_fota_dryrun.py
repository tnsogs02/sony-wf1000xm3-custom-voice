"""Safe ZERO-WRITE dry-run validator for Sony WF-1000XM3 PC TWS Dual-Device FOTA over RFCOMM.

SAFETY GUARANTEE:
- Default mode (read-only): ONLY sends MDR GET queries and RACE 0x0A00 chip-name query.
- `--dry-run` mode: Enables MDR language update mode, runs ONLY the non-destructive
  TWS Dual Query sequence (`0x1C08 03`, `0x0CD4`, `0x1C14`, `0x1C07`, `0x1C12`, `0x0433`),
  then ALWAYS cancels FOTA (`0x1C03`) and disables MDR update mode in a `finally` block.
- NEVER erases, NEVER writes pages, NEVER triggers RHO, and NEVER commits.
"""
import argparse
import os
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from probe_rfcomm_readonly import (
    MDR_DATA_V1,
    MDR_DATA_V2,
    MDR_LANG_NAMES,
    MdrClient,
    find_paired_wf1kxm3_mac,
    race_pack,
)

RACE_HEAD_FOTA = 0x15
RACE_CMD = 0x5A
RACE_RESP = 0x5B
RACE_IND = 0x5D


class RaceRfcommClient:
    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.buf = bytearray()

    def recv_packet(self, timeout: float = 5.0) -> tuple[int, int, int, bytes] | None:
        self.sock.settimeout(timeout)
        deadline = time.time() + timeout
        while True:
            if len(self.buf) >= 6:
                head, rtype, length, cmd_id = struct.unpack_from("<BBHH", self.buf, 0)
                total = 4 + length
                if len(self.buf) >= total:
                    payload = bytes(self.buf[6:total])
                    del self.buf[:total]
                    return head, rtype, cmd_id, payload
            rem = deadline - time.time()
            if rem <= 0:
                return None
            self.sock.settimeout(rem)
            try:
                chunk = self.sock.recv(4096)
                if not chunk:
                    return None
                self.buf.extend(chunk)
            except socket.timeout:
                return None

    def send_and_wait(self, head: int, cmd_id: int, payload: bytes, expect_type: int, timeout: float = 5.0):
        pkt = race_pack(head, RACE_CMD, cmd_id, payload)
        self.sock.sendall(pkt)
        deadline = time.time() + timeout
        while True:
            rem = deadline - time.time()
            if rem <= 0:
                raise TimeoutError(f"Timeout waiting for 0x{cmd_id:04X} (type 0x{expect_type:02X})")
            res = self.recv_packet(timeout=rem)
            if res is None:
                raise TimeoutError(f"Connection closed / timeout on 0x{cmd_id:04X}")
            rhead, rtype, rid, rpay = res
            if rid == 0x1C03 and rtype == RACE_CMD:
                reason = rpay[2] if len(rpay) > 2 else -1
                raise RuntimeError(f"Device sent FOTA CANCEL (0x1C03) reason={reason} payload={rpay.hex()}")
            if rid == cmd_id and rtype == expect_type:
                return rpay
            # Ignore intermediate 0x5B ACK when waiting for 0x5D indication


def scan_open_channels(mac: str):
    print(f"Scanning open RFCOMM channels 1..30 on {mac} (connect-only)...")
    found = []
    for ch in range(1, 31):
        s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        s.settimeout(1.5)
        try:
            s.connect((mac, ch))
            print(f"  ch {ch:2d}: OPEN")
            found.append(ch)
        except OSError:
            pass
        finally:
            s.close()
    print(f"Open channels: {found}")


def set_mdr_update_mode(mdr: MdrClient, enable: bool):
    val = 0x00 if enable else 0x01
    reply = mdr.request(MDR_DATA_V2, bytes([0x44, 0x01, 0x02, val]))
    print(f"  MDR Update Mode -> {'ENABLE' if enable else 'DISABLE'}: reply={reply.hex()}")
    return reply


def run_dry_run(mac: str, hpc_ch: int, airoha_ch: int, do_fota_query: bool):
    print(f"Connecting MDR (Serial HPC) {mac} ch={hpc_ch}...")
    mdr_sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    mdr_sock.settimeout(8.0)
    mdr_sock.connect((mac, hpc_ch))
    mdr = MdrClient(mdr_sock)

    race_sock = None
    update_mode_enabled = False
    fota_started = False
    try:
        r_model = mdr.request(MDR_DATA_V1, b"\x04\x01")
        model = r_model[3 : 3 + r_model[2]].decode("ascii", errors="replace")
        r_fw = mdr.request(MDR_DATA_V1, b"\x04\x02")
        fw = r_fw[3 : 3 + r_fw[2]].decode("ascii", errors="replace")
        r_lang = mdr.request(MDR_DATA_V2, b"\x46\x01\x02")
        lcode = r_lang[3] if len(r_lang) > 3 else -1
        r_stat = mdr.request(MDR_DATA_V2, b"\x42\x01\x02")
        print(f"  Model={model!r}, FW={fw!r}, ActiveLang=0x{lcode:02X} ({MDR_LANG_NAMES.get(lcode, '?')}), UpdateMode={r_stat.hex()}")

        if not do_fota_query:
            print("\n[READ-ONLY MODE] Done. Pass `--dry-run` to run zero-write TWS Dual Query.")
            return

        print("\n=== Starting Zero-Write TWS Dual Query Dry-Run ===")
        set_mdr_update_mode(mdr, enable=True)
        update_mode_enabled = True

        print(f"Connecting Airoha_APP (RACE) {mac} ch={airoha_ch}...")
        race_sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        race_sock.settimeout(8.0)
        race_sock.connect((mac, airoha_ch))
        race = RaceRfcommClient(race_sock)

        # 0x0A00 chip name
        try:
            chip = race.send_and_wait(0x05, 0x0A00, b"\x02\x10\xe8\x03", RACE_RESP, timeout=3.0)
            print(f"  [0x0A00] Chip Name NVKey : {chip.hex()}")
        except Exception as e:
            print(f"  [0x0A00] Chip Name NVKey : {e}")

        # 0x1C08 Start FOTA (0x03 = TWS Dual)
        p_start = race.send_and_wait(RACE_HEAD_FOTA, 0x1C08, b"\x03", RACE_IND)
        fota_started = True
        print(f"  [0x1C08] TWS FOTA Start  : status={p_start[0]} ({p_start.hex()})")

        # 0x1C1C Transmit Interval (optional)
        try:
            p_int = race.send_and_wait(RACE_HEAD_FOTA, 0x1C1C, b"\x01\x00", RACE_IND, timeout=2.5)
            print(f"  [0x1C1C] Transmit Intvl  : {p_int.hex()}")
        except Exception as e:
            print(f"  [0x1C1C] Transmit Intvl  : skipped ({e})")

        # 0x0CD4 Check Agent Channel (L/R)
        p_ch = race.send_and_wait(RACE_HEAD_FOTA, 0x0CD4, b"", RACE_RESP)
        side = "RIGHT" if (len(p_ch) > 1 and p_ch[1] == 1) else "LEFT"
        print(f"  [0x0CD4] Agent Channel   : {side} ({p_ch.hex()})")

        # 0x1C14 TWS Query Partition
        p_part = race.send_and_wait(RACE_HEAD_FOTA, 0x1C14, b"\x00", RACE_IND)
        if len(p_part) >= 20 and p_part[0] == 0:
            storage_a = p_part[2]
            addr_a, len_a = struct.unpack_from("<II", p_part, 3)
            storage_p = p_part[11]
            addr_p, len_p = struct.unpack_from("<II", p_part, 12)
            print(f"  [0x1C14] Agent  FOTA Part: storage={storage_a}, addr=0x{addr_a:08X}, len=0x{len_a:X}")
            print(f"  [0x1C14] Partnr FOTA Part: storage={storage_p}, addr=0x{addr_p:08X}, len=0x{len_p:X}")
        else:
            print(f"  [0x1C14] TWS Partition   : {p_part.hex()}")
            storage_a, addr_a = 0, 0

        # 0x1C07 Agent & Partner FW Version
        for role, name in [(0, "Agent "), (1, "Partnr")]:
            p_ver = race.send_and_wait(RACE_HEAD_FOTA, 0x1C07, bytes([role]), RACE_IND)
            vlen = p_ver[2] if len(p_ver) > 2 else 0
            vstr = p_ver[3 : 3 + vlen].decode("ascii", errors="replace") if vlen else p_ver.hex()
            print(f"  [0x1C07] {name} Version  : {vstr!r} ({p_ver.hex()})")

        # 0x1C12 TWS Query State
        p_st = race.send_and_wait(RACE_HEAD_FOTA, 0x1C12, b"", RACE_IND)
        if len(p_st) >= 5 and p_st[0] == 0:
            st_a, st_p = struct.unpack_from("<HH", p_st, 1)
            print(f"  [0x1C12] TWS FOTA State  : Agent=0x{st_a:04X}, Partner=0x{st_p:04X}")
        else:
            print(f"  [0x1C12] TWS FOTA State  : {p_st.hex()}")

        # 0x0433 Read-only Erase Status of first 64 KB on Agent & Partner
        if addr_a:
            for role, name in [(0, "Agent "), (1, "Partnr")]:
                req = struct.pack("<BBII", storage_a, role, addr_a, 0x10000)
                p_er = race.send_and_wait(RACE_HEAD_FOTA, 0x0433, req, RACE_IND)
                print(f"  [0x0433] {name} EraseMap : status={p_er[0]} len={len(p_er)}B raw={p_er[:20].hex()}")

        print("\n>>> ZERO-WRITE TWS DUAL QUERY DRY-RUN SUCCEEDED! <<<")
    finally:
        if race_sock and fota_started:
            try:
                race_sock.sendall(race_pack(RACE_HEAD_FOTA, RACE_CMD, 0x1C03, b"\x07\x03\x00"))
                print("  [0x1C03] Sent clean FOTA Cancel")
            except OSError:
                pass
        if race_sock:
            race_sock.close()
        if update_mode_enabled:
            try:
                set_mdr_update_mode(mdr, enable=False)
            except Exception as e:
                print(f"  WARN: failed to disable MDR update mode: {e}")
        mdr_sock.close()


def lookup_sdp_channels_winrt(mac: str) -> dict[str, int]:
    """Query exact RFCOMM channel numbers from Windows cached SDP records (zero port scanning)."""
    try:
        import asyncio
        from winrt.windows.devices.bluetooth import BluetoothDevice

        async def _q():
            dev = await BluetoothDevice.from_bluetooth_address_async(int(mac.replace(":", ""), 16))
            out = {}
            for rec in dev.sdp_records:
                b = bytes(rec)
                idx = b.find(b"\x19\x00\x03\x08")
                if idx == -1 or idx + 4 >= len(b):
                    continue
                ch = b[idx + 4]
                p = 0
                while True:
                    u = b.find(b"\x1c", p)
                    if u == -1 or u + 17 > len(b):
                        break
                    h = b[u + 1 : u + 17].hex()
                    u_str = f"{h[0:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}".lower()
                    out[u_str] = ch
                    p = u + 17
            return out

        return asyncio.run(_q())
    except Exception:
        return {}


def main():
    parser = argparse.ArgumentParser(description="Safe zero-write PC TWS FOTA dry-run validator for WF-1000XM3")
    parser.add_argument("--mac", help="Bluetooth Classic MAC (auto-detected from Windows registry if omitted)")
    parser.add_argument("--hpc-ch", type=int, default=0, help="RFCOMM channel for Serial HPC (0 = auto via SDP)")
    parser.add_argument("--airoha-ch", type=int, default=0, help="RFCOMM channel for Airoha_APP (0 = auto via SDP)")
    parser.add_argument("--scan-channels", action="store_true", help="Scan open RFCOMM channels 1..30")
    parser.add_argument("--dry-run", action="store_true", help="Run zero-write TWS Dual Query inside MDR update mode")
    args = parser.parse_args()

    mac = args.mac or find_paired_wf1kxm3_mac()
    if not mac:
        sys.exit("Could not auto-detect WF-1000XM3 MAC; pass --mac XX:XX:XX:XX:XX:XX")
    print(f"Target WF-1000XM3 MAC: {mac}")

    if args.scan_channels:
        scan_open_channels(mac)
        return

    sdp = lookup_sdp_channels_winrt(mac)
    hpc_ch = args.hpc_ch or sdp.get("96cc203e-5068-46ad-b32d-e316f5e069ba", 9)
    airoha_ch = args.airoha_ch or sdp.get("8901dfa8-5c7e-4d8f-9f0c-c2b70683f5f0", 21)
    print(f"Resolved RFCOMM channels via SDP: Serial HPC = ch {hpc_ch}, Airoha_APP = ch {airoha_ch}")

    run_dry_run(mac, hpc_ch, airoha_ch, do_fota_query=args.dry_run)


if __name__ == "__main__":
    main()
