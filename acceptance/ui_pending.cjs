'use strict'

// node acceptance/ui_pending.cjs after building the renderer.
// Synthetic IPC and a virtual clock. No storage lock, Electron or agent is used.
const assert = require('node:assert/strict')
const { createHash } = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require('playwright')
const { expect } = require('@playwright/test')

const report = {
  format: 'agent-blackbox.renderer-pending.v1', status: 'FAIL', started: new Date().toISOString(),
  fixture: 'synthetic IPC and virtual clock', checks: [], unexpectedRequests: 0,
}
let stage = 'open offline renderer'

function fixture() {
  const at = '2026-01-01T10:00:00Z'
  const state = {
    language: 'en', portable: true, storage_warning: null, data_dir: 'X:\\Fixture\\Library',
    tray: true, autostart: false, interrupted: false, version: 'fixture', agy_guard: false,
    blocked_agents: ['claude', 'antigravity'],
    agents: [{ id: 'codex', name: 'Codex', available: false, path: null }],
    profiles: [{ id: 'codex', label: 'Default', profile: null }],
    projects: ['A', 'B'].map(id => ({
      id, name: id, root: 'X:\\Fixture\\' + id, active: true, profile: null, agent: 'codex',
      profile_label: 'Default', architecture: '', constraints: '', goal: '', next_steps: '', notes: '',
      session_linked: false, session_partial: false, session_native: false, session_error: null,
      error: null, latest: null, last_saved: at, last_checked: at, snapshots: id === 'A' ? 81 : 1, events: 1,
    })),
  }
  const model = window.pendingFixture = {
    state, history: 'pending', events: 'ready', release: null,
    active: 0, peak: 0, calls: [], unexpected: 0,
  }
  window.blackbox = { invoke: async (method, args) => {
    if (method === 'state') return structuredClone(state)
    if (method === 'runs') return { items: [], total: 0, busy_id: null, busy_offset: null }
    if (method === 'settings' && args.fields.language) return Object.assign(state, args.fields)
    const p = state.projects.find(item => item.id === args.project)
    if (!['history', 'events'].includes(method) || !p || args.defer_if_busy !== true ||
        args.limit !== 80 || ![0, 80].includes(args.offset) ||
        (method === 'history' ? args.saved !== true : 'saved' in args)) {
      model.unexpected++
      throw new Error('Unexpected fixture request')
    }
    model.calls.push({ method, project: p.id, offset: args.offset, at: Date.now() })
    model.peak = Math.max(model.peak, ++model.active)
    try {
      const mode = model[method]
      if (mode === 'hold') {
        await new Promise(resolve => { model.release = resolve })
        model.release = null
        return { pending: true }
      }
      if (mode === 'pending') return { pending: true }
      if (mode === 'error') throw new Error('Synthetic records unavailable.')
      const total = method === 'history' ? p.snapshots : p.events
      return Array.from({ length: Math.min(80, total - args.offset) }, (_, i) => {
        const id = p.id + '-' + (args.offset + i)
        return method === 'history'
          ? { id, at, reason: 'manual', files: 1, changes: 1, git: {}, skipped: 0, paths: [id + '.txt'] }
          : { id, at, kind: 'note', text: 'Event ' + id, source: 'fixture' }
      })
    } finally { model.active-- }
  } }
}

async function run() {
  const origin = 'https://renderer-pending.invalid/'
  const ui = path.resolve(__dirname, '..', 'out', 'ui')
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8')
  const local = new Map([[origin, { body: html, contentType: 'text/html; charset=utf-8' }]])
  for (const [, file, ext] of html.matchAll(/(?:src|href)="\.\/assets\/([\w.-]+\.(js|css))"/g)) {
    local.set(origin + 'assets/' + file, { body: fs.readFileSync(path.join(ui, 'assets', file)),
      contentType: ext === 'js' ? 'text/javascript' : 'text/css' })
  }
  assert(local.size >= 3)
  report.ui_sha256 = Object.fromEntries([...local].map(([url, item]) => [
    url.slice(origin.length) || 'index.html', createHash('sha256').update(item.body).digest('hex'),
  ]))
  const browser = await chromium.launch({
    ...(fs.existsSync(chromium.executablePath()) ? { executablePath: chromium.executablePath() } : { channel: 'chrome' }),
    headless: true, chromiumSandbox: true, args: ['--disable-background-networking', '--disable-sync',
      '--disable-component-update', '--host-resolver-rules=MAP * ~NOTFOUND', '--no-proxy-server', '--disable-gpu'],
  })
  try {
    report.browser = browser.version()
    const context = await browser.newContext({ offline: true, serviceWorkers: 'block', acceptDownloads: false,
      reducedMotion: 'reduce', viewport: { width: 930, height: 640 } })
    await context.route('**/*', route => {
      const item = local.get(route.request().url())
      if (item && route.request().method() === 'GET') return route.fulfill(item)
      report.unexpectedRequests++
      return route.abort('blockedbyclient')
    })
    await context.routeWebSocket('**/*', socket => { report.unexpectedRequests++; return socket.close() })
    const page = await context.newPage()
    page.setDefaultTimeout(6000)
    let errors = 0
    page.on('pageerror', () => { errors++ })
    await page.clock.install({ time: new Date('2026-01-01T12:00:00Z') })
    await page.clock.pauseAt(new Date('2026-01-01T12:01:00Z'))
    await page.addInitScript(fixture)
    await page.goto(origin)
    const id = key => page.getByTestId(key)
    const click = key => id(key).click()
    const pending = id('timeline-pending')
    const snapshots = id('snapshot')
    const detail = page.locator('.selected-save')
    const events = page.locator('.events .event')
    const empty = page.locator('.timeline .empty')
    const error = page.locator('.timeline [role=alert]')
    const count = () => page.evaluate(() => window.pendingFixture.calls.length)
    const advance = ms => page.clock.fastForward(ms)
    const mode = options => page.evaluate(values => { Object.assign(window.pendingFixture, values) }, options)
    const refreshA = fields => page.evaluate(changes => {
      Object.assign(window.pendingFixture.state.projects[0], changes)
      document.dispatchEvent(new Event('visibilitychange'))
    }, fields)
    const quiet = async () => {
      const before = await count()
      await advance(6500)
      assert.equal(await count(), before)
      await expect(pending).toHaveCount(0)
    }
    const select = async project => {
      await page.locator('.project-switcher select').selectOption(project)
      await expect(page.locator('.project-path')).toHaveAttribute('title', 'X:\\Fixture\\' + project)
    }

    stage = 'initial_busy_has_one_status_not_empty_or_error'
    await click('nav-timeline')
    await expect(pending).toHaveAttribute('role', 'status')
    await expect(pending).toContainText('refresh automatically')
    await expect(page.locator('.timeline .spin')).toHaveCount(0)
    await expect(empty).toHaveCount(0)
    await expect(error).toHaveCount(0)
    assert.equal(await count(), 1)
    report.checks.push(stage)

    stage = 'bounded_backoff_then_automatic_recovery'
    const delays = [1000, 2000, 4000, 5000, 5000]
    for (const [index, ms] of delays.entries()) {
      await advance(ms - 1)
      assert.equal(await count(), index + 1)
      if (index === delays.length - 1) await mode({ history: 'ready' })
      await advance(1)
      await expect.poll(count).toBe(index + 2)
    }
    await expect(snapshots).toHaveCount(80)
    await expect(pending).toHaveCount(0)
    report.retry_ms = await page.evaluate(() => window.pendingFixture.calls.slice(1)
      .map((call, index) => call.at - window.pendingFixture.calls[index].at))
    assert.deepEqual(report.retry_ms, delays)
    report.checks.push(stage)

    stage = 'busy_refresh_preserves_selected_version'
    await snapshots.nth(2).click()
    await expect(detail).toContainText('A-2.txt')
    await mode({ history: 'pending' })
    await refreshA({ snapshots: 82 })
    await expect(pending).toBeVisible()
    await expect(snapshots).toHaveCount(80)
    await expect(snapshots.nth(2)).toHaveAttribute('aria-pressed', 'true')
    await expect(detail).toContainText('A-2.txt')
    await mode({ history: 'ready' })
    await advance(1000)
    await expect(pending).toHaveCount(0)
    await expect(detail).toContainText('A-2.txt')
    report.checks.push(stage)

    stage = 'pagination_and_tab_changes_cancel_obsolete_retries'
    await mode({ history: 'pending' })
    await refreshA({ snapshots: 83 })
    await expect(pending).toBeVisible()
    await mode({ history: 'ready' })
    await page.getByRole('button', { name: 'Next page' }).click()
    await expect(snapshots).toHaveCount(3)
    await expect(detail).toContainText('A-80.txt')
    await quiet()
    await mode({ history: 'pending' })
    await page.getByRole('button', { name: 'Previous page' }).click()
    await expect(pending).toBeVisible()
    await expect(detail).toHaveCount(0)
    await click('timeline-events')
    await expect(events).toHaveCount(1)
    await expect(events.locator('pre')).toHaveText('Event A-0')
    await quiet()
    report.checks.push(stage)

    stage = 'busy_events_preserve_rows_and_refresh'
    await mode({ events: 'pending' })
    await refreshA({ events: 2 })
    await expect(pending).toBeVisible()
    await expect(events).toHaveCount(1)
    await expect(events.first()).toContainText('Event A-0')
    await mode({ events: 'ready' })
    await advance(1000)
    await expect(events).toHaveCount(2)
    await expect(pending).toHaveCount(0)
    report.checks.push(stage)

    stage = 'pending_replaces_empty_and_real_errors_stop_retries'
    await refreshA({ events: 0 })
    await expect(empty).toContainText('No events yet')
    await mode({ events: 'pending' })
    await refreshA({ events: 1 })
    await expect(pending).toBeVisible()
    await expect(empty).toHaveCount(0)
    await mode({ events: 'error' })
    await advance(1000)
    await expect(error).toContainText('Synthetic records unavailable.')
    await quiet()
    report.checks.push(stage)

    stage = 'switch_project_drops_prior_wait_and_localizes_status'
    await page.getByRole('button', { name: /^Versions/ }).click()
    await expect(pending).toBeVisible()
    await expect(error).toHaveCount(0)
    await select('B')
    await mode({ history: 'ready' })
    await click('nav-timeline')
    await expect(detail).toContainText('B-0.txt')
    await quiet()
    await mode({ history: 'pending' })
    await click('locale-toggle')
    await expect(pending).toContainText('会自动刷新')
    await expect(detail).toContainText('B-0.txt')
    report.checks.push(stage)

    stage = 'late_ipc_cannot_cross_projects_or_start_another_retry'
    await mode({ events: 'hold' })
    await click('timeline-events')
    await expect.poll(() => page.evaluate(() => typeof window.pendingFixture.release)).toBe('function')
    await expect(pending).toHaveCount(0)
    const held = await count()
    await select('A')
    await mode({ history: 'ready' })
    await click('nav-timeline')
    await advance(6500)
    assert.equal(await count(), held)
    await page.evaluate(() => window.pendingFixture.release())
    await expect(detail).toContainText('A-0.txt')
    await expect(events).toHaveCount(0)
    assert.equal(await count(), held + 1)
    await quiet()
    report.checks.push(stage)

    stage = 'leaving_timeline_stops_reading'
    await mode({ events: 'pending' })
    await click('timeline-events')
    await expect(pending).toBeVisible()
    await click('nav-overview')
    await expect(page.locator('.project-path')).toBeVisible()
    await quiet()
    report.peak_reads = await page.evaluate(() => window.pendingFixture.peak)
    assert.equal(report.peak_reads, 1)
    assert.equal(await page.evaluate(() => window.pendingFixture.unexpected + window.pendingFixture.active), 0)
    assert.equal(errors + report.unexpectedRequests, 0)
    report.checks.push(stage)
    report.status = 'PASS'
  } finally {
    await browser.close()
  }
}

run().catch(() => {
  report.status = 'FAIL'
  report.failed = stage
  process.exitCode = 1
}).finally(() => {
  report.finished = new Date().toISOString()
  console.log(JSON.stringify(report, null, 2))
})
