'use strict'

// npm run ui && node acceptance/ui_freshness.cjs
// Synthetic IPC only. No desktop service, real project, agent, network or user storage.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')
const { chromium } = require('playwright')
const { expect } = require('@playwright/test')

const report = {
  format: 'agent-blackbox.renderer-freshness.v1', fixture: 'synthetic IPC',
  started: new Date().toISOString(), status: 'FAIL', checks: [], unexpectedRequests: 0,
}
let stage = 'open offline renderer'

function fixture(fileOnly) {
  const snapshot = { at: '2026-01-01T00:00:00Z', id: 'one', files: 1, skipped: 0, changes: 1, git: {} }
  const [a, b] = ['A', 'B'].map(id => ({
    id, name: 'Cafe', root: 'X:\\Fixture\\' + id + '\\Cafe', active: true, archived: false,
    agent: 'codex', profile: null, profile_label: 'Default', goal: '', notes: '',
    constraints: '', architecture: '', next_steps: '', last_saved: snapshot.at,
    last_checked: snapshot.at, latest: snapshot, snapshots: 1, events: 0,
    session_linked: false, session_partial: false, session_native: false, session_error: null, error: null,
  }))
  const state = {
    projects: fileOnly ? [] : [a], language: 'zh', blocked_agents: ['claude', 'antigravity'],
    agents: ['codex', 'gemini'].map(id => ({ id, available: !fileOnly, name: id, path: null })),
    profiles: ['codex', 'gemini'].map(id => ({ id, label: 'Default', profile: null })),
    tray: true, portable: true, interrupted: false, version: 'fixture',
    data_dir: 'X:\\Fixture\\Library', storage_warning: null, autostart: false, agy_guard: false,
  }
  const test = window.freshnessFixture = {
    view: 'normal', changes: [], packets: [], unexpected: 0, failedCalls: 0, sessionBroken: false,
    restores: [],
  }
  // A committed deletion can leave its temporary sibling waiting for cleanup.
  const history = [{ ...snapshot, reason: 'initial' }]
  const deletion = { path: 'Scratch.txt', kind: 'deleted', before: 'f'.repeat(64), after: null }
  window.blackbox = { invoke: async (op, params) => {
    switch (op) {
      case 'state': {
        if (test.view === 'fault') {
          test.failedCalls++
          throw Error('Synthetic status unavailable')
        }
        const copy = structuredClone(state)
        if (test.view === 'omit-B') copy.projects = copy.projects.filter(p => p.id !== 'B')
        if (test.view === 'omit-A') copy.projects = copy.projects.filter(p => p.id !== 'A')
        if (test.view === 'reverse') copy.projects.reverse()
        if (test.view === 'partial') {
          const linked = copy.projects.find(p => p.id === 'B')
          if (linked) Object.assign(linked, { session_linked: true, session_partial: true, session_error: null })
        }
        if (test.sessionBroken) {
          const linked = copy.projects.find(p => p.id === 'B')
          if (linked) Object.assign(linked, { session_linked: true, session_error: 'Synthetic log missing' })
        }
        return copy
      }
      case 'runs':
        if (!state.projects.some(p => p.id === params.project && !p.archived)) break
        return { items: [], total: 0, busy_id: null, busy_offset: null }
      case 'history':
        if (test.view !== 'cleanup' || params.project !== a.id || !params.saved) break
        return structuredClone(history.slice(params.offset, params.offset + params.limit))
      case 'diff':
        if (test.view !== 'cleanup' || params.project !== a.id || params.snapshot !== snapshot.id) break
        return history.length === 1 ? [deletion] : []
      case 'preview':
        if (test.view !== 'cleanup' || params.project !== a.id || params.snapshot !== snapshot.id ||
            params.path !== deletion.path || params.saved) break
        return { before: 'Scratch', after: null, binary: false, before_hash: deletion.before, after_hash: null }
      case 'restore': {
        test.restores.push(structuredClone(params))
        if (test.view !== 'cleanup' || params.project !== a.id || params.snapshot !== snapshot.id ||
            !params.confirmed || history.length !== 1) break
        const backup = { ...snapshot, id: 'two', at: '2026-01-02T00:00:00Z', reason: 'before-restore', files: 2 }
        const after = { ...snapshot, id: 'three', at: '2026-01-02T00:00:01Z', reason: 'restore' }
        history.unshift(after, backup)
        Object.assign(a, { latest: after, snapshots: history.length, last_saved: after.at,
          error: state.language === 'zh'
            ? '上次恢复或合并已写入并备份。暂存文件被占用，后续改动尚未保存。请关闭占用程序后点「保存版本」，不要重复上次操作。'
            : 'The previous restore or merge and its backup were saved. Later edits are still unsaved. Close programs holding the files and choose Save version. Do not repeat the previous operation.' })
        return { restored: 1, backup, snapshot: after, cleanup_pending: true }
      }
      case 'choose_folder':
        if (params.purpose === 'project') return b.root
        break
      case 'forget_selection': return null
      case 'protect':
        if (params.root !== b.root || state.projects.includes(b) || params.profile ||
            !state.profiles.some(p => p.id === params.agent)) break
        b.agent = params.agent
        test.changes.push('protect:B:' + b.agent)
        state.projects.push(b)
        if (!fileOnly) test.view = 'fault'
        return structuredClone(b)
      case 'pause':
      case 'resume':
      case 'archive':
      case 'unarchive':
        if (params.project !== b.id || (op === 'archive' && !params.confirmed)) break
        b.active = op === 'resume' || op === 'unarchive'
        b.archived = op === 'archive'
        test.changes.push(op + ':B')
        return structuredClone(b)
      case 'settings':
        if (Object.keys(params.fields).length !== 1 || !['en', 'zh'].includes(params.fields.language)) break
        state.language = params.fields.language
        return structuredClone(state)
      case 'packet': {
        if (params.project !== b.id || params.target !== null || params.saved) break
        test.packets.push(params.project)
        const packet = { format: 'agent-blackbox.continuity', version: '1.0', target: null, extensions: {}, runs: [] }
        return { markdown: '# Cafe\n\nSynthetic summary', json: JSON.stringify(packet), packet }
      }
    }
    test.unexpected++
    throw Error('Unexpected synthetic operation')
  } }
}

async function run() {
  const preview = process.argv.includes('--preview') &&
    fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'abx-status-'))
  const capture = async (page, key) => {
    if (!preview) return
    const file = path.join(preview, key + '.png')
    const png = await page.screenshot({ animations: 'disabled' })
    fs.writeFileSync(file, png, { flag: 'wx' })
  }
  const origin = 'https://renderer-freshness.invalid/'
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
    let errors = 0
    const open = async fileOnly => {
      const page = await context.newPage()
      page.setDefaultTimeout(6000)
      page.on('pageerror', () => { errors++ })
      await page.addInitScript(fixture, fileOnly)
      await page.goto(origin)
      return page
    }
    const page = await open(false)
    const id = key => page.getByTestId(key)
    const click = key => id(key).click()
    const switcher = page.locator('.project-switcher select')
    const rail = page.locator('#project-status')
    const badge = page.locator('.project-panel .badge')
    const mode = (view, refresh = true) => page.evaluate(({ view, refresh }) => {
      window.freshnessFixture.view = view
      if (refresh) document.dispatchEvent(new Event('visibilitychange'))
    }, { view, refresh })
    const check = async (name, steps) => {
      stage = name
      await steps()
      report.checks.push(stage)
    }
    const current = async key => {
      await expect(switcher).toHaveValue(key)
      await expect(page.locator('.project-path')).toHaveAttribute('title', 'X:\\Fixture\\' + key + '\\Cafe')
    }
    const unconfirmed = async () => {
      await expect(id('state-unconfirmed')).toBeVisible()
      await expect(switcher).toHaveValue('')
      await expect(page.locator('.project-path, .project-panel, .toast, .rail-status-mark.running')).toHaveCount(0)
      for (const key of ['manual-save', 'protection-toggle', 'quick-handoff', 'run-goal', 'choose-project']) {
        await expect(id(key)).toHaveCount(0)
      }
      await expect(id('retry-state')).toBeEnabled()
    }
    await check('new_project_failed_refresh_never_exposes_previous_controls', async () => {
      await current('A')
      await id('run-goal').fill('Draft for A')
      await click('add-project')
      await click('protect-start')
      await unconfirmed()
      await expect(rail).toHaveText('保护状态待确认')
      await capture(page, 'deferred')
      await expect(page.getByRole('alert')).toContainText('Synthetic status unavailable')
      await mode('omit-B', false)
      await click('retry-state')
      await expect(page.getByRole('alert')).not.toContainText('Synthetic status unavailable')
      await unconfirmed()
      await click('nav-recovery')
      await unconfirmed()
      await click('nav-overview')
      await mode('normal', false)
      await click('retry-state')
      await current('B')
      await expect(id('run-goal')).toHaveValue('')
      await expect(page.locator('.toast')).toHaveCount(0)
      assert.deepEqual(await page.evaluate(() => window.freshnessFixture.changes), ['protect:B:codex'])
    })
    await check('temporary_omission_explicit_switch_and_isolated_drafts', async () => {
      await id('run-goal').fill('Draft for B')
      await mode('omit-B')
      await unconfirmed()
      await switcher.selectOption('A')
      await current('A')
      await expect(id('run-goal')).toHaveValue('Draft for A')
      await mode('reverse')
      await expect(switcher.locator('option').first()).toHaveAttribute('value', 'B')
      await current('A')
      await mode('omit-A')
      await unconfirmed()
      await mode('normal', false)
      await click('retry-state')
      await current('A')
      await expect(id('run-goal')).toHaveValue('Draft for A')
      await switcher.selectOption('B')
      await current('B')
      await expect(id('run-goal')).toHaveValue('Draft for B')
    })
    await check('stale_status_keeps_editor_loses_protected_badges_and_can_retry', async () => {
      await id('run-goal').focus()
      await mode('fault')
      await expect(id('state-unconfirmed')).toContainText('上次的信息')
      await expect(rail).toHaveText('保护状态待确认')
      await expect(badge).toHaveText('保护状态待确认')
      await expect(page.locator('.project-panel .badge.good, .rail-status-mark.running')).toHaveCount(0)
      await expect(id('run-goal')).toBeFocused()
      await id('run-goal').fill('Updated draft for B')
      const before = await page.evaluate(() => window.freshnessFixture.failedCalls)
      await click('retry-state')
      await expect.poll(() => page.evaluate(() => window.freshnessFixture.failedCalls)).toBeGreaterThan(before)
      await expect(id('run-goal')).toHaveValue('Updated draft for B')
      await mode('normal', false)
      await click('retry-state')
      await expect(id('state-unconfirmed')).toHaveCount(0)
      await expect(badge).toHaveText('保护中')
      await expect(id('run-goal')).toHaveValue('Updated draft for B')
    })
    await check('file_and_session_status_separate_recovery_targets_selected_project', async () => {
      await page.evaluate(() => { window.freshnessFixture.sessionBroken = true })
      await mode('normal')
      await expect(id('session-warning')).toContainText('Synthetic log missing')
      await expect(rail).toHaveText('文件保护中 · 会话需检查')
      await expect(badge).toHaveText('文件保护中')
      await capture(page, 'files-only-warning')
      await expect(switcher.locator('option:checked')).toContainText('会话需检查')
      await click('check-session')
      await expect(id('nav-recovery')).toHaveAttribute('aria-current', 'page')
      await expect(page.locator('main')).toContainText('Synthetic log missing')
      const requests = await page.evaluate(() => window.freshnessFixture.packets)
      assert(requests.length && requests.every(id => id === 'B'))
      await page.evaluate(() => { window.freshnessFixture.sessionBroken = false })
      await click('nav-overview')
      await mode('normal')
      await expect(id('session-warning')).toHaveCount(0)
      await expect(badge).toHaveText('保护中')
    })
    await check('partial_session_labels_without_claiming_a_disconnection', async () => {
      await mode('partial')
      await expect(rail).toHaveText('文件保护中 · 会话仅部分收录')
      await expect(badge).toHaveText('文件保护中')
      await expect(id('session-warning')).toContainText('会话仅部分收录')
      await expect(id('session-warning')).not.toContainText('会话记录未更新')
      await expect(switcher.locator('option:checked')).toContainText('部分会话')
      await expect(page.locator('.project-panel .badge.good, .rail-status-mark.running')).toHaveCount(0)
      await mode('normal')
      await expect(id('session-warning')).toHaveCount(0)
      await expect(badge).toHaveText('保护中')
    })
    await check('pause_explains_boundary_no_extra_capture', async () => {
      await expect(id('protection-toggle')).toHaveAccessibleDescription(/上次成功保存.*保存版本/)
      await click('protection-toggle')
      await expect(id('protection-toggle')).toHaveText('继续保护')
      await expect(page.locator('.project-panel')).toContainText('暂停期间不会自动保存。记录只保留到上次成功保存')
      await click('protection-toggle')
      await expect(id('protection-toggle')).toHaveText('暂停保护')
    })
    await check('confirmed_archive_falls_back_and_clears_only_archived_draft', async () => {
      await click('nav-settings')
      await id('project-archive').last().click()
      await expect(page.locator('dialog')).toContainText('X:\\Fixture\\B\\Cafe')
      await click('confirm-action')
      await expect(switcher).toHaveValue('A')
      await expect(switcher.locator('option')).toHaveCount(1)
      await click('project-unarchive')
      await current('B')
      await expect(id('run-goal')).toHaveValue('')
      await switcher.selectOption('A')
      await expect(id('run-goal')).toHaveValue('Draft for A')
      await click('locale-toggle')
      await expect(page.locator('html')).toHaveAttribute('lang', 'en')
      await expect(id('protection-toggle')).toHaveAccessibleDescription(/Save version first/)
      await mode('fault')
      await expect(badge).toHaveText('Protection unconfirmed')
      await expect(rail).toHaveText('Protection unconfirmed')
      await mode('normal', false)
      await click('retry-state')
      await expect(badge).toHaveText('Protected')
    })
    await check('offline_first_use_source_and_optional_selection_no_agent', async () => {
      const fresh = await open(true)
      const control = key => fresh.getByTestId(key)
      await capture(fresh, 'welcome')
      await control('choose-project').click()
      await expect(control('file-only-source')).toContainText('Codex CLI')
      await expect(control('file-only-source')).toContainText('添加工程')
      await expect(control('protect-start')).toBeEnabled()
      await capture(fresh, 'protect')
      await control('choose-source').click()
      await fresh.locator('dialog select').selectOption(JSON.stringify(['gemini', null]))
      await expect(control('file-only-source')).toContainText('Gemini CLI')
      await control('protect-start').click()
      await expect(fresh.locator('.project-panel')).toContainText('仅保护文件')
      await expect(fresh.locator('.project-panel')).toContainText('Gemini CLI')
      await expect(fresh.locator('.project-switcher option:checked')).toContainText('Gemini CLI')
      await capture(fresh, 'saved')
      await control('locale-toggle').click()
      await expect(fresh.locator('.project-panel')).toContainText('Files only')
      await control('add-project').click()
      await expect(control('file-only-source')).toContainText('Add project')
      await fresh.keyboard.press('Escape')
      await expect(fresh.locator('dialog')).toHaveCount(0)
      assert.deepEqual(await fresh.evaluate(() => window.freshnessFixture.changes), ['protect:B:gemini'])
      assert.equal(await fresh.evaluate(() => window.freshnessFixture.unexpected), 0)
      await fresh.close()
    })
    await check('cleanup_pending_restore_refreshes_history_without_replaying_write', async () => {
      for (const zh of [true, false]) {
        const trial = await open(false)
        const control = key => trial.getByTestId(key)
        if (!zh) {
          await control('locale-toggle').click()
          await expect(trial.locator('html')).toHaveAttribute('lang', 'en')
        }
        await trial.evaluate(() => { window.freshnessFixture.view = 'cleanup' })
        await control('nav-timeline').click()
        await expect(control('snapshot')).toHaveCount(1)
        await control('compare-restore').click()
        await expect(trial.getByRole('checkbox', { name: 'Scratch.txt' })).toBeChecked()
        await control('review-file-write').click()
        await expect(trial.locator('.confirm-files')).toContainText('Scratch.txt')
        await control('confirm-file-write').click()
        await expect(trial.locator('.toast[role=status]')).toContainText(zh
          ? '已写入并备份。临时文件被占用，后续保存已暂停。请关闭占用程序后点「保存版本」。'
          : 'The changes and backup were saved. Close programs holding the files, then choose Save version.')
        await expect(trial.locator('dialog[open]')).toHaveCount(0)
        await expect(trial.locator('.timeline .switch-tabs button[aria-pressed=true]'))
          .toHaveText(zh ? '工程版本 · 3' : 'Versions · 3')
        await expect(control('snapshot')).toHaveCount(3)
        await expect(control('snapshot').nth(0)).toContainText(zh ? '恢复文件后' : 'After restore')
        await expect(control('snapshot').nth(1)).toContainText(zh ? '恢复前备份' : 'Pre-restore backup')
        await control('snapshot').nth(2).click()
        await control('compare-restore').click()
        await expect(trial.locator('dialog[open]')).toContainText(zh ? '没有可应用的文件差异' : 'No applicable differences')
        await expect(control('review-file-write')).toHaveCount(0)
        await expect(control('confirm-file-write')).toHaveCount(0)
        await trial.keyboard.press('Escape')
        await control('nav-overview').click()
        await expect(trial.locator('.project-panel .badge')).toHaveText(zh ? '需要检查' : 'Needs attention')
        await expect(trial.locator('.project-panel [role=alert]')).toContainText(
          zh ? '后续改动尚未保存' : 'Later edits are still unsaved')
        await expect(trial.locator('.history-link strong')).toHaveText('3')
        assert.deepEqual(await trial.evaluate(() => window.freshnessFixture.restores), [
          { project: 'A', snapshot: 'one', paths: ['Scratch.txt'], expected: { 'Scratch.txt': 'f'.repeat(64) }, confirmed: true },
        ])
        assert.equal(await trial.evaluate(() => window.freshnessFixture.unexpected), 0)
        await trial.close()
      }
    })
    await check('only_planned_fixture_actions_and_local_assets', async () => {
      assert.deepEqual(await page.evaluate(() => window.freshnessFixture.changes),
        ['protect:B:codex', 'pause:B', 'resume:B', 'archive:B', 'unarchive:B'])
      assert.equal(await page.evaluate(() => window.freshnessFixture.unexpected), 0)
      assert.equal(errors + report.unexpectedRequests, 0)
    })
    if (preview) process.stderr.write('Preview folder ' + path.basename(preview) + '\n')
    report.status = 'PASS'
  } finally {
    await browser.close()
  }
}

run().catch(error => {
  const line = /ui_freshness\.cjs:(\d+):/.exec(String(error.stack))?.[1]
  if (line) report.line = Number(line)
  report.status = 'FAIL'
  report.failed = stage
  process.exitCode = 1
}).finally(() => {
  report.finished = new Date().toISOString()
  console.log(JSON.stringify(report, null, 2))
})
