# 多代理协作 / Agent collaboration

## 从需求到合并

调度器只根据明确的交接操作启动交接。在普通需求里提到“已确认的交接材料”不会让旧目标替换本次要求。重新授权旧队列时，会从当时的文件清单、目标和本次确认的文字重算工作计划。若原计划或任务范围不再匹配，队列保持暂停。若摘要意外变空，但队列中保留历史授权标记、交接要求或记忆提示，也会拒绝继续派发。普通新任务仍可不附摘要。请查看原有副本，再按当前需求启动新任务。

**交接与普通协作的权限不同。** 在交接中勾选 Codex 仅授权它负责测试和审查。如果开发方离线，系统在原环境重试，跨角色改派需要额外操作。普通协作的离线任务可以转给其他已选服务商。需要指定线路的反重力任务和已部分合并的任务不会自动转派。触发额度限制时不使用换账号的办法继续执行。审查方收到变更内容和执行次数统计。完整的本地命令记录不会作为审查回执再次转发。工程文件和已授权的摘要内仍可能包含命令内容。

选中一个正在保护的工程，输入需求，选择愿意分享该工程的代理环境，然后点击**启动协作**。一个已授权的 CLI 可以同时运行两个独立任务。执行过程中可能消耗所选服务商的额度。应用本身的本地记录、快照和恢复功能无需模型或额外 API。

1. 本地调度器先保存版本，提取工程语言、需求片段、文件名、公共接口和验收要求。它会针对修复、重构、性能或新功能调整工作说明。可在需求中直接写明函数名、期望行为和测试框架，避免并行工作时出现理解偏差。
2. **开发**和**测试**分别在独立目录里运行。开发负责实现和文档，测试负责测试文件和夹具。两方都收到相同的需求、接口约定和已授权的工程摘要。只有快照覆盖的文件进入副本。本地依赖目录、凭据和 Git 元数据均排除在外。
3. 两方完成后，调度器组装第三份副本，交给单独启动的只读审查代理。它需要核对实际文件、确认所有变更路径，并提供可观察的测试运行证据。若选择了 Codex，调度器优先使用它执行审查。审查与开发可以使用同一种模型，但各自有独立进程和工作目录。
4. **审查通过**后仍需查看文件差异、选择文件并明确确认。程序会再次检查当前内容，先做备份，然后才写入原工程。若只选一部分，测试证据仅适用于审查时的完整组合。使用时间线可查阅安全备份和合并后的版本。

从交接页启动时，调度器会从中英文摘要中提取原始目标、下一步、公共接口和当前快照内仍存在的文件。历史信息在工作说明中标为待核对线索。命令记录、导入的备注和代理自述不会自动变成任务或通过证据。仅使用本次选择的本地代理，不会额外调用在线规划服务。

Antigravity CLI 和 Gemini CLI 是分别授权的两种工具。Antigravity 只使用默认环境，可在混合团队中负责开发或测试。若已指定本地出口策略，发起任务前须通过该策略，失败时停止相应任务。子进程的代理配置只适用于本次启动。队列只记住哪些设置必需。重启后如缺少原本必需的设置，相应代理无法继续启动。应用不会修改系统代理，启动前的检查也无法证明后续每条连接的出口。Antigravity 的命令结果若没有明确的数字退出状态，自动审查保持未核验。

## 证据和保存状态

新协作默认只取本次需求和保护范围内的工程副本。历史摘要需要单独选择，确认前可删减。选择的摘要固定在本次草稿，不会在提交时用最新历史覆盖。更换成员或离开编辑页后需重新附加。已启动的协作保留原授权材料，新版不会改写已保存的上下文。

只有审查进程完成后才记录本轮一致性摘要，把运行、分工、尝试、候选文件内容、基线和执行证据关联起来。它能发现记录之间的不一致，不能充当外部认证。旧版未合并的批准如果无法绑定这些记录，将要求重新审查。部分已经合并时，只能让审查进程复核未变的成果，两次之间文件漂移会阻止继续。无法确定原负责环境的旧队列需要明确重新指派。

Python 测试文件发生变动时，审查需要一份完整的详细输出。程序对照变动的模块名、实际通过的方法和数量。遇到无关的测试目录、重复方法凑数、丢失命令事件或测试记录不完整时，保持未核验。单纯显示长文件导致的截断有独立标记。只有识别出的成功读文件操作可从证据里排除，不能用截断的测试输出批准合并。

审查记录中的 `listed` 表示相对路径与详细测试名称相符，`absolute` 表示测试目标也显式指定了本次副本下的绝对路径。两者都依赖工具提供的事件，无法证明任意程序的内部行为。当前额外的逐模块核对只覆盖支持的 Python unittest 和 pytest 格式。其他测试框架采用通用命令、退出状态与结果核对。改名、删除测试或自定义运行器可能需要人工接管。

如果界面显示结果暂未保存，先留在应用中并检查存储空间。完成结果在进程内保留，读取状态时会重试写入。写入成功前禁止重复调度。恢复后如有待办任务，请核对后再继续。断电或强行退出仍可能丢失未写入的结果。原有资料库不会因为显示了进度就被当作已经写入。

## 遇到中断

已附上的历史正文、原始需求、工程版本和接收环境由同一份确认记录关联。旧任务中的非空历史若缺少这项记录，或内容已变化，必须先在本机重新核对。只在打开预览后才能确认，切换记录、再次预览、内容改变或重开软件后，旧预览不能用于下一次授权。确认后仍需单独继续任务。关闭窗口不会清除已确认材料。旧版自动改派在错误环境中产生的未核准草稿保留在本机，重新安排工作时不会把它们当作上一次授权的草稿。

| 状况 | 可采取的操作 |
| --- | --- |
| 有一方中断 | 另一方仍可完成。调度器对连接中断或异常退出最多自动再尝试一次。已选的其他服务商可用于连接故障转交。额度和登录错误将停止相关任务。 |
| 暂停或停止 | 结束受管子进程，保留目录和队列。继续时创建新副本，并带入验证通过、符合任务范围的部分修改。中断时的删除操作需要重新核对。 |
| 软件异常退出或系统重启 | 重新载入已保存的任务、依赖和成果。未完成的工作保持暂停或停止，选择继续才会再次调用代理。 |
| 越界改动或冲突 | 展开任务选择人工接管，在该任务的独立副本里处理问题后提交，或只重试受影响的一方。原工程同时被修改时，其变更路径会阻止对应文件合并。请在当前工程上启动新的协作，重新核对差异。 |
| 审查要求修改 | 修正相应任务，或将其分给已授权的代理。调度器会使旧审查结果失效，并重新审查最新组合。 |
| 测试证据不足 | 查看审查任务的命令记录。选择支持只读运行测试和报告退出值的已授权代理重试审查。无法核实的成果可在独立副本中检查，自动合并入口会保持关闭。 |
| 合并中断 | 重启后只核对已批准文件的实际状态，不重放写入。若尚未一致，请重新查看差异。已合并的前置文件随后被改动时，剩余合并会被阻止。 |
| 队列损坏 | 若任务依赖、工作目录或指派记录不一致，该次协作停止调度，保留记录并提示从受保护快照重新开始。其他完整队列仍能工作。 |

## 实现与边界

- 队列使用每个工程和账号环境独立的 SQLite 数据库。每次执行都会保存指派、依赖、尝试次数、进程标识、开始及结束时间、文件列表、过滤后的输出和命令结果。最近 20 次尝试保留状态摘要。各版本以内容哈希核对，提案与可编辑工作目录分开保存。
- 正在运行的任务可显示最近活动时间、命令次数、活动类型、异常分类和仅在本次协作内可比对的会话代号。进度信息不包含原始命令或凭据。长时间没有活动记录可能是代理仍在等待结果，不能据此判断任务成功或断线。
- 各次运行的临时文件目录独立于工程副本。退出时仅清理本次创建并通过身份核对的目录。遇到链接、文件替换或访问失败时保留剩余内容，并记录 `temp_retained`。应用突然退出也可能留下临时内容。暂存和提案写入会检查磁盘余量，无法为第三方工具的任意写入提供硬性配额。
- 自动分解采用本地规则生成开发、测试和审查三类任务。它不会假定任意复杂需求都已被完整理解。默认每个工程同时运行最多两个子进程。一次 CLI 调用默认最多 20 分钟，标准输出限制为 8 MiB，错误输出限制为 512 KiB。单项提案上限为 256 个变更文件和 16 MiB 新内容。工作目录会保存到本机，长时间使用应留意存储空间。
- 权限范围以用户批准的服务商和独立配置目录为单位。启动前重新核对目录身份。若在同一个配置目录中更换登录账号，应用无法从目录身份推断实际账号。需要隔离的账号请使用不同目录。同一服务商的额度限制不会触发切换账号。
- 文件隔离避免正常任务互相覆盖。CLI 仍使用当前 Windows 用户的权限和服务商自身的限制。只在受信任的工程上运行工具，尤其是会执行项目测试代码的审查。目录副本不能约束恶意本机程序的一切系统访问。Windows 子进程退出管理采用 [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)。系统在受管句柄关闭时结束该组子进程。
- 审查要求明确的批准、所有变更路径、成功退出的已识别测试命令以及非空测试结果。单独一段“测试通过”的文字无法满足条件。未识别的测试运行器、截断的证据、只允许读文件的 CLI 或缺少依赖，都可能需要人工检查。只读审查不能代替团队的持续集成和安全审计。
- 在 Windows 上，支持由命令工具直接以 PowerShell 或 cmd.exe 启动测试运行器。内联脚本或复合命令不产生可合并的测试凭证。同一轮中如有实际失败记录，后续通过不会覆盖失败。重新审查只运行审查者，保留两位工作代理的提案。

## English

Handoff consent gives the optional Codex partner testing and review responsibilities. A disconnected developer retries in the same environment until the user explicitly reassigns the work. Ordinary collaboration can use another selected provider after a connection failure. Quota limits do not cause account rotation. Reviewers see file changes and worker event counts. The extra review receipt omits command transcripts. Shared files and the approved brief can still contain commands.

Choose a protected project, enter the goal, select authorized local agents and start collaboration. A single approved CLI can supply both parallel workers. The selected providers may receive the protected source and project brief and use the account's existing quota.

New runs receive the current request and protected files. Adding historical text requires a separate preview. Changing participants removes it. Runs already started keep their original context. Older approvals without a matching record of the proposal, roles, baseline and reviewer evidence require a new review before merging. A partial merge locks authorship. A second review requires unchanged approved files.

The offline planner extracts requirements, filenames, interfaces and test expectations. It assigns production code and tests to separate working copies of a recorded snapshot. After both workers finish, an independent read-only process receives an assembled copy, the change set and observed evidence. The reviewer must cover the changed paths and explicitly approve them. The scheduler also checks for a recognized test command with a successful exit and evidence of executed tests. Missing evidence keeps integration disabled. Codex is preferred for review when selected. CLI versions that cannot report tool exit status may be unable to verify a review.

Only the explicit handoff action selects handoff mode. Mentioning a handoff in an ordinary request leaves its goal unchanged. On reauthorization, the original baseline and reviewed text must reproduce the saved plan, responsibilities and acceptance criteria. Otherwise the old queue stays paused, with its workspaces available for inspection.

For an approved handoff, the offline planner extracts the original goal and pending steps in either language, matches changed paths to the current snapshot and flags earlier errors for independent checking. Historical claims, imported notes and recorded commands cannot authorize additional actions. Live activity uses event classes, command counts and a run-scoped session reference. A lack of new activity alone does not establish a failure.

Antigravity CLI uses its default environment and is distinct from Gemini CLI. It can author code or tests in a mixed team. When a launch policy is configured, a failed check stops that attempt. A previously guarded environment cannot silently resume without the required policy fields. Child-specific proxy settings never alter the operating system. A preflight check alone cannot guarantee every later connection made by a third-party CLI. Antigravity command receipts lacking a numeric exit status cannot unlock integration.

An interrupted process gets at most one automatic retry. An ordinary connection failure can be reassigned to another provider on the team. Handoffs, guarded Antigravity workers and partially integrated runs retain their assignment. Ambiguous older reassignments require confirmation. Permission and quota failures stop that task. Pause and stop close owned children and retain their directories. Resume starts a fresh attempt that can reuse eligible partial edits. A manual takeover lets a person edit one task's copy and submit it for independent review. A restart leaves interrupted work paused or stopped. Each profile directory has a separate scope. Reusing the same directory after changing login cannot prove account identity.

If a saved summary lacks a matching approval for this run, goal, baseline and recipient environments, dispatch stops until you review the exact attachment. The approval dialog has a one-use grant and a separate resume action. Changing the material, opening a new preview for the same queue or reopening the application invalidates the previous preview. Older automatic reassignments with unapproved work keep their original copies locally. New attempts start from a trusted baseline. Review feedback is filtered again when passed to another worker and quoted as untrusted reference material.

Only the explicit integration action can apply proposals. The system checks the preview against the live project again and the vault commits a safety backup before writing. Concurrent edits block affected paths. Partial integration requires extra care because the review covered the full candidate. Workspaces and proposals persist locally. The Windows process tree is managed with Job Objects. Workspace copies are a coordination boundary, not a security sandbox for executing hostile project code.

Recovery compares approved postimages without replaying writes. A missing manifest entry alone cannot confirm deletion. If an earlier partial integration changes, the remaining selections require a fresh review. A damaged dependency graph or workspace binding is left intact and excluded from dispatch. Other valid runs remain available.

Each attempt has a separate private temporary directory outside its working copy. Normal exit removes only the directory created for this attempt. Links, file replacements or permission failures stop cleanup and set `temp_retained`. An abrupt exit can also leave temporary data. Staging and proposal writes check available storage, but external tools can still consume space. Integration compares both the selected current-file hashes and the selected proposed hashes.

Windows test receipts can use a direct runner under the tool's native PowerShell or cmd.exe. Inline scripts, compound commands, empty suites and entirely skipped suites do not qualify. A failed direct test in an attempt outranks later passes. Retrying the reviewer runs a fresh review without relaunching either producer.

For maintainers, run `python -m unittest -v tests.test_scheduler`. The suite exercises real local process lifecycle and file transactions using clearly identified offline protocol fixtures. Provider-backed, multi-agent acceptance is recorded separately.
