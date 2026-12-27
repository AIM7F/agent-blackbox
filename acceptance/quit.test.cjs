'use strict'
// Synthetic clock and replies. Never load Electron or launch the service.
const assert = require('node:assert/strict')
const { test } = require('node:test')
const { quitGuard } = require('../desktop/bridge.cjs')

function fixture(check, answer = () => false) {
  const calls = { deadlines: [], prompts: 0, exits: [], delay: 0, cancelled: 0 }
  let alarm
  const guard = quitGuard({
    now: () => 1000,
    later: (callback, ms) => { calls.delay = ms; alarm = callback; return 1 },
    cancel: () => { alarm = null; calls.cancelled++ },
    check: deadline => { calls.deadlines.push(deadline); return check() },
    ask: () => { calls.prompts++; return answer() },
    leave: unconfirmed => calls.exits.push(unconfirmed)
  })
  return { guard, calls, expire: () => alarm() }
}

test('a complete check proceeds without asking, even when no projects are active', async () => {
  for (const checked of [0, 2]) {
    const { guard, calls } = fixture(() => ({ checked, unconfirmed: 0 }))
    assert.equal(await guard.request(), true)
    assert.deepEqual(calls.exits, [false])
    assert.equal(calls.prompts, 0)
    assert.equal(calls.cancelled, 1)
    assert.equal(guard.pending, false)
  }
})

test('extra clicks during the same check do not request extra scans or exits', async () => {
  let done
  const { guard, calls } = fixture(() => new Promise(resolve => { done = resolve }))
  const checking = guard.request()
  assert.equal(guard.pending, true)
  assert.equal(await guard.request(), false)
  done({ checked: 2, unconfirmed: 0 })
  assert.equal(await checking, true)
  assert.equal(calls.deadlines.length, 1)
  assert.deepEqual(calls.exits, [false])
})

test('missing or incomplete results require affirmative permission to leave', async () => {
  for (const report of [null, {}, { checked: -1, unconfirmed: 0 }, { checked: '0', unconfirmed: 0 },
    { checked: 2, unconfirmed: 1 }, { checked: 0, unconfirmed: false }]) {
    const { guard, calls } = fixture(() => report)
    assert.equal(await guard.request(), false)
    assert.equal(calls.prompts, 1)
    assert.deepEqual(calls.exits, [])
    assert.equal(guard.pending, false)
  }
})

test('service loss offers a real choice without automatically retrying', async () => {
  let answer = false
  const { guard, calls } = fixture(() => Promise.reject(new Error('offline')), () => answer)
  assert.equal(await guard.request(), false)
  assert.equal(calls.deadlines.length, 1)
  answer = true
  assert.equal(await guard.request(), true)
  assert.deepEqual(calls.exits, [true])
  assert.equal(calls.deadlines.length, 2)
})

test('a timeout permits leaving and an eventual late response cannot exit twice', async () => {
  let done
  const { guard, calls, expire } = fixture(() => new Promise(resolve => { done = resolve }), () => true)
  const checking = guard.request()
  assert.ok(calls.delay > 0 && calls.delay <= 15000)
  assert.deepEqual(calls.deadlines, [1000 + calls.delay])
  expire()
  assert.equal(await checking, true)
  done({ checked: 1, unconfirmed: 0 })
  await Promise.resolve()
  assert.equal(calls.prompts, 1)
  assert.deepEqual(calls.exits, [true])
})

test('cancelling or losing the native prompt keeps the app open', async () => {
  for (const answer of [() => ({ response: 0 }), () => { throw new Error('closed') }]) {
    const { guard, calls } = fixture(() => { throw new Error('unavailable') }, answer)
    assert.equal(await guard.request(), false)
    assert.equal(guard.pending, false)
    assert.deepEqual(calls.exits, [])
  }
})
