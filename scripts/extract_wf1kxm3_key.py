"""Strictly READ-ONLY Airoha RACE partition table + bootloader dumper & AES key finder for Sony WF-1000XM3.

SAFETY GUARANTEE:
- Strictly read-only: ONLY uses GATT read and RACE_STORAGE_PAGE_READ (0x0403).
- NEVER issues any write, erase, NVDM modify, FOTA, or reboot command.
"""
import argparse
import asyncio
import hashlib
import lzma
import os
import struct
import sys
import time
from bleak import BleakClient, BleakScanner
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

SONY_SERVICE = "dc405470-a351-4a59-97d8-2e2e3b207fbb"
SONY_TX = "bfd869fa-a3f2-4c2f-bcff-3eb1ec80cead"
SONY_RX = "2a6b6575-faf6-418c-923f-ccd63a56d955"

RACE_HEAD = 0x05
RACE_CMD_EXPECTS_RESPONSE = 0x5A
RACE_HEADER_SIZE = 6
CMD_STORAGE_PAGE_READ = 0x0403

AES_SBOX = bytes([
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5,
    0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
])

VP_EN_PATH = os.path.join("data", "official", "vp", "01_english_OTA_V0002.bin")
DUMP_DIR = os.path.join("data", "captures")


class RaceReadOnlyClient:
    def __init__(self, client: BleakClient, tx_char, rx_char):
        self.client = client
        self.tx_char = tx_char
        self.rx_char = rx_char
        self.recv_buf = bytearray()
        self.expected_length = None
        self.response_ready = asyncio.Event()
        self.last_response = None
        self._partial_timer = None

    async def start(self):
        await self.client.start_notify(self.rx_char, self._on_notification)

    async def stop(self):
        await self.client.stop_notify(self.rx_char)

    def _on_notification(self, _sender, data):
        self.recv_buf.extend(data)
        if self.expected_length is None:
            if len(self.recv_buf) >= RACE_HEADER_SIZE:
                self.expected_length = struct.unpack_from("<H", self.recv_buf, 2)[0]
            else:
                return
        if len(self.recv_buf) >= 4 + self.expected_length:
            self._accept()
        else:
            if self._partial_timer:
                self._partial_timer.cancel()
            loop = asyncio.get_event_loop()
            self._partial_timer = loop.call_later(0.08, self._accept)

    def _accept(self):
        if not self.response_ready.is_set():
            self.last_response = bytes(self.recv_buf)
            self.response_ready.set()
        self.recv_buf = bytearray()
        self.expected_length = None

    async def read_page(self, address: int, storage_type: int = 0x00) -> bytes | None:
        self.response_ready.clear()
        self.last_response = None
        self.recv_buf = bytearray()
        self.expected_length = None

        payload = struct.pack("<BBI", storage_type, 0x01, address)
        length = len(payload) + 2
        packet = struct.pack("<BBHH", RACE_HEAD, RACE_CMD_EXPECTS_RESPONSE, length, CMD_STORAGE_PAGE_READ) + payload

        await self.client.write_gatt_char(self.tx_char, packet, response=False)
        try:
            await asyncio.wait_for(self.response_ready.wait(), 5.0)
        except asyncio.TimeoutError:
            return None

        resp = self.last_response
        if resp is None or len(resp) < RACE_HEADER_SIZE + 8:
            return None
        if resp[RACE_HEADER_SIZE] != 0:
            return None
        return resp[RACE_HEADER_SIZE + 8 :]


def parse_partition_table(pt_data: bytes):
    print("\n=== Flash Partition Table (0x000000) ===")
    entries = []
    # Airoha AB155x partition table: 48-byte entries (or 12 x u32), let's inspect raw u32s
    for off in range(0, len(pt_data), 48):
        chunk = pt_data[off : off + 48]
        if len(chunk) < 48 or all(b == 0xFF for b in chunk):
            break
        vals = struct.unpack("<12I", chunk)
        # Typically: vals[3]=start_addr, vals[5]=length (or similar)
        if any(v != 0 for v in vals):
            print(f"  entry[{off // 48:2d}]: " + " ".join(f"{v:08x}" for v in vals[:8]))
            entries.append(vals)
    return entries


def test_key_iv(key: bytes, iv: bytes, body: bytes, expected_sha: bytes | None = None, verify_full: bool = False) -> bool:
    dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    pt = dec.update(body[:16])
    if pt[0] != 0x5D:
        return False
    dict_sz = struct.unpack_from("<I", pt, 1)[0]
    if dict_sz not in (0x1000, 0x2000, 0x4000, 0x8000, 0x10000, 0x20000, 0x40000):
        return False
    uncomp_sz = struct.unpack_from("<Q", pt, 5)[0]
    if uncomp_sz not in (0x80000, 0xFFFFFFFFFFFFFFFF, 0x100000):
        # Still check full decrypt just in case
        pass
    if not verify_full:
        return True
    dec2 = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    full_pt = dec2.update(body) + dec2.finalize()
    lc, lp, pb = full_pt[0] % 9, (full_pt[0] // 9) % 5, (full_pt[0] // 9) // 5
    filters = [{"id": lzma.FILTER_LZMA1, "lc": lc, "lp": lp, "pb": pb, "dict_size": dict_sz}]
    try:
        img = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters).decompress(full_pt[13:], max_length=0x200000)
        if expected_sha is not None:
            return hashlib.sha256(img).digest() == expected_sha
        return len(img) > 0x1000
    except Exception:
        return False


def search_key_in_dump(fw: bytes, vp_path: str):
    with open(vp_path, "rb") as f:
        vp = f.read()
    body = vp[0x1000:]
    # Extract expected sha from TLV 0x0014
    pos = 0x100
    expected_sha = None
    while pos < 0x1000:
        tag, length = struct.unpack_from("<HH", vp, pos)
        if tag == 0xFFFF:
            break
        if tag == 0x0014:
            expected_sha = vp[pos + 8 : pos + 40]
        pos += 4 + length

    sbox_off = fw.find(AES_SBOX)
    print(f"\n=== Analyzing Dump ({len(fw)} bytes) ===")
    print(f"  AES S-box offset: {hex(sbox_off) if sbox_off >= 0 else 'NOT FOUND'}")

    for needle in (b"AES", b"lzma", b"fota", b"FOTA", b"2931", b"WF-1000XM3", b"WH-1000XM4", b"verion"):
        idx = fw.find(needle)
        if idx >= 0:
            ctx = fw[max(0, idx - 8) : min(len(fw), idx + 48)]
            print(f"  String {needle!r} at 0x{idx:05X}: {ctx!r}")

    # Collect 16-byte printable ASCII strings (null-terminated)
    cands = []
    for i in range(len(fw) - 16):
        chunk = fw[i : i + 16]
        if all(32 < b < 127 for b in chunk) and fw[i + 16] == 0x00:
            cands.append((i, chunk))
    print(f"  Found {len(cands)} candidate 16-byte NUL-terminated ASCII strings")

    # Test adjacent/nearby pairs first, then all pairs if small
    for i, (off_a, str_a) in enumerate(cands):
        for off_b, str_b in cands[i + 1 : i + 12]:
            if test_key_iv(str_b, str_a, body, expected_sha, verify_full=True):
                return str_b, str_a, off_b, off_a
            if test_key_iv(str_a, str_b, body, expected_sha, verify_full=True):
                return str_a, str_b, off_a, off_b

    # Broader search: all pairs if <= 500 candidates
    if len(cands) <= 500:
        for i, (off_a, str_a) in enumerate(cands):
            for j, (off_b, str_b) in enumerate(cands):
                if i == j:
                    continue
                if test_key_iv(str_a, str_b, body, expected_sha, verify_full=False):
                    if test_key_iv(str_a, str_b, body, expected_sha, verify_full=True):
                        return str_a, str_b, off_a, off_b

    # Print sample candidates near AES S-box if not found
    if cands:
        print("  Sample 16-byte ASCII strings:")
        for off, s in cands[:30]:
            print(f"    0x{off:05X}: {s!r}")
    return None


async def find_wf1kxm3_candidates() -> list[tuple[str, str, int]]:
    print("Scanning for WF-1000XM3 / Sony BLE devices...")
    devices = await BleakScanner.discover(timeout=8.0, return_adv=True)
    named = []
    sony_mfg = []
    for addr, (dev, adv) in sorted(devices.items(), key=lambda kv: kv[1][1].rssi, reverse=True):
        name = adv.local_name or dev.name or ""
        mfg = list(adv.manufacturer_data.keys())
        if "wf-1000xm3" in name.lower():
            named.append((addr, name, adv.rssi))
            print(f"  [NAMED] {addr} name={name!r} RSSI={adv.rssi}")
        elif 0x012D in mfg:
            sony_mfg.append((addr, name, adv.rssi))
            print(f"  [SONY ] {addr} name={name!r} RSSI={adv.rssi}")
    return named + sony_mfg


async def main():
    parser = argparse.ArgumentParser(description="Read-only BLE RACE bootloader dump & AES key finder for Sony WF-1000XM3")
    parser.add_argument("--addr", help="Optional BLE MAC address of your WF-1000XM3 to try directly")
    args = parser.parse_args()

    os.makedirs(DUMP_DIR, exist_ok=True)
    candidates = await find_wf1kxm3_candidates()
    if args.addr and not any(a.upper() == args.addr.upper() for a, _, _ in candidates):
        candidates.insert(0, (args.addr, "LE_WF-1000XM3 (direct)", 0))
    if not candidates:
        print("ERROR: Could not find WF-1000XM3 / Sony BLE device.")
        sys.exit(1)

    flash_base = 0x2000
    total_size = 64 * 1024
    page_size = 256
    num_pages = total_size // page_size
    out_path = os.path.join(DUMP_DIR, "wf1kxm3_bl_0x2000_64k.bin")

    buf = bytearray()
    pt_done = False
    t0 = time.time()

    for addr, name, rssi in candidates:
        if len(buf) >= total_size:
            break
        print(f"\nTrying {addr} (adv_name={name!r}, RSSI={rssi})...")
        for attempt in range(3):
            if len(buf) >= total_size:
                break
            try:
                async with BleakClient(addr, timeout=20.0) as client:
                    print(f"  Connected (attempt {attempt + 1})! MTU={client.mtu_size}")
                    try:
                        gn = await client.read_gatt_char("00002a00-0000-1000-8000-00805f9b34fb")
                        gn_str = gn.decode("utf-8", errors="replace")
                        print(f"  GAP Device Name: {gn_str!r}")
                        if gn_str and "wf-1000xm3" not in gn_str.lower():
                            print("  Not WF-1000XM3, skipping this device.")
                            break
                    except Exception:
                        pass

                    tx_char = rx_char = None
                    for svc in client.services:
                        if str(svc.uuid).lower() == SONY_SERVICE:
                            for ch in svc.characteristics:
                                cu = str(ch.uuid).lower()
                                if cu == SONY_TX:
                                    tx_char = ch
                                elif cu == SONY_RX:
                                    rx_char = ch
                    if not tx_char or not rx_char:
                        svcs = [str(s.uuid).lower() for s in client.services]
                        print(f"  Sony RACE service not found (services={svcs}); retrying...")
                        await asyncio.sleep(3.0)
                        continue

                    race = RaceReadOnlyClient(client, tx_char, rx_char)
                    await race.start()

                    if not pt_done:
                        pt = bytearray()
                        pt_addr = 0
                        while len(pt) < 0x400:
                            page = await race.read_page(pt_addr, storage_type=0x00)
                            if not page:
                                break
                            if pt_addr == 0:
                                print(f"  [INFO] First page read returned {len(page)} data bytes")
                            pt.extend(page)
                            pt_addr += len(page)
                        if pt:
                            parse_partition_table(bytes(pt[:0x400]))
                            pt_done = True

                    print(f"\n  Dumping {total_size // 1024} KB continuously from Flash 0x{flash_base + len(buf):06X}...")
                    fails = 0
                    last_kb_reported = len(buf) // 8192
                    while len(buf) < total_size:
                        cur_addr = flash_base + len(buf)
                        data = await race.read_page(cur_addr, storage_type=0x00)
                        if not data:
                            fails += 1
                            if fails >= 5:
                                raise RuntimeError(f"5 consecutive timeouts at 0x{cur_addr:06X}")
                            continue
                        fails = 0
                        need = total_size - len(buf)
                        buf.extend(data[:need])
                        kb_mark = len(buf) // 8192
                        if kb_mark > last_kb_reported or len(buf) >= total_size:
                            last_kb_reported = kb_mark
                            elapsed = time.time() - t0
                            print(f"  [{len(buf) // 1024:2d}/{total_size // 1024} KB] ({len(buf)} B, chunk={len(data)}B) elapsed={elapsed:.1f}s", flush=True)

                    await race.stop()
                    break
            except Exception as e:
                print(f"  Disconnected/error at {len(buf)} bytes: {e}")
                await asyncio.sleep(1.5)

    if len(buf) < 4096:
        print(f"ERROR: Only dumped {len(buf)} bytes.")
        sys.exit(1)

    with open(out_path, "wb") as f:
        f.write(buf)
    print(f"\nSaved dump ({len(buf)} bytes) -> {out_path}")

    res = search_key_in_dump(bytes(buf), VP_EN_PATH)
    if res:
        key, iv, k_off, iv_off = res
        print("\n" + "=" * 54)
        print("  SUCCESS! VERIFIED WF-1000XM3 AES-128-CBC KEY & IV")
        print(f"  Key: {key.decode('ascii')} (dump offset 0x{k_off:05X})")
        print(f"  IV : {iv.decode('ascii')} (dump offset 0x{iv_off:05X})")
        print("=" * 54)
    else:
        print("\nKey not found in 0x2000..0x12000; check partition table above to locate BL/CM4 partition.")


if __name__ == "__main__":
    asyncio.run(main())
