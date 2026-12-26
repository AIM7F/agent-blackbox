"""Export only reviewed HEAD files and their build-input hashes to a source ZIP."""
from __future__ import annotations

import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}


def git(*args):
    return subprocess.run(["git", "--no-replace-objects", *args], cwd=ROOT, env=ENV,
                          capture_output=True, check=True, timeout=60).stdout


def export(out: Path | None = None):
    if not (ROOT / ".git").exists():
        raise ValueError("Export requires a full checkout.")
    subprocess.run([sys.executable, "-B", "acceptance/check_release.py"], cwd=ROOT,
                   check=True, timeout=120)
    commit = git("rev-parse", "--verify", "HEAD").decode("ascii").strip()
    if git("diff", "--name-only", "-z", commit, "--") or git("diff", "--cached", "--name-only", "-z", commit, "--"):
        raise ValueError("Commit or set aside all tracked changes before exporting.")
    version = json.loads(git("show", f"{commit}:package.json"))["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[\w.-]+)?", version):
        raise ValueError("Check the package version.")
    prefix = f"agent-blackbox-{version}/"
    target = out or ROOT / "release" / f"Agent-Blackbox-{version}-source.zip"
    if not out:
        target.parent.mkdir(exist_ok=True)
    if os.path.lexists(target):
        raise FileExistsError("Preserve the existing source archive before rebuilding.")
    with TemporaryDirectory(prefix="blackbox-source-", dir=target.parent) as temp:
        archive = Path(temp) / "source.zip"
        git("archive", "--format=zip", f"--prefix={prefix}", f"--output={archive}", commit)
        with ZipFile(archive, "a") as bundle:
            files = {}
            for member in bundle.infolist():
                if member.is_dir():
                    continue
                name = member.filename.removeprefix(prefix)
                if (not member.filename.startswith(prefix) or not name or name in files
                        or name.casefold() == "source-manifest.json" or member.file_size > 16 * 1024 ** 2):
                    raise ValueError("Unexpected source archive member.")
                files[name] = sha256(bundle.read(member)).hexdigest()
            if len(files) != len(set(n.casefold() for n in files)) or not files:
                raise ValueError("Missing sources or conflicting file names.")
            meta = {"format": "agent-blackbox.source.v1", "commit": commit, "files": files}
            record = ZipInfo(prefix + "SOURCE-MANIFEST.json", bundle.infolist()[0].date_time)
            record.compress_type = ZIP_DEFLATED
            bundle.writestr(record, json.dumps(meta, indent=2, sort_keys=True) + "\n")
        with ZipFile(archive) as bundle:
            if bundle.testzip() is not None:
                raise ValueError("ZIP verification failed.")
        with archive.open("rb") as src:
            checksum = file_digest(src, "sha256").hexdigest()
        # Refuse another creator even between the initial check and this open.
        with target.open("xb") as dest, archive.open("rb") as src:
            while chunk := src.read(1024 ** 2):
                dest.write(chunk)
        with target.open("rb") as saved:
            if file_digest(saved, "sha256").hexdigest() != checksum:
                raise ValueError("Source copy verification failed.")
    return {"commit": commit, "files": len(files), "sha256": checksum}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="new file in an existing directory")
    print(json.dumps(export(parser.parse_args().output), indent=2))
