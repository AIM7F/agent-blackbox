"""Export only reviewed HEAD files and their build-input hashes to a source ZIP."""
from __future__ import annotations

import argparse
from hashlib import file_digest, new as object_hash, sha256
import json
import ntpath
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unicodedata
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
ENV = os.environ.copy()
for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"):
    ENV.pop(key, None)
ENV.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="file",
           GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_OPTIONAL_LOCKS="0")
MIB = 1 << 20
MANIFEST = "SOURCE-MANIFEST.json"
ATTRIBUTES = (b"export-ignore", b"export-subst", b"filter")


def git(*args, data=None):
    return subprocess.run(["git", "--no-replace-objects", *args], cwd=ROOT, env=ENV,
                          input=data, capture_output=True, check=True, timeout=60).stdout


def reviewed_head():
    commit = git("rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit):
        raise ValueError("Invalid source revision.")
    flags = ("--name-only", "--no-ext-diff", "--no-textconv", "-z", commit, "--")
    if git("diff", *flags) or git("diff", "--cached", *flags):
        raise ValueError("Commit or set aside all tracked changes before exporting.")
    return commit


def tree_entries(commit, listing):
    """Read ls-tree -rlz without Git quoting. Reserve every directory alias too."""
    files, aliases = {}, {}
    budget = 96 * MIB
    if not listing or not listing.endswith(b"\0"):
        raise ValueError("Missing or truncated Git tree.")
    for row in listing[:-1].split(b"\0"):
        metadata, sep, raw = row.partition(b"\t")
        mode, kind, oid, size = metadata.split()
        if (not sep or mode not in (b"100644", b"100755") or kind != b"blob"
                or len(oid) != len(commit) or not re.fullmatch(rb"[a-f0-9]+", oid)
                or not size.isdigit() or int(size) > min(16 * MIB, budget) or len(files) >= 4096):
            raise ValueError("Unexpected Git entry or oversized source tree.")
        name = raw.decode("utf-8")
        parts = name.split("/")
        key = name.casefold().upper()
        if (name in files or len(name) > 512 or len(parts) > 31 or unicodedata.normalize("NFKC", name) != name
                or ntpath.isreserved(name) or key.startswith("ACCEPTANCE/RESULTS/") or key.endswith(".JSONL")
                or key.partition("/")[0] in {MANIFEST.upper(), "OUT", "RELEASE"}
                or any(not re.fullmatch(r"[\w.-]{1,255}", p) or p.endswith(".")
                       or len(p.encode("utf-16-le")) > 510
                       or p.casefold().upper() in {".GIT", "NODE_MODULES"} for p in parts)):
            raise ValueError("Unsafe or duplicate source path.")
        for i in range(1, len(parts) + 1):
            path = "/".join(parts[:i])
            entry = path, i < len(parts)
            if aliases.setdefault(path.casefold().upper(), entry) != entry:
                raise ValueError("Conflicting source paths.")
        if len(aliases) + 2 > 8192:
            raise ValueError("Too many source entries.")
        files[name] = (oid.decode("ascii"), int(size), mode == b"100755")
        budget -= int(size)
    return files, {path for path, folder in aliases.values() if folder}


def check_attributes(paths):
    """The clean index must not request omissions, rewrites or external filters."""
    names = [name.encode("utf-8") for name in sorted(paths)]
    response = git("check-attr", "--cached", "-z", "--stdin", *(a.decode() for a in ATTRIBUTES),
                   data=b"\0".join(names) + b"\0")
    fields = iter(response.split(b"\0"))
    for name in names:
        for attr in ATTRIBUTES:
            if (next(fields, None) != name or next(fields, None) != attr
                    or next(fields, None) not in (b"unspecified", b"unset")):
                raise ValueError("Unverified or transforming Git archive attributes.")
    if next(fields, None) != b"" or next(fields, None) is not None:
        raise ValueError("Unexpected Git attribute output.")


def seal_archive(bundle, prefix, commit, entries, folders):
    """Append the manifest only after every tree path and blob has been verified."""
    files, seen = {}, set()
    if bundle.comment not in (b"", commit.encode("ascii")):
        raise ValueError("Source ZIP revision mismatch.")
    for item in bundle.infolist():
        directory = item.is_dir()
        kind = stat.S_IFDIR if directory else stat.S_IFREG
        if (item.orig_filename != item.filename or not item.filename.startswith(prefix)
                or item.filename in seen or len(item.filename.rstrip("/")) > 512
                or stat.S_IFMT(item.external_attr >> 16) not in (0, kind)
                or item.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT or item.flag_bits & 1
                or item.comment or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
            raise ValueError("Unexpected ZIP member or metadata.")
        seen.add(item.filename)
        name = item.filename[len(prefix):]
        if directory:
            if item.file_size or (name and name[:-1] not in folders):
                raise ValueError("Unexpected ZIP directory.")
            continue
        if (name not in entries or item.file_size != entries[name][1]
                or item.external_attr & stat.FILE_ATTRIBUTE_DIRECTORY
                or bool((item.external_attr >> 16) & 0o111) != entries[name][2]):
            raise ValueError("Unexpected or changed source file.")
        data = bundle.read(item)
        # Git hashes the object header together with the original file bytes.
        # Use its native object format only for identity. The manifest is SHA-256.
        obj = object_hash("sha1" if len(commit) == 40 else "sha256", usedforsecurity=False)
        obj.update(f"blob {len(data)}\0".encode("ascii"))
        obj.update(data)
        if len(data) != item.file_size or obj.hexdigest() != entries[name][0]:
            raise ValueError("Source ZIP differs from the reviewed Git blob.")
        files[name] = sha256(data).hexdigest()
    if not files or files.keys() != entries.keys():
        raise ValueError("Source ZIP is missing tracked files.")
    meta = {"format": "agent-blackbox.source.v1", "commit": commit, "files": files}
    content = (json.dumps(meta, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if len(content) >= MIB:
        raise ValueError("Source manifest too large.")
    record = ZipInfo(prefix + MANIFEST, bundle.infolist()[0].date_time)
    record.compress_type = ZIP_DEFLATED
    bundle.writestr(record, content)
    return files


def export(out: Path | None = None):
    if not (ROOT / ".git").exists():
        raise ValueError("Export requires a full checkout.")
    commit = reviewed_head()
    subprocess.run([sys.executable, "-I", "-B", "acceptance/check_release.py"], cwd=ROOT,
                   env=ENV, check=True, timeout=120)
    entries, folders = tree_entries(commit, git("ls-tree", "--full-tree", "-rlz", commit))
    check_attributes(entries.keys() | folders)
    version = json.loads(git("show", f"{commit}:package.json"))["version"]
    if not isinstance(version, str) or len(version) > 60 or not re.fullmatch(
            r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*)?",
            version):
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
            files = seal_archive(bundle, prefix, commit, entries, folders)
        with ZipFile(archive) as bundle:
            if bundle.testzip() is not None:
                raise ValueError("ZIP verification failed.")
        with archive.open("rb") as src:
            checksum = file_digest(src, "sha256").hexdigest()
        if reviewed_head() != commit:
            raise ValueError("The reviewed source revision changed during export.")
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
