'use strict'

const { spawn } = require('node:child_process')
const { createHash } = require('node:crypto')
const path = require('node:path')

// Inherit only paths, locale and transport settings required by the existing CLI.
// Do not forward API credentials, user shell startup logic or Python injection flags.
function serviceEnvironment(bootstrap = false, source = process.env, platform = process.platform) {
  const env = {}
  const keys = [
    'PATH', 'PATHEXT', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'SYSTEMDRIVE',
    'SYSTEMDIRECTORY', 'PROGRAMDATA', 'PROGRAMFILES', 'PROGRAMFILES(X86)', 'PROGRAMW6432',
    'USERPROFILE', 'USERNAME', 'APPDATA', 'LOCALAPPDATA', 'HOMEDRIVE', 'HOMEPATH',
    'HOME', 'USER', 'TMP', 'TEMP', 'TMPDIR', 'LANG', 'LANGUAGE', 'LC_ALL', 'TZ',
    'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
    'NODE_EXTRA_CA_CERTS', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'GEMINI_CLI_HOME',
    'BLACKBOX_AGY_MODEL', 'BLACKBOX_AGY_PROXY_PORT', 'BLACKBOX_AGY_EXPECTED_EXIT', 'BLACKBOX_AGY_UPSTREAM_PORT'
  ]
  for (const key of keys) {
    if (bootstrap && !['SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'TEMP', 'TMP', 'LANG', 'LANGUAGE', 'TZ'].includes(key)) continue
    if (source[key] !== undefined) env[key] = source[key]
  }
  // Unlike Windows, POSIX preserves distinct cases. Keep the user's own
  // precedence and never manufacture a new proxy setting for a child.
  if (!bootstrap && platform !== 'win32') {
    for (const key of ['http_proxy', 'https_proxy', 'all_proxy', 'no_proxy']) {
      if (source[key] !== undefined) env[key] = source[key]
    }
  }
  return env
}

function serviceCommand({ packaged, root, resources, data }, platform = process.platform) {
  const windows = platform === 'win32'
  if (!['win32', 'darwin', 'linux'].includes(platform)) throw new Error('Unsupported desktop platform')
  const runtime = packaged ? path.join(resources, 'runtime') : root
  const executable = packaged
    ? path.join(runtime, windows ? 'python.exe' : 'bin/python3.13')
    : windows ? 'python' : 'python3'
  // The Windows embeddable runtime uses its fixed ._pth. On POSIX also
  // disable site initialization. Only the bundled service directory is cwd.
  const flags = ['-E', '-s', '-B', ...(windows ? [] : ['-S']), '-u']
  return { runtime, executable, args: [...flags, '-m', 'blackbox', '--data', data] }
}

// Electron's second-instance event cannot replace the running service's
// environment. Only compare a digest in the main processes, never proxy values.
function instanceGuard({ show, warn, source = process.env, now = () => performance.now() }) {
  const data = {}
  try {
    data.context = createHash('sha256').update(JSON.stringify(serviceEnvironment(false, source))).digest('hex')
  } catch { /* An unavailable digest always requests a warning. */ }
  let ready = false, pending = false, changed = false, open = false, nextWarning = 0
  function reveal() {
    if (!ready || !pending) return false
    pending = false
    show()
    if (changed && !open && now() >= nextWarning) {
      open = true
      void Promise.resolve().then(warn).catch(() => {}).finally(() => {
        nextWarning = now() + 30000
        open = false
      })
    }
    changed = false
    return true
  }
  return {
    data,
    activate(other) {
      pending = true
      changed ||= !data.context || other?.context !== data.context
      reveal()
    },
    ready() { ready = true; return reveal() }
  }
}

// Only the native Quit action requests a last poll. Keep generic shutdown,
// service loss and window-to-tray behavior independent of this permission.
function quitGuard({ check, ask, leave, now = Date.now, later = setTimeout, cancel = clearTimeout }) {
  let pending = false
  return {
    get pending() { return pending },
    async request() {
      if (pending) return false
      pending = true
      try {
        let timer, verified = false
        try {
          const expires = now() + 12000
          const deadline = new Promise(resolve => { timer = later(() => resolve(null), 12000) })
          const report = await Promise.race([check(expires), deadline])
          verified = Number.isSafeInteger(report?.checked) && report.checked >= 0 && report.unconfirmed === 0
        } catch { /* A lost or unavailable service cannot confirm the last save. */ }
        finally { cancel(timer) }
        if (!verified && await ask() !== true) return false
        leave(!verified)
        return true
      } catch { return false }
      finally { pending = false }
    }
  }
}

const LOST = '本地保护服务已中断。请重新打开应用，核对最近的保存记录。 / Reopen the app to check the last saved version.'
const TOO_LONG = '本次请求过大，请选择更少的文件。 / Select fewer files for this request.'

class ServiceBridge {
  constructor({ packaged, root, resources, data, onStopped }) {
    this.nextId = 1
    this.pending = new Map()
    this.stopping = false
    this.disconnected = false
    const { runtime, executable, args } = serviceCommand({ packaged, root, resources, data })
    this.child = spawn(executable, args, {
      cwd: runtime,
      env: serviceEnvironment(),
      windowsHide: true,
      shell: false,
      stdio: ['pipe', 'pipe', 'ignore']
    })
    const stop = () => {
      if (this.disconnected) return
      this.disconnected = true
      for (const { reject } of this.pending.values()) reject(new Error(LOST))
      this.pending.clear()
      // Ask the process to finish pending file transactions and exit on EOF.
      // A replacement must wait for 'close', after the library lock is gone.
      if (!this.child.stdin.destroyed) this.child.stdin.end()
    }
    this.child.once('error', stop)
    this.child.once('close', () => { stop(); if (!this.stopping) onStopped() })
    this.child.stdin.on('error', stop)
    this.child.stdout.on('error', stop)
    const accept = line => {
      let response
      try { response = JSON.parse(line) } catch { return stop() }
      if (!response || typeof response !== 'object' || !Number.isSafeInteger(response.id) ||
          !this.pending.has(response.id) || Object.hasOwn(response, 'error') === Object.hasOwn(response, 'result') ||
          (Object.hasOwn(response, 'error') && (typeof response.error?.message !== 'string' ||
            typeof response.error?.code !== 'string'))) return stop()
      const waiter = this.pending.get(response.id)
      this.pending.delete(response.id)
      if (response.error) waiter.reject(new Error(response.error.message))
      else waiter.resolve(response.result)
    }
    let parts = [], size = 0
    this.child.stdout.on('data', chunk => {
      let offset = 0
      while (!this.disconnected && offset < chunk.length) {
        const nl = chunk.indexOf(10, offset)
        const part = chunk.subarray(offset, nl < 0 ? chunk.length : nl)
        size += part.length
        if (size > 32 * 1024 * 1024) { parts = []; return stop() }
        parts.push(part)
        if (nl < 0) break
        accept(Buffer.concat(parts, size).toString('utf8'))
        parts = []
        size = 0
        offset = nl + 1
      }
    })
  }

  request(method, params = {}) {
    if (this.disconnected || this.stopping) return Promise.reject(new Error(LOST))
    if (this.pending.size >= 64 && method !== 'shutdown') return Promise.reject(new Error(TOO_LONG))
    const id = this.nextId++
    const line = JSON.stringify({ id, method, params }) + '\n'
    if (Buffer.byteLength(line) > 2 * 1024 * 1024) return Promise.reject(new Error(TOO_LONG))
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject })
      this.child.stdin.write(line, 'utf8', error => {
        if (!error) return
        this.pending.delete(id)
        reject(new Error(LOST))
      })
    })
  }

  async shutdown() {
    if (this.stopping) return
    if (!this.disconnected) {
      const finished = this.request('shutdown')
      this.stopping = true
      try {
        await finished
      } catch {
        // The library's dirty marker will be recognized on the next launch.
      }
    }
    this.stopping = true
    if (!this.child.stdin.destroyed && !this.child.stdin.writableEnded) this.child.stdin.end()
  }
}

module.exports = { ServiceBridge, serviceEnvironment, serviceCommand, instanceGuard, quitGuard }
