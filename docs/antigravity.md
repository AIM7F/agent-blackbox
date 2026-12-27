# 反重力与 Codex 协作指南 · Antigravity and Codex

[English](#english) · [隐私与权限 / Privacy](privacy.md)

## 中文

第一次使用，建议让 **Antigravity CLI 写功能，Codex 写测试，再由另一个 Codex 进程审查**。这是 0.1.0 的 Windows 便携版实测过的分工，0.1.3 未用真实模型重测。Antigravity 接入仍属实验性功能。

**为什么要选 Codex 审查？** Antigravity CLI 的测试记录缺少可核验的退出码。由它审查时，改动保留在副本中，无法在应用内合并。

如果从 **恢复与交接 → 交接任务** 进入，选 Antigravity CLI 接手开发。需要在应用内合并时，另行勾选授权 Codex 编写测试并审查。**授权后，Codex 也会收到相同的摘要和工程副本。**

### 第一次协作

1. **启用工具。** 先安装并登录 Codex CLI 和反重力命令行工具 Antigravity CLI（`agy`）。桌面编辑器和 Gemini CLI 不包含这项接入。打开 **设置 → 编程代理**，确认两款工具均已检测到，开启需要的启动权限。新库默认关闭 Antigravity。打开开关不会启动任务。
2. **保护工程。** 返回 **工程总览**，点 **选择工程文件夹**，选好目录再点 **开始保护**。首次练习建议选一个只含示例 `README.md` 的文件夹。已有工程时，可切换到它或点 **添加工程**。
3. **核对分工。** 若显示旧任务，先点 **新建协作**。已有任务运行时先查看进度。输入需求，只选 Antigravity CLI 和 Codex CLI。确认反重力开发、Codex 测试和独立审查。必要时点 **交换开发与测试**。

   可以复制已实测的 [Clock 练习工程](practice/README.md)，把 `SPEC.md` 全文粘贴到需求框。如果本机可以运行 Python，也可尝试下面这个简短版本。

   > 在 `duration_tool.py` 实现 `format_duration(seconds)`，把非负整数秒转换为 `HH:MM:SS` 字符串。超过 24 小时继续累加，90061 秒返回 `25:01:01`。负数、布尔值和非整数都抛出 `ValueError`。在 `tests/test_duration_tool.py` 测试 0、3661、90061、True 和 -1。

4. **确认分享范围。** 需要旧进度时，点 **附上历史摘要（可选）**，核对后点 **附上摘要**。从摘要删字不会改变工程文件。点 **启动协作** 即授权两款工具接收需求、受保护的文件副本和所附摘要，可能向服务商发送内容并消耗账号额度。

开发和测试使用独立副本。看到 **可合并** 后点 **审查并合并**。**默认全选，筛选不会取消隐藏项。** 查看差异，点 **合并**，核对总数、替换和删除项，再点 **备份并合并**。备份可在时间线查看。

### 遇到问题

| 看到的情况 | 怎么处理 |
| --- | --- |
| 未检测到 Antigravity | 需要单独安装官方 Antigravity CLI。桌面编辑器和 Gemini CLI 都是独立产品。安装后从托盘退出并重开，再到设置刷新。 |
| 需要批准或没有权限 | 展开任务查看原因。开发或测试任务可按提示接管或重新分配。副本无法读取时，检查文件夹权限，无需授予整机管理员权限。 |
| 账号、地区、模型或额度不可用 | 在服务商官方客户端确认默认账号、服务资格和额度。出口校验通过也不能保证服务可用。恢复后重试，等待期间仍可保护文件、导出交接材料。 |
| 没有可合并的修改（`no_changes`） | 展开任务，查看 **代理输出 · 仅供参考**。检查是否只给了建议，或者改动在保护范围外。 |
| 指定连接未通过检查 | 等指定代理恢复后再重试。检查失败会阻止本次 Antigravity 启动，不会自动改走其他线路。 |

**自己修改副本。** 展开开发或测试任务，选 **人工接管** 并确认，点 **打开任务目录**。改好后点 **提交人工修改**。独立审查不能人工接管。解决问题后，可用 **重新审查** 再核对成果。

**暂停和停止。** **暂停协作** 会结束当前工作进程并保留副本，点 **继续协作** 可重启未完成的任务。**停止协作** 保留队列和已完成成果。要彻底退出，请从托盘选择 **完全退出**。

**账号、模型和出口。** Antigravity 使用现有默认环境，无法在这里切换账号或恢复其原生聊天。可从 **恢复与交接** 把核对过的摘要交给新任务。未指定模型时，Antigravity CLI 可能选择 Gemini 以外的模型。若必须使用固定出口，启动前先确认已配置[私人线路](threat-model.md#optional-antigravity-preflight)及明确的 Gemini 模型。检查只覆盖 Antigravity 启动前的一次连接，无法保证后续请求或 Codex 的出口。Codex 沿用自身环境。

## English

For a first run, let **Antigravity CLI implement the feature, Codex write tests and a separate Codex process review**. This combination was verified in the 0.1.0 Windows portable app. The 0.1.3 trials used local fixtures. Antigravity support remains experimental.

**Why choose Codex for review?** Antigravity CLI does not report a verifiable test exit code. When it reviews the work, changes stay in copies and the app cannot merge them.

In **Recovery & handoff → Hand off**, choose Antigravity CLI for development. To enable integration, tick the separate box allowing Codex to write tests and review changes. **This also gives Codex the same summary and project copy when you start the handoff.**

### Your first run

1. **Enable the tools.** Install and sign in to Codex CLI and Antigravity CLI (`agy`). The Antigravity desktop editor and Gemini CLI are separate products. In **Settings → Coding agents**, check that both tools are detected and allow them to launch. Antigravity starts disabled in a fresh library. Enabling a tool does not start a task.
2. **Protect a folder.** In **Overview**, click **Choose project folder**, select a folder and click **Start protection**. For practice, use a folder containing only a sample `README.md`. If you already protect a project, switch to it or choose **Add project**.
3. **Check assignments.** If a past run is shown, choose **New run** first. If a run is active, check its progress. Enter the goal and select only Antigravity CLI and Codex CLI. Check that Antigravity will develop and Codex will test and review. Use **Swap development and testing** if needed.

   To start with the trial input, copy the [Clock practice folder](practice/README.md#english) and paste the contents of `SPEC.md` into the goal field. If Python is available you can also try this shorter request.

   > In `duration_tool.py`, implement `format_duration(seconds)` to convert nonnegative integer seconds to an `HH:MM:SS` string. Keep counting past 24 hours so 90061 returns `25:01:01`. Raise `ValueError` for negative numbers, booleans and non-integers. Test 0, 3661, 90061, True and -1 in `tests/test_duration_tool.py`.

4. **Check what you’ll share.** To include earlier progress, choose **Attach a history summary (optional)**, review the text and click **Attach summary**. Editing it leaves project files intact. **Start collaboration** shares your request, covered file copies and any attached summary with both tools. They may send content to their providers and use account quota.

Development and testing use separate copies. At **Ready to integrate**, choose **Review & integrate**. **All changes start selected. Filtering leaves hidden items selected.** Check the differences, choose **Integrate**, then verify the total, replacements and deletions before **Back up and integrate**. Find the backup in the timeline.

### Troubleshooting

| What you see | What to do |
| --- | --- |
| Antigravity not detected | Install the official Antigravity CLI separately. The desktop editor and Gemini CLI are different products. Quit from the tray, reopen the app and refresh Settings. |
| Approval or access required | Expand the task. You can take over or reassign development or testing when offered. For an unreadable working copy, check its folder permissions. Keep administrator access disabled. |
| Account, region, model or quota unavailable | Check the default account, service eligibility and quota in the provider's own client. Passing a proxy check cannot guarantee service availability. Retry when available. File protection and handoff export remain available offline. |
| No eligible changes (`no_changes`) | Expand the task and check **Agent output · reported only**. The agent may have suggested changes or edited only excluded files. |
| Required connection unverified | Wait for the designated proxy to recover, then retry. A failed check blocks that Antigravity launch without switching routes. |

**Edit a working copy.** Expand a development or testing task, choose **Take over**, confirm and select **Open task folder**. After editing, choose **Submit manual edits**. Independent review cannot be taken over. Use **Review again** when available after resolving the issue.

**Pause or stop.** **Pause run** closes the workers and keeps their copies. **Resume run** restarts unfinished tasks. **Stop run** keeps the queue and completed work. To exit completely, choose **Quit** from the tray.

**Accounts, models and routing.** Antigravity uses its existing default environment. Account switching and native chat recovery are unavailable here. Use **Recovery & handoff** to send a reviewed brief to a new task. Without an explicit model, Antigravity CLI may choose a model other than Gemini. If a fixed exit is required, confirm the [private policy](threat-model.md#optional-antigravity-preflight) and an explicit Gemini model before starting. The check covers one connection before an Antigravity launch. It cannot guarantee later traffic or Codex's route. Codex uses its own environment.

## 早期 0.1.0 便携版实测 · Earlier 0.1.0 portable build

反重力编写时长转换程序，Codex 同时编写测试。两方使用不同工作目录，第三个进程随后审查。完成[并行开发](acceptance-results/windows-delivery-inspection.json)和[备份合并](acceptance-results/windows-delivery-integrated.json)后，[独立验证](acceptance-results/windows-delivery-merge.json)编译了最终文件，重跑 10 项生成测试，另查 24 个输入和命令行输出。没有把其他轮次的测试累加。本轮没有故意中断运行中的服务商代理。

The earlier 0.1.0 portable app ran Antigravity and Codex in parallel, then launched a separate Codex reviewer. After approval the merged files passed 10 generated tests, 24 additional inputs and a command-line check. The following links describe an earlier build.

## 早期验收记录与官方资料 · Earlier evidence and references

- [并行开发与审查 / Parallel work and review](acceptance-results/windows-live-desktop-inspection.json) — 三个独立进程，开发和测试并行，等待人工确认。Three processes, overlapping development and testing, then a pause for approval.
- [确认合并 / Approved integration](acceptance-results/windows-live-desktop-integrated.json) — 合并前备份，写入两个已审查文件。A safety snapshot and two reviewed files integrated.
- [独立复验 / Independent verification](acceptance-results/windows-desktop-merge-verification.json) — 编译通过，重跑 11 项测试，另查 24 个用例。Compilation passed, 11 tests reran and 24 independent cases were checked.
- [Antigravity CLI](https://antigravity.google/docs/cli/reference/) · [Antigravity 无界面运行 / Headless mode](https://antigravity.google/docs/cli/headless/) · [Codex CLI](https://developers.openai.com/codex/cli/reference/) · [接入范围 / Adapter limits](agent-support.md)
