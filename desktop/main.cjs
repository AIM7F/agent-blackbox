'use strict'

const { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, nativeImage, screen, session, shell, Tray } = require('electron')
const fs = require('node:fs/promises')
const nativeFS = require('node:fs')
const { spawnSync } = require('node:child_process')
const path = require('node:path')
const { pathToFileURL, fileURLToPath } = require('node:url')
const { ServiceBridge, serviceEnvironment, instanceGuard, quitGuard } = require('./bridge.cjs')
const { windowLayout, followDisplays, trayProjectLabels, trayIndicator, loginStatus, incompletePortable } = require('./display.cjs')

const root = app.getAppPath()
const uiDir = path.join(root, 'out', 'ui')
const entry = pathToFileURL(path.join(uiDir, 'index.html')).href
const icon = app.isPackaged ? path.join(process.resourcesPath, 'icon.png') : path.join(root, 'assets', 'icon.png')
const scopes = new Map()
const lifetime = 10 * 60 * 1000
function grant(purpose, location, project) {
  scopes.set(purpose, { location, project, expires: performance.now() + lifetime })
}
function claim(purpose, location, project) {
  const saved = scopes.get(purpose)
  scopes.delete(purpose)
  if (!saved || !location || location !== saved.location || project !== saved.project ||
      performance.now() >= saved.expires) invalid()
}
const operations = new Set([
  'state', 'pause', 'resume', 'capture', 'edit', 'archive', 'unarchive', 'history',
  'files', 'diff', 'preview', 'restore', 'events', 'add_note', 'unlink_session',
  'resume_session', 'packet', 'team_brief', 'import_packet', 'handoff', 'runs', 'start', 'control',
  'run_history_review', 'run_history_approve',
  'proposals', 'proposal_preview', 'integrate', 'remove_profile', 'acknowledge'
])
let bridge, main, tray, indicator
let language = 'zh'
let trayEnabled = true
let quitting = false
let readyToQuit = false
let restarting = false
let lastFailure = 0
let menuSignature = ''

app.setName('Agent Blackbox')
function configurePortable() {
  if (!app.isPackaged || process.platform !== 'win32') return false
  const resources = process.resourcesPath
  const marker = path.join(resources, 'portable.mode')
  const base = path.resolve(resources, '..', '..', 'UserData')
  if (!nativeFS.lstatSync(marker, { throwIfNoEntry: false })) {
    if (incompletePortable(resources, nativeFS)) throw new Error('incomplete portable extraction')
    return false
  }
  const runtime = path.join(resources, 'runtime')
  const result = spawnSync(path.join(runtime, 'python.exe'), ['-I', '-B', '-m', 'blackbox.portable'], {
    cwd: runtime, env: serviceEnvironment(true), shell: false, windowsHide: true, stdio: 'ignore', timeout: 15000
  })
  if (result.status !== 0) throw new Error('invalid portable layout')
  const scratch = path.join(base, 'Scratch')
  app.setPath('userData', base)
  app.setPath('sessionData', path.join(base, 'Browser'))
  app.setAppLogsPath(path.join(base, 'Logs'))
  app.setPath('crashDumps', path.join(base, 'CrashDumps'))
  app.setPath('temp', scratch)
  process.env.TEMP = process.env.TMP = process.env.TMPDIR = scratch
  return true
}
let portable = false
try { portable = configurePortable() }
catch {
  dialog.showErrorBox('Agent Blackbox',
    '无法打开便携版。请保留原有 UserData，不要覆盖或删除。旧记录请在原电脑上用原 Windows 账户打开。\n' +
    '换电脑或账户后，请将整个 ZIP 重新解压到本机 NTFS 磁盘上的新个人文件夹。\n\n' +
    'The portable app could not open. Keep the original UserData intact. Open old records on the original PC with the original Windows account.\n' +
    'On a new PC or account, extract the full ZIP to a new private folder on a local NTFS drive.')
  app.exit(1)
}
if (!app.isPackaged && process.env.BLACKBOX_TEST_HOME) {
  const base = path.resolve(process.env.BLACKBOX_TEST_HOME)
  app.setPath('userData', base)
}
const data = path.join(app.getPath('userData'), 'Library')
if (process.platform === 'win32') app.setAppUserModelId('local.agentblackbox.desktop')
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
  indicator?.fail()
  if (quitting || exitCheck.pending || restarting) return
  if (Date.now() - lastFailure < 60000) {
    main?.show()
    return
  }
  lastFailure = Date.now()
  restarting = true
  setTimeout(() => {
    restarting = false
    if (!quitting && !exitCheck.pending) launchService()
  }, 800)
}

function launchService() {
  bridge = new ServiceBridge({
    root, data, packaged: app.isPackaged, resources: process.resourcesPath, onStopped: serviceStopped
  })
  bridge.request('state').then(handleState).catch(() => indicator?.fail())
}

function showWindow() {
  if (!main || main.isDestroyed()) return
  if (process.platform === 'darwin' && app.isHidden()) app.show()
  if (main.isMinimized()) main.restore()
  main.show()
  main.focus()
}

let userExit = false, exitUnconfirmed = false, slowShutdown = false, asking = false
async function confirmExit(waiting = false) {
  if (asking || readyToQuit || !main || main.isDestroyed()) return false
  asking = true
  try {
    showWindow()
    const answer = await dialog.showMessageBox(main, {
      type: 'warning', title: 'Agent Blackbox', defaultId: 0, cancelId: 0,
      buttons: [waiting ? translate('继续等待', 'Keep waiting') : translate('返回检查', 'Go back'),
        translate('仍然退出', 'Quit anyway')],
      message: waiting ? translate('本地保存尚未结束。', 'Local changes are still being saved.')
        : translate('未能确认所有工程的最后一次保存。', 'The last save could not be confirmed for every project.'),
      detail: translate('最后的文件或会话变化可能没有记录。退出后本地写入可能仍在完成，请勿立即移动或覆盖记录库。',
        'Recent file or session changes may be missing. Local writes may still be finishing after exit. Do not move or replace the library yet.')
    })
    return answer.response === 1
  } catch { return false }
  finally { asking = false }
}

const exitCheck = quitGuard({
  check: expires => bridge.request('prepare_quit', { confirmed: true, expires }),
  ask: () => confirmExit(),
  leave: unchecked => {
    if (quitting || readyToQuit) return
    userExit = true
    exitUnconfirmed = unchecked
    app.quit()
  }
})

function finishQuit() {
  if (readyToQuit) return
  readyToQuit = true
  indicator = null
  tray?.destroy()
  app.quit()
}

function requestUserQuit() {
  if (readyToQuit) return
  if (!quitting) void exitCheck.request()
  else if (userExit && slowShutdown) {
    void confirmExit(true).then(leave => { if (leave) finishQuit() })
  }
}

function installMacMenu() {
  // A native Quit role calls app.quit() directly, bypassing the last-save
  // check. Use the same explicit request as the tray. Cmd+W still closes
  // the current window and respects the user's background preference.
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: 'Agent Blackbox', submenu: [
      { role: 'about' }, { type: 'separator' },
      { role: 'hide' }, { role: 'hideOthers' }, { role: 'unhide' },
      { type: 'separator' },
      { label: translate('退出 Agent Blackbox', 'Quit Agent Blackbox'), accelerator: 'Command+Q', click: requestUserQuit }
    ] },
    { label: translate('文件', 'File'), submenu: [{ role: 'close' }] },
    { label: translate('编辑', 'Edit'), submenu: [
      { role: 'undo' }, { role: 'redo' }, { type: 'separator' },
      { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'pasteAndMatchStyle' },
      { role: 'delete' }, { role: 'selectAll' }
    ] },
    { role: 'windowMenu', label: translate('窗口', 'Window'), submenu: [
      { role: 'minimize' }, { role: 'zoom' }, { type: 'separator' },
      { label: translate('显示 Agent Blackbox', 'Show Agent Blackbox'), click: showWindow },
      { role: 'front' }
    ] }
  ]))
}

async function trayOperation(project) {
  try {
    await bridge.request(project.active ? 'pause' : 'resume', { project: project.id })
    handleState(await bridge.request('state'))
  } catch (err) {
    indicator?.fail()
    showWindow()
    await dialog.showMessageBox(main, { type: 'warning', message: safeMessage(err) })
  }
}

function handleState(value) {
  value.portable = portable
  Object.assign(value, loginStatus(app, process.platform, portable, loginOptions()))
  if (process.platform !== 'win32') {
    // Preview builds offer offline protection and handoff. Avoid changing
    // stored user permissions while full process supervision awaits validation.
    value.offline_preview = true
    value.blocked_agents = value.agents.map(agent => agent.id)
    for (const project of value.projects) project.session_native = false
  }
  if (quitting || readyToQuit) return value
  if (language !== value.language) {
    language = value.language
    if (process.platform === 'darwin') installMacMenu()
  }
  trayEnabled = value.tray
  const projects = value.projects.filter(p => !p.archived)
  const signature = JSON.stringify([language, trayEnabled, projects.map(p =>
    [p.id, p.active, p.name, p.root, p.agent, !!p.profile, p.profile_label])])
  const changed = menuSignature !== signature
  menuSignature = signature
  if (!trayEnabled) {
    if (!changed) return value
    indicator = null
    tray?.destroy()
    tray = null
    if (!main?.isVisible()) showWindow()
    return value
  }
  if (!tray) {
    tray = new Tray(nativeImage.createFromPath(icon).resize({ width: 20, height: 20 }))
    tray.on('click', showWindow)
    indicator = trayIndicator(text => {
      if (quitting || readyToQuit) return
      // A disappearing native tray must not interrupt service/exit handling.
      try { tray?.setToolTip(text) } catch { /* the window remains available */ }
    })
  }
  // The menu can stay unchanged while a linked session or a file save fails.
  indicator.update(value, main && !main.isDestroyed() && main.isVisible() && !main.isMinimized())
  if (!changed) return value
  const labels = trayProjectLabels(projects)
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: translate('打开 Agent Blackbox', 'Open Agent Blackbox'), click: showWindow },
    { type: 'separator' },
    ...projects.map((p, index) => ({
      label: (p.active ? translate('暂停记录', 'Pause recording') : translate('继续记录', 'Resume recording')) +
        '  ' + labels[index],
      click: () => trayOperation(p)
    })),
    ...(projects.length ? [{ type: 'separator' }] : []),
    { label: translate('完全退出', 'Quit'), click: requestUserQuit }
  ]))
  return value
}

function loginOptions() {
  return { path: process.execPath, args: ['--background'], name: 'AgentBlackbox' }
}

async function changeSettings(fields) {
  if (typeof fields?.autostart !== 'boolean') return handleState(await bridge.request('settings', { fields }))
  const options = loginOptions()
  const previous = loginStatus(app, process.platform, portable, options)
  if (previous.autostart_issue) {
    throw new Error(translate('请在 Windows“启动应用”中检查此应用。', 'Check this app in Windows Startup Apps.'))
  }
  if (!previous.autostart_supported) {
    throw new Error(translate('请在安装版中设置登录启动。', 'Open the installed Windows app to enable launch at sign-in.'))
  }
  try {
    app.setLoginItemSettings({ ...options, openAtLogin: fields.autostart })
    const actual = loginStatus(app, process.platform, portable, options)
    if (!actual.autostart_supported || actual.autostart !== fields.autostart) {
      throw new Error(translate('Windows 未接受启动项变更，请检查启动应用设置。', 'Check Startup Apps in Windows settings.'))
    }
    return handleState(await bridge.request('settings', { fields }))
  } catch (err) {
    app.setLoginItemSettings({ ...options, openAtLogin: previous.autostart })
    throw err
  }
}

async function pick(options) {
  const { canceled, filePaths } = await dialog.showOpenDialog(main, options)
  if (canceled || !filePaths.length) return null
  const location = filePaths[0]
  if (!path.isAbsolute(location) || location.startsWith('\\\\') || location.startsWith('//')) invalid()
  const relative = path.relative(app.getPath('userData'), location)
  if (relative === '' || (!path.isAbsolute(relative) && relative !== '..' && !relative.startsWith('..' + path.sep))) invalid()
  return location
}

async function savePacket({ format, text }) {
  if (!['md', 'json'].includes(format)) invalid()
  const body = await bridge.request('validate_export', { format, text })
  const { canceled, filePath } = await dialog.showSaveDialog(main, {
    title: translate('保存交接材料', 'Save handoff'),
    properties: ['dontAddToRecent'],
    defaultPath: 'Agent-Blackbox-' + new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19) + '.' + format,
    filters: [{ name: format === 'json' ? 'Agent Blackbox' : 'Markdown', extensions: [format] }]
  })
  if (canceled || !filePath) return false
  if (path.extname(filePath).toLowerCase() !== '.' + format || filePath.startsWith('\\\\')) invalid()
  const relative = path.relative(app.getPath('userData'), filePath)
  if (!path.isAbsolute(relative) && relative !== '..' && !relative.startsWith('..' + path.sep)) {
    throw new Error(translate('请将交接文件保存在应用数据目录以外。', 'Save the handoff outside the application data folder.'))
  }
  if (format === 'json' && body !== text) invalid()
  // The native chooser supplies the path. Check current project and profile
  // boundaries again in the service just before publishing the handoff.
  return bridge.request('write_export', { file: filePath, format, text: body, confirmed: true })
}

async function dispatch(method, params) {
  if (!params || typeof params !== 'object' || Array.isArray(params)) invalid()
  if (process.platform !== 'win32' && (
    ['start', 'handoff', 'resume_session', 'run_history_approve', 'integrate'].includes(method) ||
    (method === 'control' && !['stop', 'pause'].includes(params.action)) ||
    (method === 'settings' && params.fields && Object.hasOwn(params.fields, 'blocked_agents'))
  )) invalid()
  switch (method) {
    case 'forget_selection':
      scopes.delete(params.purpose)
      return null
    case 'choose_folder': {
      const purpose = params.purpose ?? 'project'
      if (purpose !== 'project' && purpose !== 'profile') invalid()
      const location = await pick({ properties: ['openDirectory', 'createDirectory', 'dontAddToRecent'] })
      if (location) grant(purpose, location)
      return location
    }
    case 'rescue_preview': {
      scopes.delete('rescue')
      const parent = await pick({ properties: ['openDirectory', 'dontAddToRecent'],
        title: translate('选择保存副本的位置', 'Choose a folder for the recovered copy') })
      if (!parent) return null
      const {project, snapshot} = params
      const result = await bridge.request(method, {project, snapshot, parent})
      if (typeof result?.proof !== 'string' || !result.proof || result.snapshot !== snapshot) invalid()
      grant('rescue', result.proof, project)
      return result
    }
    case 'rescue_save': {
      const {project, snapshot, proof, confirmed} = params
      claim('rescue', proof, project)
      return bridge.request(method, {project, snapshot, proof, confirmed})
    }
    case 'choose_session': {
      scopes.delete('session')
      const defaultPath = await bridge.request('session_directory', { project: params.project })
      const log = await pick({
        defaultPath, properties: ['openFile', 'dontAddToRecent'],
        filters: [{ name: translate('会话日志', 'Session log'), extensions: ['jsonl', 'json'] }]
      })
      if (log) grant('session', log, params.project)
      return log
    }
    case 'link_session':
      claim('session', params.log, params.project)
      return bridge.request(method, params)
    case 'unlink_session':
      scopes.delete('session')
      return bridge.request(method, params)
    case 'protect':
    case 'add_profile': {
      const chosen = method === 'protect' ? params.root : params.profile
      claim(method === 'protect' ? 'project' : 'profile', chosen)
      return bridge.request(method, params)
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
  if (process.platform === 'darwin') installMacMenu()
  else Menu.setApplicationMenu(null)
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
    ...windowLayout(screen.getPrimaryDisplay()), show: false,
    title: 'Agent Blackbox', backgroundColor: '#f7f8f5', icon,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'), nodeIntegration: false, contextIsolation: true,
      sandbox: true, webSecurity: true, webviewTag: false, devTools: !app.isPackaged
    }
  })
  followDisplays(main, screen)
  // Hide and minimize can suspend renderer polling. Do not query the service
  // or replay a cached count on show. The next state reply updates the tip.
  main.on('hide', () => indicator?.hide())
  main.on('minimize', () => indicator?.hide())
  main.on('unresponsive', () => indicator?.fail())
  main.webContents.on('render-process-gone', () => indicator?.fail())
  main.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  // The app menu omits browser controls. Keep familiar zoom shortcuts available
  // without exposing reload or navigation to a different page.
  main.webContents.on('before-input-event', (event, key) => {
    if (key.type !== 'keyDown' || !(key.control || key.meta) || key.alt) return
    const direction = ['+', '='].includes(key.key) ? 1 : key.key === '-' ? -1 : key.key === '0' ? 0 : null
    if (direction === null) return
    event.preventDefault()
    const next = Math.round(main.webContents.getZoomFactor() * 10) + direction
    main.webContents.setZoomFactor(direction ? Math.max(8, Math.min(15, next)) / 10 : 1)
  })
  main.webContents.on('did-start-navigation', () => scopes.clear())
  main.webContents.on('will-navigate', event => event.preventDefault())
  main.webContents.on('will-attach-webview', event => event.preventDefault())
  main.on('close', event => {
    if (readyToQuit || !bridge) return
    event.preventDefault()
    if (!quitting && trayEnabled && tray) main.hide()
    else requestUserQuit()
  })
  main.on('closed', () => { main = null; if (!quitting) app.quit() })
  main.once('ready-to-show', () => {
    if (!activation.ready() && (!process.argv.includes('--background') || !tray || !trayEnabled)) showWindow()
  })
  ipcMain.handle('blackbox:request', async (event, method, params) => {
    if (!main || event.sender !== main.webContents || event.senderFrame !== main.webContents.mainFrame ||
        event.senderFrame.url !== entry) return { ok: false, message: 'Unavailable' }
    try { return { ok: true, result: await dispatch(method, params) } }
    catch (error) {
      if (method === 'state' || method === 'settings') indicator?.fail()
      return { ok: false, message: safeMessage(error) }
    }
  })
  launchService()
  main.loadFile(path.join(uiDir, 'index.html'))
}

const activation = instanceGuard({
  show: showWindow,
  warn: () => {
    if (quitting || !main || main.isDestroyed()) return
    return dialog.showMessageBox(main, {
      type: 'warning', title: 'Agent Blackbox',
      message: translate('此窗口仍使用原本的代理和环境。请从托盘完全退出后再打开，以使用新环境。',
        'This window still uses its original proxy and environment. Quit from the system tray and reopen to use the new environment.')
    })
  }
})
if (!app.requestSingleInstanceLock(activation.data)) {
  app.quit()
} else {
  app.on('second-instance', (_event, _argv, _cwd, data) => {
    if (!quitting) activation.activate(data)
  })
  app.on('activate', showWindow)
  app.on('before-quit', event => {
    if (readyToQuit || !bridge) return
    event.preventDefault()
    if (quitting) return
    quitting = true
    const timeout = setTimeout(() => {
      if (userExit) {
        // Do not kill the child or replay a timed-out request. An explicit
        // choice to leave need not wait forever for a blocked filesystem.
        slowShutdown = true
        if (exitUnconfirmed) finishQuit()
        else requestUserQuit()
        return
      }
      if (!readyToQuit && main && !main.isDestroyed()) {
        showWindow()
        void dialog.showMessageBox(main, {
          type: 'info', title: 'Agent Blackbox',
          message: translate('正在完成本地保存，请稍候。请勿强制结束正在写入文件的程序。',
            'Finishing a local save. Please wait for the write to finish before closing.')
        })
      }
    }, exitUnconfirmed ? 5000 : 20000)
    // The child cancels only its owned worker processes. A normal exit waits
    // for any in-flight protected file transaction before releasing the lock.
    bridge.shutdown().finally(() => {
      clearTimeout(timeout)
      finishQuit()
    })
  })
  app.whenReady().then(initialize)
}
