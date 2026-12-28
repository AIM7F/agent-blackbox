# Agent Blackbox

**On a Mac?** See the [Apple silicon and Intel offline previews](docs/mac-preview.md). Launch on macOS remains unverified. Automated agent collaboration is currently limited to Windows.

[简体中文](README.md) · [Quick start](docs/start.html) · [Install on Windows](docs/install.md) · [User guide](docs/guide.md) · [Antigravity and Codex](docs/antigravity.md#english) · [Moving computers](docs/move.md#english) · [First aid](docs/first-aid.md#windows-first-aid) · [Test summary](docs/verification-0.1.4.html) · [Audit (中文)](docs/audit.zh-Hant.md) · [Goal review (中文)](docs/goal-review.zh-Hant.md) · [Test results](docs/acceptance-results.md)

Agent Blackbox is a Windows x64 desktop app that helps you pick up a coding project after a crash, a lost conversation or a change of agent. It saves local file history, prepares a handoff summary and coordinates coding agents in separate working copies.

**File protection and recovery summaries work offline.** You can start without a coding agent, account or API key.

**Local Windows x64 preview 0.1.4.** The installer SHA-256 starts with `750d1dfd` and the portable ZIP starts with `9179e3ef`. [Complete digests](docs/acceptance-results/windows-move-package.json) · [Release notes](docs/release-notes-0.1.4.md)

**After upgrading, check a fresh save.** Paused and archived projects keep their state. When ready, resume protection and save a version manually. Check the included files and exclusions. New saves use the current checks. Earlier snapshots, working copies and exports remain. Review them before sharing. [Earlier findings](docs/acceptance-results/windows-patch-boundaries-incomplete.json) · [0.1.2 retest](docs/acceptance-results/windows-consent-boundaries.json)

The [live Codex and Antigravity collaboration](docs/acceptance-results/windows-audit-mixed.json) ran on 0.1.0. Another attempt replaced an interrupted worker but the reviewer could not verify the tests, so the changes were held for inspection. Testing on 0.1.4 covers local integration and synthetic fixtures. A live-provider rerun remains outstanding.

## Protect your first project

If the project contains private files, move them out or exclude them with [`.blackboxignore`](docs/privacy.md) before starting. Files listed only in `.gitignore` may be recorded.

1. Run the per-user installer or extract the standalone ZIP to a private local NTFS folder and open `App\Agent Blackbox.exe`. Select **English** at the top of the window.
2. Click **Choose project folder**, select your code folder and click **Start protection**. To try it first, select a copy of the [Cafe practice project](docs/practice/README.md). This step launches no agents.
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

[Linux builds](docs/native-preview.md) are offline engineering previews. Check the [test results](docs/acceptance-results.md) for platform limits. This builds the Windows installer and standalone ZIP in `release/`. The local candidate is unsigned. No public package has been authorized. See [build and test instructions](docs/build-pipeline.md), [architecture](docs/architecture.md), [collaboration](docs/scheduler.md) and [independent acceptance](docs/acceptance.md).

[Changes](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Apache License 2.0](LICENSE) · [Third-party dependencies](docs/dependencies.md) · [Binary distribution review](docs/distribution-review.md)
