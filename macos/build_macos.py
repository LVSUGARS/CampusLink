"""在 macOS 上打包 CampusLink Beta（.app + .zip + SHA256SUMS）。"""
import hashlib
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
MACOS_DIR = ROOT / "macos"
DIST = ROOT / "macos-dist"
BUILD = ROOT / "macos-build"


def main():
    if sys.platform != "darwin":
        raise SystemExit("build_macos.py must be run on macOS (darwin).")

    shutil.rmtree(DIST, ignore_errors=True)
    shutil.rmtree(BUILD, ignore_errors=True)
    DIST.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)

    icon_arg = []
    logo_png = ROOT / "docs" / "logo.png"
    if logo_png.exists():
        try:
            iconset = BUILD / "CampusLink.iconset"
            iconset.mkdir(parents=True, exist_ok=True)
            for px in (16, 32, 64, 128, 256):
                subprocess.run(["/usr/bin/sips", "-z", str(px), str(px), str(logo_png), "--out", str(iconset / f"icon_{px}x{px}.png")], check=True, capture_output=True)
                if px <= 128:
                    subprocess.run(["/usr/bin/sips", "-z", str(px * 2), str(px * 2), str(logo_png), "--out", str(iconset / f"icon_{px}x{px}@2x.png")], check=True, capture_output=True)
            icns_path = BUILD / "CampusLink.icns"
            subprocess.run(["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)], check=True, capture_output=True)
            if icns_path.exists():
                icon_arg = ["--icon", str(icns_path)]
        except Exception:
            icon_arg = []

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        "CampusLink",
        *icon_arg,
        "--osx-bundle-identifier",
        "com.lvsugars.campuslink",
        "--distpath",
        str(DIST),
        "--workpath",
        str(BUILD),
        "--specpath",
        str(BUILD),
        "--paths",
        str(ROOT),
        "--paths",
        str(MACOS_DIR),
        "--add-data",
        f"{ROOT / 'index.html'}:.",
        "--add-data",
        f"{ROOT / 'campuses.json'}:.",
        "--add-data",
        f"{ROOT / 'locales'}:locales",
        "--hidden-import",
        "rumps",
        str(MACOS_DIR / "app_mac.py"),
    ]
    subprocess.run(cmd, check=True)

    app_bundle = DIST / "CampusLink.app"
    plist_path = app_bundle / "Contents" / "Info.plist"
    if plist_path.exists():
        info = plistlib.loads(plist_path.read_bytes())
        info.update(
            {
                "CFBundleDisplayName": "CampusLink (Beta)",
                "CFBundleShortVersionString": "1.2.0-beta.2",
                "CFBundleVersion": "121",
                "LSUIElement": True,
                "LSMinimumSystemVersion": "13.0",
                "NSLocationUsageDescription": "CampusLink 需要读取当前 Wi-Fi 名称，仅在您指定的校园网（如 NTY 或宿舍 Wi-Fi）上自动认证。",
                "NSLocalNetworkUsageDescription": "CampusLink 需要连接校园认证网关（192.168.138.198）及本机控制面板。",
            }
        )
        plist_path.write_bytes(plistlib.dumps(info))

    # PyInstaller signs before our plist edits. Seal the final bundle, keeping nested signatures.
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(app_bundle)], check=True)
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app_bundle)], check=True)

    arch = subprocess.check_output(["uname", "-m"], text=True).strip()
    archive_name = f"CampusLink-macOS-{arch}-beta.zip"
    archive_path = DIST / archive_name
    subprocess.run(
        ["/usr/bin/ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(app_bundle), str(archive_path)],
        check=True,
    )
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    (DIST / "SHA256SUMS-macos.txt").write_text(f"{digest}  {archive_name}\n", encoding="utf-8")
    print(f"Built {archive_path} ({archive_path.stat().st_size} bytes)")
    print(f"SHA-256: {digest}")


if __name__ == "__main__":
    main()
