'use strict'

// Only called by the verified portable desktop harness. This exercises the
// moderator's Cafe workflow with automation, not a human usability trial.
const fs = require('node:fs')
const path = require('node:path')
const { performance } = require('node:perf_hooks')

const exercises = new WeakMap()
const menu = 'Menu.md'
const hours = 'Hours.md'
const note = '明天检查茶价'
const both = [hours, menu]
const equal = (a, b) => a.toLowerCase() === b.toLowerCase()

function guard(ok) {
  if (!ok) throw new Error('first_use_unsafe_fixture')
}

function directory(dir) {
  const info = fs.lstatSync(dir)
  guard(info.isDirectory() && !info.isSymbolicLink() && equal(fs.realpathSync.native(dir), dir))
}

function names(dir, expected) {
  directory(dir)
  guard(fs.readdirSync(dir).sort().join('|') === expected.join('|'))
}

function text(file) {
  directory(path.dirname(file))
  const info = fs.lstatSync(file)
  guard(info.isFile() && !info.isSymbolicLink() && info.nlink === 1 && info.size <= 256 * 1024)
  return fs.readFileSync(file, 'utf8')
}

function firstUseSetup(scratch) {
  try {
    guard(process.platform === 'win32' && path.resolve(scratch) === scratch &&
      /^abx-exercise-[a-z0-9]{6}$/i.test(path.basename(scratch)))
    // The harness checks the Sandbox identity and offline state before calling
    // this fixture. Restrict C: to its fresh, privately prepared scratch tree.
    if (!/^D:\\/i.test(scratch)) {
      guard(process.env.ABX_DISPOSABLE_GUEST === '1' && /^C:\\GuestReview\\/i.test(scratch) &&
        ['TEMP', 'TMP', 'TMPDIR'].every(key => equal(process.env[key] || '', path.join(scratch, 'Temporary'))))
      directory('C:\\Users\\WDAGUtilityAccount')
      directory('C:\\GuestReview')
      directory(path.dirname(scratch))
      directory(scratch)
      const folders = ['Local', 'Profile', 'Programs', 'Roaming', 'SharedData', 'Temporary']
      guard(fs.readdirSync(scratch).sort().join('|') === folders.join('|'))
      for (const name of folders) directory(path.join(scratch, name))
    } else directory(scratch)
    const project = path.join(scratch, 'Cafe')
    const outbox = path.join(scratch, 'Outbox')
    // Exclusive directory and file creation. Only files from this invocation
    // may be moved or edited by the moderator steps below.
    fs.mkdirSync(project)
    fs.mkdirSync(outbox)
    const fixture = Object.freeze({ project, outbox, held: path.join(scratch, 'Missing menu.md'),
      saved: path.join(outbox, 'Handoff.md') })
    names(project, [])
    names(outbox, [])
    guard(!fs.lstatSync(fixture.held, { throwIfNoEntry: false }))
    fs.writeFileSync(path.join(project, menu), 'Tea 5', { flag: 'wx' })
    fs.writeFileSync(path.join(project, hours), '9', { flag: 'wx' })
    exercises.set(fixture, {})
    return fixture
  } catch {
    throw new Error('first_use_setup_failed')
  }
}

async function firstUseSession({ fixture, reopen, instance, page, id, click, read, state,
  snapshot, expect, requireCheck, mark, poll, report }) {
  let stage = 'first_use_entry'
  try {
    const memo = exercises.get(fixture)
    guard(memo && (reopen ? memo.savedText && !memo.reopened : !memo.started))
    const { project, outbox, held, saved } = fixture
    const menuFile = path.join(project, menu)
    const hoursFile = path.join(project, hours)
    const button = name => page.getByRole('button', { name, exact: true })
    const modal = page.locator('dialog[open]')
    const healthy = data => data.portable && data.language === 'zh' && !data.interrupted &&
      !data.storage_warning && data.agents.length >= 4 && data.agents.every(a => !a.available)
    guard(healthy(snapshot) && snapshot.projects.length === Number(reopen))
    await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN')
    const stats = reopen ? report.first_use : (report.first_use = {
      automated: true, chinese_ui: true, primary_actions: 0, checks: [],
    })
    function checked(label) {
      stats.checks.push(label)
      mark(label)
    }
    function owner(data) {
      const p = data.projects[0]
      guard(healthy(data) && data.projects.length === 1 && equal(p.root, project) && p.id &&
        (!memo.projectId || p.id === memo.projectId) && p.active && !p.error && p.last_saved &&
        !p.session_linked && !p.archived && p.latest?.id)
      return p
    }
    const inspect = (op, fields = {}) => read(op, { project: memo.projectId, ...fields })
    const files = version => inspect('files', { snapshot: version, saved: true })
    const history = () => inspect('history', { saved: true, limit: 20, offset: 0 })
    async function verifyVersion(version, expected) {
      const list = await files(version)
      guard(list.join('|') === Object.keys(expected).sort().join('|'))
      for (const file of list) {
        const result = await inspect('preview', { snapshot: version, path: file, saved: true })
        guard(result.before === null && !result.truncated && !result.binary && result.after === expected[file])
      }
    }
    async function handoffPage() {
      await click('quick-handoff')
      await expect(button('交接任务')).toHaveAttribute('aria-pressed', 'true')
      await expect(id('packet-preview')).toBeVisible()
      await expect(id('packet-saved-only')).toHaveCount(0)
      await expect(id('edit-notes')).toBeVisible()
      await expect(id('packet-preview')).not.toContainText(note)
      await expect(id('handoff-start')).toHaveCount(0)
      await expect(id('packet-save-md')).toBeEnabled()
    }
    function restoredFiles() {
      names(project, both)
      guard(text(menuFile) === 'Tea 5' && text(hoursFile) === '10' && text(held) === 'Tea 5')
    }

    if (!reopen) {
      memo.started = true
      names(project, both)
      names(outbox, [])
      guard(text(menuFile) === 'Tea 5' && text(hoursFile) === '9')
      // Only the native directory and Markdown pickers are substituted. Both
      // grant one specific test path once. The product validates and saves it.
      stage = 'first_use_pickers'
      const counters = await instance.evaluateHandle(({ dialog }, { project, saved }) => {
        const calls = { folder: 0, markdown: 0 }
        dialog.showOpenDialog = async (_window, options) => {
          if (++calls.folder !== 1 || !options.properties.includes('openDirectory')) {
            return { canceled: true, filePaths: [] }
          }
          return { canceled: false, filePaths: [project] }
        }
        dialog.showSaveDialog = async (_window, options) => {
          if (++calls.markdown !== 1 || calls.folder !== 1 || !options.defaultPath.endsWith('.md') ||
              options.filters[0].extensions.join() !== 'md') return { canceled: true }
          return { canceled: false, filePath: saved }
        }
        return calls
      }, { project, saved })

      stage = 'first_use_protection'
      await expect(id('choose-project')).toBeVisible()
      await expect(id('choose-project')).toHaveText('选择工程文件夹')
      // Welcome to visible saved status. No setup, launch or human picker time.
      const start = performance.now()
      await click('choose-project')
      stats.primary_actions++
      await expect(modal.locator('.picked-path strong')).toHaveText('Cafe')
      guard(equal(await modal.locator('.picked-path .hint').innerText(), project))
      const chosen = await counters.jsonValue()
      guard(chosen.folder === 1 && chosen.markdown === 0)
      stats.primary_actions += chosen.folder
      await expect(id('protect-start')).toHaveText('开始保护')
      await click('protect-start')
      stats.primary_actions++
      await expect(page.getByText('保护中', { exact: true })).toBeVisible({ timeout: 25000 })
      const last = page.locator('.project-fact').filter({ hasText: '上次成功保存' })
      await expect(last.locator('strong')).toHaveText(/\d{2}:\d{2}/)
      stats.first_save_ms = Math.round(performance.now() - start)
      guard(stats.primary_actions === 3 && stats.first_save_ms <= 300000)
      const first = owner(await state())
      memo.projectId = first.id
      memo.initialId = first.latest.id
      guard(first.latest.reason === 'initial' && first.latest.files === 2)
      checked('first_use_three_actions_saved')

      stage = 'first_use_browse'
      await click('nav-timeline')
      await expect(id('snapshot').first()).toContainText('首次保护')
      await button('浏览全部文件').click()
      await expect(modal.locator('.change-item')).toHaveCount(2)
      for (const [name, content] of [[hours, '9'], [menu, 'Tea 5']]) {
        await modal.getByRole('button', { name, exact: true }).click()
        await expect(id('saved-file-content')).toHaveText(content)
      }
      await page.keyboard.press('Escape')
      await expect(modal).toHaveCount(0)
      await verifyVersion(memo.initialId, { [menu]: 'Tea 5', [hours]: '9' })
      stats.initial_files = first.latest.files
      checked('first_use_both_saved_files_browsed')

      stage = 'first_use_automatic_save'
      names(project, both)
      guard(text(menuFile) === 'Tea 5' && text(hoursFile) === '9' &&
        !fs.lstatSync(held, { throwIfNoEntry: false }))
      const loss = performance.now()
      fs.renameSync(menuFile, held)
      fs.writeFileSync(hoursFile, '10', { flag: 'r+' })
      await poll(async () => {
        const p = owner(await state())
        if (p.latest.id === memo.initialId || p.latest.reason !== 'auto' || p.latest.files !== 1) return false
        if ((await files(p.latest.id)).join() !== hours) return false
        const seen = await inspect('preview', { snapshot: p.latest.id, path: hours, saved: true })
        if (seen.after !== '10') return false
        memo.changedId = p.latest.id
        return true
      }).toBe(true)
      stats.autosave_ms = Math.round(performance.now() - loss)
      await expect(id('snapshot').first()).toContainText('自动保存', { timeout: 15000 })
      checked('first_use_loss_and_hours_autosaved')

      stage = 'first_use_impact'
      await id('snapshot').filter({ hasText: '首次保护' }).click()
      await click('compare-restore')
      await expect(modal.locator('.change-item')).toHaveCount(2)
      const box = name => modal.getByRole('checkbox', { name, exact: true })
      await expect(box(hours)).toBeChecked()
      await expect(box(menu)).toBeChecked()
      await modal.getByRole('checkbox', { name: /^选择全部文件/ }).uncheck()
      await box(menu).check()
      await expect(box(hours)).not.toBeChecked()
      await modal.locator('button[title="Menu.md"]').click()
      await expect(modal.locator('.line-diff')).toContainText('Tea 5')
      await click('review-file-write')
      await expect(modal.getByRole('heading')).toHaveText('确认恢复')
      await expect(modal.locator('.confirm-files > div')).toHaveCount(1)
      await expect(modal.locator('.confirm-files')).toContainText(menu)
      await expect(modal.locator('.confirm-files')).not.toContainText(hours)
      await expect(modal).toContainText('新建 1 项，替换 0 项，删除 0 项')
      await expect(id('confirm-file-write')).toHaveText('备份并恢复')
      guard((await history()).every(row => row.reason !== 'before-restore'))
      names(project, [hours])
      guard(text(held) === 'Tea 5' && text(hoursFile) === '10')
      stats.reviewed_files = await modal.locator('.confirm-files > div').count()
      checked('first_use_confirmed_only_one_creation')

      stage = 'first_use_restore'
      await click('confirm-file-write')
      await expect(modal).toHaveCount(0, { timeout: 25000 })
      restoredFiles()
      const versions = await history()
      const backups = versions.filter(v => v.reason === 'before-restore')
      const current = owner(await state())
      guard(backups.length === 1 && current.latest.reason === 'restore')
      memo.backupId = backups[0].id
      memo.restoredId = current.latest.id
      guard(new Set([memo.initialId, memo.changedId, memo.backupId, memo.restoredId]).size === 4)
      await verifyVersion(memo.backupId, { [hours]: '10' })
      await verifyVersion(memo.restoredId, { [menu]: 'Tea 5', [hours]: '10' })
      await expect(id('snapshot').filter({ hasText: '恢复前备份' })).toHaveCount(1)
      stats.restore_ms = Math.round(performance.now() - loss)
      checked('first_use_menu_restored_hours_preserved_and_backed_up')

      stage = 'first_use_local_handoff'
      const handoff = performance.now()
      await click('nav-overview')
      await handoffPage()
      await button('编辑副本').click()
      const editor = page.getByRole('textbox', { name: '修改摘要副本' })
      const original = await editor.inputValue()
      guard(original.trim() && !original.includes(note))
      await editor.fill(original.trimEnd() + '\n\n' + note)
      await button('预览').click()
      await expect(id('packet-preview')).toContainText(note)
      await expect(id('handoff-start')).toHaveCount(0)
      names(outbox, [])
      await click('packet-save-md')
      await expect(page.getByText('材料已保存到所选位置。', { exact: true })).toBeVisible()
      const calls = await counters.jsonValue()
      await counters.dispose()
      guard(calls.folder === 1 && calls.markdown === 1)
      names(outbox, [path.basename(saved)])
      memo.savedText = text(saved)
      guard(memo.savedText.trimEnd().endsWith(note) && memo.savedText.length > note.length)
      stats.folder_picks = calls.folder
      stats.markdown_picks = calls.markdown
      stats.handoff_ms = Math.round(performance.now() - handoff)
      stats.welcome_to_export_ms = Math.round(performance.now() - start)
      guard(stats.welcome_to_export_ms <= 300000)
      checked('first_use_local_text_export_without_launch')
    } else {
      stage = 'first_use_reopen'
      const p = owner(snapshot)
      guard(p.latest.id === memo.restoredId)
      const versions = await history()
      for (const version of [memo.initialId, memo.changedId, memo.backupId, memo.restoredId]) {
        guard(versions.some(v => v.id === version))
      }
      await verifyVersion(memo.initialId, { [menu]: 'Tea 5', [hours]: '9' })
      await verifyVersion(memo.changedId, { [hours]: '10' })
      await verifyVersion(memo.backupId, { [hours]: '10' })
      await verifyVersion(memo.restoredId, { [menu]: 'Tea 5', [hours]: '10' })
      stats.reopened_versions = versions.length
      checked('first_use_reopened_original_loss_backup_and_restore')
      stage = 'first_use_reopen_isolation'
      await handoffPage()
      await button('编辑副本').click()
      const draft = await page.getByRole('textbox', { name: '修改摘要副本' }).inputValue()
      guard(draft.trim() && !draft.includes(note))
      memo.reopened = true
      checked('first_use_export_stayed_out_of_new_handoff')
    }

    stage = reopen ? 'first_use_reopen_boundaries' : 'first_use_boundaries'
    restoredFiles()
    names(outbox, [path.basename(saved)])
    guard(text(saved) === memo.savedText && owner(await state()).latest.id === memo.restoredId)
    guard((await inspect('runs')).length === 0)
    if (reopen) checked('first_use_reopened_only_test_project_and_zero_runs')
    return { projectId: memo.projectId, initialId: memo.initialId }
  } catch {
    // Do not serialize Playwright errors, file contents, host paths or backend IDs.
    requireCheck(false, stage)
  }
}

module.exports = { firstUseSetup, firstUseSession }
