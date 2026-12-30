"""Decrypt, verify, and unpack official Sony WF-1000XM3 (2931) voice packs."""
import glob
import hashlib
import lzma
import os
import struct
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

WF1KXM3_KEY = b"ugeijechae4Esahm"
WF1KXM3_IV = b"aReey4naef8osaij"

VP_GLOB = os.path.join("data", "official", "vp", "*_OTA_V0002.bin")
MAIN_FW = os.path.join("data", "official", "UPG_NOVP_2931_3.1.2_enc.bin")
OUT_BASE = os.path.join("data", "unpacked")


def parse_mp3_header(hdr: bytes) -> str:
    if len(hdr) < 4 or hdr[0] != 0xFF or (hdr[1] & 0xE0) != 0xE0:
        return f"raw:{hdr[:8].hex()}"
    ver_bits = (hdr[1] >> 3) & 3
    layer_bits = (hdr[1] >> 1) & 3
    br_idx = (hdr[2] >> 4) & 0xF
    sr_idx = (hdr[2] >> 2) & 3
    mode = (hdr[3] >> 6) & 3
    ver_map = {0: "MPEG2.5", 2: "MPEG2", 3: "MPEG1"}
    layer_map = {1: "MP3", 2: "MP2", 3: "MP1"}
    sr_table = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}.get(ver_bits, [0, 0, 0])
    sr = sr_table[sr_idx] if sr_idx < 3 else 0
    br_m1l3 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]
    br_m2l3 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]
    br = (br_m1l3 if ver_bits == 3 else br_m2l3)[br_idx] if br_idx < 15 else 0
    ch = ["Stereo", "JointStereo", "DualChannel", "Mono"][mode]
    return f"{ver_map.get(ver_bits)} {layer_map.get(layer_bits)} {sr}Hz {br}kbps {ch}"


def decrypt_fota(path: str, extract_dir: str | None = None):
    with open(path, "rb") as f:
        data = f.read()

    outer_ok = data[:32] == hashlib.sha256(data[0x100:]).digest()
    pos = 0x100
    body_off, body_sz = 0x1000, len(data) - 0x1000
    expected_sha = None
    unpacked_sz = 0
    part_addr = 0
    while pos < 0x1000:
        tag, length = struct.unpack_from("<HH", data, pos)
        if tag == 0xFFFF:
            break
        val = data[pos + 4 : pos + 4 + length]
        if tag == 0x0011:
            comp, flag, body_off, body_sz = struct.unpack_from("<BBII", val, 0)
        elif tag == 0x0012:
            cnt = struct.unpack_from("<I", val, 0)[0]
            if cnt >= 1:
                _, unpacked_sz, part_addr = struct.unpack_from("<III", val, 4)
        elif tag == 0x0014:
            expected_sha = val[4:36]
        pos += 4 + length

    body = data[body_off : body_off + body_sz]
    dec = Cipher(algorithms.AES(WF1KXM3_KEY), modes.CBC(WF1KXM3_IV)).decryptor()
    pt = dec.update(body) + dec.finalize()

    props = pt[0]
    dict_sz = struct.unpack_from("<I", pt, 1)[0]
    uncomp_hdr = struct.unpack_from("<Q", pt, 5)[0]
    lc, lp, pb = props % 9, (props // 9) % 5, (props // 9) // 5
    filters = [{"id": lzma.FILTER_LZMA1, "lc": lc, "lp": lp, "pb": pb, "dict_size": dict_sz}]
    img = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters).decompress(pt[13:], max_length=max(unpacked_sz, 0x400000))
    sha_ok = (hashlib.sha256(img).digest() == expected_sha) if expected_sha else False

    print(f"\n=== {os.path.basename(path)} ===")
    print(f"  Outer SHA-256 : {outer_ok}")
    print(f"  LZMA1 header  : props=0x{props:02x} (lc={lc},lp={lp},pb={pb}), dict=0x{dict_sz:x}, uncomp_hdr=0x{uncomp_hdr:x}")
    print(f"  Decompressed  : {len(img)} bytes (0x{len(img):x}) | Inner SHA-256 match: {sha_ok}")
    print(f"  Target addr   : 0x{part_addr:x}")

    if extract_dir:
        lang_code, num_entries = struct.unpack_from("<II", img, 0)
        table_end = 8 + num_entries * 8
        first_sz, first_abs = struct.unpack_from("<II", img, 8)
        base_off = first_abs - table_end
        print(f"  VP Header     : lang_code=0x{lang_code:x}, num_entries={num_entries}, base_offset=0x{base_off:x}")

        os.makedirs(extract_dir, exist_ok=True)
        with open(os.path.join(extract_dir, "raw_image_512k.bin"), "wb") as f:
            f.write(img)

        codecs = set()
        total_audio = 0
        last_end = 0
        for i in range(num_entries):
            sz, abs_off = struct.unpack_from("<II", img, 8 + i * 8)
            rel_off = abs_off - base_off
            clip = img[rel_off : rel_off + sz]
            total_audio += sz
            last_end = max(last_end, rel_off + sz)
            cinfo = parse_mp3_header(clip)
            codecs.add(cinfo)
            with open(os.path.join(extract_dir, f"prompt_{i:02d}.mp3"), "wb") as f:
                f.write(clip)
            if i < 5 or i == num_entries - 1:
                print(f"    slot[{i:02d}]: rel=0x{rel_off:06x} abs=0x{abs_off:08x} size={sz:6d}  {cinfo}")
        # Check padding byte after last_end
        pad_bytes = set(img[last_end:])
        print(f"  Total audio   : {total_audio} B | last_end=0x{last_end:x} | free={len(img)-last_end} B | pad_vals={[hex(b) for b in pad_bytes]}")
        print(f"  Audio codecs  : {sorted(codecs)}")
        print(f"  Extracted to  : {extract_dir}")


def main():
    for path in sorted(glob.glob(VP_GLOB)):
        stem = os.path.splitext(os.path.basename(path))[0]
        decrypt_fota(path, os.path.join(OUT_BASE, stem))

    if os.path.exists(MAIN_FW):
        # Also verify if main firmware uses the exact same key (just check header + decompression, no extract)
        try:
            decrypt_fota(MAIN_FW, extract_dir=None)
        except Exception as e:
            print(f"\n=== {os.path.basename(MAIN_FW)} ===\n  Check failed: {e}")


if __name__ == "__main__":
    main()
