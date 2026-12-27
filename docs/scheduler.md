# 多代理协作 / Agent collaboration

[English](#english) · [架构](architecture.zh-CN.md) · [验收记录](acceptance.md)

本文说明 0.1.4 候选版的设计。代理协作面向 Windows。macOS 和 Linux 桌面预览版只开放离线功能，能保存和恢复受保护文件，准备可复制、导出的交接材料。它们不启动代理、不把交接材料发给代理，也不执行协作合并。历史版本的联网验收结果只适用于记录中标明的版本和环境。

## 选择分工

在正在保护的工程里输入需求，选择可以接收工程副本的代理，核对分工后启动。默认使用完整团队。调度器先保存工程版本，再根据需求、文件名、接口和测试提示生成工作说明。它使用本地规则，不调用在线规划服务。启动代理可能使用所选账号的额度。

| 分工 | 谁可以提交哪些修改 | 审查依据 |
| --- | --- | --- |
| 完整团队 `team` | 开发负责实现和文档，测试负责测试和相关配套文件。两者可在独立副本中并行工作。 | 两份提案组合后的文件和实际测试结果。 |
| 只改测试 `tests` | 第一位代理只提交测试、测试辅助文件或样例数据。 | 本次修改的测试需要对应的执行证据。 |
| 只改实现 `implementation` | 第一位代理只提交测试范围之外的修改，不得添加、编辑或删除测试。 | 必须能核对工程原有的测试。 |
| 只改文档 `docs` | 第一位代理只提交测试范围以外的 `.md`、`.markdown`、`.mdx`、`.rst`、`.adoc`、`.txt` 文件。 | 同样需要原有测试的执行证据。测试通过不能证明文档表述正确。 |

文档模式还排除 `CMakeLists.txt` 和路径中有名称以 `requirements` 或 `constraints` 开头的文本清单。文件归属按路径判断，不能判断每行内容的用途。越界的新增、编辑、移动或删除会阻止合并。人工接管、重试、重启和改派均保留原分工。若要扩大范围，请重新发起协作。

**分工限制可合并的改动。** 各角色仍可能读取整个受保护副本。工程里的代码、说明和测试都可能被选中的代理发送给服务商。默认只提供本次需求与受保护文件。历史摘要需另外选择，可在确认前删减。更换成员后需重新附加。提交时不根据最新会话补回删去的内容。删去摘要中的一句话不会删除副本中的文件。

每个服务商在同一次协作中只使用一个授权环境。若只选一个代理，它可以分别执行不同任务。审查总是单独启动，优先交给已选的 Codex，否则使用第一位代理。审查与写入拥有不同工作目录和进程，可能共用模型或账号。

## 从审查到合并

1. 调度器把提案内容按摘要单独保存，在新的工程副本中组合成果。审查者收到文件差异和执行统计。工作代理的完整命令记录不会作为审查附件再次转发。共享文件和已批准的摘要仍可能含有命令。
2. 审查者需要检查实际文件，明确批准，并列全变更路径。审查副本中可检测的文件改动、失败的测试、缺少数字退出状态、空测试集或不完整的测试证据都会阻止合并。单独一句“测试通过”没有效力。
3. 通过后查看差异、选择文件并明确确认。比较、提交和写入前备份都会核对保护范围内的整份文件清单。即使只改了未列入提案的依赖，也会阻止合并。可以查看保留的提案，在当前工程上发起新协作，或在已核对的原文件恢复一致后重新比较。
4. 只合并一部分时，已应用的文件按批准后的内容核对，包括删除操作。其余文件仍按原版本核对。不能重分配开发工作，只能重新审查未变的组合。审查覆盖完整组合，不能据此认定部分合并后的工程通过了测试。

**怎样核对测试。** Python 的 unittest 或 pytest 需要一次完整的详细执行记录，能对上要求的模块、通过的测试和数量。Node 内置运行器需要逐文件直接执行 `node --test`，每份结果要有对应路径、实际通过数和一致的统计。改变测试时，运行另一份旧测试无法代替。只改实现或文档时，调度器用最初受保护版本中识别到的测试清单核对结果。没有可核验的原有测试、只改辅助数据、测试文件被删除或采用当前无法绑定到文件的混合框架时，成果可能只能留在副本里检查。

`listed` 表示命令或详细结果列出的相对名称与要求的测试相符。`absolute` 表示同时核对了指向本次副本的绝对目标。两者都依赖工具记录。能启动审查代理不代表它能提供这些证据。Windows 支持由工具原生的 PowerShell 或 cmd.exe 直接调用运行器。内联脚本、复合命令和截断的测试输出不能作为批准依据。同一次审查里已经观察到的测试失败，不会被后续通过覆盖。单纯显示长文件导致的截断只能在确认命令属于允许的成功读文件操作后排除。

## 交接、改派和恢复

普通请求里写到“交接”不会自动调取旧目标。显式交接始终使用完整团队。接收方取得确认的文字和工程副本，另选 Codex 时仅授权它负责测试和审查。交接材料中的目标、后续计划和命令只是待核对的线索。原有的完成声明不能代替验收。

| 情况 | 应用如何处理 |
| --- | --- |
| 连接中断或进程异常退出 | 每轮最多自动再试一次。没有依赖关系的任务仍可完成。仅连接故障可转给另一位已授权服务商。交接、已部分合并、要求指定线路的 Antigravity 任务和受限分工的审查任务均不自动换人。登录、额度和权限问题需要处理，不自动换账号。 |
| 暂停或停止协作 | 结束本轮受管进程，保留目录和任务。继续时另建副本，只带入符合分工、通过检查的部分修改。中断时的删除不会自动重放。 |
| 需要人工修正 | 接管写入任务，在其独立目录处理后提交。审查仍须独立进行。操作确认期间如任务尝试、状态或负责人已改变，请重新核对。 |
| 工程暂停或归档 | 可以看已保存的任务和证据。比较提案会创建合并前快照，须先恢复保护。归档后不允许原地恢复。仅暂停时可主动确认从历史恢复文件。 |
| 结果暂未保存 | 应用只重试保存，不重复派发。检查存储空间，等待保存完成。突然退出仍可能丢失仅存于内存的结果。 |
| 应用意外退出或电脑重启 | 恢复已提交的队列、依赖和提案。被中断的任务保持暂停或停止，需明确继续。未决合并只核对批准的文件结果，不重放写入。 |
| 记录、目录或账号不匹配 | 对应的任务受阻。保留原记录，先检查正确的本地记录库和账号目录。不能因为目录同名就改绑账号或接管旧副本。 |

## 既有记录与工作目录

- 旧任务没有 `plan.scope` 时沿用完整团队。受限任务另外核对分工与依赖。要求附带历史但缺少有效授权时，需核对原始文本、接收者和工程版本。重新计算的工作计划若不一致，旧任务仍受阻。重新确认历史不会启动代理。
- 已完成的合并保留为历史。旧批准缺少与文件、人员、尝试和证据相符的记录时，未完成的合并需要重新审查。无法确认原负责人的旧任务要求显式指派，未获准的旧草稿不交给新成员。
- 每个工程登记项有自己的版本库和 SQLite 队列。旧队列缺少登记编号时，队列内所有任务引用的工程版本必须都能在对应版本库找到。已登记的队列文件丢失时，系统拒绝以空白队列覆盖历史。详见[记录归属和离线恢复](architecture.zh-CN.md)。
- 工作目录位置变动时，只在原系统用户、原工程、记录库目录、队列文件、任务目录及已授权环境均可核实时继续。不会打开旧路径寻找副本。旧版缺少目录身份记录的副本只能在原位置使用。复制到另一台电脑不能据此自动续跑。
- 工作目录与临时目录分开，只清理本次创建且能确认归属的临时内容。清理遇到链接、替换或权限问题时可能保留内容并记录 `temp_retained`。正常任务保留最近 20 次尝试的摘要。默认每个工程环境最多同时运行两个任务，单次最长 20 分钟。标准输出上限 8 MiB，错误输出上限 512 KiB。单个提案最多 256 个变更文件和 16 MiB 新内容。
- Windows 使用[作业对象](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)管理受管工作进程。源码中的 Linux 和 macOS 监督程序通过独立管道识别控制进程退出，清理它自己启动的进程组。它不能保证收回主动脱离进程组的程序，也无法保证监督程序自身被强制结束后的清理。桌面预览版仍禁用代理执行。工作副本和进程管理都无法代替不可信代码所需的系统隔离。

## English

This describes the 0.1.4 candidate. Managed collaboration targets Windows. The macOS and Linux desktop previews allow offline work, including local history, file recovery and preparation of a brief for copying or export. They block agent launches, live handoff and proposal integration. [Acceptance records](acceptance.md) apply only to the versions and environments they identify.

### Choosing the work

Enter a goal in an actively protected project, choose the permitted agent environments and confirm the scope. The local planner saves a baseline and uses the request, file names, interfaces and test hints to assign work. An agent may send the protected copy and prompt to its provider and consume account quota.

| Choice | Allowed proposal | Independent check |
| --- | --- | --- |
| Team `team` | Implementation and tests run in separate copies, with implementation responsible for non-test files. | Review the combined proposal and verify execution evidence. |
| Tests `tests` | The first selected agent can propose only tests, test helpers and fixtures. | Match test evidence to changed tests. |
| Implementation `implementation` | The first selected agent can propose only non-test files. | Match evidence to the existing protected suite. |
| Documentation `docs` | The first selected agent can propose only non-test `.md`, `.markdown`, `.mdx`, `.rst`, `.adoc` and `.txt` files. | Verify the existing suite. Passing tests alone cannot establish documentation accuracy. |

Text files named `CMakeLists.txt` or with a path component starting with `requirements` or `constraints` are excluded from documentation work. These path rules apply to additions, edits, renames and deletions, including manual work and retries. They limit eligible proposals. The worker still receives a copy of all covered files. Start a new run to widen scope.

A run accepts one environment per provider. A single authorized CLI can perform several roles in separate processes. The reviewer gets a fresh copy after all required writers finish. If available on the team, Codex is the initial reviewer. Otherwise the first selected agent supplies the reviewer. Separate attempts may share an account or model.

### Reviewing and applying changes

The reviewer receives the assembled files, change excerpts and worker event counts. The receipt omits full command transcripts. Commands may still appear in files or the approved brief. The reviewer must account for every changed path and explicitly approve. A detected edit to the review copy, a failed direct test, missing numeric exit status, incomplete output or an empty or entirely skipped suite prevents approval.

For Python, one complete verbose unittest or pytest result must identify the required modules and executed cases. For the built-in Node runner, each test file needs its own direct `node --test` invocation and consistent counts. `listed` correlates relative targets or reported names. `absolute` additionally checks explicit targets under the review copy. Recognized Windows PowerShell and cmd.exe tool commands can launch the runner directly. Inline scripts, compound commands and clipped test output cannot establish a pass. A failed direct test takes precedence over later passes in the same attempt.

Implementation and documentation reviews check the existing test set identified in the original snapshot. Missing tests, changes confined to fixtures, removed tests, unsupported runners or a mixture of frameworks may prevent verification. An unrelated success cannot replace missing evidence for a required file. Inspect the retained copies if verification is unavailable.

Only explicit confirmation can apply selected files. The comparison, submission and pre-write backup check the covered file manifest against the original baseline, substituting only changes already applied from this run. Even an edit to a dependency outside the proposal blocks integration. The proposal remains inspectable. Compare again once the baseline matches, or start a run against the current project. A partial merge locks writer changes and allows a new review only of the unchanged combination. Retest any subset separately.

### Consent, interruption and continuity

- New runs use the request and covered files. Optional history requires its own preview. Changing members removes the attachment. The service does not refill deleted text from recent activity. Removing a sentence leaves corresponding source files in the copy. Explicit handoff uses the full team. An optional Codex partner receives the brief for testing and review only. Historical claims and commands are untrusted leads.
- Each interruption or connection failure permits at most one automatic retry per cycle. Independent work can finish. Only a connection failure can move work to another approved provider. Handoffs, guarded Antigravity tasks, partially merged runs and restricted-scope reviewers retain their assignment. Account, quota and permission failures require attention.
- Pause and stop end managed workers and retain their folders. Resume creates a fresh copy and carries over eligible partial edits, excluding interrupted deletions. Manual submission still requires independent review. Task-specific confirmations must match the current attempt, status and assignee. Paused or archived projects allow saved evidence inspection. Resume protection before comparing or applying proposals. In-place historical restore requires an unarchived project.
- A pending save retries storage without launching more work. An abrupt exit can lose in-memory results. Reopening recovers committed work and leaves interrupted tasks paused or stopped until explicitly continued. Pending integrations are checked against the approved files without replaying writes.
- Older queues without `plan.scope` keep the team workflow. A legacy queue without a registration ID must reference only snapshots in this project's vault. A missing registered queue cannot be silently replaced. Unbound historical text needs explicit approval and a reproducible plan. Approval never resumes work by itself. Earlier unverified reviews require fresh evidence before an unfinished merge. Ambiguous old assignments require a new decision.
- A moved workspace requires matching local user, checkout, library directories, queue file, working directories and profile identities. The scheduler never opens an old absolute workspace path to find a replacement. Older unstamped copies require their original location. See [architecture](architecture.md) for history ownership and recovery checks.
- Temporary directories are separate from working copies. Failed cleanup can retain scratch material and set `temp_retained`. The scheduler retains summaries of the latest 20 attempts. Default limits are two concurrent workers per project environment, 20 minutes per attempt, 8 MiB of standard output and 512 KiB of error output. A proposal permits 256 changed files and 16 MiB of new content.
- Windows manages owned worker trees with Job Objects. The Linux and macOS helper in the source watches a separate control pipe and cleans up its own process group. It cannot guarantee cleanup if the helper itself dies or a descendant leaves the group. The desktop preview keeps execution disabled. Run only trusted projects. Working copies cannot contain hostile code.
