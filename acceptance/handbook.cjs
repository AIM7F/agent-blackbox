'use strict'
// Check the exact single-file export under file:// in an offline disposable browser.
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const assert = require('node:assert/strict')
const {execFileSync} = require('node:child_process')
const {pathToFileURL} = require('node:url')
const {chromium} = require('playwright')
const {expect} = require('@playwright/test')
const root = path.resolve(__dirname, '..')
const evidence = {status:'INCOMPLETE', scope:'offline-single-file-guide', checks:[], unexpectedRequests:0}
async function run() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(),'abx-quick-start-'))
  const file = path.join(dir, '圖解入門.html')
  const link = pathToFileURL(file).href
  execFileSync('python', ['-I','-B','scripts/handbook.py','--output',file], {cwd:root, windowsHide:true})
  const browser = await chromium.launch({
    ...(fs.existsSync(chromium.executablePath()) ? {executablePath:chromium.executablePath()} : {channel:'chrome'}),
    headless:true, chromiumSandbox:true,
    args:['--disable-background-networking','--disable-extensions','--disable-sync','--disable-component-update'],
  })
  try {
    const context = await browser.newContext({offline:true, serviceWorkers:'block', acceptDownloads:false})
    const page = await context.newPage()
    const problems = []
    page.on('pageerror', () => problems.push('page'))
    page.on('console', m => {if (m.type() === 'error') problems.push('console')})
    page.on('request', r => { if (r.url() !== link && !r.url().startsWith('data:')) evidence.unexpectedRequests++ })
    await page.goto(link)
    assert(await page.evaluate(() => document.images.length === 3 && [...document.images].every(img =>
      img.naturalWidth > 0 && img.src.startsWith('data:image/png;base64,'))))
    const fit = async () => assert(await page.evaluate(() =>
      document.documentElement.scrollWidth <= window.innerWidth + 1 &&
      [...document.querySelectorAll('summary, img, label, p, strong')].every(el =>
        el.offsetWidth === 0 || el.getBoundingClientRect().right <= window.innerWidth + 1)))
    for (const width of [320,390,768,1000,1280]) {
      await page.setViewportSize({width,height:850})
      for (const [name, lang, title] of [['zh','zh-Hant','先存好第一個版本'],['en','en','Save your first version']]) {
        await page.locator('label[for=' + name + ']').click()
        const guide = page.locator('article[lang="' + lang + '"]')
        await expect(guide.getByRole('heading',{level:1})).toHaveText(title)
        await expect(page.locator('article:visible')).toHaveCount(1)
        await expect(guide.getByRole('listitem')).toHaveCount(3)
        await fit()
        if (process.argv.includes('--preview') && [390,1280].includes(width)) {
          await page.screenshot({path:path.join(dir,name + '-' + width + '.png'), fullPage:true})
        }
        const toggles = guide.locator('details')
        await expect(toggles).toHaveCount(6)
        await expect(toggles.nth(3).locator('summary')).toHaveText(
          name === 'zh' ? '工程資料夾移走了' : 'The project folder moved')
        for (const d of await toggles.all()) {
          await d.locator('summary').focus()
          await page.keyboard.press('Enter')
          await expect(d.locator('p').first()).toBeVisible()
          await fit()
          await page.keyboard.press('Space')
          await expect(d.locator('p').first()).toBeHidden()
        }
        evidence.checks.push(name + '-' + width)
      }
    }
    await page.locator('#en').focus()
    await page.keyboard.press('ArrowLeft')
    await expect(page.locator('#zh')).toBeChecked()
    await page.emulateMedia({media:'print'})
    await expect(page.locator('.language')).toBeHidden()
    assert(await page.locator('article:visible details p').evaluateAll(ps =>
      ps.length > 0 && ps.every(p => p.getBoundingClientRect().height > 0)))
    evidence.checks.push('keyboard-language','print-closed-topics')
    assert.deepEqual(problems,[])
    assert.equal(evidence.unexpectedRequests,0)
    if (process.argv.includes('--preview')) process.stderr.write('Preview folder ' + path.basename(dir) + '\n')
    evidence.status = 'PASS'
  } finally {
    await browser.close()
    if (!process.argv.includes('--preview')) {
      fs.unlinkSync(file)
      fs.rmdirSync(dir)
    }
  }
}
run().catch(error => {
  evidence.status = 'FAIL'
  evidence.line = Number(/\bhandbook\.cjs:(\d+)/.exec(error.stack || '')?.[1] || 0)
  process.exitCode = 1
}).finally(() => process.stdout.write(JSON.stringify(evidence) + '\n'))
