"""Smoke-test a 57c8240 library against the audited runtime in an empty temporary scope.

Only the two exact portable ZIPs used for the Windows tests are accepted. No
account, user-supplied project, real data library, GUI or external agent is opened.
"""
import argparse
from contextlib import contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import stat
import sys
import tempfile
from zipfile import ZipFile

HERE = Path(__file__).absolute().parent
sys.path.insert(0, str(HERE))
from client import Client, require
from run import fingerprint

BASE = ("67d295712ec1c22db6434a841a68e9a1d9369edcd3a24ad90232453b836290d2",
        "2b41a043c3d7f28e5322bfae6ba2ffdeea24cca194e4b0d4802021848c73566c")
AUDIT = ("fc853e22d13acee22c6070d0cb6a940212ebe3e5e567c26c6a638b6583cca892",
         "5626b34c963c4d698db135556b2ecab6b900d7a06fce2fad83596ea0ff8695b6")
PREFIX = "Agent Blackbox/App/resources/runtime/"


def verified_runtime(archive, expected, directory):
    require(not archive.drive.startswith("\\\\") and archive.resolve(strict=True) == archive, "path")
    info = archive.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_size < 200 * 2**20, "package size")
    directory.mkdir()
    with archive.open("rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())), "identity")
        require(file_digest(stream, "sha256").hexdigest() == expected[0], "package hash")
        stream.seek(0)
        with ZipFile(stream) as zipped:
            require(len(zipped.infolist()) == 153, "package inventory")
            for item in zipped.infolist():
                if not item.filename.startswith(PREFIX):
                    continue
                name = item.filename[len(PREFIX):]
                leaf = PurePosixPath(name)
                require(name and leaf.as_posix() == name and not leaf.is_absolute() and ".." not in leaf.parts
                        and not any(c in name for c in (":", "\\")) and not item.is_dir(), "runtime entry")
                target = directory.joinpath(*leaf.parts)
                require(target.resolve().is_relative_to(directory), "target")
                target.parent.mkdir(exist_ok=True, parents=True)
                with target.open("xb") as output:
                    output.write(zipped.read(item))
    require(fingerprint(directory / "blackbox") == expected[1], "runtime digest")
    return directory / "python.exe"


@contextmanager
def session(scope, python, markers):
    service = Client(scope, markers, python)
    try:
        state = service.call("state")
        require(not state["interrupted"] and not any(a["available"] for a in state["agents"]), "agent detection")
        yield service, state["projects"]
    finally:
        service.close()
        require(not service.violations and not service.stderr_lines, "output")


def trial(files, receipt):
    require(os.name == "nt", "Windows only")
    with tempfile.TemporaryDirectory(prefix="abx-transition-") as scratch:
        temp = Path(scratch).resolve(strict=True)
        previous = verified_runtime(files.before.absolute(), BASE, temp / "old")
        current = verified_runtime(files.after.absolute(), AUDIT, temp / "new")
        receipt["stage"] = "fixture"
        scope = temp / "practice"
        folder = scope / "Cafe"
        menu = folder / "Menu.md"
        hours = folder / "sub" / "Hours.md"
        note = folder / "OldNote.md"
        hours.parent.mkdir(parents=True)
        (folder / "empty").mkdir()
        menu.write_bytes(b"Tea 5")
        hours.write_bytes(b"9")
        marker = secrets.token_hex(18)
        note.write_text("DB_PASSWORD=" + "&" + marker, encoding="utf8")
        old_note_sha = sha256(note.read_bytes()).digest()
        receipt["stage"] = "old_capture"
        # The old version admits the synthetic note. Never export or print its value.
        with session(scope, previous, [marker]) as (app, projects):
            require(projects == [], "library not empty")
            protected = app.call("protect", agent="codex", root=str(folder), goal="Cafe revision check")
            key = protected["id"]
            first = protected["latest"]["id"]
            require(sorted(app.call("files", project=key, snapshot=first, saved=True)) ==
                    ["Menu.md", "OldNote.md", "sub/Hours.md"], "old version")
            menu.write_bytes(b"Tea 7")
            hours.write_bytes(b"10")
            app.call("capture", project=key)
            newer = app.call("history", project=key, limit=1)[0]["id"]
            require(first != newer and app.call("runs", project=key) == [], "old history")
        receipt["checks"].append("earlier_runtime_saved_two_versions")
        receipt["stage"] = "new_open"
        with session(scope, current, [marker]) as (app, projects):
            require(len(projects) == 1 and projects[0]["id"] == key and projects[0]["active"], "project")
            ref = dict(project=key, snapshot=first)
            # Move through the saved-only view. Current rules must hide a
            # newly restricted old file while keeping ordinary files visible.
            require(sorted(app.call("files", **ref, saved=True)) == ["Menu.md", "sub/Hours.md"], "new policy")
            app.call("preview", **ref, path="OldNote.md", saved=True, reject=True)
            for version, price in ((first, "Tea 5"), (newer, "Tea 7")):
                require(app.call("preview", project=key, snapshot=version, saved=True,
                                 path="Menu.md")["after"] == price, "prior menu")
            receipt["checks"].append("old_versions_read_newly_sensitive_note_rejected")
            receipt["stage"] = "review"
            edits = app.call("diff", **ref)
            require(sorted(x["path"] for x in edits) == ["Menu.md", "sub/Hours.md"], "selection")
            selected = next(x for x in edits if x["path"] == "Menu.md")
            request = dict(**ref, paths=["Menu.md"], expected={"Menu.md": selected["before"]})
            app.call("restore", reject=True, **request)
            require(menu.read_bytes() == b"Tea 7", "approval")
            receipt["stage"] = "restore"
            restored = app.call("restore", **request, confirmed=True)
            backup = restored["backup"]["id"]
            require(menu.read_bytes() == b"Tea 5" and hours.read_bytes() == b"10", "restore")
            require(sha256(note.read_bytes()).digest() == old_note_sha, "excluded note changed")
            receipt["checks"].append("consent_backup_and_one_file_restore")
        receipt["stage"] = "reopen"
        with session(scope, current, [marker]) as (app, projects):
            require(len(projects) == 1 and projects[0]["id"] == key and projects[0]["active"], "new project")
            history = app.call("history", project=key, saved=True)
            require({first, newer, backup}.issubset(row["id"] for row in history), "history")
            require(app.call("preview", project=key, snapshot=backup, saved=True, path="Menu.md")["after"]
                    == "Tea 7", "backup")
            require(menu.read_bytes() == b"Tea 5" and hours.read_bytes() == b"10"
                    and sha256(note.read_bytes()).digest() == old_note_sha and not app.call("runs", project=key),
                    "reopen")
        receipt["checks"].append("reopened_library_backup_and_untouched_hours")
    receipt.update(stage="complete", result="PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    args = parser.parse_args()
    report = dict(schema="agent-blackbox.upgrade.v1", result="FAIL", stage="archives", checks=[],
                  previous_zip=BASE[0], updated_zip=AUDIT[0], previous_source=BASE[1], updated_source=AUDIT[1],
                  scope="Synthetic library and private IPC with packaged runtimes. No user database or provider. "
                        "Older records remain on disk. This is not a retroactive secret purge.")
    try:
        trial(args, report)
    except Exception as exc:
        trace = exc.__traceback__
        while trace and trace.tb_next and trace.tb_next.tb_frame.f_code.co_filename == __file__:
            trace = trace.tb_next
        report.update(error_class=type(exc).__name__, line=trace.tb_lineno if trace else 0)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["result"] == "PASS" else 1)
