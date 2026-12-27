"""End-to-end fixture scenarios for the release-matched private IPC contract."""

from __future__ import annotations

from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import uuid

from client import Client, isolated_environment, require
from inspection import inspect_storage
from metrics import disk_bytes, sample


def write(path: Path, value: str) -> None:
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(value.encode("utf-8"))


def contents(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def until(probe, message: str, *, timeout: float = 20, interval: float = 0.25):
    deadline = time.monotonic() + timeout
    while True:
        value = probe()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise AssertionError(message)
        time.sleep(interval)


def selection(changes: list[dict]) -> dict:
    return {
        "paths": [change["path"] for change in changes],
        "expected": {change["path"]: change["before"] for change in changes},
    }


def _churn_counts(before: dict, after: dict, actual: dict) -> dict:
    """Count the 26 planned paths, including the two where absence is expected."""
    missing = object()
    counts = {op: dict(before=0, after=0, other=0) for op in ("create", "replace", "delete")}
    for name in before.keys() | after.keys():
        op = "create" if name not in before else "delete" if name not in after else "replace"
        value = actual.get(name, missing)
        match = ("before" if value == before.get(name, missing) else
                 "after" if value == after.get(name, missing) else "other")
        counts[op][match] += 1
    extra = actual.keys() - before.keys() - after.keys()
    # Classification only. A staging-like name proves no ownership and is never ignored.
    staged = [name for name in extra if Path(name).name.startswith(".agent-blackbox-write-")]
    return dict(actions=counts, temporary_names=len(staged), unknown_files=len(extra) - len(staged))


def _churn_tree(project: Path, before: dict, after: dict) -> dict:
    """Observe the synthetic fixture without opening any unplanned files."""
    try:
        known = before.keys() | after.keys()
        actual = {}
        for path in project.rglob("*"):
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                continue
            name = path.relative_to(project).as_posix()
            actual[name] = None
            if (name in known and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                    and not (getattr(info, "st_file_attributes", 0) & 0x400) and info.st_size <= 256):
                with path.open("rb") as stream:
                    actual[name] = stream.read(257).decode("utf-8", errors="replace")
        return _churn_counts(before, after, actual)
    except Exception:
        return {"observation": "unavailable"}


def _churn_copy(data: Path, key: str) -> dict[str, bytes] | None:
    """Never open the original SQLite store with a driver ahead of service replay."""
    try:
        if not re.fullmatch("[0-9a-f]{32}", key):
            return None
        folder = data
        for part in ("", "projects", key, "history"):
            folder /= part
            info = folder.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                return None

        def inventory():
            files = {}
            for name in ("vault.sqlite3", "vault.sqlite3-wal", "vault.sqlite3-journal"):
                try:
                    info = (folder / name).lstat()
                except FileNotFoundError:
                    continue
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or getattr(info, "st_file_attributes", 0) & 0x400):
                    return {}
                files[name] = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)
            return files

        rows = inventory()
        if ("vault.sqlite3" not in rows or "vault.sqlite3-journal" in rows
                or sum(v[-1] for v in rows.values()) > 16 * 1024**2):
            return None
        image = {}
        for name, stamp in rows.items():
            with (folder / name).open("rb") as stream:
                saved = os.fstat(stream.fileno())
                if (saved.st_dev, saved.st_ino, saved.st_size) != (*stamp[:2], stamp[-1]):
                    return None
                image[name] = stream.read(stamp[-1] + 1)
            if len(image[name]) != stamp[-1]:
                return None
        return image if inventory() == rows else None
    except Exception:
        return None


def _churn_pending(base: Path, image: dict[str, bytes] | None) -> dict:
    """Failure-only observation, never a pass criterion. Unknown layouts stay unknown."""
    if image:
        try:
            with tempfile.TemporaryDirectory(dir=base, prefix="churn-observe-") as tmp:
                for name, raw in image.items():
                    (Path(tmp) / name).write_bytes(raw)
                uri = (Path(tmp) / "vault.sqlite3").absolute().as_uri() + "?mode=ro"
                with closing(sqlite3.connect(uri, uri=True, timeout=0)) as db:
                    db.execute("PRAGMA trusted_schema=OFF")
                    db.execute("PRAGMA query_only=ON")
                    journals, = db.execute("SELECT count(*) FROM recovery").fetchone()
                    totals = dict(planned=0, reserved=0, prepared=0, published=0, collision=0,
                                  settled=0, retired=0, unconfirmed=0, unknown=0)
                    for value, in db.execute("SELECT value FROM metadata WHERE key GLOB 'publication-*'"):
                        payload = json.loads(value)
                        state = payload[1]["state"]
                        totals[state if state in totals else "unknown"] += 1
                    return dict(pending=bool(journals or sum(totals.values())),
                                journal_rows=journals, receipt_states=totals)
        except Exception:
            pass
    return {"pending": None}


class Scenarios:
    def __init__(self, base: Path, packaged_python: Path | None, report: dict):
        self.base = base
        self.packaged = packaged_python
        self.report = report
        self.client: Client | None = None
        self.project_a = base / "项目 A"
        self.project_b = base / "Project B"
        self.profile = base / "separate-profile"
        self.probe = base / "probe"
        self.data = base / "data"
        self.markers = [secrets.token_hex(18) for _ in range(11)]
        self.basic_header = b64encode(("fixture:" + secrets.token_hex(18)).encode("ascii")).decode("ascii")
        self.markers.append(self.basic_header)
        for folder in (self.project_a, self.project_b, self.profile, self.probe, self.data):
            folder.mkdir()
        (base / ".acceptance-fixture").touch()

    def call(self, method: str, **params):
        started = time.monotonic()
        try:
            return self.client.call(method, **params)
        finally:
            if "soak" in self.report and method in ("history", "preview"):
                elapsed = round(time.monotonic() - started, 4)
                calls = self.report.setdefault("ipc_observation", {})
                row = calls.setdefault(method, {"calls": 0, "max_s": 0, "over_5s": 0})
                row["calls"] += 1
                row["over_5s"] += int(elapsed > 5)
                if elapsed >= row["max_s"]:
                    row["max_s"] = elapsed
                    row["end_unix_s"] = int(time.time())

    def boot(self) -> dict:
        self.client = Client(self.base, self.markers, self.packaged)
        return self.call("state")

    def close(self, crash=False, *, lost_parent=False) -> None:
        if self.client:
            child, self.client = self.client, None
            try:
                child.close(crash=crash, lost_parent=lost_parent)
            finally:
                self.report["stderr_lines"] += child.stderr_lines
                if child.timeout_diagnostic is not None or child.forced_cleanup:
                    self.report["cleanup_observation"] = {
                        "timeout": child.timeout_diagnostic,
                        "forced_by_harness": child.forced_cleanup,
                        "child_return_code": child.child.poll(),
                    }

    def latest(self, project: str) -> dict:
        rows = self.call("history", project=project, limit=1)
        return rows[0] if rows else {}

    def protect(self, root: Path, goal: str, *, label: str = "Default", profile=None,
                response_timeout: int = 30, agent: str = "codex") -> str:
        result = self.call("protect", root=str(root), agent=agent, goal=goal,
                           response_timeout=response_timeout,
                           profile_label=label, profile=str(profile) if profile else None)
        require(result["active"], "protection did not become active")
        until(lambda: self.latest(result["id"]), "no initial snapshot recorded")
        return result["id"]

    def initial_capture(self):
        state = self.boot()
        require(not state["projects"], "isolated data directory was not empty")
        require({"codex", "claude", "gemini", "antigravity"}.issubset({a["id"] for a in state["agents"]}),
                "provider capability discovery missed an agent")
        require({"claude", "antigravity"}.issubset(state["blocked_agents"]),
                "an unapproved integration was enabled in a new library")
        write(self.project_a / "answer.py", "value = 1\n")
        write(self.project_a / "子目录" / "説明.md", "初版\n")
        write(self.project_a / ".env.local", f"OPAQUE={self.markers[0]}\n")
        write(self.project_a / "auth.json", json.dumps({"part": self.markers[1]}))
        write(self.project_a / "settings.py", 'password = "' + self.markers[2] + '"\n')
        write(self.project_a / "report.txt", "ghp_" + self.markers[3])
        write(self.profile / "auth.json", json.dumps({"opaque": self.markers[1]}))
        write(self.project_b / "answer.py", "value = 500\n")
        if git := shutil.which("git"):
            subprocess.run([git, "init", "--quiet", "-b", "fixture", str(self.project_a)],
                           env=isolated_environment(self.base), check=True, capture_output=True)
        start = time.monotonic()
        self.a = self.protect(self.project_a, "Prepare the amber module")
        self.report["first_protection_seconds"] = round(time.monotonic() - start, 3)
        self.initial = self.latest(self.a)
        require(self.initial["files"] == 2, "snapshot included an excluded file or lost a source file")
        require(self.initial["skipped"] >= 4, "expected exclusions missing from status")
        if git:
            info = self.initial["git"]
            require(info.get("available") and info.get("branch") == "fixture" and info.get("dirty") is True,
                    "Git evidence missing on a newly initialized repository")
        self.report["git_fixture"] = "empty Git repository, no commits" if git else "unavailable"
        self.b = self.protect(self.project_b, "Prepare the indigo module")
        require(self.a != self.b, "two projects received the same ID")
        self.call("add_note", project=self.a, kind="decision",
                  text="Prefer the amber branch. Authorization: Bearer " + self.markers[4])
        self.call("add_note", project=self.b, kind="request", text="Indigo review only")

    def private_roots(self):
        cases = (".ssh", ".aws", ".config/gcloud", ".git", ".secrets",
                 ".codex/sessions/archive", ".claude/projects/old", ".gemini/tmp/app/chats",
                 ".antigravity", ".antigravity-cli", ".antigravity-server", ".gemini/antigravity-cli")
        original = self.call("state")
        for name in cases:
            path = self.base / "ordinary" / name
            write(path / "notes.md", "private fixture\n")
            self.call("protect", agent="codex", root=str(path), reject=True)
        before = {r["id"] for r in original["projects"]}
        after = {r["id"] for r in self.call("state")["projects"]}
        require(before == after, "an excluded folder left unexpected project metadata")
        self.report["excluded_roots"] = len(cases)

    def process_boundary(self):
        self.client.check_exclusive_access()
        for frame in (
            b"[]", b"{", b"\xff", b'{"id":"\\ud800","method":"state"}',
            b'{"id":0,"method":"state","method":"state"}',
            b'{"id":true,"method":"state"}',
            b'{"id":NaN,"method":"state"}',
            b'{"id":"a\\r\\nb","method":"state"}',
            b'{"id":1,"method":"settings","params":{"fields":{"tray":false,"tray":true}}}',
            b'{"id":1,"method":"state","params":{"unused":Infinity}}',
            b'{"id":1,"method":"state","params":' + b'[' * 1100 + b']' * 1100 + b'}',
            b"x" * (2 * 1024 * 1024 + 2),
        ):
            self.client.assert_frame_rejected(frame)
        current = self.call("state")
        require({p["id"] for p in current["projects"]} == {self.a, self.b},
                "valid requests stopped working after a refused startup or malformed input")

    def changed_folder(self):
        selected = self.base / "selected"
        original = self.base / "selected-original"
        write(selected / "input.py", "original = True\n")
        project = self.protect(selected, "Pin a selected local directory")
        snapshot = self.latest(project)["id"]
        self.call("pause", project=project)
        require(selected.resolve().parent == original.resolve().parent == self.base,
                "invalid temporary fixture location")
        selected.rename(original)
        write(selected / "input.py", "other_project = True\n")
        self.call("resume", project=project, reject=True)
        self.call("restore", project=project, snapshot=snapshot, paths=["input.py"],
                  expected={"input.py": sha256((selected / "input.py").read_bytes()).hexdigest()},
                  confirmed=True, reject=True)
        require(contents(selected / "input.py") == "other_project = True\n",
                "recovery overwrote a different directory with the original name")
        require(contents(original / "input.py") == "original = True\n",
                "the selected fixture was damaged by directory replacement")

    def rescue_copy(self, *, missing: bool):
        """Exercise only a fresh project inside run.py's disposable directory."""
        label = "RescueMoved" if missing else "RescuePresent"
        scope = self.base / label
        require((self.base / ".acceptance-fixture").is_file() and scope.parent == self.base,
                "missing disposable rescue fixture")
        scope.mkdir()
        root, profile, output = scope / "Original", scope / "Profile", scope / "New copies"
        for folder in (root, profile, output):
            folder.mkdir()
        # Exceed the visible path sample. An omitted preview row is still part
        # of the saved snapshot. A private or later file is not.
        protected = {f"src/unit_{i:02}.py": f"value = {i}\n".encode() for i in range(41)}
        protected["main.py"] = b"version = 1\r\n"
        protected["src/说明.md"] = "保留原文\n".encode("utf-8")
        private = {".env.local": ("OPAQUE=" + self.markers[0]).encode(),
                   "credentials.json": json.dumps({"hidden": self.markers[1]}).encode()}
        (root / "src").mkdir()
        (root / "empty").mkdir()
        for name, data in {**protected, **private}.items():
            (root / name).write_bytes(data)

        self.call("add_profile", agent="codex", profile=str(profile), label=label)
        key = self.protect(root, "Recover only the captured files", profile=profile, label=label)
        original = self.latest(key)
        ref = {"project": key, "snapshot": original["id"]}
        expected = sorted(protected)
        require(self.call("files", **ref) == expected and original["skipped"] >= len(private),
                "private or missing files in the initial rescue manifest")
        self.call("pause", project=key)
        current = {**protected, **private, "main.py": b"version = 2\n", "new.txt": b"later\n"}
        for name in ("main.py", "new.txt"):
            (root / name).write_bytes(current[name])

        def inspect(folder, files):
            require(folder.is_relative_to(scope) and folder.resolve(strict=True) == folder
                    and not folder.is_symlink() and not folder.is_junction(),
                    "rescue fixture escaped its temporary scope")
            entries = {}
            pending = [folder]
            while pending:
                for path in pending.pop().iterdir():
                    require(not path.is_symlink() and not path.is_junction(), "a rescued entry was linked")
                    name = path.relative_to(folder).as_posix()
                    if path.is_dir():
                        require(name in {"empty", "src"}, "unexpected rescued folder")
                        pending.append(path)
                        entries[name] = None
                    else:
                        require(name in files and path.stat().st_nlink == 1 and path.read_bytes() == files[name],
                                "a recovered file was added, modified or linked unexpectedly")
                        info = path.stat()
                        entries[name] = (info.st_ino, info.st_mtime_ns)
            require(set(entries) == set(files) | {"empty", "src"}, "unexpected rescue tree")
            return entries

        initial_state = inspect(root, current)
        live = root
        if missing:
            live = scope / "Moved"
            require(root.parent == live.parent == scope and not os.path.lexists(live),
                    "invalid temporary rescue move")
            root.rename(live)
            self.close()
            self.boot()
            self.call("history", project=key, reject=True)
            self.call("files", **ref, reject=True)
            self.call("diff", **ref, saved=True, reject=True)
            require(not os.path.lexists(root), "viewing missing project history recreated its root")
        history = self.call("history", project=key, saved=True)
        require(history and history[0]["id"] == ref["snapshot"]
                and self.call("files", **ref, saved=True) == expected,
                "saved inventory was unavailable independently of the original path")
        def saved_preview():
            for name in ("main.py", "src/说明.md"):
                saved = self.call("preview", **ref, path=name, saved=True)
                require(saved["before"] is None and saved["before_hash"] is None
                        and saved["after_hash"] == sha256(protected[name]).hexdigest()
                        and saved["after"].encode() == protected[name],
                        "saved-only preview differed from the first snapshot")
            for name in (".env.local", "credentials.json", "new.txt"):
                self.call("preview", **ref, path=name, saved=True, reject=True)
        saved_preview()
        if missing:
            require(not os.path.lexists(root), "browsing a saved file recreated the original folder")
        for forbidden in (live, profile, self.data):
            self.call("rescue_preview", **ref, parent=str(forbidden), reject=True)

        def preview(parent):
            plan = self.call("rescue_preview", **ref, parent=str(parent))
            path = Path(plan["destination"])
            require(path.is_absolute() and path.parent == parent and parent.parent == scope
                    and path.name not in ("", ".", "..") and not os.path.lexists(path)
                    and not any(parent.iterdir()), "preview wrote files or selected an unexpected folder")
            require(plan["snapshot"] == ref["snapshot"] and plan["files"] == len(protected)
                    and plan["bytes"] == sum(map(len, protected.values())) and plan["directories"] == 2
                    and plan["skipped"] == original["skipped"] and plan["paths"] == expected[:40]
                    and plan["paths_omitted"] == len(protected) - 40 and plan["proof"],
                    "preview did not describe the complete historical selection")
            return plan

        pending = preview(output)
        self.call("rescue_save", **ref, proof=pending["proof"], reject=True)
        self.call("rescue_save", **ref, proof="unreviewed", confirmed=True, reject=True)
        require(not any(output.iterdir()), "a rescue wrote files without a current confirmed plan")
        occupied = scope / "Occupied"
        occupied.mkdir()
        pending = preview(occupied)
        conflict = Path(pending["destination"])
        conflict.mkdir()
        write(conflict / "keep.txt", "user edit\n")
        self.call("rescue_save", **ref, proof=pending["proof"], confirmed=True, reject=True)
        require(list(occupied.iterdir()) == [conflict] and list(conflict.iterdir()) == [conflict / "keep.txt"]
                and contents(conflict / "keep.txt") == "user edit\n", "an occupied rescue folder changed")

        plan = preview(output)
        submit = {**ref, "proof": plan["proof"], "confirmed": True}
        result = self.call("rescue_save", **submit)
        rescued = Path(plan["destination"])
        require(result == {**plan, "proof": ""}, "rescue receipt differed from its reviewed destination")
        rescued_state = inspect(rescued, protected)
        self.call("rescue_save", **submit, reject=True)
        require(list(output.iterdir()) == [rescued] and inspect(rescued, protected) == rescued_state,
                "replaying a confirmed rescue rewrote or duplicated the copy")
        if missing:
            require(not os.path.lexists(root), "saving a copy recreated the original folder")
            root.mkdir()
            write(root / "main.py", "unrelated = True\n")
            saved_preview()
            self.call("rescue_preview", **ref, parent=str(root), reject=True)
            self.call("restore", **ref, paths=["main.py"], saved=True, confirmed=True, reject=True,
                      expected={"main.py": sha256((root / "main.py").read_bytes()).hexdigest()})
            require(self.call("files", **ref, saved=True) == expected
                    and list(root.iterdir()) == [root / "main.py"]
                    and contents(root / "main.py") == "unrelated = True\n",
                    "the replacement project was adopted or changed")
        require(inspect(live, current) == initial_state and not any(profile.iterdir()),
                "rescue changed the original files or the account folder")
        self.report.setdefault("rescue", {})["missing" if missing else "present"] = {
            "files_verified": len(protected), "skipped": plan["skipped"],
            "saved_preview_present_or_missing": True, "saved_preview_with_replacement": True if missing else None,
            "paths_outside_preview": plan["paths_omitted"], "directories_verified": 2,
        }

    def simultaneous_edits(self):
        self.b_initial = self.latest(self.b)["id"]
        start = time.monotonic()
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(write, self.project_a / "answer.py", "value = 2\n")
            second = pool.submit(write, self.project_b / "answer.py", "value = 501\n")
            first.result()
            second.result()
        until(lambda: self.latest(self.a).get("id") != self.initial["id"]
              and self.latest(self.b).get("id") != self.b_initial,
              "one or both projects missed a concurrent edit")
        self.report["both_autosaved_seconds"] = round(time.monotonic() - start, 3)
        require(not self.call("pause", project=self.b)["active"], "project remained active after pause")
        last = self.latest(self.b)["id"]
        write(self.project_b / "answer.py", "value = 502\n")
        # Observe several automatic cycles using a change in the other project.
        start = time.monotonic()
        (self.project_a / "子目录" / "説明.md").unlink()
        write(self.project_a / "added.py", "new = True\n")
        self.call("capture", project=self.a)
        time.sleep(max(0.0, 9.0 - (time.monotonic() - start)))
        require(self.latest(self.b)["id"] == last, "paused project silently captured changes")
        require(self.call("resume", project=self.b)["active"], "resume left protection disabled")
        until(lambda: self.latest(self.b).get("id") != last, "resume failed to capture a pending edit")
        self.call("diff", reject=True, project=self.b, snapshot=self.initial["id"])

    def restore_review(self):
        options = {"project": self.a, "snapshot": self.initial["id"]}
        rows = self.call("diff", **options)
        by_path = {row["path"]: row for row in rows}
        expected_kinds = {"answer.py": "modified", "added.py": "deleted", "子目录/説明.md": "added"}
        require({key: row["kind"] for key, row in by_path.items()} == expected_kinds,
                "preview did not describe the actual restore impact")
        code = self.project_a / "answer.py"
        preview = self.call("preview", path="answer.py", **options)
        require(preview["before"] == "value = 2\n" and preview["after"] == "value = 1\n",
                "content preview had an incorrect direction")
        require(by_path["answer.py"]["before"] == sha256(code.read_bytes()).hexdigest(),
                "preview did not pin the current file hash")
        selected = selection([by_path["answer.py"]])
        self.call("restore", reject=True, **options, **selected)
        self.call("restore", reject=True, **options, **selected, confirmed="false")
        require(contents(code) == "value = 2\n", "restore ran without explicit confirmation")
        outside = self.base / "outside.py"
        write(outside, "keep = True\n")
        self.call("restore", reject=True, **options, confirmed=True,
                  paths=["../outside.py"], expected={"../outside.py": sha256(outside.read_bytes()).hexdigest()})
        require(contents(outside) == "keep = True\n", "restore wrote outside the project")
        rows = self.call("diff", **options)
        write(code, "value = 3\n")
        self.call("restore", reject=True, **options, **selection(rows), confirmed=True)
        require(contents(code) == "value = 3\n" and (self.project_a / "added.py").exists()
                and not (self.project_a / "子目录" / "説明.md").exists(),
                "stale preview modified at least one file")
        current = self.call("diff", **options)
        keep = [change for change in current if change["kind"] != "deleted"]
        result = self.call("restore", **options, **selection(keep), confirmed=True)
        require(result["restored"] == 2 and contents(code) == "value = 1\n",
                "selected code was not restored")
        require(contents(self.project_a / "子目录" / "説明.md") == "初版\n" and
                contents(self.project_a / "added.py") == "new = True\n",
                "selective restore changed the wrong subset")
        backup = result["backup"]["id"]
        before = self.call("preview", project=self.a, snapshot=backup, path="answer.py")
        require(before["after"] == "value = 3\n", "safety backup missed the pre-restore edit")
        undo = self.call("diff", project=self.a, snapshot=backup)
        self.call("restore", project=self.a, snapshot=backup, **selection(undo), confirmed=True)
        require(contents(code) == "value = 3\n" and not (self.project_a / "子目录" / "説明.md").exists(),
                "restoring the safety backup did not recover pre-restore contents")
        require(contents(self.project_b / "answer.py") == "value = 502\n", "another project changed")
        require(self.markers[0] in contents(self.project_a / ".env.local"), "private file was modified")

    def profiles(self):
        self.call("protect", reject=True, root=str(self.data), agent="codex")
        self.call("add_profile", reject=True, agent="codex", label="Nested",
                  profile=str(self.project_a))
        self.call("add_profile", agent="codex", label="Second", profile=str(self.profile))
        self.call("protect", reject=True, root=str(self.profile), agent="codex")
        self.alternate = self.protect(self.project_a, "Keep the cobalt task isolated",
                                      label="Second", profile=self.profile)
        require(self.alternate != self.a, "distinct profile scopes were merged")
        self.call("add_note", project=self.alternate, kind="note", text="Cobalt architecture check")
        for project, own, excluded in (
            (self.a, "amber", ("cobalt", "indigo")),
            (self.b, "indigo", ("amber", "cobalt")),
            (self.alternate, "cobalt", ("indigo", "amber")),
        ):
            exported = self.call("packet", project=project, target="claude", language="en")
            packet = exported["json"].lower()
            observed = json.dumps(self.call("events", project=project)).lower()
            require(own in packet and own in observed, "profile lost its own notes")
            require(all(label not in packet and label not in observed for label in excluded),
                    "another project or profile leaked into a packet or event history")
        self.call("pause", project=self.alternate)

    def lifecycle(self):
        fields = {"constraints": "Keep the public interface stable",
                  "architecture": "Two local source modules", "next_steps": "Review the new module"}
        edited = self.call("edit", project=self.a, fields=fields)
        require(all(edited[k] == v for k, v in fields.items()), "project memory edit was not saved")
        self.call("archive", project=self.alternate, reject=True)
        self.call("archive", project=self.alternate, confirmed=True)
        entry = next(p for p in self.call("state")["projects"] if p["id"] == self.alternate)
        require(entry["archived"] and not entry["active"], "archive did not stop observation")
        returned = self.call("unarchive", project=self.alternate)
        require(not returned["archived"], "archived project was not restored")
        require("Cobalt architecture check" in json.dumps(self.call("events", project=self.alternate)),
                "archive/unarchive discarded project memory")
        self.call("pause", project=self.alternate)
        self.call("remove_profile", agent="codex", profile=str(self.profile), confirmed=True, reject=True)
        require(self.call("settings", fields={"language": "en"})["language"] == "en",
                "language did not change")
        require(self.call("settings", fields={"language": "zh"})["language"] == "zh",
                "language could not be switched back")
        self.call("start", project=self.a, agents=[{"id": "codex", "label": "Default", "profile": None}],
                  goal="No consent for provider calls", reject=True)
        require(not self.call("runs", project=self.a), "unconfirmed agent launch created queued work")

    def _log(self, location: Path, project: Path, session: str) -> None:
        meta = {"type": "session_meta", "payload": {"id": session, "cwd": str(project)}}
        ask = {"type": "event_msg", "payload": {"type": "user_message", "message": "Find the amber test"}}
        claim = {"type": "event_msg", "payload": {"type": "agent_message", "message": "Claimed all tests pass"}}
        secret = {"type": "event_msg", "payload": {
            "type": "user_message", "message": "temporary password=" + self.markers[5]}}
        rows = [dict(row, timestamp="2026-01-01T10:00:00.000Z") for row in (meta, ask, claim, secret)]
        write(location, "".join(json.dumps(row) + "\n" for row in rows))

    def link_fixture(self):
        session = str(uuid.uuid4())
        path = self.profile / "sessions" / "2026" / "01" / "01" / f"rollout-2026-01-01T10-00-00-{session}.jsonl"
        self._log(path, self.project_b, session)
        self.call("link_session", reject=True, project=self.alternate, log=str(path), confirmed=True)
        self._log(path, self.project_a, session)
        self.call("link_session", reject=True, project=self.alternate, log=str(path))
        self.call("link_session", reject=True, project=self.a, log=str(path), confirmed=True)
        for relative in ("export.jsonl", "archive/old-export.jsonl"):
            exported = self.profile / relative
            self._log(exported, self.project_a, str(uuid.uuid4()))
            self.call("link_session", reject=True, project=self.a, log=str(exported), confirmed=True)
        self.call("resume", project=self.alternate)
        self.call("link_session", project=self.alternate, log=str(path), confirmed=True)
        events = until(
            lambda: [e for e in self.call("events", project=self.alternate)
                     if e["text"] in {"Find the amber test", "Claimed all tests pass"}],
            "no recorded events from an authorized synthetic log",
        )
        require({(row["kind"], row["text"]) for row in events} == {
            ("request", "Find the amber test"), ("claim", "Claimed all tests pass")},
            "user input or an unverified agent claim was misclassified")
        require("Claimed all tests pass" not in json.dumps(self.call("events", project=self.a)),
                "linked transcript crossed a profile boundary")
        record = json.dumps({"timestamp": "2026-01-01T10:01:00Z", "type": "event_msg",
                             "payload": {"type": "user_message", "message": "Track a new request"}})
        with path.open("a", encoding="utf-8") as log:
            log.write(record[:20])
        time.sleep(3.5)
        with path.open("a", encoding="utf-8") as log:
            log.write(record[20:] + "\n")
        until(lambda: "Track a new request" in json.dumps(self.call("events", project=self.alternate)),
              "completing an interrupted JSON line did not produce a new event")
        updated = self.call("events", project=self.alternate)
        require(sum(e["text"] == "Find the amber test" for e in updated) == 1,
                "rereading an appended transcript duplicated an earlier event")
        self.call("unlink_session", project=self.alternate)
        self.call("pause", project=self.alternate)

    def additional_adapters(self):
        # Independent provider formats under temporary account roots. No login,
        # provider launch, credential read or network communication is expected.
        sid = str(uuid.uuid4())
        claude_root = self.base / "claude-fresh"
        claude_log = claude_root / "projects" / "project" / f"{sid}.jsonl"
        common = {"sessionId": sid, "cwd": str(self.project_a), "type": "user"}
        rows = [
            {**common, "message": {"content": "Check the copper parser"}},
            {**common, "isMeta": True, "message": {"content": self.markers[6]}},
            {**common, "type": "assistant", "message": {"content": [
                {"type": "thinking", "thinking": self.markers[6]},
                {"type": "tool_use", "name": "Read", "id": "private", "input": {"file_path": "input"}},
                {"type": "tool_use", "name": "Bash", "id": "local", "input": {"command": "pytest -q"}},
            ]}},
            {**common, "message": {"content": [
                {"type": "tool_result", "tool_use_id": "private", "content": self.markers[7]},
                {"type": "tool_result", "tool_use_id": "local", "content": "1 passed"},
            ]}},
            {**common, "type": "assistant", "message": {"content": "Copper complete"}},
        ]
        write(claude_log, "".join(json.dumps(item) + "\n" for item in rows))
        sid = str(uuid.uuid4())
        gemini_root = self.base / "gemini-fresh"
        gemini_log = gemini_root / ".gemini" / "tmp" / "project" / "chats" / f"session-2026-{sid[:8]}.json"
        document = {
            "sessionId": sid, "projectHash": sha256(str(self.project_a).encode()).hexdigest(),
            "messages": [
                {"type": "user", "id": "1", "content": [{"text": "Check the silver parser"}]},
                {"type": "gemini", "id": "2", "content": [{"text": self.markers[8], "thought": True},
                                                          {"text": "Silver complete"}],
                 "thoughts": [{"description": self.markers[8]}],
                 "toolCalls": [{"name": "run_shell_command", "id": "3", "args": {"command": "npm test"},
                                "status": "error", "result": [
                                    {"functionResponse": {"response": {"output": "Build failed"}}}]}]},
            ],
        }
        write(gemini_log, json.dumps(document))
        profiles = [
            ("claude", claude_root, claude_log, "copper", "silver", "test"),
            ("gemini", gemini_root, gemini_log, "silver", "copper", "error"),
        ]
        for agent, folder, log, local, foreign, outcome in profiles:
            self.call("add_profile", agent=agent, label="Studio", profile=str(folder))
            project = self.protect(self.project_a, "Check the chosen local transcript",
                                   profile=folder, agent=agent, label="Studio")
            self.call("link_session", project=project, log=str(log), confirmed=True)
            records = self.call("events", project=project)
            require({"request", "claim", "command", outcome} <= {r["kind"] for r in records},
                    "provider-specific event classification is incomplete")
            brief = self.call("packet", project=project, target="codex", language="en")
            text = brief["json"].lower()
            require(local in text and foreign not in text and "find the amber test" not in text,
                    "provider sessions for a shared folder crossed account scopes")
            self.call("unlink_session", project=project)
            self.call("pause", project=project)
        base = self.call("packet", project=self.a, target="claude", language="en")["json"].lower()
        require("copper" not in base and "silver" not in base, "provider log leaked to the source profile")

    def experimental_provider_boundaries(self):
        # Check project-only handling and a portable brief without starting
        # a CLI, parsing a native Antigravity log, or probing any proxy.
        provider = "antigravity"
        goal = "Review the violet handoff"
        key = self.protect(self.project_b, goal, agent=provider)
        require(key != self.b, "provider-specific project reused an existing project ID")
        packet = self.call("packet", project=key, target="codex", language="en")
        require(packet["packet"]["project"]["agent"] == provider and goal in packet["markdown"],
                "experimental project lost its agent or goal in the export")
        target = self.call("packet", project=self.a, target=provider, language="en")
        checked = self.call("inspect_packet", text=target["json"], language="en")
        require(checked["packet"]["target"] == provider and goal not in target["json"],
                "experimental handoff lost its target or crossed project scopes")
        self.call("session_directory", project=key, reject=True)
        self.call("add_profile", agent=provider, label="Unsupported", profile=str(self.probe), reject=True)
        self.call("pause", project=key)
        require(provider in self.call("state")["blocked_agents"], "project-only operations enabled provider use")

    def bounded_context(self):
        root, profile = self.base / "bounded-context", self.base / "bounded-profile"
        write(root / "calendar.py", "months = 12\n")
        sid = str(uuid.uuid4())
        log = profile / "sessions" / "2026" / f"rollout-2026-01-01T00-00-00-{sid}.jsonl"
        goal = "Build an offline calendar"
        decision = "Retain leap year support"
        updates = 4100
        rows = [
            {"type": "session_meta", "payload": {"id": sid, "cwd": str(root)}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": goal}},
        ]
        rows.extend({"type": "event_msg", "payload": {
            "type": "agent_message", "message": f"Generated update {i}"}
        } for i in range(1, updates + 1))
        write(log, "".join(json.dumps(row) + "\n" for row in rows))
        self.call("add_profile", agent="codex", label="Archive", profile=str(profile))
        key = self.protect(root, "", label="Archive", profile=profile)
        self.call("add_note", project=key, kind="decision", text=decision)
        current = self.call("link_session", project=key, log=str(log), confirmed=True)
        require(current.get("session_partial"), "truncated transcript reported complete coverage")
        self.call("unlink_session", project=key)
        self.call("pause", project=key)
        self.close()
        state = self.boot()
        entry = next(p for p in state["projects"] if p["id"] == key)
        require(not entry["session_linked"] and not entry["session_native"],
                "reopening a detached fixture incorrectly promised native resume")
        events = []
        for offset in range(0, entry["events"], 750):
            events.extend(self.call("events", project=key, limit=750, offset=offset))
        require(0 < len(events) == entry["events"] == len({e["id"] for e in events})
                and len(events) < updates + 2, "history boundaries or deduplication were inconsistent")
        require(events[-1]["text"] == decision and events[-2]["text"] == goal,
                "the first request or local decision was lost from the library")
        view = self.call("packet", project=key, target="claude", language="en")
        packet = view["packet"]
        require(packet["project"]["goal"] == goal and goal in view["markdown"],
                "a long transcript lost the original task in a detached handoff")
        require(decision in view["json"], "the sole early decision was missing from the bounded handoff")
        require(f"Generated update {updates}" in view["json"],
                "recent progress was missing from the bounded handoff")
        require(packet["coverage"]["events_omitted"] + len(packet["events"]) == len(events),
                "handoff did not account for omitted local history")
        self.report["bounded_history"] = {
            "fixture_events": updates + 1, "manual_decisions": 1, "library_events": len(events),
            "exported_events": len(packet["events"]), "session_partial": current["session_partial"],
            "earlier_decision_in_export": decision in view["json"],
        }

    def review_required(self):
        options = {"project": self.b, "snapshot": self.b_initial}
        target = self.project_b / "answer.py"
        before = target.read_bytes()
        # Knowledge of a current hash is not consent to apply an unseen diff.
        self.call("restore", **options, paths=[target.name], confirmed=True, reject=True,
                  expected={target.name: sha256(before).hexdigest()})
        reviewed = self.call("diff", **options)
        require(len(reviewed) == 1 and reviewed[0]["path"] == target.name,
                "missing review fixture")
        self.close()
        self.boot()
        self.call("restore", **options, **selection(reviewed), confirmed=True, reject=True)
        require(target.read_bytes() == before, "stale review from a previous process authorized writes")

    def argument_and_path_boundaries(self):
        # These characters need quoting for many shells. They must remain data in
        # the service, even when Git status reads a project with punctuation.
        root = self.base / "客户 A & B (100%) [qa] + O'Hara"
        names = ["--offline.py", "draft & final.py", "café 中文.md", "nested/(test).txt"]
        for index, name in enumerate(names):
            write(root / name, f"original {index}\n")
        outer = self.base / "not-selected.txt"
        write(outer, self.markers[9])
        os.link(outer, root / "linked.txt")
        if git := shutil.which("git"):
            subprocess.run([git, "init", "--quiet", "-b", "fixture", str(root)],
                           env=isolated_environment(self.base), check=True, capture_output=True)
        goal = '--example "quoted text" & 100% (A + B) ! [draft]\n保留原始换行'
        project = self.protect(root, goal)
        saved = self.latest(project)
        options = {"project": project, "snapshot": saved["id"]}
        require(set(self.call("files", **options)) == set(names),
                "unusual source names were lost or an external hardlink entered the project")
        if git:
            require(saved["git"].get("dirty") is True, "Git did not inspect a punctuated working directory")
        events = self.call("events", project=project)
        require(any(row["text"] == goal for row in events), "literal goal data changed during transport")
        for path in ["../not-selected.txt", "./--offline.py", "--offline.py:stream", "NUL", "CON.txt",
                     "AUX", "LPT1.log", "nested/../draft & final.py", "nested//(test).txt",
                     "nested\\(test).txt", "nested/(test).txt.", str(outer), "linked.txt"]:
            self.call("preview", **options, path=path, reject=True)
        for name in names:
            write(root / name, "temporary\n")
        changes = self.call("diff", **options)
        require({change["path"] for change in changes} == set(names), "ambiguous restore scope")
        self.call("restore", **options, **selection(changes), confirmed=True)
        require(all(contents(root / name) == f"original {index}\n" for index, name in enumerate(names)),
                "a file with punctuation did not restore exactly")
        require(contents(outer) == self.markers[9], "a linked file changed outside the selected folder")
        self.call("pause", project=project)

    def import_export(self):
        packet = self.call("packet", project=self.a, target="claude", language="en")
        require(json.loads(packet["json"]) == packet["packet"], "JSON export differs from preview")
        require("amber" in packet["markdown"].lower(), "brief omitted the source goal")
        require(self.base.name not in packet["json"] and self.base.name not in packet["markdown"],
                "absolute fixture path reached the handoff")
        self.call("inspect_packet", text=packet["json"])
        copy = self.base / "transfer.json"
        write(copy, "\ufeff" + packet["json"])
        require(self.call("inspect_file", file=str(copy))["packet"] == packet["packet"],
                "file import changed the checked packet")
        require(self.call("validate_export", format="json", text=packet["json"]) == packet["json"],
                "export validation changed the canonical packet")
        chinese = self.call("packet", project=self.a, target="claude", language="zh")
        for rendered in (packet["markdown"], chinese["markdown"]):
            require(self.call("validate_export", format="md", text=rendered).strip() == rendered.strip(),
                    "export validation changed the rendered brief")
        self.call("validate_export", reject=True, format="md", text="password=" + self.markers[10])
        self.call("validate_export", reject=True, format="exe", text=packet["json"])
        self.call("inspect_file", reject=True, file=str(self.profile / "auth.json"))
        self.call("inspect_file", reject=True, file="transfer.json")
        linked = self.base / "linked.json"
        os.link(copy, linked)
        self.call("inspect_file", reject=True, file=str(linked))
        large = self.base / "oversize.json"
        write(large, " " * (262144 + 1))
        self.call("inspect_file", reject=True, file=str(large))
        future = dict(packet["packet"], version="9000.0")
        for text in ("{", json.dumps(future), '{"format":"x","format":"y"}'):
            self.call("inspect_packet", reject=True, text=text)
        before = self.call("events", project=self.b)
        self.call("import_packet", reject=True, project=self.b, text=packet["json"])
        self.call("import_packet", reject=True, project=self.b, text=json.dumps(future), confirmed=True)
        invalid = []
        for paths in (["../escape.txt"], ["file.txt:other"], ["NUL"],
                      ["café.txt", "cafe\u0301.txt"], ["FILE.py", "file.py"]):
            patch = json.loads(packet["json"])
            patch["snapshot"]["paths"] = paths
            invalid.append(json.dumps(patch))
        for field, content in (
            ("events", [packet["packet"]["events"][0]] * 2),
            ("extensions", {"example.password": self.markers[10]}),
            ("extensions", {"example.comment": "x" * 241}),
            ("extensions", {"example.comment": "\x00"}),
            ("extensions", {"example.comment": "https://viewer:" + self.markers[10] + "@example.invalid"}),
            ("extensions", {"example.comment": "user --password " + self.markers[10]}),
            ("extensions", {"__proto__": "extra"}),
            ("coverage", dict(packet["packet"]["coverage"], redacted_values=True)),
        ):
            patch = dict(packet["packet"])
            patch[field] = content
            invalid.append(json.dumps(patch))
        invalid.extend([packet["json"] + " " * 262144, packet["json"] + packet["json"]])
        for i, text in enumerate(invalid):
            try:
                self.call("inspect_packet", reject=True, text=text)
                self.call("import_packet", reject=True, project=self.b, text=text, confirmed=True)
            except AssertionError as exc:
                raise AssertionError(f"unsafe input variant {i} was mishandled") from exc
        self.report["invalid_packet_variants_rejected"] = len(invalid)
        require(self.call("events", project=self.b) == before, "rejected import altered project events")
        self.call("import_packet", project=self.b, text=packet["json"], confirmed=True)
        require("amber" in json.dumps(self.call("events", project=self.b)).lower(),
                "authorized recipient did not receive the handoff")
        require(contents(self.project_b / "answer.py") == "value = 502\n",
                "import executed or replaced project code")

    def changed_profile(self):
        key = self.alternate
        old = self.base / "saved-profile"
        require(self.profile.resolve(strict=True).parent == old.resolve().parent == self.base
                and not old.exists(), "unsafe replacement test target")
        self.profile.rename(old)
        self.profile.mkdir()
        try:
            self.call("protect", root=str(self.project_a), agent="codex", profile=str(self.profile),
                      profile_label="Second", goal="New account at old location", reject=True)
            self.call("session_directory", project=key, reject=True)
            require("New account" not in json.dumps(self.call("events", project=key)),
                    "new profile directory inherited the previous profile's events")
        finally:
            self.profile.rmdir()
            old.rename(self.profile)
        require(self.call("session_directory", project=key) == str(self.profile / "sessions"),
                "returning the original account folder did not recover its binding")

    def default_profile_pin(self):
        user = self.base / "test-user"
        home, saved, other = user / ".codex", user / "saved-default", user / "other-default"
        require(user.resolve(strict=True).parent == self.base and all(
            path.resolve().parent == user and not path.exists() for path in (home, saved, other)
        ), "unexpected default account in an empty fixture")
        home.mkdir()
        root = self.base / "default-binding"
        write(root / "sample.py", "value = 10\n")
        key = self.protect(root, "Initial default account")
        self.call("pause", project=key)
        home.rename(saved)
        sid = str(uuid.uuid4())
        log = home / "sessions" / "2026" / f"rollout-2026-01-01T10-00-00-{sid}.jsonl"
        self._log(log, root, sid)
        try:
            self.call("session_directory", project=key, reject=True)
            self.call("link_session", project=key, log=str(log), confirmed=True, reject=True)
            self.call("protect", agent="codex", root=str(root), goal="Different account", reject=True)
            events = self.call("events", project=key)
            require("Find the amber test" not in json.dumps(events),
                    "recreated default configuration imported an unrelated transcript")
        finally:
            home.rename(other)
            saved.rename(home)
        require(self.call("session_directory", project=key) == str(home / "sessions"),
                "restored default configuration did not match its original folder identity")

    def private_locations(self):
        label = "private-" + secrets.token_hex(10)
        user = "Person (A) & B"
        values = (
            rf"C:\Users\{user}\{label}\.codex\session",
            f"/home/{user}/{label}/.local/state",
            rf"$env:USERPROFILE\workspace\{label}\session",
            rf"%USERPROFILE%\workspace\{label}\session",
            rf"DOMAIN\{label}", f"{label}@人工智能.网络", f"{label}@example.invalid",
            rf"file:///X:/workspace/{label}/session.json", f"C%3A%5CUsers%5C{label}%5Cprofile",
        )
        for text in values:
            self.call("add_note", project=self.b, text="Synthetic location " + text, kind="note")
        for language in ("en", "zh"):
            brief = self.call("packet", project=self.b, target="gemini", language=language)
            require(label not in brief["json"] and label not in brief["markdown"],
                    "a synthetic private account path leaked through an export")

    def basic_auth_and_prose(self):
        phrase = "Build a basic calculator."
        self.call("add_note", project=self.b, kind="request", text=phrase)
        self.call("add_note", project=self.b, kind="note", text="Authorization: Basic " + self.basic_header)
        require(any(row["text"] == phrase for row in self.call("events", project=self.b)),
                "ordinary requirements were mistakenly flagged as credentials")
        for language in ("zh", "en"):
            view = self.call("packet", project=self.b, target="claude", language=language)
            require(phrase in view["json"] and phrase in view["markdown"],
                    "an ordinary adjective disappeared from a handoff")
            self.call("validate_export", format="md", text=view["markdown"])
            self.call("validate_export", format="json", text=view["json"])

    def windows_intercept(self):
        # This test never invokes an AI provider. Empty files allow the CLI
        # finder to work, then an audit probe stops Popen before CreateProcess.
        require(os.name == "nt" and not self.packaged, "Windows source guard required")
        self.close()
        account = self.base / "账号 & team (100%)"
        folder = self.base / "工程 (round 1) & B [x] + 15%"
        session = str(uuid.uuid4())
        log = account / "sessions" / "2026" / "01" / "01" / f"rollout-2026-01-01T10-00-00-{session}.jsonl"
        self._log(log, folder, session)
        write(folder / "source.py", "print('fixture')\n")
        write(folder / "codex.exe", "")
        user = self.base / "test-user"
        actual = user / ".local" / "bin" / "codex.exe"
        write(actual, "")
        write(user / "Roaming" / "npm" / "codex.cmd", "")
        ambient = self.probe / "test-ambient"
        expected = self.probe / "expected-resume.json"
        observed = self.probe / "resume-intercepted"
        ambient.touch()
        write(expected, json.dumps({
            "argv": [str(actual), "resume", "--cd", str(folder), "--sandbox", "workspace-write", session],
            "cwd": str(folder), "selectors": {"CODEX_HOME": str(account)},
        }))
        try:
            state = self.boot()
            agent = next(entry for entry in state["agents"] if entry["id"] == "codex")
            require(agent["path"] == str(actual), "provider detection selected an unexpected path")
            self.call("add_profile", agent="codex", profile=str(account), label="Fixture only")
            key = self.protect(folder, "Literal --options belong to this note, never process arguments",
                               profile=account, label="Fixture only")
            linked = self.call("link_session", project=key, log=str(log), confirmed=True)
            require(linked.get("session_native"), "synthetic Codex path did not establish expected scope")
            self.call("resume_session", project=key, reject=True)
            blocked = state["blocked_agents"]
            self.call("settings", fields={"blocked_agents": sorted(set(blocked) | {"codex"})})
            self.call("resume_session", project=key, confirmed=True, reject=True)
            require(not observed.exists(), "resume was attempted without confirmation or while blocked")
            self.call("settings", fields={"blocked_agents": blocked})
            self.call("resume_session", project=key, confirmed=True, reject=True)
            require(observed.exists() and not (self.probe / "unexpected-child").exists(),
                    "native argument vector, working directory or profile selector failed inspection")
            self.call("unlink_session", project=key)
            self.call("pause", project=key)
            self.close()
        finally:
            expected.unlink(missing_ok=True)
            ambient.unlink(missing_ok=True)
            actual.unlink(missing_ok=True)
        self.boot()

    def abrupt_exit(self):
        self.call("add_note", project=self.b, kind="decision", text="Persist after abrupt exit")
        saved = self.latest(self.b)["id"]
        self.close(crash=True)
        # Inspect journal bytes without opening SQLite, so recovery still occurs
        # in the application rather than in an acceptance-side connection.
        self.report["crash_storage_files"] = inspect_storage(self.data, self.markers, raw_only=True)["files"]
        state = self.boot()
        require(state["interrupted"], "restart did not report an unclean exit")
        require(self.latest(self.b)["id"] == saved, "last acknowledged snapshot changed on restart")
        require("Persist after abrupt exit" in json.dumps(self.call("events", project=self.b)),
                "last acknowledged event was lost")
        require(not next(project for project in state["projects"] if project["id"] == self.alternate)["active"],
                "paused profile restarted without permission")
        write(self.project_b / "answer.py", "value = 503\n")
        until(lambda: self.latest(self.b)["id"] != saved, "automatic protection did not recover after a crash")
        self.call("acknowledge")
        self.close()
        state = self.boot()
        require(not state["interrupted"], "a clean restart produced a false crash notice")
        require(self.a in {p["id"] for p in state["projects"]}, "original project lost on clean restart")

    def desktop_pipe_loss(self):
        previous = self.latest(self.a)["id"]
        self.close(lost_parent=True)
        state = self.boot()
        require(state["interrupted"], "abrupt desktop pipe loss was reported as a normal shutdown")
        require(self.latest(self.a)["id"] == previous, "a checkpoint vanished when the desktop closed")
        self.call("acknowledge")

    def transient_read_failure(self):
        locked = self.base / "transient" / "locked.py"
        write(locked, "safe = 1\n")
        key = self.protect(locked.parent, "Recover observation after a temporary read failure")
        saved = self.latest(key)["id"]
        marker = self.probe / "reject-read"

        def status():
            return next(p for p in self.call("state")["projects"] if p["id"] == key)

        marker.touch()
        try:
            write(locked, "safe = 2\n")
            until(lambda: status().get("error"), "the observer hid a blocked file read")
            require((self.probe / "read-attempt").is_file(), "read fault was never reached")
            require(self.latest(key)["id"] == saved, "an unreadable file was treated as deleted")
        finally:
            marker.unlink(missing_ok=True)
        until(lambda: self.latest(key)["id"] != saved and not status().get("error"),
              "automatic protection did not recover when the source file became readable")
        preserved = self.call("preview", project=key, snapshot=saved, path=locked.name)
        require(preserved["before"] == "safe = 2\n" and preserved["after"] == "safe = 1\n",
                "the previous revision disappeared after a temporary read failure")
        self.call("pause", project=key)

    def interrupt_restore(self, *, external_edit: bool = False, denied_write: bool = False):
        root = self.base / "crash"
        paths = [root / name for name in ("one.py", "two.py")]
        for path in paths:
            write(path, "state = 1\n")
        project = self.protect(root, "Exercise transactional recovery")
        initial = self.latest(project)["id"]
        for path in paths:
            write(path, "state = 2\n")
        self.call("capture", project=project)
        changes = self.call("diff", project=project, snapshot=initial)
        require(len(changes) == 2, "incomplete interrupted-restore fixture")
        trigger = self.probe / "interrupt"
        for marker in ("first-write", "second-write"):
            (self.probe / marker).unlink(missing_ok=True)
        trigger.touch()
        if denied_write:
            reject = self.probe / "reject-write"
            reject.touch()
            try:
                self.call("restore", project=project, snapshot=initial, **selection(changes),
                          confirmed=True, reject=True)
                require((self.probe / "second-write").exists() and not reject.exists(),
                        "permission error was not injected after the first file replacement")
                require(all(contents(path) == "state = 2\n" for path in paths),
                        "write failure did not restore all pre-operation bytes")
                require({path.name for path in root.iterdir()} == {"one.py", "two.py"},
                        "write failure left a staging file behind")
                self.call("capture", project=project)
            finally:
                reject.unlink(missing_ok=True)
                trigger.unlink(missing_ok=True)
            return
        self.client.send("restore", project=project, snapshot=initial,
                         **selection(changes), confirmed=True)
        try:
            until(lambda: (self.probe / "second-write").exists(),
                  "restore did not reach the controlled mid-write interruption", timeout=15, interval=0.05)
            require({contents(path) for path in paths} == {"state = 1\n", "state = 2\n"},
                    "child was not interrupted between two file replacements")
            self.close(crash=True)
        finally:
            trigger.unlink(missing_ok=True)
        if external_edit:
            replaced = next(path for path in paths if contents(path) == "state = 1\n")
            write(replaced, "state = 99\n")
        self.boot()
        self.call("history", project=project)
        if external_edit:
            self.call("capture", project=project, reject=True)
            require(contents(replaced) == "state = 99\n", "journal replay overwrote a later user edit")
            require(self.latest(project), "safety backup was lost after conflicting user edit")
            return
        until(lambda: all(contents(path) == "state = 2\n" for path in paths),
              "restart left a partially restored project")
        require({path.name for path in root.iterdir()} == {"one.py", "two.py"},
                "journal recovery left a staging file in the project")
        self.call("acknowledge")

    def finish(self):
        self.close()
        if not self.packaged:
            if not self.report.get("no_faults"):
                require((self.probe / "network-block-verified").exists(), "offline guard not armed")
            require(not (self.probe / "network-attempts").exists(), "service requested a network operation")
            require(not (self.probe / "unexpected-child").exists(), "unexpected executable launched")
            require(not (self.probe / "private-open").exists(), "service tried to open a credential container")
        self.report["storage_scan"] = inspect_storage(self.data, self.markers)

    def churn(self, cycles: int):
        """Randomized crash windows with a complete independent expected tree."""
        self.boot()
        project = self.base / "restore-stress"
        rng = random.Random(43627)
        names = [f"group-{i % 5}/unit-{i:02d}.py" for i in range(25)]
        baseline = {name: f"number = {i}\n" for i, name in enumerate(names)}
        for name, text in baseline.items():
            write(project / name, text)
        project_id = self.protect(project, "Verify interrupted application of complete file sets")
        initial_id = self.latest(project_id)["id"]
        stats = {
            "cycles_requested": cycles, "cycles_checked": 0,
            "before_state_observed": 0, "after_state_observed": 0,
            "eligible_files": len(names), "seed": 43627,
        }
        self.report["stress"] = stats
        for cycle in range(cycles):
            current = {}
            for index, name in enumerate(names):
                path = project / name
                if index == cycle % len(names):
                    path.unlink(missing_ok=True)
                    continue
                current[name] = f"number = {10000 + 100 * cycle + index}\n"
                write(path, current[name])
            current["extra.py"] = f"iteration = {cycle}\n"
            write(project / "extra.py", current["extra.py"])
            receipt = self.call("capture", project=project_id)
            event = self.call("add_note", project=project_id, text=f"persist sequence {cycle}")
            diff = self.call("diff", project=project_id, snapshot=initial_id)
            require({change["path"] for change in diff} == set(current) | set(baseline),
                    "diff omitted a changed file in the churn fixture")
            for change in diff:
                path = change["path"]
                before = sha256(current[path].encode()).hexdigest() if path in current else None
                after = sha256(baseline[path].encode()).hexdigest() if path in baseline else None
                require(change["before"] == before and change["after"] == after,
                        "restore plan hash diverged from independently tracked source")
            self.client.send("restore", project=project_id, snapshot=initial_id,
                             **selection(diff), confirmed=True)
            sent = time.monotonic_ns()
            # A bounded, reproducible spread of interruption *requests*. Actual
            # scheduling remains nondeterministic, so both atomic outcomes count.
            seconds = (0, 0.25, rng.uniform(0.002, 0.100))[cycle % 3]
            time.sleep(seconds)
            requested = time.monotonic_ns()
            self.close(crash=True)
            # No SQL against the original database, no wait for an eventual repair.
            stopped = _churn_tree(project, current, baseline)
            image = _churn_copy(self.data, project_id)
            phase = "boot"
            actual = None
            try:
                require(self.boot()["interrupted"], "a stress interruption was not detected")
                phase = "history"
                history = self.call("history", project=project_id, limit=1000)
                require(any(item["id"] == receipt["id"] for item in history),
                        "an acknowledged checkpoint vanished after interruption")
                phase = "events"
                latest = self.call("events", project=project_id, limit=1)
                require(latest and latest[0]["id"] == event["id"], "a durable event was lost")
                phase = "tree"
                actual = {p.relative_to(project).as_posix(): contents(p)
                          for p in project.rglob("*") if p.is_file()}
                require(actual == current or actual == baseline,
                        "an interrupted restore left mixed files or untracked staging objects")
            except Exception:
                # Record only fixed labels, counts and timings. Preserve the original
                # exception even if the optional evidence itself is unreadable.
                failure = stats["failure_diagnostic"] = {
                    "cycle_1based": cycle + 1, "phase": phase, "requested_delay_us": round(seconds * 1e6),
                    "flush_to_kill_request_us": (requested - sent) // 1000, "after_kill": stopped,
                }
                try:
                    replayed = (_churn_counts(current, baseline, actual) if actual is not None else
                                _churn_tree(project, current, baseline))
                    failure["after_restart_attempt"] = replayed
                    later = _churn_copy(self.data, project_id)
                    stopped["journal"] = _churn_pending(self.base, image)
                    replayed["journal"] = _churn_pending(self.base, later)
                except Exception:
                    failure["observation"] = "incomplete"
                raise
            del image
            outcome = "before_state_observed" if actual == current else "after_state_observed"
            stats[outcome] += 1
            stats["cycles_checked"] += 1
            self.call("acknowledge")

    def soak(self, seconds: int, count: int, active_throughout: bool):
        """Observe idle checks and periodic writes separately in a fresh process."""
        self.boot()
        folder = self.base / "soak"
        for i in range(count):
            write(folder / f"pkg_{i // 50}" / f"unit_{i}.py", f"value = {i}\n" + "# fixture\n" * 100)
        trigger = folder / "pulse.py"
        write(trigger, "pulse = 0\n")
        self.report["soak"] = {"initial_files": count + 1, "requested_seconds": seconds, "phases": [],
                               "active_throughout": active_throughout, "writes_verified": 0}
        start = time.monotonic()
        p = self.protect(folder, "Measure local observation", response_timeout=240)
        self.report["first_protection_seconds"] = round(time.monotonic() - start, 3)
        require(self.latest(p)["files"] == count + 1, "stress project unexpectedly truncated")
        third = seconds // 3
        phases = ([(True, third), (True, third), (True, seconds - 2 * third)] if active_throughout
                  else [(False, third), (True, seconds - third)])
        for active, span in phases:
            begin = time.monotonic()
            previous = self.latest(p)["id"]
            measurements = [sample(self.client.child.pid)]
            initial_size = disk_bytes(self.data)
            peak_size = initial_size
            latencies = []
            next_edit = begin
            while time.monotonic() < begin + span:
                now = time.monotonic()
                if active and now >= next_edit:
                    revision = self.report["soak"]["writes_verified"] + 1
                    expected = f"pulse = {revision}\n"
                    write(trigger, expected)
                    def observed_edit():
                        row = self.latest(p)
                        return row if row.get("id") and row["id"] != previous else None

                    current = until(
                        observed_edit,
                        "timed out waiting for an observed edit in the soak test", timeout=30, interval=0.5,
                    )
                    previous = current["id"]
                    latencies.append(time.monotonic() - now)
                    view = self.call("preview", project=p, snapshot=previous, path=trigger.name)
                    require(view["after"] == expected, "autosave failed to preserve the written bytes")
                    self.report["soak"]["writes_verified"] = revision
                    next_edit = now + 15
                measurements.append(sample(self.client.child.pid))
                peak_size = max(peak_size, disk_bytes(self.data))
                time.sleep(max(0, min(2.0, begin + span - time.monotonic())))
            measurements.append(sample(self.client.child.pid))
            elapsed = time.monotonic() - begin
            require(self.latest(p)["id"] == previous, "unchanged project generated duplicate snapshots")
            phase = {
                "workload": "periodic writes" if active else "idle",
                "elapsed_seconds": round(elapsed, 3),
                "samples": len(measurements),
                "autosaves_observed": len(latencies),
                "slowest_observation_seconds": round(max(latencies), 3) if latencies else None,
                "initial_data_bytes": initial_size,
                "peak_sampled_data_bytes": peak_size,
                "final_data_bytes": disk_bytes(self.data),
            }
            if measurements[0]:
                cpu = measurements[-1]["cpu_seconds"] - measurements[0]["cpu_seconds"]
                phase.update(
                    cpu_seconds=round(cpu, 4),
                    percent_one_core=round(cpu * 100 / elapsed, 3),
                    initial_rss_bytes=measurements[0]["rss_bytes"],
                    peak_sampled_rss_bytes=max(m["rss_bytes"] for m in measurements),
                    final_rss_bytes=measurements[-1]["rss_bytes"],
                )
                if "peak_rss_bytes" in measurements[-1]:
                    phase["process_peak_rss_to_date_bytes"] = measurements[-1]["peak_rss_bytes"]
                    phase["initial_private_commit_bytes"] = measurements[0]["private_commit_bytes"]
                    phase["final_private_commit_bytes"] = measurements[-1]["private_commit_bytes"]
            if latencies:
                ordered = sorted(latencies)
                for percent in (50, 95):
                    value = ordered[math.ceil(len(ordered) * percent / 100) - 1]
                    phase[f"p{percent}_observation_seconds"] = round(value, 3)
            self.report["soak"]["phases"].append(phase)
            print("Observed", phase["elapsed_seconds"], "seconds and",
                  phase["autosaves_observed"], "verified writes.", file=sys.stderr, flush=True)
