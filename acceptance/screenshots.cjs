'use strict'

// After `npm run ui`, run `node acceptance/screenshots.cjs` for a preview in a
// disposable local folder. --save-docs writes new PNGs only and never overwrites.
// Captures the unmodified development renderer and actual SQLite-backed history.
// Only the native folder picker is supplied with a generated sample directory.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { _electron: electron } = require('playwright')
const { expect } = require('@playwright/test')

const root = path.resolve(__dirname, '..')
const save = process.argv.includes('--save-docs')
const images = ['timeline-zh-CN', 'timeline-en', 'restore-en']
const sample = 'Readmeter'
let stage = 'preflight'

function environment(home, data, temp) {
  const python = process.env.PATH.split(path.delimiter)
    .map(dir => dir.replace(/^"|"$/g, ''))
    .find(dir => /^[A-Z]:[\\/]/i.test(dir) && fs.existsSync(path.join(dir, 'python.exe')))
  assert(python, 'A local CPython installation is required.')
  const windows = process.env.SystemRoot
  // Restrict server discovery to CPython, the OS and empty app-profile folders.
  // No host account settings, proxy configuration or provider keys are forwarded.
  return {
    PATH: [python, path.join(windows, 'System32')].join(path.delimiter),
    PATHEXT: '.EXE;.COM;.BAT;.CMD',
    SYSTEMROOT: windows, WINDIR: windows, SYSTEMDRIVE: process.env.SYSTEMDRIVE,
    COMSPEC: path.join(windows, 'System32', 'cmd.exe'),
    APPDATA: path.join(home, 'Roaming'), LOCALAPPDATA: path.join(home, 'Local'),
    USERPROFILE: home, USERNAME: 'Example', HOME: home, PROGRAMFILES: path.join(home, 'Programs'),
    CODEX_HOME: path.join(home, '.codex'), CLAUDE_CONFIG_DIR: path.join(home, '.claude'),
    GEMINI_CLI_HOME: home, BLACKBOX_TEST_HOME: data, TEMP: temp, TMP: temp, TMPDIR: temp,
  }
}

async function run() {
  assert.equal(process.platform, 'win32')
  assert(fs.existsSync(path.join(root, 'out/ui/index.html')), 'Build the renderer first.')
  assert(/^[A-Z]:[\\/]/i.test(os.tmpdir()), 'A local temporary directory is required.')
  const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'abx-sample-'))
  const project = path.join(scratch, sample)
  const home = path.join(scratch, 'Home')
  const session = path.join(scratch, 'Session')
  const temp = path.join(scratch, 'Temp')
  const destination = save ? path.join(root, 'docs', 'images') : path.join(scratch, 'images')
  for (const name of images) assert(!fs.existsSync(path.join(destination, name + '.png')))
  for (const dir of [project, home, session, temp]) fs.mkdirSync(dir)
  const write = (relative, text) => {
    const file = path.resolve(project, relative)
    assert(file.startsWith(project + path.sep))
    fs.mkdirSync(path.dirname(file), { recursive: true })
    fs.writeFileSync(file, text + '\n', 'utf8')
  }
  const check = line => "import { test } from 'node:test'\nimport assert from 'node:assert/strict'\n" +
    "import { minutes } from '../src/estimate.js'\n\n" + line
  const simple = `export function minutes(text, wordsPerMinute = 220) {
  const words = text.split(' ').length
  return Math.floor(words / wordsPerMinute)
}`
  const guarded = `export function minutes(text, wordsPerMinute = 220) {
  const cleaned = text.trim()
  if (!cleaned) return 0

  if (!Number.isFinite(wordsPerMinute) || wordsPerMinute <= 0) {
    throw new RangeError('Reading speed must be positive')
  }

  const words = cleaned.split(/\\s+/u).length
  return Math.ceil(words / wordsPerMinute)
}`
  write('README.md', '# Readmeter\n\nEstimate reading time for a plain text article, locally.')
  const errors = []
  let app
  try {
    stage = 'isolated desktop'
    app = await electron.launch({
      cwd: root, env: environment(home, session, temp), timeout: 25000,
      args: [root, '--user-data-dir=' + session, '--disable-background-networking', '--disable-sync',
        '--disable-component-update', '--disable-gpu', '--host-resolver-rules=MAP * ~NOTFOUND'],
    })
    assert.equal(path.resolve(await app.evaluate(({ app }) => app.getPath('userData'))).toLowerCase(),
      session.toLowerCase())
    await app.evaluate(({ dialog }, dir) => {
      let used = false
      dialog.showOpenDialog = async () => {
        if (used) return { canceled: true, filePaths: [] }
        used = true
        return { canceled: false, filePaths: [dir] }
      }
      dialog.showSaveDialog = async () => ({ canceled: true })
    }, project)
    const page = await app.firstWindow({ timeout: 20000 })
    page.setDefaultTimeout(12000)
    page.on('pageerror', () => errors.push('renderer'))
    page.on('request', r => { if (!/^(data|file):/.test(r.url())) errors.push('unexpected request') })
    const window = await app.browserWindow(page)
    await window.evaluate(win => win.setContentSize(1180, 760))
    const id = key => page.getByTestId(key)
    const click = key => id(key).click()
    const state = () => page.evaluate(() => window.blackbox.invoke('state', {}))
    const latest = async () => (await state()).projects[0]?.latest
    const poll = getter => expect.poll(getter, { timeout: 18000, intervals: [220, 420, 700] })
    await id('choose-project').waitFor()
    const clean = await state()
    assert.equal(clean.data_dir.toLowerCase(), path.join(session, 'Library').toLowerCase())
    assert.equal(clean.projects.length, 0)
    assert(clean.agents.every(agent => !agent.available))
    assert.equal(clean.language, 'zh')
    assert(!clean.storage_warning)
    stage = 'first capture'
    await click('choose-project')
    await click('protect-start')
    await id('manual-save').waitFor()
    const initial = (await state()).projects[0]
    assert.equal(initial.root.toLowerCase(), project.toLowerCase())
    assert.equal(initial.latest.files, 1)
    assert(!initial.session_linked && !initial.error && initial.active)
    const automatic = async change => {
      const previous = await latest()
      change()
      await poll(async () => (await latest())?.id).not.toBe(previous.id)
    }
    stage = 'real file edits'
    await automatic(() => {
      write('package.json', JSON.stringify({ name: 'readmeter', type: 'module', private: true }, null, 2))
      write('src/estimate.js', simple)
      write('src/index.js', "export { minutes } from './estimate.js'")
      write('src/label.js', 'export const label = n => n + " min"')
      write('docs/labels.md', 'Keep reading estimates short enough to sit beside an article title.')
    })
    await automatic(() => {
      write('examples/article.txt', 'Small habits make a difference. Start by reading one page.')
      write('examples/preview.js', "import { minutes } from '../src/index.js'\nconsole.log(minutes('One page'))")
    })
    await automatic(() => {
      write('tests/estimate.test.js', check("test('empty article', () => assert.equal(minutes(''), 0))"))
      write('docs/usage.md', 'Call minutes(article) and display the result beside the title.')
    })
    await automatic(() => {
      write('src/estimate.js', guarded)
      write('src/label.js', 'export const label = n => n === 1 ? "1 minute" : n + " minutes"')
      write('src/index.js', "export { minutes } from './estimate.js'\nexport { label } from './label.js'")
      write('tests/estimate.test.js', check("test('single word', () => assert.equal(minutes('paper'), 1))"))
      write('tests/limits.test.js', check("test('invalid speed', () => assert.throws(() => minutes('x', 0)))"))
    })
    const stable = await latest()
    assert.equal(stable.files, 11)
    assert.equal(stable.changes, 5)
    await click('nav-timeline')
    await click('timeline-events')
    for (const note of ['Estimate reading time on this device.', 'Round up for short articles.']) {
      await click('event-add')
      await id('event-text').fill(note)
      await click('event-save')
      await page.getByText(note, { exact: true }).waitFor()
    }
    await click('nav-overview')
    await click('nav-timeline')
    await expect(id('snapshot')).toHaveCount(5)
    await page.getByText('tests/limits.test.js', { exact: true }).waitFor()
    const captures = []
    async function capture(name) {
      stage = name
      await page.mouse.move(2, 2)
      await page.locator('.toast').waitFor({ state: 'detached' })
      await page.evaluate(() => document.fonts.ready.then(() => true))
      // Only the timeline and comparison dialog may appear. The hidden native
      // project picker has full paths in option labels, so check painted text.
      const safe = await page.evaluate(() => {
        if (!document.querySelector('.timeline') ||
            document.querySelector('.history-location,.agent-scan,.project-path,.settings,[role=alert]')) return false
        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
        while (walker.nextNode()) {
          const node = walker.currentNode
          if (!/[a-z]:[\\/]|\\\\|abx-sample-/i.test(node.textContent)) continue
          const element = node.parentElement
          if (element.closest('select') && getComputedStyle(element.closest('select')).opacity === '0') continue
          if (element.getClientRects().length) return false
        }
        return true
      })
      assert(safe && !errors.length)
      captures.push([name, await page.screenshot({ type: 'png', animations: 'disabled', scale: 'css' })])
    }
    await capture('timeline-zh-CN')
    await click('locale-toggle')
    await page.getByRole('heading', { name: 'Project timeline' }).waitFor()
    await id('snapshot').last().click()
    await expect(id('snapshot').last().locator('.hint')).toHaveText('1 change')
    await expect(page.locator('.saved-facts span')).toHaveText(['Saved file', 'Change', 'Skipped'])
    await id('snapshot').first().click()
    await expect(page.locator('.saved-facts span')).toHaveText(['Saved files', 'Changes', 'Skipped'])
    await capture('timeline-en')
    stage = 'comparison'
    await automatic(() => {
      write('src/estimate.js', simple)
      write('src/label.js', 'export const label = n => n + " min read"')
      fs.unlinkSync(path.join(project, 'tests', 'limits.test.js'))
      write('tools/check.js', "import { minutes } from '../src/index.js'\nconsole.log(minutes('A short sentence'))")
    })
    await expect(id('snapshot')).toHaveCount(6)
    await id('snapshot').nth(1).click()
    await click('compare-restore')
    await page.locator('.line-diff').getByText(/Reading speed must be positive/).waitFor()
    for (const name of ['src/label.js', 'tools/check.js']) {
      await page.getByRole('checkbox', { name, exact: true }).uncheck()
    }
    const search = page.getByRole('searchbox', { name: 'Filter files' })
    await search.fill('src/estimate')
    await expect(page.locator('.filter-notice [role=status]')).toHaveText('1 selected file is hidden by the filter.')
    await search.clear()
    await page.getByRole('checkbox', { name: 'tools/check.js', exact: true }).focus()
    await expect(id('review-file-write')).toContainText('Restore · 2')
    await capture('restore-en')
    await page.keyboard.press('Escape')
    assert.equal((await state()).projects.length, 1)
    assert.equal((await page.evaluate(key => window.blackbox.invoke('runs', { project: key }), initial.id)).length, 0)
    assert.equal(errors.length, 0)
    stage = 'save captures'
    fs.mkdirSync(destination, { recursive: true })
    for (const [name, png] of captures) {
      fs.writeFileSync(path.join(destination, name + '.png'), png, { flag: 'wx' })
      console.log(name + '.png', png.length, 'bytes')
    }
    if (!save) console.log('Preview folder under TEMP:', path.basename(scratch) + '/images')
  } finally {
    if (app) await app.close()
  }
}

run().catch(error => {
  console.error('Capture stopped at', stage, error.name)
  process.exitCode = 1
})
