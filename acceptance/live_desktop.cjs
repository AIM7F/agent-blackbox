'use strict'

// Explicit real-provider exercise, separate from offline desktop acceptance.
// The only substituted UI operation is the native folder choice.
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')
const { spawnSync } = require('node:child_process')
const { parseArgs } = require('node:util')
const { setTimeout: delay } = require('node:timers/promises')
const { serviceEnvironment } = require('../desktop/bridge.cjs')

const checkout = fs.realpathSync.native(path.resolve(__dirname, '..'))
const format = 'agent-blackbox.live-desktop.v1'
const guards = ['BLACKBOX_AGY_MODEL', 'BLACKBOX_AGY_PROXY_PORT',
  'BLACKBOX_AGY_EXPECTED_EXIT', 'BLACKBOX_AGY_UPSTREAM_PORT']
const output = ['duration_tool.py', 'tests/test_duration_tool.py']
const roles = ['implementation', 'tests', 'review']
const agents = ['antigravity', 'codex', 'codex']
const goal = [
  'Build a Python 3 duration formatter using only the standard library.',
  'Implement format_duration(seconds) in duration_tool.py. Accept nonnegative integers only.',
  'Reject booleans, negative numbers and non-integers with ValueError.',
  'Return HH:MM:SS, zero-padded, with unbounded hours. Do not wrap at 24 or 100.',
  'The CLI python duration_tool.py 3661 must print exactly 01:01:01 and a newline.',
  'Write at least five independent unittest test methods in tests/test_duration_tool.py.',
  'The only two additions are duration_tool.py and tests/test_duration_tool.py.',
  'Leave SPEC.md unchanged. Do not create __init__.py or any other file.',
  'Each author edits only their own assigned file. Only the reviewer runs the full suite.',
  'The review command is python -B -m unittest discover -s tests -v in the supplied working directory.',
  'No external services, other directories, Git, installs or shell commands beyond local Python tests.',
].join(' ')
const spec = Buffer.from(goal + '\n')
const hex = /^[0-9a-f]{64}$/
const identifier = /^[0-9a-f]{32}$/
const report = { format, status: 'INCOMPLETE', stage: 'input', checks: [],
  observations: [], clean_exit: false, integrated: false, substitutions: ['native folder selection'] }
const mark = check => report.checks.push(check)
const hash = bytes => createHash('sha256').update(bytes).digest('hex')
const equal = (a, b) => path.resolve(a).toLowerCase() === path.resolve(b).toLowerCase()
const same = (a, b) => Array.isArray(a) && JSON.stringify([...a].sort()) === JSON.stringify([...b].sort())
const exists = f => Boolean(fs.lstatSync(f, { throwIfNoEntry: false }))
const outside = (a, b) => path.relative(a, b).startsWith('..' + path.sep) || path.isAbsolute(path.relative(a, b))
class Refusal extends Error {}
function check(test, reason) { if (!test) throw new Refusal(reason) }

function directory(folder) {
  check(/^D:\\/i.test(folder), 'local_directory_required')
  let entry = path.parse(folder).root
  for (const part of folder.slice(entry.length).split(path.sep)) {
    entry = path.join(entry, part)
    const info = fs.lstatSync(entry)
    check(info.isDirectory() && !info.isSymbolicLink(), 'unsafe_directory')
  }
  check(equal(folder, fs.realpathSync.native(folder)), 'redirected_directory')
  return folder
}

function regular(file, max = 512 * 1024 ** 2) {
  directory(path.dirname(file))
  const item = fs.lstatSync(file, { bigint: true })
  check(item.isFile() && item.nlink === 1n && !item.isSymbolicLink() && item.size <= BigInt(max)
    && equal(file, fs.realpathSync.native(file)), 'unsafe_file')
  return [item.dev, item.ino, item.size, item.mtimeNs].join('/')
}

function read(file, max = 100000) {
  const before = regular(file, max)
  const bytes = fs.readFileSync(file)
  check(bytes.length <= max && before === regular(file, max), 'file_changed')
  return bytes
}

function write(file, bytes) {
  directory(path.dirname(file))
  const fd = fs.openSync(file, 'wx')
  try {
    fs.writeFileSync(fd, bytes)
    fs.fsyncSync(fd)
  } finally { fs.closeSync(fd) }
}

async function inventory(base) {
  const rows = []
  async function visit(folder) {
    for (const name of fs.readdirSync(directory(folder)).sort()) {
      const file = path.join(folder, name)
      const info = fs.lstatSync(file)
      check(!info.isSymbolicLink() && rows.length < 3000, 'unsafe_distribution_entry')
      if (info.isDirectory()) {
        await visit(file)
        continue
      }
      const before = regular(file)
      const digest = createHash('sha256')
      for await (const chunk of fs.createReadStream(file)) digest.update(chunk)
      check(before === regular(file), 'distribution_changed')
      rows.push([path.relative(base, file).replaceAll('\\', '/'), digest.digest('hex')])
    }
  }
  await visit(base)
  return rows
}

async function verifyPackage(paths, digest, reopen) {
  const { base, app, exe } = paths
  check(same(fs.readdirSync(directory(base)), ['App', 'Readme.txt', ...(reopen ? ['UserData'] : [])]),
    'unexpected_extraction_layout')
  const reference = await inventory(path.join(checkout, 'release', 'win-unpacked'))
  const actual = await inventory(app)
  const marker = 'resources/portable.mode'
  check(actual.length === reference.length + 1 &&
    JSON.stringify(actual.filter(([name]) => name !== marker)) === JSON.stringify(reference),
  'distribution_mismatch')
  check(read(path.join(app, marker)).equals(Buffer.from('Agent Blackbox Portable 1\n')), 'wrong_marker')
  const packaging = read(path.join(checkout, 'acceptance', 'check_package.py')).toString('utf8')
  const doc = packaging.match(/README_BYTES = """([\s\S]*?)"""/)
  check(doc && read(path.join(base, 'Readme.txt')).equals(Buffer.from(doc[1].replace(/\r?\n/g, '\r\n'))),
    'wrong_readme')
  const files = new Map(actual)
  check(files.get(path.basename(exe)) === digest && files.has('resources/app.asar')
    && files.has('resources/runtime/python.exe') && files.has('resources/runtime/blackbox/connections.py'),
  'untrusted_package')
  return hash(JSON.stringify(actual))
}

function systemEnvironment() {
  const root = process.env.SystemRoot
  check(/^[a-z]:\\Windows$/i.test(root), 'unsupported_system_directory')
  return { SYSTEMROOT: root, WINDIR: root, SYSTEMDRIVE: root.slice(0, 2),
    PATH: path.join(root, 'System32'), PATHEXT: '.EXE;.COM;.BAT;.CMD',
    COMSPEC: path.join(root, 'System32', 'cmd.exe') }
}

function powershell(script, input = '') {
  const env = systemEnvironment()
  const shell = path.join(env.SYSTEMROOT, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
  return spawnSync(shell, ['-NoProfile', '-NoLogo', '-NonInteractive', '-Command',
    "$ErrorActionPreference='Stop'; " + script], {
    shell: false, windowsHide: true, env, encoding: 'utf8', input, stdio: ['pipe', 'pipe', 'ignore'],
  })
}

function desktopFree() {
  const result = powershell(String.raw`
    $id=[Security.Principal.WindowsIdentity]::GetCurrent()
    $principal=[Security.Principal.WindowsPrincipal]::new($id)
    if ($id.IsSystem -or $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { exit 11 }
    if (-not [Environment]::UserInteractive -or [Diagnostics.Process]::GetCurrentProcess().SessionId -eq 0) { exit 12 }
    $drive=[IO.DriveInfo]::new('D:\')
    if ($drive.DriveType.ToString() -ne 'Fixed' -or $drive.DriveFormat -ne 'NTFS' -or
        $drive.AvailableFreeSpace -lt 2GB) { exit 13 }
    if ([Diagnostics.Process]::GetProcessesByName('Agent Blackbox').Length) { exit 14 }
    foreach ($app in [Diagnostics.Process]::GetProcessesByName('electron')) {
      if ($app.MainWindowTitle -eq 'Agent Blackbox') { exit 14 }
    }
    exit 0
  `)
  check(!result.error && result.status === 0, ({
    11: 'standard_user_required', 12: 'interactive_desktop_required', 13: 'local_ntfs_and_space_required',
    14: 'other_desktop_open',
  })[result.status] || 'desktop_preflight_failed')
}

// Query only this harness or scheduler-reported PIDs. Keep all handles open
// through the final liveness check. Alias paths must name the same file, not
// merely a similarly named CLI. Never expose a command line, image path or PID.
function identities(p, rows) {
  const result = spawnSync(path.join(p.runtime, 'python.exe'), ['-I', '-B', '-c', String.raw`
import ctypes as c, ctypes.wintypes as w, hashlib, json, os, sys
kernel = c.WinDLL("kernel32", use_last_error=True)
def bind(name, result, *args):
    f = getattr(kernel, name)
    f.restype, f.argtypes = result, args
    return f
opened = bind("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
image = bind("QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
times = bind("GetProcessTimes", w.BOOL, w.HANDLE, *([c.POINTER(w.FILETIME)] * 4))
wait = bind("WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
close = bind("CloseHandle", w.BOOL, w.HANDLE)
handles, refs = [], []
try:
    for row in json.loads(sys.stdin.buffer.read().decode("utf-8")):
        pid = row["pid"]
        handle = opened(0x00101000, False, pid)
        if not handle:
            raise SystemExit(11)
        handles.append(handle)
        buf, size = c.create_unicode_buffer(32768), w.DWORD(32768)
        if not image(handle, 0, buf, c.byref(size)):
            raise SystemExit(12)
        if not buf.value[1:3] == ":\\" or not os.path.samefile(buf.value, row["exe"]):
            raise SystemExit(13)
        fields = [w.FILETIME() for _ in range(4)]
        if not times(handle, *(c.byref(v) for v in fields)):
            raise SystemExit(14)
        ticks = (fields[0].dwHighDateTime << 32) | fields[0].dwLowDateTime
        created = (ticks - 116444736000000000) // 10000
        if not row["start"] - 1000 <= created <= row["launched"] + 1000:
            raise SystemExit(15)
        refs.append(hashlib.sha256(f"{pid}/{ticks}".encode()).hexdigest()[:20])
    if any(wait(h, 0) != 258 for h in handles):
        raise SystemExit(16)
    print(" ".join(refs))
finally:
    for handle in handles:
        close(handle)
`], { env: systemEnvironment(), cwd: p.runtime, windowsHide: true, shell: false,
    input: Buffer.from(JSON.stringify(rows)), encoding: 'ascii', stdio: ['pipe', 'pipe', 'ignore'] })
  const refs = (result.stdout || '').trim().split(/\s+/)
  if (!result.error && result.status === 0 && refs.length === rows.length &&
    refs.every(s => /^[a-f0-9]{20}$/.test(s))) return { refs }
  const issue = ({11: 'unavailable', 12: 'image_query', 13: 'image_mismatch', 14: 'creation_query',
    15: 'creation_mismatch', 16: 'exited'})[result.status] || 'probe_failed'
  return {issue}
}

function identitySelfCheck(p) {
  const now = Date.now()
  const probe = { pid: process.pid, exe: fs.realpathSync.native(process.execPath),
    start: now - Math.ceil(process.uptime() * 1000) - 30000, launched: now }
  const first = identities(p, [probe])
  check(first.refs, 'identity_self_check_' + (first.issue || 'failed'))
  check(identities(p, [{...probe, exe: path.join(p.runtime, 'python.exe')}]).issue === 'image_mismatch',
    'identity_negative_check_failed')
  mark('process_image_and_creation_self_check')
}

function python(paths, script, args = [], policy = false) {
  const env = systemEnvironment()
  if (policy) for (const name of guards) env[name] = process.env[name]
  const result = spawnSync(path.join(paths.runtime, 'python.exe'), ['-I', '-B', '-c', script, ...args],
    { env, shell: false, windowsHide: true, cwd: paths.runtime, stdio: 'ignore' })
  check(!result.error && result.status === 0, policy ? 'route_check_failed' : 'private_fixture_check_failed')
}

function verifyRoute(paths) {
  check(guards.every(key => process.env[key]), 'four_guard_fields_required')
  python(paths, String.raw`
from blackbox.connections import launch_config
import os
policy = launch_config("antigravity", "Default")
if (policy.get("proxy") != "http://127.0.0.1:" + os.environ["BLACKBOX_AGY_PROXY_PORT"]
        or policy.get("model") != os.environ["BLACKBOX_AGY_MODEL"]):
    raise SystemExit(1)
`, [], true)
}

function privateFolders(p, reopen) {
  python(p, String.raw`
from pathlib import Path
import sys
from blackbox.portable import _check_private, process_sid
owner = process_sid()
for arg in sys.argv[2:]:
    folder = Path(arg)
    if sys.argv[1] == "new":
        folder.mkdir(mode=0o700, exist_ok=False)
    _check_private(folder, owner, folder=True)
`, [reopen ? 'existing' : 'new', p.case, p.project, p.temp, p.review, path.join(p.review, 'tests')])
}

function tree(project, approved) {
  check(same(fs.readdirSync(directory(project)), ['SPEC.md', ...(approved ? ['duration_tool.py', 'tests'] : [])]),
    'unexpected_project_tree')
  check(read(path.join(project, 'SPEC.md')).equals(spec), 'project_spec_changed')
  if (!approved) return
  check(same(fs.readdirSync(directory(path.join(project, 'tests'))), ['test_duration_tool.py']),
    'additional_test_files')
  for (const file of output) check(hash(read(path.join(project, file))) === approved[file], 'published_digest_changed')
}

function proof(p, row) {
  const history = path.join(p.library, 'projects', row.project)
  const entries = [p.project, p.case, p.data, p.library, history]
  const files = [path.join(p.data, '.agent-blackbox-owner'), path.join(p.library, 'library.sqlite'),
    path.join(history, 'history', 'vault.sqlite3'), path.join(history, 'collaboration', 'queue.sqlite3')]
  for (const dir of entries) directory(dir)
  for (const f of files) regular(f)
  return hash(JSON.stringify([...entries, ...files].map(file => {
    const st = fs.lstatSync(file, { bigint: true })
    return [st.dev.toString(), st.ino.toString(), st.birthtimeNs.toString()]
  })))
}

function approval(row) {
  return hash(JSON.stringify([format, row.tree_digest, row.project, row.run, row.initial,
    row.binding, row.process_refs, row.overlap, row.observations, row.test_receipt,
    hash(spec), ...output.map(f => [f, row.files[f]])]))
}

function existing(p, digest, treeDigest) {
  const row = JSON.parse(read(path.join(p.case, 'evidence.json')).toString('utf8'))
  check(row.format === format && row.stage === 'inspection' && row.clean_exit === true &&
    row.tree_digest === treeDigest && [row.project, row.run, row.initial].every(v => identifier.test(v))
    && same(Object.keys(row.files), output) && output.every(f => hex.test(row.files[f]))
    && Array.isArray(row.process_refs) && new Set(row.process_refs).size === 3 && row.process_refs.length === 3
    && row.process_refs.every(id => /^[a-f0-9]{20}$/.test(id)) && same(row.overlap, row.process_refs.slice(0, 2))
    && Array.isArray(row.observations) && row.observations.length >= 3 &&
    row.binding === proof(p, row) && approval(row) === digest && row.review_digest === digest,
  'unrecognized_approval')
  check(!exists(path.join(p.case, 'integration.json')), 'already_attempted')
  tree(p.project)
  for (const name of output) check(hash(read(path.join(p.review, name))) === row.files[name], 'review_copy_changed')
  python(p, String.raw`
from pathlib import Path
import sys, sqlite3
library, project, key, run = sys.argv[1:]
def rows(path, sql):
    con = sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)
    try:
        con.execute("PRAGMA trusted_schema=OFF")
        return con.execute(sql).fetchall()
    finally:
        con.close()
if rows(Path(library)/"library.sqlite",
        "SELECT id,root,agent,profile,log_path,session_id,active,archived FROM projects LIMIT 2") != [
        (key, project, "codex", None, None, None, 1, 0)]:
    raise SystemExit(1)
if rows(Path(library)/"projects"/key/"collaboration"/"queue.sqlite3",
        "SELECT id,status FROM runs LIMIT 2") != [(run,"ready")]:
    raise SystemExit(1)
`, [p.library, p.project, row.project, row.run])
  return row
}

function idle(run) {
  return !run.pending_save && !['queued', 'running', 'pausing', 'stopping', 'committing'].includes(run.status)
    && !run.tasks.some(t => ['running', 'collecting'].includes(t.status))
}

function assertTeam(run) {
  check(identifier.test(run.id) && run.goal === goal && run.tasks.length === 3 &&
    run.tasks.every((t, i) => t.agent === agents[i] && t.id === roles[i] && t.label === 'Default')
    && same(run.authorized.map(a => a.id), ['antigravity', 'codex'])
    && run.authorized.every(a => a.label === 'Default'), 'unexpected_assignment')
}

async function observe(ui, p, row, executables) {
  const seen = new Map()
  const overlaps = new Set()
  let previous = ''
  const started = Date.now()
  let warned = false
  for (;;) {
    const queue = await ui.read('runs', { project: row.project })
    if (!queue.length && Date.now() - started < 30000) { await delay(300); continue }
    check(queue.length === 1, 'run_not_found')
    const [run] = queue
    if (!warned && run.pending_save) {
      warned = true
      process.stderr.write('Pending local save. Waiting for queue storage before closing.\n')
    }
    assertTeam(run)
    if (!row.run) row.run = run.id
    check(row.run === run.id, 'run_changed')
    const sample = run.tasks.map(t => {
      check(Number.isSafeInteger(t.attempt) && ['queued', 'running', 'collecting', 'done', 'failed',
        'paused', 'stopped', 'blocked', 'manual'].includes(t.status), 'invalid_task_status')
      return [t.id, t.agent, t.attempt, t.status]
    })
    if (previous !== JSON.stringify(sample)) {
      previous = JSON.stringify(sample)
      if (report.observations.length < 100)
        report.observations.push({ at: new Date().toISOString(), tasks: sample })
    }
    const live = run.tasks.filter(t => t.status === 'running' && t.pid)
    const keys = live.map(t => t.id + '-' + t.attempt)
    if (live.length && (keys.some(k => !seen.has(k)) ||
        (live.length === 2 && !overlaps.has(keys.join(','))))) {
      const items = live.map((t, index) => {
        const location = path.join(p.library, 'projects', row.project, 'collaboration', 'work', row.run, keys[index])
        check(Number.isSafeInteger(t.pid) && t.pid > 0 && equal(t.workspace, directory(location)), 'worker_identity')
        const start = Date.parse(t.started_at), launched = Date.parse(t.launched_at)
        check(Number.isFinite(start) && start <= launched, 'worker_timing')
        return { pid: t.pid, exe: executables[t.agent], start, launched }
      })
      const {refs: observed, issue} = identities(p, items)
      if (observed) {
        observed.forEach((id, i) => {
          check(!seen.has(keys[i]) || seen.get(keys[i]) === id, 'worker_replaced')
          seen.set(keys[i], id)
        })
        if (live.length === 2 && observed[0] !== observed[1]) overlaps.add(keys.join(','))
      } else {
        const key = live.map(t => t.id).join('_') + '_' + issue
        report.identity_misses ??= {}
        report.identity_misses[key] = (report.identity_misses[key] || 0) + 1
      }
    }
    if (idle(run)) {
      check(run.status === 'ready', 'review_not_ready')
      const final = run.tasks.map(t => t.id + '-' + t.attempt)
      const ids = final.map(k => seen.get(k))
      report.observed_roles = roles.filter((role, i) => Boolean(ids[i]))
      check(ids.every(Boolean) && new Set(ids).size === 3 && overlaps.has(final.slice(0, 2).join(',')),
        'distinct_overlapping_workers_not_observed')
      check(run.tasks.slice(0, 2).every(t => Date.parse(t.finished_at) <= Date.parse(run.tasks[2].launched_at)),
        'review_not_independent')
      row.process_refs = ids
      row.overlap = ids.slice(0, 2)
      report.process_refs = ids
      report.overlap = row.overlap
      mark('three_native_workers_with_parallel_authors')
      return run
    }
    await delay(750)
  }
}

function verified(run) {
  assertTeam(run)
  const [author, tester, reviewer] = run.tasks
  check(run.status === 'ready' && !run.conflicts.length && run.changes === 2
    && run.tasks.every(t => t.status === 'done' && t.exit_code === 0 && !t.error)
    && same(author.files, [output[0]]) && same(tester.files, [output[1]]) && !reviewer.files.length
    && reviewer.evidence.length > 0 && run.review.verdict === 'approve' && run.review.tests === 'passed'
    && same(run.review.reviewed_files, output), 'missing_independent_evidence')
  const receipt = run.review.test_receipt
  check(receipt?.runner === 'unittest' && Number.isSafeInteger(receipt.executed) && receipt.executed >= 5 &&
    ['absolute', 'listed'].includes(receipt.binding) && same(receipt.matched_files, [output[1]]),
  'five_bound_tests_required')
  check(reviewer.evidence.some(event => event.exit_code === 0 &&
    /(?:^|[\s"'])-m\s+unittest\s+discover\b/i.test(event.command || '')), 'review_discover_missing')
  return {runner: 'unittest', executed: receipt.executed, binding: receipt.binding,
    matched_files: [output[1]], attempt: reviewer.attempt}
}

function createUI(page, expect) {
  const id = name => page.getByTestId(name)
  const read = async (name, args = {}) => {
    check(['state', 'runs', 'history', 'files', 'preview', 'proposals', 'proposal_preview'].includes(name),
      'unexpected_observation')
    return page.evaluate(([op, fields]) => window.blackbox.invoke(op, fields), [name, args])
  }
  return {
    page, expect, id, read,
    click: name => id(name).click(),
    poll: fn => expect.poll(fn, {timeout: 30000, intervals: [250, 500, 1000]}),
  }
}

async function protect(ui, instance, p, row) {
  const { id, click, read, page, expect, poll } = ui
  await click('nav-settings')
  await expect(id('startup-toggle')).toBeDisabled()
  await expect(id('launch-claude')).toHaveAttribute('aria-checked', 'false')
  await expect(id('launch-antigravity')).toHaveAttribute('aria-checked', 'false')
  await expect(id('agy-guard')).toBeVisible()
  if (await id('launch-gemini').getAttribute('aria-checked') === 'true') {
    await click('launch-gemini')
    await expect(id('launch-gemini')).toHaveAttribute('aria-checked', 'false')
  }
  await click('launch-antigravity')
  await expect(id('launch-antigravity')).toHaveAttribute('aria-checked', 'true')
  if ((await read('state')).language !== 'en') await click('locale-toggle')
  await expect(page.locator('html')).toHaveAttribute('lang', 'en')
  await click('nav-overview')
  mark('experimental_provider_enabled_in_settings')
  await instance.evaluate(({ dialog }, folder) => {
    let used = false
    dialog.showOpenDialog = async (_window, options) => {
      if (used || !options.properties.includes('openDirectory')) return { canceled: true, filePaths: [] }
      used = true
      return { canceled: false, filePaths: [folder] }
    }
  }, p.project)
  await click('choose-project')
  await page.getByRole('combobox', {name: 'Preferred coding agent'}).selectOption(JSON.stringify(['codex', null]))
  await click('protect-start')
  await id('manual-save').waitFor()
  await poll(async () => (await read('state')).projects.length).toBe(1)
  const [project] = (await read('state')).projects
  check(identifier.test(project.id) && identifier.test(project.latest.id), 'project_not_saved')
  row.project = project.id
  row.initial = project.latest.id
  mark('project_protected_through_user_gestures')
}

async function checkState(ui, p, row) {
  const snapshot = await ui.read('state')
  const [project] = snapshot.projects
  check(snapshot.projects.length === 1 && project.id === row.project && equal(project.root, p.project)
    && project.agent === 'codex' && !project.profile && !project.session_linked
    && project.active && !project.error && !project.archived && snapshot.language === 'en',
  'project_scope_changed')
  const enabled = snapshot.agents.filter(a => a.available && !snapshot.blocked_agents.includes(a.id))
  check(snapshot.blocked_agents.includes('claude') && snapshot.agy_guard
    && same(enabled.map(a => a.id), ['codex', 'antigravity']), 'unexpected_provider_access')
  const binaries = {}
  for (const a of enabled) {
    check(path.isAbsolute(a.path) && /^[a-z]:\\/i.test(a.path)
      && path.basename(a.path).toLowerCase() === (a.id === 'codex' ? 'codex.exe' : 'agy.exe')
      && outside(p.case, a.path) && outside(p.base, a.path), 'native_cli_required')
    binaries[a.id] = fs.realpathSync.native(a.path)
  }
  const ref = {project: row.project, snapshot: row.initial}
  check(same(await ui.read('files', ref), ['SPEC.md'])
    && (await ui.read('preview', {...ref, path: 'SPEC.md'})).after === spec.toString('utf8'),
  'initial_snapshot_changed')
  return binaries
}

async function configure(ui, p, row) {
  const { id, click, read, page, expect } = ui
  await expect(id('run-goal')).toBeVisible()
  const dev = 'team-antigravity-Default'
  const test = 'team-codex-Default'
  await expect(page.locator('.agent-chips button')).toHaveCount(2)
  await expect(id(test)).toHaveAttribute('aria-pressed', 'true')
  await expect(id(dev)).toHaveAttribute('aria-pressed', 'false')
  await click(dev)
  for (const button of [test, dev]) await expect(id(button)).toHaveAttribute('aria-pressed', 'true')
  const assignment = /Develop · Antigravity CLI\s*\/ Test · Codex CLI\s*\/ Review · Codex CLI/
  await expect(id('team-roles')).toContainText(assignment)
  await click('rotate-roles')
  await expect(id('team-roles')).toContainText(/Develop · Codex CLI\s*\/ Test · Antigravity CLI/)
  await click('rotate-roles')
  await expect(id('team-roles')).toContainText(assignment)
  await id('run-goal').fill(goal)
  await expect(id('start-run')).toBeEnabled()
  check(!(await read('runs', {project: row.project})).length, 'nonempty_queue')
  tree(p.project)
  mark('agent_selection_and_role_swap')
}

async function inspect(ui, p, row, run, reopen) {
  const { page, id, expect, click, read } = ui
  report.test_receipt = verified(run)
  if (reopen) {
    check(JSON.stringify(row.test_receipt) === JSON.stringify(report.test_receipt), 'review_receipt_changed')
    report.process_refs = row.process_refs
    report.overlap = row.overlap
  } else row.test_receipt = report.test_receipt
  const ref = {project: row.project, run: row.run}
  check(run.id === row.run, 'unexpected_run')
  const expected = path.join(p.library, 'projects', row.project, 'collaboration', 'work', row.run,
    'review-' + run.tasks[2].attempt)
  check(equal(directory(expected), run.tasks[2].workspace), 'wrong_review_copy')
  await expect(page.locator('.run-panel')).toContainText('Review approved', {timeout: 25000})
  await expect(page.locator('.run-panel')).toContainText('Passing test evidence observed')
  await page.locator('.review-reason summary').click()
  await expect(page.locator('.review-reason li')).toHaveCount(2)
  await click('review-run')
  await expect(page.locator('.change-item')).toHaveCount(2)
  const changes = await read('proposals', ref)
  check(same(changes.map(c => c.path), output), 'unexpected_proposals')
  const reviewed = {}
  for (const [index, name] of output.entries()) {
    const change = changes.find(c => c.path === name)
    const preview = await read('proposal_preview', {...ref, path: name})
    const bytes = readFile(expected, name)
    check(change.kind === 'added' && change.before === null && change.after === hash(bytes)
      && !change.conflict && change.source === roles[index] && !preview.conflict && !preview.truncated
      && preview.before === null && preview.after === bytes.toString('utf8').replace(/^\uFEFF/, '')
      && preview.after.includes('format_duration'), 'proposal_bytes_disagree')
    reviewed[name] = hash(bytes)
    if (!reopen) write(path.join(p.review, name), bytes)
    check(hash(readFile(p.review, name)) === reviewed[name], 'inspected_copy_mismatch')
    const checkbox = page.getByRole('checkbox', {name, exact: true})
    await expect(checkbox).toBeChecked()
    await page.locator('.change-item button[title="' + name + '"]').click()
    await expect(page.locator('.file-preview .file-title')).toHaveText(name)
    await expect(page.locator('.file-preview .line-diff')).toContainText('format_duration')
  }
  tree(p.project)
  mark('review_observed_and_two_complete_diffs_checked')
  if (!reopen) {
    row.files = reviewed
    await page.keyboard.press('Escape')
    await expect(page.locator('dialog[open]')).toHaveCount(0)
    await expect(id('review-run')).toBeEnabled()
    tree(p.project)
    return
  }
  check(output.every(f => row.files[f] === reviewed[f]) && approval(row) === row.review_digest,
    'proposal_changed_after_review')
  await click('review-file-write')
  await expect(page.locator('.confirm-files > div')).toHaveCount(2)
  await expect(page.locator('dialog[open]')).toContainText('Add 2, replace 0, delete 0.')
  for (const name of output) await expect(page.locator('.confirm-files')).toContainText(name)
  tree(p.project)
  await click('confirm-file-write')
  await expect(page.locator('dialog[open]')).toHaveCount(0, { timeout: 30000 })
  await expect(page.locator('.run-panel')).toContainText('Changes integrated.', { timeout: 25000 })
  report.integrated = true
}

function readFile(folder, name) {
  check(output.includes(name), 'unknown_artifact')
  return read(path.join(folder, name))
}

async function verifyBackup(ui, p, row) {
  tree(p.project, row.files)
  const args = {project: row.project}
  const [run] = await ui.read('runs', args)
  check(run.id === row.run && run.status === 'integrated' && same(run.integrated_files, output),
    'integration_not_confirmed')
  const history = await ui.read('history', args)
  const [backup] = history.filter(h => h.reason === 'before-merge')
  const [after] = history.filter(h => h.reason === 'merge')
  check(backup && after && backup.id !== row.initial && backup.id !== after.id
    && !backup.skipped && !after.skipped, 'backup_missing')
  for (const [snapshot, names] of [[backup.id, ['SPEC.md']], [after.id, ['SPEC.md', ...output]]]) {
    const ref = {...args, snapshot}
    check(same(await ui.read('files', ref), names), 'snapshot_files_changed')
    for (const name of names) {
      const value = await ui.read('preview', {...ref, path: name})
      check(!value.truncated && value.after === read(path.join(p.project, name)).toString('utf8').replace(/^\uFEFF/, ''),
        'snapshot_content_changed')
    }
  }
  mark('approved_bytes_and_before_merge_safety_snapshot')
}

async function drain(ui, row, exited) {
  // A failed assertion is not authorization to interrupt an owned worker.
  // IPC loss is not evidence of quiescence. A second read guards a delayed
  // start acknowledgement; an observed run must never disappear on us.
  let quiet = 0, failures = 0
  const since = Date.now()
  while (!exited()) {
    try {
      const page = await ui.read('runs', {project: row.project, paged: true, limit: 1, offset: 0})
      const known = page.total === 1 && page.items.length === 1 &&
        (!row.run || page.items[0].id === row.run)
      const neverCreated = !row.run && page.total === 0 && !page.items.length && Date.now() - since >= 10000
      const safe = (known || neverCreated) && page.busy_id === null &&
        page.items.every(run => !run.error && idle(run) && run.tasks.length === 3 &&
          run.tasks.every(task => task.pid == null))
      quiet = safe ? quiet + 1 : 0
      if (quiet >= 2) return true
      failures = 0
    } catch {
      quiet = 0
      failures++
      if (failures === 3) process.stderr.write(
        'Desktop status unavailable. Waiting for verified idle or normal desktop exit.\n')
    }
    await delay(1000)
  }
  return false
}

async function exercise() {
  const {values} = parseArgs({options: {
    'live-codex-and-agy': {type: 'boolean'}, root: {type: 'string'},
    sha256: {type: 'string'}, integrate: {type: 'string'},
  }, strict: true, allowPositionals: false})
  const digest = (values.sha256 || '').toLowerCase()
  const reopen = values.integrate !== undefined
  const input = values.root || ''
  check(process.platform === 'win32' && process.arch === 'x64' && values['live-codex-and-agy'] === true,
    'explicit_windows_live_authorization_required')
  check(hex.test(digest) && (!reopen || hex.test(values.integrate)), 'invalid_digest')
  check(/^D:\\/i.test(input) && !/["%&!^<>|*?\x00-\x1f:]/.test(input.slice(2))
    && guards.every(k => process.env[k]), 'fresh_d_folder_and_guard_fields_required')
  const base = path.resolve(input)
  const parent = path.dirname(base)
  check(input.replace(/\\$/, '').toLowerCase() === base.toLowerCase() && path.basename(base) === 'Agent Blackbox'
    && parent !== path.parse(base).root && outside(checkout, base) && outside(base, checkout),
  'fresh_external_extraction_required')
  const app = path.join(base, 'App')
  const scratch = path.join(parent, 'Blackbox Live Review')
  const p = {
    base, app, case: scratch, project: path.join(scratch, 'duration'),
    temp: path.join(scratch, 'Temporary'), review: path.join(scratch, 'Review'),
    data: path.join(base, 'UserData'), library: path.join(base, 'UserData', 'Library'),
    runtime: path.join(app, 'resources', 'runtime'), exe: path.join(app, 'Agent Blackbox.exe'),
  }
  report.stage = 'preflight'
  report.phase = reopen ? 'integration' : 'inspection'
  desktopFree()
  check(exists(scratch) === reopen && exists(p.data) === reopen, 'fresh_or_previously_inspected_only')
  const treeDigest = await verifyPackage(p, digest, reopen)
  identitySelfCheck(p)
  report.binary_sha256 = digest
  report.tree_digest = treeDigest
  mark('complete_matching_portable_package')
  privateFolders(p, reopen)
  const row = reopen ? existing(p, values.integrate, treeDigest) : {format, tree_digest: treeDigest}
  if (!reopen) write(path.join(p.project, 'SPEC.md'), spec)
  tree(p.project)
  verifyRoute(p)
  mark('guarded_antigravity_preflight')
  // Redirect only this Node invocation's Playwright scratch files. The packaged
  // app selects its own private data root. Codex retains its approved transport.
  process.env.TEMP = process.env.TMP = process.env.TMPDIR = p.temp
  delete process.env.DEBUG
  delete process.env.PWDEBUG
  const env = serviceEnvironment()
  delete env.CLAUDE_CONFIG_DIR
  delete env.GEMINI_CLI_HOME
  const { _electron: electron } = require('playwright')
  const { expect } = require('@playwright/test')
  desktopFree()
  report.stage = 'portable_launch'
  const instance = await electron.launch({
    executablePath: p.exe, cwd: app, args: [], chromiumSandbox: true, env, timeout: 0,
  })
  const child = instance.process()
  let ui, requested = false, unexpected = false, closed = false
  instance.once('close', () => { closed = true })
  const exited = () => closed || child.exitCode !== null || child.signalCode !== null
  try {
    const settings = await instance.evaluate(({app}) => ({
      packaged: app.isPackaged, exe: process.execPath, data: app.getPath('userData'),
      browser: app.getPath('sessionData'), temp: app.getPath('temp'),
      logs: app.getPath('logs'), crash: app.getPath('crashDumps'),
    }))
    check(settings.packaged && equal(settings.exe, p.exe) && equal(settings.data, directory(p.data)),
      'portable_identity_mismatch')
    for (const [key, sub] of Object.entries({browser: 'Browser', temp: 'Scratch', logs: 'Logs', crash: 'CrashDumps'}))
      check(equal(settings[key], directory(path.join(p.data, sub))), 'portable_storage_mismatch')
    const page = await instance.firstWindow({timeout: 30000})
    page.setDefaultTimeout(20000)
    page.on('pageerror', () => { unexpected = true })
    page.on('request', request => { if (!/^(?:file|data):/.test(request.url())) unexpected = true })
    ui = createUI(page, expect)
    await ui.id('nav-settings').waitFor({timeout: 30000})
    check(page.url().startsWith('file:') && await page.evaluate(() => typeof window.require === 'undefined'),
      'renderer_not_isolated')
    const state = await ui.read('state')
    check(state.portable && equal(state.data_dir, directory(p.library)) && state.agy_guard
      && !state.storage_warning && !state.interrupted && !state.autostart
      && state.blocked_agents.includes('claude') && state.profiles.every(a => !a.profile),
    'unexpected_initial_state')
    mark('packaged_application_and_fresh_private_scope')
    if (!reopen) {
      check(!state.projects.length && state.blocked_agents.includes('antigravity'), 'existing_user_data')
      report.stage = 'protect'
      await protect(ui, instance, p, row)
    }
    const binaries = await checkState(ui, p, row)
    let run
    if (!reopen) {
      report.stage = 'team_assignment'
      await configure(ui, p, row)
      check(!unexpected, 'unexpected_renderer_activity')
      verifyRoute(p)
      report.stage = 'live_workers'
      requested = true
      await ui.click('start-run')
      run = await observe(ui, p, row, binaries)
    } else {
      report.stage = 'reopen_review'
      const history = await ui.read('runs', {project: row.project})
      check(history.length === 1 && history[0].id === row.run && !unexpected, 'missing_reviewed_run')
      run = history[0]
    }
    report.stage = reopen ? 'approved_integration' : 'review'
    await inspect(ui, p, row, run, reopen)
    if (reopen) await verifyBackup(ui, p, row)
    check(!unexpected, 'unexpected_renderer_activity')
  } finally {
    const safe = !requested || await drain(ui, row, exited)
    if (safe && !exited()) await instance.close()
    check(safe, 'desktop_exited_before_idle_confirmation')
    check(child.exitCode === 0 && !child.signalCode, 'unclean_exit')
    report.clean_exit = true
  }
  tree(p.project, reopen ? row.files : null)
  check(await verifyPackage(p, digest, true) === treeDigest, 'application_files_changed')
  mark('clean_exit_unchanged_package_and_project_scope')
  if (reopen) {
    check(proof(p, row) === row.binding, 'library_replaced')
    report.stage = 'complete'
    report.status = 'PASS'
    report.files = row.files
    report.review_digest = row.review_digest
    write(path.join(scratch, 'integration.json'), JSON.stringify(report, null, 2))
  } else {
    row.binding = proof(p, row)
    row.clean_exit = true
    row.stage = 'inspection'
    row.observations = report.observations
    row.review_digest = approval(row)
    write(path.join(scratch, 'evidence.json'), JSON.stringify(row, null, 2))
    report.stage = 'inspection'
    report.status = 'AWAITING_HUMAN_REVIEW'
    report.review_digest = row.review_digest
    report.files = row.files
  }
}

if (require.main === module) {
  exercise().catch(error => {
    report.status = 'INCOMPLETE'
    report.reason = error instanceof Refusal ? error.message : 'check_failed'
    process.exitCode = 1
  }).finally(() => { process.stdout.write(JSON.stringify(report) + '\n') })
}
