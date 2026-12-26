import { useEffect, useId, useRef } from 'react'
import type { ReactNode } from 'react'
import {
  AlertCircle, Box, Check, ChevronDown, CircleCheck, Code2, Diamond,
  LoaderCircle, Sparkles, TriangleAlert, X,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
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
  const Icon = id === 'codex' ? Code2 : id === 'claude' ? Sparkles : Diamond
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
  return <div className={`alert ${tone}`} role={tone === 'bad' ? 'alert' : 'note'}>
    <Icon aria-hidden="true" size={17} /><div>{children}</div>
  </div>
}

export function Modal({ title, onClose, children, footer, wide, busy }: {
  title: string, onClose: () => void, children: ReactNode, footer?: ReactNode,
  wide?: boolean, busy?: boolean,
}) {
  const { t } = useLanguage()
  const id = useId()
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={ref} aria-labelledby={id} className={wide ? 'modal wide' : 'modal'}
    onCancel={e => { e.preventDefault(); if (!busy) onClose() }}>
    <div className="modal-header">
      <h2 id={id}>{title}</h2>
      <button type="button" disabled={busy} aria-label={t('关闭', 'Close')} className="icon-button"
        onClick={onClose}><X size={18} /></button>
    </div>
    <div className="modal-body">{children}</div>
    {footer && <div className="modal-footer">{footer}</div>}
  </dialog>
}

export function Confirm({ title, children, confirm, onConfirm, onClose, busy, danger, error }: {
  title: string, children: ReactNode, confirm: string, onConfirm: () => void,
  onClose: () => void, busy: boolean, danger?: boolean, error?: string | null,
}) {
  const { t } = useLanguage()
  return <Modal title={title} onClose={onClose} busy={busy} footer={<>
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
