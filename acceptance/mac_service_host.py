"""Exercise exactly the archived Blackbox modules using the local test interpreter.

No Mach-O binary, account or third-party service is launched. The service code
must match the caller's reviewed Git index or verified build source archive.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_package as pkg
import native_smoke as smoke

PREFIX = "Agent Blackbox.app/Contents/Resources/runtime/"


def exercise(archive: Path, scratch: Path):
    smoke.require(scratch.resolve(strict=True) == scratch and scratch.is_dir())
    trusted = pkg.indexed_source() if (HERE.parent / ".git").exists() else pkg.archived_source()
    expected = {n: v for n, v in trusted.items() if re.fullmatch(r"blackbox/(?:[\w-]+/)*[\w-]+\.py", n)}
    smoke.require("blackbox/__main__.py" in expected and "blackbox/service.py" in expected)
    report = {"schema": "agent-blackbox.mac-preview-service.v1", "scope": "Host CPython, no Mach-O execution",
              "host": sys.platform, "python": sys.version.split()[0], "modules": len(expected)}
    with archive.open("rb") as source, zipfile.ZipFile(source) as z:
        entries = [n[len(PREFIX):] for n in z.namelist() if n.startswith(PREFIX + "blackbox/") and not n.endswith("/")]
        smoke.require(sorted(entries) == sorted(expected))
        for key, data in expected.items():
            member = z.getinfo(PREFIX + key)
            smoke.require(member.file_size == len(data) and z.read(member) == data)
        source.seek(0)
        report["archive_sha256"] = hashlib.file_digest(source, "sha256").hexdigest()
    with tempfile.TemporaryDirectory(dir=scratch, prefix="test-mac-api-") as td:
        temp = Path(td)
        runtime = temp / "runtime"
        for name, data in expected.items():
            file = runtime / name
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("xb") as out:
                out.write(data)
        with smoke.workspace(temp, runtime) as work:
            smoke.exercise(runtime, Path(sys.executable).absolute(), work, report)
    report.update(stage="complete", result="PASS")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(exercise(args.archive, args.scratch.absolute()), sort_keys=True))
