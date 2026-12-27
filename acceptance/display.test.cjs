'use strict'

// node --test acceptance/display.test.cjs
// No Electron, monitors, registry, filesystem access or provider processes.
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { test } = require('node:test')
const { windowLayout, followDisplays, trayProjectLabels, loginStatus, incompletePortable } = require('../desktop/display.cjs')

const large = { id: 1, scaleFactor: 1, workArea: { x: 0, y: 0, width: 1920, height: 1040 } }
const small = { id: 2, scaleFactor: 1.5, workArea: { x: -911, y: 40, width: 911, height: 472 } }

function inside(bounds, area) {
  assert(bounds.x >= area.x && bounds.y >= area.y)
  assert(bounds.width > 0 && bounds.height > 0)
  assert(bounds.x + bounds.width <= area.x + area.width)
  assert(bounds.y + bounds.height <= area.y + area.height)
}

test('first window uses logical work area, including negative origins and taskbar space', () => {
  assert.deepEqual(windowLayout(large), {
    x: 365, y: 117, width: 1190, height: 806, minWidth: 930, minHeight: 640,
  })
  assert.deepEqual(windowLayout(small), { ...small.workArea, minWidth: 911, minHeight: 472 })
  const extreme = { x: 82, y: -320, width: 490, height: 280 }
  assert.deepEqual(windowLayout({ bounds: extreme, workArea: { ...extreme, width: 0 } }),
    { ...extreme, minWidth: 490, minHeight: 280 })
  assert.equal(windowLayout({ workArea: { width: 0, height: 0 } }), null)
})

test('fit stays inside the work area, preserves a valid resize, and converges after one adjustment', () => {
  const valid = { x: 99, y: 42, width: 1000, height: 700 }
  assert.deepEqual(windowLayout(large, valid), { ...valid, minWidth: 930, minHeight: 640 })
  const areas = [large, small, { workArea: { x: 610, y: -420, width: 1024, height: 415 } }]
  for (const display of areas) {
    for (const [x, y] of [[-5120, -2160], [-500, 5], [0, 0], [1080, 400], [10000, 4000]]) {
      for (const [width, height] of [[320, 240], [940, 680], [1190, 806], [2560, 1440]]) {
        const result = windowLayout(display, { x, y, width, height })
        inside(result, display.workArea)
        assert(result.width >= result.minWidth && result.height >= result.minHeight)
        assert.deepEqual(windowLayout(display, result), result)
      }
    }
  }
})

test('monitor change, DPI change, restore and removal recheck the actual window without changing zoom', () => {
  let display = large
  let bounds = { x: 80, y: 100, width: 1100, height: 750 }
  let minimum = [930, 640], writes = 0, maximized = false, minimized = false
  const screen = Object.assign(new EventEmitter(), { getDisplayMatching: () => display })
  const window = Object.assign(new EventEmitter(), {
    getMinimumSize: () => minimum, getBounds: () => ({ ...bounds }),
    setMinimumSize: (w, h) => { minimum = [w, h] },
    setBounds: next => {
      assert(next.width >= minimum[0] && next.height >= minimum[1])
      bounds = next
      writes++
    },
    isMinimized: () => minimized, isMaximized: () => maximized,
    isFullScreen: () => false, isDestroyed: () => false,
  })
  followDisplays(window, screen)
  assert.equal(writes, 0)
  bounds.x = -15
  window.emit('moved')
  assert.equal(writes, 0) // ordinary drag on the same display
  display = small
  window.emit('move')
  window.emit('moved')
  inside(bounds, small.workArea)
  assert.deepEqual(minimum, [911, 472])
  display = { ...small, scaleFactor: 2, workArea: { x: -650, y: 0, width: 650, height: 345 } }
  screen.emit('display-metrics-changed')
  inside(bounds, display.workArea)
  assert.equal(writes, 2)
  maximized = true
  display = large
  screen.emit('display-removed')
  assert.equal(writes, 2)
  maximized = false
  window.emit('unmaximize')
  inside(bounds, large.workArea)
  assert.deepEqual(minimum, [930, 640])
  minimized = true
  display = small
  screen.emit('display-added')
  assert.equal(writes, 3)
  minimized = false
  window.emit('restore')
  inside(bounds, small.workArea)
  assert.equal(writes, 4)
  window.emit('closed')
  assert.deepEqual(screen.eventNames(), [])
  assert.deepEqual(window.eventNames(), [])
})

test('tray disambiguates repeated names across drives and folders while keeping ordinary names short', () => {
  const project = (root, name = '茶 & 咖啡') => ({ name, root, agent: 'codex', profile: null })
  const labels = trayProjectLabels([
    project('C:\\Users\\User A\\春季\\练习\\茶 & 咖啡'),
    project('D:\\Users\\User A\\春季\\练习\\茶 & 咖啡'),
    project('D:\\Users\\User A\\秋季\\练习\\茶 & 咖啡'),
    project('/work/one/src/Example', 'Example'),
    project('/work/two/src/Example', 'Example'),
    { ...project('E:\\Other\\Unique', 'Unique'), profile: 'private', profile_label: 'R&D\tLab' },
  ])
  assert.equal(new Set(labels).size, labels.length)
  assert(labels[0].includes('茶 && 咖啡') && labels[0].includes('C:\\'))
  assert(labels[1].includes('D:\\') && labels[1].includes('春季'))
  assert(labels[2].includes('秋季') && labels[3].includes('one') && labels[4].includes('two'))
  assert(labels.every(value => !value.includes('User A')))
  assert.equal(labels.at(-1), 'Unique · codex · R&&D Lab')
})

test('launch at sign-in reports the operating system setting, never queries unsupported platforms', () => {
  const options = { name: 'AgentBlackbox', path: 'E:\\个人 资料\\Agent Blackbox.exe', args: ['--background'] }
  let reads = 0, actual = { openAtLogin: true }
  const app = {
    isPackaged: true,
    getLoginItemSettings(arg) {
      reads++
      assert.deepEqual(arg, options)
      if (!actual) throw new Error('denied')
      return actual
    },
  }
  const status = (platform = 'win32', portable = false) => loginStatus(app, platform, portable, options)
  for (const result of [status('darwin'), status('linux'), status('win32', true)]) {
    assert.deepEqual(result, { autostart_supported: false, autostart: false })
  }
  app.isPackaged = false
  assert.equal(status().autostart_supported, false)
  assert.equal(reads, 0)
  app.isPackaged = true
  assert.deepEqual(status(), { autostart_supported: true, autostart: true })
  actual = { openAtLogin: false }
  assert.deepEqual(status(), { autostart_supported: true, autostart: false })
  for (actual of [null, {}, { openAtLogin: true, executableWillLaunchAtLogin: false },
    { openAtLogin: true, launchItems: [{ name: options.name, enabled: false }] }]) {
    assert.deepEqual(status(), { autostart_supported: false, autostart: false, autostart_issue: true })
  }
})

test('missing portable marker is detected on first extraction as well as upgrades', () => {
  const resources = 'E:\\用户 空格\\Agent Blackbox\\App\\resources'
  function probe(text, owner = false) {
    let opened = false, closed = false
    const result = incompletePortable(resources, {
      lstatSync(file) {
        if (file === 'E:\\用户 空格\\Agent Blackbox\\UserData\\.agent-blackbox-owner') return owner ? {} : undefined
        assert.equal(file, 'E:\\用户 空格\\Agent Blackbox\\Readme.txt')
        return text === null ? undefined : { isFile: () => true, isSymbolicLink: () => false }
      },
      openSync(_file, mode) { assert.equal(mode, 'r'); opened = true; return 5 },
      readSync(fd, buffer) {
        assert.equal(fd, 5)
        assert(buffer.length <= 48)
        return Buffer.from(text).copy(buffer)
      },
      closeSync(fd) { assert.equal(fd, 5); closed = true },
    })
    assert.equal(opened, closed)
    return result
  }
  assert.equal(incompletePortable('C:\\Programs\\Agent Blackbox\\resources', {}), false)
  assert.equal(probe(null), false)
  assert.equal(probe('A different package\nAgent Blackbox · Windows x64'), false)
  assert.equal(probe('Agent Blackbox · Windows x64 extended'), false)
  assert.equal(probe('Agent Blackbox · Windows x64\r\n不同版本的说明'), true)
  assert.equal(probe('Agent Blackbox · Windows x64\nUpdated text'), true)
  assert.equal(probe(null, true), true)
})
