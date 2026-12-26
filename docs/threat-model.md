# Agent Blackbox threat model

[Privacy controls / 隐私与数据控制](privacy.md) · [Disclosure policy](../SECURITY.md) · [Architecture](architecture.md)

## Scope and assumptions

The desktop application helps a Windows user recover work and control what a coding agent receives. Its controls address accidental capture, unintended account mixing, unsafe imports, conflicting edits and interrupted writes. This document describes the source design. [Acceptance results](acceptance.md) define the separate scope of actual tests.

The design trusts the installed application, OS user, local storage permissions, installed CLI executables and their configuration. Use a dedicated OS account or disposable VM when a repository, tool or dependency might be hostile. An administrator, malware running as the same user or an untrusted CLI can read or alter files accessible to that user. The application does not enforce network destinations or provide an OS security boundary around arbitrary code.

## Data and control boundaries

| Boundary | Controls in the application | Residual risk |
| --- | --- | --- |
| Electron window → main process | Local bundled UI, sandboxed renderer, context isolation, Node integration disabled, navigation and permission checks, restricted resource loading and a narrow IPC bridge. Main checks the sender, top-level frame, entry URL, operation and picker selections. | The renderer is trusted to present choices accurately. A compromised installation can initiate allowed calls. Window restrictions do not govern native processes. |
| Main process → Python | Child launched without a shell, private request and response pipes, bounded request size, selected environment settings and no listening service port. | Both processes run with local user access. Operational proxy variables may include credentials. Keep the local runtime and executable search paths trustworthy. |
| Project → library | Local folder selection, directory identity checks, relative-path validation, link and alias checks, size limits, source decoding and exclusion rules. Path and content filters reject recognized credentials. | Original bytes are retained for eligible files. A project can contain confidential code, undisclosed secrets or unrelated nested projects. A new exclusion cannot rewrite previous records. |
| Selected log → history | Read only the chosen file for session import. Check file kind, size, association with the selected root, session ID and applicable native profile location. Record recognized fields after filtering. Recheck identity during refresh. | A copied file can contain fabricated history or content from another account. Metadata validates consistency only. Unsupported and partial logs may omit events. |
| History → exported packet | Versioned field allowlist, bounded strings and lists, filtered text, local-path checks, source references and validation on import. The shell writes a new file and refuses to replace an existing one. | Text and relative names may identify a project. References do not authenticate an author. Clipboard managers, synced folders and recipients can retain copies. An edited Markdown brief and the structured JSON are separate representations. |
| Workspace → CLI | Selected provider and profile, per-attempt directories, prompts on standard input, explicit argument lists, no shell wrapper, bounded process and output handling. | Authorized CLIs have their own account stores, network clients, provider logging, extensions, instructions and service charges. Terminal output and generated files can include sensitive data. |
| Proposal → original project | Work is staged separately. Integration checks evidence, requested paths, hashes, conflicts and confirmation. Restore and integration use a committed backup and recovery journal before writes. | Independent review may still be wrong. Other programs can see intermediate states. Editing concurrently can invalidate previews or require recovery. Partial integration can alter tested behavior. |

The main enforcement points are [desktop/main.cjs](../desktop/main.cjs), [desktop/bridge.cjs](../desktop/bridge.cjs), [service.py](../blackbox/service.py), [projects.py](../blackbox/projects.py), [privacy.py](../blackbox/privacy.py), [vault_paths.py](../blackbox/vault_paths.py), [the log reader](../blackbox/adapters/_reader.py), [continuity.py](../blackbox/continuity.py) and [scheduler.py](../blackbox/scheduler.py).

## What authorizing an agent means

1. **Discovery** checks executable locations. It does not run an agent, test login, enumerate conversations or verify a binary's publisher. Keep the installation directories and PATH under trusted control. Executable locations may change after an update.
2. **Protection** grants local project observation. A tool label on a protected project does not start a model. Reading a selected log requires a separate affirmative action. A disabled provider may still be used as a label, a local transcript format or a handoff destination in a draft.
3. **Launch permissions** govern launches initiated by the desktop service. A fresh library blocks Claude Code and Antigravity CLI by default. Codex and Gemini are eligible for explicit selection. Enabling a provider gives permission to select it for a run or supported native resume. It does not launch a process on its own. Stop active runs before disabling a provider. This control cannot block processes started elsewhere, including commands launched by a different tool. It does not terminate previously opened independent consoles.
4. **Native resume** revalidates the linked log and opens a new interactive CLI in the actual project using the selected session ID. The CLI can access real working files under its own policy. This console is independent of the scheduler. A successful process creation cannot guarantee the provider accepted the session.
5. **Collaboration** authorizes all selected providers to handle that project's eligible working copy, the user's goal and a bounded summary of project history. A handoff supplies the confirmed brief alongside eligible project files. Removing a line from the brief does not remove the corresponding source file. The reviewer receives the assembled proposal, diff excerpts and evidence. An authorized provider may fill several roles. A connectivity error can cause a retry or transfer to another authorized provider. Quota and authorization errors require attention.

| CLI | Profile selector | Managed development job | Managed review job |
| --- | --- | --- | --- |
| Codex | `CODEX_HOME` | Noninteractive exec with workspace-write | Read-only sandbox requested |
| Claude Code, disabled by default | `CLAUDE_CONFIG_DIR` | Print mode, user settings, strict MCP config, explicit Read, Glob, Grep, Edit and Write tools | Plan mode with Read, Glob and Grep only |
| Gemini CLI | `GEMINI_CLI_HOME`, parent of `.gemini` | Headless auto-edit mode | Plan mode |
| Antigravity CLI, disabled by default | Default environment only. No log import or native resume | One structured user message, embedded server, sandbox requested, accept-edits mode | Plan mode. Its documented command stream cannot establish the test exit code. |

These are requested CLI modes, subject to the installed tool's behavior. They do not guarantee network isolation or prevent a provider from reading its own settings. The launcher forwards allowlisted operating-system paths, locale, transport and certificate settings and the applicable profile selector. Provider API key environment variables are excluded from this allowlist. A CLI may independently read credentials or configuration available to that Windows account. See [launch implementation](../blackbox/adapters/_launch.py) and [vendor references](agent-support.md).

## Optional Antigravity preflight

Ordinary protection, provider discovery and default startup send no address-check request. The optional [launch policy](../blackbox/connections.py) runs for a selected Antigravity worker attempt. The desktop service receives the following optional environment inputs.

| Variable | Purpose |
| --- | --- |
| `BLACKBOX_AGY_MODEL` | Optional explicit Gemini model slug. This field alone does not trigger an address check. |
| `BLACKBOX_AGY_PROXY_PORT` | HTTP proxy listening on numeric IPv4 loopback. Required when routing is configured. |
| `BLACKBOX_AGY_EXPECTED_EXIT` | Required global unicast IPv4 address to compare against the probe response. The application does not dial this address. |
| `BLACKBOX_AGY_UPSTREAM_PORT` | Optional, distinct local TCP port. A short connect and close checks listener availability only. |

Supplying any routing variable requires a complete configuration. The service remembers the requirement in this library, so a later launch missing the environment cannot silently turn off the check. The queue can retain required field names. The application does not store these configuration values or the raw probe response in the project or queue. Values are re-evaluated from the current environment. Changing an expected address is therefore a change to the trust policy.

Before a guarded launch, the service connects to the specified loopback HTTP proxy, asks for a CONNECT tunnel to `api.ipify.org` on port 443 and validates a TLS response against the expected address. The external service sees the exit IP and request metadata. No project name, task text, account identity or session is included. Invalid input, an unavailable required listener, a failed check or a mismatched address blocks that attempt. There is no direct fallback request in the probe.

On success, HTTP, HTTPS and all-proxy environment settings are assigned to the worker process and the no-proxy list is limited to loopback. The check cannot verify the proxy's internal upstream hops, future availability, policy changes, traffic outside the CLI's proxy support or the actual route of subsequent requests. It does not supervise an already launched connection, enforce a packet filter or alter other applications. Other selected agents follow their own launch environments. Use external isolation if a verified route is a hard security requirement.

## Account separation and recovery

The registry separates projects using the resolved project location, agent and profile location. Directory identity checks help detect replacement of a bound folder. Workers recheck the selected configuration identity. The app never authenticates account identity from the contents of a credential file. A login change in place, shared credential manager or CLI override can therefore change the effective user without a detectable directory change.

Use separate profiles per account. Avoid sharing one physical project between mutually distrustful users. Two records of one folder can observe the same file edits even when their histories and queues are separate. Cross-provider collaboration intentionally shares context with the authorized participants.

On Windows the scheduler uses Job Objects for process ownership. Separate copies and Windows process lifetime controls prevent ordinary collisions and help stop unfinished tasks. They do not stop a malicious command from using other access available to that process. New working directories request private permissions and the controller grants its own Windows user access to its new attempt folder. Existing project directories are outside this permission change.

## Data at rest

The authoritative path is in **Settings → Privacy & coverage**. The library holds the following material.

| Location under `Library` | Treat as confidential |
| --- | --- |
| `library.sqlite` and sidecars | Project and profile paths, labels, settings, notes, selected log paths, native IDs, events and source positions |
| `projects/<id>/history/` | Version metadata, source bytes, relative paths, file hashes, backups and pending recovery state |
| `projects/<id>/collaboration/queue.sqlite3` and sidecars | Task instructions, selected environments, queue state, truncated and filtered evidence, outputs and activity |
| `projects/<id>/collaboration/work/` and `objects/` | Per-attempt source copies, tool-generated material and stored proposals. Rejected tool files can still remain in a working directory. |

SQLite journals, temporary files and prior snapshots may outlive a visible record. Hashes detect mismatches against remembered bytes. They cannot protect a library if an attacker can change the stored hashes too. There is no application-level encryption, automatic expiry, selective secure erasure or guaranteed removal of copies held by other applications. Keep a separate backup of essential work.

### Portable Windows storage

The [portable bootstrap](../blackbox/portable.py) accepts a local NTFS layout with an exact package marker. It creates private directories using [Python 3.13 Windows permission handling](https://docs.python.org/3.13/library/os.html#os.mkdir) and checks ownership and the discretionary access list before using existing data. The check reads a [Windows security descriptor](https://learn.microsoft.com/en-us/windows/win32/api/aclapi/nf-aclapi-getnamedsecurityinfow). Protected directories must grant the current owner effective and inheritable access without granting other users access. Local administrators and SYSTEM retain access. The marker contains a digest tied to the current user's Windows SID. This digest detects accidental account mismatch and offers no encryption or authentication against an attacker.

The check covers `UserData`, its owner marker and the top-level `Library`, `Browser`, `Scratch`, `Logs` and `CrashDumps` folders. It rejects unexpected grants, redirected or offline entries at those boundaries. It does not recursively audit every descendant or rewrite any existing ACL. Child processes may inherit the portable temporary location. Keep the entire extraction tree on a trusted private volume. A copied folder can lose its original permissions. Clipboard contents, exports, provider stores and OS-level records can remain outside portable storage.

## Checks for maintainers

- Use temporary projects and synthetic markers for tests. Check the original files, event storage, exports and workspaces separately. Ensure redaction remains stable after quotation and repeated validation.
- Reject mismatched session or project metadata, linked files, changed profile directories and unauthorized launches. Verify disabled-provider behavior without executing that provider.
- Review [privacy tests](../tests/test_privacy.py), [adapter tests](../tests/test_adapters.py), [continuity tests](../tests/test_continuity.py), [vault tests](../tests/test_vault.py) and [scheduler tests](../tests/test_scheduler.py). Keep synthetic evidence separate from provider and installation tests.
- Run release checks on the actual staged content and history before publication. Review packaged artifacts separately. Escalate suspected exposure through the [security policy](../SECURITY.md).
