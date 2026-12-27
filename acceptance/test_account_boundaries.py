"""Synthetic profiles, real local session imports and queue authorization. No CLI discovery."""
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from blackbox import adapters, connections, projects
from blackbox.adapters import _launch
from blackbox.scheduler import Scheduler
from blackbox.service import Service


SELECTORS = {"codex": "CODEX_HOME", "claude": "CLAUDE_CONFIG_DIR", "gemini": "GEMINI_CLI_HOME"}


class ResumePlanned(Exception):
    """Stop at the native command specification, before any subprocess."""


class AccountBoundaries(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home = self.base / "synthetic-user"
        self.home.mkdir()
        self.data = self.base / "library"
        self.env = {}
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.object(_launch, "os", SimpleNamespace(environ=self.env, name=os.name)))
        self.enterContext(patch.object(connections, "os", SimpleNamespace(environ={})))
        self.enterContext(patch.object(projects, "DirectoryObserver"))
        self.enterContext(patch.object(projects.Projects, "_watch", return_value=None))
        self.enterContext(patch.object(Scheduler, "_drive", return_value=None))
        self.enterContext(patch.object(adapters, "detect", return_value=[
            {"id": name, "available": True} for name in projects.AGENTS
        ]))
        self.enterContext(patch.object(_launch, "_resolve", side_effect=lambda *args: ["synthetic-only"]))
        self.enterContext(patch.object(adapters, "build_resume", side_effect=self.intercept_resume))
        for target in ("subprocess.Popen", "shutil.which", "blackbox.scheduler.execute",
                       "blackbox.adapters.build_job", "blackbox.connections.HTTPSConnection",
                       "socket.create_connection", "socket.getaddrinfo"):
            guard = self.enterContext(patch(target, side_effect=AssertionError("external operation")))
            self.addCleanup(guard.assert_not_called)
        self.app = Service(self.data)
        self.addCleanup(lambda: self.app.close())

    @staticmethod
    def intercept_resume(agent, root, session, profile):
        spec = _launch.build_resume(agent, root, session, profile)
        raise ResumePlanned(agent, root, session, spec)

    def restart(self):
        self.app.close()
        self.app = Service(self.data)

    def call(self, method, **params):
        return self.app.request(method, params)

    def named(self, agent, label):
        home = self.base / agent / label
        (home / ".gemini" if agent == "gemini" else home).mkdir(parents=True)
        self.call("add_profile", agent=agent, label=label, profile=str(home))
        return home

    def protect(self, agent, home, root):
        root.mkdir(parents=True, exist_ok=True)
        (root / "plan.txt").touch()
        return self.call("protect", agent=agent, root=str(root), profile=str(home) if home else None)["id"]

    @staticmethod
    def session(agent, home, root, sid, text):
        if agent == "codex":
            path = home / "sessions" / ("rollout-local-" + sid + ".jsonl")
            records = [{"type": "session_meta", "payload": {"id": sid, "cwd": str(root)}},
                       {"type": "event_msg", "payload": {"type": "user_message", "message": text}}]
        elif agent == "claude":
            path = home / "projects" / "local" / (sid + ".jsonl")
            records = [{"sessionId": sid, "cwd": str(root), "type": "user", "message": {"content": text}}]
        else:
            path = home / ".gemini/tmp/example/chats" / ("session-local-" + sid[:8] + ".jsonl")
            records = [{"sessionId": sid, "projectHash": sha256(str(root).encode()).hexdigest()},
                       {"id": "question", "type": "user", "content": text}]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")
        return path

    def link(self, key, log):
        return self.call("link_session", project=key, log=str(log), confirmed=True)

    def check_resume(self, key, provider, home, root, sid):
        with self.assertRaises(ResumePlanned) as planned:
            self.call("resume_session", project=key, confirmed=True)
        agent, cwd, session, spec = planned.exception.args
        self.assertEqual((agent, cwd, session), (provider, root, sid))
        self.assertEqual(spec["env"], {SELECTORS[provider]: str(home)})
        self.assertIn(sid, spec["argv"])
        self.assertNotIn("--last", spec["argv"])

    def test_same_checkout_same_session_id_different_accounts_after_restart(self):
        # Enable the synthetic label in this fresh temporary database only.
        self.call("settings", fields={"blocked_agents": ["antigravity"]})
        for agent in SELECTORS:
            with self.subTest(agent=agent):
                root = self.base / "checkouts" / agent
                sid = str(uuid4())
                a, b = self.named(agent, "Office"), self.named(agent, "Personal")
                one, two = self.protect(agent, a, root), self.protect(agent, b, root)
                self.assertNotEqual(one, two)
                first = self.session(agent, a, root, sid, "office request")
                second = self.session(agent, b, root, sid, "personal request")
                self.assertTrue(self.link(one, first)["session_native"])
                self.assertTrue(self.link(two, second)["session_native"])
                self.restart()
                for key, wrong, home, expected in ((one, second, a, "office request"),
                                                   (two, first, b, "personal request")):
                    with self.assertRaisesRegex(ValueError, "session_profile_mismatch"):
                        self.link(key, wrong)
                    self.check_resume(key, agent, home, root, sid)
                    self.assertEqual([e["text"] for e in self.call("events", project=key)], [expected])

    def test_identically_named_projects_cannot_exchange_native_logs(self):
        for agent in SELECTORS:
            with self.subTest(agent=agent):
                home = self.named(agent, "Shared")
                left, right = (self.base / agent / side / "Calculator" for side in ("one", "two"))
                a, b = self.protect(agent, home, left), self.protect(agent, home, right)
                source = self.session(agent, home, left, str(uuid4()), "left only")
                self.assertTrue(self.link(a, source)["session_native"])
                with self.assertRaisesRegex(ValueError, "session_project_mismatch"):
                    self.link(b, source)
                self.assertNotIn("left only", self.call("team_brief", project=b))
                self.assertEqual(self.call("events", project=b), [])

    def test_gemini_checkout_beside_dot_gemini_can_join_a_team(self):
        home = self.named("gemini", "Studio")
        root = home / "Documents" / "Workshop"
        key = self.protect("gemini", home, root)
        sid = str(uuid4())
        self.assertTrue(self.link(key, self.session("gemini", home, root, sid, "studio task"))["session_native"])
        self.check_resume(key, "gemini", home, root, sid)
        run = self.call("start", project=key, confirmed=True, goal="Write a small library",
                        agents=[{"id": "gemini", "profile": str(home)}])
        self.assertEqual([a["label"] for a in run["authorized"]], ["Studio"])

    def test_gemini_home_and_private_configuration_stay_out_of_capture(self):
        home = self.named("gemini", "Studio")
        private = home / ".gemini"
        nested = private / "tmp" / "example"
        nested.mkdir(parents=True)
        for root, reason in ((home, "overlap"), (private, "private_folder"), (nested, "private_folder")):
            with self.subTest(root=root.name), self.assertRaisesRegex(ValueError, "^" + reason + "$"):
                self.call("protect", agent="gemini", profile=str(home), root=str(root))
        self.assertEqual(self.app.db.projects(), [])

    def test_gemini_config_inside_an_existing_checkout_or_queue_remains_rejected(self):
        root = self.base / "Work"
        key = self.protect("codex", None, root)
        scheduler = self.app._scheduler(self.app.db.project(key))
        for parent in (root, scheduler.data):
            home = parent / "Embedded"
            (home / ".gemini").mkdir(parents=True)
            with self.subTest(parent=parent.name):
                with self.assertRaisesRegex(ValueError, "overlap"):
                    self.call("add_profile", agent="gemini", label="Nested", profile=str(home))
                with self.assertRaises(ValueError):
                    scheduler._agent({"id": "gemini", "profile": str(home)})
        self.assertFalse(any(p["profile"] for p in self.app.projects.profiles()))

    def test_default_directory_switch_does_not_redirect_a_native_resume(self):
        self.call("settings", fields={"blocked_agents": ["antigravity"]})
        for agent, selector in SELECTORS.items():
            with self.subTest(agent=agent):
                root = self.base / "checkouts" / agent
                before, after = self.base / agent / "before", self.base / agent / "after"
                sid = str(uuid4())
                original = self.session(agent, before, root, sid, "authorized request")
                self.session(agent, after, root, sid, "other environment")
                self.env[selector] = str(before)
                key = self.protect(agent, None, root)
                self.assertTrue(self.link(key, original)["session_native"])
                self.env[selector] = str(after)
                self.restart()
                with self.assertRaisesRegex(ValueError, "profile_changed"):
                    self.call("resume_session", project=key, confirmed=True)
                self.assertFalse(self.app.db.project(key)["session_native"])
                self.assertEqual([e["text"] for e in self.call("events", project=key)], ["authorized request"])
                self.env[selector] = str(before)
                self.restart()
                self.link(key, original)
                self.check_resume(key, agent, before, root, sid)

    def test_local_claude_import_does_not_enable_launch_or_other_provider_resume(self):
        root = self.base / "Shared"
        home = self.named("claude", "Studio")
        key = self.protect("claude", home, root)
        agy = self.protect("antigravity", None, root)
        gemini = self.protect("gemini", None, root)
        log = self.session("claude", home, root, str(uuid4()), "local history")
        self.assertTrue(self.link(key, log)["session_native"])
        with self.assertRaisesRegex(ValueError, "agent_blocked"):
            self.call("resume_session", project=key, confirmed=True)
        with self.assertRaisesRegex(ValueError, "unsupported_session"):
            self.link(agy, log)
        with self.assertRaisesRegex(ValueError, "session_profile_mismatch"):
            self.link(gemini, log)
        self.assertEqual(self.call("events", project=agy), [])
        self.assertEqual(self.call("events", project=gemini), [])
        adapters.build_resume.assert_not_called()
        _launch._resolve.assert_not_called()

    def test_authorized_handoff_cannot_control_another_projects_queue_after_restart(self):
        target = self.named("gemini", "Studio")
        runs = []
        for side in ("east", "west"):
            key = self.protect("codex", None, self.base / side / "Calculator")
            run = self.call("handoff", project=key, confirmed=True, text="Finish " + side,
                            target={"id": "gemini", "profile": str(target)})
            self.assertEqual(run["authorized"], [{"id": "gemini", "label": "Studio"}])
            self.call("control", project=key, run=run["id"], action="pause", confirmed=True)
            runs.append((key, run["id"]))
        self.restart()
        for (key, own), (_, foreign) in (runs, runs[::-1]):
            with self.assertRaisesRegex(ValueError, "not found"):
                self.call("control", project=key, run=foreign, action="resume", confirmed=True)
            with self.assertRaisesRegex(ValueError, "not found"):
                self.call("run_history_review", project=key, run=foreign)
            with self.assertRaisesRegex(ValueError, "not found"):
                self.call("run_history_approve", project=key, run=foreign, confirmed=True)
            saved = self.call("runs", project=key)
            self.assertEqual([(r["id"], r["status"]) for r in saved], [(own, "paused")])
