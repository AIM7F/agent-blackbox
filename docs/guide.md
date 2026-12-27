# Using Agent Blackbox on Windows

[简体中文](guide.zh-CN.md) · [Install or remove](install.md) · [Antigravity and Codex](antigravity.md#english) · [First aid](first-aid.md#windows-first-aid) · Switch languages from the top of the app.

## Your first five minutes

1. Click **Choose project folder** and select one project. To try it first, use a folder containing just a practice `README.md`.
2. Check the folder and preferred agent, then click **Start protection**. Local protection works offline, even without an installed agent, sign-in or API key. This step starts no AI work.
3. In **Overview**, check **Protected** and **Last saved**. If you see **No files saved**, save a source or text file in that folder. Open **Timeline → Versions**, select the latest version and use **Browse all files** to check for your key files.

A library cannot register one project inside another. If a subfolder has its own `.blackboxignore`, the enclosing project skips that entire subfolder.

Save edits in your editor as usual. Blackbox groups nearby changes. Use **Save version** before a risky edit. If you see **View coverage**, check what was skipped. [File history](vault.md) covers eligible source and text. Keep separate backups of media, large files and other excluded content. Unsaved editor buffers are outside coverage.

In **Recovery & handoff → Edit project notes**, add your goal and next step. If you leave the original goal blank, the summary uses the first request you allowed it to read, when available. Check that it still applies before sharing.

## When something goes wrong

### I lost a conversation

Open **Overview → Recover work**. Choose **Link session log** only if you have a local log belonging to this project and account. **Allow and link** saves filtered requests, replies, commands and results locally and reads new entries. **Unlink** stops reading and preserves earlier records.

- If offered, select **Resume session → Open native session**. Check the agent window. Success depends on the provider retaining that session and your current sign-in.
- Otherwise, check the summary, then **Copy summary** into a new conversation. It supplies context. Lost messages stay unavailable. Treat reported successes as unverified until you check the files and test results.

For **Google Antigravity CLI**, use the summary. Blackbox cannot link its historical transcripts or reopen its original conversation. You can hand a project to or from Antigravity. Running a team through the local `agy` command is experimental. Only the default Antigravity profile is supported.

### A file was overwritten

1. Save any open edits. In **Timeline → Versions**, pick the earlier version and choose **Compare & restore**.
2. Changes are selected by default. To restore one file, clear **Select all files**, then tick that file. **Filtering leaves hidden files selected.**
3. Click **Restore**. Check the folder, count and every deletion before **Back up and restore**. If files changed meanwhile, click **Compare again**. Only unchanged selections stay checked. Closing the comparison and reopening it selects all changes again.

To undo, compare the **Pre-restore backup** on the timeline and restore the desired files.

### The original folder is missing, or I need a separate copy

If the project was archived, use **Settings → Manage projects → Unarchive**. When the original folder cannot be verified, its saved history becomes visible with monitoring paused.

In **Timeline**, choose a version with saved files and click **Save a new project copy**. Pick a private destination outside your projects, account folders and history library. Review the proposed new subfolder, total size, file count and skipped items. The preview lists the first 40 files. Confirm to write and verify the covered files in a new folder. Existing projects remain unchanged. A separate count identifies older files withheld under current privacy rules. Use **Add project** to protect the new copy.

When only excluded media or large files were present, there may be nothing to recover from that version. If a write was interrupted, keep your history library and treat a folder ending in `.incomplete` as unfinished. Choose a usable location and try again.

## Hand work to another agent

1. Choose **Recovery & handoff → Hand off**. Check the recipient and summary. **Edit copy** affects only this draft. To share just the text, copy it.
2. If Antigravity will develop the feature and you want to integrate it, tick the separate box allowing Codex to write tests and review changes. **Codex also receives the same summary and project copy.**
3. Choose **Start handoff** and expand **Check the exact summary**. Editing the summary leaves project files intact. Choose **Allow and start** only if the selected agents may receive the summary and copies of the covered files and use your quota.

Language changes preserve edits. Copy or save your draft before leaving, switching projects, renaming or moving a folder. A change of source clears the draft and any pending approval. If the recipient disappears, save the draft before discarding edits and choosing another account. If the developer goes offline, the tester and reviewer do not automatically take over development.

**Keep the edited text.** Choose **Copy summary** or **Save text**. Your edits apply to the text copy or this handoff only. JSON import and export are disabled while you have edits.

**Bring a summary into another project.** [On a new computer, bring the project files separately](move.md#english). If you edited the summary, save the text first. Choose **Discard edits** only if you want to export the original material. Expand **Transfer between projects**, or **Save as JSON** for saved records only, and select **Export JSON**. Review the full JSON, including tasks, commands, events and sources the summary may omit. Choose **Save this JSON** and pick a new local file outside registered projects, profiles and application data.

First add and protect the destination folder. Choose **Recovery & handoff → Recover work → Transfer between projects → Import JSON**. Check the project, account and material, then confirm. This adds one summary note of up to 12,000 characters. A later handoff can quote up to 800 characters of that note. Keep the original JSON. Importing the summary restores no files or sessions. Ignore instructions inside untrusted notes.

**Folder moved or replaced?** Open **Recovery & handoff → Recover work**. If you see the saved-records notice, check the goal and last saved files. Copy the summary or save it outside project and account folders. Current files and team progress are unknown. Session launch and handoff are unavailable here. If the library cannot be verified, keep it intact and find the matching backup.

To recover code, choose **View saved file versions**, save a separate project copy in Timeline, and add the copy as a new project. The new folder starts its own history. Past events and permissions stay with the original project.

If the queue reports an unsaved result, keep the application open and check free space on the library drive. Wait for the result to save before resuming any paused work. Avoid starting a duplicate request.

## Work as a team

In **Overview**, find **Start a team run**. If a finished run is shown, choose **New run** first. Enter a goal like “Show a helpful error for empty files. Test both empty and valid imports.” One agent can run multiple workers.

1. **Choose the team.** If you see **Antigravity CLI is off · Settings**, click it, enable the switch, choose **Back to team** and select the agent. If you see **Not detected**, check that Antigravity CLI (`agy`) is installed separately from the desktop editor and Gemini CLI.
2. **Check assignments.** For the [Antigravity and Codex example](antigravity.md#english), select only those two agents. Check that Antigravity will develop and Codex will test and review. Use **Swap development and testing** if needed.
3. **Include history only if needed.** Choose **Attach a history summary (optional)**, review the text and click **Attach summary**. Changing the team removes the attachment. Editing the summary leaves the files intact.
4. **Check the accounts before starting.** **Start collaboration** authorizes the selected agents to use your request, copies of covered files and any attached summary. They may send content to their providers and use your quota.

Granting launch permission does not add a teammate to your pending request. Your wording and team selection stay with this project while visiting Settings. Check whether you need to reattach a history summary when you return. Reloading the window, quitting, archiving the project or starting successfully clears the temporary draft.

### Follow progress and integrate

Blackbox opens the page containing the active run. Choose **Older** to browse history and **View active run** to return. Development and testing use separate copies. An independent reviewer checks the combined changes.

- **Blocked task.** Expand it to inspect commands and results. Use **Retry** or **Reassign** when available. Wait for quota resets if needed. For development or testing, choose **Take over**, confirm, then **Open task folder**. Edit only that copy and choose **Submit manual edits**.
- **Review incomplete.** You cannot take over independent review. Conflicts or insufficient test evidence block integration. Resolve the issue, then choose **Review again** when offered.
- **Ready to integrate.** Select **Review & integrate**. All changes start selected. Filtering leaves hidden files selected. Check the differences, click **Integrate**, then check the total, replacements and deletions before **Back up and integrate**. Retest after a partial integration. Assignments are then locked and only the existing work can be reviewed again.

If progress shows **Review saved summary**, the app cannot verify that you previously approved sharing the older attachment. Check the recipients and full text. Approving does not start any workers. To edit the text or change members, choose **New run**. The previous record stays available.

## Background activity and privacy

- During teamwork, choose **Pause run** first. Then **Pause** suspends automatic saves. **Stop run** ends the run's workers and keeps completed work. After an interruption, check the timeline and task progress. Resume protection before **Resume run**.
- Closing the window normally keeps protection running. Reopen or **Quit** from the system tray. The installed Windows app offers **Settings → Open at sign-in**. Archiving stops monitoring and keeps records.
- **Settings → Coding agents** controls which agents Blackbox may launch. Claude Code and Google Antigravity CLI launches are disabled by default. Detection cannot confirm sign-in.
- For agents supporting separate profiles, use **Multiple accounts & environments → Add environment** with a different, signed-in configuration folder for each account. For Gemini select the folder containing `.gemini`. Shared Windows credentials may require separate Windows users.
- If the default account directory matches a named environment, select that name explicitly. Use the original project record to unarchive a project or resume one with a previously linked session.
- **Settings → Privacy & coverage** shows local storage. Review exports for secrets. Running agents may send files and context to their providers and consume account quota. Use trusted projects only. Separate copies cannot contain unsafe programs.

[Supported agents and logs](agent-support.md) · [Team controls and limits](scheduler.md)
