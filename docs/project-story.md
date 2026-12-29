# Agent Blackbox · Keeping work after a coding session ends

[中文](#中文) · [English guide](../README.en.md) · [Practice files](practice/README.md#english) · [Test records](acceptance-results.md)

A coding session can disappear after a tool has already changed files. Opening a new chat leaves two different questions. **Which edits are on disk? Which parts of the task are still unfinished?** Agent Blackbox gives people a timeline for the first question and an editable handoff for the second.

## Project direction and implementation

[AIM7F](https://github.com/AIM7F) initiated the project, defined the user experience and set its acceptance criteria. The priorities were a short setup, useful recovery without a paid model API, explicit approval before overwriting files and a way to test collaboration with real agents. Windows was the first target. The [original goals review](goal-review.zh-Hant.md) records gaps as well as results.

OpenAI Codex and collaborating AI agents performed substantial implementation, testing and documentation work under that direction. The repository preserves the original commit attribution. The [architecture](architecture.md), [failure reports](acceptance-results.md) and [verification code](../acceptance/) make those results inspectable.

## A two-file recovery

In the [Cafe exercise](practice/Cafe/), a menu disappears just as the opening time is updated. Rolling the entire folder back would discard the correct opening time. The desired outcome is to restore exactly one file.

1. Protect a copy of the practice folder, then check that both files appear in the first version.
2. Move `Menu.md` outside the folder, change the opening time in `Hours.md` and save it.
3. Select the first version. In **Compare & restore**, clear all selections and choose only `Menu.md`. Review the proposed write and confirm the backup.
4. Check both files and reopen the app. The previous menu, new opening time and pre-restore backup should all be present.

The [Windows 0.1.4 desktop check](acceptance-results/windows-move-first-use.json) exercised this sequence offline. It used an automated folder picker. It does not measure how fast a first-time user can learn the app.

## Three engineering decisions

| Decision | How to inspect it |
| --- | --- |
| Compare saved files with the live project before writing. A stale restore preview can overwrite a newer edit. | [Version history](../blackbox/vault.py) · [Ownership tests](../tests/test_restore_ownership.py) |
| Keep a model's claims separate from evidence. A new chat should be able to tell what was reported, which files changed and what tests actually ran. | [Handoff format](protocol.md) · [Evidence checks](../blackbox/jobs_evidence.py) |
| Give workers separate copies. Require a review and user consent before integrating changes into the original. | [Task planning](../blackbox/jobs_plan.py) · [Workspaces](../blackbox/jobs_workspace.py) · [Review criteria](scheduler.md) |

**When should the app decline to merge?** In an early [live collaboration](acceptance-results/windows-audit-mixed.json), Antigravity and Codex worked concurrently and a separate review verified the combined result. In the [interruption experiment](acceptance-results/windows-audit-mixed-interruption.json), a replacement worker continued, but the review lacked sufficient evidence. The original project remained unchanged. Both records are from 0.1.0.

**What happens during a crash?** In a [0.1.4 service test](acceptance-results/windows-move-packaged-crashes.json), the harness interrupted a 25-file restore 60 times. On recovery the files matched the entire earlier state in 40 runs and the entire restored state in 20. These counts cover process termination in a generated project. They give no guarantee about a power outage, drive failure or other projects.

## 中文

[AIM7F](https://github.com/AIM7F) 发起项目，确定了新手操作流程、优先支持的平台、覆盖文件前的确认要求和真实多代理协作的验收标准。OpenAI Codex 和协作代理承担了大量代码实现、测试与文档工作。项目保留了原始提交署名，读者可以核对[目标与现实差距](goal-review.zh-Hant.md)。

**最简单的验收方法是试一次“只找回菜单”。** 复制 [Cafe](practice/Cafe/) 文件夹，开启保护并确认两个文件都在历史中。移走菜单，再改好营业时间。恢复时先取消全选，只选菜单。重新打开软件后，应该同时看到找回的菜单、新的营业时间和恢复前备份。[Windows 版自动化记录](acceptance-results/windows-move-first-use.json)展示了这个过程，真人首次上手耗时仍待验证。

工程里最重要的三个选择是写入前核对文件、把模型自述和可验证证据分开、让各代理在副本工作并由用户决定是否合并。[一次真实协作](acceptance-results/windows-audit-mixed.json)通过了审查，[另一轮中断实验](acceptance-results/windows-audit-mixed-interruption.json)因证据不足而停下。两次都属于 0.1.0。0.1.4 在 25 个文件的测试工程上做了 [60 次恢复中断检查](acceptance-results/windows-move-packaged-crashes.json)，全部得到完整的恢复前或恢复后状态，尚未覆盖整机断电。

[回到项目首页](../README.md) · [架构](architecture.zh-CN.md) · [保护范围](vault.zh-CN.md) · [已知限制](agent-support.md)
