# Changelog

## 0.1.4 · macOS local cross-build · 2026-12-28

- Build separate Apple silicon and Intel offline previews with an embedded runtime and a bilingual handbook. Native launch, Gatekeeper acceptance and account integrations remain unverified. See [test scope](docs/mac-preview.md).
- Protect macOS library paths and Unicode exclusions, avoid the Git installer prompt during background discovery and route Command-Q through the guarded quit path. Hide unsupported agent actions in offline previews.

## 0.1.4 · Windows x64 local preview · 2026-12-27

- Keep the selected project when a refresh fails. Show uncertain status and partial session capture separately from file history. Drop stale tray counts after hiding a window.
- Review the original folder, source profile and saved version before restoring. Show unique short labels when two visible versions have the same displayed time and reason. Preserve changes outside a selected restore.
- Keep each Windows deletion recoverable until the entire batch commits. Verify the exact temporary file before cleanup. Refuse read-only changes and keep committed merges recorded if cleanup is blocked.
- Keep in-progress deletions out of the committed snapshot’s exclusion statistics. Validate the exact original before omitting it. Retry cleanup after an unrelated policy edit only if the target still passes current checks.
- Check project, library and queue ownership before writing. Reject task integration if the reviewed files have changed. Keep unresolved results for review.
- Exercise a reviewed summary transfer between two clean Windows guests, using distinct projects with the same name. The destination receives one unverified note and keeps its own history.
- Check available space before installer trials. Release only two verified package duplicates from a successful trial after confirming guest disposal. Retain original packages and private evidence.
- Add an offline Linux x64 preview, native smoke tests and synthetic worker supervision checks. Mac builds and live provider use on this version remain unverified. See [release notes](docs/release-notes-0.1.4.md) and [measurements](docs/performance.md).

## 0.1.3 · Windows x64 local preview · 2026-12-27

- Recover a local text or JSON brief after the original folder moves or is replaced. The brief labels current files and team progress as unknown. Starting an agent still requires a verified working folder.
- Bind saved reads to the registered snapshot as well as the directory identity. Refuse an archive swapped between two registrations of one checkout. Detect export destinations inside renamed project and named profile folders.
- Drop stale drafts on a source change and reject inconsistent saved-only responses. Preserve ordinary selection and backup requirements for writes.
- Use a read-only Windows ACL query for a scheduler regression test. Retain the earlier timeout, diagnostic and failed trial. The product's access controls are unchanged.
- Record two independent 360-test offline installation runs, a test library upgrade from 0.1.2 using packaged services and isolated desktop recovery. Strengthen evidence checks for delivery, guest test inputs and the first-use exercise. [Results and limits](docs/release-notes-0.1.3.md).

## 0.1.2 · Windows x64 local preview · 2026-12-27

### Privacy and recovery

- Keep ordinary source using environment variable references and common call-site punctuation. Recheck cached exclusions and inclusions on the first save under the new policy.
- Withhold additional named configuration values, expression fallbacks, query parameters and assignments with full-width punctuation. Preserve verified ordinary text during a second handoff. Older libraries and exports remain intact and may require review.
- Let users reselect a project, account directory or session log after an operation has consumed the one-time picker grant. Preserve other entries and require a fresh confirmation.

### Collaboration

- Pause and recover a queue left without a runnable task after manual takeover fails. Retain completed work and avoid reusing partially populated task folders.
- Invalidate previews when protection changes. Keep task evidence visible on paused projects and disallow integration until protection is active. Archived projects cannot be restored in place.
- Check the actual Gemini configuration directory, permitting projects next to it under a shared home directory. Synthetic profiles cover the boundary.

[Release notes and known limits](docs/release-notes-0.1.2.md) · [Regression evidence](docs/acceptance-results/windows-consent-boundaries.json)

## 0.1.1 · Intermediate Windows build · 2026-12-27

- Preserve the ordinary goal on a second handoff after masking credentials.
- Defer opted-in timeline polling while a save holds the project lock. Retain the selected version during background updates.
- Show requirement ownership, missing evidence and canceled tool setup separately from a verified review.
- Recorded 340 offline guest tests. Follow-up checks uncovered [profile, consent and privacy issues](docs/acceptance-results/windows-patch-boundaries-incomplete.json). Long recording trials were interrupted. See the [performance record](docs/performance.md).

## 0.1.0 · Local Windows x64 candidate · 2026-12-26

This is the first local review build. Public repository name, licensing, release scope and binary redistribution remain under review. There is no hosted download, automatic updater or signed installer.

A saved task with a missing brief and retained history or handoff references stays on hold. It cannot republish those instructions by approving an empty field. Normal new collaborations can omit history.

### Project protection

- Recheck recently written bytes on the next scan even when a timestamp and size repeat. Retain cached reads for settled files and a later staggered check for older preserved timestamps.

- Start file protection with a folder choice and a single confirmation. Pause it, quit from the tray or return to a project after restarting the application.
- Keep eligible text files in per-project version history with local SQLite storage. View changed paths, compare versions, restore selected changes with a safety backup or rescue a version to a new folder when its original directory is unavailable.
- Record optional project notes, Git evidence and authorized session events. Separate agent statements from observed commands, results and file changes.
- Recheck project boundaries when account folders change. Require explicit selection for a named environment that also became the default. Preserve existing archives and paused session links until the user deliberately reopens them.

### Recovery and handoff

- Prepare a local continuity brief in Chinese or English. Inspect the target, edit a copy, export a versioned packet, or explicitly authorize a supported agent to use it.
- Associate coding sessions with their original workspace and profile. Offer a native resume route only when supported and the corresponding record is still available.
- Detect Codex CLI, Claude Code, Gemini CLI and experimental Antigravity CLI independently. Claude and Antigravity launches are initially disabled. Antigravity supports new work in the default environment and does not import old conversations.
- Review full JSON separately from the editable text. Prevent transfer files from being saved into another registered project, profile or the app library. Exclude newly restricted legacy files from rescued copies.
- Keep only unchanged, previously checked items selected after a comparison refresh. Announce each file action to accessibility tools and support keyboard scrolling in long confirmation dialogs.

### Collaboration

- Assign implementation, tests and independent review. Keep contributors in separate copies, preserve attempts on interruption and require review evidence, a change preview, explicit user confirmation and a backup before integration.
- Show the planned roles, let users swap workers or reassign tasks, and preserve the request while configuring agents. A failed queue write must not launch a finished task a second time.
- Share historical summaries only after explicit review. Legacy attachments need fresh authorization before dispatch. Keep unapproved worker copies out of future attempts.
- Match verbose Python test results to changed test modules. A successful CLI exit, a plausible summary or a test count alone cannot certify those changes.

See [release notes](docs/release-notes-0.1.0.md) for the current limits, [evidence](docs/acceptance-results.md) for individual runs and [distribution review](docs/distribution-review.md) for outstanding checks.
