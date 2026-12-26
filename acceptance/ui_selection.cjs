'use strict'

// Run node acceptance/ui_selection.cjs after building the UI. An in-memory
// renderer fixture records proposed writes. No desktop bridge or project is used.
const assert = require('node:assert/strict')
const { createHash } = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')
const { expect } = require('@playwright/test')
const { chromium } = require('playwright')

const report = {
  format: 'agent-blackbox.renderer-selection.v1', status: 'FAIL', fixture: 'synthetic IPC',
  started: new Date().toISOString(), checks: [], unexpectedRequests: 0,
}
const digest = value => createHash('sha256').update(value).digest('hex')
const versions = ['recent', 'earlier'].map((id, i) => ({
  id, at: '2026-01-0' + (2 - i) + 'T12:00:00Z', reason: 'manual',
  files: 3, changes: 3, skipped: 0, git: {}, paths: ['keep.py', 'other.py', 'third.py'],
}))
const projects = ['One', 'Two'].map(name => ({
  id: name, name, root: 'X:\\Example\\' + name, active: true,
  agent: 'codex', profile: null, profile_label: 'Default', goal: '', notes: '', constraints: '',
  architecture: '', next_steps: '', error: null, session_partial: false, session_linked: false,
  session_native: false, session_error: null, latest: versions[0], snapshots: 2, events: 0,
  last_saved: versions[0].at, last_checked: versions[0].at,
}))
const state = {
  projects, agents: [{ id: 'codex', available: false, path: null, name: 'Codex' }],
  profiles: [{ id: 'codex', label: 'Default', profile: null }],
  language: 'en', blocked_agents: ['claude', 'antigravity'], version: 'fixture',
  tray: true, portable: true, interrupted: false, autostart: false, agy_guard: false,
  storage_warning: null, data_dir: 'X:\\Example\\UserData\\Library',
}
const proposal = {
  id: 'team', at: versions[0].at, updated: versions[0].at, status: 'ready', goal: 'Example',
  changes: 3, conflicts: [], detail: '', tasks: [], authorized: [],
  review: { verdict: 'approve', tests: 'passed', reason: '', reviewed_files: [] },
}
const modified = path => ({ path, before: digest(path), after: digest('saved ' + path), kind: 'modified' })
const [keep, other, third] = versions[0].paths.map(modified)
const deletion = { path: 'remove.py', before: digest('current'), after: null, kind: 'deleted' }
const addition = { path: 'create.py', before: null, after: digest('saved'), kind: 'added' }
let rows = [keep, other, third], failNext = false, lostReceipt = false, problems = 0, stage = 'load'
const comparisons = [], writes = []

function synthetic(op, params) {
  switch (op) {
    case 'state': return state
    case 'runs': return { items: [proposal], total: 1, busy_id: null, busy_offset: null }
    case 'history': return versions.slice(params.offset, params.offset + params.limit)
    case 'events': return []
    case 'files': return versions[0].paths
    case 'diff':
    case 'proposals':
      comparisons.push({ op, ...params })
      if (failNext) {
        failNext = false
        throw new Error('Synthetic comparison unavailable.')
      }
      return rows
    case 'preview':
    case 'proposal_preview': {
      const row = rows.find(item => item.path === params.path)
      if (!row) break
      return { before: row.before && 'CURRENT', after: row.after && 'TARGET',
        before_hash: row.before, after_hash: row.after }
    }
    case 'restore':
    case 'integrate':
      writes.push({ op, ...params })
      if (lostReceipt) throw new Error('Write recorded. Check the files before continuing.')
      return { restored: 1, backup: versions[0], snapshot: versions[0] }
  }
  problems++
  throw new Error('Unexpected operation')
}

async function run() {
  const origin = 'https://renderer-selection.invalid/'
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
  report.ui_sha256 = Object.fromEntries([...files].map(([url, item]) => [
    url.slice(origin.length) || 'index.html', digest(item.body),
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
    const dialog = page.locator('dialog[open]')
    const checked = dialog.locator('.change-item input:checked')
    const selectAll = dialog.locator('.change-filter input[type=checkbox]')
    const uncheck = item => dialog.getByRole('checkbox', { name: item.path, exact: true }).uncheck()
    const checkActionDescriptions = async () => {
      const zh = state.language === 'zh'
      for (const [item, action] of [[keep, zh ? '替换' : 'Replace'], [deletion, zh ? '删除' : 'Delete'],
        [addition, zh ? '新建' : 'Add']]) {
        const box = dialog.getByRole('checkbox', { name: item.path, exact: true })
        await expect(box).toHaveAccessibleDescription(action)
      }
    }
    const escape = async () => { await page.keyboard.press('Escape'); await expect(dialog).toHaveCount(0) }
    const expectSelection = async (...items) => {
      await expect(dialog.locator('.change-item')).toHaveCount(rows.length)
      await expect.poll(() => checked.evaluateAll(nodes => nodes.map(n => n.getAttribute('aria-label')).sort()))
        .toEqual(items.map(item => item.path).sort())
      await expect(id('confirm-file-write')).toHaveCount(0)
    }
    const open = async (items, trigger = 'compare-restore') => {
      rows = items
      await click(trigger)
      await expectSelection(...items)
      await expect(id('selection-refreshed')).toHaveCount(0)
    }
    const compare = async (items, ...expected) => {
      const count = comparisons.length
      rows = items
      await click('compare-again')
      await expect.poll(() => comparisons.length).toBe(count + 1)
      await expect(id('selection-refreshed')).toContainText(
        state.language === 'en' ? 'Only unchanged selections were kept' : '仅保留了未变化的已选项')
      await expectSelection(...expected)
    }
    const reviewOne = async () => {
      await click('review-file-write')
      await expect(dialog.locator('.confirm-files > div')).toHaveCount(1)
      await expect(dialog.locator('.confirm-files')).toContainText(keep.path)
    }
    const group = async (name, test) => {
      stage = name
      await test()
      assert.equal(problems + report.unexpectedRequests, 0)
      report.checks.push(name)
    }

    await group('restore-only-original-selection-after-new-deletion', async () => {
      await page.goto(origin)
      await click('nav-timeline')
      await open([keep, other, third])
      await uncheck(other)
      await uncheck(third)
      await reviewOne()
      await dialog.getByRole('button', { name: 'Back to comparison' }).click()
      await expectSelection(keep)
      await compare([deletion, { ...other, before: digest('changed') }, third, keep], keep)
      await reviewOne()
      assert.equal(writes.length, 0)
      await click('confirm-file-write')
      await expect(dialog).toHaveCount(0)
      assert.deepEqual(writes, [{ op: 'restore', project: 'One', snapshot: 'recent',
        paths: [keep.path], expected: { [keep.path]: keep.before }, confirmed: true }])
    })

    await group('identical-add-delete-and-replace-retained-after-explicit-select-all', async () => {
      await open([keep, deletion, addition])
      await checkActionDescriptions()
      await selectAll.uncheck()
      await compare([addition, deletion, keep])
      await checkActionDescriptions()
      await expect(id('review-file-write')).toBeDisabled()
      await selectAll.check()
      await compare([other, keep, addition, deletion], keep, addition, deletion)
      await compare([keep, deletion], keep, deletion)
      await compare([addition, keep, deletion], keep, deletion)
      await compare([])
      await compare([keep, deletion])
      await escape()
    })

    await group('reject-changed-content-category-and-unknown-identifiers', async () => {
      const unknown = { ...modified('unknown.py'), after: null }
      await open([keep, other, third, unknown])
      await compare([{ ...keep, before: digest('new current') }, { ...other, after: digest('new target') },
        { ...third, kind: 'deleted', after: null }, unknown])
      await expect(id('review-file-write')).toBeDisabled()
      await compare([keep, other, third])
      await escape()
    })

    await group('failed-refresh-retry-and-fresh-scope', async () => {
      await open([keep, other, third])
      await uncheck(other)
      failNext = true
      await click('compare-again')
      await expect(dialog.getByRole('alert')).toBeVisible()
      await expect(id('review-file-write')).toHaveCount(0)
      await compare([keep, other, third, deletion], keep, third)
      await escape()
      await open([keep, other, third])
      await uncheck(keep)
      await escape()
      await id('snapshot').nth(1).click()
      await open([keep, other, third])
      assert.equal(comparisons.at(-1).snapshot, 'earlier')
      await uncheck(third)
      await escape()
      await page.getByRole('combobox', { name: 'Switch project' }).selectOption('Two')
      await click('nav-timeline')
      await open([keep, other, third])
      assert.equal(comparisons.at(-1).project, 'Two')
      assert.equal(writes.length, 1)
    })

    await group('invalidate-open-confirmation-on-background-refresh', async () => {
      await uncheck(other)
      await uncheck(third)
      await reviewOne()
      rows = [keep, other, deletion, addition]
      state.language = 'zh'
      await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
      await expect(id('selection-refreshed')).toContainText('仅保留了未变化的已选项')
      await expectSelection(keep)
      await checkActionDescriptions()
      await compare([keep, other, third], keep)
      await escape()
      assert.equal(writes.length, 1)
    })

    await group('proposal-identity-conflict-and-integration-payload', async () => {
      await click('nav-overview')
      const items = [keep, other, third].map(item => ({ ...item, source: 'implementation', conflict: false }))
      await open(items, 'review-run')
      await compare([items[0], { ...items[1], conflict: true }, items[2]])
      await expect(id('review-file-write')).toHaveCount(0)
      await compare(items, keep, third)
      await selectAll.check()
      await compare([items[0], { ...items[1], after: digest('new proposal') },
        { ...items[2], source: 'tests' }, deletion], keep)
      await reviewOne()
      await click('confirm-file-write')
      await expect(dialog).toHaveCount(0)
      assert.equal(writes.length, 2)
      assert.deepEqual(writes[1], { op: 'integrate', project: 'Two', run: proposal.id,
        paths: [keep.path], expected: { [keep.path]: keep.before }, proposed: { [keep.path]: keep.after },
        confirmed: true })
    })

    await group('uncertain-write-requires-fresh-comparison', async () => {
      await click('nav-timeline')
      await open([keep])
      await reviewOne()
      lostReceipt = true
      await click('confirm-file-write')
      await expect(id('confirm-file-write')).toBeDisabled()
      await expect(dialog).toContainText('Check the files before continuing.')
      await dialog.getByRole('button', { name: state.language === 'zh' ? '返回比较' : 'Back to comparison' }).click()
      await expect(id('review-file-write')).toBeDisabled()
      await expect(dialog).toContainText(state.language === 'zh' ? '本次确认已使用。' : 'This confirmation has been used.')
      lostReceipt = false
      await compare([keep], keep)
      await expect(id('review-file-write')).toBeEnabled()
      await escape()
      assert.equal(writes.length, 3)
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
  report.failureLine = Number(/\bui_selection\.cjs:(\d+):/.exec(error.stack || '')?.[1] || 0)
  process.exitCode = 1
}).finally(() => process.stdout.write(JSON.stringify(report) + '\n'))
