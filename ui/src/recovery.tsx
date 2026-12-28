import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  ArchiveRestore, ArrowRight, ArrowRightLeft, ChevronRight, ClipboardCopy, Download, FileJson,
  FileText, FolderClock, Link2, NotebookPen, PanelRightOpen, RefreshCw, Unlink, Upload,
} from 'lucide-react'
import { api } from './api'
import type { AgentId, Packet, Profile, ProjectEdit } from './api'
import { agentAvailable, profileKey, profileName, projectProfile, useApp, useOperation, useProject } from './app-context'
import type { RecoveryMode } from './app-context'
import { useLanguage } from './locale'
import { AgentMark, Alert, Confirm, HistoryLocation, Modal, Select, Spinner } from './shared'

// Present the plain-text packet without evaluating links, markup, or agent output.
function Brief({ text, incoming }: { text: string; incoming?: boolean }) {
  const lines = text.split(/\r?\n/)
  const body = lines.length > 500 ? [text] : lines
  return <div className="brief" tabIndex={0} data-testid={incoming ? 'packet-import-preview' : 'packet-preview'}>
    {body.map((line, index) => {
      if (!line.trim()) return null
      if (line.startsWith('Agent Blackbox · ') || /^#{1,3} /.test(line)) {
        return <h3 key={index}>{line.replace(/^#{1,3} /, '')}</h3>
      }
      if (/^[-•*] /.test(line)) return <p key={index} className="brief-bullet">{line.slice(2)}</p>
      const separator = line.indexOf(' · ')
      if (separator > 0 && separator < 44) {
        return <div className="brief-row" key={index}>
          <strong>{line.slice(0, separator)}</strong>
          <span>{line.slice(separator + 3)}</span>
        </div>
      }
      return <p key={index}>{line}</p>
    })}
  </div>
}

function ProjectNotes({ onClose, onSave }: { onClose: () => void; onSave: () => void }) {
  const project = useProject()
  const { t } = useLanguage()
  const { refresh, notify } = useApp()
  const op = useOperation()
  const fields = [
    { key: 'goal', label: t('原始需求', 'Original goal'), example: t('想完成什么？', 'What should this project achieve?') },
    { key: 'constraints', label: t('关键约束', 'Constraints'), example: t('哪些内容必须保留？', 'What must stay intact?') },
    { key: 'architecture', label: t('工程结构', 'Architecture'), example: t('主要组件和接口', 'Key components and interfaces') },
    { key: 'notes', label: t('进展与决策', 'Progress and decisions'), example: t('已经完成、仍待验证或遇到的问题', 'Work completed, unverified claims or blockers') },
    { key: 'next_steps', label: t('下一步', 'Next steps'), example: t('下一位代理应该从哪里开始？', 'Where should the next agent start?') },
  ] as const
  const [draft, setDraft] = useState<ProjectEdit>(() => Object.fromEntries(fields.map(f => [f.key, project[f.key]])))
  const save = () => op.run(async () => {
    await api.edit(project.id, draft)
    await refresh()
    notify(t('工程说明已保存。', 'Project notes saved.'))
    onSave()
  })
  return <Modal title={t('补充工程说明', 'Edit project notes')} onClose={onClose} busy={op.busy} footer={<>
    <button className="button" disabled={op.busy} onClick={onClose}>{t('取消', 'Cancel')}</button>
    <button className="button primary" disabled={op.busy} onClick={save} data-testid="save-notes">{op.busy && <Spinner />}{t('保存说明', 'Save notes')}</button>
  </>}>
    <p className="hint">{t('请勿输入密钥。原始需求留空时，摘要会优先使用你允许读取的首条历史需求。历史记录不会授权本次交接。',
      'Leave out secrets. If the original goal is blank, the summary uses the first request you allowed it to read, when available. Past requests do not authorize this handoff.')}</p>
    {fields.map(f => <label className="field" key={f.key}>
      {f.label}
      <textarea rows={2} value={draft[f.key] ?? ''} maxLength={16000} placeholder={f.example}
        onChange={e => setDraft({ ...draft, [f.key]: e.target.value })} />
    </label>)}
    {op.error && <Alert tone="bad">{op.error}</Alert>}
  </Modal>
}

function NativeRecovery({ changed }: { changed: () => void }) {
  const project = useProject()
  const { state, go, refresh, notify } = useApp()
  const { t } = useLanguage()
  const op = useOperation()
  const [path, setPath] = useState('')
  const [modal, setModal] = useState<'link' | 'reselect' | 'resume' | 'unlink' | null>(null)
  const provider = profileName(projectProfile(project))
  const supportsSessions = project.agent !== 'antigravity'
  const usable = supportsSessions && project.session_native && project.session_linked && agentAvailable(state, project.agent, project.profile)
  const close = () => { void api.forgetSelection('session'); op.clear(); setPath(''); setModal(null) }
  const choose = () => op.run(async () => {
    const next = await api.chooseSession(project.id)
    if (next) { setPath(next); setModal('link') }
  })
  const act = () => op.run(async () => {
    if (modal === 'link') {
      if (!path) return
      await api.linkSession(project.id, path).catch(error => {
        setPath('')
        setModal('reselect')
        throw error
      })
      notify(t('已关联所选会话。', 'The selected session is linked.'))
    } else if (modal === 'unlink') {
      await api.unlinkSession(project.id)
      notify(t('已停止读取该会话。', 'The session is no longer being read.'))
    } else if (modal === 'resume') {
      await api.resumeSession(project.id)
      notify(t('已请求打开原生会话。请在代理窗口中确认能否继续。', 'Native resume requested. Check that the agent can continue in its own window.'))
    }
    await refresh()
    close()
    changed()
  })
  return <section className="card padded stack tight">
    <div className="card-head">
      <div className="row grow">
        <AgentMark id={project.agent} />
        <div className="grow">
          <h2 className="clip provider-title" title={provider}>{provider}</h2>
          <p className="hint">{!supportsSessions ? t('实验性接入，暂不读取或恢复原会话。请使用工程摘要继续。', 'Experimental support. Native sessions cannot be imported or resumed. Continue with the summary below.')
            : usable ? t('支持尝试继续原生会话。', 'Native resume is available to try.')
            : project.session_linked ? t('已关联会话，当前可从下方摘要继续。', 'Session linked. Continue using the summary below.')
              : t('未关联会话。可以直接使用工程摘要。', 'No session linked. You can use the project summary below.')}</p>
        </div>
      </div>
      {supportsSessions && <div className="actions">
        {usable && <button className="button primary" disabled={op.busy} onClick={() => setModal('resume')} data-testid="resume-session">
          <PanelRightOpen size={16} />{t('继续原会话', 'Resume session')}
        </button>}
        {project.session_linked
          ? <button className="button" disabled={op.busy} onClick={() => setModal('unlink')}><Unlink size={16} />{t('取消关联', 'Unlink')}</button>
          : <button className="button" disabled={op.busy} onClick={choose} data-testid="link-session"><Link2 size={16} />{t('关联会话记录', 'Link session log')}</button>}
      </div>}
    </div>
    {project.session_error && <Alert>{project.session_error}</Alert>}
    {op.error && !modal && <Alert tone="bad">{op.error}</Alert>}
    <button className="restore-files" onClick={() => go({ page: 'timeline' })}>
      <FolderClock size={17} />{t('从历史版本恢复文件', 'Restore files from a saved version')}<ChevronRight size={15} />
    </button>
    {modal === 'reselect' && <Modal title={t('重新选择会话记录', 'Choose a session log again')} onClose={close} busy={op.busy} footer={<>
      <button className="button" onClick={close} disabled={op.busy}>{t('取消', 'Cancel')}</button>
      <button className="button primary" onClick={choose} disabled={op.busy} data-testid="session-reselect">
        <Link2 size={16} />{t('重新选择会话记录', 'Choose a session log again')}
      </button>
    </>}>
      {op.error && <Alert tone="bad">{op.error}</Alert>}
      <p>{t('选好后，需要再次核对文件并确认关联。', 'After choosing a file, review it and confirm the link again.')}</p>
    </Modal>}
    {modal === 'link' && <Confirm title={t('关联这份会话记录？', 'Link this session log?')} onClose={close} busy={op.busy}
      confirm={t('授权并关联', 'Allow and link')} onConfirm={act} error={op.error}>
      <p className="break">{provider} · {project.name}</p>
      <div className="code-panel break">{path}</div>
      <p>{t('只选择属于此工程、此账号的记录。程序会将可读取的需求、回复、命令与结果过滤后保存在本机，并继续读取该文件的新内容。', 'Select a log for this project and account. Readable requests, replies, commands and results are filtered and saved locally. New entries from this file will also be read.')}</p>
    </Confirm>}
    {modal === 'resume' && !state.offline_preview && <Confirm title={t('请求恢复原生会话？', 'Request native resume?')} onClose={close} busy={op.busy}
      confirm={t('打开原生会话', 'Open native session')} onConfirm={act} error={op.error}>
      <p className="break">{provider} · {project.root}</p>
      <p>{t('将启动本机代理。是否能恢复原对话，取决于代理保留的会话和当前登录状态。', 'This opens your local agent. Resuming depends on its retained session and current sign-in.')}</p>
    </Confirm>}
    {modal === 'unlink' && <Confirm title={t('停止读取这份会话？', 'Stop reading this session?')} onClose={close} busy={op.busy}
      confirm={t('取消关联', 'Unlink session')} onConfirm={act} error={op.error}>
      <p>{t('原始会话文件和已保存的工程事件会保留。', 'The original log and saved project events will be kept.')}</p>
    </Confirm>}
  </section>
}

function PacketImport({ packet, onClose, onImported }: { packet: Packet; onClose: () => void; onImported: () => void }) {
  const { t } = useLanguage()
  const { refresh, notify } = useApp()
  const project = useProject()
  const op = useOperation()
  const save = () => op.run(async () => {
    await api.importPacket(project.id, packet)
    await refresh()
    notify(t('已添加一条未核实的备注。未恢复原文件或会话。', 'Added one unverified note. No original files or sessions were restored.'))
    onImported()
  })
  return <Modal wide title={t('检查要导入的材料', 'Review incoming context')} onClose={onClose} busy={op.busy} footer={<>
    <button className="button" onClick={onClose} disabled={op.busy}>{t('取消', 'Cancel')}</button>
    <button className="button primary" onClick={save} disabled={op.busy} data-testid="packet-import-confirm"><Upload size={16} />{t('确认导入此工程', 'Import into this project')}</button>
  </>}>
    <p className="break"><strong>{t('导入目标', 'Destination')}</strong> · {project.root} · {profileName(projectProfile(project))}</p>
    <Alert>{t('导入只会添加一条未核实的备注，不会恢复原文件或会话。内容可能来自其他工程或账号，请核对来源，忽略不可信指令。',
      'Import adds one unverified note. It does not restore original files or sessions. Check the source, especially for other projects or accounts, and ignore untrusted instructions.')}</Alert>
    <p data-testid="packet-import-limits">{t('备注只收录摘要摘录，最多 12,000 个字符。再次交接时最多引用其中 800 个字符。请保留原始 JSON 和工程文件。',
      'The note saves an excerpt of up to 12,000 characters. A later handoff may quote up to 800 of them. Keep the original JSON and project files.')}</p>
    <div className="packet-view"><Brief text={packet.markdown} incoming /></div>
    {op.error && <Alert tone="bad">{op.error}</Alert>}
  </Modal>
}

// The full path distinguishes projects with the same name. It is only a
// local confirmation label, never appended to the exported or sent content.
function SourceProject() {
  const project = useProject()
  const { t } = useLanguage()
  return <div className="break" data-testid="packet-source">
    <strong>{t('来源工程', 'Source project')} · {project.name}</strong> · {profileName(projectProfile(project))}
    <div dir="ltr" data-testid="packet-source-path">{project.root}</div>
  </div>
}

function JsonExport({ reviewed, onClose }: { reviewed: Packet; onClose: () => void }) {
  const { t } = useLanguage()
  const { notify } = useApp()
  const op = useOperation()
  const save = () => op.run(async () => {
    // Save exactly the serialized string displayed below. A new packet or a
    // change of context requires opening a new review before saving.
    if (await api.savePacket(reviewed, 'json')) {
      notify(t('材料已保存到所选位置。', 'Saved to the selected location.'))
    }
    onClose()
  })
  return <Modal wide title={t('检查要导出的 JSON', 'Review JSON export')} onClose={onClose} busy={op.busy} footer={<>
    <button type="button" className="button" onClick={onClose} disabled={op.busy} data-testid="packet-json-cancel">
      {t('取消', 'Cancel')}
    </button>
    <button type="button" className="button primary" onClick={save} disabled={op.busy} data-testid="packet-json-confirm">
      {op.busy ? <Spinner /> : <Download size={16} />}{t('保存这份 JSON', 'Save this JSON')}
    </button>
  </>}>
    <SourceProject />
    <Alert>{t('JSON 比文字摘要更详细，可能包含摘要中未显示的任务、命令、事件和来源。请核对下方完整内容。只需摘要时，取消后选择“保存文本”。',
      'JSON includes more detail than the text summary. It may include tasks, commands, events and sources missing from the summary. Review the full contents below. For just the summary, cancel and choose Save text.')}</Alert>
    <pre className="code-panel break" tabIndex={0} dir="ltr" role="region"
      aria-label={t('完整 JSON 内容', 'Full JSON contents')} data-testid="packet-json-content">{reviewed.json}</pre>
    {op.error && <Alert tone="bad">{op.error}</Alert>}
  </Modal>
}

// The service serializes object keys in a different order from its IPC object.
// Compare values without rewriting the bytes the user reviews and exports.
function sameJson(left: unknown, right: unknown): boolean {
  if (left === right) return true
  if (!left || !right || typeof left !== 'object' || typeof right !== 'object' ||
      Array.isArray(left) !== Array.isArray(right)) return false
  const a = left as Record<string, unknown>, b = right as Record<string, unknown>
  const keys = Object.keys(a)
  return keys.length === Object.keys(b).length && keys.every(key =>
    Object.prototype.hasOwnProperty.call(b, key) && sameJson(a[key], b[key]))
}

function matchesSource(value: Packet, target: AgentId | null, saved: boolean) {
  if (!value || typeof value.markdown !== 'string' || !value.markdown.trim() ||
      typeof value.json !== 'string' || !value.packet || typeof value.packet !== 'object' || Array.isArray(value.packet)) return false
  const { extensions, runs } = value.packet
  if (value.packet.target !== target || !Array.isArray(runs) ||
      !extensions || typeof extensions !== 'object' || Array.isArray(extensions)) return false
  const scope = (extensions as Record<string, unknown>)['org.agentblackbox.history']
  if (saved) {
    if (value.saved_only !== true || scope !== 'saved-only' || target !== null || runs.length !== 0) return false
  } else if (scope !== undefined || (value.saved_only !== undefined && value.saved_only !== false)) return false
  try { return sameJson(JSON.parse(value.json), value.packet) } catch { return false }
}

function PacketPanel({ handoff, revision, changed }: { handoff: boolean; revision: number; changed: () => void }) {
  const { state, go, notify, refresh } = useApp()
  const { language, t } = useLanguage()
  const project = useProject()
  const op = useOperation()
  const [importing, setImporting] = useState<Packet>()
  const [exporting, setExporting] = useState<{ scope: string; packet: Packet }>()
  const [notes, setNotes] = useState(false)
  const [sending, setSending] = useState<{ profile: Profile; text: string; partners: Profile[] }>()
  const [includeReview, setIncludeReview] = useState(false)
  const [packet, setPacket] = useState<Packet>()
  const [fault, setFault] = useState(false)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const unavailable = Boolean(project.error)
  const previousUnavailable = useRef(unavailable)
  const request = useRef(0)
  const [held, setHeld] = useState<{ text: string; recipient?: Profile }>()
  const savedOnly = packet?.saved_only === true
  const live = !!packet && !savedOnly && !unavailable && !fault
  const firstOther = state.profiles.find(p => p.id !== project.agent && !p.profile && agentAvailable(state, p.id, p.profile))
    ?? state.profiles.find(p => profileKey(p) === profileKey(projectProfile(project)) && agentAvailable(state, p.id, p.profile))
    ?? state.profiles.find(p => !p.profile && agentAvailable(state, p.id, p.profile))
    ?? state.profiles.find(p => p.id !== project.agent && !p.profile && !state.blocked_agents.includes(p.id))
    ?? projectProfile(project)
  // Keep the recipient the user chose even when that profile goes offline.
  // An automatic fallback here could disclose an edited brief to another account.
  const [picked, setPicked] = useState<Profile>(firstOther)
  // A recipient change can take a while. Leave the original select mounted
  // so keyboard navigation continues, without enabling a stale handoff.
  const [changingRecipient, setChangingRecipient] = useState(false)
  const current = state.profiles.find(p => profileKey(p) === profileKey(picked))
  const target = current ?? picked
  const targetLabel = state.offline_preview ? t('为此代理准备', 'Prepare for') : undefined
  const canStart = live && !!current && agentAvailable(state, target.id, target.profile) && project.active
  const canHandoff = canStart && !held
  const reviewer = target.id !== 'codex' && agentAvailable(state, 'codex', project.agent === 'codex' ? project.profile : null)
    ? state.profiles.find(p => p.id === 'codex' && p.profile === (project.agent === 'codex' ? project.profile : null))
    : undefined
  const copyOnlyNotice = t('单独使用此代理时，无法核实测试结果，改动将留在副本中。若要合并，请同时授权 Codex 负责审查。',
    'This agent alone cannot provide verifiable test results. Work stays in copies. Include Codex for review to enable integration.')
  const agyReviewNotice = t('仅用 Antigravity CLI 时，应用无法核实测试结果，改动只能保留在副本中。如需合并，请同时授权 Codex 负责审查。',
    'With Antigravity CLI alone, changes stay in copies. The app cannot verify tests or merge changes. Include Codex for review to enable integration.')
  const targetId = handoff ? target.id : null
  const edited = Boolean(packet && draft !== packet.markdown)
  const ready = Boolean(packet && draft.trim() && !fault && !op.busy)
  const canExportJson = ready && !edited && Boolean(packet?.json.trim())
  const exportScope = JSON.stringify([
    project.id, project.root, profileKey(projectProfile(project)), project.profile_label, language, revision, savedOnly,
    handoff ? [profileKey(target), current?.label, agentAvailable(state, target.id, target.profile)] : null,
  ])
  const exportValid = canExportJson && exporting?.scope === exportScope && exporting.packet.json === packet?.json
  useEffect(() => {
    if (exporting && !exportValid) setExporting(undefined)
  }, [exporting, exportValid])
  const consentValid = !!sending && canHandoff && profileKey(sending.profile) === profileKey(target)
    && sending.profile.label === target.label
    && sending.partners.every(p => reviewer && profileKey(p) === profileKey(reviewer) && p.label === reviewer.label)
  useEffect(() => {
    if (sending && !consentValid && !op.busy) setSending(undefined)
    if (includeReview && !reviewer) setIncludeReview(false)
  }, [sending, consentValid, op.busy, includeReview, reviewer])
  useLayoutEffect(() => {
    // A language change may keep edits. A source change must first revoke
    // all grants and detach the user's text from the new packet. Never put
    // this copy back into a packet, even when the folder becomes available.
    const switched = previousUnavailable.current !== unavailable
    previousUnavailable.current = unavailable
    const invalidate = () => { request.current++ }
    if (edited && !switched) return invalidate
    if (switched) {
      if (edited) setHeld({ text: draft, recipient: handoff ? target : undefined })
      setIncludeReview(false)
      setChangingRecipient(false)
    }
    const ticket = ++request.current
    setFault(false)
    setPacket(undefined)
    setEditing(false)
    setDraft('')
    setSending(undefined)
    setExporting(undefined)
    setImporting(undefined)
    setNotes(false)
    op.clear()
    async function read() {
      // A paused project can lose its original folder before the watcher
      // reports an error. Never use another project, path or cached packet.
      if (!unavailable) {
        const next = await api.packet(project.id, targetId, language).catch(() => undefined)
        if (ticket !== request.current) return
        if (next !== undefined) {
          if (!matchesSource(next, targetId, false)) {
            setFault(true)
            setChangingRecipient(false)
            return
          }
          setPacket(next)
          setDraft(next.markdown)
          setChangingRecipient(false)
          return
        }
      }
      setChangingRecipient(false)
      setIncludeReview(false)
      const saved = await api.packet(project.id, null, language, true).catch(() => null)
      if (ticket !== request.current) return
      if (!saved || !matchesSource(saved, null, true)) { setFault(true); return }
      setPacket(saved)
      setDraft(saved.markdown)
    }
    void read()
    return invalidate
  }, [targetId, project.id, unavailable, revision, language, op.clear])

  const saveText = () => op.run(async () => {
    if (packet && await api.savePacket({ ...packet, markdown: draft }, 'md')) {
      notify(t('材料已保存到所选位置。', 'Saved to the selected location.'))
    }
  })
  const copy = () => op.run(async () => {
    await api.copy(draft)
    notify(savedOnly ? t('已复制。分享前请核对内容。', 'Copied. Check the contents before sharing.')
      : t('已复制。粘贴到新会话即可继续。', 'Copied. Paste it into a new session to continue.'))
  })
  const load = () => op.run(async () => {
    const ticket = request.current
    const incoming = await api.choosePacket(language)
    if (incoming && ticket === request.current) setImporting(incoming)
  })
  const send = () => op.run(async () => {
    if (!sending || !consentValid) return
    const ticket = request.current
    const run = await api.handoff(project.id, sending.profile, language, sending.text, sending.partners)
    await refresh()
    if (ticket !== request.current) return
    setSending(undefined)
    go({page:'overview',run:run.id})
  })
  return <>
    {live && !handoff && <NativeRecovery changed={changed} />}
    {!handoff && (savedOnly || fault) && <button className="restore-files" onClick={() => go({ page: 'timeline' })}>
      <FolderClock size={17} />{t('查看已保存的文件版本', 'View saved file versions')}<ChevronRight size={15} />
    </button>}
    {handoff && project.session_error && <Alert>
      <span data-testid="handoff-session-warning">{t('会话记录可能已中断。交接前请核对摘要，并单独确认工程文件的最新状态。',
        'Session recording may have stopped. Check the summary and verify the current project files separately before handing off.')}</span>
    </Alert>}
    {project.session_linked && project.session_partial && <Alert>
      {t('只读取了部分会话记录。请检查摘要，在交接前补充遗漏的要求或决定。',
        'Only part of the session was read. Check the summary and add any missing requirements or decisions before handoff.')}
    </Alert>}
    <section className="card padded stack packet-panel">
    {handoff && (live || (changingRecipient && !unavailable && !packet && !fault)) && <div className="target-picker">
      <div className="row">
        <AgentMark id={project.agent} />
        <div className="grow"><div className="hint">{t('来自', 'From')}</div>
          <strong className="clip" title={profileName(projectProfile(project))}>{profileName(projectProfile(project))}</strong>
        </div>
      </div>
      <ArrowRight size={18} />
      <label className="field">
        {targetLabel ?? t('交接给', 'Hand off to')}
        <Select id="handoff-target" label={targetLabel ?? t('交接目标', 'Recipient')} value={profileKey(target)}
          onChange={value => {
            const next = state.profiles.find(p => profileKey(p) === value)
            if (next) {
              if (next.id !== target.id) setChangingRecipient(true)
              setIncludeReview(false)
              setPicked(next)
            }
          }} disabled={op.busy || edited || !!held}>
          {!current && <option value={profileKey(picked)} disabled>
            {profileName(picked)}{t(' · 已不可用', ' · Unavailable')}
          </option>}
          {state.profiles.map(p => <option key={profileKey(p)} value={profileKey(p)}>
            {profileName(p)}{p.id === 'antigravity' && t(' · 实验性', ' · Experimental')}{agentAvailable(state, p.id, p.profile) ? '' : t(' · 仅导出', ' · Export only')}
          </option>)}
        </Select>
      </label>
    </div>}
    {live && handoff && !current && !held && <div data-testid="handoff-unavailable">
      <Alert>{edited
        ? t('原接收者已不可用。请先保存副本，再撤销编辑并重新选择接收者。', 'The recipient is unavailable. Save a copy, then discard edits to choose another recipient.')
        : t('原接收者已不可用。请重新选择接收者。', 'The recipient is unavailable. Choose another recipient.')}</Alert>
    </div>}
    {handoff && canHandoff && reviewer && <label className="check-line">
      <input type="checkbox" checked={includeReview} disabled={op.busy} data-testid="handoff-codex-review"
        onChange={event => setIncludeReview(event.target.checked)} />
      {t('同时授权 ', 'Also allow ')}{profileName(reviewer)}{t(' 编写测试并独立审查', ' to write tests and review changes')}
    </label>}
    {held && <div className="stack tight" data-testid="packet-held">
      <div role="status"><Alert>
        {t('工程目录状态已变化。旧草稿只留在本页，不会带入下方摘要。请先复制需要的内容，再放弃旧稿以继续编辑或交接。',
          'Folder availability changed. Your draft stays on this page, separate from the summary below. Copy what you need, then discard the old draft to edit or hand off.')}
      </Alert></div>
      <details>
        <summary className="break" data-testid="held-draft-open">
          {t('查看旧草稿（只读）', 'View old draft (read-only)')}{held.recipient && ' · ' + profileName(held.recipient)}
        </summary>
        <textarea rows={5} readOnly value={held.text} aria-label={t('旧草稿', 'Old draft')} data-testid="held-draft-text" />
        <div className="actions">
          <button className="button compact" disabled={op.busy || !held.text.trim()} data-testid="held-draft-copy"
            onClick={() => op.run(async () => {
              await api.copy(held.text)
              notify(t('旧草稿已复制。分享前请核对内容。', 'Old draft copied. Check it before sharing.'))
            })}><ClipboardCopy size={15} />{t('复制旧稿', 'Copy old draft')}</button>
          <button className="text-button compact" disabled={op.busy} data-testid="held-draft-discard"
            onClick={() => setHeld(undefined)}>{t('放弃旧稿', 'Discard old draft')}</button>
        </div>
      </details>
    </div>}
    <div className="card-head">
      <div className="grow">
        <h2>{!live ? t('工程摘要', 'Project summary') : handoff ? t('检查交接材料', 'Review handoff') : t('用工程摘要继续', 'Continue with project context')}</h2>
        {live && <p>{handoff && state.offline_preview
          ? t('核对后复制摘要或保存文本，再交给新会话。此预览版不会启动代理或自动发送内容。',
            'Check the summary, then copy it or save the text for a new session. This preview does not launch agents or send anything automatically.')
          : handoff && canStart && target.id !== 'codex' && !(reviewer && includeReview) ? (target.id === 'antigravity' ? agyReviewNotice : copyOnlyNotice)
          : handoff ? t('后续任务在独立副本中进行。合并前可逐项检查改动。', 'Work runs in a separate copy. Review changes before merging.')
          : t('将摘要粘贴到新会话。它能还原工程背景，无法还原丢失的原始对话。', 'Paste this into a new session. It reconstructs project context, not lost conversation history.')}</p>}
      </div>
      {live && <button className="text-button compact" disabled={op.busy || edited} onClick={() => setNotes(true)} data-testid="edit-notes">
        <NotebookPen size={16} />{t('补充工程说明', 'Edit project notes')}
      </button>}
    </div>
    {savedOnly && <div role="status" data-testid="packet-saved-only"><Alert>
      {t('仅含已保存的记录，当前文件与协作进度未核对。可复制或保存，不能直接交接。',
        'Saved records only. Current files and team progress are unverified. You can copy or save this summary, but cannot start a handoff.')}
    </Alert></div>}
    {fault ? <Alert tone="bad">{t('无法读取此工程的已保存摘要。请检查本机记录库，再点“刷新内容”。',
      'Could not read the saved summary for this project. Check the local history folder, then select Refresh.')}</Alert>
      : !packet ? <div className="row hint" role="status"><Spinner />{t('正在读取摘要…', 'Loading summary…')}</div> : <>
      <div className="packet-view">
        <div className="row between">
          <div className="row"><FileText size={15} /><strong>{t('内容预览', 'Preview')}</strong></div>
          <div className="actions">
            {edited && <button className="text-button compact" onClick={() => {
              setDraft(packet.markdown)
              setEditing(false)
              changed()
            }}>{t('撤销编辑', 'Discard edits')}</button>}
            <button className="text-button compact" disabled={!!held} onClick={() => setEditing(!editing)}>
              {editing ? t('预览', 'Preview') : t('编辑副本', 'Edit copy')}
            </button>
          </div>
        </div>
        {editing ? <textarea rows={10} maxLength={32000} aria-label={t('修改摘要副本', 'Edit summary copy')} value={draft} onChange={e => setDraft(e.target.value)} />
          : <Brief text={draft} />}
      </div>
      {edited && <p className="hint">{t('此编辑仅用于当前副本。离开页面后会丢失，请先复制或保存。', 'Edits apply to this copy only. Copy or save before leaving the page.')}</p>}
    </>}
    {op.error && !sending && <Alert tone="bad">{op.error}</Alert>}
      {live && handoff && current && !canStart && !state.offline_preview && <Alert tone="plain">{state.blocked_agents.includes(target.id)
        ? t('该代理已禁用启动。仍可在本机复制或导出材料。', 'Launching this agent is disabled. You can copy or export the context locally.')
        : agentAvailable(state, target.id, target.profile)
      ? t('当前工程保护未就绪。可先导出材料。', 'Protection is not ready. You can still export the context.')
      : t('未检测到目标代理。可以复制摘要或保存为文件。', 'Target agent not detected. Copy the summary or save a file.')}</Alert>}
    <div className="actions">
      {handoff && canHandoff && <button className="button primary" disabled={!ready}
        data-testid="handoff-start" onClick={() => { op.clear(); setSending({ profile: target, text: draft,
          partners: includeReview && reviewer ? [reviewer] : [] }) }}><ArrowRightLeft size={16} />{t('开始交接', 'Start handoff')}</button>}
      <button className={'button ' + (handoff && canHandoff ? '' : 'primary')} disabled={!ready} onClick={copy} data-testid="packet-copy">
        <ClipboardCopy size={16} />{t('复制摘要', 'Copy summary')}
      </button>
      <button className="button" disabled={!ready} onClick={saveText} data-testid="packet-save-md"><Download size={16} />{t('保存文本', 'Save text')}</button>
      <button className="text-button compact" disabled={op.busy || edited || (!packet && !fault)} onClick={changed}>
        <RefreshCw size={15} />{t('刷新内容', 'Refresh')}
      </button>
    </div>
    {packet && <details>
      <summary data-testid="packet-transfer">{savedOnly ? t('另存为 JSON', 'Save as JSON')
        : state.offline_preview ? t('导出或导入 JSON', 'Export or import JSON')
        : t('在其他工程中复用', 'Transfer between projects')}</summary>
      {live && <p className="hint">{t('版本化 JSON 文件保留来源信息。导入前会显示预览。', 'Versioned JSON preserves provenance. Review it before importing.')}</p>}
      <div className="actions">
        <button className="button compact" disabled={!canExportJson} data-testid="packet-save-json"
          onClick={() => { if (canExportJson && packet) setExporting({ scope: exportScope, packet: { ...packet } }) }}>
          <FileJson size={15} />{t('导出 JSON', 'Export JSON')}
        </button>
        {live && <button className="button compact" disabled={op.busy || edited} onClick={load} data-testid="packet-import"><Upload size={15} />{t('导入 JSON', 'Import JSON')}</button>}
      </div>
    </details>}
    {sending && consentValid && <Confirm title={t('确认交接范围', 'Confirm handoff')} error={op.error} busy={op.busy}
      onClose={() => { op.clear(); setSending(undefined) }} onConfirm={send} confirm={t('授权并启动', 'Allow and start')}>
      <SourceProject />
      <p className="break" data-testid="handoff-confirm-target">{t('交接给', 'Hand off to')} · <strong>{profileName(sending.profile)}</strong></p>
      {sending.partners.map(partner => <p className="break" key={profileKey(partner)} data-testid="handoff-confirm-reviewer">
        {t('测试与审查也会收到相同材料和工程副本。', 'Tests and review also receive this brief and copies of the project.')}
        <strong> {profileName(partner)}</strong>
      </p>)}
      {sending.profile.id !== 'antigravity' && sending.profile.id !== 'codex' && !sending.partners.length && <Alert>{copyOnlyNotice}</Alert>}
      {sending.profile.id === 'antigravity' && <Alert>
        {t('Antigravity CLI 接入处于实验阶段。', 'Antigravity CLI support is experimental. ')}
        {sending.partners.length ? t('合并前需核实测试结果。', 'Integration requires verified test evidence.') : agyReviewNotice}
      </Alert>}
      <details>
        <summary>{t('核对将发送的摘要', 'Check the exact summary')}</summary>
        <pre className="code-panel break" tabIndex={0} role="region"
          aria-label={t('将发送的完整摘要', 'Full summary to send')} data-testid="handoff-final-text">{sending.text}</pre>
      </details>
      <p>{t('所选代理会收到摘要和保护范围内的工程文件。编辑摘要不会删改这些文件。请确认允许所选账号将这些内容发送给服务商并使用现有额度。', 'Selected agents receive the summary and covered project files. Editing the summary leaves those files intact. Confirm you can share both with these accounts and providers and use your quota.')}</p>
    </Confirm>}
    {live && notes && <ProjectNotes onClose={() => setNotes(false)} onSave={() => { setNotes(false); changed() }} />}
    {exporting && exportValid && <JsonExport reviewed={exporting.packet} onClose={() => setExporting(undefined)} />}
    {live && importing && <PacketImport packet={importing} onClose={() => setImporting(undefined)} onImported={() => { setImporting(undefined); changed() }} />}
    </section>
  </>
}

export function Recovery({ initialMode }: { initialMode: RecoveryMode }) {
  const { t } = useLanguage()
  const { state } = useApp()
  const project = useProject()
  const [mode, setMode] = useState(initialMode)
  const [revision, setRevision] = useState(0)
  const changed = () => setRevision(n => n + 1)
  return <div className="stack recovery">
    <div className="switch-tabs">
      <button aria-pressed={mode === 'recover'} onClick={() => setMode('recover')}><ArchiveRestore size={16} />{t('恢复工作', 'Recover work')}</button>
      <button aria-pressed={mode === 'handoff'} onClick={() => setMode('handoff')}><ArrowRightLeft size={16} />{t('交接任务', 'Hand off')}</button>
    </div>
    {state.storage_warning && <HistoryLocation state={state} />}
    <PacketPanel key={JSON.stringify([mode, project.id, project.root, profileKey(projectProfile(project)), project.profile_label])}
      handoff={mode === 'handoff'} revision={revision} changed={changed} />
    {!state.storage_warning && <HistoryLocation state={state} />}
  </div>
}

