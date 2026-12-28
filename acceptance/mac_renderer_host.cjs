'use strict'

// Entry point is mac_renderer_host.py. All edits are in its disposable workspace.
const fs = require('node:fs')
const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const path = require('node:path')
const readline = require('node:readline')
const { _electron: electron, expect } = require('@playwright/test')
const { once } = require('node:events')
const report = {
  schema: 'agent-blackbox.mac-renderer-host.v1',
  scope: 'Archived UI and service on host. Emulated picker, IPC and preview policy. No macOS execution.',
  offline: true, unexpectedRequests: 0, unexpectedIpc: 0, pageErrors: 0, checks: []
}
let stage = 'setup'
const local = name => path.join(process.cwd(), name)
assert(process.env.ABX_TEST_PYTHON)
assert.equal(fs.statSync('.agent-blackbox-native-smoke').size, 32)
const project = local('Cafe')
const menu = path.join(project, 'Menu.txt')
const hours = path.join(project, 'Hours.txt')
const text = file => fs.readFileSync(file, 'utf8')
const base = 'https://preview.invalid/'
const assets = new Map()
for (const name of ['guide.html', 'out/ui/index.html', ...fs.readdirSync('out/ui/assets').map(n => 'out/ui/assets/' + n)]) {
  const item = name.replace('out/ui/', '').replace('index.html', '')
  const type = name.endsWith('.css') ? 'text/css' : name.endsWith('.js') ? 'text/javascript' : 'text/html'
  assets.set(base + item, { body: fs.readFileSync(name), contentType: type + '; charset=utf-8' })
}
const add = check => report.checks.push(check)
async function handbook(newPage) {
  stage = 'manual'
  const page = await newPage()
  page.on('pageerror', () => report.pageErrors++)
  page.setDefaultTimeout(6000)
  await page.goto(base + 'guide.html')
  for (const [width, height] of [[390, 844], [1280, 830]]) {
    await page.setViewportSize({ width, height })
    const info = await page.evaluate(async () => {
      await Promise.all([...document.images].map(i => i.decode()))
      return {
        width: document.documentElement.scrollWidth, images: document.images.length,
        targets: [...document.links].map(a => a.hash).filter(h => h && document.getElementById(h.slice(1)))
      }
    })
    assert(info.width <= width && info.images === 2 && info.targets.length >= 7)
    await page.locator('a[href="#english"]').click()
    await expect(page.locator('#english')).toBeInViewport()
    await page.locator('a[href="#top"]').click()
    await expect(page.locator('#top')).toBeInViewport()
    add('guide_' + width + '_images_navigation_no_overflow')
  }
  await page.close()
}
async function exercise(newPage) {
  stage = 'service'
  fs.mkdirSync(project)
  fs.writeFileSync(menu, 'Tea 5\n', { flag: 'wx' })
  fs.writeFileSync(hours, '9\n', { flag: 'wx' })
  const env = { ...process.env, PATH: local('empty-bin') }
  delete env.ABX_TEST_PYTHON
  const service = spawn(process.env.ABX_TEST_PYTHON,
    ['-E', '-s', '-B', '-S', '-u', '-m', 'blackbox', '--data', local('library')],
    { stdio: ['pipe', 'pipe', 'ignore'], env, cwd: local('runtime'), windowsHide: true })
  const stopped = once(service, 'exit')
  const lines = readline.createInterface({ input: service.stdout, crlfDelay: Infinity })[Symbol.asyncIterator]()
  let queue = Promise.resolve(), serial = 0, picked = false, writes = 0
  const methods = new Set(['state', 'protect', 'capture', 'pause', 'resume', 'history', 'events', 'diff',
    'preview', 'files', 'restore', 'packet', 'runs', 'team_brief'])
  function send(method, params = {}) {
    const action = queue.then(async () => {
      const id = ++serial
      service.stdin.write(JSON.stringify({ id, method, params }) + '\n')
      const { value, done } = await lines.next()
      assert(!done && value.length < 1024 * 1024)
      const reply = JSON.parse(value)
      assert.equal(reply.id, id)
      if (reply.error) throw Error(method + ' returned ' + reply.error.code)
      return reply.result
    })
    queue = action.catch(() => {})
    return action
  }
  async function invoke(method, params = {}) {
    if (method === 'choose_folder' && params.purpose === 'project') { picked = true; return project }
    if (method === 'forget_selection') { picked = false; return null }
    if (!methods.has(method)) { report.unexpectedIpc++; throw Error('Denied ' + method) }
    if (method === 'protect') {
      assert(picked && params.root === project && !params.profile && !params.log)
      picked = false
    }
    if (method === 'restore') {
      assert.deepEqual(params.paths, ['Menu.txt'])
      assert.equal(params.confirmed, true)
      writes++
    }
    const result = await send(method, params)
    if (method === 'state') {
      result.offline_preview = true
      result.blocked_agents = result.agents.map(a => a.id)
      for (const p of result.projects) p.session_native = false
    }
    return result
  }
  try {
    stage = 'protect'
    const page = await newPage()
    page.setDefaultTimeout(7000)
    page.on('pageerror', () => report.pageErrors++)
    await page.exposeFunction('hostService', invoke)
    await page.addInitScript(() => { window.blackbox = { invoke: window.hostService } })
    await page.goto(base)
    const id = key => page.getByTestId(key)
    const click = key => id(key).click()
    const modal = page.locator('dialog[open]')
    await click('choose-project')
    await expect(modal).toContainText('Cafe')
    await click('protect-start')
    await expect(id('manual-save')).toBeEnabled({ timeout: 10000 })
    await expect(id('quick-handoff')).toContainText('准备交接材料')
    const initial = (await send('state')).projects[0]
    assert(initial.active && initial.latest.files === 2 && initial.snapshots === 1)
    add('protect_two_files')
    stage = 'change_project'
    fs.renameSync(menu, local('outside-project.txt'))
    fs.writeFileSync(hours, '10\n')
    await click('manual-save')
    await expect.poll(async () => (await send('state')).projects[0].snapshots).toBeGreaterThan(1)
    await click('quick-recover')
    await page.getByRole('button', { name: '从历史版本恢复文件', exact: true }).click()
    await expect(id('snapshot').nth(1)).toBeVisible()
    await id('snapshot').last().click()
    add('timeline_old_version')
    stage = 'selective_review'
    async function selectOnlyMenu() {
      await click('compare-restore')
      await modal.getByRole('checkbox', { name: /选择全部文件/ }).uncheck()
      await expect(id('review-file-write')).toBeDisabled()
      await modal.getByRole('checkbox', { name: 'Menu.txt', exact: true }).check()
      await click('review-file-write')
      await expect(id('confirm-file-write')).toHaveText('备份并恢复')
      await expect(modal.locator('.confirm-files')).toContainText('Menu.txt')
      await expect(modal.locator('.confirm-files')).not.toContainText('Hours.txt')
    }
    await selectOnlyMenu()
    await page.keyboard.press('Escape')
    await expect(modal).toHaveCount(0)
    assert.equal(writes, 0)
    assert(!fs.existsSync(menu) && text(hours) === '10\n')
    add('cancel_without_writes')
    stage = 'restore'
    await selectOnlyMenu()
    await click('confirm-file-write')
    await expect(modal).toHaveCount(0, { timeout: 10000 })
    assert.equal(writes, 1)
    assert(text(menu) === 'Tea 5\n' && text(hours) === '10\n' && text(local('outside-project.txt')) === 'Tea 5\n')
    const history = await send('history', { project: initial.id, saved: true })
    assert(history.some(row => row.reason === 'before-restore') && history.some(row => row.reason === 'restore'))
    add('restore_menu_keep_changed_hours_and_backup')
    stage = 'handoff'
    await click('nav-overview')
    await click('quick-handoff')
    await expect(id('packet-save-md')).toBeEnabled()
    await expect(id('handoff-start')).toHaveCount(0)
    await expect(id('resume-session')).toHaveCount(0)
    add('offline_handoff_no_agent_controls')
    await page.close()
    assert.equal(await send('shutdown'), true)
    service.stdin.end()
    const [code] = await stopped
    assert.equal(code, 0)
    add('clean_shutdown')
  } finally {
    if (service.exitCode === null && service.signalCode === null) service.kill()
    await stopped
  }
}
async function run() {
  if (process.platform === 'win32') process.env.PATH = path.join(process.env.SYSTEMROOT, 'System32')
  // Use the locked, locally installed Electron test executable and a disposable,
  // hidden window. Never attach to the user's browser or Blackbox instance.
  fs.writeFileSync('window.cjs', "const {app} = require('electron'); app.enableSandbox(); " +
    "app.on('window-all-closed', event => event?.preventDefault()); app.whenReady()", { flag: 'wx' })
  const browser = await electron.launch({ executablePath: require('electron'), cwd: process.cwd(),
    timeout: 15000, args: [local('window.cjs'), '--user-data-dir=' + local('test-profile'),
      '--disable-background-networking', '--disable-gpu', '--disable-extensions',
      '--disable-sync', '--disable-component-update', '--host-resolver-rules=MAP * ~NOTFOUND'] })
  try {
    report.electron = await browser.evaluate(() => process.versions.electron)
    const ctx = browser.context()
    await ctx.setOffline(true)
    async function newPage() {
      const created = browser.waitForEvent('window', { timeout: 10000 })
      await browser.evaluate(async ({ app, BrowserWindow }) => {
        await app.whenReady()
        const win = new BrowserWindow({ show: false, width: 1060, height: 730,
          webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false } })
        win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
        await win.loadURL('about:blank')
      })
      const page = await created
      await page.emulateMedia({ reducedMotion: 'reduce' })
      return page
    }
    await ctx.route('**/*', route => {
      const asset = assets.get(route.request().url())
      if (asset && route.request().method() === 'GET') return route.fulfill(asset)
      report.unexpectedRequests++
      return route.abort('blockedbyclient')
    })
    await ctx.routeWebSocket('**/*', socket => { report.unexpectedRequests++; return socket.close() })
    await handbook(newPage)
    await exercise(newPage)
    assert.equal(report.unexpectedRequests + report.unexpectedIpc + report.pageErrors, 0)
    process.stdout.write(JSON.stringify({ ...report, result: 'PASS' }) + '\n')
  } finally { await browser.close() }
}
run().catch(error => {
  console.error('Stage', stage, report, error.stack?.split('\n')
    .filter(line => !line.includes('<launching>')).slice(0, 16).map(line => line.slice(0, 160)).join('\n'))
  process.exitCode = 1
})
