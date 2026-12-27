"""Controller-level tests with real project, vault, session and durable queue state.

Only synthetic account folders are exposed. Worker dispatch, all process launches,
provider discovery and outbound transports are replaced at the test boundary.
These cases do not exercise an installed CLI or assert successful provider work.
"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from blackbox import adapters, connections
from blackbox.adapters import _launch, _reader
from blackbox.scheduler import Scheduler
from blackbox.service import Service


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.base))
        self.data = self.base / "library"
        self.root = self.base / "calculator"
        self.root.mkdir()
        self.file = self.root / "calc.py"
        self.file.write_bytes(b"VALUE = 1\n")
        self.homes = {name: self.base / name for name in ("codex", "gemini", "claude", "antigravity")}
        for home in self.homes.values():
            home.mkdir()
        (self.homes["gemini"] / ".gemini").mkdir()

        def home_for(agent, profile=None):
            return Path(profile) if profile else self.homes[agent]

        for module in (adapters, _reader, _launch):
            self.enterContext(patch.object(module, "profile_home", side_effect=home_for))
        self.detect = self.enterContext(patch.object(adapters, "detect", return_value=[
            {"id": name, "available": True} for name in self.homes
        ]))
        self.drive = self.enterContext(patch.object(Scheduler, "_drive", return_value=None))
        self.enterContext(patch.object(connections, "os", SimpleNamespace(environ={})))
        guards = []
        for target in ("subprocess.Popen", "blackbox.scheduler.execute", "blackbox.adapters.build_job",
                       "blackbox.adapters.build_resume", "blackbox.adapters.child_environment",
                       "blackbox.connections.HTTPSConnection"):
            guards.append(self.enterContext(patch(target, side_effect=AssertionError(target))))
        upstream = Mock(side_effect=AssertionError("unexpected upstream probe"))
        self.enterContext(patch.object(connections, "socket", SimpleNamespace(create_connection=upstream)))
        for guard in [*guards, upstream]:
            self.addCleanup(guard.assert_not_called)
        self.app = Service(self.data)
        self.addCleanup(lambda: self.app.close())

    def reopen(self):
        self.app.close()
        self.app = Service(self.data)

    def call(self, method, **params):
        return self.app.request(method, params)

    def rejected(self, error, method, **params):
        with self.assertRaisesRegex(ValueError, f"^{error}$"):
            self.call(method, **params)

    def protect(self, agent="codex", **options):
        return self.call("protect", root=str(self.root), agent=agent, **options)

    def test_saved_version_recovered_to_a_new_folder_even_if_original_was_replaced(self):
        (self.root / ".env").write_bytes(b"SAMPLE=never_copy\n")
        source = self.protect()
        args = {"project": source["id"], "snapshot": source["latest"]["id"]}
        parent = self.base / "recovery"
        parent.mkdir()
        self.call("pause", project=source["id"])
        self.root.rename(self.base / "moved")
        self.root.mkdir()
        self.file.write_bytes(b"OTHER_PROJECT = 3\n")
        self.rejected("root_changed", "history", **args)
        self.assertEqual(self.call("history", saved=True, **args)[0]["id"], args["snapshot"])
        self.assertEqual(self.call("files", saved=True, **args), ["calc.py"])
        with patch.object(self.app.projects, "vault", side_effect=AssertionError("Opened a replaced project")):
            saved_view = self.call("preview", saved=True, path="calc.py", **args)
            self.assertEqual(saved_view["after"], "VALUE = 1\n")
            self.assertIsNone(saved_view["before"])
            self.assertIsNone(saved_view["before_hash"])
            self.rejected("rescue_unavailable", "preview", saved=True, path=".env", **args)
        self.rejected("root_changed", "preview", path="calc.py", **args)
        self.rejected("root_changed", "diff", **args)
        plan = self.call("rescue_preview", parent=str(parent), **args)
        self.assertEqual(plan["files"], 1)
        self.assertEqual(plan["paths"], ["calc.py"])
        target = Path(plan["destination"])
        self.assertEqual(target.parent, parent)
        self.assertFalse(target.exists())
        result = self.call("rescue_save", confirmed=True, proof=plan["proof"], **args)
        self.assertEqual(result["destination"], str(target))
        self.assertEqual(result["proof"], "")
        self.assertEqual([p.name for p in target.iterdir()], ["calc.py"])
        self.assertEqual((target / "calc.py").read_bytes(), b"VALUE = 1\n")
        self.assertEqual(self.file.read_bytes(), b"OTHER_PROJECT = 3\n")
        self.rejected("rescue_stale", "rescue_save", confirmed=True, proof=plan["proof"], **args)

    def test_unarchive_missing_project_exposes_only_saved_versions_until_explicit_resume(self):
        saved = self.protect()
        key = saved["id"]
        self.call("archive", project=key, confirmed=True)
        self.root.rename(self.base / "moved_after_archive")
        result = self.call("unarchive", project=key)
        self.assertFalse(result["archived"])
        self.assertFalse(result["active"])
        self.assertTrue(result["error"])
        self.assertEqual(self.call("history", project=key, saved=True)[0]["id"], saved["latest"]["id"])
        self.rejected("root_changed", "resume", project=key)
        self.assertFalse(self.root.exists())

    def test_saved_packet_after_move_uses_only_the_bound_history_and_its_events(self):
        key = self.protect()["id"]
        other = self.protect("gemini", goal="Other account only.")["id"]
        self.call("add_note", project=key, kind="request", text="Check rounding.")
        self.call("add_note", project=key, kind="decision", text="Keep decimals.")
        for project in (key, other):
            self.call("pause", project=project)
        self.root.rename(self.base / "moved")
        self.reopen()
        self.rejected("root_changed", "packet", project=key)
        with patch.object(self.app.projects, "root", side_effect=AssertionError("read checkout")), \
             patch.object(self.app.projects, "vault", side_effect=AssertionError("opened live vault")), \
             patch.object(self.app.projects, "profile", side_effect=AssertionError("read profile")), \
             patch.object(self.app, "_runs", side_effect=AssertionError("read queue")), \
             patch.object(self.app, "_existing_scheduler", side_effect=AssertionError("opened scheduler")):
            view = self.call("packet", project=key, target=None, language="en", saved=True)
        self.assertIs(view["saved_only"], True)
        packet = view["packet"]
        self.assertEqual(packet["project"]["goal"], "Check rounding.")
        self.assertIn("Keep decimals.", view["markdown"])
        self.assertIn("calc.py", packet["snapshot"]["paths"])
        self.assertEqual(packet["runs"], [])
        self.assertNotIn("Other account only.", view["json"])
        self.assertNotIn(self.base.name, view["json"])
        self.assertIn("Saved records only", view["markdown"])
        self.assertEqual(self.call("validate_export", format="md", text=view["markdown"]), view["markdown"])
        path = self.base / "saved-brief.json"
        self.call("write_export", confirmed=True, file=str(path), format="json", text=view["json"])
        checked = self.call("inspect_file", file=str(path), language="zh")
        self.assertEqual(checked["packet"], packet)
        self.assertIn("协作队列和当前工程目录的实时状态未知", checked["markdown"])
        self.assertNotIn("saved_only", checked)
        self.assertFalse(self.root.exists())
        self.assertFalse(self.app.db.project(key)["active"])
        self.assertFalse(self.app.schedulers)
        self.drive.assert_not_called()

    def test_saved_packet_cannot_authorize_a_replacement_folder_or_team(self):
        key = self.protect(goal="Original scope.")["id"]
        self.call("pause", project=key)
        self.root.rename(self.base / "previous")
        self.root.mkdir()
        replacement = self.root / "new-owner.py"
        replacement.write_bytes(b"OTHER = True\n")
        view = self.call("packet", project=key, saved=True)
        self.assertIn("Original scope.", view["markdown"])
        self.assertNotIn(replacement.name, view["json"])
        self.rejected("root_changed", "packet", project=key, saved=False)
        self.rejected("root_changed", "team_brief", project=key, saved=True)
        self.rejected("root_changed", "handoff", project=key, confirmed=True, saved=True,
                      target={"id": "codex"}, text=view["markdown"])
        self.rejected("export_destination", "write_export", format="json", confirmed=True,
                      file=str(self.root / "handoff.json"), text=view["json"])
        self.assertEqual(list(self.root.iterdir()), [replacement])
        self.drive.assert_not_called()

    def test_saved_packet_rejects_a_valid_archive_bound_to_another_directory(self):
        key = self.protect()["id"]
        other = self.base / "other"
        other.mkdir()
        (other / "unrelated.py").write_bytes(b"OTHER = True\n")
        second = self.call("protect", root=str(other), agent="codex")["id"]
        for project in (key, second):
            self.call("pause", project=project)
        other_archive = self.app.projects.project_dir(second)
        with patch.object(self.app.projects, "project_dir", return_value=other_archive), \
             patch.object(self.app.projects, "vault", side_effect=AssertionError("fell back to checkout")):
            self.rejected("rescue_unavailable", "packet", project=key, saved=True)

    def test_same_checkout_cannot_substitute_another_accounts_history(self):
        first = self.protect(goal="First account.")
        key = first["id"]
        self.call("pause", project=key)
        (self.root / "second.py").write_bytes(b"SECOND = 2\n")
        second = self.protect("gemini", goal="Second account.")
        self.call("archive", project=second["id"], confirmed=True)
        self.assertNotEqual(first["latest"]["id"], second["latest"]["id"])
        self.assertNotIn("second.py", self.call("packet", project=key, saved=True)["json"])
        parent = self.base / "recovered"
        parent.mkdir()
        original = dict(project=key, snapshot=first["latest"]["id"])
        plan = self.call("rescue_preview", parent=str(parent), **original)
        other_archive = self.app.projects.project_dir(second["id"])
        with patch.object(self.app.projects, "project_dir", return_value=other_archive):
            # The directory and file ID are identical. Even a genuine version
            # ID from the second account must not pass under the first scope.
            foreign = dict(project=key, snapshot=second["latest"]["id"])
            self.rejected("rescue_unavailable", "packet", project=key, saved=True)
            self.rejected("rescue_unavailable", "history", project=key, saved=True)
            self.rejected("rescue_unavailable", "files", saved=True, **foreign)
            self.rejected("rescue_unavailable", "preview", saved=True, path="second.py", **foreign)
            self.rejected("rescue_unavailable", "rescue_save", confirmed=True, proof=plan["proof"], **original)
            self.rejected("rescue_unavailable", "rescue_preview", parent=str(parent), **foreign)
            # If the wrong head was subsequently indexed under both accounts,
            # matching the requested row alone must still not authorize it.
            self.app.db.execute("UPDATE projects SET latest=? WHERE id=?",
                                (json.dumps(second["latest"]), key))
            self.rejected("rescue_unavailable", "packet", project=key, saved=True)
        self.assertEqual(list(parent.iterdir()), [])
        self.drive.assert_not_called()

    def test_saved_history_accepts_unindexed_commits_without_rebinding_the_registry(self):
        project = self.protect()
        key = project["id"]
        self.call("pause", project=key)
        row = self.app.db.project(key)
        (self.root / "newer.py").write_bytes(b"VALUE = 23\n")
        newest = self.app.projects.vault(row).capture("manual", force=True)
        self.root.rename(self.base / "moved")
        self.reopen()
        records = self.call("history", project=key, saved=True)
        self.assertEqual(records[0]["id"], newest["id"])
        self.assertIn(project["latest"]["id"], [item["id"] for item in records[1:]])
        packet = self.call("packet", project=key, saved=True)["packet"]
        self.assertIn("newer.py", packet["snapshot"]["paths"])
        self.assertEqual(self.app.db.project(key)["latest"], row["latest"])
        self.assertFalse(self.root.exists())

    def test_saved_history_requires_an_unambiguous_registered_checkpoint(self):
        project = self.protect()
        key = project["id"]
        self.call("pause", project=key)
        for checkpoint in (None, "{}", json.dumps({**project["latest"], "reason": "wrong record"})):
            self.app.db.execute("UPDATE projects SET latest=? WHERE id=?", (checkpoint, key))
            self.rejected("rescue_unavailable", "history", project=key, saved=True)
            self.rejected("rescue_unavailable", "packet", project=key, saved=True)

    def test_only_explicit_saved_packet_skips_live_history(self):
        key = self.protect()["id"]
        queue = [{"id": "visible", "status": "paused", "goal": "Review calculations."}]
        with patch.object(self.app, "_runs", return_value=queue) as runs:
            current = self.call("packet", project=key)
            self.assertNotIn("saved_only", current)
            self.assertEqual(current["packet"]["runs"][0]["goal"], queue[0]["goal"])
            self.assertEqual(self.call("packet", project=key, saved=False), current)
            saved = self.call("packet", project=key, saved=True)
            self.assertIs(saved["saved_only"], True)
            self.assertEqual(saved["packet"]["runs"], [])
            self.assertEqual(runs.call_count, 2)
        for invalid in (1, "true", None):
            self.rejected("invalid_request", "packet", project=key, saved=invalid)
        self.rejected("unsupported_agent", "packet", project=key, saved=True, target="unregistered")

    def test_save_copy_proof_is_single_use_expires_and_cannot_change_project(self):
        first = self.protect()
        second = self.protect("gemini")
        parent = self.base / "output"
        parent.mkdir()
        args = {"project": first["id"], "snapshot": first["latest"]["id"]}
        for other in (self.root, self.homes["codex"], self.data):
            self.rejected("rescue_destination", "rescue_preview", parent=str(other), **args)
        for cause, override in (("confirmation", {"confirmed": False}), ("rescue_stale", {"proof": "bogus"}),
                                ("rescue_stale", {"project": second["id"]}), ("rescue_stale", {"snapshot": "different"})):
            plan = self.call("rescue_preview", parent=str(parent), **args)
            op = {**args, "confirmed": True, "proof": plan["proof"]}
            self.rejected(cause, "rescue_save", **{**op, **override})
            self.rejected("rescue_stale", "rescue_save", **op)
        plan = self.call("rescue_preview", parent=str(parent), **args)
        self.app.rescue = (*self.app.rescue[:-1], -1)
        self.rejected("rescue_stale", "rescue_save", proof=plan["proof"], confirmed=True, **args)
        self.assertEqual(list(parent.iterdir()), [])
        self.assertEqual(self.file.read_bytes(), b"VALUE = 1\n")

    def transcript(self, *, home=None, root=None, partial=False):
        sid = str(uuid4())
        if home is not None:
            path = home / "sessions/2026/01/01" / f"rollout-2026-01-01-{sid}.jsonl"
        else:
            path = self.base / f"copy-{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [
            {"type": "session_meta", "payload": {"id": sid, "cwd": str(root or self.root)}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": "Check the total."}},
            {"type": "event_msg", "payload": {"type": "agent_message", "message": "All tests passed."}},
        ]
        body = "".join(json.dumps(row) + "\n" for row in rows)
        if partial:
            body += '{"type":"event_msg"'
        path.write_bytes(body.encode())
        return path

    def test_default_launch_policy_is_independent_of_protection_and_export(self):
        state = self.call("state")
        self.assertEqual(state["blocked_agents"], ["antigravity", "claude"])
        self.assertTrue(state["tray"])
        self.assertFalse(state["autostart"])
        self.assertFalse(state["interrupted"])
        for provider in ("claude", "antigravity"):
            with self.subTest(provider=provider):
                scope = self.protect(provider)
                key = scope["id"]
                self.assertTrue(scope["active"])
                self.assertIsNotNone(scope["last_saved"])
                self.assertEqual(self.call("packet", project=key, target="codex")["packet"]["target"], "codex")
                self.rejected("agent_blocked", "start", project=key, confirmed=True, goal="Check syntax",
                              agents=[{"id": provider}])
                self.rejected("agent_blocked", "handoff", project=key, confirmed=True,
                              target={"id": provider}, text="Check syntax")
                self.rejected("agent_blocked", "handoff", project=key, confirmed=True,
                              target={"id": "codex"}, text="Check syntax", partners=[{"id": provider}])
                self.assertEqual(self.call("runs", project=key), [])
                self.rejected("agent_blocked" if provider == "claude" else "unsupported_session",
                              "resume_session", project=key, confirmed=True)
                if provider == "antigravity":
                    for operation in ("session_directory", "link_session"):
                        self.rejected("unsupported_session", operation, project=key, confirmed=True)
        self.drive.assert_not_called()

    def test_old_preferences_cannot_accidentally_authorize_a_new_provider(self):
        # An earlier library could allow all providers it knew before agy was added.
        self.app.db.set_values(blocked_agents=[], agy_consent_set=False)
        self.reopen()
        self.assertEqual(self.call("state")["blocked_agents"], ["antigravity"])
        self.call("settings", fields={"language": "en", "tray": False})
        self.reopen()
        self.assertEqual(self.call("state")["blocked_agents"], ["antigravity"])
        self.call("settings", fields={"blocked_agents": ["claude"]})
        self.reopen()
        self.assertEqual(self.call("state")["blocked_agents"], ["claude"])
        self.drive.assert_not_called()

    def test_privileged_decisions_require_a_boolean_true(self):
        key = self.protect()["id"]
        for name in ("link_session", "resume_session", "archive", "start", "handoff", "remove_profile",
                     "restore", "integrate", "control", "import_packet"):
            for fields in ({}, {"confirmed": False}, {"confirmed": None}, {"confirmed": 1}, {"confirmed": "yes"}):
                with self.subTest(operation=name, consent=fields):
                    self.rejected("confirmation", name, project=key, action="pause", **fields)
        self.assertEqual(self.call("events", project=key), [])
        self.assertEqual(self.call("runs", project=key), [])
        self.assertTrue(self.call("state")["projects"][0]["active"])
        self.drive.assert_not_called()

    def test_input_cannot_forge_evidence_switch_scope_or_set_private_flags(self):
        key = self.protect()["id"]
        for field in ("root", "agent", "profile", "session_native", "id", "latest", "active"):
            self.rejected("invalid_request", "edit", project=key, fields={field: "untrusted"})
        for fields in ({"language": "invalid"}, {"autostart": 1}, {"tray": "no"},
                       {"blocked_agents": ["unknown"]}, {"agy_requires_proxy": False},
                       {"agy_consent_set": True}, {"interrupted": False}):
            self.rejected("invalid_request", "settings", fields=fields)
        for kind in ("test", "result", "command", "claim", "error"):
            self.rejected("invalid_request", "add_note", project=key, kind=kind, text="Passed")
        for method in ("history", "events"):
            for args in ({"limit": True}, {"limit": 0}, {"limit": 1001}, {"offset": 2**31},
                         {"offset": False}, {"offset": -1}):
                self.rejected("invalid_request", method, project=key, **args)
        self.rejected("unknown_project", "history", project=uuid4().hex)
        self.rejected("invalid_request", "run_shell", project=key)
        self.assertEqual(self.call("events", project=key), [])
        self.assertEqual(self.call("state")["blocked_agents"], ["antigravity", "claude"])

    def test_unavailable_or_ambiguous_agents_do_not_start_a_queue(self):
        key = self.protect()["id"]
        request = {"project": key, "confirmed": True, "goal": "Compute the total."}
        self.rejected("invalid_profile", "start", agents=[], **request)
        self.rejected("invalid_profile", "start", agents=[{"id": "unknown"}], **request)
        alternate = self.base / "alternate"
        alternate.mkdir()
        work = self.call("add_profile", profile=str(alternate), agent="codex", label="Work")
        self.rejected("account_switch", "start", agents=[{"id": "codex"}, work], **request)
        self.rejected("invalid_profile", "handoff", target={"id": "codex"}, project=key,
                      confirmed=True, text="Test.", partners=[{"id": "gemini"}] * 2)
        self.rejected("invalid_profile", "add_profile", profile=str(alternate),
                      agent="antigravity", label="Research")
        self.call("settings", fields={"blocked_agents": ["claude"]})
        self.rejected("invalid_profile", "start", agents=[{"id": "antigravity", "profile": str(alternate)}],
                      **request)
        self.detect.return_value = [{"id": "codex", "available": False}]
        self.rejected("agent_unavailable", "start", agents=[{"id": "codex"}], **request)
        self.rejected("agent_unavailable", "start", agents=[{"id": "gemini"}], **request)
        self.assertEqual(self.call("runs", project=key), [])
        self.drive.assert_not_called()

    def test_team_history_requires_explicit_text_and_does_not_expand_after_review(self):
        key = self.protect(goal="Prior private instruction")["id"]
        launch = {"project": key, "confirmed": True, "agents": [{"id": "codex"}, {"id": "gemini"}],
                  "goal": "An unrelated request"}
        summary = self.call("team_brief", project=key)
        self.assertIn("Prior private instruction", summary)
        self.assertLessEqual(len(summary), 6000)
        self.app.db.record(key, "note", "Imported after review", source="import")
        run = self.call("start", **launch)
        scheduler = self.app.schedulers[key]
        self.assertEqual(scheduler._load(run["id"])["_context"], "")
        self.call("control", project=key, run=run["id"], action="pause", confirmed=True)
        for unsafe in (None, True, {"attach": True}, "password=" + uuid4().hex):
            self.rejected("unsafe_text", "start", **launch, history=unsafe)
        self.rejected("too_large", "start", **launch, history="q" * 12001)
        revised = "Only the one approved decision."
        run = self.call("start", **launch, history=revised)
        saved = scheduler._load(run["id"])
        self.assertEqual(saved["_context"], revised)
        self.assertNotIn("Prior private instruction", json.dumps(saved))
        self.assertNotIn("Imported after review", json.dumps(saved))
        self.assertNotIn("_context", run)
        self.assertEqual(self.drive.call_count, 2)

    def test_older_team_memory_requires_an_exact_fresh_grant_before_dispatch(self):
        key = self.protect()["id"]
        original = "Record from before history became optional."
        started = self.call("start", project=key, confirmed=True, agents=[{"id": "codex"}, {"id": "gemini"}],
                            goal="Review calculator code", history=original)
        self.assertFalse(started.get("needs_history_review"))
        args = {"project": key, "run": started["id"]}
        self.call("control", action="pause", **args, confirmed=True)
        queue = self.app.schedulers[key]
        saved = queue._load(started["id"])
        prior = saved.pop("_history_approval")
        queue._save(saved)
        self.reopen()
        [visible] = self.call("runs", project=key)
        self.assertTrue(visible["needs_history_review"])
        self.assertNotIn("_context", visible)
        self.assertNotIn(prior, json.dumps(visible))
        for action in ("resume", "retry", "reassign", "takeover", "complete"):
            command = {} if action == "resume" else {"task": "implementation"}
            self.rejected("history_review", "control", action=action, confirmed=True, **args, **command)
        self.rejected("history_review", "run_history_approve", confirmed=True, text=original, proof=prior, **args)
        inspect = lambda: self.call("run_history_review", **args)
        def approve(view, text=original):
            return self.call("run_history_approve", text=text, proof=view["proof"], confirmed=True, **args)
        first = inspect()
        self.assertEqual(first["text"], original)
        self.assertEqual(first["recipients"], started["authorized"])
        self.rejected("confirmation", "run_history_approve", text=original, proof=first["proof"], **args)
        with self.assertRaisesRegex(ValueError, "history_review"):
            approve(first, "Substitute text")
        with self.assertRaisesRegex(ValueError, "history_review"):
            approve(first)
        second = inspect()
        self.reopen()
        with self.assertRaisesRegex(ValueError, "history_review"):
            approve(second)
        third = inspect()
        queue = self.app.schedulers[key]
        row = queue._load(started["id"])
        row["_context"] = "New private note"
        queue._save(row)
        with self.assertRaisesRegex(ValueError, "history_review"):
            approve(third)
        self.assertTrue(queue.get(started["id"])["needs_history_review"])
        result = approve(inspect(), row["_context"])
        self.assertEqual(result["status"], "paused")
        self.assertFalse(result.get("needs_history_review"))
        self.drive.assert_called_once()
        self.reopen()
        self.assertFalse(self.call("runs", project=key)[0].get("needs_history_review"))
        self.call("control", action="resume", **args, confirmed=True)
        self.assertEqual(self.drive.call_count, 2)

    def test_old_handoff_cannot_republish_requirements_missing_from_the_reviewed_summary(self):
        key = self.protect()["id"]
        brief = 'Agent Blackbox · Project continuity brief · 1.0\nGoal · "Update old_feature.py"'
        started = self.call("handoff", project=key, confirmed=True, target={"id": "codex"}, text=brief)
        args = {"project": key, "run": started["id"]}
        self.call("control", action="pause", confirmed=True, **args)
        queue = self.app.schedulers[key]
        saved = queue._load(started["id"])
        self.assertTrue(saved["plan"]["handoff"])
        self.assertIn("old_feature.py", json.dumps(saved["plan"]["requirements"]))
        saved["_context"] = brief.replace("old_feature.py", "new_feature.py")
        queue._save(saved)
        self.assertTrue(queue.get(started["id"])["needs_history_review"])
        self.rejected("history_plan_changed", "run_history_review", **args)
        self.rejected("history_review", "control", action="resume", confirmed=True, **args)
        self.drive.assert_called_once()

    def test_missing_text_does_not_make_a_handoff_an_ordinary_empty_history_run(self):
        key = self.protect()["id"]
        brief = 'Agent Blackbox · Project continuity brief · 1.0\nGoal · "Update old_feature.py"'
        started = self.call("handoff", project=key, confirmed=True, target={"id": "codex"}, text=brief)
        args = {"project": key, "run": started["id"]}
        self.call("control", action="pause", confirmed=True, **args)
        queue = self.app.schedulers[key]
        saved = queue._load(started["id"])
        self.assertEqual(saved["plan"]["requirements"][0]["source"], "handoff_reference")
        saved["_context"] = ""
        for case in ("blank", "legacy", "source_only"):
            if case == "legacy":
                saved.pop("_history_approval")
                saved.pop("_handoff")
            if case == "source_only":
                saved["plan"]["handoff"] = False
            with self.subTest(case=case):
                queue._save(saved)
                self.assertTrue(queue.get(started["id"]).get("needs_history_review"))
                self.rejected("history_plan_changed", "run_history_review", **args)
                self.rejected("history_review", "control", action="resume", confirmed=True, **args)
        self.call("control", action="stop", confirmed=True, **args)
        self.drive.assert_called_once()

    def test_lost_ordinary_approval_text_cannot_be_reapproved_as_blank(self):
        key = self.protect()["id"]
        started = self.call("start", project=key, confirmed=True, agents=[{"id": "codex"}],
                            goal="Verify the calculator", history="Only show the sample project.")
        args = {"project": key, "run": started["id"]}
        self.call("control", action="pause", confirmed=True, **args)
        queue = self.app.schedulers[key]
        saved = queue._load(started["id"])
        self.assertIn("_history_approval", saved)
        saved["_context"] = ""
        queue._save(saved)
        self.reopen()
        self.rejected("history_plan_changed", "run_history_review", **args)
        self.rejected("history_review", "control", action="resume", confirmed=True, **args)
        self.drive.assert_called_once()
        fresh = self.call("start", project=key, confirmed=True, agents=[{"id": "codex"}],
                          goal="Verify without any previous memory")
        self.assertFalse(fresh.get("needs_history_review"))
        self.assertEqual(self.drive.call_count, 2)

    def test_queued_work_blocks_incompatible_changes_but_always_allows_a_stop(self):
        key = self.protect()["id"]
        args = {"project": key, "confirmed": True}
        start = {"agents": [{"id": "codex"}, {"id": "gemini"}], "goal": "Test the calculator."}
        run = self.call("start", **start, **args)
        self.assertEqual(run["status"], "queued")
        self.assertEqual({p["id"] for p in run["authorized"]}, {"codex", "gemini"})
        self.rejected("active_run", "start", **start, **args)
        for operation in ("archive", "pause"):
            self.rejected("active_run", operation, **args)
        settings = {"blocked_agents": ["claude", "antigravity", "gemini"]}
        self.rejected("active_run", "settings", fields=settings)
        self.assertEqual(self.call("state")["blocked_agents"], ["antigravity", "claude"])
        args.update(run=run["id"])
        self.assertEqual(self.call("control", action="pause", **args)["status"], "paused")
        self.call("settings", fields=settings)
        self.rejected("agent_blocked", "control", action="resume", **args)
        self.rejected("agent_blocked", "control", action="retry", task="tests", **args)
        self.assertEqual(self.call("control", action="stop", **args)["status"], "stopped")
        self.call("pause", project=key)
        self.rejected("paused", "control", action="resume", **args)
        self.drive.assert_called_once()

    def test_reopened_queue_is_readable_but_requires_explicit_continuation(self):
        key = self.protect()["id"]
        run = self.call("handoff", project=key, target={"id": "gemini"}, partners=[{"id": "codex"}],
                        text="Continue the calculator. Check rounding.", confirmed=True)
        self.assertEqual(run["status"], "queued")
        self.assertEqual({p["id"] for p in run["authorized"]}, {"codex", "gemini"})
        self.assertNotIn("_context", run)
        self.assertNotIn("_agents", run)
        self.drive.reset_mock()
        self.reopen()
        [kept] = self.call("runs", project=key)
        self.assertEqual(kept["id"], run["id"])
        self.assertEqual(kept["status"], "paused")
        self.assertEqual(kept["tasks"], run["tasks"])
        args = {"project": key, "run": run["id"], "action": "resume"}
        self.rejected("confirmation", "control", **args)
        self.drive.assert_not_called()
        resumed = self.call("control", confirmed=True, **args)
        self.assertEqual(resumed["status"], "queued")
        self.drive.assert_called_once()

    def test_consent_does_not_expand_to_another_profile_or_different_provider(self):
        key = self.protect()["id"]
        alternate = self.base / "another"
        alternate.mkdir()
        choice = self.call("add_profile", profile=str(alternate), agent="codex", label="Work")
        run = self.call("start", project=key, goal="Check totals.", agents=[choice], confirmed=True)
        args = {"project": key, "run": run["id"], "confirmed": True}
        self.call("control", action="pause", **args)
        self.rejected("profile_used", "remove_profile", agent="codex", profile=str(alternate), confirmed=True)
        for agent in ("codex", "gemini"):
            with self.subTest(agent=agent), self.assertRaisesRegex(ValueError, "authorized"):
                self.call("control", action="reassign", agent={"id": agent}, task=run["tasks"][0]["id"], **args)
        [kept] = self.call("runs", project=key)
        self.assertEqual(kept["authorized"], [{"id": "codex", "label": "Work"}])
        self.assertEqual(kept["status"], "paused")
        self.drive.assert_called_once()

    def test_history_paging_does_not_hide_busy_runs_or_authorizations(self):
        key = self.protect()["id"]
        args = {"project": key, "confirmed": True}
        self.assertEqual(self.call("runs", project=key, paged=True),
                         {"items": [], "total": 0, "busy_id": None, "busy_offset": None})
        for params in ({"limit": 0}, {"limit": 51}, {"limit": True}, {"offset": -1}, {"offset": 2**31}):
            self.rejected("invalid_request", "runs", project=key, paged=True, **params)
        alternate = self.base / "alternate"
        alternate.mkdir()
        profile = self.call("add_profile", agent="codex", label="Work", profile=str(alternate))
        old = self.call("start", agents=[profile], goal="First task", **args)["id"]
        self.call("control", run=old, action="pause", **args)
        other = self.call("start", agents=[{"id": "codex"}], goal="Another task", **args)["id"]
        self.call("control", run=other, action="pause", **args)
        scheduler = self.app.schedulers[key]
        ids = [old, other]
        # Populate more than a page of paused records with identical timestamps.
        with scheduler._lock:
            template = scheduler._load(other)
            for _ in range(49):
                template["id"] = uuid4().hex
                ids.append(template["id"])
                scheduler._save(template)
        self.reopen()
        self.assertEqual([r["id"] for r in self.call("runs", project=key)], ids[:0:-1])
        self.rejected("profile_used", "remove_profile", agent="codex", profile=str(alternate), confirmed=True)
        self.call("control", run=old, action="resume", **args)
        first = self.call("runs", project=key, paged=True)
        self.assertEqual((first["total"], first["busy_id"], first["busy_offset"]), (51, old, 50))
        pages = [self.call("runs", project=key, paged=True, limit=17, offset=i) for i in (0, 17, 34)]
        self.assertTrue(all(p["busy_offset"] == 34 for p in pages))
        self.assertEqual([r["id"] for p in pages for r in p["items"]], ids[::-1])
        self.rejected("active_run", "start", agents=[{"id": "codex"}], goal="Duplicate", **args)
        self.rejected("active_run", "control", run=other, action="resume", **args)
        self.rejected("active_run", "pause", **args)
        self.rejected("active_run", "archive", **args)
        self.rejected("active_run", "settings", fields={"blocked_agents": ["codex"]})
        change = {"paths": ["calc.py"], "expected": {"calc.py": None}}
        self.rejected("active_run", "restore", snapshot="unused", **change, **args)
        self.rejected("active_run", "integrate", run=other, proposed=change["expected"], **change, **args)
        self.call("control", run=old, action="stop", **args)
        self.assertIsNone(self.call("runs", project=key, paged=True)["busy_id"])
        self.assertEqual(self.file.read_bytes(), b"VALUE = 1\n")

    def test_removed_worker_profile_cannot_resume_or_dispatch_even_if_folder_exists(self):
        key = self.protect()["id"]
        alternate = self.base / "alternate"
        alternate.mkdir()
        profile = self.call("add_profile", agent="codex", label="Work", profile=str(alternate))
        run = self.call("start", project=key, agents=[profile], goal="Check totals", confirmed=True)
        args = {"project": key, "run": run["id"], "confirmed": True}
        self.call("control", action="pause", **args)
        # Simulate a library from a version that allowed removing an older queue's profile.
        self.app.projects.remove_profile("codex", str(alternate))
        self.reopen()
        self.drive.reset_mock()
        self.rejected("profile_changed", "control", action="resume", **args)
        self.rejected("profile_changed", "control", action="retry", task="tests", **args)
        scheduler = self.app.schedulers[key]
        saved = scheduler._load(run["id"])
        with (patch.object(scheduler._work, "materialize", side_effect=AssertionError) as stage,
              self.assertRaisesRegex(ValueError, "^profile_changed$")):
            scheduler._perform((run["id"], "implementation"), None, saved, saved["tasks"][0])
        stage.assert_not_called()
        self.assertEqual(self.call("control", action="stop", **args)["status"], "stopped")
        self.drive.assert_not_called()

    def test_archive_and_unarchive_keep_the_prior_record(self):
        scope = self.protect(goal="Support discounts.")
        key = scope["id"]
        original = scope["latest"]["id"]
        self.assertEqual(self.protect()["id"], key)
        archived = self.call("archive", project=key, confirmed=True)
        self.assertFalse(archived["active"])
        self.assertTrue(archived["archived"])
        self.rejected("paused", "start", project=key, confirmed=True, goal="Calculate.", agents=[{"id": "codex"}])
        self.file.write_bytes(b"VALUE = 2\n")
        self.reopen()
        self.assertTrue(self.call("state")["projects"][0]["archived"])
        active = self.call("unarchive", project=key)
        self.assertTrue(active["active"])
        self.assertFalse(active["archived"])
        self.assertNotEqual(active["latest"]["id"], original)
        self.assertIn(original, [r["id"] for r in self.call("history", project=key)])
        self.assertEqual(self.call("events", project=key)[0]["text"], "Support discounts.")

    def test_protection_transitions_expire_comparisons_and_block_archived_writes(self):
        scope = self.protect()
        key = scope["id"]
        view = {"project": key, "snapshot": scope["latest"]["id"]}
        self.file.write_bytes(b"VALUE = 2\n")
        [change] = self.call("diff", **view)
        restore = {**view, "paths": ["calc.py"], "expected": {"calc.py": change["before"]}, "confirmed": True}
        self.call("pause", project=key)
        self.rejected("stale", "restore", **restore)
        self.call("diff", **view)
        self.call("archive", project=key, confirmed=True)
        for action in ("pause", "resume"):
            self.rejected("project_archived", action, project=key)
        self.rejected("project_archived", "restore", **restore)
        self.assertTrue(self.app.db.project(key)["archived"])
        self.assertEqual(self.file.read_bytes(), b"VALUE = 2\n")
        self.call("unarchive", project=key)
        self.rejected("stale", "restore", **restore)
        self.call("pause", project=key)
        self.call("diff", **view)
        self.call("restore", **restore)
        self.assertEqual(self.file.read_bytes(), b"VALUE = 1\n")

    def test_inactive_project_reads_saved_evidence_without_pre_merge_captures(self):
        key = self.protect()["id"]
        run = self.call("start", project=key, agents=[{"id": "codex"}], confirmed=True,
                        goal="Update calculator", history="Reviewed local note")
        args = {"project": key, "run": run["id"]}
        self.call("control", **args, action="pause", confirmed=True)
        queue = self.app.schedulers[key]
        legacy = queue._load(run["id"])
        legacy.pop("_history_approval")
        queue._save(legacy)
        preview = self.call("run_history_review", **args)
        self.call("proposals", **args)
        self.assertIn(run["id"], queue._previews)
        for action, reason in (("pause", "paused"), ("archive", "project_archived")):
            self.call(action, project=key, confirmed=True)
            self.assertNotIn(run["id"], queue._previews)
            with patch.object(queue.vault, "capture", side_effect=AssertionError("unexpected capture")) as capture:
                self.assertEqual(self.call("runs", project=key)[0]["id"], run["id"])
                self.rejected(reason, "proposals", **args)
                self.rejected(reason, "proposal_preview", path="calc.py", **args)
                capture.assert_not_called()
        self.call("unarchive", project=key)
        self.rejected("history_review", "run_history_approve", **args, confirmed=True,
                      proof=preview["proof"], text=preview["text"])
        self.assertTrue(queue.get(run["id"])["needs_history_review"])
        self.drive.assert_called_once()

    def test_replaced_project_directory_is_not_a_new_authorized_scope(self):
        scope = self.protect()
        key = scope["id"]
        self.call("pause", project=key)
        self.root.rename(self.base / "prior")
        self.root.mkdir()
        self.file.write_bytes(b"UNRELATED = True\n")
        for action in ("project_path", "resume", "capture", "history", "diff", "packet"):
            with self.subTest(action=action):
                self.rejected("root_changed", action, project=key, snapshot=scope["latest"]["id"])
        self.rejected("root_changed", "protect", root=str(self.root))
        self.assertEqual(self.file.read_bytes(), b"UNRELATED = True\n")
        self.assertFalse(self.call("state")["projects"][0]["active"])
        self.drive.assert_not_called()

    def test_cached_queue_rechecks_root_before_resuming_but_remains_stoppable(self):
        key = self.protect()["id"]
        run = self.call("start", project=key, goal="Retain the previous work.", confirmed=True,
                        agents=[{"id": "codex"}])
        args = {"project": key, "run": run["id"], "confirmed": True}
        self.call("control", action="pause", **args)
        self.drive.reset_mock()
        self.root.rename(self.base / "previous")
        self.root.mkdir()
        self.file.write_bytes(b"UNRELATED = True\n")
        self.rejected("root_changed", "history", project=key)
        self.rejected("root_changed", "control", action="resume", **args)
        self.rejected("root_changed", "control", action="retry", task="tests", **args)
        self.assertEqual(self.call("control", action="stop", **args)["status"], "stopped")
        self.assertEqual(self.file.read_bytes(), b"UNRELATED = True\n")
        self.drive.assert_not_called()

    def test_replaced_profile_prevents_rebinding_while_history_stays_local(self):
        scope = self.protect()
        key = scope["id"]
        home = self.homes["codex"]
        home.rename(self.base / "previous")
        home.mkdir()
        self.rejected("profile_changed", "start", project=key, agents=[{"id": "codex"}],
                      goal="Test again.", confirmed=True)
        self.rejected("profile_changed", "handoff", project=key, text="Test again.", confirmed=True,
                      target={"id": "gemini"})
        self.rejected("profile_changed", "session_directory", project=key)
        self.assertEqual(self.call("history", project=key)[0]["id"], scope["latest"]["id"])
        self.assertEqual(self.call("runs", project=key), [])
        self.drive.assert_not_called()

    def test_changed_target_profile_is_detected_before_dispatch(self):
        key = self.protect()["id"]
        target = self.base / "alternate"
        target.mkdir()
        choice = self.call("add_profile", label="Work", agent="codex", profile=str(target))
        target.rename(self.base / "older")
        target.mkdir()
        self.rejected("profile_changed", "handoff", project=key, text="Continue.", target=choice, confirmed=True)
        self.assertEqual(self.call("runs", project=key), [])
        self.drive.assert_not_called()

    def test_late_profile_registration_requires_a_confirmed_action(self):
        self.homes["codex"] = self.base / "new-environment"
        key = self.protect()["id"]
        self.homes["codex"].mkdir()
        self.call("session_directory", project=key)
        self.rejected("confirmation", "start", project=key, goal="Calculate.", agents=[{"id": "codex"}])
        with self.assertRaisesRegex(ValueError, "^profile_changed$"):
            self.app.projects.profile(self.app.db.project(key))
        self.call("start", project=key, confirmed=True, agents=[{"id": "codex"}], goal="Calculate.")
        self.assertIsNone(self.app.projects.profile(self.app.db.project(key)))

    def test_session_link_is_explicit_scoped_and_deduplicated(self):
        key = self.protect()["id"]
        alternate = self.base / "alternate"
        alternate.mkdir()
        choice = self.call("add_profile", label="Work", agent="codex", profile=str(alternate))
        other = self.protect(profile=choice["profile"])["id"]
        self.assertNotEqual(key, other)
        native = self.transcript(home=self.homes["codex"])
        mismatch = self.transcript(root=self.base / "unrelated")
        wrong_account = self.transcript(home=alternate)
        self.rejected("session_project_mismatch", "link_session", project=key, confirmed=True, log=str(mismatch))
        self.rejected("session_profile_mismatch", "link_session", project=key, confirmed=True, log=str(wrong_account))
        self.rejected("session_profile_mismatch", "link_session", project=other, confirmed=True, log=str(native))
        self.assertEqual(self.call("events", project=key), [])
        self.assertEqual(self.call("events", project=other), [])
        linked = self.call("link_session", project=key, confirmed=True, log=str(native))
        self.assertTrue(linked["session_linked"])
        self.assertTrue(linked["session_native"])
        self.assertFalse(linked["session_partial"])
        self.assertNotIn("session_id", linked)
        self.assertNotIn("log_path", linked)
        events = self.call("events", project=key)
        self.assertEqual([e["kind"] for e in events], ["claim", "request"])
        self.assertFalse(self.call("unlink_session", project=key)["session_linked"])
        self.rejected("native_unavailable", "resume_session", project=key, confirmed=True)
        self.call("link_session", project=key, confirmed=True, log=str(native))
        self.assertEqual(self.call("events", project=key), events)
        self.assertEqual(self.call("events", project=other), [])

    def test_copied_partial_log_gives_context_without_native_resume(self):
        key = self.protect()["id"]
        log = self.transcript(partial=True)
        linked = self.call("link_session", project=key, confirmed=True, log=str(log))
        self.assertTrue(linked["session_partial"])
        self.assertFalse(linked["session_native"])
        self.rejected("native_unavailable", "resume_session", project=key, confirmed=True)
        packet = self.call("packet", project=key, target="claude")["packet"]
        self.assertEqual(packet["project"]["goal"], "Check the total.")
        self.assertEqual({e["kind"] for e in packet["events"]}, {"request", "claim"})

    def test_replaced_native_log_is_rechecked_on_resume(self):
        key = self.protect()["id"]
        log = self.transcript(home=self.homes["codex"])
        self.call("link_session", project=key, confirmed=True, log=str(log))
        self.call("pause", project=key)
        previous = log.rename(self.base / "prior.jsonl")
        log.write_bytes(previous.read_bytes())
        self.rejected("session_changed", "resume_session", project=key, confirmed=True)
        self.assertEqual(len(self.call("events", project=key)), 2)

    def test_inspecting_and_importing_create_no_authorization_or_project_writes(self):
        origin = self.protect(goal="Add a discount.")
        target = self.protect("gemini")
        packet = self.call("packet", project=origin["id"], target="gemini", language="en")
        file = self.base / "handoff.json"
        file.write_text(packet["json"], encoding="utf-8-sig")
        self.assertEqual(self.call("inspect_file", file=str(file))["packet"], packet["packet"])
        self.assertEqual(self.call("inspect_packet", text=packet["json"])["packet"], packet["packet"])
        self.assertEqual(self.call("validate_export", format="json", text=packet["json"]), packet["json"])
        self.assertEqual(self.call("events", project=target["id"]), [])
        self.rejected("invalid_packet", "inspect_file", file=str(self.base / "settings.json"))
        self.rejected("invalid_packet", "inspect_file", file=str(self.base / "auth.json"))
        self.rejected("invalid_packet", "inspect_file", file=file.name)
        self.call("import_packet", project=target["id"], confirmed=True, text=packet["json"])
        [event] = self.call("events", project=target["id"])
        self.assertEqual((event["kind"], event["source"]), ("note", "import"))
        self.assertIn("Add a discount.", event["text"])
        self.assertEqual(self.file.read_bytes(), b"VALUE = 1\n")
        self.assertEqual(self.call("history", project=target["id"])[0]["id"], target["latest"]["id"])
        self.assertEqual(self.call("runs", project=target["id"]), [])
        self.drive.assert_not_called()

    def test_export_is_not_a_backdoor_into_another_project_profile_or_library(self):
        origin = self.protect()
        other = self.base / "isolated"
        other.mkdir()
        (other / "README.md").write_bytes(b"other")
        target = self.call("protect", root=str(other), agent="gemini")
        private = self.base / "custom"
        private.mkdir()
        self.call("add_profile", agent="codex", label="Private folder", profile=str(private))
        self.call("archive", project=target["id"], confirmed=True)
        self.call("pause", project=origin["id"])
        args = dict(format="md", text="Only the intended recipient.", confirmed=True)
        for folder in (self.root, other, self.data, private, self.homes["codex"], self.homes["gemini"] / ".gemini"):
            with self.subTest(folder=folder.name):
                before = list(folder.glob(".blackbox-export-*"))
                path = folder / "copy.md"
                self.rejected("export_destination", "write_export", file=str(path), **args)
                self.assertFalse(path.exists())
                self.assertEqual(list(folder.glob(".blackbox-export-*")), before)
        for path in ("copy.md", "copy.exe", str(self.base / "wrong.json"),
                     str(self.root / ".." / "copy.md"), str(self.base / ".env.md")):
            self.rejected("export_destination", "write_export", file=path, **args)
        self.assertEqual(self.file.read_bytes(), b"VALUE = 1\n")
        self.assertEqual((other / "README.md").read_bytes(), b"other")

    def test_saved_exports_and_copies_refuse_the_renamed_project_and_its_children(self):
        project = self.protect(goal="Recover only into a separate directory.")
        key = project["id"]
        self.call("pause", project=key)
        moved = self.root.rename(self.base / "renamed")
        nested = moved / "subfolder"
        nested.mkdir()
        self.reopen()
        with patch.object(self.app.projects, "root", side_effect=AssertionError("read checkout")):
            packet = self.call("packet", project=key, saved=True)
            for folder in (moved, nested):
                with self.subTest(directory=folder.name):
                    for ext, text in (("md", packet["markdown"]), ("json", packet["json"])):
                        self.rejected("export_destination", "write_export", file=str(folder / ("copy." + ext)),
                                      format=ext, confirmed=True, text=text)
                    self.rejected("rescue_destination", "rescue_preview", parent=str(folder),
                                  project=key, snapshot=project["latest"]["id"])
            sibling = self.base / "renamed-copy"
            sibling.mkdir()
            dest = sibling / "brief.md"
            self.assertTrue(self.call("write_export", file=str(dest), format="md",
                                      confirmed=True, text=packet["markdown"]))
            self.assertEqual(dest.read_bytes(), packet["markdown"].encode("utf-8"))
        self.assertEqual(set(moved.iterdir()), {nested, moved / "calc.py"})
        self.assertFalse(list(nested.iterdir()))
        self.assertFalse(self.root.exists())

    def test_export_refuses_a_renamed_registered_profile(self):
        private = self.base / "custom"
        private.mkdir()
        self.call("add_profile", agent="codex", label="Private folder", profile=str(private))
        renamed = private.rename(self.base / "relocated")
        child = renamed / "child"
        child.mkdir()
        for folder in (renamed, child):
            self.rejected("export_destination", "write_export", file=str(folder / "copy.md"),
                          format="md", text="Private briefing", confirmed=True)
        self.assertEqual(list(renamed.iterdir()), [child])
        self.assertFalse(list(child.iterdir()))

    def test_export_matches_approved_json_and_never_replaces_an_existing_file(self):
        project = self.protect(goal="A bilingual project.")
        body = self.call("packet", project=project["id"], target="antigravity", language="zh")["json"]
        dest = self.base / "transfer.json"
        args = dict(format="json", text=body, file=str(dest))
        self.rejected("confirmation", "write_export", **args)
        self.rejected("invalid_packet", "write_export", **{**args, "text": body + "\n"}, confirmed=True)
        self.assertFalse(dest.exists())
        self.assertTrue(self.call("write_export", **args, confirmed=True))
        self.assertEqual(dest.read_bytes(), body.encode("utf-8"))
        dest.write_bytes(b"existing")
        self.rejected("export_exists", "write_export", **args, confirmed=True)
        self.assertEqual(dest.read_bytes(), b"existing")
        self.assertFalse(list(self.base.glob(".blackbox-export-*")))

    def test_export_fails_closed_if_another_writer_chooses_the_same_name(self):
        from blackbox import vault_io
        publish = vault_io._publish_new
        dest = self.base / "handoff.md"

        def race(staging, destination):
            self.assertEqual(destination, dest)
            destination.write_bytes(b"concurrent change")
            return publish(staging, destination)

        with patch.object(vault_io, "_publish_new", side_effect=race):
            self.rejected("export_exists", "write_export", file=str(dest), format="md",
                          text="Private briefing", confirmed=True)
        self.assertEqual(dest.read_bytes(), b"concurrent change")
        self.assertFalse(list(self.base.glob(".blackbox-export-*")))

    def test_export_never_confirms_a_file_changed_at_publication(self):
        from blackbox import vault_io
        publish = vault_io._publish_new
        dest = self.base / "handoff.md"

        def changed(staging, destination):
            publish(staging, destination)
            destination.write_bytes(b"another writer")

        with patch.object(vault_io, "_publish_new", side_effect=changed):
            self.rejected("export_destination", "write_export", file=str(dest), format="md",
                          text="Private briefing", confirmed=True)
        self.assertEqual(dest.read_bytes(), b"another writer")
        self.assertFalse(list(self.base.glob(".blackbox-export-*")))

    def test_sensitive_text_cannot_be_dispatched_or_exported(self):
        key = self.protect()["id"]
        private = " ".join(["Authorization" + chr(58), "Bearer", uuid4().hex])
        self.rejected("unsafe_text", "handoff", confirmed=True, project=key, text=private, target={"id": "codex"})
        self.rejected("unsafe_text", "start", confirmed=True, project=key, agents=[{"id": "codex"}], goal=private)
        self.rejected("unsafe_text", "validate_export", format="md", text=private)
        self.assertEqual(self.call("runs", project=key), [])
        self.assertEqual(self.call("events", project=key), [])
        self.drive.assert_not_called()

    def test_committed_restore_with_registry_error_reports_successful_file_write(self):
        project = self.protect()
        key, snapshot = project["id"], project["latest"]["id"]
        self.call("pause", project=key)
        self.file.write_bytes(b"VALUE = 21\n")
        [changed] = self.call("diff", project=key, snapshot=snapshot)
        args = dict(project=key, snapshot=snapshot, paths=[self.file.name],
                    expected={self.file.name: changed["before"]}, confirmed=True)
        with patch.object(self.app.projects, "sync", side_effect=OSError()):
            self.rejected("applied_sync_pending", "restore", **args)
        self.assertEqual(self.file.read_bytes(), b"VALUE = 1\n")
        self.rejected("stale", "restore", **args)
        history = self.call("history", project=key, saved=True)
        contents = [self.call("preview", project=key, saved=True, snapshot=v["id"],
                              path=self.file.name)["after"] for v in history[:2]]
        self.assertEqual(contents, ["VALUE = 1\n", "VALUE = 21\n"])

    def test_selected_file_restore_is_one_use_and_undoable_from_backup(self):
        project = self.protect()
        key = project["id"]
        snapshot = project["latest"]["id"]
        self.call("pause", project=key)
        self.file.write_bytes(b"VALUE = 10\n")
        other = self.root / "other.py"
        other.write_bytes(b"INDEPENDENT = True\n")
        args = {"project": key, "snapshot": snapshot, "paths": [self.file.name], "confirmed": True}
        preview = self.call("preview", project=key, snapshot=snapshot, path=self.file.name)
        args["expected"] = {self.file.name: preview["before_hash"]}
        self.rejected("stale", "restore", **args)
        changes = self.call("diff", project=key, snapshot=snapshot)
        self.assertEqual({change["path"] for change in changes}, {self.file.name, other.name})
        self.assertEqual(preview["before"], "VALUE = 10\n")
        self.assertEqual(preview["after"], "VALUE = 1\n")
        result = self.call("restore", **args)
        self.assertEqual(result["restored"], 1)
        self.assertEqual(self.file.read_bytes(), b"VALUE = 1\n")
        self.assertEqual(other.read_bytes(), b"INDEPENDENT = True\n")
        self.rejected("stale", "restore", **args)
        args["snapshot"] = result["backup"]["id"]
        [undo] = self.call("diff", project=key, snapshot=args["snapshot"])
        self.assertEqual(undo["path"], self.file.name)
        args["expected"] = {undo["path"]: undo["before"]}
        self.call("restore", **args)
        self.assertEqual(self.file.read_bytes(), b"VALUE = 10\n")
        self.assertEqual(other.read_bytes(), b"INDEPENDENT = True\n")

    def test_changed_content_cross_project_and_expired_previews_block_writes(self):
        project = self.protect()
        sibling = self.protect("gemini")
        key, snapshot = project["id"], project["latest"]["id"]
        for item in (key, sibling["id"]):
            self.call("pause", project=item)
        self.file.write_bytes(b"VALUE = 2\n")
        [item] = self.call("diff", project=key, snapshot=snapshot)
        args = {"project": key, "snapshot": snapshot, "expected": {item["path"]: item["before"]},
                "paths": [item["path"]], "confirmed": True}
        self.rejected("stale", "restore", **{**args, "project": sibling["id"]})
        self.file.write_bytes(b"VALUE = 3\n")
        with self.assertRaisesRegex(ValueError, "changed after preview"):
            self.call("restore", **args)
        self.assertEqual(self.file.read_bytes(), b"VALUE = 3\n")
        [current] = self.call("diff", project=key, snapshot=snapshot)
        args["expected"] = {current["path"]: current["before"]}
        self.reopen()
        self.rejected("stale", "restore", **args)
        self.assertEqual(self.file.read_bytes(), b"VALUE = 3\n")

    def test_selection_and_proposal_must_match_exactly(self):
        key = self.protect()["id"]
        path = self.file.name
        for method in ("integrate", "restore"):
            for paths, hashes in (([], {}), ([path, path], {path: None}), ([path], {}),
                                  ([path], {path: None, "extra": None}), ([False], {"False": None})):
                self.rejected("nothing_selected", method, project=key, confirmed=True, paths=paths, expected=hashes)
        for mismatch in (None, {}, {"extra": None}):
            self.rejected("stale", "integrate", project=key, confirmed=True, paths=[path],
                          expected={path: None}, proposed=mismatch)
        self.assertEqual(self.file.read_bytes(), b"VALUE = 1\n")


if __name__ == "__main__":
    unittest.main()
