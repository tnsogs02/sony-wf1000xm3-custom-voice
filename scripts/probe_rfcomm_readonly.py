"""Strictly READ-ONLY Bluetooth Classic RFCOMM probe for Sony WF-1000XM3 on Windows.

SAFETY GUARANTEE:
- Strictly read-only: ONLY issues MDR GET queries (protocol info, model, FW, voice guidance
  capability/status/current language/service IDs) and RACE read-only queries (0x0A00 chip name,
  0x1C00 partition info, 0x1C04 FOTA state).
- NEVER toggles update mode, NEVER erases, NEVER writes, NEVER commits.
"""
import argparse
import ctypes
import socket
import struct
import sys
import winreg

UUID_SERIAL_HPC = "96cc203e-5068-46ad-b32d-e316f5e069ba"
UUID_AIROHA_APP = "8901dfa8-5c7e-4d8f-9f0c-c2b70683f5f0"

MDR_LANG_NAMES = {
    0x00: "Undefined",
    0x01: "English",
    0x02: "French",
    0x03: "German",
    0x04: "Spanish",
    0x05: "Italian",
    0x06: "Portuguese",
    0x07: "Dutch",
    0x08: "Swedish",
    0x09: "Finnish",
    0x0A: "Russian",
    0x0B: "Japanese",
    0x0C: "Simplified Chinese",
    0x0D: "Brazilian Portuguese",
    0x0E: "Traditional Chinese",
    0x0F: "Korean",
    0x10: "Turkish",
    0xF0: "Chinese",
}


def find_paired_wf1kxm3_mac() -> str | None:
    """Read paired WF-1000XM3 Bluetooth Classic MAC from local Windows registry (no BT traffic)."""
    base = r"SYSTEM\CurrentControlSet\Enum\BTHENUM"
    try:
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base)
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(k, i)
                i += 1
                if "8901DFA8-5C7E-4D8F-9F0C-C2B70683F5F0" in sub.upper() and "PID&0CE0" in sub.upper():
                    k2 = winreg.OpenKey(k, sub)
                    j = 0
                    while True:
                        try:
                            inst = winreg.EnumKey(k2, j)
                            j += 1
                            # Instance format: 7&XXXXXXX&0&AABBCCDDEEFF_C00000000
                            parts = inst.split("&")
                            for p in parts:
                                hex12 = p.split("_")[0]
                                if len(hex12) == 12 and all(c in "0123456789ABCDEFabcdef" for c in hex12):
                                    return ":".join(hex12[n : n + 2].upper() for n in range(0, 12, 2))
                        except OSError:
                            break
            except OSError:
                break
    except OSError:
        pass
    return None


# ── Sony MDR Framing ──────────────────────────────────────────────────────────

MDR_START = 0x3E
MDR_END = 0x3C
MDR_ESCAPE = 0x3D
MDR_ACK = 0x01
MDR_DATA_V1 = 0x0C
MDR_DATA_V2 = 0x0E


def mdr_encode(data_type: int, seq: int, payload: bytes) -> bytes:
    body = bytes([data_type, seq]) + struct.pack(">I", len(payload)) + payload
    ck = sum(body) & 0xFF
    raw = body + bytes([ck])
    out = bytearray([MDR_START])
    for b in raw:
        if b in (MDR_START, MDR_END, MDR_ESCAPE):
            out.extend([MDR_ESCAPE, b & ~0x10])
        else:
            out.append(b)
    out.append(MDR_END)
    return bytes(out)


def mdr_decode_frame(escaped: bytes) -> tuple[int, int, bytes]:
    content = bytearray()
    it = iter(escaped)
    for b in it:
        if b == MDR_ESCAPE:
            content.append(next(it) | 0x10)
        else:
            content.append(b)
    if len(content) < 7:
        raise ValueError(f"MDR frame too short: {content.hex()}")
    body, ck = bytes(content[:-1]), content[-1]
    if (sum(body) & 0xFF) != ck:
        raise ValueError(f"MDR checksum mismatch: {content.hex()}")
    dtype, seq = body[0], body[1]
    length = struct.unpack_from(">I", body, 2)[0]
    if len(body) != 6 + length:
        raise ValueError(f"MDR length mismatch: expected {6 + length}, got {len(body)}")
    return dtype, seq, body[6:]


class MdrClient:
    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.seq = 0
        self.buf = bytearray()

    def _recv_frame(self) -> tuple[int, int, bytes]:
        while True:
            end = self.buf.find(bytes([MDR_END]))
            if end != -1:
                raw = bytes(self.buf[: end + 1])
                del self.buf[: end + 1]
                start = raw.rfind(bytes([MDR_START]))
                if start != -1:
                    return mdr_decode_frame(raw[start + 1 : -1])
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError("MDR RFCOMM connection closed")
            self.buf.extend(chunk)

    def request(self, data_type: int, payload: bytes) -> bytes:
        self.sock.sendall(mdr_encode(data_type, self.seq, payload))
        acked = False
        reply = None
        while not acked or reply is None:
            dtype, rseq, rpay = self._recv_frame()
            if dtype == MDR_ACK:
                self.seq = rseq
                acked = True
                continue
            # Always ACK incoming data frames with 1 - (rseq & 1)
            self.sock.sendall(mdr_encode(MDR_ACK, 1 - (rseq & 1), b""))
            if (
                reply is None
                and dtype == data_type
                and len(rpay) >= 1
                and rpay[0] == ((payload[0] + 1) & 0xFF)
                and rpay[1:].startswith(payload[1:])
            ):
                reply = rpay
        return reply


# ── Airoha RACE Framing ───────────────────────────────────────────────────────


def race_pack(head: int, rtype: int, cmd_id: int, payload: bytes = b"") -> bytes:
    return struct.pack("<BBHH", head, rtype, 2 + len(payload), cmd_id) + payload


def race_recv(sock: socket.socket, timeout: float = 3.0) -> bytes | None:
    sock.settimeout(timeout)
    buf = bytearray()
    try:
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) >= 6:
                expected = struct.unpack_from("<H", buf, 2)[0]
                if len(buf) >= 4 + expected:
                    return bytes(buf)
    except socket.timeout:
        return bytes(buf) if buf else None
    return bytes(buf) if buf else None


def probe_mdr(mac: str, channel: int):
    print(f"\n=== Probing Sony MDR (Serial HPC) on {mac} RFCOMM ch={channel} ===")
    s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    s.settimeout(6.0)
    try:
        s.connect((mac, channel))
        print("  Connected!")
        mdr = MdrClient(s)

        r = mdr.request(MDR_DATA_V1, b"\x00\x00")
        print(f"  Protocol Info        : {r.hex()}")

        r = mdr.request(MDR_DATA_V1, b"\x04\x01")
        model = r[3 : 3 + r[2]].decode("ascii", errors="replace") if len(r) > 3 else r.hex()
        print(f"  Model Name           : {model!r}")

        r = mdr.request(MDR_DATA_V1, b"\x04\x02")
        fw = r[3 : 3 + r[2]].decode("ascii", errors="replace") if len(r) > 3 else r.hex()
        print(f"  Firmware Version     : {fw!r}")

        # Try V2 Voice Guidance queries (0x0E) and fallback to V1 (0x0C) if WF-1000XM3 uses V1!
        for dtype_label, dt in [("DATA_MDR_NO2 (0x0E)", MDR_DATA_V2), ("DATA_MDR (0x0C)", MDR_DATA_V1)]:
            try:
                s.settimeout(3.0)
                cap = mdr.request(dt, b"\x40\x01")
                print(f"  VG Capability [{dtype_label}]: {cap.hex()}")
                st = mdr.request(dt, b"\x42\x01\x02")
                print(f"  VG Update Mode Status: {st.hex()} (01=OFF, 00=ON)")
                lang = mdr.request(dt, b"\x46\x01\x02")
                lcode = lang[3] if len(lang) > 3 else -1
                print(f"  VG Current Language  : 0x{lcode:02X} ({MDR_LANG_NAMES.get(lcode, 'Unknown')}) [{lang.hex()}]")
                srv = mdr.request(dt, b"\x46\x01\x04")
                if len(srv) > 6:
                    pos = 4
                    cat_len = srv[pos]
                    cat = srv[pos + 1 : pos + 1 + cat_len].decode("ascii", errors="replace")
                    pos += 1 + cat_len
                    ser_len = srv[pos]
                    ser = srv[pos + 1 : pos + 1 + ser_len].decode("ascii", errors="replace")
                    pos += 1 + ser_len
                    cnt = srv[pos]
                    pos += 1
                    langs = []
                    for _ in range(cnt):
                        lc = srv[pos]
                        slen = srv[pos + 1]
                        sid = srv[pos + 2 : pos + 2 + slen].decode("ascii", errors="replace")
                        pos += 2 + slen
                        langs.append(f"0x{lc:02X}={sid}")
                    print(f"  VG Server Info       : category={cat!r}, serial_len={ser_len}, {cnt} langs -> {', '.join(langs[:5])} ...")
                break
            except Exception as e:
                print(f"  VG query on {dtype_label}: {e}")
    except Exception as e:
        print(f"  MDR connect/probe failed on ch={channel}: {e}")
    finally:
        s.close()


def probe_airoha_rfcomm(mac: str, channel: int):
    print(f"\n=== Probing Airoha_APP (RACE) on {mac} RFCOMM ch={channel} ===")
    s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    s.settimeout(6.0)
    try:
        s.connect((mac, channel))
        print("  Connected!")
        tests = [
            ("0x0A00 NV key 0x1002 (chip name)", race_pack(0x05, 0x5A, 0x0A00, b"\x02\x10\xe8\x03")),
            ("0x0D00 Get AWS Agent/Partner state", race_pack(0x05, 0x5A, 0x0D00, b"")),
            ("0x1C00 FOTA Partition Info", race_pack(0x15, 0x5A, 0x1C00, b"\x00")),
            ("0x1C04 FOTA Query State", race_pack(0x15, 0x5A, 0x1C04, b"")),
        ]
        for label, pkt in tests:
            s.sendall(pkt)
            resp = race_recv(s, timeout=2.5)
            print(f"  {label:36s} -> {resp.hex() if resp else 'TIMEOUT'}")
    except Exception as e:
        print(f"  Airoha_APP connect/probe failed on ch={channel}: {e}")
    finally:
        s.close()


def main():
    parser = argparse.ArgumentParser(description="Strictly read-only RFCOMM probe for WF-1000XM3")
    parser.add_argument("--mac", help="Bluetooth Classic MAC (auto-detected from Windows registry if omitted)")
    parser.add_argument("--hpc-ch", type=int, default=9, help="RFCOMM channel for Serial HPC (default 9)")
    parser.add_argument("--airoha-ch", type=int, default=21, help="RFCOMM channel for Airoha_APP (default 21)")
    parser.add_argument("--scan-channels", action="store_true", help="Probe RFCOMM channels 1..30 to find open channels")
    args = parser.parse_args()

    mac = args.mac or find_paired_wf1kxm3_mac()
    if not mac:
        sys.exit("Could not auto-detect WF-1000XM3 MAC; pass --mac XX:XX:XX:XX:XX:XX")
    print(f"Target WF-1000XM3 MAC: {mac}")

    if args.scan_channels:
        print("Scanning RFCOMM channels 1..30 (connect-only)...")
        for ch in range(1, 31):
            s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
            s.settimeout(1.5)
            try:
                s.connect((mac, ch))
                print(f"  ch {ch:2d}: OPEN")
            except OSError:
                pass
            finally:
                s.close()
        return

    probe_mdr(mac, args.hpc_ch)
    probe_airoha_rfcomm(mac, args.airoha_ch)


if __name__ == "__main__":
    main()
