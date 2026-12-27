import { useEffect, useMemo, useRef, useState } from 'react'
import { Camera, ChevronLeft, ChevronRight, Clock3, FileCode2, Files, FolderPlus, GitBranch, GitCompare, ListChecks, NotebookPen, Plus, Search } from 'lucide-react'
import { api } from './api'
import type { RecordedEvent, RescuePreview, Snapshot } from './api'
import { readableError, useApp, useOperation, useProject } from './app-context'
import { useLanguage } from './locale'
import { Alert, Empty, Modal, Select, Spinner } from './shared'
import { Changes, FilePages, FilePreview, VersionSource, filesPerPage } from './changes'
import type { Comparison } from './changes'

function useEventLabels() {
  const { t } = useLanguage()
  const reasons: Record<string, string> = {
    auto: t('自动保存', 'Autosave'),
    initial: t('首次保护', 'Initial save'),
    start: t('开始保护', 'Protection started'),
    manual: t('手动保存', 'Manual save'),
    restore: t('恢复文件后', 'After restore'),
    before_restore: t('恢复前备份', 'Pre-restore backup'),
    pre_restore: t('恢复前备份', 'Pre-restore backup'),
    after_restore: t('恢复文件后', 'After restore'),
    before_integration: t('合并前备份', 'Pre-integration backup'),
    pre_integration: t('合并前备份', 'Pre-integration backup'),
    after_integration: t('合并后版本', 'After integration'),
    integration: t('合并后版本', 'After integration'),
    collaboration: t('协作开始', 'Collaboration started'),
    before_run: t('协作前备份', 'Before collaboration'),
    before_merge: t('合并前备份', 'Pre-integration backup'),
    merge: t('合并后版本', 'After integration'),
    handoff: t('交接时保存', 'Handoff'),
    resume: t('继续保护', 'Protection resumed'),
    backup: t('安全备份', 'Safety backup'),
    recovery: t('故障恢复', 'Recovery'),
  }
  const events: Record<string, string> = {
    request: t('用户需求', 'User request'), claim: t('代理陈述 · 未验证', 'Agent claim · unverified'),
    decision: t('技术决策', 'Decision'), note: t('工程备注', 'Note'), error: t('错误记录', 'Error'),
    command: t('命令', 'Command'), result: t('执行结果', 'Command result'), test: t('测试记录', 'Test record'),
    session: t('会话', 'Session'), handoff: t('任务交接', 'Handoff'), import: t('导入', 'Import'),
    system: t('系统记录', 'System event'), agent: t('代理事件', 'Agent event'), task: t('任务', 'Task'),
  }
  const exclusions: Record<string, string> = {
    excluded: t('依赖、缓存或排除目录', 'Dependencies, cache or excluded folders'),
    ignored: t('按工程规则跳过', 'Ignored by project rules'),
    opaque: t('二进制、日志或不支持的格式', 'Binary, log or unsupported formats'),
    too_large: t('单个文件过大', 'File exceeds the size limit'),
    unknown_encoding: t('未识别的文字编码', 'Unknown encoding'),
    sensitive_content: t('检测到疑似敏感内容', 'Potentially sensitive content'),
    sensitive_path: t('敏感路径', 'Sensitive path'),
    unsafe_path: t('不可安全恢复的路径', 'Unsafe path'),
    link_or_special: t('链接或特殊文件', 'Links or special files'),
  }
  return {
    reason: (key: string) => reasons[key.replaceAll('-', '_')] ?? t('工程版本', 'Saved version'),
    event: (key: string) => events[key] ?? t('活动', 'Activity'),
    exclusion: (key: string) => exclusions[key] ?? t('其他未保护项目', 'Other skipped entries'),
  }
}

function FileBrowser({ source, onClose }: { source: Extract<Comparison, { type: 'snapshot' }>; onClose: () => void }) {
  const project = useProject()
  const { t, language } = useLanguage()
  const [files, setFiles] = useState<string[]>()
  const [active, setActive] = useState('')
  const [query, setQuery] = useState('')
  const [error, setError] = useState('')
  const [offset, setOffset] = useState(0)
  useEffect(() => {
    let live = true
    api.files(project.id, source.id).then(value => {
      if (live) { setFiles(value); setActive(value[0] ?? '') }
    }).catch(e => { if (live) setError(readableError(e, t)) })
    return () => { live = false }
  }, [project.id, source.id, language])
  const needle = query.trim().toLowerCase()
  const result = (needle ? files?.filter(path => path.toLowerCase().includes(needle)) : files) ?? []
  const page = result.slice(offset, offset + filesPerPage)
  const current = page.includes(active) ? active : page[0]
  return <Modal wide title={t('浏览已保存的文件', 'Browse saved files')} onClose={onClose}>
    {error && <Alert tone="bad">{error}</Alert>}
    {!files && !error && <Spinner />}
    {files && <div className="review-grid">
      <div className="change-list">
        <div className="change-filter"><label className="search"><Search size={15} />
          <input type="search" value={query} onChange={e => { setQuery(e.target.value); setOffset(0) }}
            aria-label={t('搜索文件', 'Search files')} placeholder={t('搜索文件', 'Search files')} />
        </label></div>
        <div className="change-scroll" key={offset + ':' + needle}>
          {!result.length && <p className="hint">{t('未找到文件', 'No files found')}</p>}
          {page.map(path => <div key={path} className={'change-item ' + (current === path ? 'selected' : '')}>
            <button onClick={() => setActive(path)} aria-pressed={current === path} title={path}><span className="break" dir="ltr">{path}</span></button>
          </div>)}
        </div>
        <FilePages total={result.length} offset={offset} onPage={setOffset} />
      </div>
      {current && <FilePreview key={current} source={source} path={current} savedOnly />}
    </div>}
  </Modal>
}

function RescueCopy({ item, source }: { item: Snapshot; source: Extract<Comparison, { type: 'snapshot' }> }) {
  const project = useProject()
  const { t, number } = useLanguage()
  const op = useOperation()
  const [view, setView] = useState<{ data: RescuePreview, saved: boolean }>()
  const mounted = useRef(false)
  const pending = useRef(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const returnFocus = useRef(false)
  function forget() {
    if (!pending.current) return
    pending.current = false
    void api.cancelRescue().catch(() => {})
  }
  // A chooser can outlive its initiating snapshot. Never reuse its grant
  // after navigation, cancellation or an unsuccessful confirmation.
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; forget() }
  }, [])
  // The initiating button is disabled while the native picker is open.
  // Chromium can lose its original focus target before the preview appears.
  useEffect(() => {
    if (view || op.busy || !returnFocus.current) return
    returnFocus.current = false
    if (document.activeElement === document.body) trigger.current?.focus()
  }, [view, op.busy])
  const close = () => { returnFocus.current = true; forget(); op.clear(); setView(undefined) }
  const choose = () => op.run(async () => {
    returnFocus.current = true
    const data = await api.rescuePreview(project.id, item.id)
    if (!data) return
    pending.current = true
    if (!mounted.current) { forget(); return }
    if (data.snapshot !== item.id || !data.proof || !data.destination) {
      forget()
      throw new Error(t('无法确认保存位置，请重新选择。', 'The destination could not be verified. Choose a folder again.'))
    }
    setView({ data, saved: false })
  })
  const save = () => op.run(async () => {
    if (!view || view.saved || !pending.current) return
    try {
      const data = await api.rescueSave(project.id, item.id, view.data.proof)
      pending.current = false
      setView({ data, saved: true })
    } finally {
      forget()
    }
  })
  const data = view?.data
  const action = t('另存为新工程副本', 'Save a new project copy')
  return <div>
    <div className="rescue-choice">
      <button ref={trigger} type="button" className="button compact" data-testid="rescue-copy" disabled={!item.files || op.busy}
        aria-describedby="rescue-help" onClick={choose}>
        {op.busy && !view ? <Spinner size={15} /> : <FolderPlus size={15} />}{action}
      </button>
      <p className="hint" id="rescue-help">{item.files
        ? t('选择存放位置，仅复制此版本中受保护的文件。原目录已移走也能使用。',
          'Choose where to copy the protected files from this version. The original folder can be missing.')
        : t('此版本没有可复制的文件。', 'This version has no files to copy.')}</p>
    </div>
    {!view && op.error && <Alert tone="bad">{op.error}</Alert>}
    {view && data && <Modal title={view.saved ? t('已保存工程副本', 'Project copy saved') : action}
      onClose={close} busy={op.busy} footer={view.saved || op.error
        ? <button type="button" className="button" data-testid="rescue-close" onClick={close}>{t('关闭', 'Close')}</button>
        : <>
          <button type="button" className="button" data-testid="rescue-cancel" disabled={op.busy} onClick={close}>{t('取消', 'Cancel')}</button>
          <button type="button" className="button primary" data-testid="rescue-confirm" disabled={op.busy || !data.files} onClick={save}>
            {op.busy && <Spinner size={15} />}{t('确认创建副本', 'Create copy')}
          </button>
        </>}>
      <VersionSource source={source} />
      {view.saved && <div role="status" data-testid="rescue-result">
        <Alert tone="good">{t('副本已写入下方新目录。要继续保护副本，请在总览中添加该目录。',
          'The copy was saved in the folder below. To protect this copy, add its folder in Overview.')}</Alert>
      </div>}
      <label className="field rescue-destination">
        {t('新工程目录', 'New project folder')}
        <textarea readOnly dir="ltr" rows={2} data-testid="rescue-destination" value={data.destination}
          onFocus={event => event.currentTarget.select()} />
      </label>
      <p className="rescue-summary" data-testid="rescue-summary">
        <span>{number(data.files)}{t(' 个文件', data.files === 1 ? ' file' : ' files')}</span>
        <span>{number(data.directories)}{t(' 个目录', data.directories === 1 ? ' folder' : ' folders')}</span>
        <span>{number(data.bytes)}{t(' 字节', data.bytes === 1 ? ' byte' : ' bytes')}</span>
        <span>{t('已跳过 ', '')}{number(data.skipped)}{t(' 项', ' skipped')}</span>
      </p>
      {Boolean(data.policy_skipped) && <div data-testid="rescue-policy-skipped"><Alert>{t(
        '其中有 ' + number(data.policy_skipped ?? 0) + ' 个旧文件因当前隐私规则被排除。原始历史不变。',
        'Current privacy rules exclude ' + number(data.policy_skipped ?? 0) + ' of these older files. Saved history is unchanged.'
      )}</Alert></div>}
      {!view.saved && <>
        <p className="hint">{t('只会在新目录写入受保护的文件。跳过的内容无法恢复，原工程保持不变。',
          'Only protected files will be written to a new folder. Skipped items cannot be recovered. The original project stays unchanged.')}</p>
        <div>
          <h3>{t('将复制的文件', 'Files to copy')}</h3>
          <ul className="paths rescue-paths" tabIndex={0} data-testid="rescue-paths">
            {data.paths.map(file => <li key={file} dir="ltr">{file}</li>)}
          </ul>
          {data.paths_omitted > 0 && <p className="hint">{t(
            '另有 ' + number(data.paths_omitted) + ' 条路径未展示，也会一并复制。',
            data.paths_omitted === 1 ? 'One more path will be copied but is not shown.'
              : number(data.paths_omitted) + ' more paths will be copied but are not shown.')}</p>}
        </div>
      </>}
      {op.error && <Alert tone="bad">{op.error}</Alert>}
    </Modal>}
  </div>
}

function SnapshotDetail({ item, label, onApplied }: { item: Snapshot; label: string; onApplied: () => void }) {
  const { t, time, number } = useLanguage()
  const { exclusion } = useEventLabels()
  const [mode, setMode] = useState<'compare' | 'browse' | null>(null)
  const source: Comparison = { type: 'snapshot', id: item.id, at: item.at, label }
  const git = item.git
  return <article className="selected-save stack">
    <div className="row between">
      <div className="grow">
        <h2 className="break">{source.label}</h2>
        <p className="hint">{time(item.at)}</p>
      </div>
      <button className="button primary" data-testid="compare-restore" onClick={() => setMode('compare')}>
        <GitCompare size={17} />{t('比较与恢复', 'Compare & restore')}
      </button>
    </div>
    <div className="saved-facts">
      <div><strong>{number(item.files)}</strong><span>{t('已保存文件', item.files === 1 ? 'Saved file' : 'Saved files')}</span></div>
      <div><strong>{number(item.changes)}</strong><span>{t('文件变化', item.changes === 1 ? 'Change' : 'Changes')}</span></div>
      <div><strong>{number(item.skipped)}</strong><span>{t('已跳过', 'Skipped')}</span></div>
    </div>
    <RescueCopy item={item} source={source} />
    {item.skipped > 0 && <details className="skip-summary">
      <summary>{t('哪些内容没有记录？', 'What was skipped?')}</summary>
      {Object.entries(item.skipped_reasons ?? {}).map(([key, value]) =>
        <div className="row between hint" key={key}><span>{exclusion(key)}</span><strong>{number(value)}</strong></div>)}
      <p className="hint">{t('跳过的项目无法通过此版本恢复。目录作为一项统计。', 'Skipped items cannot be recovered from this version. A skipped directory counts once.')}</p>
    </details>}
    <div>
      <div className="row between wrap">
        <h3>{t('变化文件', 'Changed files')}</h3>
        <button type="button" className="text-button compact" onClick={() => setMode('browse')} disabled={!item.files}>
          <Files size={15} />{t('浏览全部文件', 'Browse all files')}
        </button>
      </div>
      {item.paths?.length ? <ul className="paths">
        {item.paths.map(path => <li key={path}><FileCode2 size={15} /><span className="clip" title={path} dir="ltr">{path}</span></li>)}
      </ul> : <p className="hint">{t('本次保存没有列出变化路径。', 'No changed paths were recorded for this save.')}</p>}
      {(item.paths?.length ?? 0) < item.changes && <p className="hint">{t('仅列出部分路径。', 'Only a subset of paths is listed.')}</p>}
    </div>
    <div className="save-git">
      <GitBranch size={16} />
      <span>{git?.available
        ? [git.branch || 'Git', git.head?.slice(0, 8), git.dirty === true ? t('有未提交变更', 'Uncommitted changes')
          : git.dirty === false ? t('保护范围内无改动', 'Clean within coverage') : t('状态未知', 'Status unknown')].filter(Boolean).join(' · ')
        : t('未取得 Git 状态', 'Git status unavailable')}</span>
    </div>
    {mode === 'compare' && <Changes source={source} onClose={() => setMode(null)} onApplied={() => { setMode(null); onApplied() }} />}
    {mode === 'browse' && <FileBrowser source={source} onClose={() => setMode(null)} />}
  </article>
}

function EventNote({ onClose, onSave }: { onClose: () => void; onSave: () => void }) {
  const project = useProject()
  const { t } = useLanguage()
  const { event } = useEventLabels()
  const [text, setText] = useState('')
  const [kind, setKind] = useState<'note' | 'decision' | 'request'>('note')
  const op = useOperation()
  const add = () => op.run(async () => {
    await api.note(project.id, text.trim(), kind)
    onSave()
  })
  return <Modal title={t('记录工程事件', 'Record an event')} onClose={onClose} busy={op.busy} footer={<>
    <button className="button" disabled={op.busy} onClick={onClose}>{t('取消', 'Cancel')}</button>
    <button className="button primary" disabled={op.busy || !text.trim()} onClick={add} data-testid="event-save">{t('保存记录', 'Save event')}</button>
  </>}>
    <Select label={t('事件类型', 'Event type')} value={kind} onChange={value => setKind(value as typeof kind)}>
      {['note','decision','request'].map(key => <option key={key} value={key}>{event(key)}</option>)}
    </Select>
    <textarea aria-label={t('记录内容', 'Event text')} rows={5} maxLength={16000} value={text} onChange={e => setText(e.target.value)} data-testid="event-text"
      placeholder={t('补充需求、决策或尚未完成的工作。请勿输入密钥。', 'Record a requirement, decision or open item. Do not include secrets.')} />
    {op.error && <Alert tone="bad">{op.error}</Alert>}
  </Modal>
}

// An IPC read already sent cannot be cancelled. Serialize just these reads,
// including across a remount, and never share their results between views.
let timelineRead = Promise.resolve()

export function Timeline({ initialSnapshot }: { initialSnapshot?: string }) {
  const project = useProject()
  const { refresh, notify } = useApp()
  const { t, language, time, number } = useLanguage()
  const { reason, event } = useEventLabels()
  const op = useOperation()
  const [tab, setTab] = useState<'versions' | 'events'>('versions')
  const [saves, setSaves] = useState<Snapshot[]>()
  const [events, setEvents] = useState<RecordedEvent[]>()
  const [selected, setSelected] = useState<Snapshot>()
  const [noting, setNoting] = useState(false)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const limit = 80
  const [offset, setOffset] = useState(0)
  const [revision, setRevision] = useState(0)
  const versions = tab === 'versions'
  const total = versions ? project.snapshots : project.events
  function page(nextOffset: number, nextTab: 'versions' | 'events' = tab) {
    if (nextOffset !== offset || nextTab !== tab) {
      setSaves(undefined)
      setEvents(undefined)
      setSelected(undefined)
      setPending(false)
    }
    setError('')
    setTab(nextTab)
    setOffset(nextOffset)
    setRevision(n => n + 1)
  }
  useEffect(() => {
    let live = true
    let timer: number | undefined
    let delay = 1000
    setError('')
    function queue() {
      if (live) timelineRead = timelineRead.then(read, read)
    }
    function defer(reply: { pending: true }) {
      if (reply?.pending !== true) throw new Error('INVALID_TIMELINE_RESPONSE')
      setPending(true)
      timer = window.setTimeout(queue, delay)
      delay = Math.min(5000, delay * 2)
    }
    async function read() {
      if (!live) return
      try {
        if (versions) {
          const rows = await api.history(project.id, limit, offset)
          if (!live) return
          if (!Array.isArray(rows)) return defer(rows)
          setSaves(rows)
          const initial = revision === 0 ? rows.find(s => s.id === initialSnapshot) : undefined
          setSelected(previous => previous ?? initial ?? rows[0])
        } else {
          const rows = await api.events(project.id, limit, offset)
          if (!live) return
          if (!Array.isArray(rows)) return defer(rows)
          setEvents(rows)
        }
        setPending(false)
      } catch (e) {
        if (!live) return
        setPending(false)
        setError(readableError(e, t))
      }
    }
    queue()
    return () => { live = false; window.clearTimeout(timer) }
  }, [project.id, versions, offset, revision, language, offset ? 0 : total])
  // Compare what the user sees, including translated aliases and timestamps
  // rounded to seconds. Never derive a version identifier from a page index.
  const entries = useMemo(() => {
    const rows = (saves ?? []).map(item => ({ item, label: reason(item.reason), when: time(item.at) }))
    const groups = new Map<string, typeof rows>()
    for (const row of rows) {
      const key = row.label + '\n' + row.when
      const bucket = groups.get(key)
      if (bucket) bucket.push(row)
      else groups.set(key, [row])
    }
    for (const group of groups.values()) {
      if (group.length < 2) continue
      // Prefixes can collide too. Extend until the group is distinguishable.
      const longest = Math.max(...group.map(row => row.item.id.length))
      let width = 6
      while (width < longest && new Set(group.map(row => row.item.id.slice(0, width))).size < group.length) {
        width += 2
      }
      for (const row of group) row.label += ' · ' + row.item.id.slice(0, width)
    }
    return rows
  }, [saves, language])
  const current = selected
  const capture = () => op.run(async () => {
    const saved = await api.capture(project.id)
    if (saved) { setOffset(0); setSelected(saved); setRevision(n => n + 1) }
    else notify(t('文件与上次保存相同。', 'No changes since the last save.'))
    await refresh()
  })
  const size = versions ? saves?.length : events?.length
  const pagination = total > limit && <div className="pagination">
    <button className="icon-button" onClick={() => page(offset - limit)} disabled={!offset}
      aria-label={t('上一页', 'Previous page')}><ChevronLeft size={16} /></button>
    <span>{number(Math.floor(offset / limit) + 1)} / {number(Math.ceil(total / limit))}</span>
    <button className="icon-button" onClick={() => page(offset + limit)} disabled={offset + limit >= total}
      aria-label={t('下一页', 'Next page')}><ChevronRight size={16} /></button>
  </div>

  return <div className="stack timeline">
    <div className="row between wrap">
      <div className="switch-tabs">
        <button aria-pressed={versions} onClick={() => !versions && page(0, 'versions')}>{t('工程版本', 'Versions')} · {number(project.snapshots)}</button>
        <button aria-pressed={!versions} onClick={() => versions && page(0, 'events')} data-testid="timeline-events">{t('工程事件', 'Events')} · {number(project.events)}</button>
      </div>
      {pagination}
      {versions ? <button className="button" onClick={capture} disabled={op.busy}>
        {op.busy ? <Spinner /> : <Camera size={16} />}{t('保存版本', 'Save version')}
      </button> : <button className="button" onClick={() => setNoting(true)} data-testid="event-add"><Plus size={16} />{t('添加记录', 'Add event')}</button>}
    </div>
    {(error || op.error) && <Alert tone="bad">{error || op.error}</Alert>}
    {!versions && project.session_linked && project.session_partial && <Alert>
      {t('关联的会话仅读取了一部分，事件可能不完整。', 'Only part of the linked session was read. Some events may be missing.')}
    </Alert>}
    {pending ? <div className="row hint" role="status" data-testid="timeline-pending">
      {t('记录正在更新，会自动刷新。', 'Records are updating. This view will refresh automatically.')}
    </div> : size === undefined && !error && <Spinner />}
    {versions && current && <div className="card timeline-master">
      <aside className="save-list" aria-label={t('版本列表', 'Saved versions')}>
        {entries.map(({ item, label, when }) => <button key={item.id} aria-pressed={current.id === item.id}
          onClick={() => setSelected(item)} data-testid="snapshot">
          <span className="save-dot" />
          <span className="grow">
            <strong className="break">{label}</strong>
            <span className="save-time">{when}</span>
            <span className="hint">{t(`${number(item.changes)} 项变化`, item.changes === 1 ? '1 change' : `${number(item.changes)} changes`)}</span>
          </span>
          <ChevronRight size={15} />
        </button>)}
      </aside>
      <SnapshotDetail item={current} key={current.id} onApplied={() => page(0)}
        label={entries.find(row => row.item.id === current.id)?.label ?? reason(current.reason)} />
    </div>}
    {!versions && events && events.length > 0 && <section className="card events">
      {events.map(item => <article key={item.id} className="event">
        <div className="event-icon">{item.kind === 'test' ? <ListChecks size={16} /> : <NotebookPen size={16} />}</div>
        <div className="grow">
          <div className="row wrap"><strong>{event(item.kind)}</strong><time>{time(item.at)}</time></div>
          <pre>{item.text}</pre>
          {item.source && <div className="hint break">{item.source}</div>}
        </div>
      </article>)}
    </section>}
    {size === 0 && !pending && !error && <div className="card"><Empty icon={versions ? Clock3 : NotebookPen}
      title={versions ? t('还没有工程版本', 'No versions yet') : t('还没有工程事件', 'No events yet')}>
      {versions ? t('保存文件变化后，版本时间线将从这里开始。', 'The timeline begins with the first saved version.')
        : t('手动记录事件，或在“恢复与交接”中关联已授权的会话。', 'Add an event or link a session in Recovery & handoff.')}
    </Empty></div>}
    {noting && <EventNote onClose={() => setNoting(false)} onSave={() => {
      setNoting(false)
      page(0)
      void refresh()
    }} />}
  </div>
}

