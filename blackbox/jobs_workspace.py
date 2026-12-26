"""Disjoint job directories and immutable, hash-checked proposals."""
from __future__ import annotations

import difflib
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
import threading

from .jobs_plan import owns
from .vault_paths import (
    Excluded, IgnoreRules, MAX_ENTRIES, MAX_PROJECT_BYTES, decode_source,
    digest, is_link, path_key, read_regular, validate_content, validate_path,
)


MAX_CHANGED = 256
MAX_PROPOSAL = 16 * 1024 * 1024
MAX_PREVIEW = 100_000


def _folder(path: Path, create: bool = False, *, inherit: bool = False) -> None:
    if create:
        if inherit and os.name == "nt":
            path.mkdir(exist_ok=True)  # inherit controller SID from the private attempt root
        else:
            path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError("An isolated workspace directory was replaced. Review the local data folder.")


class Workspaces:
    """The working directory is disposable. The reviewed proposals are kept separately."""

    def __init__(self, root: Path, data: Path, vault):
        self.root, self.data, self.vault = root, data, vault
        self.objects = data / "objects"
        self.runs = data / "work"
        for folder in (data, self.objects, self.runs):
            _folder(folder, create=True)

    def path(self, run_id: str, role: str, attempt: int) -> Path:
        if not re.fullmatch("[a-f0-9]{32}", run_id) or role not in ("implementation", "tests", "review"):
            raise ValueError("Unknown work folder.")
        if type(attempt) is not int or attempt < 1:
            raise ValueError("Invalid task attempt.")
        return self.runs / run_id / f"{role}-{attempt}"

    def _object(self, value: str) -> Path:
        if not re.fullmatch("[a-f0-9]{64}", value):
            raise ValueError("Invalid recorded file digest.")
        _folder(self.objects)
        return self.objects / value

    def store(self, content: bytes) -> str:
        value = digest(content)
        destination = self._object(value)
        if destination.exists():
            self.read(value)
            return value
        with NamedTemporaryFile(dir=self.objects, delete=False) as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        temporary = Path(handle.name)
        try:
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        return value

    def read(self, value: str) -> bytes:
        data, _ = read_regular(self._object(value))
        if value != digest(data):
            raise ValueError("A proposed file failed its integrity check.")
        return data

    def materialize(
        self, run: dict, task: dict, additions: dict[str, str | None], stop: threading.Event
    ) -> Path:
        """Copy protected bytes without hard links, VCS state, or provider configuration."""
        destination = self.path(run["id"], task["id"], task["attempt"])
        _folder(self.runs)
        _folder(destination.parent, create=True)
        if os.name == "nt":
            from .jobs_windows import create_attempt
            create_attempt(destination)
        else:
            destination.mkdir(mode=0o700, exist_ok=False)
        files = self.vault.manifest(run["_snapshot"])
        policy = IgnoreRules(self.root)
        if policy.fingerprint != run["_ignore"]:
            raise ValueError("The project's exclusion policy changed. Start a new collaboration.")
        for directory in self.vault.directories(run["_snapshot"]):
            if stop.is_set():
                return destination
            policy.check(directory)
            current = destination
            for component in directory.split("/"):
                current = current / component
                _folder(current, create=True, inherit=True)
        with self.vault.reader() as content:
            self._materialize_files(files, additions, destination, policy, stop, content)
        return destination

    def _materialize_files(self, files, additions, destination, policy, stop, content):
        total = 0
        seen = set()
        for path in sorted(files.keys() | additions.keys()):
            if stop.is_set():
                break
            policy.check(path)
            value = additions.get(path, files.get(path))
            if value is None:
                continue
            key = path_key(path)
            if key in seen:
                raise ValueError("The proposed changes contain file aliases.")
            seen.add(key)
            data = self.read(value) if path in additions else content(value)
            validate_content(path, data)
            if digest(data) != value:
                raise ValueError("A recorded file failed its integrity check.")
            total += len(data)
            if total > MAX_PROJECT_BYTES or len(seen) > MAX_ENTRIES:
                raise ValueError("This workspace exceeds the staging limit.")
            target = destination / path
            directory = destination
            for part in path.split("/")[:-1]:
                directory = directory / part
                _folder(directory, create=True, inherit=True)
            with target.open("xb") as stream:
                stream.write(data)

    def collect(
        self, run: dict, task: dict, *, baseline: dict[str, str] | None = None
    ) -> dict[str, str | None]:
        """Capture bounded proposals. A rejected file may never become an implicit deletion."""
        workspace = self.path(run["id"], task["id"], task["attempt"])
        for folder in (self.data, self.runs, workspace.parent, workspace):
            _folder(folder)
        if baseline is None:
            baseline = self.vault.manifest(run["_snapshot"])
        policy = IgnoreRules(self.root)
        if policy.fingerprint != run["_ignore"]:
            raise ValueError("The project's exclusion policy changed. Start a new collaboration.")
        visited = set()
        names = {}
        changes = {}
        total, changed, count = 0, 0, 0
        pending = [workspace]
        while pending:
            folder = pending.pop()
            _folder(folder)
            with os.scandir(folder) as iterator:
                for entry in iterator:
                    count += 1
                    if count > MAX_ENTRIES:
                        raise ValueError("Too many files in the work folder.")
                    path = Path(entry.path)
                    relative = path.relative_to(workspace).as_posix()
                    info = path.lstat()
                    if is_link(info):
                        raise ValueError("Links and redirected directories are not allowed in proposals.")
                    try:
                        policy.check(relative)
                    except Excluded as excluded:
                        if relative in baseline or excluded.reason not in ("excluded", "opaque", "ignored"):
                            raise
                        continue
                    key = path_key(relative)
                    if key in names and names[key] != relative:
                        raise ValueError("The proposed changes contain ambiguous paths.")
                    names[key] = relative
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(path)
                        continue
                    content, _ = read_regular(path)
                    total += len(content)
                    if total > MAX_PROJECT_BYTES:
                        raise ValueError("This workspace exceeds the staging limit.")
                    visited.add(relative)
                    if baseline.get(relative) == digest(content):
                        continue
                    validate_content(relative, content)
                    changed += len(content)
                    if changed > MAX_PROPOSAL or len(changes) >= MAX_CHANGED:
                        raise ValueError("This proposal is too large. Divide the change into smaller tasks.")
                    changes[relative] = self.store(content)
        for deleted in baseline.keys() - visited:
            if path_key(deleted) in names:
                raise ValueError("Case-only renames or file type changes require manual review.")
            changes[deleted] = None
        if len(changes) > MAX_CHANGED:
            raise ValueError("Too many files changed. Divide the change into smaller tasks.")
        return dict(sorted(changes.items()))

    def review_material(self, run: dict) -> str:
        baseline = self.vault.manifest(run["_snapshot"])
        details = []
        limit = 18_000
        for path, new in sorted(run["_proposal"].items()):
            validate_path(path)
            old = baseline.get(path)
            data = {"path": path, "before": old, "after": new}
            # Small inline diffs include deletions. The full candidate files are on disk.
            if limit > 0:
                before = decode_source(self.vault.content(old)) if old else ""
                after = decode_source(self.read(new)) if new else ""
                if len(before) + len(after) <= 24_000:
                    lines = difflib.unified_diff(
                        before.splitlines(), after.splitlines(), fromfile=path, tofile=path,
                        n=2, lineterm="",
                    )
                    preview = "\n".join(lines)[:min(3200, limit)]
                    data["diff_excerpt"] = preview
                    limit -= len(preview)
            details.append(data)
        receipts = [
            {"role": worker["id"], "files": worker["files"],
             "observed_commands": worker["evidence"][-3:]}
            for worker in run["tasks"] if worker["id"] != "review"
        ]
        return json.dumps({"changes": details, "workers": receipts}, ensure_ascii=False)

    def current(self) -> dict[str, str]:
        snapshot = self.vault.capture(reason="pre-merge")
        if not snapshot:
            history = self.vault.history(limit=1)
            if not history:
                raise ValueError("No protected baseline available.")
            snapshot = history[0]
        return self.vault.manifest(snapshot["id"])

    def preview(self, run: dict) -> list[dict]:
        """Mark changes to the live tree since the workers started as explicit conflicts."""
        before = self.current()
        base = self.vault.manifest(run["_snapshot"])
        policy = IgnoreRules(self.root)
        rows = []
        for path, proposed in sorted(run["_proposal"].items()):
            policy.check(path)
            current = before.get(path)
            if path in run["_applied"]:
                continue
            collision = current != base.get(path) or path in run["conflicts"]
            if current is None:
                folder = self.root
                for component in path.split("/"):
                    folder = folder / component
                    try:
                        info = folder.lstat()
                    except FileNotFoundError:
                        break
                    if is_link(info) or not stat.S_ISDIR(info.st_mode) or folder == self.root / path:
                        collision = True
                        break
            rows.append({
                "path": path, "before": current, "after": proposed, "conflict": collision,
                "kind": "deleted" if proposed is None else "added" if current is None else "modified",
                "source": "tests" if owns("tests", path) else "implementation",
            })
        return rows

    def proposal_preview(self, run: dict, path: str) -> dict:
        validate_path(path)
        row = next((item for item in self.preview(run) if item["path"] == path), None)
        if not row:
            raise ValueError("The selected file is not in this proposal.")
        before = decode_source(self.vault.content(row["before"])) if row["before"] else None
        after = decode_source(self.read(row["after"])) if row["after"] else None
        return {
            "before": before[:MAX_PREVIEW] if before is not None else None,
            "after": after[:MAX_PREVIEW] if after is not None else None,
            "truncated": max(len(before or ""), len(after or "")) > MAX_PREVIEW,
            "conflict": row["conflict"],
        }
