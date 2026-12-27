'use strict'
// Offline coverage of the actual bilingual results page. No application startup.
const assert = require('node:assert/strict')
const crypto = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { chromium, expect } = require('@playwright/test')
const docs = path.resolve(__dirname, '..', 'docs')
const current = process.argv.includes('--move')
const filename = current ? 'verification-0.1.4.html' : 'verification.html'
const summary = path.join(docs, filename)
const receipts = current ? {
  move: ['package', 'paired', 'first-use', 'window-review', 'transfer', 'transfer-review', 'two-guests',
    'multi-project', 'restart', 'stress', 'storage', 'staging', 'runtime', 'soak', 'soak-review', 'upgrade',
    'superseded-stress', 'withdrawn-reproduction', 'interruption-source', 'packaged-crashes', 'publications',
    'extra-capture', 'poll-recheck',
    'timeline', 'packed', 'queue', 'issues', 'renderer', 'boundaries', 'privacy'],
  audit: ['mixed', 'mixed-interruption'],
} : {
  archive: ['first-use', 'moved', 'multi-project', 'package', 'packed', 'pair', 'renderer', 'restart', 'soak', 'soak-review', 'stress', 'queue', 'upgrade', 'window-review'],
  consent: ['guest-failures', 'guest-incomplete', 'guest-precheck', 'guest-repeat', 'guest-timeout', 'rapid', 'spaced'],
  patch: ['beginner-incomplete', 'service-interrupted', 'tray-interrupted'],
  audit: ['package', 'first-use', 'desktop-120-review', 'service-interrupted', 'guest', 'application-restart', 'multi',
    'mixed', 'mixed-build', 'mixed-interruption', 'rapid', 'spaced'],
}
const expected = Object.entries(receipts).flatMap(([prefix, files]) =>
  files.map(name => 'acceptance-results/windows-' + prefix + '-' + name + '.json'))
const result = { status: 'FAIL', checks: [], unexpected_requests: 0, errors: 0 }

function regular(item) {
  assert.equal(fs.realpathSync.native(item), item)
  const info = fs.lstatSync(item)
  assert(info.isFile() && info.nlink === 1 && info.size < 256 * 1024)
}

async function trial() {
  for (const item of [filename, 'start.html', ...expected]) regular(path.join(docs, item))
  const prefix = current ? 'move' : 'archive'
  const proof = path.join(docs, 'acceptance-results', 'windows-' + prefix + '-soak')
  const evidence = key => JSON.parse(fs.readFileSync(path.join(docs, 'acceptance-results', 'windows-move-' + key + '.json'), 'utf8'))
  if (current) {
    const pair = evidence('paired')
    const transfer = evidence('transfer-review')
    const growth = evidence('storage')
    const staging = evidence('staging')
    const extra = evidence('extra-capture')
    const repeat = evidence('poll-recheck')
    assert.equal(extra.result, 'FAIL')
    assert.equal(extra.unit_summary.passed, 442)
    assert.equal(extra.unit_summary.failures, 1)
    assert.equal(repeat.result, 'PASS')
    assert.equal(repeat.backend_sha256, evidence('packed').source_sha256)
    assert.equal(repeat.probe_sha256, extra.probe_sha256)
    assert.equal(repeat.extended_rounds, 180)
    assert.equal(repeat.reproduction.rows.length, 3)
    assert.equal(repeat.reproduction.original_case_pass, true)
    for (const item of repeat.reproduction.rows) {
      assert.equal(item.extra, false)
      assert.equal(item.after_delete, item.before)
    }
    const pkg = evidence('package')
    assert.equal(staging.result, 'PASS')
    assert.equal(staging.installer_sha256, pkg.installer_sha256)
    assert.equal(staging.portable_sha256, pkg.portable_sha256)
    assert.equal(staging.checks.length, 5)
    assert.equal(staging.copies_absent, 10)
    assert.equal(staging.staged_package_bytes, (pkg.installer_bytes + pkg.portable_bytes) * 5)
    for (const item of staging.checks) {
      assert.equal(item.verified_disposal, true)
      assert.equal(item.temporary_packages_absent, 2)
    }
    assert.equal(pair.result, 'PASS')
    assert.equal(pair.runs.length, 2)
    assert.equal(pair.portable_sha256, evidence('package').portable_sha256)
    assert.equal(transfer.result, 'PASS')
    assert.equal(transfer.separate_physical_machines_verified, false)
    const two = evidence('two-guests')
    assert.equal(two.result, 'PASS')
    for (const key of ['distinct_run_markers', 'both_guests_stopped', 'same_name_distinct_project_refs',
      'non_overlapping', 'transfer_digest_and_length_match']) assert.equal(two[key], true)
    assert.equal(two.unverified_notes_imported, 1)
    assert.equal(two.roles.sender.versions, 4)
    assert.equal(two.roles.receiver.versions, 1)
    const runtime = evidence('runtime')
    assert.equal(runtime.result, 'PASS')
    assert.equal(runtime.source_sha256, evidence('soak').source_sha256)
    assert.equal(runtime.current.portable_sha256, pair.portable_sha256)
    assert.equal(runtime.current.files_sha256, runtime.measured.files_sha256)
    assert.equal(runtime.measured.portable_sha256, pair.portable_sha256)
    const failed = evidence('superseded-stress')
    const reproduced = evidence('withdrawn-reproduction')
    const barriers = evidence('publications')
    assert.equal(failed.result, 'FAIL')
    assert.equal(failed.stress.cycles_checked, 5)
    assert.equal(reproduced.result, 'FAIL')
    assert.equal(reproduced.fixed_points.passed, 3)
    assert.equal(reproduced.fixed_points.checked, 8)
    assert.equal(reproduced.stress.stress.failure_diagnostic.after_restart_attempt.temporary_names, 1)
    assert.equal(barriers.drivers_sha256['acceptance/test_crash_publication.py'], reproduced.driver_sha256)
    assert.equal(barriers.source_sha256, runtime.source_sha256)
    assert.equal(barriers.result, 'PASS')
    assert.equal(barriers.standalone_cases, 87)
    for (const [group, count] of Object.entries({boundaries:8, undo:10, conflicts:17, tomb:8, witness:40, accounting:4})) {
      const exercise = barriers.groups[group]
      assert.equal(exercise.result, 'PASS')
      assert.equal(exercise.checked, count)
      assert.equal(exercise.passed, count)
      assert.equal(exercise.cases.length, count)
      assert(exercise.cases.every(item => item.result === 'PASS'))
    }
    for (const [item, count, mode] of [['interruption-source', 100, 'source-process'], ['packaged-crashes', 60, 'packaged-interpreter']]) {
      const check = evidence(item)
      assert.equal(check.source_sha256, runtime.source_sha256)
      assert.equal(check.result, 'PASS')
      assert.equal(check.mode, mode)
      assert.equal(check.stress.cycles_requested, count)
      assert.equal(check.stress.cycles_checked, count)
      assert.equal(check.stress.before_state_observed + check.stress.after_state_observed, count)
    }
    assert.equal(runtime.current.count, runtime.measured.count)
    assert(runtime.current.count > 32)
    assert.equal(growth.result, 'PASS')
    assert.equal(growth.initial.blocks, growth.unchanged.blocks)
    assert.equal(growth.verified_versions, growth.final.versions)
    assert.equal(growth.source_sha256, evidence('packed').source_sha256)
  }
  const service = JSON.parse(fs.readFileSync(proof + '-review.json', 'utf8'))
  assert.equal(service.result, 'PASS')
  assert.equal(service.receipt_sha256.service, crypto.createHash('sha256').update(fs.readFileSync(proof + '.json')).digest('hex'))
  assert.equal(service.service.requested_seconds, 3600)
  assert.equal(service.service.initial_files, 5001)
  const link = pathToFileURL(summary).href
  result.page_sha256 = crypto.createHash('sha256').update(fs.readFileSync(summary)).digest('hex')
  const preview = process.argv.includes('--preview') && fs.mkdtempSync(path.join(os.tmpdir(), current ? 'abx-move-' : 'abx-qa-'))
  const browser = await chromium.launch({
    ...(fs.existsSync(chromium.executablePath()) ? {executablePath:chromium.executablePath()} : {channel:'chrome'}),
    args:['--disable-background-networking','--disable-extensions','--disable-sync','--disable-component-update'],
  })
  try {
    const context = await browser.newContext({ offline:true, javaScriptEnabled:false, serviceWorkers:'block',
      acceptDownloads:false, reducedMotion:'reduce' })
    const page = await context.newPage()
    page.on('pageerror', () => result.errors++)
    page.on('console', m => { if (m.type() === 'error') result.errors++ })
    page.on('request', request => { if (request.url() !== link) result.unexpected_requests++ })
    await page.goto(link)
    await expect(page.locator('script,iframe,form,object,embed,video,audio')).toHaveCount(0)
    const fit = async () => assert(await page.evaluate(() => {
      const all = document.querySelectorAll('h1,h2,h3,p,li,dd,dt,a,label,summary')
      return document.documentElement.scrollWidth <= innerWidth && [...all].every(el =>
        [...el.getClientRects()].every(r => r.left >= -1 && r.right <= innerWidth + 1))
    }))
    for (const width of [320, 390, 680, 940, 1280]) {
      await page.setViewportSize({width,height:900})
      for (const [id, lang] of [['zh','zh-Hant'],['en','en']]) {
        await page.locator('label[for=' + id + ']').click()
        const article = page.locator('article[lang="' + lang + '"]')
        await expect(article).toBeVisible()
        await expect(page.locator('article:visible')).toHaveCount(1)
        await expect(article.getByRole('heading',{level:1})).toHaveCount(1)
        await expect(article.locator('.facts strong')).toHaveText(id === 'zh' ? ['2 個專案', '2 次'] : ['2 projects', '2 runs'])
        await expect(article.locator('.eyebrow a')).toContainText(current ? '0.1.4' : '0.1.3')
        if (current) {
          await expect(article.locator('.facts a[href$="move-paired.json"]')).toContainText('443')
          await expect(article.locator('a[href$="move-transfer.json"]')).toBeVisible()
          await expect(article.locator('a[href$="move-storage.json"]')).toContainText(String(evidence('storage').verified_versions))
          await expect(article.locator('a[href$="move-staging.json"]')).toContainText(String(evidence('staging').checks.length))
          await expect(article.locator('a[href$="move-poll-recheck.json"]')).toContainText(String(evidence('poll-recheck').extended_rounds))
          await expect(article.locator('.method')).toContainText((evidence('first-use').first_use.first_save_ms / 1000).toFixed(3))
        } else {
          await expect(article.locator('.facts a[href$="archive-pair.json"]')).toContainText('360')
          await expect(article.locator('a[href$="archive-moved.json"]')).toBeVisible()
        }
        const soak = article.locator('a[href$="' + prefix + '-soak.json"]')
        await expect(soak).toContainText(String(service.service.saves))
        await expect(soak.locator('..')).toContainText(service.service.slowest_save_seconds.toFixed(3))
        const hrefs = await article.locator('a').evaluateAll(links => links.map(el => el.getAttribute('href')))
        assert.deepEqual(new Set(hrefs), new Set(['start.html', ...expected]))
        assert(await page.locator('header a').evaluateAll(links => links.every(el => el.getAttribute('href') === 'start.html')))
        await fit()
        if (preview && [390,1280].includes(width)) {
          await page.screenshot({path:path.join(preview, id + '-' + width + '.png'),fullPage:true})
        }
        const methods = article.locator('details')
        await expect(methods).toHaveCount(2)
        for (const section of await methods.all()) {
          await section.locator('summary').focus()
          await page.keyboard.press('Enter')
          await expect(section.locator('p').first()).toBeVisible()
          await fit()
          await page.keyboard.press('Space')
          await expect(section.locator('p').first()).toBeHidden()
        }
        result.checks.push(id + '-' + width)
      }
    }
    await page.locator('#en').focus()
    await page.keyboard.press('ArrowLeft')
    await expect(page.locator('#zh')).toBeChecked()
    result.checks.push('keyboard-locale')
    await page.emulateMedia({media:'print'})
    await expect(page.locator('.language')).toBeHidden()
    assert(await page.locator('article:visible details p').evaluateAll(ps =>
      ps.length > 0 && ps.every(p => p.getBoundingClientRect().height > 0)))
    result.checks.push('print-includes-methods')
    assert.equal(result.errors + result.unexpected_requests, 0)
    if (preview) process.stderr.write('Preview folder ' + path.basename(preview) + '\n')
    result.status = 'PASS'
  } finally {
    await browser.close()
  }
}
trial().catch(error => {
  result.line = Number(/\bverification\.cjs:(\d+)/.exec(error.stack || '')?.[1] || 0)
  process.exitCode = 1
}).finally(() => process.stdout.write(JSON.stringify(result) + '\n'))
