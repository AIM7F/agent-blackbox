'use strict'

// Guest only. The controller stages node.exe, the pinned Playwright modules,
// this driver and an independently verified portable.zip in C:\GuestReview.
// Only native dialog choices are substituted. All mutations of the library
// go through visible controls in the packaged application. No host fallback.
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')
const { spawnSync } = require('node:child_process')
const { parseArgs } = require('node:util')
const { performance } = require('node:perf_hooks')

const start = performance.now()
const report = {
  format: 'agent-blackbox.relocated-desktop.v1', status: 'FAIL', stage: 'input',
  context: 'offline-session-zero', session: 'guest-local-system',
  interactive_user_verified: false, separate_physical_machines_verified: false,
  substitutions: ['native folder selection', 'native JSON save selection', 'native JSON open selection'],
  provider_launch_requested: false, launches: 0, quit_count: 0, inventory_checks: 0, checks: [],
}
class Refusal extends Error {}
function check(ok, label = 'invariant_failed') {
  if (!ok) throw new Refusal(label)
}
const mark = key => report.checks.push(key)
const equal = (a, b) => typeof a === 'string' && a.toLowerCase() === b.toLowerCase()
const join = path.join
const hash = bytes => createHash('sha256').update(bytes).digest('hex')
const missing = p => !fs.lstatSync(p, { throwIfNoEntry: false })
const MiB = 1024 * 1024
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))

function directory(p) {
  check(/^C:\\GuestReview(?:\\|$)/i.test(p) && path.resolve(p) === p, 'outside_guest')
  let at = path.parse(p).root
  for (const name of p.slice(at.length).split(path.sep)) {
    at = join(at, name)
    const s = fs.lstatSync(at)
    check(s.isDirectory() && !s.isSymbolicLink(), 'linked_directory')
  }
  check(equal(fs.realpathSync.native(p), p), 'redirected_directory')
  return p
}
function create(parent, name) {
  const p = join(directory(parent), name)
  fs.mkdirSync(p)
  return directory(p)
}
function regular(file, max = 400 * MiB) {
  directory(path.dirname(file))
  const st = fs.lstatSync(file, { bigint: true })
  check(st.isFile() && !st.isSymbolicLink() && st.nlink === 1n && st.size > 0n &&
    st.size <= BigInt(max) && equal(fs.realpathSync.native(file), file), 'invalid_file')
  return st
}
function text(file) {
  regular(file, MiB)
  return fs.readFileSync(file, 'utf8')
}
async function digest(file) {
  const before = regular(file)
  const h = createHash('sha256')
  for await (const chunk of fs.createReadStream(file)) h.update(chunk)
  const after = regular(file)
  check(['dev', 'ino', 'size', 'mtimeNs'].every(key => before[key] === after[key]), 'file_changed')
  return h.digest('hex')
}

function settings() {
  const { values, tokens } = parseArgs({
    options: {
      root: { type: 'string' }, 'sandbox-session-zero': { type: 'boolean' },
      sha256: { type: 'string' }, 'tree-sha256': { type: 'string' }, 'zip-sha256': { type: 'string' },
    }, allowPositionals: false, strict: true, tokens: true,
  })
  const root = values.root, nonce = process.env.ABX_GUEST_NONCE || ''
  check(process.platform === 'win32' && process.arch === 'x64' && tokens.length === 5 &&
    values['sandbox-session-zero'] === true && process.env.ABX_DISPOSABLE_GUEST === '1' &&
    /^[0-9a-f]{32}$/.test(nonce) && equal(root, 'C:\\GuestReview') &&
    equal(process.env.SystemRoot, 'C:\\Windows') && equal(process.execPath, join(root, 'node.exe')) &&
    equal(process.cwd(), join(root, 'src')) && equal(__filename, join(root, 'src', 'acceptance', 'relocated_desktop.cjs')),
    'guest_layout_required')
  const pins = [values['zip-sha256'], values.sha256, values['tree-sha256']]
  check(pins.every(s => /^[a-f0-9]{64}$/i.test(s)) && new Set(pins.map(s => s.toLowerCase())).size === 3,
    'distinct_hashes_required')
  const [zip, exe, tree] = pins.map(s => s.toLowerCase())
  const system = process.env.SystemRoot
  const os = {
    SYSTEMROOT: system, WINDIR: system, SYSTEMDRIVE: system.slice(0, 2), PATH: join(system, 'System32'),
    COMSPEC: join(system, 'System32', 'cmd.exe'), PATHEXT: '.EXE;.COM;.BAT;.CMD',
  }
  return { root, nonce, zip, exe, tree, os }
}

// This code runs inside the disposable guest. Arguments are passed as data.
// Never launch a supplied executable until the identity and offline probe pass.
const probe = String.raw`
  $ErrorActionPreference = 'Stop'
  if (-not [Security.Principal.WindowsIdentity]::GetCurrent().IsSystem -or
      [Diagnostics.Process]::GetCurrentProcess().SessionId -ne 0 -or
      -not (Test-Path -LiteralPath 'C:\Users\WDAGUtilityAccount' -PathType Container) -or
      [IO.File]::ReadAllText('C:\ABXInput\nonce.txt') -cne $env:ABX_SESSION_ZERO_PROOF) { exit 11 }
  $vm = Get-CimInstance Win32_ComputerSystem
  if ($vm.Model -ne 'Virtual Machine' -or $vm.Manufacturer -ne 'Microsoft Corporation') { exit 11 }
  if (@(Get-NetAdapter -ErrorAction Stop | Where-Object { $_.Status -eq 'Up' }).Count -or
      @(Get-NetRoute -ErrorAction Stop | Where-Object { $_.DestinationPrefix -in '0.0.0.0/0', '::/0' }).Count) { exit 12 }
  $drive = [IO.DriveInfo]::new('C:\')
  if ($drive.DriveType.ToString() -ne 'Fixed' -or $drive.DriveFormat -ne 'NTFS' -or
      $drive.AvailableFreeSpace -lt 2GB) { exit 13 }
  if ([Diagnostics.Process]::GetProcessesByName('Agent Blackbox').Length -gt 0) { exit 14 }
  foreach ($process in [Diagnostics.Process]::GetProcessesByName('electron')) {
      if ($process.MainWindowTitle -eq 'Agent Blackbox') { exit 14 }
  }
  foreach ($tool in 'python','python3','py','node','npm','git','codex','claude','gemini','agy','antigravity') {
      foreach ($ext in '.com','.exe','.bat','.cmd') {
          if ([IO.File]::Exists([IO.Path]::Combine($env:Path, $tool + $ext))) { exit 15 }
      }
  }
`
const unpack = String.raw`
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $source = 'C:\GuestReview\portable.zip'
  if ($drive.AvailableFreeSpace -lt 4GB) { exit 13 }
  if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ine $env:ABX_ARCHIVE_SHA) { exit 16 }
  $archive = [IO.Compression.ZipFile]::OpenRead($source)
  try {
      $names = @{}
      $limit = 0L
      if ($archive.Entries.Count -lt 2 -or $archive.Entries.Count -gt 2048) { exit 16 }
      foreach ($entry in $archive.Entries) {
          $name = $entry.FullName
          $limit += $entry.Length
          if (($name -cne 'Agent Blackbox/Readme.txt' -and
               -not $name.StartsWith('Agent Blackbox/App/', [StringComparison]::Ordinal)) -or
              $name.Length -gt 175 -or $names.ContainsKey($name) -or
              $entry.Length -lt 1 -or $entry.Length -gt 400MB -or $limit -gt 550MB -or
              ($null -ne $entry.ExternalAttributes -and $entry.ExternalAttributes -ne 32)) { exit 16 }
          foreach ($part in $name.Split('/')) {
              if ($part -notmatch '^[a-z0-9._ -]+$' -or $part -match '[ .]$' -or
                  $part -match '^(com[1-9]|lpt[1-9]|nul|aux|con|prn)(\.|$)') { exit 16 }
          }
          $names[$name] = $true
      }
      foreach ($destination in $env:ABX_FIRST, $env:ABX_SECOND) {
          if (-not $destination.StartsWith('C:\GuestReview\', [StringComparison]::OrdinalIgnoreCase) -or
              [IO.Directory]::GetFileSystemEntries($destination).Length) { exit 16 }
          foreach ($entry in $archive.Entries) {
              $target = [IO.Path]::GetFullPath([IO.Path]::Combine($destination, $entry.FullName))
              if (-not $target.StartsWith($destination + '\', [StringComparison]::OrdinalIgnoreCase)) { exit 16 }
              $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
              [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target, $false)
          }
      }
  } finally { $archive.Dispose() }
`
function preflight(cfg, destinations) {
  const shell = join(cfg.os.PATH, 'WindowsPowerShell', 'v1.0', 'powershell.exe')
  const env = { ...cfg.os, ABX_SESSION_ZERO_PROOF: cfg.nonce }
  if (destinations) Object.assign(env, { ABX_ARCHIVE_SHA: cfg.zip, ABX_FIRST: destinations[0], ABX_SECOND: destinations[1] })
  const res = spawnSync(shell, ['-NoLogo', '-NoProfile', '-NonInteractive', '-Command',
    probe + (destinations ? unpack : '') + '\nexit 0'], {
    env, windowsHide: true, shell: false, stdio: 'ignore', timeout: destinations ? 120000 : 45000,
  })
  const reasons = { 11: 'guest_identity', 12: 'network_present', 13: 'local_space', 14: 'desktop_present',
    15: 'external_tool', 16: 'archive_rejected' }
  check(!res.error && res.status === 0, reasons[res.status] || 'guest_preflight')
}

async function inventory(copy, cfg) {
  const app = join(copy.base, 'App')
  const rows = []
  let bytes = 0
  async function walk(folder, depth) {
    const names = fs.readdirSync(directory(folder)).sort()
    check(depth < 12 && names.length && names.length < 1024, 'app_directory')
    for (const name of names) {
      const p = join(folder, name)
      const entry = fs.lstatSync(p)
      check(!entry.isSymbolicLink(), 'linked_entry')
      if (entry.isDirectory()) await walk(p, depth + 1)
      else {
        bytes += entry.size
        check(bytes <= 550 * MiB && rows.length < 2048, 'app_size')
        rows.push([path.relative(app, p).replaceAll('\\', '/'), await digest(p)])
      }
    }
  }
  await walk(app, 0)
  check(hash(JSON.stringify(rows)) === cfg.tree && rows.find(([key]) => key === 'Agent Blackbox.exe')?.[1] === cfg.exe &&
    (!report.inventory_files || report.inventory_files === rows.length), 'payload_hash')
  check(text(join(app, 'resources', 'portable.mode')) === 'Agent Blackbox Portable 1\n', 'portable_marker')
  regular(join(app, 'resources', 'runtime', 'python.exe'))
  regular(join(app, 'resources', 'runtime', 'blackbox', 'portable.py'))
  regular(join(app, 'resources', 'app.asar'))
  report.inventory_files = rows.length
  report.inventory_checks++
}

const note = '明天核对展厅开放时间'
const excluded = 'synthetic-local-only-5568'
const change = '错误改动\n'

function fixture(destination, role, cfg) {
  const source = role === 'sender'
  const base = directory(join(destination, 'Agent Blackbox'))
  check(fs.readdirSync(base).sort().join('|') === 'App|Readme.txt', 'nonempty_extraction')
  regular(join(base, 'Readme.txt'))
  const data = join(base, 'UserData')
  const profile = create(destination, '私有 Profile')
  const home = create(profile, 'Home'), temp = create(profile, 'Temp'), common = create(profile, 'Shared')
  const env = {
    ...cfg.os, TEMP: temp, TMP: temp, TMPDIR: temp, USERPROFILE: home, HOME: home,
    HOMEDRIVE: home.slice(0, 2), HOMEPATH: home.slice(2), USERNAME: 'Fixture',
    PROGRAMDATA: common, ALLUSERSPROFILE: common, PROGRAMFILES: create(profile, 'Programs'),
    APPDATA: create(profile, 'Roaming'), LOCALAPPDATA: create(profile, 'Local'),
    CODEX_HOME: create(home, '.codex'), CLAUDE_CONFIG_DIR: create(home, '.claude'), GEMINI_CLI_HOME: home,
  }
  const name = source ? '展厅 甲' : '展厅 乙'
  const project = create(destination, name)
  const filename = source ? 'Hours.md' : 'Price.md'
  const file = join(project, filename), original = source ? '上午九点\n' : '票价三元\n'
  fs.writeFileSync(file, original, { flag: 'wx' })
  fs.writeFileSync(join(project, '.env'), 'EXAMPLE=' + excluded, { flag: 'wx' })
  return { role, source, name, project, filename, file, original, base, data, env, destination,
    exe: join(base, 'App', 'Agent Blackbox.exe'), library: join(data, 'Library') }
}

async function stored(copy) {
  check(/^[a-f0-9]{32}$/.test(copy.id), 'project_id')
  const db = join(copy.library, 'library.sqlite')
  const vault = join(copy.library, 'projects', copy.id, 'history', 'vault.sqlite3')
  check(regular(join(copy.data, '.agent-blackbox-owner')).size === 64n, 'portable_owner')
  const entries = []
  for (const p of [db, vault]) {
    const st = regular(p)
    check(st.size >= 512n && st.ino > 0n, 'storage_missing')
    entries.push({ inode: st.ino.toString(), sha: await digest(p) })
  }
  return entries
}
function intact(copy) {
  check(text(copy.file) === copy.original && text(join(copy.project, '.env')) === 'EXAMPLE=' + excluded &&
    fs.readdirSync(copy.project).sort().join('|') === '.env|' + copy.filename, 'fixture_changed')
}

async function pickers(instance, copy, payload) {
  // Simulate only the native file/path choices. Deny every unexpected selection.
  return instance.evaluateHandle(({ dialog }, { folder, file, source }) => {
    const counts = { folders: 0, saves: 0, opens: 0, rejected: 0 }
    const json = opts => opts.filters?.length === 1 && opts.filters[0].extensions.join() === 'json'
    dialog.showOpenDialog = async (_window, opts) => {
      if (!counts.folders && opts.properties.includes('openDirectory') && opts.properties.includes('createDirectory')) {
        counts.folders++
        return { canceled: false, filePaths: [folder] }
      }
      if (!source && counts.folders === 1 && counts.opens < 2 && opts.properties.includes('openFile') && json(opts)) {
        counts.opens++
        return { canceled: false, filePaths: [file] }
      }
      counts.rejected++
      return { canceled: true, filePaths: [] }
    }
    dialog.showSaveDialog = async (_window, opts) => {
      if (source && counts.folders === 1 && !counts.saves && json(opts) && opts.defaultPath.endsWith('.json')) {
        counts.saves++
        return { canceled: false, filePath: file }
      }
      counts.rejected++
      return { canceled: true }
    }
    return counts
  }, { folder: copy.project, file: payload, source: copy.source })
}

async function operate(instance, page, copy, other, transfer, expect, reopened) {
  const key = copy.role + (reopened ? '_reopen' : '_initial')
  const id = name => page.getByTestId(name)
  const click = name => id(name).click()
  const modal = page.locator('dialog[open]')
  const read = (op, fields = {}) => {
    check(['state','history','files','preview','runs'].includes(op), 'non_observation')
    return page.evaluate(([method, args]) => window.blackbox.invoke(method, args),
      [op, op === 'state' ? {} : { project: copy.id, ...fields }])
  }
  async function state() {
    const data = await read('state')
    check(data.portable && data.language === 'zh' && equal(data.data_dir, copy.library) &&
      !data.interrupted && !data.storage_warning && !data.autostart && data.agents.length >= 4 &&
      data.blocked_agents.includes('claude') && data.blocked_agents.includes('antigravity') &&
      data.agents.every(a => a.available === false), 'profile_or_agent_state')
    return data
  }
  async function owner() {
    const data = await state()
    const p = data.projects[0]
    check(data.projects.length === 1 && equal(p.root, copy.project) && p.name === copy.name &&
      p.id && p.id !== other.id && (!copy.id || copy.id === p.id) &&
      p.active && p.last_saved && p.latest?.id && !p.error && !p.archived && !p.session_linked,
      'library_scope')
    return p
  }
  const versions = () => read('history', { saved: true, limit: 20, offset: 0 })
  async function contents(version, expected) {
    const params = { snapshot: version.id, saved: true }
    const files = await read('files', params)
    check(files.length === 1 && files[0] === copy.filename, 'scope_or_exclusion')
    const view = await read('preview', { ...params, path: copy.filename })
    check(view.before === null && !view.binary && !view.truncated && view.after === expected, 'saved_bytes')
  }
  async function historyEvidence() {
    const rows = (await versions()).reverse()
    const expected = copy.source ? ['initial', 'auto', 'before-restore', 'restore'] : ['initial']
    const p = await owner()
    check(rows.length === expected.length && rows.every((r, i) => r.reason === expected[i] && r.files === 1) &&
      rows[0].id === copy.initial && rows.at(-1).id === p.latest.id && p.snapshots === rows.length &&
      new Set(rows.map(v => v.id)).size === rows.length, 'version_sequence')
    for (const [i, row] of rows.entries()) {
      check(row.id && (!copy.versions || copy.versions[i] === row.id) && !other.versions?.includes(row.id),
        'cross_library_version')
      await contents(row, row.reason === 'auto' || row.reason === 'before-restore' ? copy.original + change : copy.original)
    }
    copy.versions = rows.map(v => v.id)
  }
  async function timeline() {
    await click('nav-timeline')
    await expect(id('snapshot')).toHaveCount(copy.versions.length, { timeout: 20000 })
    await click('timeline-events')
  }

  report.stage = key + '_profile'
  await id('nav-settings').waitFor({ timeout: 30000 })
  await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN')
  check(page.url().startsWith('file:') && await page.evaluate(() => typeof window.require === 'undefined'),
    'renderer_context')
  const first = await state()
  check(first.projects.length === Number(reopened), 'unexpected_library')
  intact(copy)
  if (!reopened) {
    report.stage = key + '_protect'
    const counters = await pickers(instance, copy, transfer.file)
    report.stage = key + '_pick_folder'
    await click('choose-project')
    await expect(modal.locator('.picked-path strong')).toHaveText(copy.name)
    check(equal(await modal.locator('.picked-path .hint').innerText(), copy.project), 'selection_mismatch')
    report.stage = key + '_start_protection'
    await click('protect-start')
    report.stage = key + '_await_project'
    await expect(page.locator('.project-panel h2')).toHaveText(copy.name, { timeout: 25000 })
    report.stage = key + '_read_first_save'
    const p = await owner()
    check(p.snapshots === 1 && p.latest.reason === 'initial' && !p.events, 'first_save')
    copy.id = p.id
    copy.initial = p.latest.id
    await contents(p.latest, copy.original)
    mark(key + '_empty_library_and_protection')
    if (copy.source) {
      report.stage = 'sender_automatic_save'
      intact(copy)
      const before = regular(copy.file)
      const fd = fs.openSync(copy.file, 'r+')
      try {
        const actual = fs.fstatSync(fd, { bigint: true })
        check(actual.ino === before.ino && actual.dev === before.dev && actual.nlink === 1n &&
          actual.size === before.size, 'changed_fixture')
        const bytes = Buffer.from(change)
        check(fs.writeSync(fd, bytes, 0, bytes.length, Number(before.size)) === bytes.length, 'fixture_write')
      } finally { fs.closeSync(fd) }
      check(text(copy.file) === copy.original + change && regular(copy.file).ino === before.ino, 'fixture_edit')
      await expect.poll(async () => {
        const current = await owner()
        return current.latest.id !== copy.initial && current.latest.reason === 'auto'
      }, { timeout: 30000, intervals: [300, 500, 1000] }).toBe(true)
      await contents((await owner()).latest, copy.original + change)
      mark('sender_automatic_save')
      report.stage = 'sender_restore'
      await click('nav-timeline')
      for (const confirm of [false, true]) {
        await id('snapshot').filter({ hasText: '首次保护' }).click()
        await click('compare-restore')
        await expect(modal.locator('.change-item')).toHaveCount(1)
        await expect(modal.getByRole('checkbox', { name: copy.filename, exact: true })).toBeChecked()
        await modal.locator('button[title="Hours.md"]').click()
        await expect(modal.locator('.line-diff')).toContainText(change.trim())
        await click('review-file-write')
        await expect(modal.locator('.confirm-files')).toContainText(copy.filename)
        check(text(copy.file) === copy.original + change && (await versions()).length === 2, 'write_before_consent')
        if (!confirm) {
          await page.keyboard.press('Escape')
          await expect(modal).toHaveCount(0)
          check(text(copy.file) === copy.original + change && (await versions()).length === 2, 'cancel_restored')
          mark('restore_cancel_preserved_edit')
        } else {
          await click('confirm-file-write')
          await expect(modal).toHaveCount(0, { timeout: 25000 })
          intact(copy)
        }
      }
      await historyEvidence()
      mark('restore_with_verified_backup')
      report.stage = 'sender_note'
      await click('timeline-events')
      await click('event-add')
      await id('event-text').fill(note)
      await click('event-save')
      await expect(modal).toHaveCount(0)
      await expect(page.locator('.events .event pre')).toHaveText(note)
      await click('nav-overview')
    }
    report.stage = key + '_handoff'
    await click('quick-handoff')
    await expect(id('packet-preview')).toContainText(copy.filename)
    await expect(id('packet-preview')).not.toContainText(other.filename)
    await expect(id('handoff-start')).toHaveCount(0)
    if (copy.source) await expect(id('packet-preview')).toContainText(note)
    else await expect(id('packet-preview')).not.toContainText(note)
    await click('packet-transfer')
    if (copy.source) {
      report.stage = 'sender_export'
      check(missing(transfer.file), 'transfer_exists')
      await click('packet-save-json')
      await expect(id('packet-json-content')).toContainText(note)
      transfer.reviewed = await id('packet-json-content').textContent()
      const packet = JSON.parse(transfer.reviewed)
      check(packet.project.name === copy.name && packet.events.length === 1 && packet.events[0].kind === 'note' &&
        packet.events[0].text === note && !packet.runs.length && !transfer.reviewed.includes(excluded) &&
        !transfer.reviewed.toLowerCase().includes('guestreview') && !transfer.reviewed.includes(other.filename) &&
        missing(transfer.file), 'unexpected_export')
      await click('packet-json-confirm')
      await expect(modal).toHaveCount(0)
      check(text(transfer.file) === transfer.reviewed, 'export_not_reviewed_bytes')
      mark('reviewed_json_written_by_sender')
    } else {
      report.stage = 'receiver_import'
      for (const confirm of [false, true]) {
        check(text(transfer.file) === transfer.reviewed, 'transfer_changed')
        await click('packet-import')
        await expect(id('packet-import-preview')).toContainText(other.name)
        await expect(id('packet-import-preview')).toContainText(note)
        check((await modal.locator('p.break').innerText()).includes(copy.project) &&
          !(await owner()).events, 'import_before_consent')
        if (!confirm) {
          await modal.getByRole('button', { name: '取消', exact: true }).click()
          await expect(modal).toHaveCount(0)
          await expect(id('packet-preview')).not.toContainText(note)
          check(!(await owner()).events, 'import_on_cancel')
          await historyEvidence()
          mark('import_cancel_preserved_receiver')
        } else {
          await expect(id('packet-import-confirm')).toHaveText('确认导入此工程')
          await click('packet-import-confirm')
          await expect(modal).toHaveCount(0)
          await expect(id('packet-preview')).toContainText('导入记录，未核实')
          mark('confirmed_import_marked_unverified')
        }
      }
    }
    const count = await counters.jsonValue()
    await counters.dispose()
    check(count.folders === 1 && count.saves === Number(copy.source) &&
      count.opens === (copy.source ? 0 : 2) && !count.rejected, 'unexpected_picker')
  }
  report.stage = key + '_audit'
  await historyEvidence()
  check((await owner()).events === 1 && (await read('runs')).length === 0, 'unexpected_activity')
  await timeline()
  const record = page.locator('.events .event')
  await expect(record).toHaveCount(1)
  if (copy.source) await expect(record.locator('pre')).toHaveText(note)
  else {
    await expect(record.locator('.hint')).toHaveText('import')
    await expect(record.locator('pre')).toContainText(note)
    await expect(record.locator('pre')).toContainText(other.name)
  }
  intact(copy)
  check(text(transfer.file) === transfer.reviewed, 'transfer_replaced')
  mark(key + '_verified_versions_events_and_zero_runs')
}

async function trial({ electron, expect, cfg, transfer }, copy, other) {
  const reopened = Boolean(copy.id)
  const key = copy.role + (reopened ? '_reopen' : '_initial')
  report.stage = key + '_launch'
  await inventory(copy, cfg)
  if (reopened) check(JSON.stringify(await stored(copy)) === copy.receipt, 'history_changed_while_closed')
  else check(missing(copy.data), 'unexpected_prior_data')
  const cwd = create(copy.destination, reopened ? '再次 打开' : '首次 打开')
  preflight(cfg)
  const instance = await electron.launch({
    executablePath: copy.exe, cwd, args: [], env: copy.env, chromiumSandbox: true, timeout: 90000,
  })
  report.launches++
  const child = instance.process()
  let unexpected = false
  try {
    const info = await instance.evaluate(({ app }) => ({
      packaged: app.isPackaged, executable: process.execPath, version: app.getVersion(), path: process.env.PATH,
      userData: app.getPath('userData'), sessionData: app.getPath('sessionData'), temp: app.getPath('temp'),
      logs: app.getPath('logs'), crashDumps: app.getPath('crashDumps'),
      ambient: Boolean(process.env.NODE_PATH || process.env.PYTHONPATH || process.env.PYTHONHOME),
    }))
    check(info.packaged && equal(info.executable, copy.exe) && equal(info.userData, copy.data) &&
      equal(info.path, cfg.os.PATH) && !info.ambient && /^\d+\.\d+\.\d+$/.test(info.version) &&
      (!report.version || report.version === info.version), 'wrong_process_or_environment')
    report.version = info.version
    for (const [key, name] of Object.entries({
      sessionData: 'Browser', temp: 'Scratch', logs: 'Logs', crashDumps: 'CrashDumps',
    })) check(equal(info[key], directory(join(copy.data, name))), 'redirected_data')
    const page = await instance.firstWindow({ timeout: 30000 })
    page.setDefaultTimeout(20000)
    page.on('pageerror', () => { unexpected = true })
    page.on('request', r => { if (!/^(file|data):/.test(r.url())) unexpected = true })
    try {
      await operate(instance, page, copy, other, transfer, expect, reopened)
    } catch (error) {
      // No paths, error messages, DOM contents, screenshots or project text.
      report.surface = await page.evaluate(() => ({
        selected: !!document.querySelector('dialog[open] .picked-path'),
        active: !!document.querySelector('.project-panel h2'),
        disabled: document.querySelector('[data-testid="protect-start"]')?.disabled ?? null,
        alerts: document.querySelectorAll('[role="alert"]').length,
        dialog: !!document.querySelector('dialog[open]'),
        location: document.querySelector('dialog[open] .alert')?.textContent?.includes('文件夹') || false,
      })).catch(() => null)
      throw error
    }
    check(!unexpected && instance.windows().length === 1, 'unexpected_renderer_activity')
  } finally {
    // Request a graceful quit of this Playwright-owned process only.
    await instance.close()
    check(child.exitCode === 0 && !child.signalCode, 'unclean_exit')
    report.quit_count++
  }
  report.stage = key + '_storage'
  for (let count = 0; ; count++) {
    try { preflight(cfg); break } catch (error) {
      if (!(error instanceof Refusal) || error.message !== 'desktop_present' || count >= 8) throw error
      await sleep(500)
    }
  }
  await inventory(copy, cfg)
  const current = await stored(copy)
  if (copy.receipt) {
    const prior = JSON.parse(copy.receipt)
    check(current.every((s, i) => prior[i].inode === s.inode), 'replaced_database')
  }
  copy.receipt = JSON.stringify(current)
  if (other.receipt) {
    const peer = await stored(other)
    check(JSON.stringify(peer) === other.receipt && !peer.some(f => current.some(x => x.inode === f.inode)),
      'changed_or_shared_peer_storage')
  } else check(missing(other.data), 'peer_touched_early')
  intact(copy)
  intact(other)
  mark(key + '_clean_quit_and_private_storage')
}

async function main() {
  const cfg = settings()
  report.stage = 'preflight'
  preflight(cfg)
  report.offline_start = true
  report.nonce_sha256 = hash(cfg.nonce)
  const root = directory(cfg.root)
  const archive = join(root, 'portable.zip')
  report.stage = 'inputs'
  check(await digest(archive) === cfg.zip, 'zip_digest')
  report.portable_sha256 = cfg.zip
  report.driver_sha256 = await digest(__filename)
  report.node_sha256 = await digest(process.execPath)
  const work = directory(fs.mkdtempSync(join(root, '迁移 验收-')))
  const first = create(work, '源 甲')
  const second = create(work, '目标 乙')
  report.stage = 'extract'
  preflight(cfg, [first, second])
  const a = fixture(first, 'sender', cfg), b = fixture(second, 'receiver', cfg)
  check([a, b].every(c => /[\u4e00-\u9fff]/.test(c.exe) && c.exe.includes(' ') &&
    /[\u4e00-\u9fff]/.test(c.name) && c.name.includes(' ') && missing(c.data)) &&
    regular(a.exe).ino !== regular(b.exe).ino, 'separate_clean_extractions')
  await inventory(a, cfg)
  await inventory(b, cfg)
  report.tree_digest = cfg.tree
  report.binary_sha256 = cfg.exe
  mark('two_fresh_verified_copies_with_unicode_and_spaces')
  process.env.TEMP = process.env.TMP = process.env.TMPDIR = create(work, 'Controller')
  process.env.PATH = cfg.os.PATH
  delete process.env.DEBUG
  delete process.env.PWDEBUG
  report.stage = 'driver'
  for (const name of ['playwright', '@playwright/test']) {
    const moduleRoot = directory(join(root, 'src', 'node_modules', name))
    const resolved = require.resolve(name)
    check(resolved.toLowerCase().startsWith(moduleRoot.toLowerCase() + path.sep), 'nonlocal_tool')
    regular(resolved)
  }
  const { _electron: electron } = require('playwright')
  const { expect } = require('@playwright/test')
  const transfer = { file: join(create(work, '本地 交接'), '已审核 材料.json') }
  const run = { cfg, transfer, electron, expect }
  await trial(run, a, b)
  await trial(run, b, a)
  await trial(run, a, b)
  await trial(run, b, a)
  report.stage = 'final'
  check(a.versions.length === 4 && b.versions.length === 1 && a.id !== b.id &&
    report.launches === 4 && report.quit_count === 4 && report.inventory_checks === 10 &&
    text(transfer.file) === transfer.reviewed && await digest(archive) === cfg.zip, 'incomplete_trial')
  report.sender_versions = a.versions.length
  report.receiver_versions = b.versions.length
  report.protected_projects = 2
  report.imported_events = 1
  report.transfer_sha256 = hash(transfer.reviewed)
  mark('independent_reopens_and_transfer_preserved')
  preflight(cfg)
  report.offline_end = true
  report.stage = 'complete'
  report.status = 'PASS'
}

if (require.main === module) {
  main().catch(error => {
    report.line = Number(/relocated_desktop\.cjs:(\d+):/.exec(error.stack || '')?.[1]) || null
    report.kind = ['TimeoutError', 'AssertionError', 'Error', 'TypeError', 'ReferenceError'].includes(error.name)
      ? error.name : 'driver'
    report.reason = error instanceof Refusal ? error.message : 'trial_failed'
    process.exitCode = 1
  }).finally(() => {
    report.elapsed_ms = Math.round(performance.now() - start)
    process.stdout.write(JSON.stringify(report) + '\n')
  })
}
