'use strict'

// npm run ui && node acceptance/ui_states.cjs
// Or use --fresh to build entirely in memory without replacing a shared build.
// Isolated renderer checks. Every response is synthetic, including all settings
// and run controls. This does not exercise OS preferences or the real scheduler.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const { createHash } = require('node:crypto')
const path = require('node:path')
const { chromium } = require('playwright')
const { expect } = require('@playwright/test')

const origin = 'https://agent-blackbox.invalid/'
const fixturePath = 'X:\\Synthetic\\UserData\\Library'
const warning = 'Local storage is low. Free space before saving another version.'
const moment = '2026-01-01T12:00:00Z'
const report = {
  format: 'agent-blackbox.renderer-states.v1', started: new Date().toISOString(), fixture: 'synthetic IPC',
  status: 'FAIL', checks: [], unexpectedRequests: 0, liveProvider: false, startup: 'not modified',
}
let stage = 'load local renderer'
const problems = []
const profile = id => ({ id, profile: null, label: 'Default' })
const project = {
  id: 'sample', root: 'X:\\Synthetic\\Readmeter', name: 'Readmeter', active: true,
  agent: 'codex', profile: null, profile_label: 'Default', goal: '', notes: '',
  constraints: '', architecture: '', next_steps: '', last_saved: moment, last_checked: moment,
  error: null, session_error: null, session_linked: false, session_native: false, session_partial: false,
  latest: null, snapshots: 0, events: 0,
}
function fixture(available = ['codex'], fields = {}) {
  const ids = ['codex', 'gemini', 'claude', 'antigravity']
  const state = {
    language: 'en', portable: false, storage_warning: null, data_dir: fixturePath,
    autostart: false, autostart_supported: true, tray: true, version: 'test', interrupted: false,
    blocked_agents: ['claude', 'antigravity'], agy_guard: false, profiles: ids.map(profile), projects: [{ ...project }],
    agents: ids.map(id => ({ id, name: id, available: available.includes(id), path: null })),
    ...fields,
  }
  return { state, runs: [], calls: [], deny: {}, conflict: false }
}

function sampleRun(status, participants = ['codex']) {
  return {
    id: 'run-1', at: moment, updated: moment, status, goal: 'Read a plain text file',
    changes: 0, conflicts: [], detail: '', authorized: participants.map(profile),
    tasks: ['implementation', 'tests', 'review'].map((id, i) => ({
      id, agent: participants[i] ?? participants[0], label: 'Default', title: id,
      status: i === 2 ? 'queued' : status, attempt: 1, detail: '', files: [],
      depends: i === 2 ? ['implementation', 'tests'] : [],
    })),
  }
}

// Reject unplanned calls, even if an error would otherwise be caught by React.
function respond(model, op, args) {
  const { state, calls } = model
  const runs = args.project === project.id ? model.runs : []
  if (op === 'state') return state
  if (op === 'history' && args.project === project.id && model.history) return model.history
  if (op === 'runs' && state.projects.some(p => p.id === args.project)) {
    if (!args.paged) return runs
    const { limit, offset } = args
    if (limit !== 20 || !Number.isSafeInteger(offset) || offset < 0) problems.push('unexpected query')
    const active = runs.findIndex(run => run.status === 'running')
    calls.push({ op, offset, limit })
    return {
      items: runs.slice(offset, offset + limit), total: runs.length,
      busy_id: active < 0 ? null : runs[active].id,
      busy_offset: active < 0 ? null : Math.floor(active / limit) * limit,
    }
  }
  if (op === 'packet' && args.project === project.id) {
    const packet = { format: 'agent-blackbox.continuity', version: '1.0', target: args.target, runs: [], extensions: {} }
    return { markdown: '# Sample goal\n\nRead a plain text file.', json: JSON.stringify(packet), packet }
  }
  if (op === 'proposals') return [{
    path: 'sample.txt', before: 'old', after: 'new', kind: 'modified', conflict: model.conflict,
  }]
  if (op === 'proposal_preview') {
    return { before: 'previous sample', after: 'changed sample', before_hash: 'old', after_hash: 'new' }
  }
  calls.push({ op, ...args })
  if (model.deny[op]) throw new Error(model.deny[op])
  switch (op) {
    case 'archive':
    case 'unarchive': {
      const p = state.projects.find(item => item.id === args.project)
      p.archived = op === 'archive'
      return p
    }
    case 'start': {
      if (!model.simulateLaunch || !args.confirmed || args.project !== project.id) break
      const run = sampleRun('paused', args.agents.map(a => a.id))
      run.goal = args.goal
      run.id = 'synthetic-result'
      model.runs.unshift(run)
      return run
    }
    case 'team_brief':
      if (args.project !== project.id) break
      return model.sourceHistory ?? 'History from the project'
    case 'run_history_review':
    case 'run_history_approve': {
      const run = runs.find(item => item.id === args.run)
      const review = model.legacyHistory
      if (!run?.needs_history_review || run.status !== 'paused' || !review) break
      if (op === 'run_history_review') return review
      if (args.confirmed !== true || args.text !== review.text || args.proof !== review.proof) break
      run.needs_history_review = false
      return run
    }
    case 'acknowledge': state.interrupted = false; return null
    // Exercise the loss of button focus while a native picker is outstanding.
    case 'rescue_preview': return new Promise(resolve => setTimeout(resolve, 100, model.preview))
    case 'rescue_save': return { ...model.preview, destination: model.savedAt, proof: '' }
    case 'settings': return Object.assign(state, args.fields)
    case 'forget_selection': return null
    case 'choose_folder': return 'X:\\Synthetic\\Environment'
    case 'add_profile': state.profiles.push({ id: args.agent, label: args.label, profile: args.profile }); return null
    case 'remove_profile': state.profiles = state.profiles.filter(p => p.profile !== args.profile); return null
    case 'open_workspace': return null
    case 'control': {
      const run = runs[0]
      if (args.run !== run.id || args.project !== project.id || args.confirmed !== true) break
      if (['pause', 'stop', 'resume'].includes(args.action)) {
        run.status = { pause: 'paused', stop: 'stopped', resume: 'running' }[args.action]
        for (const task of run.tasks) if (task.id !== 'review') task.status = run.status
      } else if (args.action === 'takeover') {
        run.tasks.find(task => task.id === args.task).status = 'manual'
      }
      return run
    }
  }
  problems.push('unexpected IPC')
  throw new Error('Unexpected synthetic operation')
}

async function rendererFiles() {
  const ui = path.resolve(__dirname, '..', 'out', 'ui')
  let read = file => fs.readFileSync(path.join(ui, file))
  if (process.argv.includes('--fresh')) {
    const { build } = await import('vite')
    const result = await build({
      configFile: path.resolve(__dirname, '..', 'vite.config.mjs'), logLevel: 'silent',
      build: { write: false, emptyOutDir: false },
    })
    const assets = new Map([result].flat().flatMap(output => output.output.map(entry => [
      entry.fileName, Buffer.from(entry.type === 'chunk' ? entry.code : entry.source),
    ])))
    read = file => assets.get(file)
  }
  const html = read('index.html').toString('utf8')
  const files = new Map([[origin, { contentType: 'text/html; charset=utf-8', body: html }]])
  for (const [, file, extension] of html.matchAll(/(?:href|src)="\.\/assets\/([\w.-]+\.(js|css))"/g)) {
    files.set(origin + 'assets/' + file, {
      contentType: extension === 'js' ? 'text/javascript' : 'text/css',
      body: read('assets/' + file),
    })
  }
  assert(files.size >= 3, 'Build the renderer with npm run ui first.')
  return files
}

async function run() {
  const files = await rendererFiles()
  report.ui_sha256 = Object.fromEntries(Array.from(files.entries(), ([url, file]) => [
    url === origin ? 'index.html' : url.slice(origin.length),
    createHash('sha256').update(file.body).digest('hex'),
  ]))
  // launch() uses a temporary Chromium profile. No persistent context,
  // user-data-dir override, debugging connection to another browser or login.
  const bundled = chromium.executablePath()
  const browser = await chromium.launch({
    ...(fs.existsSync(bundled) ? { executablePath: bundled } : { channel: 'chrome' }),
    headless: true, chromiumSandbox: true,
    args: ['--disable-background-networking', '--disable-component-update', '--disable-sync',
      '--host-resolver-rules=MAP * ~NOTFOUND', '--no-proxy-server', '--disable-gpu'],
  })
  try {
    report.browser = browser.version()
    const context = await browser.newContext({
      viewport: { width: 930, height: 608 }, deviceScaleFactor: 1.5, reducedMotion: 'reduce',
      offline: true, serviceWorkers: 'block', acceptDownloads: false,
    })
    await context.route('**/*', route => {
      const reply = files.get(route.request().url())
      if (reply && route.request().method() === 'GET') return route.fulfill(reply)
      report.unexpectedRequests++
      return route.abort('blockedbyclient')
    })
    await context.routeWebSocket('**/*', socket => {
      report.unexpectedRequests++
      return socket.close()
    })
    let model = fixture()
    const page = await context.newPage()
    page.setDefaultTimeout(6000)
    page.on('pageerror', () => problems.push('uncaught exception'))
    await page.exposeFunction('syntheticIpc', (op, args) => respond(model, op, args))
    await page.addInitScript(() => { window.blackbox = { invoke: window.syntheticIpc } })
    const id = name => page.getByTestId(name)
    const click = name => id(name).click()
    const button = (name, root = page) => root.getByRole('button', { name, exact: true })
    const modal = page.locator('dialog[open]')
    const calls = op => model.calls.filter(entry => entry.op === op)
    const refreshed = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
    const compact = () => page.setViewportSize({ width: 620, height: 404 })
    async function open(scenario, ...runs) {
      model = scenario
      model.runs = runs
      await page.goto(origin)
      await id('nav-settings').waitFor()
    }
    async function fit() {
      const excess = await page.evaluate(() => {
        const containers = document.querySelectorAll('html, body, main, .page, dialog[open], .modal-body')
        return Math.max(...Array.from(containers, el => el.scrollWidth - el.clientWidth))
      })
      assert(excess <= 1, 'Unexpected horizontal overflow')
    }
    async function group(name, test) {
      stage = name
      await test()
      await fit()
      assert.deepEqual(problems, [])
      assert.equal(report.unexpectedRequests, 0)
      report.checks.push(name)
    }
    async function cancel() {
      await page.keyboard.press('Escape')
      await expect(modal).toHaveCount(0)
    }
    async function confirm(action, task) {
      const count = calls('control').length
      const selected = task && model.runs[0].tasks.find(row => row.id === task)
      const expected = selected && { attempt:selected.attempt, status:selected.status,
        agent:selected.agent, label:selected.label }
      await click('confirm-action')
      await expect(modal).toHaveCount(0)
      const all = calls('control')
      assert.equal(all.length, count + 1)
      const sent = all.at(-1)
      assert.equal(sent.action, action)
      assert.equal(sent.task, task)
      assert.deepEqual(sent.expected_task, expected)
      return sent
    }
    async function historyLocation(withWarning, portable = true) {
      await expect(id('history-location')).toHaveText(fixturePath)
      if (portable) await expect(id('portable-privacy')).toContainText('UserData')
      else await expect(id('portable-privacy')).toHaveCount(0)
      if (withWarning) {
        await expect(id('storage-warning')).toHaveText(withWarning)
        await expect(id('storage-warning')).toHaveAttribute('role', 'status')
        await expect(page.locator('.history-location:first-child, .switch-tabs:first-child + .history-location')).toHaveCount(1)
      } else await expect(id('storage-warning')).toHaveCount(0)
      await fit()
    }

    await group('empty-version-never-claims-covered-files', async () => {
      const empty = { ...project, latest: { id: 'v0', files: 0, skipped: 2 }, snapshots: 1 }
      await open(fixture([], { projects: [empty] }))
      await expect(id('empty-coverage')).toContainText('no recoverable files')
      await expect(page.getByText('No files saved', {exact:true})).toBeVisible()
      await expect(page.getByText('Protected', {exact:true})).toHaveCount(0)
      model.state.projects[0].latest = {id:'v1', files:1, skipped:2}
      await refreshed()
      await expect(id('empty-coverage')).toHaveCount(0)
      await expect(page.getByText('Protected', {exact:true})).toBeVisible()
    })

    await group('portable-manual-start-and-tray', async () => {
      await open(fixture([], { portable: true, projects: [] }))
      await click('nav-settings')
      await historyLocation(null)
      await expect(id('startup-toggle')).toBeDisabled()
      await expect(id('startup-toggle')).toHaveAttribute('aria-checked', 'false')
      await expect(id('startup-toggle')).toHaveAccessibleDescription(/Start the portable app manually/)
      await click('tray-toggle')
      await expect(id('tray-toggle')).toHaveAttribute('aria-checked', 'false')
      await click('tray-toggle')
      await expect(id('tray-toggle')).toHaveAttribute('aria-checked', 'true')
      assert.deepEqual(calls('settings').map(c => c.fields), [{ tray: false }, { tray: true }])
      await click('nav-recovery')
      await historyLocation(null)
    })
    await group('portable-low-space-empty-recovery-and-clear', async () => {
      await compact()
      model.state.storage_warning = warning
      await refreshed()
      await historyLocation(warning)
      await expect(page.getByText('Choose a project first')).toBeVisible()
      await click('nav-settings')
      await historyLocation(warning)
      model.state.storage_warning = null
      await refreshed()
      await historyLocation(null)
      await click('nav-recovery')
      await historyLocation(null)
    })
    await group('portable-low-space-active-project-zh', async () => {
      const localized = '可用空间不足，请清理磁盘。'
      await open(fixture([], { language: 'zh', portable: true, storage_warning: localized }))
      await click('quick-recover')
      await historyLocation(localized)
      await expect(id('packet-copy')).toBeEnabled()
      await click('nav-settings')
      await historyLocation(localized)
      await expect(id('startup-toggle')).toBeDisabled()
    })
    await group('installed-sign-in-denial-and-retry', async () => {
      await open(fixture([], { data_dir: fixturePath, interrupted: true }))
      await button('Dismiss').click()
      await expect(page.locator('.interrupted')).toHaveCount(0)
      assert.equal(calls('acknowledge').length, 1)
      await click('nav-settings')
      await historyLocation(null, false)
      await expect(id('startup-toggle')).toBeEnabled()
      model.deny.settings = 'STARTUP_DENIED'
      await click('startup-toggle')
      await expect(page.getByRole('alert')).toContainText('This action could not finish.')
      await expect(id('startup-toggle')).toHaveAttribute('aria-checked', 'false')
      delete model.deny.settings
      await click('startup-toggle')
      await expect(id('startup-toggle')).toHaveAttribute('aria-checked', 'true')
      await expect(page.getByRole('alert')).toHaveCount(0)
      await click('startup-toggle')
      await expect(id('startup-toggle')).toHaveAttribute('aria-checked', 'false')
      assert.deepEqual(calls('settings').map(c => c.fields.autostart), [true, true, false])
    })
    await group('no-agents-export-only-and-restored-availability', async () => {
      await open(fixture([]))
      await expect(id('run-goal')).toHaveCount(0)
      await expect(page.getByText(/No agents are enabled/)).toBeVisible()
      await click('quick-handoff')
      await expect(id('handoff-target').locator('option:checked')).toContainText('Export only')
      await expect(id('packet-save-md')).toBeEnabled()
      await expect(id('handoff-start')).toHaveCount(0)
      await click('nav-settings')
      await expect(id('launch-codex')).toBeDisabled()
      model.state.agents[0].available = true
      await button('Refresh').click()
      await expect(id('launch-codex')).toBeEnabled()
      await click('nav-overview')
      await click('quick-handoff')
      await expect(id('handoff-target')).toHaveValue(JSON.stringify(['codex', null]))
      await expect(id('handoff-start')).toBeEnabled()
      await click('handoff-start')
      await expect(id('confirm-action')).toBeVisible()
      await cancel()
      assert.equal(calls('handoff').length, 0)
    })
    await group('profile-picker-denied-then-remove-with-consent', async () => {
      await click('nav-settings')
      await page.locator('.settings-details summary').click()
      await button('Add environment').click()
      const picker = modal.getByRole('combobox')
      await expect(picker.locator('option')).toHaveCount(3)
      await expect(picker).not.toContainText('Antigravity')
      await expect(button('Add', modal)).toBeDisabled()
      await modal.getByRole('textbox').fill('Test environment')
      await button('Choose configuration folder', modal).click()
      await expect(button('Add', modal)).toBeEnabled()
      assert.equal(calls('choose_folder').at(-1).purpose, 'profile')
      model.deny.add_profile = 'This configuration folder is unavailable.'
      await button('Add', modal).click()
      await expect(modal.getByRole('alert')).toHaveText(model.deny.add_profile)
      await expect(modal.getByRole('textbox')).toHaveValue('Test environment')
      await expect(button('Add', modal)).toBeDisabled()
      await expect(modal).not.toContainText('X:\\Synthetic\\Environment')
      delete model.deny.add_profile
      await button('Choose configuration folder again', modal).click()
      await expect(button('Add', modal)).toBeEnabled()
      assert.equal(calls('choose_folder').filter(item => item.purpose === 'profile').length, 2)
      assert.equal(calls('add_profile').length, 1)
      await button('Add', modal).click()
      const remove = button('Remove environment Test environment')
      await remove.click()
      await cancel()
      assert.equal(calls('remove_profile').length, 0)
      await remove.click()
      await click('confirm-action')
      await expect(remove).toHaveCount(0)
      assert.deepEqual(calls('remove_profile'), [{
        op: 'remove_profile', agent: 'codex', profile: 'X:\\Synthetic\\Environment', confirmed: true,
      }])
    })
    await group('profile-disappears-without-silent-substitution', async () => {
      const custom = { id: 'codex', label: 'Work', profile: 'X:\\Synthetic\\Work' }
      const scenario = fixture(['codex', 'gemini'])
      scenario.state.profiles.push(custom)
      Object.assign(scenario.state.projects[0], { profile: custom.profile, profile_label: custom.label })
      await open(scenario)
      await expect(id('team-codex-Work')).toHaveAttribute('aria-pressed', 'true')
      await id('run-goal').fill('Keep the selected environment')
      await expect(id('start-run')).toBeEnabled()
      model.state.profiles.pop()
      await refreshed()
      await expect(id('team-codex-Work')).toHaveCount(0)
      await expect(id('team-codex-Default')).toHaveAttribute('aria-pressed', 'false')
      await expect(id('team-gemini-Default')).toHaveAttribute('aria-pressed', 'false')
      await expect(id('start-run')).toBeDisabled()
      await expect(id('run-goal')).toHaveValue('Keep the selected environment')
    })
    await group('blocked-agent-native-resume-and-experimental-gate', async () => {
      const scenario = fixture(['claude', 'antigravity'])
      Object.assign(scenario.state.projects[0], { agent: 'claude', session_linked: true, session_native: true })
      await open(scenario)
      await click('quick-recover')
      await expect(id('packet-copy')).toBeEnabled()
      await expect(id('resume-session')).toHaveCount(0)
      await click('nav-settings')
      await expect(id('launch-claude')).toHaveAttribute('aria-checked', 'false')
      await expect(id('agy-guard')).toHaveCount(0)
      model.state.agy_guard = true
      await refreshed()
      await expect(id('agy-guard')).toContainText('proxy check')
      await click('launch-antigravity')
      await expect(id('launch-antigravity')).toHaveAttribute('aria-checked', 'true')
      assert.deepEqual(model.state.blocked_agents, ['claude'])
      await click('nav-overview')
      await expect(id('team-antigravity-Default')).toContainText('Experimental')
      await expect(id('team-antigravity-Default')).toHaveAttribute('aria-pressed', 'false')
      await id('run-goal').fill('Explicit opt-in required')
      await expect(id('start-run')).toBeDisabled()
      await click('team-antigravity-Default')
      await expect(id('start-run')).toHaveAccessibleDescription(/Include Codex for review/)
      await expect(id('team-claude-Default')).toHaveCount(0)
      await click('quick-handoff')
      await expect(id('handoff-target')).toHaveValue(JSON.stringify(['antigravity', null]))
      await id('handoff-target').selectOption(JSON.stringify(['claude', null]))
      await expect(id('handoff-start')).toHaveCount(0)
      await expect(id('packet-copy')).toBeEnabled()
    })
    await group('narrow-work-uses-one-writer-and-independent-review', async () => {
      const scenario = fixture(['codex','antigravity'], { blocked_agents: ['claude'] })
      scenario.simulateLaunch = true
      await open(scenario)
      await click('team-antigravity-Default')
      await id('run-goal').fill('Only update the README for the cafe')
      await expect(id('team-roles')).toHaveText('Documentation only · Antigravity CLI / Review · Codex CLI')
      await expect(id('work-scope')).toHaveValue('auto')
      await id('run-goal').fill('只补回归测试，保留原有界面。')
      await expect(id('team-roles')).toHaveText('Tests only · Antigravity CLI / Review · Codex CLI')
      await id('work-scope').selectOption('implementation')
      await expect(id('team-roles')).toHaveText('Keep tests unchanged · Antigravity CLI / Review · Codex CLI')
      await id('work-scope').selectOption('auto')
      await click('start-run')
      assert.equal(calls('start').length,1)
      assert.equal(calls('start')[0].scope,'tests')
      assert.equal(calls('start')[0].history,'')
      assert.deepEqual(calls('start')[0].agents.map(a => a.id), ['antigravity','codex'])
    })
    await group('mixed-role-preview-swap-reset-and-unavailability', async () => {
      await open(fixture(['codex', 'antigravity'], { blocked_agents: ['claude'] }))
      await id('run-goal').fill('Share the work')
      await expect(id('team-codex-Default')).toHaveAttribute('aria-pressed', 'true')
      await click('team-antigravity-Default')
      const proposal = 'Develop · Antigravity CLI / Test · Codex CLI / Review · Codex CLI'
      await expect(id('team-roles')).toHaveText(proposal)
      await expect(id('start-run')).toHaveAccessibleDescription(/Provider usage may apply/)
      await fit()
      await click('rotate-roles')
      await expect(id('team-roles')).toHaveText('Develop · Codex CLI / Test · Antigravity CLI / Review · Codex CLI')
      await click('rotate-roles')
      await expect(id('team-roles')).toHaveText(proposal)
      const member = model.state.agents.find(agent => agent.id === 'antigravity')
      member.available = false
      await refreshed()
      await expect(button('Clear selection')).toBeVisible()
      await expect(id('start-run')).toBeDisabled()
      await expect(id('start-run')).not.toHaveAttribute('aria-describedby')
      await expect(id('team-codex-Default')).toHaveAttribute('aria-pressed', 'true')
      await expect(id('run-goal')).toHaveValue('Share the work')
      member.available = true
      await refreshed()
      await expect(id('team-roles')).toHaveText(proposal)
      await expect(id('start-run')).toBeEnabled()
      member.available = false
      await refreshed()
      await button('Clear selection').click()
      await expect(id('team-codex-Default')).toHaveAttribute('aria-pressed', 'false')
      await expect(id('start-run')).toBeDisabled()
      assert.equal(calls('start').length, 0)
    })
    await group('first-use-agent-settings-preserve-team-and-request', async () => {
      await open(fixture(['codex', 'antigravity']))
      await id('run-goal').fill('Preserve this request across settings')
      await expect(id('manage-agents')).toContainText('Antigravity CLI')
      await click('manage-agents')
      await expect(page.locator('#agent-settings h2')).toBeFocused()
      await expect(id('launch-antigravity')).toHaveAttribute('aria-checked', 'false')
      await click('launch-antigravity')
      await expect(id('launch-antigravity')).toHaveAttribute('aria-checked', 'true')
      await click('back-to-team')
      await expect(page.locator('.composer h2')).toBeFocused()
      await expect(id('run-goal')).toHaveValue('Preserve this request across settings')
      await expect(id('team-antigravity-Default')).toHaveAttribute('aria-pressed', 'false')
      await expect(id('team-codex-Default')).toHaveAttribute('aria-pressed', 'true')
      await click('team-antigravity-Default')
      await click('rotate-roles')
      await expect(id('start-run')).toHaveAccessibleDescription(/Develop · Codex CLI.*Test · Antigravity CLI.*Provider usage/)
      await click('nav-settings')
      await click('nav-overview')
      await expect(id('team-roles')).toHaveText('Develop · Codex CLI / Test · Antigravity CLI / Review · Codex CLI')
      await expect(id('run-goal')).toHaveValue('Preserve this request across settings')
      await click('manage-agents')
      await click('launch-antigravity')
      await expect(id('launch-antigravity')).toHaveAttribute('aria-checked', 'false')
      await click('back-to-team')
      await expect(id('start-run')).toBeDisabled()
      await expect(button('Clear selection')).toBeVisible()
      assert.equal(calls('start').length, 0)
    })
    await group('draft-project-isolation-archive-and-window-reload', async () => {
      const another = { ...project, id: 'second', name: 'Second', root: 'X:\\Synthetic\\Second' }
      await open(fixture(['codex', 'gemini'], { projects: [{ ...project }, another] }))
      const change = id => page.getByRole('combobox', { name: 'Switch project' }).selectOption(id)
      await id('run-goal').fill('Only for the first project')
      await click('team-gemini-Default')
      await change('second')
      await expect(id('run-goal')).toHaveValue('')
      await expect(id('team-gemini-Default')).toHaveAttribute('aria-pressed', 'false')
      await id('run-goal').fill('Only for the second project')
      await change(project.id)
      await expect(id('run-goal')).toHaveValue('Only for the first project')
      await expect(id('team-gemini-Default')).toHaveAttribute('aria-pressed', 'true')
      await click('nav-settings')
      await id('project-archive').first().click()
      await click('confirm-action')
      await click('project-unarchive')
      await expect(id('project-unarchive')).toHaveCount(0)
      await click('nav-overview')
      await change(project.id)
      await expect(id('run-goal')).toHaveValue('')
      await expect(id('team-gemini-Default')).toHaveAttribute('aria-pressed', 'false')
      await change('second')
      await expect(id('run-goal')).toHaveValue('Only for the second project')
      await page.reload()
      await change('second')
      await expect(id('run-goal')).toHaveValue('')
      assert.equal(calls('start').length, 0)
    })
    await group('team-history-respects-edits-recipient-change-and-removal', async () => {
      const scenario = fixture(['codex','gemini'])
      scenario.simulateLaunch = true
      await open(scenario)
      await id('run-goal').fill('Only the current task')
      assert.equal(calls('team_brief').length, 0)
      await click('team-brief')
      await expect(id('team-brief-text')).toHaveValue('History from the project')
      await expect(modal).toContainText('previously linked')
      await fit()
      await id('team-brief-text').fill('   ')
      await expect(id('team-brief-attach')).toBeDisabled()
      await click('team-brief-cancel')
      await expect(id('team-brief-remove')).toHaveCount(0)
      await click('team-brief')
      await id('team-brief-text').fill('Private to one person')
      await click('team-brief-attach')
      await expect(id('team-brief-remove')).toBeVisible()
      await click('team-gemini-Default')
      await expect(id('team-brief-remove')).toHaveCount(0)
      await click('team-gemini-Default')
      await expect(id('team-brief-remove')).toHaveCount(0)
      await click('team-brief')
      await click('team-brief-attach')
      await click('team-brief-remove')
      await expect(id('team-brief-remove')).toHaveCount(0)
      await click('team-brief')
      await id('team-brief-text').fill('Reviewed material only')
      await click('team-brief-attach')
      model.sourceHistory = 'Extra notes added after consent'
      await click('team-brief')
      await expect(id('team-brief-text')).toHaveValue('Reviewed material only')
      await click('team-brief-cancel')
      await click('start-run')
      await expect(page.locator('.run-panel')).toBeVisible()
      assert.equal(calls('start').length, 1)
      assert.equal(calls('start')[0].history, 'Reviewed material only')
      assert.equal(calls('team_brief').length, 4)
    })
    await group('new-run-draft-retained-on-failure-cleared-on-acceptance', async () => {
      const scenario = fixture(['codex', 'gemini'])
      scenario.simulateLaunch = true
      await open(scenario, sampleRun('integrated'))
      await button('New run').click()
      await id('run-goal').fill('Conditional submission')
      await click('team-gemini-Default')
      await click('nav-settings')
      await click('nav-overview')
      await expect(id('run-goal')).toHaveValue('Conditional submission')
      model.deny.start = 'No test worker launched'
      await click('start-run')
      await expect(page.getByRole('alert')).toHaveText(model.deny.start)
      await expect(id('run-goal')).toHaveValue('Conditional submission')
      delete model.deny.start
      await click('start-run')
      await expect(page.locator('.run-panel')).toContainText('Conditional submission')
      await button('New run').click()
      await expect(id('run-goal')).toHaveValue('')
      await expect(id('team-gemini-Default')).toHaveAttribute('aria-pressed', 'false')
      assert.deepEqual(calls('start').at(-1).agents.map(a => a.id), ['codex', 'gemini'])
      assert(calls('start').every(call => call.history === ''))
      assert.equal(calls('team_brief').length, 0)
    })
    await group('pending-save-prevents-completion-and-duplicate-runs', async () => {
      const waiting = sampleRun('running')
      waiting.pending_save = true
      waiting.changes = 1
      Object.assign(waiting.tasks[0], { status: 'collecting', error: 'pending_save' })
      await open(fixture(), waiting)
      await expect(id('run-pending-save')).toContainText('Check free disk space')
      await expect(page.locator('.run-panel')).not.toContainText('Tasks finished')
      await expect(button('New run')).toHaveCount(0)
      await expect(id('pause-run')).toBeEnabled()
      await expect(id('stop-run')).toBeEnabled()
      await expect(button('Retry')).toHaveCount(0)
      await expect(id('review-run')).toHaveCount(0)
      waiting.status = 'paused'
      await refreshed()
      await expect(id('pause-run')).toHaveCount(0)
      await expect(id('resume-run')).toHaveCount(0)
      await expect(page.locator('.run-panel')).not.toContainText('Queue and results saved')
      waiting.pending_save = false
      waiting.tasks.forEach(task => { task.status = 'paused'; task.error = null })
      await refreshed()
      await expect(id('run-pending-save')).toHaveCount(0)
      await expect(id('resume-run')).toBeEnabled()
      assert.equal(calls('control').length, 0)
    })

    await group('active-pause-stop-resume-and-keyboard-consent', async () => {
      const active = sampleRun('running')
      active.tasks[0].activity = { at: moment, commands: 2, kind: 'command' }
      await open(fixture(), active)
      await expect(page.locator('.activity')).toContainText('Commands 2')
      await expect(button('New run')).toHaveCount(0)
      for (const action of ['pause', 'stop']) {
        const control = id(action + '-run')
        const count = calls('control').length
        await control.focus()
        await page.keyboard.press('Enter')
        await expect(modal.getByRole('heading')).toBeFocused()
        await fit()
        await cancel()
        await expect(control).toBeFocused()
        assert.equal(calls('control').length, count)
        await control.click()
        await confirm(action)
        await expect(page.locator('.run-panel')).toContainText('Queue and results saved.')
        await expect(id('resume-run')).toBeEnabled()
        await click('resume-run')
        await expect(modal).toContainText('use your quota')
        await confirm('resume')
        await expect(id('pause-run')).toBeEnabled()
      }
    })
    await group('blocked-and-paused-participants-cannot-resume', async () => {
      await open(fixture(['claude']), sampleRun('stopped', ['claude']))
      await expect(id('resume-run')).toBeDisabled()
      await expect(page.locator('.run-panel')).toContainText('A participant is disabled')
      await open(fixture(['codex'], { projects: [{ ...project, active: false }] }), sampleRun('paused'))
      await expect(id('resume-run')).toBeDisabled()
      await expect(page.locator('.run-panel')).toContainText('Resume project protection before reviewing changes or continuing the run.')
    })
    await group('task-takeover-reassign-and-required-route', async () => {
      const failed = sampleRun('blocked', ['codex', 'gemini'])
      Object.assign(failed.tasks[0], { status: 'failed', error: 'route_unavailable' })
      Object.assign(failed.tasks[1], { status: 'failed', error: 'quota' })
      await open(fixture(['codex', 'gemini', 'claude']), failed)
      const tasks = page.locator('.task-item')
      const impl = tasks.nth(0)
      await expect(id('task-issue')).toHaveText(['Required connection unverified', 'Provider limit reached'])
      await impl.locator('summary').click()
      await expect(impl).toContainText('No alternate route or agent was used.')
      await expect(button('Reassign', impl)).toHaveCount(0)
      await button('Take over', impl).click()
      await expect(modal).toContainText('isolated task folder')
      await confirm('takeover', 'implementation')
      await button('Open task folder').click()
      await button('Submit manual edits', impl).click()
      await confirm('complete', 'implementation')
      assert.equal(calls('open_workspace').at(-1).task, 'implementation')
      const tests = tasks.nth(1)
      await tests.locator('summary').click()
      await button('Reassign', tests).click()
      await expect(modal.locator('option')).toHaveCount(1)
      await expect(modal.getByRole('combobox')).toHaveValue(JSON.stringify(['codex', null]))
      const sent = await confirm('reassign', 'tests')
      assert.deepEqual(sent.agent, profile('codex'))
    })
    await group('old-confirmation-cannot-change-a-new-owner-attempt-or-status', async () => {
      for (const next of [{status:'done'}, {attempt:2}, {agent:'gemini'}, {label:'Changed'}]) {
        const active = sampleRun('running', ['codex','gemini'])
        await open(fixture(['codex','gemini']), active)
        const impl = page.locator('.task-item').first()
        await impl.locator('summary').click()
        await button('Take over', impl).click()
        await expect(id('confirm-action')).toBeVisible()
        Object.assign(active.tasks[0], next)
        await expect(modal.getByRole('alert')).toContainText('The task status or owner changed', {timeout:8500})
        await expect(id('confirm-action')).toHaveCount(0)
        await cancel()
        assert.equal(calls('control').length, 0)
      }
    })
    await group('reassignment-recipient-disappears-without-account-fallback', async () => {
      const interrupted = sampleRun('blocked', ['codex', 'gemini', 'antigravity'])
      Object.assign(interrupted.tasks[0], { status: 'failed', error: 'unknown', detail: 'UNTRUSTED_FIXTURE_DETAIL' })
      const modelWithChoices = fixture(['codex', 'gemini', 'antigravity'], { blocked_agents: ['claude'] })
      await open(modelWithChoices, interrupted)
      const impl = page.locator('.task-item').first()
      await expect(impl.locator('summary')).toContainText('Expand for details')
      await impl.locator('summary').click()
      await expect(impl).not.toContainText('UNTRUSTED_FIXTURE_DETAIL')
      await button('Reassign', impl).click()
      await expect(modal.locator('option')).toHaveCount(2)
      await modal.getByRole('combobox').selectOption(JSON.stringify(['antigravity', null]))
      model.state.agents.find(a => a.id === 'antigravity').available = false
      await refreshed()
      await expect(modal.getByRole('alert')).toContainText('No reassignment was sent')
      await expect(id('confirm-action')).toHaveCount(0)
      await cancel()
      assert.equal(calls('control').length, 0)
    })
    await group('unverified-review-evidence-and-reviewer-only-retry', async () => {
      const review = sampleRun('review')
      review.tasks.forEach(task => { task.status = 'done' })
      review.changes = 1
      review.review = { verdict: 'unverified', tests: 'unverified', reviewed_files: ['sample.txt'], reason: 'Pending' }
      review.tasks[2].evidence = [{ kind: 'command', command: 'example', exit_code: 0, truncated: true }]
      review.tasks[2].output = 'Reported success'
      await open(fixture(), review)
      const reviewer = page.locator('.task-item').last()
      await reviewer.locator(':scope > summary').click()
      await reviewer.getByText(/Command evidence/).click()
      await expect(reviewer.locator('.receipt')).toContainText('Partial output')
      await expect(reviewer).toContainText('A successful exit alone cannot establish a passing test.')
      await expect(button('Take over', reviewer)).toHaveCount(0)
      await expect(page.locator('.run-panel')).toContainText('No verified test pass')
      await click('review-run')
      await expect(modal).toContainText('prevent integration')
      await expect(id('review-file-write')).toHaveCount(0)
      await expect(modal.getByRole('checkbox')).toHaveCount(0)
      await cancel()
      await click('review-again')
      await expect(modal).toContainText('independent reviewer')
      await confirm('retry', 'review')
      assert.equal(calls('control').length, 1)
    })
    await group('reopen-distinguishes-matching-files-from-a-verified-backup', async () => {
      const interrupted = sampleRun('integrated')
      interrupted.recovery = 'matched'
      await open(fixture(), interrupted)
      await expect(id('merge-interruption')).toContainText('No write was repeated')
      await expect(page.getByText('Changes integrated. A backup is on the timeline.')).toHaveCount(0)
      interrupted.recovery = 'recheck'
      interrupted.status = 'review'
      await open(fixture(), interrupted)
      await expect(id('merge-interruption')).toContainText('current files differ')
      assert.equal(calls('integrate').length, 0)
    })
    await group('unidentified-legacy-owner-requires-explicit-assignment', async () => {
      const review = sampleRun('blocked')
      review.tasks.forEach(task => { task.status = 'done' })
      Object.assign(review.tasks[2], {status:'failed', error:'reassign_required', needs_assignment:true})
      await open(fixture(), review)
      const owner = page.locator('.task-item').last()
      await owner.locator(':scope > summary').click()
      await expect(owner).toContainText('original assignee could not be verified')
      await expect(id('review-again')).toHaveCount(0)
      await expect(button('Retry', owner)).toHaveCount(0)
      await button('Reassign', owner).click()
      await expect(modal).toContainText('Codex CLI')
      assert.equal(calls('control').length, 0)
      const assigned = await confirm('reassign', 'review')
      assert.equal(assigned.agent.id, 'codex')
    })
    await group('partial-integration-allows-review-only-no-reassignment', async () => {
      const partial = sampleRun('review', ['codex', 'gemini'])
      partial.integrated_files = ['already.py']
      partial.review = { verdict: 'unverified', tests: 'unverified', reviewed_files: [],
        reason: 'The saved approval needs a fresh independent review before integration.' }
      partial.tasks.forEach(task => { task.status = 'done' })
      await open(fixture(['codex', 'gemini']), partial)
      const panel = page.locator('.run-panel')
      await expect(panel).toContainText('Assignments are locked')
      for (const row of await page.locator('.task-item > summary').all()) await row.click()
      for (const action of ['Retry','Reassign','Take over']) await expect(button(action, panel)).toHaveCount(0)
      await click('review-again')
      await confirm('retry', 'review')
      assert.equal(calls('control').length, 1)
      partial.status = 'paused'
      await open(fixture(['codex', 'gemini']), partial)
      await expect(id('review-again')).toHaveCount(0)
      await expect(id('resume-run')).toBeEnabled()
    })
    await group('approved-conflict-block-and-safe-merge-cancellation', async () => {
      await page.setViewportSize({ width: 930, height: 608 })
      const ready = sampleRun('ready')
      ready.tasks.forEach(task => { task.status = 'done' })
      ready.changes = 1
      ready.review = { verdict: 'approve', tests: 'passed', reviewed_files: ['sample.txt'], reason: '',
        test_receipt: { executed: 2, runner: 'sample', binding: 'synthetic', matched_files: ['sample.txt'] } }
      await open(fixture(), ready)
      await page.locator('.review-reason summary').click()
      await expect(id('review-test-count')).toContainText('Test methods verified as executed · 2')
      model.conflict = true
      await click('review-run')
      await expect(modal).toContainText('prevent integration')
      await expect(id('review-file-write')).toHaveCount(0)
      await cancel()
      model.conflict = false
      await click('review-run')
      await expect(modal.locator('.line-diff')).toContainText('changed sample')
      await modal.getByRole('checkbox', { name: 'sample.txt' }).check()
      await click('review-file-write')
      await expect(modal).toContainText('A safety backup will be made first.')
      await expect(modal.locator('.confirm-files')).toContainText('sample.txt')
      await cancel()
      assert.equal(calls('integrate').length, 0)
    })
    await group('running-item-23-redirect-and-cross-page-navigation', async () => {
      const history = Array.from({ length: 23 }, (_, i) => ({
        ...sampleRun(i === 22 ? 'running' : 'integrated'), id: 'run-' + (i + 1), goal: 'Sample goal ' + (i + 1),
      }))
      await open(fixture(), ...history)
      await expect(page.locator('.run-goal')).toHaveText('Sample goal 23')
      assert.deepEqual(calls('runs').slice(0, 2).map(c => c.offset), [0, 20])
      await expect(id('pause-run')).toBeEnabled()
      await expect(button('New run')).toHaveCount(0)
      await click('run-newer')
      await expect(page.locator('.run-goal')).toHaveText('Sample goal 1')
      await expect(button('New run')).toHaveCount(0)
      await expect(id('view-active-run')).toBeEnabled()
      await click('run-older')
      await expect(page.locator('.run-goal')).toHaveText('Sample goal 23')
      await expect(button('New run')).toHaveCount(0)
      await click('run-newer')
      await click('view-active-run')
      await expect(page.locator('.run-goal')).toHaveText('Sample goal 23')
      await expect(id('pause-run')).toBeEnabled()
      assert.equal(calls('control').length, 0)
    })
    await group('missing-original-choose-older-copy-and-cancel', async () => {
      const missing = fixture([])
      const version = { id: 'older', files: 3, changes: 1, at: moment, reason: 'initial',
        git: {}, skipped: 2, paths: ['src/text.py'], skipped_reasons: { excluded: 2 } }
      missing.history = [{ ...version, id: 'latest', reason: 'auto', files: 0 }, version]
      Object.assign(missing.state.projects[0], { snapshots: 2, error: 'Original folder missing.' })
      missing.preview = null
      await open(missing)
      await click('nav-timeline')
      await expect(id('rescue-copy')).toBeDisabled()
      await id('snapshot').last().click()
      await expect(id('rescue-copy')).toBeEnabled()
      await click('rescue-copy')
      await expect(id('rescue-copy')).toBeEnabled()
      assert.equal(calls('rescue_preview').length, 1)
      await expect(modal).toHaveCount(0)
      model.preview = { snapshot: version.id, files: 3, bytes: 2048, directories: 1, skipped: 2,
        paths: ['src/text.py', 'src/label.py'], paths_omitted: 1,
        destination: 'X:\\Synthetic\\Copies\\Readmeter', proof: 'synthetic first consent' }
      await click('rescue-copy')
      await expect(id('rescue-destination')).toHaveValue(model.preview.destination)
      await expect(id('rescue-destination')).not.toBeEditable()
      await expect(id('rescue-summary').locator('span')).toHaveText(['3 files', '1 folder', '2,048 bytes', '2 skipped'])
      await expect(id('rescue-paths').locator('li')).toHaveText(model.preview.paths)
      await expect(modal).toContainText('One more path will be copied')
      await expect(modal).toContainText('Only protected files')
      await expect(modal).not.toContainText(model.preview.proof)
      await fit()
      await click('rescue-cancel')
      await expect(modal).toHaveCount(0)
      await click('rescue-copy')
      await expect(id('rescue-confirm')).toBeEnabled()
      await cancel()
      await expect(id('rescue-copy')).toBeFocused()
      await expect.poll(() => calls('forget_selection').length).toBe(2)
      assert(calls('forget_selection').every(c => c.purpose === 'rescue'))
      assert.equal(calls('rescue_save').length, 0)
    })
    await group('copy-stale-consent-and-new-destination-receipt', async () => {
      await compact()
      model.preview.proof = 'synthetic expired consent'
      model.deny.rescue_save = 'The preview expired. Choose a folder again.'
      await click('rescue-copy')
      await click('rescue-confirm')
      await expect(modal.getByRole('alert')).toHaveText(model.deny.rescue_save)
      await expect(id('rescue-confirm')).toHaveCount(0)
      await expect(id('rescue-result')).toHaveCount(0)
      await click('rescue-close')
      delete model.deny.rescue_save
      model.preview.proof = 'synthetic new consent'
      model.preview.policy_skipped = 1
      model.savedAt = 'X:\\Synthetic\\Copies\\Readmeter restored'
      await click('rescue-copy')
      await expect(id('rescue-confirm')).toBeEnabled()
      await fit()
      await click('rescue-confirm')
      await expect(id('rescue-result')).toBeVisible()
      await expect(id('rescue-policy-skipped')).toContainText('exclude 1')
      await expect(id('rescue-destination')).toHaveValue(model.savedAt)
      await expect(id('rescue-destination')).not.toBeEditable()
      await id('rescue-destination').focus()
      const selection = await id('rescue-destination').evaluate(el => el.value.slice(el.selectionStart, el.selectionEnd))
      assert.equal(selection, model.savedAt)
      await expect(id('rescue-confirm')).toHaveCount(0)
      assert.deepEqual(calls('rescue_save').at(-1), { op: 'rescue_save', project: project.id, snapshot: 'older',
        proof: model.preview.proof, confirmed: true })
      assert.equal(calls('rescue_save').length, 2)
      await fit()
      await click('rescue-close')
      await expect(modal).toHaveCount(0)
    })
    await group('legacy-history-explicit-consent-never-resumes-run', async () => {
      await page.setViewportSize({ width: 930, height: 608 })
      const participants = ['antigravity', 'codex']
      const paused = sampleRun('paused', participants)
      paused.needs_history_review = true
      const scenario = fixture(participants, { blocked_agents: ['claude'] })
      const recipients = paused.authorized.map(({ id, label }) => ({ id, label }))
      const initial = {
        text: '<strong>Older history</strong>\n' +
          Array.from({ length: 72 }, (_, i) => 'Historical note ' + i).join('\n'),
        recipients, proof: 'a'.repeat(64),
      }
      scenario.legacyHistory = initial
      await open(scenario, paused)
      const identity = { project: project.id, run: paused.id }
      const inspect = async review => {
        await expect(id('resume-run')).toBeDisabled()
        await click('run-history-review')
        await expect(modal).toContainText('Antigravity CLI')
        await expect(modal).toContainText('Codex CLI')
        await expect(modal).not.toContainText(review.proof)
        const text = modal.locator('pre')
        await expect(text).toBeVisible()
        assert.equal(await text.textContent(), review.text)
        await expect(text.locator('*')).toHaveCount(0)
        await expect(text).toHaveAttribute('tabindex', '0')
        await text.focus()
        await expect(text).toBeFocused()
        await page.keyboard.press('PageDown')
        await expect.poll(() => text.evaluate(node => node.scrollTop)).toBeGreaterThan(0)
        await fit()
      }
      await inspect(initial)
      await cancel()
      assert.equal(calls('run_history_approve').length, 0)
      assert.equal(calls('control').length, 0)
      assert.equal(paused.needs_history_review, true)
      // A cancelled review must not be reused for a later approval.
      const current = { ...initial, text: initial.text + '\nNew note · 确认本次范围', proof: 'b'.repeat(64) }
      scenario.legacyHistory = current
      await inspect(current)
      assert.deepEqual(calls('run_history_review'), [
        { op: 'run_history_review', ...identity }, { op: 'run_history_review', ...identity },
      ])
      await click('confirm-action')
      await expect(modal).toHaveCount(0)
      await expect(id('resume-run')).toBeEnabled()
      assert.deepEqual(calls('run_history_approve'), [{
        op: 'run_history_approve', ...identity, text: current.text, proof: current.proof, confirmed: true,
      }])
      assert.equal(paused.needs_history_review, false)
      assert.equal(paused.status, 'paused')
      assert.equal(calls('control').length, 0)
      assert.equal(calls('start').length, 0)
    })
    await context.close()
    assert.equal(report.unexpectedRequests, 0)
    assert.deepEqual(problems, [])
    report.status = 'PASS'
  } finally {
    await browser.close()
  }
}

run().catch(error => {
  report.status = 'FAIL'
  report.failedAt = stage
  report.error = error.name
  process.exitCode = 1
  // Include test assertion locations, not paths, rendered account data or URLs.
  const location = /\bui_states\.cjs:(\d+):/.exec(error.stack || '')
  if (location) report.line = Number(location[1])
}).finally(() => process.stdout.write(JSON.stringify(report) + '\n'))
