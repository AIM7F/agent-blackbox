"""Disjoint job directories and immutable, hash-checked proposals."""
from __future__ import annotations

import difflib
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile, mkdtemp
import threading

from .jobs_plan import owns
from .vault import available_space
from .vault_paths import (
    Excluded, IgnoreRules, MAX_ENTRIES, MAX_PROJECT_BYTES, decode_source,
    check_regular, digest, identity, is_link, path_key, read_regular, stamp, validate_content, validate_path,
)


MAX_CHANGED = 256
MAX_PROPOSAL = 16 * 1024 * 1024
MAX_PREVIEW = 100_000
_CHECK_INTERVAL = 4 * 1024 * 1024
_STAGING_MARGIN = 8 * _CHECK_INTERVAL  # concurrent copies and the next file in each


def _evidence_summary(events: list[dict]) -> dict:
    """Share counts only. An exit code does not certify test coverage or success."""
    codes = [e["exit_code"] for e in events if type(e.get("exit_code")) is int]
    return {
        "recorded_events": len(events),
        "test_events": sum(e.get("kind") == "test" for e in events),
        "zero_exits": codes.count(0),
        "nonzero_exits": sum(code != 0 for code in codes),
        "unknown_exits": len(events) - len(codes),
        "truncated_events": sum(bool(e.get("truncated")) for e in events),
    }


def _folder(path: Path, create: bool = False, *, inherit: bool = False) -> None:
    if create:
        if inherit and os.name == "nt":
            path.mkdir(exist_ok=True)  # inherit controller SID from the private attempt root
        else:
            path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError("An isolated workspace directory was replaced. Review the local data folder.")


def _principal() -> str:
    if os.name == "nt":
        from .jobs_windows import process_sid
        return process_sid()
    return str(os.getuid())


class WorkerScratch:
    """An exclusively created sibling of one new attempt, with no cleanup by name or wildcard."""

    def __init__(self, attempt: Path):
        self._attempt = attempt
        self.retained = False

    def __enter__(self) -> Path:
        parent = self._attempt.parent
        for folder in (parent.parent.parent, parent.parent, parent, self._attempt):
            _folder(folder)
        if parent.resolve(strict=True) != parent:
            raise ValueError("An isolated workspace directory was redirected.")
        self._parent = identity(parent.lstat())
        # mkdtemp creates a new name with private 0700 permissions. Never adopt a
        # directory supplied by a child, project, previous run or the host's TEMP.
        self._root = Path(mkdtemp(prefix=f".tmp-{self._attempt.name}-", dir=parent))
        self._binding = identity(self._root.lstat())
        self._verify_root()
        return self._root

    def _verify_root(self):
        root = self._root
        _folder(root)
        if (root.resolve(strict=True) != root or identity(root.lstat()) != self._binding
                or identity(root.parent.lstat()) != self._parent):
            raise ValueError("The child temporary folder changed identity.")

    def _remove_owned(self):
        self._verify_root()
        pending = [self._root]
        entries = []
        while pending:
            directory = pending.pop()
            _folder(directory)
            if directory.resolve(strict=True) != directory:
                raise ValueError("Redirected temporary folder.")
            with os.scandir(directory) as files:
                for entry in files:
                    path = Path(entry.path)
                    info = path.lstat()
                    if is_link(info) or len(entries) >= MAX_ENTRIES:
                        raise ValueError("Unexpected temporary entry.")
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(path)
                        entries.append((path, identity(info), None))
                    else:
                        check_regular(info)
                        entries.append((path, identity(info), stamp(info)))
        # Scan everything before clearing anything. A link, hardlink, special
        # entry, changed root, or file replacement leaves remaining data alone.
        for path, binding, version in reversed(entries):
            self._verify_root()
            info = path.lstat()
            if is_link(info) or identity(info) != binding or path.resolve(strict=True) != path:
                raise ValueError("Temporary item changed identity.")
            if version is None:
                path.rmdir()
            else:
                check_regular(info)
                if stamp(info) != version:
                    raise ValueError("Temporary file changed during cleanup.")
                path.unlink()
        self._verify_root()
        self._root.rmdir()

    def __exit__(self, *_args):
        try:
            self._remove_owned()
        except (ValueError, OSError, RuntimeError):
            self.retained = True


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

    def workspace_identity(self, run_id: str, task: dict) -> str | None:
        """A move preserves these local object IDs. A copied directory does not.

        No stored absolute workspace path is ever followed. A system without
        stable file IDs can still work in place but cannot prove a relocation.
        """
        folder = self.path(run_id, task["id"], task["attempt"])
        try:
            owner = _principal()
            locations = (self.root, self.vault.data, self.data, self.runs, folder.parent, folder)
            ids = []
            for directory in locations:
                info = directory.lstat()
                if (is_link(info) or not stat.S_ISDIR(info.st_mode) or not info.st_ino
                        or directory.resolve(strict=True) != directory):
                    return None
                ids.append(identity(info))
            queue = (self.data / "queue.sqlite3").lstat()
            check_regular(queue)
            if not owner or not queue.st_ino:
                return None
            record = ["workspace-v1", os.name, owner, run_id, task["id"], task["attempt"], ids, identity(queue)]
            return digest(json.dumps(record, separators=(",", ":")).encode())
        except (AttributeError, OSError, ValueError, RuntimeError):
            return None

    def check_workspace(self, run_id: str, task: dict, *, moved: bool = False) -> Path:
        """Older unstamped records are usable only at their original location."""
        folder = self.path(run_id, task["id"], task["attempt"])
        proof = task.get("_workspace_identity")
        if moved or proof is not None:
            if not proof or self.workspace_identity(run_id, task) != proof:
                raise ValueError("workspace_moved")
        return folder

    def scratch(self, run: dict, task: dict) -> WorkerScratch:
        return WorkerScratch(self.path(run["id"], task["id"], task["attempt"]))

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
        available_space(self.objects, len(content))
        handle = NamedTemporaryFile(dir=self.objects, delete=False)
        temporary = Path(handle.name)
        try:
            with handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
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
        available_space(self.data, _STAGING_MARGIN)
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
        for index, directory in enumerate(self.vault.directories(run["_snapshot"])):
            if stop.is_set():
                return destination
            if index % 128 == 127:
                available_space(self.data, _STAGING_MARGIN)
            policy.check(directory)
            current = destination
            for component in directory.split("/"):
                current = current / component
                _folder(current, create=True, inherit=True)
        with self.vault.reader() as content:
            self._materialize_files(files, additions, destination, policy, stop, content)
        available_space(self.data, MAX_PROPOSAL)
        return destination

    def _materialize_files(self, files, additions, destination, policy, stop, content):
        total = last_check = 0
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
            if total - last_check >= _CHECK_INTERVAL or len(seen) % 128 == 0:
                available_space(self.data, _STAGING_MARGIN)
                last_check = total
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
        workspace = self.check_workspace(run["id"], task)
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
             "worker_evidence_summary": _evidence_summary(worker["evidence"])}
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

    def _absent(self, path: str) -> bool:
        """A missing manifest entry can also mean ignored, unreadable or sensitive."""
        folder = self.root
        for component in validate_path(path).split("/"):
            folder = folder / component
            try:
                info = folder.lstat()
            except FileNotFoundError:
                return True
            if is_link(info) or not stat.S_ISDIR(info.st_mode):
                return False
        return False

    def matches(self, manifest: dict, paths: list[str], targets: dict) -> bool:
        for path in paths:
            if manifest.get(path) != targets[path] or (targets[path] is None and not self._absent(path)):
                return False
        return True

    def preview(self, run: dict) -> list[dict]:
        rows, _ = self.merge_comparison(run)
        return rows

    def merge_comparison(self, run: dict) -> tuple[list[dict], dict[str, str]]:
        """Return public proposal rows and the private, reviewed pre-merge file set."""
        policy = IgnoreRules(self.root)
        if policy.fingerprint != run["_ignore"]:
            raise ValueError("The project's exclusion policy changed. Start a new collaboration.")
        before = self.current()
        # The reviewer ran against every protected dependency. Only previous
        # selections from this same proposal may differ from the original base.
        expected = self.vault.manifest(run["_snapshot"])
        applied = set(run["_applied"])
        for path in applied:
            value = run["_proposal"][path]
            if value is None:
                expected.pop(path, None)
            else:
                expected[path] = value
        # A hidden file at a pending addition or a previously deleted path
        # is not proof of absence, even when selecting a different proposal.
        drifted = before != expected or any(
            path not in expected and not self._absent(path) for path in run["_proposal"]
        )
        classification = "tests" if run["plan"].get("scope") else "team"
        rows = []
        for path, proposed in sorted(run["_proposal"].items()):
            policy.check(path)
            current = before.get(path)
            if path in applied:
                continue
            rows.append({
                "path": path, "before": current, "after": proposed,
                "conflict": drifted or path in run["conflicts"],
                **({"review_drift": True} if drifted else {}),
                "kind": "deleted" if proposed is None else "added" if current is None else "modified",
                "source": "tests" if owns("tests", path, scope=classification) else "implementation",
            })
        return rows, expected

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
