"""Project lifecycle. A folder, agent and profile are a single independent scope."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
from threading import Event, RLock, Thread
import time

from . import adapters
from .messages import code_for, message
from .observer import DirectoryObserver
from .privacy import is_sensitive_path, redact
from .storage import Registry, dump, fresh_id, in_library, local_folder, overlaps, utc, within_scope
from .vault import RescueVault, Vault
from .vault_paths import is_link, path_key

AGENTS = ("codex", "claude", "gemini", "antigravity")
FIELDS = ("goal", "constraints", "architecture", "notes", "next_steps")
_UNCLAIMED = "unclaimed_project/"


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


def confirmed_missing_checkout(row) -> bool:
    """Only ENOENT below a present, unlinked root permits freezing a cold queue."""
    raw = row["root"]
    if not isinstance(raw, str) or not raw or "\0" in raw or raw.startswith(("\\\\", "//")):
        return False
    path = Path(raw)
    if (not path.is_absolute() or ".." in path.parts or os.path.normcase(str(path)) != row["root_key"]
            or os.name == "nt" and (path.drive.startswith("\\") or ":" in raw[2:])):
        return False
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            return part != Path(path.anchor)
        except (OSError, ValueError):
            return False
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            return False
    return False


def _scope_parts(folder: Path) -> tuple[str, ...]:
    """Compare registered names offline, including Windows case and Unicode aliases."""
    return tuple(path_key(part).upper() for part in folder.parts)


def _separate_projects(folder: Path, registered, *, adding=False, selected_info=None) -> None:
    """Existing children remain usable. An older, broader parent is history-only."""
    selected = _scope_parts(folder)
    for row in registered:
        existing = _scope_parts(Path(row["root"]))
        if selected == existing:
            if selected_info is not None and sys.platform == "darwin" and str(folder) != row["root"]:
                # A picker can return another spelling of the same APFS
                # checkout. Never silently fork (or revive) a bound history.
                # Different inodes on a case-sensitive volume stay independent.
                if (str(selected_info.st_dev), str(selected_info.st_ino)) == (row["root_device"], row["root_number"]):
                    raise ValueError("project_profile_alias")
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
                    if code not in {"pending_recovery", "cleanup_pending", "root_changed", "storage", "storage_full",
                                    "profile_changed", "project_overlap", "overlap"}:
                        code = "protection"
                    try:
                        if code in {"project_overlap", "overlap"}:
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

    def prepare_quit(self, expires: int) -> dict:
        """One final normal poll for a user exit. Never called by close or EOF."""
        # A request queued behind a long write must not start a late scan.
        # A transaction already in progress is allowed to finish normally.
        remaining = min(10.0, expires / 1000 - time.time())
        if remaining <= 0 or self._exit.is_set():
            raise ValueError("invalid_request")
        deadline = time.monotonic() + remaining
        projects = self.db.projects(active_only=True)
        checked = unconfirmed = 0
        for index, item in enumerate(projects):
            budget = deadline - time.monotonic()
            if budget <= 0 or self._exit.is_set():
                unconfirmed += len(projects) - index
                break
            key = item["id"]
            lock = self.lock(key)
            if not lock.acquire(timeout=min(0.5, budget)):
                unconfirmed += 1
                continue
            try:
                # Re-read authorization after acquiring the same lock as Pause,
                # Archive, Unlink and the observer. Do not resolve a stale log.
                row = self.db.project(key)
                if not row["active"] or row["archived"]:
                    continue
                if row["error"] or self._exit.is_set() or time.monotonic() >= deadline:
                    unconfirmed += 1
                    continue
                self.profile(row, preview=True)
                if self._exit.is_set() or time.monotonic() >= deadline:
                    unconfirmed += 1
                    continue
                self.capture(row, "auto")
                if row["log_path"]:
                    if row["session_error"] or self._exit.is_set() or time.monotonic() >= deadline:
                        unconfirmed += 1
                        continue
                    self._refresh_session(row)
                    latest = self.db.project(key)
                    if latest["session_error"] or not self.db.session_tail_confirmed(latest):
                        unconfirmed += 1
                        continue
                checked += 1
            except Exception:
                # A disconnected drive or unavailable account must not prevent
                # other active projects from being saved or expose its path.
                unconfirmed += 1
            finally:
                lock.release()
        return {"checked": checked, "unconfirmed": unconfirmed}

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
            # The process default can change between launches. Never let a new
            # selection of Default implicitly authorize a registered account.
            # Keep listings and explicitly selected named profiles available.
            named = self.db.rows(
                "SELECT p.identity,b.device,b.folder_number FROM profiles p "
                "LEFT JOIN profile_bindings b ON p.agent=b.agent AND p.identity=b.identity "
                "WHERE p.agent=?", (agent,))
            if named:
                home = adapters.profile_home(agent)
                name = identity(home)
                if any(item["identity"] == name for item in named):
                    raise ValueError("default_profile_alias")
                config = home / ".gemini" if agent == "gemini" else home
                current = folder_identity(config)
                if current != ("", "") and any(
                        (item["device"], item["folder_number"]) == current for item in named):
                    raise ValueError("default_profile_alias")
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
        try:
            default = identity(adapters.profile_home(agent))
        except ValueError as exc:
            if str(exc) != "invalid_directory":
                raise
            # An unusable process default cannot select this explicit account.
            # Keep the invalid selector's reserved paths in the checks below.
            default = None
        if identity(folder) == default or label.casefold() == "default":
            raise ValueError("profile_duplicate")
        config = config_directory(agent, str(folder))
        if agent == "gemini" and not config.is_dir():
            raise ValueError("gemini_home_required")
        if (within_scope(self.data, config) or in_library(config, self.data)
                or any(overlaps(config, Path(p["root"])) for p in self.db.projects())):
            raise ValueError("overlap")
        config = local_folder(str(config))
        info = config.stat()
        name = identity(folder)
        try:
            with self.db.transaction() as conn:
                self.check_profile_scopes(config, registering=agent)
                if not os.path.samestat(info, config.lstat()):
                    raise ValueError("profile_changed")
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

    def _registered_roots(self, candidate: Path | None = None):
        # Unmarked rows, including legacy and archived projects, always reserve
        # their scope. A zero cached count alone never establishes an empty vault.
        selected = _scope_parts(candidate) if candidate else ()
        for row in self.db.rows(
            "SELECT p.id,p.root,p.root_key,p.root_device,p.root_number,"
            "(p.active=0 AND p.snapshots=0 AND p.latest IS NULL AND p.last_saved IS NULL "
            "AND m.value='true') AS unclaimed FROM projects p "
            "LEFT JOIN meta m ON m.name=? || p.id", (_UNCLAIMED,)
        ):
            if row["unclaimed"]:
                if not candidate:
                    continue
                existing = _scope_parts(Path(row["root"]))
                common = min(len(selected), len(existing))
                if selected == existing or selected[:common] != existing[:common]:
                    continue
                # Recheck only a conflicting provisional registration on add or
                # retry. Never open its checkout or create a missing history.
                try:
                    history = RescueVault(self.project_dir(row["id"]) / "history", row["root_key"],
                                          row["root_device"], row["root_number"])
                    if not history.history(1):
                        continue
                except (OSError, ValueError, sqlite3.Error):
                    pass  # Unavailable or unknown history must retain its scope.
            yield row

    def _profile_scopes(self, folder: Path, *, project=False, registering=None):
        """Reserve configured and previously bound accounts without selecting one."""
        unavailable = set()
        for registered in self.profiles():
            agent, profile = registered["id"], registered["profile"]
            try:
                directory = config_directory(agent, profile)
            except ValueError as exc:
                if profile is not None or str(exc) != "invalid_directory":
                    raise
                # A stale relative/UNC selector must not disable protection for
                # other tools. Never use these candidates as account bindings.
                unavailable.add(agent)
                for home in adapters.invalid_profile_scopes(agent, folder, project=project):
                    yield agent, config_directory(agent, str(home))
            else:
                yield agent, directory
        # A valid change of default must not turn an earlier account into
        # ordinary source, a transcript for another account, or an export target.
        for row in self.db.rows("SELECT DISTINCT agent,profile_key FROM projects WHERE profile IS NULL"):
            agent = row["agent"]
            previous = config_directory(agent, row["profile_key"])
            # Explicitly registering the old folder under a name is supported.
            # Current defaults and named profiles were already reserved above.
            if registering == agent and previous == folder and agent not in unavailable:
                continue
            yield agent, previous

    def _bound_accounts(self, folder: Path):
        """Match the validated directory and its parents without opening an old account path."""
        bindings = self.db.rows(
            "SELECT agent,identity AS home,device,folder_number FROM profile_bindings UNION "
            "SELECT p.agent,p.profile_key,b.device,b.folder_number FROM projects p "
            "JOIN project_bindings b ON p.id=b.project WHERE b.device<>''")
        if bindings:
            owners = {}
            for row in bindings:
                owners.setdefault((row["device"], row["folder_number"]), set()).add((row["agent"], row["home"]))
            for parent in (folder, *folder.parents):
                info = parent.lstat()
                for owner in owners.get((str(info.st_dev), str(info.st_ino)), ()):
                    yield parent, owner

    def check_profile_scopes(self, folder: Path, *, project=False, destination=False, registering=None) -> None:
        for _, config in self._profile_scopes(folder, project=project,
                                              registering=None if project or destination else registering):
            if overlaps(folder, config):
                raise ValueError("overlap")
        if project or registering:
            # Naming a previous default explicitly is allowed only at the same
            # path for the same tool. A renamed account does not become free.
            for parent, (agent, home) in self._bound_accounts(folder):
                if (project or agent != registering or parent != folder
                        or config_directory(agent, home) != folder):
                    raise ValueError("overlap")

    def _check_location(self, folder: Path):
        if within_scope(self.data, folder) or in_library(folder, self.data):
            raise ValueError("overlap")
        self.check_profile_scopes(folder, project=True)

    def root(self, row) -> Path:
        # Include archived/offline projects. Never touch their folders to check
        # ownership. This gate also covers dispatch and resuming old workspaces.
        retry = self.db.setting(_UNCLAIMED + row["id"], False)
        folder = Path(row["root"])
        _separate_projects(folder, self._registered_roots(folder if retry else None), adding=retry)
        try:
            root = local_folder(row["root"], project=True)
            info = root.stat()
            if (identity(root), str(info.st_dev), str(info.st_ino)) != (
                    row["root_key"], row["root_device"], row["root_number"]):
                raise ValueError("root_changed")
        except (ValueError, OSError) as exc:
            raise ValueError("root_changed") from exc
        # After a restart another provider's default profile can be located
        # inside an existing checkout. Check it before reusing the vault.
        self._check_location(root)
        if retry:
            self.profile(row, preview=True)
        return root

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

    def peer_checkpoints(self, row) -> tuple[str, ...]:
        # Do not read another scope's checkout, conversation or archive.
        peers = self.db.rows(
            "SELECT CASE WHEN json_valid(latest) THEN json_extract(latest, '$.id') END AS checkpoint "
            "FROM projects WHERE root_key=? AND root_device=? AND root_number=? "
            "AND id<>? AND latest IS NOT NULL",
            (row["root_key"], row["root_device"], row["root_number"], row["id"]),
        )
        return tuple(p["checkpoint"] for p in peers)

    def vault(self, row: dict) -> Vault:
        root = self.root(row)
        key = row["id"]
        if key not in self._vaults:
            current = self.db.project(key)
            if (current["snapshots"] or current["last_saved"]) and not current["latest"]:
                raise ValueError("history_mismatch")
            self._vaults[key] = Vault(root, self.project_dir(key) / "history", project_id=key,
                                      checkpoint=current["latest"], other_ids=self.peer_checkpoints(current))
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
        self._check_location(folder)
        home = adapters.profile_home(agent, Path(selected["profile"]) if selected["profile"] else None)
        binding = (identity(folder), agent, identity(home))
        account = folder_identity(config_directory(agent, selected["profile"]))
        existing = self.db.rows(
            "SELECT p.id,p.profile,p.profile_key,b.device,b.folder_number FROM projects p "
            "LEFT JOIN project_bindings b ON p.id=b.project WHERE p.root_key=? AND p.agent=?", binding[:2])
        match = next((item for item in existing if item["profile_key"] == binding[2]), None)
        if match:
            key = match["id"]
            with self.lock(key):
                previous = self.db.project(key)
                if previous["profile"] != selected["profile"]:
                    raise ValueError("project_profile_alias")
                if previous["archived"]:
                    raise ValueError("project_archived")
                if not previous["active"] and previous["log_path"]:
                    raise ValueError("project_session_paused")
                self.activate(key)
                return key
        # A selector reused for a different home, or the same account folder
        # under a new name, must not create two indistinguishable histories.
        if any(item["profile"] == selected["profile"] or
               (account != ("", "") and (item["device"], item["folder_number"]) == account)
               for item in existing):
            raise ValueError("project_profile_alias")
        key = fresh_id()
        fields = {field: "" for field in FIELDS}
        fields["goal"] = checked_text(goal)
        info = folder.stat()
        with self.lock(key):
            with self.db.transaction() as conn:
                # Serialize the scope check with registration. No observer, vault
                # or snapshot is created when the user selects a nested project.
                _separate_projects(folder, self._registered_roots(folder), adding=True, selected_info=info)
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
                self._failed_initial_capture(key, exc)
                raise
        return key

    def _failed_initial_capture(self, key, exc):
        # A sync failure can occur *after* the snapshot transaction committed.
        # Only an opened, still verifiable and empty vault may yield its scope.
        empty = False
        if vault := self._vaults.get(key):
            try:
                status = vault.status()
                empty = (status["snapshots"] == 0 and status["latest"] is None
                         and not status["pending_recovery"])
            except Exception:
                pass  # Preserve the capture error and keep the registration reserved.
        code = "storage_full" if code_for(exc) == "storage_full" else "protection"
        with self.db.transaction() as conn:
            conn.execute("UPDATE projects SET error=?,active=0 WHERE id=?", (code, key))
            if empty:
                conn.execute("INSERT INTO meta(name,value) VALUES (?,'true') ON CONFLICT(name) "
                             "DO UPDATE SET value='true'", (_UNCLAIMED + key,))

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
        vault = self.vault(row)
        status = vault.status()
        latest = status["latest"]
        cleanup = bool(status.get("cleanup_pending"))
        if status["pending_recovery"] and not cleanup:
            self.db.execute("UPDATE projects SET error='pending_recovery' WHERE id=?", (row["id"],))
            raise ValueError("pending_recovery")
        # A committed snapshot and its safety backup must be visible even
        # while a locked staging file prevents the next save.
        self.db.execute(
            "UPDATE projects SET latest=?,snapshots=?,last_saved=?,last_checked=?,error=? WHERE id=?",
            (dump(latest) if latest else None, status["snapshots"], latest["at"] if latest else None,
             utc(), "cleanup_pending" if cleanup else None, row["id"]),
        )
        if latest:
            vault.indexed(dump(latest))
        if cleanup:
            raise ValueError("cleanup_pending")

    def capture(self, row, reason: str, force=False):
        marker = _UNCLAIMED + row["id"]
        retry = self.db.setting(marker, False)
        if retry:
            # Reserve before writing, including manual captures of paused rows.
            # Concurrent registrations use the same registry transaction lock.
            with self.db.transaction() as conn:
                self.root(row)
                conn.execute("UPDATE meta SET value='false' WHERE name=?", (marker,))
        try:
            vault = self.vault(row)
            status = vault.status()
            if status["pending_recovery"] and not status.get("cleanup_pending"):
                raise ValueError("pending_recovery")
            snapshot = vault.capture(reason, force=force)
            self.sync(row)
            return snapshot
        except Exception as exc:
            if retry:
                self._failed_initial_capture(row["id"], exc)
            raise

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
        if in_library(parent, self.data):
            raise ValueError("invalid_session_file")
        if sys.platform == "darwin":
            log = parent / log.name
        profile = self.profile(row, preview=not refresh)
        selected = config_directory(row["agent"], row["profile"])
        before = folder_identity(selected)
        native = False
        for agent, folder in self._profile_scopes(parent):
            if within_scope(parent, folder):
                if agent != row["agent"] or folder != selected or not parent.is_relative_to(folder):
                    raise ValueError("session_profile_mismatch")
                log_directory = {"codex": "sessions", "claude": "projects", "gemini": "tmp"}[row["agent"]]
                if not parent.is_relative_to(folder / log_directory):
                    raise ValueError("invalid_session_file")
                if is_sensitive_path(str(parent.relative_to(folder) / log.name)):
                    raise ValueError("invalid_session_file")
                native = True
        # A different tool's log under a renamed account must not be accepted
        # as a manually exported transcript from an arbitrary location.
        for parent_scope, (agent, home) in self._bound_accounts(parent):
            if not native or parent_scope != selected or (agent, home) != (row["agent"], row["profile_key"]):
                raise ValueError("session_profile_mismatch")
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
