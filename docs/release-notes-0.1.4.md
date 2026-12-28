# Agent Blackbox 0.1.4 · Windows x64 本地预览

**日常使用只需安装一个版本。** 打开安装版，点**选择工程文件夹**，选好目录，再点**开始保护**。看到最近保存时间后，到时间线核对一份重要文件。保护文件无需登录，也不会自动启动编程代理。

[离线图解](start.html) · [验收摘要](verification-0.1.4.html) · [换电脑](move.md) · [安装与卸载](install.zh-CN.md) · [急救卡](first-aid.md)

## 这次改了什么

- **找回代码。** 从历史版本中选择文件，核对原路径、代理环境、版本和删除清单，再确认备份与恢复。目录失效时，可以从保存的历史另存新工程，原始记录继续留在原处。
- **避免看错工程。** 确认添加后，若无法刷新选中的工程，先点**重试刷新**。程序保留原来的选择。同名目录可以有各自独立的历史。恢复副本或从另一台电脑导入摘要时，先核对来源。
- **区分文件与会话。** 文件已保存时，会话仍可能缺失或仅部分收录。程序会分别提示。窗口隐藏后托盘不再显示旧的保护数量。暂停前，请先对重要修改点**保存版本**。退出检查只覆盖仍在保护中的工程。
- **换机时保留原始材料。** 导入 JSON 仅新增一条标明未经核实的本地记录。原始工程文件、会话和账号都不会一起搬过去。换机请另带受信任的工程文件并保留原 JSON。
- **协作成果需要审核。** 如果工作时原目录被替换、账号环境发生变化，或审查后文件又被编辑，应用会拒绝相关操作。缺少可核实的测试结果时可以查看提案。应用内合并目前需要已授权的 Codex 审查。

## 升级与磁盘

1. 确认最近一次保存已完成，暂停协作并从托盘完全退出。把工程和完整的私人记录库分别备份。不要覆盖原便携目录里的 `UserData`。
2. Windows x64 安装版是 `Agent-Blackbox-0.1.4-x64-Setup.exe`。需要便携版时，选择 `Agent-Blackbox-0.1.4-x64-Portable.zip`，完整解压后打开 `App\Agent Blackbox.exe`。两个版本无需同时安装。
3. 核对工程、代理来源、历史和暂停状态。关闭窗口默认会保留托盘。查看[实测的旧库升级路径](acceptance-results/windows-move-upgrade.json)。
4. [空间测试](acceptance-results/windows-move-storage.json)中的 48 个文本文件原样重复保存 12 次，记录库增加 16 KiB，文件内容块仍是 48 个。修改、协作工作目录、工具下载的依赖、恢复副本都可能占用更多空间。不要直接删除记录库内部文件。

## 交付证据

| 文件 | SHA-256 |
| --- | --- |
| Windows 安装版 | `750d1dfd4c9bdd5f40b2aece32ba8e1142a28a5d0ebf2ff4a74ba23ff3599828` |
| Windows 便携版 | `9179e3ef96fbbc694288839053368551c8809b69f464d618c37760333a2f3fb2` |

[安装包清单](acceptance-results/windows-move-package.json) · [两轮安装与重装](acceptance-results/windows-move-paired.json) · [首次使用](acceptance-results/windows-move-window-review.json) · [两个独立沙箱交接](acceptance-results/windows-move-two-guests.json) · [异常退出](acceptance-results/windows-move-restart-review.json) · [实验记录与局限](acceptance-results.md)

**使用限制。** 这是未签名、未经公开发布的候选包。Windows 测试采用独立禁网环境，尚未核实真人首次安装、Windows 整机重启或断电。新版没有使用真实服务商账号进行协作。0.1.0 的[真实 Codex 与反重力 CLI 协作](acceptance-results/windows-audit-mixed.json)和[未能完成整合的中断试验](acceptance-results/windows-audit-mixed-interruption.json)仍分别保留。该次 Windows 验收未包括 macOS。后续的 [Mac 试用包](mac-preview.md)和 [Linux 预览](native-preview.md)只提供离线工程功能。不同处理器架构及受管理设备需分别验证。

**恢复时被打断**　先停止其他程序对该工程的写入，再重开。如果看到“文件和备份已保存”，不必再合并。请关闭占用文件的程序后重新保存。看到“上次操作可能只完成了一部分”时请保留现场，从时间线把操作前的备份另存到新目录。不要按临时文件名自行批量删除。查看[中断测试](acceptance-results/windows-move-publications.json)及[失败复现](acceptance-results/windows-move-withdrawn-reproduction.json)。

## English

Choose one Windows x64 package. The installer is the easier option. For the portable version, extract the entire ZIP to a private local folder before starting the executable inside `App`. Keep the original project and its history together when making private backups. Do not redistribute the portable folder after using it.

- Select a project, start protection and confirm that an important file appears in the timeline. Saving files requires no model login. Save important edits explicitly before pausing. The exit check covers active projects only.
- Verify the folder, profile and version before restoring. If the selected project cannot be refreshed, retry instead of registering it twice. The app reports interrupted or partial session capture separately. The tray discards an old count when hidden.
- Use a reviewed brief and a separate copy of your source files for a new computer. A JSON import adds an unverified note. Keep the original JSON and your own backups. It does not migrate accounts, source files or a model conversation.
- Identical file contents can share storage within a project. Team attempts use separate workspaces and may create additional dependencies. Verify your last save and keep unfinished work before freeing disk space.
- If the app says the changes were saved but cleanup is waiting, close the program holding the files and save again. Do not repeat the restore or merge. If a write is uncertain, preserve the working folder and save the pre-operation backup to a new folder from Timeline.
- An approved Codex reviewer is currently required for in-app integration. On the current build the team exercise used controlled local processes. Historical provider trials remain tied to the builds that ran them.

[Installation](install.md) · [User guide](guide.md) · [Offline report](verification-0.1.4.html) · [Privacy](privacy.md) · [Distribution review](distribution-review.md)

These Windows preview packages are unsigned. No public release is authorized. The sandbox tests do not establish ordinary-user setup time, a full Windows reboot, power-loss survival or cross-device account access. Linux and the subsequent [Mac previews](mac-preview.md) are scoped to offline projects. Native macOS launch remains unverified.
