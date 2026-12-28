"""Offline structure check for the architecture-specific Agent Blackbox Mac ZIP.

    python -I -B -S acceptance/check_mac_bundle.py --archive FILE --arch arm64

Never extracts, imports or launches archive contents. This verifies packaging
constraints, not publisher identity, Apple signing/notarization, or execution.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import plistlib
import posixpath
import re
import stat
import struct
import sys
import unicodedata
import zipfile
import zlib


MIB = 1024 ** 2
MAX_ARCHIVE = 750 * MIB
MAX_ENTRIES = 16000
PRODUCT = "Agent Blackbox"
IDENTIFIER = "local.agentblackbox.desktop"
APP = PRODUCT + ".app"
CONTENTS = APP + "/Contents/"
RES = CONTENTS + "Resources/"
FW = CONTENTS + "Frameworks/"
RUNTIME = RES + "runtime/"
STDLIB = RUNTIME + "lib/python3.13/"
MAIN = CONTENTS + "MacOS/" + PRODUCT
PYTHON = RUNTIME + "bin/python3.13"
LIBPY = RUNTIME + "lib/libpython3.13.dylib"
MANUAL = "01-先看这里-使用说明书.html"
ARCHS = {"arm64": 0x0100000C, "x64": 0x01000007}
SNAPSHOT_ARCH = {"arm64": "arm64", "x64": "x86_64"}
HELPERS = ("", "GPU", "Plugin", "Renderer")
FRAMEWORKS = ("Electron Framework", "Mantle", "ReactiveObjC", "Squirrel")
ELECTRON = FW + "Electron Framework.framework/Versions/A/"
NOTICES = {"react", "react-dom", "scheduler", "lucide-react", "electron", "vite", "rolldown", "python"}
MODULES = ("__init__ __main__ connections continuity continuity_contract continuity_render "
           "jobs_activity jobs_evidence jobs_plan jobs_process jobs_windows jobs_workspace messages "
           "observer portable privacy projects scheduler service storage vault vault_git vault_io vault_paths "
           "adapters/__init__ adapters/_antigravity adapters/_claude adapters/_codex adapters/_events "
           "adapters/_gemini adapters/_launch adapters/_reader").split()
# Startup, service imports and selected dependencies in the bundled CPython 3.13.
# This is a packaging gate; it cannot replace actual imports on the target OS.
PY_MODULES = (
    "__future__ argparse base64 codecs collections/__init__ _collections_abc concurrent/__init__ "
    "concurrent/futures/__init__ concurrent/futures/_base concurrent/futures/thread contextlib copy "
    "ctypes/__init__ ctypes/_endian ctypes/util ctypes/macholib/dyld dataclasses datetime difflib "
    "email/__init__ email/parser email/message email/errors email/feedparser encodings/__init__ encodings/aliases "
    "encodings/utf_8 fnmatch functools hashlib html/__init__ http/__init__ http/client importlib/__init__ "
    "importlib/machinery importlib/util importlib/_bootstrap importlib/_bootstrap_external "
    "io ipaddress json/__init__ json/decoder json/encoder json/scanner locale "
    "os pathlib/__init__ pathlib/_abc pathlib/_local posixpath queue random re/__init__ re/_compiler re/_parser "
    "runpy selectors shutil signal socket sqlite3/__init__ sqlite3/dbapi2 ssl stat struct subprocess "
    "tempfile threading typing urllib/parse urllib/request urllib/error urllib/response uuid weakref"
).split()
EXTENSIONS = frozenset((
    "_ctypes _hashlib _posixsubprocess _socket _sqlite3 _ssl _struct _thread binascii fcntl "
    "errno math posix select time unicodedata zlib"
).split())
FRAMEWORK_PLIST = ELECTRON + "Resources/Info.plist"
PRIVATE = {
    ".git", ".svn", ".hg", ".ssh", ".aws", ".azure", ".config", ".codex", ".claude", ".gemini",
    ".antigravity", ".agent-blackbox", ".ds_store", "__macosx", "node_modules", "__pycache__",
    "userdata", "user data", "users", "appdata", "library", "profiles", "cookies", "login data",
    "local storage", "session storage", "indexeddb", "sessions", "credentials", "logs", "crashdumps",
    "auth.json", "credentials.json", "token.json", "tokens.json", "id_rsa", "id_ed25519",
    "site-packages", "usercustomize.py", "sitecustomize.py",
}
SCOPE = "Offline archive structure only. No signature, notarization, installation or execution check."


class Invalid(ValueError):
    """Only fixed, path-free diagnostics may cross the CLI boundary."""


def require(condition, code):
    if not condition:
        raise Invalid(code)


class Unique(dict):
    def __setitem__(self, key, value):
        require(key not in self, "duplicate_metadata_key")
        super().__setitem__(key, value)


def read_json(raw):
    def unique(pairs):
        result = Unique()
        for key, value in pairs:
            result[key] = value
        return result

    value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    require(isinstance(value, dict), "invalid_json")
    return value


def components(name):
    parts = name.split("/")
    require(len(name) <= 768 and len(parts) <= 32 and not any(c in name for c in "\\:\0")
            and not any(unicodedata.category(c).startswith("C") for c in name), "unsafe_path")
    for part in parts:
        require(part not in ("", ".", "..") and part.rstrip(" .") == part
                and len(part.encode("utf-8")) <= 255, "unsafe_path")
        lower = unicodedata.normalize("NFD", part).casefold()
        require(lower not in PRIVATE and not lower.startswith((".env", "._"))
                and not lower.endswith((".sqlite", ".sqlite3", ".sqlite-wal", ".sqlite3-wal", ".db", ".log",
                                        ".key", ".p12", ".p8", ".pem", ".pyc", ".jsonl")), "private_entry")
    return parts


def framework_layout():
    """Pin the relative links of the supported Electron distribution.

    Every link resolves to a checked, non-link destination beneath Versions/A.
    Reject extra links, absolute links, redirected parents and indirect cycles.
    """
    links, native = {}, {MAIN: 2, PYTHON: 2, LIBPY: 6}
    for name in FRAMEWORKS:
        base = FW + name + ".framework/"
        native[base + "Versions/A/" + name] = 6
        links[base + "Versions/Current"] = "A"
        children = [name, "Resources"]
        if name == "Electron Framework":
            children += ["Libraries", "Helpers"]
        for item in children:
            links[base + item] = "Versions/Current/" + item
    native[ELECTRON + "Helpers/chrome_crashpad_handler"] = 2
    native[ELECTRON + "Helpers/app_shim_loader"] = 2
    native[ELECTRON + "Libraries/libffmpeg.dylib"] = 6
    native[ELECTRON + "Libraries/libvk_swiftshader.dylib"] = 6
    native[FW + "Squirrel.framework/Versions/A/Resources/ShipIt"] = 2
    helpers = {}
    for suffix in HELPERS:
        name = PRODUCT + " Helper" + (f" ({suffix})" if suffix else "")
        base = FW + name + ".app/Contents/"
        native[base + "MacOS/" + name] = 2
        helpers[base + "Info.plist"] = (name, IDENTIFIER + ".helper" + ("." + suffix if suffix else ""))
    return links, native, helpers


LINKS, NATIVE, HELPER_INFO = framework_layout()
APP_DIRS = {APP} | {p.removesuffix("/Contents/Info.plist") for p in HELPER_INFO}
BRIDGE = "@rpath/Electron Framework.framework/Electron Framework"
HELPER_BINARIES = {p.removesuffix("Info.plist") + "MacOS/" + n for p, (n, _) in HELPER_INFO.items()}
# Relative lookup roots used by the pinned Electron and standalone Python builds.
# In particular, arbitrary @loader_path/../../... must not leave the application.
RPATHS = {
    MAIN: {"@executable_path/../Frameworks"},
    PYTHON: {"@executable_path/../lib"},
    ELECTRON + "Electron Framework": {"@loader_path/Libraries", "@loader_path/../../.."},
    FW + "Squirrel.framework/Versions/A/Resources/ShipIt": {
        "@executable_path/../..", "@executable_path/../../../.."},
    **{path: {"@executable_path/../../.."} for path in HELPER_BINARIES},
}
EMBEDDED = {"@rpath/" + name + ".framework/" + name for name in FRAMEWORKS} | {
    "@rpath/libffmpeg.dylib", "@loader_path/libffmpeg.dylib", "@rpath/libvk_swiftshader.dylib",
    "@rpath/libpython3.13.dylib",
}
DYLIB = {0xC, 0xD, 0x80000018, 0x8000001F, 0x20, 0x80000023}
RPATH = 0x8000001C


def linked_path(data, command, name):
    minimum = 24 if command in DYLIB else 12
    require(len(data) > minimum, "truncated_dependency")
    offset, = struct.unpack_from("<I", data, 8)
    require(minimum <= offset < len(data), "dependency_offset")
    value, separator, padding = data[offset:].partition(b"\0")
    require(value and separator and not any(padding), "dependency_string")
    path = value.decode("ascii")
    if command == RPATH:
        require(path in RPATHS.get(name, ()), "unexpected_rpath")
    elif command == 0xE:
        require(path == "/usr/lib/dyld", "unexpected_loader")
    else:
        require(path in EMBEDDED or (path.startswith(("/usr/lib/", "/System/Library/"))
                                     and posixpath.normpath(path) == path), "external_library")
    return path


def check_macho(header, length, arch, kinds, name=None):
    """Require a thin 64-bit image with bounded commands and executable text."""
    require(len(header) >= 32 and header[:4] == b"\xcf\xfa\xed\xfe", "invalid_mach_o")
    cpu, _, kind, count, span = struct.unpack_from("<5I", header, 4)
    require(cpu == ARCHS[arch], "wrong_architecture")
    require(kind in kinds and 0 < count <= 4096 and 32 + span <= len(header), "invalid_mach_o_header")
    start, end = 32, 32 + span
    text, main = None, None
    loads, roots = set(), set()
    signature = False
    for _ in range(count):
        require(start + 8 <= end, "short_load_command")
        command, size = struct.unpack_from("<II", header, start)
        require(size >= 8 and size % 8 == 0 and start + size <= end, "bad_load_command")
        if command == 0x19:  # LC_SEGMENT_64
            require(size >= 72, "short_segment")
            offset, used, _, protection, sections = struct.unpack_from("<QQIII", header, start + 40)
            require(offset + used <= length and size == 72 + 80 * sections, "bad_segment")
            if header[start + 8:start + 24].rstrip(b"\0") == b"__TEXT":
                require(text is None and protection & 4 and used > 0, "bad_text_segment")
                text = offset, offset + used
        elif command == 0x80000028:  # LC_MAIN
            require(size == 24 and main is None, "bad_entry_point")
            main, = struct.unpack_from("<Q", header, start + 8)
        elif command in DYLIB or command in (0xE, RPATH):
            path = linked_path(header[start:start + size], command, name)
            if command == RPATH:
                roots.add(path)
            elif command == 0xC:  # LC_LOAD_DYLIB, not a weak reference or the library's own ID
                loads.add(path)
        elif command == 0x27:  # LC_DYLD_ENVIRONMENT
            raise Invalid("loader_environment")
        elif command == 0x1D:  # LC_CODE_SIGNATURE extent only, never signature authentication
            require(size == 16 and not signature, "signature_command")
            where, used = struct.unpack_from("<II", header, start + 8)
            require(where >= end and used >= 12 and where + used <= length, "signature_extent")
            signature = True
        elif command == 0x32:  # LC_BUILD_VERSION
            require(size >= 24, "build_version")
            platform, minimum, _, tools = struct.unpack_from("<4I", header, start + 8)
            require(platform == 1 and minimum <= 0xD0000 and size == 24 + tools * 8, "macos_target")
        start += size
    require(start == end and text is not None, "missing_text_segment")
    if kind == 2:
        require(main is not None and max(end, text[0]) <= main < text[1], "bad_entry_point")
    if name == MAIN or name in HELPER_BINARIES:
        require(roots == RPATHS[name] and BRIDGE in loads, "missing_electron_binding")
    if name == ELECTRON + "Electron Framework":
        require(roots == RPATHS[name] and {"@rpath/libffmpeg.dylib", "@rpath/Squirrel.framework/Squirrel",
                "@rpath/Mantle.framework/Mantle", "@rpath/ReactiveObjC.framework/ReactiveObjC"} <= loads,
                "missing_framework_dependencies")


def extra_fields(extra):
    while extra:
        require(len(extra) >= 4, "truncated_extra_field")
        field, size = struct.unpack_from("<HH", extra)
        # Unicode path aliases, Unix alternate link payloads and Zip64 records
        # are outside this small distribution's contract.
        require(size + 4 <= len(extra) and field in (0x5455, 0x7875, 0x7855, 0x000A, 0xFFFF),
                "unsupported_extra_field")
        extra = extra[4 + size:]


def zip_inventory(stream, size):
    """Bound metadata before the ZIP reader allocates one object per entry."""
    require(22 <= size <= MAX_ARCHIVE, "archive_size")
    stream.seek(-22, os.SEEK_END)
    magic, disk, start, here, count, extent, offset, comment = struct.unpack("<4s4H2IH", stream.read(22))
    require(magic == b"PK\x05\x06" and disk == start == comment == 0 and here == count
            and 0 < count <= MAX_ENTRIES and 46 * count <= extent <= 12 * MIB
            and offset + extent == size - 22, "zip_directory")
    stream.seek(size - 42)
    require(stream.read(4) != b"PK\x06\x07", "unsupported_zip64")
    stream.seek(offset)
    for _ in range(count):
        record = stream.read(46)
        require(len(record) == 46 and record[:4] == b"PK\x01\x02", "zip_directory")
        name, extra, note, volume = struct.unpack_from("<HHHH", record, 28)
        require(0 < name <= 2048 and extra <= 4096 and not note and not volume, "zip_metadata")
        stream.seek(name + extra, os.SEEK_CUR)
    require(stream.tell() == size - 22, "zip_directory")
    return count, offset


def check_local(stream, item, next_start):
    stream.seek(item.header_offset)
    raw = stream.read(30)
    require(len(raw) == 30 and raw[:4] == b"PK\x03\x04", "zip_local_header")
    flags, codec = struct.unpack_from("<HH", raw, 6)
    crc, packed, full, name, extra = struct.unpack_from("<IIIHH", raw, 14)
    require((flags, codec) == (item.flag_bits, item.compress_type) and extra <= 4096
            and stream.read(name) == item.filename.encode("utf-8"), "zip_local_header")
    extra_fields(stream.read(extra))
    data_start = stream.tell()
    descriptor = next_start - data_start - item.compress_size
    values = item.CRC, item.compress_size, item.file_size
    if flags & 8:
        require(descriptor in (12, 16) and (crc, packed, full) in ((0, 0, 0), values), "zip_descriptor")
        stream.seek(next_start - descriptor)
        if descriptor == 16:
            require(stream.read(4) == b"PK\x07\x08", "zip_descriptor")
        require(struct.unpack("<III", stream.read(12)) == values, "zip_descriptor")
    else:
        require(descriptor == 0 and (crc, packed, full) == values, "zip_member_extent")
    return data_start


def chunks(stream, item, start):
    """Check the complete stream, including bytes past an understated ZIP size.

    ZipExtFile stops at the listed uncompressed length. Test the compressor's
    end marker as well, with a bounded output buffer and no file extraction.
    """
    stream.seek(start)
    remaining = item.compress_size
    decoder = zlib.decompressobj(-15) if item.compress_type == zipfile.ZIP_DEFLATED else None
    total = crc = 0
    while remaining:
        data = stream.read(min(MIB, remaining))
        require(data, "truncated_member")
        remaining -= len(data)
        while data:
            if decoder is None:
                out, data = data, b""
            else:
                try:
                    out = decoder.decompress(data, MIB)
                except zlib.error:
                    raise Invalid("compressed_member") from None
                tail = decoder.unconsumed_tail
                require(not decoder.unused_data and (out or len(tail) < len(data)), "compressed_extent")
                data = tail
            total += len(out)
            require(total <= item.file_size, "member_size")
            crc = zlib.crc32(out, crc)
            if out:
                yield out
    require((decoder is None or decoder.eof) and total == item.file_size and crc == item.CRC, "member_integrity")


def inventory(stream, archive, count, offset):
    ordered = sorted(archive.infolist(), key=lambda i: i.header_offset)
    require(len(ordered) == count and ordered[0].header_offset == 0, "zip_directory")
    entries, folders, aliases, links, regular, starts = set(), set(), {}, {}, {}, {}
    total = 0
    for pos, item in enumerate(ordered):
        require(item.orig_filename == item.filename and not item.flag_bits & ~0x80E
                and item.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "unsupported_member")
        extra_fields(item.extra)
        starts[item] = check_local(stream, item, ordered[pos + 1].header_offset if pos + 1 < count else offset)
        name = item.filename.removesuffix("/")
        parts = components(name)
        require(name not in entries, "duplicate_entry")
        entries.add(name)
        require(name in {APP, CONTENTS[:-1], MANUAL} or name.startswith(CONTENTS), "unexpected_root")
        require("default_app.asar" not in name.casefold() and not name.casefold().startswith((RES + "app.asar.").casefold()),
                "unexpected_default_app")
        mode = item.external_attr >> 16
        kind = stat.S_IFMT(mode)
        require(not mode & 0o7000 and not item.external_attr & 0x400
                and kind in (0, stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK), "special_member")
        require(not mode or mode & 0o400, "unreadable_member")
        require((kind == 0 or item.is_dir() == (kind == stat.S_IFDIR))
                and not (item.external_attr & 16 and not item.is_dir()), "directory_mode")
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            folded = unicodedata.normalize("NFD", prefix).casefold()
            require(not folded.endswith(".app") or prefix in APP_DIRS, "unexpected_application")
            require(aliases.setdefault(folded, prefix) == prefix, "ambiguous_name")
            if i < len(parts) or item.is_dir():
                require(prefix not in links and prefix not in regular, "redirected_parent")
                folders.add(prefix)
        total += item.file_size
        require(item.file_size <= 512 * MIB and total <= 1024 * MIB, "expanded_size")
        if item.is_dir():
            require(not item.file_size and name != MANUAL and (not mode or mode & 0o100)
                    and item.compress_size <= 64 and not any(chunks(stream, item, starts[item])), "invalid_directory")
            continue
        require(name not in folders, "redirected_parent")
        if kind == stat.S_IFLNK:
            require(name in LINKS and item.create_system == 3 and 0 < item.file_size < 256, "unsafe_symlink")
            links[name] = item
        else:
            require(name not in LINKS, "missing_symlink")
            regular[name] = item
    require(links.keys() == LINKS.keys(), "incomplete_framework_links")
    for name, item in links.items():
        target = LINKS[name]
        require(b"".join(chunks(stream, item, starts[item])) == target.encode("ascii"), "wrong_link_target")
        direct = name.rsplit("/", 1)[0] + "/" + target.replace("Versions/Current/", "Versions/A/")
        require(direct in folders or direct in regular, "dangling_symlink")
    return regular, total, starts


def asar_content(body):
    """Parse the two Chromium Pickles. No external unpacker or script evaluation."""
    require(16 < len(body) <= 32 * MIB, "asar_size")
    marker, block, payload, length = struct.unpack_from("<4I", body)
    start = block + 8
    require(marker == 4 and block == payload + 4 and not block % 4 and 0 <= payload - length - 4 <= 3
            and length < MIB and start <= len(body) and not any(body[16 + length:start]), "asar_header")
    header = body[16:16 + length]
    entries, spans = {}, []

    def walk(tree, prefix=""):
        require(isinstance(tree, dict) and set(tree) == {"files"} and isinstance(tree["files"], dict)
                and tree["files"] and prefix.count("/") <= 5, "asar_directory")
        keys = set()
        for key, item in tree["files"].items():
            require(re.fullmatch(r"[\w-][\w.-]*", key) and key.casefold() not in keys
                    and isinstance(item, dict), "asar_path")
            keys.add(key.casefold())
            name = prefix + key
            components(name)
            if "files" in item:
                walk(item, name + "/")
                continue
            require(set(item) <= {"offset", "size", "integrity", "executable"}
                    and type(item.get("size")) is int and item["size"] > 0
                    and type(item.get("executable", False)) is bool
                    and isinstance(item.get("offset"), str)
                    and re.fullmatch("0|[1-9][0-9]{0,8}", item["offset"]), "asar_file")
            base = start + int(item["offset"])
            stop = base + item["size"]
            # Reject overlapping offsets before making any copies of payload bytes.
            require(stop <= len(body) and len(spans) < 128, "asar_extent")
            spans.append((base, stop, name, item))

    walk(read_json(header))
    for base, stop, name, item in sorted(spans):
        require(base == start, "asar_extent")
        data = body[base:stop]
        record = item.get("integrity")
        size = record.get("blockSize") if isinstance(record, dict) else None
        require(type(size) is int and 1024 <= size <= 32 * MIB, "asar_integrity")
        require(record == {
            "algorithm": "SHA256", "hash": sha256(data).hexdigest(), "blockSize": size,
            "blocks": [sha256(data[n:n + size]).hexdigest() for n in range(0, len(data), size)],
        }, "asar_integrity")
        start = stop
        entries[name] = data
    require(start == len(body), "asar_extent")
    return entries, sha256(header).hexdigest()


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = set()

    def handle_starttag(self, tag, attrs):
        if tag not in ("script", "link", "base"):
            return
        require(tag != "base", "renderer_base")
        fields = dict(attrs)
        require(len(fields) == len(attrs), "ambiguous_html")
        ref = fields.get("src" if tag == "script" else "href")
        require(ref and re.fullmatch(r"(?:\./)?assets/[\w-]+\.(?:js|css)", ref), "renderer_reference")
        if tag == "script":
            require(ref.endswith(".js"), "renderer_script")
        self.refs.add((tag, "out/ui/" + ref.removeprefix("./")))


def app_entry(saved, info):
    names = {name[len(RES + "app/"):]: data for name, data in saved.items() if name.startswith(RES + "app/")}
    packed = saved.get(RES + "app.asar")
    require(bool(names) != (packed is not None), "ambiguous_app_entry")
    if packed is not None:
        names, header_hash = asar_content(packed)
        require(info.get("ElectronAsarIntegrity") == {
            "Resources/app.asar": {"algorithm": "SHA256", "hash": header_hash},
        }, "plist_asar_integrity")
    else:
        require("ElectronAsarIntegrity" not in info, "unexpected_asar_integrity")
    required = {"package.json", "desktop/main.cjs", "desktop/preload.cjs", "desktop/bridge.cjs",
                "desktop/display.cjs", "out/ui/index.html"}
    require(required <= names.keys() and all(names[k].strip() for k in required), "missing_app_entry")
    require(all(n in required | {"LICENSE", "NOTICE"} or re.fullmatch(r"out/ui/assets/[\w-]+\.(?:js|css)", n)
                for n in names), "unexpected_app_member")
    package = read_json(names["package.json"])
    require(package.get("name") == "agent-blackbox-desktop" and package.get("productName") == PRODUCT
            and package.get("main") == "desktop/main.cjs"
            and package.get("version") == info["CFBundleShortVersionString"], "wrong_app_metadata")
    page = Assets()
    page.feed(names["out/ui/index.html"].decode("utf-8"))
    page.close()
    require(any(tag == "script" for tag, _ in page.refs)
            and any(name.endswith(".css") for _, name in page.refs)
            and all(names.get(name, b"").strip() for _, name in page.refs), "renderer_assets")
    return "asar" if packed is not None else "directory"


def plist(raw):
    doc = plistlib.loads(raw, dict_type=Unique)
    require(isinstance(doc, dict), "invalid_plist")
    return doc


def app_plist(saved, files):
    info = plist(saved[CONTENTS + "Info.plist"])
    version = info.get("CFBundleShortVersionString")
    require(info.get("CFBundleExecutable") == info.get("CFBundleName") == PRODUCT
            and info.get("CFBundleIdentifier") == IDENTIFIER
            and info.get("CFBundlePackageType") == "APPL" and isinstance(version, str)
            and re.fullmatch(r"\d+\.\d+\.\d+(?:-[\w.-]+)?", version)
            and info.get("CFBundleVersion") == version, "main_plist")
    require(info.get("CFBundleDisplayName", PRODUCT) == PRODUCT
            and info.get("LSMinimumSystemVersion", "13.0") == "13.0", "product_metadata")
    require(info.get("LSEnvironment", {}) in ({}, {"MallocNanoZone": "0"}), "startup_environment")
    icon = info.get("CFBundleIconFile")
    if icon is not None:
        require(isinstance(icon, str) and re.fullmatch(r"[\w .-]+", icon), "invalid_plist_icon")
        icon_path = RES + icon.removesuffix(".icns") + ".icns"
        require(icon_path in files and files[icon_path].file_size, "missing_plist_icon")
    for path, (executable, bundle) in HELPER_INFO.items():
        helper = plist(saved[path])
        require(helper.get("CFBundleName") == helper.get("CFBundleExecutable") == executable
                and helper.get("CFBundleDisplayName", executable) == executable
                and helper.get("CFBundlePackageType") == "APPL"
                and helper.get("CFBundleIdentifier") == bundle, "helper_plist")
        require(helper.get("LSEnvironment", {}) in ({}, {"MallocNanoZone": "0"}), "startup_environment")
        require(helper.get("CFBundleShortVersionString") == helper.get("CFBundleVersion") == version,
                "helper_version")
    return info


def read_members(stream, files, starts, arch):
    required = set(NATIVE) | set(HELPER_INFO) | {
        CONTENTS + "Info.plist", RES + "icon.png", RES + "notices/components.json",
        RES + "LICENSES.chromium.html", RES + "LICENSE.electron.txt",
        RES + "notices/python-distribution/LICENSE.sqlite.txt",
        FRAMEWORK_PLIST, ELECTRON + "Resources/icudtl.dat", ELECTRON + "Resources/resources.pak",
        ELECTRON + f"Resources/v8_context_snapshot.{SNAPSHOT_ARCH[arch]}.bin", STDLIB + "LICENSE.txt",
    }
    required.update(RES + "notices/" + n + ".txt" for n in NOTICES | {"rolldown-third-party", "Agent-Blackbox", "NOTICE"})
    required.update(RUNTIME + "blackbox/" + n + ".py" for n in MODULES)
    required.update(STDLIB + n + ".py" for n in PY_MODULES)
    require(required <= files.keys(), "incomplete_distribution")
    require(all(files[n].file_size for n in required), "empty_component")
    require(any(n.startswith(STDLIB + "lib-dynload/") for n in files), "missing_dynload")
    keep = set(HELPER_INFO) | {CONTENTS + "Info.plist", FRAMEWORK_PLIST, RES + "app.asar", RES + "notices/components.json",
                               RUNTIME + "blackbox/__init__.py"}
    budget = 48 * MIB
    saved, modules, binaries = {}, {PYTHON: set(), LIBPY: set()}, 0
    externally_loaded = set()
    for name, item in files.items():
        if name.startswith(CONTENTS + "MacOS/") or "/Contents/MacOS/" in name:
            require(name in NATIVE, "unexpected_executable")
        if name.startswith(RUNTIME):
            require(name in required or (name.startswith(STDLIB) and name.endswith((".py", ".so", ".txt"))),
                    "unexpected_runtime_entry")
        require(name != RES + "app", "ambiguous_app_entry")
        retain = name in keep or name.startswith(RES + "app/")
        if retain:
            budget -= item.file_size
            require(budget >= 0 and item.file_size <= (32 * MIB if name.endswith("app.asar") else 12 * MIB),
                    "oversized_metadata")
        header = bytearray()
        carry = b""
        for chunk in chunks(stream, item, starts[item]):
            if retain or len(header) < MIB:
                header.extend(chunk if retain else chunk[:MIB - len(header)])
            if name in modules:
                segment = carry + chunk
                for mod in EXTENSIONS - modules[name]:
                    if ("PyInit_" + mod + "\0").encode() in segment:
                        modules[name].add(mod)
                carry = segment[-32:]
        if retain:
            saved[name] = bytes(header)
        kind = NATIVE.get(name)
        if kind or name.endswith((".dylib", ".so")):
            if kind == 2 or (kind == 6 and not name.endswith(".dylib")):
                require(item.create_system == 3 and item.external_attr >> 16 & 0o100, "not_executable")
            kinds = (kind,) if kind else ((6, 8) if name.endswith(".so") else (6,))
            check_macho(header, item.file_size, arch, kinds, name)
            binaries += 1
            if name.startswith(STDLIB + "lib-dynload/"):
                externally_loaded.add(name.rsplit("/", 1)[-1].split(".")[0])
        elif name == RES + "icon.png":
            require(header.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
                    and header[16:24] == struct.pack(">II", 256, 256), "invalid_icon")
        elif name.endswith(".icns"):
            require(header.startswith(b"icns") and header[4:8] == struct.pack(">I", item.file_size)
                    and item.file_size > 16, "invalid_icon")
        elif name == MANUAL:
            require(b"<html" in header[:4096].lower(), "invalid_manual")
    require(all(EXTENSIONS <= builtins | externally_loaded for builtins in modules.values()), "missing_native_module")
    return saved, binaries


def verify(archive: Path, arch: str):
    """Return a small report. No paths, payload text or exception messages."""
    require(arch in ARCHS and not str(archive).startswith(("//", "\\\\")), "invalid_input")
    original = archive.lstat()
    require(stat.S_ISREG(original.st_mode) and original.st_nlink == 1
            and not (getattr(original, "st_file_attributes", 0) & 0x400), "not_regular_archive")
    with archive.open("rb") as stream:
        require(os.path.samestat(original, os.fstat(stream.fileno())), "changed_archive")
        count, offset = zip_inventory(stream, original.st_size)
        with zipfile.ZipFile(stream) as package:
            files, total, starts = inventory(stream, package, count, offset)
            saved, native_files = read_members(stream, files, starts, arch)
        info = app_plist(saved, files)
        version = info["CFBundleShortVersionString"]
        kind = app_entry(saved, info)
        init = saved[RUNTIME + "blackbox/__init__.py"].decode("utf-8")
        require(re.findall(r'''(?m)^__version__\s*=\s*['"]([^'"]+)['"]\s*$''', init) == [version],
                "backend_version")
        notices = read_json(saved[RES + "notices/components.json"])
        framework = plist(saved[FRAMEWORK_PLIST])
        require(framework.get("CFBundleExecutable") == "Electron Framework"
                and framework.get("CFBundlePackageType") == "FMWK"
                and framework.get("CFBundleVersion") == notices.get("electron"), "electron_version")
        require(NOTICES <= notices.keys() and re.fullmatch(r"3\.13\.[0-9]+", str(notices["python"]))
                and all(isinstance(notices[k], str) and notices[k] for k in NOTICES), "incomplete_notices")
        stream.seek(0)
        digest = sha256()
        while block := stream.read(MIB):
            digest.update(block)
        for after in (os.fstat(stream.fileno()), archive.lstat()):
            require(os.path.samestat(original, after) and original.st_size == after.st_size
                    and original.st_mtime_ns == after.st_mtime_ns and after.st_nlink == 1, "changed_archive")
    return dict(schema="agent-blackbox.mac-bundle.v1", result="PASS", scope=SCOPE, arch=arch, version=version,
                archive_sha256=digest.hexdigest(), bytes=original.st_size, entries=count, expanded_bytes=total,
                symlinks=len(LINKS), native_files=native_files, helpers=len(HELPERS),
                entry_kind=kind, manual=MANUAL in files,
                required_stdlib_files=len(PY_MODULES), native_extension_markers=len(EXTENSIONS))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--arch", required=True, choices=ARCHS)
    args = parser.parse_args()
    try:
        report = verify(args.archive, args.arch)
    except Exception as exc:
        error = str(exc) if isinstance(exc, Invalid) else "unreadable_or_invalid_archive"
        report = dict(schema="agent-blackbox.mac-bundle.v1", result="FAIL", scope=SCOPE, arch=args.arch, error=error)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
