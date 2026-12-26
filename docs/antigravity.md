# 反重力与 Codex 协作指南 · Antigravity and Codex

[English](#english) · [隐私与权限 / Privacy](privacy.md)

## 中文

第一次使用，建议让 **Antigravity CLI 写功能，Codex 写测试，再由另一个 Codex 进程审查**。这是 Windows 便携版已验证过的分工。Antigravity 接入仍属实验性功能。

**为什么要选 Codex 审查？** Antigravity CLI 的测试记录缺少可核验的退出码。由它审查时，改动可保留在副本中，但无法在应用内合并。使用 **恢复与交接** 时，请确认接收者是 Antigravity CLI，如需合并，请另行勾选授权 Codex 编写测试并审查。

### 第一次协作

1. **启用工具。** 先安装并登录 Codex CLI 和反重力命令行工具 Antigravity CLI（`agy`）。桌面编辑器和 Gemini CLI 不包含这项接入。打开 **设置 → 编程代理**，确认两款工具均已检测到，开启需要的启动权限。新库默认关闭 Antigravity。打开开关不会启动任务。
2. **保护工程。** 返回 **工程总览**，点 **选择工程文件夹**，选中代码目录后点 **开始保护**。已有工程时，可直接切换到它，或点 **添加工程** 保护另一个目录。
3. **输入需求。** 在 **工程总览** 的协作区输入目标，选中两款工具。若显示旧任务，请先点 **新建协作**。同一工程已有运行中的任务时，先查看其进度。核对分工，必要时点击 **交换开发与测试**。需要旧进度时，先检查并附上历史摘要。点 **启动协作** 后，所选工具将收到受保护的工程文件副本、需求及所附摘要，可能向服务商发送内容并消耗账号额度。

可以先在空白练习工程里试试这条需求。

> 用 Python 把非负整数秒数转换成时分秒。输入 3661 应输出 01:01:01。请写测试，覆盖零、跨小时和负数。

开发和测试使用独立副本。等到 **可合并**，点击 **审查并合并**，逐项查看差异后再确认。合并前会保存安全快照，可在工程时间线查看。

### 遇到问题

| 看到的情况 | 怎么处理 |
| --- | --- |
| 未检测到 Antigravity | 需要单独安装官方 Antigravity CLI。桌面编辑器和 Gemini CLI 都是独立产品。安装后从托盘退出并重开，再到设置刷新。 |
| 需要批准或没有权限 | 展开任务查看原因。需要交互确认时，可人工接管或改派。无法读取副本时，检查该目录的访问权限。无需授予整机管理员权限。 |
| 账号、地区、模型或额度不可用 | 在服务商官方客户端确认默认账号、服务资格和额度。出口校验通过也不能保证服务可用。恢复后重试，等待期间仍可保护文件、导出交接材料。 |
| 没有可合并的修改（`no_changes`） | 查看任务输出和独立副本。只给建议、没有写入文件或改动被排除，都可能没有可合并的结果。明确要改的文件和验收条件，再重试或人工接管。 |
| 指定连接未通过检查 | 等指定代理恢复后再重试。检查失败会阻止本次 Antigravity 启动，不会自动改走其他线路。 |

**暂停和停止。** 在协作进度中，选 **暂停协作** 会结束当前工作进程并保留副本，点 **继续协作** 可重启未完成的任务。选 **停止协作** 会结束本次协作，保留队列与已完成成果。关闭窗口可能只会隐藏到托盘。要彻底退出，请从托盘选择 **完全退出**。

**账号、模型和出口。** Antigravity 使用现有默认环境，无法在这里切换账号或恢复其原生聊天。可从 **恢复与交接** 把核对过的摘要交给新任务。未指定模型时，Antigravity CLI 可能选择 Gemini 以外的模型。若必须使用固定出口，启动前先确认已配置[私人线路](threat-model.md#optional-antigravity-preflight)及明确的 Gemini 模型。检查只覆盖 Antigravity 启动前的一次连接，无法保证后续请求或 Codex 的出口。Codex 沿用自身环境。

## English

For a first run, let **Antigravity CLI implement the feature, Codex write tests and a separate Codex process review**. This combination was verified in the Windows portable app. Antigravity support remains experimental.

**Why choose Codex for review?** Antigravity CLI does not report a verifiable test exit code. When it reviews the work, changes stay in copies and the app cannot merge them. In **Recovery & handoff**, check that Antigravity CLI is the recipient. To enable integration, tick the separate box to allow Codex to write tests and review changes.

### Your first run

1. **Enable the tools.** Install and sign in to Codex CLI and Antigravity CLI (`agy`). The Antigravity desktop editor and Gemini CLI are separate products. In **Settings → Coding agents**, check that both tools are detected and allow them to launch. Antigravity starts disabled in a fresh library. Enabling a tool does not start a task.
2. **Protect a folder.** Return to **Overview**, click **Choose project folder**, select your code folder and click **Start protection**. If you already protect a project, switch to it or select **Add project** to protect another folder.
3. **Describe the goal.** In **Overview**, enter the goal and select both agents. If a past run is shown, choose **New run** first. If a run is still active, check its progress. Review the assignments and use **Swap development and testing** if needed. To include earlier progress, review and attach a history summary. **Start collaboration** shares covered file copies, your request and any attached summary with the selected tools. They may send content to their providers and use account quota.

Try this in an empty practice folder.

> Build a Python duration formatter for nonnegative integer seconds. Input 3661 should print 01:01:01. Test zero, an hour boundary and negative input.

Development and testing use separate copies. At **Ready to integrate**, select **Review & integrate**. Check the diffs before confirming. A safety snapshot is saved to the timeline before integration.

### Troubleshooting

| What you see | What to do |
| --- | --- |
| Antigravity not detected | Install the official Antigravity CLI separately. The desktop editor and Gemini CLI are different products. Quit from the tray, reopen the app and refresh Settings. |
| Approval or access required | Expand the task. Take over or reassign a step that needs interactive approval. For an unreadable working copy, check its folder permissions. Keep administrator access disabled. |
| Account, region, model or quota unavailable | Check the default account, service eligibility and quota in the provider's own client. Passing a proxy check cannot guarantee service availability. Retry when available. File protection and handoff export remain available offline. |
| No eligible changes (`no_changes`) | Inspect the task output and working copy. The tool may have suggested changes, skipped writes or changed only excluded files. Specify the intended files and success criteria, then retry or take over. |
| Required connection unverified | Wait for the designated proxy to recover, then retry. A failed check blocks that Antigravity launch without switching routes. |

**Pause or stop.** In Team progress, **Pause run** closes the workers and keeps their copies. **Resume run** restarts unfinished tasks. **Stop run** ends the run and keeps the queue and completed work. Closing the window may leave the app in the tray. Choose **Quit** there to exit completely.

**Accounts, models and routing.** Antigravity uses its existing default environment. Account switching and native chat recovery are unavailable here. Use **Recovery & handoff** to send a reviewed brief to a new task. Without an explicit model, Antigravity CLI may choose a model other than Gemini. If a fixed exit is required, confirm the [private policy](threat-model.md#optional-antigravity-preflight) and an explicit Gemini model before starting. The check covers one connection before an Antigravity launch. It cannot guarantee later traffic or Codex's route. Codex uses its own environment.

## 验收记录与官方资料 · Evidence and references

- [并行开发与审查 / Parallel work and review](acceptance-results/windows-live-desktop-inspection.json) — 三个独立进程，开发和测试并行，等待人工确认。Three processes, overlapping development and testing, then a pause for approval.
- [确认合并 / Approved integration](acceptance-results/windows-live-desktop-integrated.json) — 合并前备份，写入两个已审查文件。A safety snapshot and two reviewed files integrated.
- [独立复验 / Independent verification](acceptance-results/windows-desktop-merge-verification.json) — 编译通过，重跑 11 项测试，另查 24 个用例。Compilation passed, 11 tests reran and 24 independent cases were checked.
- [Antigravity CLI](https://antigravity.google/docs/cli/reference/) · [Antigravity 无界面运行 / Headless mode](https://antigravity.google/docs/cli/headless/) · [Codex CLI](https://developers.openai.com/codex/cli/reference/) · [接入范围 / Adapter limits](agent-support.md)
