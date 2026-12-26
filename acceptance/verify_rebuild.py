"""Offline comparison of two check_package --portable receipts with a local delivery.

Run this trusted script, never a script extracted from an untrusted delivery.
Supply --rebuilt-manifest with the original SOURCE-MANIFEST.json from the fresh
build directory to bind that manifest to the ZIP. check_package receipts have no
commit field. Without this evidence the comparison covers payloads only.

No executable is opened for execution. No archive contents are extracted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import ntpath
import os
from pathlib import Path
import re
import struct
import sys
from zipfile import ZipFile

if __package__:
    from . import verify_delivery as delivery
else:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import verify_delivery as delivery


SCHEMA = "agent-blackbox.rebuild-verification.v1"
MIN_SETUP = 60 * delivery.MIB
COUNTS = {"files", "unpacked_bytes", "installer_bytes", "portable_bytes", "portable_members",
          "asar_members", "python_sources"}
DIGESTS = {"tree_digest", "portable_sha256", "desktop_sha256", "installer_sha256"}
FIELDS = COUNTS | DIGESTS | {"version", "result", "source", "service_smoke"}
PAYLOAD = (COUNTS | DIGESTS) - {"installer_bytes", "installer_sha256"}


def require(condition):
    if not condition:
        raise ValueError("inconsistent evidence")


def local_bytes(filename, limit):
    """Refuse remote paths, redirects, hard links, large or changing evidence."""
    path = Path(filename)
    require(".." not in path.parts and not str(path).startswith(("//", "\\\\")))
    path = path.absolute()
    if os.name == "nt":
        import ctypes
        require(re.fullmatch(r"[A-Za-z]:", path.drive) and not ntpath.isreserved(str(path)))
        require(ctypes.WinDLL("kernel32.dll", winmode=0x800).GetDriveTypeW(path.anchor) in {2, 3, 6})
    chain = delivery.parents(path.parent)
    before = delivery.identity(path.lstat())
    require(0 < before[-2] <= limit)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        require(delivery.identity(os.fstat(stream.fileno())) == before)
        raw = stream.read(limit + 1)
        require(len(raw) == before[-2] and delivery.identity(os.fstat(stream.fileno())) == before)
    require(delivery.parents(path.parent) == chain and delivery.identity(path.lstat()) == before)
    return raw


def receipt(raw, source):
    row = delivery.document(raw)
    require(row.keys() == FIELDS and row["source"] == source and row["result"] == "PASS"
            and row["service_smoke"] == "passed" and row["version"] == delivery.VERSION)
    require(all(type(row[k]) is int and row[k] > 0 for k in COUNTS))
    require(all(isinstance(row[k], str) and re.fullmatch(delivery.DIGEST, row[k]) for k in DIGESTS))
    require(MIN_SETUP <= row["installer_bytes"] <= 200 * delivery.MIB
            and row["portable_members"] == row["files"] + 2 <= 512
            and row["python_sources"] < row["files"])
    return row


def asar_count(raw):
    """Independently count entries in the bounded Electron header."""
    marker, size, payload, length = struct.unpack_from("<4I", raw)
    require(marker == 4 and size == payload + 4 and 0 <= payload - length - 4 <= 3
            and length < delivery.MIB and size + 8 <= len(raw))

    def count(node, depth):
        require(depth <= 3 and node.keys() == {"files"} and node["files"])
        total = 0
        for entry in node["files"].values():
            if "files" in entry:
                total += count(entry, depth + 1)
            else:
                require(entry.keys() == {"integrity", "offset", "size"})
                total += 1
        return total

    return count(delivery.document(raw[16:16 + length]), 0)


def inventory(stream):
    """Recompute the full App tree, including the marker, in desktop traversal order."""
    items = {}
    count = total = 0
    for name, _, entry, size, _ in delivery.zip_entries(stream, True):
        if name == delivery.README:
            continue
        key = name.removeprefix(delivery.APP)
        if key != "resources/portable.mode":
            total += size
        if key == "resources/app.asar":
            require(16 < size <= 16 * delivery.MIB)
            data = entry.read(size + 1)
            require(len(data) == size)
            count = asar_count(data)
            items[key] = delivery.sha(data)
        else:
            items[key] = hashlib.file_digest(entry, "sha256").hexdigest()
    rows = sorted(items.items(), key=lambda item: tuple(p.encode("utf-16-be") for p in item[0].split("/")))
    tree = delivery.sha(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode())
    return {"files": len(items) - 1, "unpacked_bytes": total, "asar_members": count,
            "desktop_sha256": items["Agent Blackbox.exe"], "tree_digest": tree}


def failed(stage):
    # Never return untrusted names, command-line arguments, exception details or raw input.
    return {"schema": SCHEMA, "result": "FAIL", "check": stage}


def verify(package_report, rebuilt, directory, rebuilt_manifest=None):
    stage = "release-receipt"
    try:
        first = local_bytes(package_report, 32768)
        original = receipt(first, "git-index")
        stage = "rebuild-receipt"
        second = local_bytes(rebuilt, 32768)
        repeat = receipt(second, "source-manifest")
        stage = "reported-payload"
        require(all(original[k] == repeat[k] for k in PAYLOAD))
        same_setup = original["installer_sha256"] == repeat["installer_sha256"]
        require(not same_setup or original["installer_bytes"] == repeat["installer_bytes"])

        stage = "delivery-inventory"
        version = original["version"]
        setup, portable, source, history = delivery.layout(version)
        with delivery.opened(directory, version) as files:
            sums = delivery.checksums(files, None)
            build = delivery.metadata(files, version, None)
            require(build.get("channel") == "local-review" and history in files)
            delivery.bundle(files[history], build["commit"])
            delivery.installer(files[setup])
            stage = "release-artifacts"
            # checksums() has already verified every byte against these unique rows.
            files[delivery.SUMS].seek(0)
            hashes = {row[66:]: row[:64] for row in files[delivery.SUMS].read().decode("ascii").splitlines()}
            for name, key in ((setup, "installer"), (portable, "portable")):
                require(hashes[name] == original[key + "_sha256"]
                        and files[name].seek(0, 2) == original[key + "_bytes"])

            stage = "source-identity"
            code, source_count = delivery.source_files(files[source], version, build)
            require(len(code) == original["python_sources"])
            with ZipFile(files[source]) as archive:
                manifest = archive.read(f"agent-blackbox-{version}/{delivery.MANIFEST}")
            if rebuilt_manifest is not None:
                stage = "extracted-manifest"
                require(local_bytes(rebuilt_manifest, delivery.MIB) == manifest)

            stage = "portable-payload"
            require(delivery.portable_files(files[portable], code) == original["portable_members"])
            measured = inventory(files[portable])
            require(all(original[key] == value for key, value in measured.items()))
            stage = "delivery-stability"

        bound = rebuilt_manifest is not None
        return {
            "schema": SCHEMA, "result": "PASS", "version": version,
            "commit": build["commit"], "sha256sums": sums, "lock_sha256": build["lock_sha256"],
            "source_sha256": hashes[source], "source_files": source_count,
            "manifest_sha256": delivery.sha(manifest), "rebuilt_manifest_matched": True if bound else None,
            "rebuilt_manifest_commit": build["commit"] if bound else None,
            "source_evidence": ("The supplied extracted manifest matches the delivered ZIP byte for byte." if bound
                                else "Payload comparison only. The rebuild report does not identify its source commit."),
            "release_receipt_sha256": delivery.sha(first), "rebuild_receipt_sha256": delivery.sha(second),
            "both_service_smokes_reported_passed": True,
            "payload": {key: original[key] for key in sorted(PAYLOAD)},
            "installer": {
                "release_sha256": original["installer_sha256"], "rebuilt_sha256": repeat["installer_sha256"],
                "release_bytes": original["installer_bytes"], "rebuilt_bytes": repeat["installer_bytes"],
                "reported_hashes_match": same_setup,
                "assessment": ("Installer hashes agree in the supplied reports." if same_setup else
                               "Installer hashes differ. Timestamps can affect builds. The cause is unverified."),
            },
            "scope": ("The delivered portable ZIP, desktop and full application tree match both reports. "
                      "No independent observation of the rebuild, installer execution or publisher authentication."),
        }
    except Exception:
        return failed(stage)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("arguments")


def main(argv=None):
    parser = Parser(add_help=False, allow_abbrev=False)
    for flag in ("package-report", "rebuilt", "delivery", "rebuilt-manifest"):
        parser.add_argument("--" + flag, required=flag != "rebuilt-manifest", action="append")
    try:
        args = vars(parser.parse_args(argv))
        require(all(values is None or len(values) == 1 for values in args.values()))
        result = verify(args["package_report"][0], args["rebuilt"][0], args["delivery"][0],
                        (args["rebuilt_manifest"] or [None])[0])
    except ValueError:
        result = failed("arguments")
    print(json.dumps(result, indent=2))
    return int(result["result"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
