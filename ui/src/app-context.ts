import { createContext, useCallback, useContext, useRef, useState } from 'react'
import type { AgentId, Profile, Project, State, WorkScope } from './api'
import type { Translate } from './locale'
import { agentName, useLanguage } from './locale'

export type Page = 'overview' | 'timeline' | 'recovery' | 'settings'
export type RecoveryMode = 'recover' | 'handoff'
export type Location = { page: Page; mode?: RecoveryMode; run?: string; snapshot?: string; focus?: 'agents' | 'team' }
export type TeamDraft = { goal: string; selection: string[] | null; composing: boolean; workScope?: WorkScope }

export type AppContextValue = {
  state: State
  project?: Project
  focus?: Location['focus']
  teamDraft: TeamDraft
  saveTeamDraft: (draft: TeamDraft | null) => void
  go: (location: Location) => void
  refresh: (rescan?: boolean) => Promise<void>
  notify: (text: string) => void
  addProject: () => void
  selectProject: (id: string) => void
}
export const AppContext = createContext<AppContextValue | null>(null)
export function useApp() {
  const app = useContext(AppContext)
  if (!app) throw Error('App context unavailable')
  return app
}

export function useProject() {
  const { project } = useApp()
  if (!project) throw Error('Project unavailable')
  return project
}

export function readableError(error: unknown, t: Translate) {
  const message = error instanceof Error ? error.message.replace(/^Error invoking remote method '[^']+': (?:Error: )?/, '') : ''
  if (message && message.length < 480 && !/^(?:[A-Z_0-9]+$|Traceback|TypeError:|ReferenceError:|SyntaxError:)/.test(message)) return message
  return t('这次操作没有完成。请检查文件夹是否可用，再重试。', 'This action could not finish. Check that the folder is available, then retry.')
}

export function useOperation() {
  const { t } = useLanguage()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const inFlight = useRef(false)

  async function run(work: () => Promise<void>) {
    if (inFlight.current) return false
    inFlight.current = true
    setBusy(true)
    setError('')
    try {
      await work()
      return true
    } catch (e) {
      setError(readableError(e, t))
      return false
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }
  const clear = useCallback(() => setError(''), [])
  return { busy, error, clear, run }
}

export function profileKey(profile: Pick<Profile,'id' | 'profile'>) {
  return JSON.stringify([profile.id, profile.profile || null])
}

export function profileName(profile: Profile) {
  const name = agentName(profile.id)
  return profile.profile ? name + ' · ' + profile.label : name
}

export function projectProfile(project: Project): Profile {
  return { id: project.agent, label: project.profile_label, profile: project.profile }
}

export function agentAvailable(state: State, id: AgentId, profile?: string | null) {
  return !state.offline_preview && !state.blocked_agents.includes(id) && state.agents.some(agent =>
    agent.id === id && agent.available && (Boolean(profile) || agent.default_profile_valid !== false))
}

export function suggestedTeam(state: State, project: Project) {
  const available = state.profiles.filter(p => agentAvailable(state, p.id, p.profile))
  const preferredKey = profileKey(projectProfile(project))
  const preferred = available.find(p => profileKey(p) === preferredKey)
    ?? (project.profile ? undefined : available.find(p => !p.profile))
  return preferred ? [profileKey(preferred)] : []
}

