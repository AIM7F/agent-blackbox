# Windows build and release review · Windows 构建与发布审核

## Build from a clean checkout

Use 64-bit Windows, Git, Node.js 24.19.0 and CPython 3.13.15. Run these commands from the repository root. Build tools download the locked npm dependencies, Electron binaries, NSIS tools and the official embedded Python archive. The packaged application includes its private Python runtime. [Node.js distribution](https://nodejs.org/en/blog/release/v24.19.0) · [Python distribution](https://www.python.org/downloads/release/python-31315/) · [Runtime verification](../scripts/runtime.py)

```powershell
python acceptance/check_release.py
python -m unittest discover -s tests -t .
python acceptance/run.py
npm ci --no-audit --no-fund
npm run typecheck
npm run test:ui
node --test acceptance/bridge.test.cjs
npm run ui
npm run test:desktop
npm run build
python acceptance/check_package.py
npm run portable
python acceptance/check_package.py --portable --static-only
python acceptance/run.py --packaged-python release/win-unpacked/resources/runtime/python.exe
```

The installer is `release/Agent-Blackbox-<version>-x64-Setup.exe`. An extracted source archive also supports `npm ci --no-audit --no-fund` and `npm run build`. The history scan requires a full Git clone. Review all third-party notices, the resulting installer and [acceptance evidence](acceptance.md) before distribution. Test binaries are unsigned unless separately signed by a release maintainer.

[Package verification](../acceptance/check_package.py) runs after building in a clean checkout or from the verified source ZIP. It compares unpacked Python sources to the Git index or the source manifest with CRLF normalization, checks the embedded interpreter against the pinned original ZIP, checks [ASAR](https://github.com/electron/asar#format) entries against the desktop sources and renderer build, and checks Electron code, notices, PE versions and size limits. If the original archive is in another temporary directory, use `--runtime-archive <path-to-python-3.13.15-embed-amd64.zip>`. Only after those checks pass does the verifier start the isolated CLI, request its empty state and confirm clean shutdown in a disposable library. It never launches the installer or an agent. The installer hash and version do not prove that its compressed payload matches the unpacked staging directory. Independently check the installed files in a disposable Windows VM before publishing.

### Source ZIP

In fresh installs Electron may not yet have unpacked its reference executable. The build invokes the locked `install-electron` tool before packaging, so comparing executable code and the bundled licenses does not depend on launching an earlier desktop session. Cached dependencies can avoid downloading these files again. A build with cached inputs does not prove a clean machine can build without an internet connection.

To create a reviewed archive, run `python -B scripts/source.py` in a complete Git checkout without tracked changes. The [exporter](../scripts/source.py) runs the release scanner, records the commit and each tracked file's SHA-256, and refuses to overwrite an existing archive. It does not include the Git database, untracked files, dependencies or a working library. Compare the ZIP digest with the trusted release checksums **before** extracting it. A self-contained manifest detects edits but cannot authenticate a third-party archive.

To rebuild without a checkout, extract the archive into a fresh local directory outside other repositories. Keep the manifest in place, change to its directory and run the same dependency installation, build and packaging commands above. Omit the Git history review and source export commands in that copy. A generic hosting-provider ZIP may lack the manifest. Use a full checkout or this project's reviewed source ZIP for portable builds.

### Portable ZIP

[Portable packaging](../scripts/portable.py) produces `release/Agent-Blackbox-<version>-x64-Portable.zip` from the verified staging tree. It accepts a Git checkout with indexed source files or an extracted project source archive carrying the original `SOURCE-MANIFEST.json`. It adds a bilingual readme and a fixed marker at `Agent Blackbox/App/resources/portable.mode`. The final comparison checks every ZIP member against the reviewed file set. No working installation or `UserData` folder is copied. Use `npm run portable -- --runtime-archive <path>` if the verified Python ZIP is elsewhere. The `--static-only` switch skips service startup and does not count as a smoke test.

For a portable release review, extract the whole archive to a new writable location on a private local NTFS drive in a disposable Windows VM. Confirm the app uses `UserData` beside `App`, retains a sample project after a clean restart under the same Windows account and leaves the installed edition's library and login settings alone. Check that another Windows user or an unsafe destination gets a clear warning. Never publish a ZIP of that used folder. Windows and separately installed coding agents can still use the system drive. Keep free space on both the library and project drives. See [storage limits](vault.md#low-disk-space).

### Continuous integration

**[Source publication status](workflows/README.md)** · The definitions are examples. GitHub Actions has not run these jobs for this source publication.

When enabled, [Windows verification](workflows/ci.yml.example) runs on pull requests and pushes to `main`. It checks a complete Git history, verifies agreement among package, lockfile and service versions, runs unit and process-level tests, exercises the UI in Electron, builds Windows x64 and tests the embedded service. These checks use controlled local fixtures. They cannot establish authentication, live multi-agent task completion, actual reboot behavior or macOS/Linux support.

The job requests read access to repository contents. Checkout credentials are discarded, automatic npm caching is disabled and no provider credentials or code-signing secrets are supplied. Do not run CI on a personal machine with active coding-agent accounts. Keep the workflow on disposable GitHub-hosted runners. The pinned official action revisions can be reviewed at [checkout](https://github.com/actions/checkout/tree/3d3c42e5aac5ba805825da76410c181273ba90b1), [setup-python](https://github.com/actions/setup-python/tree/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0), [setup-node](https://github.com/actions/setup-node/tree/8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce) and [upload-artifact](https://github.com/actions/upload-artifact/tree/cf430e030ddbb5b0abf93d22962f4752f3646cd9).

### Prepare a release candidate

1. Obtain the owner's approval for the repository name, license, public scope and exact source revision before any public push or tag. Inspect the complete proposed Git history and index for private files.
2. On an approved repository with the workflows enabled, use an existing version tag such as `v0.1.4`. The manual [release workflow](workflows/release.yml.example) requires that tag as both the run ref and the confirmation input. A branch, mismatched version or wrong commit fails validation. From a trusted GitHub CLI session, an equivalent dispatch is `gh workflow run release.yml --ref v0.1.4 -f confirm_tag=v0.1.4`.
3. Only a **private repository** can upload a seven-day review artifact. The package includes the installer, portable ZIP, tracked-source ZIP, source and embedded-service acceptance reports, `BUILD.json` and `SHA256SUMS`. If enabled on a public repository, the workflow checks the build without uploading these binaries.
4. Match the commit in `BUILD.json` against the approved tag. Verify each SHA-256 after extraction and repeat installation, launch, recovery and uninstallation checks in a disposable Windows VM. Review any unverified acceptance items separately.

The workflows have no Git push, release creation, package publication, signing or provider-login step. Artifact hashes identify one build. Changes to runners, external tools and embedded timestamps may change installer bytes across rebuilds. Public distribution is a separate owner-approved action. [GitHub workflow security](https://docs.github.com/en/actions/reference/security/secure-use)

### Keeping test storage bounded

Build only in a fresh, private checkout with its own temporary directory in a disposable guest. Keep `out` and `release` absent before the first build. Vite empties its UI output, the runtime tool can replace its named cache entry and packaging may replace an earlier same-version build. Keep personal files, junctions and portable profiles out of these paths. [Installer lab exit codes](vm-acceptance.md) distinguish an unconfirmed cleanup from a failed trial.

An extracted desktop build contains the Electron runtime, even when the project used for testing has one file. Extracting it again for every case can fill a drive. Maintain a single verified copy of each input needed by the current test. Use read-only inputs and a disposable guest for installation, UI and rebuild work. Worktrees and full installer archives belong outside user projects and the history library.

Keep the final artifacts, source commit, digests, timing records and independent verification reports. Keep original test witnesses private. For a temporary duplicate, wait until its own guest has stopped and compare it to the retained original before releasing it. Treat unexplained files and used portable directories as private data. Never infer that a directory is disposable from its name. Run one guest at a time and check space before starting the next one.

The [storage experiment](../acceptance/storage_growth.py) uses one private synthetic text fixture. It queries content counts and byte lengths, verifies every version after reopening and removes its own temporary fixture. It excludes agent working copies, exported rescue folders, installers and build caches.

### Local delivery without a remote

Start with the clean, complete `main` checkout used to produce the installer and portable ZIP. [The delivery command](../scripts/deliver.py) assembles an unsigned review folder under `release/Agent-Blackbox-<version>`. It never publishes a release, creates a tag or copies your live application folder. The optional guest receipt must be the raw report from a successful offline installation, uninstall and reinstall with full payload verification.

~~~powershell
python -I -B scripts/deliver.py --guest-receipt <run>/report.json --require-guest-units --unit-zip <run>/input/unit.zip
python -I -B acceptance/verify_delivery.py release/Agent-Blackbox-0.1.4 --commit <trusted-commit> --sums-sha256 <trusted-sha256sums-digest> --require-guest-units --package-report docs/acceptance-results/windows-move-package.json --guest-receipt <run>/report.json --unit-zip <run>/input/unit.zip
~~~

Use the original private receipt and unit archive from the same sandbox run. Keep the archive out of public releases. It contains local test tools. Strict paired validation also checks the two independent runs with [verify_move_pair.py](../acceptance/verify_move_pair.py).

The first command reruns package, notice, secret and source checks. It exports the source ZIP and the reachable main-branch history. It also fetches the local bundle into a new empty bare repository, runs Git's full object and reference checks and compares its tip and revision count. An explicit guest receipt requires a complete Git-enabled unit suite with no skipped cases. A build without `--guest-receipt` records that package installation was not verified by this command. An existing delivery directory is never replaced.

Keep the delivery private. The history bundle contains commit authors, email addresses, messages and older file contents, including files subsequently removed. Review all of these before any publication. A source scan alone cannot clear the history for public sharing. For local installation use the installer or the portable ZIP, and keep the bundle separately.

To check a second build, unpack the **delivered** source ZIP into a fresh directory. Follow the source build steps there and preserve the original `SOURCE-MANIFEST.json`. Save a UTF-8 report for each build using `acceptance/check_package.py --portable` without `--static-only`. Run the [offline comparison](../acceptance/verify_rebuild.py) from the trusted checkout.

~~~powershell
python -I -B acceptance/verify_rebuild.py --package-report original.json --rebuilt rebuilt.json --delivery release/Agent-Blackbox-0.1.4 --rebuilt-manifest <extracted-SOURCE-MANIFEST.json>
~~~

It compares the delivered ZIP with the manifest from the second build and verifies every file in the portable application against both reports. The installer digests are shown separately. The manifests and reports are local evidence and cannot authenticate a publisher. A package identity check still needs the independently retained commit and checksum digest above.

For a copy of the introduction that works offline without the rest of the checkout, use `python -I -B scripts/handbook.py --output Quick-start.html`. The script checks the three public PNG digests, embeds them, and refuses to overwrite an existing file.

## 中文说明

**测试目录与工程记录库分开管理。** 多轮桌面验收会反复解压整个运行环境。每轮只在临时虚拟机里展开应用，尽量共用已校验的只读输入，一次只运行一台。保留正式包、源码、校验值与验收凭据。测试专用副本须等对应虚拟机完全关闭后，与保留原件逐一核对再释放。遇到来源不明的目录或已经使用过的便携版，保留原件。不能按文件夹名称批量清理。日常记录的去重范围和占用见[性能说明](performance.md)。

**交付目录仅供本地审阅。** 历史包包含提交者信息、邮箱、提交说明和旧文件内容，可能包括后来删除过的文件。源码扫描无法代替全历史检查。请单独保管历史包，勿直接转发整个交付目录。公开前需单独核对这些内容并确认范围。

构建请用一次性虚拟机、新检出的代码和专用临时目录。首次构建前应没有 `out` 和 `release`。Vite 会清空界面输出，运行时工具可能更新同名缓存，打包工具可能替换同版本旧包。不要在这些位置存放私人文件、目录联接或用过的便携版。连续安装验收遇到任何非零退出码都要停下核对。[查看控制器说明](vm-acceptance.md)

本地交付可使用上述 `scripts/deliver.py`。它核对程序与许可证、导出已提交的源码，在全新的本地空仓库中导入 Git 历史包，复查对象、版本和提交数。上面的严格模式需要同一次隔离验收留下的原始报告和单元测试 ZIP。测试 ZIP 包含本地工具，不能随交付包分发。提供 `--guest-receipt` 时，须同时通过禁网安装、重装和带 Git 的完整单元测试，且没有跳过项。核验最终源码重建时，请使用交付目录内的 ZIP，在空目录构建。保留解压时的源码清单，用 `verify_rebuild.py` 核对两份带服务启动检查的包报告和便携版完整内容，另看安装器摘要有无差异。校验表不提供发行人身份证明。没有任何上传和公开操作。

在干净的 Windows x64 工程目录中使用 Git、Node.js 24.19.0 和 Python 3.13.15，依次执行上面的构建命令。只需要从源码压缩包生成安装程序时，运行 `npm ci --no-audit --no-fund` 和 `npm run build` 即可。检查完整历史需要包含 `.git` 的完整仓库。构建阶段会下载依赖和工具，安装版内置独立的 Python 运行时。

打包后，`acceptance/check_package.py` 会比对 Git 索引或发行源码清单中的源码、原版 Python 压缩包、界面资源、第三方声明和 Windows 程序版本。若构建时使用了其他临时目录，可通过 `--runtime-archive` 指定原始 Python ZIP 文件。静态检查全部通过后，校验程序才会用临时资料库启动内置后端，检查空白状态、正常退出及数据库完整性。它不会安装软件或启动编程代理。安装程序的版本与摘要无法证明安装后的文件与构建目录相同，发布前仍须在隔离的 Windows 虚拟机中实际安装并核对。

生成独立源码包时，在完整且无待提交修改的 Git 工作区运行 `python -B scripts/source.py`。先对照可信校验表检查源码 ZIP，再解压至其他仓库之外的新目录。保留 `SOURCE-MANIFEST.json` 即可在无 Git 工作区的环境下构建和核验安装版及免安装版。自带清单只用于检测内容变动，不能证明来源可信。执行 `npm run portable` 后，构建目录中会生成 `Agent-Blackbox-<版本>-x64-Portable.zip`。打包脚本只选择已核对的程序文件，另加双语说明和固定标记，逐个核验压缩包内的文件。指定 `--static-only` 会跳过后端启动，不能据此认定实际启动成功。

请在隔离的 Windows 虚拟机中把整个 ZIP 解压到本机 NTFS 磁盘上私有、可写的新文件夹，确认资料库位于与 `App` 同级的 `UserData` 中，使用原 Windows 账号重开程序后工程记录仍在，安装版资料库和登录启动设置保持不变。使用其他账号或测试无法安全写入的目录时，应看到明确提示。用过的免安装文件夹可能含有私人记录，禁止直接打包发布。Windows 和外部代理仍可能占用系统盘。详见[磁盘空间说明](vault.zh-CN.md#磁盘空间不足时)。

提交到 `main` 或创建拉取请求后，Windows 校验流程会扫描完整历史、核对版本、执行源代码与进程测试、检查桌面交互、生成安装程序并测试内置服务。CI 使用受控测试工程。真实账号登录、多代理执行、实际系统重启和其他桌面系统需要单独验收。

首次公开推送或创建公开标签之前，需要项目所有者确认仓库名、许可证、公开范围和准确的源代码版本。公开源码随附[尚未启用的工作流模板](workflows/README.md)。启用后准备候选版本时，手动选择已有版本标签，并输入完全一致的标签作为确认。只有私有仓库可以上传并保留七天的审核产物，包括安装程序、免安装 ZIP、源码 ZIP、两份验收报告、构建信息和 SHA-256 校验表。公开仓库仅验证构建，不上传这些二进制文件。

审核时先确认提交标识与目标标签一致，核对各文件摘要，再用独立 Windows 测试账号验证安装、启动、恢复及卸载。工作流只申请仓库内容读取权限，发布需要所有者另行确认。各次编译所用工具、系统镜像和时间戳可能不同，摘要仅用于核验当次构建。
