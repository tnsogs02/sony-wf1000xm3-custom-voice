"""Download and inspect WF-1000XM3 official voice guidance packages (HP001/VGIDLPB00XX)."""
import hashlib
import lzma
import math
import os
import struct
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fetch_sony_info import fetch_and_decrypt

LANGUAGES = [
    ("01", "english"),
    ("02", "french"),
    ("03", "german"),
    ("04", "spanish"),
    ("05", "italian"),
    ("06", "portuguese"),
    ("07", "dutch"),
    ("08", "swedish"),
    ("09", "finnish"),
    ("0A", "russian"),
    ("0B", "japanese"),
    ("0D", "brazilian_portuguese"),
    ("0F", "korean"),
    ("10", "turkish"),
    ("F0", "chinese"),
]

OUT_DIR = os.path.join("data", "official", "vp")


def shannon_entropy(buf: bytes) -> float:
    if not buf:
        return 0.0
    c = Counter(buf)
    n = len(buf)
    return -sum((v / n) * math.log2(v / n) for v in c.values())


def parse_bin(path: str):
    with open(path, "rb") as f:
        data = f.read()

    print(f"\n=== {os.path.basename(path)} ({len(data)} bytes) ===")
    print("  SHA-1:", hashlib.sha1(data).hexdigest())
    sha_match = data[:32] == hashlib.sha256(data[0x100:]).digest()
    print("  0x000 == SHA-256(data[0x100:]):", sha_match)

    pos = 0x100
    body_offset = 0x1000
    body_size = len(data) - 0x1000
    expected_img_sha = None
    unpacked_size = None

    while pos < 0x1000:
        tag, length = struct.unpack_from("<HH", data, pos)
        if tag == 0xFFFF:
            break
        val = data[pos + 4 : pos + 4 + length]
        if tag == 0x0011:
            comp, flag, off, sz = struct.unpack_from("<BBII", val, 0)
            body_offset, body_size = off, sz
            print(f"  TLV 0x0011: comp={comp}, flag={flag}, body_offset=0x{off:x}, body_size=0x{sz:x} ({sz})")
        elif tag == 0x0012:
            cnt = struct.unpack_from("<I", val, 0)[0]
            print(f"  TLV 0x0012: count={cnt}")
            for i in range(cnt):
                p_off, p_sz, p_addr = struct.unpack_from("<III", val, 4 + i * 12)
                unpacked_size = p_sz
                print(f"    part[{i}]: offset=0x{p_off:x}, size=0x{p_sz:x} ({p_sz}), addr=0x{p_addr:x}")
        elif tag == 0x0013:
            s = val.split(b"\x00", 1)[0].decode("ascii", errors="replace")
            print(f"  TLV 0x0013: version_string={s!r} (len={length})")
        elif tag == 0x0014:
            algo = struct.unpack_from("<I", val, 0)[0]
            expected_img_sha = val[4 : 36]
            print(f"  TLV 0x0014: algo/cnt={algo}, sha256={expected_img_sha.hex()}")
        else:
            print(f"  TLV 0x{tag:04x} len={length}: {val[:32].hex()}")
        pos += 4 + length

    body = data[body_offset : body_offset + body_size]
    print(f"  Body[0:32]: {body[:32].hex()}")
    print(f"  Body entropy (first 32KB): {shannon_entropy(body[:32768]):.4f} bits/byte")

    # Test 1: Is body raw LZMA1 (UNENCRYPTED!)?
    props = body[0]
    dict_sz = struct.unpack_from("<I", body, 1)[0]
    uncomp_sz = struct.unpack_from("<Q", body, 5)[0]
    print(f"  If raw LZMA1 (UNENCRYPTED): props=0x{props:02x}, dict_size=0x{dict_sz:x}, uncomp_size=0x{uncomp_sz:x}")
    if props < 225 and dict_sz in (0x1000, 0x2000, 0x4000, 0x8000, 0x10000, 0x20000, 0x40000, 0x80000, 0x100000):
        try:
            lc = props % 9
            rem = props // 9
            lp = rem % 5
            pb = rem // 5
            filters = [{"id": lzma.FILTER_LZMA1, "lc": lc, "lp": lp, "pb": pb, "dict_size": dict_sz}]
            dec_img = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters).decompress(
                body[13:], max_length=unpacked_size or 0x200000
            )
            img_sha = hashlib.sha256(dec_img).digest()
            print(f"  >>> RAW UNENCRYPTED LZMA1 DECOMPRESSED OK! size=0x{len(dec_img):x} ({len(dec_img)}) <<<")
            print(f"  >>> Decompressed SHA-256 matches TLV 0x0014: {img_sha == expected_img_sha} <<<")
            lang_code, num_entries = struct.unpack_from("<II", dec_img, 0)
            print(f"  >>> Image header: lang_code=0x{lang_code:x}, num_entries={num_entries} <<<")
            if 0 < num_entries < 200:
                first_sz, first_off = struct.unpack_from("<II", dec_img, 8)
                table_end = 8 + num_entries * 8
                base_off = first_off - table_end
                print(f"  >>> Entry[0]: size={first_sz}, abs_offset=0x{first_off:x}, derived base=0x{base_off:x} <<<")
                sample = dec_img[table_end : table_end + 16]
                print(f"  >>> Clip[0] first 16 bytes: {sample.hex()} <<<")
        except Exception as e:
            print(f"  Raw LZMA1 decompress failed: {e}")

    # Test 2: Try WH-1000XM4 AES-128-CBC key just in case
    if len(body) % 16 == 0:
        dec = Cipher(algorithms.AES(b"eibohjeCh6uegahf"), modes.CBC(b"miefeinuShu9eilo")).decryptor()
        pt = dec.update(body[:64])
        p2 = pt[0]
        d2 = struct.unpack_from("<I", pt, 1)[0]
        print(f"  If XM4 AES-128-CBC: props=0x{p2:02x}, dict_size=0x{d2:x}")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    print("=== Querying HP001/VGIDLPB00XX manifests ===")
    downloaded = []
    for code, label in LANGUAGES:
        svc = f"VGIDLPB00{code}"
        try:
            _, xml_text = fetch_and_decrypt("HP001", svc)
            root = ET.fromstring(xml_text.strip())
            fw = root.find('.//Distribution[@ID="FW"]')
            if fw is not None:
                uri = fw.attrib["URI"].replace("http://", "https://")
                size = int(fw.attrib["Size"])
                mac = fw.attrib["MAC"]
                ver = fw.attrib["Version"]
                fname = uri.split("/")[-1]
                print(f"  {svc} ({label:20s}): ver={ver:6s} size={size:7d} file={fname}")
                if code in ("01", "03", "0B", "F0"):
                    out = os.path.join(OUT_DIR, fname)
                    if not os.path.exists(out):
                        urllib.request.urlretrieve(uri, out)
                    downloaded.append(out)
        except Exception as e:
            print(f"  {svc} ({label:20s}): NOT FOUND / ERR ({e})")

    for path in downloaded:
        parse_bin(path)


if __name__ == "__main__":
    main()
