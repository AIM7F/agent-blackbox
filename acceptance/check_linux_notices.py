"""Compare the license files in a built Linux archive with its local, pinned inputs.

This separate, offline check streams the archive without extracting it. It
checks bytes and metadata only. Redistribution review is still required.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import sys
import tarfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
MIB = 1024 * 1024
DIST = "python-build-standalone-20260814"
PIN = "91f3600853296347cba6ae64fd93ed10dd3ae6e559e1120c1b99407ffba79a63"
ELECTRON = {
    "x64": "fac4e412c83c71d4fe78c098aba46486db84e76e7511bce28dfe914ee2c737a3",
    "arm64": "95495383472fad0dd0ad369db46ec53b59ec74b47ce44efc3f67011b8b31eecc",
}
NOTICES = "resources/notices/"
MODULES = ("electron", "lucide-react", "react", "react-dom", "rolldown", "scheduler", "vite")


def require(condition):
    if not condition:
        raise ValueError("License inventory check failed.")


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def checked(path, maximum):
    meta = path.lstat()
    require(path.is_absolute() and path.resolve(strict=True) == path and stat.S_ISREG(meta.st_mode)
            and not getattr(meta, "st_file_attributes", 0) & 0x400 and 0 < meta.st_size <= maximum)
    return path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def expected_files(cache, arch):
    expected = {}
    lock = json.loads((ROOT / "package-lock.json").read_bytes())["packages"]
    versions = {"python": "3.13.15"}
    for name in MODULES:
        key = f"node_modules/{name}"
        versions[name] = lock[key]["version"]
        license_name = "LICENSE.md" if name == "vite" else "LICENSE"
        expected[f"{NOTICES}{name}.txt"] = digest(checked(ROOT / key / license_name, 4 * MIB))
    expected[NOTICES + "rolldown-third-party.txt"] = digest(
        checked(ROOT / "node_modules/rolldown/THIRD-PARTY-LICENSE", 6 * MIB))
    for name, notice in (("LICENSE", "Agent-Blackbox.txt"), ("NOTICE", "NOTICE.txt")):
        source = digest(checked(ROOT / name, MIB))
        expected["resources/app/" + name] = source
        expected[NOTICES + notice] = source

    for filename, pin, upstream in (
        (f"electron-v{versions['electron']}-linux-{arch}.zip", ELECTRON[arch], False),
        (DIST + ".zip", PIN, True),
    ):
        file = checked(cache / filename, 160 * MIB)
        require(digest(file) == pin)
        with zipfile.ZipFile(file) as z:
            for item in z.infolist():
                rel = item.filename
                if upstream:
                    if not rel.startswith(DIST + "/"):
                        continue
                    rel = rel.removeprefix(DIST + "/")
                    if not re.fullmatch(r"LICENSE(?:[.][a-zA-Z0-9.-]+[.]txt)?|python-licenses[.]rst", rel):
                        continue
                    rel = NOTICES + "python-distribution/" + rel
                elif rel not in {"LICENSE", "LICENSES.chromium.html"}:
                    continue
                require(rel not in expected and 0 < item.file_size < 12 * MIB)
                expected[rel] = checksum(z.read(item))
    require({"LICENSE", "LICENSES.chromium.html", NOTICES + "python-distribution/LICENSE.sqlite.txt"}
            <= expected.keys())
    return expected, versions


def contents(file):
    seen = set()
    matched = {}
    size = 0
    with tarfile.open(file, "r|gz") as archive:
        for item in archive:
            parts = item.name.split("/")
            require(len(seen) < 6000 and len(item.name) <= 520 and item.name not in seen
                    and parts[0] == "Agent Blackbox" and all(p not in ("", ".", "..") for p in parts)
                    and "\\" not in item.name and (item.isfile() or item.isdir())
                    and not item.mode & 0o7000 and not item.issparse())
            seen.add(item.name)
            size += item.size
            require(0 <= item.size <= 600 * MIB and size < 950 * MIB)
            if not item.isfile():
                continue
            name = "/".join(parts[1:])
            if name.startswith(NOTICES) or name in (
                "LICENSE", "LICENSES.chromium.html", "resources/app/LICENSE", "resources/app/NOTICE",
                "resources/runtime/lib/python3.13/LICENSE.txt",
            ):
                require(0 < item.size < 12 * MIB)
                with archive.extractfile(item) as stream:
                    data = stream.read(item.size)
                require(len(data) == item.size)
                matched[name] = data
    return matched


def compare(actual, expected, versions):
    index = NOTICES + "components.json"
    python = "resources/runtime/lib/python3.13/LICENSE.txt"
    require(json.loads(actual[index]) == versions)
    require(actual[python] == actual[NOTICES + "python.txt"])
    require(set(actual) == set(expected) | {index, python, NOTICES + "python.txt"})
    require(all(checksum(actual[entry]) == value for entry, value in expected.items()))
    return {name: checksum(actual[name]) for name in sorted(actual)}


def review(archive, cache, arch):
    file = checked(archive, 280 * MIB)
    initial = digest(file)
    expected, versions = expected_files(cache, arch)
    actual = contents(file)
    inventory = compare(actual, expected, versions)
    require(initial == digest(file))
    # A negative control must also fail when the path still exists.
    for change in (None, b"different license text"):
        alternate = dict(actual)
        if change is None:
            del alternate["LICENSES.chromium.html"]
        else:
            alternate[NOTICES + "react.txt"] = change
        try:
            compare(alternate, expected, versions)
        except ValueError:
            continue
        raise ValueError("Negative control was accepted.")
    return dict(schema="agent-blackbox.linux-notices.v1", result="PASS", architecture=arch,
                archive_sha256=initial, versions=versions, entries_sha256=inventory,
                missing_and_edited_rejected=True,
                scope="Local source and module texts, pinned Electron and distribution notices, "
                      "component versions and the two Python license copies. No legal clearance.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--cache", type=Path, default=ROOT / ".cache/native")
    parser.add_argument("--arch", choices=tuple(ELECTRON), required=True)
    args = parser.parse_args()
    try:
        report = review(args.archive.absolute(), args.cache.absolute(), args.arch)
    except Exception:
        print(json.dumps({"schema": "agent-blackbox.linux-notices.v1", "result": "FAIL"}))
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
