# Agent Blackbox architecture

[简体中文](architecture.zh-CN.md) · [User guide](guide.md) · [Acceptance](acceptance.md)

The Windows app bundles an Electron desktop shell, a React and TypeScript renderer and a Python service. Version history, event capture, diffs, restore and packet generation run locally. Invoking a coding agent can use its provider's network and account quota.

## Process boundaries

```text
React views and ui/src/api.ts
    → window.blackbox.invoke
    → desktop/preload.cjs → desktop/main.cjs
    → desktop/bridge.cjs ⇄ private UTF-8 pipes ⇄ blackbox/__main__.py
                                                → Service.request
                                                  ├ Projects → observer, registry, live vault
                                                  ├ RescueVault → saved history and new copies
                                                  ├ adapters → authorized log or native console
                                                  ├ continuity → data-only packet and brief
                                                  └ Scheduler → working copies and CLI workers
```

- **Renderer.** The UI polls state and active runs. The service owns progress when the window is hidden. The renderer has context isolation, sandboxing, no Node integration and a content security policy denying network connections. Text previews render as text. These restrictions cover the app window only.
- **Electron main.** The single-instance shell checks the sender, top-level frame, entry URL and method. It owns the tray, optional Windows sign-in launch, clipboard and file pickers. Registration consumes a selected folder. A selected log is tracked per project. Export validates content, flushes a temporary sibling and links it to a new destination, failing if that name exists or the filesystem cannot link it.
- **Python service.** The bridge starts one child without a shell or listening socket. It passes selected OS paths, locale, proxy, certificate and profile settings. The service processes requests sequentially. A separate observer thread and per-scope worker pools can still run concurrently. Per-project locks coordinate service calls and background capture.

With the tray enabled, closing the window hides it. Opening the app again brings the existing instance forward. The two main processes compare a digest of the allowed launch environment. If it differs or cannot be compared, the running instance warns that it still uses the original environment. To load changed proxy or profile settings, quit from the tray and relaunch. A second launch never replaces an active service's environment.

## Private IPC for app release 0.1.3

The desktop and service ship together. **`state.version` is the application release.** The internal IPC has no independent version negotiation or external compatibility guarantee. Each SQLite schema currently uses `user_version = 1`. The portable [continuity protocol 1.0](protocol.md) has its own explicit format and version.

The renderer calls `window.blackbox.invoke(method, params)` on `blackbox:request`. Main replies with `{ok:true,result}` or `{ok:false,message}`. Preload returns the result or throws. Main handles native actions and forwards permitted service operations. On the private pipe each request occupies one UTF-8 JSON line, including a newline within the 2 MiB request limit. IDs correlate replies. Duplicate fields and nonstandard numeric constants are rejected.

```json
{"id":17,"method":"state","params":{"rescan":false}}
```

A reply contains `id` and either `result` or `error` with `code` and a localized `message`. A malformed request may have a null ID. The bridge rejects outstanding promises on disconnect. Never replay a write just because its response went missing. Recheck the recorded state first.

| Intent | Renderer methods | Service boundary |
| --- | --- | --- |
| Preferences and scope | `state`, `settings`, `choose_folder`, `add_profile`, `protect` | Validate local folders, registrations and profile bindings. |
| Protection | `pause`, `resume`, `archive`, `unarchive`, `capture`, `events`, `edit`, `add_note` | Scope by project ID. Pausing or archiving a busy project requires pausing or stopping its run first. |
| Saved history | `history`, `files`, `rescue_preview`, `rescue_save` | The desktop requests the read-only archive. Creating a copy requires its own preview and confirmation. |
| In-place restore | `diff`, `preview`, `restore` | Match the live folder, previous comparison, selected paths and expected current hashes. |
| Conversation | `choose_session`, `link_session`, `unlink_session`, `resume_session` | Check provider metadata and recheck eligibility before native resume. |
| Transfer | `packet`, `choose_packet`, `import_packet`, `save_packet`, `copy` | Main calls `inspect_file` or `validate_export` where appropriate. Confirmed import records a note. |
| Team | `start`, `handoff`, `runs`, `control`, `proposals`, `proposal_preview`, `integrate` | Authorize profiles and check the review, preview and live files before applying changes. |

The full surface is in [api.ts](../ui/src/api.ts), [main.cjs](../desktop/main.cjs) and [service.py](../blackbox/service.py). `shutdown` belongs to the shell. A `confirmed: true` parameter records UI intent. It cannot authenticate an arbitrary caller with access to the user's processes.

## Local data and observation

Electron passes the `Library` directory under its user data folder to the service. The registry and each queue take an OS file lock. SQLite uses write-ahead logging and full synchronous commits. These are independent databases.

The installed edition uses Electron's user data location. The [standalone ZIP](install.md) uses `UserData` beside `App`. On startup `blackbox/portable.py` validates the layout, local NTFS volume and owner marker before selecting this library. The marker binds the directory to the original Windows user without encrypting file contents. Portable mode disables launch at sign-in.

| Location relative to Library | Owner and contents |
| --- | --- |
| `library.sqlite` | Registry. Preferences, scoped projects, paths, profile bindings, linked session identity, filtered events and the interruption marker. |
| `projects/<id>/history/vault.sqlite3` | Vault. Coverage, snapshot manifests, compressed content blocks keyed by SHA-256 and the undo journal. |
| `projects/<id>/collaboration/queue.sqlite3` | Scheduler. Run plans, dependencies, provider choices, attempts, filtered evidence, review and integration state. |
| `projects/<id>/collaboration/work` and `objects` | Editable copies per attempt and separately stored, digest-checked file proposals. |

A project binds a canonical folder, provider and profile location. The service checks directory identity before accessing the root and registered profiles. Two profiles pointed at the same checkout still observe the same source files. Changing the signed-in user inside a shared profile cannot be detected reliably. Local storage contains readable source and metadata. Protect the Windows user and disk accordingly.

Windows directory notifications trigger a scan after a quiet interval or sustained edits. A periodic sweep covers missed notifications. Polling takes over when notifications are unavailable. The [vault](vault.md) applies path, file type, size, secret and exclusion checks. Git evidence is optional. An unchanged automatic scan can advance the last check time without creating a version. A manual save forces a checkpoint. The registry updates **Last saved** from the latest committed snapshot. Check the file count and skipped items as well. An empty version has no recoverable files.

## Recovery with and without the original folder

**Read saved history.** Timeline reads versions and file lists through `RescueVault`, which checks the library's recorded folder identity without opening the checkout or replaying pending writes. It uses a private temporary copy when SQLite sidecar files require one. A missing or replaced project folder can still have readable history. Unarchiving a project whose folder or profile cannot be verified makes it visible with observation paused. Live comparisons, in-place writes, current queue information and new work require the original verified root.

**Read a saved brief.** An explicit `packet` call with `saved: true` uses project-scoped events and saved snapshot metadata. It never opens the checkout, account folder or team queue. Missing and replaced folders are a normal reason to use this path. Within one read transaction, `RescueVault` checks the directory binding and the registered snapshot ID and metadata. Two registrations may legitimately share a checkout. A conflicting snapshot registered to another scope, or a missing checkpoint, stops the read. A newer capture whose registry update was interrupted can still be read if the index points to a valid older checkpoint in the same history. This detects accidental swaps and does not authenticate a rewritten database.

The renderer checks the saved-only extension, empty runs, recipient and JSON against the object it received. It discards prior context when the source changes and offers local copy and export only. Saving checks both the registered paths and the directory identities above the chosen destination, including renamed project and named account directories. A move across file systems creates a new identity.

**Save a separate copy.** Main picks a local parent folder. The service checks space and verifies the selected snapshot's complete manifest and content. The preview shows the proposed destination, counts, size, skipped items and a sample of paths. A short-lived, single-use confirmation binds the project, version, manifest and destination. Saving rechecks them, writes the covered files and directories to a fresh staging folder, then verifies the tree before publishing it under a new name. It cannot overwrite a project or redirect into a registered profile or the library. A leftover `.incomplete` folder may contain partial data. The new copy needs its own registration for protection.

**Restore in place.** The UI shows the impact of the entire selection, including files hidden by a filter. Restore requires a fresh comparison and explicit confirmation. Integration also checks the proposed hashes. The vault commits a backup and undo record before writing. Success commits a new snapshot and clears the journal. Other applications can see intermediate file states. On interrupted writes the live vault undoes recognized replacements and preserves later user edits. Unresolved recovery blocks further writes to that vault.

## Provider permissions and routing

Detection checks local availability. Sign-in, permission to link one log and permission to launch an agent are separate. Codex, Claude Code and Gemini CLI each have a [log reader](agent-support.md). Linked session events are deduplicated within the project. Claims and observed execution results stay distinct. Native resume rechecks the log, project and profile before opening an independent console. A copied log may supply context without enabling native resume.

Claude Code and Google Antigravity CLI launches default to disabled. Local protection and exporting briefs remain available. Antigravity (`agy`) is a separate choice from Gemini CLI. It supports briefs in either direction and experimental workers with its default profile. It has no historical log reader or native resume path here.

The optional [Antigravity routing policy](../blackbox/connections.py) comes from the local library or launch environment. A project, worker or handoff cannot configure it through IPC. When required, each new Antigravity attempt checks the upstream loopback listener if configured, then queries `api.ipify.org` over HTTPS through the local proxy. A failed check, wrong exit or missing required setting prevents launch. The registry and queue retain which settings are required. The policy file stays local. Only the new worker receives the proxy override. This check cannot establish the full chain or enforce subsequent traffic. It does not change Windows networking, manage the proxy or protect other providers and existing terminals.

## Collaboration and recovery

1. Starting a run authorizes the selected environments to use the brief and covered files. A handoff requires approval of the recipient and draft. An optional Codex partner also receives the brief and copies for tests and review. Each run allows one environment per provider. A launch or continuation checks project activity, folder identity, provider permissions and the selected profiles.
2. The [scheduler](scheduler.md) saves a baseline. Local rules assign implementation and tests to separate copies with two worker slots per scope by default. After both finish, a separate process reviews the combined changes. It prefers Codex when selected. A single authorized provider can supply all three processes.
3. The process runner manages owned Windows worker trees with Job Objects. It bounds time and output, extracts activity and filters evidence. Working copies prevent ordinary edit collisions but cannot contain hostile code. Only run trusted projects.
4. Conflicts, reviewer edits, missing approval or insufficient test evidence block integration. The reviewer must cover all changed paths. The scheduler checks the test command, exit status and evidence of executed tests. Approval covers the full combination. Retest a partially integrated selection.

History, events and team runs are paged. Run pages follow creation order and report where to find active work. The controller checks the full queue when guarding against competing work, disabling providers or removing a profile. An older busy run can still block a new start. Corrupt queue entries are shown as blocked and excluded from dispatch.

| Failure | Recovery boundary |
| --- | --- |
| Missing session or provider | Saved files can still be recovered locally. A brief supplies context when the original root is available. |
| Offline or interrupted worker | At most one automatic retry per cycle. Only a connectivity failure can automatically transfer work to another provider already authorized for the run. Quota and access errors stop that task. Unrelated work can finish. |
| Queue save pending | A worker can exit before its result is committed. The scheduler flags the pending save and retries storage during polling without launching another process. An interruption can lose an in-memory result. Reopening uses the last committed state and retains the working folder. |
| App or service interruption | On reopen the registry reports an unclean exit. Active project observation resumes separately from the queue. Interrupted work waits for explicit continuation. Pending integrations are checked against file content without replaying writes. |
| Service disconnect | Main waits for the failed service to close before attempting a bounded restart. A second failure within a minute suppresses another automatic restart. Explicit quit stops managed work and waits for the service to finish pending writes. |

## Extending the app

Keep provider-specific parsing in `blackbox/adapters`. Test missing evidence and mismatched roots with synthetic logs. For new IPC operations update the typed caller, shell dispatch and service guards together. Exercise rejection, interrupted writes and stale previews before adding a UI control. Treat fixture results and live provider verification separately in acceptance reports.
