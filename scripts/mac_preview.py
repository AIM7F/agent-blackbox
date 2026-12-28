"""Cross-stage a Mac preview using the official per-architecture runtime archives.

Use the native posix_bundle.py path for a native smoke test. A stage is an
intermediate and must not be distributed. No credentials, remote builds or
Apple services are used here. See docs/mac-preview.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import posixpath
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unicodedata
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import posix_bundle as posix
from posix_bundle import MiB, PROGRAM, clean_name, local, pkg, put, require

APP = PROGRAM + ".app"
PREFIX = APP + "/Contents/"
RES = PREFIX + "Resources/"
IDENTIFIER = "local.agentblackbox.desktop"
ELECTRON_MAC = {
    "arm64": "4b70082b29acbb746d1a0d4f20290ca7f988f2c07a29a2082b2b3b88bac79b1e",
    "x64": "5f24b6b10fdc4c40ca1ff4927cc4f7f29a3743f63230a4970d10c282f5b8ab2f",
}
HELPERS = {"": "", " (GPU)": ".GPU", " (Renderer)": ".Renderer", " (Plugin)": ".Plugin"}
MAC_TARGET = "13.0"
MANUAL = "01-先看这里-使用说明书.html"


def norm(name):
    return unicodedata.normalize("NFD", name).casefold()


def electron_asset(cache, arch, access):
    name = f"electron-v{posix.ELECTRON}-darwin-{arch}.zip"
    meta = json.loads(local(ROOT / "node_modules/electron/checksums.json", MiB).read_bytes())
    require(meta[name] == ELECTRON_MAC[arch], "Electron metadata changed.")
    return posix.fetch_file(cache, name,
                            f"https://github.com/electron/electron/releases/download/v{posix.ELECTRON}/{name}",
                            ELECTRON_MAC[arch], 215 * MiB, access)


def mac_plist(raw, version, integrity, helper=None):
    meta = plistlib.loads(raw)
    require(meta["CFBundlePackageType"] == "APPL", "Unexpected application type.")
    if helper is None:
        require(meta["CFBundleName"] == "Electron" and meta["LSMinimumSystemVersion"] == MAC_TARGET
                and meta["CFBundleShortVersionString"] == posix.ELECTRON, "Review the upstream version.")
        name, identifier = PROGRAM, IDENTIFIER
        # The stock integrity entry refers to default_app.asar, which is not shipped.
        meta["ElectronAsarIntegrity"] = {"Resources/app.asar": {"algorithm": "SHA256", "hash": integrity}}
        meta["CFBundleIconFile"] = "Blackbox.icns"
        meta["CFBundleDevelopmentRegion"] = "en"
        # Local project protection uses no camera, Bluetooth or audio permissions.
        for key in ("NSAppTransportSecurity", "NSCameraUsageDescription", "NSAudioCaptureUsageDescription",
                    "NSMicrophoneUsageDescription", "NSBluetoothAlwaysUsageDescription",
                    "NSBluetoothPeripheralUsageDescription"):
            meta.pop(key, None)
    else:
        require(helper in HELPERS, "Unknown helper.")
        name, identifier = PROGRAM + " Helper" + helper, IDENTIFIER + ".helper" + HELPERS[helper]
    meta.update(CFBundleIdentifier=identifier, CFBundleDisplayName=name, CFBundleName=name,
                CFBundleExecutable=name, CFBundleVersion=version, CFBundleShortVersionString=version)
    return plistlib.dumps(meta)


def framework_name(name):
    original = "Electron.app/Contents/"
    require(name.startswith(original), "Unexpected Electron payload.")
    name = name[len(original):]
    if name == "MacOS/Electron":
        return "MacOS/" + PROGRAM, None
    if name.startswith("Frameworks/Electron Helper"):
        for flavor in HELPERS:
            old, new = "Electron Helper" + flavor, PROGRAM + " Helper" + flavor
            head = "Frameworks/" + old + ".app/Contents/"
            if name.startswith(head):
                rest = name[len(head):]
                if rest == "MacOS/" + old:
                    rest = "MacOS/" + new
                return "Frameworks/" + new + ".app/Contents/" + rest, flavor
        raise ValueError("Unexpected Electron helper layout.")
    return name, None


def electron_entries(upstream, version, arch, integrity):
    total, helpers, seen = 0, set(), set()
    with zipfile.ZipFile(upstream) as z:
        for item in z.infolist():
            raw = item.filename
            if item.is_dir():
                # Empty localization directories matter to Finder and AppKit.
                if re.fullmatch(r"Electron\.app/Contents/Resources/[\w-]+\.lproj/", raw):
                    yield raw.replace("Electron.app/", APP + "/", 1), b"", stat.S_IFDIR | 0o755
                continue
            if raw in ("version", "Electron.app/Contents/Resources/electron.icns",
                       "Electron.app/Contents/Resources/default_app.asar"):
                continue
            total += item.file_size
            require(0 < item.file_size <= 285 * MiB and total <= 550 * MiB, "Unexpected Electron size.")
            b = z.read(item)
            if raw in ("LICENSE", "LICENSES.chromium.html"):
                yield RES + ("LICENSE.electron.txt" if raw == "LICENSE" else raw), b, stat.S_IFREG | 0o644
                continue
            name, helper = framework_name(raw)
            dest = clean_name(PREFIX + name).as_posix()
            seen.add(name)
            mode = item.external_attr >> 16
            if stat.S_ISLNK(mode):
                target = b.decode("utf-8")
                clean_name(target)
                require(name.startswith("Frameworks/") and not target.startswith("/") and
                        posixpath.normpath(posixpath.join(posixpath.dirname(dest), target)).startswith(
                            PREFIX + "Frameworks/"), "Invalid framework link.")
                yield dest, b, stat.S_IFLNK | 0o777
                continue
            require(stat.S_ISREG(mode), "Unknown file type.")
            if name == "Info.plist" or helper is not None and name.endswith("/Info.plist"):
                b = mac_plist(b, version, integrity, helper)
                if helper is not None:
                    helpers.add(helper)
            if name.startswith("MacOS/") or "/MacOS/" in name or name.endswith("/A/Electron Framework"):
                posix.verify_binary(b, "darwin", arch)
                require(mode & 0o111, "Electron binary lacks execute permission.")
            yield dest, b, stat.S_IFREG | (0o755 if mode & 0o111 else 0o644)
    require(helpers == set(HELPERS) and {"Info.plist", "MacOS/" + PROGRAM,
            "Frameworks/Electron Framework.framework/Versions/A/Electron Framework"} <= seen,
            "Missing Electron helper, executable or framework.")


def build_renderer(temp):
    """Never accept the checkout's old out/ui, even on a developer machine."""
    node = shutil.which("node")
    require(node, "Install locked build dependencies and Node.js first.")
    output = temp / "rendered"
    require(not os.path.lexists(output), "Use a fresh renderer output directory.")
    config = ROOT / "vite.config.mjs"
    for args in [
        ["node_modules/typescript/bin/tsc", "--noEmit"],
        ["node_modules/vite/bin/vite.js", "build", "--configLoader", "native",
         "--config", str(config), "--outDir", str(output)],
    ]:
        subprocess.run([node, *args], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=sys.stderr,
                       check=True, timeout=180)
    return output


def build_asar(temp, source, package, renderer):
    folder = temp / "public"
    # Only runtime metadata belongs in the app, never package manager scripts or credentials.
    app = {k: package[k] for k in ("name", "productName", "version", "description", "author", "main", "license")}
    files = {"package.json": json.dumps(app, ensure_ascii=False, indent=2).encode() + b"\n"}
    for name, data in source.items():
        if re.fullmatch(r"desktop/[\w-]+\.cjs", name) or name in ("LICENSE", "NOTICE"):
            files[name] = data
    require({p.name for p in renderer.iterdir()} == {"assets", "index.html"}, "Unexpected renderer output.")
    for p in [renderer / "index.html", *(renderer / "assets").iterdir()]:
        name = p.relative_to(renderer).as_posix()
        require(name == "index.html" or re.fullmatch(r"assets/[\w-]+\.(js|css)", name), "Unexpected asset.")
        files["out/ui/" + name] = local(p, 12 * MiB).read_bytes()
    for name, data in files.items():
        require(data and not any(rx.search(data) for rx in pkg.SIGNATURES.values()),
                f"Review application input {name}.")
        put(folder, name, data)
    asar = temp / "app.asar"
    subprocess.run([shutil.which("node"), "-e",
                    "require('@electron/asar').createPackage(process.argv[1],process.argv[2])"
                    ".catch(e=>{console.error(e.message);process.exitCode=1})", str(folder), str(asar)],
                   cwd=ROOT, stdin=subprocess.DEVNULL, check=True, timeout=60)
    raw = local(asar, 16 * MiB).read_bytes()
    require(pkg.asar_bytes(raw) == files, "ASAR differs from the application inputs.")
    size = struct.unpack_from("<I", raw, 12)[0]
    return raw, hashlib.sha256(raw[16:16 + size]).hexdigest()


def zip_item(z, name, data, mode):
    clean_name(name.removesuffix("/"))
    entry = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
    entry.create_system = 3
    entry.external_attr = (mode << 16) | (0x10 if stat.S_ISDIR(mode) else 0)
    entry.compress_type = zipfile.ZIP_DEFLATED if stat.S_ISREG(mode) else zipfile.ZIP_STORED
    z.writestr(entry, data, compresslevel=5)


def app_resources(temp, files, package, cache, arch, access):
    posix.check_licenses.inventory(ROOT)
    native, licenses, _ = posix.assets(cache, "darwin", arch, access)
    res = temp / "resources"
    posix.python_tree(res / "runtime", native, "darwin", arch)
    posix.notices(res / "notices", res / "runtime", licenses)
    for n, data in files.items():
        if re.fullmatch(r"blackbox/(?:[\w-]+/)*[\w-]+\.py", n):
            require(not any(rx.search(data) for rx in pkg.SIGNATURES.values()),
                    f"Review runtime source {n}.")
            put(res / "runtime", n, data)
    icon = files["assets/icon.png"]
    require(icon.startswith(b"\x89PNG\r\n\x1a\n") and struct.unpack(">II", icon[16:24]) == (256, 256),
            "Unexpected icon dimensions.")
    put(res, "icon.png", icon)
    put(res, "Blackbox.icns", b"icns" + struct.pack(">I", len(icon)+16) + b"ic08" +
        struct.pack(">I", len(icon)+8) + icon)
    asar, integrity = build_asar(temp, files, package, build_renderer(temp))
    put(res, "app.asar", asar)
    return res, integrity


def stage(cache, arch, target, access=False):
    files, package = posix.checked_sources()
    require(package["build"]["appId"] == IDENTIFIER, "Review the changed product identity.")
    target, cache = target.absolute(), cache.absolute()
    for p in (target.parent, cache):
        require(p.resolve() == p and not str(p).startswith(("//", "\\\\")), "Use local storage.")
        p.mkdir(parents=True, exist_ok=True)
    require(not os.path.lexists(target) and target.name.endswith(".stage.zip"),
            "Use a new intermediate path ending in .stage.zip.")
    upstream = electron_asset(cache, arch, access)
    seen = set()
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".mac-") as scratch:
        tmp = Path(scratch)
        res, integrity = app_resources(tmp, files, package, cache, arch, access)
        output = tmp / "stage.zip"
        with zipfile.ZipFile(output, "x", allowZip64=False) as z:
            def write(name, data, mode):
                key = norm(name.rstrip("/"))
                require(key not in seen and name.startswith(PREFIX), "Duplicate Mac path.")
                seen.add(key)
                zip_item(z, name, data, mode)

            for item in electron_entries(upstream, package["version"], arch, integrity):
                write(*item)
            for path in sorted(res.rglob("*")):
                if not path.is_file():
                    continue
                name = path.relative_to(res).as_posix()
                mode = 0o755 if name == "runtime/bin/python3.13" else 0o644
                write(RES + name, local(path, 65 * MiB, allow_empty=True).read_bytes(), stat.S_IFREG | mode)
        with zipfile.ZipFile(output) as z:
            require(z.testzip() is None, "Unreadable stage.")
        with target.open("xb") as dst, output.open("rb") as src:
            shutil.copyfileobj(src, dst, MiB)
    return {"arch": arch, "version": package["version"], "items": len(seen),
            "phase": "unsigned-stage", "asar_header": integrity, "sha256": pkg.digest(target)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", choices=("arm64", "x64"), required=True)
    parser.add_argument("--cache", type=Path, default=ROOT / ".cache/native")
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--stage", type=Path, required=True, help="New .stage.zip for isolated POSIX signing")
    args = parser.parse_args()
    print(json.dumps(stage(args.cache, args.arch, args.stage, args.fetch), indent=2))


if __name__ == "__main__":
    main()
