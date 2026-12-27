"""OpenAI Codex rollout JSONL and the separate codex exec --json event stream."""

from collections import Counter
from hashlib import sha256
import json

from ._events import clean, command_text, text_parts
from ._reader import Reader


class CodexReader(Reader):
    def __init__(self, *args):
        super().__init__(*args)
        self.mirrors: Counter = Counter()
        self.turn_id: str | None = None
        self.mirror_kind: str | None = None
        self.completed: set[str] = set()

    def _message(self, line: int, kind: str, text: str, at: object, record: str) -> None:
        if kind == "request" and text.lstrip().startswith((
            "<environment_context>", "<permissions instructions>", "<user_instructions>",
            "# AGENTS.md instructions", "<turn_aborted>", "<collaboration_mode>",
        )):
            return
        # Modern rollouts often duplicate a message in response_item and event_msg.
        # Only collapse a corresponding provider mirror, never repeated user turns.
        if self.mirror_kind != kind:
            self.mirrors.clear()
            self.mirror_kind = kind
        other = "event_msg" if record == "response_item" else "response_item"
        # Retain only a small fingerprint while looking for a duplicate record.
        key = (kind, sha256(text.encode("utf-8", errors="replace")).digest())
        if self.mirrors[other, key]:
            self.mirrors[other, key] -= 1
            return
        self.mirrors[record, key] += 1
        self.events.add(line, kind, text, at)

    def read(self, line: int, row: dict) -> None:
        record, at = row.get("type"), row.get("timestamp")
        payload = row.get("payload")
        if not isinstance(payload, dict):
            return
        # Older rollouts can lack turn IDs. Do not match a missing mirror
        # across a new task, an aborted task, or an unlabelled turn context.
        turn = payload.get("turn_id") or row.get("turn_id")
        if not isinstance(turn, str) or not turn:
            turn = None
        boundary = record == "event_msg" and payload.get("type") in (
            "task_started", "task_complete", "turn_started", "turn_complete", "turn_aborted",
        )
        new_context = record == "turn_context" and (turn is None or turn != self.turn_id)
        if record == "session_meta" or boundary or new_context:
            self.mirrors.clear()
            self.turn_id = turn
        elif turn is not None:
            if self.turn_id is not None and turn != self.turn_id:
                self.mirrors.clear()
            self.turn_id = turn
        if record == "session_meta":
            self.match_root(payload.get("cwd"))
            self.identify(payload.get("id"))
            for key in ("creator_account_id", "creator_user_id"):
                value = payload.get(key)
                if value is None or value == "":
                    if key in self.scope:
                        raise ValueError("session_profile_mismatch")
                    continue
                if not isinstance(value, str) or not value.strip() or len(value) > 512:
                    raise ValueError("session_profile_mismatch")
                # Metadata is for matching only. Never return raw account identifiers.
                digest = sha256((key + "\0" + value).encode()).hexdigest()
                if self.scope.setdefault(key, digest) != digest:
                    raise ValueError("session_profile_mismatch")
            for folder in payload.get("runtime_workspace_roots") or []:
                self.match_root(folder, within=True)
            return
        if record == "turn_context" and "cwd" in payload:
            self.match_root(payload["cwd"])
        if record not in ("response_item", "event_msg"):
            return
        if not self.session_id:
            raise ValueError("unverified_session_project")
        kind = payload.get("type")
        call = payload.get("call_id")
        if kind in ("exec_command_begin", "exec_command_end") and payload.get("cwd"):
            self.match_root(payload["cwd"], within=True)
        if kind == "message":
            role = payload.get("role")
            if role in ("user", "assistant"):
                text = text_parts(payload.get("content"))
                self._message(line, "request" if role == "user" else "claim", text, at, record)
        elif kind in ("agent_message", "user_message"):
            text = text_parts(payload.get("message"))
            self._message(line, "request" if kind == "user_message" else "claim", text, at, record)
        elif kind == "function_call" and payload.get("name") in ("shell", "shell_command", "exec_command"):
            args = payload.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    self.events.partial = True
                    return
            if isinstance(args, dict):
                self.command(line, call, command_text(args.get("cmd") or args.get("command")), at)
        elif kind == "exec_command_begin":
            if call not in self.commands:
                self.command(line, call, command_text(payload.get("command")), at)
        elif kind == "exec_command_end":
            command = self.commands.pop(call, "") or command_text(payload.get("command"))
            output = payload.get("aggregated_output") or payload.get("stdout") or payload.get("stderr")
            self.events.result(line, command, output, payload.get("exit_code"), at=at)
            if call:
                self.completed.add(call)
        elif kind == "function_call_output" and call in self.commands and call not in self.completed:
            # This string can contain arbitrary tool output. Never derive a
            # successful exit code from a line purporting to be process metadata.
            output = text_parts(payload.get("output"))
            self.events.result(line, self.commands.pop(call), output, at=at)
        elif kind in ("error", "turn_aborted"):
            self.events.add(line, "error", payload.get("message") or kind, at)

    def stream(self, line: int, row: dict) -> None:
        event = row.get("type")
        at = row.get("timestamp")
        if event == "thread.started":
            self.identify(row.get("thread_id"))
        elif event == "turn.started":
            self.complete = False
            self.answer = ""
        elif event == "turn.completed":
            self.complete = True
        elif event in ("turn.failed", "error"):
            self.fail(line, row.get("error") or row.get("message"), at)
        elif event in ("item.started", "item.completed"):
            item = row.get("item")
            if not isinstance(item, dict):
                raise ValueError("invalid_agent_output")
            kind = item.get("type")
            if kind == "command_execution":
                command = command_text(item.get("command"))
                if event == "item.started":
                    self.command(line, item.get("id"), command, at)
                else:
                    command = command or self.commands.get(item.get("id"), "")
                    self.events.result(
                        line, command, item.get("aggregated_output"), item.get("exit_code"),
                        failed=item.get("status") == "failed", at=at,
                    )
            elif event == "item.completed" and kind == "agent_message":
                self.answer = clean(item.get("text"))
                self.events.add(line, "claim", self.answer, at)
            elif event == "item.completed" and kind == "error":
                self.events.add(line, "error", item.get("message"), at)
