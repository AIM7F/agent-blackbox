"""Typed application operations. File changes and launches must be explicit requests."""
from __future__ import annotations

from pathlib import Path
import time

from . import __version__, adapters, continuity
from .privacy import contains_secret
from .projects import AGENTS, Projects, checked_text
from .storage import Registry, local_folder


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


def packet_view(packet, language):
    return {"packet": packet, "markdown": continuity.render_packet(packet, language),
            "json": continuity.dump_packet(packet)}


class Service:
    def __init__(self, data: Path):
        data = data.absolute()
        data.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.data = local_folder(str(data))
        self.db = Registry(self.data)
        self.projects = Projects(self.data, self.db)
        self.schedulers = {}
        self.agent_cache = []
        self.next_detection = 0.0
        self.language = self.db.setting("language", "zh")
        self.blocked = set(self.db.setting("blocked_agents", ["claude"]))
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
        if time.monotonic() >= self.next_detection:
            self.agent_cache = adapters.detect()
            self.next_detection = time.monotonic() + 30
        return {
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
            for scheduler in self.schedulers.values():
                for run in scheduler.list_runs():
                    if self._busy(run) and self._providers(run).intersection(blocked):
                        raise ValueError("active_run")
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
            self.schedulers[key] = Scheduler(root, directory, self.projects.vault(row),
                                             authorize=lambda agent, label: agent not in self.blocked)
        return self.schedulers[key]

    def _runs(self, row):
        key = row["id"]
        if key not in self.schedulers and not (self.projects.project_dir(key) / "collaboration").is_dir():
            return []
        return self._scheduler(row).list_runs()

    @staticmethod
    def _busy(run):
        return run["status"] in ("running", "queued", "pausing", "stopping") or any(
            t["status"] in ("running", "collecting") for t in run.get("tasks", [])
        )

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

    def _packet(self, row, target):
        if target is not None and target not in AGENTS:
            raise ValueError("unsupported_agent")
        project = self.projects.public(row, self.language)
        if not project["goal"]:
            original = self.db.rows("SELECT text FROM events WHERE project=? AND kind='request' "
                                    "ORDER BY sequence LIMIT 1", (row["id"],))
            if original:
                project["goal"] = original[0]["text"]
        events = self.db.events(row["id"], 250)
        snapshots = self.projects.vault(row).history(100)
        return continuity.build_packet(project, list(reversed(events)), snapshots, self._runs(row), target)

    def _start(self, row, method, params):
        confirm(params)
        if not row["active"] or row["archived"]:
            raise ValueError("paused")
        if any(self._busy(r) for r in self._runs(row)):
            raise ValueError("active_run")
        self.projects.profile(row)
        if method == "handoff":
            agents = self._selected([params["target"]])
            text = params.get("text", "")
            if not isinstance(text, str) or contains_secret(text):
                raise ValueError("unsafe_text")
            context = checked_text(text, 32000, required=True)
            goal = self._public(row["id"])["goal"] or (
                "根据已确认的交接材料继续未完成的工程任务。" if self.language == "zh" else
                "Continue the unfinished project task described in the reviewed handoff."
            )
        else:
            agents = self._selected(params["agents"])
            raw = params["goal"]
            if not isinstance(raw, str) or contains_secret(raw):
                raise ValueError("unsafe_text")
            goal = checked_text(raw, 16000, required=True)
            context = continuity.render_packet(self._packet(row, None), self.language, max_chars=6000)
        self.projects.capture(row, "before-run")
        run = self._scheduler(row).start(goal, agents, context=context)
        if not self._public(row["id"])["goal"]:
            self.projects.set_fields(row, {"goal": goal})
        self.db.record(row["id"], "request", goal, source="user")
        self.projects.sync(row)
        return run

    def _control(self, row, params):
        action = params["action"]
        confirm(params)
        scheduler = self._scheduler(row)
        run = scheduler.get(params["run"])
        if action not in {"stop", "pause"}:
            if not row["active"] or row["archived"]:
                raise ValueError("paused")
            self.projects.profile(row)
            if self._providers(run).intersection(self.blocked):
                raise ValueError("agent_blocked")
        agent = self._selected([params["agent"]])[0] if params.get("agent") else None
        return scheduler.control(params["run"], action, params.get("task"), agent)

    def request(self, method: str, params: dict):
        if not isinstance(params, dict) or not isinstance(method, str):
            raise ValueError("invalid_request")
        if method == "state":
            return self._state()
        if method == "settings":
            return self._settings(params["fields"])
        if method == "acknowledge":
            self.db.set_values(interrupted=False)
            self.db.interrupted = False
            return None
        if method == "protect":
            return self._public(self.projects.protect(**params))
        if method == "add_profile":
            return self.projects.add_profile(**params)
        if method == "remove_profile":
            confirm(params)
            selected = self.projects.resolve_profile(params["agent"], params["profile"])
            for row in self.db.projects():
                for run in self._runs(row):
                    if any(u["id"] == selected["id"] and u["label"] == selected["label"]
                           for u in run.get("authorized", [])):
                        raise ValueError("profile_used")
            return self.projects.remove_profile(params["agent"], params["profile"])
        if method == "inspect_packet":
            return packet_view(continuity.load_packet(params["text"]), params.get("language", self.language))

        key = params.get("project")
        if not isinstance(key, str) or len(key) != 32:
            raise ValueError("unknown_project")
        with self.projects.lock(key):
            row = self.db.project(key)
            return self._project_action(row, method, params)

    def _project_action(self, row, method, params):
        key = row["id"]
        if method in {"pause", "archive"}:
            if method == "archive":
                confirm(params)
            if any(self._busy(r) for r in self._runs(row)):
                raise ValueError("active_run")
            self.projects.deactivate(key, archive=method == "archive")
            return self._public(key)
        if method in {"resume", "unarchive"}:
            self.projects.activate(key)
            return self._public(key)
        if method == "edit":
            self.projects.set_fields(row, params["fields"])
            return self._public(key)
        if method == "events":
            return self.db.events(key, limit(params))
        if method == "add_note":
            kind = params.get("kind", "note")
            if kind not in ("decision", "note", "request"):
                raise ValueError("invalid_request")
            return self.db.record(key, kind, checked_text(params["text"], required=True))
        if method == "session_directory":
            return str(adapters.session_directory(row["agent"], self.projects.root(row), self.projects.profile(row)))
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
        if method == "packet":
            return packet_view(self._packet(row, params.get("target")), params.get("language", self.language))
        if method == "import_packet":
            confirm(params)
            packet = continuity.load_packet(params["text"])
            text = continuity.render_packet(packet, self.language)
            self.db.record(key, "note", text, source="import")
            return None
        if method == "capture":
            return self.projects.capture(row, "manual", force=True)
        if method == "history":
            return self.projects.vault(row).history(limit(params))
        if method == "files":
            return sorted(self.projects.vault(row).manifest(params["snapshot"]))
        if method == "diff":
            return self.projects.vault(row).diff(params["snapshot"])
        if method == "preview":
            return self.projects.vault(row).preview(params["snapshot"], params["path"])
        if method == "restore":
            paths, expected = selection(params)
            if any(self._busy(r) for r in self._runs(row)):
                raise ValueError("active_run")
            restored = self.projects.vault(row).restore(params["snapshot"], paths, expected)
            self.projects.sync(row)
            return restored
        if method == "project_path":
            return str(self.projects.root(row))
        if method == "runs":
            return self._runs(row)
        if method in {"start", "handoff"}:
            return self._start(row, method, params)
        if method == "control":
            return self._control(row, params)
        if method == "proposals":
            return self._scheduler(row).preview(params["run"])
        if method == "proposal_preview":
            return self._scheduler(row).proposal_preview(params["run"], params["path"])
        if method == "integrate":
            paths, expected = selection(params)
            result = self._scheduler(row).integrate(params["run"], paths, expected)
            self.projects.sync(row)
            return result
        if method == "workspace_path":
            run = self._scheduler(row).get(params["run"])
            job = next((t for t in run["tasks"] if t["id"] == params["task"]), None)
            if not job or not job.get("workspace"):
                raise ValueError("invalid_run")
            folder = local_folder(job["workspace"])
            scope = self.projects.project_dir(key) / "collaboration" / "work" / run["id"]
            if not folder.is_relative_to(scope):
                raise ValueError("invalid_run")
            return str(folder)
        raise ValueError("invalid_request")
