# 桌面交互验收对照表

记录日期为 2026-12-26，平台为 Windows。本表按用户要完成的工作整理。**真实桌面**使用可丢弃的测试工程。**模拟 IPC**在浏览器中加载实际前端，用测试程序回答所有应用请求。后一列只能证明界面状态、请求内容和取消行为。表中的“未验证”也包括仅在服务层验证、还没有通过桌面重做的步骤。

## 交付包补测

下列真实桌面运行对应文件树 `8b4fe96b…`，原生路径选择对话框由测试提供路径。主进程、实际保存和授权校验没有模拟。旧版覆盖表保留当时尚未验证的项目。

| 用户动作 | 观察 |
| --- | --- |
| [中文欢迎页、时间线、选择性恢复、交接文本](acceptance-results/windows-delivery-first-use.json) | 三步首次保护。删除菜单并修改营业时间后，只恢复菜单。通过编辑副本并保存 Markdown 生成一份交接稿。重开查看四个版本，编辑稿未自动附到新交接。 |
| [工程切换和导入](acceptance-results/windows-delivery-multi.json) | 保护 A、B，分别暂停及归档 A，期间 B 仍保存。恢复保护并取消归档。A 的手记留在本工程，取消保存和取消导入不写入。确认导入只增加一条记录。 |
| [混合协作](acceptance-results/windows-delivery-inspection.json)和[审批](acceptance-results/windows-delivery-integrated.json) | 真实命令行工具并行，角色分配、审查、退出重开、再检查两个提案、备份并合并均通过。 |
| [中断](acceptance-results/windows-delivery-application-restart.json) | 在禁网沙箱会话 0 的后台程序中强制中断并重开，核对异常状态和后续保存。未在真人桌面强退或测试该场景的提示按钮。 |

## 历史预览和写入确认

本轮三个测试使用同一组前端资源，脚本摘要前缀为 `cd4e44006926`。54 组都使用模拟 IPC，未观察到意外网络请求。

| 模拟范围 | 观察 |
| --- | --- |
| [协作和设置，28 组](acceptance-results/windows-renderer-status.json) | 复核任务状态、旧队列授权和中英文提示。 |
| [恢复与交接，19 组](acceptance-results/windows-renderer-continuity.json) | 浏览历史只取已保存的文件。比较与恢复另行读取当前内容。 |
| [文件复核，7 组](acceptance-results/windows-renderer-file-review.json) | 模拟写入后回执丢失，不能再次提交同一次确认。返回比较、主动刷新后才可继续。此处未实际写入磁盘。 |

另见[第一次使用观察表](first-use-trial.md)，用于独立记录真实用户的耗时和困难。

## 带授权复核的界面

同一轮真实前端加载了相同的 HTML、脚本和样式，脚本摘要前缀为 `4cc26ef7f10d`。下表三个报告的 `ui_sha256` 逐项相同。三组均使用临时浏览器、模拟的后端响应，外部意外请求数为零。

| 入口 | 检查内容 |
| --- | --- |
| [协作、设置和故障提示，共 28 组](acceptance-results/windows-ui-bound-states.json) | 第 28 组验证旧摘要默认禁止继续、全文与接收者可核对、取消后重新获取、批准后仍暂停。第 1 至 27 组包括旧任务改派、授权消失和可选历史。 |
| [恢复与交接，共 19 组](acceptance-results/windows-ui-upgrade-recovery.json) | 正文可用键盘浏览。第 16 至 19 组核对 JSON 完整内容、取消、编辑时只保存文字，换工程或接收者需重新预览。 |
| [选择和重新比较，共 6 组](acceptance-results/windows-ui-upgrade-selection.json) | 刷新只保留仍然相同的已选范围，新增或变化的删除项不会被选中。检查屏幕阅读器使用的操作说明和提案内容。未用真实读屏软件运行。 |

下文编号引用各自较早的报告，保留当时的结论。新轮次的流程与判定以对应的完整记录为准。

## 怎样核对

编号从 1 开始，依次对应各报告的 `checks` 数组。例如 D4 对应 `checks[3]`。界面入口优先列出 `data-testid`，没有标记的控件可按可访问名称查找。

| 编号 | 运行程序与记录 | 能说明什么 |
| --- | --- | --- |
| D | [开发版 Electron](../acceptance/desktop.cjs) · [13 项报告](acceptance-results/windows-electron-desktop.json) | 真实界面、本地进程、文件和存储。测试提供原生选择器的结果，接收剪贴板输出。未启动代理。 |
| P | [便携包](../acceptance/portable_desktop.cjs) · [13 项报告](acceptance-results/windows-portable-desktop.json) | 普通权限运行真实应用，两次干净退出。测试代选文件夹，未请求启动代理。 |
| I、M、V | [便携包实机协作](../acceptance/live_desktop.cjs) · [I 检查](acceptance-results/windows-live-desktop-inspection.json) · [M 合并](acceptance-results/windows-live-desktop-integrated.json) · [V 独立复核](acceptance-results/windows-desktop-merge-verification.json) | 真实 Antigravity CLI 和 Codex CLI。I 结束时等待审查。M 重开同一任务，确认合并。V 依据 [独立验证器](../acceptance/verify_desktop_merge.py) 的命名字段核对进程、文件及测试。 |
| S | [界面状态测试](../acceptance/ui_states.cjs) · [23 组报告](acceptance-results/windows-renderer-states.json) | 合成 IPC，含协作状态、故障和权限。 |
| R | [恢复及授权测试](../acceptance/ui_recovery.cjs) · 见下方 15 组运行记录 | 合成 IPC，含键盘、文本、目标身份和精确提交参数。 |

P、I、M、V 报告中的应用程序 SHA-256 前缀均为 `22a36d09bebe`。只核对 EXE 无法确认前端版本。I 与 M 还须比对整包树摘要 `7f59d26f1745…`，I、M、V 的同一次审查摘要为 `1c8223a2cfea…`。后续前端修复需单独验证。除非另有记录，本表不把早期结果延伸至新包。

## 首次使用与日常保护

入口代码见 [窗口和工程切换](../ui/src/main.tsx)、[总览](../ui/src/overview.tsx)、[设置](../ui/src/settings.tsx)。

| 用户操作和定位 | 真实桌面或另述的服务证据 | 模拟 IPC | 未覆盖或限制 |
| --- | --- | --- | --- |
| 第一次打开、选择目录、开始保护 `choose-project` → `protect-start` | D1–2 在 19:30 UTC 的实测中首次保存耗时 3.072 秒。应用内两次操作，计入选目录共三步。P1–4 核对私有目录、初始版本与排除项。 | R1 无代理也可用键盘启动文件保护。S1 空版本不显示已覆盖文件。 | 计时从自动启动应用开始，不含安装、人工选目录或思考时间。未做真人五分钟测试。 |
| 打开失败后重试、检查中断提醒、刷新代理列表 | D13、P7–8 覆盖正常重开。服务强退另有证据。 | R14 存储未就绪后重试，确认异常退出提示，打开工程目录遭拒时显示错误，手动刷新只要求重新检测。 | 没有强制终止真实桌面应用，未启动资源管理器或实际扫描用户环境。 |
| 暂停保护、继续监视、手动保存 `protection-toggle`、`manual-save` | D3 实际暂停和恢复，P5 捕获两次编辑，P6–8 重开后找到相同工程和历史。 | S16 保护暂停时不可继续协作。 | 暂停记录、暂停协作是两种动作。未验证物理断电。 |
| 添加、切换、归档和找回工程 `add-project`、`project-archive`、`project-unarchive` | D11–12 隔离两个工程，归档后找回。 | S12 未发出的协作草稿按工程分开，归档或重载后清空。R10 检查交接页。 | 未确认跨电脑自动迁移。窗口内未提交的草稿不属于持久记录。 |
| 添加和移除独立环境、禁用代理 | D9–10 核对启动前提示，增删空配置目录。 | S7–9 拒绝目录、确认移除、已选环境丢失、禁用原生恢复。 | 空目录和模拟身份无法证明两个真实登录账号之间的隔离。 |
| 查历史位置、空间不足、托盘、登录启动 | P2–3、P6–8、P13 核对便携存储及重开。D10、D13 切换托盘并检查关闭窗口、退出和重开。 | S2–5 便携版限制、低空间提示和清除、安装版启用失败再试。 | 未改变 Windows 启动项、填满磁盘或操作真实托盘右键菜单。 |

[离线访客记录](acceptance-results/windows-guest-final.json) 在 Session 0 以 LocalSystem 使用自选安装路径完成安装生命周期检查。记录中 `strict_gui_result` 为 `FAIL`。普通用户实际点击安装向导、卸载器的流程仍未通过这项验收。

## 新建协作、反重力与 Codex

[协作页](../ui/src/collaboration.tsx) 中，启用某个代理只赋予选择资格。首次使用反重力需要在设置中明确允许 Antigravity CLI，返回团队后再选择它。已有可用团队时，主流程是输入目标、选成员、启动。

| 用户操作和定位 | 真实桌面或另述的服务证据 | 模拟 IPC | 未覆盖或限制 |
| --- | --- | --- | --- |
| 从目标框进入设置、返回团队 `manage-agents`、`launch-antigravity`、`back-to-team` | I3–6 在检查指定连接后，从设置启用实验性代理并保护测试工程。 | S9、S11 验证返回焦点、保留目标、未自动加入团队、禁用后不可启动。 | I 未复走目标框快捷入口。一次连接检查不保证代理后续每个请求的路径。 |
| 选成员、交换角色、启动 `team-roles`、`rotate-roles`、`start-run` | I7–9 交换后换回。反重力实现，Codex 写测试，第三个进程用 Codex 审查。V 记录 3 个不同进程，两名作者并行，分属不同文件。 | S10–13 启动前说明、身份不可用、失败保留草稿、成功清空、再次新建。 | 交换角色只预览后换回。未以反向分工实际跑完，也未在这组测试启动 Claude Code 或 Gemini CLI。 |
| 查看进展、翻页、找回执行中的任务 | I8–9 记录真实任务状态变化。 | S14–15 显示命令数，保存未完成时阻止重复启动和合并。S21 在 23 条记录中定位跨页运行项。 | 未用实际满盘情景验证保存重试。 |
| 暂停、停止、继续 `pause-run`、`stop-run`、`resume-run` | [同代理服务验证](acceptance-results/windows-live-verification.json) 记录一个自有 Codex 测试进程中断、更换 PID 后接续，另一任务继续或已完成。 | S15–16 检查取消无动作、确认参数、继续、禁用成员和保护暂停限制。 | 服务层中断不代表真实桌面的三种按钮均已控制活跃进程。该服务记录保留了 PID 复用警告。 |
| 接管、打开工作目录、提交人工修改、改派 | 暂无真实桌面改派记录。 | S17–18 仅向已授权对象发请求。要求的连接未确认时不显示改派，接收者失效则取消。 | 未实际打开工作目录编辑，未实测额度耗尽后的跨服务商转交。 |
| 展开审查证据、要求重新审查 `review-again` | I9、V 本次具备 11 个可核对测试，绑定实际测试文件。 | S19–20 成功退出不足以证明测试通过。禁止无证据合并，只向审查者发送重试。 | 未以真实界面触发只重试审查者。 |
| 检查差异、取消、确认合并 `review-run` → `review-file-write` → `confirm-file-write` | I9–10 检查两项差异，退出时原工程未改。M5–7 核对合并前快照和获准的文件内容。V 编译、重跑 11 项测试、24 项独立检查并核对命令行输出。 | S19–20 冲突与证据不足阻止写入，允许取消。 | 未以真实代理完成手工解决冲突或多批部分合并。批准摘要无法证明操作者身份。 |

另两次尝试分别因[未观察到并行进程](acceptance-results/windows-live-desktop-incomplete.json)及[审查未就绪](acceptance-results/windows-live-desktop-review-incomplete.json)保留为 `INCOMPLETE`，均不计为通过。重跑真实协作须单独授权并可能消耗额度，详见[实机协作流程](live-desktop.md)。

## 时间线、恢复、交接和迁移

对应 [时间线](../ui/src/timeline.tsx)、[差异和写入确认](../ui/src/changes.tsx)、[恢复与交接](../ui/src/recovery.tsx) 及 [IPC 参数](../ui/src/api.ts)。

| 用户操作和定位 | 真实桌面或另述的服务证据 | 模拟 IPC | 未覆盖或限制 |
| --- | --- | --- | --- |
| 选版本、浏览所有文件、搜索、看差异、记事件 | D4 查看历史差异，D6 写入带时间的事件。 | R6 用 83 条路径翻页、过滤，切换当前、目标、差异及截断提示。R15 浏览 82 个版本、81 条事件，检查无改动时的保存提示。 | 分页和截断使用合成内容。 |
| 选择性恢复与备份 `compare-restore`、`select-matches`、两步写入确认 | D4、P9–10 取消时不改文件，确认只恢复所选项，核对被替换的字节已备份。 | R7 预览哈希变化时禁写，重新比较后提示隐藏的 82 项，限定匹配项后只提交目标路径和预期哈希。 | 未从桌面完整演练整树恢复后再回退。 |
| 原目录丢失时另存新工程 `rescue-copy`、`rescue-confirm` | D5 取消、新副本、拒绝重放。P11–12 移走测试工程后找回初始版本，未覆盖已有文件。 | S22–23 旧版本、不再有效的授权、取消与目标回执。 | 只能找回曾保存的内容。没有承诺原始机器环境、凭据或排除项可重建。 |
| 关联日志、原生继续、取消关联 `link-session`、`resume-session` | [服务中断测试](acceptance-results/windows-interruptions.json) 在启动前拦截并检查 Windows 参数。[混合代理验收](mixed-acceptance.md) 的先导模式关联专用 Codex 会话。 | R2–3 确认文件、部分记录警告、取消、拒绝恢复和取消关联。S9 禁用时隐藏启动。 | 没有从本界面实际恢复登录后的原生对话。生成摘要不能复原丢失的历史。 |
| 编辑工程说明、复制、导出和跨工程导入 `packet-transfer` | D7 编辑并输出 Markdown 和 JSON，阻止覆盖。D11 显式确认后导入第二工程。 | R5 预览按纯文本呈现标记，取消未发导入请求。 | 剪贴板接收端已替代，未验证其他程序粘贴或异机导入。 |
| 选择交接对象，可另授权 Codex 审查 `quick-handoff`、`handoff-target`、`handoff-codex-review` | D8 预览后没有启动任务。实际跨模型接续见下方服务记录。 | S6、S9 只导出或恢复可用。R4 默认不附加伙伴，取消不提交，明确授权后核对文本、接收者和伙伴，拒绝时保留副本。 | D8 的确认框分支取决于是否检测到 Codex。未用界面把真实用户对话发给新账号。 |
| 编辑副本、切换语言、切换工程与接收者 | 暂无修复后的桌面交接记录。 | R8–11 验证语言往返、放弃编辑、工程切换与接收身份丢失。R12 删除全部文字或只留空白时禁止提交。R13 附加审查者失效后须重新授权。 | 模拟身份和模拟应答，不能证明真实账号被吊销时第三方的行为。 |

[跨模型服务记录](acceptance-results/windows-mixed-verification.json) 和 [Codex 先导记录](acceptance-results/windows-mixed-lead-verification.json) 对应[独立脚本](../acceptance/live_mixed.py)。后一轮观察了 Codex 先导任务结束、服务重启、反重力复用已有代码、Codex 测试与审查、后加决策生效。它们检验新会话接续，不能代替桌面交接按钮的实际运行。

[本地服务](acceptance-results/windows-local-05.json) 使用生成的工程与日志，包含同目录不同配置、替换目录后拒绝接入、导入授权和敏感样例检查。[中断测试](acceptance-results/windows-interruptions.json) 包含文件锁、写入期间服务退出、保护更新的用户编辑和撤销。两份记录都没有重启 Windows。

## 语言、无障碍与复查方法

| 操作 | 真实桌面 | 模拟 IPC 或限域检查 | 未覆盖 |
| --- | --- | --- | --- |
| 中英文切换 `locale-toggle` | D10 从中文切换到英文。 | R8–9 检查两种起始语言、文档语言标签、手动放弃后的重新生成。 | 没有逐字审校全部动态提示。 |
| 键盘与焦点 | D4 等流程使用 Escape 关闭弹框。 | R1 在模拟强制色彩下用 Enter、Tab、Shift+Tab 和 Escape 检查焦点圈和返回。R7 检查二次确认标题焦点。S10–11、S15 核对可访问说明与键盘取消。 | 未验证 Windows 讲述人、其他屏幕阅读器或全程纯键盘操作系统文件选择器。 |
| 放大和对比度 | 没有原生快捷键记录。 | S、R 使用 930 × 608 及 620 × 404 CSS 像素视口，设备比例 1.5。[既往抽查](ux.md) 另列 axe 的界面和规则范围。 | 小视口不能替代实际 Ctrl 加减、重置、显示器切换和 Windows 高对比度主题。未做无障碍合规认证。 |

在已有本地依赖和前端构建的工作区，运行以下两条命令可独立核查模拟路径。测试只载入本地构建文件，浏览器上下文处于离线模式。每组断言通过后才记入 `checks`，遇到错误停止，未执行的组不可推定为通过。

~~~powershell
node acceptance/ui_states.cjs
node acceptance/ui_recovery.cjs
~~~

### R 运行记录

修复前于 19:50:39 UTC 检查的前端脚本摘要前缀为 `52a1823a97de`。R1–7 完成，R8 在英文编辑后切中文再切回英文时未找到原编辑值。该轮在此停止。另一次诊断观察到模拟接收端得到默认摘要。没有向外发送任何材料。

修复后，R4、R8 会展开 `handoff-final-text`，逐字比较确认框里的纯文本与编辑内容，再检查模拟 IPC 实际收到的文本和接收者。R8 还核对了中英文提醒，编辑摘要不会删改同时交给代理的受保护文件。R11、R13 在确认框打开时移除接收者或让附加审查者不可用，检查确认框关闭且没有发出请求。下方为此次脚本输出，时间为 UTC。

~~~json
{
  "format": "agent-blackbox.renderer-recovery.v1",
  "status": "PASS",
  "started": "2026-12-26T20:01:24.649Z",
  "fixture": "synthetic IPC",
  "checks": [
    "keyboard-setup-without-agents",
    "session-link-consent-and-partial-record",
    "native-resume-denial-and-unlink-consent",
    "handoff-draft-consent-and-explicit-reviewer",
    "inert-import-preview-and-cancellation",
    "browse-paged-files-and-preview-tabs",
    "stale-compare-refresh-and-hidden-selection",
    "language-round-trip-keeps-reviewed-copy",
    "discard-regenerates-in-current-language",
    "switch-project-and-recipient-without-draft-crossover",
    "lost-recipient-closes-consent-without-substitution",
    "blank-draft-never-restores-or-sends-default-summary",
    "lost-reviewer-invalidates-previous-consent",
    "storage-startup-retry-interruption-and-agent-rescan",
    "timeline-pagination-and-no-change-capture"
  ],
  "unexpectedRequests": 0,
  "ui_sha256": {
    "index.html": "de0d3b2d593e7ccb7e51d8845182cbc6e8041aa5192661a2dc00f8da03dbd099",
    "assets/index-DJbM13xB.js": "9824ac9c3b8dcc98710504d02f86d55d98ef9c7bf15bab6a410a4597f8557f60",
    "assets/index-4BSoXHxw.css": "2b5453de10a91bf978d6b6434716eb97e0690d9c07377865c5972367b5ac3150"
  },
  "browser": "159.0.8154.113"
}
~~~
