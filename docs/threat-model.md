# Agent Blackbox threat model

[Privacy controls / 隐私与数据控制](privacy.md) · [Disclosure policy](../SECURITY.md) · [Architecture](architecture.md)

## Scope and assumptions

The desktop application helps a Windows user recover work and control what a coding agent receives. Its controls address accidental capture, unintended account mixing, unsafe imports, conflicting edits and interrupted writes. This document describes the source design. [Acceptance results](acceptance.md) define the separate scope of actual tests.

**Desktop scope in the 0.1.4 candidate.** Windows is the target for managed agent work. The macOS and Linux desktop previews expose offline features such as protected history, local recovery and brief export. Electron reports all providers blocked without changing stored preferences and rejects agent launches, live handoff, native resume, history reauthorization, proposal integration and provider-permission changes. Only pause and stop remain available as task controls. This gate applies to the desktop. It cannot prevent an independent program from executing an installed CLI.

The design trusts the installed application, OS user, local storage permissions, installed CLI executables and their configuration. Use a dedicated OS account or disposable VM when a repository, tool or dependency might be hostile. An administrator, malware running as the same user or an untrusted CLI can read or alter files accessible to that user. The application does not enforce network destinations or provide an OS security boundary around arbitrary code.

**Default environments.** A tool's default directory comes from the launching environment. An external selector such as `CODEX_HOME` can point to an incorrect location, including a directory another provider previously used before a rename. Account registration and session linking check stored folder identities. A fresh default selection for an unrelated project cannot reliably establish the identity of the logged-in user. Check the provider configuration before allowing a launch. The program does not read login secrets to resolve this ambiguity.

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
5. **Collaboration** authorizes selected providers to handle eligible file copies and the user's request. Attaching past conversation text requires a separate choice. The service uses the reviewed attachment and does not append newer history. Removing a sentence leaves covered files in the copy. The reviewer receives the assembled proposal, excerpts and worker event counts. The same account can supply more than one process. An ordinary connectivity failure can transfer a task to another approved provider. Handoffs, restricted-scope reviewers, guarded Antigravity jobs and partially integrated runs keep their assignment. Quota and access failures require attention.

| CLI | Profile selector | Managed development job | Managed review job |
| --- | --- | --- | --- |
| Codex | `CODEX_HOME` | Noninteractive exec with workspace-write | Read-only sandbox requested |
| Claude Code, disabled by default | `CLAUDE_CONFIG_DIR` | Print mode, user settings, strict MCP config, explicit Read, Glob, Grep, Edit and Write tools | Plan mode with Read, Glob and Grep only |
| Gemini CLI | `GEMINI_CLI_HOME`, parent of `.gemini` | Headless auto-edit mode | Plan mode |
| Antigravity CLI, disabled by default | Default environment only. No log import or native resume | One structured user message, embedded server, sandbox requested, accept-edits mode | Plan mode. Its documented command stream cannot establish the test exit code. |

These are requested CLI modes, subject to the installed tool's behavior. They do not guarantee network isolation or prevent a provider from reading its own settings. The launcher forwards allowlisted operating-system paths, locale, transport and certificate settings and the applicable profile selector. Provider API key environment variables are excluded from this allowlist. A CLI may independently read credentials or configuration available to that Windows account. See [launch implementation](../blackbox/adapters/_launch.py) and [vendor references](agent-support.md).

## Optional Antigravity preflight

Ordinary protection, provider discovery and default startup send no address-check request. The optional [launch policy](../blackbox/connections.py) applies only to explicitly authorized Antigravity worker attempts. It grants no permission to run an agent. Private policies must name a Gemini model explicitly.

### Policy sources

The optional file `Library/antigravity-routing.json` belongs in the local data directory shown in Settings. It is a regular UTF-8 JSON file, at most 1,024 bytes. Version 1 requires exactly the five fields below. Duplicate keys, extra fields, invalid types, linked files, malformed content or a conflict with any corresponding environment variable block an attempt. Do not include credentials. Store this file with the same protections as the rest of the library. A file with this name accidentally placed inside a project is excluded from protection and worker copies.

| File field | Environment equivalent | Purpose |
| --- | --- | --- |
| `version` | None | Integer `1` |
| `model` | `BLACKBOX_AGY_MODEL` | Explicit Gemini model identifier beginning with `gemini-`, up to 96 characters |
| `proxy_port` | `BLACKBOX_AGY_PROXY_PORT` | Integer TCP port for a local HTTP proxy |
| `upstream_port` | `BLACKBOX_AGY_UPSTREAM_PORT` | Different integer TCP port for a local upstream listener |
| `expected_exit` | `BLACKBOX_AGY_EXPECTED_EXIT` | Public unicast IPv4 string used for comparison only. The application never dials this address. |

The service reads the library policy at startup and compares it with the current parsed policy before each Antigravity launch. Adding, changing or removing the effective policy during a run blocks subsequent attempts until a consistent configuration is available. Once a file has been detected at startup, including an invalid one, the library requires a valid file on later launches. Environment variables cannot replace it. To intentionally update a policy, finish or pause active work, quit the entire app, update the trusted source and reopen it.

An environment-only deployment is supported when the library does not require a file. Any port or exit variable requires both a valid proxy port and an expected exit. A model alone triggers no network probe. For a private two-hop route supply all four variables. A fresh environment-only setup can technically omit the model or the upstream listener, leaving the CLI model choice or the first listener unchecked. Once configured with routing, those fields become required in that library. Newly accepted values can change across restarts. The library remembers the presence requirements and the queue can retain required field names. These records store no actual route values or raw probe responses. The plaintext policy file itself does contain the values. Protect the launcher and library against unauthorized changes.

### What the checks establish

Before a guarded launch, the service connects to the specified loopback HTTP proxy, asks for a CONNECT tunnel to `api.ipify.org` on port 443 and validates a TLS response against the expected address. The external service sees the exit IP and request metadata. No project name, task text, account identity or session is included. Invalid input, an unavailable required listener, a failed check or a mismatched address blocks that attempt. There is no direct fallback request in the probe.

When configured, an upstream check only connects to a numeric loopback listener and closes the socket. It cannot establish that the proxy actually uses that listener. After a successful preflight, HTTP, HTTPS and all-proxy environment settings are assigned to the worker process and the no-proxy list is limited to loopback. The check cannot verify future availability, policy changes, traffic outside the CLI's proxy support or the route of subsequent requests. It does not supervise an already launched connection, enforce a packet filter or alter other applications. Other selected agents follow their own launch environments. Use external isolation if a verified route is a hard security requirement.

The CLI receives the prompt over standard input. The result parser later verifies the reported workspace, permission mode and explicitly selected model. A mismatch rejects the result. These checks cannot prevent earlier disclosure to the CLI or retroactively undo its actions.

## Limits of review and file selection

- [Scope rules](../blackbox/jobs_plan.py) restrict proposals by relative path. The default team splits implementation and tests. Ordinary starts may select tests alone, non-test implementation alone or documentation alone. The documentation list covers `.md`, `.markdown`, `.mdx`, `.rst`, `.adoc` and `.txt` outside test paths and excludes common text build and dependency manifests. These checks do not restrict what a worker can read. A test, document or build input can contain code, misleading instructions or secrets. Reassignment and manual takeover cannot expand the authorized proposal.
- The separate review process must account for every changed path and report a successful direct test with a numeric exit code. Changed tests need correlated evidence. Documentation and implementation reviews bind the recognized existing test set to the baseline. Supported receipts include verbose Python unittest or pytest results and individual Node test commands. A CLI's own success message is insufficient. Unsupported evidence keeps the proposal available for inspection with integration blocked. Even a matched receipt relies on the CLI, project runner and tests behaving honestly. It cannot establish semantic correctness or authenticate where every command ran.
- The comparison, confirmation and pre-write backup check all covered file hashes, including unproposed dependencies. A changed baseline blocks the merge. Already applied selections are checked against their approved results, including expected deletions. New unprotected files, excluded tools or dependencies, changes after the last check and changes outside the checkout can still affect behavior. The reviewed combination alone has test evidence. A partial selection can behave differently.

## Account separation and recovery

The registry separates projects using the resolved project location, agent and profile location. Directory identity checks help detect replacement of a bound folder. Workers recheck the selected configuration identity. The app never authenticates account identity from the contents of a credential file. A login change in place, shared credential manager or CLI override can therefore change the effective user without a detectable directory change.

For a linked Codex transcript, refresh and native continuation recheck the file identity, thread UUID, project path and recorded prefix of the append-only log. The library stores a byte count and SHA-256 digest for this check. When creator account or user identifiers are available, the matching records contain project-specific digests of those fields. Loss or change of a known identifier prevents merging further evidence, including after unlinking. Explicit re-selection is required for old libraries without a binding. Logs can lack this metadata and an untrusted writer can forge it. These checks detect accidental changes to an authorized source. They cannot authenticate a vendor login or guarantee the file will remain unchanged after a final check.

The desktop enforces a single instance per data directory. A later launch supplies a transient digest of the allowlisted service environment to the first main process. A missing or different digest triggers a warning after the window is ready. Overlapping warnings are suppressed, with a 30-second cooldown after dismissal. The existing service keeps its original environment. An identical digest cannot detect account changes inside a profile, file contents or changes in another installation with a separate library.

Use separate profiles per account. Avoid sharing one physical project between mutually distrustful users. Two records of one folder can observe the same file edits even when their histories and queues are separate. Cross-provider collaboration intentionally shares context with the authorized participants.

**History ownership.** The live vault checks the original directory and project registration before recovering pending writes. Saved reads compare the last registered snapshot ID and metadata, reject conflicting known checkpoints from other registrations of that checkout and check the project ID when present. An interrupted registry update can leave a valid newer vault commit. A missing indexed vault cannot silently become an empty database. A legacy vault can acquire an ID only with a matching registration checkpoint or no snapshots and no pending recovery.

**Queue ownership.** A queue must match the root path and registration. A legacy queue without an owner must reference only baselines present in the selected vault. Missing registered queues and abandoned work directories with no database block opening. A legacy run without `plan.scope` keeps the full team. Changed scope records, dependency graphs or prior approvals can block dispatch or require another review. Legacy workspaces lacking identity evidence require their original location. Relocation checks the OS user, project, library directories, queue file, attempt directories and profiles before using a new path. A copied library cannot authorize a different account. These checks detect inconsistencies and cannot authenticate coordinated changes by an attacker who controls the registry and files.

**Interrupted restore or merge.** A committed backup and operation journal precede writes. The vault records parent and staged file identities, successful replacements and collisions as the operation progresses. Recovery checks the recorded state and current file before undo. Equal content alone cannot identify the author of a replacement. A lost race to create a file leaves the other writer's file intact. Legacy journals lacking proof of publication can clear only if the original contents remain and staging files are absent. Uncertain cases retain pending recovery and block further writes. Queue recovery checks already approved results without repeating the merge.

**Windows limits.** During a batch, excluded temporary names can hold earlier file contents. The application checks removal under an exclusive handle and never authorizes cleanup from a name alone. Another program can still see intermediate changes or race a path-based replacement after the final comparison. Close competing editors and pause external writers before in-place recovery. A missing proof, conflicting writer, disk fault, unsupported volume operation or unavailable storage can still require manual reconciliation. The process-interruption checks use disposable local Windows volumes. Physical power failure, device loss, all file systems and hostile same-user processes are outside those guarantees. POSIX publication has a separate implementation.

## Process ownership

On Windows the scheduler uses Job Objects for process ownership. Separate copies and Windows process lifetime controls prevent ordinary collisions and help stop unfinished tasks. They do not stop a malicious command from using other access available to that process. New working directories request private permissions and the controller grants its own Windows user access to its new attempt folder. Existing project directories are outside this permission change.

The [POSIX helper](../blackbox/jobs_process.py) in the source uses an isolated Python interpreter and a dedicated controller pipe on Linux and macOS. It starts a new worker session and checks exit without first releasing the leader's process ID. When the controller disappears or the worker exits, it attempts to stop its own group and reap the child. It does not identify targets by a saved PID or process name. Linux additionally requests child subreaping. If the helper is killed or a descendant leaves the group, processes may survive. This mechanism neither restricts file and network access nor establishes desktop support on these systems.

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
- Check [scope restrictions](../tests/test_task_scopes.py), [baseline changes](../tests/test_review_drift.py) and [moved workspaces](../tests/test_relocated_jobs.py) in isolation. These are synthetic checks and cannot substitute for provider-backed acceptance on the exact candidate.
- Run release checks on the actual staged content and history before publication. Review packaged artifacts separately. Escalate suspected exposure through the [security policy](../SECURITY.md).
