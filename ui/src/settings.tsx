import { useState } from 'react'
import { Archive, ArchiveRestore, ChevronRight, FolderOpen, Languages, Plus, RefreshCw, ShieldCheck, Trash2 } from 'lucide-react'
import { api } from './api'
import type { AgentId, Profile, Project, Settings as Preferences } from './api'
import { profileName, projectProfile, suggestedTeam, useApp, useOperation } from './app-context'
import { agentName, useLanguage } from './locale'
import { AgentMark, Alert, Badge, Confirm, HistoryLocation, Modal, Select, Spinner } from './shared'

function Switch({ checked, onChange, disabled, label, id, description }: {
  checked: boolean; onChange: (next: boolean) => void; disabled: boolean; label: string; id: string; description?: string
}) {
  return <button className="switch" role="switch" aria-checked={checked} aria-label={label} data-testid={id}
    aria-describedby={description} disabled={disabled} onClick={() => onChange(!checked)}><span /></button>
}

function PreferencesPanel() {
  const { state, refresh } = useApp()
  const { t, language } = useLanguage()
  const op = useOperation()
  const save = (fields: Preferences) => op.run(async () => { await api.settings(fields); await refresh() })
  const login = t('登录系统时启动', 'Open at sign-in')
  const startupAvailable = !state.portable && state.autostart_supported === true
  const startupNote = state.portable ? 'portable-startup-note' : 'startup-note'
  const tray = t('关闭窗口后继续保护', 'Keep protecting after closing the window')
  return <section className="card settings-group">
    <div className="setting-row">
      <div className="row grow"><Languages size={18} /><strong>{t('界面语言', 'Language')}</strong></div>
      <Select value={language} label={t('界面语言', 'Language')} onChange={value => save({ language: value === 'en' ? 'en' : 'zh' })} disabled={op.busy}>
        <option value="zh">简体中文</option><option value="en">English</option>
      </Select>
    </div>
    <div className="setting-row">
      <div className="grow"><strong>{tray}</strong>
        <p className="hint">{state.tray
          ? t('从系统托盘重新打开或完全退出。', 'Reopen or quit from the system tray.')
          : t('关闭窗口将退出软件，停止自动保护。', 'Closing the window quits the app and stops automatic protection.')}</p>
      </div>
      <Switch id="tray-toggle" checked={state.tray} label={tray} disabled={op.busy} onChange={value => save({tray:value})} />
    </div>
    <div className="setting-row">
      <div className="grow">
        <strong>{login}</strong>
        {!startupAvailable && <p className="hint" id={startupNote}>{state.portable
          ? t('便携版需要手动启动。仍可使用系统托盘在关闭窗口后继续保护。',
            'Start the portable app manually. You can still keep protection running in the system tray.')
          : state.autostart_issue
            ? t('无法确认登录启动状态。请在 Windows“启动应用”中检查。', 'Check Windows Startup Apps. The sign-in setting could not be verified.')
            : t('目前只有 Windows 安装版支持登录启动。', 'Launch at sign-in is available in the installed Windows app.')}</p>}
      </div>
      <Switch id="startup-toggle" checked={startupAvailable && state.autostart} label={login}
        description={startupAvailable ? undefined : startupNote}
        disabled={op.busy || !startupAvailable} onChange={value => save({autostart:value})} />
    </div>
    {op.error && <Alert tone="bad">{op.error}</Alert>}
  </section>
}

function AddProfile({ onClose }: { onClose: () => void }) {
  const { state, refresh, notify } = useApp()
  const { t } = useLanguage()
  const op = useOperation()
  const configurable = state.agents.filter(item => item.id !== 'antigravity')
  const [agent, setAgent] = useState<AgentId>(configurable[0]?.id ?? 'codex')
  const [label, setLabel] = useState('')
  const [path, setPath] = useState<string | null>('')
  const browse = () => op.run(async () => {
    const choice = await api.chooseFolder('profile')
    if (choice) setPath(choice)
  })
  const add = () => op.run(async () => {
    if (!path) return
    await api.addProfile(agent, label.trim(), path).catch(error => {
      setPath(null)
      throw error
    })
    await refresh()
    notify(t('已添加独立环境。', 'Separate environment added.'))
    onClose()
  })
  return <Modal title={t('添加独立环境', 'Add a separate environment')} busy={op.busy} onClose={onClose} footer={<>
    <button className="button" disabled={op.busy} onClick={onClose}>{t('取消', 'Cancel')}</button>
    <button className="button primary" disabled={op.busy || !label.trim() || !path} onClick={add}>
      {op.busy ? <Spinner /> : <Plus size={16} />}{t('添加', 'Add')}
    </button>
  </>}>
    <p>{t('选择已登录的代理配置目录。只登记位置和名称，不会复制登录凭据。', 'Select an existing signed-in agent configuration folder. Only the name and location are registered. Credentials stay in place.')}</p>
    <label className="field">{t('编程代理', 'Coding agent')}
      <Select label={t('编程代理', 'Coding agent')} value={agent}
        onChange={value => { setAgent(value as typeof agent); setPath('') }} disabled={op.busy}>
        {configurable.map(item => <option key={item.id} value={item.id}>{agentName(item.id)}</option>)}
      </Select>
    </label>
    <label className="field">{t('环境名称', 'Environment name')}
      <input value={label} onChange={e => setLabel(e.target.value)} placeholder={t('例如，工作账号', 'For example, Work')} maxLength={60} />
    </label>
    <p className="hint">{agent === 'gemini'
      ? t('请选择包含 .gemini 子目录的账号主目录。', 'Choose the account home folder containing the .gemini subfolder.')
      : agent === 'codex'
        ? t('选择此账号的 Codex 配置目录，通常是 .codex。', 'Select this account’s Codex configuration folder, usually .codex.')
        : t('选择此账号的 Claude Code 配置目录，通常是 .claude。', 'Select this account’s Claude Code configuration folder, usually .claude.')}</p>
    <div className="row wrap">
      <button className="button" onClick={browse} disabled={op.busy} data-testid={path === null ? 'profile-reselect' : undefined}>
        <FolderOpen size={16} />{path === null ? t('重新选择配置目录', 'Choose configuration folder again') : t('选择配置目录', 'Choose configuration folder')}
      </button>
      {path && <span className="hint break">{path}</span>}
    </div>
    {op.error && <Alert tone="bad">{op.error}</Alert>}
  </Modal>
}

function Agents() {
  const { state, refresh, notify, focus, go, project, teamDraft, saveTeamDraft } = useApp()
  const { t } = useLanguage()
  const op = useOperation()
  const [adding, setAdding] = useState(false)
  const [removing, setRemoving] = useState<Profile>()
  const custom = state.profiles.filter(p => p.profile)
  const setAllowed = (id: AgentId, allowed: boolean) => op.run(async () => {
    // Entering Settings from the sidebar can bypass the composer's Manage
    // button. A new launch permission is not consent to join this team.
    if (allowed && project && teamDraft.selection === null) {
      saveTeamDraft({ ...teamDraft, selection: suggestedTeam(state, project) })
    }
    const blocked = new Set(state.blocked_agents)
    if (allowed) blocked.delete(id)
    else blocked.add(id)
    await api.settings({ blocked_agents: Array.from(blocked) })
    await refresh()
  })
  const remove = () => op.run(async () => {
    if (!removing?.profile) return
    await api.removeProfile(removing.id, removing.profile)
    await refresh()
    setRemoving(undefined)
    notify(t('已从列表中移除环境。', 'Removed the environment from this list.'))
  })
  return <section className="card settings-group" id="agent-settings">
    <div className="card-head">
      <h2 tabIndex={-1}>{t('编程代理', 'Coding agents')}</h2>
      <div className="actions">
        <button className="text-button compact" disabled={op.busy} onClick={() => op.run(() => refresh(true))}>
          {op.busy ? <Spinner size={14} /> : <RefreshCw size={14} />}{t('刷新', 'Refresh')}
        </button>
        {focus === 'agents' && project && <button className="button compact" data-testid="back-to-team"
          disabled={op.busy} onClick={() => go({ page: 'overview', focus: 'team' })}>
          {t('返回协作', 'Back to team')}<ChevronRight size={15} />
        </button>}
      </div>
    </div>
    <p className="hint">{state.offline_preview
      ? t('此预览版可在本机保护文件、恢复版本和导出摘要，无需登录。暂不支持启动代理。',
        'Protect files, restore versions and export summaries locally without signing in. This preview cannot launch agents.')
      : focus === 'agents'
      ? t('打开开关后返回协作，选中要加入的代理。打开开关不会启动任务。', 'Enable an agent, then return to your team to select it. These switches do not start a run.')
      : t('开关控制本软件能否启动该代理。关闭后仍可保护文件、查看本地会话和导出摘要。', 'Allow this app to launch each agent. File protection, local session history and exports work even when launches are disabled.')}</p>
    {state.agents.map(agent => <div className="setting-row" key={agent.id}>
      <AgentMark id={agent.id} />
      <div className="grow">
        <strong>{agentName(agent.id)}{agent.id === 'antigravity' && t(' · 实验性', ' · Experimental')}</strong>
        {(!state.offline_preview || agent.path) && <p className="hint clip" title={agent.path ?? undefined}>
          {state.offline_preview ? agent.path
            : agent.available ? agent.path ?? t('可在本机启动', 'Available locally')
            : t('请从官方渠道安装并登录，然后刷新。', 'Install from the provider, sign in and refresh.')}
        </p>}
        {agent.id === 'antigravity' && <p className="hint">{state.offline_preview
          ? t('暂不读取原会话，也不支持独立账号环境。', 'Session logs and separate profiles are unavailable.')
          : agent.available
          ? t('与 Gemini CLI 分开授权。支持协作与交接，暂不支持原会话或独立账号环境。', 'Authorized separately from Gemini CLI. Supports collaboration and handoff. Native sessions and separate profiles are unavailable.')
          : t('这里需要 Antigravity CLI（agy）。仅安装桌面编辑器或 Gemini CLI 还不够。', 'This requires Antigravity CLI (agy), installed separately from the desktop editor and Gemini CLI.')}</p>}
        {!state.offline_preview && agent.id === 'antigravity' && agent.available && <p className="hint">
          {t('未指定模型时，由 Antigravity CLI 自行选择，可能使用 Gemini 以外的模型。',
            'Without an explicit model, Antigravity CLI chooses one. It may use a model other than Gemini.')}
        </p>}
        {!state.offline_preview && agent.id === 'antigravity' && state.agy_guard && <p className="hint" data-testid="agy-guard">
          {t('启动前核对指定代理出口。核对失败时不会启动。此检查仅在启动时进行。',
            'A required proxy check runs before each launch. If verification fails, this agent stays stopped. The check is not continuous.')}
        </p>}
      </div>
      <Badge tone={!state.offline_preview && agent.available && !state.blocked_agents.includes(agent.id) ? 'good' : 'plain'}>
        {agent.available ? (state.offline_preview || state.blocked_agents.includes(agent.id) ? t('启动关闭', 'Launch disabled') : t('允许启动', 'Launch allowed')) : t('未检测到', 'Not detected')}
      </Badge>
      <Switch id={'launch-' + agent.id} checked={!state.offline_preview && !state.blocked_agents.includes(agent.id) && agent.available} label={t('允许启动 ', 'Allow launching ') + agentName(agent.id)}
        disabled={op.busy || !agent.available || state.offline_preview === true} onChange={allowed => setAllowed(agent.id, allowed)} />
    </div>)}
    <details className="settings-details" open={custom.length > 0}>
      <summary>{t('多账号与独立环境', 'Multiple accounts & environments')}</summary>
      <p className="hint">{t('每个工程和环境单独保留记录。只有明确授权的协作与交接会共享材料。', 'Project and environment records are separated. Only authorized collaboration and handoffs share context.')}</p>
      {custom.map(p => <div className="setting-row" key={p.id + p.profile}>
        <AgentMark id={p.id} small />
        <div className="grow"><strong>{profileName(p)}</strong><p className="hint clip" title={p.profile ?? undefined}>{p.profile}</p></div>
        <button className="icon-button" aria-label={t('移除环境', 'Remove environment') + ' ' + p.label}
          onClick={() => { op.clear(); setRemoving(p) }}><Trash2 size={16} /></button>
      </div>)}
      <button className="button compact" onClick={() => setAdding(true)}><Plus size={15} />{t('添加独立环境', 'Add environment')}</button>
    </details>
    {op.error && !removing && <Alert tone="bad">{op.error}</Alert>}
    {adding && <AddProfile onClose={() => { void api.forgetSelection('profile'); setAdding(false) }} />}
    {removing && <Confirm title={t('从列表移除此环境？', 'Remove this environment?')} onConfirm={remove}
      confirm={t('移除环境', 'Remove')} busy={op.busy} error={op.error} onClose={() => { op.clear(); setRemoving(undefined) }}>
      <p className="break">{profileName(removing)} · {removing.profile}</p>
      <p>{t('只移除本软件中的登记。原有账号和配置目录会保留。', 'Only the registration is removed. Your account and configuration folder are preserved.')}</p>
    </Confirm>}
  </section>
}

function Projects() {
  const { state, refresh, selectProject, notify } = useApp()
  const { t } = useLanguage()
  const op = useOperation()
  const [archiving, setArchiving] = useState<Project>()
  if (!state.projects.length) return null
  const archive = () => op.run(async () => {
    if (!archiving) return
    await api.archive(archiving.id)
    await refresh()
    setArchiving(undefined)
    notify(t('已停止监控并归档工程。', 'Monitoring stopped. Project archived.'))
  })
  const unarchive = (project: Project) => op.run(async () => {
    const item = await api.unarchive(project.id)
    await refresh()
    selectProject(item.id)
  })
  return <section className="card settings-group">
    <h2>{t('工程管理', 'Manage projects')}</h2>
    {state.projects.map(item => <div className="setting-row" key={item.id}>
      <div className="grow">
        <strong className="break">{item.name}</strong>
        <p className="hint break">{profileName(projectProfile(item))} · {item.root}</p>
      </div>
      {item.archived
        ? <button className="button compact" disabled={op.busy} onClick={() => unarchive(item)} data-testid="project-unarchive"><ArchiveRestore size={15} />{t('取消归档', 'Unarchive')}</button>
        : <button className="text-button compact" disabled={op.busy} onClick={() => { op.clear(); setArchiving(item) }} data-testid="project-archive">
          <Archive size={15} />{t('归档', 'Archive')}
        </button>}
    </div>)}
    {op.error && !archiving && <Alert tone="bad">{op.error}</Alert>}
    {archiving && <Confirm title={t('停止保护并归档？', 'Stop protection and archive?')} onConfirm={archive}
      onClose={() => { op.clear(); setArchiving(undefined) }} busy={op.busy} error={op.error} confirm={t('停止并归档', 'Stop and archive')}>
      <p className="break"><strong>{archiving.name}</strong> · {archiving.root}</p>
      <p>{t('工程文件和已保存记录会保留。你可以在设置中取消归档。', 'Your files and saved records will be kept. You can unarchive this project in Settings.')}</p>
    </Confirm>}
  </section>
}

export function Settings() {
  const { state } = useApp()
  const { t } = useLanguage()
  return <div className="stack settings">
    {state.storage_warning && <HistoryLocation state={state} />}
    <PreferencesPanel />
    <Agents />
    <Projects />
    <section className="card settings-group">
      <div className="row"><ShieldCheck size={19} /><h2>{t('隐私和保存范围', 'Privacy & coverage')}</h2></div>
      <p className="hint">{t('保护范围以工程中的源代码和文本为主。常见密钥、二进制文件、依赖和构建目录会被跳过。过滤无法识别所有敏感内容，请在导出或交接前检查。', 'Protection focuses on source and text files. Common secrets, binary files, dependencies and build directories are skipped. Filtering can miss sensitive information. Review content before exporting or sharing.')}</p>
      {!state.storage_warning && <HistoryLocation state={state} />}
      <div className="version-line">Agent Blackbox <ChevronRight size={13} /> {state.version}</div>
    </section>
  </div>
}

