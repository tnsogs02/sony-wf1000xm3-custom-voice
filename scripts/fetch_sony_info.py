"""Fetch and decrypt Sony AutoMagic info.xml manifests from info.update.sony.net."""
import hashlib
import sys
import urllib.request
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

KEYS = {
    "standard": bytes.fromhex("4fa27999ffd08b1fe4d260d57b6d3c17"),
    "gm": bytes.fromhex("73e84a54d05837a8acdc5d9e2d652b97"),
}


def decrypt_aes_ecb(data: bytes, key: bytes) -> bytes:
    cipher = Cipher(algorithms.AES(key), modes.ECB())
    dec = cipher.decryptor()
    return dec.update(data) + dec.finalize()


def fetch_and_decrypt(category_id: str, service_id: str) -> tuple[str, str]:
    url = f"https://info.update.sony.net/{category_id}/{service_id}/info/info.xml"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 11; XQ-AT52 Build/58.1.A.5.159)"
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read()

    sep = raw.find(b"\n\n")
    if sep == -1:
        raise ValueError("Missing header separator in info.xml")

    header_text = raw[:sep].decode("utf-8", errors="replace")
    body_enc = raw[sep + 2 :]

    meta = {}
    for line in header_text.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()

    eaid = meta.get("eaid")
    daid = meta.get("daid")
    digest = meta.get("digest", "")

    if eaid == "ENC0001":
        return header_text, body_enc.decode("utf-8", errors="replace")
    if eaid != "ENC0003":
        raise ValueError(f"Unsupported eaid: {eaid}")

    hash_fn = hashlib.sha1 if daid == "HAS0003" else hashlib.md5

    for key_name, key in KEYS.items():
        dec_bytes = decrypt_aes_ecb(body_enc, key).rstrip(b"\x00")
        data_hash = hash_fn(dec_bytes).hexdigest()
        check = hash_fn((data_hash + service_id + category_id).encode("utf-8")).hexdigest()
        if check == digest:
            return header_text, dec_bytes.decode("utf-8", errors="replace")
        # Also try without stripping trailing zero bytes
        dec_raw = decrypt_aes_ecb(body_enc, key)
        data_hash2 = hash_fn(dec_raw).hexdigest()
        check2 = hash_fn((data_hash2 + service_id + category_id).encode("utf-8")).hexdigest()
        if check2 == digest:
            return header_text, dec_raw.decode("utf-8", errors="replace").rstrip("\x00")

    raise ValueError(f"Digest verification failed for {category_id}/{service_id}")


if __name__ == "__main__":
    cat = sys.argv[1] if len(sys.argv) > 1 else "HP001"
    svc = sys.argv[2] if len(sys.argv) > 2 else "MDRID293100"
    hdr, xml_text = fetch_and_decrypt(cat, svc)
    print("=== HEADER ===")
    print(hdr)
    print("=== XML ===")
    print(xml_text)
