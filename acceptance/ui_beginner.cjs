'use strict'

// node acceptance/ui_beginner.cjs [--tree <built checkout> --version <version> --bundle <sha256>]
// The real local renderer talks only to this in-memory fixture. It cannot
// open a real picker, write project files, link a real log or launch an agent.
const assert = require('node:assert/strict')
const { createHash } = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')
const { parseArgs } = require('node:util')
const { chromium } = require('playwright')
const { expect } = require('@playwright/test')

const report = {
  format: 'agent-blackbox.renderer-beginner.v1', status: 'FAIL', started: new Date().toISOString(),
  fixture: 'synthetic IPC, single-use picker grants', checks: [], failures: [],
  unexpectedRequests: 0, unexpectedIpc: 0, liveProvider: false,
}
let stage = 'verify_assets'
const stamp = '2026-01-01T12:00:00Z'
const paths = { project: 'X:\\Fixture\\Cafe', profile: 'X:\\Fixture\\Profile', session: 'X:\\Fixture\\session.jsonl' }
const providers = ['codex', 'claude', 'gemini', 'antigravity']
const state = {
  projects: [], agents: providers.map(id => ({ id, name: id, available: false, path: null })),
  profiles: providers.map(id => ({ id, label: 'Default', profile: null })),
  language: 'zh', blocked_agents: ['claude', 'antigravity'], portable: true, tray: true,
  storage_warning: null, data_dir: 'X:\\Fixture\\Library', autostart: false, interrupted: false, agy_guard: false,
}
const versions = [{ id: 'empty', at: stamp, reason: 'initial', files: 0, changes: 0, git: {},
  skipped: 2, skipped_reasons: { too_large: 1, sensitive_content: 1 }, paths: [] }]
const project = {
  id: 'cafe', name: 'Cafe', root: paths.project, active: true, agent: 'codex', profile_label: 'Default',
  profile: null, goal: '', notes: '', constraints: '', architecture: '', next_steps: '',
  session_linked: false, session_native: false, session_partial: false, session_error: null,
  last_saved: stamp, last_checked: stamp, latest: versions[0], snapshots: 1, events: 0, error: null,
}
const changes = [
  { path: 'Menu.md', kind: 'added', before: null, after: 'saved' },
  { path: 'Hours.md', kind: 'modified', before: 'current', after: 'old' },
  { path: 'Today.md', kind: 'deleted', before: 'new', after: null },
]
const grants = new Map(), calls = [], stale = []
const rejected = new Set(['project', 'profile', 'session', 'resume', 'capture'])
let cancelPicker = false, holdPicker, releaseProtect, releasePause
const sent = op => calls.filter(c => c.op === op)
const denied = '这次保存没有完成。请检查可用空间。'
function pick(purpose, owner) {
  if (purpose === 'session') grants.delete(purpose)
  if (cancelPicker) { cancelPicker = false; return null }
  grants.set(purpose, { location: paths[purpose], owner })
  return paths[purpose]
}
// Mirror desktop/main.cjs: claim consumes the grant BEFORE the service runs,
// including when the service then refuses an otherwise authorized request.
function claim(purpose, location, owner) {
  const previous = grants.get(purpose)
  grants.delete(purpose)
  if (!previous || previous.location !== location || previous.owner !== owner) {
    stale.push(purpose)
    throw new Error('请重新选择文件或文件夹。')
  }
  if (rejected.delete(purpose)) throw new Error(denied)
}
async function synthetic(op, p) {
  if (op === 'state') return state
  if (op === 'runs') return { items: [], total: 0, busy_id: null, busy_offset: null }
  calls.push({ op, ...p })
  if (!p.project || p.project === project.id) switch (op) {
    case 'choose_folder':
      if (holdPicker) {
        const pending = holdPicker
        holdPicker = null
        await new Promise(resolve => { pending.release = resolve })
      }
      return pick(p.purpose)
    case 'choose_session': return pick('session', p.project)
    case 'forget_selection': grants.delete(p.purpose); return null
    case 'protect':
      claim('project', p.root)
      await new Promise(resolve => { releaseProtect = resolve })
      state.projects = [project]
      return project
    case 'add_profile': {
      claim('profile', p.profile)
      const entry = { id: p.agent, profile: p.profile, label: p.label }
      state.profiles.push(entry)
      return entry
    }
    case 'link_session':
      claim('session', p.log, p.project)
      project.session_linked = true
      return project
    case 'pause':
      await new Promise(resolve => { releasePause = resolve })
      project.active = false
      return project
    case 'resume':
      if (rejected.delete('resume')) throw new Error('工程目录暂时不可用。')
      project.active = true
      return project
    case 'capture': {
      if (rejected.delete('capture')) throw new Error('SYNTHETIC_WRITE_ERROR')
      const saved = { id: 'record', at: stamp, reason: 'manual', files: 2, changes: 2, git: {},
        skipped: 0, paths: ['Menu.md', 'Hours.md'] }
      versions.unshift(saved)
      project.latest = saved
      project.snapshots = versions.length
      return saved
    }
    case 'history': return versions.slice(p.offset, p.offset + p.limit)
    case 'packet': {
      const packet = { format: 'agent-blackbox.continuity', version: '1.0', target: p.target, runs: [], extensions: {} }
      return { markdown: '# 咖啡店\n\n恢复菜单', json: JSON.stringify(packet), packet }
    }
    case 'diff': return changes
    case 'preview': {
      const item = changes.find(c => c.path === p.path)
      if (!item) break
      return { before: item.before, after: item.after, before_hash: item.before, after_hash: item.after }
    }
  }
  report.unexpectedIpc++
  throw new Error('Unexpected synthetic operation')
}

async function run() {
  const { values } = parseArgs({ options: {
    tree: { type: 'string' }, version: { type: 'string' }, bundle: { type: 'string' },
  } })
  const tree = path.resolve(values.tree || path.join(__dirname, '..'))
  const pkg = JSON.parse(fs.readFileSync(path.join(tree, 'package.json'), 'utf8'))
  assert.equal(pkg.name, 'agent-blackbox-desktop')
  assert.match(pkg.version, /^\d+\.\d+\.\d+$/)
  if (values.version) assert.equal(pkg.version, values.version)
  state.version = report.source_version = pkg.version
  const origin = 'https://beginner.invalid/'
  const ui = path.join(tree, 'out', 'ui')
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
  if (values.bundle) assert.deepEqual(Object.keys(report.ui_sha256).filter(k => k.endsWith('.js'))
    .map(k => report.ui_sha256[k]), [values.bundle.toLowerCase()])
  stage = 'open_offline_renderer'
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
    await page.exposeFunction('fixture', synthetic)
    await page.addInitScript(() => { window.blackbox = { invoke: window.fixture } })
    await page.goto(origin)
    const id = key => page.getByTestId(key)
    const click = key => id(key).click()
    const modal = page.locator('dialog[open]')
    const button = (name, root = page) => root.getByRole('button', { name, exact: true })
    const close = async () => { await page.keyboard.press('Escape'); await expect(modal).toHaveCount(0) }
    const check = async (name, test) => { stage = name; await test(); report.checks.push(name) }
    // Keep exercising the other independent paths on a build with an old,
    // enabled submit button. Any replay remains a failing result.
    async function singleUse(purpose, submit, choose, operation) {
      stage = purpose + '_consumed_grant_requires_reselection'
      await expect(modal).toContainText(denied)
      assert.equal(grants.has(purpose), false)
      const before = sent(operation).length
      const reselect = id(purpose + '-reselect')
      if (await submit.isVisible() && await submit.isEnabled()) {
        await submit.click()
        await expect(modal).toContainText('请重新选择文件或文件夹')
        assert.equal(stale.at(-1), purpose)
        report.failures.push(stage)
        await choose()
      } else {
        await expect(modal).not.toContainText(paths[purpose])
        await expect(reselect).toBeEnabled()
        cancelPicker = true
        await reselect.click()
        await expect(reselect).toBeEnabled()
        assert.equal(cancelPicker, false)
        assert.equal(grants.has(purpose), false)
        await reselect.click()
        await expect(modal).toContainText(paths[purpose])
        await expect(submit).toBeEnabled()
        assert.equal(sent(operation).length, before)
        report.checks.push(stage)
      }
    }

    await check('welcome_picker_cancel_and_modal_change_cancel', async () => {
      await expect(page.locator('.welcome')).toContainText('未安装编程代理也可以保护文件')
      cancelPicker = true
      await click('choose-project')
      await expect.poll(() => cancelPicker).toBe(false)
      await expect(modal).toHaveCount(0)
      await click('choose-project')
      await expect(modal).toContainText(paths.project)
      cancelPicker = true
      const picking = holdPicker = {}
      await button('更换', modal).click()
      await expect.poll(() => typeof picking.release).toBe('function')
      await expect(id('protection-progress')).toBeEmpty()
      await expect(id('protect-start')).toBeDisabled()
      picking.release()
      await expect(id('protect-start')).toBeEnabled()
      await expect(modal).toContainText(paths.project)
      await button('取消', modal).click()
      await expect.poll(() => grants.size).toBe(0)
      assert.equal(sent('protect').length, 0)
    })
    await click('choose-project')
    await click('protect-start')
    await singleUse('project', id('protect-start'), () => button('更换', modal).click(), 'protect')
    await check('initial_save_reports_progress_only_after_confirmed_selection', async () => {
      const before = sent('protect').length
      await expect(id('protection-progress')).toBeEmpty()
      await expect(id('protect-start')).toHaveText('开始保护')
      await click('protect-start')
      await expect.poll(() => typeof releaseProtect).toBe('function')
      await expect(id('protection-progress')).toHaveAttribute('role', 'status')
      await expect(id('protection-progress')).toHaveText('正在保存第一个版本…')
      await expect(id('protection-progress')).toBeInViewport()
      await expect(id('protect-start')).toBeDisabled()
      await page.keyboard.press('Escape')
      await expect(id('protection-progress')).toBeVisible()
      assert.equal(sent('protect').length, before + 1)
      releaseProtect()
      await expect(modal).toHaveCount(0)
    })
    await check('fresh_project_selection_and_empty_coverage', async () => {
      await expect(id('empty-coverage')).toContainText('没有可恢复的文件')
      await expect(page.locator('.project-panel .badge')).toContainText('未保存文件')
      await button('查看保护范围').click()
      await expect(id('rescue-copy')).toBeDisabled()
      await expect(button('浏览全部文件')).toBeDisabled()
      await page.locator('.skip-summary summary').click()
      await expect(page.locator('.skip-summary')).toContainText('单个文件过大')
      await expect(page.locator('.skip-summary')).toContainText('检测到疑似敏感内容')
      assert.equal(sent('protect').at(-1).root, paths.project)
      await click('nav-overview')
    })
    await check('pause_double_click_and_denied_resume', async () => {
      await id('protection-toggle').dblclick()
      await expect.poll(() => typeof releasePause).toBe('function')
      await expect(id('protection-toggle')).toBeDisabled()
      await expect(id('manual-save')).toBeDisabled()
      assert.equal(sent('pause').length, 1)
      releasePause()
      await expect(id('protection-toggle')).toHaveText('继续保护')
      await expect(page.locator('.project-panel')).toContainText('暂停期间不会自动保存')
      await click('protection-toggle')
      await expect(page.getByRole('alert')).toContainText('工程目录暂时不可用')
      await expect(id('protection-toggle')).toHaveText('继续保护')
      await click('protection-toggle')
      await expect(id('protection-toggle')).toHaveText('暂停保护')
      await expect(page.getByRole('alert')).toHaveCount(0)
      assert.equal(sent('resume').length, 2)
    })
    await check('failed_save_does_not_claim_success_then_first_covered_version', async () => {
      await click('manual-save')
      await expect(page.getByRole('alert')).toContainText('这次操作没有完成')
      await expect(page.locator('body')).not.toContainText('SYNTHETIC_WRITE_ERROR')
      await expect(id('empty-coverage')).toBeVisible()
      await expect(page.locator('.toast')).not.toContainText('已保存新版本')
      await click('manual-save')
      await expect(page.locator('.toast')).toContainText('已保存新版本')
      await expect(id('empty-coverage')).toHaveCount(0)
      await expect(page.locator('.project-panel .badge')).toHaveText('保护中')
    })
    await check('recovery_to_restore_review_with_delete_then_escape', async () => {
      await click('quick-recover')
      await button('从历史版本恢复文件').click()
      await expect(id('snapshot')).toHaveCount(2)
      await click('compare-restore')
      await click('review-file-write')
      await expect(modal).toContainText(paths.project)
      await expect(modal).toContainText('新建 1 项，替换 1 项，删除 1 项')
      await expect(modal).toContainText('安全备份')
      await expect(id('confirm-file-write')).toHaveText('备份并恢复')
      await close()
      assert.equal(sent('restore').length, 0)
    })
    await check('deselect_all_reselect_one_back_and_close_without_writing', async () => {
      await click('compare-restore')
      await modal.getByRole('checkbox', { name: /选择全部文件/ }).uncheck()
      await expect(id('review-file-write')).toBeDisabled()
      const menu = modal.getByRole('checkbox', { name: 'Menu.md', exact: true })
      await menu.check()
      await click('review-file-write')
      await expect(modal).toContainText('新建 1 项，替换 0 项，删除 0 项')
      await expect(modal.locator('.confirm-files')).toContainText('Menu.md')
      await button('返回比较', modal).click()
      await expect(menu).toBeChecked()
      await expect(modal.locator('.change-item input:checked')).toHaveCount(1)
      await button('关闭', modal).first().click()
      await expect(modal).toHaveCount(0)
      assert.equal(sent('restore').length, 0)
    })
    await click('nav-recovery')
    await click('link-session')
    await click('confirm-action')
    await singleUse('session', id('confirm-action'), async () => { await close(); await click('link-session') }, 'link_session')
    await check('fresh_session_consent_can_still_be_cancelled', async () => {
      const before = sent('link_session').length
      await expect(modal).toContainText(paths.session)
      await close()
      await expect.poll(() => grants.size).toBe(0)
      assert.equal(sent('link_session').length, before)
      await click('link-session')
      await click('confirm-action')
      await expect(button('取消关联')).toBeVisible()
      assert.equal(sent('link_session').at(-1).project, project.id)
      assert.equal(sent('link_session').at(-1).confirmed, true)
    })
    await click('nav-settings')
    await page.locator('.settings-details summary').click()
    await button('添加独立环境').click()
    await modal.getByRole('textbox').fill('Practice')
    await button('选择配置目录', modal).click()
    const add = button('添加', modal)
    await add.click()
    await singleUse('profile', add, () => button('选择配置目录', modal).click(), 'add_profile')
    await check('fresh_profile_selection_keeps_label_and_requires_add', async () => {
      await expect(modal.getByRole('textbox')).toHaveValue('Practice')
      await add.click()
      await expect(modal).toHaveCount(0)
      await expect(page.locator('.settings-details')).toContainText('Practice')
      assert.equal(sent('add_profile').at(-1).profile, paths.profile)
      assert.equal(grants.size, 0)
    })
    await check('compact_navigation_exposes_issues_in_other_projects', async () => {
      const size = page.viewportSize()
      const refresh = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
      const switcher = page.getByRole('combobox', { name: '切换工程', exact: true })
      const status = page.locator('#project-status')
      await page.setViewportSize({ width: 520, height: 320 })
      await expect(status).not.toBeVisible()
      state.projects = [project,
        { ...project, id: 'moved', root: 'X:\\Other\\Cafe', error: 'Synthetic missing folder' },
        { ...project, id: 'empty', root: 'X:\\Empty\\Cafe', latest: versions.at(-1) },
        { ...project, id: 'inactive', root: 'X:\\Paused\\Cafe', latest: versions.at(-1), active: false },
        { ...project, id: 'archived', root: 'X:\\Archive\\Cafe', error: 'Synthetic error', archived: true },
      ]
      await refresh()
      await expect(status).toHaveText('2 个工程需检查')
      await expect(status).toBeInViewport({ ratio: 1 })
      await expect(switcher).toHaveAccessibleDescription('2 个工程需检查')
      await expect(switcher.locator('option:checked')).not.toContainText('需检查')
      await expect(switcher.locator('option[value=moved]')).toContainText('需检查')
      await expect(switcher.locator('option[value=empty]')).toContainText('需检查')
      await expect(switcher.locator('option[value=inactive]')).not.toContainText('需检查')
      await expect(switcher.locator('option[value=archived]')).toHaveCount(0)
      await expect(id('nav-settings')).toBeInViewport({ ratio: 1 })
      state.projects = [project]
      await refresh()
      await expect(status).not.toBeVisible()
      await expect(switcher).not.toHaveAttribute('aria-describedby')
      await page.setViewportSize(size)
    })
    await check('no_provider_restore_or_unplanned_actions', async () => {
      assert.equal(errors + report.unexpectedIpc + report.unexpectedRequests, 0)
      for (const op of ['restore', 'start', 'handoff', 'resume_session', 'copy']) assert.equal(sent(op).length, 0)
    })
    if (report.failures.length || stale.length) process.exitCode = 1
    else report.status = 'PASS'
  } finally {
    report.rejected_replays = stale
    await browser.close()
  }
}
run().catch(error => {
  report.failed = stage
  report.line = Number(/ui_beginner\.cjs:(\d+):/.exec(error.stack || '')?.[1]) || null
  process.exitCode = 1
}).finally(() => {
  report.finished = new Date().toISOString()
  console.log(JSON.stringify(report, null, 2))
})
