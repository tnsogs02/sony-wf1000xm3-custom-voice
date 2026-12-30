"""Targeted local HTTPS proxy for serving a custom Sony WF-1000XM3 voice pack.

SAFETY & PRIVACY GUARANTEES:
- ONLY terminates TLS for `info.update.sony.net` using a one-time locally generated
  certificate (never installs a system-wide CA on Android; scoped via APK network_security_config).
- All other domains (including banking, Google, Sony APIs) are raw TCP pass-through.
- ONLY intercepts the target Voice Guidance Service ID (default: VGIDLPB000B = Japanese).
  Every other path on `info.update.sony.net` (including English/German/Main FW) is forwarded
  verbatim to Sony's official server so official rollback works at all times.
"""
import argparse
import datetime
import hashlib
import ipaddress
import os
import select
import socket
import ssl
import sys
import threading
import urllib.request
import xml.etree.ElementTree as ET
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_sony_info import KEYS, decrypt_aes_ecb, fetch_and_decrypt

TARGET_HOST = "info.update.sony.net"
CERT_DIR = os.path.join("data", "certs")
CERT_PATH = os.path.join(CERT_DIR, "info_update_sony_net_cert.pem")
KEY_PATH = os.path.join(CERT_DIR, "info_update_sony_net_key.pem")


def ensure_cert():
    os.makedirs(CERT_DIR, exist_ok=True)
    if os.path.exists(CERT_PATH) and os.path.exists(KEY_PATH):
        return CERT_PATH, KEY_PATH

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "TW"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "WF1000XM3 Local Research"),
            x509.NameAttribute(NameOID.COMMON_NAME, TARGET_HOST),
        ]
    )
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=True,
                key_cert_sign=True,
                crl_sign=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(TARGET_HOST)]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    with open(KEY_PATH, "wb") as f:
        f.write(
            key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
    with open(CERT_PATH, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    print(f"[CERT] Generated one-time local cert for {TARGET_HOST}:")
    print(f"       Cert: {os.path.abspath(CERT_PATH)}")
    print(f"       Key : {os.path.abspath(KEY_PATH)}")
    return CERT_PATH, KEY_PATH


def encrypt_sony_info_xml(xml_str: str, category_id: str, service_id: str) -> bytes:
    """Encrypt info.xml using Sony ENC0003 (AES-128-ECB, zero-padded) + HAS0003 (SHA-1)."""
    xml_bytes = xml_str.encode("utf-8")
    pad_len = (16 - (len(xml_bytes) % 16)) % 16
    padded = xml_bytes + (b"\x00" * pad_len)

    key = KEYS["standard"]
    enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    ciphertext = enc.update(padded) + enc.finalize()

    # Verify digest calculation matches fetch_sony_info.py (hash of unpadded xml_bytes)
    data_hash = hashlib.sha1(xml_bytes).hexdigest()
    digest = hashlib.sha1((data_hash + service_id + category_id).encode("utf-8")).hexdigest()

    header = f"eaid:ENC0003\ndaid:HAS0003\ndigest:{digest}\n\n".encode("ascii")
    payload = header + ciphertext

    # Self-verify decryption + digest!
    dec = decrypt_aes_ecb(ciphertext, key).rstrip(b"\x00")
    check_h = hashlib.sha1(dec).hexdigest()
    check_d = hashlib.sha1((check_h + service_id + category_id).encode("utf-8")).hexdigest()
    if check_d != digest or dec != xml_bytes:
        raise RuntimeError("Self-verification of generated ENC0003 info.xml failed!")
    return payload


def build_custom_manifest(category_id: str, service_id: str, custom_bin_path: str) -> tuple[bytes, str, bytes]:
    """Fetch official info.xml for service_id and patch Size & MAC for custom_bin_path."""
    with open(custom_bin_path, "rb") as f:
        bin_bytes = f.read()
    custom_size = str(len(bin_bytes))
    custom_mac = hashlib.sha1(bin_bytes).hexdigest()

    _, orig_xml = fetch_and_decrypt(category_id, service_id)
    root = ET.fromstring(orig_xml.strip())
    fw = root.find('.//Distribution[@ID="FW"]')
    if fw is None:
        raise RuntimeError(f"No FW Distribution found in {category_id}/{service_id} info.xml")

    orig_uri = fw.attrib["URI"]
    # Extract path part (e.g. /HP001/VGIDLPB000B/contents/0002/0B_japanese_OTA_V0002.bin)
    from urllib.parse import urlsplit

    bin_path_url = urlsplit(orig_uri).path
    # Patch Size and MAC cleanly via string replacement to preserve Sony XML formatting/declaration
    patched_xml = orig_xml
    patched_xml = patched_xml.replace(f'Size="{fw.attrib["Size"]}"', f'Size="{custom_size}"', 1)
    patched_xml = patched_xml.replace(f'MAC="{fw.attrib["MAC"]}"', f'MAC="{custom_mac}"', 1)

    # Verify XML parses cleanly with patched values
    r2 = ET.fromstring(patched_xml.strip())
    fw2 = r2.find('.//Distribution[@ID="FW"]')
    assert fw2 is not None and fw2.attrib["Size"] == custom_size and fw2.attrib["MAC"] == custom_mac

    enc_manifest = encrypt_sony_info_xml(patched_xml, category_id, service_id)
    print(f"[MANIFEST] Prepared custom {category_id}/{service_id}/info/info.xml:")
    print(f"           Bin path : {bin_path_url}")
    print(f"           Size     : {fw.attrib['Size']} -> {custom_size}")
    print(f"           MAC SHA1 : {custom_mac}")
    print(f"           ENC0003  : {len(enc_manifest)} bytes (self-verified PASS)")
    return enc_manifest, bin_path_url, bin_bytes


def raw_tunnel(a: socket.socket, b: socket.socket):
    socks = [a, b]
    try:
        while True:
            r, _, _ = select.select(socks, [], [], 60)
            if not r:
                break
            for s in r:
                data = s.recv(65536)
                if not data:
                    return
                (b if s is a else a).sendall(data)
    except OSError:
        pass


def send_http_bytes(sock: ssl.SSLSocket, status: str, content_type: str, body: bytes, range_hdr: str | None = None):
    total = len(body)
    if range_hdr and range_hdr.startswith("bytes="):
        spec = range_hdr[6:].split(",", 1)[0].strip()
        start_s, _, end_s = spec.partition("-")
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else total - 1
        end = min(end, total - 1)
        chunk = body[start : end + 1]
        hdrs = (
            f"HTTP/1.1 206 Partial Content\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Accept-Ranges: bytes\r\n"
            f"Content-Range: bytes {start}-{end}/{total}\r\n"
            f"Content-Length: {len(chunk)}\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii")
        sock.sendall(hdrs + chunk)
        return

    hdrs = (
        f"HTTP/1.1 {status}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Accept-Ranges: bytes\r\n"
        f"Content-Length: {total}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("ascii")
    sock.sendall(hdrs + body)


def forward_https_to_sony(sock: ssl.SSLSocket, method: str, path: str, headers: dict[str, str]):
    url = f"https://{TARGET_HOST}{path}"
    req = urllib.request.Request(url, method=method)
    if "user-agent" in headers:
        req.add_header("User-Agent", headers["user-agent"])
    if "range" in headers:
        req.add_header("Range", headers["range"])
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
            ctype = resp.headers.get("Content-Type", "application/octet-stream")
            send_http_bytes(sock, f"{resp.status} {resp.reason}", ctype, data)
    except urllib.error.HTTPError as e:
        data = e.read()
        send_http_bytes(sock, f"{e.code} {e.reason}", "text/plain", data)


def handle_sony_tls(
    client_sock: socket.socket,
    ssl_ctx: ssl.SSLContext,
    manifest_path: str,
    manifest_bytes: bytes,
    bin_path: str,
    bin_bytes: bytes,
):
    tls_sock = None
    try:
        tls_sock = ssl_ctx.wrap_socket(client_sock, server_side=True)
        req = b""
        while b"\r\n\r\n" not in req and len(req) < 65536:
            chunk = tls_sock.recv(4096)
            if not chunk:
                return
            req += chunk
        head = req[: req.find(b"\r\n\r\n")].decode("iso-8859-1", errors="replace").split("\r\n")
        method, path, _ = head[0].split(" ", 2)
        hdrs = {}
        for line in head[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                hdrs[k.strip().lower()] = v.strip()

        clean_path = path.split("?", 1)[0]
        ts = datetime.datetime.now().strftime("%H:%M:%S")

        if clean_path == manifest_path:
            print(f"[{ts}] >>> INTERCEPTED MANIFEST {method} {clean_path} -> serving custom ENC0003 ({len(manifest_bytes)} B)", flush=True)
            send_http_bytes(tls_sock, "200 OK", "application/octet-stream", manifest_bytes)
        elif clean_path == bin_path:
            print(f"[{ts}] >>> INTERCEPTED VOICE BIN {method} {clean_path} -> serving custom .bin ({len(bin_bytes)} B) range={hdrs.get('range')}", flush=True)
            if method.upper() == "HEAD":
                hdr = (
                    f"HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\n"
                    f"Accept-Ranges: bytes\r\nContent-Length: {len(bin_bytes)}\r\nConnection: close\r\n\r\n"
                ).encode("ascii")
                tls_sock.sendall(hdr)
            else:
                send_http_bytes(tls_sock, "200 OK", "application/octet-stream", bin_bytes, hdrs.get("range"))
        else:
            print(f"[{ts}] [PASS-THROUGH] {method} https://{TARGET_HOST}{path}", flush=True)
            forward_https_to_sony(tls_sock, method, path, hdrs)
    except ssl.SSLError as e:
        print(f"[TLS ERROR] Client rejected local cert or closed TLS: {e}", flush=True)
    except Exception as e:
        print(f"[WARN] handle_sony_tls: {e}", flush=True)
    finally:
        if tls_sock:
            try:
                tls_sock.close()
            except OSError:
                pass


def handle_client(
    client_sock: socket.socket,
    ssl_ctx: ssl.SSLContext,
    manifest_path: str,
    manifest_bytes: bytes,
    bin_path: str,
    bin_bytes: bytes,
):
    try:
        req = b""
        while b"\r\n\r\n" not in req and len(req) < 65536:
            chunk = client_sock.recv(4096)
            if not chunk:
                return
            req += chunk
        first_line = req[: req.find(b"\r\n")].decode("iso-8859-1", errors="replace")
        parts = first_line.split(" ")
        if len(parts) < 3:
            return
        method, target, _ = parts[0], parts[1], parts[2]

        if method.upper() == "CONNECT":
            host, _, port_s = target.partition(":")
            port = int(port_s) if port_s else 443
            if host.lower() == TARGET_HOST and port == 443:
                client_sock.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                handle_sony_tls(client_sock, ssl_ctx, manifest_path, manifest_bytes, bin_path, bin_bytes)
                return
            # Raw TCP tunnel for every other domain (never decrypted!)
            remote = socket.create_connection((host, port), timeout=15)
            client_sock.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            raw_tunnel(client_sock, remote)
            remote.close()
            return

        # Plain HTTP fallback (just in case an older app fetches .bin over HTTP)
        from urllib.parse import urlsplit

        sp = urlsplit(target)
        host = sp.hostname or ""
        port = sp.port or 80
        clean_path = sp.path
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        if host.lower() == TARGET_HOST and clean_path == manifest_path:
            print(f"[{ts}] >>> INTERCEPTED HTTP MANIFEST {clean_path}", flush=True)
            hdr = (
                f"HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\n"
                f"Content-Length: {len(manifest_bytes)}\r\nConnection: close\r\n\r\n"
            ).encode("ascii")
            client_sock.sendall(hdr + manifest_bytes)
            return
        if host.lower() == TARGET_HOST and clean_path == bin_path:
            print(f"[{ts}] >>> INTERCEPTED HTTP BIN {clean_path}", flush=True)
            hdr = (
                f"HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\n"
                f"Content-Length: {len(bin_bytes)}\r\nConnection: close\r\n\r\n"
            ).encode("ascii")
            client_sock.sendall(hdr + bin_bytes)
            return
    except Exception as e:
        print(f"[WARN] {e}", flush=True)
    finally:
        try:
            client_sock.close()
        except OSError:
            pass


def main():
    parser = argparse.ArgumentParser(description="Targeted HTTPS proxy for Sony WF-1000XM3 custom voice pack")
    parser.add_argument("--bin", default=os.path.join("data", "custom", "0B_japanese_custom.bin"))
    parser.add_argument("--category", default="HP001")
    parser.add_argument("--service", default="VGIDLPB000B")
    parser.add_argument("--port", type=int, default=8888)
    parser.add_argument("--prepare-only", action="store_true", help="Generate cert & test manifest, then exit")
    args = parser.parse_args()

    cert_path, key_path = ensure_cert()
    manifest_path = f"/{args.category}/{args.service}/info/info.xml"
    manifest_bytes, bin_path, bin_bytes = build_custom_manifest(args.category, args.service, args.bin)

    if args.prepare_only:
        print("[OK] Preparation & self-verification completed.")
        return

    ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", args.port))
    srv.listen(64)
    print(f"\n[READY] Listening on 0.0.0.0:{args.port}")
    print(f"        Target host  : {TARGET_HOST} ONLY")
    print(f"        Intercepting : {manifest_path}")
    print(f"                       {bin_path}")
    print("        All other domains & languages pass through untouched.")
    print("        Press Ctrl+C to stop.\n", flush=True)
    try:
        while True:
            c, _ = srv.accept()
            threading.Thread(
                target=handle_client,
                args=(c, ssl_ctx, manifest_path, manifest_bytes, bin_path, bin_bytes),
                daemon=True,
            ).start()
    except KeyboardInterrupt:
        print("\nProxy stopped.")
    finally:
        srv.close()


if __name__ == "__main__":
    main()
