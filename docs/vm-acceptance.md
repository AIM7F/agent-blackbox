# Windows 虚拟机验收 / Windows guest acceptance

**这是验收规程。** 已执行项目和缺口见[独立验收记录](acceptance-results.md)。每一轮的各项检查必须以当轮证据为准。只在获得授权、可丢弃、带独立系统盘的 Windows 11 x64 虚拟机中执行。宿主机的网络、代理、防火墙、路由、DNS、虚拟交换机、启动项和应用安装都不在本规程的操作范围内。

Use a disposable Windows 11 x64 guest with its own system disk. This procedure records no results by itself. Keep the host network, proxy, firewall, routes, DNS, virtual switches, login settings and installed apps unchanged. If a suitable VM is unavailable, record the machine-level checks as unverified.

## 0.1.4 现版候选的两轮独立验收

**先核对版本。** 取自 `9853c83` 的候选源码和测试输入应与[本版打包记录](acceptance-results/windows-move-package.json)对应。使用已绑定本轮摘要的[配对核验器](../acceptance/verify_move_pair.py)，保留记录原始 UTF-8、LF 字节。安装包和便携包的 SHA-256 分别以 `750d1dfd`、`9179e3ef` 开头，须核对完整摘要。旧候选同样标为 0.1.4，[已替换的打包记录](acceptance-results/windows-move-superseded-package.json)和以前的失败记录均保留，不能混用。复核其他版本时使用各自的源码、工具和原始证据。

同一沙箱内两份便携版的演练保留了提交 `1087fe1` 中的单沙箱驱动 `acceptance/relocated_desktop.cjs`。另一次双沙箱演练使用本版驱动，分别运行发送端与接收端。两个驱动的适用范围不同，核对时使用各自的摘要。第二轮候选包及原始核验器可在本地 Git 提交 `e6d6cef` 复查。

**只读复核已有记录**时，替换为实际路径，仅执行下方最后一条命令。每轮的 `report.json` 必须配上**该轮原始** `input/unit.zip`，按时间先后提交两组。不要重新压缩或跨轮复制。公开摘要缺少核对所需的原始输入。

**重新取证**只在已获准的 Windows Sandbox 测试环境中进行。实验机上的[控制器](../acceptance/windows_sandbox.py)负责准备输入和收取记录，安装、单测、中断、卸载和重装全部发生在新沙箱内。仅禁用本轮沙箱网络，保持宿主机网络、代理、账户和安全策略不变。单测需要干净的对应版本 Git 索引、[固定的离线 Git 测试工具](guest-unit-tests.md)和 `release` 下的原始安装包、便携 ZIP 与 `win-unpacked`。没有这些输入时保留未验证状态。

每次只开一个沙箱，为它申请 4096 MB 内存。系统盘可用空间不足 4 GiB 时控制器拒绝启动，达到阈值也不能保证空间足够。每轮工作目录中仅两份包就约占 287 MiB，还需为测试归档、输出和沙箱临时磁盘留余量。使用私有本地磁盘上两个尚不存在的目录，第一轮成功并确认沙箱已销毁后再复查余量。空间紧张时暂停，保留历史和原始证据。

~~~powershell
python -I -B acceptance/windows_sandbox.py --offline-sandbox --session-zero --memory-mb 4096 --unit --unit-git --timeout 900 --work C:\ABX-Lab\move-A
if ($LASTEXITCODE -ne 0) { throw 'First run incomplete. Keep its original evidence.' }
# Confirm disposal and check free space again before continuing.
python -I -B acceptance/windows_sandbox.py --offline-sandbox --session-zero --memory-mb 4096 --unit --unit-git --timeout 900 --work C:\ABX-Lab\move-B
if ($LASTEXITCODE -ne 0) { throw 'Second run incomplete. Keep its original evidence.' }
python -I -B acceptance/verify_move_pair.py --package-report docs/acceptance-results/windows-move-package.json --run C:\ABX-Lab\move-A\report.json C:\ABX-Lab\move-A\input\unit.zip --run C:\ABX-Lab\move-B\report.json C:\ABX-Lab\move-B\input\unit.zip
~~~

每轮须完成 14 项核心检查、26 个 Windows 模块共 443 项测试且零跳过。两轮必须时段不重叠、标记及历史绑定各自独立、归档的 61 项内容一致，安装与重装文件均须匹配指定包。此项仅覆盖访客 LocalSystem 的 Session 0，普通用户窗口、整机重启、真实代理和 POSIX 测试另行验收。原始报告、一次性标记、输入输出目录和含 Git 二进制的 ZIP 只在本地受控保存。公开材料限人工检查过的脱敏摘要。

## Publication drill

**恢复中断演练仅在隔离的 Windows 测试系统内进行。** 以下命令使用临时合成工程。测试驱动只终止自己启动、已通过一次性握手的测试进程。不要指向日常工作目录。使用 Python 3.13 及全新的证据目录。原始失败见[第六轮](acceptance-results/windows-move-superseded-stress.json)，补充诊断在[复现记录](acceptance-results/windows-move-withdrawn-reproduction.json)中。

Inside the offline disposable guest, start at the root of the reviewed source checkout. The conflict suite needs the historical service in a new sibling folder called `legacy`. Use a checkout with the project history, or clone the supplied Git bundle first. The other suites do not require that fixture. The testing credentials and original project are synthetic. `--guest` signals intent, it does not create a VM.

~~~powershell
$before = '9a98120612e7e979b3671090b84dac46aefb4f8e'
$legacy = Join-Path (Split-Path -Parent (Get-Location).Path) 'legacy'
if (Test-Path -LiteralPath $legacy) { throw 'Choose a fresh guest directory' }
$lab = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString('N')))
$zip = Join-Path $lab.FullName 'previous.zip'
git archive --format=zip --output=$zip $before blackbox acceptance/test_crash_publication.py
if ($LASTEXITCODE) { throw 'Historical tree unavailable' }
Expand-Archive -LiteralPath $zip -DestinationPath $legacy
foreach ($suite in 'crash_publication','crash_undo','publication_retirement','nt_staging','cleanup_accounting','retirement_rules') {
    python -I -S -B "acceptance/test_$suite.py" --guest
    if ($LASTEXITCODE) { throw "Failed $suite" }
}
python -I -S -B acceptance/test_publication_conflicts.py --guest --legacy
if ($LASTEXITCODE) { throw 'Conflict or legacy check failed' }
python -B -m unittest -v tests.test_vault_stress
if ($LASTEXITCODE) { throw 'Unchanged post-restore capture failed' }
$priorRounds = $env:BLACKBOX_TEST_VAULT_ROUNDS
try {
    $env:BLACKBOX_TEST_VAULT_ROUNDS = '180'
    python -B -m unittest -v tests.test_vault_stress
    if ($LASTEXITCODE) { throw 'Extended version comparison failed' }
} finally {
    $env:BLACKBOX_TEST_VAULT_ROUNDS = $priorRounds
}
python -B acceptance/run.py --scratch $lab.FullName --stress-cycles 100 --report (Join-Path $lab.FullName 'source.json')
if ($LASTEXITCODE) { throw 'Source interruption failed' }
~~~

For the packaged drill, set `$runtime` to the verified portable folder's `App\resources\runtime\python.exe` in the same guest. Use a new report path.

~~~powershell
python -B acceptance/run.py --packaged-python $runtime --scratch $lab.FullName --stress-cycles 60 --report (Join-Path $lab.FullName 'packaged.json')
if ($LASTEXITCODE) { throw 'Packaged interruption failed' }
~~~

核对[定点测试](acceptance-results/windows-move-publications.json)的 8 个首次中断点、10 个回滚再中断点、8 个暂存与提交边界、17 个冲突及旧版场景、40 个 Windows 属性与写入能力场景，以及 4 个队列记账与清理场景。部分检查注入文件系统错误或合成队列事件。另核对[源码](acceptance-results/windows-move-interruption-source.json)和[随包解释器](acceptance-results/windows-move-packaged-crashes.json)的实际轮次、服务摘要和目录完整性。不得把未运行、只跑到部分断点、清理失败或他人文件被覆盖记为通过。

另核对[442/443 的失败记录](acceptance-results/windows-move-extra-capture.json)和[复测](acceptance-results/windows-move-poll-recheck.json)。恢复到不含某文件的旧版本后，重开并连续调用两次未强制的保存。若没有其他改动，应两次都没有新快照。分别检查根目录、带无关同前缀文件的目录和子目录。保留原始随机历史测试的默认轮数，再单独测 180 轮。另有 4 项已提交后的清理规则检查，单独计数。

Each randomized request must reopen to exactly one complete version, including the absence of unexpected siblings. The seed controls requested delays, while OS scheduling determines the actual boundaries. Verify pending journals, safety backups and ownership independently with the targeted checks. These tests do not establish behavior under physical power loss, a hostile writer or unsupported file systems.

## 独立的权限与队列诊断

已安装 Windows Sandbox 且已准备本项目发行文件的测试机，可以使用下列两次独立运行。每次指定从未使用过的工作目录。控制器只向新建的禁网访客提供程序和验收脚本。这两项都不需要真实 AI 账号。

```powershell
python -I -B acceptance/windows_sandbox.py --offline-sandbox --session-zero --memory-mb 4096 --drill acl --work C:\ABX-Lab\acl-01
python -I -B acceptance/windows_sandbox.py --offline-sandbox --session-zero --memory-mb 4096 --drill queue --work C:\ABX-Lab\queue-01
```

先核对每轮的 `report.json`，要求访客已关闭、安装与核心服务通过、演练自身为 PASS。权限诊断分开记录 PowerShell 启动、当前身份、目录和文件权限等时间。12 秒期限保持原值。队列诊断只运行合成工作进程。主控脚本在演练前后读取网卡和路由，队列程序在访客中通过 [GetAdaptersAddresses](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getadaptersaddresses) 和 [GetIpForwardTable2](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/nf-netioapi-getipforwardtable2) 交叉检查。任何无法核实的步骤都不能计为通过。

0.1.2 的两轮完整单元验收可以单独用 [verify_guest_repeats.py](../acceptance/verify_guest_repeats.py) 复核。需保留两份独立控制器原始记录及相应的 `input/unit.zip`。每次都要通过 349 项且零跳过。程序核对安装包、Git 测试工具和 52 个清单条目的内容，无需解包或执行输入文件。已公开的摘要不含私有访客目录，也不能代替原始输入。上面两项补充演练不能抵消完整单测的失败。

## 1. 准备独立访客系统

1. 使用预先准备好的测试虚拟机或实验室镜像。确认控制台标题和虚拟硬件标识。只在其中创建本地测试用户，不导入宿主用户目录、浏览器数据、代理配置、编程代理凭据或真实工程。
2. 关闭这台测试虚拟机的共享剪贴板、拖放、共享文件夹、宿主磁盘映射和 USB 网络设备透传。使用普通虚拟机控制台。不要使用会在注销时重置磁盘的临时沙箱来验证跨重启持久性。
3. 在关机状态下取得干净的虚拟机检查点，记录其名称。若平台没有检查点功能，使用一次性克隆。参见 [Microsoft 的检查点说明](https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/checkpoints)。
4. 通过已批准的只读安装介质提供安装包、独立校验值和可选验收工具。保持所有网络适配器在虚拟机硬件层未连接。不要新增宿主交换机、创建桥接或更改宿主代理。

### Windows Sandbox 可选补充

Windows Sandbox 可单独检查一次性安装和离线操作。关闭后销毁的环境不能用于验证关机再启动后的持久化。仅限预先配置并获准使用的测试环境。保留主机现有虚拟化和网络设置。

- [Windows Sandbox CLI](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-cli) 的 `wsb.exe start --config` 接收 XML 字符串，`--raw` 指定 JSON 输出。命令行文档中的网络示例使用 `Disabled`，而 [WSB 配置项参考](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file) 列出 `Disable`。按配置项参考设置后，仍须在访客系统中实测离线状态。启动成功本身不能证明隔离生效。
- 另行在已建立桌面会话的沙箱中执行命令时，`wsb.exe exec` 使用 `--id` 指定目标实例，`--command` 或 `-c` 指定访客命令，`--run-as ExistingLogin` 使用当前访客账户。微软文档指出该调用只返回退出码，应用输出需要在访客系统内另存证据。不要为收集结果映射个人目录。

### 沙箱自动化的证据范围

[访客入口](../acceptance/guest.ps1) 只供一次性 Windows Sandbox 内部使用。输入和输出各使用一个专用空目录。输入目录只放本轮已审核的安装包、便携包、访客脚本、文件摘要和一次性标识，以只读方式提供给访客的 `C:\ABXInput`。如需收集证据，只有 `C:\ABXResult` 可写回专用的空结果目录。不要映射仓库、个人目录或其他宿主文件。所有操作都在访客系统盘的本地副本上进行。仅把输出目录里的 JSON 当作数据，绝不执行其中的文件。

[离线核心检查](../acceptance/guest_offline.py) 由访客入口使用产品自带的 Python 3.13 启动。它要求本轮标识已传入、解释器与指定运行时相同、结果文件尚不存在。测试在访客的临时目录保护两个合成工程，核对错误修改、预览、选择性恢复、恢复前备份及经确认的本地交接导入。随后只中断该脚本创建的服务子进程，重新打开原测试库，检查确认过的记录、备份和保存内容，再修改一次文件以验证后台自动记录恢复。结束时检查正常退出标志、数据库一致性和排除文件的随机标记。

执行记录必须区分两种身份。

- `wdag-interactive` 使用沙箱的 `WDAGUtilityAccount` 桌面登录会话。
- `system-session0` 仅用于无法打开沙箱桌面的隔离测试。访客入口检查虚拟机型号，核心检查通过 [IsWellKnownSid](https://learn.microsoft.com/en-us/windows/win32/api/securitybaseapi/nf-securitybaseapi-iswellknownsid) 核对当前进程的 [WinLocalSystemSid](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ne-winnt-well_known_sid_type)，并要求会话编号为零、存在沙箱用户目录、一次性标识和只读输入一致。即使所有检查通过，这一结果也无法证明普通用户权限安装、桌面交互、托盘可用性或真实新用户体验。切勿请求宿主机系统账户权限。

验收时同时核对 `result.json` 和 `offline.json` 的 `nonce_sha256`、访客身份、各项检查、退出码及起止网络状态。对已保存的汇总报告运行 `python -B acceptance/verify_guest.py '<guest-run>/report.json'` 只核对证据，不会启动虚拟机。缺少必要的离线环境证据时不能宣称已完成断网验收。没有代理登录、模型推理或真实账号交接。沙箱内结束一次子进程同样不能证明整机重启、突然掉电或自启动可靠。

### 自动化模式和复核命令

[控制器](../acceptance/windows_sandbox.py) 需要已启用 Windows Sandbox 的隔离测试机、可用的 `wsb.exe`、仓库中已核对的构建产物和一个尚不存在的本地工作目录。每次使用新的目录。只在获准的测试机使用控制器，不要直接执行访客入口。下例中的路径仅为可丢弃的实验目录。

```powershell
python -I -B acceptance/windows_sandbox.py --offline-sandbox --session-zero --work 'D:\BlackboxQA\headless-001'
python -I -B acceptance/verify_guest.py --headless 'D:\BlackboxQA\headless-001\report.json'
```

- `--session-zero` 指定访客系统账户，使用自定义安装目录，跳过全部交互窗口。安装后通过产品运行时写入至少两个文件版本和一项工程决定，然后确认没有运行中的界面进程。完成卸载、原资料库摘要比对和重装后，核对同一工程的最早版本、当前版本和决定原文。`--headless` 要求完整的生命周期记录、前后离线状态及两轮历史摘要。没有这些证据就不通过。
- 不带 `--session-zero` 的控制器尝试连接沙箱桌面，检查安装版和便携版窗口。默认复核命令仍要求这两组界面证据。无界面结果不能替代。若桌面前端异常，应停止这条路径并记录故障，不要反复重试或改动宿主系统。
- 如需额外的离线单元测试，在控制器上加 `--unit`，使用另一个新目录。输入增加了经过核对的访客单元测试脚本和从 Git 索引提取的指定文件归档，运行时会核对产品源码。桌面报告复核可加 `--require-units` 强制要求单元报告。无界面报告在请求单元测试时自动核对。检查 `unit.json` 的标识、账号、归档摘要、模块、通过数及跳过数。缺少 Git 时允许唯一指定的 Git 用例跳过，标记 `PASS_WITH_SKIPS`。控制器在这种情况下返回非零，独立读取器可接受准确标注的跳过记录。使用情况以 JSON 里的 `result` 和具体计数为准。
- 加上 `--unit-git` 需要同时选择 `--unit --session-zero`。此选项只接受本机已安装且校验值完全匹配的 Git for Windows 2.55.0.windows.5 x64。控制器从固定安装目录读取 git.exe 与四个依赖库，只暂存供本机离线沙箱使用的副本。其他版本请先独立复核文件来源、依赖、测试约束和摘要。不会安装或更新 Git。不可分发暂存目录及其 unit.zip。
- `--service-only` 仅用于复核既有的局部证据。服务阶段之后的独立单元阶段可以提供第二次离线观察。它不能替代整个流程的最终离线检查。该模式的最高结果为 `PARTIAL`，退出码非零，保留原来的整轮状态。

复核本地 Git 场景时使用新目录。这里的 `package.json` 指包检查器在独立临时目录中生成的报告，不能覆盖仓库根目录的同名文件。

```powershell
python -I -B acceptance/windows_sandbox.py --offline-sandbox --session-zero --unit --unit-git --work 'D:\BlackboxQA\git-001' --timeout 690
python -I -B acceptance/verify_guest.py --headless --require-git --package-report 'D:\BlackboxQA\package.json' 'D:\BlackboxQA\git-001\report.json'
```

未指定 `--unit` 时，新报告的 `unit_summary.result` 必须为 `NOT_REQUESTED`，各计数留空。已请求但缺少有效回执时为 `INCOMPLETE`。两者都不能计入单测通过数。复核 `--existing-login` 时，无论是否提供安装包报告，都要求 `READY` 回执与本轮访客标记匹配。

控制器只接受本次新客体返回的第一份有效就绪回执。命令行客户端退出码和内部安装状态分开保存。微软的 [Sandbox CLI 文档](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-cli#exec)说明，`ExistingLogin` 需要已经存在的活动用户会话。登录时运行的 [WDAGUtilityAccount](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file#logon-command) 也不能直接证明程序以普通用户权限运行。

新单测回执中的 `portable_diagnostics` 使用布尔值和空值区分进程提升、[新对象的默认所有者](https://learn.microsoft.com/en-us/windows/win32/secauthz/owner-of-a-new-object)、所有者文本别名和访问权限。测试只检查新建的客体目录和标记文件，不保存实际账户标识或权限描述，不改写原有目录权限。

### 安装内容逐项核对

新的访客脚本在使用安装版、重装版或免安装版之前，都会先执行[独立的目录核对](../acceptance/guest_payload.py)。它对比同轮便携 ZIP 和实际文件，拒绝额外目录、重解析点、硬链接、文件变化和摘要不符。安装版不应出现便携标志，允许一个单独核验格式的 NSIS 卸载程序。为便于比较应用目录摘要，仅在计算摘要时加入 ZIP 中的便携标志。不要把卸载程序的格式检查理解为数字签名。

访客身份、输入或输出位置未通过前置核对时，脚本不写文件。之后的目录核对失败会保留有限的错误分类。独立核验器只在阶段、本轮标记、核对脚本和预期便携包摘要相符时输出 `payload_failures`。预期摘要不能证明已安装文件通过核对。

正常运行的交互式沙箱若未执行登录脚本，可另建一轮，使用 `--existing-login`。此模式移除登录启动命令，只在确认新访客的交互式测试身份、用户目录、离线状态及本轮标记后，调用一次安装步骤。探测没有成功时不安装。不能把 `wsb connect` 返回零视为已经成功登录。不要同时指定 `--session-zero`。

保存同轮 `check_package.py --portable` 的完整 JSON，再将其路径通过 `--package-report` 传给 [verify_guest.py](../acceptance/verify_guest.py)。无界面安装和重装对应 `--headless`。桌面流程使用默认核验模式。同一份收据不能跨这两种模式合并计分。早期没有内容清单的报告不能通过新的交付核对。

The optional `--existing-login` mode verifies the newly created guest's interactive profile before requesting Setup once. The independent `--package-report` check binds two guest file inventories and the default agent launch policy to the separately tested Windows build. This does not verify a Windows reboot, a publisher signature or a real provider login.

## 2. 确认环境与离线条件

以下查询只在访客系统中执行，均为只读。首行应显示预期虚拟机型号。若身份不确定，立即停止。安装介质路径按实际挂载点选取。

```powershell
Get-CimInstance -ClassName Win32_ComputerSystem | Select-Object Manufacturer,Model
Get-CimInstance -ClassName Win32_OperatingSystem | Select-Object Version,BuildNumber,LastBootUpTime
Get-NetAdapter -IncludeHidden | Group-Object Status | Select-Object Name,Count
Get-NetRoute -AddressFamily IPv4 | Where-Object DestinationPrefix -EQ '0.0.0.0/0' | Measure-Object
Get-NetRoute -AddressFamily IPv6 | Where-Object DestinationPrefix -EQ '::/0' | Measure-Object
Get-FileHash -Algorithm SHA256 -LiteralPath 'E:\Agent-Blackbox-0.1.2-x64-Setup.exe'
```

核对虚拟机控制台中每块网卡均无上行链路，检查是否存在活动的非回环适配器、IPv4 或 IPv6 默认路由。任何不明的外联路径都使离线结论无效。若不能确认隔离，标记“未验证”，交由隔离实验室排查。无需访问外部网站或主动连接任何 IP。安装包摘要与独立提供的预期值不符时不要执行。哈希一致只能证明文件一致性，不能证明发布者身份。保持系统原有签名、SmartScreen 和防病毒策略。

查询依据为 Microsoft 文档 [Get-NetAdapter](https://learn.microsoft.com/en-us/powershell/module/netadapter/get-netadapter)、[Get-NetRoute](https://learn.microsoft.com/en-us/powershell/module/nettcpip/get-netroute) 和 [Get-FileHash](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.utility/get-filehash)。

## 3. 逐项记录

| 编号 | 访客系统中的操作 | 通过条件 |
| --- | --- | --- |
| VM-01 | 从只读介质复制安装包至访客本地磁盘，以普通用户启动。 | 校验值匹配。安装无需网络、管理员权限、额外运行时安装或账号登录。如果安全策略阻止安装，保留原因并停止。 |
| VM-02 | 在访客本地新建空目录，放入内容分别为 `v1` 和 `keep` 的两个 UTF-8 文本文件。计时，打开应用、选择目录、开始保护。 | 五分钟内完成首次保护。记录实际点击数、耗时、首个快照、未接入代理时的说明。不要用后端响应时间替代新用户测试。 |
| VM-03 | 保存一条决定。把第一个测试文件改为 `v2`，等待新快照。选择旧版本，先取消一次，再确认只恢复第一个文件。 | 取消后仍为 `v2`。确认后第一个文件为 `v1`，第二个文件仍为 `keep`。恢复前备份可取回 `v2`。在另一测试目录预览、取消、再授权导入交接包，确认其源文件未变。 |
| VM-04 | 关闭窗口，查看托盘。暂停后修改测试文件，再继续保护。最后从托盘完全退出。 | 暂停期间无自动提交，继续后捕获新改动。完全退出后不会自行重新启动。 |
| VM-05 | 重新打开应用，仅在访客用户设置中启用登录启动。保留一个保护中的工程和一个已暂停工程。记录最近保存时间和系统启动时间。在**虚拟机内部**通过开始菜单重启访客，重新登录。 | 启动时间变化。只有一份应用实例。历史与决定仍在，活动工程能继续自动记录，暂停工程仍暂停。关闭登录启动后再重启访客，应用不再自动出现。手动打开可见历史。 |
| VM-06 | 保持虚拟网卡未连接，在另一测试目录重复保护、历史对比、选择性恢复和交接导出。复核虚拟硬件、网卡和路由状态。 | 无可用外网路径，应用本地核心工作流完整。记录所用安装包版本及测试时间。离线结果只证明本地功能可工作，不能证明应用从未尝试网络调用。 |
| VM-07 | 如需断电恢复验收，另获授权后只对一次性克隆操作。先保存已确认快照和决定，再通过虚拟机控制台强制断开该克隆电源。重新启动克隆。 | 报告异常退出，已确认记录可用，用户后续编辑未被静默覆盖。若无独立授权则保持未验证。 |
| VM-08 | 应用完全退出后，从访客系统“已安装的应用”中卸载。检查快捷方式、启动项和应用数据。再次离线安装。 | 卸载无意外后台进程或启动项。原测试工程和按设计保留的本地历史完整。再次打开可查看原有历史。 |

需要重复自动化验收时，只在该虚拟机的本地磁盘使用独立、离线准备的 Python 3.13 和匹配版本的验收目录。详见[验收工具说明](acceptance.md)。二进制验收应指定安装目录内的嵌入式解释器。默认不运行任何真实账号的代理任务。

### 单独验证安装版意外退出

这项测试只能由控制器在新建、禁网的 Windows Sandbox 内执行。只使用会话 0，不同时加单测参数。每次使用新的实验目录。

```powershell
python -I -B acceptance/windows_sandbox.py --offline-sandbox --session-zero --application-restart --work 'D:\BlackboxQA\restart-001' --timeout 635
python -I -B acceptance/verify_relaunch.py --package-report 'D:\BlackboxQA\package.json' 'D:\BlackboxQA\restart-001\report.json'
```

输入包报告由同一构建的 `acceptance/check_package.py --portable` 生成。先核验安装、卸载、重装和两个已知版本。访客检查系统身份、虚拟机、网络适配器、默认路由、启动标记和安装版摘要。只有自己新开的第一份应用已实际保存第三个版本时，才允许通过创建时持有的句柄结束这个进程。重开后核对异常标记、原有决定、第四版自动保存、四版解压内容和数据库完整性。第二份应用随该访客销毁。不按名称结束任何宿主或访客进程。

The optional application restart trial uses an isolated, offline Session 0 guest. It interrupts one child by its original process handle after a confirmed background save. It checks app state and saved bytes after relaunch. This does not test the interactive desktop, operating system restart or loss of power.

## 4. 证据、退出和恢复

逐项记录安装包 SHA-256、版本、访客系统版本、虚拟机隔离方式、前后启动时间、操作时间、观察结果、失败原因和报告文件摘要。每一项只能选择“通过”“失败”或“未验证”。公开前移除设备名、用户名、绝对路径、账号信息和任何真实工程内容。保留原始证据于受控实验环境。

结束后关闭测试访客，按授权还原该访客检查点或丢弃一次性克隆。任何异常都应停在访客边界。禁止以宿主机断网、重启、停服务、安装软件或切换代理替代虚拟机验证。

## English operator checklist

1. Verify the guest console and virtual hardware. Start from an authorized offline clone or an existing clean checkpoint. Disable sharing with the host and keep every **guest** virtual NIC disconnected. Introduce the installer through read-only media and verify its digest against an independently supplied value.
2. In the guest only, use the read-only checks above to document its build, boot time, adapter state and both default-route counts. Stop if isolation or installer identity is uncertain. Preserve all existing OS security controls.
3. Install as an ordinary guest user, time first protection, and record actual UI actions. Check cancel, selective recovery, undo through the safety backup, a cross-project import preview and consent. Exercise tray pause, resume and full quit.
4. Enable sign-in launch only for the guest user. Restart Windows **inside the guest** and verify persistence, continued observation and a paused project's state. Turn off sign-in launch and repeat the guest restart. Keep the NIC disconnected throughout. Use a separate authorized clone for optional abrupt power-loss checks.
5. Uninstall, verify project and retained history, then reinstall offline. Record evidence per VM-01 through VM-08. Mark missing evidence unverified. Revert only the guest checkpoint when finished.

For the optional Sandbox test, supply only the reviewed test kit in a dedicated read-only input folder and a fresh dedicated output folder. Compare the per-run nonce digests, guest identities and individual checks in both guest reports, including the pre- and post-test network evidence. The installed runtime tests use disposable source files and a local handoff import. They cannot establish a live agent handoff, machine restart, sign-in launch or power-loss recovery. Results collected as guest LocalSystem in Session 0 also exclude ordinary account permissions and interactive usability. Do not elevate the host account.

Adding `--unit-git` to `--unit --session-zero` stages the reviewed local Git for Windows 2.55.0.windows.5 x64 executable and four libraries. This optional fixture is bound to a fixed digest. Only the local Git test may run the approved arguments. Its temporary profile is empty, with no credential helpers or copied settings. The verifier's `--headless --require-git` combination requires the exact local operations, modified and staged observations, unchanged tools and zero skipped tests. Never redistribute the private test input directory or unit archive. Other builds can use the ordinary suite without these binaries and report the missing Git case explicitly.

Use `--session-zero` for an explicitly headless installation lifecycle and `--headless` to verify its saved report. The optional controller flag `--unit` adds indexed test fixtures. A headless receipt automatically includes unit verification when requested. The default verifier still requires both installed and portable UI evidence. Use `--service-only` exclusively to describe a partial result, never as a release gate.

### Windows 0.1.4 paired review

The one-guest transfer used the single-guest driver at commit `1087fe1`. The separate sender and receiver runs used the current two-role driver. Keep their hashes and evidence separate. The previous candidate and its matching verifiers are available in Git commit `e6d6cef`.

The commands near the top use the `9853c83` candidate sources and the verifier bound to the [current package](acceptance-results/windows-move-package.json). To check existing evidence, use only the last command with each original report and its own original unit ZIP. For fresh evidence, use two sequential network-disabled Windows Sandboxes. Preserve host connectivity, proxies and accounts. Recheck space after disposal. Keep both raw runs private. A pair requires two independent zero-skip results with 443 Windows tests each. Session 0 does not verify interactive use.

## Repeat the 0.1.3 offline checks

The [0.1.3 package record](acceptance-results/windows-archive-package.json) identifies the tested build. Its SHA-256 is `bcde25eff9e2a674edfa5a3cdfe9c372a7022f7d3e86c103d6f9437040b31452` for the exact UTF-8 file with LF line endings. Keep a trusted copy of the checkout and the original local packages. A fresh build can have different byte hashes. Pinned checks will refuse a different build.

### Two installation runs

Use the reviewed setup, portable ZIP and unpacked directory under `release`. The unit suite requires the pinned Windows Git fixture described in [Guest unit tests](guest-unit-tests.md). Use two new directories on a local disk. Run one guest at a time. Keep the original reports and read-only inputs private. Do not upload the Git or Python executables as test evidence.

```powershell
python -I -B acceptance/windows_sandbox.py --offline-sandbox --session-zero --memory-mb 4096 --unit --unit-git --timeout 900 --work C:\ABX-Lab\unit-A
python -I -B acceptance/windows_sandbox.py --offline-sandbox --session-zero --memory-mb 4096 --unit --unit-git --timeout 900 --work C:\ABX-Lab\unit-B
python -I -B acceptance/verify_archive_pair.py --package-report docs/acceptance-results/windows-archive-package.json --run C:\ABX-Lab\unit-A\report.json C:\ABX-Lab\unit-A\input\unit.zip --run C:\ABX-Lab\unit-B\report.json C:\ABX-Lab\unit-B\input\unit.zip
```

The [recorded pair](acceptance-results/windows-archive-pair.json) has two distinct controller receipts, two run markers and non-overlapping start and finish times. Each run required 360 passed tests, no skips, 14 service checks, the pinned Git tools and a match between installed and portable files. Requests for 4096 MB describe the configuration. They do not measure the guest's peak working set. The earlier [0.1.2 failure](acceptance-results/windows-consent-guest-repeat.json) is retained separately.

### Reproduce first use from a private local ZIP

The host launcher stages only the pinned Node executable, 196 files from three Playwright packages, two exercise scripts, a guest entry script, digests, a one-time run marker and the verified ZIP. It maps this new input read-only and a separate empty output directory writable. It requests disabled networking, graphics acceleration, clipboard, printer and audio/video redirection. It starts a new Sandbox using its own identifier and disposes only that guest. No installer, browser, AI provider or project is launched on the host.

Use the reviewed CPython 3.13 installation and a locally available Windows Sandbox CLI. Ensure `C:\ABX-Lab` already exists as a private fixed-disk directory. Supply the original 0.1.3 portable ZIP, Node for Windows x64 24.19.0 and locked Playwright 1.66.1 dependencies. `--modules` defaults to the repository's `node_modules`. A copied clean Windows dependency directory is valid. No download or account access is part of the command.

```powershell
python -I -B acceptance/windows_portable.py --offline-sandbox --work C:\ABX-Lab\first-A --portable C:\ABX-Lab\Agent-Blackbox-0.1.3-x64-Portable.zip
python -I -B acceptance/verify_sandbox_window.py --package-report docs/acceptance-results/windows-archive-package.json --lab C:\ABX-Lab\first-A\window-lab.json C:\ABX-Lab\first-A\output\first-use.json
```

The ordinary desktop check still requires an interactive standard user. This separate test runs the portable Electron app in an offline LocalSystem Session 0 guest. Native folder and Markdown path selection are supplied by the harness. The [exercise](acceptance-results/windows-archive-first-use.json), [lab boundaries](acceptance-results/windows-archive-window-lab.json) and [independent review](acceptance-results/windows-archive-window-review.json) are kept as separate records. Review of the three JSON files alone cannot prove their origin or real-world usability. Never infer that a different application was stopped, that a person's account was tested, or that network isolation was monitored continuously.

### Historical library and interruption tests

Inside a separate disposable guest, run the following with copies of the two checked portable ZIPs. It opens an artificial library with each embedded service. The test leaves the installed user's data alone and does not install over an earlier program.

```powershell
python -I -B acceptance/upgrade_library.py --transition consent-to-summary --before C:\ABX-Lab\Agent-Blackbox-0.1.2-x64-Portable.zip --after C:\ABX-Lab\Agent-Blackbox-0.1.3-x64-Portable.zip
```

The standalone service runner supports `--stress-cycles 12` on source. Its interruption targets are its own child processes. The [interruption receipt](acceptance-results/windows-archive-stress.json) covers the files in that generated project. See the earlier guest instructions for the separate application-restart and synthetic queue drills. Real account logins and host-network changes are outside this procedure.

### 安装验收控制器的磁盘保护 / Installer controller storage

创建工作目录前，控制器要求系统卷留出 4 GiB，工作卷留出两个实际包的总大小再加 64 MiB。同卷时合并计算。这是启动前检查，无法阻止其他程序占用空间。完整通过、确认访客已停止并写回核对收据后，默认仅释放本轮 `input/setup.exe` 与 `input/portable.zip` 两份副本。用 `--keep-packages` 可保留它们。遇到异常或无法确认身份时请查看提示并保留现场。原包、旧目录、报告及 `input/unit.zip` 均保留。

Before staging, allow 4 GiB on the system volume plus both actual package sizes and 64 MiB on the work volume. Add the requirements on a shared volume. After a full pass, confirmed disposal and receipt verification, only this run’s two verified package copies are eligible for removal. Use `--keep-packages` to retain them. Investigate any storage warning locally. Original releases, prior runs, reports and unit ZIPs remain private and untouched.

连续运行 `acceptance/windows_sandbox.py` 时，每轮都要检查退出码。验收通过但清理受阻时，原始 `report.json` 保留通过结果，控制器返回 `3`。遇到任意非零退出码都应停下检查，避免在同一磁盘上继续堆积安装包。`--keep-packages` 表示明确保留，验收通过时返回 `0`。即使返回 `0`，仍需检查下一轮所需空间。历史版 `windows_portable.py` 用于 0.1.3，另行保留整套输入，不适合循环执行。

Check the exit code after each `acceptance/windows_sandbox.py` run. When a guest passes but cleanup cannot be confirmed, the original verdict stays in `report.json` and the controller exits with code `3`. Stop a batch on any nonzero exit. With `--keep-packages`, successful retention is intentional and a passing run exits with `0`. Always check space before staging again. The historical 0.1.3 `windows_portable.py` driver keeps all its inputs. Avoid running it in a loop.
