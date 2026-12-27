"""Measure one vault in a temporary offline fixture. No projects or provider processes."""
from __future__ import annotations

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

FILES, UNCHANGED, EDITS = 48, 12, 24


def require(ok):
    if not ok:
        raise ValueError("storage_check")


def record(store, expected):
    path = store / "vault.sqlite3"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        require(db.execute("PRAGMA quick_check").fetchone() == ("ok",))
        entries = dict(db.execute("SELECT digest, size FROM blocks"))
        require(entries == expected)
        versions = db.execute("SELECT count(*) FROM snapshots").fetchone()[0]
        payload = db.execute("SELECT sum(length(compressed)) FROM blocks").fetchone()[0]
    return dict(versions=versions, blocks=len(entries), raw_bytes=sum(entries.values()),
                compressed_bytes=payload,
                library_bytes=sum(p.stat().st_size for p in store.rglob("*") if p.is_file()))


def measure(report):
    require(sys.flags.isolated and sys.flags.dont_write_bytecode)
    require(sys.argv[1:] in ([], ["--packaged-runtime"]))
    packaged = len(sys.argv) > 1
    folder = Path(sys.executable).parent if packaged else Path(__file__).resolve().parents[1]
    if not packaged:
        sys.path.insert(0, str(folder))
    from blackbox.vault import Vault
    sources = folder / "blackbox"
    require(Path(sys.modules[Vault.__module__].__file__).resolve() == sources / "vault.py")
    identity = sha256()
    for path in sorted(sources.rglob("*.py")):
        require(path.resolve(strict=True) == path and not path.is_symlink())
        identity.update(path.relative_to(sources).as_posix().encode() + b"\0")
        identity.update(sha256(path.read_bytes()).digest())
    report.update(mode="packaged-interpreter" if packaged else "source-process",
                  source_sha256=identity.hexdigest(), files=FILES, forced_repeats=UNCHANGED,
                  single_file_edits=EDITS)
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp).resolve() / "sample"
        store = project.parent / "library"
        project.mkdir()
        history = Vault(project, store)
        blocks, manifest, versions = {}, {}, []

        def write(name, data):
            (project / name).write_bytes(data)
            key = sha256(data).hexdigest()
            manifest[name] = key
            blocks[key] = len(data)

        def save(changed):
            snapshot = history.capture("manual", force=True)
            require(snapshot["files"] == FILES and snapshot["changes"] == changed)
            require(history.manifest(snapshot["id"]) == manifest)
            versions.append((snapshot["id"], manifest.copy()))

        report["stage"] = "initial"
        for i in range(FILES):
            content = "".join(f"row_{j:04} = ({j * 17 + i}, {i})\n" for j in range(1200))
            write(f"table{i:02}.py", content.encode("ascii"))
        save(FILES)
        report["initial"] = record(store, blocks)
        report["stage"] = "repeat"
        for _ in range(UNCHANGED):
            require(history.capture() is None)
            save(0)
        report["unchanged"] = record(store, blocks)
        require(report["initial"]["blocks"] == report["unchanged"]["blocks"] == FILES)
        require(report["initial"]["compressed_bytes"] == report["unchanged"]["compressed_bytes"])
        report["stage"] = "changes"
        original = (project / "table00.py").read_bytes()
        for index in range(EDITS):
            write("table00.py", original + f"revision = {index}\n".encode("ascii"))
            save(1)
        # A new checkpoint pointing to earlier content must reuse the original block.
        write("table00.py", original)
        save(1)
        final = record(store, blocks)
        report["final"] = final
        require(final["versions"] == len(versions) == 2 + UNCHANGED + EDITS)
        require(final["blocks"] == FILES + EDITS)
        report["stage"] = "reopen"
        reopened = Vault(project, store)
        for key, wanted in versions:
            require(reopened.manifest(key) == wanted)
        with reopened.reader() as read:
            for key in blocks:
                require(sha256(read(key)).hexdigest() == key)
        report.update(verified_versions=len(versions), verified_blocks=len(blocks),
                      scope="One synthetic text project. Logical file sizes exclude agent workspaces, "
                            "recovery copies, release packages, filesystem allocation and build caches.")
    report.update(stage="complete", result="PASS")


if __name__ == "__main__":
    result = dict(schema="agent-blackbox.storage-growth.v1", result="FAIL", stage="setup")
    try:
        measure(result)
    except Exception as error:
        result["error"] = type(error).__name__
    print(json.dumps(result, indent=2))
    raise SystemExit(int(result["result"] != "PASS"))
