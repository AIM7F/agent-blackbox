import { createContext, useContext } from 'react'

export type Language = 'zh' | 'en'
export type Translate = (zh: string, en: string) => string
export const LanguageContext = createContext<Language>('zh')

export function useLanguage() {
  const language = useContext(LanguageContext)
  const locale = language === 'zh' ? 'zh-CN' : 'en-US'
  const t: Translate = (zh, en) => language === 'zh' ? zh : en

  function time(value?: string | null, short = false) {
    if (!value) return t('尚无记录', 'No record yet')
    const date = new Date(value)
    if (!Number.isFinite(date.getTime())) return t('时间未知', 'Time unknown')
    const today = date.toDateString() === new Date().toDateString()
    const format: Intl.DateTimeFormatOptions = {
      hour: '2-digit', minute: '2-digit', hour12: false,
    }
    if (!short || !today) {
      format.month = 'short'
      format.day = 'numeric'
      if (date.getFullYear() !== new Date().getFullYear()) format.year = 'numeric'
    }
    if (!short) format.second = '2-digit'
    return new Intl.DateTimeFormat(locale, format).format(date)
  }

  function number(value: number) {
    return new Intl.NumberFormat(locale).format(value)
  }

  return { language, t, time, number }
}

export function agentName(id: string) {
  switch (id) {
    case 'codex': return 'Codex CLI'
    case 'claude': return 'Claude Code'
    case 'gemini': return 'Gemini CLI'
    case 'antigravity': return 'Antigravity CLI'
    default: return id
  }
}
