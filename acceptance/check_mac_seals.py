"""Verify our pinned ad hoc signatures for packaging consistency, without running code.

This is a format-specific data check. It proves neither developer identity nor
acceptance by macOS. A modified binary can be re-signed by anyone. Always use
the Apple tools on a trusted Mac for actual policy and launch testing.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import plistlib
import stat
import struct
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_mac_bundle as layout


def require(value, label):
    if not value:
        raise ValueError(label)


def digest(data):
    return sha256(data).digest()


def check_pages(data, info=None, seal=None):
    """Read the single native slice emitted by the pinned Linux signing tool."""
    require(len(data) > 32 and data[:4] == b"\xcf\xfa\xed\xfe", "mach_header")
    n, length = struct.unpack_from("<II", data, 16)
    p = 32
    extent = None
    for _ in range(n):
        cmd, size = struct.unpack_from("<II", data, p)
        require(8 <= size <= len(data) - p, "load_size")
        if cmd == 0x1d:
            require(not extent and size == 16, "signature_command")
            extent = struct.unpack_from("<II", data, p + 8)
        p += size
    require(extent and p == 32 + length and extent[0] >= p and sum(extent) == len(data), "signature_size")
    start, size = extent
    block = data[start:]
    magic, used, count = struct.unpack_from(">III", block)
    require(magic == 0xfade0cc0 and 12 <= used <= size and 1 <= count <= 12, "blob_header")
    slots = {}
    for i in range(count):
        slot, base = struct.unpack_from(">II", block, 12 + 8*i)
        require(12 + count*8 <= base <= used-8 and slot not in slots, "bad_slot")
        tag, size = struct.unpack_from(">II", block, base)
        require(8 <= size <= used-base, "blob_size")
        slots[slot] = block[base:base+size]
    require(set(slots) == {0, 2, 65536} and slots[65536] == struct.pack(">II", 0xfade0b01, 8),
            "not_pinned_adhoc_format")
    code = slots[0]
    magic, size, _, flags, ph, _, special, pages, limit, hsize, kind, _, shift = struct.unpack_from(">9I4B", code)
    require(magic == 0xfade0c02 and flags & 2 and kind == 2 and hsize == 32 and shift in (12, 14)
            and limit == start and ph >= special*hsize and ph + pages*hsize == size, "code_directory")
    page = 1 << shift
    require(pages == (limit+page-1)//page, "hash_count")
    for index in range(pages):
        offset = index * page
        require(digest(data[offset:min(offset+page, limit)]) == code[ph+hsize*index:ph+hsize*(index+1)],
                "code_page")
    require(special == (3 if info is not None else 2), "special_slots")
    for i, raw in enumerate((info, slots[2], seal), 1):
        if i <= special:
            expected = digest(raw) if raw is not None else bytes(hsize)
            require(expected == code[ph-hsize*i:ph-hsize*(i-1)], "info_or_resource_seal")
    return digest(code)[:20], pages


def inspect(z):
    roots, nested, entries, hashes, cd, pages = {}, {}, {}, {}, {}, 0
    seals = [name for name in z.namelist() if name.endswith("/_CodeSignature/CodeResources")]
    require(len(seals) == 9, "missing_seals")
    for name in seals:
        base = name.removesuffix("_CodeSignature/CodeResources")
        app = base.endswith("Contents/")
        plist = base + ("Info.plist" if app else "Resources/Info.plist")
        blob, body = z.read(name), z.read(plist)
        exe = plistlib.loads(body)["CFBundleExecutable"]
        key = base + ("MacOS/" if app else "") + exe
        roots[key] = (body, blob)
        bundle = base.removesuffix("Contents/") if app else base.removesuffix("Versions/A/")
        nested[bundle.rstrip("/")] = key
        entries[base] = plistlib.loads(blob)["files2"]
    for item in z.infolist():
        if item.is_dir() or stat.S_ISLNK(item.external_attr >> 16):
            continue
        data = z.read(item)
        name = item.filename
        hashes[name] = digest(data)
        if data.startswith(b"\xcf\xfa\xed\xfe"):
            cd[name], count = check_pages(data, *roots.get(name, (None, None)))
            pages += count
        del data
    require(len(cd) == 16 and roots.keys() <= cd.keys(), "native_inventory")
    records = 0
    for base, files in entries.items():
        for path, entry in files.items():
            key = base + path
            if "cdhash" in entry:
                require(entry["cdhash"] == cd[nested.get(key, key)], "nested_code")
            else:
                require(entry["hash2"] == hashes[key], "resource_data")
            records += 1
    for path in ("Resources/app.asar", "Resources/runtime/bin/python3.13",
                 "Resources/runtime/lib/libpython3.13.dylib", "Resources/runtime/blackbox/__main__.py"):
        require(path in entries["Agent Blackbox.app/Contents/"], "unsealed_service")
    return dict(mach_o=len(cd), code_pages=pages, resource_seals=len(seals), resource_records=records)


def verify(archive, arch):
    report = layout.verify(archive, arch)
    with zipfile.ZipFile(archive) as z:
        receipts = inspect(z)
    return dict(schema="agent-blackbox.mac-content.v1", result="PASS", arch=arch,
                archive_sha256=report["archive_sha256"], **receipts, ad_hoc=True,
                apple_verification=False, notarization=False, macos_launched=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--arch", choices=("arm64", "x64"), required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.archive, args.arch), sort_keys=True))
