# Security policy · 安全政策

Agent Blackbox can retain source files, project notes, selected messages and command output. Treat the entire local library, its backups, working copies and exports as confidential. See [Privacy and data controls](docs/privacy.md) and the [threat model](docs/threat-model.md).

## Reporting a concern

1. On the project's official GitHub repository, check **Security** for a private vulnerability reporting option. If available, use it. Otherwise ask the maintainers for a private reporting channel in a public issue with a neutral title. Keep technical details private until a channel is confirmed.
2. In the private report, include the affected version or commit, Windows version, affected feature, expected and observed behavior and a minimal example using **invented data in a temporary project**. State which permissions were granted. Use harmless markers to demonstrate unwanted data retention or disclosure.
3. Never attach a real project, account files, authentication material, session logs, full command output, exported packets, database files or screenshots containing personal details. Share only the smallest synthetic example required. Coordinate disclosure with the maintainers.

No private email address, guaranteed response interval, supported release schedule or external security audit is claimed here. Development builds and fixture results have the limits in [Acceptance](docs/acceptance.md).

## If you suspect exposure

Stop the affected team run, pause protection and quit via the tray. Check independently opened CLI windows separately. Avoid further exports or sharing. If a credential may have left your control, revoke or rotate it through the issuing provider. Review copies already made, including workspaces, exports, clipboard history, backups and provider records. Updating the filter cannot remove old copies. Preserve evidence in a restricted location and redact it before reporting.

## 中文报告方式

请把工程记录库、工作副本、备份与导出文件视为私密资料。在官方 GitHub 仓库的 **Security** 页面检查是否有私密报告入口。如果没有，只在公开议题中询问维护者如何私下联系，不披露具体问题。

私下报告请注明版本、系统、功能、已授权的操作、预期与实际结果。请使用临时工程和虚构数据复现。不要上传真实工程、账号文件、密钥、会话日志、数据库、交接材料或包含个人信息的截图。

如怀疑资料已外泄，请停止相关协作、暂停保护并从托盘退出，单独检查已打开的原生终端。停止分享材料，向签发方撤销或轮换可能泄露的凭据，检查导出、工作副本、剪贴板历史、云端记录和备份。过滤规则更新不会追溯清除旧副本。请妥善保管排查证据，报告前先脱敏。

[隐私与数据控制](docs/privacy.md) · [安全边界](docs/threat-model.md) · [验收范围](docs/acceptance.md)
