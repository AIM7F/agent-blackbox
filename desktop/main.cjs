'use strict'

const { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, nativeImage, session, shell, Tray } = require('electron')
const fs = require('node:fs/promises')
const path = require('node:path')
const { pathToFileURL, fileURLToPath } = require('node:url')
const crypto = require('node:crypto')
const { ServiceBridge } = require('./bridge.cjs')

const root = app.getAppPath()
const uiDir = path.join(root, 'out', 'ui')
const entry = pathToFileURL(path.join(uiDir, 'index.html')).href
const icon = app.isPackaged ? path.join(process.resourcesPath, 'icon.png') : path.join(root, 'assets', 'icon.png')
const scopes = new Set()
const selectedLogs = new Map()
const operations = new Set([
  'state', 'pause', 'resume', 'capture', 'edit', 'archive', 'unarchive', 'history',
  'files', 'diff', 'preview', 'restore', 'events', 'add_note', 'unlink_session',
  'resume_session', 'packet', 'import_packet', 'handoff', 'runs', 'start', 'control',
  'proposals', 'proposal_preview', 'integrate', 'remove_profile', 'acknowledge'
])
let bridge, main, tray
let language = 'zh'
let trayEnabled = true
let quitting = false
let readyToQuit = false
let restarting = false
let lastFailure = 0
let menuSignature = ''

app.setName('Agent Blackbox')
if (!app.isPackaged && process.env.BLACKBOX_TEST_HOME) {
  const base = path.resolve(process.env.BLACKBOX_TEST_HOME)
  app.setPath('userData', base)
}
const data = path.join(app.getPath('userData'), 'Library')
app.setAppUserModelId('local.agentblackbox.desktop')
app.commandLine.appendSwitch('disable-background-networking')
app.commandLine.appendSwitch('disable-component-update')

function translate(zh, en) { return language === 'zh' ? zh : en }
function invalid() { throw new Error(translate('请重新选择文件或文件夹。', 'Choose the file or folder again.')) }
function safeMessage(err) {
  // Do not relay native paths, stack traces or raw operating system errors.
  if (!err || typeof err.message !== 'string' || err.code || err.message.length > 380) {
    return translate('操作未完成，请检查文件位置和可用空间。', 'Check the file location and available storage, then try again.')
  }
  return err.message
}

function serviceStopped() {
  if (quitting || restarting) return
  if (Date.now() - lastFailure < 60000) {
    main?.show()
    return
  }
  lastFailure = Date.now()
  restarting = true
  setTimeout(() => {
    restarting = false
    if (!quitting) launchService()
  }, 800)
}

function launchService() {
  bridge = new ServiceBridge({
    root, data, packaged: app.isPackaged, resources: process.resourcesPath, onStopped: serviceStopped
  })
  bridge.request('state').then(handleState).catch(() => {})
}

function showWindow() {
  if (!main || main.isDestroyed()) return
  if (main.isMinimized()) main.restore()
  main.show()
  main.focus()
}

async function trayOperation(project) {
  try {
    await bridge.request(project.active ? 'pause' : 'resume', { project: project.id })
    handleState(await bridge.request('state'))
  } catch (err) {
    showWindow()
    await dialog.showMessageBox(main, { type: 'warning', message: safeMessage(err) })
  }
}

function handleState(value) {
  language = value.language
  trayEnabled = value.tray
  const projects = value.projects.filter(p => !p.archived)
  const signature = JSON.stringify([language, trayEnabled, projects.map(p => [p.id, p.active, p.error, p.name])])
  if (menuSignature === signature) return value
  menuSignature = signature
  if (!trayEnabled) {
    tray?.destroy()
    tray = null
    if (!main?.isVisible()) showWindow()
    return value
  }
  if (!tray) {
    tray = new Tray(nativeImage.createFromPath(icon).resize({ width: 20, height: 20 }))
    tray.on('click', showWindow)
  }
  const active = projects.filter(p => p.active && !p.error).length
  tray.setToolTip('Agent Blackbox · ' + translate('保护中的工程 ', 'Projects protected ') + active)
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: translate('打开 Agent Blackbox', 'Open Agent Blackbox'), click: showWindow },
    { type: 'separator' },
    ...projects.map(p => ({
      label: (p.active ? translate('暂停保护', 'Pause') : translate('继续保护', 'Resume')) +
        '  ' + p.name.replaceAll('&', '&&') + ' · ' + p.agent + (p.profile ? ' · ' + p.profile_label : ''),
      click: () => trayOperation(p)
    })),
    ...(projects.length ? [{ type: 'separator' }] : []),
    { label: translate('完全退出', 'Quit'), click: () => app.quit() }
  ]))
  return value
}

function loginOptions() {
  return { path: process.execPath, args: ['--background'], name: 'AgentBlackbox' }
}

async function changeSettings(fields) {
  if (typeof fields?.autostart !== 'boolean') return handleState(await bridge.request('settings', { fields }))
  if (!app.isPackaged || process.platform !== 'win32') {
    throw new Error(translate('请在安装版中设置登录启动。', 'Open the installed Windows app to enable launch at sign-in.'))
  }
  const options = loginOptions()
  const previous = app.getLoginItemSettings(options).openAtLogin
  try {
    app.setLoginItemSettings({ ...options, openAtLogin: fields.autostart })
    if (app.getLoginItemSettings(options).openAtLogin !== fields.autostart) {
      throw new Error(translate('Windows 未接受启动项变更，请检查启动应用设置。', 'Check Startup Apps in Windows settings.'))
    }
    return handleState(await bridge.request('settings', { fields }))
  } catch (err) {
    app.setLoginItemSettings({ ...options, openAtLogin: previous })
    throw err
  }
}

async function pick(options) {
  const { canceled, filePaths } = await dialog.showOpenDialog(main, options)
  if (canceled || !filePaths.length) return null
  const location = filePaths[0]
  if (!path.isAbsolute(location) || location.startsWith('\\\\') || location.startsWith('//')) invalid()
  return location
}

async function savePacket({ format, text }) {
  if (!['md', 'json'].includes(format)) invalid()
  const body = await bridge.request('validate_export', { format, text })
  const { canceled, filePath } = await dialog.showSaveDialog(main, {
    title: translate('保存交接材料', 'Save handoff'),
    defaultPath: 'Agent-Blackbox-' + new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19) + '.' + format,
    filters: [{ name: format === 'json' ? 'Agent Blackbox' : 'Markdown', extensions: [format] }]
  })
  if (canceled || !filePath) return false
  if (path.extname(filePath).toLowerCase() !== '.' + format || filePath.startsWith('\\\\')) invalid()
  // An export must never replace an existing project file. Write and fsync a
  // private sibling, then link it into place with fail-if-exists semantics.
  const temporary = path.join(path.dirname(filePath), '.blackbox-export-' + crypto.randomUUID())
  const handle = await fs.open(temporary, 'wx', 0o600)
  try {
    try {
      await handle.writeFile(body, 'utf8')
      await handle.sync()
    } finally { await handle.close() }
    await fs.link(temporary, filePath)
  } catch (error) {
    if (error.code === 'EEXIST') throw new Error(translate('文件已存在，请使用新名称。', 'Choose a new name to keep the existing file.'))
    throw error
  } finally { await fs.unlink(temporary).catch(() => {}) }
  return true
}

async function dispatch(method, params) {
  if (!params || typeof params !== 'object' || Array.isArray(params)) invalid()
  switch (method) {
    case 'choose_folder': {
      const location = await pick({ properties: ['openDirectory', 'createDirectory', 'dontAddToRecent'] })
      if (location) scopes.add(location)
      return location
    }
    case 'choose_session': {
      const defaultPath = await bridge.request('session_directory', { project: params.project })
      const log = await pick({
        defaultPath, properties: ['openFile', 'dontAddToRecent'],
        filters: [{ name: translate('会话日志', 'Session log'), extensions: ['jsonl', 'json'] }]
      })
      if (log) selectedLogs.set(params.project, log)
      return log
    }
    case 'link_session':
      if (!params.log || selectedLogs.get(params.project) !== params.log) invalid()
      return bridge.request(method, params)
    case 'protect':
    case 'add_profile': {
      const chosen = method === 'protect' ? params.root : params.profile
      if (!scopes.has(chosen)) invalid()
      const result = await bridge.request(method, params)
      scopes.delete(chosen)
      return result
    }
    case 'settings':
      return changeSettings(params.fields)
    case 'choose_packet': {
      const file = await pick({
        properties: ['openFile', 'dontAddToRecent'], filters: [{ name: 'Agent Blackbox', extensions: ['json'] }]
      })
      if (!file) return null
      return bridge.request('inspect_file', { file, language: params.language })
    }
    case 'save_packet':
      return savePacket(params)
    case 'copy':
      clipboard.writeText(await bridge.request('validate_export', { format: 'md', text: params.text }))
      return null
    case 'open_workspace':
    case 'show_project': {
      const folder = await bridge.request(method === 'show_project' ? 'project_path' : 'workspace_path', params)
      if (typeof folder !== 'string' || !(await fs.lstat(folder)).isDirectory()) invalid()
      if (await shell.openPath(folder)) invalid()
      return null
    }
    default:
      if (!operations.has(method)) invalid()
      const result = await bridge.request(method, params)
      if (method === 'state') return handleState(result)
      return result
  }
}

function initialize() {
  Menu.setApplicationMenu(null)
  session.defaultSession.setPermissionRequestHandler((_wc, _perm, callback) => callback(false))
  session.defaultSession.setPermissionCheckHandler(() => false)
  session.defaultSession.webRequest.onBeforeRequest((details, callback) => {
    try {
      const url = new URL(details.url)
      if (url.protocol === 'data:' && details.resourceType === 'image') return callback({})
      const local = url.protocol === 'file:' && !url.hostname && fileURLToPath(url).startsWith(uiDir + path.sep)
      callback({ cancel: !local })
    } catch { callback({ cancel: true }) }
  })
  main = new BrowserWindow({
    width: 1190, height: 806, minWidth: 930, minHeight: 640, useContentSize: true, show: false,
    title: 'Agent Blackbox', backgroundColor: '#f7f8f5', icon,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'), nodeIntegration: false, contextIsolation: true,
      sandbox: true, webSecurity: true, webviewTag: false, devTools: !app.isPackaged
    }
  })
  main.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  // Native browser menu is hidden. Keep familiar zoom shortcuts available
  // without exposing reload or navigation to a different page.
  main.webContents.on('before-input-event', (event, key) => {
    if (key.type !== 'keyDown' || !(key.control || key.meta) || key.alt) return
    const direction = ['+', '='].includes(key.key) ? 1 : key.key === '-' ? -1 : key.key === '0' ? 0 : null
    if (direction === null) return
    event.preventDefault()
    const next = Math.round(main.webContents.getZoomFactor() * 10) + direction
    main.webContents.setZoomFactor(direction ? Math.max(8, Math.min(15, next)) / 10 : 1)
  })
  main.webContents.on('will-navigate', event => event.preventDefault())
  main.webContents.on('will-attach-webview', event => event.preventDefault())
  main.on('close', event => {
    if (!quitting && trayEnabled && tray) { event.preventDefault(); main.hide() }
  })
  main.on('closed', () => { main = null; if (!quitting) app.quit() })
  main.once('ready-to-show', () => {
    if (!process.argv.includes('--background') || !tray || !trayEnabled) showWindow()
  })
  ipcMain.handle('blackbox:request', async (event, method, params) => {
    if (!main || event.sender !== main.webContents || event.senderFrame !== main.webContents.mainFrame ||
        event.senderFrame.url !== entry) return { ok: false, message: 'Unavailable' }
    try { return { ok: true, result: await dispatch(method, params) } }
    catch (error) { return { ok: false, message: safeMessage(error) } }
  })
  launchService()
  main.loadFile(path.join(uiDir, 'index.html'))
}

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', showWindow)
  app.on('activate', showWindow)
  app.on('before-quit', event => {
    if (readyToQuit || !bridge) return
    event.preventDefault()
    if (quitting) return
    quitting = true
    // The child cancels only its owned worker processes. A normal exit waits
    // for any in-flight protected file transaction before releasing the lock.
    bridge.shutdown().finally(() => {
      readyToQuit = true
      tray?.destroy()
      app.quit()
    })
  })
  app.whenReady().then(initialize)
}
