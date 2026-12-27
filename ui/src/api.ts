export type Language = 'zh' | 'en'
export type AgentId = 'codex' | 'claude' | 'gemini' | 'antigravity'
export type Agent = { id: AgentId; name: string; available: boolean; path: string | null; reason?: string; default_profile_valid?: boolean }
export type Profile = { id: AgentId; label: string; profile: string | null }
export type Project = {
  id: string; root: string; name: string; active: boolean; agent: AgentId
  profile: string | null; profile_label: string; goal: string; notes: string
  constraints: string; architecture: string; next_steps: string
  last_saved: string | null; last_checked: string | null; error: string | null
  session_partial: boolean; session_linked: boolean; session_native: boolean; session_error: string | null
  latest: Snapshot | null; snapshots: number; events: number
  archived?: boolean
}
export type Snapshot = {
  id: string; at: string; reason: string; files: number; changes: number; git: {
    available?: boolean; branch?: string; head?: string; dirty?: boolean; changes?: unknown
  }; skipped: number; skipped_reasons?: Record<string, number>; paths?: string[]
}
export type Change = {
  path: string; kind: 'added' | 'modified' | 'deleted'; before: string|null; after: string|null
  conflict?: boolean; source?: string; review_drift?: boolean
}
export type RescuePreview = {
  snapshot: string; files: number; bytes: number; directories: number; skipped: number; policy_skipped?: number
  paths: string[]; paths_omitted: number; destination: string; proof: string
}
export type Preview = {before: string | null; after: string | null; binary?: boolean; truncated?: boolean; before_hash?: string | null; after_hash?: string | null}
export type RecordedEvent = { id: string; at: string; kind: string; text: string; source: string }
export type Task = {
  id: string; title: string; agent: AgentId; label: string; status: string; detail: string; attempt: number
  depends: string[]; files: string[]; started_at?: string; finished_at?: string; workspace?: string
  error?: string | null; scope?: string; needs_assignment?: boolean
  activity?: { at: string; kind: string; commands: number; session?: string; issue?: string | null }
  output?: string; acceptance?: string; evidence?: {command?: string; exit_code?: number | null; text?: string; kind?: string; truncated?: boolean}[]
}
export type WorkScope = 'team' | 'implementation' | 'tests' | 'docs'
export type Run = {
  id: string; goal: string; status: string; at: string; updated: string; detail: string
  error?: string | null
  pending_save?: boolean
  needs_history_review?: boolean
  plan?: { handoff?: boolean; scope?: WorkScope; requirements?: {
    id: string; objective: string; source: 'request' | 'handoff_reference'; owners: string[]; checked_by: string
  }[] }
  tasks: Task[]; conflicts: string[]; changes: number
  authorized?: {id: AgentId; label: string}[]
  integrated_files?: string[]
  recovery?: 'matched' | 'recheck'
  review?: {verdict: string; reason: string; tests: string; reviewed_files: string[]
    test_receipt?: {runner: string; executed: number; binding: string; matched_files: string[]}}
}
export type HistoryReview = { text: string; proof: string; recipients: {id: AgentId; label: string}[] }
export type RunPage = { items: Run[]; total: number; busy_id: string|null; busy_offset: number|null }
export type Packet = { markdown: string; json: string; packet: Record<string, unknown>; saved_only?: boolean }
export type State = {
  portable: boolean; storage_warning: string | null; agy_guard: boolean; offline_preview?: boolean
  autostart_supported: boolean; autostart_issue?: boolean
  projects: Project[]; agents: Agent[]; profiles: Profile[]; language: Language
  tray: boolean; autostart: boolean; interrupted: boolean; version: string; data_dir: string; blocked_agents: AgentId[]
}
export type ProjectInput = {root: string; agent: AgentId; profile?: string | null; profile_label?: string; goal?: string}
export type ProjectEdit = Partial<Pick<Project, 'goal'|'notes'|'constraints'|'architecture'|'next_steps'>>
export type Settings = Partial<Pick<State, 'language'|'tray'|'autostart'|'blocked_agents'>>
export type TaskAction = 'pause'|'resume'|'stop'|'retry'|'reassign'|'takeover'|'complete'
type Result = {restored: number; backup: Snapshot; snapshot: Snapshot; cleanup_pending?: boolean}
type TimelineRows<T> = T[] | { pending: true }
type Params = Record<string, unknown>

declare global {
  interface Window {
    blackbox: { invoke: (method: string, params: Params) => Promise<unknown> }
  }
}
function call<T>(method: string, params: Params = {}): Promise<T> {
  return window.blackbox.invoke(method, params) as Promise<T>
}
function selection(changes: Change[]) {
  return {paths: changes.map(c => c.path), expected: Object.fromEntries(changes.map(c => [c.path, c.before])), confirmed: true}
}
export const api = {
  state: (rescan = false) => call<State>('state', {rescan}),
  chooseFolder: (purpose: 'project' | 'profile' = 'project') => call<string | null>('choose_folder', { purpose }),
  forgetSelection: (purpose: 'project' | 'profile' | 'session') =>
    call<null>('forget_selection', { purpose }).catch(() => null),
  chooseSession: (project: string) => call<string | null>('choose_session',{project}),
  protect: (input: ProjectInput) => call<Project>('protect',input),
  pause: (project: string) => call<Project>('pause',{project}),
  resume: (project: string) => call<Project>('resume',{project}),
  capture: (project: string) => call<Snapshot | null>('capture',{project}),
  edit: (project: string, fields: ProjectEdit) => call<Project>('edit',{project,fields}),
  archive: (project: string) => call<void>('archive',{project,confirmed:true}),
  unarchive: (project: string) => call<Project>('unarchive',{project}),
  history: (project: string, limit = 200, offset = 0) =>
    call<TimelineRows<Snapshot>>('history',{project,limit,offset,saved:true,defer_if_busy:true}),
  files: (project: string, snapshot: string) => call<string[]>('files',{project,snapshot,saved:true}),
  rescuePreview: (project: string, snapshot: string) => call<RescuePreview|null>('rescue_preview',{project,snapshot}),
  rescueSave: (project: string, snapshot: string, proof: string) =>
    call<RescuePreview>('rescue_save',{project,snapshot,proof,confirmed:true}),
  cancelRescue: () => call<void>('forget_selection',{purpose:'rescue'}),
  diff: (project: string, snapshot: string) => call<Change[]>('diff',{project,snapshot}),
  preview: (project: string, snapshot: string, path: string, saved = false) =>
    call<Preview>('preview',{project,snapshot,path,...(saved ? {saved:true} : {})}),
  restore: (project: string, snapshot: string, changes: Change[]) => call<Result>('restore',{project,snapshot,...selection(changes)}),
  events: (project: string, limit = 200, offset = 0) =>
    call<TimelineRows<RecordedEvent>>('events',{project,limit,offset,defer_if_busy:true}),
  note: (project: string, text: string, kind:'decision'|'note'|'request'='note') =>
    call<RecordedEvent>('add_note',{project,text,kind}),
  linkSession: (project: string, log: string) => call<Project>('link_session',{project,log,confirmed:true}),
  unlinkSession: (project: string) => call<Project>('unlink_session',{project}),
  resumeSession: (project: string) => call<void>('resume_session',{project,confirmed:true}),
  packet: (project: string, target: AgentId | null, language: Language, saved = false) =>
    call<Packet>('packet',{project,target: saved ? null : target,language,...(saved ? {saved:true} : {})}),
  savePacket: (packet: Packet, format: 'json' | 'md') => call<boolean>('save_packet',{text: format==='json' ? packet.json : packet.markdown,format}),
  copy: (text: string) => call<void>('copy',{text}),
  choosePacket: (language: Language) => call<Packet|null>('choose_packet',{language}),
  importPacket: (project: string, packet: Packet) => call<void>('import_packet',{project,text:packet.json,confirmed:true}),
  handoff: (project: string, target: Profile, language: Language, text: string, partners: Profile[] = []) =>
    call<Run>('handoff',{project,target,language,text,partners,confirmed:true}),
  runs: (project: string, limit: number, offset: number) => call<RunPage>('runs',{project,paged:true,limit,offset}),
  teamBrief: (project: string) => call<string>('team_brief',{project}),
  start: (project: string, goal: string, agents: Profile[], history: string, scope: WorkScope = 'team') =>
    call<Run>('start',{project,goal,agents,history,...(scope === 'team' ? {} : {scope}),confirmed:true}),
  historyReview: (project: string, run: string) => call<HistoryReview>('run_history_review',{project,run}),
  approveHistory: (project: string, run: string, {text,proof}: HistoryReview) =>
    call<Run>('run_history_approve',{project,run,text,proof,confirmed:true}),
  control: (project: string, run: string, action: TaskAction, task?: Task, agent?: Profile) =>
    call<Run>('control', {
      project, run, action, task: task?.id, agent, confirmed: true,
      expected_task: task && { attempt:task.attempt, status:task.status, agent:task.agent, label:task.label },
    }),
  proposals: (project: string, run: string) => call<Change[]>('proposals',{project,run}),
  proposalPreview: (project: string, run: string, path: string) => call<Preview>('proposal_preview',{project,run,path}),
  integrate: (project: string, run: string, changes: Change[]) => call<Result>('integrate',{
    project,run,...selection(changes),proposed: Object.fromEntries(changes.map(c => [c.path,c.after]))
  }),
  openWorkspace: (project: string, run: string, task: string) => call<void>('open_workspace',{project,run,task}),
  showProject: (project: string) => call<void>('show_project',{project}),
  settings: (fields: Settings) => call<State>('settings',{fields}),
  addProfile: (agent: AgentId, label: string, profile: string) => call<Profile>('add_profile',{agent,label,profile}),
  removeProfile: (agent: AgentId, profile: string) => call<void>('remove_profile',{agent,profile,confirmed:true}),
  acknowledge: () => call<void>('acknowledge'),
}
