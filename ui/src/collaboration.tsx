import { useCallback, useEffect, useId, useRef, useState } from 'react'
import {
  ArrowRightLeft, Check, ChevronDown, ChevronLeft, ChevronRight, CircleCheck, ClipboardList, Code2, FlaskConical, FolderOpen,
  GitMerge, Hand, Pause, Play, Plus, RefreshCw, RotateCcw, ScanSearch, Settings2, Square,
} from 'lucide-react'
import { api } from './api'
import type { HistoryReview, Profile, Run, RunPage, Task, TaskAction, WorkScope } from './api'
import { agentAvailable, profileKey, profileName, readableError, suggestedTeam, useApp, useOperation, useProject } from './app-context'
import { agentName, useLanguage } from './locale'
import { AgentMark, Alert, Badge, Confirm, Modal, Select, Spinner } from './shared'
import type { Tone } from './shared'
import { Changes } from './changes'

function saving(run: Run) {
  return Boolean(run.pending_save || run.tasks.some(task => task.error === 'pending_save'))
}

function isWorking(run: Run) {
  return saving(run) || ['running', 'collecting', 'queued', 'committing', 'pausing', 'stopping'].includes(run.status)
    || run.tasks.some(task => task.status === 'running' || task.status === 'collecting')
}

function useRunLabels() {
  const { t } = useLanguage()
  const { state } = useApp()
  const labels: Record<string, [string, Tone]> = {
    pending_save: [t('尚未保存', 'Save pending'), 'warn'],
    queued: [t('等待执行', 'Queued'), 'plain'],
    running: [t('执行中', 'Running'), 'working'],
    collecting: [t('收集成果', 'Collecting'), 'working'],
    paused: [t('已暂停', 'Paused'), 'warn'],
    stopped: [t('已停止', 'Stopped'), 'plain'],
    failed: [t('执行失败', 'Failed'), 'bad'],
    blocked: [t('待处理', 'Needs attention'), 'warn'],
    review: [t('独立审查', 'In review'), 'plain'],
    manual: [t('人工接管', 'Manual'), 'warn'],
    done: [t('任务已结束', 'Finished'), 'good'],
    ready: state.offline_preview ? [t('提案已保存', 'Proposal saved'), 'plain'] : [t('可合并', 'Ready to integrate'), 'good'],
    committing: [t('合并中', 'Integrating'), 'working'],
    integrated: [t('已合并', 'Integrated'), 'good'],
  }
  const roles: Record<string, string> = {
    implementation: t('开发功能', 'Implement'),
    tests: t('编写测试', 'Write tests'),
    review: t('独立审查', 'Independent review'),
  }
  const issues: Record<string, string> = {
    reassign_required: t('已暂停旧版自动改派。请重试原代理，或确认新的负责人。', 'An earlier automatic reassignment was paused. Retry the original agent or confirm a new assignee.'),
    approval_required: t('这一步需要现场确认，代理已拒绝执行。副本已保留，可改派或人工接管。', 'The CLI declined a step that needs interactive approval. The copy is safe to inspect, reassign or take over.'),
    quota: t('当前代理额度不足或受到服务限制。请等待额度恢复。', 'The provider reports a quota or service limit. Wait for it to reset.'),
    access: t('请检查代理的登录状态与权限。', 'Check the agent’s sign-in and permissions.'),
    offline: t('代理报告了连接问题。请检查连接和任务记录后重试。', 'The agent reported a connection problem. Check the connection and task history before retrying.'),
    route_unavailable: t('未能确认指定连接。没有切换线路或改派代理。请在连接恢复后重试。', 'Required connection unverified. No alternate route or agent was used. Retry once the connection is restored.'),
    configuration: t('代理配置不可用。请检查所选环境。', 'The selected agent environment is unavailable. Check its configuration.'),
    permissions: t('无法访问独立副本。请检查该目录的读取权限。', 'The workspace could not be read. Check its folder permissions.'),
    scope: t('此任务改动了分工范围之外的文件。请重新分配或人工接管。', 'Changes fall outside this task’s file scope. Reassign or take over the task.'),
    excluded: t('有文件超出保护范围，或排除规则已更改。请检查任务目录。', 'A file is outside coverage or exclusions changed. Inspect the task folder.'),
    no_changes: t('没有观察到可合并的文件修改。请检查代理输出。', 'No eligible file changes were observed. Check the agent output.'),
    review_write: t('审查代理修改了副本，审查结果无效。请重新审查。', 'The reviewer changed its copy. Run a fresh review.'),
    timeout: t('任务超时，已停止本次尝试。可重试或改派。', 'The task timed out. Retry or reassign it.'),
    output_limit: t('输出超过安全限制。请缩小任务范围后重试。', 'Output exceeded the safety limit. Narrow the request before retrying.'),
    workspace: t('无法准备独立副本。请检查剩余空间和工程目录。', 'Could not prepare the workspace. Check available space and the project folder.'),
    workspace_timeout: t('准备工作目录超时，代理尚未启动。请稍后重试这项任务，已完成的工作会保留。', 'Workspace setup timed out before launch. Retry this task later. Completed work is saved.'),
    worker: t('任务没有完成。请查看已保留的工作，再重试这项任务。', 'The task did not finish. Check the saved work before retrying this task.'),
    interrupted: t('进程意外结束，可从保留的工作继续。', 'The process ended early. Continue from the saved work.'),
    failed: t('代理没有完成任务。请检查输出或重新分配。', 'The agent could not finish. Check its output or reassign the task.'),
  }
  // Summary text is deliberately limited to localized categories. Never
  // interpolate a CLI exception, raw detail or an untrusted provider code.
  const summaries = new Map<string, string>([
    ['reassign_required', t('需要确认负责人', 'Confirm assignee')],
    ['approval_required', t('需要人工确认', 'Approval needed')],
    ['quota', t('额度或服务受限', 'Provider limit reached')],
    ['access', t('请检查登录和权限', 'Check sign-in and permissions')],
    ['offline', t('检测到连接问题', 'Connection issue reported')],
    ['route_unavailable', t('指定连接未通过核验', 'Required connection unverified')],
    ['configuration', t('所选环境不可用', 'Environment unavailable')],
    ['permissions', t('任务目录无法读取', 'Workspace unreadable')],
    ['scope', t('改动超出分工范围', 'Changes outside task scope')],
    ['excluded', t('文件不在保护范围', 'File outside coverage')],
    ['no_changes', t('没有可合并的修改', 'No eligible changes')],
    ['review_write', t('审查副本已被修改', 'Review copy changed')],
    ['timeout', t('执行超时', 'Task timed out')],
    ['output_limit', t('输出超出限制', 'Output limit reached')],
    ['workspace', t('无法准备独立副本', 'Workspace unavailable')],
    ['workspace_timeout', t('准备目录超时', 'Workspace setup timed out')],
    ['worker', t('任务未完成', 'Task incomplete')],
    ['interrupted', t('执行中断', 'Task interrupted')],
  ])
  return {
    summary: (task: Task) => summaries.get(task.error ?? '') ?? (state.offline_preview
      ? t('任务未完成', 'Task incomplete') : t('请展开查看详情', 'Expand for details')),
    role: (id: string) => roles[id] ?? id,
    badge: (status: string) => {
      const [label, tone] = labels[status] ?? [t('状态未知', 'Unknown'), 'plain']
      return <Badge tone={tone}>{label}</Badge>
    },
    issue: (task: Task) => task.error && Object.hasOwn(issues, task.error) ? issues[task.error] : issues.failed,
  }
}

type TeamBrief = { scope: string; text: string }

// A leading, explicit limit can narrow a suggested assignment. Quoted history,
// examples further down a brief and earlier task text cannot expand it.
function suggestedScope(request: string): WorkScope {
  const first = request.trimStart().normalize('NFKC').slice(0, 180)
    .replace(/^(?:(?:请|請)(?:帮我|幫我)?|please\s+)\s*/i, '')
  const narrow = first.replace(/^(?:只|仅|僅)(?:需要|需)?(?:新增|添加|补充|補充|补写|補寫|编写|撰写|撰寫|修改|更新|改写|调整|優化|优化|写|寫|改|补|補|做)?\s*/, '')
  if (narrow !== first) {
    if (/^(?:单元|單元|回归|回歸|集成|自动化|自動化)?(?:测试|測試|单测|單測|用例)/.test(narrow)) return 'tests'
    if (/^(?:文档|文件说明|文件說明|文檔|說明文件|说明文档|README\b)/i.test(narrow)) return 'docs'
    if (/^(?:源码|源代码|原始碼|实现代码|實作程式碼|业务代码|業務程式碼)/.test(narrow)) return 'implementation'
  }
  if (/^(?:tests?[- ]only\b|only\s+(?:(?:add|write|fix|update|modify)\s+)?(?:(?:unit|regression|integration)\s+)?tests?\b)/i.test(first)) return 'tests'
  if (/^(?:(?:docs?|documentation)[- ]only\b|only\s+(?:(?:edit|update|write|change|modify)\s+)?(?:the\s+)?(?:docs?|documentation|readme)\b)/i.test(first)) return 'docs'
  if (/^(?:(?:source|implementation)[- ]only\b|only\s+(?:edit|modify|change|update)\s+(?:the\s+)?(?:implementation|source|production code)\b)/i.test(first)) return 'implementation'
  return 'team'
}

function Composer({ onStart, cancel }: { onStart: (run: Run) => void; cancel?: () => void }) {
  const { state, refresh, go, teamDraft, saveTeamDraft, focus } = useApp()
  const project = useProject()
  const { t } = useLanguage()
  const { goal, selection } = teamDraft
  const recommendation = suggestedScope(goal)
  const assignment = teamDraft.workScope ?? recommendation
  const scopeLabels: Record<WorkScope, string> = {
    team: t('开发和测试', 'Development and tests'),
    tests: t('只改测试', 'Tests only'),
    implementation: t('保持测试不变', 'Keep tests unchanged'),
    docs: t('只改文档', 'Documentation only'),
  }
  const heading = useRef<HTMLHeadingElement>(null)
  const consent = useId()
  const roles = useId()
  const op = useOperation()
  const [attached, setAttached] = useState<TeamBrief>()
  const [editing, setEditing] = useState<TeamBrief>()
  const available = state.profiles.filter(p => agentAvailable(state, p.id, p.profile))
  const pool = selection ?? suggestedTeam(state, project)
  const setSelected = (selection: string[]) => saveTeamDraft({ ...teamDraft, selection, composing: true })
  const agyOff = state.agents.some(a => a.id === 'antigravity' && a.available) && state.blocked_agents.includes('antigravity')
  const manage = () => {
    // Preserve the current team even when it is empty. Granting launch
    // permission must not add a participant to an existing request.
    setSelected(pool)
    go({ page: 'settings', focus: 'agents' })
  }
  useEffect(() => {
    if (focus === 'team') heading.current?.focus()
  }, [focus])
  const selectedAgents = pool.map(key => available.find(p => profileKey(p) === key))
    .filter((p): p is Profile => Boolean(p))
  const multiple = selectedAgents.length > 1
  const reviewer = selectedAgents.find(p => p.id === 'codex') ?? selectedAgents[0]
  const missing = selectedAgents.length !== pool.length
  const scope = JSON.stringify([project.id, project.agent, project.profile, assignment,
    selectedAgents.map(agent => [agent.id, agent.profile, agent.label])])
  const authorized = !missing && attached?.scope === scope ? attached.text : ''
  useEffect(() => {
    if (missing || attached?.scope !== scope) setAttached(undefined)
    if (missing || editing?.scope !== scope) setEditing(undefined)
  }, [scope, missing, attached, editing])
  const reviewBrief = () => op.run(async () => {
    const text = authorized || await api.teamBrief(project.id)
    setEditing({ scope, text })
  })
  const toggle = (profile: Profile) => {
    const key = profileKey(profile)
    const otherProviders = selectedAgents.filter(p => p.id !== profile.id).map(profileKey)
    // Prefer the verified implementation / independent review pairing.
    const addFirst = profile.id === 'antigravity' && selectedAgents.some(p => p.id === 'codex')
    setSelected(pool.includes(key) ? otherProviders : addFirst ? [key, ...otherProviders] : [...otherProviders, key])
  }
  const launch = () => op.run(async () => {
    const result = await api.start(project.id, goal.trim(), selectedAgents, authorized, assignment)
    saveTeamDraft(null)
    onStart(result)
    await refresh()
  })
  if (state.offline_preview) return <section className="card padded stack">
    <h2 ref={heading} tabIndex={-1}>{t('离线交接', 'Offline handoff')}</h2>
    <p className="hint">{t('本平台预览版支持保护和恢复工程。可以保存交接摘要，稍后交给其他助手。',
      'This platform preview protects and restores your project. Save a handoff for another assistant.')}</p>
    <button type="button" className="button compact" onClick={() => go({page:'recovery', mode:'handoff'})}>
      {t('准备交接摘要', 'Prepare handoff')}</button>
  </section>
  return <section className="card padded stack composer">
    <div className="card-head">
      <h2 ref={heading} tabIndex={-1}>{t('启动多代理协作', 'Start a team run')}</h2>
      {cancel && <button className="text-button compact" disabled={op.busy} onClick={cancel}>{t('返回进度', 'Back to progress')}</button>}
    </div>
    <div className="row between wrap">
      <p className="hint">{assignment === 'team'
        ? t('开发和测试在独立副本中进行，完成后单独审查。', 'Development and testing use separate copies, followed by independent review.')
        : t('一位成员修改副本，另一位独立审查。没有可核对的测试结果时，只保留提案。', 'One worker edits a copy. A separate reviewer checks it. Without verified tests, changes stay in the proposal.')}</p>
      <button className="text-button compact" disabled={op.busy} data-testid="manage-agents" onClick={manage}>
        <Settings2 size={15} />{agyOff ? t('Antigravity CLI 已关闭 · 查看设置', 'Antigravity CLI is off · Settings') : t('管理代理', 'Manage agents')}
      </button>
    </div>
    {!available.length ? <Alert tone="plain">
      {t('暂无可启动的代理。文件保护和离线恢复仍可使用。', 'No agents are enabled. File protection and offline recovery are available.')}
    </Alert> : <>
      <textarea rows={3} maxLength={16000} className="goal-input" placeholder={t('描述你要完成的任务，以及怎样算完成…', 'Describe the goal and what success looks like…')}
        aria-label={t('总体需求', 'Project request')} data-testid="run-goal" value={goal} disabled={op.busy}
        onChange={e => saveTeamDraft({ ...teamDraft, goal:e.target.value, selection:pool, composing:true })} />
      <div className="row wrap">
        <Select id="work-scope" label={t('允许修改的范围', 'Allowed changes')} disabled={op.busy}
          value={teamDraft.workScope ?? 'auto'} onChange={value => saveTeamDraft({ ...teamDraft, selection:pool, composing:true,
            workScope: value === 'auto' ? undefined : value as WorkScope })}>
          <option value="auto">{t('自动分工', 'Automatic')} · {scopeLabels[recommendation]}</option>
          {Object.entries(scopeLabels).map(([id,label]) => <option key={id} value={id}>{label}</option>)}
        </Select>
        {assignment === 'docs' && <span className="hint">{t('仅限常见文本说明文件。', 'Common text documentation files only.')}</span>}
      </div>
        <div role="group" aria-label={t('参与协作的代理', 'Participating agents')} className="agent-chips">
          {available.map(profile => {
            const chosen = pool.includes(profileKey(profile))
            return <button key={profileKey(profile)} aria-pressed={chosen} disabled={op.busy} onClick={() => toggle(profile)}
              data-testid={'team-' + profile.id + '-' + profile.label}>
              <AgentMark id={profile.id} small /><span>{profileName(profile)}{profile.id === 'antigravity' && t(' · 实验性', ' · Experimental')}</span>
              {chosen && <Check size={14} />}
            </button>
          })}
        </div>
      {multiple && <div className="assignments row between wrap">
        <span className="hint" id={roles} aria-live="polite" aria-atomic="true" data-testid="team-roles">
          {assignment === 'team' ? <>{t('开发', 'Develop')} · {profileName(selectedAgents[0])}
            {' / '}{t('测试', 'Test')} · {profileName(selectedAgents[1])}</>
            : <>{scopeLabels[assignment]} · {profileName(selectedAgents[0])}</>}
          {' / '}{t('独立审查', 'Review')} · {profileName(reviewer)}
          {(selectedAgents.length > 2 || (assignment !== 'team' && reviewer === selectedAgents[0]))
            && <>{' / '}{t('其他参与者可接手任务', 'Others can take over tasks')}</>}
        </span>
        <button className="inline-link" type="button" disabled={op.busy || missing} data-testid="rotate-roles"
          onClick={() => setSelected([...pool.slice(1), pool[0]])}>
          <ArrowRightLeft size={14} />{selectedAgents.length === 2 && assignment === 'team' ? t('交换开发与测试', 'Swap development and testing') : t('轮换分工', 'Rotate assignments')}
        </button>
      </div>}
      {selectedAgents.length > 0 && !missing && <div className="row wrap">
        <button type="button" className="inline-link" disabled={op.busy} onClick={reviewBrief} data-testid="team-brief">
          <ClipboardList size={15} />{authorized ? t('已附历史摘要 · 查看', 'History attached · Review')
            : t('附上历史摘要（可选）', 'Attach a history summary (optional)')}
        </button>
        {authorized && <button type="button" className="text-button compact" disabled={op.busy}
          onClick={() => setAttached(undefined)} data-testid="team-brief-remove">{t('移除', 'Remove')}</button>}
      </div>}
      <div className="row between wrap">
      <div style={{ flex: '1 1 250px' }} id={consent}>
      {!project.active || project.error ? <Alert>{t('请先恢复工程保护。', 'Restore project protection first.')}</Alert>
        : missing ? <Alert>{t('已选择的代理不再可用，请重新选择。', 'A selected agent is unavailable. Choose your team again.')}
          {' '}<button className="inline-link" onClick={() => setSelected([])}>{t('重新选择', 'Clear selection')}</button></Alert>
        : !selectedAgents.length ? <Alert>{t('请至少选择一个代理。', 'Select at least one agent.')}</Alert>
          : <p className="hint">
            {reviewer.id !== 'codex'
              && t('所选审查工具无法提供可核实的测试结果，改动将留在副本中。如需合并，请同时选择 Codex 负责审查。',
                'This reviewer cannot supply verifiable test results. Work stays in copies. Include Codex for review to enable integration. ')}
            {multiple ? t('只在所选环境间协作。', 'Only selected environments participate. ')
              : t('一个代理也能分工协作。', 'One agent can run multiple workers. ')}
            {t('启动即授权使用受保护的文件副本、本次需求和所附摘要。可能向服务商发送内容并消耗额度。合并需确认。',
              'Starting shares protected file copies, the request and any attached summary. Provider usage may apply. Merging requires your approval.')}
          </p>}
      </div>
      <button className="button primary" disabled={op.busy || !goal.trim() || !selectedAgents.length || missing || !project.active || Boolean(project.error)}
        aria-describedby={missing ? undefined : multiple ? roles + ' ' + consent : consent}
        onClick={launch} data-testid="start-run">
        {op.busy ? <Spinner /> : <Play size={15} />}{t('启动协作', 'Start collaboration')}
      </button>
      </div>
    </>}
    {editing && !missing && editing.scope === scope && <Modal wide title={t('检查历史摘要', 'Review history summary')}
      onClose={() => setEditing(undefined)} footer={<>
        <button className="button" onClick={() => setEditing(undefined)} data-testid="team-brief-cancel">{t('取消', 'Cancel')}</button>
        <button className="button primary" data-testid="team-brief-attach" disabled={!editing.text.trim()}
          onClick={() => { setAttached({scope, text:editing.text.trim()}); setEditing(undefined) }}>{t('附上摘要', 'Attach summary')}</button>
      </>}>
      <p>{t('摘要可能包含已解除关联的会话片段、导入的备注和命令。请删去不想分享的内容。更换成员后需重新附上。',
        'This may include previously linked conversations, imported notes and commands. Remove private details. If the team changes, attach the summary again.')}</p>
      <p className="hint">{t('启动协作时将分享给 ', 'Shared on start with ')}{selectedAgents.map(profileName).join(' / ')}</p>
      <label className="field">{t('本次要分享的文字', 'Text to share for this run')}
        <textarea dir="auto" data-testid="team-brief-text" rows={12} maxLength={12000}
          value={editing.text} onChange={event => setEditing({...editing, text:event.target.value})} />
      </label>
    </Modal>}
    {op.error && <Alert tone="bad">{op.error}</Alert>}
  </section>
}

function Activity({ task }: { task: Task }) {
  const { t, time, number } = useLanguage()
  const activity = task.activity
  if (!activity || !['running', 'collecting'].includes(task.status)) return null
  const labels: Record<string,string> = {
    launch: t('正在启动', 'Launching'), connected: t('已连接', 'Connected'),
    thinking: t('处理中', 'Processing'), command: t('执行命令', 'Command'),
    tool: t('使用工具', 'Using a tool'), message: t('收到回复', 'Reply received'),
    completed: t('正在收集成果', 'Collecting results'), error: t('出现错误', 'Error observed'),
    waiting: t('等待响应', 'Waiting'), output: t('收到输出', 'Output received'),
  }
  return <span className="activity">
    {labels[activity.kind] ?? t('最近活动', 'Latest event')} · {time(activity.at, true)}
    {' · '}{t('命令 ', 'Commands ')}{number(activity.commands)}
  </span>
}

type TaskCommand = { action: TaskAction; task?: Task }
type Control = (action: TaskAction, task?: Task, profile?: Profile) => void

function Receipts({ task }: { task: Task }) {
  const { t } = useLanguage()
  const records = task.evidence
  if (!records?.length) return null
  const kinds: Record<string, string> = {
    command: t('命令记录', 'Command'),
    test: t('测试记录', 'Test'),
    result: t('执行结果', 'Result'),
    error: t('执行错误', 'Error'),
  }
  return <details>
    <summary>{t('命令与执行证据', 'Command evidence')} · {records.length}</summary>
    <p className="hint">{t('来自代理工具记录。仅有成功退出记录，不足以证明测试通过。',
      'These are recorded tool events. A successful exit alone cannot establish a passing test.')}</p>
    <div className="receipts code-panel">
      {records.map((entry, index) => <div className="receipt" key={index}>
        <div className="row wrap">
          <strong>{kinds[entry.kind ?? ''] ?? t('执行记录', 'Execution record')}</strong>
          <span className="hint">{entry.exit_code == null ? t('结果未知', 'Exit unknown') : t('退出值 ', 'Exit ') + entry.exit_code}</span>
          {entry.truncated && <Badge tone="warn">{t('内容不完整', 'Partial output')}</Badge>}
        </div>
        {entry.command && <pre dir="ltr">{entry.command}</pre>}
        {entry.text && <pre className="receipt-result" dir="auto">{entry.text}</pre>}
      </div>)}
    </div>
  </details>
}

function taskProfile(task: Task) {
  const name = agentName(task.agent)
  return task.label && task.label !== 'Default' && task.label !== task.agent && task.label !== name
    ? name + ' · ' + task.label : name
}

function RequirementChecklist({ run }: { run: Run }) {
  const { t } = useLanguage()
  const { role } = useRunLabels()
  const [expanded, setExpanded] = useState(false)
  const rows = run.plan?.requirements
  if (!Array.isArray(rows) || !rows.length || rows.length > 24) return null
  const handoff = run.plan?.handoff === true
  // Terminal runs do not carry the service's pending-history check. Never
  // redisplay an old handoff there, or a request absent from the visible goal.
  if (handoff && (run.status === 'integrated' || run.status === 'committing')) return null
  // A narrower run must not invent a second worker. Validate the displayed
  // assignment against both the recorded plan and the actual task list.
  const kind = run.plan?.scope ?? 'team'
  if (!['team', 'tests', 'implementation', 'docs'].includes(kind) || (handoff && kind !== 'team')) return null
  const writers = kind === 'team' ? ['implementation','tests'] : [kind === 'tests' ? 'tests' : 'implementation']
  if (!rows.every((r, index) => r && r.id === 'R' + (index + 1)
    && typeof r.objective === 'string' && r.objective.trim() && Array.from(r.objective).length <= 600
    && (handoff ? r.source === 'handoff_reference' : r.source === 'request' && run.goal.includes(r.objective))
    && Array.isArray(r.owners) && r.owners.length === writers.length
    && writers.every((owner,i) => r.owners[i] === owner) && r.checked_by === 'review')) return null
  const assignments = [...writers, 'review'].map(id => run.tasks.find(task => task.id === id))
    .filter((task): task is Task => Boolean(task))
  if (assignments.length !== writers.length + 1 || assignments.length !== run.tasks.length) return null
  const reviewer = assignments[assignments.length - 1]
  const tester = assignments.find(task => task.id === 'tests')
  const receipt = run.review?.test_receipt
  const linked = reviewer.status === 'done' && assignments.every(task => task.status === 'done') && run.review?.tests === 'passed'
    && receipt && ['unittest', 'pytest', 'node'].includes(receipt.runner) && ['listed', 'absolute'].includes(receipt.binding)
    && Number.isSafeInteger(receipt.executed) && Array.isArray(receipt.matched_files)
    && receipt.matched_files.length > 0 && receipt.executed >= receipt.matched_files.length
    && receipt.matched_files.every(path => typeof path === 'string' && path
      && (tester ? tester.files.includes(path) : (kind === 'docs' || kind === 'implementation')))
  return <details data-testid="run-requirements" onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary>{t('需求核对清单', 'Requirements checklist')} · {rows.length}</summary>
    {expanded && <div className="stack tight small-text break">
      <strong>{handoff ? t('交接线索 · 尚未核实', 'Unverified handoff notes')
        : t('原始需求摘录', 'From the original request')}</strong>
      <div role="list" className="stack tight">
        {rows.map(row => <div role="listitem" className="row wrap" key={row.id}>
          <strong>{row.id}</strong>
          <bdi className="grow">{row.objective}</bdi>
          <Badge tone="plain">{t('单项核验未知', 'Item verification unknown')}</Badge>
        </div>)}
      </div>
      <div data-testid="run-requirement-evidence">
        <strong>{t('共同分工与证据', 'Shared assignments and evidence')}</strong>
        <p className="hint">{t('文件和测试记录适用于整次协作。请逐条核对需求是否满足。',
          'File and test records cover the whole run. Check each requirement separately.')}</p>
        {assignments.map(task => <div key={task.id}>
          <p>{kind === 'docs' && task.id === 'implementation' ? t('修改文档', 'Edit documentation') : role(task.id)} · {task.needs_assignment ? t('待指派', 'Unassigned')
            : task.status === 'manual' ? t('人工接管', 'Manual takeover') : taskProfile(task)}</p>
          {task.id !== 'review' && <p className="hint">
            {task.status === 'done' && task.files.length
              ? <>{t('变更文件', 'Changed files')} · <bdi>{task.files.slice(0, 2).join(' · ')}</bdi>
                {task.files.length > 2 && t(' 等 ' + task.files.length + ' 个', ' and ' + (task.files.length - 2) + ' more')}</>
              : t('文件变更未知', 'File changes unknown')}
          </p>}
        </div>)}
        <p className="hint">{linked && receipt
          ? <>{t('已核对执行记录', 'Recorded test execution')} · {receipt.runner} · {receipt.executed}
            {' · '}<bdi>{receipt.matched_files.slice(0, 2).join(' · ')}</bdi>{receipt.matched_files.length > 2 && ' …'}</>
          : reviewer.status === 'done' && run.review?.tests === 'failed'
            ? t('审查时测试失败', 'Tests failed during review')
            : t('测试与文件的对应关系未知', 'Test-to-file evidence unknown')}</p>
      </div>
    </div>}
  </details>
}

function TaskItem({ task, editable, busy, canReassign, request, docs }: {
  task: Task; editable: boolean; busy: boolean; canReassign: boolean; request: (command: TaskCommand) => void; docs: boolean
}) {
  const { t, time } = useLanguage()
  const { role, badge, issue, summary } = useRunLabels()
  const offline = useApp().state.offline_preview
  const Icon = task.id === 'review' ? ScanSearch : task.id === 'tests' ? FlaskConical : Code2
  const manual = task.status === 'manual'
  const problem = task.status === 'failed' || task.status === 'blocked'
  const profile = taskProfile(task)
  return <details className="task-item">
    <summary>
      <span className="task-mark"><Icon size={18} /></span>
      <span className="grow">
        <strong>{docs && task.id === 'implementation' ? t('修改文档', 'Edit documentation') : role(task.id)}</strong>
        {problem && <span className="task-agent" role="status" data-testid="task-issue">{summary(task)}</span>}
        <span className="task-agent">{profile}{task.attempt > 1 && t(` · 第 ${task.attempt} 次`, ` · Attempt ${task.attempt}`)}</span>
      </span>
      <Activity task={task} />
      {badge(task.error === 'pending_save' ? 'pending_save' : task.status)}<ChevronDown size={16} />
    </summary>
    <div className="task-body stack tight">
      {task.depends.length > 0 && <p className="hint">{t('依赖', 'Depends on')} · {task.depends.map(role).join(' / ')}</p>}
      {task.acceptance && <p className="small-text break"><strong>{t('验收条件', 'Acceptance')} · </strong>{task.acceptance}</p>}
      {task.started_at && <p className="hint">{time(task.started_at)}{task.finished_at ? ' → ' + time(task.finished_at) : ''}</p>}
      {task.needs_assignment && <Alert>{offline ? t('无法核实原负责人。', 'The original assignee could not be verified.')
        : t('无法核实原负责人。请重新分配任务，也可以明确选择当前显示的成员。', 'The original assignee could not be verified. Reassign this task, even if you want to keep the member shown.')}</Alert>}
      {!offline && problem && !task.needs_assignment && <Alert tone="bad">{issue(task) || t('任务中断，请检查后重试。', 'Task interrupted. Check before retrying.')}</Alert>}
      {!offline && manual && <Alert>{t('请只编辑此任务的独立副本。完成后点“提交人工修改”。', 'Edit only this task’s workspace, then submit the manual changes.')}</Alert>}
      {task.files.length > 0 && <div><strong className="small-text">{t('修改文件', 'Changed files')}</strong>
        <ul className="paths">{task.files.map(path => <li key={path} dir="ltr">{path}</li>)}</ul>
      </div>}
      <Receipts task={task} />
      {task.output && <details><summary>{t('代理输出 · 仅供参考', 'Agent output · reported only')}</summary>
        <pre className="code-panel">{task.output}</pre></details>}
      {editable && <div className="actions">
        {!manual && !task.needs_assignment && <button className="button compact" disabled={busy} onClick={() => request({action:'retry',task})}>
          <RotateCcw size={14} />{t('重试', 'Retry')}
        </button>}
        {canReassign && <button className="button compact" disabled={busy} onClick={() => request({action:'reassign',task})}>
          <ArrowRightLeft size={14} />{t('重新分配', 'Reassign')}
        </button>}
        {!task.needs_assignment && task.id !== 'review' && <button className="button compact" disabled={busy} onClick={() => request({action:manual ? 'complete':'takeover',task})}>
          {manual ? <Check size={14} /> : <Hand size={14} />}{manual ? t('提交人工修改', 'Submit manual edits') : t('人工接管', 'Take over')}
        </button>}
      </div>}
    </div>
  </details>
}

const PAGE_SIZE = 20

function RunPanel({ run, onUpdated, newRun, page, offset, goTo, selectRun }: {
  run: Run; onUpdated: (run: Run) => void; newRun: () => void; page: RunPage
  offset: number; goTo: (start: number, id?: string) => void; selectRun: (id: string) => void
}) {
  const runs = page.items
  const { state, refresh } = useApp()
  const offline = !!state.offline_preview
  const project = useProject()
  const { t, time } = useLanguage()
  const { badge, role } = useRunLabels()
  const op = useOperation()
  const [command, setCommand] = useState<TaskCommand>()
  const [choice, setChoice] = useState('')
  const [comparing, setComparing] = useState(false)
  const [reviewText, setReviewText] = useState<HistoryReview>()
  const pending = saving(run)
  const protectedProject = project.active && !project.archived
  const inaccessible = run.error === 'workspace_moved' || run.error === 'queue_corrupt'
  const canCompare = !inaccessible && protectedProject && !pending
  const canConfirm = !inaccessible && ((!offline && canCompare && !run.needs_history_review) || command?.action === 'pause' || command?.action === 'stop')
  useEffect(() => {
    if (!canCompare) setComparing(false)
    if (!canConfirm) setCommand(undefined)
  }, [canCompare, canConfirm])
  const terminal = run.status === 'integrated' || run.status === 'committing'
  const paused = run.status === 'paused' || run.status === 'stopped'
  const active = page.busy_id ?? runs.find(isWorking)?.id
  const otherActive = active && active !== run.id
  const ready = !pending && run.status === 'ready' && run.review?.tests === 'passed' && run.review?.verdict === 'approve'
  const canIntegrate = ready && !offline
  const agentBlocked = run.tasks.some(task => state.blocked_agents.includes(task.agent))
    || run.authorized?.some(profile => state.blocked_agents.includes(profile.id))
  const mayAuthorize = !offline && canCompare && !terminal && !otherActive && !agentBlocked
  const mayReview = mayAuthorize && !run.needs_history_review
  const partial = Boolean(run.integrated_files?.length)
  const editable = mayReview && !partial
  const verifiedCount = run.review?.test_receipt?.executed
  const reviewReason = run.review?.reason === 'The test output could not be matched to the changed tests in this review copy. Run a verbose suite in the review folder.'
    ? t('测试输出与审查副本中的变更用例不匹配。请逐个核对测试文件，Node 测试需逐文件运行。', run.review.reason)
    : run.review?.reason === 'The existing tests in the protected project could not be verified in this review copy.'
      ? t('无法核对工程原有测试的执行结果。提案留在工作副本中。', run.review.reason)
    : run.review?.reason === 'The saved approval needs a fresh independent review before integration.'
      ? t('先前的审查记录不完整，合并前请重新独立审查。', run.review.reason)
      : run.review?.reason
  const reviewer = run.tasks.find(task => task.id === 'review')
  const reviewSetupCancelled = run.review?.tests === 'unverified' && reviewer?.evidence?.some(e =>
    e.kind === 'error' && e.exit_code === -1 && !e.truncated &&
    /\bsetup\b[^\r\n]{0,100}\b1223\b/i.test(e.text ?? ''))
  const reviewAgain = mayReview && !paused && !ready && !active && reviewer && !reviewer.needs_assignment && ['done','failed'].includes(reviewer.status)
  const retryingReview = command?.action === 'retry' && command.task?.id === 'review'
  const reviewAction = t('重新审查', 'Review again')
  const eligible = state.profiles.filter(profile => agentAvailable(state, profile.id, profile.profile)
    && run.authorized?.some(a => a.id === profile.id && a.label === profile.label))
  function choices(task?: Task) {
    if (task?.error === 'route_unavailable') return []
    if (task?.needs_assignment) return eligible
    return eligible.filter(p => !task || ((task.error !== 'quota' || p.id !== task.agent)
      && !(task.agent === p.id && task.label === p.label)))
  }
  const alternatives = choices(command?.task)
  const target = alternatives.find(p => profileKey(p) === choice)
  const picked = command?.task
  const current = picked && run.tasks.find(task => task.id === picked.id)
  const staleTask = Boolean(picked && (!current || current.attempt !== picked.attempt ||
    current.status !== picked.status || current.agent !== picked.agent || current.label !== picked.label))
  const lostTarget = command?.action === 'reassign' && !target && !op.busy
  const request = (cmd: TaskCommand) => {
    const initial = cmd.action === 'reassign' && choices(cmd.task)[0]
    setChoice(initial ? profileKey(initial) : '')
    op.clear()
    setCommand(cmd)
  }
  const close = () => { op.clear(); setCommand(undefined) }
  const control: Control = (action, task, profile) => {
    void op.run(async () => {
      const result = await api.control(project.id, run.id, action, task, profile)
      onUpdated(result)
      close()
      await refresh()
    })
  }
  const dialogs: Record<TaskAction, [string, string]> = {
    pause: [t('暂停协作', 'Pause collaboration'), offline
      ? t('当前工作进程将停止，已保存的进度和独立副本将保留。此预览版不能重启任务。', 'Workers will stop. Saved progress and working copies will remain. This preview cannot restart tasks.')
      : t('会结束当前工作进程。进度和独立副本将保留，继续时重新启动未结束的任务。', 'Current workers will close. Progress and working copies are kept. Unfinished tasks restart when you continue.')],
    resume: [t('继续协作', 'Resume collaboration'), t('将用已授权的代理继续未完成的任务，可能使用账户额度。', 'Authorized agents will continue unfinished tasks. This may use your quota.')],
    stop: [t('停止协作', 'Stop collaboration'), t('只会停止这次协作的工作进程。保留任务队列和已完成成果。', 'Only workers for this run will stop. The queue and completed work are kept.')],
    takeover: [t('人工接管任务', 'Take over this task'), t('将停止该任务和相关审查。请在隔离的任务目录中完成编辑。', 'This stops the task and dependent review. Edit only in the isolated task folder.')],
    complete: [t('提交人工修改', 'Submit manual changes'), t('将收集独立副本中的修改，准备重新审查。', 'Changes in the isolated copy will be collected for review.')],
    retry: [t('重试任务', 'Retry task'), t('将结束这项任务的当前尝试，并在保留的进度上继续。可能使用现有额度。', 'The current attempt will end. A fresh attempt will use retained progress and may count toward your quota.')],
    reassign: [t('重新分配任务', 'Reassign task'), t('允许所选环境在已有成果上继续。当前尝试及相关审查会停止，可能使用新额度。', 'The selected environment will continue the saved work. The current attempt and dependent review will stop. This may consume quota.')],
  }
  return <section className="card padded stack run-panel">
    <div className="card-head">
      <div className="row"><h2>{t('协作进度', 'Team progress')}</h2>{badge(pending ? 'pending_save' : run.status)}</div>
      <div className="actions">
        {runs.length > 1 && <Select value={run.id} onChange={selectRun} label={t('切换协作', 'Choose run')}>
          {runs.map(item => <option key={item.id} value={item.id}>{time(item.at)} · {item.goal.slice(0, 36)}</option>)}
        </Select>}
        {!offline && !active && <button className="button compact" onClick={newRun}><Plus size={15} />{t('新建协作', 'New run')}</button>}
        {otherActive && <button className="button compact" data-testid="view-active-run" disabled={op.busy}
          onClick={() => goTo(page.busy_offset ?? offset, active)}>{t('查看进行中的协作', 'View active run')}</button>}
      </div>
    </div>
    {page.total > PAGE_SIZE && <nav className="row between wrap" aria-label={t('协作记录翻页','Team history pages')}>
      <span className="hint" aria-live="polite">{t('协作记录', 'Run history')} · {offset + 1}–{offset + runs.length} / {page.total}</span>
      <div className="actions">
        <button className="button compact" disabled={op.busy || !offset} onClick={() => goTo(Math.max(0, offset - PAGE_SIZE))} data-testid="run-newer">
          <ChevronLeft size={14} />{t('较新记录', 'Newer')}
        </button>
        <button className="button compact" disabled={op.busy || offset + runs.length >= page.total} onClick={() => goTo(offset + PAGE_SIZE)} data-testid="run-older">
          {t('更早记录', 'Older')}<ChevronRight size={14} />
        </button>
      </div>
    </nav>}
    <div>
      <p className="run-goal">{run.goal}</p>
      <div className="hint">{time(run.at)}{!pending && !inaccessible && <> · {t('已结束任务', 'Tasks finished')} {run.tasks.filter(task => task.status === 'done').length}/{run.tasks.length}</>}</div>
    </div>
    {offline && !inaccessible && !terminal && <p className="hint">{t('此预览版可查看协作记录和提案。请用上方“准备交接材料”导出摘要，暂不支持启动代理或合并改动。',
      'This preview can show saved runs and proposals. Use “Prepare a handoff” above to export a summary. Agent launches and integration are unavailable.')}</p>}
    {inaccessible && <Alert tone="warn">{offline
      ? t('无法核对任务目录或记录。请保留原资料，可从时间线查看已保存的工程版本。', 'The run folder or record could not be verified. Keep the original data and check saved versions on the timeline.')
      : run.error === 'workspace_moved'
      ? t('无法核对原任务目录。旧记录已保留，请从当前工程新建协作。', 'The previous work folder could not be verified. Your record is preserved. Start a new run in this project.')
      : t('这次协作的记录不完整，已停止操作。请保留原资料，另建协作。', 'This team record is incomplete. Keep your original data and start a new run.')}</Alert>}
    {pending && <Alert tone="bad"><span data-testid="run-pending-save">
      {t('结果暂未保存，请检查磁盘空间。先别重复启动或退出软件，系统会继续尝试保存。',
        'Results are not saved yet. Check free disk space. Keep this app open and avoid restarting the run while it retries saving.')}
    </span></Alert>}
    {run.conflicts.length > 0 && <Alert tone="bad">
      <strong>{offline ? t('以下修改有重叠或超出分工范围。', 'These changes overlap or fall outside the assigned scope.')
        : t('有重叠或越界修改，请接管对应任务或重试。', 'Conflicting or out-of-scope changes. Take over or retry the affected tasks.')}</strong>
      <pre>{run.conflicts.join('\n')}</pre>
    </Alert>}
    {!offline && run.needs_history_review && !terminal && !pending && <Alert tone="warn">
      <div className="stack">
        <span>{t('旧任务里有一份历史摘要。继续前请核对内容与接收者。也可以新建协作，不附上旧记录。',
          'This older run has an attached summary. Review it and its recipients to continue, or start a new run without it.')}</span>
        <div><button type="button" data-testid="run-history-review" className="button compact"
          disabled={op.busy || !mayAuthorize} onClick={() => op.run(async () => {
            setReviewText(await api.historyReview(project.id, run.id))
          })}>{t('核对旧摘要', 'Review saved summary')}</button></div>
      </div>
    </Alert>}
    {reviewText && run.needs_history_review && mayAuthorize && <Confirm
      title={t('核对旧摘要', 'Review saved summary')} confirm={t('允许使用这份摘要', 'Allow this summary')}
      onClose={() => { setReviewText(undefined); op.clear() }} busy={op.busy} error={op.error}
      onConfirm={() => op.run(async () => {
        const result = await api.approveHistory(project.id, run.id, reviewText)
        setReviewText(undefined)
        onUpdated(result)
        await refresh()
      })}>
      <p>{t('接收者', 'Recipients')} · {reviewText.recipients.map(p => agentName(p.id) + ' · ' + p.label).join(' / ')}</p>
      <pre tabIndex={0} role="region" aria-label={t('旧摘要全文', 'Full saved summary')} className="code-panel">{reviewText.text}</pre>
      <p>{t('确认只允许这次协作再次使用上面的原文。另行继续或重试后，代理才会收到材料并可能使用账号额度。',
        'Approval applies to this run only. Agents receive this material and may consume quota only after you separately resume or retry.')}</p>
    </Confirm>}
    {!offline && paused && !pending && !run.needs_history_review && <Alert>{t('队列和成果已保留。继续后将启动未完成的任务。', 'Queue and results saved. Resume to restart unfinished work.')}</Alert>}
    {!terminal && !protectedProject && <Alert>{offline
      ? t('工程保护未开启。继续保护后可查看提案。', 'Resume project protection to view proposals.')
      : project.archived
      ? t('工程已归档。要继续协作，请先取消归档，再重新核对修改。', 'Unarchive this project and review its changes again before continuing.')
      : t('工程保护已暂停。请先继续保护，再核对修改或恢复协作。', 'Resume project protection before reviewing changes or continuing the run.')}</Alert>}
    {!offline && !terminal && protectedProject && !ready && agentBlocked && <Alert>{t('本次协作包含禁止启动的代理。可以查看记录，无法继续执行。', 'A participant is disabled. You can inspect this run, but it cannot resume.')}</Alert>}
    <div className="task-list">
      {run.tasks.map(task => <div key={task.id}>
        <TaskItem task={task} busy={op.busy} editable={editable} canReassign={choices(task).length > 0} request={request} docs={run.plan?.scope === 'docs'} />
        {task.status === 'manual' && <button className="button compact manual-button" disabled={op.busy}
          onClick={() => op.run(() => api.openWorkspace(project.id,run.id,task.id))}>
          <FolderOpen size={15} />{t('打开任务目录', 'Open task folder')}
        </button>}
      </div>)}
    </div>
    {!pending && !run.needs_history_review && <RequirementChecklist run={run} />}
    {!pending && run.review && run.review.verdict !== 'pending' && <Alert tone={ready || run.status === 'integrated' ? 'good' : 'warn'}>
      <strong>{run.review.verdict === 'approve' ? t('审查通过', 'Review approved')
        : run.review.verdict === 'changes_requested' ? t('审查要求修改', 'Changes requested') : t('审查待核实', 'Review unverified')}</strong>
      {' · '}{run.review.tests === 'passed' ? t('已观察到测试通过', 'Passing test evidence observed')
        : run.review.tests === 'failed' ? t('测试失败', 'Tests failed') : t('没有观察到测试通过的证据', 'No verified test pass')}
      {!offline && reviewSetupCancelled && <p data-testid="review-setup-cancelled">{t(
        'Windows 报告审查命令的启动准备被取消。工作副本已保留。确认本机允许执行测试后，可只重试审查。',
        'Windows reported that setup for a review command was canceled. Your copies are saved. Once tests can run on this PC, retry just the review.')}</p>}
      {run.review.tests === 'unverified' && <p>{t('需要可识别的测试命令、正常退出和实际通过的用例。代理自述不会作为验证依据。',
        'Verification requires a recognized test command, a successful exit and observed passing cases. Agent claims alone do not qualify.')}</p>}
      {(reviewReason || verifiedCount != null || run.review.reviewed_files.length > 0) && <details className="review-reason">
        <summary>{t('审查意见与文件', 'Review notes and files')}</summary>
        {reviewReason && <p>{reviewReason}</p>}
        {verifiedCount != null && <p data-testid="review-test-count">
          {t('已核对执行的测试方法数', 'Test methods verified as executed')} · {verifiedCount}
        </p>}
        {run.review.reviewed_files.length > 0 && <ul className="paths">{run.review.reviewed_files.map(path => <li key={path}>{path}</li>)}</ul>}
      </details>}
      {!offline && !ready && !terminal && <p>{partial
        ? t('部分文件已经合并。只能重新审查原有成果，不能更改分工。', 'Some files have been merged. You can review the same work again. Assignments are locked.')
        : t('可展开上方任务修订成果，再进行审查。', 'Expand the tasks above to revise the work before reviewing it again.')}</p>}
    </Alert>}
    {op.error && !command && <Alert tone="bad">{op.error}</Alert>}
    {!inaccessible && !terminal && !otherActive && !(pending && paused) && <div className="actions">
      {reviewAgain && <button className="button primary" data-testid="review-again" disabled={op.busy}
        onClick={() => request({ action:'retry', task:reviewer })}><ScanSearch size={16} />{reviewAction}</button>}
      {paused && !offline && <button className="button primary" disabled={op.busy || !mayReview} onClick={() => request({action:'resume'})} data-testid="resume-run">
        <Play size={15} />{t('继续协作', 'Resume run')}
      </button>}
      {!paused && (!offline || isWorking(run)) && <>
        {!ready && <button className="button compact" disabled={op.busy} onClick={() => request({action:'pause'})} data-testid="pause-run">
          <Pause size={14} />{t('暂停协作', 'Pause run')}
        </button>}
        <button className="button compact destructive" disabled={op.busy} onClick={() => request({action:'stop'})} data-testid="stop-run">
          <Square size={14} />{t('停止协作', 'Stop run')}
        </button>
      </>}
      {canCompare && run.changes > 0 && <button className={canIntegrate ? 'button primary' : 'button'} disabled={op.busy}
        onClick={() => setComparing(true)} data-testid="review-run">
        {canIntegrate ? <GitMerge size={16} /> : <ClipboardList size={16} />}
        {offline ? t('查看提案', 'View proposal') : canIntegrate ? t('审查并合并', 'Review & integrate') : t('查看修改', 'View changes')} · {run.changes}
      </button>}
    </div>}
    {!pending && run.recovery && <div data-testid="merge-interruption"><Alert>{run.recovery === 'matched'
      ? t('重新打开后，已核准的改动仍在工程中。未重复写入，请在时间线核对备份。', 'The approved changes were found after reopening. No write was repeated. Check the timeline for a backup.')
      : t('上次合并中断，当前文件与预期不同。请先核对时间线，再重新比较改动。', 'The previous merge was interrupted and the current files differ. Check the timeline before comparing again.')}
    </Alert></div>}
    {!pending && !run.recovery && run.status === 'integrated' && <div className="row small-text"><CircleCheck size={17} />{t('已合并文件。可在工程时间线查看备份。', 'Changes integrated. A backup is on the timeline.')}</div>}
    {command && staleTask && canConfirm && <Modal title={t('任务已变化', 'Task changed')} onClose={close}
      footer={<button type="button" className="button" onClick={close}>{t('关闭', 'Close')}</button>}>
      <Alert tone="bad">{t('这项任务的进度或负责人已变化。请关闭窗口，核对最新进度后再选择操作。',
        'The task status or owner changed. Close this window and review the latest progress before acting.')}</Alert>
    </Modal>}
    {lostTarget && !staleTask && canConfirm && <Modal title={dialogs.reassign[0]} onClose={close}
      footer={<button type="button" className="button" onClick={close}>{t('关闭', 'Close')}</button>}>
      <Alert tone="bad">{t('选中的环境已不可用。没有改派任务，请重新选择。',
        'The selected environment is unavailable. No reassignment was sent. Choose a recipient again.')}</Alert>
    </Modal>}
    {command && canConfirm && !lostTarget && !staleTask && <Confirm title={retryingReview ? reviewAction : dialogs[command.action][0]}
      confirm={retryingReview ? reviewAction : dialogs[command.action][0]} onClose={close}
      busy={op.busy} danger={command.action === 'stop'} error={op.error}
      onConfirm={() => control(command.action, command.task, command.action === 'reassign' ? target : undefined)}>
      {command.task && <strong>{run.plan?.scope === 'docs' && command.task.id === 'implementation' ? t('修改文档', 'Edit documentation') : role(command.task.id)} · {agentName(command.task.agent)}</strong>}
      <p>{retryingReview ? t('只重新启动独立审查代理，核对已有成果和测试执行记录。可能使用现有额度。',
        'Rerun the independent reviewer on the saved work and check its test evidence. This may use your quota.') : dialogs[command.action][1]}</p>
      {command.action === 'reassign' && target && <Select value={profileKey(target)} onChange={setChoice} label={t('改派代理', 'Reassign to')}>
        {alternatives.map(profile => <option key={profileKey(profile)} value={profileKey(profile)}>{profileName(profile)}</option>)}
      </Select>}
    </Confirm>}
    {canCompare && comparing && <Changes source={{ type:'proposal', id:run.id, at:run.at, blocked:!canIntegrate }}
      onClose={() => setComparing(false)} onApplied={() => { setComparing(false); onUpdated(run) }} />}
  </section>
}

export function Collaboration({ initialRun }: { initialRun?: string }) {
  const project = useProject()
  const { state, teamDraft, saveTeamDraft } = useApp()
  const { t, language } = useLanguage()
  const [history, setHistory] = useState<{ page: RunPage; offset: number }>()
  const [selected, setSelected] = useState(initialRun ?? '')
  const [composing, setComposing] = useState(!initialRun && teamDraft.composing)
  const toggleComposer = (value: boolean) => {
    setComposing(value)
    saveTeamDraft({ ...teamDraft, composing: value })
  }
  const [error, setError] = useState('')
  const count = useRef(0)
  const inFlight = useRef(0)
  const position = useRef(0)
  const opened = useRef(false)
  const load = useCallback(async (target?: number, id?: string) => {
    const ticket = ++count.current
    inFlight.current++
    try {
      let offset = target ?? position.current
      let page = await api.runs(project.id, PAGE_SIZE, offset)
      if (ticket !== count.current) return
      // Open on a running job even if it was started from an old page. Do not
      // pull a reader back to that page during subsequent background refreshes.
      if (!opened.current && !initialRun && page.busy_offset != null && page.busy_offset !== offset) {
        offset = page.busy_offset
        page = await api.runs(project.id, PAGE_SIZE, offset)
      }
      if (ticket === count.current && offset && !page.items.length) {
        offset = 0
        page = await api.runs(project.id, PAGE_SIZE, offset)
      }
      if (ticket === count.current) {
        position.current = offset
        opened.current = true
        if (target != null) setSelected(id ?? '')
        setHistory({page, offset})
        setError('')
      }
    } catch (e) {
      if (ticket === count.current) setError(readableError(e, t))
    } finally {
      inFlight.current--
    }
  }, [project.id, language, initialRun])
  const runs = history?.page.items
  const working = Boolean(history?.page.busy_id || runs?.some(isWorking))
  useEffect(() => {
    void load()
    return () => { ++count.current }
  }, [load])
  useEffect(() => {
    const visible = () => { if (!document.hidden && !inFlight.current) void load() }
    const timer = working ? window.setInterval(visible, 3100) : undefined
    document.addEventListener('visibilitychange', visible)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', visible)
    }
  }, [load, working])
  function updated(next: Run, created = false) {
    setComposing(false)
    // A newly created run is always the first entry. Continuing a paused run
    // preserves its original chronological position.
    if (created) setHistory({offset: 0, page: {items: [next], total: 1,
      busy_id: isWorking(next) ? next.id : null, busy_offset: isWorking(next) ? 0 : null}})
    else setHistory(prev => prev && {...prev, page: {...prev.page,
      items: prev.page.items.map(item => item.id === next.id ? next : item)}})
    setSelected(next.id)
    void load(created ? 0 : position.current, next.id)
  }
  const run = runs?.find(item => item.id === selected) ?? runs?.find(isWorking) ?? runs?.[0]
  if (error) return <Alert tone="bad">{error}{' '}<button className="inline-link" onClick={() => void load()}><RefreshCw size={13} /> {t('重试', 'Retry')}</button></Alert>
  if (!history) return <div className="row hint"><Spinner />{t('正在读取协作记录…', 'Loading team history…')}</div>
  if (!run || (!state.offline_preview && composing && !working)) return <Composer key={project.id} onStart={next => updated(next, true)} cancel={run ? () => toggleComposer(false) : undefined} />
  return <RunPanel key={run.id} run={run} page={history.page} offset={history.offset} goTo={load}
    selectRun={setSelected} onUpdated={updated} newRun={() => toggleComposer(true)} />
}

