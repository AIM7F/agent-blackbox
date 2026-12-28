import { useEffect, useId, useMemo, useState } from 'react'
import { Check, ChevronLeft, ChevronRight, FileMinus2, FilePenLine, FilePlus2, RefreshCw, Search, ShieldCheck } from 'lucide-react'
import { api } from './api'
import type { Change, Preview } from './api'
import { profileName, projectProfile, readableError, useApp, useOperation, useProject } from './app-context'
import { diffLines } from './diff'
import { useLanguage } from './locale'
import { Alert, Empty, Modal, Spinner } from './shared'

export type Comparison =
  | { type: 'snapshot'; id: string; at: string; label: string }
  | { type: 'proposal'; id: string; at: string; blocked: boolean }

// Keep the local source identity visible when multiple profiles protect one checkout.
export function VersionSource({ source, inPlace = false }: {
  source: Extract<Comparison, { type: 'snapshot' }>; inPlace?: boolean
}) {
  const project = useProject()
  const { t, time } = useLanguage()
  return <div className="break" data-testid="version-source">
    <p>{inPlace ? t('以下操作将修改工程', 'These changes will update') : t('来源工程', 'Source project')}
      {' · '}<strong><bdi>{project.name}</bdi></strong> · <bdi>{profileName(projectProfile(project))}</bdi>
      {!project.profile && t(' · 默认环境', ' · Default environment')}</p>
    <div dir="ltr" className="hint" data-testid="version-source-path">{project.root}</div>
    <p>{t('来源版本', 'Source version')} · {source.label} · <time dateTime={source.at}>{time(source.at)}</time></p>
  </div>
}

export const filesPerPage = 80

export function FilePages({ total, offset, onPage }: {
  total: number; offset: number; onPage: (next: number) => void
}) {
  const { t, number } = useLanguage()
  if (total <= filesPerPage) return null
  return <div className="pagination file-pages">
    <button className="icon-button" onClick={() => onPage(offset - filesPerPage)} disabled={!offset}
      aria-label={t('上一页文件', 'Previous files')}><ChevronLeft size={16} /></button>
    <span role="status">{number(Math.floor(offset / filesPerPage) + 1)} / {number(Math.ceil(total / filesPerPage))}</span>
    <button className="icon-button" onClick={() => onPage(offset + filesPerPage)} disabled={offset + filesPerPage >= total}
      aria-label={t('下一页文件', 'Next files')}><ChevronRight size={16} /></button>
  </div>
}

function ContentDiff({ preview }: { preview: Preview }) {
  const { t } = useLanguage()
  const lines = useMemo(() => diffLines(preview.before, preview.after), [preview])
  const [side, setSide] = useState<'changes' | 'before' | 'after'>('changes')
  if (preview.binary) return <Alert>{t('此文件无法显示文字预览。', 'A text preview is unavailable for this file.')}</Alert>
  const visibleSide = !lines && side === 'changes' ? 'after' : side
  const tabs = [
    { id: 'changes', name: t('差异', 'Diff') },
    { id: 'before', name: t('当前文件', 'Current') },
    { id: 'after', name: t('目标文件', 'Target') },
  ] as const
  return <>
    <div className="content-tabs">
      {tabs.map(tab => <button key={tab.id} disabled={tab.id === 'changes' && !lines}
        aria-pressed={tab.id === visibleSide} onClick={() => setSide(tab.id)}>{tab.name}</button>)}
    </div>
    {preview.truncated && <div className="preview-note">{t('文件较长，仅显示开头部分。确认操作将写入完整文件。', 'Preview shortened. The action applies the entire file.')}</div>}
    {!lines && <div className="preview-note">{t('改动较多，请切换查看当前和目标文件。', 'Large change. Compare the current and target tabs.')}</div>}
    {visibleSide === 'changes' && lines
      ? lines.length && lines.some(line => line.kind !== 'same')
        ? <div className="line-diff" tabIndex={0} dir="ltr">
          {lines.map((line, index) => <div className={'diff-line ' + line.kind} key={index}>
            <span>{line.before ?? ''}</span><span>{line.after ?? ''}</span>
            <b>{line.kind === 'added' ? '+' : line.kind === 'deleted' ? '−' : ' '}</b>
            <code>{line.text || ' '}</code>
          </div>)}
        </div>
        : <div className="preview-note">{t('这段预览未显示行内文字差异。文件仍可能有编码、换行或空文件变化。', 'No changed text lines in this preview. Encoding, line endings or an empty file may differ.')}</div>
      : <pre className="source-preview" tabIndex={0} dir="ltr">
        {visibleSide !== 'changes' && (preview[visibleSide] === null ? t('文件不存在', 'File absent') : preview[visibleSide] || t('空文件', 'Empty file'))}
      </pre>}
  </>
}

function SavedContent({ preview, path }: { preview: Preview; path: string }) {
  const { t } = useLanguage()
  if (preview.binary || preview.after === null) return <Alert>{t('此文件无法显示文字预览。', 'A text preview is unavailable for this file.')}</Alert>
  return <>
    {preview.truncated && <div>
      <div className="preview-note">{t('文件较长，仅显示已保存内容的开头部分。', 'Preview shortened. Only the beginning of this saved file is shown.')}</div>
    </div>}
    <pre className="source-preview" role="region" tabIndex={0} dir="ltr" data-testid="saved-file-content"
      aria-label={t('已保存的文件内容', 'Saved file contents') + ' · ' + path}>
      {preview.after || t('空文件', 'Empty file')}
    </pre>
  </>
}

type PreviewProps = { path: string } & (
  | { savedOnly: true; source: Extract<Comparison, { type: 'snapshot' }>; current?: never; markStale?: never }
  | { savedOnly?: false; source: Comparison; current: Change; markStale: (stale: boolean) => void }
)

export function FilePreview({ source, path, current, markStale, savedOnly }: PreviewProps) {
  const project = useProject()
  const { t, language } = useLanguage()
  const [preview, setPreview] = useState<Preview>()
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    setError('')
    setPreview(undefined)
    const request = source.type === 'proposal'
      ? api.proposalPreview(project.id, source.id, path)
      : api.preview(project.id, source.id, path, savedOnly)
    request.then(value => {
      if (!active) return
      if (current && (('before_hash' in value && current.before !== value.before_hash) ||
        ('after_hash' in value && current.after !== value.after_hash))) {
        markStale?.(true)
        setError(t('当前文件在比较后又发生了变化。请重新比较。', 'The file changed after comparison. Refresh the comparison.'))
      } else setPreview(value)
    }).catch(e => { if (active) setError(readableError(e, t)) })
    return () => { active = false }
  }, [source.type, source.id, project.id, path, savedOnly, current, language, markStale])
  return <div className="file-preview">
    <div className="file-title" title={path} dir="ltr">{savedOnly && t('已保存的版本 · ', 'Saved version · ')}{path}</div>
    {error ? <Alert tone="bad">{error}</Alert> : !preview ? <Spinner />
      : savedOnly ? <SavedContent preview={preview} path={path} /> : <ContentDiff preview={preview} />}
  </div>
}

function ChangeLabel({ change, id }: { change: Change; id?: string }) {
  const { t } = useLanguage()
  const Icon = change.kind === 'added' ? FilePlus2 : change.kind === 'deleted' ? FileMinus2 : FilePenLine
  const label = change.kind === 'added' ? t('新建', 'Add') : change.kind === 'deleted' ? t('删除', 'Delete') : t('替换', 'Replace')
  return <span id={id} className={'change-label ' + change.kind}><Icon aria-hidden="true" size={14} />{label}</span>
}

type ComparisonResult = {
  scope: string; request: string; changes: Change[]; selected: Set<string>; refreshed: boolean
}

function sameAction(old: Change, next: Change) {
  if (old.conflict || next.conflict || old.kind !== next.kind || old.source !== next.source ||
      old.before !== next.before || old.after !== next.after) return false
  // A null content identifier proves absence only on the correct side of an add or delete.
  const known = (id: string | null) => typeof id === 'string' && id.trim().length > 0
  switch (next.kind) {
    case 'added': return next.before === null && known(next.after)
    case 'deleted': return known(next.before) && next.after === null
    case 'modified': return known(next.before) && known(next.after) && next.before !== next.after
    default: return false
  }
}

function selectionFor(changes: Change[], previous?: ComparisonResult) {
  if (!previous) return new Set(changes.filter(item => !item.conflict).map(item => item.path))
  // Intersect only with the immediately preceding result. An item that vanished
  // and later came back must be reviewed again, even if its name is unchanged.
  const selected = new Map<string, Change>()
  for (const item of previous.changes) {
    if (previous.selected.has(item.path)) selected.set(item.path, item)
  }
  const retained = new Set<string>()
  for (const item of changes) {
    const old = selected.get(item.path)
    if (old && sameAction(old, item)) retained.add(item.path)
  }
  return retained
}

export function Changes({ source, onClose, onApplied }: {
  source: Comparison, onClose: () => void, onApplied: () => void
}) {
  const { t, time, number, language } = useLanguage()
  const { notify, refresh, state } = useApp()
  const project = useProject()
  const op = useOperation()
  const [result, setResult] = useState<ComparisonResult>()
  const [reviewing, setReviewing] = useState<ComparisonResult>()
  const [submitted, setSubmitted] = useState('')
  const [active, setActive] = useState('')
  const [filter, setFilter] = useState('')
  const [offset, setOffset] = useState(0)
  const [confirmOffset, setConfirmOffset] = useState(0)
  const actionLabel = useId()
  const [stale, setStale] = useState(false)
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState('')
  const merging = source.type === 'proposal'
  const scope = JSON.stringify([project.id, source.type, source.id])
  const viewOnly = merging && !!state.offline_preview
  const unavailable = merging && (viewOnly || source.blocked)
  const requestKey = JSON.stringify([scope, revision, language, unavailable])
  // Invalidate the confirmation immediately, including while a refresh is in
  // flight. Only a new review of this exact selection can enable the write.
  const current = result?.request === requestKey ? result : undefined
  const changes = current?.changes
  const selected = current?.selected ?? new Set<string>()
  const confirm = !!current && reviewing === current
  const blocked = unavailable || changes?.some(c => c.conflict)
  const action = merging ? t('合并', 'Integrate') : t('恢复', 'Restore')

  useEffect(() => {
    let alive = true
    setError('')
    setReviewing(undefined)
    setConfirmOffset(0)
    setFilter('')
    setStale(false)
    setOffset(0)
    const request = source.type === 'proposal' ? api.proposals(project.id, source.id) : api.diff(project.id, source.id)
    request.then(data => {
      if (!alive) return
      setResult(last => {
        const previous = last?.scope === scope ? last : undefined
        return { scope, request: requestKey, changes: data, selected: selectionFor(data, previous),
          refreshed: !!previous }
      })
      setActive(data[0]?.path ?? '')
    }).catch(e => { if (alive) setError(readableError(e, t)) })
    return () => { alive = false }
  }, [requestKey])

  const needle = filter.trim().toLowerCase()
  const visible = useMemo(() => needle ? changes?.filter(c => c.path.toLowerCase().includes(needle)) ?? []
    : (changes ?? []), [changes, needle])
  const chosen = useMemo(() => (changes ?? []).filter(c => selected.has(c.path) && !c.conflict), [changes, selected])
  const page = visible.slice(offset, offset + filesPerPage)
  const match = page.find(c => c.path === active) ?? page[0]
  const matching = needle ? visible.filter(c => selected.has(c.path)).length : chosen.length
  const hidden = chosen.length - matching
  const all = Boolean(visible.length && matching === visible.length)
  const removed = chosen.filter(c => c.kind === 'deleted').length
  const replaced = chosen.filter(c => c.kind === 'modified').length
  function setSelected(paths: Set<string>) {
    setResult(last => last && last === current ? { ...last, selected: paths } : last)
  }
  function toggleMatches() {
    const next = new Set(selected)
    for (const item of visible) {
      if (all) next.delete(item.path)
      else if (!item.conflict) next.add(item.path)
    }
    setSelected(next)
  }
  function toggle(path: string) {
    const next = new Set(selected)
    if (next.has(path)) next.delete(path)
    else next.add(path)
    setSelected(next)
  }
  function apply() {
    if (blocked || stale || !confirm || !chosen.length || submitted === requestKey) return
    // Losing a response does not prove that a write was never committed.
    setSubmitted(requestKey)
    void op.run(async () => {
      const receipt = merging ? await api.integrate(project.id, source.id, chosen)
        : await api.restore(project.id, source.id, chosen)
      await refresh()
      if (receipt?.cleanup_pending) {
        notify(t('已写入并备份。临时文件被占用，后续保存已暂停。请关闭占用程序后点「保存版本」。',
          'The changes and backup were saved. Close programs holding the files, then choose Save version.'))
      } else {
        notify(merging ? t('已合并所选文件。原版本已备份。', 'Selected files integrated. A backup was saved.')
          : t('已恢复所选文件。可在时间线查看恢复前的备份。', 'Selected files restored. A safety backup is on the timeline.'))
      }
      onApplied()
    })
  }

  const title = viewOnly ? t('查看提案', 'View proposal')
    : confirm ? (merging ? t('确认合并', 'Confirm integration') : t('确认恢复', 'Confirm restore'))
    : (merging ? t('审查协作成果', 'Review proposed changes') : t('比较历史版本', 'Compare with saved version'))
  return <Modal title={title} wide={!confirm} onClose={onClose} busy={op.busy} footer={<>
    {confirm ? <>
      <button className="button" disabled={op.busy} onClick={() => { op.clear(); setReviewing(undefined) }}>{t('返回比较', 'Back to comparison')}</button>
      <button className={'button ' + (removed || replaced ? 'danger' : 'primary')} disabled={op.busy || blocked || stale || !chosen.length || submitted === requestKey}
        onClick={apply} data-testid="confirm-file-write">
        {op.busy ? <Spinner /> : <ShieldCheck size={16} />}
        {merging ? t('备份并合并', 'Back up and integrate') : t('备份并恢复', 'Back up and restore')}
      </button>
    </> : <>
      <button className="text-button compact" data-testid="compare-again" onClick={() => { op.clear(); setRevision(n => n + 1) }} disabled={!changes && !error}>
        <RefreshCw size={15} />{t('重新比较', 'Compare again')}
      </button>
      <div className="grow" />
      <button className="button" onClick={onClose}>{t('关闭', 'Close')}</button>
      {!blocked && Boolean(changes?.length) && <button className="button primary" disabled={stale || !chosen.length || submitted === requestKey}
        data-testid="review-file-write" onClick={() => { setConfirmOffset(0); setReviewing(current) }}>{action} · {number(chosen.length)}</button>}
    </>}
  </>}>
    {confirm ? <>
      {source.type === 'snapshot' ? <VersionSource source={source} inPlace /> : <>
        <p>{t('以下操作将修改工程', 'These changes will update')} <strong>{project.name}</strong></p>
        <div className="hint break">{project.root}</div>
      </>}
      <Alert>{t(`新建 ${chosen.length - removed - replaced} 项，替换 ${replaced} 项，删除 ${removed} 项。操作前先保存安全备份。`,
        `Add ${chosen.length - removed - replaced}, replace ${replaced}, delete ${removed}. A safety backup will be made first.`)}</Alert>
      <div className="confirm-files" key={confirmOffset} tabIndex={0}>{chosen.slice(confirmOffset, confirmOffset + filesPerPage).map(c =>
        <div key={c.path}><ChangeLabel change={c} /><span dir="ltr">{c.path}</span></div>)}</div>
      <FilePages total={chosen.length} offset={confirmOffset} onPage={setConfirmOffset} />
      {op.error && <Alert tone="bad">{op.error}</Alert>}
    </> : <>
      {submitted === requestKey && <Alert>{t('本次确认已使用。请先核对当前文件，如需继续，请重新比较。', 'This confirmation has been used. Check the files and compare again before continuing.')}</Alert>}
      {error && <Alert tone="bad">{error}</Alert>}
      {!changes && !error && <div className="row"><Spinner />{t('正在比较当前工程…', 'Comparing current project…')}</div>}
      {current?.refreshed && !viewOnly && <p className="small-text" role="status" data-testid="selection-refreshed">
        {t('仅保留了未变化的已选项。请核对新增或变化的文件。', 'Only unchanged selections were kept. Review new or changed files.')}
      </p>}
      {changes && !changes.length && <Empty icon={Check} title={t('没有可应用的文件差异', 'No applicable differences')}>
        {t('仅比较保护范围内的文件。', 'Only files inside protection coverage were compared.')}
      </Empty>}
      {changes && changes.length > 0 && <>
        <p className="small-text">{t('当前工程', 'Current project')} → {merging ? t('协作结果', 'Proposed result') : time(source.at)} · {viewOnly
          ? t('仅供查看，不会修改工程文件。', 'View only. Project files will not change.')
          : t('列表显示实际将执行的文件操作。', 'The list shows the actions that will be applied.')}</p>
        {viewOnly && changes.some(change => change.review_drift) && <Alert>{t('审查后工程文件有变化。', 'Project files have changed since review.')}</Alert>}
        {blocked && !viewOnly && <Alert>{changes.some(change => change.review_drift)
          ? t('审查后工程文件有变化，暂时不能合并。原提案已保留。请根据当前工程重新发起协作，或还原到审查时的状态后重新比较。',
            'The project changed after review. Your proposal is safe. Start a new run with the current files or compare again after restoring the reviewed state.')
          : t('存在冲突或尚未通过审查。请先查看任务详情并处理问题。', 'Conflicts or a pending review prevent integration. Check the tasks first.')}</Alert>}
        {stale && <Alert tone="bad">{t('文件已有变化，请先重新比较。', 'Files changed. Compare again before proceeding.')}</Alert>}
        {!blocked && hidden > 0 && <div className="row between wrap filter-notice">
          <span role="status">{t(`另有 ${number(hidden)} 项已选文件被筛选隐藏。`,
            hidden === 1 ? '1 selected file is hidden by the filter.' : `${number(hidden)} selected files are hidden by the filter.`)}</span>
          <button className="text-button compact" data-testid="select-matches"
            onClick={() => setSelected(new Set(visible.filter(c => !c.conflict).map(c => c.path)))}>
            {t('仅选择匹配项', 'Select matches only')}
          </button>
        </div>}
        <div className="review-grid">
          <div className="change-list">
            <div className="change-filter">
              <label className="search"><Search size={15} />
                <input type="search" placeholder={t('筛选文件', 'Filter files')} aria-label={t('筛选文件', 'Filter files')}
                  value={filter} onChange={event => { setOffset(0); setFilter(event.target.value) }} />
              </label>
              {!blocked && <label className="check-line"><input type="checkbox" checked={all} disabled={!visible.length}
                ref={node => { if (node) node.indeterminate = matching > 0 && !all }} onChange={toggleMatches} />
                {needle ? t('选择匹配项', 'Select matches') : t('选择全部文件', 'Select all files')} ({number(matching)}/{number(visible.length)})</label>}
            </div>
            <div className="change-scroll" key={offset + ':' + needle}>
              {!visible.length && <p className="hint">{t('没有匹配的文件', 'No matching files')}</p>}
              {page.map((c, index) => <div className={'change-item ' + (match?.path === c.path ? 'selected' : '')} key={c.path}>
                {!blocked && <input aria-label={c.path} aria-describedby={actionLabel + '-' + index} type="checkbox" checked={selected.has(c.path)}
                  onChange={() => toggle(c.path)} />}
                <button onClick={() => setActive(c.path)} title={c.path} aria-pressed={match?.path === c.path}>
                  <span className="break" dir="ltr">{c.path}</span>
                  <ChangeLabel change={c} id={actionLabel + '-' + index} />{c.conflict && <span className="bad">{t('冲突', 'Conflict')}</span>}
                </button>
              </div>)}
            </div>
            <FilePages total={visible.length} offset={offset} onPage={setOffset} />
          </div>
          {match && <FilePreview key={match.path} path={match.path} current={match} markStale={setStale} source={source} />}
        </div>
      </>}
    </>}
  </Modal>
}

