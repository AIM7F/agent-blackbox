"""Build a self-contained desktop without a system Python dependency at runtime.

A Linux archive can be assembled on Windows. macOS apps are built on macOS.
The application never runs this downloader. All inputs are pinned before use.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "acceptance")]
import check_licenses
import check_package as pkg
import runtime as windows

RELEASE = "20260814"
PYTHON = "3.13.15"
ELECTRON = "45.8.2"
VENDOR = "https://github.com/astral-sh/python-build-standalone"
ARCHIVES = {
    ("linux", "x64"): ("x86_64-unknown-linux-gnu", "aaca2af2ab4d7b68a712660d1334c0cfd5ec13c0312ccd30c29122d8d0342320"),
    ("linux", "arm64"): ("aarch64-unknown-linux-gnu", "985efd78c1c6521b379f7c64c2a25e6a1130f07441d1af8be441aa05260886aa"),
    ("darwin", "x64"): ("x86_64-apple-darwin", "bf87354efcd9ae517da606fcda4e3a3f0d73a6f05ca7cba3c6d3c5270074bfc8"),
    ("darwin", "arm64"): ("aarch64-apple-darwin", "6d472fc49a4d95e58214a992c4c92aa73fe2a935837a01a9a36bab0bec6d72f3"),
}
ELECTRON_LINUX = {
    "x64": "fac4e412c83c71d4fe78c098aba46486db84e76e7511bce28dfe914ee2c737a3",
    "arm64": "95495383472fad0dd0ad369db46ec53b59ec74b47ce44efc3f67011b8b31eecc",
}
LICENSE_ARCHIVE = "91f3600853296347cba6ae64fd93ed10dd3ae6e559e1120c1b99407ffba79a63"
PROGRAM = "Agent Blackbox"
MiB = 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def local(file: Path, limit: int, *, allow_empty=False):
    info = file.lstat()
    require(file.resolve() == file.absolute() and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and (allow_empty or info.st_size > 0) and info.st_size <= limit,
            "Expected an ordinary local file within limits.")
    return file


def fetch_file(folder, name, url, expected, limit, access):
    path = folder / name
    if not os.path.lexists(path):
        require(access and url.startswith("https://github.com/"), "A pinned build input is missing. See the build guide.")
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staging = Path(tmp) / "input"
            with urllib.request.urlopen(url, timeout=150) as src, staging.open("xb") as dst:
                require(src.geturl().startswith("https://"), "Insecure redirect.")
                while chunk := src.read(MiB):
                    require(dst.tell() + len(chunk) <= limit, "Artifact exceeds its size limit.")
                    dst.write(chunk)
            require(pkg.digest(staging) == expected, "Unexpected download checksum.")
            with staging.open("rb") as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    require(pkg.digest(local(path, limit)) == expected, "Cached input changed. Supply the pinned archive.")
    return path


def assets(cache, target, arch, access):
    triple, digest = ARCHIVES[target, arch]
    name = f"cpython-{PYTHON}+{RELEASE}-{triple}-install_only_stripped.tar.gz"
    python = fetch_file(cache, name, f"{VENDOR}/releases/download/{RELEASE}/{name.replace('+','%2B')}",
                        digest, 50 * MiB, access)
    notices = fetch_file(cache, f"python-build-standalone-{RELEASE}.zip",
                         f"{VENDOR}/archive/refs/tags/{RELEASE}.zip", LICENSE_ARCHIVE, 3 * MiB, access)
    electron = None
    if target == "linux":
        label = f"electron-v{ELECTRON}-linux-{arch}.zip"
        checksums = json.loads((ROOT / "node_modules/electron/checksums.json").read_bytes())
        require(checksums[label] == ELECTRON_LINUX[arch], "Installed Electron metadata does not match the target.")
        electron = fetch_file(cache, label, f"https://github.com/electron/electron/releases/download/v{ELECTRON}/{label}",
                              ELECTRON_LINUX[arch], 215 * MiB, access)
    return python, notices, electron


def clean_name(name):
    parts = name.split("/")
    require(name and len(name) < 550 and not any(c in name for c in "\\:\0")
            and all(p not in {"", ".", ".."} and p == p.rstrip(" .") for p in parts)
            and not any(ord(ch) < 32 for ch in name), "Unexpected path in upstream archive.")
    return PurePosixPath(name)


def runtime_part(name):
    if not name.startswith("python/"):
        return None
    rel = clean_name(name).relative_to("python")
    if rel.as_posix() in {"bin/python3.13", "lib/libpython3.13.so.1.0", "lib/libpython3.13.dylib"}:
        return rel
    if rel.parts[:2] != ("lib", "python3.13"):
        return None
    # Do not redistribute package managers, shells, demos, GUI toolkit
    # bindings or extra database backends the standard library service never uses.
    if any(p in {"site-packages", "ensurepip", "tkinter", "idlelib", "turtledemo", "__pycache__",
                 "test", "tests", "venv", "pydoc_data"} or p.startswith("config-") for p in rel.parts[2:]):
        return None
    if rel.name.split(".", 1)[0] in {"readline", "_gdbm", "_dbm", "_tkinter", "_testcapi",
                                    "_testinternalcapi", "_ctypes_test", "_testmultiphase"}:
        return None
    if rel.suffix in {".py", ".so", ".txt"}:
        return rel
    return None


def put(root, name, data, mode=0o644):
    path = root / clean_name(str(name))
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("xb") as stream:
        stream.write(data)
    path.chmod(mode)


def python_tree(folder, archive, target, arch):
    seen, total = set(), 0
    with tarfile.open(archive, "r:gz") as source:
        for position, info in enumerate(source):
            require(position < 10000, "Too many files in runtime.")
            if not info.isfile():
                continue
            relative = runtime_part(info.name)
            if relative is None:
                continue
            name = relative.as_posix()
            total += info.size
            require(0 <= info.size <= 52 * MiB and total <= 180 * MiB and name not in seen, "Unexpected runtime layout.")
            seen.add(name)
            with source.extractfile(info) as stream:
                data = stream.read(info.size + 1)
            require(len(data) == info.size, "Short runtime read.")
            if name == "bin/python3.13":
                verify_binary(data, target, arch)
            put(folder, name, data, 0o755 if name == "bin/python3.13" else 0o644)
    lib = "lib/libpython3.13.so.1.0" if target == "linux" else "lib/libpython3.13.dylib"
    require({"bin/python3.13", lib, "lib/python3.13/LICENSE.txt", "lib/python3.13/encodings/__init__.py",
             "lib/python3.13/sqlite3/__init__.py", "lib/python3.13/ctypes/__init__.py"} <= seen,
            "Incomplete Python distribution.")
    # Some targets compile these extensions into libpython. The native smoke
    # gate also exercises actual database writes and filesystem operations.
    native = (folder / lib).read_bytes()
    verify_binary(native, target, arch)
    for module in ("_sqlite3", "_ctypes"):
        require(("PyInit_" + module).encode() in native
                or any(n.startswith(f"lib/python3.13/lib-dynload/{module}.") for n in seen),
                "Missing native module.")
    # CPython looks for this relative directory to locate its exec prefix.
    # Some standalone builds link every extension into libpython. Preserve
    # the directory even when the distribution contains no shared modules.
    if not any(n.startswith("lib/python3.13/lib-dynload/") for n in seen):
        marker = "lib/python3.13/lib-dynload/README.txt"
        put(folder, marker, b"Native modules are built into this runtime.\n", 0o644)
        seen.add(marker)
    return len(seen)


def verify_binary(data, target, arch):
    if target == "linux":
        require(data[:6] == b"\x7fELF\x02\x01" and int.from_bytes(data[18:20], "little") ==
                {"x64": 62, "arm64": 183}[arch], "ELF architecture mismatch.")
    else:
        require(data[:4] == b"\xcf\xfa\xed\xfe" and int.from_bytes(data[4:8], "little") ==
                {"x64": 0x01000007, "arm64": 0x0100000c}[arch], "Mach-O architecture mismatch.")


def notices(folder, tree, upstream):
    folder.mkdir()
    windows.stage_notices(tree / "lib/python3.13", folder)
    with zipfile.ZipFile(upstream) as z:
        for entry in z.infolist():
            prefix = f"python-build-standalone-{RELEASE}/"
            if entry.filename.startswith(prefix):
                name = entry.filename[len(prefix):]
                if re.fullmatch(r"LICENSE(?:[.][a-zA-Z0-9.-]+[.]txt)?|python-licenses[.]rst", name):
                    require(entry.file_size < 2 * MiB, "Oversized license.")
                    put(folder, "python-distribution/" + name, z.read(entry))
    require((folder / "python-distribution/LICENSE.sqlite.txt").is_file(), "No Python library notices.")


def checked_sources():
    files = pkg.indexed_source() if (ROOT / ".git").exists() else pkg.archived_source()
    for n, b in files.items():
        if n.startswith(("desktop/", "blackbox/")) or n in {"package.json", "package-lock.json", "assets/icon.png", "NOTICE", "LICENSE"}:
            require(pkg.text_matches(local(ROOT / n, 16 * MiB, allow_empty=True).read_bytes(), b), "Review the modified working tree first.")
    package = json.loads(files["package.json"])
    require(package["devDependencies"]["electron"] == ELECTRON and package["productName"] == PROGRAM
            and re.fullmatch(r"\d+[.]\d+[.]\d+", package["version"]), "Check product or Electron version.")
    return files, package


def app_tree(resources, source, package):
    app = resources / "app"
    public = {k: v for k, v in package.items() if k not in ("scripts", "build", "devDependencies")}
    put(app, "package.json", json.dumps(public, ensure_ascii=False, indent=2).encode("utf-8") + b"\n")
    put(resources, "icon.png", source["assets/icon.png"])
    for name, data in source.items():
        if re.fullmatch(r"blackbox/(?:[\w-]+/)*[\w-]+[.]py", name):
            put(resources / "runtime", name, data)
        if re.fullmatch(r"desktop/[\w-]+[.]cjs", name) or name in {"LICENSE", "NOTICE"}:
            put(app, name, data)
    paths = [ROOT / "out/ui/index.html", *(ROOT / "out/ui/assets").iterdir()]
    require(any(p.suffix == ".js" for p in paths), "Run the UI build first.")
    for item in paths:
        name = item.relative_to(ROOT).as_posix()
        require(name == "out/ui/index.html" or re.fullmatch(r"out/ui/assets/[\w-]+[.](js|css)", name),
                "Unexpected renderer input.")
        raw = local(item, 12 * MiB).read_bytes()
        require(not any(pattern.search(raw) for pattern in pkg.SIGNATURES.values()), "Check generated renderer for private material.")
        put(app, name, raw)


def linux_tree(folder, archive, arch):
    executables = {PROGRAM, "chrome_crashpad_handler", "chrome-sandbox"}
    seen, total = set(), 0
    with zipfile.ZipFile(archive) as z:
        for entry in z.infolist():
            if entry.is_dir() or entry.filename in {"resources/default_app.asar", "version"}:
                continue
            name = clean_name(entry.filename).as_posix()
            require(name not in seen and not name.startswith("resources/")
                    and stat.S_ISREG(entry.external_attr >> 16), "Unexpected Electron archive member.")
            seen.add(name)
            total += entry.file_size
            require(len(seen) < 250 and total < 690 * MiB, "Oversized Electron distribution.")
            name = PROGRAM if name == "electron" else name
            body = z.read(entry)
            if name == PROGRAM:
                verify_binary(body, "linux", arch)
            put(folder, name, body, 0o755 if name in executables else 0o644)
    require({"electron", "chrome-sandbox", "chrome_crashpad_handler", "LICENSE",
             "LICENSES.chromium.html", "icudtl.dat", "locales/en-US.pak"} <= seen, "Incomplete Electron archive.")


def tar_mode(relative):
    return 0o755 if relative in {PROGRAM, "chrome_crashpad_handler", "chrome-sandbox",
                                  "resources/runtime/bin/python3.13"} else 0o644


def linux_archive(folder, target):
    import gzip
    checks = {}
    with target.open("xb") as output, gzip.GzipFile(filename="", mode="wb", fileobj=output,
                                                     compresslevel=5, mtime=0) as packed:
        with tarfile.open(fileobj=packed, mode="w|") as tar:
            for path in [folder, *sorted(folder.rglob("*"), key=lambda p: p.as_posix())]:
                relative = path.relative_to(folder).as_posix()
                require(path.resolve() == path.absolute(), "No links permitted in an application archive.")
                name = PROGRAM if path == folder else f"{PROGRAM}/{relative}"
                info = tarfile.TarInfo(name)
                if path.is_dir():
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    tar.addfile(info)
                else:
                    info.mode = tar_mode(relative)
                    info.size = local(path, 600 * MiB, allow_empty=True).stat().st_size
                    checks[name] = pkg.digest(path)
                    with path.open("rb") as f:
                        tar.addfile(info, f)
    count = len(checks)
    with tarfile.open(target, "r|gz") as packed:
        for item in packed:
            require(item.isdir() or item.isfile(), "Archive contains a linked entry.")
            rel = clean_name(item.name).relative_to(PROGRAM)
            if not item.isdir():
                require(item.mode == tar_mode(rel.as_posix()), "Incorrect executable permissions.")
                with packed.extractfile(item) as f:
                    require(hashlib.file_digest(f, "sha256").hexdigest() == checks.pop(item.name),
                            "An archived file differs from the staged file.")
    require(not checks, "Archive is incomplete.")
    return count


def native_macos(resources, package, arch, tmp):
    require(sys.platform == "darwin" and arch == machine_arch(), "Use the matching Mac for this target.")
    output = ROOT / "out"
    require(not any(os.path.lexists(output / name) for name in ("runtime", "notices", "desktop.icns")),
            "Use a fresh checkout to build the Mac application.")
    # The existing 256 pixel source icon is also a valid ic08 PNG payload.
    png = (ROOT / "assets/icon.png").read_bytes()
    require(png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", png[16:24]) == (256, 256), "Check app icon.")
    put(output, "desktop.icns", b"icns" + struct.pack(">I", len(png)+16) + b"ic08" + struct.pack(">I", len(png)+8) + png)
    for name in ("notices", "runtime"):
        (resources / name).rename(output / name)
    node = shutil.which("node")
    require(node, "Node.js is required on the build machine.")
    builder = ROOT / "node_modules/electron-builder/cli.js"
    folder = tmp / "mac"
    # Local unsigned preview only. Never search for developer credentials.
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(("CSC_", "APPLE_", "MAC_CSC_", "ELECTRON_NOTARIZE_")):
            env.pop(key)
    env["CSC_IDENTITY_AUTO_DISCOVERY"] = "false"
    subprocess.run([node, str(builder), "--mac", "zip", "--" + arch, "--publish", "never",
                    f"--config.directories.output={folder}", f"--config.mac.icon={output / 'desktop.icns'}"],
                   check=True, cwd=ROOT, env=env)
    resources = list(folder.glob("mac*/Agent Blackbox.app/Contents/Resources"))
    require(len(resources) == 1 and (resources[0] / "app.asar").is_file(), "Cannot locate the packaged Mac app.")
    exe = resources[0] / "runtime/bin/python3.13"
    require(os.access(exe, os.X_OK), "Interpreter must remain executable.")
    subprocess.run([sys.executable, "-ISB", str(ROOT / "acceptance/native_smoke.py"),
                    "--resources", str(resources[0]), "--scratch", str(tmp)], cwd=ROOT, check=True, timeout=245)
    name = f"Agent-Blackbox-{package['version']}-macOS-{arch}.zip"
    return local(folder / name, 650 * MiB)


def machine_arch():
    return {"amd64": "x64", "x86_64": "x64", "arm64": "arm64",
            "aarch64": "arm64"}.get(platform.machine().lower())


def create(target, arch, cache, access):
    require((target, arch) in ARCHIVES, "Supported targets are Linux and macOS on x64 and arm64.")
    if target == "darwin":
        require(sys.platform == "darwin" and arch == machine_arch(), "Mac packages must be made on the matching Mac.")
    files, package = checked_sources()
    check_licenses.inventory(ROOT)
    cache = cache.absolute()
    releases = ROOT / "release"
    for path in (cache, releases):
        require(path == path.resolve() and not str(path).startswith(("//", "\\\\")), "Use a local build directory.")
        path.mkdir(parents=True, exist_ok=True)
        require(path.is_dir() and path.resolve() == path, "Unexpected output folder.")
    label = "macOS" if target == "darwin" else "linux"
    kind = "zip" if target == "darwin" else "tar.gz"
    dest = releases / f"Agent-Blackbox-{package['version']}-{label}-{arch}.{kind}"
    require(not os.path.lexists(dest), "Keep existing packages. Use a fresh build directory.")
    runtime, attribution, electron = assets(cache, target, arch, access)
    with tempfile.TemporaryDirectory(dir=ROOT / "out", prefix=".native-") as scratch:
        tmp = Path(scratch)
        folder = tmp / PROGRAM
        res = folder / "resources"
        modules = python_tree(res / "runtime", runtime, target, arch)
        notices(res / "notices", res / "runtime", attribution)
        count = None
        if target == "linux":
            linux_tree(folder, electron, arch)
            app_tree(res, files, package)
            raw = tmp / dest.name
            count = linux_archive(folder, raw)
        else:
            raw = native_macos(res, package, arch, tmp)
        # Publish only an already complete archive and never overwrite an existing file.
        require(raw.name == dest.name and not os.path.lexists(dest), "Unexpected build output.")
        if os.name == "nt":
            raw.rename(dest)
        else:
            os.link(raw, dest)
    return dict(schema="agent-blackbox.platform-build.v1", result="PASS", platform=target,
                architecture=arch, version=package["version"], file=dest.name, sha256=pkg.digest(dest),
                python_sha256=pkg.digest(runtime), notices_sha256=pkg.digest(attribution),
                runtime_files=modules, archived_files=count, bytes=dest.stat().st_size,
                scope="Build and file integrity. No desktop, installation or user session result.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("linux", "darwin"), required=True)
    parser.add_argument("--arch", choices=("x64", "arm64"), default=machine_arch())
    parser.add_argument("--cache", type=Path, default=ROOT / ".cache/native")
    parser.add_argument("--fetch", action="store_true", help="download missing pinned dependencies on the build machine")
    options = parser.parse_args()
    print(json.dumps(create(options.target, options.arch, options.cache, options.fetch), indent=2))


if __name__ == "__main__":
    main()
