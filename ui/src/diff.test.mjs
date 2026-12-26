import assert from 'node:assert/strict'
import test from 'node:test'
import { diffLines } from './diff.ts'

function assertRoundTrip(before, after) {
  const diff = diffLines(before, after)
  assert.ok(diff)
  const oldLines = diff.filter(row => row.kind !== 'added')
  const newLines = diff.filter(row => row.kind !== 'deleted')
  assert.equal(oldLines.map(row => row.text).join('\n'), before ?? '')
  assert.equal(newLines.map(row => row.text).join('\n'), after ?? '')
  for (const [index, row] of oldLines.entries()) assert.equal(row.before, index + 1)
  for (const [index, row] of newLines.entries()) assert.equal(row.after, index + 1)
}

test('repeated lines bordering an identical suffix stay on the correct side', () => {
  for (const [a, b] of [
    ['a\nb\nb\na', 'b\na'],
    ['prefix\none\nshared\nshared\nend', 'prefix\nshared\nend'],
    ['\n\n\na\n\n', '\n\na\n\n'],
    [null, '\n'],
    [null, ''],
    ['unchanged', 'unchanged'],
  ]) {
    assertRoundTrip(a, b)
    assertRoundTrip(b, a)
  }
})

test('the preview reconstructs both texts across 20,000 seeded edits', () => {
  let seed = 292831
  function random(upper) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
    return Math.floor(seed / 0x100000000 * upper)
  }
  const values = ['', 'a', 'b', 'a', 'c', '汉字', 'привіт', '🥭']
  function sample() {
    return Array.from({ length: random(24) }, () => values[random(values.length)]).join('\n')
  }
  for (let i = 0; i < 20000; i++) assertRoundTrip(sample(), sample())
})

test('large comparisons fall back to bounded plain-text previews', () => {
  assert.equal(diffLines('a\n'.repeat(2000), 'a\n'.repeat(2000)), null)
  assert.equal(diffLines('a\n'.repeat(700), 'b\n'.repeat(700)), null)
})

