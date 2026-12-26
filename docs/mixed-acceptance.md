# Live Antigravity and Codex handoff

This Windows exercise uses the source service and two existing signed-in CLI environments. It is opt-in, consumes provider quota and does not run in CI. It does not log in, supply API credentials, change a system proxy or intentionally interrupt any process. The default mode reads no conversation files. The optional Codex lead mode links only its own newly created synthetic session. Both services receive a disposable duration-formatter project. No existing user project is selected.

## Preconditions

- Use the repository source with its supported Python version on Windows. Use an existing, private local parent directory on drive D outside this checkout. The final exercise directory must not exist yet.
- The operator must have verified both native installations, `agy.exe` and `codex.exe`, and their existing sign-ins. Filesystem detection cannot establish entitlement or account readiness.
- Check the intended route separately before authorizing the exercise. The launching process must already have the four settings below. Never put login details or proxy passwords in these fields. Do not paste personal values into an issue or commit them to the repository.

| Environment field | Required meaning |
| --- | --- |
| `BLACKBOX_AGY_MODEL` | Explicitly approved Gemini model slug supported by the installed Antigravity CLI |
| `BLACKBOX_AGY_PROXY_PORT` | Local guarded HTTP proxy port |
| `BLACKBOX_AGY_EXPECTED_EXIT` | Approved public IPv4 address to check through that proxy |
| `BLACKBOX_AGY_UPSTREAM_PORT` | Independent first-hop listener on loopback, different from the guarded port |

The preflight checks the upstream listener and asks an external IP-check service for the exit through a local HTTP CONNECT tunnel. The application checks the policy again when launching Antigravity. A successful check establishes the observed proxy result at that moment. It cannot prove the path of every later third-party CLI connection. Codex keeps its authorized environment. If the route is uncertain, leave the exercise unstarted.

## First invocation

Run from the source root. Replace the example directory with a fresh child of the approved scratch location.

```powershell
python -B acceptance/live_mixed.py --live-codex-and-agy --work 'D:\BlackboxQA\mixed-001'
```

1. The harness creates a private, separate project and state library. The only initial project file is `SPEC.md`, containing the same request as `live_codex.REQUEST`. No implementation or tests are supplied.
2. The Codex-associated project receives a random decision in its recorded next steps. The original source tree never contains that value before integration. The service closes and reopens, prepares an English handoff for Antigravity and checks the exact goal and decision against the synthetic specification.
3. The service receives the reviewed text through its real `handoff` operation. The explicit target is Antigravity and the authorized partner is Codex. Antigravity owns `duration_tool.py`. A separate Codex worker owns `tests/test_duration_tool.py` and may add `tests/__init__.py`. A fresh read-only Codex process reviews their assembled changes. The harness does not approve substituting a different provider for any role.
4. The source process observes actual child launches, verifies the executable image and scheduling workspace, and samples Windows process identities using PID and creation time. It requires the final two producer attempts to overlap and the reviewer to be distinct and start after their completion. Missed observations leave the exercise incomplete.
5. The initial run checks that all proposals are additions with no conflicts. It compares the service previews, review-copy bytes and proposal hashes. The random decision must be present as a constant in the implementation and cited in the tests. No original project file has been replaced at this point.

The default mode demonstrates a handoff from saved project metadata followed by mixed-provider work. The optional mode below adds an earlier, separately observed author. Both continue via structured context in fresh sessions.

## Optional first milestone from Codex

Adding `--codex-lead` authorizes another live Codex invocation, a scoped read of the session it creates and the sharing of a short synthetic request excerpt with the recipient team. Use a new directory. Keep this flag on both invocations.

~~~powershell
python -B acceptance/live_mixed.py --live-codex-and-agy --codex-lead --work 'D:\BlackboxQA\lead-001'
~~~

1. After checking the route, the harness launches a distinct Codex process in an empty fixture. The only permitted starting file is its newly authored `units.py`. The source must contain just the two required integer assignments and an optional module docstring. The full goal stays in the journal.
2. The harness uses the exact new session UUID in the expected date folders. Blackbox verifies project and account scope, records the synthetic request, confirms native eligibility and unlinks the log. No other session is selected. A missing record or mismatched scope stops the exercise. The harness waits for the lead to exit naturally.
3. A fresh journal decision is added after the lead exits. After restarting the service, the harness checks the reference to the recorded Codex request and shares only its first sentence alongside the goal, decisions and file history. It omits command output and obsolete instructions for the first author.
4. Antigravity must import and reference both constants from the first milestone. Independent Codex tests and the implementation must include the same recorded decision. Process observations must distinguish all three recipients from the first author. The reviewer copy must preserve the lead file byte for byte.
5. Stop at inspection and read every file, including the preserved lead file. The approval digest includes the lead file hash as well as the proposal hashes and brief digest. Only after approval will the harness check the journal value at runtime and run the independent build checks.

Use the following commands only after the inspection described below. The verifier reads existing receipts and requires the lead evidence.

~~~powershell
python -B acceptance/live_mixed.py --live-codex-and-agy --codex-lead --work 'D:\BlackboxQA\lead-001' --integrate '<reviewed-digest>'
python -B acceptance/verify_mixed.py --require-lead 'D:\BlackboxQA\lead-001\evidence.json' 'D:\BlackboxQA\lead-001\integration.json'
~~~

## Inspect and explicitly approve

The first invocation writes `evidence.json` and prints the relative review folder, file list and approval digest. Its successful inspection stage still has `passed: false`. Review the complete contents of every listed file in a plain text editor. Check imports, subprocess calls, filesystem access, top-level statements, test logic and any optional test package initializer. Approval permits running generated Python code locally. Stop if the changes are unexpected or unsafe.

The following command is exclusively for an already inspected run. Supply the printed 64-character digest.

```powershell
python -B acceptance/live_mixed.py --live-codex-and-agy --work 'D:\BlackboxQA\mixed-001' --integrate '<reviewed-digest>'
```

The second invocation verifies the fixture registration and review evidence, recomputes the approval digest, and submits both the approved preimages and postimages for all files. It refuses existing destinations, additional project files, changed previews and unexpected paths. The application takes its normal safety backup. The harness then rechecks the published bytes before calling `live_codex.verify_build` for compilation, unit tests, CLI output and boundary values in this synthetic project only.

## Reading the outcome

- `evidence.json` contains role transitions, process observations, file digests and the independent review outcome. It omits raw prompts, command output, provider session IDs, route values and local installation paths.
- `integration.json` records the separate approval and execution outcome. Only `stage: complete` with `passed: true` represents completed acceptance. A nonzero exit or an earlier stage is incomplete.
- The harness does not issue stop, kill, retry or login commands. Normal scheduler time limits and failure handling still apply. If an observation fails, it waits for active work to conclude before closing the service. Use a new exercise directory for a new attempt.
- Keep the private state library and workspaces local. They can contain the generated source, provider output and operational metadata. Inspect even the compact evidence before sharing it.

After both stages, independently cross-check the two existing receipts. The verifier reads the recorded process identities, times, exact reviewed paths, conflict count, approval digest and build results without starting an agent.

~~~powershell
python -B acceptance/verify_mixed.py 'D:\BlackboxQA\mixed-001\evidence.json' 'D:\BlackboxQA\mixed-001\integration.json'
~~~
