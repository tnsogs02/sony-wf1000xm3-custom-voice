"""Build a locally-scoped Sony Sound Connect APK for unrooted Android (no system CA needed).

Based on the minimal `network_security_config` pattern from lzghzr/MDR_Proxy:
- Embeds ONLY our locally generated cert (`data/certs/info_update_sony_net_cert.pem`)
  into `res/raw/mdrproxy_ca.pem`.
- Restricts trust EXCLUSIVELY to `info.update.sony.net` (includeSubdomains="false").
- Does NOT install any system/user CA on the Android device.
- Supports either pulling the official APK from a connected phone via ADB, or
  passing an official SoundConnect.apk path directly.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request

TOOLS_DIR = os.path.join("data", "tools")
APK_DIR = os.path.join("data", "apk")
CERT_PATH = os.path.join("data", "certs", "info_update_sony_net_cert.pem")

NETWORK_SECURITY_XML = """<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
    <domain-config>
        <domain includeSubdomains="false">info.update.sony.net</domain>
        <trust-anchors>
            <certificates src="@raw/mdrproxy_ca" />
            <certificates src="system" />
        </trust-anchors>
    </domain-config>
</network-security-config>
"""


def download_latest_jar(repo: str, dest: str):
    if os.path.exists(dest):
        return dest
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    api = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(api, headers={"User-Agent": "Mozilla/5.0"})
    data = json.loads(urllib.request.urlopen(req, timeout=20).read())
    jar_url = next((a["browser_download_url"] for a in data.get("assets", []) if a["name"].endswith(".jar")), None)
    if not jar_url:
        raise RuntimeError(f"No .jar asset found in latest release of {repo}")
    print(f"[DL] {repo} -> {dest}")
    urllib.request.urlretrieve(jar_url, dest)
    return dest


def download_official_sony_apk(dest: str) -> str:
    if os.path.exists(dest):
        return dest
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    # Official Sony standalone Sound Connect APK page (universal single APK)
    idx_url = "https://www.sonystyle.com.cn/minisite/cross/appcenter/pa/sound_connect/index.html"
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    html = subprocess.run(
        ["curl.exe", "-sL", "-m", "20", "-A", ua, idx_url],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout
    m = re.search(r'https?://[^"\']+?/minisite/cross/app/download/[^"\']+?\.apk', html)
    if not m:
        raise RuntimeError("Could not find official Sound Connect APK link on Sony page; please supply --apk.")
    apk_url = m.group(0)
    print(f"[DL] Official Sony Sound Connect APK: {apk_url}")
    subprocess.run(["curl.exe", "-L", "-A", ua, "-o", dest, apk_url], check=True)
    return dest


def next_resource_id(public_xml: str, res_type: str) -> str:
    ids = [int(x, 16) for x in re.findall(rf'<public id="(0x[0-9a-fA-F]+)" type="{res_type}"', public_xml)]
    if not ids:
        raise RuntimeError(f"Could not find any existing type={res_type!r} in public.xml")
    return f"0x{max(ids) + 1:x}"


def patch_apk(input_apk: str, output_apk: str):
    if not os.path.exists(CERT_PATH):
        raise FileNotFoundError(
            f"Missing local cert {CERT_PATH}. Run `scripts/sony_vp_https_proxy.py --prepare-only` first."
        )
    apkeditor = download_latest_jar("REAndroid/APKEditor", os.path.join(TOOLS_DIR, "APKEditor.jar"))
    signer = download_latest_jar("patrickfav/uber-apk-signer", os.path.join(TOOLS_DIR, "uber-apk-signer.jar"))

    work = tempfile.mkdtemp(prefix="wf1kxm3_apk_")
    try:
        proj = os.path.join(work, "SoundConnect")
        print("[1/5] Decompiling APK resources (keeping DEX untouched)...")
        subprocess.run(["java", "-jar", apkeditor, "d", "-t", "xml", "-dex", "-i", input_apk, "-o", proj], check=True)

        manifest_path = os.path.join(proj, "AndroidManifest.xml")
        manifest = open(manifest_path, "r", encoding="utf-8").read()
        if "networkSecurityConfig" in manifest:
            manifest = re.sub(
                r'android:networkSecurityConfig="[^"]*"',
                'android:networkSecurityConfig="@xml/network_security_config"',
                manifest,
            )
        else:
            needle = 'android:name="com.sony.songpal.mdr.vim.MdrApplication"'
            if needle not in manifest:
                raise RuntimeError("Could not locate MdrApplication in AndroidManifest.xml")
            manifest = manifest.replace(
                needle,
                needle + ' android:networkSecurityConfig="@xml/network_security_config"',
                1,
            )
        with open(manifest_path, "w", encoding="utf-8") as f:
            f.write(manifest)

        res_dirs = sorted(glob.glob(os.path.join(proj, "resources", "*", "res")))
        if not res_dirs:
            raise RuntimeError("Could not find resources/*/res directory")
        res_dir = res_dirs[0]
        raw_root = os.path.join(proj, "root", "res", "raw")
        os.makedirs(os.path.join(res_dir, "xml"), exist_ok=True)
        os.makedirs(raw_root, exist_ok=True)

        print("[2/5] Injecting domain-scoped network_security_config.xml + local cert...")
        with open(os.path.join(res_dir, "xml", "network_security_config.xml"), "w", encoding="utf-8") as f:
            f.write(NETWORK_SECURITY_XML)
        shutil.copyfile(CERT_PATH, os.path.join(raw_root, "mdrproxy_ca.pem"))

        pub_path = os.path.join(res_dir, "values", "public.xml")
        pub_xml = open(pub_path, "r", encoding="utf-8").read()
        if 'name="network_security_config"' not in pub_xml:
            xml_id = next_resource_id(pub_xml, "xml")
            pub_xml = pub_xml.replace(
                "</resources>",
                f'  <public id="{xml_id}" type="xml" name="network_security_config" />\n</resources>',
            )
        if 'name="mdrproxy_ca"' not in pub_xml:
            raw_id = next_resource_id(pub_xml, "raw")
            pub_xml = pub_xml.replace(
                "</resources>",
                f'  <public id="{raw_id}" type="raw" name="mdrproxy_ca" />\n</resources>',
            )
        with open(pub_path, "w", encoding="utf-8") as f:
            f.write(pub_xml)

        raws_path = os.path.join(res_dir, "values", "raws.xml")
        if os.path.exists(raws_path):
            raws_xml = open(raws_path, "r", encoding="utf-8").read()
            if 'name="mdrproxy_ca"' not in raws_xml:
                raws_xml = raws_xml.replace(
                    "</resources>",
                    '  <raw name="mdrproxy_ca">res/raw/mdrproxy_ca.pem</raw>\n</resources>',
                )
            with open(raws_path, "w", encoding="utf-8") as f:
                f.write(raws_xml)
        else:
            with open(raws_path, "w", encoding="utf-8") as f:
                f.write('<?xml version="1.0" encoding="utf-8"?>\n<resources>\n  <raw name="mdrproxy_ca">res/raw/mdrproxy_ca.pem</raw>\n</resources>\n')

        print("[3/5] Rebuilding APK...")
        unsigned_apk = os.path.join(work, "SoundConnect_unsigned.apk")
        subprocess.run(["java", "-jar", apkeditor, "b", "-i", proj, "-o", unsigned_apk], check=True)

        print("[4/5] Verifying injected resources in resource table...")
        info_out = subprocess.run(
            ["java", "-jar", apkeditor, "info", "-resources", "-i", unsigned_apk],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        if "xml/network_security_config" not in info_out or "raw/mdrproxy_ca" not in info_out:
            raise RuntimeError("Injected resources not found in rebuilt APK!")

        print("[5/5] Aligning & signing APK...")
        sign_out_dir = os.path.join(work, "signed")
        subprocess.run(["java", "-jar", signer, "-a", unsigned_apk, "-o", sign_out_dir], check=True)
        signed_apks = glob.glob(os.path.join(sign_out_dir, "*-aligned-debugSigned.apk"))
        if not signed_apks:
            raise RuntimeError("uber-apk-signer did not produce signed APK")

        os.makedirs(os.path.dirname(output_apk) or ".", exist_ok=True)
        shutil.copyfile(signed_apks[0], output_apk)
        print(f"\n[SUCCESS] Scoped Sound Connect APK built -> {os.path.abspath(output_apk)}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description="Build domain-scoped Sound Connect APK for local voice pack proxy")
    parser.add_argument("--apk", help="Path to official SoundConnect.apk (if omitted, downloads Sony's official standalone APK)")
    parser.add_argument("-o", "--output", default=os.path.join(APK_DIR, "SoundConnect_local_vp.apk"))
    args = parser.parse_args()

    in_apk = args.apk or download_official_sony_apk(os.path.join(APK_DIR, "SoundConnect_official.apk"))
    patch_apk(in_apk, args.output)


if __name__ == "__main__":
    main()
