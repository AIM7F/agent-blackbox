'use strict'
// Keep the first-use and mixed-provider seeds public and free of generated output.
// This check reads the test definitions as text. It cannot run an agent.
const assert = require('node:assert/strict')
const test = require('node:test')
const fs = require('node:fs')
const path = require('node:path')
const {createHash} = require('node:crypto')
const sample = path.resolve(__dirname, '..', 'docs', 'practice')

function names(folder, expected) {
  const info = fs.lstatSync(folder)
  assert(info.isDirectory() && !info.isSymbolicLink())
  assert.deepEqual(fs.readdirSync(folder).sort(), expected)
}

function input(folder, filename) {
  const file = path.join(sample, folder, filename)
  const info = fs.lstatSync(file)
  assert(info.isFile() && info.nlink === 1 && info.size < 2048)
  return fs.readFileSync(file, 'utf8')
}

test('Cafe contains just the two text files in the first-use case', () => {
  names(sample, ['Cafe', 'Clock', 'README.md'])
  names(path.join(sample, 'Cafe'), ['Hours.md', 'Menu.md'])
  const setup = fs.readFileSync(path.join(__dirname, 'first_use.cjs'), 'utf8')
  for (const [variable, file, text] of [['menu', 'Menu.md', 'Tea 5'], ['hours', 'Hours.md', '9']]) {
    assert.equal(input('Cafe', file), text)
    assert(setup.includes("const " + variable + " = '" + file + "'"))
    assert(setup.includes("fs.writeFileSync(path.join(project, " + variable + "), '" + text + "', { flag: 'wx' })"))
  }
})

test('Clock includes exactly the public collaboration input and no implementation', () => {
  names(path.join(sample, 'Clock'), ['SPEC.md'])
  const spec = input('Clock', 'SPEC.md')
  assert.equal(createHash('sha256').update(spec).digest('hex'),
    '93be9ce44a129f545dc81ce13115e3861316e6e64ee26bb4bd0a22a0bf469b7c')
  const source = fs.readFileSync(path.join(__dirname, 'live_desktop.cjs'), 'utf8').replaceAll('\r\n', '\n')
  const description = source.split('const goal = [\n')[1].split("].join(' ')")[0].trimEnd().split('\n')
  const request = description.map(line => /^  '([^']+)',$/.exec(line)[1]).join(' ')
  assert.equal(spec, request + '\n')
  assert(source.includes("const spec = Buffer.from(goal + '\\n')"))
  assert(source.includes("await id('run-goal').fill(goal)"))
})
