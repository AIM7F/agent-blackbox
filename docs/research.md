# Landscape and name check

Reviewed 2026-12-26. This is a comparison of documented workflows in public projects. It does not represent a benchmark, an independent security certification, or a trademark opinion.

## Naming before publication

The proposed display name **Agent Blackbox** overlaps several public projects. Two operate in the same product category.

| Existing identifier | Documented focus |
| --- | --- |
| [TaewoooPark/Agent-Blackbox](https://github.com/TaewoooPark/Agent-Blackbox) | Local session maps, tool activity, context budget and feedback into agent instructions. |
| [zch6a/agent-blackbox](https://github.com/zch6a/agent-blackbox) | Session replay with prompts, tool calls, errors, diffs and usage for multiple coding agents. |
| [iammujtaba44/agent-blackbox](https://github.com/iammujtaba44/agent-blackbox) | A local proxy for AI agent traffic with controls for secrets and spending. |
| [developerfred/agent-blackbox](https://github.com/developerfred/agent-blackbox) | A local audit ledger with security policy enforcement and hook integrations. |

The [npm registry](https://registry.npmjs.org/agent-blackbox/latest) returned a published unscoped `agent-blackbox` package at version `0.2.0` during the check. The [PyPI lookup](https://pypi.org/pypi/agent-blackbox/json) returned HTTP 404. A missing registry entry does not reserve a name. Neither lookup installed a package.

Keep the working title for the local build. Before publishing, confirm the repository owner and slug, license and public scope, and recheck distribution identifiers. Avoid instructions telling users to run an unrelated same-name package. Use signed releases and a publisher-specific package namespace if distributing publicly.

## Workflow comparison

| Project | What its documentation describes | Design question for this project |
| --- | --- | --- |
| [Entire CLI](https://github.com/entireio/cli#agent-sessions) | Agent hooks and Git hooks link sessions and checkpoints to commits. Checkpoint refs can travel with the code. | Can a user recover local work before the first commit, including a directory that has never used Git? |
| [Handoff](https://github.com/trevhud/handoff) | Provider-specific transcript discovery, session selection by project and a common interface via MCP or CLI. | Can a user choose the exact local record to share and see which provider, project and profile contributed each excerpt? |
| [Agent Protocol handoff](https://github.com/agentproto/ts/blob/main/docs/cli/guides/handoff.md) | A previewable structured checkpoint becomes the initial prompt for a different harness. | Can we label a new conversation seeded from evidence separately from a native session resume? |
| [Emdash Classic](https://github.com/generalaction/emdash) | A desktop workspace with separate Git worktrees for parallel agents, diff review and pull requests. | Can two workers start from one baseline and preserve both outputs when their edits collide? |
| [Vibe Kanban](https://github.com/BloopAI/vibe-kanban#overview) | Issue planning, agent workspaces, terminal and development server, inline diff feedback, review and merge. | Can a novice launch a small collaboration from one goal and see what is waiting on a decision? |

## Implications for acceptance

- Measure time to first protected state separately from installing or signing in to a provider. Protection must work without provider credentials.
- Verify the source project on disk before and after selective rollback. Record which files the backup can recover and which were excluded.
- Compare a recorded agent claim to independently observed test results and file hashes. A successful CLI exit alone is weak evidence.
- Treat concurrent workspaces as coordination boundaries. An agent running with the user's OS permissions still needs the provider's permission system or an operating-system sandbox to constrain hostile code.
- Demonstrate real overlapping agent processes and a reviewed integration separately from offline parser fixtures, crash injection and replay tests.

No third-party implementation was imported as part of this comparison. Product names and feature coverage above reflect the linked projects' own documentation at the date of review.
