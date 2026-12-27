"""Persistent, local-first collaboration controller. Only confirmed merges touch the project."""
from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import threading
from typing import Any

from . import adapters
from .jobs_activity import Activity, category
from .jobs_plan import (
    current_test_receipt, existing_tests, instructions, owns, plan, review_events, review_result, roles,
    worker_roles,
)
from .jobs_process import execute
from .jobs_workspace import Workspaces
from .privacy import contains_secret, redact
from .storage import InstanceLock, dump, fresh_id, local_folder, overlaps, utc
from .vault_paths import Excluded, IgnoreRules, check_regular, path_key, validate_content, validate_path


_PENDING = {"verdict": "pending", "reviewed_files": [], "tests": "unverified", "reason": ""}
_STALE_REVIEW = "The saved approval needs a fresh independent review before integration."
_ACTIVE = ("running", "collecting")
_NO_TASK_PRECONDITION = object()
_TASK_VERSION = ("attempt", "status", "agent", "label")
_LEGACY_HANDOFF_GOALS = {
    "根据已确认的交接材料继续未完成的工程任务。",
    "Continue the unfinished project task described in the reviewed handoff.",
}
_SAVE_ERRORS = (sqlite3.Error, OSError)
_SAVE_DETAIL = "Queue storage unavailable. An update is pending. Check free space before closing."
_PROVIDERS = ("codex", "claude", "gemini", "antigravity")
_HOME_KEYS = {"codex": "CODEX_HOME", "claude": "CLAUDE_CONFIG_DIR", "gemini": "GEMINI_CLI_HOME"}
_DAG = {"implementation": [], "tests": [], "review": ["implementation", "tests"]}
_CORRUPT = "This collaboration record is incomplete. Start a new run from a protected snapshot."
_MOVED = "The original workspace could not be verified at this location. The saved record is unchanged."
_DENIED = {"status": "failed", "error": "agent_disabled",
           "detail": "This agent is no longer authorized. Select another approved agent."}
_ROUTE_ERROR = {"status": "failed", "error": "route_unavailable",
                "detail": "The required local launch settings could not be verified. No agent was started."}
_LOOPBACK = re.compile(r"http://(?:127\.0\.0\.1|localhost|\[::1\]):([1-9][0-9]{0,4})/?", re.I)


class _MovedWorkspace(ValueError):
    """A well-formed old run that must not be opened or dispatched here."""

    def __init__(self, run: dict):
        super().__init__("workspace_moved")
        self.goal = run.get("goal")
        self.agents = run["_agents"]


@dataclass
class _Attempt:
    cancel: threading.Event = field(default_factory=threading.Event)
    future: Future | None = None
    number: int = 0
    live: dict = field(default_factory=dict)
    result: dict | None = None
    cancelled: bool = False
    finished_at: str | None = None


def _task(run: dict, task_id: str) -> dict:
    for task in run["tasks"]:
        if task["id"] == task_id:
            return task
    raise ValueError("Choose an existing task.")


def _check_task_version(task: dict, expected: object) -> None:
    """Compare the confirmation dialog's selection under the scheduler lock."""
    if (type(expected) is not dict or set(expected) != set(_TASK_VERSION)
            or type(expected["attempt"]) is not int or expected["attempt"] < 0
            or any(type(expected[k]) is not str for k in ("status", "agent", "label"))
            or any(expected[k] != task[k] for k in _TASK_VERSION)):
        raise ValueError("task_changed")


def _eligible(run: dict, task: dict) -> bool:
    return (task["status"] == "queued"
            and (not run["_applied"] or task["id"] == "review")
            and not task.get("_must_reassign")
            and all(_task(run, name)["status"] == "done" for name in task["depends"])
            and (task["id"] != "review" or bool(run["_proposal"] and not run["conflicts"])))


def _needs_resume(run: dict) -> bool:
    """Independent queued work can remain even when a sibling is blocked."""
    return (run["_mode"] == "active" and not any(t["status"] in _ACTIVE for t in run["tasks"])
            and any(_eligible(run, t) for t in run["tasks"]))


def _public(value: Any) -> Any:
    """Internal proposal IDs, paths to agent profiles and shared memory stay in the service."""
    if isinstance(value, dict):
        visible = {key: _public(item) for key, item in value.items() if not key.startswith("_")}
        if value.get("_must_reassign"):
            visible["needs_assignment"] = True
        return visible
    if isinstance(value, list):
        return [_public(item) for item in value]
    return value


def _failure(code: int, message: str) -> tuple[str, str]:
    issue = category(message)
    descriptions = {
        "approval_required": "The CLI declined an unattended tool request. No additional permissions were granted.",
        "quota": "Provider quota or service limit reached. No automatic account switching.",
        "access": "The provider requires sign-in or permission. Check its existing CLI.",
        "offline": "The provider could not connect. Check the authorized agent's connection.",
        "configuration": "This CLI could not use the selected settings. Check its supported version.",
        "permissions": "The provider could not access an isolated file or operation.",
    }
    if issue in descriptions:
        return issue, descriptions[issue]
    if code < 0 or code >= 0x80000000 or code in (1, 9, 137, 143):
        return "interrupted", "The worker stopped before completing its task."
    return "failed", "The provider could not finish this task. Review the agent settings or reassign it."


def _combine(run: dict) -> None:
    proposals, sources, conflicts = {}, {}, set()
    scope = run["plan"].get("scope", "team")
    for task in run["tasks"]:
        if task["id"] == "review":
            continue
        for path, value in task["_changes"].items():
            key = path_key(path)
            if not owns(task["id"], path, scope=scope):
                conflicts.add(path)
            if key in sources:
                conflicts.update([path, sources[key]])
                continue
            sources[key] = path
            proposals[path] = value
    run["_proposal"] = proposals
    run["changes"] = len(proposals)
    run["conflicts"] = sorted(conflicts)


def _fingerprint(value) -> str:
    return sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def _scope_binding(run: dict) -> str:
    """Detect an altered file scope or a changed test target set after a restart."""
    contract = [[task[k] for k in ("id", "scope", "acceptance", "depends")] for task in run["tasks"]]
    return _fingerprint(["scope-v1", run["id"], run["_snapshot"], run["plan"]["scope"],
                         contract, run.get("_suite_digest")])


def _dependencies(run: dict) -> dict:
    scope = run["plan"].get("scope", "team")
    if scope == "team":
        if "_scope_binding" in run or "_suite_digest" in run:
            raise ValueError
        return _DAG
    writers = worker_roles(scope)
    if (run.get("_handoff") or run["plan"].get("handoff")
            or run.get("_scope_binding") != _scope_binding(run)
            or any(r["owners"] != list(writers) for r in run["plan"]["requirements"])):
        raise ValueError
    return {**{role: [] for role in writers}, "review": list(writers)}


def _history_binding(run: dict) -> str:
    """Identify the exact team and text previously shown, not a new event-log summary."""
    recipients = [(a["id"], a["label"], a["identity"]) for a in run["_agents"]]
    contract = [[task[k] for k in ("id", "scope", "acceptance")] for task in run["tasks"]]
    record = ["history-v2", run["id"], run["_snapshot"], run["goal"], recipients,
              run["_context"], run["plan"], contract, run.get("_handoff")]
    return sha256(json.dumps(record, separators=(",", ":")).encode()).hexdigest()


def _history_pending(run: dict) -> bool:
    # Older ordinary collaborations could attach a summary without explicit selection.
    if run.get("_context"):
        return run.get("_history_approval") != _history_binding(run)
    # An absent brief must not release text already copied into an older plan.
    blueprint = run["plan"]
    return bool("_history_approval" in run or run.get("_handoff") or blueprint.get("handoff")
                or blueprint.get("memory_hints")
                or any(r.get("source") == "handoff_reference" for r in blueprint.get("requirements", [])))


def _fixed_provider(run: dict, agent: dict) -> bool:
    """Handoffs, protected routes and partial merges never delegate on a connection error."""
    handoff = run.get("_handoff", run["goal"] in _LEGACY_HANDOFF_GOALS and run["plan"].get("handoff"))
    guarded = agent["id"] == "antigravity" and ("proxy" in agent.get("_requires", ()) or agent.get("_policy_failed"))
    return bool(handoff or run["_applied"] or guarded)


def _review_binding(run: dict, verdict: dict, evidence: list) -> str:
    """A consistency fingerprint, not authentication. Mint only from a completed live review."""
    roles_seen = [(t["id"], t["attempt"], t["agent"], t["_choice"],
                   run["_agents"][t["_choice"]]["identity"]) for t in run["tasks"]]
    record = ["review-v1", run["id"], run["_snapshot"], run["_ignore"], run["_proposal"],
              run["goal"], run["_context"], run["plan"], roles_seen, verdict, evidence]
    return sha256(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _current_approval(run: dict) -> bool:
    task = _task(run, "review")
    verdict, evidence = run["review"], task.get("evidence")
    targets = list(run["_proposal"])
    if run["plan"].get("scope") in ("implementation", "docs"):
        receipt = verdict.get("test_receipt")
        targets = receipt.get("matched_files") if isinstance(receipt, dict) else None
        if not isinstance(targets, list) or not targets or _fingerprint(targets) != run.get("_suite_digest"):
            return False
    return (verdict["verdict"] == "approve" and verdict.get("tests") == "passed"
            and bool(run["_proposal"]) and not run["conflicts"]
            and all(t["status"] == "done" and t["attempt"] > 0 for t in run["tasks"])
            and verdict.get("reviewed_files") == sorted(run["_proposal"])
            and type(task.get("exit_code")) is int and task["exit_code"] == 0 and not task.get("error")
            and isinstance(evidence, list) and bool(evidence)
            and current_test_receipt(verdict, targets)
            and bool(task.get("_review_binding"))
            and task["_review_binding"] == _review_binding(run, verdict, evidence))


def _expire_review(run: dict) -> bool:
    # A finished merge remains history. Resolve pending Vault writes before
    # deciding whether any still-unapplied changes need a new review.
    if (run["_mode"] in ("integrated", "committing") or run["review"]["verdict"] != "approve"
            or _current_approval(run)):
        return False
    reviewer = _task(run, "review")
    run["_stale_approval"] = {"review": run["review"], "attempt": reviewer["attempt"],
                              "binding": reviewer.get("_review_binding"), "evidence": reviewer.get("evidence")}
    reviewer["detail"] = _STALE_REVIEW
    run["review"] = {**_PENDING, "verdict": "unverified", "reason": _STALE_REVIEW}
    return True


def _derive_state(run: dict) -> None:
    """Derive the user-facing state from persisted work, never from a worker's summary."""
    _combine(run)
    _expire_review(run)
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
        if run.get("recovery") == "recheck":
            run["detail"] = "Interrupted integration. Compare the current project with the proposal before proceeding."
    else:
        run["status"] = "queued"
        run["detail"] = "Waiting for eligible workers."


class Scheduler:
    """One owner per protected project/profile directory, two parallel workers by default."""

    def __init__(
        self, root: Path, data: Path, vault, *, max_workers: int = 2, timeout: float = 1200,
        authorize: Callable[[str, str], bool] | None = None,
        profile_resolver: Callable[[str, str | None], dict] | None = None,
        on_event: Callable[[dict], None] | None = None,
        launch_config: Callable[[str, str], dict] | None = None,
        require_existing: bool = False,
    ):
        self.root = local_folder(str(root), project=True)
        self.data = Path(data).absolute()
        if overlaps(self.root, self.data.resolve()) or any(
            parent.is_symlink() or parent.is_junction() for parent in (self.data, *self.data.parents)
        ):
            raise ValueError("Store collaboration data outside the protected project.")
        database = self.data / "queue.sqlite3"
        try:
            details = database.lstat()
        except FileNotFoundError:
            details = None
        if details is not None:
            check_regular(details)
        if require_existing and details is None:
            raise ValueError("history_mismatch")
        self.data.mkdir(mode=0o700, exist_ok=True, parents=True)
        self.data = local_folder(str(self.data))
        known_queue = details is not None
        if (known_queue and details.st_size == 0
                or not known_queue and any(self.data.iterdir())):
            # Existing workspaces with a missing database are interrupted
            # history, not an invitation to create an empty replacement.
            raise ValueError("history_mismatch")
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
        self._pending_modes: dict[str, str] = {}
        self._deferred_commits: set[str] = set()
        self._previews: dict[str, dict] = {}
        self._history_preview: tuple[str, str, str] | None = None
        self._closed = False
        self._capacity, self._timeout = max_workers, timeout
        self._authorize = authorize
        self._profile_resolver = profile_resolver
        self._launch_config = launch_config
        self._on_event = on_event
        self._published = {}
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="AgentWorker")
        self.vault = vault
        self._db = None
        try:
            mode = "rw" if known_queue or require_existing else "rwc"
            self._db = sqlite3.connect(database.as_uri() + "?mode=" + mode, uri=True,
                                       timeout=10, check_same_thread=False)
            self._db.execute("PRAGMA trusted_schema=OFF")
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise ValueError("This queue requires a newer version of Agent Blackbox.")
            if known_queue != (version == 1):
                raise ValueError("history_mismatch")
            self._db.execute("PRAGMA synchronous=FULL")
            identity = sha256(os.fsencode(os.path.normcase(str(self.root)))).hexdigest()
            if not known_queue:
                self._db.execute("PRAGMA journal_mode=WAL")
                self._db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE runs(
                        id TEXT PRIMARY KEY, created TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL
                    );
                    CREATE INDEX run_order ON runs(created);
                    CREATE INDEX run_state ON runs(status);
                    PRAGMA user_version = 1;
                """)
            with self._db:
                if not known_queue:
                    self._db.execute("INSERT INTO metadata VALUES ('scope',?)", (identity,))
                owner = self._db.execute("SELECT value FROM metadata WHERE key='scope'").fetchone()
                if not owner or owner[0] != identity:
                    raise ValueError("This queue belongs to another protected project.")
                registered = getattr(self.vault, "project_id", None)
                if isinstance(registered, str):
                    marker = self._db.execute("SELECT value FROM metadata WHERE key='project_id'").fetchone()
                    if marker is None:
                        # Before queue ownership was recorded, every valid run
                        # referenced its own protected project's immutable base.
                        refs = self._db.execute("SELECT CASE WHEN json_valid(payload) "
                                                "THEN json_extract(payload, '$._snapshot') END FROM runs")
                        self.vault.require_queue_history(item[0] for item in refs)
                        self._db.execute("INSERT INTO metadata VALUES ('project_id',?)", (registered,))
                    elif marker[0] != registered:
                        raise ValueError("history_mismatch")
            # A read-only request against an unrelated queue must not even
            # create worker directories or rewrite the database version.
            self._work = Workspaces(self.root, self.data, vault)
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
        if self._history_preview and self._history_preview[0] == run["id"]:
            self._history_preview = None
        if self._on_event:
            for item in run["tasks"]:
                self._emit(run, item)

    def _emit(self, run: dict, task: dict) -> None:
        """Publish only fixed-vocabulary transitions after the queue is durable."""
        activity = task.get("activity") or {}
        key = (run["id"], task["id"])
        issue = task["error"] or activity.get("issue")
        marker = (task["attempt"], task["status"], issue)
        if marker == self._published.get(key):
            return
        try:
            self._on_event({
                "run": run["id"], "task": task["id"], "agent": task["agent"], "at": run["updated"],
                "status": task["status"], "error": issue, "kind": activity.get("kind") or "waiting",
                "commands": activity.get("commands", 0),
            })
        except Exception:
            # A failed secondary timeline sink cannot invalidate a durable queue.
            return
        self._published[key] = marker

    def _load(self, run_id: str) -> dict:
        row = self._db.execute("SELECT payload FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise ValueError("This collaboration was not found in the selected project.")
        return self._decode(run_id, row[0])

    def _decode(self, run_id: str, raw: str) -> dict:
        """Do not dispatch a corrupted dependency graph, selector or workspace binding."""
        try:
            run = json.loads(raw)
            tasks = run["tasks"]
            dependencies = _dependencies(run)
            if (run["id"] != run_id or not re.fullmatch("[a-f0-9]{32}", run_id)
                    or not isinstance(run["_context"], str) or len(run["_context"]) > 32_000
                    or not isinstance(run["plan"].get("requirements", []), list)
                    or any(not isinstance(r, dict) for r in run["plan"].get("requirements", []))
                    or [t["id"] for t in tasks] != list(dependencies)):
                raise ValueError
            moved = []
            for task in tasks:
                role, choice = task["id"], task["_choice"]
                if (task["depends"] != dependencies[role] or type(choice) is not int or choice < 0
                        or run["_agents"][choice]["id"] != task["agent"]
                        or run["_agents"][choice]["label"] != task["label"]):
                    raise ValueError
                scope = run["plan"].get("scope", "team")
                if scope != "team" and any(
                    value is None or not owns(role, path, scope=scope)
                    for path, value in task.get("_seed", {}).items()
                ):
                    raise ValueError
                if task["attempt"]:
                    path = self._work.path(run_id, role, task["attempt"])
                    if str(path) != task["workspace"]:
                        # Lexical check only. Never resolve, open or query the old location.
                        prior = Path(task["workspace"])
                        if (not prior.is_absolute() or ".." in prior.parts or "\0" in str(prior)
                                or str(prior).startswith(("\\\\", "//")) or prior.parts[-3:] != path.parts[-3:]):
                            raise ValueError
                        moved.append(task)
            if run["_mode"] == "committing" and not run.get("_commit"):
                raise ValueError
            applied = run["_applied"] + run.get("_commit", [])
            if len(set(applied)) != len(applied) or not set(applied).issubset(run["_proposal"]):
                raise ValueError
            if applied and any(t["status"] != "done" for t in tasks if t["id"] != "review"):
                raise ValueError
            combined = dict(run)
            _combine(combined)
            if (combined["_proposal"] != run["_proposal"] or combined["conflicts"] != run["conflicts"]):
                raise ValueError
            if run["status"] in {"ready", "committing", "integrated"}:
                review = run["review"]
                if (run["conflicts"] or any(t["status"] != "done" for t in tasks)
                        or review["verdict"] != "approve" or review["tests"] != "passed"
                        or set(review["reviewed_files"]) != set(run["_proposal"])):
                    raise ValueError
            if run["_context"]:
                _history_binding(run)  # validate recipient and snapshot fields before any preview
            if moved:
                # Require every moved attempt to identify the same physical directory,
                # queue, vault and OS user. A matching suffix alone is never evidence.
                try:
                    for task in moved:
                        folder = self._work.check_workspace(run_id, task, moved=True)
                        task["workspace"] = str(folder)
                    for agent in run["_agents"]:
                        self._verify_profile(agent)
                except (OSError, ValueError):
                    raise _MovedWorkspace(run) from None
            if _expire_review(run):
                _derive_state(run)
            return run
        except _MovedWorkspace:
            raise
        except (TypeError, ValueError, IndexError, KeyError, AttributeError, RecursionError):
            raise ValueError(_CORRUPT) from None

    def _reconcile_commit(self, run, *, deferred=False):
        """Never consume an interrupted approval while the file journal is unresolved."""
        pending = run["_commit"]
        try:
            current = self.vault.checked_manifest() if deferred else self._work.current()
            matched = self._work.matches(current, run["_applied"] + pending, run["_proposal"])
        except (ValueError, OSError, sqlite3.Error) as exc:
            if str(exc) in {"pending_recovery", "cleanup_pending"}:
                self._deferred_commits.add(run["id"])
                return
            matched = False
        run.pop("_commit")
        if matched:
            run["recovery"] = "matched"
            run["_applied"].extend(pending)
            run["integrated_files"] = sorted(run["_applied"])
            run["_mode"] = "integrated" if len(run["_applied"]) == len(run["_proposal"]) else "active"
            run["detail"] = "Previously approved file changes were already present after restart."
        else:
            run["_mode"] = "active"
            run["recovery"] = "recheck"
        self._save(run)
        self._deferred_commits.discard(run["id"])

    def _recover(self) -> None:
        rows = self._db.execute(
            "SELECT id,payload FROM runs WHERE status <> 'integrated'"
        ).fetchall()
        for run_id, raw in rows:
            try:
                run = self._decode(run_id, raw)
            except ValueError:
                continue  # Leave the damaged record untouched and protect the other projects.
            if run.get("_commit"):
                # Vault owns the durable rollback journal. Never replay user writes here.
                self._reconcile_commit(run)
                continue
            # Older failed takeovers could leave an active queue with a
            # drained dependency. Reopen it paused instead of reporting a
            # permanently busy queue with no worker capable of finishing it.
            stranded = run["_mode"] == "active" and any(
                t["status"] in ("paused", "stopped") for t in run["tasks"]
            )
            if not stranded and not any(t["status"] in _ACTIVE for t in run["tasks"]) and not _needs_resume(run):
                if self._quarantine_switches(run):
                    self._save(run)
                continue
            mode = "stopped" if run["_mode"] == "stopped" else "paused"
            for task in run["tasks"]:
                if task["status"] in _ACTIVE:
                    task.update(status=mode, detail="Interrupted. The previous workspace was retained.",
                                finished_at=utc())
                    self._archive(task)
                    task["pid"] = None
            self._quarantine_switches(run)
            run.update(_mode=mode, detail="Recovered local progress after interruption. Resume when ready.")
            self._save(run)

    def get(self, run_id: str) -> dict:
        with self._lock:
            self._flush_pending()
            return self._view(self._load(run_id))

    def workspace_path(self, run_id: str, task_id: str) -> Path:
        """Only expose a current, validated attempt, never a path supplied by the caller."""
        with self._lock:
            task = _task(self._load(run_id), task_id)
            if (not task.get("workspace") or not task.get("attempt")
                    or task.get("_quarantined_attempt") == task["attempt"]):
                raise ValueError("invalid_run")
            folder = self._work.check_workspace(run_id, task)
            return local_folder(str(folder))

    def _view(self, run: dict) -> dict:
        """A volatile completion is neither a live process nor a durable success."""
        result = _public(run)
        if run["_mode"] not in {"integrated", "committing"} and _history_pending(run):
            result["needs_history_review"] = True
        mode = self._pending_modes.get(run["id"])
        if mode:
            result.update(status=mode, pending_save=True, detail=_SAVE_DETAIL)
        for task in result["tasks"]:
            attempt = self._active.get((run["id"], task["id"]))
            if not attempt:
                continue
            if attempt.result is not None:
                task.update(status="collecting", error="pending_save", detail=_SAVE_DETAIL,
                            pid=None, finished_at=attempt.finished_at)
            elif attempt.live:
                task.update(_public(attempt.live))
            else:
                continue
            result.update(pending_save=True, detail=_SAVE_DETAIL)
        return result

    def list_runs(self, limit: int = 50, *, offset: int = 0) -> list[dict]:
        """Bounded history for display or export. Never use a page for authorization."""
        with self._lock:
            self._flush_pending()
            rows = self._db.execute(
                "SELECT id,created,payload FROM runs ORDER BY created DESC, rowid DESC LIMIT ? OFFSET ?",
                (max(1, min(limit, 100)), max(0, offset)),
            )
            result = []
            for key, created, raw in rows:
                try:
                    result.append(self._view(self._decode(key, raw)))
                except ValueError as exc:
                    moved = isinstance(exc, _MovedWorkspace)
                    detail = _MOVED if moved else _CORRUPT
                    result.append({"id": key, "at": created, "updated": created,
                                   "goal": exc.goal if moved and isinstance(exc.goal, str) else detail,
                                   "status": "blocked", "error": "workspace_moved" if moved else "queue_corrupt",
                                   "detail": detail,
                                   "tasks": [], "review": dict(_PENDING), "changes": 0,
                                   "conflicts": [], "authorized": []})
            return result

    def busy_id(self, *, except_run: str | None = None, providers: set[str] | None = None) -> str | None:
        """Check the complete queue, including workers still draining a pause or stop."""
        with self._lock:
            active = {key[0] for key in self._active} | self._pending_modes.keys()
            for run_id in active:
                if run_id != except_run and (providers is None or any(
                    a["id"] in providers for a in self._load(run_id)["_agents"]
                )):
                    return run_id
            for run_id, raw in self._db.execute(
                "SELECT id,payload FROM runs WHERE status IN ('running','queued','pausing','stopping','review')"
            ):
                if run_id == except_run or run_id in active:
                    continue
                try:
                    run = self._decode(run_id, raw)
                except ValueError:
                    continue  # Corrupt rows are never dispatched.
                if providers is not None and not any(a["id"] in providers for a in run["_agents"]):
                    continue
                if run["status"] != "review" or any(t["status"] in _ACTIVE for t in run["tasks"]):
                    return run_id
            return None

    def uses_profile(self, provider: str, profile: str) -> bool:
        """Match the private folder selector, independent of labels and the visible page."""
        with self._lock:
            for run_id, raw in self._db.execute("SELECT id,payload FROM runs"):
                try:
                    agents = self._decode(run_id, raw)["_agents"]
                except _MovedWorkspace as exc:
                    agents = exc.agents  # A frozen queue still reserves its original profile.
                except ValueError:
                    continue
                if any(a["id"] == provider and a.get("profile") and Path(a["profile"]) == Path(profile)
                       for a in agents):
                    return True
            return False

    def page(self, limit: int = 50, offset: int = 0) -> dict:
        """Status transitions cannot move an older run across history pages."""
        if type(limit) is not int or not 1 <= limit <= 50 or type(offset) is not int or not 0 <= offset < 2**31:
            raise ValueError("invalid_request")
        with self._lock:
            items = self.list_runs(limit, offset=offset)
            busy = self.busy_id()
            position = None
            if busy:
                count = self._db.execute(
                    "SELECT COUNT(*) FROM runs WHERE (created,rowid) > "
                    "(SELECT created,rowid FROM runs WHERE id=?)", (busy,),
                ).fetchone()[0]
                position = count // limit * limit
            return {
                "items": items,
                "total": self._db.execute("SELECT COUNT(*) FROM runs").fetchone()[0],
                "busy_id": busy, "busy_offset": position,
            }

    def _verify_profile(self, agent: dict) -> None:
        """A retained path alone cannot authorize a removed or reconfigured account."""
        try:
            if self._profile_resolver:
                registered = self._profile_resolver(agent["id"], agent["profile"])
                if registered["profile"] != agent["profile"] or registered["label"] != agent["label"]:
                    raise ValueError("profile_changed")
            if self._agent(agent)["identity"] != agent["identity"]:
                raise ValueError("profile_changed")
        except (KeyError, TypeError, OSError, ValueError) as exc:
            raise ValueError("profile_changed") from exc

    def _agent(self, value: dict) -> dict:
        if not isinstance(value, dict) or value.get("id") not in _PROVIDERS:
            raise ValueError("Choose an installed supported agent.")
        name = value["id"]
        profile = value.get("profile")
        if name == "antigravity" and profile is not None:
            raise ValueError("Antigravity supports only its default environment.")
        if profile is not None:
            profile = local_folder(str(profile))
            # Gemini selects a home, with its private configuration under
            # .gemini. Check that effective folder below, including redirects.
            if name != "gemini" and (overlaps(self.root, profile) or overlaps(self.data, profile)):
                raise ValueError("Keep agent account directories outside project and queue folders.")
        # Bind the selector and directory identity, never inspect credential contents.
        effective = adapters.profile_home(name, profile).resolve()
        if name == "gemini":
            effective = effective / ".gemini"
            if effective.is_symlink() or effective.is_junction():
                raise ValueError("linked_folder")
        if overlaps(self.root, effective) or overlaps(self.data, effective):
            raise ValueError("An agent profile overlaps the selected work folders.")
        info = effective.stat() if effective.is_dir() else None
        identity = f"{os.path.normcase(str(effective))}:{info.st_dev if info else ''}:{info.st_ino if info else ''}"
        return {"id": name, "label": redact(str(value.get("label") or name))[:100],
                "profile": str(profile) if profile else None,
                "identity": sha256(os.fsencode(identity)).hexdigest()}

    def _checked_environment(self, agent: dict, overrides: dict) -> dict[str, str]:
        """Recheck after potentially slow staging and bind the actual CLI selector."""
        environment = adapters.child_environment(overrides)
        name = agent["id"]
        selector = _HOME_KEYS.get(name)
        if overrides and (not selector or set(overrides) != {selector}):
            raise ValueError("profile_changed")
        if selector:
            requested = agent["profile"] or os.environ.get(selector)
            actual = environment.get(selector)
            if bool(requested) != bool(actual) or (actual and Path(actual) != Path(requested).resolve()):
                raise ValueError("profile_changed")
        self._verify_profile(agent)
        return environment

    def _settings(self, agent: dict) -> dict | None:
        """Resolve per-attempt settings only. A policy error never permits default routing."""
        if self._launch_config is None:
            return {}
        try:
            config = self._launch_config(agent["id"], agent["label"])
            if type(config) is not dict or set(config) - {"proxy", "model"}:
                return None
            config = config.copy()
            if "model" in config:
                model = config["model"]
                if (agent["id"] != "antigravity" or not isinstance(model, str) or len(model) > 96
                        or not re.fullmatch(r"gemini-[a-z0-9]+(?:[.-][a-z0-9]+)*", model)):
                    return None
            if "proxy" in config:
                match = _LOOPBACK.fullmatch(config["proxy"])
                if not match or int(match[1]) > 65535:
                    return None
            return config
        except Exception:
            return None

    @staticmethod
    def _routed(environment: dict, proxy: str) -> dict:
        names = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
        clean = {key: value for key, value in environment.items()
                 if key.upper() not in (*names, "NO_PROXY")}
        clean.update(dict.fromkeys(names, proxy))
        clean["NO_PROXY"] = "localhost,127.0.0.1,::1"
        return clean

    def _require_settings(self, key: tuple, settings: dict | None) -> bool:
        """A previously guarded provider must not silently resume unguarded.

        Only the names of required fields survive. Their values are supplied and
        freshly validated by the launch policy on each attempt.
        """
        with self._lock:
            if key not in self._active or self._active[key].cancel.is_set():
                return False
            current = self._load(key[0])
            task = _task(current, key[1])
            choice = current["_agents"][task["_choice"]]
            if settings is None:
                choice["_policy_failed"] = True
                self._save(current)
                return False
            if not settings and choice.get("_policy_failed"):
                return False
            required = set(choice.get("_requires", []))
            if not required.issubset(settings):
                return False
            if set(settings) != required or choice.get("_policy_failed"):
                choice["_requires"] = sorted(settings)
                choice.pop("_policy_failed", None)
                self._save(current)
            return True

    def _permitted(self, agent: dict) -> bool:
        if self._authorize is None:
            return True
        try:
            return self._authorize(agent["id"], agent["label"]) is True
        except Exception:
            # An unavailable authorization source can never grant new access.
            return False

    def start(self, goal: str, agents: list[dict], *, context: str = "", scope: str = "team") -> dict:
        return self._new_run(goal, agents, context=context, handoff=False, scope=scope)

    def _new_run(self, goal: str, agents: list[dict], *, context: str, handoff: bool,
                 scope: str = "team") -> dict:
        worker_roles(scope)
        if handoff and scope != "team":
            raise ValueError("invalid_scope")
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
            if self.busy_id():
                raise ValueError("active_run")
            if self._profile_resolver:
                for agent in selected:
                    self._verify_profile(agent)
            snapshot = self.vault.capture(reason="collaboration", force=True)
            if not snapshot:
                raise ValueError("A current protected baseline is required.")
            baseline = self.vault.manifest(snapshot["id"])
            context = redact(context)
            blueprint = plan(goal, list(baseline), context=context, handoff=handoff, scope=scope)
            run = {
                "id": fresh_id(), "at": utc(), "goal": goal, "_context": context,
                "_agents": selected, "_snapshot": snapshot["id"], "_mode": "active", "_handoff": handoff,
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
                    "attempts": [], "_retries": 0, "feedback": "", "error": None, "activity": None,
                })
            if scope != "team":
                if scope in ("implementation", "docs"):
                    # Retain only the target fingerprint, not an extra copy of
                    # every private baseline test path in the public plan.
                    run["_suite_digest"] = _fingerprint(existing_tests(baseline))
                run["_scope_binding"] = _scope_binding(run)
            if context:
                run["_history_approval"] = _history_binding(run)
            self._save(run)
            self._drive(run["id"])
            return self.get(run["id"])

    def _next_attempt(self, run_id: str, task: dict) -> int:
        # A failed manual staging operation can leave a partial directory
        # before its attempt is committed. Never reuse or overwrite it.
        attempt = task["attempt"] + 1
        while os.path.lexists(self._work.path(run_id, task["id"], attempt)):
            attempt += 1
        return attempt

    def _drive(self, run_id: str) -> None:
        """A request or completion authorizes dependencies of this run only."""
        if (self._closed or len(self._active) >= self._capacity or self._pending_modes
                or any(a.result is not None for a in self._active.values())):
            return
        run = self._load(run_id)
        if run["_mode"] != "active" or _history_pending(run):
            return
        if self._quarantine_switches(run):
            self._save(run)
        for task in run["tasks"]:
            if len(self._active) >= self._capacity:
                return
            key = (run_id, task["id"])
            if key in self._active or not _eligible(run, task):
                continue
            task["attempt"] = self._next_attempt(run_id, task)
            task.pop("_workspace_identity", None)
            folder = self._work.path(run_id, task["id"], task["attempt"])
            task.update(status="running", detail="Preparing a separate working copy.", started_at=utc(),
                        finished_at=None, workspace=str(folder), pid=None, output="", evidence=[], error=None,
                        exit_code=None, launched_at=None, activity=None, temp_retained=False)
            attempt = self._active[key] = _Attempt(number=task["attempt"])
            try:
                self._save(run)
                attempt.future = self._pool.submit(self._worker, key, attempt, deepcopy(run))
            except (sqlite3.Error, OSError, RuntimeError):
                # A failed dispatch must not strand a durable 'running' row.
                # If even the start did not commit, the original task stays queued.
                self._pending_modes[run_id] = "paused"
                attempt.cancel.set()
                attempt.finished_at = utc()
                attempt.result = {"status": "failed", "error": "worker_start",
                                  "detail": "Could not start this worker. Check storage before retrying."}
                self._flush_pending()
                return

    def _update_live(self, key: tuple, **fields) -> None:
        with self._lock:
            active = self._active.get(key)
            if not active or active.cancel.is_set() or active.result is not None:
                return
            pending, active.live = {**active.live, **fields}, {}
            try:
                run = self._load(key[0])
                _task(run, key[1]).update(pending)
                self._save(run)
            except _SAVE_ERRORS:
                # A missed heartbeat must never tear down an otherwise healthy child.
                # Carry only the latest per-field progress into the next save.
                active.live = pending

    def _clean(self, value: str, run: dict, settings: dict) -> str:
        clean = redact(str(value))
        private = []
        if proxy := settings.get("proxy"):
            address = proxy.rstrip("/")
            private.extend((address, address.replace("/", "\\/"), address.split("://", 1)[-1]))
        if model := settings.get("model"):
            private.append(model)
        for item in private:
            clean = re.sub(re.escape(item), "[launch setting]", clean, flags=re.IGNORECASE)
        local = [str(self.root), str(self.data), str(Path.home())]
        local.extend(a["profile"] for a in run["_agents"] if a["profile"])
        for path in sorted(set(local), key=len, reverse=True):
            for representation in {path, path.replace("\\", "/"), path.replace("\\", "\\\\")}:
                clean = re.sub(re.escape(representation), "[local]", clean, flags=re.IGNORECASE)
        return clean

    def _evidence(self, events: list[dict], run: dict, settings: dict) -> list[dict]:
        receipts, pending = [], {}
        for event in events:
            kind = event.get("kind")
            if kind not in ("test", "command", "result", "error"):
                continue
            command = event.get("command") or (event.get("text") if kind == "command" else "")
            if kind == "command":
                pending[command] = len(receipts)
            elif command in pending:
                # The completion contains both the invocation and its observed result.
                receipts[pending.pop(command)] = None
            receipts.append((event, command))
        records = []
        for event, command in [item for item in receipts if item is not None][-32:]:
            text = self._clean(event.get("output") or event.get("text") or "", run, settings)
            command = self._clean(command, run, settings)
            records.append({
                "kind": event["kind"], "command": command[:600], "text": text[-1200:],
                "exit_code": event.get("exit_code") if type(event.get("exit_code")) is int else None,
                "truncated": bool(event.get("truncated")) or len(text) > 1200 or len(command) > 600,
            })
        return records

    def _worker(self, key: tuple, active: _Attempt, run: dict) -> None:
        with self._lock:
            if self._active.get(key) is not active or active.result is not None:
                return
        task = _task(run, key[1])
        result = {"status": "failed", "error": "worker", "detail": "The worker could not complete. Its folder has been retained."}
        try:
            if not active.cancel.is_set():
                result = self._perform(key, active, run, task)
        except Excluded:
            result.update(error="excluded", detail="An unsupported or sensitive file was detected. Inspect the isolated copy.")
        except PermissionError:
            result.update(error="permissions", detail="The controller could not read this agent's isolated files.")
        except (OSError, ValueError, sqlite3.Error) as exc:
            code = str(exc) if isinstance(exc, ValueError) else ""
            detail = {
                "agent_unavailable": "The selected CLI is not installed or could not be located.",
                "gemini_home_required": "Choose the account home containing its .gemini folder.",
                "profile_changed": "The selected account environment changed. Verify the profile and start a new run.",
                "invalid_directory": "The selected agent environment is unavailable.",
            }.get(code, "The isolated task could not be staged or verified. Check available storage and the selected CLI.")
            result.update(error="configuration" if code else "workspace", detail=detail)
            if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
                result.update(error="storage_full",
                              detail="Not enough free space for a safe working copy. Free space before retrying.")
        except Exception:
            # Unexpected worker exceptions must not make Future.result() abort
            # a pause or prevent the remaining owned processes from draining.
            result.update(error="worker")
        finally:
            with self._lock:
                self._finalize(key, active, result)

    def _perform(self, key: tuple, active: _Attempt, run: dict, task: dict) -> dict:
        if _history_pending(run):
            raise ValueError("history_review")
        agent = run["_agents"][task["_choice"]]
        if not self._permitted(agent):
            return dict(_DENIED)
        self._verify_profile(agent)
        review = task["id"] == "review"
        additions = run["_proposal"] if review else task.get("_seed", {})
        try:
            workspace = self._work.materialize(run, task, additions, active.cancel)
        except subprocess.TimeoutExpired:
            # No provider launch has happened. Preserve the failed directory,
            # require a fresh attempt and never pass private command arguments through.
            return {"status": "failed", "error": "workspace_timeout",
                    "detail": "Preparing the work folder timed out before the agent started."}
        if active.cancel.is_set():
            return {}
        task["_workspace_identity"] = self._work.workspace_identity(run["id"], task)
        self._update_live(key, _materialized=task["attempt"], _workspace_identity=task["_workspace_identity"])
        material = self._work.review_material(run) if review else ""
        prompt = instructions(run, task, material, workspace=workspace) if review else instructions(run, task, material)
        profile = Path(agent["profile"]) if agent["profile"] else None
        if active.cancel.is_set():
            return {}
        settings = self._settings(agent)
        if active.cancel.is_set():
            return {}
        if not self._require_settings(key, settings):
            return dict(_ROUTE_ERROR)
        options = {"model": settings["model"]} if "model" in settings else {}
        spec = adapters.build_job(agent["id"], workspace, prompt, profile, read_only=review, **options)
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
        environment = self._checked_environment(agent, spec["env"])
        if proxy := settings.get("proxy"):
            environment = self._routed(environment, proxy)
        scratch = self._work.scratch(run, task)
        try:
            with scratch as temp:
                temp_keys = ("TMP", "TEMP", "TMPDIR")
                environment = {k: v for k, v in environment.items() if k.upper() not in temp_keys}
                environment.update(dict.fromkeys(temp_keys, str(temp)))
                result = execute(
                    spec["argv"], workspace, environment,
                    spec["stdin"], active.cancel, started, timeout=self._timeout,
                    activity=Activity(run["id"]), on_activity=lambda sample: self._update_live(key, activity=sample),
                )
        finally:
            if scratch.retained:
                # Persist with the result, even if cancellation was requested.
                with self._lock:
                    active.live["temp_retained"] = True
        if active.cancel.is_set():
            return {}
        if result.truncated:
            return {"status": "failed", "error": "output_limit", "detail": "Agent output exceeded the safety limit."}
        if result.timed_out:
            return {"status": "failed", "error": "timeout", "detail": "The agent exceeded the task time limit."}
        if agent["id"] == "antigravity":
            parsed = adapters.parse_output(agent["id"], result.stdout, workspace=workspace,
                                           model=settings.get("model"))
        else:
            parsed = adapters.parse_output(agent["id"], result.stdout)
        evidence = self._evidence(parsed["events"], run, settings)
        fields = {"exit_code": result.code, "evidence": evidence,
                  "output": self._clean(parsed["text"], run, settings)[:5000]}
        if agent["id"] == "antigravity" and category(result.stderr) == "approval_required":
            return {**fields, "status": "failed", "error": "approval_required",
                    "detail": "Antigravity declined an unattended action. The isolated folder was retained."}
        if result.code or parsed["failed"]:
            diagnostic = parsed.get("error") or ""
            issue, message = _failure(result.code, diagnostic + "\n" + result.stderr)
            return {**fields, "status": "failed", "error": issue, "detail": message}
        self._update_live(key, status="collecting", detail="Checking the files and recording evidence.")
        scope = run["plan"].get("scope", "team")
        if review:
            expected = self.vault.manifest(run["_snapshot"])
            suite = existing_tests(expected) if scope in ("implementation", "docs") else None
            for path, value in additions.items():
                if value is None:
                    expected.pop(path, None)
                else:
                    expected[path] = value
            if self._work.collect(run, task, baseline=expected):
                return {**fields, "status": "failed", "error": "review_write",
                        "detail": "The reviewer modified its working copy. The review cannot be trusted."}
            verdict = review_result(parsed["text"], review_events(parsed), list(additions), workspace=workspace,
                                    baseline_tests=suite)
            verdict["reason"] = self._clean(verdict["reason"], run, settings)
            return self._completed_review(run, verdict, fields)
        return {**fields, **self._result(task["id"], self._work.collect(run, task), scope=scope)}

    @staticmethod
    def _completed_review(run: dict, verdict: dict, fields: dict) -> dict:
        result = {**fields, "status": "done", "detail": verdict["reason"], "_review": verdict}
        if verdict["verdict"] == "approve":
            result["_review_binding"] = _review_binding(run, verdict, fields["evidence"])
        return result

    @staticmethod
    def _result(role: str, proposals: dict, *, scope: str = "team") -> dict:
        if not proposals:
            return {"status": "failed", "error": "no_changes", "detail": "No eligible file changes were found."}
        conflicts = [p for p in proposals if not owns(role, p, scope=scope)]
        return {
            "_changes": proposals, "files": list(proposals),
            "status": "blocked" if conflicts else "done",
            "error": "scope" if conflicts else None,
            "detail": "Changes are outside this task's ownership." if conflicts else "File changes recorded for independent review.",
        }

    @staticmethod
    def _archive(task: dict) -> None:
        keys = ("attempt", "agent", "label", "pid", "status", "started_at", "launched_at", "finished_at",
                "exit_code", "detail", "error", "files", "activity", "temp_retained")
        record = {name: task.get(name) for name in keys}
        task["attempts"] = [*task["attempts"][-19:], record]

    def _finalize(self, key: tuple, active: _Attempt, result: dict) -> None:
        """Keep ownership until the terminal transition is committed exactly once."""
        if self._active.get(key) is not active or active.result is not None:
            return
        active.result = dict(result)
        active.cancelled = active.cancel.is_set()
        active.finished_at = utc()
        self._flush_pending(fresh=key)
        if not self._closed and not self._pending_modes and key not in self._active:
            try:
                self._drive(key[0])
            except _SAVE_ERRORS:
                # A failed queue read after commit must not retry the finished
                # attempt or lose track of its still-queued dependencies.
                self._pending_modes[key[0]] = "paused"

    def _flush_pending(self, *, fresh: tuple | None = None) -> None:
        """Retry storage only. A poll must never start another process."""
        for run_id in tuple(self._deferred_commits):
            try:
                run = self._load(run_id)
                if run.get("_commit"):
                    self._reconcile_commit(run, deferred=True)
                else:
                    self._deferred_commits.discard(run_id)
            except (ValueError, OSError, sqlite3.Error):
                continue
        for run_id, mode in list(self._pending_modes.items()):
            try:
                run = self._load(run_id)
                run.update(_mode=mode, detail="Queue stopped. Saved work and previous folders were retained.")
                self._save(run)
            except _SAVE_ERRORS:
                continue
            self._pending_modes.pop(run_id, None)
        for key, active in list(self._active.items()):
            if key[0] in self._pending_modes:
                continue
            if active.result is None:
                if fresh is None and active.live and not self._closed:
                    self._update_live(key)
                continue
            try:
                self._commit_attempt(key, active, recovered=key != fresh)
            except _SAVE_ERRORS:
                continue
            if self._active.get(key) is active:
                del self._active[key]

    def _unsaved(self, run_id: str) -> bool:
        return run_id in self._pending_modes or any(
            k[0] == run_id and a.result is not None for k, a in self._active.items()
        )

    def _commit_attempt(self, key: tuple, active: _Attempt, *, recovered: bool) -> None:
        # Re-read on every retry. A sibling may have saved a different task
        # since this worker finished. Never replace it with a stale run copy.
        run = self._load(key[0])
        task = _task(run, key[1])
        if task["attempt"] != active.number:
            return
        if task["status"] not in _ACTIVE:
            # The commit may have succeeded before the caller saw an error.
            # Do not append an archive record or apply a retry a second time.
            if recovered and _needs_resume(run):
                run.update(_mode="paused", detail="Queue storage recovered. Resume when ready.")
                self._save(run)
            return
        task.update(active.live)
        task["finished_at"] = active.finished_at
        if active.cancelled:
            task.update(status="stopped" if run["_mode"] == "stopped" else "paused",
                        detail="The isolated process stopped. Its previous work folder is retained.")
        else:
            if "_review" in active.result:
                run["review"] = active.result["_review"]
            task.update({k: v for k, v in active.result.items() if k != "_review"})
        self._archive(task)
        task["pid"] = None
        # A single bounded retry for interruption or connectivity only. Never rotate
        # environment selectors, inspect credentials, or retry auth and quota failures.
        if task["status"] == "failed" and task["error"] in ("offline", "interrupted") and not task["_retries"]:
            task["_retries"] += 1
            self._retain_partial(run, task)
            choices = run["_agents"]
            keep_reviewer = task["id"] == "review" and run["plan"].get("scope", "team") != "team"
            if task["error"] == "offline" and not keep_reviewer and not _fixed_provider(run, choices[task["_choice"]]):
                backup = next((i for i, a in enumerate(choices) if a["id"] != task["agent"]), None)
                if backup is not None:
                    self._assign(task, choices, backup)
            task.update(status="queued", detail="Retrying once in a separate folder.")
        if recovered and run["_mode"] == "active":
            _derive_state(run)
            if _needs_resume(run):
                run.update(_mode="paused", detail="Queue storage recovered. Resume when ready.")
        self._save(run)

    @staticmethod
    def _assign(task: dict, choices: list[dict], index: int) -> None:
        task.update(_choice=index, agent=choices[index]["id"], label=choices[index]["label"])

    @staticmethod
    def _detach_artifacts(run: dict, task: dict) -> None:
        """Retain provenance without giving the next attempt a path to reuse these files."""
        task["_quarantined_attempt"] = task["attempt"]
        keys = ("_seed", "_materialized", "_changes", "_review_binding", "output", "evidence",
                "feedback", "files", "activity", "exit_code")
        saved = task["_quarantined_artifacts"] = {k: task.pop(k) for k in keys if k in task}
        task.update(_changes={}, output="", evidence=[], feedback="", files=[], activity=None, exit_code=None)
        if task["id"] == "review":
            saved["review"] = run["review"]
            run["review"] = dict(_PENDING)

    def _quarantine_switches(self, run: dict) -> bool:
        """Earlier queues could persist an automatic backup before pausing.

        A manual assignment resets the retry counter, so never undo a user's
        selection. Ignore a pause recorded while that backup was running.
        Preserve already-integrated history and approved partial proposals.
        """
        changed = detached_source = False
        choices = run["_agents"]
        for task in run["tasks"]:
            if not task.get("_retries") or task.get("_quarantined_attempt") == task["attempt"]:
                continue
            terminal = task["status"] in ("done", "failed", "blocked")
            if terminal:
                if run["_applied"]:
                    continue
            elif task["status"] not in ("queued", "paused", "stopped"):
                continue
            # The last record may be the backup's completed attempt. Trace it
            # to the previous selection, even when interrupted during review.
            prior = next((a for a in reversed(task["attempts"])
                          if a["status"] not in ("paused", "stopped")
                          and not (terminal and task.get("error") != "reassign_required"
                                   and a["attempt"] == task["attempt"])), None)
            if not prior or prior.get("error") != "offline":
                continue
            recovering = task.get("error") == "reassign_required" and prior["attempt"] != task["attempt"]
            if not recovering and (prior["agent"], prior.get("label")) == (task["agent"], task["label"]):
                continue
            candidates = [i for i, a in enumerate(choices) if a["id"] == prior["agent"]]
            # Automatic retries never have authority to switch accounts on
            # the same provider. If the source is unknown, require a choice.
            if (candidates and prior["agent"] != task["agent"]
                    and not any(_fixed_provider(run, choices[i]) for i in candidates)):
                continue
            if prior["attempt"] != task["attempt"]:
                # An old resume may already have replaced the original seed
                # with the backup's files. Keep that evidence locally but
                # never seed, review or offer manual edits in the wrong copy.
                self._detach_artifacts(run, task)
                detached_source |= task["id"] != "review"
            matching = [i for i in candidates if choices[i]["label"] == prior.get("label")]
            if len(matching) == 1:
                self._assign(task, choices, matching[0])
            else:
                task["_must_reassign"] = True
            task.update(status="failed", error="reassign_required", pid=None,
                        detail="Automatic reassignment was cancelled. Confirm the environment before continuing.")
            changed = True
        reviewer = _task(run, "review")
        if (detached_source and reviewer["attempt"] and reviewer["status"] not in _ACTIVE
                and reviewer.get("_quarantined_attempt") != reviewer["attempt"]):
            # A completed reviewer may quote the invalid proposal in feedback
            # that would otherwise be sent to the newly authorized author.
            self._detach_artifacts(run, reviewer)
            if reviewer.get("error") != "reassign_required":
                reviewer.update(status="queued", detail="Waiting for an updated proposal.",
                                finished_at=None, pid=None, error=None, _retries=0)
        return changed

    def _retain_partial(self, run: dict, task: dict) -> None:
        """Never replay an unconfirmed deletion from a crashed or interrupted worker."""
        if task["id"] == "review" or task.get("_materialized") != task["attempt"]:
            return
        try:
            proposals = self._work.collect(run, task)
        except (ValueError, OSError):
            return
        scope = run["plan"].get("scope", "team")
        task["_seed"] = {path: value for path, value in proposals.items()
                         if value is not None and owns(task["id"], path, scope=scope)}

    def _prepare_manual(self, run: dict, task: dict) -> None:
        if task["id"] == "review":
            raise ValueError("Independent review must use a separate agent. Reassign it or take over a source task.")
        if task.get("_materialized") == task["attempt"]:
            folder = self._work.check_workspace(run["id"], task)
            if folder.is_dir() and local_folder(str(folder)).is_relative_to(self.data):
                task["workspace"] = str(folder)
                return
        attempt = self._next_attempt(run["id"], task)
        folder = self._work.materialize(run, {**task, "attempt": attempt}, task.get("_seed", {}), threading.Event())
        task.update(workspace=str(folder), attempt=attempt, _materialized=attempt)
        task["_workspace_identity"] = self._work.workspace_identity(run["id"], task)

    @staticmethod
    def _invalidate_review(run: dict, task: dict) -> None:
        review = _task(run, "review")
        review.pop("_review_binding", None)
        task["feedback"] = run["review"].get("reason", "")
        run["review"] = dict(_PENDING)
        if task["id"] != "review" and review.get("error") != "reassign_required":
            review.update(status="queued", detail="Waiting for an updated proposal.", finished_at=None,
                          pid=None, output="", evidence=[], files=[], error=None, _retries=0, activity=None)

    def review_history(self, run_id: str, *, approval: dict | None = None) -> dict:
        """An upgrade must never turn an old automatic attachment into a new grant."""
        with self._controls, self._lock:
            self._flush_pending()
            run = self._load(run_id)
            if (not _history_pending(run) or self._unsaved(run_id)
                    or any(key[0] == run_id for key in self._active)
                    or run["_mode"] in {"integrated", "committing"}):
                raise ValueError("history_review")
            text = run["_context"]
            if (not isinstance(text, str) or len(text) > 32_000 or "\0" in text
                    or contains_secret(text) or redact(text) != text):
                raise ValueError("unsafe_text")
            if not text.strip():
                raise ValueError("history_plan_changed")
            # The plan itself is included in worker messages. Do not resend an obsolete
            # historical requirement when only its new summary was shown to the user.
            handoff = run.get("_handoff", run["goal"] in _LEGACY_HANDOFF_GOALS and run["plan"].get("handoff"))
            baseline = self.vault.manifest(run["_snapshot"])
            checked = plan(run["goal"], list(baseline), context=text, handoff=handoff,
                           scope=run["plan"].get("scope", "team"))
            if (checked != run["plan"] or any(task[k] != expected[k]
                    for task, expected in zip(run["tasks"], roles(checked))
                    for k in ("id", "scope", "acceptance"))):
                raise ValueError("history_plan_changed")
            for member in run["_agents"]:
                self._verify_profile(member)
            recipients = [{"id": a["id"], "label": a["label"]} for a in run["_agents"]]
            binding = _history_binding(run)
            previous, self._history_preview = self._history_preview, None
            if approval is None:
                proof = fresh_id() + fresh_id()
                self._history_preview = run_id, binding, proof
                return {"text": text, "proof": proof, "recipients": recipients}
            if previous != (run_id, binding, approval.get("proof")) or approval.get("text") != text:
                raise ValueError("history_review")
            run["_history_approval"] = binding
            # Consent does not resume, consume quota, or grant an additional member.
            self._save(run)
            return self._view(run)

    def control(
        self, run_id: str, action: str, task_id: str | None = None, agent: dict | None = None,
        *, expected_task: object = _NO_TASK_PRECONDITION,
    ) -> dict:
        """Pause drains owned processes. Continuing creates a fresh, sanitized attempt."""
        if action not in ("pause", "resume", "stop", "retry", "reassign", "takeover", "complete"):
            raise ValueError("Unknown collaboration action.")
        with self._controls:
            with self._lock:
                if self._closed:
                    raise RuntimeError("The collaboration service is closing.")
                self._flush_pending()
                if action not in ("pause", "stop") and self._unsaved(run_id):
                    raise ValueError("pending_save")
                run = self._load(run_id)
                mode = run["_mode"]
                if mode in ("integrated", "committing"):
                    raise ValueError("An approved integration cannot be modified.")
                if action in ("pause", "resume", "stop") and task_id:
                    raise ValueError("Use pause, resume or stop on the collaboration.")
                if action not in ("pause", "stop"):
                    if _history_pending(run):
                        raise ValueError("history_review")
                    if run["_applied"] and action != "resume" and (action != "retry" or task_id != "review"):
                        raise ValueError("partial_integration")
                    if self.busy_id(except_run=run_id):
                        raise ValueError("active_run")
                    if self._profile_resolver:
                        for member in run["_agents"]:
                            self._verify_profile(member)
                    if run["_applied"] and any(row["conflict"] for row in self._work.preview(run)):
                        raise ValueError("stale")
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
                    self._drive(run_id)
                    return self.get(run_id)
                if action in ("pause", "stop"):
                    run["_mode"] = "paused" if action == "pause" else "stopped"
                    run["detail"] = "The queue and completed results have been preserved."
                    targets = {t["id"] for t in run["tasks"]}
                else:
                    task = _task(run, task_id)
                    if task.get("_must_reassign") and action != "reassign":
                        raise ValueError("reassign_required")
                    if action == "reassign":
                        selected = self._agent(agent)
                        choice = next((i for i, a in enumerate(run["_agents"])
                                       if a["id"] == selected["id"] and a["identity"] == selected["identity"]), None)
                        if choice is None:
                            raise ValueError("Choose one of the environments authorized at the start.")
                    # The task can finish or retry between a UI preview and the
                    # call above. Do this before pausing, signalling, or writing.
                    # Only trusted direct callers can omit the precondition.
                    if expected_task is not _NO_TASK_PRECONDITION:
                        _check_task_version(task, expected_task)
                    if action == "reassign":
                        if task.get("error") == "quota" and selected["id"] == task["agent"] and choice != task["_choice"]:
                            raise ValueError("Do not switch accounts to bypass a provider's quota.")
                    # Retrying just the reviewer would spend another turn testing
                    # the old baseline. Preserve the review and all workers.
                    if (task_id == "review" and action in ("retry", "reassign")
                            and not run["_applied"] and run.get("_proposal")
                            and any(row.get("review_drift") for row in self._work.preview(run))):
                        self._previews.pop(run_id, None)
                        raise ValueError("review_drift")
                    if action == "complete" and task["status"] != "manual":
                        raise ValueError("Take over the task before saving manual work.")
                    if action == "takeover" and task_id == "review":
                        raise ValueError("The independent reviewer cannot approve its own edits.")
                    targets = {task_id, "review"}
                    run["_mode"] = "paused"  # keep new dependencies from starting while workers drain
                try:
                    self._save(run)
                    self._pending_modes.pop(run_id, None)
                except _SAVE_ERRORS:
                    if action not in ("pause", "stop"):
                        raise
                    # A full disk is not permission to ignore a stop request.
                    self._pending_modes[run_id] = run["_mode"]
                stopping = [
                    attempt for (rid, role), attempt in self._active.items()
                    if rid == run_id and role in targets and attempt.result is None
                ]
                for attempt in stopping:
                    attempt.cancel.set()
            for attempt in stopping:
                if attempt.future is not None:
                    attempt.future.result()
            with self._lock:
                self._flush_pending()
                run = self._load(run_id)
                if action in ("pause", "stop"):
                    return self._view(run)
                if self._unsaved(run_id):
                    raise ValueError("pending_save")
                task = _task(run, task_id)
                # The pause was persisted before draining this role. Leave it
                # intact on any preparation error. A sibling can still finish
                # and publish its work, but only an explicit resume may launch
                # a replacement for the interrupted dependency.
                if action == "complete":
                    changes = self._work.collect(run, task)
                    self._invalidate_review(run, task)
                    task.update(self._result(task_id, changes, scope=run["plan"].get("scope", "team")))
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
                        task.pop("_must_reassign", None)
                    task.update(status="queued", detail="Queued for another attempt.", files=[], _changes={},
                                _retries=0, error=None)
                run["_mode"] = mode if mode != "stopped" else "paused"
                self._save(run)
                self._drive(run_id)
                return self.get(run_id)

    def invalidate_previews(self) -> None:
        """Drop outstanding user confirmations when project protection changes."""
        with self._lock:
            self._previews.clear()
            self._history_preview = None

    def preview(self, run_id: str) -> list[dict]:
        with self._lock:
            run = self._load(run_id)
            rows = self._work.preview(run)
            self._previews[run_id] = {row["path"]: dict(row) for row in rows}
            return rows

    def proposal_preview(self, run_id: str, path: str) -> dict:
        with self._lock:
            return self._work.proposal_preview(self._load(run_id), path)

    def integrate(self, run_id: str, paths: list[str], expected: dict, *, proposed: dict | None = None) -> dict:
        """Consume a reviewed preview. Vault takes a full safety backup and rechecks each preimage."""
        if not isinstance(paths, list) or not paths or not isinstance(expected, dict):
            raise ValueError("Select proposed files and confirm their current versions.")
        for path in paths:
            validate_path(path)
        if len(set(paths)) != len(paths) or set(paths) != set(expected):
            raise ValueError("The selected paths do not match the confirmed versions.")
        if proposed is not None and (not isinstance(proposed, dict) or set(paths) != set(proposed)):
            raise ValueError("The selected files do not match the reviewed proposal.")
        with self._controls, self._lock:
            self._flush_pending()
            if self._unsaved(run_id):
                raise ValueError("pending_save")
            run = self._load(run_id)
            if self.busy_id(except_run=run_id):
                raise ValueError("active_run")
            if run["status"] != "ready" or not _current_approval(run):
                raise ValueError("An independent review with passing test evidence is required before integration.")
            previous = self._previews.get(run_id, {})
            rows, expected_manifest = self._work.merge_comparison(run)
            if any(row.get("review_drift") for row in rows):
                self._previews.pop(run_id, None)
                raise ValueError("review_drift")
            current = {item["path"]: item for item in rows}
            changes = {}
            for path in paths:
                row = current.get(path)
                if (not row or previous.get(path) != row or row["conflict"] or row["before"] != expected[path]
                        or (proposed is not None and row["after"] != proposed[path])):
                    raise ValueError("The project changed or the preview expired. Compare files again before merging.")
                content = self._work.read(row["after"]) if row["after"] else None
                if content is not None:
                    validate_content(path, content)
                changes[path] = content
            run.update(_mode="committing", _commit=paths, detail="Creating a safety backup and applying approved files.")
            self._save(run)
            try:
                receipt = self.vault.apply_changes(changes, expected, reason="merge",
                                                   expected_manifest=expected_manifest)
            except BaseException:
                run.pop("_commit", None)
                run["_mode"] = "active"
                self._save(run)
                raise
            run.pop("_commit")
            run.pop("recovery", None)
            run["_applied"].extend(paths)
            run["integrated_files"] = sorted(run["_applied"])
            run["_mode"] = "integrated" if len(run["_applied"]) == len(run["_proposal"]) else "active"
            run["detail"] = "All reviewed files were integrated after a safety backup."
            try:
                self._save(run)
            except _SAVE_ERRORS:
                # The previous durable record is still 'committing'. Startup
                # reconciles the approved bytes without replaying file writes.
                raise OSError("applied_sync_pending") from None
            return {**receipt, "run": _public(run)}

    def shutdown(self) -> None:
        with self._controls:
            with self._lock:
                if self._closed:
                    return
                self._closed = True
                for (run_id, _), active in self._active.items():
                    if active.result is None:
                        self._pending_modes.setdefault(run_id, "paused")
                        active.cancel.set()
            try:
                self._pool.shutdown(wait=True)
                with self._lock:
                    # If the disk stays unwritable, _recover() will pause the
                    # last durable running row and retain its workspace on open.
                    self._flush_pending()
            finally:
                with self._lock:
                    try:
                        self._db.close()
                    finally:
                        self._owner.close()
