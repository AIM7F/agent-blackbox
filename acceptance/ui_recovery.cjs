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
const calls = []
const sent = op => calls.filter(call => call.op === op)
let stale = false, problems = 0, stage = 'local renderer files'
let serviceDown = false, rescans = 0
const versions = [snapshot], events = []

function synthetic(op, params) {
  if (op === 'state') {
    if (serviceDown) throw new Error('Synthetic storage is not ready.')
    if (params.rescan === true) rescans++
    return state
  }
  if (op === 'runs') return { items: [], total: 0, busy_id: null, busy_offset: null }
  if (op === 'history' || op === 'events') {
    const items = op === 'history' ? versions : events
    return items.slice(params.offset, params.offset + params.limit)
  }
  if (op === 'files') return changes.map(item => item.path)
  if (op === 'diff') return changes
  if (op === 'preview') return {
    before: 'CURRENT', after: 'TARGET', before_hash: stale ? 'newer' : 'original', after_hash: 'saved',
    truncated: params.path === 'example-83.py',
  }
  if (op === 'packet') return {
    markdown: '# Example\n\n' + packetText(params.language, params.project, params.target), json: '{}', packet: {},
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
    case 'choose_packet':
      return { markdown: '# Incoming\n\n<strong>Example</strong>', json: '{}', packet: {} }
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
    await page.addInitScript(() => { window.blackbox = { invoke: window.fixture } })
    const id = name => page.getByTestId(name)
    const click = name => id(name).click()
    const button = name => page.getByRole('button', { name, exact: true })
    const modal = page.locator('dialog[open]')
    const esc = async () => { await page.keyboard.press('Escape'); await expect(modal).toHaveCount(0) }
    const refresh = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
    const checkSummary = async expected => {
      await modal.locator('details > summary').click()
      await expect(id('handoff-final-text')).toBeVisible()
      assert.equal(await id('handoff-final-text').textContent(), expected)
      await expect(id('handoff-final-text').locator('*')).toHaveCount(0)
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
      await expect(modal).not.toContainText('Codex CLI')
      await esc()
      assert.equal(sent('handoff').length, 0)
      await id('handoff-codex-review').check()
      await button('Edit copy').click()
      const draft = 'Only this edited copy\n\n  <strong>Keep spaces</strong> & 结束'
      await page.getByLabel('Edit summary copy').fill(draft)
      await expect(page.getByLabel('Edit summary copy')).toHaveValue(draft)
      await expect(id('handoff-target')).toBeDisabled()
      await expect(id('edit-notes')).toBeDisabled()
      await click('handoff-start')
      await expect(modal).toContainText('Antigravity CLI')
      await expect(modal).toContainText('Codex CLI')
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
      await expect(id('packet-import-preview')).toContainText('<strong>Example</strong>')
      await expect(id('packet-import-preview').locator('strong')).toHaveCount(0)
      await esc()
      assert.equal(sent('import_packet').length, 0)
    })
    await group('browse-paged-files-and-preview-tabs', async () => {
      await page.setViewportSize({ width: 620, height: 404 })
      await click('nav-timeline')
      await button('Browse all files').click()
      await expect(modal.locator('.change-item')).toHaveCount(80)
      await button('Next files').click()
      await expect(modal.locator('.change-item')).toHaveCount(3)
      await button('Previous files').click()
      await modal.getByRole('searchbox').fill('example-83.py')
      await expect(modal.locator('.change-item')).toHaveCount(1)
      await expect(modal).toContainText('Preview shortened.')
      await button('Current').click()
      await expect(modal.locator('.source-preview')).toHaveText('CURRENT')
      await button('Target').click()
      await expect(modal.locator('.source-preview')).toHaveText('TARGET')
      await button('Diff').click()
      await expect(modal.locator('.line-diff')).toContainText('TARGET')
      await esc()
    })
    await group('stale-compare-refresh-and-hidden-selection', async () => {
      stale = true
      await click('compare-restore')
      await expect(modal).toContainText('Files changed. Compare again before proceeding.')
      await expect(id('review-file-write')).toBeDisabled()
      assert.equal(sent('restore').length, 0)
      stale = false
      await button('Compare again').click()
      await expect(modal.locator('.line-diff')).toContainText('TARGET')
      await modal.getByRole('searchbox').fill('example-83.py')
      await expect(modal.locator('.filter-notice')).toContainText('82 selected files are hidden')
      await click('select-matches')
      await click('review-file-write')
      await expect(modal.getByRole('heading')).toBeFocused()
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
    const second = { ...project, id: 'second', name: 'Second', root: 'X:\\Example\\Second' }
    const work = { id: 'codex', profile: 'X:\\Example\\Work', label: 'Work' }
    const selectProject = owner => page.getByRole('combobox', { name: 'Switch project' }).selectOption(owner.id)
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
      await expect(modal).toContainText('Codex CLI')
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
      for (let n = 1; n <= 81; n++) {
        versions.push({ ...snapshot, id: 'v' + n, changes: n })
        events.push({ id: 'e' + n, kind: 'note', text: 'Entry ' + n, at: snapshot.at })
      }
      project.snapshots = versions.length
      project.events = events.length
      await refresh()
      await click('nav-timeline')
      await expect(id('snapshot')).toHaveCount(80)
      await button('Next page').click()
      await expect(id('snapshot')).toHaveCount(2)
      await expect(id('snapshot').last()).toContainText('81 changes')
      await expect(button('Next page')).toBeDisabled()
      await button('Previous page').click()
      await expect(id('snapshot')).toHaveCount(80)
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
