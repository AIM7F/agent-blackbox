"""Gemini CLI legacy chat JSON, append-only chat JSONL and headless output."""

from hashlib import sha256
import os

from ._events import command_text, text_parts
from ._reader import MAX_RECORDS, Reader


def _shell_output(value: object) -> str:
    if result := text_parts(value):
        return result
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, dict) and isinstance(item.get("functionResponse"), dict):
            response = item["functionResponse"].get("response")
            if isinstance(response, dict):
                return text_parts(response.get("output") or response.get("error"))
    return ""


class GeminiReader(Reader):
    def __init__(self, *args):
        super().__init__(*args)
        self.messages: dict[str, tuple[int, dict]] = {}
        self.deltas: list[str] = []
        self.delta_line = 0
        self.delta_at = None

    def _check_scope(self, row: dict) -> None:
        """Validate identity independently of how this record changes the chat."""
        if row.get("kind") == "subagent" or row.get("subagentMetadata"):
            raise ValueError("unverified_session_project")
        if "sessionId" in row:
            self.identify(row["sessionId"])
        if "projectHash" in row:
            candidates = {str(self.root)}
            if os.name == "nt":
                candidates.add(str(self.root)[0].swapcase() + str(self.root)[1:])
            hashes = {sha256(name.encode("utf-8")).hexdigest() for name in candidates}
            if row["projectHash"] not in hashes:
                raise ValueError("session_project_mismatch")
            self.verified = True
        for folder in row.get("directories", []):
            self.match_root(folder, within=True)

    def _metadata(self, line: int, row: dict) -> None:
        self._check_scope(row)
        if "messages" in row:
            if not isinstance(row["messages"], list) or len(row["messages"]) > MAX_RECORDS:
                raise ValueError("invalid_session_record")
            self.messages.clear()
            for index, message in enumerate(row["messages"], start=1):
                self._insert(index if line == 1 else line, message)

    def _insert(self, line: int, message: dict) -> None:
        if not isinstance(message, dict) or not isinstance(message.get("id"), str):
            raise ValueError("invalid_session_record")
        self._check_scope(message)
        if not self.verified or not self.session_id:
            raise ValueError("unverified_session_project")
        # Gemini can replay a patch against an older message. Keep the fields
        # it can affect, dropping private thoughts, large read-file results,
        # and unrelated tool metadata as soon as each JSONL line is decoded.
        public = {key: message[key] for key in ("type", "timestamp", "content", "displayContent")
                  if key in message}
        public["toolCalls"] = [
            {key: tool[key] for key in ("name", "id", "args", "status", "result", "timestamp") if key in tool}
            for tool in message.get("toolCalls", [])
            if isinstance(tool, dict) and tool.get("name") == "run_shell_command"
        ]
        self.messages[message["id"]] = (line, public)

    def _patch(self, line: int, patch: dict) -> None:
        if not isinstance(patch.get("updates", []), list):
            raise ValueError("invalid_session_record")
        for change in (patch, *patch.get("updates", [])):
            if not isinstance(change, dict):
                raise ValueError("invalid_session_record")
            self._check_scope(change)
            current = self.messages.get(change.get("id"))
            if current:
                message = current[1]
                if "content" in change:
                    message["content"] = change["content"]
                    message.pop("displayContent", None)
                results = {item["id"]: item["result"] for item in change.get("toolCalls", [])
                           if isinstance(item, dict) and "id" in item and "result" in item}
                for tool in message.get("toolCalls", []):
                    if isinstance(tool, dict) and tool.get("id") in results:
                        tool["result"] = results[tool["id"]]
                self.messages[change["id"]] = (line, message)
        for key in patch.get("removeIds", []):
            self.messages.pop(key, None)
        for key in patch.get("orderIds", []):
            if key in self.messages:
                self.messages[key] = self.messages.pop(key)

    def read(self, line: int, row: dict) -> None:
        controls = row.keys() & {"$set", "$patch", "$rewindTo"}
        if controls:
            if len(controls) != 1 or "messages" in row or ("id" in row and "type" in row):
                raise ValueError("invalid_session_record")
            self._check_scope(row)
        if "$set" in row:
            metadata = row["$set"]
            if not isinstance(metadata, dict):
                raise ValueError("invalid_session_record")
            self._metadata(line, metadata)
        elif "$rewindTo" in row:
            # Gemini rewinds to *before* the target; a missing target clears history.
            while self.messages:
                key, _ = self.messages.popitem()
                if key == row["$rewindTo"]:
                    break
        elif "$patch" in row:
            if not isinstance(row["$patch"], dict):
                raise ValueError("invalid_session_record")
            self._patch(line, row["$patch"])
        elif "id" in row and "messages" not in row:
            # A JSONL message may carry the same scope fields as the header.
            self._insert(line, row)
        else:
            self._metadata(line, row)

    def finish(self) -> None:
        for line, row in self.messages.values():
            at = row.get("timestamp")
            kind = {"user": "request", "gemini": "claim", "error": "error"}.get(row.get("type"))
            if kind:
                self.events.add(line, kind, text_parts(row.get("displayContent") or row.get("content")), at)
            if kind != "claim":
                continue
            for tool in row.get("toolCalls", []):
                if not isinstance(tool, dict) or tool.get("name") != "run_shell_command":
                    continue
                args = tool.get("args")
                if not isinstance(args, dict):
                    continue
                command = command_text(args.get("command"))
                self.events.add(line, "command", command, tool.get("timestamp") or at)
                if tool.get("result") is not None:
                    self.events.result(line, command, _shell_output(tool["result"]),
                                       failed=tool.get("status") == "error", at=at)

    def _flush(self) -> None:
        if self.deltas:
            self.answer = "".join(self.deltas)
            self.events.add(self.delta_line, "claim", self.answer, self.delta_at)
            self.deltas.clear()

    def stream(self, line: int, row: dict) -> None:
        event, at = row.get("type"), row.get("timestamp")
        if event == "message" and row.get("role") == "assistant":
            text = text_parts(row.get("content"))
            if self.deltas and not row.get("delta"):
                if text.startswith("".join(self.deltas)):
                    self.deltas.clear()
                else:
                    self._flush()
            if not self.deltas:
                self.delta_line, self.delta_at = line, at
            self.deltas.append(text)
            return
        self._flush()
        if event == "init":
            self.identify(row.get("session_id"))
        elif event == "message" and row.get("role") == "user":
            self.events.add(line, "request", text_parts(row.get("content")), at)
        elif event == "tool_use" and row.get("tool_name") == "run_shell_command":
            args = row.get("parameters")
            if isinstance(args, dict):
                self.command(line, row.get("tool_id"), command_text(args.get("command")), at)
        elif event == "tool_result" and row.get("tool_id") in self.commands:
            command = self.commands.pop(row["tool_id"])
            self.events.result(line, command, row.get("output"), failed=row.get("status") == "error", at=at)
        elif event == "error" and row.get("severity") != "warning":
            self.fail(line, row.get("message"), at)
        elif event == "result":
            self.complete = True
            if row.get("status") != "success":
                self.fail(line, row.get("error"), at)
