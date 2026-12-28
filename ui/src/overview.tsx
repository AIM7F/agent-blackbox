import {
  ArchiveRestore, ArrowRight, ArrowRightLeft, Camera, CheckCircle2,
  Clock3, FolderOpen, FolderPlus, HardDrive, Info, Pause, Play, ShieldCheck,
} from 'lucide-react'
import { api } from './api'
import { profileName, projectProfile, useApp, useOperation, useProject } from './app-context'
import { agentName, useLanguage } from './locale'
import { AgentMark, Alert, Badge, ProjectArt, Spinner } from './shared'
import { Collaboration } from './collaboration'

export function Welcome() {
  const { state, addProject, go } = useApp()
  const { t } = useLanguage()
  const available = state.agents.filter(agent => agent.available).length
  return <div className="stack welcome">
    <section className="welcome-hero">
      <div className="welcome-copy">
        <h2>{t('保护你的第一个工程', 'Protect your first project')}</h2>
        <p>{t('选择一个文件夹，自动保存文件变化。即使会话丢失，也能找回版本、交接任务，继续工作。',
          'Choose a folder to save changes automatically. Restore a version or hand off your work even if the conversation disappears.')}</p>
        <button className="button big primary" onClick={addProject} data-testid="choose-project">
          <FolderPlus size={19} />{t('选择工程文件夹', 'Choose project folder')}
        </button>
      </div>
      <ProjectArt />
    </section>
    <section className="card padded stack agent-scan">
      <div className="card-head">
        <h2>{t('本机编程代理', 'Coding agents on this device')}</h2>
        <button className="text-button compact" onClick={() => go({ page: 'settings' })}>
          {t('接入说明', 'Connection guide')}<ArrowRight size={15} />
        </button>
      </div>
      <div className={state.agents.length >= 4 ? 'agent-list expanded' : 'agent-list'}>
        {state.agents.map(agent => <div className="agent-row" key={agent.id}>
          <AgentMark id={agent.id} />
          <div className="grow">
            <strong>{agentName(agent.id)}</strong>
            <span className={'availability ' + (agent.available && !state.blocked_agents.includes(agent.id) ? 'found' : '')}>
              {agent.available ? <CheckCircle2 size={13} /> : <span className="status-dot" />}
              <span>{agent.id === 'antigravity' && t('实验性 · ', 'Preview · ')}
                {agent.available ? (state.blocked_agents.includes(agent.id) ? t('已禁用启动', 'Launch disabled') : t('已检测到', 'Detected')) : t('未检测到', 'Not detected')}</span>
            </span>
          </div>
        </div>)}
      </div>
      {!available && <p className="hint">{t('未安装编程代理也可以保护文件和恢复版本。', 'You can protect files and restore versions without installing an agent.')}</p>}
    </section>
    <div className="privacy-line"><HardDrive size={16} />
      {t('记录默认保存在本机。工程保护无需账户或 API 密钥。', 'Records stay on this device. Protection needs no account or API key.')}
    </div>
  </div>
}

export function Overview({ initialRun, stale }: { initialRun?: string; stale: boolean }) {
  const { go, refresh, notify, state } = useApp()
  const project = useProject()
  const { t, time, number } = useLanguage()
  const op = useOperation()
  const toggle = () => op.run(async () => {
    if (project.active) await api.pause(project.id)
    else await api.resume(project.id)
    await refresh()
  })
  const save = () => op.run(async () => {
    const saved = await api.capture(project.id)
    await refresh()
    notify(saved?.files === 0 ? t('版本中没有可恢复的文件。', 'This version contains no recoverable files.')
      : saved ? t('已保存新版本。', 'Version saved.') : t('没有需要保存的新变化。', 'No new changes to save.'))
  })
  const profile = projectProfile(project)
  const localOnly = !project.profile && !project.session_linked && !state.agents.some(agent => agent.available)
  const empty = project.latest?.files === 0
  const status = stale
    ? <Badge tone="warn">{t('保护状态待确认', 'Protection unconfirmed')}</Badge>
    : project.error ? <Badge tone="bad">{t('需要检查', 'Needs attention')}</Badge>
    : project.active && empty ? <Badge tone="warn">{t('未保存文件', 'No files saved')}</Badge>
    : project.active ? (project.last_saved
      ? (project.session_error || project.session_partial)
        ? <Badge tone="warn">{t('文件保护中', 'Files protected')}</Badge>
        : <Badge tone="good">{t('保护中', 'Protected')}</Badge>
      : <Badge tone="working">{t('正在首次保存', 'Saving first version')}</Badge>)
    : <Badge tone="warn">{t('已暂停', 'Paused')}</Badge>
  return <div className="stack">
    <section className="card project-panel">
      <div className="project-primary">
        <div className="row grow">
          {stale ? <Info size={24} /> : <div className="project-shield"><ShieldCheck size={24} /></div>}
          <div className="grow">
            <div className="row">
              <h2 title={project.name} className="clip">{project.name}</h2>
              {status}
            </div>
            <button className="project-path" aria-label={t('打开工程目录', 'Open project folder') + ' ' + project.root}
              onClick={() => op.run(() => api.showProject(project.id))}
              title={project.root} disabled={op.busy}>
              <span className="clip">{project.root}</span><FolderOpen size={14} />
            </button>
          </div>
        </div>
        <div className="actions">
          <button className="button compact" onClick={toggle} disabled={op.busy} data-testid="protection-toggle"
            aria-describedby={project.active ? 'pause-note' : undefined}>
            {project.active ? <Pause size={14} /> : <Play size={14} />}
            {project.active ? t('暂停保护', 'Pause') : t('继续保护', 'Resume protection')}
          </button>
          <button className="button compact" onClick={save} disabled={op.busy} data-testid="manual-save">
            {op.busy ? <Spinner size={14} /> : <Camera size={15} />}{t('保存版本', 'Save version')}
          </button>
        </div>
      </div>
      {op.error && <Alert tone="bad">{op.error}</Alert>}
      {project.error && <Alert tone="bad">{project.error}</Alert>}
      {(project.session_error || project.session_partial) && <Alert>
        <span data-testid="session-warning">{project.session_error
          ? t('会话记录未更新。', 'Session history is out of date. ') + project.session_error
          : t('会话仅部分收录，可能缺少一些记录。', 'Only part of the session was recorded. Some events may be missing.')}</span>{' '}
        <button className="inline-link" data-testid="check-session" onClick={() => go({page:'recovery', mode:'recover'})}>
          {t('检查会话', 'Check session')}
        </button>
      </Alert>}
      {empty && <Alert><span data-testid="empty-coverage">{project.latest?.skipped
        ? t('最新版本没有可恢复的文件。媒体、大文件或被排除的文件请另外备份。',
          'The latest version has no recoverable files. Back up media, large files and excluded items separately.')
        : t('最新版本还没有文件。请在所选文件夹中保存源代码。',
          'There are no files in the latest version. Save a source file in the chosen folder.')}</span></Alert>}
      {project.active ? <p id="pause-note" className="hint">
        {t('暂停只保留到上次成功保存。重要改动请先点“保存版本”。',
          'Pausing keeps only the last saved state. For important changes, choose Save version first.')}
      </p> : <Alert>{t('暂停期间不会自动保存。记录只保留到上次成功保存。协作任务请单独暂停。',
        'Automatic saves are paused. History ends at the last successful save. Pause team runs separately.')}</Alert>}
      <div className="project-detail">
        <div className="project-fact">
          <span>{localOnly ? t(`记录来源 · ${profileName(profile)}`, `Source · ${profileName(profile)}`) : t('常用代理', 'Preferred agent')}</span>
          {localOnly ? <strong>{t('仅保护文件', 'Files only')}</strong> : <div className="row"><AgentMark id={profile.id} small />
            <strong className="clip" title={profileName(profile)}>{profileName(profile)}</strong>
          </div>}
        </div>
        <div className="project-fact">
          <span>{t('上次成功保存', 'Last saved')}</span>
          <strong className="clip" title={time(project.last_saved)}>{time(project.last_saved, true)}</strong>
        </div>
        <button className="project-fact history-link" onClick={() => go({page:'timeline'})}>
          <span>{t('工程版本', 'Project versions')}</span>
          <strong><Clock3 size={15} />{number(project.snapshots)}<ArrowRight size={14} /></strong>
        </button>
      </div>
      {project.latest && project.latest.skipped > 0 && <p className="hint">
        {t(`最近一次保存跳过了 ${number(project.latest.skipped)} 项。`,
          project.latest.skipped === 1 ? 'The last save skipped 1 item. ' : `The last save skipped ${number(project.latest.skipped)} items. `)}
        <button className="inline-link" onClick={() => go({page:'timeline',snapshot:project.latest?.id})}>
          {t('查看保护范围', 'View coverage')}
        </button>
      </p>}
      <div className="quick-actions">
        <button onClick={() => go({page:'recovery', mode:'recover'})} data-testid="quick-recover">
          <ArchiveRestore size={18} />{t('恢复工作', 'Recover work')}<ArrowRight size={15} />
        </button>
        <button onClick={() => go({page:'recovery', mode:'handoff'})} data-testid="quick-handoff">
          <ArrowRightLeft size={18} />{state.offline_preview ? t('准备交接材料', 'Prepare a handoff')
            : t('交接给其他代理', 'Hand off to another agent')}<ArrowRight size={15} />
        </button>
      </div>
    </section>
    <Collaboration initialRun={initialRun} />
  </div>
}

