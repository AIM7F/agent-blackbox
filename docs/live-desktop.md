# Live Windows portable collaboration

Run [live_desktop.cjs](../acceptance/live_desktop.cjs) only on an authorized Windows x64 test desktop. This optional exercise consumes real Codex CLI and Antigravity CLI quota. It uses the packaged Electron app, renderer and embedded service. The only substituted interaction is the Windows folder picker. Project protection, provider switches, role assignment, collaboration and merge confirmation all use the visible controls. The harness does not request account login, copy credentials, open a native conversation or submit prompts to Claude Code or Gemini CLI.

## Prepare a private test location

- Use a standard, non-elevated account on an interactive desktop. Fully exit other Agent Blackbox windows and tray instances yourself. The exercise refuses another running copy. Keep at least 2 GiB free on a local, fixed NTFS D drive, plus room for normal system and CLI activity.
- Use a trusted source checkout on D with the repository's Playwright dependencies and a matching, independently verified `release/win-unpacked` build. Follow the [build checks](build-pipeline.md) to verify the complete portable ZIP before extraction. Obtain the expected SHA-256 of `App\Agent Blackbox.exe` from the trusted build. The ZIP hash and executable hash are different.
- Extract to a new private parent outside the checkout and user projects, for example `D:\BlackboxQA\case-001\Agent Blackbox`. The extracted folder must contain only `App` and `Readme.txt`. Its sibling `Blackbox Live Review` must not exist. The script refuses unexpected files, redirected folders, hard-linked program files and a mismatch against the trusted unpacked build. Never use a working installation, shared folder or previously used portable library.
- Use existing signed-in, authorized native `codex.exe` and `agy.exe` installations. Confirm the same Windows account can run the local Python unittest interpreter from the Codex review sandbox. Missing tools or provider authorization leave the exercise incomplete. No personal project folder can be selected.
- Supply all four process-local Antigravity fields described in [mixed-provider acceptance](mixed-acceptance.md). They are `BLACKBOX_AGY_MODEL`, `BLACKBOX_AGY_PROXY_PORT`, `BLACKBOX_AGY_EXPECTED_EXIT` and `BLACKBOX_AGY_UPSTREAM_PORT`. Never put credentials in these fields or issue reports.

The packaged connection policy checks the first-hop listener and the expected exit via the specified loopback proxy before either desktop launch. The first phase repeats this check immediately before pressing Start. The scheduler checks Antigravity again when launching its child and supplies that child's approved proxy and model. Codex retains its authorized environment. A successful probe verifies the observed proxy result at that instant. It cannot prove every future connection of an external CLI. The harness makes no system proxy, firewall, DNS or routing changes. The provider CLIs may maintain their own histories outside the disposable folder.

## Phase one — generate and inspect

From the source checkout run the following command with the new extraction and the verified executable digest.

~~~powershell
node acceptance/live_desktop.cjs --live-codex-and-agy --root 'D:\BlackboxQA\case-001\Agent Blackbox' --sha256 '<trusted-executable-sha256>'
~~~

The app must open the portable library beside the executable directory with manual startup and no previous projects. The exercise leaves Claude Code disabled, disables Gemini CLI if available, and enables Antigravity through Settings in that test library. It protects a new `duration` project containing only a synthetic `SPEC.md`. The harness checks both team buttons, swaps the assignment and switches it back before starting.

Antigravity owns `duration_tool.py`. A separate Codex process owns `tests/test_duration_tool.py`. A third read-only Codex process must review the assembled changes and provide passing test evidence. The harness observes task transitions through read-only desktop requests, checks the selected binaries against the reported running processes and requires observable overlap of both final authors. Each attempt must have the expected role. A missing observation, scope change, conflict, extra output or unverified review stops acceptance. The application retains its own task lifetime and failure policies.

The first phase opens both file diffs and exits without submitting a merge. It waits for activity to finish before requesting a normal app exit. An exit code of zero with `AWAITING_HUMAN_REVIEW` means only the inspection stage completed. The printed `review_digest` binds this package, private fixture identity, original snapshot, collaboration and exact proposed file digests.

Inspect these two complete copies in a plain text editor.

- `Blackbox Live Review\Review\duration_tool.py`
- `Blackbox Live Review\Review\tests\test_duration_tool.py`

Check the logic, imports, tests, command execution and filesystem access. Stop if the code is unsafe, the review is incomplete or the files changed. Preserve the original extraction and private review folder. Do not rename them or run generated code from a personal project.

## Phase two — approve one inspected run

Only after inspecting both files, reuse the exact root and executable hash. Supply the previously displayed review digest.

~~~powershell
node acceptance/live_desktop.cjs --live-codex-and-agy --root 'D:\BlackboxQA\case-001\Agent Blackbox' --sha256 '<trusted-executable-sha256>' --integrate '<reviewed-digest>'
~~~

This phase verifies the existing fixture, private storage identity, single Codex project and single ready run before reopening the app. It starts no new collaboration. It compares both file previews with the inspected bytes, checks the confirmation dialog for exactly two additions and confirms through the normal desktop button. It then verifies the unchanged specification, the two published hashes, the pre-merge backup, the saved post-merge version and a clean application exit. A final `PASS` applies only to this exercise. The reviewer provided the test evidence in its isolated copy. The harness does not execute generated code again on the host.

## Independent post-merge run

Review the two files yourself before executing them. Only use a trusted interpreter and a fresh isolated test environment. The [independent verifier](../acceptance/verify_desktop_merge.py) binds the original inspection digest to both process observations, the review attempt, the specification, the two candidate hashes and the confirmed integrated files. It copies the reviewed bytes to a fresh fixture, compiles both sources, runs the suite again, exercises the CLI and checks 24 additional inputs. It never starts a provider. The small Python audit hook does not isolate hostile code from Windows.

~~~powershell
python -I -S -B acceptance/verify_desktop_merge.py --root 'D:\BlackboxQA\case-001\Blackbox Live Review' --run-reviewed-code '<reviewed-digest>'
~~~

The CLI receipt must show a direct unittest discovery invocation with at least five executed methods matched to the target module. A relative `listed` receipt identifies observed module names. It does not independently prove the shell's current directory. The separate rerun checks the exact bytes that were integrated. Process references are derived from native process identities and creation times. A task merely displaying “running” cannot establish an overlap.

## Retain evidence privately

The sibling `Blackbox Live Review` folder holds `evidence.json` after phase one and `integration.json` after successful phase two. The printed report uses fixed status labels, file digests, task states and pseudonymous process observations. Raw commands, provider output, account paths, OS process IDs and proxy values are excluded. Keep the portable `UserData`, synthetic files, CLI history and review evidence private.

An `INCOMPLETE` result is not a successful acceptance. Check the current on-disk project before retrying, particularly if the merge confirmation was already submitted. A failed check does not authorize terminating providers or deleting any directories. Use a fresh extraction for a new generation attempt.
