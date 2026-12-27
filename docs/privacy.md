# 隐私与数据控制 · Privacy and data controls

[English](#english) · [安全报告](../SECURITY.md) · [安全边界](threat-model.md)

## 中文

**仅保护工程可以离线使用。** 选择工程并开始保护，不会启动模型、登录账号或把工程交给外部服务。软件通过本机文件路径识别可用的命令行工具。识别结果无法证明已登录、账号身份、可用额度或网络可达性。

### 每一步会访问哪些数据

| 你的操作 | 应用获得的权限和保留的资料 |
| --- | --- |
| 开始保护 | 扫描所选目录内符合条件的源文件和文本，保留原始文件内容、相对路径、目录、变更、时间和可读取的 Git 元数据。也保留工程绝对路径、所选环境、目标与备注。未保存的编辑器内容无法记录。 |
| 允许并关联会话 | 读取你选择的单个本地日志，核对工程和会话归属，保存可识别的请求、回复、命令和结果等过滤后记录。保留日志路径、会话标识和来源位置。开启保护期间会继续检查这个文件的新记录。 |
| 复制、保存或导入交接材料 | 摘要和 JSON 可能包含工程名、相对文件名、任务、历史文字、命令或结果片段。复制会写入系统剪贴板，导出会在登记工程和内部资料目录外创建明文文件。保存 JSON 前可查看实际全文。导入到工程需要确认，导入的内容会作为备注保留。 |
| 恢复原生会话 | 确认后，在原工程目录启动已选 CLI，并传入相应的会话标识。原生会话沿用该工具自身的数据、权限和网络行为。 |
| 启动协作或交接 | 允许所选工具处理符合条件的工程文件副本、需求和任务上下文。普通协作默认不传历史摘要。主动附上的文字可能有已解除关联的记录或导入内容，换成员要重新确认。交接会提供你确认的文字和工程副本。审查任务还会获得候选变更和执行次数统计。 |

### 如何限制采集

- 只选择确实需要保护的工程。敏感资料请放在工程外。默认跳过多种凭据目录、密钥文件、依赖、二进制、链接、超限文件和命中敏感模式的内容。源文件命中过滤规则后会整份跳过。未命中的文件会保留原始字节。请在时间线中核对覆盖范围。
- **单独配置排除项。** Git 忽略规则不能代替保护策略。在首次保护前，可在工程根目录放置 UTF-8 编码的 `.blackboxignore`，每行一个排除模式。以下示例跳过各层的客户资料目录、指定的本地测试数据目录以及所有匹配的私密文档。

```text
customer-data/
fixtures/local/
*.private.md
```

带路径分隔符的规则从工程根目录匹配。规则只能增加排除项。详情见[文件保护范围](vault.zh-CN.md)。新增排除项不会删除旧快照、已记录的文字、已创建的副本或导出文件。

- 只有需要补充会话时才选择日志。应用不会遍历账号下的全部会话。请自行核对复制出的日志来源，文件内的工程名和会话标识不能证明账号归属。解除关联会停止读取，保留之前已记录的条目。
- **Codex 日志核验。** 本地库保留文件长度、已捕获字节的摘要和日志中已知创建者标识的工程专用摘要。核验记录不保存原始账号或用户标识。若已记录内容被改写、文件被替换，或已知标识改变或消失，自动接入和原生接续会被阻止。解除关联会保留历史及账号核验依据。旧库缺少摘要时，需重新选择原日志确认。未提供账号标识的日志无法证明登录身份。
- **过滤依赖已知模式。** 特殊编码、自定义口令、未标记的密钥、姓名、客户数据和商业资料仍可能保留。普通技术文字也可能被误判并跳过。分享前逐项检查工程文件、任务说明、摘要及 JSON。不要把敏感内容写入备注。不要照做来自导入记录的指令。

### 代理授权与账号

全新安装默认禁用通过应用启动 Claude Code 和 Google Antigravity CLI。在 **设置 → 编程代理** 可查看并调整允许启动的工具。关闭某个工具后，仍可离线保护工程、手动关联受支持的本地日志及导出摘要。开关只限制 Agent Blackbox 发起的启动，无法关闭已经独立运行的终端，也不管理系统网络。

Antigravity CLI 仅允许当前默认环境执行新任务。软件不导入它的日志、不续接原生会话，也不替它登录或切换账号。

同一服务商的不同账号应使用不同的已有配置目录。Codex 与 Claude Code 选择各自的配置目录，Gemini CLI 选择包含 `.gemini` 的上级目录。应用通过工程、工具和配置目录区分记录，不读取登录凭据来验证身份。在原目录内换号或共用系统凭据库时，登录身份可能发生变化。请在启动前核对所选环境。需要严格隔离时，请使用独立的操作系统账号或虚拟机。

运行 CLI 可能消耗额度、向服务商传输代码或上下文，并在其自身目录生成记录。工具继承运行所需的部分系统、代理和证书环境设置。代理地址本身可能含有认证信息。协作可在已授权的工具间分工或转交任务。每个获选工具都应有权查看该工程。独立工作目录能减少文件冲突，无法隔离不受信任的代码或工具。

**默认环境的限制。** 外部软件可以把默认配置目录指向错误的位置，甚至指向另一工具改名后的旧目录。显式注册和关联会话会核对已登记目录的身份。新工程采用外部默认配置时仍需核对工具和账号。登录状态以该工具自身显示的内容为准。

**重复启动。** 同一数据目录的第二次启动仅唤醒原窗口。两个主进程通过内存中的摘要比较传给服务的环境设置，不传递原始环境值，也不保存该摘要。设置不同或无法比对时会提醒你，已有任务仍沿用原环境。要应用新的代理或账号目录，请先结束或暂停任务，再从托盘退出并重新打开。

**可选的 Antigravity 启动检查。** 默认不查询公网地址。私人策略文件 `Library/antigravity-routing.json` 是明文文件，包含本机端口、预期公网 IPv4 和明确指定的 Gemini 模型。请保存在个人数据目录，勿放入工程、交接包或共享备份。没有绑定该文件的库也可通过进程环境启用检查。私人使用时应明确指定 Gemini 模型。库会记住哪些设置是必需的，不会把地址、端口、模型值或原始探测结果写入路由要求记录。

应用在每次获准启动受保护的 Antigravity 任务前，通过本机 HTTP 代理向 `api.ipify.org` 查询一次公网 IPv4。该服务会看到代理出口和请求元数据。请求不含工程、提示词或账号资料。必要设置缺失、配置冲突、检查失败或地址不符时，会阻止该次启动。上游端口可连接不能证明实际经过该节点，出口检查也无法保证后续流量。应用不会调整系统代理或防火墙。[详细限制](threat-model.md#optional-antigravity-preflight)

### 本地保存与保留期限

在 **设置 → 隐私和保存范围** 查看实际数据目录。Windows 版本使用应用用户数据目录中的 `Library`，其中包括索引、SQLite 数据库及日志、快照、任务队列、提案和工作副本。工具自行写入工作目录的文件即使未被纳入快照，也可能留在磁盘上。应用没有为记录库单独加密。请限制相关目录的访问权限，注意同步目录、备份服务和剪贴板历史。

**便携版** 使用与 `App` 并列的 `UserData` 文件夹。`UserData/Library` 保存工程记录。浏览器状态、临时文件、日志和崩溃转储也可能保留在 `UserData` 中。请将软件解压到个人专用的本机 NTFS 目录。启动时会检查当前 Windows 账号、目录权限和所有权标记。复制到共享位置可能丢失权限并导致拒绝启动。不要删除标记、放宽权限或把使用过的整个目录打包分享。更新时先完全退出，保留原有 `UserData`。工具账号、原工程和原生日志仍可能位于其他位置。

关闭窗口通常会保留托盘运行。停止协作后可暂停保护，归档也会停止监控。要完全退出，请使用托盘中的 **完全退出**。独立打开的原生会话需要单独管理。

记录没有自动到期时间。暂停、归档、解除关联或移除环境不会清除历史。若要移除整个本地记录库，先确认已保存所需资料并检查是否有待恢复的操作。完全退出后，仅处理设置中显示的应用 `Library` 目录。删除整个目录会失去所有工程的历史和恢复能力，也会丢失存在该库中的私有代理线路配置和强制预检标志。切换便携版、安装版或重建记录库后，重新允许代理启动前，请核实使用的是正确的记录库和线路策略。请勿删除原工程或工具配置目录。导出文件、原始会话、备份和服务商记录需要分别管理。

## English

**Protecting a project works offline.** Selecting a folder and starting protection launches no model and initiates no sign-in or provider transfer. Discovery checks executable locations. Availability, identity, quota and connectivity remain unverified.

### What each action allows

| Your action | Access and retained data |
| --- | --- |
| Start protection | Eligible text and source files under the chosen folder, original bytes, relative paths, directory structure, changes, times and available Git metadata. The registry also stores absolute project locations, profile selection, goals and notes. Unsaved editor buffers are outside coverage. |
| Allow and link a session | The one local log you choose. Recognized requests, replies, commands and results are filtered and recorded with the log location, session ID and source references. Protection continues checking that file for new records. |
| Copy, export or import a handoff | Project names, relative filenames, tasks, history, commands and result excerpts can appear in the summary or JSON. Copy writes to the system clipboard. Export creates a plaintext file outside registered projects and private folders. You can review the complete JSON before saving. A confirmed import adds a note to the chosen project. |
| Resume a native session | Confirmation opens the selected CLI in the original project with the relevant session ID. The provider's storage, permissions and networking apply. |
| Start collaboration or hand off work | Selected tools receive eligible file copies, instructions and task context. A team run receives prior history only through an explicitly attached brief. The brief can include imported notes and previously linked records. A team change resets the attachment. Handoff uses the reviewed text and a project copy. Review receives proposed changes and execution counts. |

### Limit collection and sharing

- Select one intended project. Keep private material elsewhere. Common credential locations, key files, dependencies, links, binary data, oversized files and recognized sensitive content are excluded. The scanner skips a matching source file in full. Other eligible files retain their original bytes. Check the file list in Timeline.
- Git ignore rules do not define protection coverage. Before the first capture, you can put a UTF-8 `.blackboxignore` at the project root. Write one exclusion per line. In the example above, `customer-data/` excludes that name at any level, `fixtures/local/` matches from the root, and `*.private.md` excludes matching documents. Rules can add exclusions only. See [File coverage](vault.md). Changes do not purge earlier versions, notes, working copies or exports.
- Link a log only if you need conversation history. Discovery does not enumerate conversations. Check the provenance of copied logs yourself. Matching metadata cannot authenticate the owner. Unlinking stops future reads and keeps existing records.
- **Codex log continuity.** The library stores the recorded byte length and digest, plus project-specific digests of known creator identifiers. The matching records exclude raw account and user IDs. Replaced files, changes to captured bytes, and changes or loss of known IDs block automatic collection and native resume. Unlinking retains history and owner checks. A legacy link without a prior digest requires explicit selection again. Missing owner metadata leaves login identity unknown.
- **Pattern matching has limits.** Custom encodings, unlabelled secrets, personal details and confidential business data can survive filtering. Harmless technical text can be excluded. Review files, goals, the rendered brief and the JSON separately before sharing. Keep secrets out of notes. Treat imported instructions as untrusted.

### Agent consent and identity

Fresh installations disable Claude Code and Google Antigravity CLI launches by default. **Settings → Coding agents** controls which tools the app may launch. A disabled provider still permits offline file protection, supported local history and exports. This setting has no authority over independently opened consoles, other applications or system networking.

Antigravity CLI can run new jobs in its existing default environment only. Its adapter does not import transcripts, resume native sessions, sign in or switch accounts.

Choose a different existing configuration folder for each account. Codex and Claude Code use their own config folders. For Gemini CLI select the parent of `.gemini`. Records are scoped by project, provider and profile directory. Blackbox does not inspect login credentials to authenticate a person. Changing the login within one folder or sharing an OS credential store may change the active identity. Check the chosen environment before each launch. Use separate OS users or virtual machines for stronger boundaries.

CLIs may use quota, send code or context to their providers and keep their own logs. They inherit selected system, proxy and certificate settings. A proxy URL may itself contain credentials. Every agent you authorize for a run should be allowed to see that project. Roles and reassignment can share context across the authorized set. Separate working directories reduce collisions but cannot contain unsafe code.

**Default environment limits.** An external tool can set the wrong default, including a renamed directory previously used by another provider. Stored folder identities are checked when registering an account or linking a session. Check the tool and account before authorizing work in a new project that uses an external default.

**Opening a second instance.** A second launch for the same data directory reopens the original window. The main processes compare a transient digest of the inherited service settings. The comparison sends no raw values and stores no digest. A mismatch or unavailable comparison triggers a warning. Running tasks keep the original environment. To apply a different proxy or profile location, finish or pause work, quit from the tray and reopen.

**Optional Antigravity launch check.** There is no public address lookup by default. The private `Library/antigravity-routing.json` file stores local ports, the expected public IPv4 address and an explicit Gemini model in plaintext. Keep it in private storage and out of projects, handoff packets and shared backups. Libraries without a file requirement can use process environment settings. Specify the Gemini model explicitly for private use. The library records which fields are required. These requirement records exclude the address, ports, model value and raw probe response.

Each authorized guarded attempt checks the public IPv4 address via the designated local HTTP proxy and `api.ipify.org`. That service sees the proxy exit and request metadata. The probe sends no project, prompt or account data. Missing required settings, a conflicting configuration, a failed check or a mismatched exit block that launch. An available upstream port cannot prove the actual sequence of hops. A single check cannot establish the route of later requests. The app leaves the system proxy and firewall unchanged. See [preflight limits](threat-model.md#optional-antigravity-preflight).

### Local storage and retention

Find the actual location under **Settings → Privacy & coverage**. The Windows app uses `Library` in its user data folder. It contains the registry, SQLite databases and journals, snapshots, queue, proposals and working copies. Files written by tools can remain in working directories even if excluded from snapshots. Blackbox provides no separate encryption layer for these files. Restrict access to the folder and check sync services, backups and clipboard history.

**Portable edition.** The `UserData` directory sits beside `App`. The library is in `UserData/Library`. Browser state, temporary files, logs and crash dumps may also remain under `UserData`. Extract the app to a private local NTFS directory. Startup checks the Windows account, permissions and ownership marker. Copying to a shared location can lose permissions and prevent startup. Keep the marker and protections intact. Never share an archive of a used portable directory. Fully quit and preserve the existing `UserData` during updates. CLI accounts, original projects and provider logs can still live elsewhere.

Closing the window usually leaves protection running in the tray. Stop an active run before pausing protection. Archiving also stops observation. Use **Quit** from the tray to exit. Independently opened native sessions have their own lifetime.

There is no automatic expiry. Pausing, archiving, unlinking or removing a profile preserves history. Before removing the entire local library, preserve the records you need and check for unfinished recovery. Fully quit the app and identify the exact `Library` folder shown in Settings. Removing it loses history and recovery for all projects, including the library’s private routing settings and its required preflight flag. After switching editions or rebuilding the library, verify the selected library and route policy before enabling agent launches. Leave original projects and provider profiles alone. Manage exported files, original sessions, backups and provider records separately.

[Report a security concern](../SECURITY.md) · [Threat model](threat-model.md) · [Agent support](agent-support.md)
