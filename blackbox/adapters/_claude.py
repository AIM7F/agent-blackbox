"""Claude Code transcript messages and print-mode stream-json records."""

from ._events import clean, command_text, text_parts
from ._reader import Reader


class ClaudeReader(Reader):
    def _message(self, line: int, row: dict) -> None:
        message = row.get("message")
        if not isinstance(message, dict):
            return
        role, at = row["type"], row.get("timestamp")
        if message.get("role", role) != role:
            raise ValueError("invalid_session_record")
        content = message.get("content")
        text = text_parts(content)
        if row.get("isApiErrorMessage"):
            self.events.add(line, "error", text, at)
        elif role == "assistant":
            self.events.add(line, "claim", text, at)
        elif not (row.get("isMeta") or row.get("isCompactSummary")) and not text.lstrip().startswith((
            "<local-command-", "<command-name>", "<system-reminder>", "<task-notification>",
        )):
            self.events.add(line, "request", text, at)
        if not isinstance(content, list):
            return
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and block.get("name") in ("Bash", "PowerShell"):
                args = block.get("input")
                if isinstance(args, dict):
                    self.command(line, block.get("id"), command_text(args.get("command")), at)
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in self.commands:
                command = self.commands.pop(block["tool_use_id"])
                output = text_parts(block.get("content"))
                self.events.result(line, command, output, failed=bool(block.get("is_error")), at=at)

    def read(self, line: int, row: dict) -> None:
        if row.get("type") not in ("user", "assistant"):
            return
        self.match_root(row.get("cwd"))
        self.identify(row.get("sessionId"))
        if not row.get("isSidechain"):
            self._message(line, row)

    def stream(self, line: int, row: dict) -> None:
        if row.get("session_id"):
            self.identify(row["session_id"])
        if row.get("type") in ("user", "assistant") and not row.get("parent_tool_use_id"):
            self._message(line, row)
        elif row.get("type") == "result":
            self.complete = True
            if row.get("is_error") or row.get("subtype") != "success":
                self.fail(line, row.get("result") or row.get("subtype"))
            else:
                self.answer = clean(row.get("result"))
                if not self.events.items or self.events.items[-1]["text"] != self.answer:
                    self.events.add(line, "claim", self.answer)
