'use strict'

// npm run ui && node acceptance/ui_notice.cjs
// Local renderer only. The two projects, delayed replies and imports are all
// in memory. There is no desktop bridge, real folder chooser or provider.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')
const { chromium } = require('playwright')
const { expect } = require('@playwright/test')

const report = {
  format: 'agent-blackbox.renderer-notice.v1', fixture: 'synthetic IPC',
  started: new Date().toISOString(), status: 'FAIL', checks: [], unexpectedRequests: 0,
}
let stage = 'open offline renderer'

function fixture() {
  const snapshot = { id: 'first', at: '2026-01-01T00:00:00Z', files: 1, changes: 1, skipped: 0, git: {} }
  const [a, b] = ['A', 'B'].map(id => ({
    id, name: 'Same name', root: 'X:\\Fixture\\' + id, active: true,
    agent: 'codex', profile: null, profile_label: 'Default', goal: '', notes: '',
    constraints: '', architecture: '', next_steps: '', last_saved: snapshot.at,
    last_checked: snapshot.at, latest: snapshot, snapshots: 1, events: 0,
    session_linked: false, session_partial: false, session_native: false, session_error: null, error: null,
  }))
  const state = {
    projects: [a], agents: [{ id: 'codex', available: false, name: 'Codex', path: null }],
    profiles: [{ id: 'codex', label: 'Default', profile: null }], language: 'zh',
    blocked_agents: ['claude', 'antigravity'], tray: true, portable: true, interrupted: false,
    version: 'fixture', data_dir: 'X:\\Fixture\\Library', storage_warning: null, autostart: false,
    agy_guard: false,
  }
  const packet = { markdown: '# Sample\n\nExample import', json: '{"example":true}', packet: { example: true } }
  const test = window.noticeFixture = { late: false, release: null, imports: [], unexpected: 0 }
  window.blackbox = { invoke: async (op, params) => {
    switch (op) {
      case 'state': return structuredClone(state)
      case 'runs': return { items: [], total: 0, busy_id: null, busy_offset: null }
      case 'choose_folder': return b.root
      case 'forget_selection': return null
      case 'protect':
        if (params.root !== b.root || state.projects.length !== 1) break
        state.projects.push(b)
        return b
      case 'capture':
        if (params.project === b.id) return null
        if (params.project !== a.id) break
        if (test.late) {
          test.late = false
          await new Promise(resolve => { test.release = resolve })
          test.release = null
        }
        return snapshot
      case 'settings': return Object.assign(state, params.fields)
      case 'packet': {
        const current = { format: 'agent-blackbox.continuity', version: '1.0', target: params.target, runs: [], extensions: {} }
        return { markdown: '# Sample\n\nExample summary', json: JSON.stringify(current), packet: current }
      }
      case 'choose_packet': return packet
      case 'import_packet':
        if (!params.confirmed || params.text !== packet.json) break
        test.imports.push(params.project)
        return null
    }
    test.unexpected++
    throw new Error('Unexpected synthetic operation')
  } }
}

async function run() {
  const origin = 'https://renderer-notice.invalid/'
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
    ...(fs.existsSync(chromium.executablePath()) ? {} : { channel: 'chrome' }),
    chromiumSandbox: true, headless: true, args: ['--disable-background-networking', '--disable-sync',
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
    await page.addInitScript(fixture)
    await page.goto(origin)
    const click = id => page.getByTestId(id).click()
    const toast = page.locator('.toast[role=status]')
    const switcher = page.locator('.project-switcher select')
    const select = async id => {
      await switcher.selectOption(id)
      await expect(page.locator('.project-path')).toHaveAttribute('title', 'X:\\Fixture\\' + id)
    }
    const delaySave = async () => {
      await page.evaluate(() => { window.noticeFixture.late = true })
      await click('manual-save')
      await page.waitForFunction(() => typeof window.noticeFixture.release === 'function')
    }
    const release = () => page.evaluate(async () => {
      window.noticeFixture.release()
      // Allow the resolved capture, follow-up state() and React commit to run.
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))
      if (window.noticeFixture.release) throw Error('Capture is still pending')
    })
    stage = 'new_project_owns_notice'
    await click('add-project')
    await click('protect-start')
    await expect(switcher).toHaveValue('B')
    await expect(toast).toContainText('保护已开启')
    await select('A')
    await expect(toast).toHaveCount(0)
    report.checks.push(stage)

    stage = 'same_name_projects_do_not_share_or_replay_notice'
    await click('manual-save')
    await expect(toast).toContainText('已保存新版本')
    await select('B')
    await expect(toast).toHaveCount(0)
    await select('A')
    await expect(toast).toHaveCount(0)
    report.checks.push(stage)

    stage = 'late_save_does_not_displace_current_notice'
    await delaySave()
    await select('B')
    await click('manual-save')
    await expect(toast).toContainText('没有需要保存的新变化')
    await release()
    await expect(toast).toContainText('没有需要保存的新变化')
    report.checks.push(stage)

    stage = 'late_save_dropped_after_round_trip'
    await select('A')
    await delaySave()
    await select('B')
    await select('A')
    await release()
    await expect(toast).toHaveCount(0)
    report.checks.push(stage)

    for (const zh of [true, false]) {
      stage = zh ? 'zh_import_identifies_unverified_note' : 'en_import_identifies_unverified_note'
      if (!zh) {
        await click('locale-toggle')
        await expect(page.locator('html')).toHaveAttribute('lang', 'en')
      }
      await click('quick-recover')
      await click('packet-transfer')
      await click('packet-import')
      await expect(page.locator('dialog[open]')).toContainText(zh ? '未核实的备注' : 'unverified note')
      await click('packet-import-confirm')
      await expect(toast).toContainText(zh ? '未核实的备注。未恢复原文件或会话' :
        'unverified note. No original files or sessions were restored')
      await select(zh ? 'B' : 'A')
      await expect(toast).toHaveCount(0)
      report.checks.push(stage)
    }
    stage = 'only_expected_fixture_actions'
    assert.deepEqual(await page.evaluate(() => window.noticeFixture.imports), ['A', 'B'])
    assert.equal(await page.evaluate(() => window.noticeFixture.unexpected), 0)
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
