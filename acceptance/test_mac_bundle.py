"""Synthetic, offline ZIP fixtures only. No real Mac executables or installation.

    python -I -B -S acceptance/test_mac_bundle.py
"""
from __future__ import annotations

import contextlib
from hashlib import sha256
import io
import json
from pathlib import Path
import plistlib
import stat
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile
import zlib

if __package__:
    from . import check_mac_bundle as check
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import check_mac_bundle as check


NAME = "Agent Blackbox"
APP = NAME + ".app/Contents/"
RES = APP + "Resources/"
FW = APP + "Frameworks/"
ENGINE = FW + "Electron Framework.framework/"
RUNTIME = RES + "runtime/"
LIB = RUNTIME + "lib/python3.13/"
PYTHON = RUNTIME + "bin/python3.13"
PLIST = APP + "Info.plist"
MAIN = APP + "MacOS/" + NAME
ASAR = RES + "app.asar"
HELPER = FW + "Agent Blackbox Helper (GPU).app/Contents/"
HELPER_BIN = HELPER + "MacOS/Agent Blackbox Helper (GPU)"
HTML = "01-先看这里-使用说明书.html"
VERSION = "0.1.4"
DATA = stat.S_IFREG | 0o644
EXE = stat.S_IFREG | 0o755
LINK = stat.S_IFLNK | 0o777
EXTENSION_MARKERS = b"".join(("PyInit_" + n + "\0").encode() for n in sorted(check.EXTENSIONS))


def dependency(path, cmd=0xC):
    text = path.encode() + b"\0"
    base = 12 if cmd in (0x8000001C, 0xE) else 24
    size = (base + len(text) + 7) // 8 * 8
    return struct.pack("<3I", cmd, size, base).ljust(base, b"\0") + text.ljust(size - base, b"\0")


def electron_links(helper=False):
    return (dependency("@executable_path/../../.." if helper else "@executable_path/../Frameworks", 0x8000001C),
            dependency("@rpath/Electron Framework.framework/Electron Framework"))


def macho(cpu="arm64", kind=2, trailer=b"", links=()):
    """Small inert Mach-O header, segment description and non-code fixture bytes."""
    architecture = {"arm64": 0x100000C, "x64": 0x1000007}[cpu]
    extra = b"".join(links)
    end = 104 + (24 if kind == 2 else 0) + len(extra)
    body = b"offline fixture" + trailer
    head = struct.pack("<8I", 0xFEEDFACF, architecture, 0, kind, (2 if kind == 2 else 1) + len(links), end - 32, 0, 0)
    section = struct.pack("<II16sQQQQiiII", 25, 72, b"__TEXT", 0, 4096, 0, end + len(body), 5, 5, 0, 0)
    command = struct.pack("<IIQQ", 0x80000028, 24, end, 0) if kind == 2 else b""
    return head + section + command + extra + body


def metadata(name, identifier, **extra):
    return plistlib.dumps(dict(CFBundleExecutable=name, CFBundleName=name, CFBundleIdentifier=identifier,
                                CFBundlePackageType="APPL", CFBundleVersion=VERSION,
                                CFBundleShortVersionString=VERSION, **extra))


def app_files():
    return {
        "package.json": json.dumps(dict(name="agent-blackbox-desktop", productName=NAME,
                                        main="desktop/main.cjs", version=VERSION)).encode(),
        "desktop/main.cjs": b"// fixture", "desktop/preload.cjs": b"// fixture",
        "desktop/bridge.cjs": b"// fixture", "desktop/display.cjs": b"// fixture",
        "out/ui/index.html": (b'<link rel="stylesheet" href="./assets/client.css">'
                              b'<script type="module" src="./assets/client.js"></script>'),
        "out/ui/assets/client.css": b"body{}", "out/ui/assets/client.js": b"// fixture",
        "LICENSE": b"test license", "NOTICE": b"test notice",
    }


def asar(parts, corrupt=None):
    root, body = {"files": {}}, bytearray()
    for path, content in parts.items():
        *ancestors, key = path.split("/")
        parent = root["files"]
        for component in ancestors:
            parent = parent.setdefault(component, {"files": {}})["files"]
        value = sha256(content).hexdigest()
        parent[key] = {"offset": str(len(body)), "size": len(content),
                       "integrity": {"algorithm": "SHA256", "hash": value, "blockSize": 4194304,
                                     "blocks": [value]}}
        body.extend(content)
    if corrupt:
        corrupt(root["files"])
    raw = json.dumps(root, separators=(",", ":")).encode()
    padded = raw + b"\0" * (-len(raw) % 4)
    return struct.pack("<4I", 4, 8 + len(padded), 4 + len(padded), len(raw)) + padded + body


def packed_app(parts):
    raw = asar(parts)
    header_size, = struct.unpack_from("<I", raw, 12)
    fingerprint = sha256(raw[16:16 + header_size]).hexdigest()
    info = metadata(NAME, "local.agentblackbox.desktop", CFBundleIconFile="electron.icns",
                    ElectronAsarIntegrity={"Resources/app.asar": {"algorithm": "SHA256", "hash": fingerprint}})
    return {ASAR: (raw, DATA), PLIST: (info, DATA)}


def fixture(cpu="arm64", directory=False):
    png = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", 256, 256) + b"\0" * 16
    items = {
        PLIST: (metadata(NAME, "local.agentblackbox.desktop", CFBundleIconFile="electron.icns"), DATA),
        MAIN: (macho(cpu, links=electron_links()), EXE), PYTHON: (macho(cpu, trailer=EXTENSION_MARKERS), EXE),
        RUNTIME + "lib/libpython3.13.dylib": (macho(cpu, 6, EXTENSION_MARKERS), DATA),
        RES + "icon.png": (png, DATA),
        RES + "electron.icns": (b"icns" + struct.pack(">I4sI", len(png) + 16, b"ic08", len(png) + 8) + png, DATA),
        RES + "LICENSES.chromium.html": (b"fixture chromium license", DATA),
        RES + "LICENSE.electron.txt": (b"fixture electron license", DATA),
        HTML: (b"<!doctype html><html></html>", DATA),
        FW: (b"", stat.S_IFDIR | 0o755),
    }
    for name in ("Electron Framework", "Mantle", "ReactiveObjC", "Squirrel"):
        base = FW + name + ".framework/"
        items[base + "Versions/Current"] = (b"A", LINK)
        linked = () if name != "Electron Framework" else (
            dependency("@loader_path/Libraries", 0x8000001C), dependency("@loader_path/../../..", 0x8000001C),
            dependency("@rpath/libffmpeg.dylib"), dependency("@rpath/Squirrel.framework/Squirrel"),
            dependency("@rpath/Mantle.framework/Mantle"), dependency("@rpath/ReactiveObjC.framework/ReactiveObjC"))
        items[base + "Versions/A/" + name] = (macho(cpu, 6, links=linked), EXE)
        items[base + "Versions/A/Resources/Info.plist"] = (plistlib.dumps({}), DATA)
        for rel in [name, "Resources"] + (["Libraries", "Helpers"] if name == "Electron Framework" else []):
            items[base + rel] = (("Versions/Current/" + rel).encode(), LINK)
    items[ENGINE + "Versions/A/Resources/Info.plist"] = (
        plistlib.dumps(dict(CFBundlePackageType="FMWK", CFBundleExecutable="Electron Framework",
                            CFBundleVersion="45.8.2")), DATA)
    snapshot = "v8_context_snapshot." + ("arm64" if cpu == "arm64" else "x86_64") + ".bin"
    for rel in ("icudtl.dat", "resources.pak", snapshot):
        items[ENGINE + "Versions/A/Resources/" + rel] = (b"fixture", DATA)
    for item in ("libffmpeg.dylib", "libvk_swiftshader.dylib"):
        items[ENGINE + "Versions/A/Libraries/" + item] = (macho(cpu, 6), EXE)
    for item in ("app_shim_loader", "chrome_crashpad_handler"):
        items[ENGINE + "Versions/A/Helpers/" + item] = (macho(cpu), EXE)
    items[FW + "Squirrel.framework/Versions/A/Resources/ShipIt"] = (macho(cpu), EXE)
    for suffix in ("", "Renderer", "Plugin", "GPU"):
        name = NAME + " Helper" + (f" ({suffix})" if suffix else "")
        base = FW + name + ".app/Contents/"
        identifier = "local.agentblackbox.desktop.helper" + ("." + suffix if suffix else "")
        items[base + "Info.plist"] = (metadata(name, identifier), DATA)
        items[base + "MacOS/" + name] = (macho(cpu, links=electron_links(True)), EXE)
    for path in ("LICENSE.txt", "lib-dynload/README.txt", *(n + ".py" for n in check.PY_MODULES)):
        items[LIB + path] = (b"# fixture", DATA)
    for path in check.MODULES:
        items[RUNTIME + "blackbox/" + path + ".py"] = (b"# fixture", DATA)
    items[RUNTIME + "blackbox/__init__.py"] = (f'__version__ = "{VERSION}"\n'.encode(), DATA)
    labels = {k: "1.0.0" for k in ("react", "react-dom", "scheduler", "electron", "lucide-react", "vite", "rolldown")}
    labels.update(python="3.13.15", electron="45.8.2")
    items[RES + "notices/components.json"] = (json.dumps(labels).encode(), DATA)
    for lib in [*labels, "Agent-Blackbox", "NOTICE", "rolldown-third-party", "python-distribution/LICENSE.sqlite"]:
        items[RES + "notices/" + lib + ".txt"] = (b"fixture license", DATA)
    if directory:
        items.update({RES + "app/" + k: (v, DATA) for k, v in app_files().items()})
    else:
        items.update(packed_app(app_files()))
    return items


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.archive = Path(self.enterContext(tempfile.TemporaryDirectory())) / "fixture.zip"

    def write(self, entries, duplicate=False):
        with zipfile.ZipFile(self.archive, "w") as out:
            for name, (body, mode) in entries.items():
                item = zipfile.ZipInfo(name)
                item.create_system = 3
                item.external_attr = mode << 16
                out.writestr(item, body, compress_type=zipfile.ZIP_STORED if name == HTML else zipfile.ZIP_DEFLATED)
            if duplicate:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    out.writestr(MAIN, b"x")

    def rejected(self, updates=(), remove=(), *, directory=False):
        data = fixture(directory=directory)
        for name in remove:
            del data[name]
        data.update(updates)
        self.write(data)
        with self.assertRaises((check.Invalid, zipfile.BadZipFile, ValueError, plistlib.InvalidFileException)):
            check.verify(self.archive, "arm64")

    def test_two_architectures_and_layouts(self):
        for arch in ("arm64", "x64"):
            for directory in (True, False):
                with self.subTest(arch=arch, directory=directory):
                    entries = fixture(arch, directory)
                    if directory:
                        del entries[HTML]
                    self.write(entries)
                    report = check.verify(self.archive, arch)
                    self.assertEqual(report["result"], "PASS")
                    self.assertEqual(report["archive_sha256"], sha256(self.archive.read_bytes()).hexdigest())
                    self.assertEqual(report["entry_kind"], "directory" if directory else "asar")
                    self.assertEqual((report["helpers"], report["symlinks"], report["manual"]), (4, 14, not directory))
                    self.assertEqual(len(list(self.archive.parent.iterdir())), 1)

    def test_wrong_architecture_or_non_executable(self):
        for name in (MAIN, PYTHON, HELPER_BIN, ENGINE + "Versions/A/Electron Framework"):
            with self.subTest(name=name):
                self.rejected({name: (fixture("x64")[name][0], EXE)})
                self.rejected({name: (fixture()[name][0], DATA)})
        self.rejected({RUNTIME + "lib/libpython3.13.dylib": (macho("x64", 6), DATA)})
        self.rejected({LIB + "lib-dynload/example.so": (macho("x64", 8), DATA)})
        for bad in (macho()[:8], macho()[:48], macho(kind=6), b"\0" * 168):
            self.rejected({MAIN: (bad, EXE)})

    def test_broken_commands(self):
        for offset, value in ((20, 1), (36, 0), (80, 9999), (92, 1), (112, 0)):
            damaged = bytearray(macho(links=electron_links()))
            struct.pack_into("<I", damaged, offset, value)
            self.rejected({MAIN: (damaged, EXE)})

    def test_loader_constraints(self):
        good = electron_links() + (dependency("/usr/lib/libSystem.B.dylib"), dependency("/usr/lib/dyld", 0xE))
        body = macho(links=good)
        check.check_macho(body, len(body), "arm64", (2,), MAIN)
        for extra, reason in (
            (dependency("/opt/homebrew/lib/libx.dylib"), "external_library"),
            (dependency("/usr/lib/../../local/x"), "external_library"),
            (dependency("@rpath/../../libfoo.dylib"), "external_library"),
            (dependency("@executable_path/../../../../..", 0x8000001C), "unexpected_rpath"),
            (dependency("/tmp/other", 0xE), "unexpected_loader"),
            (struct.pack("<II", 0x27, 8), "loader_environment"),
            (struct.pack("<IIII", 0x1D, 16, 8000, 1), "signature_extent"),
            (struct.pack("<6I", 0x32, 24, 2, 0xD0000, 0, 0), "macos_target"),
        ):
            raw = macho(links=good + (extra,))
            with self.subTest(reason=reason), self.assertRaisesRegex(check.Invalid, reason):
                check.check_macho(raw, len(raw), "arm64", (2,), MAIN)
        self.rejected({MAIN: (macho(), EXE)})
        self.rejected({PYTHON: (macho(trailer=EXTENSION_MARKERS, links=(dependency("/tmp/other"),)), EXE)})

    def test_unsafe_names_and_links(self):
        for path in ("../outside", "/absolute", RES + "C:/unsafe", RES + "a/../b",
                     RES + "a//b", RES + "./foo", RES + "private.", RES + "App.Asar",
                     RES + "runtime/BlaCkBox/other.py", ASAR + "/child", ENGINE + "Resources/child"):
            with self.subTest(path=path):
                self.rejected({path: (b"x", DATA)})
        # ZipInfo converts backslashes to slashes before writing on Windows.
        # Alter both names on disk, leaving payloads and ZIP offsets untouched.
        marker = (RES + "bad/name").encode()
        self.write({**fixture(), marker.decode(): (b"x", DATA)})
        raw = self.archive.read_bytes()
        self.assertEqual(raw.count(marker), 2)
        for split in (b"\\", b"\0"):
            self.archive.write_bytes(raw.replace(marker, marker[:-5] + split + b"name"))
            with self.assertRaises(check.Invalid):
                check.verify(self.archive, "arm64")
        self.rejected({RES + "e\u0301/test": (b"1", DATA), RES + "é/other": (b"2", DATA)})
        self.rejected({RES + "device": (b"", stat.S_IFIFO | 0o644)})
        self.rejected({RES + "redirect": (b"../MacOS", LINK)})
        self.rejected({RES + "icon.png": (fixture()[RES + "icon.png"][0], stat.S_IFREG | 0o200)})
        self.rejected({MAIN: (macho(), EXE | stat.S_ISUID)})
        for link in (b"../../../outside", b"/System", b"Current", b"missing", b"A\0"):
            self.rejected({ENGINE + "Versions/Current": (link, LINK)})
        self.rejected({ENGINE + "Versions/Current": (b"A", DATA)})
        self.write(fixture(), duplicate=True)
        with self.assertRaises(check.Invalid):
            check.verify(self.archive, "arm64")

    def test_private_material_and_default_app(self):
        for rel in ("UserData/state", "users/example/test", "Library/History", "cookies", "Login Data", ".env",
                    "keys/example.p8", "log/session.jsonl", ".claude/notes", ".git/HEAD", "vault.sqlite3",
                    "default_app.asar", "app.asar.unpacked/x", "app/package.json", "Extra.app/Contents/Info.plist",
                    "runtime/lib/python3.13/sitecustomize.py", "runtime/lib/python3.13/site-packages/test.py"):
            with self.subTest(rel=rel):
                self.rejected({RES + rel: (b"example", DATA)})

    def test_core_missing(self):
        for name in (PLIST, MAIN, HELPER_BIN, HELPER + "Info.plist", PYTHON, RES + "icon.png",
                     RUNTIME + "blackbox/__main__.py", RUNTIME + "blackbox/adapters/_reader.py",
                     LIB + "sqlite3/__init__.py", LIB + "lib-dynload/README.txt", ASAR,
                     LIB + "pathlib/_local.py", LIB + "encodings/utf_8.py", LIB + "concurrent/futures/thread.py",
                     RES + "notices/electron.txt", RES + "LICENSES.chromium.html",
                     ENGINE + "Versions/A/Resources/resources.pak"):
            with self.subTest(name=name):
                self.rejected(remove=[name])
        self.rejected({RUNTIME + "lib/libpython3.13.dylib": (macho(kind=6), DATA)})
        self.rejected({PYTHON: (macho(trailer=EXTENSION_MARKERS.replace(b"PyInit__sqlite3", b"PyInit__sqlite4")), EXE)})

    def test_metadata_and_renderer(self):
        for name, key in ((PLIST, "CFBundleIdentifier"), (PLIST, "CFBundleExecutable"), (PLIST, "CFBundleVersion"),
                          (HELPER + "Info.plist", "CFBundleExecutable"), (HELPER + "Info.plist", "CFBundleIdentifier")):
            obj = plistlib.loads(fixture()[name][0])
            obj[key] = "wrong"
            self.rejected({name: (plistlib.dumps(obj, fmt=plistlib.FMT_BINARY), DATA)})
        self.rejected({RUNTIME + "blackbox/__init__.py": (b'__version__ = "1.2.3"', DATA)})
        self.rejected({RES + "electron.icns": (b"icns", DATA)})
        self.rejected({RES + "icon.png": (b"\x89PNG\r\n\x1a\n", DATA)})
        for key, value in (("LSEnvironment", {"DYLD_LIBRARY_PATH": "/development"}), ("ElectronAsarIntegrity", {})):
            obj = plistlib.loads(fixture()[PLIST][0])
            obj[key] = value
            self.rejected({PLIST: (plistlib.dumps(obj), DATA)})
        for key, value in (("main", "other.js"), ("version", "0.0.0")):
            parts = app_files()
            obj = json.loads(parts["package.json"])
            obj[key] = value
            parts["package.json"] = json.dumps(obj).encode()
            self.rejected(packed_app(parts))
        self.rejected({RES + "app/package.json": (b'{"main":"a","main":"b"}', DATA)}, directory=True)
        self.rejected(remove=[RES + "app/out/ui/assets/client.js"], directory=True)
        self.rejected({RES + "app/out/ui/index.html": (b'<script src="https://invalid"></script>', DATA)},
                      directory=True)

    def test_corrupt_asar(self):
        for invalid in (b"truncated", asar(app_files()) + b"x",
                        asar({**app_files(), "../private": b"unexpected"}),
                        asar({**app_files(), "UserData/notes": b"unexpected"}),
                        asar(app_files(), lambda d: d["NOTICE"].update(offset="0")),
                        asar(app_files(), lambda d: d["NOTICE"].update(link="LICENSE")),
                        asar(app_files(), lambda d: d["NOTICE"].update(size=True)),
                        asar(app_files(), lambda d: d["NOTICE"].pop("integrity"))):
            self.rejected({ASAR: (invalid, DATA)})
        damaged = bytearray(asar(app_files()))
        damaged[-1] ^= 1
        self.rejected({ASAR: (damaged, DATA)})

    def test_truncated_or_extra_compressed_data(self):
        source = b"x" * (2 * 1024 * 1024)
        encoder = zlib.compressobj(wbits=-15)
        packed = encoder.compress(source) + encoder.flush()
        item = zipfile.ZipInfo("fixture")
        item.compress_type = zipfile.ZIP_DEFLATED
        item.file_size, item.CRC = len(source), zlib.crc32(source)
        item.compress_size = len(packed)
        self.assertEqual(b"".join(check.chunks(io.BytesIO(packed), item, 0)), source)
        for data in (packed[:-1], packed + b"\0", packed + packed, b"\xff"):
            item.compress_size = len(data)
            with self.assertRaises(check.Invalid):
                list(check.chunks(io.BytesIO(data), item, 0))
        item.compress_size = len(packed)
        item.file_size, item.CRC = 1, zlib.crc32(b"x")
        with self.assertRaisesRegex(check.Invalid, "member_size"):
            list(check.chunks(io.BytesIO(packed), item, 0))

    def test_undeclared_payload_after_valid_prefix(self):
        self.write(fixture())
        with zipfile.ZipFile(self.archive) as checked:
            original = checked.getinfo(HTML)
            prefix = checked.read(HTML)[:-1]
        blob = bytearray(self.archive.read_bytes())
        center = blob.rindex(HTML.encode("utf-8")) - 46
        self.assertEqual(blob[center:center + 4], b"PK\x01\x02")
        # Advertise a valid prefix and its CRC in both headers, while the
        # physical stored payload still contains one undeclared trailing byte.
        for offset in (original.header_offset + 14, center + 16):
            struct.pack_into("<III", blob, offset, zlib.crc32(prefix), original.compress_size, len(prefix))
        self.archive.write_bytes(blob)
        with self.assertRaisesRegex(check.Invalid, "member_size"):
            check.verify(self.archive, "arm64")

    def test_zip_header_bounds_crc_and_cli_redaction(self):
        self.write(fixture())
        good = self.archive.read_bytes()
        with patch.object(check, "MAX_ARCHIVE", 16), self.assertRaises(check.Invalid):
            check.verify(self.archive, "arm64")
        with patch.object(check, "MAX_ENTRIES", 2), self.assertRaises(check.Invalid):
            check.verify(self.archive, "arm64")
        for bad in (good[:-1], good + b"extra", b"prefix" + good, good.replace(b"doctype", b"deadbee", 1)):
            self.archive.write_bytes(bad)
            with self.assertRaises((check.Invalid, zipfile.BadZipFile)):
                check.verify(self.archive, "arm64")
        out = io.StringIO()
        with patch.object(sys, "argv", ["check", "--archive", str(self.archive), "--arch", "arm64"]), \
                contextlib.redirect_stdout(out):
            self.assertEqual(check.main(), 1)
        self.assertEqual(json.loads(out.getvalue())["result"], "FAIL")
        self.assertNotIn(self.archive.name, out.getvalue())


if __name__ == "__main__":
    unittest.main()
