# File history and recovery

[简体中文](vault.zh-CN.md)

Choose a local project folder and start protection. The first successful save captures eligible source files, including uncommitted work. The project timeline compares a chosen snapshot with the files currently on disk. Use a manual save before an especially risky edit or while another tool is rewriting timestamps.

## Which files are protected?

The vault preserves exact source bytes, including line endings and a byte-order mark. It supports UTF-8 and UTF-16/UTF-32 with a byte-order mark. It records the eligible directory structure including empty folders. A file restore creates the parent folders needed for selected files. It leaves unrelated and empty directories alone.

| Boundary | Behavior |
| --- | --- |
| 4 MiB per file | Larger files are skipped. |
| 256 MiB of source and 50,000 visited entries per scan | Exceeding a project limit aborts the capture. The preceding snapshot remains valid. |
| Dependency, build and private directories | Common caches, `node_modules`, `.git`, provider settings, credential stores and similar folders are excluded before reading their contents. |
| Credential detections | Known sensitive paths are excluded. A text file with a recognized embedded secret is skipped in full to avoid restoring modified or incomplete bytes. |
| Agent transcripts inside a project | Known session paths and provider folders such as `.gemini` and `.antigravity` are skipped before opening. Recognizable Codex, Claude Code, Gemini and Antigravity message records are excluded from snapshots and collaboration even when copied or renamed. Ordinary JSON and JSONL remain eligible. |
| Portable application history | A UserData folder with the portable edition's owner marker is excluded in full, including browser caches, logs, scratch files and history. Selecting one of its subfolders directly is also blocked. Unmarked source folders called UserData remain eligible. |
| Binary files, archives, unknown text encodings and log files | These files fall outside source history. Explicitly linked agent records use a separate permission and parser. |
| Links | Symlinks, Windows junctions and other reparse points, multi-link files and devices are excluded. |
| Restore previews | Each side shows up to 131,072 characters. The preview flags clipping. The vault verifies and restores the full eligible bytes. |

The rules live in [vault_paths.py](../blackbox/vault_paths.py) and [privacy.py](../blackbox/privacy.py). A skipped folder counts as one skipped entry. Pattern matching can miss unconventional secrets. Keep private data outside the protected folder or exclude it explicitly. The vault uses local SQLite and compression. Anyone who can read the data directory may be able to read its contents. Use your operating system's account and disk protections.

### Additional exclusions

Place a UTF-8 file named `.blackboxignore` at the project root. One pattern per line is sufficient.

A nested `.blackboxignore` excludes its entire subtree from the enclosing project. Newly excluded paths are omitted from new change lists. Older records, briefs and task copies can still contain previously captured data. Review them separately before sharing.

Within a library, separate projects cannot be ancestors or descendants of one another. This includes archived projects. Separate authorized accounts may use the same root. In a legacy nested layout, the outer project retains historical browsing and copy-out. Save a copy to a separate folder and remove any private content before registering it. Libraries cannot see each other's registered roots.

```text
# Local working files
private/
*.scratch
/generated
src/experimental/*
```

A name without a slash matches that name at any depth. A leading slash or a path with slashes is relative to the root. Matching ignores case. The `*` wildcard can span slashes in a path pattern. A matching directory excludes its entire subtree. `#` begins a comment line. Negation is unsupported. Invalid or unreadable rules stop the scan rather than risk collecting private files. The file is limited to 64 KiB and 256 rules. Git ignore files control Git, independently of these exclusions.

New exclusions affect future captures and in-place writes. Earlier snapshots are retained locally. If a path fell outside the chosen snapshot's coverage, a later comparison treats its earlier contents as unknown and omits automatic deletion. Transcript detection is heuristic. Exclude custom logs and unusual formats explicitly. An authorized session goes through a separate reader, which can extract selected events without admitting the raw log to source history.

## Review and recovery

1. With the original folder available, select a snapshot in Timeline and choose **Compare & restore**. Review additions, overwrites and removals in the direction from today's files to the chosen snapshot.
2. Select only the paths you want to restore. Review the impact and confirm.
3. To undo a change, compare against **Pre-restore backup** (`before-restore`) or **Pre-integration backup** (`before-merge`). These snapshots have the same coverage limits as other saves.

The application verifies current hashes again before applying a change. If another editor has saved a different version, refresh the comparison. Keep other writers idle during restore. Multiple files can briefly be in different states while an operation is in progress. If names differ only in case or Unicode spelling, or a file conflicts with a folder, the comparison stops. Resolve the names first or save a separate copy.

If the app stops during a confirmed write, reopening the original project for protection replays the committed undo record. Files still equal to the planned replacement return to the backed-up version. Files already equal to their backup need no action. A different edit, a link, or a changed exclusion policy can leave the operation pending. Blackbox preserves the backup and blocks further writes to that vault. Pause other writers. Preserve any later edits, the library and a separate copy of the safety version. Check free space and permissions. Once pending team results have been saved, quit from the tray and reopen the application. Resuming protection alone may reuse a cached vault. Changes from another writer can still prevent rollback. Avoid repeating in-place restores.

File history covers source content. Native sessions, unsaved editor buffers, owner information, ACLs, alternate data streams and discarded build products require separate recovery. Keep independent backups for disk loss or corruption.

### If the original folder was moved, lost or replaced

Keep the local Blackbox library intact. You can read the saved file list and recover a version offline even if a different project now occupies the original path. Comparing against current files and restoring in place require the original folder.

The saved-file browser reads verified text from the archive without opening the original folder or replaying an unfinished undo journal. It shows the saved side alone. Comparing against live files requires the original folder.

1. Select the project and snapshot in **Timeline**. A version with zero saved files cannot be copied. Use **Browse all files** to check the list. Expand **What was skipped?** if present. Skipped items require another backup.
2. Choose **Save a new project copy**. Select a local parent folder outside protected projects, agent profiles and the library. Blackbox generates a fresh `Recovered-…` subfolder. It leaves the original project and existing folders untouched.
3. Review the destination, counts and size. The preview lists up to 40 paths. **Create copy** includes safe directories and files eligible under the current built-in privacy rules. If a legacy file is now recognized as sensitive or as a transfer packet, the preview and receipt include a separate count of additional exclusions. A version with no eligible files or any corrupt content block cannot be copied. The stored version remains intact. A later change to `.blackboxignore` cannot remove files already saved in that version. The confirmation is single-use and expires after ten minutes.
4. Wait for **Project copy saved**. To continue protecting the new folder, add it in **Overview**.

Blackbox verifies each file's hash before publishing the copy. An unsafe path, a link, a changed destination or a failed integrity check can stop recovery. A folder ending in `.incomplete` may contain partial work. Keep it separate and retry with a fresh preview.

### Low disk space

The application warns when the library drive drops below 1 GiB free. New captures and confirmed writes aim to leave 512 MiB free on each volume they modify, plus a 4 MiB margin and the estimated cost of the operation. A capture checks the library volume. A restore or merge also checks the project volume before touching files. Estimates account for SQLite journaling and staging a file before replacement. No placeholder file is created. A competing application can still consume space between checks.

If saving pauses, check free space on the library, project and destination drives. A nonempty SQLite write-ahead log (WAL) can require a temporary private copy of the database and log on the library drive, even to browse saved history. Keep the library and its companion files together. Free space and retry. Blackbox can attempt to undo an interrupted write below the reserve, but an exhausted disk can still prevent recovery. No history is automatically discarded.

## Implementation and limits

Each project registration has a separate file history in `vault.sqlite3`, bound to the canonical folder and file-system identity. The project index and authorized session events for all profiles share one local `library.sqlite`. Keep the whole library private. Multiple profiles deliberately protecting the same checkout observe the same working files. A shared directory lock within the application prevents one profile from recording a partial restore by another.

- The Windows observer combines directory-change notifications with safety sweeps. A stable metadata signature normally avoids content reads. When a file's modification time was within two whole seconds of the last byte check, the next scan reads the bytes again. This helps catch rapid same-length rewrites, even after a pause. When the same metadata maps to different contents, the file continues to be read on each scan until a stable pass. Files deliberately backdated to an older cached time may still wait for a staggered check. Files are also eligible for a staggered byte recheck after 120–239 seconds, on the next scan. Manual saves and restore checks re-read the affected bytes. Intermediate edits can be coalesced.
- Cold reads use up to six workers. At most twelve reads are queued with an 8 MiB planned read-ahead budget. A single transaction owner validates text and writes only eligible data. The database uses WAL with full synchronous commits.
- Each compressed block is keyed by its SHA-256 digest. Consecutive snapshots share unchanged file versions and directory records. Reads verify decompressed length and digest. A backup and undo journal are committed before writes. The new snapshot and journal removal commit together on success.
- Git evidence is optional. Common SHA-1 repositories with an in-folder `.git` directory provide branch, head and status evidence from a disposable Git directory and the original read-only index. Project hooks, custom filters and user Git configuration are excluded. Status can differ for LFS, global ignores or special checkout settings. Unsupported layouts, including linked worktrees, can show unknown Git evidence while file snapshots remain available.
- History has no scheduled deletion. The developer API `Vault.prune(keep)` retains at least one snapshot and removes only unreferenced blocks. SQLite may reuse freed pages. This API is not secure erasure and should not be called while a collaboration still depends on old snapshots.

From the repository root, run `python -m unittest tests.test_vault tests.test_vault_stress`. To expand the deterministic create/edit/delete/restore/reopen test, set `BLACKBOX_TEST_VAULT_ROUNDS` to `1000` in the test process environment. Test data is generated in disposable folders. The separate [acceptance runner](acceptance.md) checks the service at its process boundary.
