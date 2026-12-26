"""Stage a verified, isolated x64 Python runtime and runtime notices for Windows."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "3.13.15"
NAME = f"python-{VERSION}-embed-amd64.zip"
URL = f"https://www.python.org/ftp/python/{VERSION}/{NAME}"
EXPECTED = "d1f04d990aee1253d8569e8e5104e30fa9f5fa830899f14843448872d936a2cf"
NOTICES = ["react", "react-dom", "scheduler", "lucide-react", "electron"]
OUT = ROOT / "out"


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return sha256(file.read()).hexdigest()


def download(cache: Path):
    if (cache.is_file() and cache.stat().st_size == 11009825 and digest(cache) == EXPECTED):
        return
    with tempfile.TemporaryDirectory(dir=cache.parent) as tmp:
        candidate = Path(tmp) / NAME
        try:
            with urllib.request.urlopen(URL, timeout=45) as incoming, candidate.open("wb") as target:
                shutil.copyfileobj(incoming, target)
        except OSError:
            subprocess.run(["curl.exe", "-q", "--fail", "--location", "--silent", "--show-error",
                            "--proto", "=https", "--retry", "3", "--max-time", "100",
                            "--output", str(candidate), URL], check=True)
        if digest(candidate) != EXPECTED:
            raise ValueError("The Python archive does not match the pinned SHA-256.")
        candidate.replace(cache)


def install(staged: Path):
    # Build output directories are replaced as a unit. Never package stray
    # files in a previous build or follow a junction outside the output tree.
    target = OUT / staged.name
    if target.is_symlink() or target.is_junction():
        raise ValueError("Unexpected link in output tree")
    if not target.exists():
        staged.rename(target)
        return
    if not target.is_dir() or any(
            p.is_symlink() or p.is_junction() or not p.is_file() or not (staged / p.name).is_file()
            for p in target.iterdir()):
        raise ValueError(f"Unexpected content under out/{target.name}, use a fresh checkout")
    old = staged.with_name("old-" + staged.name)
    target.rename(old)
    try:
        staged.rename(target)
    except BaseException:
        old.rename(target)
        raise


def main():
    if os.name != "nt":
        raise SystemExit("Build the Windows installer on x64 Windows with Python 3.13 or newer.")
    OUT.mkdir(exist_ok=True)
    if OUT.is_symlink() or OUT.is_junction():
        raise ValueError("Unexpected output link")
    cache = Path(tempfile.gettempdir()) / NAME
    download(cache)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        runtime = Path(tmp) / "runtime"
        notices = Path(tmp) / "notices"
        runtime.mkdir()
        notices.mkdir()
        data = cache.read_bytes()
        if sha256(data).hexdigest() != EXPECTED:
            raise ValueError("Incorrect runtime digest")
        from io import BytesIO
        with zipfile.ZipFile(BytesIO(data)) as archive:
            for name in archive.namelist():
                if Path(name).name != name or ":" in name or name in {"", ".", ".."}:
                    raise ValueError("Unexpected archive structure")
                (runtime / name).write_bytes(archive.read(name))
        # The official python313._pth contains only python313.zip and '.'
        # (the directory containing python.exe), so external packages are ignored.
        subprocess.run([str(runtime / "python.exe"), "-I", "-c",
                        "import sqlite3, ctypes, sys; assert sys.version.split()[0] == '" + VERSION + "'"],
                       cwd=runtime, check=True)
        versions = {}
        for package in NOTICES:
            source = ROOT / "node_modules" / package
            versions[package] = json.loads((source / "package.json").read_text(encoding="utf-8"))["version"]
            shutil.copyfile(source / "LICENSE", notices / (package + ".txt"))
        versions["python"] = VERSION
        shutil.copyfile(runtime / "LICENSE.txt", notices / "python.txt")
        shutil.copyfile(ROOT / "LICENSE", notices / "Agent-Blackbox.txt")
        shutil.copyfile(ROOT / "NOTICE", notices / "NOTICE.txt")
        (notices / "components.json").write_text(json.dumps(versions, indent=2) + "\n", encoding="utf-8")
        install(runtime)
        install(notices)
        print("Staged verified Python x64 and component notices:", versions)


if __name__ == "__main__":
    main()
