# Agent adapters and recovery boundaries

Agent Blackbox treats project files, provider transcripts and live worker events as distinct sources of evidence. You can protect a folder without installing any CLI or choosing a transcript. A detected executable means the file exists. Sign-in, available quota, service access and the active account are unknown until the provider itself reports an outcome.

## Connecting a session

Choose an individual local transcript if you want to include past messages. A file picker can start in the profile's session folder. Discovery checks executable locations and directory names only. It never enumerates conversations, queries account status, opens a keychain, reads login files or inspects browser profiles. A CLI may have its own login, network and service requirements when you explicitly run it.

| Provider | Default local data and association | Native continuation | New worker |
| --- | --- | --- | --- |
| Codex CLI | `~/.codex/sessions/…/rollout-…-<thread-id>.jsonl`. Requires a session metadata record with the selected project as its working directory and a matching thread UUID. | `codex resume` with the specified thread UUID and project | `codex exec --json`. Workspace-write for development, read-only for review. |
| Claude Code | `~/.claude/projects/<project>/<session-id>.jsonl`. Checks the session UUID and working directory on user and assistant messages. | `claude --resume` with the explicit UUID and the default approval mode | Print mode with streaming JSON. Uses user settings, restricted built-in tools and the strict MCP configuration switch. The approved built-in tools for development are Read, Glob, Grep, Edit and Write. Review omits both edit tools. |
| Gemini CLI | `~/.gemini/tmp/<project>/chats/session-…-<short-id>.json[l]`. Checks the UUID and the provider's project hash against the chosen root. Supports legacy JSON and append-only JSONL with metadata updates, message patches and rewind records. | `gemini --resume` with the explicit UUID and the default approval mode | Headless streaming JSON. Auto-edit for development, plan mode for review. |
| Google Antigravity CLI | Default environment only. No conversation-file import. | No native resume through this adapter. A brief can start new work. | `agy` with one JSON input turn, streaming JSON output, accept-edits for development, plan mode for review. |

A copied log with matching project metadata can contribute to a recovery brief. Only a file in the selected profile's expected native session tree, with a matching provider filename and ID, qualifies for a native resume attempt. Blackbox rejects ambiguous project or session associations, unsupported session IDs, profile-tree conflicts, links and malformed interior records. Content from another worktree, multiple workspace roots or an older CLI may need a fresh brief. On abruptly interrupted JSONL, a final incomplete record is omitted and the result is marked partial. The vendor may still reject an expired, moved or otherwise unavailable session.

### Codex session continuity

On first link, Blackbox records the length and digest of the selected Codex log. Refresh and native resume recheck the file identity, thread, project and previously captured bytes. Appending more records is supported, including completing a partial last line. Replacing the file, truncating it or editing a captured prefix can stop the link even if the filename and thread ID still match. Saved events remain available. For a legacy library with no recorded digest, select and confirm the original log again.

When a log supplies creator account or user IDs, the library retains project-specific digests for comparison. A change or loss of a known identifier blocks ingestion. Unlinking keeps that protection along with the recorded history. Use a separate registered profile for a different account. A log without identity metadata cannot establish who signed in. This check applies to log continuity and cannot verify the current vendor login.

## Antigravity CLI

Fresh libraries disable both Antigravity and Claude Code launches. File protection needs neither tool. To allow Antigravity jobs, use **Settings → Coding agents** and choose Antigravity for the intended project. The adapter looks for `agy.exe` on the Windows PATH. An installed Antigravity IDE alone does not provide this entry point. Detection does not invoke the CLI, inspect account data or sign in. The settings location `~/.gemini/antigravity-cli` identifies one default environment. A Gemini CLI profile selector cannot switch this environment.

The worker requests an embedded server with `--no-server` (CLI 1.6.0 or later), disables slash-command expansion, requests the terminal sandbox and pins the execution mode. Session-only settings request tool review and disable the optional AI-credit fallback. A private routing file requires an explicit Gemini model. An ordinary launch without a specified model uses the CLI's selection. The OS may lack the terminal sandbox. Permissions already configured in the provider can also affect tool execution.

One structured user message travels over standard input. The parser requires a single conversation and a successful terminal result. The final text is an agent claim. Only completed top-level command steps supply command observations. The documented stream omits numeric command exit status and the provider can deny a tool while returning success for the turn. An Antigravity reply alone cannot supply verified test completion. Use a reviewer with observable test exit codes when integration requires them.

### Launch environment and routing

For the same desktop data directory, launching a second time brings up the existing instance. It keeps the first instance's environment and active tasks. A difference in the inherited settings, or an unavailable comparison, triggers a warning. To apply changed settings, finish or pause work, **Quit** from the tray and reopen the app. Closing a window can leave the service running.

Ordinary protection needs no routing setup. If Antigravity must use a private route, keep `antigravity-routing.json` in the local `Library` folder shown in Settings. Version 1 requires a loopback proxy port, a different upstream listener port, an expected public IPv4 address and an explicit Gemini model. A launcher can supply process environment variables instead on a library that does not require a file. For private use, specify the Gemini model and both ports in that environment too. See the [field list and precedence](threat-model.md#optional-antigravity-preflight).

The preflight checks one connection through the designated proxy before each authorized attempt. A failure blocks that launch. It cannot certify the route of later traffic. The result parser checks the reported working directory, permission mode and any requested model **after** the job receives its instructions. A mismatch invalidates the result. That check cannot prevent the CLI from receiving the instructions.

## Evidence and privacy

- The selected transcript supplies messages and observable shell evidence. Requests are kept distinct from an assistant's claims. Structured process exit codes and captured output supply evidence of a command. Text such as “tests passed” cannot establish a successful run by itself. Unknown exit codes stay unknown. Portability and resume availability remain separate properties.
- Each event carries a short provider and row reference, for example `codex:12`. The suffix is a physical JSONL line or, for a legacy Gemini JSON document, a one-based message index. A Gemini message modified by a patch points to the patch line. These short references avoid disclosing the transcript path. They require the original source for full context.
- Private reasoning, binary content, encrypted fields, raw model payloads and results of arbitrary file-reading tools are excluded. Public text, errors and captured command output are filtered locally. Keep proprietary or unusually formatted secrets out of prompts and review material before transferring it. No pattern-based filter can identify every possible secret.
- A single log is bounded to 64 MiB, 100,000 JSONL records and 8 MiB per JSONL record. A coarse parser limit rejects individual JSON records with more than 500,000 commas and opening brackets or braces, including those in strings. An event is clipped to 16,384 characters. Long histories keep the first user request and recent evidence within 4,000 events and a two-million-character text budget. A partial flag marks clipped content. Keep the original file for longer investigations.
- Prompt text travels over standard input. New workers receive a limited environment containing operating-system paths, locale, proxy and certificate settings, and the selected provider profile. Raw provider API keys, session markers and shell startup options are excluded. Account configurations are never copied. On Windows, the launcher accepts native executables or the known Node package entrypoint directly. It avoids running batch wrappers through a shell.
- Separate profile folders control the provider configuration location. Codex uses `CODEX_HOME`, Claude Code uses `CLAUDE_CONFIG_DIR`. Gemini uses `GEMINI_CLI_HOME`, the **parent** that contains `.gemini`. Select a dedicated, already configured local profile for each account. Some provider installations use shared operating-system credential storage. A folder alone cannot prove which account is signed in or isolate system credentials. For stricter boundaries use separate operating-system users.
- CLI permission modes apply to the provider's own tools. They provide no process-level guarantee against all network access, configured extensions, administrator policies or arbitrary code from another subprocess. Use trusted repositories and trusted profile configuration. Blackbox does not change the machine's network, proxy, system firewall or vendor sign-in state.

## Desktop and IDE clients

The desktop Codex app and OpenAI CLI have separate interaction surfaces. Only a compatible, explicitly selected local rollout can be parsed. The Claude Code CLI and its editor integration can share history, and the desktop app can resume some CLI work. That does not make every desktop conversation accessible as a CLI transcript. Gemini CLI sessions and Gemini consumer chats use different interfaces. Browser-only, cloud-only, encrypted and unsupported desktop records are unavailable here. A project snapshot and recovery brief remain usable without those records.

## Implementation references

Reviewed on 2026-12-26. Vendor formats can evolve. Version-specific parser tests use artificial records. See the release acceptance report for actual agent executions.

- Codex [CLI options](https://developers.openai.com/codex/cli/reference/), [non-interactive mode](https://developers.openai.com/codex/noninteractive/), [configuration and local state](https://developers.openai.com/codex/config-advanced/), [desktop app](https://developers.openai.com/codex/app/), [native rollout fixture](https://github.com/openai/codex/blob/main/codex-rs/app-server/tests/common/rollout.rs) and [execution event model](https://github.com/openai/codex/blob/main/codex-rs/exec/src/exec_events.rs).
- Claude Code [CLI reference](https://code.claude.com/docs/en/cli-reference), [session storage and continuation](https://code.claude.com/docs/en/sessions) and [environment variables](https://code.claude.com/docs/en/env-vars).
- Gemini CLI [command reference](https://geminicli.com/docs/cli/cli-reference/), [headless output](https://geminicli.com/docs/cli/headless/), [session management](https://geminicli.com/docs/cli/session-management/), [project hashing and home path](https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/utils/paths.ts), [chat records](https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/services/chatRecordingTypes.ts), [rewind and update semantics](https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/services/chatRecordingService.ts) and [stream definitions](https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/output/types.ts).
- Antigravity CLI [headless input and output](https://antigravity.google/docs/cli/headless/), [CLI flags and settings](https://antigravity.google/docs/cli/reference/) and [terminal sandbox availability](https://antigravity.google/docs/sandbox/?tab=cli).

## 中文使用边界

选好工程就可以开始保护。要补充历史对话，再选择需要关联的那一个会话文件。软件依据工程路径、会话标识或 Gemini 的目录摘要核对归属。只有当前配置下位置和文件名都符合预期的会话，才会提供原生续接依据。复制出来的记录可以用于整理上下文。原始会话已删除、过期或仅保存在云端时，可使用工程快照和交接材料另开会话。

同一种代理的多个账号应分别使用各自已有的配置目录。Gemini 要选择包含 `.gemini` 的上一级目录。软件跳过登录文件和密钥，无法凭配置目录验证实际登录身份。若代理共用操作系统的凭据存储，应当使用不同的操作系统账号实现更严格的隔离。未安装代理、未登录、服务暂不可用时，工程保护仍可在本机运行。

**Codex 会话。** 软件核对所选文件、工程、会话和此前记录的字节摘要。允许继续追加和补全末行。已记录部分被改写、文件被替换或截短时，会暂停自动读取和原生接续。此前识别到的账号或用户标识若改变或消失，也会停止接入。解除关联仍保留历史及账号摘要。旧库缺少核验依据时，请重新选择原日志并确认。日志未提供身份信息时，无法由此确认登录账号。

首次使用时，Claude Code 和 Google Antigravity CLI 的启动权限默认关闭。在 **设置 → 编程代理** 中可单独调整。Antigravity 只支持通过 PATH 中的 `agy.exe` 运行新任务，仅使用当前默认环境，不导入会话日志、不续接原生会话，也不切换账号。它的工具输出没有可核验的命令退出码。需要自动确认测试通过时，请选择能报告退出码的审查工具。

**再次启动。** 同一数据目录只会唤醒原窗口。若环境不同或无法比对，应用会提醒你。已有任务和代理设置仍然沿用原来的环境。需要切换时，请先完成或暂停任务，从托盘彻底退出，再用新入口打开。

**Antigravity 私人线路。** 在设置所示的 `Library` 目录中，可选用 `antigravity-routing.json`。第 1 版要求两个不同的本机端口、预期公网 IPv4 和明确的 Gemini 模型。尚未绑定配置文件的库也能使用进程环境变量，私人使用同样应明确指定模型及两个端口。每次启动前会检查代理出口，失败则不启动本次任务。这无法保证后续连接始终走同一路径。程序在工具收到指令后才核对回报的目录、权限和指定模型，不符时拒绝采用结果。详见[检查范围](threat-model.md#optional-antigravity-preflight)。

记录中的“已完成”属于模型声明。实际文件变化、命令结果和可核验的退出码单独保留。导出前请核对材料，尤其是私有工程内容和特殊格式的敏感信息。
