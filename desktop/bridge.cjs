'use strict'

const { spawn } = require('node:child_process')
const path = require('node:path')
const readline = require('node:readline')

// Inherit only paths, locale and transport settings required by the existing CLI.
// Do not forward API credentials, user shell startup logic or Python injection flags.
function serviceEnvironment() {
  const env = {}
  const keys = [
    'PATH', 'PATHEXT', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'SYSTEMDRIVE',
    'SYSTEMDIRECTORY', 'PROGRAMDATA', 'PROGRAMFILES', 'PROGRAMFILES(X86)', 'PROGRAMW6432',
    'USERPROFILE', 'USERNAME', 'APPDATA', 'LOCALAPPDATA', 'HOMEDRIVE', 'HOMEPATH',
    'HOME', 'USER', 'TMP', 'TEMP', 'TMPDIR', 'LANG', 'LANGUAGE', 'LC_ALL', 'TZ',
    'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
    'NODE_EXTRA_CA_CERTS', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'GEMINI_CLI_HOME'
  ]
  for (const key of keys) {
    if (process.env[key] !== undefined) env[key] = process.env[key]
  }
  return env
}

const LOST = '本地保护服务已中断。请重新打开应用，核对最近的保存记录。 / Reopen the app to check the last saved version.'
const TOO_LONG = '本次请求过大，请选择更少的文件。 / Select fewer files for this request.'

class ServiceBridge {
  constructor({ packaged, root, resources, data, onStopped }) {
    this.nextId = 1
    this.pending = new Map()
    this.stopping = false
    this.disconnected = false
    const runtime = packaged ? path.join(resources, 'runtime') : root
    const executable = packaged ? path.join(runtime, 'python.exe') : 'python'
    this.child = spawn(executable, ['-E', '-s', '-B', '-u', '-m', 'blackbox', '--data', data], {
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
      if (!this.stopping) onStopped()
    }
    this.child.once('error', stop)
    this.child.once('close', stop)
    this.child.stdin.on('error', stop)
    const lines = readline.createInterface({ input: this.child.stdout, crlfDelay: Infinity })
    lines.on('line', line => {
      let response
      try { response = JSON.parse(line) } catch { stop(); return }
      const waiter = this.pending.get(response.id)
      if (!waiter) return
      this.pending.delete(response.id)
      if (response.error) waiter.reject(new Error(response.error.message))
      else waiter.resolve(response.result)
    })
  }

  request(method, params = {}) {
    if (this.disconnected || this.stopping) return Promise.reject(new Error(LOST))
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
    this.child.stdin.end()
  }
}

module.exports = { ServiceBridge }
