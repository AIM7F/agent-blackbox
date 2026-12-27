# Windows recording performance

## 0.1.4 · Windows recorder, disk use and save intervals

[One-hour run](acceptance-results/windows-move-soak.json) · [Independent checks](acceptance-results/windows-move-soak-review.json) · [Runtime comparison](acceptance-results/windows-move-runtime.json)

The service came from the exact portable ZIP in this release. The lab verified its SHA-256 and recorded a manifest of all 66 runtime files. Only the recording process was measured. UI and tray checks are separate. A disconnected Windows Sandbox with 2,304 MiB of guest memory used a synthetic 5,001-file project. Polling and scheduling time contribute to observed delays.

| Observation | Result |
| --- | ---: |
| Requested / observed seconds | 3,600 / 3,602.211 |
| Verified saves / process samples | 221 / 1,509 |
| Slowest observed save in seconds | 3.598 |
| CPU seconds / share of one logical core | 302.422 / 8.395% |
| Peak sampled process working set | 37.82 MiB |
| Final measured data on disk | 5,224,792 bytes |

[Storage fixture](acceptance-results/windows-move-storage.json) used 48 text files. Twelve explicit saves of unchanged files held the block count at 48. Library size went from 512,000 to 528,384 bytes. After 24 distinct one-file edits and a return to the original, all 38 versions and 72 blocks were checked. Final size was 741,376 bytes. This is one fixture. File history, separate projects, dependencies, task workspaces, recovery copies and build folders can all consume space.

[Repeated time stamps](acceptance-results/windows-move-rapid.json) and [spaced writes](acceptance-results/windows-move-spaced.json) covered 60 and 5 writes respectively. Each test read back the expected bytes. Autosave groups changes. It cannot preserve data overwritten between scans. Save explicitly before a risky operation.

**中文说明**　5,001 个测试文件在一小时内核对 221 次保存，最慢一次 3.598 秒。最高采样工作集 37.82 MiB，平均占一个逻辑核心的 8.395%。计时使用本次交付的便携包，已核对其摘要及服务文件。另有 48 个文本文件连续手动保存 12 次，内容块没有增加，记录库增加 16 KiB。协作和恢复副本不计入这项测量。运行环境未涉及账号、远程服务、整机重启或断电。

## 0.1.3 · Packaged service under continuous edits

[Raw observations](acceptance-results/windows-archive-soak.json) · [Independent checks](acceptance-results/windows-archive-soak-review.json)

A disconnected 4 GiB Windows Sandbox ran the recording service extracted from the 0.1.3 portable release. Each of the three phases used a synthetic directory with 5,000 files plus one changing file. The harness waited between edits, requested history and compared the saved version to the expected contents. The initial scan is separate. No editor, renderer, agent account or external service participated.

| Observation | Result |
| --- | ---: |
| Requested duration / observed phases | 3,600 / 3,603.047 seconds |
| Verified writes / service samples | 221 / 1449 |
| Slowest recorded save observation | 29.882 seconds |
| Service CPU time as a share of one logical core | 11.711% |
| Highest sampled working set | 37.69 MiB |
| Final test data on disk | 5,220,696 bytes |

A readback includes polling and scheduling delays. Sampled memory can miss peaks. The CPU figure uses one core, excluding the desktop, the test client and the OS. The test does not exercise rapid concurrent edits, a full workday, power loss or a real provider. Earlier interrupted and successful trials below remain independent.

**中文说明**　在断网沙盒中，0.1.3 便携版的记录服务对 5,001 个测试文件持续运行一小时，逐次核对了 221 次自动保存。最慢一次从写入到观察到保存用时 29.882 秒。采样工作集最高 37.69 MiB，平均约占一个逻辑核心的 11.711%。没有计入桌面窗口和测试工具，也未测整日运行或真实断电。

## Additional interrupted trials · retained for comparison

The desktop harness samples a live portable process. The service harness requests blocking history and file previews over private pipes. Those requests differ from the optional short-wait timeline polls in the renderer. The 125 ms lock wait applies only to an opted-in history or event request. It does not guarantee a full response, a completed scan or a file preview within that time.

| Version and evidence | Requested | Observed before interruption | Limitation |
| --- | --- | --- | --- |
| [0.1.0 revised service](acceptance-results/windows-audit-service-preview-interrupted.json) | 8 h | 93 verified changes | A preview exceeded 30 seconds. A late reply arrived during shutdown. |
| [0.1.1 service](acceptance-results/windows-patch-service-interrupted.json) | 8 h | 198 verified changes to a project with 5,001 files | A history request took 30.869 seconds. The tester still observed a running child and reader. A reply arrived during shutdown. |
| [0.1.1 portable desktop](acceptance-results/windows-patch-tray-interrupted.json) | 2 h | 101 confirmed saves and 203 samples | A gap in desktop sampling invalidated the trial. The receipt does not establish that a change was lost. |

Both 0.1.1 trials overlapped the launch of a Windows Sandbox. Timing alone cannot identify the cause. The software, its scheduling and the host are all possible contributors. These observations cannot establish how long the next write took, whether it persisted, or whether the intended hours of operation were stable.

**中文说明**　0.1.0 后续服务测试在第 93 次回读后出现预览超时。0.1.1 分别在确认 198 次服务写入和 101 次托盘保存后中断。服务进程仍在运行且迟到的回复可见，不足以证明数据完整。这些记录均未计为通过。

## Post-audit desktop · ad0d2f9

[This separate portable run](acceptance-results/windows-audit-desktop-120.json) left the updated program in the Windows tray for 7,200.017 seconds with one practice edit every 30 seconds. All **240 writes** matched the saved contents. The [receipt checker](acceptance-results/windows-audit-desktop-120-review.json) compared the executable and three 152-file inventories with the [revised package](acceptance-results/windows-audit-package.json). It confirmed two clean exits, reopening, canceling an operation without a write, selective restore with backup, then recovery to a new location after moving the fixture. Native folder selection was automated. No AI tool was requested.

| Observation | Measured value |
| --- | ---: |
| Save latency, median / 95th percentile / maximum | 2.050 / 2.072 / 2.149 seconds |
| Samples / longest gap | 481 / 15.014 seconds |
| Mean of 480 Electron CPU intervals | 0.1783% |
| Highest sampled sum of Electron working sets | 452,136 KiB (441.54 MiB) |
| Growth of the test library / total UserData including the library | 1,173,144 / 7,968,935 bytes |

These memory figures are working sets of multiple processes. They may count shared pages more than once and exclude the service and agents. The peak and total application-data growth were higher than in the earlier desktop run. The two observations cannot establish a cause, sustained growth or a leak.

**中文。** 修正版在系统托盘连续运行两小时，240 次修改逐次回读成功。95% 的确认延迟不超过 2.072 秒，最慢 2.149 秒。桌面进程合计工作集采样峰值为 441.54 MiB，可能重复包含共享内存。此项没有计入记录服务或编程代理。

## Five interrupted service runs · 2026-12-27 UTC

**Five failures retained.** Each test used an independent library of 5,001 generated files on the same Windows computer. All five reached the 30-second deadline for a `history` reply. The timestamps below are the times the harness finished, including cleanup. They do not establish the exact time the service became slow.

| Tested service digest | Requested | Last verified write | Harness finished, UTC |
| --- | ---: | ---: | --- |
| [5626b34c, revised](acceptance-results/windows-audit-service-interrupted.json) | 8 h | 474 | 07:19:37 |
| [2b41a043](acceptance-results/windows-delivery-service-interrupted.json) | 12 h | 1,669 | 07:20:39 |
| [unrecorded in this build](acceptance-results/windows-upgrade-service-interrupted.json) | 12 h | 2,268 | 07:19:37 |
| [7f1532a7](acceptance-results/windows-handoff-service-interrupted.json) | 16 h | 1,991 | 07:20:39 |
| [5cfafff0](acceptance-results/windows-verified-service-interrupted.json) | 16 h | 2,107 | 07:19:37 |

The last confirmed edit was read back byte for byte. The subsequent edit and final integrity scan remain unverified in each case. These counts are excluded from completed runs. A shared system stall, a slow scan and a delayed response reader are possibilities. No cause was isolated.

The original harness at `cdcd17e` evaluated a complete line in [client.py](../acceptance/client.py). A late reply could be mistaken for the reply to shutdown. [run.py](../acceptance/run.py) assigned the same cleanup warning to a mismatched reply, a timeout and a broken pipe. The warning provides no proof of a prior service crash. Stderr counts could be incomplete if closing failed. The follow-up harness keeps failed requests failed, drains a matching late frame during shutdown, reports who initiated forced cleanup and records scheduling gaps. No provider or real project was involved.

**中文。** 修正版试验在第 474 次核对保存后发生查询超时。同期其他四组也超时。最后一笔写入是否已保存、测试端是否延迟及服务是否自行退出均未查明。两小时托盘试验的成功记录另计。原报告保留，失败次数不由重跑覆盖。

## Long service runs on 5,001 generated files

Each row links the original run and its independent consistency check. The rows cover different revisions tested concurrently on a shared machine, with no provider, live user data, forced interruption or system network changes. Each run used a new service process and a separate folder. Only the Python recording process is included. Keep the results separate from the tray measurements.

| Service build | Python SHA-256 prefix | Reviewed duration | Writes confirmed by reading stored bytes | Samples | Slowest observation | Mean CPU, one core | Peak working set | Library growth in bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [09ced0c](acceptance-results/windows-verified-workday.json) | e292a55e6e | [8 h](acceptance-results/windows-verified-workday-review.json) | 1,774 | 12,382 | 12.167 s | 5.150% | 39.52 MiB | 5,519,704 |
| [Early candidate 02](acceptance-results/windows-workday.json) | unrecorded | [8 h](acceptance-results/windows-workday-review.json) | 1,772 | 12,393 | 5.042 s | 5.156% | 38.97 MiB | 5,519,704 |

The [09ced0c service](acceptance-results/windows-current-packaged.json) had 95th-percentile observation times of 2.563, 2.515 and 2.516 seconds in three successive phases. Its slowest write took 12.167 seconds to confirm. These records cannot identify the cause of this outlier. The early candidate did not record a backend source digest.

The service tests write one file periodically and wait to see its new contents in history. Shorter edits between scans may coalesce. The reported high-water mark includes startup. Library growth is the final sampled size minus the initial size measured after first protection. The backend digest covers only the Python source tree. It cannot prove which installer or desktop binary produced the observation.

## Earlier Windows desktop · 57c8240

The [two-hour packaged desktop exercise](acceptance-results/windows-delivery-desktop-120.json) ran in the tray from 2026-12-26 23:58 UTC. All **240 of 240 edits** were present in their corresponding saved versions. In [independent receipt checks](acceptance-results/windows-delivery-desktop-120-review.json), all three 152-file inventories matched the [reviewed portable build](acceptance-results/windows-delivery-package.json). The application quit cleanly twice. After the first exit, the driver reopened the same history, canceled a proposed write, restored just the intended file, checked the safety backup, moved only the fixture and recovered the original version to a fresh destination.

| Observation | Measured value |
| --- | ---: |
| Background duration | 7,200.034 seconds |
| Save latency · median / 95th percentile / maximum | 2.049 / 2.080 / 2.112 seconds |
| Health samples / longest gap | 481 / 15.015 seconds |
| Mean of 480 Electron CPU intervals | 0.1845% |
| Highest sampled sum of Electron working sets | 394.41 MiB |
| Growth of the library / total UserData including library | 1,173,144 / 3,143,207 bytes |

The desktop fixture was deliberately small. Polling granularity contributes to save latency. Electron CPU and memory figures exclude the separate Python process. Shared pages may be counted more than once. This is RAM, not dedicated video memory. The fixture used no live model account.

中文摘要。交付版在托盘内实测两小时，每 30 秒改一次练习文件，240 次都在相应版本中读到。95% 的保存延迟不超过 2.08 秒，最慢 2.112 秒。程序重开后的取消、选择性恢复、备份和异地另存均通过。桌面端内存峰值是多进程采样值，后台服务另行计量。

## Earlier source benchmarks

In the [90-minute active run](acceptance-results/windows-soak-active-90.json), the recording service saved **336 of 336 edits** to a 5,001-file fixture. Each stored version matched the bytes written. The service averaged 4.317% of one logical processor and reached a 34.30 MiB peak working set. One save took 5.480 seconds to observe. These results cover one development revision of the recording service and exclude Electron and agent processes.

On 2026-12-26 a 5,001-file fixture took **10.530 seconds** from the protection request to the first confirmed snapshot on a build with four agent adapters. An earlier single-reader build took 49.178 seconds. The first tested bounded-reader build took 7.958 seconds. These are individual development runs on one shared host. They do not predict first-save times for another repository.

## Incomplete portable restart on 09ced0c

In a [separate 90-minute run](acceptance-results/windows-portable-current-90-incomplete.json) the tray app verified 180 edits in 5,400.013 seconds and quit normally once. **The full trial failed.** Before relaunch, the strict application inventory check stopped at an unexpected empty directory, `NVIDIA Corporation/umdlogs`. A post-test read compared all 152 file paths and content hashes, including the portable marker, with the [matching package](acceptance-results/windows-current-package.json). The digest was unchanged. This does not identify which process created the empty directory. The test did not reach its relaunch, restore or rescue checks.

Later trials use a new empty working directory for each launch and explicitly assign the shared application-data environment variables to the disposable fixture. This adjustment applies only to the test process. The inventory still rejects unexpected empty directories.

## Earlier packaged runs

Two 90-minute tests ran concurrently on December 26. The [portable application](acceptance-results/windows-portable-soak-90.json) and [embedded service](acceptance-results/windows-packaged-soak-90.json) used separate generated projects. The [receipt check](acceptance-results/windows-soak-pair-review.json) covers measured intervals, process statistics and recovery checks. This desktop receipt identifies the executable, without a complete tree digest. The earlier service receipt has no independent source fingerprint. The tests predate the saved-only file viewer.

| Trial | Verified edits | Latency | Resource observations |
| --- | ---: | --- | --- |
| Desktop in the tray | 180 over 5,400.031 s | Median 2.047 s, 95th percentile 2.075 s, maximum 2.108 s | 361 samples. Mean Electron CPU reading 0.1914%. Highest sampled sum of working sets 451.32 MiB. Library growth 889,080 bytes. |
| Separate service with 5,001 files | 334 over 5,401.960 s | Maximum 2.633 s | 2,339 samples. Mean 4.933% of one logical processor. Process high-water working set 38.06 MiB. Final data 5,682,160 bytes. |

The desktop quit cleanly twice. On reopening it found the last saved edit, restored a chosen file while keeping the others, and copied out a version after the original folder moved. The app metrics omit Python and may count shared pages in more than one process. The GPU process number is host RAM. Read the two CPU measures separately. Neither trial involved a provider or a live customer project.

## Test host and method

| Item | Observed configuration |
| --- | --- |
| System | Windows 11 x64, build 10.0.26300 |
| CPU | Intel Core i5-13400F, 10 cores and 16 logical processors |
| Memory | 31.81 GiB reported physical memory |
| Storage | Local fixed NTFS volume |
| Runtime | CPython 3.13.15, service in its own process. Network controls depend on the test. The timed packaged runs inject no network restrictions. |
| Load | Shared development machine with other test and build work. No exclusive CPU reservation, cache flush or antivirus exclusion. |

The [independent runner](acceptance.md) creates a temporary source tree on the local volume. It writes 50 modules per directory and one changing file. All modules have different first lines and 100 identical short comment lines. The 5,001-file initial tree contains 5,063,900 bytes. The smaller 1,001-file tree contains 1,011,900 bytes. Neither fixture has a Git repository or linked transcript. The repeated text compresses well and understates storage requirements for less repetitive projects.

First protection starts after fixture creation and service startup. CPU deltas and periodic memory samples begin after the first successful snapshot. The Windows high-water mark covers the service's entire lifetime, including startup. The runner reads [GetProcessTimes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesstimes) and [process memory counters](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters_ex) from the service child. CPU percentages use one logical processor as 100%. Working-set measurements are in MiB. Sampled storage totals include application databases and journals. They exclude source files, allocated filesystem overhead and the application package.

Process and storage samples normally occur every two seconds. Waiting for an autosave extends the sampling interval. Snapshot discovery polls the service every 0.5 seconds, so the observed delay includes polling time. The measurements exclude the desktop shell, Git, independent agents and the test harness. They cannot establish total desktop resource use.

## Initial scan investigation

The [first run](acceptance-results/windows-scale-first-timeout.json) exceeded the test client's 30-second response deadline. The next diagnostic allowed up to 240 seconds for this benchmark's initial protection call only. The service completed the scan before that deadline. A subsequent service build introduced bounded parallel file reads. Each completed short run observed 30 seconds idle and 60 seconds of periodic edits after the first snapshot.

| Run | First save | Idle CPU | Editing CPU | Working-set high-water mark | New snapshots | Slowest observed save | Final data |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Earlier reader](acceptance-results/windows-scale-baseline.json) | 49.178 s | 1.771% | 2.187% | 32.64 MiB | 4 | 2.017 s | 3.25 MiB |
| [Bounded reader](acceptance-results/windows-scale-tuned.json) | 7.958 s | 1.875% | 1.432% | 32.40 MiB | 4 | 2.019 s | 3.18 MiB |
| [Later four-adapter build](acceptance-results/windows-scale-four-agents.json) | 10.530 s | 1.875% | 1.719% | 35.53 MiB | 4 | 2.028 s | 3.59 MiB |

All 5,005 content blocks in each completed short run inflated successfully and both databases passed integrity and foreign-key checks. The first two completed runs counted snapshots. The last run also compared each new snapshot to what the runner wrote. The earlier reader ran while the checkout changed. The other two runs used frozen copies of their measured Python source. No model was launched in any of these workloads.

## Ninety-minute observations

The [1,001-file run](acceptance-results/windows-soak-90.json) used an earlier service revision. A single process ran throughout while the development checkout changed. The service used 26.9375 CPU seconds over 5,400 measured seconds, equivalent to 0.499% of one logical processor. Peak **sampled** working set reached 27.55 MiB and final data occupied 1.98 MiB. Two databases passed integrity and foreign-key checks, with 1,228 content blocks successfully decompressed.

| Fixture and interval | Samples | CPU seconds | CPU | Saves observed | Longest observed delay |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1,001 files, first 30 min idle | 902 | 4.6875 | 0.260% | 0 | N/A |
| 1,001 files, next 60 min editing | 1,585 | 22.2500 | 0.618% | 227 | 3.052 s |

This earlier runner checked that edits produced new snapshots. It did not compare each saved file to the exact edit. Its report identifies the starting source tree and records the checkout change. The service was not relaunched during the measurement.

The [5,001-file run](acceptance-results/windows-soak-active-90.json) used a frozen source copy with the bounded reader. The program checked the copy's digest on completion. Changes to the development checkout did not enter the running copy. Initial protection took 5.685 seconds, followed by 5,400.003 seconds of periodic writes. Each interval contained 112 edits. Every checked snapshot returned the expected content, and the final snapshot ID of each interval still matched its last verified save.

| Elapsed | Samples | CPU seconds | CPU | Median delay | 95th percentile | Longest delay | Final working set | Final data |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0–30 min | 786 | 71.0625 | 3.948% | 2.028 s | 2.385 s | 2.619 s | 31.66 MiB | 3.98 MiB |
| 30–60 min | 779 | 82.2500 | 4.569% | 2.122 s | 2.569 s | 4.082 s | 29.59 MiB | 4.42 MiB |
| 60–90 min | 771 | 79.8281 | 4.435% | 2.083 s | 4.236 s | 5.480 s | 29.41 MiB | 4.91 MiB |

Total CPU time was 233.1406 seconds. Private committed memory started at 18.28 MiB, reached 22.00 MiB at the second interval boundary and ended at 21.50 MiB. Data grew from 3.15 MiB to 4.91 MiB. After clean shutdown, two databases passed integrity and foreign-key checks. The independent scan inspected 16,019 rows and inflated 5,337 content blocks. The service wrote no diagnostic lines to standard error.

The last interval had a higher 95th percentile delay. Other builds and tests were running, and the two 90-minute runs overlapped. The measurements cannot separate host load from service behavior. They do not establish a latency guarantee or exclude slower growth in a much longer run. The two fixtures also differ in size and service revision, so the idle and active CPU figures cannot isolate the effect of periodic edits alone.

## Reproduce

Use a fresh report name for each run and a local temporary directory with enough free space. Run the commands from the repository root.

```powershell
python acceptance/run.py --no-faults --soak-seconds 90 --files 5000 --report acceptance/results/scale.json
python acceptance/run.py --no-faults --soak-seconds 5400 --files 1000 --report acceptance/results/idle-and-active.json
python acceptance/run.py --no-faults --soak-seconds 5400 --active-throughout --files 5000 --report acceptance/results/active.json
```

The current checkout reproduces the workloads with its current service and harness. Some early receipts lack a service digest. A full 24-hour session, a multi-gigabyte repository and a Windows restart remain unverified.
