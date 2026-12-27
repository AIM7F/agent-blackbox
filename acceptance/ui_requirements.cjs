'use strict'

// After building out/ui, run node acceptance/ui_requirements.cjs.
// Local renderer only. Neither the scheduler nor any provider is started.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')
const { chromium } = require('playwright')
const { expect } = require('@playwright/test')

const report = { format: 'agent-blackbox.renderer-requirements.v1', status: 'FAIL',
  fixture: 'synthetic read-only IPC', liveProvider: false, checks: [], unexpectedRequests: 0, unexpectedIpc: 0 }
const stamp = '2026-01-01T12:00:00Z'
const project = {
  id: 'sample', name: 'Duration', root: 'X:\\Synthetic\\Duration', active: true,
  agent: 'codex', profile_label: 'Default', profile: null, snapshots: 1, events: 0,
  last_saved: stamp, last_checked: stamp, latest: null, error: null,
  goal: '', notes: '', architecture: '', constraints: '', next_steps: '',
  session_linked: false, session_native: false, session_partial: false, session_error: null,
}
const state = {
  projects: [project], language: 'en', version: 'fixture', blocked_agents: ['claude'],
  portable: false, tray: true, autostart: false, agy_guard: false, interrupted: false,
  storage_warning: null, data_dir: 'X:\\Synthetic\\Library',
  agents: ['codex', 'antigravity'].map(id => ({ id, name: id, available: true, path: null })),
  profiles: ['codex', 'antigravity'].map(id => ({ id, profile: null, label: 'Default' })),
}
function sample() {
  const goals = ['Format durations', 'Reject negative input']
  const paths = ['duration_tool.py', 'tests/test_duration_tool.py']
  return {
    id: 'synthetic', goal: goals.join('. '), status: 'ready', at: stamp, updated: stamp,
    detail: '', conflicts: [], changes: 2, authorized: state.profiles,
    plan: { handoff: false, requirements: goals.map((objective, i) => ({
      id: 'R' + (i + 1), objective, owners: ['implementation', 'tests'], checked_by: 'review', source: 'request',
    })) },
    tasks: ['implementation', 'tests', 'review'].map((id, i) => ({
      id, title: id, agent: i ? 'codex' : 'antigravity', label: i ? 'Local QA' : 'Default',
      status: 'done', attempt: 1, detail: '', depends: i === 2 ? ['implementation', 'tests'] : [],
      files: paths[i] ? [paths[i]] : [],
    })),
    review: { verdict: 'approve', tests: 'passed', reviewed_files: paths, reason: '',
      test_receipt: { runner: 'unittest', executed: 5, binding: 'listed', matched_files: [paths[1]] } },
  }
}

async function run() {
  const origin = 'https://requirements.invalid/'
  const ui = path.resolve(__dirname, '..', 'out', 'ui')
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8')
  const assets = new Map([[origin, { body: html, contentType: 'text/html; charset=utf-8' }]])
  for (const [, file, ext] of html.matchAll(/(?:src|href)="\.\/assets\/([\w.-]+\.(js|css))"/g)) {
    assets.set(origin + 'assets/' + file, { body: fs.readFileSync(path.join(ui, 'assets', file)),
      contentType: ext === 'js' ? 'text/javascript' : 'text/css' })
  }
  assert(assets.size >= 3)
  report.ui_sha256 = Object.fromEntries([...assets].map(([url, file]) => [
    url.slice(origin.length) || 'index.html', createHash('sha256').update(file.body).digest('hex'),
  ]))
  const browser = await chromium.launch({
    ...(fs.existsSync(chromium.executablePath()) ? { executablePath: chromium.executablePath() } : { channel: 'chrome' }),
    headless: true, chromiumSandbox: true,
    args: ['--disable-background-networking', '--disable-sync', '--disable-component-update',
      '--host-resolver-rules=MAP * ~NOTFOUND', '--disable-gpu'],
  })
  try {
    report.browser = browser.version()
    const context = await browser.newContext({ offline: true, serviceWorkers: 'block', acceptDownloads: false,
      viewport: { width: 620, height: 460 }, reducedMotion: 'reduce' })
    await context.route('**/*', route => {
      const asset = assets.get(route.request().url())
      if (asset && route.request().method() === 'GET') return route.fulfill(asset)
      report.unexpectedRequests++
      return route.abort('blockedbyclient')
    })
    await context.routeWebSocket('**/*', socket => { report.unexpectedRequests++; return socket.close() })
    const page = await context.newPage()
    let current, errors = 0
    page.setDefaultTimeout(6000)
    page.on('pageerror', () => { errors++ })
    await page.exposeFunction('fixture', (method, args) => {
      if (method === 'state') return state
      if (method === 'runs' && args.project === project.id && args.paged) {
        return { items: [current], total: 1, busy_id: null, busy_offset: null }
      }
      report.unexpectedIpc++
      throw new Error('Unexpected operation')
    })
    await page.addInitScript(() => { window.blackbox = { invoke: window.fixture } })
    const list = page.getByTestId('run-requirements')
    const evidence = page.getByTestId('run-requirement-evidence')
    const items = list.getByRole('listitem')
    async function open(row, language = 'en') {
      current = row
      state.language = language
      await page.goto(origin)
      await page.locator('.run-panel').waitFor()
    }
    async function expand() {
      await expect(evidence).toHaveCount(0)
      await list.locator('summary').click()
      await expect(evidence).toBeVisible()
      assert(await list.evaluate(el => el.scrollWidth <= el.clientWidth + 1))
    }

    await open(sample())
    await expect(list.locator('summary')).toHaveText('Requirements checklist · 2')
    await expand()
    await expect(list).toContainText('From the original request')
    await expect(items).toHaveCount(2)
    for (const item of await items.all()) {
      await expect(item).toContainText('Item verification unknown')
      await expect(item).not.toContainText(/passed|approved|unittest/i)
    }
    for (const value of ['Implement · Antigravity CLI', 'Write tests · Codex CLI · Local QA',
      'Independent review · Codex CLI · Local QA', 'duration_tool.py', 'tests/test_duration_tool.py', 'unittest · 5']) {
      await expect(evidence).toContainText(value)
    }
    await list.locator('summary').click()
    await expect(evidence).toHaveCount(0)
    report.checks.push('collapsed-until-requested-and-no-item-level-pass')

    await expect(page.getByTestId('review-run')).toBeVisible()
    project.active = false
    await open(sample())
    await expect(page.getByText('Resume project protection before reviewing changes or continuing the run.')).toBeVisible()
    await expect(page.getByTestId('review-run')).toHaveCount(0)
    await expand()
    await expect(evidence).toContainText('unittest · 5')
    project.active = true
    await open(sample())
    await expect(page.getByTestId('review-run')).toBeVisible()
    report.checks.push('pause-retains-evidence-but-blocks-merge-preview')

    const unmatched = sample()
    unmatched.review.test_receipt.matched_files = ['unrelated-file.py']
    await open(unmatched)
    await expand()
    await expect(evidence).toContainText('Test-to-file evidence unknown')
    await expect(list).not.toContainText('unrelated-file.py')
    report.checks.push('unmatched-receipt-not-shown')

    const narrow = sample()
    narrow.plan.scope = 'tests'
    narrow.plan.requirements = narrow.plan.requirements.map(r => ({...r, owners:['tests']}))
    narrow.tasks.shift()
    narrow.tasks[0].files = ['tests/regression.test.js']
    narrow.review.test_receipt = { runner:'node', executed:2, binding:'listed', matched_files:narrow.tasks[0].files }
    await open(narrow)
    await expand()
    await expect(evidence).toContainText('node · 2')
    await expect(evidence).toContainText('tests/regression.test.js')
    await expect(evidence).not.toContainText('Implement ·')
    report.checks.push('narrow-test-run-matches-node-evidence-without-an-invented-author')

    const note = 'Synthetic handoff <em>note</em>'
    const handoff = sample()
    handoff.status = 'paused'
    handoff.goal = 'Continue the reviewed handoff'
    handoff.plan.handoff = true
    handoff.plan.requirements = [{ ...handoff.plan.requirements[0], objective: note, source: 'handoff_reference' }]
    handoff.tasks[0].status = 'manual'
    handoff.tasks[1].needs_assignment = true
    handoff.tasks[2].status = 'queued'
    handoff.review = undefined
    await open(handoff, 'zh')
    await expand()
    await expect(list).toContainText('交接线索 · 尚未核实')
    await expect(items).toContainText(note)
    await expect(items.locator('em')).toHaveCount(0)
    for (const value of ['人工接管', '待指派', '文件变更未知', '测试与文件的对应关系未知']) {
      await expect(evidence).toContainText(value)
    }
    report.checks.push('handoff-source-plain-text-and-current-assignments')

    const blocked = sample()
    blocked.status = 'review'
    blocked.review = {verdict:'unverified', tests:'unverified', reviewed_files:[], reason:'Unverified'}
    blocked.tasks[2].evidence = [{kind:'error', exit_code:-1, text:'launch setup: 1223'}]
    for (const lang of ['zh', 'en']) {
      await open(blocked, lang)
      await expect(page.locator('[data-testid="review-setup-cancelled"]')).toContainText(
        lang === 'zh' ? '只重试审查' : 'retry just the review')
      await expect(page.locator('[data-testid="review-again"]')).toBeVisible()
    }
    blocked.tasks[2].evidence[0].text = 'Test number 1223'
    await open(blocked)
    await expect(page.locator('[data-testid="review-setup-cancelled"]')).toHaveCount(0)
    report.checks.push('cancelled-setup-only-for-corresponding-failed-tool')

    const forged = sample()
    forged.plan.requirements[0].objective = note
    for (const row of [{...handoff, needs_history_review:true}, {...handoff, status:'integrated'},
      {...handoff, status:'committing'}, {...handoff, pending_save:true}, forged,
      {...sample(), plan:undefined}, {...sample(), plan:{requirements:[]}}, {...sample(), plan:{requirements:[null]}}]) {
      await open(row)
      await expect(list).toHaveCount(0)
      await expect(page.locator('.run-panel')).not.toContainText(note)
    }
    report.checks.push('no-unapproved-history-or-unsupported-plans')
    await context.close()
    assert.equal(errors + report.unexpectedIpc + report.unexpectedRequests, 0)
    report.status = 'PASS'
  } finally {
    await browser.close()
  }
}
run().catch(error => {
  report.status = 'FAIL'
  report.error = error.name
  report.line = Number(/ui_requirements\.cjs:(\d+):/.exec(error.stack || '')?.[1]) || null
  process.exitCode = 1
}).finally(() => process.stdout.write(JSON.stringify(report) + '\n'))
