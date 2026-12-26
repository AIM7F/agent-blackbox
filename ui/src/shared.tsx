import { useId, useLayoutEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import {
  AlertCircle, Box, Check, ChevronDown, CircleCheck, Code2, Diamond,
  HardDrive, LoaderCircle, Orbit, Sparkles, TriangleAlert, X,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { State } from './api'
import { useLanguage } from './locale'

export function Brand() {
  return (
    <div className="brand" aria-label="Agent Blackbox">
      <span className="brand-mark" aria-hidden="true">
        <Box size={25} strokeWidth={1.8} /><i />
      </span>
      <span>Agent <strong>Blackbox</strong></span>
    </div>
  )
}

export function AgentMark({ id, small = false }: { id: string, small?: boolean }) {
  const Icon = id === 'codex' ? Code2 : id === 'claude' ? Sparkles : id === 'antigravity' ? Orbit : Diamond
  return <span aria-hidden="true" className={`agent-mark ${id} ${small ? 'small' : ''}`}>
    <Icon size={small ? 15 : 20} strokeWidth={2.1} />
  </span>
}

export type Tone = 'good' | 'warn' | 'bad' | 'plain' | 'working'

export function Badge({ tone, children }: { tone: Tone, children: ReactNode }) {
  return <span className={`badge ${tone}`}>
    {tone === 'working' ? <Spinner size={13} /> : <span className="status-dot" />}
    {children}
  </span>
}

export function Spinner({ size = 17 }: { size?: number }) {
  return <LoaderCircle className="spin" aria-hidden="true" size={size} />
}

export function Empty({ icon: Icon, title, children, action }: {
  icon: LucideIcon, title: string, children?: ReactNode, action?: ReactNode
}) {
  return <div className="empty">
    <div className="empty-mark"><Icon aria-hidden="true" size={25} strokeWidth={1.7} /></div>
    <h3>{title}</h3>
    {children && <p>{children}</p>}
    {action}
  </div>
}

export function Alert({ children, tone = 'warn' }: { children: ReactNode, tone?: Tone }) {
  const Icon = tone === 'good' ? CircleCheck : tone === 'bad' ? TriangleAlert : AlertCircle
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (tone === 'bad' && ref.current?.closest('dialog[open]')) {
      ref.current.scrollIntoView({ block: 'nearest' })
    }
  }, [tone])
  return <div ref={ref} className={`alert ${tone}`} role={tone === 'bad' ? 'alert' : 'note'}>
    <Icon aria-hidden="true" size={17} /><div>{children}</div>
  </div>
}

export function HistoryLocation({ state }: { state: Pick<State, 'portable' | 'storage_warning' | 'data_dir'> }) {
  const { t } = useLanguage()
  const content = <>
    <div className="history-heading">
      <HardDrive aria-hidden="true" size={16} />
      <strong>{state.portable ? t('本机历史记录 · 便携版', 'Local history · Portable') : t('本机历史记录', 'Local history')}</strong>
    </div>
    <div className="history-path" dir="ltr" data-testid="history-location">{state.data_dir}</div>
    {state.portable && <p data-testid="portable-privacy">{t(
      'UserData 包含私人工程记录。移动或更新软件时，请完整保留这个文件夹，切勿随程序分享。',
      'UserData holds private project history. Keep the entire folder when moving or updating the app. Leave it out of copies you share with others.'
    )}</p>}
  </>
  return <section className="history-location">
    {state.storage_warning ? <Alert>
      <p className="history-warning" role="status" data-testid="storage-warning">{state.storage_warning}</p>
      {content}
    </Alert> : content}
  </section>
}

export function Modal({ title, onClose, children, footer, wide, busy, describe }: {
  title: string, onClose: () => void, children: ReactNode, footer?: ReactNode,
  wide?: boolean, busy?: boolean, describe?: boolean,
}) {
  const { t } = useLanguage()
  const id = useId()
  const ref = useRef<HTMLDialogElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  // Close while still attached, so Chromium can return focus to the invoking control.
  useLayoutEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  useLayoutEffect(() => {
    heading.current?.focus({ preventScroll: true })
    ref.current?.querySelector('.modal-body')?.scrollTo({ top: 0 })
  }, [title])
  return <dialog ref={ref} aria-labelledby={id} aria-describedby={describe ? id + '-details' : undefined}
    aria-busy={busy || undefined} className={wide ? 'modal wide' : 'modal'}
    onKeyDown={event => {
      // Native dialog Tab order can pass through the browser chrome. Keep it in
      // the desktop window and include scrollable previews and opened details.
      if (event.key !== 'Tab') return
      const targets = Array.from(event.currentTarget.querySelectorAll<HTMLElement>(
        'button,select,input,textarea,summary,[tabindex="0"]'
      )).filter(node => !node.matches(':disabled') && node.getClientRects().length)
      const index = targets.indexOf(document.activeElement as HTMLElement)
      if (index < 0 || (event.shiftKey ? index === 0 : index === targets.length - 1)) {
        event.preventDefault()
        const target = (event.shiftKey ? targets.at(-1) : targets[0]) ?? heading.current
        target?.focus()
      }
    }}
    onCancel={e => { e.preventDefault(); if (!busy) onClose() }}>
    <div className="modal-header">
      <h2 id={id} ref={heading} tabIndex={-1}>{title}</h2>
      <button type="button" disabled={busy} aria-label={t('关闭', 'Close')} className="icon-button"
        onClick={onClose}><X size={18} /></button>
    </div>
    <div id={id + '-details'} className="modal-body" tabIndex={0}>{children}</div>
    {footer && <div className="modal-footer">{footer}</div>}
  </dialog>
}

export function Confirm({ title, children, confirm, onConfirm, onClose, busy, danger, error }: {
  title: string, children: ReactNode, confirm: string, onConfirm: () => void,
  onClose: () => void, busy: boolean, danger?: boolean, error?: string | null,
}) {
  const { t } = useLanguage()
  return <Modal title={title} onClose={onClose} busy={busy} describe footer={<>
    <button type="button" className="button" disabled={busy} onClick={onClose}>{t('取消', 'Cancel')}</button>
    <button type="button" className={danger ? 'button danger' : 'button primary'} disabled={busy} data-testid="confirm-action"
      onClick={onConfirm}>{busy ? <Spinner /> : <Check size={17} />}{confirm}</button>
  </>}>
    {children}
    {error && <Alert tone="bad">{error}</Alert>}
  </Modal>
}

export function Select({ value, onChange, label, children, disabled, id }: {
  value: string, onChange: (value: string) => void, label: string, children: ReactNode,
  disabled?: boolean, id?: string,
}) {
  return <span className="select-wrap">
    <select id={id} data-testid={id} value={value} aria-label={label} disabled={disabled} onChange={e => onChange(e.target.value)}>
      {children}
    </select>
    <ChevronDown size={15} aria-hidden="true" />
  </span>
}

export function ProjectArt() {
  return <div className="project-art" aria-hidden="true">
    <div className="art-grid" />
    <div className="art-platform">
      <div className="art-shadow" />
      <div className="art-slab base"><span /><span /><span /></div>
      <div className="art-slab middle" />
      <div className="art-slab upper" />
      <div className="art-slab document">
        <div className="art-file-head"><i /><i /><i /></div>
        <div className="art-file-code"><i /><i /><i /><i /><i /><i /></div>
      </div>
      <div className="art-status"><Check size={27} strokeWidth={3} /></div>
    </div>
  </div>
}
