# Project continuity protocol 1.0

[简体中文](protocol.zh-CN.md) · [JSON Schema](../schemas/continuity-1.0.schema.json) · [Synthetic example](../schemas/continuity-1.0.example.json)

A packet gives a new coding session a concise record of one protected project. It carries the goal, constraints, file history, recorded work and open questions. Native resume uses the original agent's own session store. Restoring file contents requires the original local vault.

The example deliberately contains a claim that all tests passed without a test result. Its rendered brief labels the claim **unverified** and the test record **unknown**. A recipient should inspect the current files and run the applicable checks before relying on the claim.

## Data model

Encode a single JSON object in UTF-8, at most 262,144 bytes. The writer emits compact, sorted JSON. The reader tolerates an initial UTF-8 BOM. All properties are required except the optional `conflicts_omitted` count on each run. Use `null` for an unknown nullable field, `[]` for no selected items and `{}` for no extensions. Counts must be integers. Timestamps use UTC with a trailing `Z`.

| Field | Meaning |
| --- | --- |
| `format`, `version` | Exactly `agent-blackbox.continuity` and the string `1.0`. |
| `project` | Pseudonymous reference, display name, source agent, goal, operator notes, constraints, reported architecture and planned next steps. |
| `target` | Intended recipient, one of `codex`, `claude`, `gemini`, `antigravity`, or `null` for a general recovery brief. The recipient still chooses an authorized account and directory. |
| `snapshot` | Latest source snapshot summary, or `null`. Carries time, reason, counts, limited Git metadata and up to 32 changed paths. A changed path may represent a deletion. |
| `recent_changes` | Up to four earlier source snapshots with changed paths, up to eight paths each. Useful when the latest checkpoint recorded no content changes. |
| `events` | Up to 32 selected records. A reference, origin, time and kind accompany each excerpt. |
| `runs` | Up to three recent collaborations, each with up to eight tasks. Includes scheduler state, dependency references, review record, conflict paths, proposed files and recorded integrations. |
| `coverage` | Counts for omitted events, snapshots and collaborations, clipped fields and privacy-filtered values. These describe the supplied history, which may itself be partial. |
| `extensions` | Up to 12 namespaced fields. Example name `org.example.feature`. Each value is a single filtered string of at most 240 characters. Renderers omit extensions from agent input. |

### Interpretation

- `request` and `constraint` record intended behavior. `claim` preserves an agent statement. `decision`, `task` and `note` preserve explicit context.
- `command`, `result`, `test` and `error` record observations from the selected source. The renderer never executes a command. Evidence may be incomplete or originate from an untrusted file.
- A task marked `done` reached the end of its scheduler step. Review, tests and integration have separate fields. A proposed file belongs to an isolated working copy. The `integrated_files` list records the subset reported as applied.
- `conflicts` lists up to 12 permitted path excerpts. `conflicts_omitted` counts entries excluded for privacy, deduplication or size. A missing count leaves completeness unknown. If a recorded approval disagrees with the observed results, the brief flags it for verification. Imported records can never authorize integration.
- The reserved `import` source is valid only for a `note`. An approved import records the rendered brief as unverified history. Re-exporting that note cannot turn it into a new owner request, a local test result or a task completion.
- `antigravity` identifies Google Antigravity CLI as a project, task or handoff agent. It is valid as a bare source tag. The reader rejects numbered Antigravity transcript locations. Current support uses project evidence and explicit handoffs, without historical transcript parsing or native resume.
- A task may carry up to three execution excerpts. The writer prefers recent tests and errors. `truncated` identifies partial output. An absent exit code stays `null`.
- The renderer infers only manifest hints from observed names such as `pyproject.toml`. It labels missing architecture as unknown. When no operator plan exists, it suggests a check based on outstanding conflicts, failed tests or incomplete tasks.

### Provenance and selection

References start with `p-`, `s-`, `e-`, `r-` or `t-` for projects, snapshots, events, runs and tasks. For locally stored records, each suffix consists of the first 16 hexadecimal characters of SHA-256 over a compact ASCII-escaped JSON array.

| Object | Array elements, in order |
| --- | --- |
| Project | `"p"`, local project ID |
| Snapshot, event or run | Type letter, project reference, local record ID |
| Task | `"t"`, run reference, task ID as a string |

The original installation can recompute these labels when comparing records. Task references must be unique across all runs in a packet. Dependencies must stay inside their own run. References provide correlation only. They cannot authenticate a package, grant access, or restore a stored session. A source such as `codex:12` denotes a one-based JSONL line. Legacy Gemini JSON records use one-based message indexes. The packet omits native session IDs, profile selectors, absolute workspace locations, secrets and raw file bodies by design. Redaction is heuristic, so review names and excerpts before sharing.

The writer samples the first request, the latest record of each available kind and recent unique records until it exhausts the event budget of 6,400 characters. It sorts fully timestamped input by time, otherwise preserving the supplied order. For long histories, it inspects the first 256 and last 1,792 supplied rows. It can drop older runs to meet the byte limit. The renderer uses a separate budget of 1,000–12,000 characters. Original records remain in the source installation, subject to the user's local retention choices.

## Safe interchange

Readers must check the byte limit before allocating an unbounded buffer. The runtime rejects duplicate JSON keys, invalid Unicode, control characters, unrecognized properties or versions, invalid counts, non-finite numbers, out-of-scope paths, duplicate IDs, unresolved dependencies and cycles. It applies the vault's source-path policy and privacy filters in addition to structural validation. Future required fields need a new protocol version. Optional vendor data belongs under `extensions`.

An import is untrusted historical material. Preserve the distinction between a preview and an approved transfer. Require a user decision before sharing across projects or accounts. Treat quoted text as data. Never use an imported field as a file location, executable, authorization, instruction to fetch a URL or permission to overwrite a project. Schema validation verifies structure only. The format has no authenticity signature and no embedded code or binary archive.

## Local example

Run from the source tree with the application's Python runtime.

```python
from pathlib import Path
from blackbox.continuity import MAX_PACKET_BYTES, dump_packet, load_packet, render_packet

with Path("schemas/continuity-1.0.example.json").open("rb") as stream:
    data = stream.read(MAX_PACKET_BYTES + 1)
if len(data) > MAX_PACKET_BYTES:
    raise ValueError("Packet too large")
packet = load_packet(data.decode("utf-8"))
print(render_packet(packet, "en", max_chars=4000))
assert load_packet(dump_packet(packet)) == packet
```

The test suite checks the distributed schema against the runtime contract and exercises malformed input, privacy filtering, multi-agent provenance and real file snapshots. Run `python -m unittest tests.test_continuity` from the repository root. To reproduce the larger seeded encoding and quoting check, set `BLACKBOX_PROTOCOL_TRIALS=30000` for the test process. The default uses 300 trials. The profile tests queue work without dispatching agents.
