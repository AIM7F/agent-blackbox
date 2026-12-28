# Agent Blackbox 0.1.4 · Mac 本地试用

**目前只能确认两份包已构建，并且包内界面和记录服务通过了 Windows 上的离线练习。两种架构都还没有在 macOS 启动。** 本页记录 2026-12-28 的本地交付。尚未公开发布。

## 给试用者

在苹果菜单的「关于本机」中查看芯片或处理器。目标系统为 macOS 13 或以上。每次只用一个 ZIP。

| 关于本机显示 | 对应文件 | 压缩大小 |
| --- | --- | --- |
| Apple M 系列 | `Agent-Blackbox-0.1.4-macOS-Apple-Silicon.zip` | 133.3 MiB |
| Intel | `Agent-Blackbox-0.1.4-macOS-Intel.zip` | 139.4 MiB |

在 Mac 上解压原包，打开 `01-先看这里-使用说明书.html`。把应用拖到「应用程序」。若系统拦截，请停止并保留安全设置。两份预览只有临时签名，均未获得 Developer ID 签名或 Apple 公证。[Apple 的安全说明](https://support.apple.com/zh-cn/102445)介绍了系统的检查方式。

先用临时文件夹练习。保存两份小文件，移走一份并改写另一份。在时间线选旧版本，勾选要找回的文件，检查变更范围后确认。核对另一份文件是否保留了新内容。重要工程仍应单独备份。

- 可试用工程快照、文件历史、比较、选择性恢复、恢复前备份及文字和 JSON 交接材料。无需额外模型账号。
- 本预览关闭自动启动代理、原生会话续接、多代理调度和自动合并。交接摘要只传递上下文。它不能替代工程文件、历史记录或账号权限。
- 退出可用 Command-Q。卸载前先核对并备份设置中显示的记录库。仅移走应用，不动工程或记录库。

## 验收范围

[两份交付包的测试记录和 SHA-256](acceptance-results/mac-cross-preview.json)绑定到相应的成品 ZIP。产品代码对应 `5d9ea80`。构建工具和验收记录在随后单独提交。

| 检查 | Apple 芯片 | Intel | 检查方法 |
| --- | --- | --- | --- |
| ZIP、链接、原生文件架构、入口与手册 | 通过 | 通过 | 读取归档、plist、Mach-O、ASAR、运行时和依赖声明 |
| 代码页及资源散列 | 64,212 页通过 | 65,868 页通过 | 每包检查 16 个 Mach-O 文件、9 份资源清单、847 条记录 |
| 本机记录服务 | 31 次调用通过 | 31 次调用通过 | 逐字节核对 32 个模块，用 Windows CPython 3.13.15 运行。每包检查四次快照、取消、选择性恢复、备份、交接和重开 |
| 说明书与交互 | 8 项通过 | 8 项通过 | Windows Electron 45.8.2，隐藏测试窗口，离线页面。读取每个包的界面和手册，使用真实服务。选择器、进程通信桥和预览策略由测试工具代替 |
| 签名工具复核 | 退出码 1 | 退出码 1 | 主程序的 `rcodesign verify` 均报 `CMS error: missing further values (at position 0)` |
| Apple 签名工具、Gatekeeper、Finder 启动、权限、菜单栏、休眠唤醒 | 未验证 | 未验证 | 需要对应的 macOS 环境 |

交互测试在 390 和 1280 像素宽度检查内嵌图片、跳转及横向溢出，再从选择工程开始操作。取消恢复没有发起写入。确认后只恢复 `Menu.txt`，`Hours.txt` 保留新值 10，历史包含恢复前备份。测试页面未出现意外请求或脚本异常。Windows 浏览器拒绝临时测试窗口，最终两次成功记录均来自项目锁定版本的 Electron。没有启动真实编程代理，也没有测试 Apple 处理器指令执行。

临时签名工具在隔离的 Linux 来宾中完成签名。两个主程序的 CMS 槽均为空，代码目录含临时签名标志。工具本身也对复核命令给出了可靠性警告。独立散列检查只能发现本次构建的内容不一致，无法认证发行者、替代 Apple 工具或证明系统会放行。发布前必须在目标系统处理验证问题。

## Reproduction for maintainers

The two ZIPs target macOS 13 or later. They are local offline previews with an ad hoc signature. There is no native Mac launch result, Developer ID or notarization. Respect Gatekeeper. The bundled English guide describes the same limits. See [native builds](native-preview.md) for the separate Mac build path.

Use a clean trusted checkout, a disposable workspace, Python 3.13, a Node version compatible with the lockfile, and locked npm dependencies. Run the stage from the repository root. The two stage commands use pinned Electron 45.8.2 and CPython 3.13.15 Darwin archives. A cached build can omit `--fetch`. The output paths must be new. Never distribute a stage ZIP.

```sh
npm ci
work=$(mktemp -d)
for arch in arm64 x64; do
  python3 -ISB scripts/mac_preview.py --arch "$arch" --fetch --cache "$work/cache" --stage "$work/$arch.stage.zip"
done
```

Sign on an isolated POSIX filesystem that preserves links and executable modes. The local signing run used the [rcodesign 0.29.0 Linux musl release](https://github.com/indygreg/apple-platform-rs/releases/tag/apple-codesign%2F0.29.0) with SHA-256 `dbe85cedd8ee4217b64e9a0e4c2aef92ab8bcaaa41f20bde99781ff02e600002` for the x86-64 tool archive. No certificate or service credentials are involved. For each architecture, use a fresh folder and the corresponding stage. This example uses Info-ZIP for link preservation. The trial used an isolated guest and a metadata-preserving ZIP writer, so archive hashes may differ.

```sh
arch=arm64
mkdir "$work/$arch"
(
  set -e
  cd "$work/$arch"
  unzip -q "$work/$arch.stage.zip"
  rcodesign sign 'Agent Blackbox.app'
  zip -q -r -X -y "$work/$arch.signed.zip" 'Agent Blackbox.app'
)
python3 -ISB scripts/finish_mac_preview.py --arch "$arch" --signed "$work/$arch.signed.zip" --out "$work/delivery"
rcodesign verify "$work/$arch/Agent Blackbox.app/Contents/MacOS/Agent Blackbox"
```

Record any verification failure separately. A successful packaging run does not grant release approval. For a trusted finished archive, set `archive` to its absolute path and `approved` to its independently reviewed SHA-256 value. The renderer test needs the local host Electron executable installed and a graphical session. Only use these execution checks on a trusted build.

```sh
python3 -ISB acceptance/check_mac_bundle.py --arch "$arch" --archive "$archive"
python3 -ISB acceptance/check_mac_seals.py --arch "$arch" --archive "$archive"
python3 -ISB acceptance/mac_service_host.py --archive "$archive" --scratch "$work"
python3 -ISB acceptance/mac_renderer_host.py --archive "$archive" --sha256 "$approved" --scratch "$work"
```

On a matching Mac, inspect the original downloaded archive in a fresh directory with `ditto -x -k`, then use `codesign --verify --deep --strict --verbose=2` and `spctl --assess --type execute -vv` on the app. Stop if blocked. Test the installed app and its packaged Python using [the native test procedure](native-preview.md) only once the package passes the applicable checks. Repeat the practice recovery under a standard account and verify background behavior, quit, reopen and crash recovery on each CPU family before claiming native compatibility.
