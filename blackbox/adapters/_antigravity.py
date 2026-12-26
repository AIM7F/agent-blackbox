"""One authorized Antigravity CLI stream. Never read native conversation files."""

from ._reader import Reader


class AntigravityReader(Reader):
    requested_model: str | None = None

    def stream(self, line: int, row: dict) -> None:
        event = row.get("event")
        if self.complete or event not in ("init", "step_update", "result"):
            raise ValueError("invalid_agent_output")
        data = row.get(event)
        if not isinstance(data, dict):
            raise ValueError("invalid_agent_output")
        if event == "init":
            if self.session_id or data.get("permission_mode") not in (None, "request-review", "strict"):
                raise ValueError("invalid_agent_output")
            if self.root is not None:
                self.match_root(data.get("cwd"))
                if data.get("permission_mode") not in ("request-review", "strict"):
                    raise ValueError("invalid_agent_output")
            if self.requested_model is not None and data.get("model") != self.requested_model:
                raise ValueError("invalid_agent_output")
            self.identify(row.get("conversation_id"))
            return
        if event == "result" and data.get("status") != "SUCCESS":
            # A startup failure can precede init and carry an empty ID.
            self.fail(line, data.get("error") or "agent_failed")
            self.complete = True
            return
        if not self.session_id:
            raise ValueError("invalid_agent_output")
        self.identify(data.get("conversation_id"))
        if event == "result":
            turns = data.get("num_turns", 1)
            response = data.get("response")
            if (type(turns) is not int or turns != 1 or data.get("error")
                    or not isinstance(response, str) or not response.strip()):
                raise ValueError("invalid_agent_output")
            self.answer = response
            self.events.add(line, "claim", response)
            self.complete = True
            return

        # Deltas can include reasoning, file contents and subagent URIs. Only
        # a completed top-level CLI command can contribute a tool observation.
        if (data.get("state") != "DONE" or data.get("step_type") != "tool"
                or data.get("tool_name") != "run_command" or data.get("subagent_info")):
            return
        tool = data.get("tool_info")
        if not isinstance(tool, dict) or tool.get("name") != "run_command":
            return
        params = tool.get("parameters")
        command = params.get("CommandLine") if isinstance(params, dict) else None
        if not isinstance(command, str) or not command.strip():
            return
        output = tool.get("output")
        # Google's documented tool_info does not contain a numeric exit code.
        # Neither the response text nor SUCCESS on the turn establishes one.
        self.events.result(
            line, command, output if isinstance(output, str) else "", failed=bool(tool.get("error")),
            classify_test=False,
        )
