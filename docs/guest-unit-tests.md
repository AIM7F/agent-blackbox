# Offline Windows Sandbox unit tests · 离线沙盒单元测试

## Controller and guest

Use an authorized disposable [Windows Sandbox](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file) with networking and clipboard disabled. Map only a fresh read-only input directory and an empty, separate result directory. Keep user profiles, the checkout, agent CLIs, Git, secrets and personal projects outside the guest. Never run the guest script on the host.

The controller imports `stage_inputs` from `acceptance/guest_tests.py`, adds its two returned SHA-256 entries to `build.json` and supplies the installed runtime digest under `runtime`. Stage reviewed changes first. The helper reads an explicit set of Git index blobs. It rejects missing files, unexpected test modules and symlinks. Copy the verified `guest_tests.py` and `unit.zip` to `C:\BlackboxExercise` inside the guest. The controller provides a fresh 32-character lowercase hexadecimal `ABX_GUEST_NONCE` matching the bytes of `C:\ABXInput\nonce.txt`.

Only the guest controller runs this command with the verified installed interpreter. Allow 270 seconds.

```powershell
& $runtime -I -B -u C:\BlackboxExercise\guest_tests.py --runtime $runtime --report C:\ABXResult\unit.json
```

The guest must report a Microsoft virtual machine with no active adapter or default route before and after the suite. The default account is `WDAGUtilityAccount`. Headless LocalSystem additionally requires session 0, the sandbox account directory and the explicit guest flag `ABX_WSB_SESSION0=1`. This identity cannot demonstrate interactive desktop behavior.

The runner verifies the pinned CPython 3.13.15 files and compares every installed backend source against its indexed digest with normalized line endings. The [embedded runtime’s path file](https://docs.python.org/3.13/using/windows.html#finding-modules) stays intact. A disposable copy omits that file so nested [Python commands](https://docs.python.org/3.13/using/cmdline.html#interface-options) can import their synthetic workspace. The isolated worker uses fresh home and temporary directories. No downloads or provider logins are involved.

Check the receipt nonce and archive hashes. `PASS` requires complete discovery and no skips. `PASS_WITH_SKIPS` permits only the Git-specific test when Git is absent. `FAIL` or `INCOMPLETE`, missing receipts or mismatched hashes leave verification open. Reports contain counts, identifiers and source locations without exception text or console logs. Discard the guest after collecting the report. This suite does not establish real-provider, restart or end-user desktop coverage.

## Ordinary Windows account

Use the separate [non-elevated runner](../acceptance/ordinary_user.py) for the seven portable policy and storage cases plus the isolated staged and unstaged Git test. The sandbox receipts keep their original failures and skips. This second run checks an interactive Windows process with medium integrity, no effective administrator membership, private test folders and an explicitly reviewed Git executable. It does not change the account or access personal repositories. It cannot establish host network isolation or test the GUI.

Run with the tested CPython 3.13 on a local NTFS D drive in a clean test environment. The parent of the new work directory must exist. The Git entry point must be a regular, single-link file. A normal Git for Windows installation may have hard-linked launchers in `cmd`, so check the trusted `bin` launcher separately. Use a reviewed digest for the 12 names in `SOURCES` in the runner. For each name compute SHA-256 with CRLF bytes normalized to LF, then SHA-256 of the sorted UTF-8 lines `name SHA256\n`. Compare the result with a trusted source inventory before executing.

~~~powershell
python -I -S -B acceptance/ordinary_user.py --work 'D:\BlackboxQA\abx-ordinary-001' --git 'C:\Program Files\Git\bin\git.exe' --source-sha256 '<reviewed-source-digest>'
~~~

Only a full eight-case pass with fixture cleanup and both Git statuses observed qualifies. No personal identifiers, command output or paths appear in the resulting `report.json`.

## 中文说明

仅在获准使用的全新 Windows 沙盒中运行。关闭沙盒网络和剪贴板，仅映射只读输入目录和独立的空结果目录。宿主机只调用 `stage_inputs` 准备清单中的 Git 暂存文件。运行前须暂存已审查的改动，并确保安装包内的后端源码与暂存内容一致。切勿在宿主机执行上述访客命令。

沙盒会检查虚拟机身份、一次性标识、离线状态和运行时摘要，再用临时 Python 副本及全新的用户目录执行测试。安装包原有的搜索路径配置保持不变。无界面的 SYSTEM 模式只在沙盒会话 0 并且显式启用时可用。它无法证明普通用户桌面的操作结果。

核对 `unit.json` 的标识摘要、压缩包摘要和用例计数。`PASS_WITH_SKIPS` 只允许缺少 Git 时跳过对应的一项测试。结果缺失、摘要不符、运行中断和失败都不能视为通过。保留报告后销毁沙盒。真实代理协作、系统重启和桌面交互须另行验收。
