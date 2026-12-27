'use strict'

// Run node acceptance/ui_recovery.cjs after npm run ui. This exercises only
// the renderer. The fixture never reads or writes a project, opens a chooser,
// connects to a desktop application, or starts a provider or a local server.
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')
const assert = require('node:assert/strict')
const { chromium } = require('playwright')
const { expect } = require('@playwright/test')

const report = {
  format: 'agent-blackbox.renderer-recovery.v1', status: 'FAIL',
  started: new Date().toISOString(), fixture: 'synthetic IPC', checks: [], unexpectedRequests: 0,
}
const snapshot = {
  id: 'version', at: '2026-01-01T10:00:00Z', reason: 'initial', files: 83,
  changes: 1, paths: ['example-1.py'], git: {}, skipped: 0,
}
const project = {
  id: 'sample', root: 'X:\\Example\\Sample', name: 'Sample', active: true,
  agent: 'codex', profile: null, profile_label: 'Default', goal: '', notes: '',
  architecture: '', constraints: '', next_steps: '', last_saved: snapshot.at, last_checked: snapshot.at,
  error: null, session_partial: false, session_linked: false, session_native: false,
  session_error: null, latest: snapshot, snapshots: 1, events: 0,
}
const providers = ['codex', 'claude', 'gemini', 'antigravity']
const state = {
  projects: [], agents: providers.map(id => ({ id, available: false, path: null, name: id })),
  profiles: providers.map(id => ({ id, label: 'Default', profile: null })),
  blocked_agents: ['claude', 'gemini'], language: 'en', portable: true, tray: true,
  version: 'fixture', interrupted: false, autostart: false, agy_guard: false,
  storage_warning: null, data_dir: 'X:\\Example\\UserData\\Library',
}
const changes = Array.from({ length: snapshot.files }, (_, i) => ({
  path: 'example-' + (i + 1) + '.py', before: 'original', after: 'saved', kind: 'modified',
}))
const fakeLog = 'X:\\Example\\session.jsonl'
const packetText = (language, id, target) => (language === 'zh' ? '工程摘要' : 'Project summary')
  + ' / ' + id + ' / ' + (target ?? 'local')
let packetGeneration = 1, saveResult = 'saved'
const packetJson = (language, owner, target) => JSON.stringify({
  format: 'agent-blackbox.continuity', version: '1.0', runs: [], extensions: {},
  project: owner, language, target, generation: packetGeneration,
  tasks: ['<strong>JSON-only record</strong>'], commands: ['Synthetic command'],
  events: Array.from({ length: 50 }, (_, i) => 'Saved event ' + i),
  source: 'Synthetic source / 来源',
}, null, 2) + '\n'
const calls = []
const previewCalls = []
const packetCalls = []
const archive = { liveFailure: false, issue: null, hold: null }
let holdLive
function savedSummary(language, owner) {
  const packet = { format: 'agent-blackbox.continuity', version: '1.0',
    project: { name: owner }, target: null, runs: [], extensions: { 'org.agentblackbox.history': 'saved-only' } }
  // The real service sorts its JSON keys separately from the IPC object.
  const json = JSON.stringify(Object.fromEntries(Object.entries(packet).reverse()), null, 2) + '\n'
  return { markdown: '# Saved\n\n' + packetText(language, owner, null) + '\n\nArchive only',
    json, packet, saved_only: true }
}
const savedText = '<strong>Historical only</strong>\n' + 'Saved line\n'.repeat(80)
const sent = op => calls.filter(call => call.op === op)
let stale = false, problems = 0, stage = 'local renderer files'
let serviceDown = false, rescans = 0
const versions = [snapshot], events = []
const workProjectId = 'sample-work'
const workSnapshot = {
  id: 'work-backup', at: '2026-01-02T11:30:00Z', reason: 'before-restore',
  files: 1, changes: 1, paths: ['work-only.md'], git: {}, skipped: 0,
}
const histories = new Map([
  [project.id, { versions, events }],
  [workProjectId, { versions: [workSnapshot], events: [] }],
])
const historyCalls = []

function independentProject(owner) {
  assert(!histories.has(owner.id))
  const latest = { ...snapshot, id: owner.id + '-initial', files: 1, paths: [owner.id + '-only.md'] }
  histories.set(owner.id, { versions: [latest], events: [] })
  return { ...owner, latest, snapshots: 1, events: 0, last_saved: latest.at, last_checked: latest.at }
}

function synthetic(op, params) {
  if (op === 'state') {
    if (serviceDown) throw new Error('Synthetic storage is not ready.')
    if (params.rescan === true) rescans++
    return state
  }
  if (op === 'runs') return { items: [], total: 0, busy_id: null, busy_offset: null }
  if (op === 'history' || op === 'events') {
    const scope = histories.get(params.project)
    assert(scope, 'An unexpected project requested history')
    if (op === 'history') historyCalls.push(params)
    const items = op === 'history' ? scope.versions : scope.events
    return items.slice(params.offset, params.offset + params.limit)
  }
  // Only Sample has a synthetic working tree. Never serve that tree or its
  // previews for another registration, even one with the same name or path.
  if (['files', 'diff', 'preview', 'restore'].includes(op)) {
    if (params.project !== project.id || !versions.some(row => row.id === params.snapshot)) {
      problems++
      throw new Error('Unexpected working tree or version')
    }
  }
  if (op === 'files') return changes.map(item => item.path)
  if (op === 'diff') return changes
  if (op === 'preview') {
    previewCalls.push(params)
    const truncated = params.path === 'example-83.py'
    if (params.saved === true) return {
      before: null, after: params.path === 'example-82.py' ? '' : savedText,
      after_hash: 'saved', binary: false, truncated,
    }
    return {
      before: 'CURRENT', after: 'TARGET', before_hash: stale ? 'newer' : 'original', after_hash: 'saved',
      truncated,
    }
  }
  if (op === 'packet') {
    packetCalls.push(params)
    if (params.saved === true) {
      if (archive.issue === 'unreadable') throw new Error('DO_NOT_SHOW_RAW_ARCHIVE_ERROR')
      const result = savedSummary(params.language, params.project)
      if (archive.issue === 'unmarked') delete result.saved_only
      if (archive.issue === 'wrong-scope') result.packet.extensions = {}
      if (archive.issue === 'recipient') result.packet.target = 'codex'
      if (archive.issue === 'nonempty-runs') result.packet.runs.push({ status: 'running' })
      if (archive.issue === 'unrelated-json') {
        result.json = JSON.stringify({ ...result.packet, project: { name: 'another project' } })
      } else if (archive.issue === 'malformed-json') result.json = '{'
      else if (archive.issue) result.json = JSON.stringify(result.packet)
      if (archive.hold) {
        const hold = archive.hold
        archive.hold = null
        return new Promise(resolve => { hold.release = () => resolve(result) })
      }
      return result
    }
    if (archive.liveFailure) throw new Error('Synthetic original folder was replaced.')
    if (archive.issue === 'archive-as-live') {
      const result = savedSummary(params.language, params.project)
      delete result.saved_only
      return result
    }
    const json = packetJson(params.language, params.project, params.target)
    const result = { markdown: '# Example\n\n' + packetText(params.language, params.project, params.target),
      json, packet: JSON.parse(json) }
    if (holdLive) {
      const hold = holdLive
      holdLive = null
      return new Promise(resolve => { hold.release = () => resolve(result) })
    }
    return result
  }
  calls.push({ op, ...params })
  switch (op) {
    case 'choose_folder': return project.root
    case 'forget_selection': return null
    case 'protect': state.projects = [project]; return project
    case 'acknowledge': state.interrupted = false; return null
    case 'show_project': throw new Error('The synthetic project directory cannot be opened.')
    case 'capture': return null
    case 'settings': return Object.assign(state, params.fields)
    case 'choose_session': return fakeLog
    case 'link_session':
    case 'unlink_session': {
      const linked = op === 'link_session'
      return Object.assign(project, { session_linked: linked, session_native: linked, session_partial: linked })
    }
    case 'resume_session': throw new Error('The synthetic agent refused this request.')
    case 'handoff': throw new Error('The synthetic recipient declined.')
    case 'copy': return null // Synthetic IPC only. Do not touch the system clipboard.
    case 'choose_packet':
      return { markdown: '# Incoming\n\n<strong>Example</strong>', json: '{}', packet: {} }
    case 'rescue_preview': {
      const source = histories.get(params.project)?.versions.find(row => row.id === params.snapshot)
      assert(source, 'A different project owns this version')
      const paths = params.project === project.id ? changes.slice(0, 40).map(c => c.path) : source.paths
      return { snapshot: source.id, files: source.files, directories: 0, bytes: 831, skipped: 0,
        paths, paths_omitted: source.files - paths.length,
        destination: 'X:\\Recovered\\Sample', proof: 'synthetic-preview-only' }
    }
    case 'save_packet':
      if (saveResult === 'denied') throw new Error('The synthetic location refused this file.')
      return saveResult !== 'cancelled'
    case 'restore': return { restored: 1, backup: snapshot, snapshot }
  }
  problems++
  throw new Error('Unplanned action')
}

async function run() {
  const origin = 'https://renderer-recovery.invalid/'
  const ui = path.resolve(__dirname, '..', 'out', 'ui')
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8')
  const files = new Map([[origin, { body: html, contentType: 'text/html; charset=utf-8' }]])
  for (const [, file, ext] of html.matchAll(/(?:src|href)="\.\/assets\/([\w.-]+\.(js|css))"/g)) {
    files.set(origin + 'assets/' + file, {
      body: fs.readFileSync(path.join(ui, 'assets', file)),
      contentType: ext === 'js' ? 'text/javascript' : 'text/css',
    })
  }
  assert(files.size >= 3)
  report.ui_sha256 = Object.fromEntries([...files].map(([url, file]) => [
    url.slice(origin.length) || 'index.html', createHash('sha256').update(file.body).digest('hex'),
  ]))
  const browser = await chromium.launch({
    ...(fs.existsSync(chromium.executablePath()) ? { executablePath: chromium.executablePath() } : { channel: 'chrome' }),
    headless: true, chromiumSandbox: true,
    args: ['--disable-background-networking', '--disable-sync', '--disable-component-update',
      '--host-resolver-rules=MAP * ~NOTFOUND', '--no-proxy-server', '--disable-gpu'],
  })
  try {
    report.browser = browser.version()
    const context = await browser.newContext({
      offline: true, serviceWorkers: 'block', acceptDownloads: false, reducedMotion: 'reduce',
      viewport: { width: 930, height: 608 }, deviceScaleFactor: 1.5,
    })
    await context.route('**/*', route => {
      const file = files.get(route.request().url())
      if (file && route.request().method() === 'GET') return route.fulfill(file)
      report.unexpectedRequests++
      return route.abort('blockedbyclient')
    })
    await context.routeWebSocket('**/*', socket => { report.unexpectedRequests++; return socket.close() })
    const page = await context.newPage()
    page.setDefaultTimeout(6000)
    page.on('pageerror', () => { problems++ })
    await page.exposeFunction('fixture', synthetic)
    await page.addInitScript(() => {
      window.receivedArchives = 0
      window.blackbox = { invoke: async (op, args) => {
        const result = await window.fixture(op, args)
        if (op === 'packet' && result?.saved_only === true) window.receivedArchives++
        return result
      } }
    })
    const id = name => page.getByTestId(name)
    const click = name => id(name).click()
    const button = name => page.getByRole('button', { name, exact: true })
    const modal = page.locator('dialog[open]')
    const checkVersionSource = async (owner, version = snapshot, label = 'Initial save') => {
      await expect(id('version-source-path')).toHaveText(owner.root)
      await expect(id('version-source')).toContainText('Codex CLI')
      await expect(id('version-source')).toContainText(owner.profile ? owner.profile_label : 'Default environment')
      await expect(id('version-source')).toContainText(label)
      await expect(id('version-source').locator('time')).toHaveAttribute('datetime', version.at)
    }
    const esc = async () => { await page.keyboard.press('Escape'); await expect(modal).toHaveCount(0) }
    const refresh = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
    const checkSummary = async expected => {
      const disclosure = modal.locator('details > summary')
      const content = id('handoff-final-text')
      const zh = state.language === 'zh'
      await disclosure.focus()
      await page.keyboard.press('Enter')
      await expect(content).toBeVisible()
      await expect(content).toHaveAccessibleName(zh ? '将发送的完整摘要' : 'Full summary to send')
      assert.equal(await content.textContent(), expected)
      await expect(content.locator('*')).toHaveCount(0)
      await page.keyboard.press('Tab')
      await expect(content).toBeFocused()
      if (expected.length > 1000) {
        await page.keyboard.press('PageDown')
        await expect.poll(() => content.evaluate(node => node.scrollTop)).toBeGreaterThan(0)
      }
      await page.keyboard.press('Tab')
      await expect(button(zh ? '取消' : 'Cancel')).toBeFocused()
      await page.keyboard.press('Shift+Tab')
      await expect(content).toBeFocused()
    }
    const group = async (name, test) => {
      stage = name
      await test()
      assert.equal(problems, 0)
      assert.equal(report.unexpectedRequests, 0)
      report.checks.push(name)
    }

    await group('keyboard-setup-without-agents', async () => {
      await page.emulateMedia({ forcedColors: 'active' })
      await page.goto(origin)
      await id('choose-project').focus()
      await page.keyboard.press('Enter')
      await expect(modal.getByRole('heading')).toBeFocused()
      await page.keyboard.press('Shift+Tab')
      await expect(id('protect-start')).toBeFocused()
      await page.keyboard.press('Tab')
      await expect(button('Close')).toBeFocused()
      await esc()
      await expect(id('choose-project')).toBeFocused()
      assert.equal(sent('protect').length, 0)
      await page.keyboard.press('Enter')
      await id('protect-start').press('Enter')
      await expect(page.locator('.project-panel')).toContainText('Files only')
      assert.equal(sent('protect').length, 1)
      await page.emulateMedia({ forcedColors: 'none' })
    })
    await group('session-link-consent-and-partial-record', async () => {
      for (const a of state.agents) a.available = ['codex', 'antigravity'].includes(a.id)
      await refresh()
      await click('quick-recover')
      await click('link-session')
      await expect(modal).toContainText(fakeLog)
      await expect(modal).toContainText('New entries from this file will also be read.')
      await esc()
      assert.equal(sent('link_session').length, 0)
      assert.equal(sent('choose_session')[0].project, project.id)
      await click('link-session')
      await click('confirm-action')
      await expect(id('resume-session')).toBeEnabled()
      assert.deepEqual(sent('link_session'), [{ op: 'link_session', project: project.id, log: fakeLog, confirmed: true }])
      await expect(page.locator('.recovery')).toContainText('Only part of the session was read.')
      await click('nav-timeline')
      await click('timeline-events')
      await expect(page.locator('.timeline')).toContainText('Some events may be missing.')
      Object.assign(project, { session_error: 'Synthetic log unavailable.', session_native: false })
      await refresh()
      await click('nav-recovery')
      await button('Hand off').click()
      await expect(id('handoff-session-warning')).toContainText('Session recording may have stopped.')
      await expect(id('handoff-session-warning')).toContainText('verify the current project files separately')
      assert.equal(sent('handoff').length, 0)
      Object.assign(project, { session_error: null, session_native: true })
      await refresh()
      await expect(id('handoff-session-warning')).toHaveCount(0)
      await click('nav-timeline')
    })
    await group('native-resume-denial-and-unlink-consent', async () => {
      await click('nav-recovery')
      await click('resume-session')
      await expect(modal).toContainText(project.root)
      await esc()
      assert.equal(sent('resume_session').length, 0)
      await click('resume-session')
      await click('confirm-action')
      await expect(modal.getByRole('alert')).toContainText('synthetic agent refused')
      assert.deepEqual(sent('resume_session'), [{ op: 'resume_session', project: project.id, confirmed: true }])
      await esc()
      await button('Unlink').click()
      await expect(modal).toContainText('saved project events will be kept')
      await esc()
      assert.equal(sent('unlink_session').length, 0)
      await button('Unlink').click()
      await click('confirm-action')
      await expect(id('link-session')).toBeEnabled()
      await expect(id('resume-session')).toHaveCount(0)
      assert.deepEqual(sent('unlink_session'), [{ op: 'unlink_session', project: project.id }])
    })
    await group('handoff-draft-consent-and-explicit-reviewer', async () => {
      await click('nav-overview')
      await click('quick-handoff')
      await expect(id('handoff-target')).toHaveValue(JSON.stringify(['antigravity', null]))
      await expect(id('handoff-codex-review')).not.toBeChecked()
      await click('handoff-start')
      await expect(id('packet-source')).toContainText('Codex CLI')
      await expect(id('packet-source-path')).toHaveText(project.root)
      await expect(id('handoff-confirm-target')).toContainText('Antigravity CLI')
      await expect(id('handoff-confirm-reviewer')).toHaveCount(0)
      await esc()
      assert.equal(sent('handoff').length, 0)
      await id('handoff-codex-review').check()
      await button('Edit copy').click()
      const draft = 'Only this edited copy\n\n  <strong>Keep spaces</strong> & 结束\n' +
        Array.from({ length: 60 }, (_, i) => 'Keyboard review line ' + i).join('\n')
      await page.getByLabel('Edit summary copy').fill(draft)
      await expect(page.getByLabel('Edit summary copy')).toHaveValue(draft)
      await expect(id('handoff-target')).toBeDisabled()
      await expect(id('edit-notes')).toBeDisabled()
      await click('handoff-start')
      await expect(id('handoff-confirm-target')).toContainText('Antigravity CLI')
      await expect(id('handoff-confirm-reviewer')).toContainText('Codex CLI')
      await expect(modal).toContainText('use your quota')
      await checkSummary(draft)
      await click('confirm-action')
      await expect(modal.getByRole('alert')).toContainText('synthetic recipient declined')
      assert.deepEqual(sent('handoff'), [{ op: 'handoff', project: project.id, target: state.profiles[3],
        language: 'en', text: draft, partners: [state.profiles[0]], confirmed: true }])
      await esc()
      await expect(page.getByLabel('Edit summary copy')).toHaveValue(draft)
      await button('Discard edits').click()
      await expect(id('packet-preview')).toContainText('Project summary')
    })
    await group('inert-import-preview-and-cancellation', async () => {
      await click('packet-transfer')
      await click('packet-import')
      await expect(modal).toContainText(project.root)
      await expect(id('packet-import-limits')).toContainText('12,000')
      await expect(id('packet-import-limits')).toContainText('800')
      await expect(id('packet-import-limits')).toContainText('Keep the original JSON and project files.')
      await expect(id('packet-import-preview')).toContainText('<strong>Example</strong>')
      await expect(id('packet-import-preview').locator('strong')).toHaveCount(0)
      await esc()
      assert.equal(sent('import_packet').length, 0)
    })
    await group('browse-paged-files-and-preview-tabs', async () => {
      const start = previewCalls.length
      await page.setViewportSize({ width: 620, height: 404 })
      await click('nav-timeline')
      await button('Browse all files').click()
      await expect(modal.locator('.change-item')).toHaveCount(80)
      const saved = id('saved-file-content')
      await expect(saved).toHaveAccessibleName('Saved file contents · example-1.py')
      await expect(modal.locator('.file-title')).toHaveText('Saved version · example-1.py')
      await expect(modal.locator('.content-tabs, .line-diff, .preview-note')).toHaveCount(0)
      await button('Next files').click()
      await expect(modal.locator('.change-item')).toHaveCount(3)
      await button('example-82.py').click()
      await expect(saved).toHaveText('Empty file')
      await button('Previous files').click()
      await modal.getByRole('searchbox').fill('example-83.py')
      await expect(modal.locator('.change-item')).toHaveCount(1)
      await expect(modal).toContainText('Preview shortened.')
      await expect(modal.locator('.content-tabs, .line-diff')).toHaveCount(0)
      await expect(saved).toHaveAccessibleName('Saved file contents · example-83.py')
      assert.equal(await saved.textContent(), savedText)
      await expect(saved.locator('*')).toHaveCount(0)
      await button('example-83.py').focus()
      await page.keyboard.press('Tab')
      await expect(saved).toBeFocused()
      await page.keyboard.press('PageDown')
      await expect.poll(() => saved.evaluate(node => node.scrollTop)).toBeGreaterThan(0)
      const requests = previewCalls.slice(start)
      assert(requests.some(request => request.path === 'example-83.py'))
      for (const request of requests) assert.deepEqual(request,
        { project: project.id, snapshot: snapshot.id, path: request.path, saved: true })
      await esc()
    })
    await group('stale-compare-refresh-and-hidden-selection', async () => {
      const start = previewCalls.length
      stale = true
      await click('compare-restore')
      await expect(modal).toContainText('Files changed. Compare again before proceeding.')
      await expect(id('review-file-write')).toBeDisabled()
      assert.equal(sent('restore').length, 0)
      stale = false
      await button('Compare again').click()
      await expect(modal.locator('.line-diff')).toContainText('TARGET')
      await button('Current').click()
      await expect(modal.locator('.source-preview')).toHaveText('CURRENT')
      await button('Target').click()
      await expect(modal.locator('.source-preview')).toHaveText('TARGET')
      await button('Diff').click()
      await expect(modal.locator('.line-diff')).toContainText('TARGET')
      await modal.getByRole('searchbox').fill('example-83.py')
      await expect(modal).toContainText('Preview shortened.')
      await expect(id('saved-file-content')).toHaveCount(0)
      const requests = previewCalls.slice(start)
      assert(requests.some(request => request.path === 'example-83.py'))
      for (const request of requests) assert.deepEqual(request,
        { project: project.id, snapshot: snapshot.id, path: request.path })
      await expect(modal.locator('.filter-notice')).toContainText('82 selected files are hidden')
      await click('select-matches')
      await click('review-file-write')
      await expect(modal.getByRole('heading')).toBeFocused()
      await checkVersionSource(project)
      await expect(id('version-source')).not.toContainText('Initial save · versio')
      await expect(modal.locator('.confirm-files > div')).toHaveCount(1)
      await expect(modal.locator('.confirm-files')).toContainText('example-83.py')
      assert.equal(sent('restore').length, 0)
      await click('confirm-file-write')
      await expect(modal).toHaveCount(0)
      assert.deepEqual(sent('restore'), [{ op: 'restore', project: project.id, snapshot: snapshot.id,
        paths: ['example-83.py'], expected: { 'example-83.py': 'original' }, confirmed: true }])
    })
    const editor = lang => page.getByLabel(lang === 'zh' ? '修改摘要副本' : 'Edit summary copy')
    const changeLanguage = async lang => {
      await click('locale-toggle')
      await expect(page.locator('html')).toHaveAttribute('lang', lang === 'zh' ? 'zh-CN' : 'en')
    }
    const checkGenerated = async (language, owner = project, recipient = 'antigravity') => {
      await expect(id('packet-preview')).toContainText(packetText(language, owner.id, recipient))
    }
    await group('language-round-trip-keeps-reviewed-copy', async () => {
      await page.setViewportSize({ width: 930, height: 608 })
      await click('nav-overview')
      await click('quick-handoff')
      for (const [language, other] of [['en', 'zh'], ['zh', 'en']]) {
        const english = language === 'en'
        const draft = english ? 'Only this reviewed text' : '仅发送这个副本'
        await checkGenerated(language)
        await button(english ? 'Edit copy' : '编辑副本').click()
        await editor(language).fill(draft)
        await changeLanguage(other)
        await expect(editor(other)).toHaveValue(draft)
        await changeLanguage(language)
        await expect(editor(language)).toHaveValue(draft)
        const before = sent('handoff').length
        await click('handoff-start')
        await expect(modal).toContainText(english
          ? 'Editing the summary leaves those files intact.'
          : '编辑摘要不会删改这些文件。')
        await checkSummary(draft)
        await click('confirm-action')
        await expect(modal.getByRole('alert')).toContainText('synthetic recipient declined')
        assert.deepEqual(sent('handoff').slice(before), [{ op: 'handoff', project: project.id, target: state.profiles[3],
          language, text: draft, partners: [], confirmed: true }])
        await esc()
        await button(english ? 'Discard edits' : '撤销编辑').click()
        await changeLanguage(other)
      }
    })
    await group('discard-regenerates-in-current-language', async () => {
      const before = sent('handoff').length
      for (const [language, other] of [['en', 'zh'], ['zh', 'en']]) {
        await checkGenerated(language)
        await button(language === 'en' ? 'Edit copy' : '编辑副本').click()
        await editor(language).fill('Discard only after an explicit action')
        await changeLanguage(other)
        await expect(editor(other)).toHaveValue('Discard only after an explicit action')
        await button(other === 'en' ? 'Discard edits' : '撤销编辑').click()
        await checkGenerated(other)
        await expect(id('handoff-target')).toBeEnabled()
      }
      assert.equal(sent('handoff').length, before)
    })
    const second = independentProject({ ...project, id: 'second', name: 'Second', root: 'X:\\Example\\Second' })
    const work = { id: 'codex', profile: 'X:\\Example\\Work', label: 'Work' }
    const switcher = page.getByRole('combobox', { name: 'Switch project' })
    const selectProject = owner => switcher.selectOption(owner.id)
    async function replaceMissingProject(owner) {
      // The selected ID disappeared without an explicit archive. A partial list
      // must revoke the old grant, never implicitly select the remaining ID.
      const reads = packetCalls.length, actions = calls.length, historiesRead = historyCalls.length
      state.projects = [owner]
      await refresh()
      await expect(id('state-unconfirmed')).toContainText('The selected project could not be verified.')
      await expect(switcher).toHaveValue('')
      await expect(switcher.locator('option:checked')).toBeDisabled()
      await expect(modal).toHaveCount(0)
      for (const name of ['packet-preview', 'packet-json-content', 'packet-json-confirm',
        'packet-save-json', 'handoff-start', 'quick-handoff']) await expect(id(name)).toHaveCount(0)
      assert.equal(packetCalls.length, reads)
      assert.equal(historyCalls.length, historiesRead)
      assert.equal(calls.length, actions)
      await selectProject(owner)
      await expect(switcher).toHaveValue(owner.id)
      await expect(id('state-unconfirmed')).toHaveCount(0)
      await expect(id('quick-handoff')).toBeVisible()
      assert.equal(packetCalls.length, reads)
      await click('quick-handoff')
      await checkGenerated('en', owner)
      await expect(modal).toHaveCount(0)
      assert.deepEqual(packetCalls.slice(reads), [{ project: owner.id, target: 'antigravity', language: 'en' }])
      assert.equal(calls.length, actions)
    }
    const recipientKey = recipient => JSON.stringify([recipient.id, recipient.profile])
    await group('switch-project-and-recipient-without-draft-crossover', async () => {
      const before = sent('handoff').length
      state.profiles.push(work)
      state.projects.push(second)
      await refresh()
      await id('handoff-target').selectOption(recipientKey(work))
      await checkGenerated('en', project, 'codex')
      await button('Edit copy').click()
      await editor('en').fill('Only for Work in Sample')
      await expect(id('handoff-target')).toBeDisabled()
      await button('Discard edits').click()
      await id('handoff-target').selectOption(recipientKey(state.profiles[0]))
      await checkGenerated('en', project, 'codex')
      await expect(id('packet-preview')).not.toContainText('Only for Work in Sample')
      await id('handoff-target').selectOption(recipientKey(state.profiles[3]))
      await checkGenerated('en')
      await id('handoff-codex-review').check()
      await button('Edit copy').click()
      await editor('en').fill('Only for Sample')
      await selectProject(second)
      await click('quick-handoff')
      await checkGenerated('en', second)
      await expect(id('packet-preview')).not.toContainText('Only for Sample')
      await expect(id('handoff-codex-review')).not.toBeChecked()
      await button('Edit copy').click()
      await editor('en').fill('Only for Second')
      await selectProject(project)
      await click('quick-handoff')
      await checkGenerated('en')
      await expect(id('packet-preview')).not.toContainText('Only for Second')
      assert.equal(sent('handoff').length, before)
    })
    await group('lost-recipient-closes-consent-without-substitution', async () => {
      const before = sent('handoff').length
      await id('handoff-target').selectOption(recipientKey(work))
      await checkGenerated('en', project, 'codex')
      await button('Edit copy').click()
      await editor('en').fill('Keep this draft for Work only')
      await click('handoff-start')
      await expect(modal).toContainText(work.label)
      state.profiles = state.profiles.filter(item => item !== work)
      await refresh()
      await expect(id('handoff-unavailable')).toBeVisible()
      await expect(modal).toHaveCount(0)
      await expect(id('handoff-start')).toHaveCount(0)
      await expect(id('handoff-target')).toHaveValue(recipientKey(work))
      const lost = id('handoff-target').locator('option:checked')
      await expect(lost).toBeDisabled()
      await expect(lost).toContainText('Unavailable')
      await expect(editor('en')).toHaveValue('Keep this draft for Work only')
      await button('Discard edits').click()
      await expect(id('handoff-start')).toHaveCount(0)
      await id('handoff-target').selectOption(recipientKey(state.profiles[3]))
      await checkGenerated('en')
      await expect(id('handoff-unavailable')).toHaveCount(0)
      await expect(id('handoff-start')).toBeEnabled()
      assert.equal(sent('handoff').length, before)
    })
    await group('blank-draft-never-restores-or-sends-default-summary', async () => {
      const before = sent('handoff').length
      await button('Edit copy').click()
      await editor('en').fill('')
      await changeLanguage('zh')
      await expect(editor('zh')).toHaveValue('')
      await expect(id('handoff-start')).toBeDisabled()
      await changeLanguage('en')
      await expect(editor('en')).toHaveValue('')
      await expect(id('handoff-start')).toBeDisabled()
      await editor('en').fill('  \n  ')
      for (const key of ['handoff-start', 'packet-copy', 'packet-save-md']) await expect(id(key)).toBeDisabled()
      await button('Discard edits').click()
      await checkGenerated('en')
      assert.equal(sent('handoff').length, before)
    })
    await group('lost-reviewer-invalidates-previous-consent', async () => {
      const before = sent('handoff').length
      const reviewer = state.agents.find(a => a.id === 'codex')
      await id('handoff-codex-review').check()
      await click('handoff-start')
      await expect(id('handoff-confirm-reviewer')).toContainText('Codex CLI')
      reviewer.available = false
      await refresh()
      await expect(modal).toHaveCount(0)
      await expect(id('handoff-codex-review')).toHaveCount(0)
      reviewer.available = true
      await refresh()
      await expect(id('handoff-codex-review')).toBeVisible()
      await expect(id('handoff-codex-review')).not.toBeChecked()
      assert.equal(sent('handoff').length, before)
    })
    await group('storage-startup-retry-interruption-and-agent-rescan', async () => {
      const before = sent('handoff').length
      serviceDown = true
      state.interrupted = true
      await page.reload()
      await expect(page.getByRole('alert')).toContainText('Synthetic storage is not ready.')
      serviceDown = false
      await button('重试 / Retry').click()
      await expect(page.locator('.interrupted')).toContainText('Saved records are available.')
      await button('Dismiss').click()
      await expect(page.locator('.interrupted')).toHaveCount(0)
      assert.equal(sent('acknowledge').length, 1)
      await button('Open project folder ' + project.root).click()
      await expect(page.locator('.project-panel')).toContainText('cannot be opened')
      assert.deepEqual(sent('show_project'), [{ op: 'show_project', project: project.id }])
      await click('nav-settings')
      const scans = rescans
      await button('Refresh').click()
      await expect.poll(() => rescans).toBe(scans + 1)
      assert.equal(sent('handoff').length, before)
      assert.equal(sent('start').length, 0)
    })
    await group('timeline-pagination-and-no-change-capture', async () => {
      const twins = ['d14a6bfe3278405198a7b92ef465acad', 'd14a6b1354294ed5b040230af77e8233']
      for (let n = 1; n <= 81; n++) {
        versions.push({ ...snapshot, id: twins[n - 1] ?? 'v' + n, changes: n <= 2 ? 1 : n,
          at: n === 2 ? '2026-01-01T10:00:00.410Z' : snapshot.at,
          reason: n === 79 ? 'manual' : snapshot.reason })
        events.push({ id: 'e' + n, kind: 'note', text: 'Entry ' + n, at: snapshot.at })
      }
      project.snapshots = versions.length
      project.events = events.length
      await refresh()
      await click('nav-timeline')
      await expect(id('snapshot')).toHaveCount(80)
      await expect(id('snapshot').last().locator('strong')).toHaveText('Manual save')
      const labels = []
      for (const index of [1, 2]) {
        const row = id('snapshot').nth(index)
        const version = versions[index]
        const title = await row.locator('strong').innerText()
        const prefix = /^Initial save · ([0-9a-f]{7,12})$/.exec(title)?.[1]
        assert(prefix && version.id.startsWith(prefix))
        labels.push(title)
        await row.click()
        await expect(page.locator('.selected-save h2')).toHaveText(title)
        await click('rescue-copy')
        await checkVersionSource(project, version, title)
        assert.deepEqual(sent('rescue_preview').at(-1),
          { op: 'rescue_preview', project: project.id, snapshot: version.id })
        await click('rescue-cancel')
        await expect(modal).toHaveCount(0)
        await click('compare-restore')
        await expect(modal.locator('.line-diff')).toContainText('TARGET')
        assert.deepEqual(previewCalls.at(-1), { project: project.id, snapshot: version.id, path: 'example-1.py' })
        await click('review-file-write')
        await checkVersionSource(project, version, title)
        await esc()
      }
      assert.notEqual(labels[0], labels[1])
      assert.equal(sent('restore').length, 1)
      assert.equal(sent('rescue_save').length, 0)
      await button('Next page').click()
      await expect(id('snapshot')).toHaveCount(2)
      await expect(id('snapshot').last()).toContainText('81 changes')
      await expect(button('Next page')).toBeDisabled()
      versions.splice(1, 2, versions[2], versions[1])
      await button('Previous page').click()
      await expect(id('snapshot')).toHaveCount(80)
      await expect(id('snapshot').nth(1).locator('strong')).toHaveText(labels[1])
      await expect(id('snapshot').nth(2).locator('strong')).toHaveText(labels[0])
      await button('Save version').click()
      await expect(page.locator('.toast')).toContainText('No changes since the last save.')
      assert.deepEqual(sent('capture'), [{ op: 'capture', project: project.id }])
      await button('Dismiss message').click()
      await click('timeline-events')
      await expect(page.locator('article.event')).toHaveCount(80)
      await button('Next page').click()
      await expect(page.locator('article.event')).toHaveCount(1)
      await expect(page.locator('article.event pre')).toHaveText('Entry 81')
      await button('Previous page').click()
      await expect(page.locator('article.event pre').first()).toHaveText('Entry 1')
      await button('Versions · 82').click()
      await expect(id('snapshot')).toHaveCount(80)
      await expect(button('Previous page')).toBeDisabled()
    })
    const openJson = async expected => {
      if (!await id('packet-save-json').isVisible()) await click('packet-transfer')
      const before = sent('save_packet').length
      await click('packet-save-json')
      const content = id('packet-json-content')
      await expect(content).toBeVisible()
      await expect(content.locator('*')).toHaveCount(0)
      assert.equal(await content.textContent(), expected)
      assert.equal(sent('save_packet').length, before)
    }
    await group('bilingual-json-review-cancel-and-goal-source-disclosure', async () => {
      await click('nav-recovery')
      for (const language of ['en', 'zh']) {
        const english = language === 'en'
        await checkGenerated(language, project, null)
        await expect(id('packet-preview')).not.toContainText('JSON-only record')
        await click('edit-notes')
        await expect(modal).toContainText(english
          ? 'the first request you allowed it to read' : '你允许读取的首条历史需求')
        await expect(modal).toContainText(english
          ? 'Past requests do not authorize this handoff.' : '历史记录不会授权本次交接。')
        await esc()
        await openJson(packetJson(language, project.id, null))
        await expect(id('packet-source')).toContainText(english ? 'Source project' : '来源工程')
        await expect(id('packet-source-path')).toHaveText(project.root)
        await expect(modal).toContainText(english
          ? 'tasks, commands, events and sources missing from the summary'
          : '摘要中未显示的任务、命令、事件和来源')
        const content = id('packet-json-content')
        await content.focus()
        await expect(content).toBeFocused()
        assert.equal(await content.evaluate(node => {
          node.scrollTop = node.scrollHeight
          return node.scrollTop > 0 && node.scrollHeight > node.clientHeight
        }), true)
        if (english) await click('packet-json-cancel')
        else await esc()
        await expect(modal).toHaveCount(0)
        await expect(id('packet-save-json')).toBeFocused()
        await changeLanguage(english ? 'zh' : 'en')
      }
      assert.equal(sent('save_packet').length, 0)
    })
    await group('edited-summary-allows-one-click-text-only', async () => {
      await checkGenerated('en', project, null)
      await button('Edit copy').click()
      const text = 'Only the edited summary\n  仅保留这段摘要'
      await editor('en').fill(text)
      await expect(id('packet-save-json')).toBeDisabled()
      await click('packet-save-md')
      await expect(page.locator('.toast')).toContainText('Saved to the selected location.')
      await expect(modal).toHaveCount(0)
      assert.deepEqual(sent('save_packet'), [{ op: 'save_packet', text, format: 'md' }])
      await button('Discard edits').click()
      await checkGenerated('en', project, null)
    })
    await group('json-save-uses-reviewed-bytes-after-denial-and-cancel', async () => {
      const reviewed = packetJson('en', project.id, null)
      await openJson(reviewed)
      // A new packet would now contain different data. The dialog must not
      // fetch a replacement, pretty-print it or drop the trailing newline.
      packetGeneration++
      await refresh()
      saveResult = 'denied'
      await click('packet-json-confirm')
      await expect(modal).toContainText('The synthetic location refused this file.')
      assert.equal(await id('packet-json-content').textContent(), reviewed)
      saveResult = 'cancelled'
      await click('packet-json-confirm')
      await expect(modal).toHaveCount(0)
      const sentJson = { op: 'save_packet', text: reviewed, format: 'json' }
      assert.deepEqual(sent('save_packet').slice(1), [sentJson, sentJson])
      saveResult = 'saved'
      await button('Refresh').click()
      const next = packetJson('en', project.id, null)
      assert.notEqual(next, reviewed)
      await openJson(next)
      await click('packet-json-confirm')
      await expect(modal).toHaveCount(0)
      assert.deepEqual(sent('save_packet').slice(3), [{ ...sentJson, text: next }])
    })
    await group('json-preview-grant-expires-on-recipient-or-project-change', async () => {
      const before = sent('save_packet').length
      state.profiles.push(work)
      await refresh()
      await click('nav-overview')
      await click('quick-handoff')
      await id('handoff-target').selectOption(recipientKey(work))
      await checkGenerated('en', project, 'codex')
      await openJson(packetJson('en', project.id, 'codex'))
      state.profiles = state.profiles.filter(item => item !== work)
      await refresh()
      await expect(id('handoff-unavailable')).toBeVisible()
      await expect(modal).toHaveCount(0)
      await id('handoff-target').selectOption(recipientKey(state.profiles[3]))
      await checkGenerated('en')
      await openJson(packetJson('en', project.id, 'antigravity'))
      await replaceMissingProject(second)
      assert.equal(sent('save_packet').length, before)
      const text = packetJson('en', second.id, 'antigravity')
      await openJson(text)
      await click('packet-json-confirm')
      await expect(modal).toHaveCount(0)
      assert.deepEqual(sent('save_packet').slice(before), [{ op: 'save_packet', format: 'json', text }])
    })
    const archiveStart = calls.length
    const savedRequest = (language = 'en') => ({ project: second.id, target: null, language, saved: true })
    async function checkArchive(language = 'en') {
      await expect(id('packet-saved-only')).toContainText(language === 'zh'
        ? '仅含已保存的记录，当前文件与协作进度未核对'
        : 'Saved records only. Current files and team progress are unverified.')
      await checkGenerated(language, second, null)
      await expect(id('packet-preview')).toContainText('Archive only')
      for (const name of ['handoff-start', 'handoff-target', 'handoff-codex-review', 'edit-notes',
        'packet-import', 'link-session', 'resume-session']) await expect(id(name)).toHaveCount(0)
      assert.deepEqual(packetCalls.at(-1), savedRequest(language))
    }
    await group('missing-folder-revokes-draft-and-handoff-allows-explicit-local-export', async () => {
      const start = packetCalls.length
      const saves = sent('save_packet').length
      await button('Edit copy').click()
      await editor('en').fill('Never include my prior live draft')
      await click('handoff-start')
      await expect(id('confirm-action')).toBeVisible()
      Object.assign(second, { error: 'Original folder is unavailable.', session_linked: true, session_native: true })
      await refresh()
      await checkArchive()
      await expect(modal).toHaveCount(0)
      await expect(editor('en')).toHaveCount(0)
      await expect(id('packet-preview')).not.toContainText('Never include')
      await expect(id('packet-held')).toBeVisible()
      await expect(id('held-draft-text')).not.toBeVisible()
      await click('held-draft-open')
      await expect(id('held-draft-text')).toHaveValue('Never include my prior live draft')
      await expect(id('held-draft-text')).not.toBeEditable()
      assert.deepEqual(packetCalls.slice(start), [savedRequest()])
      const saved = savedSummary('en', second.id)
      await click('packet-copy')
      await click('packet-save-md')
      await openJson(saved.json)
      await click('packet-json-cancel')
      await expect(modal).toHaveCount(0)
      assert.equal(sent('save_packet').length, saves + 1)
      await openJson(saved.json)
      await click('packet-json-confirm')
      await expect(modal).toHaveCount(0)
      assert.deepEqual(sent('copy').at(-1), { op: 'copy', text: saved.markdown })
      assert.deepEqual(sent('save_packet').slice(saves), [
        { op: 'save_packet', format: 'md', text: saved.markdown },
        { op: 'save_packet', format: 'json', text: saved.json },
      ])
      await changeLanguage('zh')
      await checkArchive('zh')
      await expect(id('held-draft-text')).toHaveValue('Never include my prior live draft')
      await button('恢复工作').click()
      await expect(button('查看已保存的文件版本')).toBeVisible()
      await expect(id('packet-held')).toHaveCount(0)
      await checkArchive('zh')
      await changeLanguage('en')
      await checkArchive()
    })
    await group('undetected-replacement-falls-back-once-without-a-recipient', async () => {
      const saves = sent('save_packet').length
      await button('Hand off').click()
      await checkArchive()
      await openJson(savedSummary('en', second.id).json)
      const start = packetCalls.length
      // A paused project can lack a watcher error even after its folder changed.
      archive.liveFailure = true
      Object.assign(second, { active: false, error: null })
      await refresh()
      await expect(modal).toHaveCount(0)
      await checkArchive()
      assert.deepEqual(packetCalls.slice(start), [
        { project: second.id, target: 'antigravity', language: 'en' }, savedRequest(),
      ])
      assert.equal(sent('save_packet').length, saves)
      await button('Edit copy').click()
      await editor('en').fill('Local edits only')
      await expect(id('packet-save-json')).toBeDisabled()
      await button('Recover work').click()
      await checkArchive()
      await expect(id('packet-preview')).not.toContainText('Local edits only')
      assert.deepEqual(packetCalls.slice(-2), [
        { project: second.id, target: null, language: 'en' }, savedRequest(),
      ])
    })
    await group('invalid-or-unreadable-archive-never-exposes-previous-content', async () => {
      for (const issue of ['unmarked', 'unreadable', 'wrong-scope', 'recipient', 'nonempty-runs',
        'unrelated-json', 'malformed-json', 'archive-as-live']) {
        const start = packetCalls.length
        archive.issue = issue
        archive.liveFailure = issue !== 'archive-as-live'
        await button('Refresh').click()
        await expect.poll(() => packetCalls.length).toBe(start + (archive.liveFailure ? 2 : 1))
        await expect(page.getByRole('alert')).toContainText('Could not read the saved summary for this project.')
        await expect(page.locator('.recovery')).not.toContainText('DO_NOT_SHOW_RAW_ARCHIVE_ERROR')
        for (const name of ['packet-preview', 'packet-saved-only', 'packet-save-json', 'packet-import',
          'handoff-start', 'resume-session', 'edit-notes']) await expect(id(name)).toHaveCount(0)
        for (const name of ['packet-copy', 'packet-save-md']) await expect(id(name)).toBeDisabled()
      }
      archive.issue = null
      archive.liveFailure = true
      await button('Refresh').click()
      await checkArchive()
    })
    await group('late-saved-reply-after-project-change-cannot-replace-live-summary', async () => {
      await click('nav-overview')
      await click('quick-handoff')
      await checkArchive()
      const previous = await page.evaluate(() => window.receivedArchives)
      const hold = archive.hold = {}
      archive.liveFailure = false
      Object.assign(second, { active: true, error: 'Original folder replaced.' })
      await refresh()
      await expect.poll(() => typeof hold.release).toBe('function')
      await expect(id('packet-copy')).toBeDisabled()
      await expect(id('handoff-start')).toHaveCount(0)
      await replaceMissingProject(project)
      hold.release()
      await expect.poll(() => page.evaluate(() => window.receivedArchives)).toBe(previous + 1)
      await checkGenerated('en')
      await expect(id('packet-saved-only')).toHaveCount(0)
      await expect(id('packet-preview')).not.toContainText('Archive only')
      await expect(id('handoff-start')).toBeEnabled()
      await expect(modal).toHaveCount(0)
      assert.deepEqual(calls.slice(archiveStart).map(call => call.op),
        ['copy', 'save_packet', 'save_packet', 'settings', 'settings'])
    })
    await group('same-name-projects-identified-before-handoff-or-json-save', async () => {
      const other = independentProject({ ...project, id: 'other', root: 'X:\\另一处 工作区\\Sample' })
      const before = calls.length
      state.projects.push(other)
      await refresh()
      for (const owner of [other, project]) {
        await selectProject(owner)
        await click('quick-handoff')
        await checkGenerated('en', owner)
        await click('handoff-start')
        await expect(id('packet-source-path')).toBeVisible()
        await expect(id('packet-source-path')).toHaveText(owner.root)
        await expect(id('handoff-final-text')).not.toContainText(owner.root)
        await esc()
        await openJson(packetJson('en', owner.id, 'antigravity'))
        await expect(id('packet-source-path')).toHaveText(owner.root)
        await click('packet-json-cancel')
      }
      assert.deepEqual(calls.slice(before), [])
    })
    await group('folder-recovery-never-reuses-draft-recipient-or-consent-automatically', async () => {
      state.profiles.push(work)
      await refresh()
      await id('handoff-target').selectOption(recipientKey(work))
      await checkGenerated('en', project, 'codex')
      const before = calls.length
      const draft = 'Review this separately\n<strong>Draft only</strong>'
      await button('Edit copy').click()
      await editor('en').fill(draft)
      await click('handoff-start')
      await expect(id('handoff-confirm-target')).toContainText(work.label)
      const received = await page.evaluate(() => window.receivedArchives)
      const hold = archive.hold = {}
      project.error = 'Synthetic original folder moved.'
      await refresh()
      await expect.poll(() => typeof hold.release).toBe('function')
      await expect(modal).toHaveCount(0)
      await expect(id('packet-copy')).toBeDisabled()
      await expect(id('handoff-start')).toHaveCount(0)
      await expect(id('held-draft-open')).toContainText(work.label)
      project.error = null
      await refresh()
      await checkGenerated('en', project, 'codex')
      hold.release()
      await expect.poll(() => page.evaluate(() => window.receivedArchives)).toBe(received + 1)
      await checkGenerated('en', project, 'codex')
      await expect(id('packet-saved-only')).toHaveCount(0)
      await expect(id('handoff-target')).toHaveValue(recipientKey(work))
      await expect(id('handoff-target')).toBeDisabled()
      await expect(id('handoff-start')).toHaveCount(0)
      await expect(modal).toHaveCount(0)
      await click('held-draft-open')
      await expect(id('held-draft-text')).toHaveValue(draft)
      await expect(id('held-draft-text')).not.toBeEditable()
      assert.deepEqual(calls.slice(before), [])
      await click('held-draft-copy')
      await click('held-draft-discard')
      await expect(id('packet-held')).toHaveCount(0)
      await expect(id('handoff-target')).toBeEnabled()
      await click('handoff-start')
      await expect(id('handoff-final-text')).toContainText(packetText('en', project.id, 'codex'))
      await expect(id('handoff-final-text')).not.toContainText('Draft only')
      await esc()
      assert.deepEqual(calls.slice(before), [{ op: 'copy', text: draft }])
    })
    await group('saved-draft-never-crosses-source-profile-or-project', async () => {
      const before = calls.length
      project.error = 'Synthetic source offline.'
      await refresh()
      await expect(id('packet-saved-only')).toBeVisible()
      await button('Edit copy').click()
      await editor('en').fill('Archive-only private draft')
      project.error = null
      await refresh()
      await checkGenerated('en', project, 'codex')
      await expect(id('packet-held')).toBeVisible()
      await expect(id('handoff-start')).toHaveCount(0)
      await expect(id('packet-preview')).not.toContainText('Archive-only')
      const alternate = { ...project, profile: work.profile, profile_label: work.label }
      // The late-reply case deliberately left the second folder unavailable.
      const sibling = { ...second, error: null }
      state.projects = [alternate, sibling]
      await refresh()
      await checkGenerated('en', alternate)
      await expect(id('packet-held')).toHaveCount(0)
      await expect(id('held-draft-text')).toHaveCount(0)
      await button('Edit copy').click()
      await editor('en').fill('Second profile only')
      alternate.error = 'Synthetic source offline.'
      await refresh()
      await expect(id('packet-held')).toBeVisible()
      await selectProject(sibling)
      await click('quick-handoff')
      await checkGenerated('en', sibling)
      await expect(id('packet-held')).toHaveCount(0)
      await expect(id('packet-preview')).not.toContainText('Second profile only')
      assert.deepEqual(calls.slice(before), [])
      // Keep the same-ID draft test above. For recovery use two real registration
      // identities protecting the same path, with independent synthetic histories.
      const named = { ...alternate, id: workProjectId, latest: workSnapshot, snapshots: 1, events: 0,
        last_saved: workSnapshot.at, last_checked: workSnapshot.at }
      assert.equal(named.root, project.root)
      assert.equal(named.name, project.name)
      assert.notEqual(named.profile, project.profile)
      assert.notEqual(named.id, project.id)
      assert.notEqual(named.latest.id, snapshot.id)
      state.projects = [project, named, sibling]
      await refresh()
      const historyStart = historyCalls.length
      await selectProject(named)
      await click('nav-timeline')
      await expect(id('snapshot')).toHaveCount(1)
      await expect(id('snapshot')).toContainText('Pre-restore backup')
      const reads = historyCalls.slice(historyStart)
      assert(reads.length > 0 && reads.every(read => read.project === named.id && read.saved === true))
      await click('rescue-copy')
      await checkVersionSource(named, workSnapshot, 'Pre-restore backup')
      assert.deepEqual(sent('rescue_preview').at(-1),
        { op: 'rescue_preview', project: named.id, snapshot: workSnapshot.id })
      assert.deepEqual(sent('restore').map(({ project, snapshot }) => [project, snapshot]),
        [[project.id, snapshot.id]])
      await expect(id('rescue-paths')).toContainText('work-only.md')
      await expect(id('rescue-paths')).not.toContainText('example-1.py')
      await expect(id('version-source')).not.toContainText('Default environment')
      await expect(id('rescue-destination')).toHaveValue('X:\\Recovered\\Sample')
      await click('rescue-cancel')
      await expect(modal).toHaveCount(0)
      assert.equal(sent('rescue_save').length, 0)
      await selectProject(sibling)
      await click('quick-handoff')
      await checkGenerated('en', sibling)
    })
    await group('keyboard-recipient-retains-focus-without-taking-it-back', async () => {
      const before = calls.length
      const picker = id('handoff-target')
      await expect(picker).toHaveValue(recipientKey(state.profiles[3]))
      await picker.focus()
      // Use a real native key and hold the reply. A disappearing picker
      // loses focus and makes the next keystroke act on a different control.
      const first = holdLive = {}
      await page.keyboard.press('Home')
      await expect.poll(() => typeof first.release).toBe('function')
      await expect(picker).toHaveValue(recipientKey(state.profiles[0]))
      await expect(picker).toBeFocused()
      await expect(id('packet-preview')).toHaveCount(0)
      await expect(id('packet-copy')).toBeDisabled()
      await expect(id('handoff-start')).toHaveCount(0)
      first.release()
      await checkGenerated('en', second, 'codex')
      await expect(picker).toBeFocused()
      await expect(id('handoff-start')).toBeEnabled()
      // The next option is available for local export only. Tabbing away
      // while it loads must not move focus back when the reply arrives.
      const next = holdLive = {}
      await page.keyboard.press('ArrowDown')
      await expect.poll(() => typeof next.release).toBe('function')
      await expect(picker).toHaveValue(recipientKey(state.profiles[1]))
      await expect(picker).toBeFocused()
      await page.keyboard.press('Shift+Tab')
      await expect(button('Hand off')).toBeFocused()
      next.release()
      await checkGenerated('en', second, 'claude')
      await expect(button('Hand off')).toBeFocused()
      await expect(id('handoff-start')).toHaveCount(0)
      assert.deepEqual(calls.slice(before), [])
    })
    await context.close()
    assert.equal(problems + report.unexpectedRequests, 0)
    report.status = 'PASS'
  } finally {
    await browser.close()
  }
}

run().catch(error => {
  report.failedAt = stage
  report.status = 'FAIL'
  report.failureLine = Number(/\bui_recovery\.cjs:(\d+):/.exec(error.stack || '')?.[1] || 0)
  process.exitCode = 1
}).finally(() => process.stdout.write(JSON.stringify(report) + '\n'))
