# Independent acceptance

The Windows checks exercise a service process through the release-matched JSON-lines interface over private pipes. The runner uses the Python standard library and imports no application modules. Each run has fresh temporary projects, a synthetic user directory and an empty data directory. The public interchange format is the [continuity packet](protocol.md).

See [observed results and remaining gaps](acceptance-results.md), [recording performance](performance.md) and the [guest-only Windows procedure](vm-acceptance.md).

## Review a finished build without launching a provider

Open the [bilingual evidence page](verification.html) to see the recovery case, measurements and limitations. Each linked report contains only the public fields for that test. If you have the reviewed checkout, use the [read-only consistency checker](../acceptance/verify_evidence.py) for a single local comparison.

~~~powershell
python -I -B acceptance/verify_patch.py --self-test
python -I -B acceptance/verify_audit.py --self-test
python -I -B acceptance/verify_evidence.py --self-test
~~~

The first three historical verifiers check the fixed evidence sets for the 0.1.1 build, the revised 0.1.0 build and the earlier 0.1.0 delivery. Use `--match-source` only on the matching version. Each checker reads existing evidence. It cannot authenticate the author or recreate private inputs. See the [build and distribution checks](build-pipeline.md) to inspect the delivered bytes.

### Repeat the 0.1.2 boundary checks

~~~powershell
python -I -B acceptance/boundaries.py
python -I -B acceptance/privacy_roundtrip.py
node acceptance/ui_beginner.cjs
node acceptance/ui_pending.cjs
node acceptance/ui_requirements.cjs
~~~

Run the browser commands after the renderer build. These checks use synthetic inputs and controlled IPC. They do not launch providers. The Python checks cover local storage, session isolation, queue transitions and handoff filtering. The renderer checks cover stale picker grants, recovery confirmations, a busy timeline and review evidence on inactive projects. To check an upgrade, run `acceptance/upgrade_library.py` with `--transition audit-to-consent` or `--transition patch-to-consent` and supply the two exact local ZIPs with `--before` and `--after`. A new synthetic library is used.

A separate [four-process exercise](acceptance-results/windows-audit-mixed.json) ran on the Python service at `6ad0d77`. Its service source digest before and after execution matched the [packaged service](acceptance-results/windows-audit-packed.json). Only this new exercise's first Codex session was linked. The Antigravity handoff used the original practice request excerpt, module and next decision. The CLI route preflight cannot guarantee subsequent traffic. No private conversation, credentials, process IDs or work directories are in the published summaries.

The optional `--interrupt-test-worker` flag in [the mixed exercise](../acceptance/live_mixed.py) is restricted to a fresh practice directory. It holds the Windows process handle of the first test-writing Codex child created in the current experiment. The worker, role, command, working directory, process identity and simultaneous Antigravity peer must match before it can interrupt that one child. It never targets a preexisting terminal, network service or user project. A completed trial also requires a separately observed replacement, the original peer, an independent reviewer, two recorded attempts, pre-merge inspection and checked integration. Do not enable this for a normal exercise. The offline guard tests in [test_interrupt_fixture.py](../acceptance/test_interrupt_fixture.py) only evaluate synthetic boundary cases and never launch a provider.

The private fixture operator can compare the two original receipts with `python -B acceptance/verify_mixed.py <inspection> <integration> --require-lead`. After reading all three approved files and confirming the inspection digest, the operator can independently run `python -I -S -B acceptance/verify_mixed_build.py --root <exercise> --run-reviewed-code <digest> --expected-tests 5`. This executes approved code in a temporary copy. The child Python path contains only that copy for the imported sibling module. Never run it on untrusted code. [The first isolated attempt](acceptance-results/windows-audit-mixed-isolation.json) lacked the sibling import path. [The second attempt](acceptance-results/windows-audit-mixed-build.json) passed using the same bytes. The fixture stayed local.

To check a library transition, the maintainer needs both original portable archives recorded in [the upgrade test](acceptance-results/windows-audit-upgrade.json). On an isolated Windows test account run

~~~powershell
python -I -B acceptance/upgrade_library.py --before "<earlier portable ZIP>" --after "<audited portable ZIP>"
~~~

The runner verifies the embedded digests before unpacking the two service runtimes. It uses one fresh synthetic library and no personal project or agent. It verifies reading older history, refusing an older sensitive file, consent before selective restore, preserving another edit and reopening a safety backup. It does not remove secrets from the older library. Do not use private history as a fixture.

## Run individual checks

The [control coverage table](interaction-coverage.md) separates synthetic renderer checks from operations observed in a real process. Run the following checks without provider login. The browser checks require a local Chromium installation compatible with Playwright or a local Chrome installation. They use fresh offline contexts.

~~~powershell
python -I -B acceptance/verify_protocol.py
python -I -B -X utf8 acceptance/test_protocol_boundaries.py
python -I -B acceptance/verify_soak.py --self-test
python -I -B acceptance/verify_published_live.py --self-test
python -I -B acceptance/verify_published_live.py --current --self-test
python -I -B acceptance/verify_published_live.py --handoff-fix --self-test
python -I -B acceptance/verify_published_live.py --delivery --self-test
python -I -B acceptance/verify_delivery.py --self-test
python -I -B scripts/handbook.py
npm run ui
node acceptance/ui_states.cjs
node acceptance/ui_recovery.cjs
node acceptance/ui_selection.cjs
node acceptance/handbook.cjs
node acceptance/verification.cjs
node acceptance/ui_notice.cjs
~~~

The protocol exercise uses synthetic packets. Published-receipt checks validate relationships between historical reports without launching agents. The delivery self-test creates a synthetic file set in a temporary folder. To check a real local review directory, provide its directory name in place of `--self-test`. Pin `--commit` and `--sums-sha256` to trusted values obtained separately. The verifier reads the delivery without unpacking it. It cannot verify the identity of the person who built the executables.

## Check long runs

The [portable desktop procedure](ux.md) uses an independent executable hash and the package verifier's `tree_digest`. The service checks its own Python file set before and after the exercise. Bind a desktop report to its exact package report and compare each claimed duration to the requested duration. These checks catch inconsistent counters and missing evidence. They cannot authenticate the original measurements. Older service reports may lack an executable or source digest.

```powershell
python -I -B acceptance/verify_soak.py --service service.json --desktop desktop.json --package-report package.json --expect-seconds 5400
```

Use one of `--desktop` or `--service` for a single record, with `--package-report` for a portable desktop. Keep the raw reports local until they have passed privacy review.

## Reproduce

Use Python 3.13 and Git from the repository root. Choose a new report filename for each run. On a development machine, use `--no-faults` to skip intentional process interruptions, malformed-frame cases, one-shot access failures and the pre-launch argument probe. The source audit guard remains in place but skips loopback calibration.

```powershell
python acceptance/run.py --no-faults --report acceptance/results/check.json
python acceptance/check_release.py
```

Run the full fault-injection suite in a [disposable Windows guest](vm-acceptance.md) or isolated CI runner.

```powershell
python acceptance/run.py --report acceptance/results/full.json
python acceptance/run.py --stress-cycles 100 --report acceptance/results/interruptions.json
python acceptance/run.py --soak-seconds 5400 --files 1000 --report acceptance/results/idle-and-active.json
python acceptance/run.py --soak-seconds 5400 --active-throughout --files 5000 --report acceptance/results/active.json
```

For a packaged installation, supply the private Python interpreter shipped with the application.

```powershell
python acceptance/run.py --no-faults --packaged-python "<embedded-python.exe>" --report acceptance/results/package.json
```

Use `--scratch` to choose an existing parent directory on a local filesystem with hard-link support. The runner deletes only its own temporary tree. It supplies a minimal process environment with an empty home, isolated provider folders, no API or proxy secrets and quiet Git configuration. Every forced termination by `run.py` targets a service child it created. The runner never enumerates or closes other users' processes.

## Reading the evidence

| Case | Required observation |
| --- | --- |
| Initial protection | A new project gains a saved state containing both eligible UTF-8 files. Four private inputs stay excluded. If Git is installed, the fresh fixture branch is visible. |
| Private roots | Selecting a provider profile, credential folder, Git metadata directory or one of their private descendants as the root must fail without creating a project. |
| Pipe and library ownership | A second process cannot use the library. Duplicate keys, malformed UTF-8, isolated surrogates, non-finite numbers, deep nesting and oversize frames fail without terminating the service. The next valid request succeeds. |
| Concurrent projects | Two edited folders gain independent snapshots. Pausing one suspends new captures, resuming includes its pending edit. |
| Selective recovery | Before/after content and the original hash match the file. A stale preview, traversal path or missing confirmation prevents writes. A confirmed subset restores only selected files. A second restore recovers the safety backup. |
| Rescue into a new directory | With the original project still present, preview a historical copy. The complete copy must match all 43 protected files byte for byte, including 3 omitted from the visible path sample. Check both directories, including an empty one. Exclude private files and later edits. A missing confirmation, occupied destination or repeated approval must never overwrite a file. Reject destinations inside the protected workspace, registered profile or application library. |
| Rescue after loss of the original path | Move a paused, disposable project entirely inside the runner's fixture and reopen the service. Explicit read-only history and file inventory must still work. Save the same historical files into a fresh child directory without recreating the original. Place unrelated files at the old path and require that they remain inaccessible for in-place restoration. Recheck both the moved project and the new copy. |
| Consent and directory identity | A current file hash alone cannot authorize recovery. The process must have served a diff. A relaunch invalidates the old preview. Replacing the selected folder or the registered profile at the same path prevents reuse. |
| Local path handling | Unicode text, spaces, quotes, punctuation and leading dashes survive recording and restoration. Reserved Windows names, alternate streams, path traversal, aliases and external hardlinks stay out of scope. |
| Profile isolation | The same folder registered with two independent profile directories has separate project IDs, goals, event lists and exported packets. The actual project files are shared. Replacing a bound default or custom profile and linking another profile's exported log must be rejected. |
| Lifecycle | Archive pauses observation and preserves records. An active profile cannot be removed. Language preferences round-trip, and an unconfirmed provider launch produces no queued run. |
| Authorized transcript | A generated Codex-format log must match the selected project and profile. A user request and an assistant's unverified claim must remain distinct. Completing a partial JSON line adds one event without repeating earlier events. |
| More transcript formats | Synthetic Claude Code and Gemini CLI transcripts map tool commands, test output, errors and unverified claims separately. Private tool payloads and hidden thought fields must be absent from stored and exported data. |
| Antigravity boundaries | A new library keeps this experimental agent blocked by default. Project-only recording and export must preserve its identity. Unsupported profile selection and native transcript access must fail without contacting the provider. |
| Long history | Link a synthetic transcript containing 4,101 events after recording a local decision. The app must signal partial coverage, allow paging through unique retained events after detaching and restarting, and carry the original goal, early decision and latest progress in a bounded handoff with accurate omission counts. |
| Handoff | Generated English and Chinese Markdown and JSON pass export validation. Synthetic account markers inside local paths and email addresses must disappear. Unsafe fields, private files, alternate-stream paths, unsupported versions, ambiguous file aliases and unconfirmed imports leave existing events untouched. A confirmed import stores context and preserves source files. |
| Basic authentication and ordinary prose | A random encoded HTTP credential must stay out of both service streams, persisted data and exports. The request “Build a basic calculator.” must still survive event capture and both Markdown and JSON handoffs in either interface language. |
| Process interruption | Kill the service after an acknowledged note, relaunch it using the same data, check crash detection, previous records, paused state and renewed monitoring. After acknowledgement, clean shutdown and restart should clear the warning. |
| Desktop closure | Close the parent end of the pipe without a shutdown request. The next launch reports interruption and retains the checkpoint. |
| Windows request boundary | Intercept native resume before any provider starts. Inspect the Unicode Windows argument vector, working directory, selected profile and exclusion of synthetic key variables. Blocked or unconfirmed requests must never reach the launch boundary. |
| Temporary access failures | Deny a fixture read inside the source process, observe a visible error, release it and verify automatic observation resumes. Reject the second replacement of a two-file restore and verify immediate rollback. |
| Interrupted file operation | The source-only audit probe stops the child before the second of two replacements. The parent observes a mixed state, kills its child, then checks that a new service restores the exact pre-operation contents. A second interruption adds a late user edit and verifies it survives recovery. |
| Sensitive data and integrity | Unique runtime markers exercise ignored files, password assignments, provider tokens, notes and imported log text. Both service streams, exported material, on-disk journal bytes, SQLite rows and inflated content blocks are checked. Every SQLite database undergoes integrity and foreign-key checks. |

The source launcher checks [CPython audit events](https://docs.python.org/3.13/library/sys.html#sys.addaudithook) in the service. A loopback socket operation must be blocked before entering the OS. Any observed network attempt after calibration fails the test. Git is the only permitted child. Separate probes catch opens of selected credential containers and inject temporary access failures. The host firewall, DNS, routes and running providers stay unchanged. Audit hooks provide observations of supported events and cannot confine arbitrary native code.

For the Windows argument check, the runner creates **empty filename fixtures** in an isolated profile. The launcher checks the arguments presented to [subprocess.Popen](https://docs.python.org/3.13/library/subprocess.html) using [CommandLineToArgvW](https://learn.microsoft.com/en-us/windows/win32/api/shellapi/nf-shellapi-commandlinetoargvw), then interrupts the request. No test provider starts. Empty files do not establish that a CLI works. Packaged-interpreter runs launch the unmodified service directly and skip the five source-instrumented Windows checks and the socket probe.

## Stress and performance

The repeated-crash mode changes a set of 26 paths on each cycle, precomputes both acceptable complete project states and requests a restore. It kills the service immediately, after 250 ms, or at a seeded intermediate delay. On relaunch the acknowledged event and checkpoint must survive. The full tree must equal one of the two expected states, without mixed revisions or abandoned staging files. Actual OS scheduling determines the observed outcomes. Only the separate deterministic interruption case proves a crash happened between two file replacements.

The [performance run](performance.md) starts with the requested number of small modules plus one changing file. By default the first third measures idle observation and the remaining time measures periodic edits. With `--active-throughout`, three equal intervals include periodic edits. The runner changes the file roughly every fifteen seconds, waits for each new snapshot and checks the stored content against the exact value written. Measurements cover this process only and exclude Electron, Git and agents.

The source fingerprint is SHA-256 over sorted relative Python module names, a NUL separator after each name and the binary digest of each source file. Runs marked `frozen_source` relaunch a byte-for-byte copy throughout the test and recheck its digest on completion. `sources_unchanged_on_disk` compares the developer checkout at start and finish. A nonzero runner exit means the suite failed or could not complete. Dependent checks are marked `NOT_RUN` after the first failure. Reports omit source contents, user paths, secret values and raw diagnostics.

## Separately authorized live exercise

`acceptance/live_codex.py` is opt-in and may use the signed-in Codex account's quota. It is excluded from the ordinary acceptance run. Review its disposable task and proposed execution before authorizing a live exercise. The independent verifier only reads the resulting evidence file.

```powershell
python acceptance/verify_live.py --require-handoff "<live-evidence-folder>/evidence.json"
```

The checker expects distinct overlapping worker processes, a replacement worker after interruption, separate file ownership, a fresh reviewer with a matching parent and workspace receipt, an untouched source tree before confirmation, approved integration, content digests and passing build, unit, command-line and boundary checks. The handoff option additionally requires a distinct lead, a saved request, a brief recovered across a service restart, and evidence that a new decision reached the recipient's tests and running program. Use `--without-interruption` only for an explicitly uninterrupted run.

A worker PID seen again during an earlier review triggers a warning. The verifier requires an explicit intervening completion, a recorded unsuccessful review, a later review with a previously unused process ID, and a separate process and workspace check for that final reviewer. An unexplained overlap fails. The verifier reads the supplied observations and validates their consistency. It does not authenticate their provenance or execute the generated project. Multiple processes from one provider remain a same-provider test.

## Reading separate guest and mixed-provider reports

These commands only read existing reports. They never create a virtual machine, start a CLI, access an account or run generated program code. Keep the evidence on a private local disk.

```powershell
python -B acceptance/verify_guest.py '<guest-run>/report.json'
python -B acceptance/verify_mixed.py '<mixed-run>/evidence.json' '<mixed-run>/integration.json'
```

The [guest check](vm-acceptance.md) requires both UI runs, the complete set of named service checks, matching run markers, artifact digests, guest network observations and guest disposal. The [mixed-provider check](mixed-acceptance.md) requires a separate inspection receipt, an unchanged observation history, distinct concurrent implementation and test processes, a later independent review, a matching approval digest, integrated file hashes and four successful execution checks. It covers saved project metadata reaching a mixed team. It cannot identify who authored the metadata, prove the network path of a provider request or establish a native session resume.

For runs which requested the guest unit suite, the verifier also checks the unit input digest, account, module list, totals, errors, failures and skips. Use `--require-units` to reject a receipt lacking this optional suite. One specifically identified Git-dependent check may be skipped in a guest without Git. The verifier reports `PASS_WITH_SKIPS` in this case, with separate success and skip counts. Any other skip fails verification.

The guest verifier defaults to the full desktop criteria. Two narrower, mutually exclusive options cover Session 0 receipts.

- `--service-only` checks installation, service recovery and a later offline observation, which can come from the following verified unit phase. It records the original overall result and available error counts. Its best result is `PARTIAL`, with nonzero exit status. It cannot certify the overall guest run.
- `--headless` requires a separate run with no UI attempt, an explicit guest installation path, successful history seeding, uninstall, retention, reinstall and reopening of the saved records. A final offline check is mandatory. Even a passing headless report leaves standard user permissions, default installation paths and desktop UX unverified.

Add `--require-lead` when the claim includes work initially authored by a live Codex process. An ordinary metadata handoff fails this stricter check. A lead receipt also enables the additional checks automatically. The verifier requires a separate recorded process with a distinct identity, a preserved source module, a recipient brief recovered after service restart, an approval digest bound to the lead's file hash and a new decision reflected in both recipient tests and runtime output. Eligibility for native resume does not establish that resume occurred.

## Publication check

`acceptance/check_release.py` examines the Git index and objects reachable from local refs. It rejects private or generated filenames, unmerged entries, oversized objects and several high-confidence secret or user-path signatures. It reports identifiers and line numbers without printing matched values. For a local pre-commit scan use `--index-only`. Run the full scan after staging the release and again before publishing. A shallow clone can only verify the history it contains. Untracked archives and installed binaries require their own checks.

## Scope

The synthetic transcript proves parser and routing behavior for a known fixture. It cannot demonstrate a live provider login, agent completion, cross-model continuation or simultaneous agent execution. A killed service does not substitute for an operating-system reboot. The source socket guard covers the tested Python process, not arbitrary native code or another program. These checks do not alter provider accounts or purchase API access. Live CLI evidence, package installation, graphical interaction and user testing must be reported separately.
