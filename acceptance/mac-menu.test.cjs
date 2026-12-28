'use strict'

// node --test acceptance/mac-menu.test.cjs
// Exercise the actual main-process wiring in memory. No Electron, child,
// filesystem access by the app, real clipboard, native window or user profile.
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const { test } = require('node:test')
const { Script } = require('node:vm')
const { quitGuard } = require('../desktop/bridge.cjs')

const source = new Script(readFileSync(path.join(__dirname, '../desktop/main.cjs'), 'utf8'))
const tick = () => new Promise(resolve => setImmediate(resolve))
const noop = () => {}

async function fixture(platform = 'darwin', tray = true) {
  const state = { language: 'zh', tray, agents: [], projects: [] }
  const trace = []
  const host = { state, trace, menus: [], unconfirmed: 0, answer: 0 }
  const app = host.app = Object.assign(new EventEmitter(), {
    isPackaged: false, setName: noop, setAppUserModelId: noop,
    getAppPath: () => '/sample', getPath: () => '/sandbox',
    commandLine: { appendSwitch: noop }, requestSingleInstanceLock: () => true,
    whenReady: async () => {}, isHidden: () => host.hidden,
    show() { host.hidden = false; trace.push('unhide') },
    quit() {
      let allowed = true
      app.emit('before-quit', { preventDefault() { allowed = false } })
      if (allowed) trace.push('exit')
    },
  })
  class BrowserWindow extends EventEmitter {
    constructor() {
      super()
      host.window = this
      this.webContents = Object.assign(new EventEmitter(), { setWindowOpenHandler: noop })
    }
    loadFile() { this.emit('ready-to-show') }
    isDestroyed() { return false }
    isMinimized() { return host.minimized }
    isVisible() { return !host.hidden }
    restore() { host.minimized = false; trace.push('restore') }
    show() { trace.push('show') }
    focus() { trace.push('focus') }
    hide() { trace.push('hide'); this.emit('hide') }
    close() { this.emit('close', { preventDefault: () => trace.push('prevent') }) }
  }
  class Tray extends EventEmitter {
    setContextMenu(items) { host.tray = items }
    setToolTip() {}
    destroy() { trace.push('tray destroyed') }
  }
  class ServiceBridge {
    async request(method, params) {
      if (method === 'state') return structuredClone(state)
      if (method !== 'prepare_quit' || !params.confirmed) return assert.fail('Unexpected service request')
      trace.push('check')
      return { checked: 1, unconfirmed: host.unconfirmed }
    }
    async shutdown() { trace.push('shutdown') }
  }
  const electron = {
    app, BrowserWindow, Tray, screen: { getPrimaryDisplay: noop },
    dialog: { async showMessageBox() { trace.push('ask'); return { response: host.answer } } },
    session: { defaultSession: { setPermissionRequestHandler: noop, setPermissionCheckHandler: noop,
      webRequest: { onBeforeRequest: noop } } },
    nativeImage: { createFromPath: () => ({ resize: noop }) },
    Menu: { buildFromTemplate: items => items, setApplicationMenu: menu => host.menus.push(menu) },
    ipcMain: { handle(_key, dispatch) { host.dispatch = dispatch } },
  }
  const modules = {
    electron, 'node:path': path.posix, 'node:url': { pathToFileURL: name => ({ href: 'file://' + name }) },
    'node:fs': {}, 'node:fs/promises': {}, 'node:child_process': {},
    './bridge.cjs': { ServiceBridge, quitGuard, instanceGuard: () => ({ ready: () => false }) },
    './display.cjs': { windowLayout: noop, followDisplays: noop, loginStatus: noop,
      trayProjectLabels: () => [], trayIndicator: () => ({ update: noop, hide: noop, fail: noop }) },
  }
  source.runInNewContext({
    __dirname: '/sample/desktop', process: { env: {}, argv: [], platform },
    require(name) { assert(Object.hasOwn(modules, name)); return modules[name] },
    setTimeout: noop, clearTimeout: noop,
  })
  await tick()
  trace.length = 0
  host.refresh = async language => {
    state.language = language
    const sender = host.window.webContents
    sender.mainFrame = { url: 'file:///sample/out/ui/index.html' }
    const reply = await host.dispatch({ sender, senderFrame: sender.mainFrame }, 'state', {})
    assert.equal(reply.ok, true)
    return reply.result
  }
  return host
}

const items = host => host.menus.at(-1).flatMap(menu => menu.submenu)
const quit = host => items(host).find(item => item.accelerator === 'Command+Q')

test('Mac has standard editing roles, a single guarded Cmd+Q and no browser navigation', async () => {
  const host = await fixture()
  const roles = items(host).filter(item => item.role).map(item => item.role)
  for (const role of ['undo', 'redo', 'cut', 'copy', 'paste', 'pasteAndMatchStyle', 'selectAll', 'close', 'hide', 'minimize']) {
    assert(roles.includes(role), role)
  }
  assert(!roles.some(role => ['quit', 'reload', 'forceReload', 'toggleDevTools', 'recentDocuments'].includes(role)))
  assert.equal(items(host).filter(item => item.accelerator === 'Command+Q').length, 1)
  assert.equal(quit(host).click, host.tray.at(-1).click)
  assert.equal(quit(host).label, '退出 Agent Blackbox')
  assert.equal((await host.refresh('en')).offline_preview, true)
  assert.equal(quit(host).label, 'Quit Agent Blackbox')
  await host.refresh('en')
  assert.equal(host.menus.length, 2)
})

test('Mac close-to-tray, Dock activation and Window menu reopen the original window', async () => {
  const host = await fixture()
  host.window.close()
  assert.deepEqual(host.trace, ['prevent', 'hide'])
  host.hidden = host.minimized = true
  host.app.emit('activate')
  assert.deepEqual(host.trace.splice(2), ['unhide', 'restore', 'show', 'focus'])
  items(host).find(item => item.label === '显示 Agent Blackbox').click()
  assert.deepEqual(host.trace.slice(2), ['show', 'focus'])
})

test('Cmd+Q can be cancelled and repeated attempts share one check, then close gracefully', async () => {
  const host = await fixture()
  host.unconfirmed = 1
  quit(host).click()
  host.tray.at(-1).click()
  await tick()
  assert.deepEqual(host.trace, ['check', 'show', 'focus', 'ask'])
  host.trace.length = 0
  host.unconfirmed = 0
  quit(host).click()
  await tick()
  assert.deepEqual(host.trace, ['check', 'shutdown', 'tray destroyed', 'exit'])
})

test('Mac with tray disabled checks close, while generic shutdown does not authorize a final scan', async () => {
  const close = await fixture('darwin', false)
  close.window.close()
  await tick()
  assert.deepEqual(close.trace, ['prevent', 'check', 'shutdown', 'exit'])
  const system = await fixture()
  system.app.quit()
  await tick()
  assert.deepEqual(system.trace, ['shutdown', 'tray destroyed', 'exit'])
})

test('Windows and Linux retain the original menu and close-to-tray behavior', async () => {
  for (const platform of ['win32', 'linux']) {
    const host = await fixture(platform)
    await host.refresh('en')
    assert.deepEqual(host.menus, [null])
    host.window.close()
    assert.deepEqual(host.trace, ['prevent', 'hide'])
  }
})
