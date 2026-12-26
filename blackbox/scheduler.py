"""Persistent, local-first collaboration controller. Only confirmed merges touch the project."""
from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any

from . import adapters
from .jobs_plan import instructions, owns, plan, review_result, roles
from .jobs_process import execute
from .jobs_workspace import Workspaces
from .privacy import redact
from .storage import InstanceLock, dump, fresh_id, local_folder, overlaps, utc
from .vault_paths import Excluded, IgnoreRules, check_regular, path_key, validate_content, validate_path


_PENDING = {"verdict": "pending", "reviewed_files": [], "tests": "unverified", "reason": ""}
_ACTIVE = ("running", "collecting")
_PROVIDERS = ("codex", "claude", "gemini")
_QUOTA = re.compile(r"quota|rate.?limit|credit balance|usage limit|too many requests|\b429\b|额度|配額", re.I)
_ACCESS = re.compile(r"sign.?in|not.logged.in|log.in|authentication|reauth|unauthorized|forbidden|\b40[13]\b", re.I)
_OFFLINE = re.compile(r"timed? ?out|connection|unreachable|unavailable|reset by peer|temporar|\b50[0234]\b", re.I)
_DENIED = {"status": "failed", "error": "agent_disabled",
           "detail": "This agent is no longer authorized. Select another approved agent."}


@dataclass
class _Attempt:
    cancel: threading.Event = field(default_factory=threading.Event)
    future: Future | None = None


def _task(run: dict, task_id: str) -> dict:
    for task in run["tasks"]:
        if task["id"] == task_id:
            return task
    raise ValueError("Choose an existing task.")


def _public(value: Any) -> Any:
    """Internal proposal IDs, paths to agent profiles and shared memory stay in the service."""
    if isinstance(value, dict):
        return {key: _public(item) for key, item in value.items() if not key.startswith("_")}
    if isinstance(value, list):
        return [_public(item) for item in value]
    return value


def _failure(code: int, message: str) -> tuple[str, str]:
    if _QUOTA.search(message):
        return "quota", "Provider quota or service limit reached. No automatic account switching."
    if _ACCESS.search(message):
        return "access", "The provider requires sign-in or permission. Check its existing CLI."
    if _OFFLINE.search(message):
        return "offline", "The provider could not connect. Check the authorized agent's connection."
    if code < 0 or code >= 0x80000000 or code in (1, 9, 137, 143):
        return "interrupted", "The worker stopped before completing its task."
    return "failed", "The provider could not finish this task. Review the agent settings or reassign it."


def _combine(run: dict) -> None:
    proposals, sources, conflicts = {}, {}, set()
    for task in run["tasks"]:
        if task["id"] == "review":
            continue
        for path, value in task["_changes"].items():
            key = path_key(path)
            if not owns(task["id"], path):
                conflicts.add(path)
            if key in sources:
                conflicts.update([path, sources[key]])
                continue
            sources[key] = path
            proposals[path] = value
    run["_proposal"] = proposals
    run["changes"] = len(proposals)
    run["conflicts"] = sorted(conflicts)


def _derive_state(run: dict) -> None:
    """Derive the user-facing state from persisted work, never from a worker's summary."""
    _combine(run)
    tasks = run["tasks"]
    review = _task(run, "review")
    if run["_mode"] != "active":
        run["status"] = run["_mode"]
        return
    if any(t["status"] in _ACTIVE for t in tasks):
        run["status"] = "review" if review["status"] in _ACTIVE else "running"
        run["detail"] = "Inspecting the assembled changes." if run["status"] == "review" else "Workers are editing separate copies."
    elif run["conflicts"]:
        run["status"] = "blocked"
        run["detail"] = "Overlapping or out-of-scope edits need review. Take over the affected task or retry it."
    elif any(t["status"] in ("failed", "manual", "blocked") for t in tasks):
        run["status"] = "blocked"
        run["detail"] = "One or more tasks need attention. Completed work has been preserved."
    elif review["status"] == "done":
        run["status"] = "ready" if run["review"]["verdict"] == "approve" else "review"
        run["detail"] = run["review"]["reason"]
    else:
        run["status"] = "queued"
        run["detail"] = "Waiting for eligible workers."


class Scheduler:
    """One owner per protected project/profile directory, two parallel workers by default."""

    def __init__(
        self, root: Path, data: Path, vault, *, max_workers: int = 2, timeout: float = 1200,
        authorize: Callable[[str, str], bool] | None = None,
    ):
        self.root = local_folder(str(root), project=True)
        self.data = Path(data).absolute()
        if overlaps(self.root, self.data.resolve()) or any(
            parent.is_symlink() or parent.is_junction() for parent in (self.data, *self.data.parents)
        ):
            raise ValueError("Store collaboration data outside the protected project.")
        self.data.mkdir(mode=0o700, exist_ok=True, parents=True)
        self.data = local_folder(str(self.data))
        for name in ("queue.lock", "queue.sqlite3", "queue.sqlite3-wal", "queue.sqlite3-shm", "queue.sqlite3-journal"):
            try:
                check_regular((self.data / name).lstat())
            except FileNotFoundError:
                pass
        if not 1 <= max_workers <= 4 or not 0 < timeout <= 86400:
            raise ValueError("Invalid worker or timeout setting.")
        self._owner = InstanceLock(self.data / "queue.lock")
        self._lock = threading.RLock()
        self._controls = threading.Lock()
        self._active: dict[tuple[str, str], _Attempt] = {}
        self._previews: dict[str, dict] = {}
        self._closed = False
        self._capacity, self._timeout = max_workers, timeout
        self._authorize = authorize
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="AgentWorker")
        self.vault = vault
        self._db = None
        try:
            self._work = Workspaces(self.root, self.data, vault)
            self._db = sqlite3.connect(self.data / "queue.sqlite3", timeout=10, check_same_thread=False)
            self._db.execute("PRAGMA trusted_schema=OFF")
            if self._db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
                raise ValueError("This queue requires a newer version of Agent Blackbox.")
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs(
                    id TEXT PRIMARY KEY, created TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS run_order ON runs(created);
                PRAGMA user_version = 1;
            """)
            identity = sha256(os.fsencode(os.path.normcase(str(self.root)))).hexdigest()
            with self._db:
                self._db.execute("INSERT OR IGNORE INTO metadata VALUES ('scope',?)", (identity,))
                owner = self._db.execute("SELECT value FROM metadata WHERE key='scope'").fetchone()
                if owner[0] != identity:
                    raise ValueError("This queue belongs to another protected project.")
            self._recover()
        except BaseException:
            self._pool.shutdown()
            if self._db is not None:
                self._db.close()
            self._owner.close()
            raise

    def _save(self, run: dict) -> None:
        _derive_state(run)
        run["updated"] = utc()
        with self._db:
            self._db.execute(
                "INSERT INTO runs VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "status=excluded.status,payload=excluded.payload",
                (run["id"], run["at"], run["status"], dump(run)),
            )
        self._previews.pop(run["id"], None)

    def _load(self, run_id: str) -> dict:
        row = self._db.execute("SELECT payload FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise ValueError("This collaboration was not found in the selected project.")
        return json.loads(row[0])

    def _recover(self) -> None:
        rows = self._db.execute(
            "SELECT payload FROM runs WHERE status <> 'integrated'"
        ).fetchall()
        for (raw,) in rows:
            run = json.loads(raw)
            if run.get("_commit"):
                # Vault owns the durable rollback journal. Never replay user writes here.
                current = self._work.current()
                pending = run.pop("_commit")
                if all(current.get(path) == run["_proposal"][path] for path in pending):
                    run["_applied"].extend(pending)
                    run["integrated_files"] = sorted(run["_applied"])
                    run["_mode"] = "integrated" if len(run["_applied"]) == len(run["_proposal"]) else "active"
                    run["detail"] = "Previously approved file changes were already present after restart."
                else:
                    run["_mode"] = "active"
                self._save(run)
                continue
            runnable = any(
                task["status"] == "queued"
                and all(_task(run, name)["status"] == "done" for name in task["depends"])
                for task in run["tasks"]
            )
            if not any(t["status"] in _ACTIVE for t in run["tasks"]) and (
                run["_mode"] != "active" or not runnable
            ):
                continue
            mode = "stopped" if run["_mode"] == "stopped" else "paused"
            for task in run["tasks"]:
                if task["status"] in _ACTIVE:
                    task.update(status=mode, detail="Interrupted. The previous workspace was retained.",
                                finished_at=utc())
                    self._archive(task)
                    task["pid"] = None
            run.update(_mode=mode, detail="Recovered local progress after interruption. Resume when ready.")
            self._save(run)

    def get(self, run_id: str) -> dict:
        with self._lock:
            return _public(self._load(run_id))

    def list_runs(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT payload FROM runs ORDER BY created DESC, rowid DESC LIMIT ?", (max(1, min(limit, 100)),)
            )
            return [_public(json.loads(row[0])) for row in rows]

    def _agent(self, value: dict) -> dict:
        if not isinstance(value, dict) or value.get("id") not in _PROVIDERS:
            raise ValueError("Choose an installed supported agent.")
        name = value["id"]
        profile = value.get("profile")
        if profile is not None:
            profile = local_folder(str(profile))
            if overlaps(self.root, profile) or overlaps(self.data, profile):
                raise ValueError("Keep agent account directories outside project and queue folders.")
        # Bind the selector and directory identity, never inspect credential contents.
        effective = adapters.profile_home(name, profile).resolve()
        if name == "gemini":
            effective = effective / ".gemini"
        if overlaps(self.root, effective) or overlaps(self.data, effective):
            raise ValueError("An agent profile overlaps the selected work folders.")
        info = effective.stat() if effective.is_dir() else None
        identity = f"{os.path.normcase(str(effective))}:{info.st_dev if info else ''}:{info.st_ino if info else ''}"
        return {"id": name, "label": redact(str(value.get("label") or name))[:100],
                "profile": str(profile) if profile else None,
                "identity": sha256(os.fsencode(identity)).hexdigest()}

    def _permitted(self, agent: dict) -> bool:
        if self._authorize is None:
            return True
        try:
            return self._authorize(agent["id"], agent["label"]) is True
        except Exception:
            # An unavailable authorization source can never grant new access.
            return False

    def start(self, goal: str, agents: list[dict], *, context: str = "") -> dict:
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 32_000 or "\0" in goal:
            raise ValueError("Enter one project request, up to 32,000 characters.")
        if not isinstance(context, str) or len(context) > 32_000 or "\0" in context:
            raise ValueError("The selected project memory exceeds the context limit.")
        if not isinstance(agents, list) or not 1 <= len(agents) <= 12:
            raise ValueError("Select at least one agent for collaboration.")
        selected = [self._agent(a) for a in agents]
        if not all(self._permitted(agent) for agent in selected):
            raise ValueError("agent_disabled")
        if len({(a["id"], a["identity"]) for a in selected}) != len(selected):
            raise ValueError("Choose each agent environment once. Workers can share one authorized CLI.")
        goal = redact(goal.strip())
        with self._lock:
            if self._closed:
                raise RuntimeError("The collaboration service is closing.")
            snapshot = self.vault.capture(reason="collaboration", force=True)
            if not snapshot:
                raise ValueError("A current protected baseline is required.")
            baseline = self.vault.manifest(snapshot["id"])
            blueprint = plan(goal, list(baseline))
            run = {
                "id": fresh_id(), "at": utc(), "goal": goal, "_context": redact(context),
                "_agents": selected, "_snapshot": snapshot["id"], "_mode": "active",
                "authorized": [{"id": item["id"], "label": item["label"]} for item in selected],
                "_ignore": IgnoreRules(self.root).fingerprint, "_applied": [], "plan": blueprint,
                "tasks": [], "review": dict(_PENDING), "conflicts": [], "changes": 0,
            }
            reviewer = next((i for i, a in enumerate(selected) if a["id"] == "codex"), 0)
            for index, descriptor in enumerate(roles(blueprint)):
                choice = reviewer if descriptor["id"] == "review" else index % len(selected)
                agent = selected[choice]
                run["tasks"].append({
                    **descriptor, "agent": agent["id"], "label": agent["label"], "_choice": choice,
                    "status": "queued", "detail": "Waiting for dependencies." if descriptor["depends"] else "Queued.",
                    "attempt": 0, "started_at": None, "finished_at": None, "pid": None,
                    "workspace": None, "files": [], "_changes": {}, "output": "", "evidence": [],
                    "attempts": [], "_retries": 0, "feedback": "", "error": None,
                })
            self._save(run)
            self._drive()
            return self.get(run["id"])

    def _drive(self) -> None:
        if self._closed or len(self._active) >= self._capacity:
            return
        rows = self._db.execute(
            "SELECT payload FROM runs WHERE status IN ('queued','running','blocked','review') "
            "ORDER BY created,rowid"
        ).fetchall()
        for (raw,) in rows:
            run = json.loads(raw)
            if run["_mode"] != "active":
                continue
            for task in run["tasks"]:
                if len(self._active) >= self._capacity:
                    return
                if task["status"] != "queued" or any(
                    _task(run, name)["status"] != "done" for name in task["depends"]
                ):
                    continue
                if task["id"] == "review" and (run["conflicts"] or not run["_proposal"]):
                    continue
                task["attempt"] += 1
                folder = self._work.path(run["id"], task["id"], task["attempt"])
                task.update(status="running", detail="Preparing a separate working copy.", started_at=utc(),
                            finished_at=None, workspace=str(folder), pid=None, output="", evidence=[], error=None,
                            exit_code=None, launched_at=None)
                self._save(run)
                key = (run["id"], task["id"])
                attempt = self._active[key] = _Attempt()
                attempt.future = self._pool.submit(self._worker, key, attempt, self._load(run["id"]))

    def _update_live(self, key: tuple, **fields) -> None:
        with self._lock:
            if key not in self._active or self._active[key].cancel.is_set():
                return
            run = self._load(key[0])
            task = _task(run, key[1])
            task.update(**fields)
            self._save(run)

    def _clean(self, value: str, run: dict) -> str:
        clean = redact(str(value))
        local = [str(self.root), str(self.data), str(Path.home())]
        local.extend(a["profile"] for a in run["_agents"] if a["profile"])
        for path in sorted(set(local), key=len, reverse=True):
            for representation in {path, path.replace("\\", "/"), path.replace("\\", "\\\\")}:
                clean = re.sub(re.escape(representation), "[local]", clean, flags=re.IGNORECASE)
        return clean

    def _evidence(self, events: list[dict], run: dict) -> list[dict]:
        receipts = []
        for event in events:
            if event.get("kind") not in ("test", "command", "result", "error"):
                continue
            receipts.append({
                "kind": event["kind"], "command": self._clean(event.get("command") or "", run)[:400],
                "text": self._clean(event.get("output") or event.get("text") or "", run)[-1000:],
                "exit_code": event.get("exit_code") if type(event.get("exit_code")) is int else None,
                "truncated": bool(event.get("truncated")),
            })
        return receipts[-24:]

    def _worker(self, key: tuple, active: _Attempt, run: dict) -> None:
        task = _task(run, key[1])
        result = {"status": "failed", "error": "worker", "detail": "The worker could not complete. Its folder has been retained."}
        try:
            if not active.cancel.is_set():
                result = self._perform(key, active, run, task)
        except Excluded:
            result.update(error="excluded", detail="An unsupported or sensitive file was detected. Inspect the isolated copy.")
        except (OSError, ValueError, sqlite3.Error) as exc:
            code = str(exc) if isinstance(exc, ValueError) else ""
            detail = {
                "agent_unavailable": "The selected CLI is not installed or could not be located.",
                "gemini_home_required": "Choose the account home containing its .gemini folder.",
                "profile_changed": "The selected account environment changed. Verify the profile and start a new run.",
                "invalid_directory": "The selected agent environment is unavailable.",
            }.get(code, "The isolated task could not be staged or verified. Check available storage and the selected CLI.")
            result.update(error="configuration" if code else "workspace", detail=detail)
        finally:
            with self._lock:
                self._finalize(key, active, result)

    def _perform(self, key: tuple, active: _Attempt, run: dict, task: dict) -> dict:
        agent = run["_agents"][task["_choice"]]
        if not self._permitted(agent):
            return dict(_DENIED)
        if self._agent(agent)["identity"] != agent["identity"]:
            raise ValueError("profile_changed")
        review = task["id"] == "review"
        additions = run["_proposal"] if review else task.get("_seed", {})
        workspace = self._work.materialize(run, task, additions, active.cancel)
        if active.cancel.is_set():
            return {}
        self._update_live(key, _materialized=task["attempt"])
        material = self._work.review_material(run) if review else ""
        prompt = instructions(run, task, material)
        profile = Path(agent["profile"]) if agent["profile"] else None
        spec = adapters.build_job(agent["id"], workspace, prompt, profile, read_only=review)
        entry_count = 2 if Path(spec["argv"][0]).name.lower() in {"node", "node.exe"} else 1
        for executable in spec["argv"][:entry_count]:
            candidate = Path(executable)
            if not candidate.is_absolute():
                raise ValueError("agent_unavailable")
            resolved = candidate.resolve(strict=True)
            if resolved.is_relative_to(self.root) or resolved.is_relative_to(self.data):
                raise ValueError("agent_unavailable")

        def started(pid):
            self._update_live(key, pid=pid, launched_at=utc(), detail="Independent verification in progress." if review else "Agent is working in its own folder.")

        if not self._permitted(agent):
            return dict(_DENIED)
        if IgnoreRules(self.root).fingerprint != run["_ignore"]:
            return {"status": "failed", "error": "excluded",
                    "detail": "The exclusion rules changed. Start a new collaboration with the current scope."}
        result = execute(spec["argv"], workspace, adapters.child_environment(spec["env"]),
                         spec["stdin"], active.cancel, started, timeout=self._timeout)
        if active.cancel.is_set():
            return {}
        if result.truncated:
            return {"status": "failed", "error": "output_limit", "detail": "Agent output exceeded the safety limit."}
        if result.timed_out:
            return {"status": "failed", "error": "timeout", "detail": "The agent exceeded the task time limit."}
        parsed = adapters.parse_output(agent["id"], result.stdout)
        evidence = self._evidence(parsed["events"], run)
        fields = {"exit_code": result.code, "evidence": evidence, "output": self._clean(parsed["text"], run)[:5000]}
        if result.code or parsed["failed"]:
            category, message = _failure(result.code, result.stderr + "\n" + result.stdout[-12_000:])
            return {**fields, "status": "failed", "error": category, "detail": message}
        self._update_live(key, status="collecting", detail="Checking the files and recording evidence.")
        if review:
            expected = self.vault.manifest(run["_snapshot"])
            for path, value in additions.items():
                if value is None:
                    expected.pop(path, None)
                else:
                    expected[path] = value
            if self._work.collect(run, task, baseline=expected):
                return {**fields, "status": "failed", "error": "review_write",
                        "detail": "The reviewer modified its working copy. The review cannot be trusted."}
            verdict = review_result(parsed["text"], [] if parsed.get("partial") else parsed["events"], list(additions))
            verdict["reason"] = self._clean(verdict["reason"], run)
            return {**fields, "status": "done", "detail": verdict["reason"], "_review": verdict}
        return {**fields, **self._result(task["id"], self._work.collect(run, task))}

    @staticmethod
    def _result(role: str, proposals: dict) -> dict:
        if not proposals:
            return {"status": "failed", "error": "no_changes", "detail": "No eligible file changes were found."}
        conflicts = [p for p in proposals if not owns(role, p)]
        return {
            "_changes": proposals, "files": list(proposals),
            "status": "blocked" if conflicts else "done",
            "error": "scope" if conflicts else None,
            "detail": "Changes are outside this task's ownership." if conflicts else "File changes recorded for independent review.",
        }

    @staticmethod
    def _archive(task: dict) -> None:
        keys = ("attempt", "agent", "label", "pid", "status", "started_at", "launched_at", "finished_at",
                "exit_code", "detail", "error", "files")
        record = {name: task.get(name) for name in keys}
        task["attempts"] = [*task["attempts"][-19:], record]

    def _finalize(self, key: tuple, active: _Attempt, result: dict) -> None:
        self._active.pop(key, None)
        run = self._load(key[0])
        task = _task(run, key[1])
        task["finished_at"] = utc()
        if active.cancel.is_set():
            task.update(status="stopped" if run["_mode"] == "stopped" else "paused",
                        detail="The isolated process stopped. Its previous work folder is retained.")
        else:
            if "_review" in result:
                run["review"] = result.pop("_review")
            task.update(result)
        self._archive(task)
        task["pid"] = None
        # A single bounded retry for interruption or connectivity only. Never rotate
        # environment selectors, inspect credentials, or retry auth and quota failures.
        if task["status"] == "failed" and task["error"] in ("offline", "interrupted") and not task["_retries"]:
            task["_retries"] += 1
            self._retain_partial(run, task)
            choices = run["_agents"]
            if task["error"] == "offline":
                backup = next((i for i, a in enumerate(choices) if a["id"] != task["agent"]), None)
                if backup is not None:
                    self._assign(task, choices, backup)
            task.update(status="queued", detail="Retrying once in a separate folder.")
        self._save(run)
        self._drive()

    @staticmethod
    def _assign(task: dict, choices: list[dict], index: int) -> None:
        task.update(_choice=index, agent=choices[index]["id"], label=choices[index]["label"])

    def _retain_partial(self, run: dict, task: dict) -> None:
        """Never replay an unconfirmed deletion from a crashed or interrupted worker."""
        if task["id"] == "review" or task.get("_materialized") != task["attempt"]:
            return
        try:
            proposals = self._work.collect(run, task)
        except (ValueError, OSError):
            return
        task["_seed"] = {
            path: value for path, value in proposals.items() if owns(task["id"], path) and value is not None
        }

    def _prepare_manual(self, run: dict, task: dict) -> None:
        if task["id"] == "review":
            raise ValueError("Independent review must use a separate agent. Reassign it or take over a source task.")
        if task.get("_materialized") == task["attempt"]:
            folder = self._work.path(run["id"], task["id"], task["attempt"])
            if folder.is_dir() and local_folder(str(folder)).is_relative_to(self.data):
                task["workspace"] = str(folder)
                return
        task["attempt"] += 1
        while self._work.path(run["id"], task["id"], task["attempt"]).exists():
            task["attempt"] += 1
        folder = self._work.materialize(run, task, task.get("_seed", {}), threading.Event())
        task.update(workspace=str(folder), _materialized=task["attempt"])

    @staticmethod
    def _invalidate_review(run: dict, task: dict) -> None:
        review = _task(run, "review")
        task["feedback"] = run["review"].get("reason", "")
        run["review"] = dict(_PENDING)
        if task["id"] != "review":
            review.update(status="queued", detail="Waiting for an updated proposal.", finished_at=None,
                          pid=None, output="", evidence=[], files=[], error=None, _retries=0)

    def control(
        self, run_id: str, action: str, task_id: str | None = None, agent: dict | None = None,
    ) -> dict:
        """Pause drains owned processes. Continuing creates a fresh, sanitized attempt."""
        if action not in ("pause", "resume", "stop", "retry", "reassign", "takeover", "complete"):
            raise ValueError("Unknown collaboration action.")
        with self._controls:
            with self._lock:
                if self._closed:
                    raise RuntimeError("The collaboration service is closing.")
                run = self._load(run_id)
                mode = run["_mode"]
                if mode in ("integrated", "committing"):
                    raise ValueError("An approved integration cannot be modified.")
                if action in ("pause", "resume", "stop") and task_id:
                    raise ValueError("Use pause, resume or stop on the collaboration.")
                choice = None
                if action == "resume":
                    if mode not in ("paused", "stopped"):
                        raise ValueError("This collaboration is not paused.")
                    for task in run["tasks"]:
                        if task["status"] in ("paused", "stopped"):
                            self._retain_partial(run, task)
                            task.update(status="queued", detail="Resuming in a fresh working copy.")
                    run["_mode"] = "active"
                    self._save(run)
                    self._drive()
                    return self.get(run_id)
                if action in ("pause", "stop"):
                    run["_mode"] = "paused" if action == "pause" else "stopped"
                    run["detail"] = "The queue and completed results have been preserved."
                    targets = {t["id"] for t in run["tasks"]}
                else:
                    task = _task(run, task_id)
                    if run["_applied"]:
                        raise ValueError("Some files were already integrated. Start a fresh run to revise the proposal.")
                    if action == "reassign":
                        selected = self._agent(agent)
                        choice = next((i for i, a in enumerate(run["_agents"])
                                       if a["id"] == selected["id"] and a["identity"] == selected["identity"]), None)
                        if choice is None:
                            raise ValueError("Choose one of the environments authorized at the start.")
                        if task.get("error") == "quota" and selected["id"] == task["agent"] and choice != task["_choice"]:
                            raise ValueError("Do not switch accounts to bypass a provider's quota.")
                    if action == "complete" and task["status"] != "manual":
                        raise ValueError("Take over the task before saving manual work.")
                    if action == "takeover" and task_id == "review":
                        raise ValueError("The independent reviewer cannot approve its own edits.")
                    targets = {task_id, "review"}
                    run["_mode"] = "paused"  # keep new dependencies from starting while workers drain
                self._save(run)
                stopping = [
                    attempt for (rid, role), attempt in self._active.items()
                    if rid == run_id and role in targets
                ]
                for attempt in stopping:
                    attempt.cancel.set()
            for attempt in stopping:
                if attempt.future is not None:
                    attempt.future.result()
            with self._lock:
                run = self._load(run_id)
                if action in ("pause", "stop"):
                    return _public(run)
                task = _task(run, task_id)
                run["_mode"] = mode if mode != "stopped" else "paused"
                try:
                    if action == "complete":
                        changes = self._work.collect(run, task)
                        self._invalidate_review(run, task)
                        task.update(self._result(task_id, changes))
                        task.update(finished_at=utc(), pid=None, exit_code=None, evidence=[], output="Manual edits.")
                        self._archive(task)
                    elif action == "takeover":
                        self._prepare_manual(run, task)
                        self._invalidate_review(run, task)
                        task.update(status="manual", detail="Edit only this task's isolated folder, then save your work.",
                                    files=[], _changes={}, error=None)
                    else:
                        self._retain_partial(run, task)
                        self._invalidate_review(run, task)
                        if choice is not None:
                            self._assign(task, run["_agents"], choice)
                        task.update(status="queued", detail="Queued for another attempt.", files=[], _changes={},
                                    _retries=0, error=None)
                finally:
                    self._save(run)
                    self._drive()
                return self.get(run_id)

    def preview(self, run_id: str) -> list[dict]:
        with self._lock:
            run = self._load(run_id)
            rows = self._work.preview(run)
            self._previews[run_id] = {row["path"]: dict(row) for row in rows}
            return rows

    def proposal_preview(self, run_id: str, path: str) -> dict:
        with self._lock:
            return self._work.proposal_preview(self._load(run_id), path)

    def integrate(self, run_id: str, paths: list[str], expected: dict) -> dict:
        """Consume a reviewed preview. Vault takes a full safety backup and rechecks each preimage."""
        if not isinstance(paths, list) or not paths or not isinstance(expected, dict):
            raise ValueError("Select proposed files and confirm their current versions.")
        for path in paths:
            validate_path(path)
        if len(set(paths)) != len(paths) or set(paths) != set(expected):
            raise ValueError("The selected paths do not match the confirmed versions.")
        with self._controls, self._lock:
            run = self._load(run_id)
            if run["status"] != "ready" or run["review"]["verdict"] != "approve" or run["review"]["tests"] != "passed":
                raise ValueError("An independent review with passing test evidence is required before integration.")
            previous = self._previews.get(run_id, {})
            current = {item["path"]: item for item in self._work.preview(run)}
            changes = {}
            for path in paths:
                row = current.get(path)
                if not row or previous.get(path) != row or row["conflict"] or row["before"] != expected[path]:
                    raise ValueError("The project changed or the preview expired. Compare files again before merging.")
                content = self._work.read(row["after"]) if row["after"] else None
                if content is not None:
                    validate_content(path, content)
                changes[path] = content
            run.update(_mode="committing", _commit=paths, detail="Creating a safety backup and applying approved files.")
            self._save(run)
            try:
                receipt = self.vault.apply_changes(changes, expected, reason="merge")
            except BaseException:
                run.pop("_commit", None)
                run["_mode"] = "active"
                self._save(run)
                raise
            run.pop("_commit")
            run["_applied"].extend(paths)
            run["integrated_files"] = sorted(run["_applied"])
            run["_mode"] = "integrated" if len(run["_applied"]) == len(run["_proposal"]) else "active"
            run["detail"] = "All reviewed files were integrated after a safety backup."
            self._save(run)
            return {**receipt, "run": _public(run)}

    def shutdown(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            for run_id, _ in set(self._active):
                run = self._load(run_id)
                run.update(_mode="paused", detail="Paused when Agent Blackbox closed.")
                self._save(run)
            for active in self._active.values():
                active.cancel.set()
        self._pool.shutdown(wait=True)
        self._db.close()
        self._owner.close()
