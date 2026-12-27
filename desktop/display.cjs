'use strict'

// Electron reports work areas and outer window bounds in device-independent
// pixels. Applying the display scale factor again would shrink the window twice.
const path = require('node:path')
const clamp = (number, low, high) => Math.min(Math.max(number, low), high)
const usable = box => box && [box.x, box.y, box.width, box.height].every(Number.isFinite) &&
  box.width >= 1 && box.height >= 1

function windowLayout(display, previous) {
  const area = [display?.workArea, display?.bounds].find(usable)
  // A session without an active display can briefly report an empty work area.
  if (!area) return null
  const minWidth = Math.min(area.width, 930)
  const minHeight = Math.min(area.height, 640)
  const old = usable(previous) ? previous : null
  const width = clamp(old?.width ?? 1190, minWidth, area.width)
  const height = clamp(old?.height ?? 806, minHeight, area.height)
  const overlaps = old && old.x < area.x + area.width && old.x + old.width > area.x &&
    old.y < area.y + area.height && old.y + old.height > area.y
  const x = overlaps ? clamp(old.x, area.x, area.x + area.width - width) : area.x + Math.floor((area.width - width) / 2)
  const y = overlaps ? clamp(old.y, area.y, area.y + area.height - height) : area.y + Math.floor((area.height - height) / 2)
  return { x, y, width, height, minWidth, minHeight }
}

function followDisplays(window, screen) {
  let currentDisplay
  let timer
  function fit(onlyIfMoved = false) {
    if (window.isDestroyed() || window.isMinimized() || window.isMaximized() || window.isFullScreen()) return
    const previous = window.getBounds()
    const display = screen.getDisplayMatching(previous)
    if (onlyIfMoved && currentDisplay === display.id) return
    const layout = windowLayout(display, previous)
    if (!layout) return
    currentDisplay = display.id
    const { minWidth, minHeight, ...bounds } = layout
    const [w, h] = window.getMinimumSize()
    if (w !== minWidth || h !== minHeight) window.setMinimumSize(minWidth, minHeight)
    if (Object.keys(bounds).some(key => bounds[key] !== previous[key])) window.setBounds(bounds)
  }
  // Preserve normal dragging. Refit on a screen transition or when the OS
  // changes the usable area, never change the user's page zoom.
  function moved() {
    clearTimeout(timer)
    timer = setTimeout(() => fit(true), 160)
  }
  function finishedMoving() {
    clearTimeout(timer)
    fit(true)
  }
  const refresh = () => fit()
  const screenEvents = ['display-metrics-changed', 'display-removed', 'display-added']
  const windowEvents = ['show', 'restore', 'unmaximize', 'leave-full-screen']
  for (const event of screenEvents) screen.on(event, refresh)
  for (const event of windowEvents) window.on(event, refresh)
  window.on('move', moved)
  window.on('moved', finishedMoving)
  window.once('closed', () => {
    clearTimeout(timer)
    window.removeListener('move', moved)
    window.removeListener('moved', finishedMoving)
    for (const event of screenEvents) screen.removeListener(event, refresh)
    for (const event of windowEvents) window.removeListener(event, refresh)
  })
  fit()
}

const label = text => text.replace(/[\x00-\x1f\u202a-\u202e\u2066-\u2069]/g, ' ').replaceAll('&', '&&')
const folded = text => text.normalize('NFC').toLowerCase()

function trayProjectLabels(projects) {
  // Show only as much parent context as needed when names repeat. The selected
  // project ID stays bound to its menu action, independent of this display text.
  const rows = projects.map(project => {
    const paths = /^[A-Za-z]:[\\/]/.test(project.root) ? path.win32 : path.posix
    const parent = paths.dirname(project.root)
    const root = paths.parse(parent).root
    const parts = parent.slice(root.length).split(paths.sep).filter(Boolean)
    return {
      name: folded(project.name), parent, depth: parts.length,
      suffix: count => root + (parts.length > count ? '…' + paths.sep : '') + parts.slice(-count).join(paths.sep),
    }
  })
  return projects.map((p, index) => {
    const row = rows[index]
    const fields = [p.name]
    const peers = rows.filter(other => other !== row && other.name === row.name)
    if (peers.length) {
      let depth = 1
      while (depth < row.depth && peers.some(other =>
        other.parent !== row.parent && folded(other.suffix(depth)) === folded(row.suffix(depth)))) depth++
      fields.push(row.suffix(depth))
    }
    fields.push(p.agent)
    if (p.profile) fields.push(p.profile_label)
    return label(fields.join(' · '))
  })
}

// A tray icon can outlive renderer polling. Retain no counts to replay on
// restore. Only an existing, successful foreground state response supplies them.
function trayIndicator(write) {
  let language = 'zh', needsCheck = false, previous = ''
  const t = (zh, en) => language === 'zh' ? zh : en
  function render(message) {
    const text = 'Agent Blackbox · ' + message
    if (text !== previous) {
      write(text)
      previous = text
    }
  }
  function hide() {
    render(needsCheck
      ? t('保护状态待确认，请打开核对', 'Protection status unconfirmed. Open to check.')
      : t('打开查看最新保护状态', 'Open to check protection status'))
  }
  function fail() {
    needsCheck = true
    hide()
  }
  return {
    update(state, visible) {
      language = state.language
      if (state.interrupted || state.storage_warning) return fail()
      const current = state.projects.filter(p => !p.archived)
      const active = current.filter(p => p.active)
      const recorded = active.filter(p => !p.error && !p.session_error && !p.session_partial &&
        p.last_saved && Number.isSafeInteger(p.latest?.files) && p.latest.files > 0).length
      const pending = active.length - recorded
      needsCheck = pending > 0
      if (!visible) return hide()
      const parts = [t('上次检查', 'Last check')]
      if (recorded) parts.push(t(recorded + ' 项记录中', recorded + ' recording'))
      if (pending) parts.push(t(pending + ' 项待核对', pending + (pending === 1 ? ' needs review' : ' need review')))
      if (current.length > active.length) {
        parts.push(t('暂停的工程记录至上次保存', 'Paused projects are covered through the last save'))
      }
      if (!current.length) parts.push(t('没有正在记录的工程', 'No active projects'))
      render(parts.join(' · '))
    },
    hide, fail
  }
}

function loginStatus(app, platform, portable, options) {
  const unsupported = { autostart_supported: false, autostart: false }
  if (platform !== 'win32' || portable || !app.isPackaged) return unsupported
  // Never infer that the startup entry is still active from the local database.
  const unavailable = { ...unsupported, autostart_issue: true }
  try {
    const status = app.getLoginItemSettings(options)
    if (typeof status.openAtLogin !== 'boolean') return unavailable
    if (status.openAtLogin && (status.executableWillLaunchAtLogin === false ||
        status.launchItems?.some(item => item.name === options.name && item.enabled === false))) return unavailable
    return { autostart_supported: true, autostart: status.openAtLogin }
  } catch { return unavailable }
}

// Read only the official ZIP's first line, never the body of another readme.
function incompletePortable(resources, fs) {
  const app = path.win32.dirname(resources)
  if (path.win32.basename(app).toLowerCase() !== 'app') return false
  const base = path.win32.dirname(app)
  if (fs.lstatSync(path.win32.join(base, 'UserData', '.agent-blackbox-owner'), { throwIfNoEntry: false })) return true
  const readme = path.win32.join(base, 'Readme.txt')
  const info = fs.lstatSync(readme, { throwIfNoEntry: false })
  if (!info?.isFile() || info.isSymbolicLink()) return false
  const signature = Buffer.from('Agent Blackbox · Windows x64')
  const header = Buffer.alloc(signature.length + 2)
  const fd = fs.openSync(readme, 'r')
  try {
    const count = fs.readSync(fd, header, 0, header.length, 0)
    return count >= signature.length && header.subarray(0, signature.length).equals(signature) &&
      (count === signature.length || header[signature.length] === 10 ||
        (header[signature.length] === 13 && header[signature.length + 1] === 10))
  } finally { fs.closeSync(fd) }
}

module.exports = { windowLayout, followDisplays, trayProjectLabels, trayIndicator, loginStatus, incompletePortable }
