# Using Agent Blackbox on Windows

[简体中文](guide.zh-CN.md) · [Install or remove](install.md) · [Antigravity and Codex](antigravity.md#english) · [First aid](first-aid.md#windows-first-aid) · Switch languages from the top of the app.

## Your first five minutes

1. Click **Choose project folder** and select one project. A library cannot register another project above or below it. If a subfolder has its own `.blackboxignore`, the enclosing project skips that subtree.
2. Check the folder and preferred agent, then click **Start protection**. Local protection works offline, even without an installed agent, sign-in or API key. This step starts no AI work.
3. In **Overview**, wait for **Protected** and a **Last saved** time. Open **Timeline → Versions**, select the latest version and use **Browse all files** to check that your key files are there.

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
2. Changes are selected by default. To restore one file, clear **Select all files**, then tick that file. **Filtering only changes what you see.**
3. Click **Restore**. Check the folder, count and every deletion before **Back up and restore**. If files changed meanwhile, click **Compare again**. Only unchanged selections stay checked. Closing the comparison and reopening it selects all changes again.

To undo, compare the **Pre-restore backup** on the timeline and restore the desired files.

### The original folder is missing, or I need a separate copy

If the project was archived, use **Settings → Manage projects → Unarchive**. When the original folder cannot be verified, its saved history becomes visible with monitoring paused.

In **Timeline**, choose a version with saved files and click **Save a new project copy**. Pick a private destination outside your projects, account folders and history library. Review the proposed new subfolder, total size, file count and skipped items. The preview lists the first 40 files. Confirm to write and verify the covered files in a new folder. Existing projects remain unchanged. A separate count identifies older files withheld under current privacy rules. Use **Add project** to protect the new copy.

When only excluded media or large files were present, there may be nothing to recover from that version. If a write was interrupted, keep your history library and treat a folder ending in `.incomplete` as unfinished. Choose a usable location and try again.

## Hand work to another agent

Choose **Recovery & handoff → Hand off**. Verify the recipient and review the summary. **Edit copy** affects only this draft. Copy or save it before leaving. **Start handoff → Allow and start** gives the selected agent the summary and covered project files in a separate working copy.

Expand **Check the exact summary** before approving. Removing text from the summary leaves the files intact. Copy only the text if you do not intend to share files. Language changes preserve edits. If a recipient disappears, save the draft before discarding edits and selecting another account. If the developer goes offline, a tester assigned to a handoff cannot automatically take over development.

**Keep the edited text.** Choose **Copy summary** or **Save text**. Your edits apply to the text copy or this handoff only. JSON import and export are disabled while you have edits.

**Transfer the full record between projects.** If you edited the summary, save your text first, then choose **Discard edits**. Expand **Transfer between projects** and select **Export JSON**. Review the full contents, including tasks, commands, events and sources that may be absent from the summary. Choose **Save this JSON** and pick a new local file outside registered projects, profiles and application data.

In the destination project, choose **Import JSON**, check the account and material, then confirm. This adds a note only. It restores no files or sessions. Ignore instructions inside untrusted notes.

If the queue reports an unsaved result, keep the application open and check free space on the library drive. Wait for the result to save before resuming any paused work. Avoid starting a duplicate request.

## Work as a team

In **Overview**, enter a goal under **Start a team run**, for example “Show a helpful error for empty files. Test both empty and valid imports.” Check the selected accounts before clicking **Start collaboration**. One agent can run multiple workers.

A new run shares your request and copies of the covered files. For earlier decisions and progress, select **Attach a history summary (optional)**, check and edit the text, then choose **Attach summary**. Changing the team removes the attachment. Editing a summary leaves text in project files intact.

**Antigravity CLI is off · Settings** appears only when Blackbox detects the CLI and launch permission is off. To use it, enable the switch, choose **Back to team** and select the agent. If you see **Not detected**, check that Antigravity CLI (`agy`) is installed separately from the desktop editor and Gemini CLI. See [Antigravity and Codex](antigravity.md#english).

Granting launch permission does not add a teammate to your pending request. Your wording and team selection stay with this project while visiting Settings. Check whether you need to reattach a history summary when you return. Reloading the window, quitting, archiving the project or starting successfully clears the temporary draft.

With Antigravity and Codex, the suggested pairing uses Antigravity for development and Codex for tests. A separate Codex process reviews the result. **Swap development and testing** changes the first two assignments. Blackbox opens the page containing an active run. Select **Older** to browse history and **View active run** to return.

Development and test workers use separate copies. A separate reviewer checks the combined changes. Expand a task to inspect commands and results. If blocked, **Retry**, **Reassign** or **Take over**. For manual edits use **Open task folder**, then **Submit manual edits**. Wait for quota resets when required.

Conflicts or insufficient test evidence keep integration closed. When ready, choose **Review & integrate**, check the files, then **Integrate → Back up and integrate**. Retest if you select only part of the reviewed changes.

If progress shows **Review saved summary**, the app cannot verify that you previously approved sharing the older attachment. Check the recipients and full text. Approving does not start any workers. To edit the text or change members, choose **New run**. The previous record stays available.

## Background activity and privacy

- During teamwork, choose **Pause run** first. Then **Pause** suspends automatic saves. **Stop run** ends the run's workers and keeps completed work. After an interruption, check the timeline and task progress. Resume protection before **Resume run**.
- Closing the window normally keeps protection running. Reopen or **Quit** from the system tray. The installed Windows app offers **Settings → Open at sign-in**. Archiving stops monitoring and keeps records.
- **Settings → Coding agents** controls which agents Blackbox may launch. Claude Code and Google Antigravity CLI launches are disabled by default. Detection cannot confirm sign-in.
- For agents supporting separate profiles, use **Multiple accounts & environments → Add environment** with a different, signed-in configuration folder for each account. For Gemini select the folder containing `.gemini`. Shared Windows credentials may require separate Windows users.
- If the default account directory matches a named environment, select that name explicitly. Use the original project record to unarchive a project or resume one with a previously linked session.
- **Settings → Privacy & coverage** shows local storage. Review exports for secrets. Running agents may send files and context to their providers and consume account quota. Use trusted projects only. Separate copies cannot contain unsafe programs.

[Supported agents and logs](agent-support.md) · [Team controls and limits](scheduler.md)
