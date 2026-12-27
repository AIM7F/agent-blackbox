'use strict'

// Opt-in Windows x64 acceptance for a newly extracted, independently verified ZIP.
// node acceptance/portable_desktop.cjs --root "<local NTFS folder>\Agent Blackbox" --sha256 <exe SHA-256> --tree-sha256 <tree SHA-256> [--soak-seconds 5400 | --first-use | --multi-project]
// The caller verifies the archive and its manifest before extraction. This check
// verifies every app file before launches and after quitting. It writes only synthetic
// projects, isolated test state and the portable app's own new UserData.
// Keep the test output private. No screenshots, project paths or OS IDs in stdout.
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')
const { spawnSync } = require('node:child_process')
const { parseArgs } = require('node:util')
const { performance } = require('node:perf_hooks')

const started = performance.now()
const report = {
  format: 'agent-blackbox.portable-desktop.v1',
  status: 'FAIL', stage: 'input', checks: [], quit_count: 0,
  substitutions: ['native folder selection'], provider_launch_requested: false,
}
class Refusal extends Error {}
function requireCheck(condition, label) {
  if (!condition) throw new Refusal(label)
}
function mark(label) { report.checks.push(label) }
const equal = (a, b) => path.resolve(a).toLowerCase() === path.resolve(b).toLowerCase()
const inside = (base, child) => {
  const relative = path.relative(base, child)
  return !path.isAbsolute(relative) && relative !== '..' && !relative.startsWith('..' + path.sep)
}

function localDirectory(dir) {
  const resolved = path.resolve(dir)
  requireCheck(/^[A-Z]:\\/i.test(resolved), 'local_drive_required')
  let current = path.parse(resolved).root
  for (const segment of resolved.slice(current.length).split(path.sep)) {
    current = path.join(current, segment)
    const item = fs.lstatSync(current)
    requireCheck(item.isDirectory() && !item.isSymbolicLink(), 'unsafe_directory')
  }
  requireCheck(equal(fs.realpathSync.native(resolved), resolved), 'redirected_directory')
}

function regular(file) {
  localDirectory(path.dirname(file))
  const item = fs.lstatSync(file)
  requireCheck(item.isFile() && item.nlink === 1 && item.size > 0 && !item.isSymbolicLink(), 'unsafe_file')
  return item
}

async function verifyInventory(base, trusted) {
  const app = path.join(base, 'App')
  const rows = []
  let total = 0
  async function visit(directory, depth) {
    requireCheck(depth < 12, 'unexpected_distribution_depth')
    localDirectory(directory)
    const children = fs.readdirSync(directory).sort()
    requireCheck(children.length && children.length < 1024, 'unexpected_distribution_folder')
    for (const name of children) {
      const file = path.join(directory, name)
      const before = fs.lstatSync(file, { bigint: true })
      requireCheck(!before.isSymbolicLink(), 'linked_distribution_file')
      if (before.isDirectory()) {
        await visit(file, depth + 1)
        continue
      }
      requireCheck(before.isFile() && before.nlink === 1n && before.size > 0n &&
        before.size < 400n * 1024n * 1024n && rows.length < 2048, 'invalid_distribution_file')
      total += Number(before.size)
      requireCheck(total < 550 * 1024 * 1024, 'unexpected_distribution_size')
      const hash = createHash('sha256')
      for await (const bytes of fs.createReadStream(file)) hash.update(bytes)
      const after = fs.lstatSync(file, { bigint: true })
      requireCheck(after.isFile() && !after.isSymbolicLink() && after.nlink === 1n &&
        ['dev', 'ino', 'mtimeNs', 'size'].every(k => before[k] === after[k]), 'distribution_changed')
      rows.push([path.relative(app, file).replaceAll('\\', '/'), hash.digest('hex')])
    }
  }
  await visit(app, 0)
  const digest = createHash('sha256').update(JSON.stringify(rows)).digest('hex')
  requireCheck(digest === trusted, 'distribution_digest_mismatch')
  report.tree_digest = digest
  report.inventory_files = rows.length
  report.inventory_checks = (report.inventory_checks ?? 0) + 1
}

async function verifyBinary(base, digest) {
  const exe = path.join(base, 'App', 'Agent Blackbox.exe')
  const resources = path.join(base, 'App', 'resources')
  const marker = path.join(resources, 'portable.mode')
  const expected = Buffer.from('Agent Blackbox Portable 1\n')
  requireCheck(regular(marker).size === expected.length && expected.equals(fs.readFileSync(marker)), 'marker_mismatch')
  regular(path.join(resources, 'app.asar'))
  regular(path.join(resources, 'runtime', 'python.exe'))
  regular(path.join(resources, 'runtime', 'blackbox', 'portable.py'))
  const before = regular(exe)
  const hash = createHash('sha256')
  for await (const bytes of fs.createReadStream(exe)) hash.update(bytes)
  const after = regular(exe)
  requireCheck(before.ino === after.ino && before.size === after.size && before.mtimeMs === after.mtimeMs &&
    hash.digest('hex') === digest, 'binary_mismatch')
  return exe
}

// This is a static read-only probe. Do not enumerate command lines, account
// names, access tokens, or directories belonging to other applications.
function desktopClear(osEnv) {
  const probe = String.raw`
    $ErrorActionPreference = 'Stop'
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    if ($env:ABX_SESSION_ZERO_PROOF) {
      # Only the controller of an isolated, disposable test guest may select
      # this path. It cannot produce a standard interactive desktop receipt.
      if (-not $identity.IsSystem -or [Diagnostics.Process]::GetCurrentProcess().SessionId -ne 0) { exit 16 }
      if ($env:ABX_SESSION_ZERO_PROOF -cnotmatch '^[0-9a-f]{32}$' -or
          -not (Test-Path -LiteralPath 'C:\Users\WDAGUtilityAccount' -PathType Container) -or
          [IO.File]::ReadAllText('C:\ABXInput\nonce.txt') -cne $env:ABX_SESSION_ZERO_PROOF) { exit 16 }
      $machine = Get-CimInstance Win32_ComputerSystem
      if ($machine.Model -ne 'Virtual Machine' -or $machine.Manufacturer -ne 'Microsoft Corporation') { exit 16 }
      if (@(Get-NetAdapter -ErrorAction Stop | Where-Object { $_.Status -eq 'Up' }).Count) { exit 17 }
      if (@(Get-NetRoute -ErrorAction Stop | Where-Object { $_.DestinationPrefix -in '0.0.0.0/0','::/0' }).Count) { exit 17 }
    } else {
      if ($identity.IsSystem -or $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { exit 11 }
      if (-not [Environment]::UserInteractive -or [Diagnostics.Process]::GetCurrentProcess().SessionId -eq 0) { exit 12 }
    }
    if ($env:ABX_TRIAL_DRIVE -notmatch '^[A-Z]:\\$') { exit 13 }
    $drive = [IO.DriveInfo]::new($env:ABX_TRIAL_DRIVE)
    if ($drive.DriveType.ToString() -notin @('Fixed', 'Removable') -or $drive.DriveFormat -ne 'NTFS') { exit 13 }
    if ($drive.AvailableFreeSpace -lt 2GB) { exit 14 }
    if ([Diagnostics.Process]::GetProcessesByName('Agent Blackbox').Length -gt 0) { exit 15 }
    foreach ($desktop in [Diagnostics.Process]::GetProcessesByName('electron')) {
      if ($desktop.MainWindowTitle -eq 'Agent Blackbox') { exit 15 }
    }
    exit 0
  `
  const shell = path.join(osEnv.SYSTEMROOT, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
  const result = spawnSync(shell, ['-NoLogo', '-NoProfile', '-NonInteractive', '-Command', probe],
    { env: osEnv, windowsHide: true, shell: false, stdio: 'ignore', timeout: 45000 })
  const reasons = {
    11: 'standard_user_required', 12: 'interactive_desktop_required', 13: 'local_ntfs_required',
    14: 'insufficient_free_space', 15: 'another_instance_open',
    16: 'disposable_guest_required', 17: 'guest_not_offline',
  }
  requireCheck(result.status === 0 && !result.error, reasons[result.status] || 'preflight_failed')
}

async function afterQuit(osEnv) {
  // Chromium helpers may take a moment to finish after a successful app.quit().
  // Wait for them to leave on their own. Never signal or attach to a process.
  for (let n = 0; ; n++) {
    try { return desktopClear(osEnv) } catch (error) {
      if (n >= 8 || !(error instanceof Refusal) || error.message !== 'another_instance_open') throw error
      await new Promise(resolve => setTimeout(resolve, 500))
    }
  }
}

function privateEnvironment(scratch, osEnv) {
  const folder = name => {
    const dir = path.join(scratch, name)
    fs.mkdirSync(dir, { recursive: true })
    return dir
  }
  const home = folder('Profile')
  const common = folder('SharedData')
  const temp = folder('Temporary')
  const profile = path.parse(home).root
  // Playwright puts its own temporary files here, independently of Electron.
  process.env.TEMP = process.env.TMP = process.env.TMPDIR = temp
  delete process.env.DEBUG
  delete process.env.PWDEBUG
  return {
    ...osEnv, TEMP: temp, TMP: temp, TMPDIR: temp, USERPROFILE: home, HOME: home,
    HOMEDRIVE: profile.slice(0, 2), HOMEPATH: home.slice(2), USERNAME: 'Fixture',
    PROGRAMDATA: common, ALLUSERSPROFILE: common,
    APPDATA: folder('Roaming'), LOCALAPPDATA: folder('Local'), PROGRAMFILES: folder('Programs'),
    CODEX_HOME: folder('Profile/.codex'), CLAUDE_CONFIG_DIR: folder('Profile/.claude'), GEMINI_CLI_HOME: home,
  }
}

function storageProof(library, project) {
  requireCheck(/^[a-f0-9]{32}$/.test(project), 'unexpected_project_id')
  const owner = path.join(path.dirname(library), '.agent-blackbox-owner')
  requireCheck(regular(owner).size === 64, 'owner_marker_missing')
  const index = regular(path.join(library, 'library.sqlite'))
  const vault = regular(path.join(library, 'projects', project, 'history', 'vault.sqlite3'))
  requireCheck(index.size >= 512 && vault.size >= 512, 'history_files_missing')
  return [index.ino, vault.ino]
}

const soakFile = 'soak_sample.py'
const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
function summary(values) {
  if (!values.length) return null
  const sorted = [...values].sort((a, b) => a - b)
  const percentile = p => sorted[Math.ceil(p * sorted.length) - 1]
  return {
    count: values.length, first: values[0], last: values.at(-1),
    mean: Number((values.reduce((a, b) => a + b, 0) / values.length).toFixed(4)),
    p50: percentile(0.5), p95: percentile(0.95), max: sorted.at(-1),
  }
}

// Count logical file lengths within the fresh portable UserData only. The
// library is a subset. Browser cache entries can disappear between system calls.
function diskUsage(data) {
  const library = path.join(data, 'Library')
  let userBytes = 0, libraryBytes = 0
  function visit(dir) {
    try {
      localDirectory(dir)
      for (const entry of fs.readdirSync(dir)) {
        const child = path.join(dir, entry)
        const info = fs.lstatSync(child, { throwIfNoEntry: false })
        if (!info) continue
        requireCheck(!info.isSymbolicLink(), 'redirected_portable_data')
        if (info.isDirectory()) visit(child)
        else if (info.isFile()) {
          userBytes += info.size
          if (inside(library, child)) libraryBytes += info.size
        }
      }
    } catch (error) {
      if (error.code !== 'ENOENT' || dir === data || inside(library, dir)) throw error
    }
  }
  visit(data)
  requireCheck(libraryBytes > 0, 'empty_history_during_soak')
  return { userBytes, libraryBytes }
}

// Use the packaged Electron process for measurements, not host-wide process
// enumeration. app.getAppMetrics() starts a new CPU averaging interval per call.
async function soak({ seconds, instance, read, projectId, project, data, initialId }) {
  const duration = seconds * 1000
  const sampleMs = 15000
  const file = path.join(project, soakFile)
  const rows = [], latencies = []
  const stats = report.soak = {
    requested_seconds: seconds, started: new Date().toISOString(), sample_ms: sampleMs, write_ms: 30000,
    poll_ms: 500, saved: 0, samples: 0,
    scope: 'Electron app.getAppMetrics only. Python and test runner excluded. GPU process memory is host RAM.',
    disk_scope: 'Logical bytes under portable UserData, including Library. Project and harness excluded.',
  }
  const start = performance.now()
  let pending, expected, identity, lastVersion = initialId
  const checkSave = async () => {
    const state = await read('state')
    const p = state.projects[0]
    requireCheck(state.portable && state.projects.length === 1 && p.id === projectId &&
      p.active && !p.error && !state.interrupted && !state.storage_warning && !p.session_linked &&
      state.agents.every(agent => !agent.available), 'soak_protection_unhealthy')
    if (!pending || !p.latest || p.latest.id === lastVersion) return
    const view = await read('preview', { project: projectId, snapshot: p.latest.id, path: soakFile })
    if (view.after !== expected) return
    const latency = Math.round(performance.now() - pending.at)
    requireCheck(latency <= 25000, 'soak_save_timeout')
    latencies.push(latency)
    lastVersion = p.latest.id
    pending = undefined
    stats.saved++
  }

  // Absolute deadlines avoid accumulating polling delays. Never backfill a
  // missed sample after sleep or count an unconfirmed edit as a successful save.
  for (let tick = 0; ; tick++) {
    const due = Math.min(tick * sampleMs, duration)
    await wait(Math.max(0, Math.ceil(start + due - performance.now())))
    const elapsed = Math.round(performance.now() - start)
    requireCheck(elapsed - due < 5000, 'soak_sampling_gap')
    const metrics = await instance.evaluate(({ app }) => app.getAppMetrics().map(p => ({
      type: p.type, cpu: p.cpu.percentCPUUsage, kib: p.memory.workingSetSize,
    })))
    const groups = {}
    for (const metric of metrics) {
      requireCheck(Number.isFinite(metric.cpu) && Number.isFinite(metric.kib) && metric.kib >= 0,
        'soak_invalid_metrics')
      const name = metric.type === 'Browser' ? 'main' : metric.type === 'Tab' ? 'renderer'
        : metric.type === 'GPU' ? 'gpu' : 'other'
      for (const group of [name, 'electron_total']) {
        const sum = groups[group] ??= { cpu: 0, kib: 0 }
        sum.cpu += metric.cpu
        sum.kib += metric.kib
      }
    }
    requireCheck(groups.main && groups.renderer, 'soak_desktop_process_missing')
    rows.push({ elapsed, groups, ...diskUsage(data) })
    stats.samples = rows.length
    await checkSave()
    if (due === duration) break

    if (tick % 2 === 0 && duration - due >= sampleMs) {
      requireCheck(!pending, 'soak_save_timeout')
      localDirectory(project)
      if (identity) {
        const previous = regular(file)
        requireCheck(previous.ino === identity.ino && fs.readFileSync(file, 'utf8') === expected,
          'soak_fixture_changed')
      }
      expected = 'SAMPLE = ' + (stats.saved + 1) + '\n'
      pending = { at: performance.now() }
      fs.writeFileSync(file, expected, { flag: identity ? 'w' : 'wx' })
      if (!identity) identity = regular(file)
    }
    const next = start + Math.min(due + sampleMs, duration)
    while (pending && performance.now() + stats.poll_ms < next) {
      await wait(stats.poll_ms)
      requireCheck(performance.now() - pending.at <= 25000, 'soak_save_timeout')
      await checkSave()
    }
  }
  stats.elapsed_ms = Math.round(performance.now() - start)
  stats.sample_gap_ms = summary(rows.slice(1).map((row, i) => row.elapsed - rows[i].elapsed))
  stats.save_latency_ms = summary(latencies)
  stats.processes = {}
  for (const name of ['main', 'renderer', 'gpu', 'other', 'electron_total']) {
    const present = rows.map(r => r.groups[name])
    // First CPU reading is a protocol-defined zero, not a measured interval.
    stats.processes[name] = {
      working_set_KiB: summary(present.filter(Boolean).map(v => v.kib)),
      cpu_percent: summary(present.slice(1).filter(Boolean).map(v => Number(v.cpu.toFixed(4)))),
    }
  }
  for (const [key, field] of [['user_data_bytes', 'userBytes'], ['library_bytes', 'libraryBytes']]) {
    const sizes = summary(rows.map(row => row[field]))
    stats[key] = { ...sizes, growth: sizes.last - sizes.first }
  }
  requireCheck(!pending && stats.saved === Math.floor((seconds + 15) / 30), 'soak_save_count')
  mark('desktop_soak_and_verified_automatic_saves')
  return expected
}

async function exercise() {
  const { values } = parseArgs({
    options: { root: { type: 'string' }, sha256: { type: 'string' }, 'tree-sha256': { type: 'string' }, 'soak-seconds': { type: 'string' },
      'first-use': { type: 'boolean' }, 'multi-project': { type: 'boolean' },
      'sandbox-session-zero': { type: 'boolean' } },
    allowPositionals: false, strict: true,
  })
  const requested = values['soak-seconds']
  const firstUse = Boolean(values['first-use'])
  const multi = Boolean(values['multi-project'])
  requireCheck([firstUse, multi, requested !== undefined].filter(Boolean).length <= 1, 'choose_one_exercise')
  if (firstUse) {
    report.format = 'agent-blackbox.first-use.v1'
    report.substitutions = ['native folder selection', 'native Markdown selection']
  } else if (multi) {
    report.format = 'agent-blackbox.multi-project.v1'
    report.substitutions = ['native folder selection', 'native JSON save selection', 'native JSON open selection']
  }
  const seconds = requested === undefined ? 0 : Number(requested)
  requireCheck(requested === undefined || (/^[1-9]\d{1,3}$/.test(requested) && seconds >= 60 && seconds <= 7200),
    'soak_seconds_must_be_60_to_7200')
  const input = values.root || ''
  const digest = (values.sha256 || '').toLowerCase()
  const treeDigest = (values['tree-sha256'] || '').toLowerCase()
  requireCheck(/^[a-f0-9]{64}$/.test(treeDigest), 'trusted_tree_digest_required')
  requireCheck(process.platform === 'win32' && process.arch === 'x64', 'windows_x64_required')
  // Windows Playwright can use a shell internally. Reject metacharacters and
  // noncanonical paths before handing it a verified executable path.
  requireCheck(/^[A-Z]:\\/i.test(input) && !/["%&!^<>|*?\x00-\x1f:]/.test(input.slice(2)) &&
    /^[a-f0-9]{64}$/.test(digest), 'root_and_binary_sha256_required')
  const base = path.resolve(input)
  const checkout = fs.realpathSync.native(path.join(__dirname, '..'))
  requireCheck(input.replace(/\\$/, '').toLowerCase() === base.toLowerCase() &&
    path.basename(base) === 'Agent Blackbox' && !inside(checkout, base) && !inside(base, checkout),
    'fresh_external_extraction_required')

  const system = process.env.SystemRoot
  const osEnv = {
    SYSTEMROOT: system, WINDIR: system, SYSTEMDRIVE: path.parse(system).root.slice(0, 2),
    PATH: path.join(system, 'System32'), PATHEXT: '.EXE;.COM;.BAT;.CMD',
    COMSPEC: path.join(system, 'System32', 'cmd.exe'),
  }
  report.stage = 'preflight'
  const probeEnv = { ...osEnv, ABX_TRIAL_DRIVE: path.parse(base).root }
  const guest = Boolean(values['sandbox-session-zero'])
  if (guest) {
    report.exercise = report.format
    report.format = 'agent-blackbox.sandbox-window.v1'
    report.context = 'offline-session-zero'
    const nonce = process.env.ABX_GUEST_NONCE || ''
    requireCheck(process.env.ABX_DISPOSABLE_GUEST === '1' && /^[0-9a-f]{32}$/.test(nonce) &&
      /^C:\\GuestReview\\/i.test(base) && /^C:\\GuestReview\\/i.test(checkout),
      'disposable_guest_required')
    probeEnv.ABX_SESSION_ZERO_PROOF = nonce
    report.nonce_sha256 = createHash('sha256').update(nonce).digest('hex')
  } else {
    requireCheck(!process.env.ABX_DISPOSABLE_GUEST && !process.env.ABX_GUEST_NONCE, 'explicit_guest_flag_required')
  }
  desktopClear(probeEnv)
  localDirectory(base)
  const data = path.join(base, 'UserData')
  const library = path.join(data, 'Library')
  function requireFresh() {
    requireCheck(!fs.lstatSync(data, { throwIfNoEntry: false }), 'userdata_already_exists')
    requireCheck(fs.readdirSync(base).sort().join('|') === 'App|Readme.txt', 'unexpected_extraction_layout')
    regular(path.join(base, 'Readme.txt'))
  }
  requireFresh()
  await verifyBinary(base, digest)
  report.binary_sha256 = digest
  mark('fresh_extraction_and_binary')
  const scratch = fs.mkdtempSync(path.join(path.dirname(base), 'abx-exercise-'))
  localDirectory(scratch)
  const env = privateEnvironment(scratch, osEnv)
  const { _electron: electron } = require('playwright')
  const { expect } = require('@playwright/test')
  let setup, exerciseSession
  if (firstUse) {
    const trial = require('./first_use.cjs')
    setup = trial.firstUseSetup
    exerciseSession = trial.firstUseSession
  } else if (multi) {
    const trial = require('./multi_project.cjs')
    setup = trial.multiProjectSetup
    exerciseSession = trial.multiProjectSession
  }
  const fixture = setup?.(scratch)
  const project = fixture ? fixture.project : path.join(scratch, 'Example project')
  if (fixture) {
    requireCheck(inside(scratch, project), 'unexpected_project_location')
    localDirectory(project)
  } else fs.mkdirSync(project)
  const source = path.join(project, 'title.py')
  const other = path.join(project, 'notes.md')
  const initial = 'TITLE = "Original title"\n'
  const edited = 'TITLE = "Unwanted revision"\n'
  const kept = 'Keep this separate change.\n'
  if (!fixture) {
    fs.writeFileSync(source, initial, { flag: 'wx' })
    fs.writeFileSync(other, 'Project notes.\n', { flag: 'wx' })
    fs.writeFileSync(path.join(project, '.env'), 'EXAMPLE=omit_me\n', { flag: 'wx' })
  }

  let projectId, initialId, modifiedId, savedFiles, lastProbe
  const poll = fn => expect.poll(fn, { timeout: 25000, intervals: [200, 400, 800] })
  async function session(reopen) {
    const phase = reopen ? 'reopen' : 'first'
    report.stage = phase + '_launch'
    await verifyInventory(base, treeDigest)
    const exe = await verifyBinary(base, digest)
    if (reopen) {
      requireCheck(storageProof(library, projectId).every((ino, i) => ino === savedFiles[i]), 'history_replaced')
    } else requireFresh()
    desktopClear(probeEnv)
    // No override of userData, deployment mode, renderer isolation or app security.
    // Playwright uses its local Electron debugging transport. No provider starts.
    // A helper or graphics runtime may make relative directories. Use a fresh,
    // empty working directory and keep the distribution inventory strict.
    const cwd = path.join(scratch, phase + '-cwd')
    fs.mkdirSync(cwd)
    localDirectory(cwd)
    const instance = await electron.launch({
      executablePath: exe, cwd, env, args: [], chromiumSandbox: true, timeout: guest ? 90000 : 0,
    })
    let wrapper, unexpected = false
    try {
      wrapper = instance.process()
      const paths = await instance.evaluate(({ app }) => ({
        packaged: app.isPackaged, executable: process.execPath, userData: app.getPath('userData'),
        sessionData: app.getPath('sessionData'), temp: app.getPath('temp'),
        logs: app.getPath('logs'), crashDumps: app.getPath('crashDumps'),
      }))
      requireCheck(paths.packaged && equal(paths.executable, exe) && equal(paths.userData, data),
        'not_the_verified_portable_application')
      for (const [key, name] of Object.entries({
        sessionData: 'Browser', temp: 'Scratch', logs: 'Logs', crashDumps: 'CrashDumps',
      })) {
        const folder = path.join(data, name)
        requireCheck(equal(paths[key], folder), 'portable_path_mismatch')
        localDirectory(folder)
      }
      mark(phase + '_portable_paths')
      const page = await instance.firstWindow({ timeout: 30000 })
      page.setDefaultTimeout(15000)
      page.on('pageerror', () => { unexpected = true })
      page.on('request', req => { if (!/^(?:file|data):/.test(req.url())) unexpected = true })
      const id = name => page.getByTestId(name)
      const click = name => id(name).click()
      const read = async (name, args = {}) => {
        requireCheck(['state', 'history', 'runs', 'files', 'preview'].includes(name), 'unexpected_observation')
        return page.evaluate(([op, fields]) => window.blackbox.invoke(op, fields), [name, args])
      }
      const state = () => read('state')
      report.stage = phase + '_window'
      await id('nav-settings').waitFor({ timeout: 25000 })
      requireCheck(page.url().startsWith('file:') && await page.evaluate(() => typeof window.require === 'undefined'),
        'unexpected_renderer')
      const snapshot = await state()
      requireCheck(snapshot.portable === true && equal(snapshot.data_dir, library) &&
        !snapshot.interrupted && !snapshot.storage_warning && !snapshot.autostart, 'portable_state_mismatch')
      requireCheck(snapshot.blocked_agents.includes('claude') && snapshot.blocked_agents.includes('antigravity') &&
        snapshot.agents.length >= 4 && snapshot.agents.every(agent => !agent.available), 'nonempty_agent_environment')

      if (fixture) {
        const expectedProjects = reopen ? (multi ? 2 : 1) : 0
        requireCheck(snapshot.projects.length === expectedProjects, 'unexpected_trial_scope')
        const outcome = await exerciseSession({
          fixture, reopen, instance, page, id, click, read, state, snapshot, expect, requireCheck, mark, poll, report,
        })
        requireCheck(outcome?.projectId && outcome.initialId, 'missing_trial_record')
        if (reopen) requireCheck(outcome.projectId === projectId && outcome.initialId === initialId,
          'different_trial_record')
        projectId = outcome.projectId
        initialId = outcome.initialId
      } else if (!reopen) {
        requireCheck(snapshot.projects.length === 0, 'nonempty_library')
        await expect(id('choose-project')).toBeVisible()
        await click('nav-settings')
        await expect(id('startup-toggle')).toBeDisabled()
        await expect(id('startup-toggle')).toHaveAttribute('aria-checked', 'false')
        await expect(id('tray-toggle')).toBeEnabled()
        await expect(id('portable-privacy')).toContainText('UserData')
        requireCheck(equal(await id('history-location').innerText(), library), 'location_mismatch')
        await click('locale-toggle')
        await expect(page.locator('html')).toHaveAttribute('lang', 'en')
        await click('nav-overview')
        mark('welcome_private_library_manual_startup')

        report.stage = 'protect'
        // Only the native folder dialog is replaced. The renderer still requests
        // its normal selection grant and sends the actual start-protection action.
        await instance.evaluate(({ dialog }, directory) => {
          let selected = false
          dialog.showOpenDialog = async (_window, options) => {
            if (selected || !options.properties.includes('openDirectory')) return { canceled: true, filePaths: [] }
            selected = true
            return { canceled: false, filePaths: [directory] }
          }
        }, project)
        await click('choose-project')
        await click('protect-start')
        await id('manual-save').waitFor()
        const first = await state()
        requireCheck(first.projects.length === 1, 'initial_project_count')
        const p = first.projects[0]
        requireCheck(equal(p.root, project) && p.active && !p.error && p.last_saved && p.latest && !p.session_linked,
          'first_save_missing')
        projectId = p.id
        initialId = p.latest.id
        const files = await read('files', { project: projectId, snapshot: initialId })
        requireCheck(files.sort().join('|') === 'notes.md|title.py', 'file_coverage')
        mark('first_save_and_exclusion')

        if (seconds) {
          report.stage = 'desktop_soak'
          // Test the normal background path. Only the disposable instance created
          // above is addressed. Leave the user's foreground application alone.
          const hidden = await instance.evaluate(({ BrowserWindow }) => {
            const windows = BrowserWindow.getAllWindows()
            if (windows.length !== 1) return false
            windows[0].close()
            return !windows[0].isDestroyed() && !windows[0].isVisible()
          })
          requireCheck(hidden, 'soak_tray_unavailable')
          lastProbe = await soak({ seconds, instance, read, projectId, project, data, initialId })
          const restored = await instance.evaluate(({ BrowserWindow }) => {
            const windows = BrowserWindow.getAllWindows()
            if (windows.length !== 1 || windows[0].isVisible()) return false
            windows[0].showInactive()
            return windows[0].isVisible()
          })
          requireCheck(restored, 'soak_window_not_restored')
          mark('tray_background_and_window_return')
          requireCheck(fs.readFileSync(source, 'utf8') === initial &&
            fs.readFileSync(other, 'utf8') === 'Project notes.\n', 'fixture_changed_during_soak')
        }
        report.stage = 'automatic_save'
        fs.writeFileSync(source, edited)
        fs.writeFileSync(other, kept)
        await poll(async () => {
          const p = (await state()).projects[0]
          if (!p || p.error || p.latest.id === initialId) return false
          for (const [file, content] of [['title.py', edited], ['notes.md', kept]]) {
            const preview = await read('preview', { project: projectId, snapshot: p.latest.id, path: file })
            if (preview.after !== content) return false
          }
          modifiedId = p.latest.id
          return true
        }).toBe(true)
        mark('watched_both_edits')
      } else {
        report.stage = 'persistence'
        const p = snapshot.projects[0]
        requireCheck(snapshot.projects.length === 1 && snapshot.language === 'en' &&
          p.id === projectId && equal(p.root, project) && p.active && !p.error && p.latest.id === modifiedId,
          'history_not_reopened')
        await click('nav-timeline')
        await id('snapshot').first().waitFor()
        const versions = await read('history', { project: projectId, limit: 1, offset: p.snapshots - 1 })
        requireCheck(versions[0]?.id === initialId, 'original_snapshot_missing')
        if (seconds) {
          const view = await read('preview', { project: projectId, snapshot: modifiedId, path: soakFile })
          requireCheck(view.after === lastProbe, 'soak_save_not_reopened')
        }
        // After a long run the first version can be several timeline pages back.
        const originalVersion = async () => {
          const next = page.getByRole('button', { name: 'Next page', exact: true })
          const position = page.locator('.timeline > .row .pagination > span')
          await id('snapshot').first().waitFor()
          for (let n = 0; await next.count() && await next.isEnabled(); n++) {
            requireCheck(n < 12, 'unexpected_page_count')
            const before = await position.innerText()
            await next.click()
            await expect(position).not.toHaveText(before)
            await id('snapshot').first().waitFor()
          }
          await expect(id('snapshot').last()).toContainText('Initial save')
          await id('snapshot').last().click()
        }
        mark('reopened_same_project_and_versions')
        const probeIntact = () => !seconds || fs.readFileSync(path.join(project, soakFile), 'utf8') === lastProbe
        const unchanged = () => fs.readFileSync(source, 'utf8') === edited &&
          fs.readFileSync(other, 'utf8') === kept && probeIntact()
        const review = async () => {
          await originalVersion()
          await click('compare-restore')
          await page.getByRole('checkbox', { name: 'notes.md', exact: true }).uncheck()
          if (seconds) await page.getByRole('checkbox', { name: soakFile, exact: true }).uncheck()
          await page.getByRole('checkbox', { name: 'title.py', exact: true }).check()
          await page.locator('.change-item button[title="title.py"]').click()
          await expect(page.locator('.line-diff')).toContainText('Original title')
          await expect(page.locator('.line-diff')).toContainText('Unwanted revision')
          await click('review-file-write')
          await expect(page.locator('.confirm-files')).toContainText('title.py')
          await expect(page.locator('.confirm-files')).not.toContainText('notes.md')
          if (seconds) await expect(page.locator('.confirm-files')).not.toContainText(soakFile)
          requireCheck(unchanged(), 'write_before_consent')
        }
        report.stage = 'cancel_restore'
        await review()
        await page.keyboard.press('Escape')
        await expect(page.locator('dialog[open]')).toHaveCount(0)
        requireCheck(unchanged(), 'cancel_wrote_files')
        mark('cancel_preserved_files')

        report.stage = 'selected_restore'
        await review()
        await click('confirm-file-write')
        await expect(page.locator('dialog[open]')).toHaveCount(0, { timeout: 25000 })
        requireCheck(fs.readFileSync(source, 'utf8') === initial && fs.readFileSync(other, 'utf8') === kept && probeIntact(),
          'selective_restore_mismatch')
        const history = await read('history', { project: projectId })
        const backup = history.find(item => item.reason === 'before-restore')
        requireCheck(backup, 'safety_backup_missing')
        const previous = await read('preview', { project: projectId, snapshot: backup.id, path: 'title.py' })
        requireCheck(previous.after === edited, 'wrong_safety_backup')
        mark('selected_restore_and_backup_bytes')

        // Only the throwaway files created above move. No real project or
        // running worker is involved. Pause our observer before moving.
        report.stage = 'move_fixture'
        await click('nav-overview')
        await click('protection-toggle')
        await poll(async () => (await state()).projects[0]?.active).toBe(false)
        const moved = path.resolve(scratch, 'Existing synthetic files')
        const parent = path.resolve(scratch, 'New copy')
        localDirectory(scratch)
        localDirectory(project)
        requireCheck([moved, parent, project].every(f => equal(scratch, path.dirname(f))) &&
          !fs.lstatSync(moved, {throwIfNoEntry:false}) && !fs.lstatSync(parent, {throwIfNoEntry:false}) &&
          equal(fs.realpathSync.native(project), project) &&
          fs.readFileSync(source, 'utf8') === initial && fs.readFileSync(other, 'utf8') === kept,
          'fixture_identity_changed')
        fs.renameSync(project, moved)
        fs.mkdirSync(parent)
        if (guest) {
          // Inspect the real renderer, IPC and installed service together.
          // One save destination is supplied in lieu of the native dialog.
          report.stage = 'saved_brief'
          report.substitutions.push('native Markdown selection')
          const target = path.join(scratch, 'saved-summary.md')
          requireCheck(!fs.lstatSync(target, { throwIfNoEntry: false }), 'unexpected_brief')
          await instance.evaluate(({dialog}, filePath) => {
            let used = false
            dialog.showSaveDialog = async (_window, options) => {
              if (used || options.filters?.[0]?.extensions?.join('|') !== 'md') return { canceled: true }
              used = true
              return { canceled: false, filePath }
            }
          }, target)
          await click('quick-recover')
          await expect(id('packet-saved-only')).toBeVisible({ timeout: 25000 })
          await expect(id('packet-preview')).toContainText('Saved records only')
          for (const operation of ['edit-notes', 'handoff-start', 'packet-import']) {
            await expect(id(operation)).toHaveCount(0)
          }
          await expect(id('packet-save-md')).toBeEnabled()
          await click('packet-save-md')
          await poll(() => fs.existsSync(target)).toBe(true)
          requireCheck(regular(target).size <= 256 * 1024, 'brief_too_large')
          const brief = fs.readFileSync(target, 'utf8')
          requireCheck(brief.includes('Saved records only') && brief.includes('title.py') &&
            !brief.includes(scratch) && !fs.existsSync(project) &&
            fs.readFileSync(path.join(moved, 'notes.md'), 'utf8') === kept, 'archive_export_mismatch')
          mark('saved_brief_export_after_folder_move_without_dispatch')
        }
        await instance.evaluate(({dialog}, folder) => {
          dialog.showOpenDialog = async (_window, options) => {
            if (!options.properties.includes('openDirectory')) return { canceled:true, filePaths:[] }
            return { canceled:false, filePaths:[folder] }
          }
        }, parent)
        report.stage = 'rescue_preview'
        await click('nav-timeline')
        await originalVersion()
        await page.getByRole('button', { name: 'Browse all files', exact: true }).click()
        const browse = page.getByRole('dialog', { name: 'Browse saved files' })
        await expect(browse).toBeVisible()
        await expect(id('saved-file-content')).toHaveText('Project notes.')
        await browse.getByRole('button', { name: 'title.py', exact: true }).click()
        await expect(id('saved-file-content')).toHaveText(initial.trim())
        await expect(browse.locator('.content-tabs,.line-diff')).toHaveCount(0)
        requireCheck(!fs.existsSync(project) && fs.readFileSync(path.join(moved, 'notes.md'), 'utf8') === kept,
          'saved_preview_accessed_live_tree')
        await page.keyboard.press('Escape')
        await expect(browse).toHaveCount(0)
        report.archived_preview_verified = true
        await click('rescue-copy')
        await expect(id('rescue-paths')).toContainText('title.py')
        requireCheck(fs.readdirSync(parent).length === 0, 'rescue_wrote_before_approval')
        await click('rescue-cancel')
        await expect(page.locator('dialog[open]')).toHaveCount(0)
        requireCheck(fs.readdirSync(parent).length === 0, 'rescue_wrote_on_cancel')
        mark('moved_project_preview_and_cancel')
        report.stage = 'rescue_copy'
        await click('rescue-copy')
        await click('rescue-confirm')
        await id('rescue-result').waitFor()
        const copies = fs.readdirSync(parent)
        requireCheck(copies.length === 1, 'rescue_copy_count')
        const copy = path.join(parent, copies[0])
        localDirectory(copy)
        requireCheck(fs.readdirSync(copy).sort().join('|') === 'notes.md|title.py' &&
          fs.readFileSync(path.join(copy, 'title.py'), 'utf8') === initial &&
          fs.readFileSync(path.join(copy, 'notes.md'), 'utf8') === 'Project notes.\n' &&
          fs.readFileSync(path.join(moved, 'notes.md'), 'utf8') === kept &&
          !fs.existsSync(project), 'rescue_copy_mismatch')
        await click('rescue-close')
        mark('rescued_original_version_with_no_overwrite')
      }
      requireCheck(!unexpected && (await read('runs', { project: projectId })).length === 0,
        'unexpected_activity')
    } finally {
      // The Electron adapter requests app.quit(), including when a check fails.
      // There is no forced termination or modification to the desktop's tray settings.
      await instance.close()
      requireCheck(wrapper?.exitCode === 0 && !wrapper.signalCode, 'unclean_exit')
      report.quit_count++
    }
    report.stage = phase + '_storage'
    await afterQuit(probeEnv)
    savedFiles = storageProof(library, projectId)
    mark(phase + '_clean_quit_and_stored_databases')
  }
  await session(false)
  await session(true)
  await verifyInventory(base, treeDigest)
  report.stage = 'complete'
  report.status = 'PASS'
}

if (require.main === module) {
  exercise().catch(error => {
    report.reason = error instanceof Refusal ? error.message : 'check_failed'
    process.exitCode = 1
  }).finally(() => {
    report.elapsed_ms = Math.round(performance.now() - started)
    process.stdout.write(JSON.stringify(report) + '\n')
  })
}
