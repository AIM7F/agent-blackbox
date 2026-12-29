# Agent Blackbox

**Recover one file without losing the rest of your work.** A local desktop tool for project history, coding-agent handoffs and reviewed collaboration.

[English guide](README.en.md) · [Project story](docs/project-story.md) · [中文手册](docs/guide.zh-CN.md) · [验证记录](docs/acceptance-results.md) · [Apache 2.0](LICENSE)

**AI 改坏了一个文件，其他改动还想留着？** 从时间线找到旧版本，选中要找回的文件，核对差异后再恢复。程序会先备份当前状态。换个 AI 接手时，还可以把工程目标、已知问题和测试结果整理成交接摘要。

![Readmeter 示例工程的 Windows 时间线，可浏览每个版本的文件和变动](docs/images/timeline-zh-CN.png)

**当前公开的是 0.1.4 预览版源码。** [从源码构建](#从源码构建) · [复制两份小文件试用](docs/practice/README.md) · [安装与卸载](docs/install.zh-CN.md)。没有发布官方安装包，请勿安装同名 npm 包。

- **离线使用**　保护代码、比较版本、恢复文件和整理摘要都在本机完成，无需登录或购买 API。
- **可选的 Windows 协作**　让开发和测试在不同目录里工作。由独立进程审查后，用户选择要合并的修改。启动代理可能向服务商发送文件并消耗账号额度。
- **平台限制**　Windows x64 是主要测试环境。[Mac](docs/mac-preview.md) 和 [Linux](docs/native-preview.md) 仅提供离线预览。两份 Mac 试用包尚未在 macOS 实机验证启动。

## 如何核实效果

| 实验 | 观察到的结果 |
| --- | --- |
| [找回一份误删文件](docs/acceptance-results/windows-move-first-use.json) | 0.1.4 的 Windows 自动化练习中，找回了 `Menu.md`，保留了 `Hours.md` 的新内容，重开后核对了历史和备份。 |
| [恢复过程中中断记录服务](docs/acceptance-results/windows-move-packaged-crashes.json) | 25 个文件、60 次进程中断。40 次保留恢复前的完整状态，20 次保留恢复后的完整状态。没有做整机断电试验。 |
| [两个真实编程代理并行工作](docs/acceptance-results/windows-audit-mixed.json) | 0.1.0 的 Codex 与 Antigravity 完成分工、审查和合并。[另一轮中断测试](docs/acceptance-results/windows-audit-mixed-interruption.json)缺少可核验的测试证据，合并被阻止。0.1.4 尚未用真实模型复测。 |

[项目起因与分工](docs/project-story.md#中文) · [协作演练](docs/antigravity.md) · [应急恢复](docs/first-aid.md) · [换电脑](docs/move.md)

## 第一次使用

工程中有私密文件时，请先移出或用 [`.blackboxignore`](docs/privacy.md) 排除。仅设置 `.gitignore` 仍可能被记录。

1. 在 Windows x64 上运行本地构建的安装程序，或完整解压便携包后打开 `App\Agent Blackbox.exe`。
2. 点**选择工程文件夹**，选中代码目录，再点**开始保护**。想先试用，可以选择 [Cafe 练习工程](docs/practice/README.md)的副本。这一步不会启动 AI。
3. 在**工程总览**查看**保护中**和**上次成功保存**时间。打开**时间线 → 工程版本 → 浏览全部文件**，核对关键文件。若显示**未保存文件**，请先在所选目录里保存源码或文本。

只需选一种安装方式。同一份工程历史会压缩并复用相同的文件内容。不同环境的历史、协作工作副本、重试和另存的文件会额外占用空间。记录库没有固定的总容量上限。[查看磁盘占用说明](docs/guide.zh-CN.md)

关闭窗口默认会保留托盘保护。要停止，请在托盘里选择**完全退出**。安装版支持自选登录启动。

## 工作中断了怎么办

| 遇到的情况 | 下一步 |
| --- | --- |
| 代码被改坏或误删 | 从**时间线**选较早版本，点**比较与恢复**。默认全选，筛选不会取消隐藏项。只勾选需要的文件，点**恢复**，核对替换和删除项后点**备份并恢复**。 |
| 原工程目录丢失或被替换 | 打开**恢复工作**，可从已核对的本地历史中复制摘要。要找回文件，从**时间线**选择一个版本，点**另存为新工程副本**。 |
| 原来的会话不见了 | 点**恢复工作**，检查原目标、限制、记录与下一步。只有匹配工程和环境的已授权会话才会提供原生恢复入口。缺少原记录时可以复制摘要，无法凭空找回聊天。 |
| 换一种模型接手 | 在**恢复与交接 → 交接任务**核对接收方。编辑后的摘要可以复制、**保存文本**或授权交接。需要[完整 JSON](docs/protocol.zh-CN.md) 时，先保存编辑稿，再点**撤销编辑**。导出前请另行核对全文。 |
| 想让多个代理一起做 | 在**工程总览**输入需求，核对成员和分工。需要历史摘要时，先检查再附上。点**启动协作**即授权向所选代理分享需求、受保护的文件副本和所附摘要。合并前由你确认。 |

协作使用独立工作目录。可以把任务限定为只补测试、只写文档或只改实现。审查需要实际变更和可识别的测试结果。若发生冲突、测试证据不足或文件已变化，应用会阻止合并。授权运行前仍须确认工程可信，工作副本无法隔离恶意本机程序。详见[协作机制与边界](docs/scheduler.md)。

## 可以连接哪些代理

| 本地工具 | 适配范围 | 历史验收与本版限制 |
| --- | --- | --- |
| Codex CLI | 可选的本地记录关联、原生恢复入口、新任务与审查 | 0.1.0 在 Windows 测过真实协作。0.1.4 用合成进程做队列演练，未核验真实账号恢复。 |
| 反重力命令行工具 Google Antigravity CLI（`agy`） | 默认环境的新任务与摘要交接，实验功能 | 0.1.0 曾与 Codex 并行开发。0.1.4 尚未用真实模型重测。自身工具事件缺少可靠测试退出码，建议配合 Codex 审查。暂不读取旧对话。 |
| Claude Code | 本地记录适配、原生恢复入口和受限工具启动 | 只用合成数据验证协议。本次验收未连接真实账号。 |
| Gemini CLI | 旧版 JSON 和 JSONL 记录适配、原生恢复入口、新任务 | 只用合成数据验证协议。与 Antigravity 分别识别。 |

Claude Code 和 Antigravity 启动权限默认关闭，可在**设置 → 编程代理**单独管理。检测到程序仅表示找到了本机文件。桌面 IDE 的安装不能证明已安装相应 CLI。支持的环境可分别绑定不同的配置目录。软件无法识别同一个配置目录里悄悄切换的账号。参见[接入说明](docs/agent-support.md)。

## 先了解保护范围

- 默认保留符合条件的源代码和文本。未保存的编辑器内容、大型文件、二进制文件、媒体和已排除的目录需要另行备份。单文件上限为 4 MiB。可用 `.blackboxignore` 追加排除项。详见[文件历史](docs/vault.zh-CN.md)。
- 记录库和工作副本含有私有代码，保存在本机，未提供独立数据库加密。请保护数据目录。不要分享便携版使用后生成的 `UserData`。
- 软件会过滤已知凭据和敏感路径，导出和交接前仍应核对内容。参见[隐私说明](docs/privacy.md)和[安全政策](SECURITY.md)。
- 会话声明与实测证据分开呈现。程序无法从代理的一句“已经完成”确定构建或测试通过。自动保存也不能替代异地备份。

## 从源码构建

使用 Windows x64、Git、Node.js 24.19.0 和 CPython 3.13.15。进入源码根目录执行

```powershell
npm ci --no-audit --no-fund
npm run build
npm run portable
```

构建结果位于 `release/`。本地候选包尚未签名。升级后请先核对新保存版本和跳过项。[升级说明](docs/release-notes-0.1.4.md) · [Linux 构建](docs/native-preview.md)目前仅作离线工程预览。其他操作系统和处理器组合请按[实际验收记录](docs/acceptance-results.md)判断。

[持续集成模板（未启用）](docs/workflows/README.md) · [架构](docs/architecture.zh-CN.md) · [构建与发布审核](docs/build-pipeline.md) · [独立验收](docs/acceptance.md) · [性能数据](docs/performance.md) · [项目调研](docs/research.md) · [版本变更](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md)

源代码使用 [Apache License 2.0](LICENSE)。随包组件保留各自的[许可证和声明](docs/dependencies.md)。对外分发前请查看[二进制分发审核](docs/distribution-review.md)和[本版说明](docs/release-notes-0.1.4.md)。
