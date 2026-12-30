"""Repack and verify Sony WF-1000XM3 (2931) custom voice guidance packages.

Supports:
1. Bit-exact round-trip verification against official WF-1000XM3 .bin packages.
2. Building custom voice packs from an official template .bin + a directory of
   replacement audio clips named `prompt_00.*` .. `prompt_28.*`.
3. Automatic transcoding (via ffmpeg or imageio-ffmpeg) to WF-1000XM3-compatible
   MPEG-1 Layer 3 (MP3), 48000 Hz, Mono (64/48/32 kbps) with automatic 512 KiB
   budget checking and post-build full decryption & SHA-256 verification.
"""
import argparse
import glob
import hashlib
import lzma
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

WF1KXM3_KEY = b"ugeijechae4Esahm"
WF1KXM3_IV = b"aReey4naef8osaij"

IMAGE_SIZE = 0x80000  # 512 KiB
HEADER_SIZE = 0x1000  # 4 KiB
TARGET_ADDR = 0x5A5000
LZMA_PROPS = 0x5D  # lc=3, lp=0, pb=2
LZMA_DICT = 0x4000  # 16 KiB
NUM_SLOTS = 29


def find_ffmpeg() -> str | None:
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def is_valid_wf1kxm3_mp3(data: bytes) -> tuple[bool, str]:
    """Check if raw bytes are MPEG-1 Layer 3, 48000 Hz, Mono."""
    off = 0
    if data[:3] == b"ID3" and len(data) >= 10:
        sz = ((data[6] & 0x7F) << 21) | ((data[7] & 0x7F) << 14) | ((data[8] & 0x7F) << 7) | (data[9] & 0x7F)
        off = 10 + sz
    while off < len(data) - 4 and not (data[off] == 0xFF and (data[off + 1] & 0xE0) == 0xE0):
        off += 1
    if off >= len(data) - 4:
        return False, "no MPEG frame sync found"
    h = data[off : off + 4]
    ver = (h[1] >> 3) & 3
    lay = (h[1] >> 1) & 3
    br_idx = (h[2] >> 4) & 0xF
    sr_idx = (h[2] >> 2) & 3
    mode = (h[3] >> 6) & 3
    if ver != 3 or lay != 1:
        return False, f"not MPEG1 MP3 (ver={ver}, lay={lay})"
    sr = [44100, 48000, 32000, 0][sr_idx]
    br = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0][br_idx]
    ch = ["Stereo", "JointStereo", "Dual", "Mono"][mode]
    ok = (sr == 48000) and (mode == 3) and (br in (32, 40, 48, 56, 64))
    return ok, f"MPEG1 MP3 {sr}Hz {br}kbps {ch}"


def transcode_to_mp3(src_path: str, bitrate_kbps: int = 64, strip_id3: bool = True, normalize: bool = False) -> bytes:
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError(
            "ffmpeg not found. Install ffmpeg or run `.venv\\Scripts\\pip.exe install imageio-ffmpeg`."
        )
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        cmd = [ff, "-y", "-v", "error", "-i", src_path]
        if normalize:
            cmd += ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"]
        cmd += [
            "-ac", "1",
            "-ar", "48000",
            "-c:a", "libmp3lame",
            "-b:a", f"{bitrate_kbps}k",
            "-write_xing", "0",
        ]
        if strip_id3:
            cmd += ["-map_metadata", "-1", "-write_id3v1", "0", "-id3v2_version", "0"]
        cmd.append(tmp_path)
        subprocess.run(cmd, check=True)
        with open(tmp_path, "rb") as f:
            return f.read()
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def unpack_official_bin(bin_path: str) -> dict:
    with open(bin_path, "rb") as f:
        data = f.read()
    if data[:32] != hashlib.sha256(data[0x100:]).digest():
        raise ValueError(f"Outer SHA-256 mismatch in {bin_path}")

    pos = 0x100
    body_off, body_sz = HEADER_SIZE, len(data) - HEADER_SIZE
    expected_sha = None
    target_addr = TARGET_ADDR
    version_tlv = b"verion_string\x00" + b"\xff" * 14
    while pos < HEADER_SIZE:
        tag, length = struct.unpack_from("<HH", data, pos)
        if tag == 0xFFFF:
            break
        val = data[pos + 4 : pos + 4 + length]
        if tag == 0x0011:
            _, _, body_off, body_sz = struct.unpack_from("<BBII", val, 0)
        elif tag == 0x0012:
            _, _, target_addr = struct.unpack_from("<III", val, 4)
        elif tag == 0x0013:
            version_tlv = val
        elif tag == 0x0014:
            expected_sha = val[4:36]
        pos += 4 + length

    body = data[body_off : body_off + body_sz]
    dec = Cipher(algorithms.AES(WF1KXM3_KEY), modes.CBC(WF1KXM3_IV)).decryptor()
    pt = dec.update(body) + dec.finalize()

    props = pt[0]
    dict_sz = struct.unpack_from("<I", pt, 1)[0]
    lc, lp, pb = props % 9, (props // 9) % 5, (props // 9) // 5
    filters = [{"id": lzma.FILTER_LZMA1, "lc": lc, "lp": lp, "pb": pb, "dict_size": dict_sz}]
    img = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters).decompress(pt[13:], max_length=IMAGE_SIZE)

    if len(img) != IMAGE_SIZE:
        raise ValueError(f"Unexpected decompressed size {len(img)} != {IMAGE_SIZE}")
    if expected_sha and hashlib.sha256(img).digest() != expected_sha:
        raise ValueError("Inner SHA-256 mismatch")

    lang_code, num_entries = struct.unpack_from("<II", img, 0)
    table_end = 8 + num_entries * 8
    _, first_abs = struct.unpack_from("<II", img, 8)
    base_offset = first_abs - table_end

    clips = []
    for i in range(num_entries):
        sz, abs_off = struct.unpack_from("<II", img, 8 + i * 8)
        rel = abs_off - base_offset
        clips.append(img[rel : rel + sz])

    return {
        "raw_bin": data,
        "raw_img": img,
        "lang_code": lang_code,
        "num_entries": num_entries,
        "base_offset": base_offset,
        "target_addr": target_addr,
        "version_tlv": version_tlv,
        "clips": clips,
    }


def build_raw_image(lang_code: int, base_offset: int, clips: list[bytes]) -> bytes:
    num_entries = len(clips)
    table_end = 8 + num_entries * 8
    total_needed = table_end + sum(len(c) for c in clips)
    if total_needed > IMAGE_SIZE:
        over = total_needed - IMAGE_SIZE
        raise ValueError(
            f"Voice image overflow: {total_needed} bytes exceeds 512 KiB ({IMAGE_SIZE} bytes) by {over} bytes."
        )

    out = bytearray(IMAGE_SIZE)  # zero-padded (matches official pad_vals=['0x0'])
    struct.pack_into("<II", out, 0, lang_code, num_entries)

    cursor = table_end
    for i, clip in enumerate(clips):
        struct.pack_into("<II", out, 8 + i * 8, len(clip), base_offset + cursor)
        out[cursor : cursor + len(clip)] = clip
        cursor += len(clip)
    return bytes(out)


def build_fota_bin(
    raw_img: bytes,
    target_addr: int = TARGET_ADDR,
    version_tlv: bytes = b"verion_string\x00" + b"\xff" * 14,
) -> bytes:
    if len(raw_img) != IMAGE_SIZE:
        raise ValueError(f"raw_img must be exactly {IMAGE_SIZE} bytes, got {len(raw_img)}")

    # 1. LZMA1 raw compression with 13-byte alone header (props=0x5D, dict=0x4000, size=0x80000)
    lc, lp, pb = LZMA_PROPS % 9, (LZMA_PROPS // 9) % 5, (LZMA_PROPS // 9) // 5
    filters = [{"id": lzma.FILTER_LZMA1, "lc": lc, "lp": lp, "pb": pb, "dict_size": LZMA_DICT}]
    comp = lzma.LZMACompressor(format=lzma.FORMAT_RAW, filters=filters)
    lzma_payload = comp.compress(raw_img) + comp.flush()
    lzma_stream = struct.pack("<BIQ", LZMA_PROPS, LZMA_DICT, IMAGE_SIZE) + lzma_payload

    # 2. Pad with 0xFF to 16-byte AES block boundary (matches official Sony padding)
    rem = len(lzma_stream) % 16
    if rem != 0:
        lzma_stream += b"\xff" * (16 - rem)

    # 3. AES-128-CBC encrypt
    enc = Cipher(algorithms.AES(WF1KXM3_KEY), modes.CBC(WF1KXM3_IV)).encryptor()
    body = enc.update(lzma_stream) + enc.finalize()

    # 4. Build 4 KiB FOTA header with 0xFF fill
    header = bytearray(b"\xff" * HEADER_SIZE)
    img_sha = hashlib.sha256(raw_img).digest()

    tlvs = bytearray()
    # TLV 0x0011: comp=2 (LZMA+AES), flag=1, body_offset=0x1000, body_size
    v11 = struct.pack("<BBII", 2, 1, HEADER_SIZE, len(body))
    tlvs += struct.pack("<HH", 0x0011, len(v11)) + v11
    # TLV 0x0013: version string (28 bytes)
    tlvs += struct.pack("<HH", 0x0013, len(version_tlv)) + version_tlv
    # TLV 0x0012: partition definition (count=1, offset=0x1000, size=0x80000, addr=0x5a5000)
    v12 = struct.pack("<IIII", 1, HEADER_SIZE, IMAGE_SIZE, target_addr)
    tlvs += struct.pack("<HH", 0x0012, len(v12)) + v12
    # TLV 0x0014: inner SHA-256 (algo=1 + 32B sha256)
    v14 = struct.pack("<I", 1) + img_sha
    tlvs += struct.pack("<HH", 0x0014, len(v14)) + v14

    header[0x100 : 0x100 + len(tlvs)] = tlvs

    # 5. Compute outer SHA-256(file[0x100:])
    full = bytearray(header) + body
    outer_sha = hashlib.sha256(full[0x100:]).digest()
    full[0:32] = outer_sha
    return bytes(full)


def verify_bin_file(bin_path: str) -> dict:
    info = unpack_official_bin(bin_path)
    bad = []
    for i, clip in enumerate(info["clips"]):
        ok, desc = is_valid_wf1kxm3_mp3(clip)
        if not ok:
            bad.append((i, desc))
    if bad:
        raise ValueError(f"Incompatible MP3 slots detected: {bad}")
    info["sha1"] = hashlib.sha1(info["raw_bin"]).hexdigest()
    info["size"] = len(info["raw_bin"])
    return info


def run_roundtrip(bin_paths: list[str]):
    print("=== Running Bit-Exact Round-Trip Verification ===")
    for p in bin_paths:
        orig = unpack_official_bin(p)
        rebuilt_img = build_raw_image(orig["lang_code"], orig["base_offset"], orig["clips"])
        img_exact = rebuilt_img == orig["raw_img"]
        rebuilt_bin = build_fota_bin(rebuilt_img, orig["target_addr"], orig["version_tlv"])

        # Compare TLV 0x0013, 0x0012, 0x0014 in header (0x100..0x16A except body_size inside TLV 0x0011)
        # Note: LZMA compressor version may vary slightly in compressed length, so TLV 0x0011 body_size can differ,
        # while bytes 0x10E..0x16A (TLV 0x0013 + 0x0012 + 0x0014) must be 100% identical!
        tlv_tail_exact = rebuilt_bin[0x10E:0x16A] == orig["raw_bin"][0x10E:0x16A]

        # Re-decrypt & verify rebuilt_bin
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as tmp:
            tmp.write(rebuilt_bin)
            tmp_path = tmp.name
        try:
            check = verify_bin_file(tmp_path)
            dec_exact = check["raw_img"] == orig["raw_img"]
        finally:
            os.remove(tmp_path)

        print(f"  {os.path.basename(p)}:")
        print(f"    512 KiB raw image bit-exact  : {img_exact}")
        print(f"    TLV 0x0013/12/14 bit-exact   : {tlv_tail_exact}")
        print(f"    Decrypted round-trip exact   : {dec_exact}")
        print(f"    Size: orig={len(orig['raw_bin'])} B -> rebuilt={len(rebuilt_bin)} B (mod16={len(rebuilt_bin)%16})")
        if not (img_exact and tlv_tail_exact and dec_exact):
            raise SystemExit(f"ROUND-TRIP FAILED for {p}")
    print(">>> ALL ROUND-TRIP CHECKS PASSED 100%! <<<")


def build_custom(
    template_bin: str,
    custom_dir: str,
    output_bin: str,
    bitrate: int = 64,
    normalize: bool = False,
    auto_fit: bool = True,
):
    tpl = unpack_official_bin(template_bin)
    clips = list(tpl["clips"])

    # Locate replacement files named prompt_00.* .. prompt_28.*
    replacements: dict[int, str] = {}
    for i in range(tpl["num_entries"]):
        matches = sorted(glob.glob(os.path.join(custom_dir, f"prompt_{i:02d}.*")))
        if matches:
            replacements[i] = matches[0]

    if not replacements:
        raise ValueError(f"No prompt_XX.* replacement files found in {custom_dir}")

    print(f"Template: {template_bin} (lang=0x{tpl['lang_code']:x}, base=0x{tpl['base_offset']:x})")
    print(f"Found {len(replacements)} replacement audio files in {custom_dir}")

    def encode_all(br: int) -> list[bytes]:
        out_clips = list(clips)
        for idx, path in sorted(replacements.items()):
            raw = open(path, "rb").read()
            ok, desc = is_valid_wf1kxm3_mp3(raw)
            if path.lower().endswith(".mp3") and ok and not normalize and br == bitrate:
                out_clips[idx] = raw
                print(f"  slot {idx:02d}: KEEP MP3 {os.path.basename(path)} ({len(raw)} B, {desc})")
            else:
                enc = transcode_to_mp3(path, bitrate_kbps=br, strip_id3=True, normalize=normalize)
                ok2, desc2 = is_valid_wf1kxm3_mp3(enc)
                if not ok2:
                    raise RuntimeError(f"Transcoded slot {idx:02d} failed MP3 check: {desc2}")
                out_clips[idx] = enc
                print(f"  slot {idx:02d}: TRANSCODED {os.path.basename(path)} -> {len(enc)} B ({desc2})")
        return out_clips

    chosen_clips = None
    table_end = 8 + tpl["num_entries"] * 8
    bitrates_to_try = [bitrate] + ([48, 32] if auto_fit else [])
    seen = set()
    for br in bitrates_to_try:
        if br in seen:
            continue
        seen.add(br)
        cand = encode_all(br)
        total = table_end + sum(len(c) for c in cand)
        free = IMAGE_SIZE - total
        print(f"  -> At {br} kbps: total={total} B / {IMAGE_SIZE} B (free={free} B)")
        if total <= IMAGE_SIZE:
            chosen_clips = cand
            break
        if auto_fit:
            print(f"  ! Exceeds 512 KiB by {-free} B, retrying with lower bitrate...")

    if chosen_clips is None:
        raise ValueError("Custom voice clips exceed 512 KiB even at 32 kbps; shorten spoken prompts.")

    raw_img = build_raw_image(tpl["lang_code"], tpl["base_offset"], chosen_clips)
    fota_bin = build_fota_bin(raw_img, tpl["target_addr"], tpl["version_tlv"])

    os.makedirs(os.path.dirname(output_bin) or ".", exist_ok=True)
    with open(output_bin, "wb") as f:
        f.write(fota_bin)

    # Full post-build verification
    ver = verify_bin_file(output_bin)
    print("\n=== Custom Voice Pack Built & Verified ===")
    print(f"  Output file : {output_bin}")
    print(f"  Size        : {ver['size']} bytes (mod 16 = {ver['size'] % 16})")
    print(f"  SHA-1 (MAC) : {ver['sha1']}")
    print(f"  Outer/Inner : SHA-256 PASS | All {ver['num_entries']} MP3 slots PASS")


def main():
    parser = argparse.ArgumentParser(description="Sony WF-1000XM3 Voice Pack Repacker & Verifier")
    parser.add_argument("--roundtrip", action="store_true", help="Run bit-exact round-trip verification on official packs")
    parser.add_argument("--template", help="Official template .bin (e.g. data/official/vp/0B_japanese_OTA_V0002.bin)")
    parser.add_argument("--custom-dir", help="Directory containing prompt_00.* .. prompt_28.* replacements")
    parser.add_argument("-o", "--output", help="Output custom .bin path")
    parser.add_argument("--bitrate", type=int, default=64, choices=[64, 48, 32], help="Target MP3 bitrate (default 64)")
    parser.add_argument("--normalize", action="store_true", help="Apply EBU R128 loudness normalization via ffmpeg")
    parser.add_argument("--no-auto-fit", action="store_true", help="Disable automatic fallback to 48/32 kbps if > 512 KiB")
    args = parser.parse_args()

    if args.roundtrip:
        bins = sorted(glob.glob(os.path.join("data", "official", "vp", "*_OTA_V0002.bin")))
        if not bins:
            sys.exit("No official *_OTA_V0002.bin files found in data/official/vp/")
        run_roundtrip(bins)
        return

    if not (args.template and args.custom_dir and args.output):
        parser.error("Provide --roundtrip, OR --template, --custom-dir, and -o/--output.")

    build_custom(
        template_bin=args.template,
        custom_dir=args.custom_dir,
        output_bin=args.output,
        bitrate=args.bitrate,
        normalize=args.normalize,
        auto_fit=not args.no_auto_fit,
    )


if __name__ == "__main__":
    main()
