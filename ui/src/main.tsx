import { Component, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArchiveRestore, ArrowRightLeft, Check, ChevronDown, CircleCheck, CirclePause,
  Clock3, FolderOpen, Info, LayoutGrid, Languages, Plus, RefreshCw, Settings2, ShieldCheck, X,
} from 'lucide-react'
import { api } from './api'
import type { Profile, State } from './api'
import { AppContext, agentAvailable, profileKey, profileName, projectProfile, readableError, useApp, useOperation } from './app-context'
import type { Location, Page, TeamDraft } from './app-context'
import { LanguageContext, useLanguage } from './locale'
import { Alert, Brand, Empty, HistoryLocation, Modal, Select, Spinner } from './shared'
import { Overview, Welcome } from './overview'
import { Timeline } from './timeline'
import { Recovery } from './recovery'
import { Settings } from './settings'
import './base.css'
import './layout.css'
import './workspace.css'

function NewProject({ path, onPath, onClose, onProtected }: {
  path: string, onPath: (path: string) => void, onClose: () => void
  onProtected: (id: string, message: string) => void
}) {
  const { state, refresh } = useApp()
  const { t } = useLanguage()
  const op = useOperation()
  const [agentKey, setAgentKey] = useState('')
  const [showSources, setShowSources] = useState(false)
  const [saving, setSaving] = useState(false)
  const valid = (p: Profile) => Boolean(p.profile)
    || !state.agents.some(a => a.id === p.id && a.default_profile_valid === false)
  const defaults = state.profiles.filter(p => !p.profile && valid(p))
  const recommended = defaults.find(p => agentAvailable(state, p.id)) ?? defaults[0]
  // Never reinterpret a deliberate selection as permission to use another account.
  const chosen = agentKey ? state.profiles.find(p => profileKey(p) === agentKey && valid(p)) : recommended
  const detected = state.agents.some(a => a.available)
  const showPicker = detected || state.profiles.some(p => p.profile) || showSources || !!agentKey || !chosen
  const start = () => op.run(async () => {
    if (!path || !chosen) return
    setSaving(true)
    // The desktop consumes the selection before the service tries to save.
    const project = await api.protect({ root: path, agent: chosen.id, profile: chosen.profile, profile_label: chosen.label })
      .catch(error => { setSaving(false); onPath(''); throw error })
    await refresh()
    onClose()
    onProtected(project.id, project.latest?.files === 0 ? t('已开始监控，暂时没有可恢复的文件。', 'Watching for changes. No recoverable files yet.')
      : t('保护已开启，正在记录工程变化。', 'Protection is on. Project changes will be recorded.'))
  })
  const changePath = () => op.run(async () => {
    const next = await api.chooseFolder()
    if (next) onPath(next)
  })
  return <Modal title={t('保护新工程', 'Protect a project')} onClose={onClose} busy={op.busy} footer={<>
    <span role="status" className="protection-progress hint" data-testid="protection-progress">
      {saving && <span className="row"><Spinner />{state.projects.length
        ? t('正在保存工程版本…', 'Saving a project version…')
        : t('正在保存第一个版本…', 'Saving the first version…')}</span>}
    </span>
    <button className="button" onClick={onClose} disabled={op.busy}>{t('取消', 'Cancel')}</button>
    <button className="button primary" onClick={start} disabled={op.busy || !path || !chosen} data-testid="protect-start">
      <ShieldCheck size={17} />{t('开始保护', 'Start protection')}
    </button>
  </>}>
    {path ? <div className="picked-path">
      <FolderOpen size={23} />
      <div className="grow break">
        <strong>{path.split(/[\\/]/).filter(Boolean).pop() || path}</strong>
        <div className="hint">{path}</div>
      </div>
      <button className="text-button compact" disabled={op.busy} onClick={changePath}>{t('更换', 'Change')}</button>
    </div> : <div className="row wrap">
      <button type="button" className="button" disabled={op.busy} onClick={changePath} data-testid="project-reselect">
        <FolderOpen size={16} />{t('重新选择工程文件夹', 'Choose project folder again')}
      </button>
      <p className="hint">{t('选好后，核对目录再点“开始保护”。', 'Check the folder, then select Start protection.')}</p>
    </div>}
    <div className="setup-points">
      <p><Check size={16} />{t('自动记录文件变化，并在本机保存可恢复的版本。', 'Save recoverable versions locally as your files change.')}</p>
      <p><Check size={16} />{t('自动跳过常见凭据、依赖目录和超出限制的文件。', 'Skip common credentials, dependency folders and oversized files.')}</p>
      <p><Check size={16} />{t('会话记录由你单独选择。此操作不会启动代理。', 'Session logs are opt-in. No agent starts at this step.')}</p>
    </div>
    {!detected && chosen && <Alert tone="plain">
      <span data-testid="file-only-source">{t(
        `本机暂未检测到编程代理，仍可保护文件。记录来源为 ${profileName(chosen)}，不会启动它。以后可用“添加工程”重选同一文件夹和其他代理，记录分开保存。`,
        `No coding agents detected. Files can still be protected. Records are grouped under ${profileName(chosen)} without launching it. Later, use Add project with this folder and a different agent for a separate history.`
      )}</span>{' '}
      {!showPicker && <button type="button" className="inline-link" disabled={op.busy} onClick={() => setShowSources(true)}
        data-testid="choose-source">{t('更换来源', 'Change source')}</button>}
    </Alert>}
    {showPicker && <label className="field">
      {t('常用编程代理', 'Preferred coding agent')}
      <Select value={chosen ? profileKey(chosen) : ''} label={t('常用编程代理', 'Preferred coding agent')} disabled={op.busy}
        onChange={setAgentKey}>
        {!chosen && <option disabled value="">{t('选择可用环境', 'Choose an available environment')}</option>}
        {state.profiles.map(p => <option key={profileKey(p)} value={profileKey(p)} disabled={!valid(p)}>
          {profileName(p)}{p.id === 'antigravity' && t(' · 实验性', ' · Experimental')}{!valid(p) ? t(' · 请检查目录', ' · Check folder') : agentAvailable(state, p.id, p.profile) ? '' : state.blocked_agents.includes(p.id) ? t(' · 仅本地', ' · Local only') : t(' · 未检测到', ' · Not detected')}
        </option>)}
      </Select>
      <span className="hint">{chosen?.id === 'antigravity' && state.offline_preview
        ? t('反重力在此预览版中仅用于区分工程记录和准备交接材料。不能启动代理或读取原会话。',
          'This preview can group records under Antigravity CLI and prepare a handoff. It cannot start the agent or read its sessions.')
        : chosen?.id === 'antigravity'
        ? t('反重力命令行工具 Antigravity CLI（agy）支持协作与摘要交接，暂不读取或恢复原会话。它与桌面编辑器、Gemini CLI 分开安装。',
          'Antigravity CLI (agy) supports team runs and summary handoffs. It is separate from the desktop editor and Gemini CLI. Blackbox cannot read or resume its past sessions.')
        : t('独立账号可先在设置中添加，再选择对应环境。', 'For a separate account, add its environment in Settings first.')}</span>
    </label>}
    {!chosen && <Alert tone="bad">{t('原环境不可用。请选择其他可用环境，或在设置里添加本机账号目录。', 'The original environment is unavailable. Select another one or add a local account folder in Settings.')}</Alert>}
    {op.error && <Alert tone="bad">{op.error}</Alert>}
  </Modal>
}

function Sidebar({ page, stale, missing }: { page: Page; stale: boolean; missing: boolean }) {
  const { state, project, go, selectProject, addProject } = useApp()
  const { t } = useLanguage()
  const projects = state.projects.filter(p => !p.archived)
  const active = projects.filter(p => p.active && p.last_saved && !p.error && p.latest?.files !== 0).length
  const starting = projects.some(p => p.active && !p.last_saved && !p.error)
  const needsCheck = (p: typeof projects[number]) => !!p.error || !!p.session_error || p.session_partial || (p.active && p.latest?.files === 0)
  const issues = projects.filter(needsCheck).length
  const attention = stale || missing || issues > 0
  const sessionOnly = issues === 1 && project && (project.session_error || project.session_partial) && !project.error && project.active
    && project.last_saved && project.latest?.files !== 0
  const localOnly = !state.agents.some(agent => agent.available)
  const labelFor = (p: typeof projects[number]) => localOnly && !p.profile && !p.session_linked
    ? t('仅保护文件 · ', 'Files only · ') + profileName(projectProfile(p)) : profileName(projectProfile(p))
  const links = [
    { page: 'overview', icon: LayoutGrid, label: t('工程总览', 'Overview') },
    { page: 'timeline', icon: Clock3, label: t('时间线', 'Timeline') },
    { page: 'recovery', icon: ArrowRightLeft, label: t('恢复与交接', 'Recovery & handoff') },
    { page: 'settings', icon: Settings2, label: t('设置', 'Settings') },
  ] as const
  return <aside className="sidebar" aria-label={t('工程和导航', 'Projects and navigation')}>
    <Brand />
    {(project || missing) && <div className="project-switcher">
      <div className="switch-field">
        <FolderOpen size={17} />
        <div className="clip">
          <strong className="clip">{project?.name ?? t('工程待确认', 'Project unconfirmed')}</strong>
          <span className="clip">{project ? labelFor(project) : t('切换工程', 'Switch project')}</span>
        </div>
        <ChevronDown size={15} />
        <select aria-label={t('切换工程', 'Switch project')} aria-describedby={attention ? 'project-status' : undefined}
          value={project?.id ?? ''} onChange={e => selectProject(e.target.value)} disabled={!projects.length}
          title={project?.root}>
          {!project && <option disabled value="">{t('工程待确认', 'Project unconfirmed')}</option>}
          {projects.map(p => <option key={p.id} value={p.id}>
            {p.session_error ? t('会话需检查 · ', 'Check session · ')
              : p.session_partial ? t('部分会话 · ', 'Partial session · ')
              : needsCheck(p) && t('需检查 · ', 'Needs attention · ')}{p.name} · {labelFor(p)} · {p.root}
          </option>)}
        </select>
      </div>
      <button className="rail-add" onClick={addProject} data-testid="add-project">
        <Plus size={16} />{t('添加工程', 'Add project')}
      </button>
    </div>}
    <nav aria-label={t('主导航', 'Main navigation')}>
      {links.map(({ page: dest, icon: Icon, label }) => <button key={dest}
        data-testid={'nav-' + dest} aria-current={dest === page ? 'page' : undefined}
        onClick={() => go({ page: dest })}>
        <Icon size={18} strokeWidth={1.85} />{label}
      </button>)}
    </nav>
    <div className={'rail-status' + (attention ? ' has-issues' : '')}>
      <span className={'rail-status-mark ' + (attention ? 'attention' : active ? 'running' : '')}>
        {attention ? <Info /> : active ? <ShieldCheck /> : <CirclePause />}
      </span>
      <div className="grow">
        <strong id="project-status" role="status">{stale || missing ? t('保护状态待确认', 'Protection unconfirmed')
          : sessionOnly && !project?.session_error ? t('文件保护中 · 会话仅部分收录', 'Files protected · Partial session')
          : sessionOnly ? t('文件保护中 · 会话需检查', 'Files protected · Check session')
          : issues ? t(`${issues} 个工程需检查`, issues === 1 ? '1 needs attention' : `${issues} need attention`)
          : starting ? t('正在首次保存', 'Saving first version')
          : active ? t(`正在保护 ${active} 个工程`, `${active} protected`)
            : projects.length ? t('保护已暂停', 'Protection paused') : t('等待添加工程', 'No projects yet')}</strong>
        <span>{t('数据保存在本机', 'Stored on this device')}</span>
      </div>
    </div>
  </aside>
}

function CurrentPage({ location, stale }: { location: Location; stale: boolean }) {
  const { project, addProject, state } = useApp()
  const { t } = useLanguage()
  if (location.page === 'settings') return <Settings />
  if (!project) {
    if (location.page === 'overview') return <Welcome />
    return <div className="stack">
      {location.page === 'recovery' && <HistoryLocation state={state} />}
      <div className="card"><Empty icon={location.page === 'timeline' ? Clock3 : ArchiveRestore}
        title={t('先选择要保护的工程', 'Choose a project first')} action={
          <button className="button primary" onClick={addProject}><FolderOpen size={17} />{t('选择工程文件夹', 'Choose project folder')}</button>
        }>
        {location.page === 'timeline' ? t('保存后的工程版本和关键事件会显示在这里。', 'Saved versions and events will appear here.')
          : t('开始保护后，你可以恢复文件、整理上下文或交接给其他代理。', 'Protect a project to recover files and hand off its context.')}
      </Empty></div>
    </div>
  }
  switch (location.page) {
    case 'timeline': return <Timeline initialSnapshot={location.snapshot} />
    case 'recovery': return <Recovery initialMode={location.mode ?? 'recover'} />
    case 'overview': return <Overview initialRun={location.run} stale={stale} />
  }
}

const blankDraft: TeamDraft = { goal: '', selection: null, composing: false }
const settingsOwner = Symbol('settings')
type Notice = { owner: string | typeof settingsOwner | undefined; message: string }

function Workspace({ state, refresh, fault }: { state: State, refresh: (rescan?: boolean) => Promise<void>, fault: string }) {
  const { t, language } = useLanguage()
  const [selection, setSelection] = useState({ id: '', opened: false })
  const [location, setLocation] = useState<Location>({ page: 'overview' })
  const [toast, setToast] = useState<Notice>()
  // null closes the dialog. An empty selection keeps the other choices intact.
  const [folder, setFolder] = useState<string | null>(null)
  const op = useOperation()
  const projects = state.projects.filter(p => !p.archived)
  const stale = !!fault
  // Pin even the first project by ID. Only an explicit archive of a previously
  // open project allows a fallback. A delayed or incomplete list never does.
  const archived = selection.opened && state.projects.some(p => p.id === selection.id && p.archived)
  const project = selection.id && !archived ? projects.find(p => p.id === selection.id) : projects[0]
  const missing = !!selection.id && !archived && !project
  useLayoutEffect(() => {
    if (!stale && !missing && (archived || (project && !selection.opened))) {
      setSelection({ id: project?.id ?? '', opened: !!project })
    }
  }, [stale, missing, archived, project?.id, selection.opened])
  // Unsubmitted text and account selections belong to one project. Keep them
  // in this window only, never in localStorage, the project or the IPC history.
  const [drafts, setDrafts] = useState(() => new Map<string, TeamDraft>())
  const teamDraft = project ? drafts.get(project.id) ?? blankDraft : blankDraft
  function saveTeamDraft(next: TeamDraft | null) {
    if (!project) return
    const id = project.id
    setDrafts(previous => {
      // A delayed launch response must not clear a newer edit after navigation.
      if (!next && (previous.get(id) ?? blankDraft) !== teamDraft) return previous
      const updated = new Map(previous)
      if (next) updated.set(id, next)
      else updated.delete(id)
      return updated
    })
  }
  useEffect(() => {
    const closed = new Set(state.projects.filter(item => item.archived).map(item => item.id))
    if (!closed.size) return
    setDrafts(previous => {
      if (!Array.from(previous.keys()).some(id => closed.has(id))) return previous
      return new Map(Array.from(previous).filter(([id]) => !closed.has(id)))
    })
  }, [state.projects])
  const main = useRef<HTMLElement>(null)
  const pageHeading = useRef<HTMLHeadingElement>(null)
  const initialized = useRef(false)
  // Each visit owns its callbacks. A late reply from A must neither replace
  // B's message nor reappear when the user switches back to A.
  // Settings can manage a project other than the one in the sidebar.
  const owner = location.page === 'settings' ? settingsOwner : project?.id
  const visit = useMemo<Pick<Notice, 'owner'>>(() => ({ owner }), [owner])
  const currentVisit = useRef(visit)
  useLayoutEffect(() => {
    currentVisit.current = visit
    if (toast && (stale || missing || toast.owner !== visit.owner)) setToast(undefined)
  }, [visit, stale, missing, toast])
  const notify = useCallback((message: string) => {
    if (currentVisit.current === visit) setToast({ owner: visit.owner, message })
  }, [visit])
  const selectProject = useCallback((id: string) => {
    setSelection({ id, opened: false })
    setLocation({ page: 'overview' })
  }, [])
  const addProject = () => op.run(async () => {
    const choice = await api.chooseFolder()
    if (choice) setFolder(choice)
  })
  const acknowledge = () => op.run(async () => { await api.acknowledge(); await refresh() })
  const toggleLanguage = () => op.run(async () => {
    await api.settings({ language: language === 'zh' ? 'en' : 'zh' })
    await refresh()
  })
  useEffect(() => {
    if (!toast) return
    const timer = window.setTimeout(() => setToast(current => current === toast ? undefined : current), 5200)
    return () => window.clearTimeout(timer)
  }, [toast])
  useEffect(() => {
    main.current?.scrollTo({ top: 0 })
    if (initialized.current && !document.querySelector('dialog[open]')) {
      const agents = location.focus === 'agents' && main.current?.querySelector<HTMLElement>('#agent-settings h2')
      if (agents) {
        agents.focus({ preventScroll: true })
        agents.closest('section')?.scrollIntoView({ block: 'start' })
      } else pageHeading.current?.focus({ preventScroll: true })
    }
    initialized.current = true
    op.clear()
  }, [location, project?.id, op.clear])
  const pageTitle = {
    overview: t('工程总览', 'Overview'),
    timeline: t('工程时间线', 'Project timeline'),
    recovery: t('恢复与交接', 'Recovery & handoff'),
    settings: t('设置', 'Settings'),
  }[location.page]
  return <AppContext.Provider value={{ state, project, go: setLocation, refresh, notify, addProject, selectProject,
    focus: location.focus, teamDraft, saveTeamDraft }}>
    <div className="shell">
      <Sidebar page={location.page} stale={stale} missing={missing} />
      <main className="page-scroll" ref={main}>
        <div className="page">
          <header className="page-head">
            <h1 ref={pageHeading} tabIndex={-1}>{pageTitle}</h1>
            <button className="text-button locale-toggle" onClick={toggleLanguage} disabled={op.busy} data-testid="locale-toggle"
              aria-label={t('切换到英文', 'Switch to Chinese')}>
              <Languages size={16} />{t('English', '中文')}
            </button>
          </header>
          {(stale || missing) && <Alert tone="bad">
            <span data-testid="state-unconfirmed">{missing
              ? t('暂时无法核对所选工程。请重试刷新，无需重复添加。', 'The selected project could not be verified. Retry the refresh without adding it again.')
              : t('保护状态待确认。这里显示的是上次的信息。', 'Protection is unconfirmed. You’re seeing the last known information.')}</span>
            {fault && <p>{fault}</p>}
            <button className="inline-link" data-testid="retry-state" disabled={op.busy}
              onClick={() => op.run(() => refresh())}><RefreshCw size={13} /> {t('重试刷新', 'Retry refresh')}</button>
          </Alert>}
          {op.error && <Alert tone="bad">{op.error}</Alert>}
          {state.interrupted && <div className="interrupted">
            <Alert>{t('上次未正常退出。已读取保存的记录，请检查中断的协作任务。', 'The last session ended unexpectedly. Saved records are available. Check any interrupted runs.')}</Alert>
            <button className="text-button" onClick={acknowledge} disabled={op.busy}>{t('知道了', 'Dismiss')}</button>
          </div>}
          {(!missing || location.page === 'settings') && <CurrentPage location={location} stale={stale}
            key={[project?.id, location.page, location.mode, location.run, location.snapshot].join(':')} />}
        </div>
      </main>
      {!stale && !missing && toast && toast.owner === owner && <div className="toast" role="status">
        <CircleCheck size={18} /><span>{toast.message}</span>
        <button aria-label={t('关闭提示', 'Dismiss message')} onClick={() => setToast(undefined)}><X size={16} /></button>
      </div>}
      {folder !== null && <NewProject path={folder} onPath={setFolder}
        onProtected={(id, message) => { selectProject(id); setToast({ owner: id, message }) }}
        onClose={() => { void api.forgetSelection('project'); setFolder(null) }} />}
    </div>
  </AppContext.Provider>
}

function App() {
  const [state, setState] = useState<State>()
  const [fault, setFault] = useState('')
  const newest = useRef(0)
  const inFlight = useRef(0)
  const language = state?.language ?? 'zh'
  const refresh = useCallback(async (rescan = false) => {
    const ticket = ++newest.current
    inFlight.current += 1
    try {
      const value = await api.state(rescan)
      if (ticket === newest.current) {
        setState(value)
        setFault('')
      }
    } catch (e) {
      if (ticket === newest.current) setFault(readableError(e, (zh, en) => language === 'zh' ? zh : en))
    } finally {
      inFlight.current -= 1
    }
  }, [language])
  useEffect(() => {
    const tick = () => { if (!document.hidden && !inFlight.current) void refresh() }
    void refresh()
    const timer = window.setInterval(tick, 4000)
    document.addEventListener('visibilitychange', tick)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [refresh])
  useEffect(() => { document.documentElement.lang = language === 'zh' ? 'zh-CN' : 'en' }, [language])
  return <LanguageContext.Provider value={language}>
    {state ? <Workspace state={state} refresh={refresh} fault={fault} />
      : <div className="loading-page">
        <Brand />
        {fault ? <>
          <Alert tone="bad">{fault}</Alert>
          <button className="button" onClick={() => refresh()}><RefreshCw size={16} />重试 / Retry</button>
        </> : <Spinner size={24} />}
      </div>}
  </LanguageContext.Provider>
}

class AppErrorBoundary extends Component<{children: ReactNode}, {failed: boolean}> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() {
    if (!this.state.failed) return this.props.children
    return <div className="loading-page">
      <Brand />
      <p>界面加载失败，请重新载入。<br />The interface could not load. Please reload.</p>
      <button className="button" onClick={() => window.location.reload()}><RefreshCw size={16} />重新载入 / Reload</button>
    </div>
  }
}

createRoot(document.getElementById('root')!).render(<AppErrorBoundary><App /></AppErrorBoundary>)

