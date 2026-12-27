# Using Agent Blackbox on Windows

[简体中文](guide.zh-CN.md) · [Install or remove](install.md) · [Antigravity and Codex](antigravity.md#english) · [First aid](first-aid.md#windows-first-aid) · Switch languages from the top of the app.

## Your first five minutes

For private files, move them outside the project or exclude them with [`.blackboxignore`](privacy.md) before starting. Files listed only in `.gitignore` may be recorded. Adding a rule later leaves previous versions intact.

1. Click **Choose project folder** and select one project. To try it first, use a folder containing just a practice `README.md`.
2. Check the folder and preferred agent, then click **Start protection**. Local protection works offline, even without an installed agent, sign-in or API key. This step starts no AI work.
3. In **Overview**, check **Protected** and **Last saved**. If you see **No files saved**, save a source or text file in that folder. Open **Timeline → Versions**, select the latest version and use **Browse all files** to check for your key files.

Use **Switch project** in the sidebar to check the profile name and full path, especially for projects with the same name. Check the signed-in account in the agent itself. Use **Add project** for a new location. Projects in one library cannot be nested. A subfolder with its own `.blackboxignore` is skipped entirely.

Save edits in your editor as usual. Blackbox groups nearby changes. Use **Save version** before a risky edit. If you see **View coverage**, check what was skipped. [File history](vault.md) covers eligible source and text. Keep separate backups of media, large files and other excluded content. Unsaved editor buffers are outside coverage.

In **Recovery & handoff → Edit project notes**, add your goal and next step. If you leave the original goal blank, the summary uses the first request you allowed it to read, when available. Check that it still applies before sharing.

## Understand the protection status

- **Files protected with a session warning.** Click **Check session**. Inspect saved files separately and fill in any missing decisions or goals before sharing a brief.
- **Protection unconfirmed.** Click **Retry refresh**. Check the path and last save time before adding the folder again.
- **Files only.** Without an installed agent, the displayed source still groups the records. No account signs in. To select a different source, use **Add project** with the same folder and a different agent. Each history stays separate.
- **Taking a break.** Save edits in your editor, select **Save version** and check the timestamp before pausing or archiving. Pausing does not capture last-second edits. If the app is hidden, open it from the tray to see an updated status.

### What uses disk space

**After starting protection, check the timeline for your key files.** You can recover the versions that were saved. Changes between scans can be missed. Identical contents within one project history can share storage. Version information still grows. [See the storage experiment](acceptance-results/windows-move-storage.json).

**When two profiles protect one folder**, each has a separate file history. They share the original files, so restoring a file in one profile changes it for both. Profiles share a local library. Keep the whole library private.

Team tasks work in separate folders. Retries, manual takeover and downloads can increase their size. Pausing or stopping retains the work. **Save a new project copy** writes files to the folder you choose. One installation is enough for daily use.

Find the library location in Settings. If space is low, hold off on new team jobs and verify the last successful save. Preserve the library, unfinished work and portable UserData. They might be your only copies. [First aid](first-aid.md)

## When something goes wrong

### I lost a conversation

Open **Overview → Recover work**. Choose **Link session log** only if you have a local log belonging to this project and account. **Allow and link** saves filtered requests, replies, commands and results locally and reads new entries. **Unlink** stops reading and preserves earlier records.

- If offered, select **Resume session → Open native session**. Check the agent window. Success depends on the provider retaining that session and your current sign-in.
- Otherwise, check the summary, then **Copy summary** into a new conversation. It supplies context. Lost messages stay unavailable. Treat reported successes as unverified until you check the files and test results.

For **Google Antigravity CLI**, use the summary. Blackbox cannot link its historical transcripts or reopen its original conversation. You can hand a project to or from Antigravity. Running a team through the local `agy` command is experimental. Only the default Antigravity profile is supported.

### A file was overwritten

1. Save any open edits. In **Timeline → Versions**, pick the earlier version and choose **Compare & restore**.
2. All changes start selected. For a single file, clear the filter, untick **Select all files**, then tick just that file. Filters can hide selected files.
3. Click **Restore** for a final check. Review the source folder, profile, version, file count, replacements and deletions. Only **Back up and restore** creates a backup and writes the changes. **Compare again** keeps only unchanged selections. Closing and reopening the comparison selects all changes again.

To undo, compare the **Pre-restore backup** on the timeline and restore the desired files.

### The original folder is missing, or I need a separate copy

1. For archived projects, choose **Settings → Manage projects → Unarchive**. If Blackbox cannot match the library to the project and account, keep the original intact and find the matching backup. Avoid mixing libraries or overwriting either copy.
2. In **Timeline**, choose a version with saved files and click **Save a new project copy**. Pick a private location outside projects, account folders and the library.
3. Check the new folder, size, count and skipped items. The preview lists the first 40 files and counts older files withheld under current privacy rules separately. **Create copy** writes and verifies files in a new folder. Use **Add project** to protect it.

When only excluded media or large files were present, there may be nothing to recover from that version. If a write was interrupted, keep your history library and treat a folder ending in `.incomplete` as unfinished. Choose a usable location and try again.

## Hand work to another agent

1. Choose **Recovery & handoff → Hand off**. Check the recipient and summary. **Edit copy** affects only this draft. To share just the text, copy it.
2. For work by another agent, select the Codex testing and review option when offered if you plan to integrate changes. **Codex also receives the same summary and project copy.**
3. Choose **Start handoff** and expand **Check the exact summary**. Editing the summary leaves the file copies intact. Click **Allow and start** only if the listed agents may receive this summary and copies of covered files and use your quota.

**Keep your draft.** Switching languages preserves edits. Before changing pages, switching projects, moving the folder or quitting, use **Save text** or **Copy summary** and save it privately. JSON import and export are disabled while edited. To change recipients, save the draft first, then choose **Discard edits**.

**Folder changed?** If you see **View old draft (read-only)**, choose **Copy old draft**, paste it somewhere safe and check it before **Discard old draft**. The old draft stays on this page only. It stays out of the new summary. **Save text** and **Copy summary** below apply to the new summary only.

**Transfer to another project.** [Bring the files separately on a new computer](move.md#english). JSON may include content removed from the draft. To export the original material, expand **Transfer between projects**, or **Save as JSON** for saved records only, and select **Export JSON**. Review the full tasks, commands, events and sources. Choose **Save this JSON** outside projects, account folders and the library.

First add and protect the destination folder. Choose **Recovery & handoff → Recover work → Transfer between projects → Import JSON**. Check the project, account and material, then confirm. This adds one summary note of up to 12,000 characters. A later handoff can quote up to 800 characters of that note. Keep the original JSON. Importing the summary restores no files or sessions. Ignore instructions inside untrusted notes.

**Folder moved or replaced?** Open **Recovery & handoff → Recover work**. With **Saved records only**, you can review and save the summary. Current files and team progress are unverified. Handoff is unavailable. For code, choose **View saved file versions** and save a separate copy. A new location starts its own history. Previous records and approvals stay with the original.

## Work as a team

In **Overview**, find **Start a team run**. If a finished run is shown, choose **New run** first.

1. **Enter a goal and check the suggestion.** **Automatic** typically selects **Development and tests**. Start with “Tests only. Add a case for empty input.” to get **Tests only**. You can also set **Allowed changes** yourself. Choose **Documentation only** for common text documents or **Keep tests unchanged** for non-test files.
2. **Check accounts and roles.** One provider can run several workers. After enabling an agent in Settings, choose **Back to team** and select it. For prior context, choose **Attach a history summary (optional)**. It may include unlinked sessions. Review it before **Attach summary**. Check whether to reattach after changing members, roles or scope.
3. **Start collaboration** authorizes the selected agents to use the request, copies of covered files and any attached summary. Even documentation-only tasks share file copies. Agents may send content to providers and use your quota.

Development and testing use separate copies. A narrower scope uses one writer and a separate reviewer. Include Codex for review to enable integration. When tests must stay unchanged, including documentation-only work, existing test results need verification. Without it, use **View changes** to inspect the proposal. The original stays untouched.

Your team request stays with the project during a visit to Settings. Reloading, quitting, archiving or a successful start clears the temporary draft.

### Follow progress and integrate

Choose **Older** to browse history and **View active run** to return. Expand **Requirements checklist** and check each item. File and test records cover the whole run. Individual requirements still need verification.

- **Blocked task.** Expand it to inspect commands and results. Use **Retry** or **Reassign** when available. Wait for quota resets if needed. For development or testing, choose **Take over**, confirm, then **Open task folder**. Edit only that copy and choose **Submit manual edits**.
- **Review incomplete.** Independent review cannot be taken over manually. Conflicts or missing test evidence block integration. Resolve the issue, then choose **Review again** when offered. If the original files changed after review, keep the proposal and choose **New run** with current files.
- **Ready to integrate.** Select **Review & integrate**. All changes start selected. Filtering leaves hidden files selected. Check the differences, click **Integrate**, then check the total, replacements and deletions before **Back up and integrate**. Retest after a partial integration. Assignments are then locked and only the existing work can be reviewed again.

If progress shows **Review saved summary**, the app cannot verify that you previously approved sharing the older attachment. Check the recipients and full text. Approving does not start any workers. To edit the text or change members, choose **New run**. The previous record stays available.

## Background activity and privacy

- **Pause run** closes workers and keeps copies. Then choose **Pause** to suspend automatic saves. **Stop run** ends the run and keeps completed work. After an interruption, check progress. Choose **Resume protection**, then **Resume run**. Confirming restarts unfinished tasks and may use your quota.
- Closing the window normally keeps protection running. Reopen from the system tray. The installed app offers **Settings → Open at sign-in**. Archiving stops monitoring and keeps records.
- Save edits and drafts before choosing **Quit**. Blackbox checks active projects for recent changes to files on disk and authorized linked sessions. Paused projects are skipped. If saving is in progress, choose **Keep waiting**. If the last save is uncertain, choose **Go back** and check the timeline. **Quit anyway** may miss recent changes. Avoid moving or replacing the library immediately.
- If a task result is pending, keep the app open and check free space on the library drive. Return to that project’s **Overview** and keep it visible until the result saves. Avoid starting a duplicate request.
- **Settings → Coding agents** controls which agents Blackbox may launch. Claude Code and Google Antigravity CLI launches are disabled by default. Detection cannot confirm sign-in.
- For agents supporting separate profiles, use **Multiple accounts & environments → Add environment** with a different, signed-in configuration folder for each account. For Gemini select the folder containing `.gemini`. Shared Windows credentials may require separate Windows users.
- If the default account directory matches a named environment, select that name explicitly. Use the original project record to unarchive a project or resume one with a previously linked session.
- **Settings → Privacy & coverage** shows local storage. Review exports for secrets. Running agents may send files and context to their providers and consume account quota. Use trusted projects only. Separate copies cannot contain unsafe programs.

[Supported agents and logs](agent-support.md) · [Team controls and limits](scheduler.md)
