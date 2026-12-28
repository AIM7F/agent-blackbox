"""Test the trusted final ZIP's offline guide and renderer against the real service.

Only use this for an independently reviewed local build. The host browser,
file dialog stub, preview policy adapter and interpreter are not macOS.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_mac_bundle as layout
import check_package as pkg
import native_smoke as smoke


def exercise(archive, digest, scratch):
    node = shutil.which("node")
    smoke.require(node and re.fullmatch("[0-9a-f]{64}", digest))
    trusted = pkg.indexed_source() if (HERE.parent / ".git").exists() else pkg.archived_source()
    with smoke.workspace(scratch, HERE) as work:
        env = smoke.environment(work)
        files = {n: data for n, data in trusted.items() if re.fullmatch(r"blackbox/(?:[\w-]+/)*[\w-]+\.py", n)}
        smoke.require("blackbox/__main__.py" in files)
        with archive.open("rb") as f:
            smoke.require(hashlib.file_digest(f, "sha256").hexdigest() == digest)
            f.seek(0)
            with zipfile.ZipFile(f) as z:
                for n, data in files.items():
                    item = z.getinfo(layout.RES + "runtime/" + n)
                    smoke.require(item.file_size == len(data) and z.read(item) == data)
                    out = work / "runtime" / n
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(data)
                for n in (layout.RES + "app.asar", layout.MANUAL):
                    smoke.require(z.getinfo(n).file_size < 32 * 1024 * 1024)
                entries, _ = layout.asar_content(z.read(layout.RES + "app.asar"))
                (work / "guide.html").write_bytes(z.read(layout.MANUAL))
                for n, data in entries.items():
                    if re.fullmatch(r"out/ui/(?:index\.html|assets/[\w.-]+\.(?:js|css))", n):
                        destination = work / n
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        destination.write_bytes(data)
        # Keep the browser and test subprocesses out of the user's profile.
        env["ABX_TEST_PYTHON"] = sys.executable
        result = subprocess.run([node, str(HERE / "mac_renderer_host.cjs")], cwd=work, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                timeout=100, check=True)
        report = smoke.decode(result.stdout)
        smoke.require(report["result"] == "PASS")
        report.update(archive_sha256=digest, host=sys.platform)
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--sha256", required=True, help="Pre-approved SHA-256 of the trusted finished ZIP")
    parser.add_argument("--scratch", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(exercise(args.archive, args.sha256, smoke.local_directory(args.scratch)), sort_keys=True))
