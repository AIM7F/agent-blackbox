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
const summary = path.join(docs, 'verification.html')
const receipts = {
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
  for (const item of ['verification.html', 'start.html', ...expected]) regular(path.join(docs, item))
  const proof = path.join(docs, 'acceptance-results', 'windows-archive-soak')
  const service = JSON.parse(fs.readFileSync(proof + '-review.json', 'utf8'))
  assert.equal(service.result, 'PASS')
  assert.equal(service.receipt_sha256.service, crypto.createHash('sha256').update(fs.readFileSync(proof + '.json')).digest('hex'))
  assert.equal(service.service.requested_seconds, 3600)
  assert.equal(service.service.initial_files, 5001)
  const link = pathToFileURL(summary).href
  result.page_sha256 = crypto.createHash('sha256').update(fs.readFileSync(summary)).digest('hex')
  const preview = process.argv.includes('--preview') && fs.mkdtempSync(path.join(os.tmpdir(), 'abx-qa-'))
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
        await expect(article.locator('.eyebrow a')).toContainText('0.1.3')
        await expect(article.locator('.facts a[href$="archive-pair.json"]')).toContainText('360')
        await expect(article.locator('a[href$="archive-moved.json"]')).toBeVisible()
        await expect(article.locator('a[href$="archive-soak.json"]')).toContainText(String(service.service.saves))
        await expect(article.locator('a[href$="archive-soak.json"]').locator('..')).toContainText(service.service.slowest_save_seconds.toFixed(3))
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
