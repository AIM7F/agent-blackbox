# Contributing · 参与开发

Start with the [architecture](docs/architecture.md), [build instructions](docs/build-pipeline.md) and [acceptance guide](docs/acceptance.md). Keep the first project setup short, usable with a keyboard and possible without a provider account. Ship Chinese and English wording together.

## Before a change

1. Work from a reviewed checkout. Use a new branch and a disposable local project. Never point tests at a private workspace, an agent's actual account directory or a working Blackbox library.
2. Describe the user problem and how to reproduce it with invented files. For a security concern, follow the [private reporting policy](SECURITY.md). Do not put real logs, screenshots, names, account identifiers or secrets in a public issue.
3. Identify who owns each file. Keep adapter-specific formats inside adapters. Update the [protocol](docs/protocol.md) and fixtures when a packet changes. Keep old records readable or document a reversible migration.

## Check the change

Use the pinned Windows build environment. After installing dependencies, run the relevant checks, including the following for UI and documentation changes.

```powershell
npm run typecheck
npm run test:ui
node --test acceptance/bridge.test.cjs
python -B acceptance/check_docs.py
python -B -m unittest acceptance.test_source_archive
```

Use an isolated disposable VM for the complete Python suite, crash injection, installer tests and destructive fixtures. The [VM guide](docs/vm-acceptance.md) describes the offline boundary. Do not interrupt someone else's work, disable the host network or modify global proxy, firewall, account or startup settings to run a test. Real-provider checks are separate, opt-in and can consume quota. Never enable them in public CI.

For repeated builds, track free space on the system and work volumes. Keep signed-off packages, receipts and unit fixtures separate from disposable extracts. Run one sandbox at a time. Confirm disposal before the next run. See [test storage](docs/vm-acceptance.md) for the limited cleanup in the Windows installer controller. A failed trial can leave copies. Never purge an entire temp root, a linked worktree or a used portable folder.

Before committing, inspect the exact staged paths and run `git diff --cached --check` and `python -B acceptance/check_release.py`. The scanner is an extra check. Manually inspect proposed files and image metadata. Exclude packages, credentials, profile files, local routing policies, exports, raw test output and working databases.

## Submit a focused review

- Make one change per logical commit, using your own accurate authorship. Explain user-visible behavior, evidence, failure handling and remaining gaps.
- Describe test scope precisely. A scripted fixture, a real CLI, a GUI test and a human usability study answer different questions. Record failed or skipped checks.
- New dependencies need a reason, pinned versions, a license review and bundled notices where required. Include only material you may contribute under the project's license.
- Keep publication and external uploads separate from builds. Project owner approval is required before first publication. See [release review](docs/distribution-review.md).

## 中文速览

请先读[架构](docs/architecture.zh-CN.md)和[验收指南](docs/acceptance.md)。用虚构工程和全新的资料库复现问题。界面改动要同时照顾中文、英文、键盘操作和首次使用体验。真实代理调用需要单独授权，完整故障测试在隔离虚拟机中进行。

多轮打包前核对系统盘和工作盘的余量。将需保留的包、收据和单测输入与临时解压目录分开。一次只开一个隔离沙箱，确认已停止并检查空间后再继续。安装测试的[回收范围](docs/vm-acceptance.md)仅限本轮可验证的副本。失败时保留证据。不要清空临时目录、Git 工作树或已使用的便携版目录。

提交前逐项查看暂存文件、截图内容和元数据。请勿提交个人工程、用户资料库、代理路由、账号、密钥、会话内容或构建缓存。说明实际通过、失败和未验证的部分。对外发布前由项目所有者确认名称、许可证和公开范围。
