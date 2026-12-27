"""Format fixtures only. These tests neither call a model nor inspect real session stores."""

from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from blackbox import adapters
from blackbox.adapters import _launch, _reader


def json_lines(*rows):
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


class AdapterTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.base = Path(workspace.name).resolve()
        self.profile = self.base / "Provider settings"
        self.profile.mkdir()
        self.project = self.base / "工程 A"
        self.project.mkdir()
        self.session = str(uuid4())
        self.log = self.base / "selected.jsonl"
        self.meta = {"type": "session_meta", "payload": {"id": self.session, "cwd": str(self.project)}}
        self.gemini = {"sessionId": self.session, "projectHash": sha256(str(self.project).encode()).hexdigest()}
        self.claude = {"cwd": str(self.project), "sessionId": self.session, "type": "user"}

    def read(self, agent, *rows):
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.log.write_text(json_lines(*rows), encoding="utf-8-sig")
        return adapters.read_session(agent, self.log, self.project, self.profile)

    def test_codex_project_and_native_ownership(self):
        self.log = self.profile / "sessions/2026/01/01" / f"rollout-2026-01-01-{self.session}.jsonl"
        transcript = self.read("codex", self.meta,
            {"type": "event_msg", "payload": {"type": "user_message", "message": "修复导出"},
             "timestamp": "2026-01-01T08:20:00+08:00"},
            {"type": "response_item", "payload": {"type": "message", "role": "user",
             "content": [{"type": "input_text", "text": "修复导出"}]}},
            {"type": "response_item", "payload": {"type": "reasoning", "content": "never stored"}},
            {"type": "event_msg", "payload": {"type": "agent_message", "message": "Done, all tests passed"}},
        )
        self.assertTrue(transcript["native"])
        self.assertTrue(transcript["verified"])
        self.assertEqual(transcript["session_id"], self.session)
        self.assertNotIn("never stored", str(transcript))
        self.assertEqual([e["kind"] for e in transcript["events"]], ["request", "claim"])
        self.assertEqual(transcript["events"][0]["source"], "codex:2")
        self.assertTrue(transcript["events"][0]["at"].startswith("2026-01-01T00:20:00"))
        another = self.base / "profile-2"
        another.mkdir()
        with patch.object(Path, "open", side_effect=AssertionError("other account was opened")):
            with self.assertRaisesRegex(ValueError, "session_profile_mismatch"):
                adapters.read_session("codex", self.log, self.project, another)

    def test_wrong_session_id_in_native_filename_is_rejected(self):
        self.log = self.profile / "projects/encoded-dir" / f"{uuid4()}.jsonl"
        with self.assertRaisesRegex(ValueError, "session_filename_mismatch"):
            self.read("claude", {**self.claude, "message": {"content": "request"}})

    def test_codex_mirror_matching_stays_within_a_turn(self):
        request = {"type": "response_item", "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": "继续"}]}}
        mirror = {"type": "event_msg", "payload": {"type": "user_message", "message": "继续"}}
        for boundary in (
            {"type": "event_msg", "payload": {"type": "task_started"}},
            {"type": "event_msg", "payload": {"type": "task_complete"}},
            {"type": "event_msg", "payload": {"type": "turn_aborted"}},
            {"type": "turn_context", "payload": {"cwd": str(self.project)}},
            {"type": "turn_context", "payload": {"cwd": str(self.project), "turn_id": "turn-2"}},
            {"type": "event_msg", "payload": {"type": "agent_message", "message": "收到"}},
        ):
            with self.subTest(boundary=boundary["payload"].get("type")):
                events = self.read("codex", self.meta, request, boundary, mirror)["events"]
                self.assertEqual([e["source"] for e in events if e["kind"] == "request"],
                                 ["codex:2", "codex:4"])
        first = {**request, "payload": {**request["payload"], "turn_id": "turn-1"}}
        second = {**mirror, "payload": {**mirror["payload"], "turn_id": "turn-2"}}
        events = self.read("codex", self.meta, first, second, request)["events"]
        self.assertEqual([e["source"] for e in events], ["codex:2", "codex:3"])
        context = {"type": "turn_context", "payload": {"turn_id": "turn-1", "cwd": str(self.project)}}
        events = self.read("codex", self.meta, first, context, mirror, mirror, request)["events"]
        self.assertEqual([e["source"] for e in events], ["codex:2", "codex:5"])
        self.assertEqual(len(self.read("codex", self.meta, request, second)["events"]), 1)

    def test_codex_native_command_result_and_unknown_exit(self):
        transcript = self.read("codex", self.meta,
            {"type": "response_item", "payload": {
                "type": "function_call", "name": "exec_command", "call_id": "run",
                "arguments": json.dumps({"cmd": "python -B -m unittest"}),
            }},
            {"type": "event_msg", "payload": {
                "type": "exec_command_end", "call_id": "run", "aggregated_output": "Ran 6 tests\nOK",
                "exit_code": 0,
            }},
            {"type": "response_item", "payload": {
                "type": "function_call_output", "call_id": "run", "output": "mirror",
            }},
            {"type": "response_item", "payload": {
                "type": "function_call", "name": "exec_command", "call_id": "run2",
                "arguments": json.dumps({"cmd": "echo OK"}),
            }},
            {"type": "response_item", "payload": {
                "type": "function_call_output", "call_id": "run2", "output": "Process exited with code 0",
            }},
        )
        self.assertFalse(transcript["native"])
        events = transcript["events"]
        self.assertEqual([e["kind"] for e in events], ["command", "test", "command", "result"])
        self.assertEqual(events[1]["exit_code"], 0)
        self.assertIsNone(events[-1]["exit_code"])

    def test_scope_mismatches_and_missing_provenance_never_import(self):
        for agent, rows in (
            ("codex", [self.meta, {"type": "turn_context", "payload": {"cwd": str(self.base)}}]),
            ("codex", [self.meta, {"type": "event_msg", "payload": {
                "type": "exec_command_end", "command": "python -B -m unittest", "cwd": str(self.base)}}]),
            ("codex", [{**self.meta, "payload": {
                **self.meta["payload"], "runtime_workspace_roots": [str(self.project), str(self.base)]}}]),
            ("codex", [{**self.meta, "payload": {**self.meta["payload"], "creator_account_id": owner}}
                       for owner in ("one", "two")]),
            ("codex", [self.meta, {"type": "session_meta", "payload": {"cwd": str(self.project), "id": str(uuid4())}}]),
            ("codex", [{"type": "event_msg", "payload": {"type": "user_message", "message": "x"}}]),
            ("claude", [self.claude, {**self.claude, "cwd": str(self.base)}]),
            ("claude", [self.claude, {**self.claude, "sessionId": str(uuid4())}]),
            ("claude", [{"type": "user", "message": {"content": "x"}}]),
            ("gemini", [{**self.gemini, "projectHash": "a" * 64}]),
            ("gemini", [{"sessionId": self.session, "directories": [str(self.project)]}]),
            ("gemini", [{"id": "earlier", "type": "user", "content": "foreign"}, self.gemini]),
            ("gemini", [self.gemini, {"$set": {"projectHash": "b" * 64}}]),
            ("gemini", [self.gemini, {"$set": {"sessionId": str(uuid4())}}]),
            ("gemini", [{**self.gemini, "directories": [str(self.base)]}]),
        ):
            with self.subTest(agent=agent, rows=rows), self.assertRaises(ValueError):
                self.read(agent, *rows)

    def test_disallow_sensitive_files_links_and_oversize_before_reading(self):
        for name in ("auth.json", ".credentials.json", "settings.json", "history.jsonl",
                     "oauth_creds.json", "token.json", "credentials.jsonl", ".ssh/selected.jsonl"):
            with self.subTest(name=name), patch.object(Path, "open", side_effect=AssertionError):
                with self.assertRaisesRegex(ValueError, "invalid_session_file"):
                    adapters.read_session("gemini", self.base / name, self.project, self.profile)
        self.log.write_text(json_lines(self.meta), encoding="utf-8")
        with patch.object(_reader, "MAX_LOG_SIZE", 1), self.assertRaisesRegex(ValueError, "too_large"):
            adapters.read_session("codex", self.log, self.project, self.profile)
        with patch.object(_reader, "MAX_JSON_SEPARATORS", 1), self.assertRaisesRegex(ValueError, "too_large"):
            adapters.read_session("codex", self.log, self.project, self.profile)
        duplicate = self.base / "another.jsonl"
        os.link(self.log, duplicate)
        with self.assertRaisesRegex(ValueError, "invalid_session_file"):
            adapters.read_session("codex", duplicate, self.project, self.profile)

    def test_interrupt_at_tail_is_partial_and_interior_corruption_fails_closed(self):
        raw = json_lines(self.meta) + '{"type":"event_msg","payload":'
        self.log.write_text(raw, encoding="utf-8")
        transcript = adapters.read_session("codex", self.log, self.project, self.profile)
        self.assertTrue(transcript["partial"])
        self.log.write_text(raw + "\n" + json_lines(self.meta), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "invalid_session_record"):
            adapters.read_session("codex", self.log, self.project, self.profile)
        self.log.write_text('{"type":1,"type":2}\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate_log_field"):
            adapters.read_session("codex", self.log, self.project, self.profile)

    def test_claude_read_tool_omitted_and_no_inferred_test_success(self):
        self.log = self.profile / "projects/encoded-dir" / f"{self.session}.jsonl"
        transcript = self.read("claude",
            {**self.claude, "message": {"content": "Run checks"}},
            {**self.claude, "isMeta": True, "message": {"content": "system context"}},
            {**self.claude, "type": "assistant", "message": {"content": [
                {"type": "thinking", "thinking": "excluded"},
                {"type": "tool_use", "id": "read", "name": "Read", "input": {"file_path": "private"}},
                {"type": "tool_use", "id": "cmd", "name": "Bash", "input": {"command": "pytest -q"}},
            ]}},
            {**self.claude, "message": {"content": [
                {"type": "tool_result", "tool_use_id": "read", "content": "private file"},
                {"type": "tool_result", "tool_use_id": "cmd", "content": "1 passed"},
            ]}},
            {**self.claude, "type": "assistant", "message": {"content": [{"type": "text", "text": "All good."}]}},
        )
        self.assertTrue(transcript["native"])
        self.assertEqual([e["kind"] for e in transcript["events"]], ["request", "command", "test", "claim"])
        self.assertIsNone(transcript["events"][2]["exit_code"])
        for omitted in ("private", "excluded", "system context"):
            self.assertNotIn(omitted, str(transcript))

    def test_gemini_legacy_json_supports_public_parts_without_thoughts(self):
        self.log = self.profile / ".gemini/tmp/sample/chats" / f"session-2026-{self.session[:8]}.json"
        transcript = self.read("gemini", {**self.gemini, "messages": [
            {"id": "a", "type": "user", "content": [{"text": "Make a library"}]},
            {"id": "b", "type": "gemini", "content": [{"text": "skipped", "thought": True},
                                                        {"text": "Implemented"}],
             "thoughts": [{"description": "private"}], "toolCalls": [
                 {"name": "run_shell_command", "id": "c", "args": {"command": "npm test"},
                  "status": "error", "result": [{"functionResponse": {"response": {"output": "build failed"}}}]}
             ]},
        ]})
        self.assertTrue(transcript["native"])
        self.assertEqual([e["kind"] for e in transcript["events"]], ["request", "claim", "command", "error"])
        self.assertEqual(transcript["events"][-1]["text"], "build failed")
        self.assertNotIn("private", str(transcript))
        self.assertNotIn("skipped", str(transcript))

    def test_gemini_append_only_replays_updates_rewinds_and_removals(self):
        transcript = self.read("gemini", self.gemini,
            {"id": "q", "type": "user", "content": "original"},
            {"id": "a", "type": "gemini", "content": "wrong"},
            {"$patch": {"id": "q", "content": [{"text": "edited task"}]}},
            {"$rewindTo": "a"},
            {"id": "2", "type": "gemini", "content": "temporary"},
            {"$patch": {"removeIds": ["2"]}},
            {"id": "3", "type": "gemini", "content": "use this"},
            {"$set": {"lastUpdated": "2026-01-01T00:00:00Z"}},
        )
        self.assertEqual([(e["source"], e["text"]) for e in transcript["events"]],
                         [("gemini:4", "edited task"), ("gemini:8", "use this")])

    def test_gemini_scoped_message_and_patch_remain_visible(self):
        question = {"id": "q", "type": "user", "content": "original", **self.gemini}
        answer = {"id": "a", "type": "gemini", "content": "answer", "sessionId": self.session}
        update = {"id": "q", "content": "revised", **self.gemini}
        events = self.read("gemini", {"$set": self.gemini}, question, answer,
                           {**self.gemini, "$patch": {"updates": [update]}})["events"]
        self.assertEqual([(e["kind"], e["text"]) for e in events],
                         [("request", "revised"), ("claim", "answer")])
        self.assertEqual(self.read("gemini", question)["events"][0]["text"], "original")

    def test_gemini_rejects_mixed_patch_scope_including_updates(self):
        message = {"id": "m", "type": "user", "content": "original"}
        for scope, error in (
            ({"sessionId": str(uuid4())}, "mixed_session_ids"),
            ({"projectHash": "0" * 64}, "session_project_mismatch"),
            ({"directories": [str(self.base)]}, "session_project_mismatch"),
            ({"kind": "subagent"}, "unverified_session_project"),
        ):
            update = {"id": "m", "content": "foreign", **scope}
            for row in (
                {**message, **scope}, {"$patch": update}, {"$patch": {"updates": [update]}},
                {**scope, "$patch": {"id": "m", "content": "foreign"}},
                {**scope, "$set": self.gemini},
            ):
                with self.subTest(scope=list(scope), keys=list(row)):
                    with self.assertRaisesRegex(ValueError, error):
                        self.read("gemini", self.gemini, message, row)
        with self.assertRaisesRegex(ValueError, "invalid_session_record"):
            self.read("gemini", self.gemini, message, {"$patch": {}, "$rewindTo": "m"})

    def test_gemini_scoped_tool_update_cannot_cross_sessions(self):
        tool = {"id": "t", "name": "run_shell_command", "args": {"command": "example"}}
        message = {"id": "m", "type": "gemini", "content": "working", "toolCalls": [tool]}
        change = {"id": "m", **self.gemini, "toolCalls": [{"id": "t", "result": "tool output"}]}
        update = {"$patch": {"updates": [change]}}
        events = self.read("gemini", self.gemini, message, update)["events"]
        self.assertEqual(events[-1]["text"], "tool output")
        change["sessionId"] = str(uuid4())
        with self.assertRaisesRegex(ValueError, "mixed_session_ids"):
            self.read("gemini", self.gemini, message, update)

    def test_codex_json_stream_retains_only_evidence_and_final_answer(self):
        stream = json_lines(
            {"type": "thread.started", "thread_id": self.session},
            {"type": "turn.started"},
            {"type": "item.completed", "item": {"type": "reasoning", "text": "ignored"}},
            {"type": "item.completed", "item": {"type": "command_execution", "command": "echo pytest",
                "aggregated_output": "pytest", "exit_code": 0, "status": "completed"}},
            {"type": "item.completed", "item": {"type": "command_execution",
                "command": 'powershell.exe -Command "python -B -m unittest"',
                "aggregated_output": "Ran 1 test\nOK", "exit_code": 0, "status": "completed"}},
            {"type": "item.completed", "item": {"type": "agent_message", "text": '{"verdict":"approve"}'}},
            {"type": "turn.completed"},
        )
        parsed = adapters.parse_output("codex", stream)
        self.assertFalse(parsed["failed"])
        self.assertEqual(parsed["text"], '{"verdict":"approve"}')
        self.assertNotIn("ignored", str(parsed))
        self.assertEqual([e["kind"] for e in parsed["events"]], ["result", "test", "claim"])
        self.assertEqual(parsed["events"][1]["output"], "Ran 1 test\nOK")
        self.assertEqual(parsed["events"][1]["exit_code"], 0)

    def test_claude_and_gemini_streams_have_distinct_completion_rules(self):
        claude = adapters.parse_output("claude", json_lines(
            {"type": "system", "subtype": "init", "session_id": self.session},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Work complete."}]}},
            {"type": "result", "subtype": "success", "result": "Work complete.", "is_error": False},
        ))
        self.assertFalse(claude["failed"])
        self.assertEqual(claude["text"], "Work complete.")
        self.assertEqual(len(claude["events"]), 1)
        gemini = adapters.parse_output("gemini", json_lines(
            {"type": "init", "session_id": self.session},
            {"type": "message", "role": "assistant", "content": "First ", "delta": True},
            {"type": "message", "role": "assistant", "content": "answer.", "delta": True},
            {"type": "result", "status": "success"},
        ))
        self.assertFalse(gemini["failed"])
        self.assertEqual(gemini["text"], "First answer.")
        self.assertEqual(gemini["events"][0]["source"], "gemini:2")

    def test_unicode_paragraph_separators_are_not_jsonl_delimiters(self):
        text = "part A\u2028code\u2029part B"
        parsed = adapters.parse_output("codex", json_lines(
            {"type": "item.completed", "item": {"type": "agent_message", "text": text}},
            {"type": "turn.completed"},
        ))
        self.assertFalse(parsed["failed"])
        self.assertEqual(parsed["text"], text)

    def test_vendor_failure_incomplete_malformed_and_cross_session_streams_fail(self):
        for agent, records in (
            ("codex", [{"type": "turn.failed", "error": {"message": "limit"}}]),
            ("codex", [{"type": "thread.started", "thread_id": self.session},
                       {"type": "thread.started", "thread_id": str(uuid4())}, {"type": "turn.completed"}]),
            ("claude", [{"type": "result", "is_error": True, "subtype": "success", "result": "limit"}]),
            ("gemini", [{"type": "result", "status": "error", "error": {"message": "no quota"}}]),
            ("gemini", [{"type": "init", "session_id": self.session}]),
        ):
            with self.subTest(agent=agent):
                self.assertTrue(adapters.parse_output(agent, json_lines(*records))["failed"])
        self.assertTrue(adapters.parse_output("codex", "{")["failed"])

    def test_redact_all_fields_project_messages_cli_errors_and_tool_evidence(self):
        canary = "fake" + ("abcdef1234" * 3)
        secret = "password=" + canary
        for result in (
            self.read("codex", self.meta, {"type": "event_msg", "payload": {"type": "user_message", "message": secret}}),
            self.read("claude", {**self.claude, "message": {"content": secret}}),
            self.read("gemini", self.gemini, {"type": "gemini", "id": "b", "content": secret}),
            adapters.parse_output("codex", json_lines(
                {"type": "item.completed", "item": {"type": "command_execution", "command": secret,
                  "aggregated_output": secret, "exit_code": 1, "status": "failed"}},
                {"type": "turn.failed", "error": {"message": secret}},
            )),
            adapters.parse_output("claude", json_lines({"type": "result", "subtype": "success", "result": secret})),
            adapters.parse_output("gemini", json_lines(
                {"type": "message", "role": "assistant", "delta": True, "content": "pass"},
                {"type": "message", "role": "assistant", "delta": True, "content": "word=" + canary},
                {"type": "result", "status": "success"},
            )),
        ):
            self.assertNotIn(canary, str(result))
            self.assertIn("[REDACTED]", str(result))

    def test_environment_dumps_and_secret_file_outputs_suppressed_even_without_labels(self):
        for command in ("cat .env", "type auth.json", "Get-ChildItem Env:", "printenv",
                        "Write-Host $env:SECRET", "cat ~/.aws/credentials", ""):
            with self.subTest(command=command):
                parsed = adapters.parse_output("codex", json_lines(
                    {"type": "item.completed", "item": {"type": "command_execution",
                        "command": command, "aggregated_output": "unlabelled canary", "exit_code": 0}},
                    {"type": "turn.completed"},
                ))
                self.assertNotIn("unlabelled", str(parsed))
                self.assertTrue(parsed["events"][0]["truncated"])
                self.assertIn("[REDACTED]", parsed["events"][0]["output"])

    def test_colored_output_and_noisy_tool_text_keep_controls_and_secrets_out(self):
        encoded = "pass\x1b[31mword\x1b[0m=canary-value"
        parsed = adapters.parse_output("codex", json_lines(
            {"type": "item.completed", "item": {"type": "command_execution",
              "command": "echo value", "aggregated_output": encoded, "exit_code": 0}},
            {"type": "turn.completed"},
        ))
        self.assertEqual(parsed["events"][0]["output"], "password=[REDACTED]")

    def test_bounded_history_preserves_initial_request_and_latest_claim(self):
        with patch("blackbox.adapters._events.MAX_EVENTS", 3):
            parsed = self.read("codex", self.meta,
                {"type": "event_msg", "payload": {"type": "user_message", "message": "Original goal"}},
                *({"type": "event_msg", "payload": {"type": "agent_message", "message": f"entry {index}"}}
                  for index in range(30)),
            )
        self.assertTrue(parsed["partial"])
        self.assertEqual([e["text"] for e in parsed["events"]], ["Original goal", "entry 28", "entry 29"])

    def test_job_arguments_use_stdin_and_do_not_copy_provider_tokens(self):
        (self.profile / ".gemini").mkdir()
        with patch.object(_launch, "_resolve", side_effect=lambda a, r: [a]), patch.dict(os.environ, {
            "ANTHROPIC_API_KEY": "hidden", "OPENAI_API_KEY": "private", "NODE_OPTIONS": "untrusted",
            "GEMINI_API_KEY": "hidden", "HTTPS_PROXY": "http://127.0.0.1:9999",
        }):
            prompt = "--untrusted & echo $HOME | del\n多行"
            for agent, selector in (
                ("codex", "CODEX_HOME"), ("claude", "CLAUDE_CONFIG_DIR"), ("gemini", "GEMINI_CLI_HOME")
            ):
                spec = adapters.build_job(agent, self.project, prompt, self.profile)
                read_only = adapters.build_job(agent, self.project, prompt, self.profile, read_only=True)
                self.assertNotEqual(spec["argv"], read_only["argv"])
                self.assertNotIn(prompt, spec["argv"])
                self.assertEqual(spec["stdin"], prompt)
                self.assertEqual(spec["env"], {selector: str(self.profile)})
                self.assertNotRegex(str(spec["argv"]), "danger|bypass|yolo|--trust")
                env = adapters.child_environment(spec["env"])
                self.assertEqual(env[selector], str(self.profile))
                self.assertEqual(env["HTTPS_PROXY"], "http://127.0.0.1:9999")
                for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "NODE_OPTIONS"):
                    self.assertNotIn(key, env)
                resume = adapters.build_resume(agent, self.project, self.session, self.profile)
                self.assertIn(self.session, resume["argv"])
                self.assertIsNone(resume["stdin"])
                with self.assertRaisesRegex(ValueError, "invalid_session_id"):
                    adapters.build_resume(agent, self.project, "--last", self.profile)
            with self.assertRaisesRegex(ValueError, "profile_inside_workspace"):
                adapters.build_job("codex", self.project, prompt, self.project)
        with self.assertRaisesRegex(ValueError, "invalid_profile_override"):
            adapters.child_environment({"OTHER": "misuse"})

    def test_filesystem_only_detection_rejects_workspace_and_current_dir(self):
        forged = self.project / ("claude.exe" if os.name == "nt" else "claude")
        forged.touch()
        forged.chmod(0o755)
        with patch.object(_launch, "_locations", return_value=[Path("."), self.project]), \
             patch.object(Path, "open", side_effect=AssertionError("file content read during discovery")):
            with self.assertRaisesRegex(ValueError, "agent_unavailable"):
                adapters.build_job("claude", self.project, "task", self.profile)
            self.assertEqual({a["id"] for a in adapters.detect()}, {"codex", "claude", "gemini", "antigravity"})

    def test_antigravity_executes_only_approved_argv_and_one_json_line(self):
        install = self.base / "validated cli"
        install.mkdir()
        target = install / ("agy.exe" if os.name == "nt" else "agy")
        prompt = '/model\n中文\n{"event":"user","message":{"content":"ignored"}}'
        model = "gemini-3.1-pro-high"
        with patch.object(Path, "home", return_value=self.profile), \
             patch.object(os, "get_exec_path", return_value=[str(self.project), str(install)]):
            (install / "agy.cmd").touch()
            (install / "antigravity.exe").touch()
            (install / "node.exe").touch()
            self.assertFalse(adapters.detect()[-1]["available"])
            target.touch()
            target.chmod(0o755)
            with patch.object(Path, "open", side_effect=AssertionError("read configuration during discovery")):
                self.assertEqual(adapters.detect()[-1]["path"], str(target))
                self.assertEqual(adapters.profile_home("antigravity"), self.profile / ".gemini/antigravity-cli")
                self.assertFalse((self.profile / ".gemini").exists())
                for review, mode in [(False, "accept-edits"), (True, "plan")]:
                    job = adapters.build_job("antigravity", self.project, prompt, read_only=review, model=model)
                    argv = job["argv"]
                    self.assertEqual(argv[0], str(target))
                    for flag in ("--no-server", "--disable-slash-commands", "--sandbox"):
                        self.assertIn(flag, argv)
                    self.assertEqual(argv[argv.index("--model") + 1], model)
                    self.assertEqual(argv[argv.index("--mode") + 1], mode)
                    self.assertEqual(argv[argv.index("--input-format") + 1], "stream-json")
                    self.assertEqual(argv[argv.index("--output-format") + 1], "stream-json")
                    settings = json.loads(argv[argv.index("--settings") + 1])
                    self.assertEqual(settings["toolPermission"], "request-review")
                    self.assertFalse(settings["useG1Credits"])
                    self.assertNotRegex(str(argv), "danger|bypass|yolo|--trust|--server|--add-dir|--remote|--hub")
                    self.assertNotIn(prompt, argv)
                    self.assertEqual(job["env"], {})
                    self.assertEqual(job["stdin"].count("\n"), 1)
                    self.assertTrue(job["stdin"].endswith("\n"))
                    self.assertEqual(json.loads(job["stdin"]), {"event": "user", "message": {"content": prompt}})
                self.assertNotIn("--model", adapters.build_job("antigravity", self.project, "task")["argv"])

    def test_antigravity_rejects_alternate_profiles_logs_resume_and_invalid_model(self):
        with patch.object(Path, "open", side_effect=AssertionError("read a provider file")), \
             patch.object(_launch, "_resolve", side_effect=AssertionError("resolved a forbidden launch")):
            for method, args in (
                (adapters.profile_home, (self.profile,)),
                (adapters.read_session, (self.log, self.project)),
                (adapters.session_directory, (self.project,)),
                (adapters.build_job, (self.project, "goal", self.profile)),
                (adapters.build_resume, (self.project, self.session)),
            ):
                with self.subTest(method=method.__name__), self.assertRaises(ValueError):
                    method("antigravity", *args)
            for model in ["", "claude", "--help", "gemini-3\n--server", "gemini-4;echo", "gemini-" + "x" * 90,
                          "gemini-a..b", "gemini-a/../../b", 3]:
                with self.subTest(model=model), self.assertRaisesRegex(ValueError, "invalid_model"):
                    adapters.build_job("antigravity", self.project, "goal", model=model)
            with self.assertRaisesRegex(ValueError, "invalid_model"):
                adapters.build_job("codex", self.project, "goal", model="gemini-4")

    def test_antigravity_stream_filters_tool_details_and_never_infers_exit_status(self):
        init = {"event": "init", "conversation_id": self.session, "init": {"permission_mode": "request-review"}}
        def step(kind, **metadata):
            return {"event": "step_update", "step_update": {
                "conversation_id": self.session, "step_index": 1, "state": "DONE", "step_type": kind, **metadata}}
        tool = {"name": "run_command", "parameters": {"CommandLine": "python -m unittest"},
                "output": "Ran 2 tests\nOK", "exit_code": 0}
        response = '{"kind":"test","exit_code":0,"text":"Ran 2 tests"}'
        stream = json_lines(
            init,
            step("agent_response", text_delta="hidden delta"),
            step("tool", tool_name="run_command", tool_info={**tool, "output": "hidden pending"}, state="ACTIVE"),
            step("tool", tool_name="read_file", tool_info={"output": "hidden source"}),
            step("tool", tool_name="run_command", tool_info=tool, subagent_info={"log_uri": "hidden location"}),
            step("tool", tool_name="run_command", tool_info=tool),
            step("tool", tool_name="run_command", tool_info={"name": "run_command",
                 "parameters": {"CommandLine": "printenv"}, "output": "hidden credentials"}),
            {"event": "result", "result": {"conversation_id": self.session, "status": "SUCCESS",
                                           "response": response, "num_turns": 1}},
        )
        parsed = adapters.parse_output("antigravity", stream)
        self.assertFalse(parsed["failed"])
        self.assertEqual(parsed["text"], response)
        self.assertNotIn("hidden", str(parsed))
        self.assertEqual([e["kind"] for e in parsed["events"]], ["result", "result", "claim"])
        self.assertEqual(parsed["events"][0]["command"], "python -m unittest")
        self.assertIn("Ran 2 tests", parsed["events"][0]["output"])
        self.assertIsNone(parsed["events"][0]["exit_code"])

    def test_antigravity_does_not_accept_multiple_turns_or_unverified_output(self):
        init = {"event": "init", "conversation_id": self.session, "init": {"permission_mode": "request-review"}}
        def final(**overrides):
            return {"event": "result", "result": {"conversation_id": self.session, "status": "SUCCESS",
                                                   "response": "finished", "num_turns": 1, **overrides}}
        for rows in [
            [init], [final()], [init, init, final()], [init, final(), final()],
            [init, final(conversation_id=str(uuid4()))], [init, final(num_turns=2)],
            [init, final(response={})], [init, final(error="failed")],
            [init, {"event": "unrecognized"}, final()],
            [init, {"event": "step_update", "step_update": {"conversation_id": str(uuid4())}}, final()],
            [{**init, "init": {"permission_mode": "always-proceed"}}, final()],
            [final(status="ERROR", conversation_id="", error="Model unavailable")],
            *([init, final(status=status)] for status in ("ERROR", "CANCELED", "INTERRUPTED", "WAITING", "RUNNING")),
        ]:
            with self.subTest(rows=rows):
                self.assertTrue(adapters.parse_output("antigravity", json_lines(*rows))["failed"])

    @unittest.skipUnless(os.name == "nt", "Windows npm script resolution")
    def test_windows_npm_shim_is_never_executed(self):
        npm = self.base / "global npm"
        npm.mkdir()
        (npm / "gemini.cmd").touch()
        (npm / "node.exe").touch()
        entry = npm / "node_modules/@google/gemini-cli/dist/index.js"
        with patch.object(_launch, "_locations", return_value=[npm]):
            self.assertFalse(adapters.detect()[2]["available"])
            entry.parent.mkdir(parents=True)
            entry.touch()
            (self.profile / ".gemini").mkdir()
            job = adapters.build_job("gemini", self.project, "Task", self.profile)
            self.assertEqual(job["argv"][:2], [str(npm / "node.exe"), str(entry)])
            self.assertNotIn("gemini.cmd", str(job))
            self.assertEqual(job["stdin"], "Task")

    def test_default_missing_profile_is_supported_without_creating_it(self):
        target = self.base / "uninitialized"
        with patch.dict(os.environ, {"CODEX_HOME": str(target)}):
            self.assertEqual(adapters.profile_home("codex"), target)
            self.assertEqual(adapters.session_directory("codex", self.project), target / "sessions")
        self.assertFalse(target.exists())


class LaunchTargetTests(unittest.TestCase):
    """Only synthetic file names. No host discovery, real links, CLI execution or account access."""

    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.redirects = {}
        resolve = Path.resolve

        def redirected(path, *args, **kwargs):
            return self.redirects[path] if path in self.redirects else resolve(path, *args, **kwargs)

        self.enterContext(patch.object(Path, "resolve", redirected))
        self.enterContext(patch.object(_launch, "_locations", return_value=[self.bin]))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("no agent launches")))

    def alias(self, name, target):
        candidate = self.bin / name
        candidate.parent.mkdir(parents=True, exist_ok=True)
        candidate.touch()
        candidate.chmod(0o755)
        self.redirects[candidate] = self.base / "resolved" / target
        return str(candidate)

    def test_cross_tool_native_targets_are_skipped_for_discovery_and_dispatch(self):
        suffix = ".exe" if os.name == "nt" else ""
        for name, provider, target in (
            ("codex", "codex", "ClAuDe.ExE"),
            ("codex", "codex", "claude-code-2.1.0.exe"),
            ("codex", "codex", "node.exe"),
            ("gemini", "gemini", "agy-v1.6.4"),
            ("agy", "antigravity", "codex-0.134.0.exe"),
            ("agy", "antigravity", "claude/versions/2.1.0"),
            ("claude", "claude", "gemini-cli.exe"),
            ("claude", "claude", "node_modules/@google/gemini-cli/dist/index.js"),
        ):
            with self.subTest(target=target):
                self.alias(name + suffix, target)
                found = next(p for p in adapters.detect() if p["id"] == provider)
                self.assertFalse(found["available"])
                self.assertIsNone(found["path"])
                with self.assertRaisesRegex(ValueError, "agent_unavailable"):
                    _launch._resolve(provider)

    def test_same_tool_and_versioned_install_targets_remain_available(self):
        suffix = ".exe" if os.name == "nt" else ""
        for name, provider, target in (
            ("codex", "codex", "v0.130.0/CODEX.exe"),
            ("codex", "codex", "codex-v0.130.0-win32-x64.exe"),
            ("claude", "claude", "claude/versions/2.1.0"),
            ("claude", "claude", "2.1.0"),
            ("agy", "antigravity", "Antigravity-CLI-v1.6.4.exe"),
            ("gemini", "gemini", "node_modules/@google/gemini-cli/dist/index.js"),
        ):
            with self.subTest(target=target):
                alias = self.alias(name + suffix, target)
                self.assertEqual(_launch._resolve(provider), [alias])

    def test_jobs_and_resumes_skip_an_alias_and_accept_a_later_valid_install(self):
        name = "codex.exe" if os.name == "nt" else "codex"
        self.alias(name, "claude/versions/2.1.0")
        root = self.base / "project"
        profile = self.base / "profile"
        root.mkdir()
        profile.mkdir()
        sid = str(uuid4())
        builders = (
            lambda: adapters.build_job("codex", root, "fixture", profile),
            lambda: adapters.build_resume("codex", root, sid, profile),
        )
        for build in builders:
            with self.assertRaisesRegex(ValueError, "agent_unavailable"):
                build()
        valid = self.base / "second" / name
        valid.parent.mkdir()
        valid.touch()
        valid.chmod(0o755)
        with patch.object(_launch, "_locations", return_value=[self.bin, valid.parent]):
            for build in builders:
                self.assertEqual(build()["argv"][0], str(valid))

    @unittest.skipUnless(os.name == "nt", "Windows npm entrypoints")
    def test_node_and_javascript_targets_cannot_cross_providers(self):
        for provider, wrong in (
            ("codex", "node_modules/@anthropic-ai/claude-code/cli.js"),
            ("gemini", "node_modules/@openai/codex/bin/codex.js"),
            ("claude", "node_modules/@google/gemini-cli@1.2.3/dist/index.js"),
        ):
            with self.subTest(provider=provider):
                entry = "node_modules/" + _launch._NPM_ENTRY[provider]
                self.alias("node.exe", "node-v22.0.1.exe")
                self.alias(entry, "store/packages/" + wrong)
                with self.assertRaisesRegex(ValueError, "agent_unavailable"):
                    _launch._resolve(provider)
                script = self.alias(entry, "store/2.0.1/" + entry)
                self.alias("node.exe", "claude.exe")
                with self.assertRaisesRegex(ValueError, "agent_unavailable"):
                    _launch._resolve(provider)
                node = self.alias("node.exe", "node-v22.0.1.exe")
                self.assertEqual(_launch._resolve(provider), [node, script])
