'use strict'

// For the isolated portable desktop harness only. Never start an agent, write
// the clipboard or invoke a mutating IPC method from this driver.
const fs = require('node:fs')
const path = require('node:path')
const { performance } = require('node:perf_hooks')

const trials = new WeakMap()
const note = '明天核对苗木数量'
const equal = (left, right) => left.toLowerCase() === right.toLowerCase()
function check(condition) {
  if (!condition) throw new Error('multi_project_precondition')
}

function directory(folder) {
  const info = fs.lstatSync(folder)
  check(info.isDirectory() && !info.isSymbolicLink() && equal(fs.realpathSync.native(folder), folder))
}

function only(file) {
  const parent = path.dirname(file)
  directory(parent)
  check(fs.readdirSync(parent).join('|') === path.basename(file))
  const info = fs.lstatSync(file)
  check(!info.isSymbolicLink() && info.isFile() && info.nlink === 1 && info.size <= 256 * 1024)
  return fs.readFileSync(file, 'utf8')
}

function append(item, suffix) {
  const previous = item.content.at(-1)
  check(only(item.file) === previous)
  const fd = fs.openSync(item.file, 'r+')
  try {
    const actual = fs.fstatSync(fd, { bigint: true })
    const expected = Buffer.from(previous)
    check(actual.isFile() && actual.nlink === 1n && actual.dev === item.device &&
      actual.ino === item.inode && actual.size === BigInt(expected.length))
    const current = Buffer.alloc(expected.length)
    check(fs.readSync(fd, current, 0, current.length, 0) === current.length && current.equals(expected))
    const bytes = Buffer.from(suffix)
    check(fs.writeSync(fd, bytes, 0, bytes.length, expected.length) === bytes.length)
  } finally {
    fs.closeSync(fd)
  }
  item.content.push(previous + suffix)
  check(only(item.file) === item.content.at(-1))
}

function multiProjectSetup(scratch) {
  try {
    check(process.platform === 'win32' && path.resolve(scratch) === scratch &&
      /^abx-exercise-[a-z0-9]{6}$/i.test(path.basename(scratch)))
    // The harness checks the Sandbox identity and offline state before calling
    // this fixture. Restrict C: to its fresh, privately prepared scratch tree.
    if (!/^D:\\/i.test(scratch)) {
      check(process.env.ABX_DISPOSABLE_GUEST === '1' && /^C:\\GuestReview\\/i.test(scratch) &&
        ['TEMP', 'TMP', 'TMPDIR'].every(key => equal(process.env[key] || '', path.join(scratch, 'Temporary'))))
      directory('C:\\Users\\WDAGUtilityAccount')
      directory('C:\\GuestReview')
      directory(path.dirname(scratch))
      directory(scratch)
      const folders = ['Local', 'Profile', 'Programs', 'Roaming', 'SharedData', 'Temporary']
      check(fs.readdirSync(scratch).sort().join('|') === folders.join('|'))
      for (const name of folders) directory(path.join(scratch, name))
    } else directory(scratch)
    const create = (name, filename, initial) => {
      const root = path.join(scratch, name)
      fs.mkdirSync(root)
      directory(root)
      const file = path.join(root, filename)
      fs.writeFileSync(file, initial, { flag: 'wx' })
      check(only(file) === initial)
      const identity = fs.lstatSync(file, { bigint: true })
      return { name, filename, root, file, versions: [], content: [initial],
        device: identity.dev, inode: identity.ino }
    }
    const a = create('Garden', 'Trees.md', 'Pine')
    const b = create('Harbor', 'Boats.md', 'Ferry')
    const outbox = path.join(scratch, 'Outbox')
    fs.mkdirSync(outbox)
    directory(outbox)
    const fixture = Object.freeze({ project: a.root })
    trials.set(fixture, { a, b, outbox, file: path.join(outbox, 'Transfer.json') })
    return fixture
  } catch {
    throw new Error('multi_project_setup_failed')
  }
}

// The three native chooser operations can supply only these fresh fixture
// paths, in the expected sequence. No substitution of the product's grants,
// validation, export, import, project switcher or confirmation dialogs.
function pickers(instance, paths) {
  return instance.evaluateHandle(({ dialog }, { folders, file }) => {
    const counts = { folders: 0, saves: 0, opens: 0, rejected: 0 }
    const json = opts => opts.filters?.length === 1 && opts.filters[0].extensions.join() === 'json'
    dialog.showOpenDialog = async (_window, opts) => {
      if (counts.folders < 2 && opts.properties.includes('openDirectory') &&
          opts.properties.includes('createDirectory')) {
        return { canceled: false, filePaths: [folders[counts.folders++]] }
      }
      if (counts.saves === 1 && counts.opens < 2 && opts.properties.includes('openFile') && json(opts)) {
        counts.opens++
        return { canceled: false, filePaths: [file] }
      }
      counts.rejected++
      return { canceled: true, filePaths: [] }
    }
    dialog.showSaveDialog = async (_window, opts) => {
      if (counts.folders === 2 && !counts.saves && json(opts) && opts.defaultPath.endsWith('.json')) {
        counts.saves++
        return { canceled: false, filePath: file }
      }
      counts.rejected++
      return { canceled: true }
    }
    return counts
  }, paths)
}

async function multiProjectSession({ fixture, reopen, instance, page, id, click, read, state,
  snapshot, expect, requireCheck, mark, poll, report }) {
  let stage = 'multi_project_entry'
  try {
    const trial = trials.get(fixture)
    check(trial && (reopen ? trial.complete && !trial.reopened : !trial.started))
    const { a, b, file, outbox } = trial
    const stats = reopen ? report.multi_project : (report.multi_project = {
      automated: true, chinese_ui: true, checks: [],
    })
    function verified(name) {
      stats.checks.push(name)
      mark(name)
    }
    const modal = page.locator('dialog[open]')
    const switcher = page.getByRole('combobox', { name: '切换工程', exact: true })
    const request = (project, op, args = {}) => read(op, { project: project.id, ...args })
    function library(data, count = 2) {
      check(data.portable && data.language === 'zh' && !data.interrupted && !data.storage_warning &&
        data.agents.length >= 4 && data.agents.every(agent => !agent.available) &&
        data.projects.length === count && data.projects.every(p => !p.error && !p.session_linked))
    }
    function row(data, item) {
      const p = data.projects.find(candidate => equal(candidate.root, item.root))
      check(p && p.id && p.name === item.name && (!item.id || item.id === p.id))
      return p
    }
    async function overview(item) {
      if (await switcher.inputValue() !== item.id) await switcher.selectOption(item.id)
      else await click('nav-overview')
      await expect(switcher).toHaveValue(item.id)
      await expect(page.locator('.project-panel h2')).toHaveText(item.name)
      check(equal(await page.locator('.project-path').innerText(), item.root))
    }
    async function protect(item, trigger, count) {
      await click(trigger)
      await expect(modal.locator('.picked-path strong')).toHaveText(item.name)
      check(equal(await modal.locator('.picked-path .hint').innerText(), item.root))
      await click('protect-start')
      await expect(modal).toHaveCount(0)
      await expect(page.locator('.project-panel h2')).toHaveText(item.name)
      const data = await state()
      library(data, count)
      const p = row(data, item)
      check(p.active && !p.archived && p.snapshots === 1 && p.latest.reason === 'initial' && !p.events)
      item.id = p.id
      item.versions.push(p.latest.id)
      await expect(switcher).toHaveValue(item.id)
    }
    // Compare every saved manifest and byte of both small histories. Once
    // recorded, each version ID must remain attached to its original project.
    async function histories() {
      const data = await state()
      library(data)
      const seen = new Set()
      for (const item of [a, b]) {
        const p = row(data, item)
        check(p.active && !p.archived && only(item.file) === item.content.at(-1))
        const list = (await request(item, 'history', { saved: true, limit: 10, offset: 0 })).reverse()
        check(list.length === item.content.length && p.snapshots === list.length && p.latest.id === list.at(-1).id)
        for (const [i, version] of list.entries()) {
          check(version.id && !seen.has(version.id) && version.files === 1 &&
            version.reason === (i === 0 ? 'initial' : item === a ? 'resume' : 'auto'))
          seen.add(version.id)
          if (i === item.versions.length) item.versions.push(version.id)
          check(item.versions[i] === version.id)
          const fields = { saved: true, snapshot: version.id }
          const names = await request(item, 'files', fields)
          check(names.length === 1 && names[0] === item.filename)
          const preview = await request(item, 'preview', { ...fields, path: item.filename })
          check(preview.before === null && !preview.truncated && preview.after === item.content[i])
        }
        check((await request(item, 'runs')).length === 0)
      }
    }
    // B's real autosave, not a fixed sleep, is the observation interval.
    async function changeWhileInactive(archived) {
      const before = await state()
      library(before)
      const inactive = row(before, a)
      check(!inactive.active && inactive.archived === archived && row(before, b).active)
      const begin = performance.now()
      for (const item of [a, b]) append(item, archived ? ' in spring' : ' at noon')
      await poll(async () => {
        const p = row(await state(), b)
        return p.active && p.latest.id !== b.versions.at(-1) && p.latest.reason === 'auto'
      }).toBe(true)
      const after = await state()
      library(after)
      const still = row(after, a)
      check(!still.active && still.archived === archived && still.snapshots === inactive.snapshots &&
        still.latest.id === inactive.latest.id && still.last_checked === inactive.last_checked)
      const visible = await request(a, 'files', { saved: true, snapshot: still.latest.id })
      check(visible.length === 1 && visible[0] === a.filename)
      const prior = await request(a, 'preview', { saved: true, snapshot: still.latest.id, path: a.filename })
      check(prior.after === a.content.at(-2))
      return Math.round(performance.now() - begin)
    }
    async function handoff(item) {
      await overview(item)
      await click('quick-handoff')
      await expect(id('handoff-start')).toHaveCount(0)
      await expect(id('packet-preview')).toContainText(item.filename)
      await expect(id('packet-saved-only')).toHaveCount(0)
      await expect(id('edit-notes')).toBeVisible()
      await expect(id('packet-preview')).not.toContainText(item === a ? b.filename : a.filename)
      if (item === a) await expect(id('packet-preview')).toContainText(note)
      else await expect(id('packet-preview')).not.toContainText(note)
      await click('packet-transfer')
    }
    async function auditEvents() {
      const data = await state()
      for (const item of [a, b]) {
        check(row(data, item).events === 1)
        await overview(item)
        await click('nav-timeline')
        await expect(id('snapshot')).toHaveCount(item.versions.length)
        await click('timeline-events')
        const record = page.locator('.events .event')
        await expect(record).toHaveCount(1)
        if (item === a) {
          await expect(record.locator('pre')).toHaveText(note)
        } else {
          await expect(record.locator('.hint')).toHaveText('import')
          await expect(record.locator('pre')).toContainText(note)
          await expect(record.locator('pre')).toContainText(a.name)
        }
      }
      check(only(file) === trial.reviewed)
    }

    library(snapshot, reopen ? 2 : 0)
    await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN')
    if (!reopen) {
      trial.started = true
      stage = 'multi_project_protect'
      directory(outbox)
      check(!fs.readdirSync(outbox).length)
      const counters = await pickers(instance, { folders: [a.root, b.root], file })
      await protect(a, 'choose-project', 1)
      await protect(b, 'add-project', 2)
      check(a.id !== b.id)
      await expect(switcher.locator('option')).toHaveCount(2)
      await histories()
      await overview(a)
      verified('two_projects_protected_and_switched')

      stage = 'multi_project_pause'
      await expect(id('protection-toggle')).toHaveText('暂停保护')
      await click('protection-toggle')
      await expect(id('protection-toggle')).toHaveText('继续保护')
      stats.paused_observation_ms = await changeWhileInactive(false)
      await click('protection-toggle')
      await expect(id('protection-toggle')).toHaveText('暂停保护')
      await histories()
      verified('pause_isolated_peer_autosave_and_resume')

      stage = 'multi_project_archive'
      await click('nav-settings')
      const target = page.locator('.setting-row').filter({ has: page.getByText(a.name, { exact: true }) })
      await expect(target).toHaveCount(1)
      await target.getByTestId('project-archive').click()
      await expect(modal.locator('p.break strong')).toHaveText(a.name)
      check((await modal.locator('p.break').innerText()).endsWith(a.root))
      await expect(id('confirm-action')).toHaveText('停止并归档')
      await click('confirm-action')
      await expect(modal).toHaveCount(0)
      await expect(switcher.locator('option')).toHaveCount(1)
      await expect(switcher).toHaveValue(b.id)
      stats.archived_observation_ms = await changeWhileInactive(true)
      await target.getByTestId('project-unarchive').click()
      await expect(switcher).toHaveValue(a.id)
      await expect(switcher.locator('option')).toHaveCount(2)
      await expect(id('protection-toggle')).toHaveText('暂停保护')
      await histories()
      verified('archive_isolated_peer_autosave_and_unarchive')

      stage = 'multi_project_note'
      await click('nav-timeline')
      await click('timeline-events')
      await click('event-add')
      await id('event-text').fill(note)
      await click('event-save')
      await expect(modal).toHaveCount(0)
      await expect(page.locator('.events .event pre')).toHaveText(note)
      const beforeTransfer = await state()
      check(row(beforeTransfer, a).events === 1 && row(beforeTransfer, b).events === 0)
      verified('local_note_visible_only_in_source')

      stage = 'multi_project_json_export'
      await handoff(a)
      await click('packet-save-json')
      await expect(id('packet-json-content')).toContainText(note)
      trial.reviewed = await id('packet-json-content').textContent()
      const packet = JSON.parse(trial.reviewed)
      check(packet.project.name === a.name && packet.events.length === 1 && packet.events[0].text === note &&
        packet.events[0].kind === 'note' && !trial.reviewed.includes(b.filename) && !packet.runs.length)
      await click('packet-json-cancel')
      await expect(modal).toHaveCount(0)
      check(!fs.readdirSync(outbox).length && !(await counters.jsonValue()).saves)
      await click('packet-save-json')
      check(await id('packet-json-content').textContent() === trial.reviewed)
      await click('packet-json-confirm')
      await expect(modal).toHaveCount(0)
      check(only(file) === trial.reviewed)
      verified('json_export_cancel_then_exact_reviewed_copy')

      stage = 'multi_project_import_preview'
      await handoff(b)
      for (const approve of [false, true]) {
        check(only(file) === trial.reviewed)
        await click('packet-import')
        const incoming = id('packet-import-preview')
        await expect(incoming).toContainText(a.name)
        await expect(incoming).toContainText(note)
        check((await modal.locator('p.break').innerText()).includes(b.root))
        check(row(await state(), b).events === 0)
        if (!approve) {
          await modal.getByRole('button', { name: '取消', exact: true }).click()
          await expect(modal).toHaveCount(0)
          await expect(id('packet-preview')).not.toContainText(note)
          check(row(await state(), b).events === 0)
          await histories()
          verified('json_import_cancel_preserved_destination')
          stage = 'multi_project_import_approved'
        } else {
          await expect(id('packet-import-confirm')).toHaveText('确认导入此工程')
          await click('packet-import-confirm')
          await expect(modal).toHaveCount(0)
          await expect(id('packet-preview')).toContainText('导入记录，未核实')
        }
      }
      const count = await counters.jsonValue()
      await counters.dispose()
      check(count.folders === 2 && count.saves === 1 && count.opens === 2 && count.rejected === 0)
      stats.folder_picks = count.folders
      stats.json_saves = count.saves
      stats.json_opens = count.opens
      await auditEvents()
      await histories()
      stats.projects = (await state()).projects.length
      stats.source_versions = a.versions.length
      stats.destination_versions = b.versions.length
      verified('json_import_added_one_note_without_file_or_version_changes')
      trial.complete = true
    } else {
      stage = 'multi_project_reopen'
      await histories()
      verified('reopened_both_projects_with_distinct_histories_and_zero_runs')
      await auditEvents()
      stats.reopened_projects = snapshot.projects.length
      stats.imported_events = row(snapshot, b).events
      trial.reopened = true
      verified('reopened_separate_note_and_authorized_import')
    }
    return { projectId: a.id, initialId: a.versions[0] }
  } catch {
    // Never pass through native paths, UI assertion text or serialized data.
    requireCheck(false, stage)
  }
}

module.exports = { multiProjectSetup, multiProjectSession }
