# Linux 与 macOS 离线工程预览 / Offline project preview

[实测记录 / Acceptance results](acceptance-results.md) · [CI 模板 / CI template](workflows/ci.yml.example)

先用临时工程试用。预览范围包括本地快照、历史比较、选择性恢复、恢复前备份和交接摘要导出。恢复时先查看影响范围，再确认选中的文件。**非 Windows 平台不能启动模型协作。** 包内含 Python，离线工程操作无需模型账号。

Try a disposable project first. The preview covers local snapshots, history comparisons, selective restore, pre-restore backups and handoff summary export. Review the changes before confirming which files to restore. **Model collaboration cannot be started outside Windows.** The package includes Python. Offline project work requires no model account.

- **Linux** 需可用的图形会话、兼容 Electron 的系统图形库及可正常工作的沙箱。Requires a graphical session, compatible system libraries for Electron and a working sandbox.
- **macOS** [Apple 芯片与 Intel 本地试用包](mac-preview.md)分别交叉构建，尚未在 Mac 上验证启动。Cross-built previews have no Developer ID signature or notarization. Native builds and tests are described below.

若系统阻止启动，请停止并保留安全设置。If launch is blocked, stop and keep the sandbox, Gatekeeper and other system protections enabled.

## 0.1.4 Linux x64 实测条件 / Scope of the Linux x64 trial

[构建清单](acceptance-results/linux-move-package.json) · [许可文件清单](acceptance-results/linux-move-notices.json) · [来宾记录](acceptance-results/linux-move-guest.json)

一次性来宾使用 Debian 12 的部分系统库、Linux 6.1 内核、单核 QEMU 软件模拟及 Xvfb。未接入网络。以普通 UID 打开应用，观察到可见窗口、后台服务和非空的记录库。服务测试单独完成 31 次本地接口调用，另有 10 项文件写入测试。没有实测完整的 Linux 发行版安装和真人操作。

**保留失败记录。** 冷启动时预取消测试未在 5 秒内完成。首次增加模拟器等待时间后，取消场景仍在控制器启动时失败，退出码 1，缺少足够证据定位具体异常。复测先在来宾内存中预热 Python 标准库。默认时限复测未通过。本次普通启动场景等待心跳信号超过 8 秒，记录到主工作进程的心跳，未及时记录到两级子进程的心跳。该场景仍未按默认时限通过。另以 8 倍测试时限、较低取消轮询频率复测六种合成情景，结果见来宾记录。这些变更只涉及测试，未放宽应用运行限制。

The x64 preview was observed in a networkless QEMU guest with Debian 12 libraries and a virtual display. The earlier cold-start pre-cancellation timeout and the later controller exit are retained. After warming the Python standard library in the disposable guest, the default timing run returned **FAIL**. The normal case exceeded its eight-second heartbeat window. Only the leader had reported a heartbeat. The two descendant signals were missing. This case remains unverified at default timing. The separate emulation profile extends fixture timeouts eightfold and polls the test cancellation flag less often. It does not change the shipped supervisor. None of these trials authorizes model launches on Linux.

~~~sh
python3 -I -S -B acceptance/posix_lifetime.py
python3 -I -S -B acceptance/posix_lifetime.py --emulated
~~~

## 从源码构建 / Build from source

在全新可信源码根目录中使用 CPython 3.13.15、Node.js 24.19.0 和随附的 npm。CI 目标为 Ubuntu 24.04 x64 和 macOS 15 arm64。Mac 必须在对应架构的 Mac 上构建。首次构建可能需要联网下载依赖。

Start in a clean, trusted source tree with CPython 3.13.15, Node.js 24.19.0 and its bundled npm. CI targets Ubuntu 24.04 x64 and macOS 15 arm64. Build on a Mac of the target architecture for macOS. Dependency downloads may require network access at build time.

```sh
npm ci --ignore-scripts --no-audit --no-fund
npm run typecheck
npm run ui
python -I -B scripts/posix_bundle.py --target "$(node -p process.platform)" --arch "$(node -p process.arch)" --fetch
```

`--target` 取 `linux` 或 `darwin`，`--arch` 取 `x64` 或 `arm64`。可用 `--cache` 指定本地缓存，默认 `.cache/native`。已备齐脚本校验的输入时可省略 `--fetch`。构建不会覆盖已有包。

`--target` accepts `linux` or `darwin`. `--arch` accepts `x64` or `arm64`. Use `--cache` to change the local cache from `.cache/native`. Omit `--fetch` if all pinned inputs are present. Existing packages are preserved.

## 核对 Linux 包中的许可文件 / Check the final Linux notices

保留相同的依赖和构建缓存。下例使用 x64 包。控制器只读取指定包和本机构建材料。它核对组件版本清单、许可文本、两个程序的 ELF 架构，以及两份 Python 许可与固定上游归档是否一致。另用缺失或被替换的样本验证拒绝行为。检查通过仍需另行评估二进制分发义务。

Keep the same locked dependencies and inputs. This x64 example reads the final package without extracting it. The check compares the version manifest and license texts, verifies the ELF architecture of both executables and checks both Python licenses against the pinned runtime. It also rejects missing, edited and jointly replaced samples in memory. Review redistribution terms separately.

~~~sh
python -I -S -B acceptance/check_linux_notices.py --archive release/Agent-Blackbox-0.1.4-linux-x64.tar.gz --arch x64
~~~

## 检查内置服务 / Check the bundled service

将刚构建的 `release/` 中的 Linux `.tar.gz` 或 macOS `.zip` 解压至新的本地目录。将 `resources` 设为下表所示目录的完整路径。

Extract your newly built archive from `release/` into a fresh local directory. Set `resources` to the absolute path of the indicated folder.

| 包 / Archive | 解压后的目录 / Folder inside archive |
| --- | --- |
| Linux `.tar.gz` | `Agent Blackbox/resources` |
| macOS `.zip` | `Agent Blackbox.app/Contents/Resources` |

```sh
python -I -S -B acceptance/native_smoke.py --resources "${resources:?}"
```

此检查使用临时工程验证服务重开和文件恢复。构建或服务检查成功不代表桌面、安装或其他架构已通过验收。

This check exercises service restart and file recovery in a temporary project. A successful build or service check does not verify the GUI, installation or other architectures.
