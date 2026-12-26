"""Project lifecycle. A folder, agent and profile are a single independent scope."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
from threading import Event, RLock, Thread
import time

from . import adapters
from .messages import code_for, message
from .observer import DirectoryObserver
from .privacy import is_sensitive_path, redact
from .storage import Registry, dump, fresh_id, local_folder, overlaps, utc
from .vault import Vault
from .vault_paths import path_key

AGENTS = ("codex", "claude", "gemini", "antigravity")
FIELDS = ("goal", "constraints", "architecture", "notes", "next_steps")


def checked_text(value, limit=16000, *, required=False) -> str:
    if not isinstance(value, str) or "\0" in value:
        raise ValueError("invalid_request")
    if required and not value.strip():
        raise ValueError("empty_text")
    if len(value) > limit:
        raise ValueError("too_large")
    value.encode("utf-8")
    return redact(value).strip()


def identity(folder: Path) -> str:
    return os.path.normcase(str(folder.resolve()))


def _scope_parts(folder: Path) -> tuple[str, ...]:
    """Compare registered names offline, including Windows case and Unicode aliases."""
    return tuple(path_key(part).upper() for part in folder.parts)


def _separate_projects(folder: Path, registered, *, adding=False) -> None:
    """Existing children remain usable. An older, broader parent is history-only."""
    selected = _scope_parts(folder)
    for row in registered:
        existing = _scope_parts(Path(row["root"]))
        if selected == existing:
            continue  # Same checkout in explicitly chosen, independent account scopes.
        if existing[:len(selected)] == selected or adding and selected[:len(existing)] == existing:
            raise ValueError("project_overlap")


def config_directory(agent: str, profile: str | None) -> Path:
    # Registered paths remain reserved even while a drive or an account is offline.
    home = Path(profile) if profile else adapters.profile_home(agent)
    return home / ".gemini" if agent == "gemini" else home


def folder_identity(folder: Path) -> tuple[str, str]:
    try:
        folder.lstat()
    except FileNotFoundError:
        return "", ""
    details = local_folder(str(folder)).stat()
    return str(details.st_dev), str(details.st_ino)


def _log_stamp(log: Path) -> str:
    stat = log.lstat()
    return f"{stat.st_dev}/{stat.st_ino}/{stat.st_mtime_ns}/{stat.st_size}"


class Projects:
    """Only explicitly chosen local folders and individual logs are ever observed."""
    def __init__(self, data: Path, db: Registry):
        self.data = data
        self.db = db
        self._locks: dict[str, RLock] = {}
        self._vaults: dict[str, Vault] = {}
        self._observers: dict[str, DirectoryObserver] = {}
        self._last_errors: dict[str, float] = {}
        self._rejected_logs: dict[str, str] = {}
        self._exit = Event()
        self._watcher = Thread(target=self._watch, daemon=True, name="project-observer")
        self._watcher.start()

    def lock(self, key: str):
        return self._locks.setdefault(key, RLock())

    def _watch(self):
        while not self._exit.wait(0.45):
            try:
                projects = self.db.projects(active_only=True)
            except sqlite3.Error:
                self._exit.wait(3)
                continue
            for row in projects:
                if self._exit.is_set():
                    break
                key = row["id"]
                if self._last_errors.get(key, 0) > time.monotonic():
                    continue
                if not self.lock(key).acquire(blocking=False):
                    continue
                try:
                    row = self.db.project(key)
                    if not row["active"] or row["archived"]:
                        continue
                    observer = self._observers.get(key)
                    if not observer:
                        observer = self._observers[key] = DirectoryObserver(self.root(row))
                    if observer.due():
                        self.capture(row, "auto")
                    if row["log_path"] and observer.log_due():
                        self._refresh_session(row)
                except Exception as exc:
                    self._stop_observing(key)
                    self._last_errors[key] = time.monotonic() + 8
                    code = code_for(exc)
                    if code not in {"pending_recovery", "root_changed", "storage", "storage_full",
                                    "profile_changed", "project_overlap"}:
                        code = "protection"
                    try:
                        if code == "project_overlap":
                            self.db.execute("UPDATE projects SET error=?,active=0 WHERE id=?", (code, key))
                        else:
                            self.db.execute("UPDATE projects SET error=? WHERE id=?", (code, key))
                    except sqlite3.Error:
                        pass
                finally:
                    self.lock(key).release()

    def _stop_observing(self, key: str):
        if observer := self._observers.pop(key, None):
            observer.close()
        self._last_errors.pop(key, None)

    def close(self):
        self._exit.set()
        self._watcher.join()
        for key in list(self._observers):
            self._stop_observing(key)

    def profiles(self) -> list[dict]:
        profiles = [{"id": agent, "profile": None, "label": "Default"} for agent in AGENTS]
        return profiles + self.db.rows("SELECT agent AS id,label,folder AS profile FROM profiles ORDER BY label")

    def resolve_profile(self, agent: str, profile: str | None) -> dict:
        if agent not in AGENTS or (agent == "antigravity" and profile is not None):
            raise ValueError("invalid_profile")
        if profile is None:
            return {"id": agent, "profile": None, "label": "Default"}
        name = identity(local_folder(profile))
        found = self.db.rows(
            "SELECT p.agent AS id,p.label,p.folder AS profile,b.device,b.folder_number FROM profiles p "
            "LEFT JOIN profile_bindings b ON p.agent=b.agent AND p.identity=b.identity "
            "WHERE p.agent=? AND p.identity=?",
            (agent, name),
        )
        if not found:
            raise ValueError("invalid_profile")
        current = local_folder(str(config_directory(agent, profile))).stat()
        if (found[0].pop("device"), found[0].pop("folder_number")) != (str(current.st_dev), str(current.st_ino)):
            raise ValueError("profile_changed")
        return found[0]

    def add_profile(self, agent: str, label: str, profile: str) -> dict:
        if agent not in AGENTS or agent == "antigravity":
            raise ValueError("invalid_profile")
        label = checked_text(label, 80, required=True)
        folder = local_folder(profile)
        if identity(folder) == identity(adapters.profile_home(agent)) or label.casefold() == "default":
            raise ValueError("profile_duplicate")
        config = config_directory(agent, str(folder))
        if agent == "gemini" and not config.is_dir():
            raise ValueError("gemini_home_required")
        if overlaps(config, self.data) or any(overlaps(config, Path(p["root"])) for p in self.db.projects()):
            raise ValueError("overlap")
        if any(overlaps(config, config_directory(p["id"], p["profile"])) for p in self.profiles()):
            raise ValueError("overlap")
        info = local_folder(str(config)).stat()
        name = identity(folder)
        try:
            with self.db.transaction() as conn:
                conn.execute("INSERT INTO profiles VALUES (?,?,?,?)", (agent, label, str(folder), name))
                conn.execute("INSERT INTO profile_bindings VALUES (?,?,?,?)",
                             (agent, name, str(info.st_dev), str(info.st_ino)))
        except sqlite3.IntegrityError as exc:
            raise ValueError("profile_duplicate") from exc
        return {"id": agent, "label": label, "profile": str(folder)}

    def remove_profile(self, agent: str, profile: str):
        if not self.db.rows("SELECT 1 FROM profiles WHERE agent=? AND folder=?", (agent, profile)):
            raise ValueError("invalid_profile")
        if self.db.rows("SELECT 1 FROM projects WHERE agent=? AND profile=?", (agent, profile)):
            raise ValueError("profile_used")
        self.db.execute("DELETE FROM profiles WHERE agent=? AND folder=?", (agent, profile))

    def root(self, row) -> Path:
        # Include archived/offline projects. Never touch their folders to check
        # ownership. This gate also covers dispatch and resuming old workspaces.
        _separate_projects(Path(row["root"]), self.db.rows("SELECT DISTINCT root FROM projects"))
        try:
            root = local_folder(row["root"], project=True)
            info = root.stat()
            if (identity(root), str(info.st_dev), str(info.st_ino)) != (
                    row["root_key"], row["root_device"], row["root_number"]):
                raise ValueError("root_changed")
            return root
        except (ValueError, OSError) as exc:
            raise ValueError("root_changed") from exc

    def profile(self, row, *, preview=False, confirmed=False) -> Path | None:
        if row["profile"]:
            self.resolve_profile(row["agent"], row["profile"])
        value = Path(row["profile"]) if row["profile"] else None
        if identity(adapters.profile_home(row["agent"], value)) != row["profile_key"]:
            raise ValueError("profile_changed")
        current = folder_identity(config_directory(row["agent"], row["profile"]))
        saved = self.db.rows("SELECT device,folder_number FROM project_bindings WHERE project=?", (row["id"],))
        previous = (saved[0]["device"], saved[0]["folder_number"]) if saved else ("", "")
        if previous != current:
            # Never accept replacement of an established folder, even on an
            # explicit start. An initially absent profile can first become
            # attached only by consent, never as a side effect of polling.
            if previous != ("", "") or not (preview or confirmed):
                raise ValueError("profile_changed")
            if confirmed:
                self.db.execute("INSERT INTO project_bindings VALUES (?,?,?) ON CONFLICT(project) "
                                "DO UPDATE SET device=excluded.device,folder_number=excluded.folder_number",
                                (row["id"], *current))
        return value

    def project_dir(self, key: str) -> Path:
        folder = self.data / "projects" / key
        if folder.is_symlink() or folder.is_junction() or folder.resolve() != folder:
            raise ValueError("linked_folder")
        return folder

    def vault(self, row: dict) -> Vault:
        root = self.root(row)
        key = row["id"]
        if key not in self._vaults:
            self._vaults[key] = Vault(root, self.project_dir(key) / "history")
        return self._vaults[key]

    def public(self, row, language: str) -> dict:
        result = {name: row[name] for name in (
            "id", "root", "agent", "profile", "profile_label", "last_saved", "last_checked",
            "snapshots",
        )}
        result.update(json.loads(row["fields"]))
        for name in ("active", "archived", "session_native"):
            result[name] = bool(row[name])
        for name in ("session_error", "error"):
            result[name] = message(row[name], language) if row[name] else None
        result["name"] = Path(row["root"]).name
        result["session_linked"] = bool(row["log_path"])
        result["session_partial"] = bool(row["log_path"] and self.db.rows(
            "SELECT 1 FROM session_capture WHERE project=? AND partial=1", (row["id"],)))
        result["latest"] = json.loads(row["latest"]) if row["latest"] else None
        result["events"] = (row["event_count"] if "event_count" in row else
                            self.db.rows("SELECT COUNT(*) n FROM events WHERE project=?", (row["id"],))[0]["n"])
        return result

    def protect(self, root, agent="codex", profile=None, goal="", profile_label=None):
        folder = local_folder(root, project=True)
        selected = self.resolve_profile(agent, profile)
        if overlaps(folder, self.data):
            raise ValueError("overlap")
        for registered in self.profiles():
            config = config_directory(registered["id"], registered["profile"])
            if overlaps(folder, config):
                raise ValueError("overlap")
        home = adapters.profile_home(agent, Path(profile) if profile else None)
        binding = (identity(folder), agent, identity(home))
        found = self.db.rows("SELECT id FROM projects WHERE root_key=? AND agent=? AND profile_key=?", binding)
        if found:
            key = found[0]["id"]
            self.activate(key)
            return key
        key = fresh_id()
        fields = {field: "" for field in FIELDS}
        fields["goal"] = checked_text(goal)
        info = folder.stat()
        account = folder_identity(config_directory(agent, selected["profile"]))
        with self.lock(key):
            with self.db.transaction() as conn:
                # Serialize the scope check with registration. No observer, vault
                # or snapshot is created when the user selects a nested project.
                roots = conn.execute("SELECT DISTINCT root FROM projects").fetchall()
                _separate_projects(folder, roots, adding=True)
                conn.execute(
                    "INSERT INTO projects(id,root,root_key,root_device,root_number,agent,profile,profile_key,"
                    "profile_label,active,created,fields) VALUES(?,?,?,?,?,?,?,?,?,1,?,?)",
                    (key, str(folder), binding[0], str(info.st_dev), str(info.st_ino), agent,
                     selected["profile"], binding[2], selected["label"], utc(), dump(fields)),
                )
                conn.execute("INSERT INTO project_bindings VALUES (?,?,?)", (key, *account))
            try:
                if fields["goal"]:
                    self.db.record(key, "request", fields["goal"])
                self._observers[key] = DirectoryObserver(folder)
                self.capture(self.db.project(key), "initial", force=True)
            except Exception as exc:
                self._stop_observing(key)
                code = "storage_full" if code_for(exc) == "storage_full" else "protection"
                self.db.execute("UPDATE projects SET error=?,active=0 WHERE id=?", (code, key))
                raise
        return key

    def set_fields(self, row, changes):
        if not isinstance(changes, dict) or not set(changes).issubset(FIELDS):
            raise ValueError("invalid_request")
        fields = json.loads(row["fields"])
        for name, text in changes.items():
            fields[name] = checked_text(text)
        self.db.execute("UPDATE projects SET fields=? WHERE id=?", (dump(fields), row["id"]))

    def deactivate(self, key, *, archive=False):
        with self.lock(key):
            self.db.project(key)
            self.db.execute("UPDATE projects SET active=0,archived=? WHERE id=?", (archive, key))
            self._stop_observing(key)

    def activate(self, key):
        with self.lock(key):
            row = self.db.project(key)
            self.profile(row, preview=True)
            self._stop_observing(key)
            self._observers[key] = DirectoryObserver(self.root(row))
            try:
                self.capture(row, "resume")
            except Exception:
                self._stop_observing(key)
                raise
            self.db.execute("UPDATE projects SET active=1,archived=0 WHERE id=?", (key,))

    def sync(self, row):
        status = self.vault(row).status()
        latest = status["latest"]
        if status["pending_recovery"]:
            self.db.execute("UPDATE projects SET error='pending_recovery' WHERE id=?", (row["id"],))
            raise ValueError("pending_recovery")
        self.db.execute(
            "UPDATE projects SET latest=?,snapshots=?,last_saved=?,last_checked=?,error=NULL WHERE id=?",
            (dump(latest) if latest else None, status["snapshots"], latest["at"] if latest else None,
             utc(), row["id"]),
        )

    def capture(self, row, reason: str, force=False):
        vault = self.vault(row)
        if vault.status()["pending_recovery"]:
            raise ValueError("pending_recovery")
        snapshot = vault.capture(reason, force=force)
        self.sync(row)
        return snapshot

    def _refresh_session(self, row):
        stamp = None
        try:
            log = Path(row["log_path"])
            stamp = _log_stamp(log)
            if row["session_error"] and stamp == self._rejected_logs.get(row["id"]):
                return
            if stamp != row["log_stamp"] or row["session_error"]:
                self.link(row, log, refresh=True)
        except (ValueError, OSError) as exc:
            if stamp and isinstance(exc, ValueError):
                self._rejected_logs[row["id"]] = stamp
            self._reject_session(row, exc)

    def _reject_session(self, row, exc):
        code = "session_missing" if isinstance(exc, OSError) else "session_changed"
        if code != row["session_error"] or row["session_native"]:
            self.db.execute("UPDATE projects SET session_error=?,session_native=0 WHERE id=?", (code, row["id"]))

    def link(self, row, log: Path, *, refresh=False):
        if row["agent"] == "antigravity":
            raise ValueError("unsupported_session")
        if not log.is_absolute() or str(log).startswith(("//", "\\\\")) or is_sensitive_path(log.name):
            raise ValueError("invalid_session_file")
        parent = local_folder(str(log.parent))
        if parent.is_relative_to(self.data):
            raise ValueError("invalid_session_file")
        profile = self.profile(row, preview=not refresh)
        selected = config_directory(row["agent"], row["profile"])
        before = folder_identity(selected)
        native = False
        for scope in self.profiles():
            folder = config_directory(scope["id"], scope["profile"])
            if parent.is_relative_to(folder):
                if scope["id"] != row["agent"] or folder != selected:
                    raise ValueError("session_profile_mismatch")
                log_directory = {"codex": "sessions", "claude": "projects", "gemini": "tmp"}[row["agent"]]
                if not parent.is_relative_to(folder / log_directory):
                    raise ValueError("invalid_session_file")
                if is_sensitive_path(str(parent.relative_to(folder) / log.name)):
                    raise ValueError("invalid_session_file")
                native = True
        if not native and is_sensitive_path(str(log)):
            raise ValueError("invalid_session_file")
        stamp = _log_stamp(log)
        if refresh and stamp.split("/")[:2] != (row["log_stamp"] or "").split("/")[:2]:
            raise ValueError("session_changed")
        prefix = self.db.codex_prefix(row["id"]) if row["agent"] == "codex" else None
        if refresh and row["agent"] == "codex" and (not prefix or prefix[0] != row["session_id"]):
            raise ValueError("session_changed")
        parsed = adapters.read_session(row["agent"], log, self.root(row), profile, prefix=prefix)
        if not parsed.get("verified") or _log_stamp(log) != stamp or before != folder_identity(selected):
            raise ValueError("session_changed")
        if refresh and parsed["session_id"] != row["session_id"]:
            raise ValueError("session_changed")
        self.profile(row, confirmed=not refresh)
        self.db.append_session(row["id"], log, stamp, parsed)
        self._rejected_logs.pop(row["id"], None)

    def unlink(self, key: str):
        self._rejected_logs.pop(key, None)
        self.db.execute(
            "UPDATE projects SET log_path=NULL,log_stamp=NULL,session_id=NULL,"
            "session_native=0,session_error=NULL WHERE id=?", (key,)
        )

    def native_resume(self, row):
        if not row["log_path"] or not row["session_native"]:
            raise ValueError("native_unavailable")
        log = Path(row["log_path"])
        try:
            self.link(row, log, refresh=True)
        except (ValueError, OSError) as exc:
            self._reject_session(row, exc)
            raise
        current = self.db.project(row["id"])
        if not current["session_native"]:
            raise ValueError("native_unavailable")
        root = self.root(current)
        spec = adapters.build_resume(current["agent"], root, current["session_id"], self.profile(current))
        if os.name != "nt":
            raise ValueError("native_unavailable")
        try:
            if _log_stamp(log) != current["log_stamp"]:
                raise ValueError("session_changed")
        except (ValueError, OSError) as exc:
            self._reject_session(current, exc)
            raise
        subprocess.Popen(spec["argv"], cwd=root, env=adapters.child_environment(spec["env"]),
                         shell=False, close_fds=True, creationflags=subprocess.CREATE_NEW_CONSOLE)
