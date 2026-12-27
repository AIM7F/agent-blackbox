# Agent Blackbox 0.1.3 · Windows x64 本地预览

如果工程文件夹被移动了，打开 **恢复与交接 → 恢复工作**。看到 **仅含已保存的记录** 时，核对目标、文件和决策，再复制摘要或保存为文本。要找回代码，点 **查看已保存的文件版本**，选择需要的版本，另存到独立目录。

存档摘要只反映历史。当前文件、任务进度和代理连接均需另行核实。它不能恢复未记录的对话或未保存的编辑，也不会代你启动代理。切换工程、账号或摘要来源前，请先保存已编辑的草稿。

## 选择安装方式

- **安装版** 适合日常使用和自选登录启动。安装包名为 `Agent-Blackbox-0.1.3-x64-Setup.exe`。
- **便携版** 适合先用练习工程尝试。完整解压到新的本地私人目录，打开 `Agent Blackbox/App/Agent Blackbox.exe`。保留原版和原有的 `UserData`。便携版和安装版的记录库彼此独立。
- [本版校验值](acceptance-results/windows-archive-package.json)记录了两个包的完整 SHA-256。安装包开头为 `69ea17ec`，便携包为 `b3d26ffe`。本版未签名，未公开发行。保留系统安全保护，只运行来源可信的副本。

[图解入门](start.html) · [安装和卸载](install.zh-CN.md) · [操作手册](guide.zh-CN.md) · [急救卡](first-aid.md)

## 本版修复了什么

| 旧问题 | 本版的处理方式 |
| --- | --- |
| 工程移走后无法生成摘要 | 从该工程已验证的历史库读取，保留原目标、已记下的决定和文件信息。当前协作进度明确标记为未知。 |
| 两个账号保护同一个目录时，错误装回历史库可能混淆记录 | 存档摘要、时间线只读查看和另存时，在同一个只读事务里核对目录身份和登记快照。冲突时拒绝读取。这项检查不覆盖实时操作。 |
| 工程或已命名账号配置目录在同一卷改名后，旧路径检查可能遗漏新的位置 | 导出摘要和创建副本前，核对目标的父目录及其各级祖先身份。请用独立的私人目录，避开默认账号、跨盘副本和已改名的文件夹。 |
| 旧版测试偶发在 PowerShell 权限检查超时 | 将该项测试改成只读 Win32 权限查询，保留 12 秒上限与原始[失败记录](acceptance-results/windows-consent-guest-repeat.json)。没有更改产品权限策略。 |

## 这一版实际测过哪些场景

以下结果都来自关闭网络的 Windows Sandbox，使用合成工程。桌面操作由测试程序驱动真实便携版。部分文件与文件夹选择器由测试程序代选。测试没有访问真实账号和用户项目。

- [首次保护](acceptance-results/windows-archive-first-use.json)经过 3 个主要操作保存第一版，用时 11.374 秒。从开始练习到导出文本为 16.280 秒。只恢复遗失的菜单，保留修改后的营业时间，重开可查看 4 版。[独立复核](acceptance-results/windows-archive-window-review.json)标明了非交互式系统账号和计时范围。
- [工程移走](acceptance-results/windows-archive-moved.json)后，真实窗口显示存档状态，可把摘要另存为 Markdown，原目录保持缺失。取消恢复未写入，确认另存只创建了新副本。
- [两个工程](acceptance-results/windows-archive-multi-project.json)的暂停、恢复、封存与自动保存互不串用。跨工程导入取消后没有写入，明确确认后才新增一则备注。
- [两轮独立安装](acceptance-results/windows-archive-pair.json)各通过 360 项单测且零跳过。每轮均检查安装、卸载、重装及历史重开。[0.1.2 到 0.1.3 的记录库迁移](acceptance-results/windows-archive-upgrade.json)通过 9 项验证。测试使用两个便携版内置服务打开同一份合成记录库，没有覆盖安装旧版。
- [应用异常退出](acceptance-results/windows-archive-restart.json)后可重开历史并写入第四版。[12 轮恢复过程中断](acceptance-results/windows-archive-stress.json)检查了 25 份测试文件，每次都观察到完整的一侧状态。
- [29 项源码场景](acceptance-results/windows-archive-source.json)和[24 项打包服务场景](acceptance-results/windows-archive-packed.json)分别通过。两者的 Python 代码摘要相同。另有[93 项渲染界面检查](acceptance-results/windows-archive-renderer.json)使用模拟后端。各组覆盖范围重叠，不能相加作为覆盖率。
- 在 5,001 个测试文件上[持续记录一小时](performance.md)，共核对 221 次自动保存。采样内存最高 37.69 MiB，仅包含便携版的记录服务。
- [队列演练](acceptance-results/windows-archive-queue.json)中两个合成进程并行，一个中断后另一个继续。保存草稿后重试，独立检查并合并指定文件，合并后运行 6 项测试。这项演练只验证调度和合并。0.1.0 的[真实模型协作](acceptance-results/windows-audit-mixed.json)不能替代当前版本的真实服务商验收。

应用源码对应本地提交 `0bf8090`。后续提交更新了验收脚本与材料。打包时曾遇到离线缓存未命中、缺少 npm 以及自定义 Electron 目录多出两个文件。三次尝试均未作为交付包。最终使用标准缓存，执行原有的完整清单、运行时和许可证检查。[构建与验收方法](build-pipeline.md)和[虚拟机复测](vm-acceptance.md)说明如何重做这些检查。

## 仍有的限制

本次没有完成普通用户首次安装计时、真实断电或 Windows 重启、不同供应商账号下的真实接力，以及中断后由另一位真实代理独立验收并合并。未验证其他操作系统。保护以符合规则的源码和文本为主。二进制、超限文件、未落盘内容和跳过项需另行备份。记录库没有额外加密，分享前应检查历史备份和导出材料。启用真实模型会使用相应服务商的登录状态、额度和数据处理规则。

## English summary

When a project folder goes missing, choose **Recovery & handoff → Recover work**. If a saved brief is available, check the last recorded goal and files, then copy or export it. The brief marks live project and team state as unknown. To recover files, use **View saved file versions** and create a separate copy.

This unsigned Windows x64 preview completed two offline installation runs of 360 tests each, an upgrade of a synthetic 0.1.2 library using the two embedded services, and automated recovery in the packaged desktop app. The first save took 11.374 seconds with automated selection in a three-action practice workflow. These tests ran as LocalSystem in Session 0. They did not measure a person's first installation, reboot Windows or call real providers. See [English guide](guide.md), [package checks](acceptance-results/windows-archive-package.json) and [test details](verification.html).
