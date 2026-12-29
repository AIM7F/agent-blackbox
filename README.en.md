# Agent Blackbox

**Recover one file without losing the rest of your work.** This desktop app records source files locally while a coding agent works. If the session disappears, compare the saved versions, restore selected files or prepare a brief for the next agent.

[简体中文](README.md) · [Project story](docs/project-story.md) · [Try a practice project](docs/practice/README.md#english) · [Build locally](#build-locally) · [Apache 2.0](LICENSE)

![Reviewing two selected changes in the Readmeter example before confirming a restore](docs/images/restore-en.png)

*In this preview, the user selected two of four changes to bring back an implementation and a deleted test. The new script and label are left alone. The dialog starts with all files selected.*

**Source preview 0.1.4.** No official installer is published. File protection, comparisons and handoff summaries work offline without a model account or API key. Launching a coding agent can share files with its provider and use account quota.

Windows x64 is the primary test environment. The [Mac](docs/mac-preview.md) and [Linux](docs/native-preview.md) previews support offline workflows only. Native launch of the two Mac trial archives is unverified.

## Evidence

| Exercise | Recorded outcome |
| --- | --- |
| [Recover a deleted menu](docs/acceptance-results/windows-move-first-use.json) | In a Windows 0.1.4 desktop test, the app restored `Menu.md`, preserved new hours in `Hours.md`, then reopened with the backup and history intact. The test used an automated picker. |
| [Interrupt a 25-file restore](docs/acceptance-results/windows-move-packaged-crashes.json) | After 60 service interruptions, 40 checks found the entire earlier state and 20 found the entire restored state. Machine power loss is untested. |
| [Run two coding agents](docs/acceptance-results/windows-audit-mixed.json) | On 0.1.0, Codex and Antigravity worked in parallel and a separate reviewer checked the combined result before approval. [Another run](docs/acceptance-results/windows-audit-mixed-interruption.json) stopped at review. A live-provider rerun on 0.1.4 remains outstanding. |

[User guide](docs/guide.md) · [Install on Windows](docs/install.md) · [Antigravity and Codex](docs/antigravity.md#english) · [First aid](docs/first-aid.md#windows-first-aid) · [Moving computers](docs/move.md#english) · [Test results](docs/acceptance-results.md)

## Protect your first project

If the project contains private files, move them out or exclude them with [`.blackboxignore`](docs/privacy.md) before starting. Files listed only in `.gitignore` may be recorded.

1. Build locally, then run the per-user installer or extract the standalone ZIP to a private local NTFS folder and open `App\Agent Blackbox.exe`. Select **English** at the top of the window.
2. Click **Choose project folder**, select your code folder and click **Start protection**. To try it first, select a copy of the [Cafe practice project](docs/practice/README.md#english). This step launches no agents.
3. Check **Protected** and **Last saved** in **Overview**. Use **Timeline → Versions → Browse all files** to check coverage. If you see **No files saved**, save a source or text file in the selected folder.

Choose one edition to start. The recorder compresses and reuses identical file contents within one project history. Separate profiles, team workspaces, retries and exported copies take more space. The library has no fixed total size limit. [How storage works](docs/guide.md)

Save edits in your editor as usual. Closing the window normally keeps protection running. Use the system tray to **Quit**.

![Project timeline on Windows showing the files saved in a sample version](docs/images/timeline-en.png)

## Continue work

| What happened? | What to do |
| --- | --- |
| A file was overwritten | In **Timeline**, pick an earlier version and choose **Compare & restore**. All changes start selected, even those hidden by a filter. Select only the files you need, click **Restore**, then check replacements and deletions before **Back up and restore**. |
| The entire folder moved or was lost | Open **Recover work** to copy a brief from verified local records. To recover files, select the version in **Timeline** and choose **Save a new project copy**. |
| A conversation disappeared | Choose **Recover work**. Link a matching local log if available. Try **Resume session** when offered, or paste the reviewed summary into a new conversation. A summary cannot recover missing messages. |
| A different agent needs to continue | In **Recovery & handoff → Hand off**, check the recipient. You can copy the edited summary, choose **Save text**, or authorize a handoff. To export the [full JSON packet](docs/protocol.md) after editing, save your draft first, select **Discard edits**, then review the full export. |
| A task needs multiple workers | In **Overview**, describe the goal and check the team and assignments. Review and attach a history summary only if needed. **Start collaboration** authorizes sharing your request, covered file copies and any attached summary with the team. You approve integration. |

## Agents and limits

The app has adapters for Codex CLI, Claude Code, Gemini CLI and Google's official Antigravity CLI (`agy`). **Claude Code and Antigravity launches are disabled by default.** Review permissions in **Settings → Coding agents**.

**Antigravity support is experimental.** It requires `agy.exe` on the Windows PATH and uses only the default environment. Installing the IDE alone is insufficient. Transcript import and native resume are unavailable. Choose Codex for review because Antigravity lacks the test exit codes needed for integration. Conflicts or missing test evidence block integration. If a required connection check fails, Blackbox stops that launch. A successful check cannot guarantee subsequent network traffic.

In a 0.1.0 [live handoff](docs/acceptance-results.md), Codex wrote the first module. After a service restart, Antigravity used that module to finish the feature while a separate Codex worker wrote tests. Another Codex process reviewed the changes before approval. A Codex-only run also checked interrupted work. Native session recovery for every provider remains unverified. Claude Code and Gemini CLI checks used synthetic records. See [agent support](docs/agent-support.md).

- Back up media, large files and other [excluded content](docs/vault.md) separately. Unsaved editor buffers are outside coverage.
- Keep your library private. Preserve the standalone edition's entire `UserData` folder during upgrades. Never include it in a shared copy.
- Review exports for sensitive content. Authorized agents can send project files and context to their providers and use account quota. Working copies reduce file conflicts but cannot contain unsafe code. See [privacy](docs/privacy.md) and [security](SECURITY.md).

## Build locally

Use Windows x64, Git, Node.js 24.19.0 and CPython 3.13.15. From the repository root, run

```powershell
npm ci --no-audit --no-fund
npm run build
npm run portable
```

[Linux builds](docs/native-preview.md) are offline engineering previews. Check the [test results](docs/acceptance-results.md) for platform limits. This builds the Windows installer and standalone ZIP in `release/`. The local candidate is unsigned. Check a fresh save and its exclusions after an upgrade. See the [release notes](docs/release-notes-0.1.4.md#english). See [build and test instructions](docs/build-pipeline.md), [architecture](docs/architecture.md), [collaboration](docs/scheduler.md) and [independent acceptance](docs/acceptance.md).

[CI templates (inactive)](docs/workflows/README.md) · [Changes](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Apache License 2.0](LICENSE) · [Third-party dependencies](docs/dependencies.md) · [Binary distribution review](docs/distribution-review.md)
