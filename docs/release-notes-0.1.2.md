# Agent Blackbox 0.1.2 · Windows x64 本地预览

用于本机试用，安装包没有数字签名。尚未对外发布。选用 [0.1.2 构建](acceptance-results/windows-consent-package.json)时，请核对安装包摘要以 `8adc308d` 开头，免安装 ZIP 以 `f4fd7eed` 开头。完整校验值在同一份报告里。

## 新手最常用的三个操作

1. **开始保护**。在欢迎页选择工程目录，确认位置，点开始保护。选错了可换目录。遇到无权读取等错误，保留已填的名称和代理选项，重新选一次文件夹或会话文件再确认。
2. **找回文件**。打开时间线，选文件仍在的那一版。点比较与恢复，取消不需要的选项，核对替换和删除清单，再点备份并恢复。拿不准时先另存副本。
3. **换模型继续**。从恢复与交接页面核对摘要、目标和约束。读取或发送任何会话前，先确认工程和环境。没有可恢复的原生会话时，摘要只能帮新会话接手。

[图解入门](start.html)可离线阅读。[练习工程](practice/README.md)可用来体验恢复，不需要连接编程代理。

## 建议先升级再交接

此前版本对部分带默认值或拼接的表达式、成对的配置名称和值、全角标点和部分查询参数识别不足。用随机生成的测试值重现过写入本地快照或交接材料的情况。同时，有些正常的环境变量引用会被误判，带引号的普通说明也可能在二次交接时丢失。[旧版复现](acceptance-results/windows-patch-boundaries-incomplete.json)和[新版回归](acceptance-results/windows-consent-boundaries.json)用的是同一组脚本。测试没有使用真实密钥。

- 升级后的首次保存会重新检查未改动的文件。历史库、旧工作副本和已经导出的文件继续保留。升级不会擦除过去保存的内容。
- 重新分享前请打开新版生成的文件核对正文与路径。确认确实曾将有效凭据发给无权访问的人时，再按相应服务商流程撤销或更换。
- 默认保护可读取的源码与文本，每份不超过 4 MiB。记录库没有额外加密。模式识别仍可能漏报和误报。请保留独立备份。

## 协作变更

- 人工接管失败后，队列保持可恢复的暂停状态。仍在工作的同伴可以完成当前任务。重新打开旧版遗留的同类空转队列时，可以显式继续。失败的工作目录会被跳过，保留现场。
- 暂停、归档或恢复保护后，旧的写入确认失效。恢复保护后重新比较，再决定是否合并。暂停状态可以重新比较并明确恢复历史文件。归档后需要先取消归档才能原地恢复。
- 同一个 Gemini 用户主目录中，工程可以与 `.gemini` 配置目录并列。使用实际配置目录验证隔离。合成输入测试覆盖该路径，未启动 Gemini CLI 或验证真实账号。
- [旧版真实协作](acceptance-results/windows-audit-mixed.json)证明一次 Codex 与 Antigravity 的分工和合并。[另一次故障试验](acceptance-results/windows-audit-mixed-interruption.json)中，接手者和原开发者完成了工作，但重试独立审查时两次工具启动均返回 1223，审查未核实，未合并。尚无本版的真实代理端到端结果。

## 已知边界

协作目前按开发、测试、独立审查安排。应用不能自动处理任意大型依赖图，也不能隔离共享系统中所有可能的文件或网络访问。用户对代理和工程内容的授权仍很重要。多环境测试不能证明真实多账户授权从不混用。更多细节见[原始目标核对](goal-review.zh-Hant.md)和[实测结果](acceptance-results.md)。

## English summary

This unsigned local Windows preview invalidates stale approvals, asks for a new picker grant after failed operations, preserves ordinary quoted text across handoffs and checks additional credential formats. Recheck earlier exports before sharing. Old history and copies remain on disk. A failed manual takeover now leaves the queue resumable. Inactive projects keep review evidence while merge previews and integration are blocked. Synthetic profile tests do not establish live account isolation. The successful real multi-provider exercise belongs to 0.1.0. A separate interrupted run stopped before integration when the reviewer could not verify its tests.
