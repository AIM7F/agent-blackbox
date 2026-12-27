'use strict'
// Test the real desktop bridge parser and shutdown contract without launching Electron or any CLI.
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { PassThrough } = require('node:stream')
const { test } = require('node:test')
const processes = require('node:child_process')
const path = require('node:path')
const { instanceGuard } = require('../desktop/bridge.cjs')

const tick = () => new Promise(resolve => setImmediate(resolve))

test('instance comparison sends only a digest of effective launch settings', () => {
  const source = { CODEX_HOME: 'sample-home', HTTPS_PROXY: 'http://sample.invalid', BLACKBOX_AGY_MODEL: 'gemini-example' }
  const context = settings => instanceGuard({ source: settings }).data
  const data = context(source)
  assert.deepEqual(Object.keys(data), ['context'])
  assert.match(data.context, /^[0-9a-f]{64}$/)
  assert.deepEqual(context({ ...source, UNRELATED: 'ignored', NODE_OPTIONS: 'ignored' }), data)
  assert.deepEqual(context(Object.fromEntries(Object.entries(source).reverse())), data)
  for (const key of ['CODEX_HOME', 'GEMINI_CLI_HOME', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
    'BLACKBOX_AGY_MODEL', 'BLACKBOX_AGY_PROXY_PORT', 'BLACKBOX_AGY_EXPECTED_EXIT', 'BLACKBOX_AGY_UPSTREAM_PORT']) {
    assert.notEqual(context({ ...source, [key]: 'different' }).context, data.context)
  }
})

test('early activations wait for the window, retain a mismatch and leave the first context intact', async () => {
  let shown = 0, warned = 0
  const guard = instanceGuard({ source: {}, show() { shown++ }, warn() { warned++ } })
  const same = instanceGuard({ source: {} }).data
  guard.activate(instanceGuard({ source: { CODEX_HOME: 'another' } }).data)
  guard.activate(same)
  await tick()
  assert.deepEqual([shown, warned], [0, 0])
  assert.equal(guard.ready(), true)
  await tick()
  assert.deepEqual([shown, warned], [1, 1])
  assert.deepEqual(guard.data, same)
  assert.equal(guard.ready(), false)
})

test('matching contexts stay quiet, unknown context warns once per dialog and cooldown', async () => {
  let time = 0, shown = 0, warned = 0, close
  const guard = instanceGuard({
    source: {}, now: () => time, show() { shown++ },
    warn() { warned++; return new Promise(resolve => { close = resolve }) }
  })
  assert.equal(guard.ready(), false)
  guard.activate(instanceGuard({ source: {} }).data)
  await tick()
  assert.deepEqual([shown, warned], [1, 0])
  guard.activate(undefined)
  await tick()
  time = 50000
  guard.activate(null)
  await tick()
  assert.equal(warned, 1)
  close()
  await tick()
  guard.activate({})
  await tick()
  assert.equal(warned, 1)
  time += 30000
  guard.activate({})
  await tick()
  assert.deepEqual([shown, warned], [5, 2])
  close()
  await tick()
})

test('an unavailable local environment cannot compare equal to another missing digest', async () => {
  let warned = 0
  const guard = instanceGuard({
    source: { get PATH() { throw new Error('unavailable') } },
    show() {}, warn() { warned++ }
  })
  assert.deepEqual(guard.data, {})
  guard.ready()
  guard.activate({})
  await tick()
  assert.equal(warned, 1)
})

function open(t) {
  const child = new EventEmitter()
  child.stdin = new PassThrough()
  child.stdout = new PassThrough()
  const sent = []
  const calls = []
  const previous = processes.spawn
  child.stdin.on('data', chunk => sent.push(JSON.parse(chunk)))
  processes.spawn = (program, argv, options) => {
    calls.push({ program, argv, options })
    return child
  }
  let api
  try {
    delete require.cache[require.resolve('../desktop/bridge.cjs')]
    api = require('../desktop/bridge.cjs')
  } finally {
    processes.spawn = previous
  }
  const root = path.resolve('sample-install')
  const resources = path.join(root, 'resources')
  let stopped = 0
  const bridge = new api.ServiceBridge({
    packaged: true, root, resources, data: path.join(root, 'test-data'),
    onStopped() { stopped++ }
  })
  const respond = response => child.stdout.write(JSON.stringify(response) + '\n')
  t.after(() => {
    child.emit('close', 0)
    child.stdin.destroy()
    child.stdout.destroy()
  })
  return { bridge, child, sent, respond, calls, resources, stopped: () => stopped, env: api.serviceEnvironment }
}

test('bundled runtime selection never reaches a machine Python or a shell', () => {
  const { serviceCommand, serviceEnvironment } = require('../desktop/bridge.cjs')
  const resources = path.join(process.cwd(), 'Program Files', '独立 程序', 'resources')
  const data = path.join(process.cwd(), 'Élise 林', 'Personal Library')
  const input = { packaged: true, root: 'unused', data, resources }
  for (const os of ['win32', 'linux', 'darwin']) {
    const item = serviceCommand(input, os)
    assert.equal(item.runtime, path.join(resources, 'runtime'))
    assert.equal(item.executable, path.join(item.runtime, os === 'win32' ? 'python.exe' : 'bin/python3.13'))
    assert.deepEqual(item.args.slice(-4), ['-m', 'blackbox', '--data', data])
    assert.equal(item.args.includes('-S'), os !== 'win32')
    const example = { https_proxy: 'local-only', NO_PROXY: 'localhost', GITHUB_TOKEN: 'never', LD_PRELOAD: 'never' }
    assert.deepEqual(serviceEnvironment(false, example, os), os === 'win32'
      ? { NO_PROXY: 'localhost' } : { NO_PROXY: 'localhost', https_proxy: 'local-only' })
    assert.deepEqual(serviceEnvironment(true, example, os), {})
  }
  assert.throws(() => serviceCommand(input, 'unrecognized'))
})

test('only the packaged runtime and allowlisted settings cross the process boundary', t => {
  const { calls, resources, env } = open(t)
  assert.equal(calls.length, 1)
  const { program, argv, options } = calls[0]
  assert.equal(program, path.join(resources, 'runtime', process.platform === 'win32' ? 'python.exe' : 'bin/python3.13'))
  assert.deepEqual(argv.slice(0, -1), ['-E', '-s', '-B', ...(process.platform === 'win32' ? [] : ['-S']), '-u', '-m', 'blackbox', '--data'])
  assert.equal(options.shell, false)
  assert.equal(options.windowsHide, true)
  assert.deepEqual(options.stdio, ['pipe', 'pipe', 'ignore'])
  for (const name of ['NODE_OPTIONS', 'PYTHONHOME', 'PYTHONPATH', 'GITHUB_TOKEN', 'OPENAI_API_KEY', 'GOOGLE_API_KEY', 'ANTHROPIC_API_KEY']) {
    assert.equal(Object.hasOwn(options.env, name), false)
  }
  for (const name of ['PATH', 'USERPROFILE', 'HTTP_PROXY', 'ALL_PROXY', 'CODEX_HOME', 'BLACKBOX_AGY_EXPECTED_EXIT']) {
    assert.equal(Object.hasOwn(env(true), name), false)
  }
})

test('split UTF-8 and out-of-order responses preserve the correct request', async t => {
  const { bridge, sent, child } = open(t)
  const a = bridge.request('state')
  const b = bridge.request('history', { project: 'example' })
  assert.deepEqual(sent.map(r => r.id), [1, 2])
  const wire = Buffer.from('{"id":2,"result":"保存成功"}\n{"id":1,"result":false}\n')
  for (const byte of wire) child.stdout.write(Buffer.of(byte))
  assert.deepEqual(await Promise.all([a, b]), [false, '保存成功'])
  assert.equal(bridge.pending.size, 0)
})

test('user-facing operation errors leave the transport open', async t => {
  const { bridge, respond } = open(t)
  const error = assert.rejects(bridge.request('history'), /Select the project/)
  respond({ id: 1, error: { message: 'Select the project', code: 'invalid_request' } })
  await error
  const good = bridge.request('state')
  respond({ id: 2, result: null })
  assert.equal(await good, null)
})

for (const input of [
  'null', '{', '[]', '{"id":1}', '{"id":"1","result":true}', '{"id":9,"result":0}',
  '{"id":1,"error":null}', '{"id":1,"error":{"message":"oops"}}',
  '{"id":1,"error":{"message":"oops","code":"bad"},"result":true}'
]) {
  test('reject invalid IPC response ' + input, async t => {
    const { bridge, child, stopped } = open(t)
    const a = assert.rejects(bridge.request('state'), /Reopen/)
    const b = assert.rejects(bridge.request('capture'), /Reopen/)
    child.stdout.write(input + '\n')
    await Promise.all([a, b])
    assert.equal(child.stdin.writableEnded, true)
    assert.equal(stopped(), 0)
    assert.equal(bridge.pending.size, 0)
    await assert.rejects(bridge.request('state'), /Reopen/)
    child.emit('close', 1)
    assert.equal(stopped(), 1)
  })
}

test('only the first response for an id is accepted', async t => {
  const { bridge, respond } = open(t)
  const a = bridge.request('state')
  const b = assert.rejects(bridge.request('history'), /Reopen/)
  respond({ id: 1, result: 'first' })
  respond({ id: 1, result: 'duplicate' })
  assert.equal(await a, 'first')
  await b
})

test('shutdown drains pending work, closes the pipe and never requests a restart', async t => {
  const { bridge, child, sent, respond, stopped } = open(t)
  const pending = bridge.request('capture')
  const shutdown = bridge.shutdown()
  await assert.rejects(bridge.request('capture'), /Reopen/)
  assert.equal(sent.at(-1).method, 'shutdown')
  assert.equal(child.stdin.writableEnded, false)
  respond({ id: 1, result: 'captured' })
  respond({ id: 2, result: true })
  assert.equal(await pending, 'captured')
  await shutdown
  assert.equal(child.stdin.writableEnded, true)
  child.emit('close', 0)
  assert.equal(stopped(), 0)
  await bridge.shutdown()
  assert.equal(sent.length, 2)
})

test('request limits protect service without closing it and reserve a shutdown slot', async t => {
  const { bridge, sent, respond } = open(t)
  await assert.rejects(bridge.request('edit', { text: '文'.repeat(720000) }), /fewer files/)
  assert.equal(sent.length, 0)
  const work = Array.from({ length: 64 }, () => bridge.request('state'))
  await assert.rejects(bridge.request('state'), /fewer files/)
  const done = bridge.shutdown()
  assert.equal(sent.length, 65)
  for (const { id } of sent) respond({ id, result: true })
  await Promise.all([...work, done])
})

test('a truncated service response and process loss is never a successful save', async t => {
  const { bridge, child, stopped } = open(t)
  const job = assert.rejects(bridge.request('capture'), /Reopen/)
  child.stdout.write('{"id":1,"result":true}')
  child.emit('error', new Error('private error'))
  await job
  assert.equal(stopped(), 0)
  child.emit('close', 1)
  assert.equal(stopped(), 1)
})
