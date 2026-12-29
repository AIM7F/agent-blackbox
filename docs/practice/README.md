# 先用练习工程试一遍

[English](#english) · [图解入门](../start.html) · [实测摘要](../acceptance-results.md)

这里有两份练习。**先将想试的文件夹复制到一个空白的本机位置。** 只选它的副本。不要选整个仓库、软件目录或记录库。两份练习都没有脚本、登录信息或预制答案。

## Cafe · 离线找回不见的菜单

1. 在 Agent Blackbox 点 **选择工程文件夹**，选 `Cafe` 的副本，点 **开始保护**。等出现保存时间，到时间线核对 [Menu.md](Cafe/Menu.md) 和 [Hours.md](Cafe/Hours.md) 都已保存。
2. 只把练习副本里的 `Menu.md` 暂时移到 `Cafe` 外面。用记事本把 `Hours.md` 里的 `9` 改为 `10`，保存并关闭。等时间线记录这两项变化。
3. 在 **时间线 → 工程版本** 选第一版，点 **比较与恢复**。取消勾选 **选择全部文件**，只勾 `Menu.md`，点 **恢复**。核对确认框里只有这一个文件要新建，再点 **备份并恢复**。看到其他文件请先取消。

重新打开两份文件。找回的菜单里应是 `Tea 5`，营业时间仍是 `10`。整个过程不需要启动编程代理。自动化首次使用试验从同样两份文件开始，模拟的故障是菜单文件丢失。

## Clock · 可选的反重力和 Codex 协作

需要现成的 Python 3、Codex CLI 和 Antigravity CLI 环境。启动协作可能将练习文件和需求交给两款服务，也会使用账号额度。只想试本地保护时到此即可。

若未显示反重力，请到 **设置 → 编程代理** 检查 Antigravity CLI。仅在打算使用时启用。回到工程总览，手动选中它和 Codex CLI，核对分工。

1. 单独保护 `Clock` 副本。核对只有 [SPEC.md](Clock/SPEC.md)。这份英文需求和[真实协作试验](../acceptance-results.md)的初始文件完全相同。目标是让程序把 3,661 秒换算为 `01:01:01`。
2. 用记事本打开它，把全文复制进工程总览的需求框。**无需在终端执行文件中的命令。** 确认 Antigravity CLI 开发，Codex 写测试，由另一个 Codex 进程审查。不要附上任何私人历史。
3. 确认愿意分享后再点 **启动协作**。查看进度和审查证据。只有在读过代码并确认能信任后，才考虑合并。预计新增 `duration_tool.py` 和 `tests/test_duration_tool.py`，不会改写原需求。

模型输出每次都可能不同。没有可核验的测试结果时，先查看[分工与接管说明](../antigravity.md)。练习副本无法隔离不可信代码。

## English

Copy either folder to an empty local location. Choose **only the copy** as your project. Keep the repository, application directory and history library out of it. Neither sample contains executable files, credentials or prepared answers.

### Cafe · Recover a missing menu offline

1. Click **Choose project folder**, select your copy of `Cafe`, then click **Start protection**. Check the first version for [Menu.md](Cafe/Menu.md) and [Hours.md](Cafe/Hours.md).
2. Temporarily move only the practice copy of `Menu.md` outside `Cafe`. In Notepad, change `9` to `10` in `Hours.md`, save and close the file. Wait for both changes to appear in the timeline.
3. Select the first version in **Timeline → Versions**, compare it and clear the selection. Select only `Menu.md`. Confirm the backup and restore only if the prompt lists only that new file.

Reopen both files. The recovered menu should contain `Tea 5` and opening time should still be `10`. This needs no agent. The automated first-use trial began with these same two files and simulated a missing menu.

### Clock · Optional Antigravity and Codex practice

You need Python 3 and working local Codex CLI and Antigravity CLI environments. Running agents can send the files and request to both providers and use your quota. Skip this exercise for offline use.

If Antigravity is missing, check **Settings → Coding agents**. Enable Antigravity CLI only if you want to use it. Back in Overview, select it and Codex CLI, then review the assignments.

1. Protect a separate copy of `Clock`. Check that its only file is [SPEC.md](Clock/SPEC.md). This is the original input from the [mixed-provider trial](../acceptance-results.md). The example converts 3,661 seconds to `01:01:01`.
2. Copy the text from Notepad into the goal field in Overview. **You don't need to run any commands in a terminal.** Check that Antigravity is developing and two separate Codex processes will write tests and review the result. Leave prior history unattached.
3. Start only if you authorize sharing the sample. Review the evidence and inspect the changes before considering a merge. Expect just two additions, `duration_tool.py` and `tests/test_duration_tool.py`, with the original request unchanged.

Future outputs may differ. If test evidence is missing, check the [agent guide](../antigravity.md#english). Working copies do not provide a security sandbox for untrusted code.
