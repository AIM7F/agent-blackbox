"""Typed application operations. File changes and launches must be explicit requests."""
from __future__ import annotations

from collections import OrderedDict
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time

from . import __version__, adapters, continuity
from .connections import configured_fields, launch_config, requires_proxy, library_route
from .privacy import contains_secret, is_sensitive_path
from .projects import AGENTS, Projects, checked_text, confirmed_missing_checkout
from .storage import Registry, checked_directory_path, local_folder, overlaps
from .messages import message
from .vault_io import directory_identity, trusted_directory, write_new_export
from .vault_paths import read_regular


def confirm(params):
    if params.get("confirmed") is not True:
        raise ValueError("confirmation")


def selection(params):
    confirm(params)
    paths, expected = params.get("paths"), params.get("expected")
    if (not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths)
            or not isinstance(expected, dict) or len(paths) != len(set(paths)) or set(paths) != set(expected)):
        raise ValueError("nothing_selected")
    return paths, expected


def limit(params):
    value = params.get("limit", 200)
    if type(value) is not int or not 1 <= value <= 1000:
        raise ValueError("invalid_request")
    return value


def offset(params):
    value = params.get("offset", 0)
    if type(value) is not int or not 0 <= value < 2**31:
        raise ValueError("invalid_request")
    return value


def packet_view(packet, language):
    return {"packet": packet, "markdown": continuity.render_packet(packet, language),
            "json": continuity.dump_packet(packet)}


class Service:
    def __init__(self, data: Path):
        data = data.absolute()
        if sys.platform == "darwin":
            data = checked_directory_path(data)
        data.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.data = local_folder(str(data))
        self.db = Registry(self.data)
        self.projects = Projects(self.data, self.db)
        self.schedulers = {}
        self.comparisons = OrderedDict()
        self.rescue = None
        self.agent_cache = []
        self.next_detection = 0.0
        self.language = self.db.setting("language", "zh")
        self.blocked = set(self.db.setting("blocked_agents", ["claude", "antigravity"]))
        if not self.db.setting("agy_consent_set", False):
            self.blocked.add("antigravity")
        self.route = library_route(self.data)
        if self.route is not None or requires_proxy():
            flags = {"agy_requires_proxy": True}
            if self.route is not None:
                flags["agy_requires_file"] = True
            for field in ({"model", "upstream"} if self.route else configured_fields()):
                flags["agy_requires_" + field] = True
            self.db.set_values(**flags)
        self.require_proxy = bool(self.db.setting("agy_requires_proxy", False))
        self.require_file = bool(self.db.setting("agy_requires_file", False))
        self.required_fields = {name for name in ("model", "upstream") if
                                self.db.setting("agy_requires_" + name, False)}
        self._closed = False

    def close(self, *, clean=True):
        if self._closed:
            return
        self._closed = True
        self.projects.close()
        for scheduler in self.schedulers.values():
            scheduler.shutdown()
        self.db.close(clean=clean)

    def _public(self, key):
        return self.projects.public(self.db.project(key), self.language)

    def _state(self):
        try:
            low = shutil.disk_usage(self.data).free < 1024 ** 3
            warning = message("storage_low", self.language) if low else None
        except OSError:
            warning = message("storage", self.language)
        if time.monotonic() >= self.next_detection:
            self.agent_cache = adapters.detect()
            self.next_detection = time.monotonic() + 30
        return {
            "portable": False, "storage_warning": warning,
            "agy_guard": self.require_proxy,
            "projects": [self.projects.public(p, self.language) for p in self.db.projects()],
            "profiles": self.projects.profiles(), "agents": self.agent_cache, "language": self.language,
            "blocked_agents": sorted(self.blocked), "version": __version__, "data_dir": str(self.data),
            "tray": self.db.setting("tray", True), "autostart": self.db.setting("autostart", False),
            "interrupted": self.db.interrupted,
        }

    def _settings(self, fields):
        if not isinstance(fields, dict) or not set(fields) <= {"language", "tray", "autostart", "blocked_agents"}:
            raise ValueError("invalid_request")
        if fields.get("language", self.language) not in ("zh", "en"):
            raise ValueError("invalid_request")
        if any(type(fields[k]) is not bool for k in ("tray", "autostart") if k in fields):
            raise ValueError("invalid_request")
        if "blocked_agents" in fields:
            blocked = fields["blocked_agents"]
            if not isinstance(blocked, list) or not set(blocked) <= set(AGENTS):
                raise ValueError("invalid_request")
            if any(scheduler.busy_id(providers=set(blocked)) for scheduler in self.schedulers.values()):
                raise ValueError("active_run")
            fields = {**fields, "agy_consent_set": True}
        self.db.set_values(**fields)
        self.language = fields.get("language", self.language)
        self.blocked = set(fields.get("blocked_agents", self.blocked))
        return self._state()

    def _scheduler(self, row):
        from .scheduler import Scheduler
        key = row["id"]
        if key not in self.schedulers:
            root = self.projects.root(row)
            directory = self.projects.project_dir(key) / "collaboration"
            marker = "registered_queue/" + key
            registered = self.db.setting(marker, False)
            queue = Scheduler(root, directory, self.projects.vault(row), require_existing=registered,
                              launch_config=self._launch_config,
                              profile_resolver=self.projects.resolve_profile,
                              authorize=lambda agent, label: self._may_dispatch(key, root, agent),
                              on_event=lambda event: self._record_activity(key, event))
            if not registered:
                try:
                    self.db.set_values(**{marker: True})
                except BaseException:
                    queue.shutdown()
                    raise
            self.schedulers[key] = queue
        return self.schedulers[key]

    def _may_dispatch(self, key, root, agent):
        row = self.db.project(key)
        return bool(agent not in self.blocked and row["active"] and not row["archived"]
                    and self.projects.root(row) == root)

    def _launch_config(self, agent: str, label: str) -> dict:
        if agent == "antigravity":
            # Never silently fall back to the ambient environment if the
            # private file was removed, unreadable, edited or contradicted.
            if self.route != library_route(self.data) or (self.require_file and not self.route):
                raise ValueError("route_unavailable")
            if self.require_proxy and not self.route and (
                    not requires_proxy() or not self.required_fields.issubset(configured_fields())):
                raise ValueError("route_unavailable")
            return launch_config(agent, label, policy=self.route)
        return launch_config(agent, label)

    def _record_activity(self, key, event):
        # The scheduler emits only structured lifecycle metadata, never the agent's transcript.
        fields = (event["agent"], event["task"], event["status"], event.get("error"))
        self.db.record(key, "error" if fields[-1] else "note",
                       " · ".join(str(s) for s in fields if s), source="scheduler", at=event.get("at"))

    def _existing_scheduler(self, row):
        key = row["id"]
        if (key not in self.schedulers and not self.db.setting("registered_queue/" + key, False)
                and not (self.projects.project_dir(key) / "collaboration").is_dir()):
            return None
        return self._scheduler(row)

    def _runs(self, row):
        scheduler = self._existing_scheduler(row)
        return scheduler.list_runs() if scheduler else []

    def _has_busy(self, row, *, except_run=None):
        scheduler = self._existing_scheduler(row)
        return bool(scheduler and scheduler.busy_id(except_run=except_run))

    @staticmethod
    def _providers(run):
        return {entry["id"] for entry in run.get("authorized", [])} | {
            task["agent"] for task in run.get("tasks", [])
        }

    def _check_agent(self, agent):
        if agent not in AGENTS:
            raise ValueError("invalid_profile")
        if agent in self.blocked:
            raise ValueError("agent_blocked")
        if not any(a["id"] == agent and a["available"] for a in adapters.detect()):
            raise ValueError("agent_unavailable")

    def _selected(self, selections):
        if not isinstance(selections, list) or not 1 <= len(selections) <= len(AGENTS):
            raise ValueError("invalid_profile")
        agents = []
        used = set()
        for item in selections:
            if not isinstance(item, dict):
                raise ValueError("invalid_profile")
            agent = item.get("id")
            self._check_agent(agent)
            if agent in used:
                raise ValueError("account_switch")
            used.add(agent)
            agents.append(self.projects.resolve_profile(agent, item.get("profile")))
        return agents

    def _packet(self, row, target, *, saved_only=False):
        if target is not None and target not in AGENTS:
            raise ValueError("unsupported_agent")
        project = self.projects.public(row, self.language)
        if not project["goal"]:
            original = self.db.rows("SELECT text FROM events WHERE project=? AND kind='request' "
                                    "ORDER BY sequence LIMIT 1", (row["id"],))
            if original:
                project["goal"] = original[0]["text"]
        events = self.db.context_events(row["id"])
        if saved_only:
            # Use the timeline's bound, read-only archive. Even looking up
            # a saved queue can initialize a scheduler against the checkout.
            snapshots = self._archive_reader(row).history(100)
            return continuity.build_packet(project, events, snapshots, [], target, saved_only=True)
        snapshots = self.projects.vault(row).history(100)
        return continuity.build_packet(project, events, snapshots, self._runs(row), target)

    def _start(self, row, method, params):
        confirm(params)
        scope = params.get("scope", "team")
        if scope not in ("team", "implementation", "tests", "docs") or method == "handoff" and scope != "team":
            raise ValueError("invalid_scope")
        self.projects.root(row)
        if not row["active"] or row["archived"]:
            raise ValueError("paused")
        if self._has_busy(row):
            raise ValueError("active_run")
        self.projects.profile(row, preview=True)
        if method == "handoff":
            partners = params.get("partners", [])
            if not isinstance(partners, list) or len(partners) > 1:
                raise ValueError("invalid_profile")
            agents = self._selected([params["target"], *partners])
            # The optional checkbox authorizes a separate Codex tester and
            # reviewer, not an arbitrary second provider or backup author.
            if partners and agents[1]["id"] != "codex":
                raise ValueError("invalid_profile")
            text = params.get("text", "")
            if not isinstance(text, str) or contains_secret(text):
                raise ValueError("unsafe_text")
            context = checked_text(text, 32000, required=True)
            goal = (
                "根据已确认的交接材料继续未完成的工程任务。" if self.language == "zh" else
                "Continue the unfinished project task described in the reviewed handoff."
            )
        else:
            agents = self._selected(params["agents"])
            raw = params["goal"]
            if not isinstance(raw, str) or contains_secret(raw):
                raise ValueError("unsafe_text")
            goal = checked_text(raw, 16000, required=True)
            # Never expand a previously approved brief from the current event log.
            # In particular an unlinked conversation or imported note may remain
            # in personal history without being authorized for a new team.
            selected = params.get("history", "")
            if not isinstance(selected, str) or contains_secret(selected):
                raise ValueError("unsafe_text")
            context = checked_text(selected, 12000)
        self.projects.profile(row, confirmed=True)
        self.projects.capture(row, "before-run")
        scheduler = self._scheduler(row)
        if method == "handoff":
            run = scheduler._new_run(goal, agents, context=context, handoff=True)
        else:
            run = (scheduler.start(goal, agents, context=context) if scope == "team"
                   else scheduler.start(goal, agents, context=context, scope=scope))
        if method == "start" and not self._public(row["id"])["goal"]:
            self.projects.set_fields(row, {"goal": goal})
        self.db.record(row["id"], "request" if method == "start" else "note", goal, source="user")
        self.projects.sync(row)
        return run

    def _control(self, row, params):
        action = params["action"]
        confirm(params)
        # Allow stop/pause of an already-running job even if its source was
        # disconnected. Never dispatch into a replacement at the same path.
        if action not in {"stop", "pause"}:
            self.projects.root(row)
        scheduler = self._scheduler(row)
        run = scheduler.get(params["run"])
        if action not in {"stop", "pause"}:
            if not row["active"] or row["archived"]:
                raise ValueError("paused")
            if scheduler.busy_id(except_run=run["id"]):
                raise ValueError("active_run")
            self.projects.profile(row, confirmed=True)
            if self._providers(run).intersection(self.blocked):
                raise ValueError("agent_blocked")
        agent = self._selected([params["agent"]])[0] if params.get("agent") else None
        # Forward the caller's exact selection, including missing values.
        # Reading a replacement version here would silently renew stale consent.
        return scheduler.control(params["run"], action, params.get("task"), agent,
                                 expected_task=params.get("expected_task"))

    def request(self, method: str, params: dict):
        if not isinstance(params, dict) or not isinstance(method, str):
            raise ValueError("invalid_request")
        if method == "state":
            if params.get("rescan") is True:
                self.next_detection = 0.0
            return self._state()
        if method == "settings":
            return self._settings(params["fields"])
        if method == "prepare_quit":
            # Private desktop action. Shutdown, EOF and crash cleanup never
            # authorize additional access to project files or session logs.
            confirm(params)
            expires = params.get("expires")
            if (set(params) != {"confirmed", "expires"} or type(expires) is not int
                    or not 0 < expires < 2**53 or self._closed):
                raise ValueError("invalid_request")
            return self.projects.prepare_quit(expires)
        if method == "acknowledge":
            self.db.set_values(interrupted=False)
            self.db.interrupted = False
            return None
        if method == "protect":
            key = self.projects.protect(**params)
            # Selecting a previously paused folder can reactivate it here.
            self._invalidate_previews(key)
            return self._public(key)
        if method == "add_profile":
            return self.projects.add_profile(**params)
        if method == "remove_profile":
            confirm(params)
            selected = next((p for p in self.projects.profiles() if p["id"] == params["agent"]
                             and p["profile"] and p["profile"] == params["profile"]), None)
            if not selected:
                raise ValueError("invalid_profile")
            for row in self.db.projects():
                scheduler = self._existing_scheduler(row)
                if scheduler and scheduler.uses_profile(selected["id"], selected["profile"]):
                    raise ValueError("profile_used")
            return self.projects.remove_profile(params["agent"], params["profile"])
        if method == "inspect_packet":
            return packet_view(continuity.load_packet(params["text"]), params.get("language", self.language))
        if method == "inspect_file":
            path = Path(params["file"])
            if (path.suffix.lower() != ".json" or not path.is_absolute() or is_sensitive_path(str(path))
                    or path.name.casefold() in {"package.json", "settings.json", "config.json"}):
                raise ValueError("invalid_packet")
            try:
                parent = local_folder(str(path.parent))
                if sys.platform == "darwin":
                    path = parent / path.name
                content, _ = read_regular(path, limit=continuity.MAX_PACKET_BYTES)
                packet = continuity.load_packet(content.decode("utf-8-sig"))
            except (ValueError, OSError, UnicodeError) as exc:
                raise ValueError("invalid_packet") from exc
            return packet_view(packet, params.get("language", self.language))
        if method == "write_export":
            # This method is private to the native Save dialog, never in the renderer allowlist.
            confirm(params)
            body = self.request("validate_export", params)
            if params["format"] == "json" and body != params["text"]:
                raise ValueError("invalid_packet")
            self._write_export(params.get("file"), params["format"], body)
            return True
        if method == "validate_export":
            if params["format"] == "json":
                return continuity.dump_packet(continuity.load_packet(params["text"]))
            if params["format"] != "md":
                raise ValueError("invalid_packet")
            text = params["text"]
            if not isinstance(text, str) or len(text) > 32000 or contains_secret(text):
                raise ValueError("unsafe_text")
            return checked_text(text, 32000, required=True)

        key = params.get("project")
        if not isinstance(key, str) or len(key) != 32:
            raise ValueError("unknown_project")
        # Only opted-in timeline polls can defer. Never return cached project
        # data or open an alternate reader when the normal lock is unavailable.
        defer = method in ("history", "events") and params.get("defer_if_busy") is True
        lock = self.projects.lock(key)
        if not lock.acquire(timeout=0.125 if defer else -1):
            return {"pending": True}
        try:
            row = self.db.project(key)
            return self._project_action(row, method, params)
        finally:
            lock.release()

    def _archive_reader(self, row):
        from .vault import RescueVault
        # Folder identity is shared by separate registrations of a checkout.
        # Fetch only other scopes' checkpoint IDs, including paused/archived
        # ones. Never inspect a sibling checkout, log or vault to check this.
        if not row["latest"]:
            raise ValueError("rescue_unavailable")
        return RescueVault(self.projects.project_dir(row["id"]) / "history",
                           row["root_key"], row["root_device"], row["root_number"],
                           checkpoint=row["latest"], other_ids=self.projects.peer_checkpoints(row),
                           project_id=row["id"])

    def _history_source(self, row, params):
        # The desktop viewer never opens the checkout or replays its pending
        # transactions. Comparisons and in-place edits still require the root.
        if params.get("saved") is True:
            return self._archive_reader(row)
        return self.projects.vault(row)

    def _write_export(self, name, extension, body):
        if not isinstance(name, str) or not name or "\0" in name:
            raise ValueError("export_destination")
        file = Path(name)
        if (not file.is_absolute() or file.suffix.casefold() != "." + extension
                or file.name.casefold() in {"config.json", "settings.json", "package.json"}
                or file.name.casefold().startswith(".blackbox-export-")
                or os.name == "nt" and os.path.isreserved(file.name)
                or is_sensitive_path(name) or contains_secret(file.name)):
            raise ValueError("export_destination")
        try:
            if sys.platform == "darwin":
                file = checked_directory_path(file.parent) / file.name
            owner = trusted_directory(file.parent)
            # Includes paused and archived projects. A subsequent collaboration
            # must never pick up a transfer merely because it shares a folder.
            self._check_rescue_folder(file.parent, file)
        except (ValueError, OSError) as exc:
            raise ValueError("export_destination") from exc
        try:
            write_new_export(file, owner, body.encode("utf-8"))
        except FileExistsError as exc:
            raise ValueError("export_exists") from exc

    def _check_rescue_folder(self, parent, destination):
        # The chosen parent can be the user's projects folder. Never put the
        # actual new directory inside a project, profile or the app library.
        if destination.parent != parent or not destination.is_absolute():
            raise ValueError("rescue_destination")
        projects = self.db.rows("SELECT root,root_device,root_number FROM projects")
        reserved = [self.data, *(Path(item["root"]) for item in projects)]
        try:
            self.projects.check_profile_scopes(destination, destination=True)
        except ValueError as exc:
            raise ValueError("rescue_destination") from exc
        if any(overlaps(destination, folder) for folder in reserved):
            raise ValueError("rescue_destination")
        # The source or a default or named account may have been renamed on the
        # same volume. Check the selected destination's ancestors against the
        # stored identities. Never look up a missing checkout to do so.
        owned = {(r["root_device"], r["root_number"]) for r in projects}
        if sys.platform == "darwin":
            device, number = directory_identity(self.data)
            owned.add((str(device), str(number)))
        owned.update((r["device"], r["folder_number"]) for r in self.db.rows(
            "SELECT device,folder_number FROM profile_bindings UNION "
            "SELECT device,folder_number FROM project_bindings WHERE device<>''"))
        for folder in (parent, *parent.parents):
            device, number = directory_identity(folder)
            if (str(device), str(number)) in owned:
                raise ValueError("rescue_destination")

    def _rescue(self, row, method, params):
        current, self.rescue = self.rescue, None
        key = row["id"]
        version = params.get("snapshot")
        if not isinstance(version, str) or not version or len(version) > 128:
            raise ValueError("rescue_unavailable")
        if method == "rescue_preview":
            parent = local_folder(params.get("parent"), project=True)
            result = self._archive_reader(row).preview(version, parent)
            target = Path(result["destination"])
            self._check_rescue_folder(parent, target)
            self.rescue = (key, version, result["proof"], parent, target, time.monotonic() + 600)
            return result
        confirm(params)
        if (not current or current[:3] != (key, version, params.get("proof"))
                or time.monotonic() >= current[5]):
            raise ValueError("rescue_stale")
        # The service retrieves the grant's parent itself. No save request
        # may redirect this operation to a different directory.
        parent = local_folder(str(current[3]), project=True)
        self._check_rescue_folder(parent, current[4])
        result = self._archive_reader(row).save_as(version, parent, current[2])
        return {**result, "proof": ""}

    def _sync_written(self, row, receipt):
        # The vault has already committed both versions. Indexing trouble
        # must not encourage the user to submit the same write a second time.
        try:
            self.projects.sync(row)
        except (ValueError, OSError, sqlite3.Error) as exc:
            if str(exc) == "cleanup_pending" and receipt.get("cleanup_pending") is True:
                return  # This write committed. Refresh the UI with its real receipt.
            if str(exc) in {"pending_recovery", "cleanup_pending"}:
                raise
            raise ValueError("applied_sync_pending") from None

    def _invalidate_previews(self, key):
        """Expire pending confirmations for this project without opening a dormant queue."""
        for comparison in tuple(self.comparisons):
            if comparison[0] == key:
                self.comparisons.pop(comparison, None)
        if self.rescue and self.rescue[0] == key:
            self.rescue = None
        if scheduler := self.schedulers.get(key):
            scheduler.invalidate_previews()

    def _project_action(self, row, method, params):
        key = row["id"]
        # Archive must be reversed explicitly, even for stale controls from
        # a project that was still active when the screen was opened.
        if row["archived"] and method in {"pause", "resume", "restore"}:
            raise ValueError("project_archived")
        if row["agent"] == "antigravity" and method in {"session_directory", "link_session", "resume_session"}:
            raise ValueError("unsupported_session")
        if method in {"pause", "archive"}:
            if method == "archive":
                confirm(params)
            try:
                busy = self._has_busy(row)
            except ValueError as exc:
                # The original checkout may be gone or overlap a newer project.
                # A foreign library must never prevent stopping its observer.
                # The library has one owner and this project is locked. Only
                # freezing a cold record is safe. Never bypass a live queue.
                if key in self.schedulers:
                    raise
                if str(exc) not in {"project_overlap", "overlap", "history_mismatch"} and not (
                        str(exc) == "root_changed" and confirmed_missing_checkout(row)):
                    raise
                busy = False
                self.db.execute("UPDATE projects SET error=? WHERE id=?", (str(exc), key))
            if busy:
                raise ValueError("active_run")
            self.projects.deactivate(key, archive=method == "archive")
            self._invalidate_previews(key)
            return self._public(key)
        if method in {"resume", "unarchive"}:
            self._invalidate_previews(key)
        if method == "unarchive" and row["archived"]:
            try:
                self.projects.root(row)
                self.projects.profile(row, preview=True)
            except (OSError, ValueError) as exc:
                # Keep the record visible for independent recovery without
                # starting an observer on an unknown folder or account.
                problem = str(exc) if str(exc) in {"root_changed", "project_overlap", "overlap"} else "profile_changed"
                self.db.execute("UPDATE projects SET archived=0,active=0,error=? WHERE id=?", (problem, key))
                return self._public(key)
        if method in {"resume", "unarchive"}:
            self.projects.activate(key)
            return self._public(key)
        if method == "edit":
            self.projects.set_fields(row, params["fields"])
            return self._public(key)
        if method == "events":
            return self.db.events(key, limit(params), offset(params))
        if method == "add_note":
            kind = params.get("kind", "note")
            if kind not in ("decision", "note", "request"):
                raise ValueError("invalid_request")
            return self.db.record(key, kind, checked_text(params["text"], required=True))
        if method == "session_directory":
            return str(adapters.session_directory(row["agent"], self.projects.root(row),
                                                  self.projects.profile(row, preview=True)))
        if method == "link_session":
            confirm(params)
            self.projects.link(row, Path(params["log"]))
            return self._public(key)
        if method == "unlink_session":
            self.projects.unlink(key)
            return self._public(key)
        if method == "resume_session":
            confirm(params)
            self._check_agent(row["agent"])
            return self.projects.native_resume(row)
        if method == "team_brief":
            return continuity.render_packet(self._packet(row, None), self.language, max_chars=6000)
        if method == "packet":
            saved = params.get("saved", False)
            if type(saved) is not bool:
                raise ValueError("invalid_request")
            packet = self._packet(row, params.get("target"), saved_only=saved)
            view = packet_view(packet, params.get("language", self.language))
            if saved:
                # Only an explicit local request sets this flag. Imported
                # document metadata cannot select a service access mode.
                view["saved_only"] = True
            return view
        if method == "import_packet":
            confirm(params)
            packet = continuity.load_packet(params["text"])
            text = continuity.render_packet(packet, self.language)
            self.db.record(key, "note", text, source="import")
            return None
        if method == "capture":
            return self.projects.capture(row, "manual", force=True)
        if method == "history":
            return self._history_source(row, params).history(limit(params), offset=offset(params))
        if method == "files":
            return sorted(self._history_source(row, params).manifest(params["snapshot"]))
        if method in {"rescue_preview", "rescue_save"}:
            return self._rescue(row, method, params)
        if method == "diff":
            changes = self.projects.vault(row).diff(params["snapshot"])
            comparison = (key, params["snapshot"])
            self.comparisons[comparison] = {c["path"]: c["before"] for c in changes}
            self.comparisons.move_to_end(comparison)
            while len(self.comparisons) > 6:
                self.comparisons.popitem(last=False)
            return changes
        if method == "preview":
            if params.get("saved") is True:
                return self._archive_reader(row).preview_file(params["snapshot"], params["path"])
            return self.projects.vault(row).preview(params["snapshot"], params["path"])
        if method == "restore":
            paths, expected = selection(params)
            if self._has_busy(row):
                raise ValueError("active_run")
            comparison = self.comparisons.pop((key, params["snapshot"]), {})
            if any(p not in comparison or comparison[p] != expected[p] for p in paths):
                raise ValueError("stale")
            restored = self.projects.vault(row).restore(params["snapshot"], paths, expected)
            self._sync_written(row, restored)
            return restored
        if method == "project_path":
            return str(self.projects.root(row))
        if method == "runs":
            paged = params.get("paged", False)
            if type(paged) is not bool:
                raise ValueError("invalid_request")
            if not paged:
                return self._runs(row)
            size, start = params.get("limit", 50), offset(params)
            if type(size) is not int or not 1 <= size <= 50:
                raise ValueError("invalid_request")
            scheduler = self._existing_scheduler(row)
            if not scheduler:
                return {"items": [], "total": 0, "busy_id": None, "busy_offset": None}
            return scheduler.page(size, start)
        if method in {"run_history_review", "run_history_approve"}:
            self.projects.root(row)
            self.projects.profile(row, preview=True)
            scheduler = self._existing_scheduler(row)
            if not scheduler:
                raise ValueError("history_review")
            if method == "run_history_review":
                return scheduler.review_history(params["run"])
            confirm(params)
            return scheduler.review_history(params["run"], approval=params)
        if method in {"start", "handoff"}:
            return self._start(row, method, params)
        if method == "control":
            return self._control(row, params)
        if method in {"proposals", "proposal_preview", "integrate"}:
            # Even a proposal diff captures a pre-merge snapshot. Inactive
            # projects may still display saved tasks and review evidence.
            if row["archived"]:
                raise ValueError("project_archived")
            if not row["active"]:
                raise ValueError("paused")
            self.projects.root(row)
        if method == "proposals":
            return self._scheduler(row).preview(params["run"])
        if method == "proposal_preview":
            return self._scheduler(row).proposal_preview(params["run"], params["path"])
        if method == "integrate":
            paths, expected = selection(params)
            proposed = params.get("proposed")
            if not isinstance(proposed, dict) or set(proposed) != set(paths):
                raise ValueError("stale")
            if self._has_busy(row, except_run=params["run"]):
                raise ValueError("active_run")
            result = self._scheduler(row).integrate(params["run"], paths, expected, proposed=proposed)
            self._sync_written(row, result)
            return result
        if method == "workspace_path":
            folder = self._scheduler(row).workspace_path(params["run"], params["task"])
            scope = self.projects.project_dir(key) / "collaboration" / "work" / params["run"]
            if not folder.is_relative_to(scope):
                raise ValueError("invalid_run")
            return str(folder)
        raise ValueError("invalid_request")
