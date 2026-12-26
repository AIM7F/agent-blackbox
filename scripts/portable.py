"""Make a Windows ZIP from the reviewed unpacked build, never from a running copy."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acceptance"))
import check_package as audit


def member(name: str) -> ZipInfo:
    """Fixed DOS metadata excludes host timestamps, owners, ACLs and local file paths."""
    item = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    item.create_system = 0
    item.external_attr = 0x20  # ordinary DOS archive file
    item.compress_type = ZIP_DEFLATED
    item.compress_level = 6
    return item


def write_payload(output, files):
    with ZipFile(output, "w", compression=ZIP_DEFLATED, allowZip64=False) as archive:
        for relative, (size, fingerprint) in sorted(files.items()):
            path = audit.UNPACKED / relative
            audit.require(audit.regular(path) == size, "unpacked file changed before packaging")
            checksum = sha256()
            written = 0
            with path.open("rb") as src, archive.open(member(audit.APP_PREFIX + relative), "w") as dest:
                while chunk := src.read(audit.MIB):
                    written += len(chunk)
                    audit.require(written <= size, "unpacked file grew during packaging")
                    checksum.update(chunk)
                    dest.write(chunk)
            audit.require(written == size and checksum.hexdigest() == fingerprint,
                          "unpacked file changed during packaging")
        archive.writestr(member(audit.MARKER), audit.MARKER_BYTES)
        archive.writestr(member(audit.README), audit.README_BYTES)


def previous_build(target, files):
    """Refuse to overwrite an unrelated ZIP or a user's repacked data directory."""
    try:
        info = target.lstat()
    except FileNotFoundError:
        return None
    audit.require(0 < audit.regular(target) <= 550 * audit.MIB, "unexpected existing ZIP")
    names = {audit.APP_PREFIX + n for n in files} | {audit.README, audit.MARKER}
    with ZipFile(target) as previous:
        audit.require(not previous.comment and len(previous.namelist()) == len(names)
                      and set(previous.namelist()) == names
                      and previous.getinfo(audit.MARKER).file_size == len(audit.MARKER_BYTES)
                      and previous.read(audit.MARKER) == audit.MARKER_BYTES,
                      "another ZIP already uses the output path; preserve it before rebuilding")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def build(archive, report):
    # Recheck the tree even when invoked outside CI. No installer, agent or
    # Python service is started here. The CLI smoke check runs separately.
    sizes = audit.review(archive, report)
    target = audit.portable_path(report["version"])
    existing = previous_build(target, sizes)
    audit.require(shutil.disk_usage(audit.RELEASE).free > sum(sizes.values()) + 520 * audit.MIB,
                  "insufficient free space on the output drive")
    files = {name: (size, audit.digest(audit.UNPACKED / name)) for name, size in sizes.items()}
    scratch = tempfile.NamedTemporaryFile(dir=audit.RELEASE, prefix=".portable-", suffix=".tmp", delete=False)
    temporary = Path(scratch.name)
    try:
        with scratch:
            write_payload(scratch, files)
            scratch.flush()
            os.fsync(scratch.fileno())
        audit.check_portable(temporary, sizes, report)
        audit.require(previous_build(target, sizes) == existing, "the output was changed by another process")
        if existing is None:
            temporary.rename(target)  # refuse a concurrent Windows creator
        else:
            temporary.replace(target)
        report.update(result="PASS", portable_file=target.name)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-archive", type=Path,
                        help="local, pinned Python ZIP downloaded during npm run build")
    args = parser.parse_args()
    report = {"result": "FAIL", "service_smoke": "not run"}
    try:
        build(args.runtime_archive or Path(tempfile.gettempdir()) / audit.ARCHIVE, report)
    except audit.Invalid as exc:
        report["error"] = str(exc)
    except Exception as exc:
        report["error"] = f"Incomplete portable packaging ({type(exc).__name__})"
    print(json.dumps(report, indent=2))
    return int(report["result"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
