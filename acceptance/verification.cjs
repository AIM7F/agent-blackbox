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
const expected = ['package', 'first-use', 'desktop-120-review', 'service-interrupted', 'guest', 'application-restart', 'multi',
  'inspection', 'merge', 'rapid', 'spaced'].map(name => {
    const series = ['inspection', 'merge'].includes(name) ? 'delivery' : 'audit'
    return 'acceptance-results/windows-' + series + '-' + name + '.json'
  })
const result = { status: 'FAIL', checks: [], unexpected_requests: 0, errors: 0 }

function regular(item) {
  assert.equal(fs.realpathSync.native(item), item)
  const info = fs.lstatSync(item)
  assert(info.isFile() && info.nlink === 1 && info.size < 256 * 1024)
}

async function trial() {
  for (const item of ['verification.html', 'start.html', ...expected]) regular(path.join(docs, item))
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
        await expect(article.locator('.facts strong')).toHaveText(['240 / 240', '331 / 331'])
        const hrefs = await article.locator('a').evaluateAll(links => links.map(el => el.getAttribute('href')))
        assert.deepEqual(new Set(hrefs), new Set(['start.html', ...expected]))
        assert(await page.locator('header a').evaluateAll(links => links.every(el => el.getAttribute('href') === 'start.html')))
        await fit()
        if (preview && [390,1280].includes(width)) {
          await page.screenshot({path:path.join(preview, id + '-' + width + '.png'),fullPage:true})
        }
        const question = article.locator('details summary').first()
        await question.focus()
        await page.keyboard.press('Enter')
        await expect(article.locator('details p').first()).toBeVisible()
        await fit()
        await page.keyboard.press('Space')
        await expect(article.locator('details p').first()).toBeHidden()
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
