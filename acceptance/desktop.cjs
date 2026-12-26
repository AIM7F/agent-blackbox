'use strict'

// Independent Electron acceptance with a real controller, SQLite and project files.
// Only native chooser responses and the clipboard sink are substituted. No agent
// launches or logins. Keep diagnostics outside the repository unless requested.
// Never send Playwright's verbose driver or launch logs to the CI console.
delete process.env.DEBUG
delete process.env.PWDEBUG
const { _electron: electron } = require('playwright')
const { expect } = require('@playwright/test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { performance } = require('node:perf_hooks')

const root = path.resolve(__dirname, '..')
const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'blackbox-desktop-'))
const project = path.join(scratch, 'Morning Journal')
const another = path.join(scratch, 'Night Journal')
const data = path.join(scratch, 'app')
const source = path.join(project, 'title.py')
const subtitle = path.join(project, 'subtitle.py')
const initial = 'title = "Morning Journal"\n'
const corrupted = 'title = "Discard this revision"\n'
const goal = 'Create a journal that works offline'
const markdown = path.join(scratch, 'brief.md')
const portable = path.join(scratch, 'transfer.json')
const profile = path.join(scratch, 'separate-environment')
const home = path.join(scratch, 'test-home')
const report = { started: new Date().toISOString(), checks: [], verified: false, startup: 'not modified',
  substitutions: ['native chooser selections', 'clipboard sink'], liveProvider: false }
let app, page, stage
const errors = []
const begin = performance.now()
const id = name => page.getByTestId(name)
const invoke = (method, params = {}) => page.evaluate(
  ([name, values]) => window.blackbox.invoke(name, values), [method, params])
const state = () => invoke('state')
const read = file => fs.readFileSync(file, 'utf8')
const write = (file, content) => fs.writeFileSync(file, content, 'utf8')
const screenshot = async name => page.screenshot({ path: path.join(scratch, name + '.png') })
const check = name => {
  report.checks.push(name)
  console.log('ok', name)
}
const choose = async location => app.evaluate(({ dialog }, file) => {
  dialog.showOpenDialog = async () => ({ canceled: !file, filePaths: file ? [file] : [] })
  dialog.showSaveDialog = async () => ({ canceled: !file, filePath: file || undefined })
}, location)
const probe = (fn, timeout = 12000) => expect.poll(fn, { timeout, intervals: [100, 200, 350] })
const isEnabled = async key => expect(id(key)).toBeEnabled({ timeout: 9500 })
const click = async key => { stage = key; await id(key).click() }
const close = async () => { if (app) { await app.close(); app = null } }
const stopDialog = async () => {
  await page.keyboard.press('Escape')
  await expect(page.locator('dialog[open]')).toHaveCount(0)
}

function testEnvironment(packaged) {
  // Keep the selected temporary drive. The OS and CPython are the only
  // discovery locations. Never inherit provider, proxy or npm settings.
  const windows = process.platform === 'win32'
  const bins = []
  if (!packaged) {
    const python = process.env.PATH.split(path.delimiter)
      .map(dir => dir.replace(/^"|"$/g, ''))
      .find(dir => path.isAbsolute(dir) && (!windows || /^[a-z]:[\\/]/i.test(dir)) &&
        fs.existsSync(path.join(dir, windows ? 'python.exe' : 'python')))
    assert(python, 'A local Python installation is required.')
    bins.push(python)
  }
  const env = {
    TEMP: process.env.TEMP || os.tmpdir(), TMP: process.env.TMP || os.tmpdir(), TMPDIR: os.tmpdir(),
    HOME: home, USERPROFILE: home, USERNAME: 'Fixture',
    APPDATA: path.join(home, 'Roaming'), LOCALAPPDATA: path.join(home, 'Local'),
    PROGRAMFILES: path.join(home, 'Programs'), BLACKBOX_TEST_HOME: data,
    CODEX_HOME: path.join(home, '.codex'), CLAUDE_CONFIG_DIR: path.join(home, '.claude'),
    GEMINI_CLI_HOME: home,
  }
  if (windows) {
    const system = process.env.SystemRoot
    bins.push(path.join(system, 'System32'))
    Object.assign(env, {
      SYSTEMROOT: system, WINDIR: system, SYSTEMDRIVE: path.parse(system).root.slice(0, 2),
      COMSPEC: path.join(system, 'System32', 'cmd.exe'), PATHEXT: '.EXE;.COM;.BAT;.CMD',
    })
  }
  env.PATH = bins.join(path.delimiter)
  return env
}

async function launch() {
  const packaged = process.argv.indexOf('--executable')
  const packagedPath = packaged > 0 ? path.resolve(process.argv[packaged + 1]) : null
  report.build = packagedPath ? 'packaged' : 'development'
  const env = testEnvironment(Boolean(packagedPath))
  app = await electron.launch({ args: [...(packagedPath ? [] : [root]), '--user-data-dir=' + data],
    ...(packagedPath ? { executablePath: packagedPath } : {}), env, cwd: root, timeout: 25000 })
  const actual = await app.evaluate(({ app }) => app.getPath('userData'))
  assert.equal(path.resolve(actual).toLowerCase(), data.toLowerCase(), 'This must be a clean test-only library')
  await app.evaluate(({ clipboard, dialog }) => {
    clipboard.writeText = text => { globalThis.blackboxCopiedText = text }
    dialog.showOpenDialog = async () => ({ canceled: true, filePaths: [] })
    dialog.showSaveDialog = async () => ({ canceled: true })
  })
  page = await app.firstWindow({ timeout: 18000 })
  page.setDefaultTimeout(9000)
  page.on('pageerror', err => errors.push(err.name))
  await id('nav-settings').waitFor({ timeout: 16500 })
  assert.equal(await page.evaluate(() => typeof window.require), 'undefined')
  const snapshot = await state()
  assert.equal(snapshot.data_dir.toLowerCase(), path.join(data, 'Library').toLowerCase())
  assert(snapshot.blocked_agents.includes('claude'))
  assert.equal(snapshot.autostart, false)
}

async function exercise() {
  for (const folder of [project, another, profile, home, data]) fs.mkdirSync(folder)
  // Deliberately invalid policy in an empty test library. Settings must
  // explain that connectivity is checked. No worker or probe is launched.
  fs.mkdirSync(path.join(data, 'Library'))
  write(path.join(data, 'Library', 'antigravity-routing.json'), '{}')
  write(source, initial)
  write(subtitle, 'subtitle = "Notes"\n')
  write(path.join(project, '.env'), 'DEMO_MARKER=exclude_me_here\n')
  write(path.join(another, 'README.md'), '# Night Journal\n')
  await launch()
  const pristine = await state()
  assert.equal(pristine.projects.length, 0)
  await screenshot('welcome-zh')
  check('clean-offline-library-and-sandbox')
  await choose(project)
  await click('choose-project')
  await click('protect-start')
  await id('manual-save').waitFor()
  const p = (await state()).projects[0]
  assert(p.active && p.snapshots >= 1 && p.last_saved && !p.session_linked && !p.error)
  assert.equal(p.root, project)
  report.firstSaveMs = Math.round(performance.now() - begin)
  assert(report.firstSaveMs < 300000)
  report.primaryActions = 3
  const key = { project: p.id }
  const versions = () => invoke('history', key)
  const history = await versions()
  const files = await invoke('files', { ...key, snapshot: history[0].id })
  assert.deepEqual(files.slice().sort(), ['subtitle.py', 'title.py'])
  check('choose-folder-start-first-save-exclusions')
  await screenshot('overview-zh')

  await click('protection-toggle')
  await probe(async () => (await state()).projects[0].active).toBe(false)
  write(source, corrupted)
  await click('protection-toggle')
  await probe(async () => (await state()).projects[0].active).toBe(true)
  await probe(async () => (await versions()).length).toBeGreaterThan(history.length)
  const n = (await versions()).length
  write(subtitle, 'subtitle = "Keep this latest edit"\n')
  await probe(async () => (await versions()).length, 22000).toBeGreaterThan(n)
  await click('manual-save')
  await isEnabled('manual-save')
  check('pause-resume-watch-manual-save')

  await click('nav-timeline')
  await id('snapshot').first().waitFor()
  await id('snapshot').last().click()
  await click('compare-restore')
  const keep = page.getByRole('checkbox', { name: 'subtitle.py', exact: true })
  const restore = page.getByRole('checkbox', { name: 'title.py', exact: true })
  await keep.uncheck()
  await restore.check()
  await page.locator('.change-item button[title="title.py"]').click()
  await expect(page.locator('dialog')).toContainText('Discard this revision')
  await screenshot('compare-zh')
  await click('review-file-write')
  assert.equal(read(source), corrupted)
  await stopDialog()
  assert.equal(read(source), corrupted)
  await click('compare-restore')
  await keep.uncheck()
  await restore.check()
  await click('review-file-write')
  await click('confirm-file-write')
  await probe(() => read(source)).toBe(initial)
  assert(read(subtitle).includes('Keep this latest edit'))
  assert((await versions()).some(s => String(s.reason).includes('backup') || String(s.reason).includes('before')))
  check('diff-cancel-confirm-selective-restore-backup')
  const safeFolder = path.join(scratch, 'Recovered versions')
  fs.mkdirSync(safeFolder)
  await choose(safeFolder)
  await id('snapshot').last().click()
  await click('rescue-copy')
  await expect(id('rescue-paths')).toContainText('title.py')
  assert.deepEqual(fs.readdirSync(safeFolder), [])
  await click('rescue-cancel')
  await expect(page.locator('dialog[open]')).toHaveCount(0)
  assert.deepEqual(fs.readdirSync(safeFolder), [])
  await click('rescue-copy')
  await click('rescue-confirm')
  await id('rescue-result').waitFor()
  await click('rescue-close')
  const folders = fs.readdirSync(safeFolder)
  assert.equal(folders.length, 1)
  const savedCopy = path.join(safeFolder, folders[0])
  assert.deepEqual(fs.readdirSync(savedCopy).sort(), ['subtitle.py', 'title.py'])
  assert.equal(read(path.join(savedCopy, 'title.py')), initial)
  assert.equal(read(path.join(savedCopy, 'subtitle.py')), 'subtitle = "Notes"\n')
  assert(read(subtitle).includes('Keep this latest edit'))
  await assert.rejects(invoke('rescue_save', { ...key, snapshot: history[0].id, proof: 'missing', confirmed: true }))
  assert.equal(fs.readdirSync(safeFolder).length, 1)
  check('new-copy-preview-cancel-confirm-and-replay-refusal')
  await click('timeline-events')
  await click('event-add')
  await id('event-text').fill('Keep the journal local by default.')
  await click('event-save')
  await probe(async () => (await invoke('events', key)).some(e => e.text.includes('journal local'))).toBe(true)
  check('add-time-stamped-event')

  await click('nav-overview')
  await click('quick-recover')
  await click('edit-notes')
  await page.locator('dialog textarea').first().fill(goal)
  await page.locator('dialog textarea').last().fill('Verify that it starts without the network.')
  await click('save-notes')
  await expect(id('packet-preview')).toContainText(goal)
  await click('packet-copy')
  await probe(() => app.evaluate(() => (globalThis.blackboxCopiedText || '').includes('journal that works'))).toBe(true)
  await choose(markdown)
  await click('packet-save-md')
  await probe(() => fs.existsSync(markdown)).toBe(true)
  assert(read(markdown).includes(goal))
  await click('packet-transfer')
  await choose(portable)
  await click('packet-save-json')
  await expect(id('packet-json-content')).toContainText(goal)
  await click('packet-json-cancel')
  assert(!fs.existsSync(portable))
  await click('packet-save-json')
  await id('packet-json-content').waitFor()
  const approvedJson = await id('packet-json-content').textContent()
  assert(JSON.parse(approvedJson))
  assert(!fs.existsSync(portable))
  await click('packet-json-confirm')
  await probe(() => fs.existsSync(portable)).toBe(true)
  const exportText = read(portable)
  assert.equal(exportText, approvedJson)
  assert(!exportText.includes('exclude_me_here'))
  await choose(markdown)
  await assert.rejects(invoke('save_packet', { text: 'Do not overwrite.', format: 'md' }))
  assert(read(markdown).includes(goal))
  check('recovery-preview-copy-export-no-overwrite')
  const unsafeExport = path.join(project, 'wrong-project.md')
  await choose(unsafeExport)
  await assert.rejects(invoke('save_packet', { text: 'No crossover', format: 'md' }))
  assert(!fs.existsSync(unsafeExport))
  const outside = path.join(scratch, 'unapproved.md')
  await assert.rejects(invoke('write_export', { file: outside, text: 'Unconfirmed', format: 'md', confirmed: true }))
  assert(!fs.existsSync(outside))
  await choose(path.join(data, 'application-private.md'))
  await assert.rejects(invoke('save_packet', { text: 'Internal', format: 'md' }))
  assert(!fs.existsSync(path.join(data, 'application-private.md')))
  check('handoff-exact-preview-cancel-and-folder-isolation')
  await click('nav-overview')
  await click('quick-handoff')
  await id('packet-preview').waitFor()
  await id('handoff-target').waitFor()
  await screenshot('handoff-zh')
  if (pristine.agents.some(agent => agent.id === 'codex' && agent.available)) {
    await id('handoff-target').selectOption(JSON.stringify(['codex', null]))
    await isEnabled('handoff-start')
    await click('handoff-start')
    await id('confirm-action').waitFor()
    await stopDialog()
  } else if (!pristine.agents.some(agent => agent.available)) {
    await expect(id('handoff-start')).toHaveCount(0)
    await isEnabled('packet-copy')
  }
  assert.deepEqual(await invoke('runs', key), [])
  check('target-preview-without-agent-launch')

  await click('locale-toggle')
  await probe(() => page.locator('html').getAttribute('lang')).toBe('en')
  await click('nav-settings')
  await expect(id('launch-claude')).toHaveAttribute('aria-checked', 'false')
  await expect(id('launch-antigravity')).toHaveAttribute('aria-checked', 'false')
  await expect(id('agy-guard')).toContainText('proxy check')
  check('agent-launch-guard-disclosure')
  await click('tray-toggle')
  await probe(async () => (await state()).tray).toBe(false)
  await click('tray-toggle')
  await probe(async () => (await state()).tray).toBe(true)
  await page.getByText('Multiple accounts & environments', { exact: true }).click()
  await page.getByRole('button', { name: 'Add environment', exact: true }).click()
  await page.locator('dialog input').fill('Test workspace')
  await choose(profile)
  await page.getByRole('button', { name: 'Choose configuration folder' }).click()
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await probe(async () => (await state()).profiles.some(p => p.profile === profile)).toBe(true)
  await page.getByRole('button', { name: /Remove environment Test workspace/ }).click()
  await click('confirm-action')
  await probe(async () => (await state()).profiles.some(p => p.profile === profile)).toBe(false)
  assert.deepEqual(fs.readdirSync(profile), [])
  check('switch-language-tray-and-separate-empty-profile')

  await choose(another)
  await click('add-project')
  await click('protect-start')
  await id('manual-save').waitFor()
  const second = (await state()).projects.find(v => v.root === another)
  assert(second && second.id !== p.id && !second.goal)
  await click('quick-recover')
  await id('packet-preview').waitFor()
  await expect(id('packet-preview')).not.toContainText(goal)
  await click('packet-transfer')
  await choose(portable)
  await click('packet-import')
  await id('packet-import-confirm').waitFor()
  assert.equal((await invoke('events', { project: second.id })).length, 0)
  await click('packet-import-confirm')
  await probe(async () => (await invoke('events', { project: second.id })).some(e => e.text.includes(goal))).toBe(true)
  assert.equal(read(path.join(another, 'README.md')), '# Night Journal\n')
  check('second-project-isolated-until-explicit-transfer')

  await click('nav-settings')
  await id('project-archive').first().click()
  await click('confirm-action')
  await id('project-unarchive').waitFor()
  await click('project-unarchive')
  await probe(async () => (await state()).projects.every(v => !v.archived)).toBe(true)
  check('archive-and-return')
  const win = await app.browserWindow(page)
  await win.evaluate(w => w.close())
  await probe(() => win.evaluate(w => w.isVisible())).toBe(false)
  await win.evaluate(w => w.show())
  await close()
  await launch()
  const persisted = await state()
  assert.equal(persisted.language, 'en')
  assert.equal(persisted.projects.length, 2)
  assert.equal(persisted.interrupted, false)
  assert.equal(persisted.projects.find(x => x.id === p.id).goal, goal)
  assert.equal(read(source), initial)
  check('close-to-tray-normal-quit-reopen-library')
  assert.deepEqual(errors, [])
  report.verified = true
}

async function main() {
  try {
    await exercise()
  } catch (error) {
    report.failedDuring = stage || 'startup'
    report.failureType = ['AssertionError', 'TimeoutError', 'TypeError', 'RangeError', 'SyntaxError']
      .includes(error?.name) ? error.name : 'Error'
    console.error('Stopped at', report.failedDuring, report.failureType)
    if (page && !page.isClosed()) await screenshot('failure').catch(() => {})
    process.exitCode = 1
  } finally {
    await close()
    report.finished = new Date().toISOString()
    write(path.join(scratch, 'desktop.json'), JSON.stringify(report, null, 2))
    console.log('First save (ms)', report.firstSaveMs, 'Checks passed', report.checks.length)
    console.log('Report folder under TEMP:', path.basename(scratch))
  }
}

main().catch(() => { process.exitCode = 1 })
