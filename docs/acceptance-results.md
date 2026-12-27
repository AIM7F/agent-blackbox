# 独立验收记录 / Independent acceptance record

2026-12-26 至 27 · Windows 11 x64 · CPython 3.13.15

**以下记录按独立运行分别列示。** 开发期间代码在变化。每份本地验收报告的 `source_sha256` 标识所测 Python 源码，`frozen_source` 表示每次重启使用同一份已校验副本。不同运行的用例有重叠，不能相加当作单个最终安装包的通过数。

## 0.1.4 本地预览 · 9853c83

[离线验收页](verification-0.1.4.html) · [版本说明](release-notes-0.1.4.md) · [原始目标核对](goal-review.zh-Hant.md) · [失败和复测](acceptance-results/windows-move-issues.json)

应用构建与第一次验收使用 Git 树 `5bdef700825e34058b76b7e9bf9d6e8c127ddb44`。后续提交补齐了包核验器、收据、文档及工作流。下列 Windows 应用测试只在断开网络的 Windows Sandbox 来宾中执行。发布控制器只负责在宿主准备、核对和收取证据。禁网测试没有改变宿主代理。摘要不含个人工程或登录资料。

| 需要验证的事 | 观察与证据 |
| --- | --- |
| 基础功能 | [打包记录](acceptance-results/windows-move-package.json)列出 151 个文件和 32 个 Python 源文件。[构建前检查](acceptance-results/windows-move-preflight.json)包括 44 项桌面测试、121 项工具检查及 333 项核心子集。[源码路径](acceptance-results/windows-move-source.json)29 项，[打包服务](acceptance-results/windows-move-packed.json)24 项。另测 31 次本地接口往返、恢复和重开。 |
| 独立安装、卸载和重装 | [两轮新沙箱](acceptance-results/windows-move-paired.json)采用 LocalSystem、Session 0 和指定目录。两组输入归档分别校验，内容相同。每轮 14 项服务检查和 443 项单测全部通过，零跳过。[复核工具本身](acceptance-results/windows-move-tool-tests.json)另有 133 项检查。 |
| 第一次保护与恢复 | [真实中文桌面窗口](acceptance-results/windows-move-first-use.json)三个主要操作，首版 6.981 秒。只恢复误删的菜单，保留修改过的营业时间。第一次导出摘要和再次打开也已核对。[独立复核](acceptance-results/windows-move-window-review.json)说明路径选择由驱动提供，未计入安装和真人理解时间。 |
| 不同来源和同名工程 | [双工程](acceptance-results/windows-move-multi-project.json)验证暂停、归档和取消导入。[时间线](acceptance-results/windows-move-timeline.json)验证选择性恢复和原目录移走后的另存。[合成边界](acceptance-results/windows-move-boundaries.json)覆盖已知隔离样本。并未授权任何真实账号。 |
| 在另一个环境接手 | [同一沙箱两份便携版](acceptance-results/windows-move-transfer-review.json)共启动四次。[两个独立沙箱](acceptance-results/windows-move-two-guests.json)只传入核对过的 998 字节合成摘要。两边用同名、不同 ID 的工程。导出端四个版本，接收端保留自己的一个版本，只新增一条未核实的备注。未迁移账号、文件或原生会话。 |
| 还原时崩溃 | [撤回版本在第 6 次异常](acceptance-results/windows-move-superseded-stress.json)，[另一次复现](acceptance-results/windows-move-withdrawn-reproduction.json)留下一个临时文件。新版本通过[87 项独立检查](acceptance-results/windows-move-publications.json)，包含原件保留、回滚再中断、只读文件拒绝、旧版日志与合并记账。[源码 100 次](acceptance-results/windows-move-interruption-source.json)和[随包服务 60 次](acceptance-results/windows-move-packaged-crashes.json)随机中断后均为完整前态或后态。次数包括请求在提交前或提交后才到达的情况，精确的中断点另测。 |
| 恢复后出现零改动记录 | [后续一次安装](acceptance-results/windows-move-extra-capture.json)只通过 442/443，三种情景复现多余快照。原测试未改。[复测](acceptance-results/windows-move-poll-recheck.json)包括三种原场景、180 轮增删改与核对，以及 4 项规则或文件身份变化。 |
| 中断与升级 | [强制终止应用后重开](acceptance-results/windows-move-restart-review.json)读回旧历史并保存第四版。[12 次恢复中断](acceptance-results/windows-move-stress.json)、[0.1.3 到 0.1.4 合成库升级](acceptance-results/windows-move-upgrade.json)及[目录权限](acceptance-results/windows-move-acl.json)各自独立。没有重启物理主机。 |
| 连续保存、磁盘与隐私 | [一小时测试](acceptance-results/windows-move-soak-review.json)核对 221 次保存，最慢 3.598 秒。[逐文件比对](acceptance-results/windows-move-runtime.json)核对测试使用的本版便携包及服务文件。另有[存储增长](acceptance-results/windows-move-storage.json)、[相同时间戳](acceptance-results/windows-move-rapid.json)、[间隔写入](acceptance-results/windows-move-spaced.json)、[凭据样本](acceptance-results/windows-move-privacy.json)。详见[使用条件与性能](performance.md)。 |
| 安装验收临时副本 | [5 轮用量核对](acceptance-results/windows-move-staging.json)分别在沙箱停用后检查两份临时包。原包、报告和两份测试归档保留，10 份暂存包均已释放。与工程历史、协作目录或构建缓存的用量分开计算。 |
| 界面与协作的模拟范围 | [浏览器交互](acceptance-results/windows-move-renderer.json)以模拟后端完成 111 项断言，另有[控件静态清单](acceptance-results/windows-move-ui-inventory.json)。[队列演练](acceptance-results/windows-move-queue.json)使用合成进程，覆盖并行、中断后重派、审查与集成。均不代表本版已通过真实模型合作验收。 |
| Linux x64 离线预览 | [构建清单](acceptance-results/linux-move-package.json)、[包内许可文件](acceptance-results/linux-move-notices.json)和[嵌套 Linux 来宾](acceptance-results/linux-move-guest.json)单独核对。普通 UID 在虚拟显示器上发现可见窗口、服务及数据库，另有 31 次本地接口调用、10 项写入检查和 6 种[合成进程情景](native-preview.md)。冷启动的两次失败及两种时限的复测结果分开保留。未测真实 Linux 桌面全流程、macOS 或不同 CPU 架构。 |

[单次虚拟机步骤](vm-acceptance.md)与[源码构建](build-pipeline.md)说明如何复核。旧同版候选的证据分别保留在[首轮记录](acceptance-results/windows-move-superseded-package.json)及 Git 提交 `e6d6cef`。具体包须以完整校验值为准。真实服务商分工只在 0.1.0 有[成功案例](acceptance-results/windows-audit-mixed.json)。同版另一场[中断接手](acceptance-results/windows-audit-mixed-interruption.json)未通过审查。未以模拟结果代替本版真实模型、个人账户、真人五分钟上手或真实断电。

## 0.1.3 本地预览 · 0bf8090

本轮全部测试在关闭网络的 Windows Sandbox 中执行。源码树 `f2221742b84e7d5091d7f6161bf36ab754ae4d9a` 对应应用提交 `0bf8090`。验收脚本与文档由后续提交完善。下列数字来自独立运行，覆盖范围有重叠。

| 场景 | 结果与复核入口 |
| --- | --- |
| 包和服务 | [打包检查](acceptance-results/windows-archive-package.json)核对 151 个文件、32 个 Python 源文件和 9 项 ASAR 内容。[服务源码](acceptance-results/windows-archive-source.json)通过 29 项，[打包服务](acceptance-results/windows-archive-packed.json)通过 24 项。二者记录的 Python 源码摘要一致。 |
| 连续记录 | [一小时持续修改](acceptance-results/windows-archive-soak.json)核对 221 次保存，另有[独立复核](acceptance-results/windows-archive-soak-review.json)。[性能数据](performance.md)只涉及便携版后台服务。 |
| 安装、卸载、重装 | [两次独立运行](acceptance-results/windows-archive-pair.json)各 360 项单测通过，零跳过。每次包含 Git 状态检查、14 项服务检查和重装后历史核对。使用 LocalSystem、Session 0 和指定目录。 |
| 实际 GUI | [中文新手路径](acceptance-results/windows-archive-first-use.json)与[独立核验](acceptance-results/windows-archive-window-review.json)、[双工程](acceptance-results/windows-archive-multi-project.json)、[选择性恢复](acceptance-results/windows-archive-timeline.json)和[工程移走后的摘要与副本](acceptance-results/windows-archive-moved.json)。测试驱动操作已打包的 Electron 窗口，原生路径选择由驱动提供。 |
| 升级和中断 | [旧版记录库迁移](acceptance-results/windows-archive-upgrade.json)用两个版本的便携服务读取同一份合成记录库，完成 9 项检查。[强制结束再启动](acceptance-results/windows-archive-restart.json)保留版本和决策。[随机中断](acceptance-results/windows-archive-stress.json)在合成目录中检查 12 轮，8 次回到写入前、4 次为写入后状态。没有观察到文件混合状态。 |
| 模拟输入 | [浏览器渲染层](acceptance-results/windows-archive-renderer.json)覆盖 7 组脚本、93 项检查。[任务队列](acceptance-results/windows-archive-queue.json)包含中断、其他工作继续和受控合并。均未调用真实模型。 |

[发布说明](release-notes-0.1.3.md)列出了用户能恢复什么、未测项目和重新验收的方法。此版没有使用真人账号、真实供应商服务、常规桌面安装、整机断电或系统重启。

## 0.1.2 本地预览 · 286206d

[安装包与免安装版](acceptance-results/windows-consent-package.json)对应 [0.1.2 发行说明](release-notes-0.1.2.md)。以下结果区分已安装程序、便携桌面、服务进程和合成测试。各组数据不相加。

| 用户要做的事 | 本版证据 | 还不能证明什么 |
| --- | --- | --- |
| 第一次保护工程 | [便携版自动操作](acceptance-results/windows-consent-first-use.json)和[独立核对](acceptance-results/windows-consent-first-use-review.json)记录 3 次主要操作，2.682 秒首次保存，8.689 秒到导出。主程序退出两次，重开看到 4 个版本。 | 使用自动化选择器和合成工程，未测首次安装后的真人操作时间。 |
| 找回误改的内容 | [源码服务](acceptance-results/windows-consent-source.json)和[内置运行时](acceptance-results/windows-consent-packed.json)检查预览、保留备份、选择性恢复及另存副本。[快速改写](acceptance-results/windows-consent-rapid.json)逐次核对 60 个写入结果。 | 持续覆盖同一文件时无法承诺每次瞬时写入都有独立快照。 |
| 在两个工程间传递信息 | [桌面多工程](acceptance-results/windows-consent-multi.json)验证独立暂停、归档、导入确认与重开。[合成边界](acceptance-results/windows-consent-boundaries.json)分为 8 个账号、8 个任务队列和 6 个交接用例。 | 未连接任何真实账号。当前版本尚无真实多供应商中断后完成合并的证据。 |
| 升级并继续 | [从审计修正版升级](acceptance-results/windows-consent-upgrade-audit.json)和[从 0.1.1 升级](acceptance-results/windows-consent-upgrade-patch.json)核对历史、暂停、恢复和备份。[隐私回读](acceptance-results/windows-consent-privacy.json)对照 13 种合成输入。 | 已经导出的材料及旧记录不会自动删除。未知凭据格式仍需人复核。 |
| 断网保护与崩溃恢复 | [禁网安装](acceptance-results/windows-consent-guest.json)有一次 349/349，含 Git。另一次[应用强退](acceptance-results/windows-consent-application-restart.json)强制结束新装应用，重开后版本从 3 继续至 4。 | Windows Sandbox 的系统身份与指定安装目录。未验证普通用户的图形安装、整机重启或真实登录。 |

### 失败与未完成记录

两次离线预检超时分别见[第一次](acceptance-results/windows-consent-guest-incomplete.json)及[另一次](acceptance-results/windows-consent-guest-precheck.json)。[未收到完整阶段的试验](acceptance-results/windows-consent-guest-timeout.json)无法定位故障阶段。[一次 344/349](acceptance-results/windows-consent-guest-failures.json)涉及队列和 Windows 文件系统检查，单个用例可同时报告断言失败和清理错误。另一次[348/349](acceptance-results/windows-consent-guest-repeat.json)中，检查工作副本权限的 PowerShell 命令超过 12 秒。该次没有完成权限继承及重名创建应被拒绝的核对。以上记录均未算入成功的 21 份[固定证据](../acceptance/verify_consent.py)。

### 0.1.2 的后续复测

[五轮补验记录](acceptance-results/windows-drills-0.1.2.json)使用相同安装包，按时间顺序列出。每次新建一台禁网 Windows Sandbox，申请 4,096 MiB 内存，用系统身份在会话 0 运行。均已确认关闭。复测结果与上面的原始记录分开。

| UTC 开始 | 结果 | 记录 |
| --- | --- | --- |
| 12:09、12:16 | 两轮连续通过的目标未达到 | 一轮 349/349，一轮 348/349。同一批 52 个测试文件逐个核对，名称与内容摘要一致。第二轮再次超时于工作副本权限检查。 |
| 12:27 | 失败 | 合并后的 6 项测试通过，末次离线状态检查在外部命令调用处出错，缺少结束时的确认。 |
| 12:31 | 单独权限诊断通过 | PowerShell 部分 7.854 秒，其中启动 4.854 秒，首次读取权限 2.787 秒。实际检查控制者的目录权限、子目录和文件继承、拒绝重复创建。一次耗时不能解释之前两次超时。 |
| 12:35 | 合成队列通过 | 4 个独立进程。测试工作进程自行退出，替代进程取得其草稿，开发工作继续。独立进程核对两个文件并跑 6 项测试。重开队列后，缺失预览及错误校验值均被拒绝，确认后整合、核对备份并重跑 6 项测试。 |

最后一轮由沙箱内的 PowerShell 在演练前后核查离线状态，程序另行读取本地适配器和路由表。演练没有使用真实模型，不表明任意代理任务都能安全接续。调用方法见[虚拟机验收](vm-acceptance.md)。

### English

Version 0.1.2 is a local Windows preview. The automated portable trial reached its first save in three primary actions. It used a generated project. Separate network-disabled guests exercised installation, history and application recovery. Two pairs of runs each had one clean pass and one timeout in the working-copy permission check. A later instrumented ACL check passed. A separate collaboration drill used four synthetic processes and verified six tests before and after integration. No new real provider trial, human timing study or operating-system reboot is claimed.

## 0.1.0 审计修正版 · ad0d2f9

[缺陷与修正](audit.zh-Hant.md)逐项列出触发条件、原始目标和限制。两次内部构建均为 0.1.0，以摘要辨认。下表对应修正版。真实协作复测使用与新程序相同摘要的 Python 源码，单独检验服务层。前版桌面及真实中断试验单列在后。

| 独立证据 | 结果与范围 |
| --- | --- |
| [真实交接与分工](acceptance-results/windows-audit-mixed.json) | 2026-12-27 07:38:39 至 07:43:22 UTC，修正版的 Codex 先写常量模块，退出后新增一条决策，解除本次练习会话的关联，再重开服务。反重力接手并使用两个常量，另一 Codex 并行写测试，第四个进程负责审查。07:39:32 UTC 观察到并行，两份提案无冲突，确认前原文件未被改写。20 项记录核对通过。 |
| [合并后再测](acceptance-results/windows-audit-mixed-build.json) | 核对三个文件后，编译、5 项单测和 CLI 通过。隔离副本中[第一次复测](acceptance-results/windows-audit-mixed-isolation.json)发现子进程的安全路径选项排除了同目录的常量模块。只允许该子进程加载已检查的临时副本后，5 项单测和 24 个独立输入通过，CLI 精确输出正确，成果文件摘要相同。 |
| [两小时桌面](acceptance-results/windows-audit-desktop-120-review.json)与[五组服务超时](performance.md) | 托盘保存并回读 240/240。修正版服务另测 5,001 个文件，已核对 474 次，随后历史查询超时。五份失败报告留存，均未通过规定时长的验收。 |
| [修正版](acceptance-results/windows-audit-package.json)与[源码包独立重建](acceptance-results/windows-audit-rebuild.json) | 安装程序 `e1520897…`、程序文件树 `b40fd88a…`、免安装 ZIP `fc853e22…`。重建后文件树和便携 ZIP 完全相同。安装程序摘要不同，未证实原因。 |
| [离线安装与测试](acceptance-results/windows-audit-guest.json) | 331 项测试全部通过，0 跳过。14 项离线服务检查，安装和重装清单各 151 个文件。仅覆盖沙箱的系统身份、会话 0、指定目录。 |
| [强制中断与重开](acceptance-results/windows-audit-application-restart.json) | 另一台新建的禁网 Windows 沙箱在第 3 版后中断新安装的应用。重开看到前三版，继续保存第 4 版。没有对主机实施断网或中断。 |
| [首次使用](acceptance-results/windows-audit-first-use.json)与[双工程](acceptance-results/windows-audit-multi.json) | 自动操作中文便携版，原生选择器由工具代选。三步保护，找回菜单并保留新的营业时间，重开能查四版。另一次独立测试验证了暂停、归档、恢复与只导入一条备注的边界。 |
| [服务](acceptance-results/windows-audit-packed.json)与[源码](acceptance-results/windows-audit-source.json) | 分别通过 21 项，后端摘要同为 `5626b34c…`。未启动真实代理。反复等长改写的[快速](acceptance-results/windows-audit-rapid.json)与[间隔](acceptance-results/windows-audit-spaced.json)试验分别通过 60 次和 5 次。 |
| [状态](acceptance-results/windows-audit-ui-states.json)、[恢复](acceptance-results/windows-audit-ui-recovery.json)、[选择](acceptance-results/windows-audit-ui-selection.json)、[消息](acceptance-results/windows-audit-notices.json) | 共 62 项浏览器界面检查，使用合成进程间通信回执。验证弹窗过期、切换工程、导入和复核，无意外页面请求。 |

The revised Windows candidate passed 331 tests in a network-disabled guest, including the new privacy cases. A separate real service exercise handed a fresh Codex project to Antigravity. It covered concurrent implementation and testing, an independent review, approval and a verified merge. Only hashed receipts and bounded results are shared. The public [post-audit verifier](../acceptance/verify_audit.py) keeps the original agent runs separate. A full OS reboot, an ordinary user's default installation and interruption of a mixed-provider team remain unverified.

## 较早的试用版 · 57c8240

**Windows x64。** [主构建](acceptance-results/windows-delivery-package.json)的安装程序 SHA-256 以 `0907a444` 开头。便携程序文件树为 `8b4fe96b…`，与[从独立源码包重建](acceptance-results/windows-delivery-rebuild.json)的文件树和便携 ZIP 完全一致。安装器摘要不同，不能宣称两份安装器逐字节相同。此次安装及强制中断采用主构建，未对宿主机实施断网或强退。

| 实际测试 | 结果与范围 |
| --- | --- |
| [安装、卸载、重装及 Git](acceptance-results/windows-delivery-guest.json) | 全新禁网 Windows Sandbox 内 316 项测试通过，零失败、错误或跳过，14 项离线服务检查通过。核对安装和重装的 151 个文件。仅测试会话 0、LocalSystem、自选路径。 |
| [强制中断应用](acceptance-results/windows-delivery-application-restart.json) | 在另一台新建的禁网沙箱内，安装版保存第 3 版后，测试结束自己创建的应用主进程。重开报告异常退出，保留原决定及前 3 版，再自动保存第 4 版。回读内容、数据库及外键检查通过。 |
| [源码服务](acceptance-results/windows-delivery-source.json)与[内置服务](acceptance-results/windows-delivery-packed.json) | 21 项常规检查各自通过，包括账户目录、合成交接、导入授权、选择性恢复和记录扫描。源码摘要均为 `2b41a043…`。扫描 13 个库、4,481 行和 109 个解压数据块，未见测试用敏感标记残留。 |
| [连续改写](acceptance-results/windows-delivery-rapid.json)与[每隔四秒改写](acceptance-results/windows-delivery-spaced.json) | 新内置服务在相同长度和时间戳下保存 60 / 60 和 5 / 5，回读字节全部相符。每次写入后都执行一次扫描。 |
| [首次使用](acceptance-results/windows-delivery-first-use.json)与[独立核对](acceptance-results/windows-delivery-first-use-review.json) | 自动化中文桌面操作三步完成首次保存。欢迎页到确认保存 716 毫秒，恢复丢失的菜单并保留改过的营业时间，导出编辑稿后重开仍可查看四版。未请求启动模型。计时排除安装、人工选择和思考时间。 |
| [托盘两小时](acceptance-results/windows-delivery-desktop-120.json)与[独立复核](acceptance-results/windows-delivery-desktop-120-review.json) | 240 / 240 次写入逐次核对。三次完整程序清单比对、两次正常退出、重开后取消、恢复、备份及移走原工程后的另存均通过。资源指标见[实测](performance.md)。 |
| [双工程隔离](acceptance-results/windows-delivery-multi.json) | 暂停、归档第一份工程时，第二份工程都继续保存。取消导入未写入，确认后只增加 1 条带来源的未核实事件。重开后两份工程各有 3 个独立版本。 |
| [真实代理协作](acceptance-results/windows-delivery-inspection.json) | 在新建的时长转换练习工程中，23:51:14 UTC 同时观察到 Antigravity CLI 开发与 Codex CLI 编写测试。23:52:07 UTC 前两项完成，另一个 Codex 进程在独立副本开始审查。使用现有授权环境，未启动 Claude Code 或 Gemini CLI。 |
| [合并](acceptance-results/windows-delivery-integrated.json)与[独立复核](acceptance-results/windows-delivery-merge.json) | 本次验收由执行测试的 Codex 阅读两个文件并确认，仅操作练习副本。重开应用后复核同一变更摘要，备份并合并。独立脚本编译通过，重跑 10 项生成测试、24 个补充输入并核对命令行输出。没有把早先其他轮次的 11 项测试计入。 |

运行 `python -I -B acceptance/verify_published_live.py --delivery --self-test` 核对本批桌面协作的四份公开记录，拒绝 28 个内存变异和 4 个跨版本替换。该验证器不启动代理，也不验证报告来源的真实性。隔离测试机的操作范围见[离线验收](vm-acceptance.md)。混合代理的强制中断、真实系统重启、物理掉电、真人五分钟体验均未验证。

The Windows delivery build passed 316 tests in offline Session 0. A separate guest recovered after an interruption of the installed application. On a standard desktop, two real CLIs produced and tested separate files in parallel. A third process reviewed the result. The merged fixture passed ten generated tests and 24 independent inputs. An earlier same-provider run covers worker interruption. The delivery run did not interrupt live provider processes.

## 快速连续写入的回归测试

在 `3a03d71` 的[安装测试](acceptance-results/windows-final-guest-incomplete.json)中，315 项单测通过 314 项。失败位于当时的 `tests/test_vault.py:359`。`test_history_pagination_and_invalid_pages` 连写五个不同的单字节版本后，第一次分页断言失败。该回执没有逐次时间戳或返回值，无法确定这一次失败是否就是时间戳重合。该批文件名中的 `final` 是当时的标识，不能视作交付版通过记录。

用[独立测试](../acceptance/rapid_edits.py)在 Windows 上**主动保持首次写入的时间戳**，每轮写五次，每次都调用一次增量记录。核对存入的字节、快照数和分页次序。未调用模型。

| 本次运行 | 写后成功保存 | 观察 |
| --- | ---: | --- |
| [修改前的内置服务](acceptance-results/windows-rapid-edits-before.json) | 12 / 60 | 48 次元数据相同的变更没有形成快照。12 组中，已保存条目的分页顺序全部正确。 |
| [仅检查近期写入](acceptance-results/windows-rapid-edits-window.json) | 58 / 60 | 仍有两次未保存。另一次[间隔四秒](acceptance-results/windows-spaced-window.json)的检查只保存 2 / 5，确认仅按时间窗口复查仍会过早使用缓存。 |
| [发现内容冲突后复查至稳定](acceptance-results/windows-rapid-edits-source.json) | 60 / 60 | 48 次相邻写入文件标记相同。逐个回读全部正确。[间隔四秒](acceptance-results/windows-spaced-source.json)也保存了 5 / 5。 |

这些结果要求每次写入后都执行扫描。自动保护仍可能把两次扫描之间的编辑合并成一个版本。保留很早时间戳的写入可能延迟至定期复查。

## 交接权限修复后、快速写入修复前 · 3a03d71

在这一版中，缺少摘要的旧计划无法借空白重新批准而派发。[源码](acceptance-results/windows-final-source.json)和[独立重建的内置服务](acceptance-results/windows-final-packed.json)各通过 21 项非破坏性检查。[打包](acceptance-results/windows-final-package.json)与[源码重建](acceptance-results/windows-final-rebuild.json)的 152 个便携程序文件和 ZIP 一致，安装器摘要不同。

- [真实并行任务](acceptance-results/windows-final-inspection.json)于 23:26:56 UTC 观察到反重力开发、Codex 编写测试，独立 Codex 进程随后执行审查。核对了两个文件，重开程序后[确认合并](acceptance-results/windows-final-integrated.json)。[独立复核](acceptance-results/windows-final-merge.json)编译通过，11 项单测、24 个补充案例和命令行输出通过。三份结果和包报告用 `verify_published_live.py --handoff-fix --self-test` 检查，隔离输入和并行过程均不包含真实用户代码。
- [首次操作](acceptance-results/windows-first-use.json)从中文欢迎页到首次保存 713 毫秒，三步，包括模拟文件夹选择。删掉菜单后只恢复菜单，保留修改的营业时间。编辑后导出本地交接稿，重开确认四个版本和一份不会自动附加到新任务的草稿内容。[独立复核](acceptance-results/windows-first-use-review.json)核对三次应用文件清单、两次正常退出、14 项检查和无启动请求。文件夹、保存位置由测试提供。计时不含安装和真人选择。
- [双工程](acceptance-results/windows-multi-project.json)通过中文桌面按钮保护两份独立工程，暂停和归档第一份时，第二份仍各保存一次。取消导入不改变目标。确认导入只添加一条未核实的事件。重开后两个工程各有三个版本，没有代理任务。

## 本地安装候选版 · 1e925a1

**313 项通过，0 失败、0 错误、0 跳过。** [来宾独立核对](acceptance-results/windows-release-guest.json)在禁网 Windows Sandbox 中检查了安装包的 151 个文件、内置运行时、14 项离线检查、单元套件、异常中断后的记录以及卸载重装流程。测试采用会话 0 和明确指定的安装目录。没有测试普通用户的默认安装路径、整个操作系统重启或物理掉电。第二次安装仍可读取最早和最新的两个版本及原有决定。

| 复查 | 证据 |
| --- | --- |
| 桌面进程中断 | [独立复核](acceptance-results/windows-application-restart.json)通过。另一个全新禁网来宾中，卸载重装保留的两个版本可以读取。安装版主进程在后台保存第 3 版后被强制结束。重新启动的进程报告了异常中断，仍可读原有决定和前三版，随后自动保存第 4 版。核对四版的逐字节内容及两库完整性。测试在会话 0 进行，没有操作交互窗口。 |
| 便携存储 | 修正后，进程账号与文件所有者都以数值 SID 核对，访问控制列表和文件身份检查保持原样。[普通权限进程](acceptance-results/windows-sid-user.json)通过 9 项。独立[来宾复测](acceptance-results/windows-sid-sandbox.json)通过 312 项，无错误，因没有 Git 跳过一项。此前的三项异常在此轮未再出现。 |
| 真实 Git | 随后一次全新来宾接收 5 份经核对的本机二进制文件。只允许单个测试调用本地 Git。独立报告核对了 12 次命令调用、修改和暂存结果及文件未被改动。未使用宿主仓库、账号或 Git 用户配置作为测试数据。 |
| 重建 | [候选安装包](acceptance-results/windows-release-package.json)与[无 Git 源码重建](acceptance-results/windows-release-rebuild.json)的应用文件树和便携 ZIP 完全相同。安装器摘要不同，来宾结果只对应前者。 |
| 服务 | [源码执行](acceptance-results/windows-sid-source.json)与[内置解释器](acceptance-results/windows-release-packaged.json)的 21 项非中断检查分别通过，源码摘要相同。后者的测试标记检查覆盖 13 个数据库、4,481 行和 109 个压缩内容块。这个结果不保证过滤器能识别所有敏感数据。 |

Windows 可能为已知身份返回简写，见 Microsoft 的 [SID 字符串说明](https://learn.microsoft.com/en-us/windows/win32/secauthz/sid-strings)。程序使用 [GetNamedSecurityInfoW](https://learn.microsoft.com/en-us/windows/win32/api/aclapi/nf-aclapi-getnamedsecurityinfow) 返回的所有者指针，再通过 [ConvertSidToStringSidW](https://learn.microsoft.com/en-us/windows/win32/api/sddl/nf-sddl-convertsidtostringsidw) 获取与进程相同的格式。修复没有改写现有权限。

交互式来宾另有一次未通过的启动尝试。`--existing-login` 的 12 次预检都没有取得登录会话，返回 `0x80070520`，在安装前停止。主机应用日志同时段记录了 `WindowsSandboxRemoteSession.exe` 在 `dwmcorei.dll` 的异常退出（2026-12-26 21:33:58 UTC，事件 1000）。两者的因果关系未确定。未借此重试用户登录、变更主机安全策略或把后台结果计为普通用户桌面通过。

The local candidate passed all 313 tests in a fresh offline Windows Sandbox with a pinned local Git fixture. Installation and reinstallation used a custom path under guest LocalSystem. No ordinary desktop or machine reboot claim follows from this result. The preceding run without Git is retained separately. The public records contain verification summaries without the guest inputs.

## 两个真实命令行工具的桌面复测

`09ced0c` 的[仓库构建](acceptance-results/windows-current-package.json)与[独立源码重建](acceptance-results/windows-current-rebuild.json)得到相同的应用文件树、桌面可执行文件和便携 ZIP。安装器摘要不同，以下沙箱回执只绑定仓库构建。两次都使用本机已缓存的依赖。没有用可重复的 ZIP 推断安装器也逐字节可重复。

- [桌面观察](acceptance-results/windows-current-inspection.json)中，2026-12-26 21:27:43 UTC 同时观察到 Antigravity 和 Codex 在各自的工作副本运行。前者编写 Python 时长转换器，后者编写测试。两个任务完成后才观察到第三个进程执行审查。通过检查点校验了程序与进程创建时间。代理启动前执行了限定出口的预检，未逐个追踪后续连接。工程选择器由测试程序代选。
- 退出后核对提案文件，再打开[确认合并与安全备份](acceptance-results/windows-current-integrated.json)。[独立复测](acceptance-results/windows-current-merge.json)重新编译、运行 11 项测试、核对 24 个额外案例和命令行输出，原始文件与批准的字节一致。启动时只授权两个工具，未启动 Claude Code。没有在这一轮中断真实混合代理。
- `verify_published_live.py --current --self-test` 检查上述回执与构建报告的对应关系，拒绝了 28 种错误和 4 次跨版本替换。该步骤只比较已保存的记录。另见[便携版 60 秒检查](acceptance-results/windows-portable-preflight.json)、[独立桌面流程](acceptance-results/windows-electron-current.json)和[内置服务 21 项](acceptance-results/windows-current-packaged.json)。后者的源文件摘要与下节的源码服务相同。

## 同批安装介质的隔离验收

[无界面安装](acceptance-results/windows-sandbox-payload.json)通过 22 项核对，包括安装与重装各自的文件清单。沙箱禁网，使用 LocalSystem 和显式安装目录。重装后两个版本和原有决定仍可读取。[交互桌面](acceptance-results/windows-sandbox-no-desktop.json)未进入安装环节。12 次探测均未得到可验证的来宾桌面会话，环境已销毁。

[另一次来宾单元测试](acceptance-results/windows-sandbox-current-units.json)完整执行了 312 项。308 项通过，Git 检查跳过，3 项便携存储检查在 `blackbox/portable.py:127` 发生 ValueError，整套失败。来宾诊断在同一临时区单独检查目录与标记文件，二进制所有者均与当前用户相同，访问列表均符合要求，所有者文本使用缩写而非数值 SID。原检查按数值文本匹配，两份诊断样本都被拒绝。探针未跟踪此前每次失败的原对象。普通权限结果独立记录。

## 离线浏览与旧任务授权

产品源码截至 `6b546f4`。[源码服务](acceptance-results/windows-source-release.json)的 21 项非中断检查通过，包含工程移开后的历史内容检查。[普通权限](acceptance-results/windows-ordinary-release.json)的 8 项文件和 Git 检查通过。没有改变原用户的目录权限。另有[前端 54 组模拟检查](interaction-coverage.md)和[离线入门图解 12 项](acceptance-results/windows-illustrated-guide.json)。首次试跑最后一组文件复核时，脚本在中文界面找英文按钮而超时。改为按当前语言定位，重跑全部 7 组文件复核通过。没有把自动化耗时当成首次用户的操作速度。

## 独立重建与内置解释器复测

以 `c22f4b7` 的源码归档为输入，在全新目录仅用本机锁定的依赖缓存、无 Git 元数据的源码和已核对的工具构建。[独立打包检查](acceptance-results/windows-rebuild-upgrade.json)核对了 151 个文件、153 个便携包条目、安装包和内置服务。随后[在内置解释器上运行](acceptance-results/windows-rebuild-local.json)的 21 项本地验收通过。测试前后的 32 份 Python 源文件摘要与[源码运行](acceptance-results/windows-source-upgrade.json)相同。该摘要不包含桌面资源、第三方运行时或原生代码。

## 升级时的隐私与恢复

本轮产品改动截至 `22ba257`。真实进程和模拟后端的界面检查分开统计，未启动 Claude Code 或登录账号。

| 检查 | 观察 |
| --- | --- |
| [源码独立验收](acceptance-results/windows-source-upgrade.json) | 21 项通过。源码集摘要前缀 `d6281e7ec1b5`。13 个数据库、4,481 行记录和 109 个解压内容块均未检出合成秘密标记。主机没有注入故障。 |
| [普通权限](acceptance-results/windows-ordinary-upgrade.json) | 8 项全部通过，含保护目录权限和本地 Git 暂存区。12 份输入合并摘要前缀 `3b765d4dc373`。 |
| [可视化交互](interaction-coverage.md) | 同一组前端资源通过 19 组恢复与交接、6 组选择范围、28 组协作与应用状态检查。先运行的[28 组报告尚未保存前端摘要](acceptance-results/windows-ui-upgrade-states.json)也保留，随后在工具中补录资产摘要并重新执行全部 28 组。 |
| [图解入门](acceptance-results/windows-guide-updated.json) | 检查离线文档两种语言、5 个宽度、键盘与打印，共 12 组。 |
| 较早的同轮回归 | [保护服务](acceptance-results/windows-source-consent.json)、[普通权限](acceptance-results/windows-ordinary-current.json)与此前的[交接](acceptance-results/windows-ui-private-recovery.json)、[重新选择](acceptance-results/windows-ui-private-selection.json)、[界面状态](acceptance-results/windows-ui-private-states.json)均单独保留。 |

## 交接权限与目录边界修正

这一轮从 `5981a82` 的源码归档建立独立工作目录，使用本地缓存的工具，清除构建进程对 Git 的可见性。没有更改宿主机联网设置。便携版应用目录的 SHA-256 前缀为 `e79048b33de3`。实际安装、真实模型与压力测试另列，不能从下列断言外推。

| 检查 | 观察 |
| --- | --- |
| [修正前的补充步骤](acceptance-results/windows-source-rebuild-step.json) 与 [全新构建](acceptance-results/windows-source-rebuild-clean.json) | 初次重建 `51964be` 的安装包成功，但便携打包检查缺少 Electron 参考程序。显式准备依赖后，同一份工作区通过。随后在构建脚本中加入准备步骤。新目录只用锁定依赖和源码归档即完成安装版、便携版和内置服务检查。 |
| [源码](acceptance-results/windows-hardened-source.json) 与 [内置解释器](acceptance-results/windows-hardened-packaged.json) | 各 21 项通过。两次分别检查 13 个数据库、4,481 行记录和 109 个解压内容块，未检出测试秘密标记。此轮关闭主动中断测试。 |
| [普通进程复测](acceptance-results/windows-ordinary-scope.json) | 同一批 8 项全部通过，包括便携存储权限和 Git 暂存区。12 份受测文件合并摘要前缀为 `3baa0acad55b`。 |
| [恢复与授权](acceptance-results/windows-renderer-authorization.json) 和 [其他界面状态](acceptance-results/windows-renderer-final.json) | 采用实际构建的界面、合成服务。15 组恢复与授权、23 组状态检查通过。包括中英文往返不补回已删除的摘要、接收者或审查者失效时不能继续授权、空稿不能发送。见[交互覆盖](interaction-coverage.md)。 |
| [协议](acceptance-results/windows-protocol-audit.json) | 20 种来源与目标标签组合，13 个封装错误、68 个缺字段、35 个内容错误被拒绝。测试汇总通过但某项有非零测试退出码时，摘要提示检查。相同任务后续明确成功可以解除提醒。 |
| [离线图解入门](acceptance-results/windows-handbook.json) | 两种语言和 5 种宽度，另测键盘切换与打印时显示折叠内容。使用离线浏览器，无意外请求。 |
| [交付检查自测](acceptance-results/windows-delivery-rejections.json) | 24 个合成场景，覆盖本地及 CI 文件清单、摘要、版本、目录跳转、硬链接和历史包损坏。实际交付目录须用最终校验表单独核实。 |

## 第一轮 Windows 候选包复核

[核对这一轮安装包和便携版的完整摘要](acceptance-results/windows-package-verification.json)。本节对应旧应用目录 `7f59d26f1745…`，区分当时的候选构建、开发版桌面与合成测试。程序、来源和目录在每次实验前核对，测试仅使用专门生成的工程。没有启动 Claude Code 或 Gemini CLI。

| 检查 | 实际结果 |
| --- | --- |
| [桌面协作第一阶段](acceptance-results/windows-live-desktop-inspection.json) | 使用安装在本机的 Google Antigravity CLI 开发时长转换程序，Codex CLI 同时写测试，随后由单独的 Codex 进程审查。记录了三个不同进程的镜像身份和创建时间核对结果，同时观测到两位执行者。通过 11 个独立测试方法。界面展示两份完整文件差异，原工程此时仍只有说明文件。 |
| [关闭再打开并确认合并](acceptance-results/windows-live-desktop-integrated.json) | 核对两个文件与第一次审阅的摘要一致，用正常确认界面合并。复查合并前安全版本、合并后版本、说明文件和两份实际写入的内容。没有重新请求模型。 |
| [独立验证合并结果](acceptance-results/windows-desktop-merge-verification.json) | 第三方 CLI 退出后，脱离 Blackbox 重新校验授权摘要和合并字节。两份源码编译成功，11 项单元测试重新通过。额外检查 14 个正常输入、10 个非法输入及命令行精确输出。原文件摘要不变。 |
| [打包后的本地记录服务](acceptance-results/windows-packaged.json) | 21 项检查通过，包括原目录可用与原目录被替换后的另存。两个场景各逐个核对了 43 个文件与两个目录，均跳过两份敏感资料。扫描 13 个数据库、4,481 行以及 109 个解压块，未发现测试用凭据。没有给宿主机注入断网或崩溃。 |
| [非提升进程的免安装桌面](acceptance-results/windows-portable-desktop.json) | 13 项通过。成功保护、监测、两次正常退出、重开、取消恢复、仅恢复所选文件、核对备份及工程移走后另存。只替代了系统目录选择。 |
| [离线安装、卸载与重装](acceptance-results/windows-guest-final.json) | 独立验证器的 21 项检查通过。网络禁用的全新 Windows Sandbox，LocalSystem 身份、会话 0、指定安装目录。卸载后重装的两个快照和项目决定完整。未验证安装版窗口和真实重启。 |
| [独立普通权限复测](acceptance-results/windows-ordinary-user.json) | 非提升的中完整性 UAC 筛选令牌。便携存储和身份 7 项、Git 工作树与暂存区 1 项均通过。只在新建的临时目录中操作。检查了对应的 12 次 Git 命令和清理结果。不能据此更改系统账户下的失败结论。 |
| [开发桌面](acceptance-results/windows-electron-desktop.json) 与 [界面状态](acceptance-results/windows-renderer-states.json) | 实际开发版 Electron 13 项通过，三次主要操作后约 3.072 秒完成首次保存。另有模拟服务的浏览器界面测试 23 组通过，没有意外外部请求。均未测真人安装时间。 |

### 两次未完成的桌面验收

1. [第一次](acceptance-results/windows-live-desktop-incomplete.json)任务队列显示三方完成，但独立工具未能证明三个进程身份和作者同时在线。具体原因未确认。未合并。新核验方法同时持有 Windows 进程句柄并核对映像文件和创建时间，保留拒绝条件。
2. [第二次](acceptance-results/windows-live-desktop-review-incomplete.json)实际审查输出中有 10 个通过的方法，审查仍被判为未核验，未合并。用同一测试文件重放读取步骤时，Python 词法分析产生 26,758 个字符，超过单条记录的 16,384 字符上限。原逻辑因此丢弃整轮测试证据。修复后只排除被截短、已成功且能明确识别的文件查看操作。事件被移除、测试结果自身不完整、未知截断或命令失败仍不能放行。未将历史记录追改成通过。
3. 后续在完整的新工程上重新生成、审查和合并。见[可重复的桌面验收步骤](live-desktop.md)。系统文件选择由测试提供。审查的 `listed` 标记代表命令输出中的测试模块与实际变化对应，无法单凭它确定工具内部工作目录。合并后单独在新副本执行，使用的文件都与人工核对的摘要相同。

### 分阶段的沙箱异常

[220 项测试的一轮](acceptance-results/windows-guest-units.json)有 216 项通过。[加入队列及审查回归用例后的一轮](acceptance-results/windows-guest-expanded-units.json)有 233 项通过，共 237 项。两轮都在便携版需要实际普通账户权限的三个用例上收到 `ValueError`，另有一项因客体没有 Git 跳过。两次整套测试都失败。离线安装验证和普通用户验证分开列出。

[第一轮构建的完整沙箱单元测试](acceptance-results/windows-guest-release-units.json)运行 240 项，236 项通过，断言失败 0 项，3 项异常、1 项跳过。三个异常来自 `tests.test_portable.PortableStorageTests`，被 `blackbox/portable.py` 第 127 行的私有目录权限检查拒绝。访客没有 Git。没有收集账户 SID 或实际安全描述符，不能据此断定具体权限条目。未放宽普通账户保护。先前独立普通进程验证的 12 个相关源码文件与此版本一致。尚无同一环境 240 项全部通过的证据。

## 开发过程中的单独记录

| 证据 | 范围与结果 |
| --- | --- |
| [Windows 进程与恢复](acceptance-results/windows-interruptions.json) | 开发版本的 21 项检查通过。含私有管道意外关闭、同库重复启动、异常帧、临时读写失败、服务强制结束与重启、写入中断、用户后续编辑保护及恢复前备份。该轮扫描了 11 个数据库、212 行记录和 26 个解压内容块。 |
| [100 次恢复中断](acceptance-results/windows-stress-100.json) | 每次比较 26 条相关路径。68 次得到完整的恢复前状态，32 次得到完整的恢复后状态。未观察到混合文件集、临时文件遗留或已确认记录丢失。中断请求时机与操作系统实际调度不同，另有独立用例确定性地在两次替换之间中断。 |
| [后续本地复检](acceptance-results/windows-local-01.json) | 16 项常规检查通过。关闭故障注入。拒绝 8 类私有根目录、15 类异常交接数据、已更换的默认及自定义账号目录、来自其他账号目录的会话。9 个数据库、178 行记录和 21 个解压内容块通过检查。 |
| [四适配器本地复检](acceptance-results/windows-local-02.json) | 17 项常规检查通过。关闭故障注入。私有根目录覆盖增至 12 类。新增 Antigravity 工程登记、交接格式和默认禁用状态检查。未启动外部代理，也未测试其网络出口、登录或原生恢复。 |
| [长会话与交接复检](acceptance-results/windows-local-03.json) | 18 项常规检查通过。关闭故障注入。输入 4,101 条合成会话事件并另记一项人工决定。程序标明记录不完整，本地保留 4,001 条。断开会话文件关联并重启服务后，交接包选取 32 条，仍包含最初的要求、早期人工决定和最新进展。核对了省略数量。 |
| [普通需求与隐私复检](acceptance-results/windows-local-04.json) | 19 项常规检查通过。关闭故障注入。增加区分普通英语形容词和 HTTP Basic 凭据的检查。正常的计算器开发要求出现在两种语言的导出中，随机编码的认证标记没有出现在验收输出、数据库或解压内容中。检查 11 个数据库、4,203 行和 23 个解压内容块。 |
| [同版本源码复检](acceptance-results/windows-local-05.json) | 源码摘要 `1de454f6ba0c…` 与本次测试时解包目录内的 Python 模块一致。19 项常规检查再次通过。运行的是冻结的源码副本，安装及打包后的实际操作需另行验收。 |
| [多进程实测证据复核](acceptance-results/windows-live-verification.json) | 对另行授权的真实 Codex CLI 记录执行 26 项一致性检查，全部满足。保留一条历史 PID 重用警告，详见下文。 |
| [跨提供商协作复核](acceptance-results/windows-mixed-verification.json) | 14 项检查通过。核对了合并前后的两份独立记录、进程重叠、文件分工、审查覆盖、授权摘要，以及合并后的构建、测试和运行结果。 |
| [真实 Codex 先行任务与跨提供商接续](acceptance-results/windows-mixed-lead-verification.json) | 20 项复核通过。Codex 先写入一个时间单位模块，服务重新打开后交由 Antigravity 实现功能，另一个 Codex 进程写测试。两项任务重叠 19.559 秒。独立审查覆盖两个文件。新增决定在接收方测试和运行结果中都得到验证。 |
| [离线沙箱部分结果](acceptance-results/windows-guest-partial.json) | **整轮失败，核心服务通过。** 访客系统账户在指定目录完成安装，核心检查 13 项通过。单元测试运行 190 项，186 项通过、3 项异常、1 项跳过。未取得交互窗口证据。 |
| [独立的无界面重装测试](acceptance-results/windows-guest-headless.json) | **无界面流程通过。** 新的离线访客使用系统账户和指定目录完成安装、写入、卸载、重装及重新打开记录。复核了 20 个访客检查项及 13 个服务检查项。重装前后各有 2 个版本，工程、最早快照和决定的组合摘要一致。未尝试桌面交互。 |
| [性能记录](performance.md) | 两次 90 分钟运行均完成。5,001 文件的活跃场景中，336 次修改均核对了快照内容，平均占用一个逻辑处理器的 4.317%，工作集峰值 34.30 MiB，最慢一次观察到保存需 5.480 秒。末段延迟上升。数据只覆盖开发版记录服务。 |

## 真实协作与交接

实测使用 Codex CLI 0.177.3。先行进程生成了只含时间单位常量的模块。随后写入的独立工程决定包含本次运行专属的标记。服务重启后，通过交接简报将任务转给新的编程代理。实现与测试在不同工作目录中并行执行。测试进程被中断后，通过新进程接续，另一任务继续执行。

首次审查时，系统将已退出测试进程的 PID 分配给了审查进程。记录中可见测试进程先结束，稍后才出现该审查进程。首次审查没有足够的通过凭据，系统未据此合并。第二次审查使用全新的 PID，具备对应的父进程和独立工作目录检查记录，覆盖两个变更文件。确认合并前原工程保持不变。合并后，语法编译、单元测试、命令行结果和边界检查均有成功记录。先行模块的摘要未变，新增标记出现在接收方的测试源文件和程序输出中。

此处复核的是运行器产生的时间序列、状态、摘要和布尔检查结果。独立复核工具不读取用户会话、凭据或私人工程，也不会重新运行提供商。原始运行证据的 SHA-256 在复核报告中。上述交接属于 **同一提供商的多个独立进程**。

## 跨提供商协作

另一次验收从关联 Codex 的本地工程资料开始。重启记录服务后，交接简报把一项只存在于工程记忆中的随机决定交给接收方。Antigravity CLI 1.6.4 实现功能，Codex CLI 0.177.3 编写测试。两项任务各自在单独的工作目录完成一个文件，报告的运行区间重叠 37.000 秒。第三个进程使用 Codex 只读审查两个文件，未修改文件。审查没有发现合并冲突。

前两次尝试分别缺少交付文件和遇到无人值守模式下的命令授权要求，均未合并。明确编辑工具、工作目录和权限条件后，第三次运行进入人工审查。核准的摘要绑定工程、协作任务、交接简报及两个文件。合并后摘要一致，编译、单元测试、命令行输出及边界输入验证通过。执行人员另行观察到 5 项单元测试通过，摘要只记录单元测试这一组的结果。

本轮实现任务没有可复核的工具事件。实现结果由文件摘要、审查和实际运行验证。该轮可证明保存的工程资料能交接给不同提供商组成的协作组。它不能证明资料最初由 Codex 模型生成，也没有恢复原生会话。独立核验只发布检查项目与两份原始记录的摘要。

### 由真实 Codex 进程先行开发

另一次独立运行要求核对先行进程。一个独立的 Codex CLI 进程用约 18.415 秒写入两个时间单位常量。经授权关联该任务的本地会话后，新增一项不在原文件中的决定。服务关闭并重新打开后，从交接简报恢复已有工作和新决定。

新进程中，Antigravity 实现格式化功能，Codex 编写测试。两个任务的时间区间重叠 19.559 秒。两者结束后，第三个接收进程使用 Codex 只读审查两份改动，未写入文件。未发现合并冲突。核准摘要同时绑定工程、协作任务、简报、先行模块和两个待合并文件。合并后原模块摘要不变，接收方代码导入了该模块，测试和运行结果包含新增决定。

独立核验要求 `--require-lead`，检查了进程身份、时间顺序、文件摘要、恢复记录、审查及四组构建与运行结果。执行人员另行报告 7 个单元用例通过，其中一个仅在内存中把每分钟秒数设为 7、每小时分钟数设为 5，输入 95 得到 `02:03:04`，证明接收方实际使用两项常量。两份摘要记录并不逐项列出这 7 个用例。

这项结果覆盖使用本地工程状态接续另一个提供商的工作。它没有把原始对话或登录状态迁移到接收方，也没有验证原生会话恢复。没有用这一结果推断 Claude Code、Gemini CLI 或其他组合已经通过真实接续验收。

## Windows Sandbox 离线核心验证

在 Windows 访客系统构建 26100 的会话 0 中，使用系统账户和独立指定的安装目录。安装程序退出码为零，安装后的应用程序和运行时摘要匹配。访客起始检查未发现活动网卡或默认路由。随后运行的单元测试阶段也记录了前后两次离线检查。该轮没有完整流程的最终离线检查。

产品内置运行时成功保护合成工程、恢复误改文件并保留未选文件，核对了自动备份，向第二工程导入交接资料。强制结束本次测试创建的记录服务后，重新打开同一资料库，已确认的快照、决定和备份仍在，监控能继续保存新修改。复检了 3 个数据库和 7 个解压内容块。

3 个便携版目录权限用例在 `blackbox/portable.py` 的权限检查处抛出 `ValueError`。没有断言失败。访客系统没有 Git，跳过 1 项 Git 证据测试。访客窗口自动化未找到可操作的安装版窗口，流程在卸载前的关闭检查处停止。这一轮不能证明普通账户下的便携版体验、卸载、重装或桌面可用性。独立核验保留了整轮失败状态，资料库恢复的局部结论单独列示。

### 单独复测卸载和重装

随后另建一次性沙箱，在同一系统构建的会话 0 中进行无界面测试。测试前后离线检查通过。产品运行时在本次安装的资料库中保存两版源文件和一项工程决定。卸载后资料库文件摘要保持不变。重新安装后，通过产品服务读取到同一工程，核对了首版和当前版原文及原来的决定。独立核验对比两份同轮证明中的组合摘要与版本数，并检查了时间次序、正常退出和沙箱销毁。21 项复核通过。

这次没有请求单元测试，也没有尝试交互窗口。默认桌面验收条件仍不满足。另行在普通 Windows 用户环境复测时，执行人员报告 7 个便携版用例及 1 个 Git 用例通过。它们属于不同的运行环境，未将上轮沙箱中的异常或跳过改写为成功。

## 未验证边界

- 解析 Codex、Claude Code、Gemini CLI 格式使用的是合成会话。原生恢复的 Windows 参数检查止于进程创建之前，不能证明任一真实账号已登录或原生恢复成功。
- 读写故障和异常退出覆盖测试子进程。沙箱从启动时就禁用网络，没有在运行中切换宿主机网络。操作系统重启、突然掉电、登录启动、普通账户默认安装位置仍需另行[虚拟机验收](vm-acceptance.md)。
- 过滤测试覆盖特定凭据及隐私标记。启用前应检查工程保存范围，分享前应预览导出。无法由有限样本推导出绝无秘密泄漏。
- 自动化记录可核对三次操作的基础保护流程。五分钟内由真人独立完成安装和保护、所有按钮在不同设备上的行为，仍需实际用户测试。

## English summary

The first Windows portable candidate ran an actual two-provider task from the product UI. Antigravity implemented the feature while Codex wrote the tests. A separate Codex reviewer ran 11 methods. After inspection, the application was reopened, the approved files merged and both versions checked. A separate tool compiled those bytes, reran the 11 methods, checked 24 additional inputs and verified exact CLI output. The inventory digest in the package report matches both phases. Each earlier incomplete attempt is retained.

The embedded service passed 21 non-disruptive checks. The non-elevated portable desktop passed 13 checks. An isolated, network-disabled LocalSystem guest passed the separate headless installation and history-reopen exercise. In the expanded guest unit run 236 of 240 tests passed. Three portable storage cases errored and one Git case was skipped. Seven portable cases and the Git case passed in an independent, non-elevated process on Windows. This does not turn the full guest run into a pass. No actual Windows reboot, ordinary default-path installation or live Claude Code or Gemini CLI test was performed.

The reports above cover separate development builds. A 21-case interruption run passed, followed by 100 complete tree comparisons after process termination. Sixty-eight recovered the prior state and 32 retained the new state. Later non-disruptive runs covered account and export boundaries, including Antigravity project and export controls. In the 18-case run a 4,101-event fixture plus one manual decision produced 4,001 retained events and 32 exported events. The handoff preserved the original request, the earlier decision and the latest update after detachment and service restart. Cases overlap across runs. No Antigravity process started in these checks.

The 19-case run added a regression for HTTP Basic credential masking. The ordinary request “Build a basic calculator.” survived English and Chinese export. The generated encoded credential was absent from the checked responses, database content and decompressed blocks.

The same-provider Codex exercise supplied evidence of a lead, a service restart, separate implementation and test workers, a restarted test worker, and a separate final reviewer. A prior unverified review reused an exited worker's process number and did not authorize integration. A new process passed the independent parent and workspace check for the final review. The evidence shows conflict-free integration, compilation, test and runtime checks, and a post-lead decision reaching both tests and runtime. The independent reader checks report consistency only.

The mixed-provider run began with saved Codex-associated project metadata. Antigravity CLI 1.6.4 implemented one file while Codex CLI 0.177.3 wrote tests in another workspace. Their task intervals overlapped by 37 seconds. A separate read-only Codex reviewer checked both files. Two earlier attempts stopped without integration. The third supplied separate pre- and post-approval records. Approved file hashes, decision transfer and all four execution checks matched. The implementation process reported no machine-verifiable tool events. This run establishes mixed-provider work from stored project context. It does not establish who originally authored that context.

A separate live-lead exercise passed all 20 checks. A Codex process first wrote a time-unit module. After a new decision and service restart, Antigravity implemented the feature while a second Codex process wrote tests. Their work overlapped for 19.559 seconds. A separate read-only Codex reviewer checked both changes. The original module survived unchanged, the new code imported it, and the new decision reached tests and runtime. The operator separately reported seven passing unit cases, including one using 7 seconds per minute and 5 minutes per hour in memory. Input 95 returned `02:03:04`. The receipts record grouped execution results. This is evidence of cross-provider continuation using project context. It does not establish native session recovery or other provider combinations.

An offline Sandbox run as guest LocalSystem in Session 0 completed installation to a custom destination and passed all 13 local service checks. A subsequent unit phase observed offline conditions again. Of 190 tests, 186 passed, three portable storage permission tests raised exceptions and one Git-dependent test was skipped. The UI probe could not confirm an interactive window. The overall guest run failed before uninstall. The narrower report preserves this failure and gives no desktop credit.

In a separate fresh offline Sandbox, LocalSystem completed an explicitly headless installation, uninstall and reinstall to a custom destination. Two versions and a project decision survived. The service checked both versions' contents. The independent reader verified 21 conditions including matching history receipts, before and after offline observations and disposal. This run requested no UI or unit checks. The operator separately reported seven portable storage cases and the Git case passing in an ordinary Windows user environment. Those observations do not revise the first guest's results.

Ordinary-user installation, actual account identity, machine restart behavior, exhaustive GUI behavior and five-minute usability require separate evidence. See the [test procedure](acceptance.md) for scope and commands.
