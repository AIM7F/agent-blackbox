import { useEffect, useMemo, useState } from 'react'
import { Check, FileMinus2, FilePenLine, FilePlus2, RefreshCw, Search, ShieldCheck } from 'lucide-react'
import { api } from './api'
import type { Change, Preview } from './api'
import { readableError, useApp, useOperation, useProject } from './app-context'
import { diffLines } from './diff'
import { useLanguage } from './locale'
import { Alert, Empty, Modal, Spinner } from './shared'

export type Comparison =
  | { type: 'snapshot'; id: string; at: string }
  | { type: 'proposal'; id: string; at: string; blocked: boolean }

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

export function FilePreview({ source, path, current }: { source: Comparison, path: string, current?: Change }) {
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
      : api.preview(project.id, source.id, path)
    request.then(value => {
      if (!active) return
      if (current && 'before_hash' in value && current.before !== value.before_hash) {
        setError(t('当前文件在比较后又发生了变化。请重新比较。', 'The file changed after comparison. Refresh the comparison.'))
      } else setPreview(value)
    }).catch(e => { if (active) setError(readableError(e, t)) })
    return () => { active = false }
  }, [source.type, source.id, project.id, path, current, language])
  return <div className="file-preview">
    <div className="file-title" title={path} dir="ltr">{path}</div>
    {error ? <Alert tone="bad">{error}</Alert> : preview ? <ContentDiff preview={preview} /> : <Spinner />}
  </div>
}

function ChangeLabel({ change }: { change: Change }) {
  const { t } = useLanguage()
  const Icon = change.kind === 'added' ? FilePlus2 : change.kind === 'deleted' ? FileMinus2 : FilePenLine
  const label = change.kind === 'added' ? t('新建', 'Add') : change.kind === 'deleted' ? t('删除', 'Delete') : t('替换', 'Replace')
  return <span className={'change-label ' + change.kind}><Icon size={14} />{label}</span>
}

export function Changes({ source, onClose, onApplied }: {
  source: Comparison, onClose: () => void, onApplied: () => void
}) {
  const { t, time, number, language } = useLanguage()
  const { notify, refresh } = useApp()
  const project = useProject()
  const op = useOperation()
  const [changes, setChanges] = useState<Change[]>()
  const [selected, setSelected] = useState(new Set<string>())
  const [active, setActive] = useState('')
  const [filter, setFilter] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState('')
  const merging = source.type === 'proposal'
  const blocked = merging && (source.blocked || changes?.some(c => c.conflict))
  const action = merging ? t('合并', 'Integrate') : t('恢复', 'Restore')

  useEffect(() => {
    let alive = true
    setChanges(undefined)
    setError('')
    setConfirm(false)
    setFilter('')
    const request = source.type === 'proposal' ? api.proposals(project.id, source.id) : api.diff(project.id, source.id)
    request.then(data => {
      if (!alive) return
      setChanges(data)
      setActive(data[0]?.path ?? '')
      setSelected(new Set(data.filter(item => !item.conflict).map(item => item.path)))
    }).catch(e => { if (alive) setError(readableError(e, t)) })
    return () => { alive = false }
  }, [source.type, source.id, project.id, revision, language])

  const visible = (changes ?? []).filter(c => c.path.toLowerCase().includes(filter.trim().toLowerCase()))
  const chosen = (changes ?? []).filter(c => selected.has(c.path) && !c.conflict)
  const match = changes?.find(c => c.path === active)
  const all = Boolean(changes?.length && chosen.length === changes.length)
  const removed = chosen.filter(c => c.kind === 'deleted').length
  const replaced = chosen.filter(c => c.kind === 'modified').length
  function toggle(path: string) {
    const next = new Set(selected)
    if (next.has(path)) next.delete(path)
    else next.add(path)
    setSelected(next)
  }
  function apply() {
    if (blocked || !confirm || !chosen.length) return
    void op.run(async () => {
      if (merging) await api.integrate(project.id, source.id, chosen)
      else await api.restore(project.id, source.id, chosen)
      await refresh()
      notify(merging ? t('已合并所选文件。原版本已备份。', 'Selected files integrated. A backup was saved.')
        : t('已恢复所选文件。可在时间线查看恢复前的备份。', 'Selected files restored. A safety backup is on the timeline.'))
      onApplied()
    })
  }

  const title = confirm ? (merging ? t('确认合并', 'Confirm integration') : t('确认恢复', 'Confirm restore'))
    : (merging ? t('审查协作成果', 'Review proposed changes') : t('比较历史版本', 'Compare with saved version'))
  return <Modal title={title} wide={!confirm} onClose={onClose} busy={op.busy} footer={<>
    {confirm ? <>
      <button className="button" disabled={op.busy} onClick={() => { op.clear(); setConfirm(false) }}>{t('返回比较', 'Back to comparison')}</button>
      <button className={'button ' + (removed || replaced ? 'danger' : 'primary')} disabled={op.busy || blocked || !chosen.length}
        onClick={apply} data-testid="confirm-file-write">
        {op.busy ? <Spinner /> : <ShieldCheck size={16} />}
        {merging ? t('备份并合并', 'Back up and integrate') : t('备份并恢复', 'Back up and restore')}
      </button>
    </> : <>
      <button className="text-button compact" onClick={() => setRevision(n => n + 1)} disabled={!changes && !error}>
        <RefreshCw size={15} />{t('重新比较', 'Compare again')}
      </button>
      <div className="grow" />
      <button className="button" onClick={onClose}>{t('关闭', 'Close')}</button>
      {!blocked && Boolean(changes?.length) && <button className="button primary" disabled={!chosen.length}
        data-testid="review-file-write" onClick={() => setConfirm(true)}>{action} · {number(chosen.length)}</button>}
    </>}
  </>}>
    {confirm ? <>
      <p>{t('以下操作将修改工程', 'These changes will update')} <strong>{project.name}</strong></p>
      <div className="hint break">{project.root}</div>
      <Alert>{t(`新建 ${chosen.length - removed - replaced} 项，替换 ${replaced} 项，删除 ${removed} 项。操作前先保存安全备份。`,
        `Add ${chosen.length - removed - replaced}, replace ${replaced}, delete ${removed}. A safety backup will be made first.`)}</Alert>
      <div className="confirm-files">{chosen.map(c => <div key={c.path}><ChangeLabel change={c} /><span dir="ltr">{c.path}</span></div>)}</div>
      {op.error && <Alert tone="bad">{op.error}</Alert>}
    </> : <>
      {error && <Alert tone="bad">{error}</Alert>}
      {!changes && !error && <div className="row"><Spinner />{t('正在比较当前工程…', 'Comparing current project…')}</div>}
      {changes && !changes.length && <Empty icon={Check} title={t('没有可应用的文件差异', 'No applicable differences')}>
        {t('仅比较保护范围内的文件。', 'Only files inside protection coverage were compared.')}
      </Empty>}
      {changes && changes.length > 0 && <>
        <p className="small-text">{t('当前工程', 'Current project')} → {merging ? t('协作结果', 'Proposed result') : time(source.at)} · {t('列表显示实际将执行的文件操作。', 'The list shows the actions that will be applied.')}</p>
        {blocked && <Alert>{t('存在冲突或尚未通过审查。请先查看任务详情并处理问题。', 'Conflicts or a pending review prevent integration. Check the tasks first.')}</Alert>}
        <div className="review-grid">
          <div className="change-list">
            <div className="change-filter">
              <label className="search"><Search size={15} />
                <input type="search" placeholder={t('筛选文件', 'Filter files')} aria-label={t('筛选文件', 'Filter files')}
                  value={filter} onChange={event => setFilter(event.target.value)} />
              </label>
              {!blocked && <label className="check-line"><input type="checkbox" checked={all}
                onChange={() => setSelected(all ? new Set() : new Set(changes.map(c => c.path)))} />
                {t('选择全部文件', 'Select all files')} ({number(chosen.length)}/{number(changes.length)})</label>}
            </div>
            <div className="change-scroll">
              {!visible.length && <p className="hint">{t('没有匹配的文件', 'No matching files')}</p>}
              {visible.map(c => <div className={'change-item ' + (active === c.path ? 'selected' : '')} key={c.path}>
                {!blocked && <input aria-label={c.path} type="checkbox" checked={selected.has(c.path)}
                  onChange={() => toggle(c.path)} />}
                <button onClick={() => setActive(c.path)} title={c.path}>
                  <span className="break" dir="ltr">{c.path}</span>
                  <ChangeLabel change={c} />{c.conflict && <span className="bad">{t('冲突', 'Conflict')}</span>}
                </button>
              </div>)}
            </div>
          </div>
          {match && <FilePreview key={active} path={active} current={match} source={source} />}
        </div>
      </>}
    </>}
  </Modal>
}

