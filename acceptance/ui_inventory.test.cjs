'use strict'

// Synthetic, in-memory AST fixtures only. Do not import or execute UI code.
const test = require('node:test')
const assert = require('node:assert/strict')
const { inventory, render } = require('./ui_inventory.cjs')
const inspect = source => inventory({ 'page.tsx': source })

test('separates native controls, choices, dialog, focus and read-only regions', () => {
  const r = inspect([
    'function Screen(){return <>',
    ' <button onClick={save}>{busy ? <Spinner/> : <Save/>}{t("保存","Save")}</button>',
    ' <select value={selection} onChange={e=>choose(e.target.value)}><option>A</option></select>',
    ' <input type="hidden"/><input type="checkbox" checked={ok} onChange={change}/>',
    ' <textarea readOnly value={path}/><pre tabIndex={0}/><h1 tabIndex={-1}/>',
    ' <details><summary>Open</summary>Text</details><dialog onCancel={close}/>',
    ' <a href="help.html">Help</a></>}',
  ].join('\n'))
  assert.deepEqual(r.summary.nativeKinds, { choice: 1, container: 1, control: 5, 'focus-region': 1, 'read-only': 1 })
  assert.deepEqual(r.summary.controlBindings, { 'field-handler': 2, handler: 1, href: 1, 'native-disclosure': 1 })
  assert.equal(r.native[0].line, 2)
  assert.equal(r.native[0].column, 2)
  assert.equal(r.native[0].owner, 'Screen')
  assert.equal(r.native[0].label, 't("保存","Save")')
  assert.equal(r.summary.reviewSites, 0)
})

test('finds inert handlers and missing links without certifying a callback reference', () => {
  const r = inspect([
    '<><button>Broken</button><input value={text}/><button onClick={undefined}/>',
    '<button onClick={()=>{}}/><button onClick={()=>save}/><button onClick={save()}/>',
    '<button disabled onClick={save}/><button {...props}/><a href="#">No target</a>',
    '<div role="button" onClick={ok}/><button onClick={wired}>Named</button></>',
  ].join('\n'))
  assert.equal(r.summary.reviewSites, 10)
  assert.equal(r.native.length, 11)
  const review = render(r, true)
  for (const reason of ['check activation', 'check input binding', 'not a callback', 'inert', 'computed',
    'always disabled', 'spread props', 'placeholder', 'keyboard access']) assert.ok(review.includes(reason))
  assert.doesNotMatch(review, /Named/)
  assert.match(render(r), /onClick=wired/)
  assert.match(r.scope, /No controls were operated/)
})

test('tracks form submit, reset, external form IDs and uncontrolled names', () => {
  const r = inspect([
    '<><button form="login" type="submit">Submit</button>',
    '<form id="login" onSubmit={save}><input name="name"/><input name="ok" type="checkbox" value="yes"/>',
    '<button/><button type="reset"/><button type="button"/></form><button form="unknown"/></>',
  ].join('\n'))
  assert.deepEqual(r.summary.controlBindings, { 'form-submit': 2, 'form-field': 2, 'form-reset': 1, unresolved: 2 })
  assert.equal(r.summary.reviewSites, 2)
})

test('links renamed, namespace, default and local components to template sites and forwarded callbacks', () => {
  const r = inventory({
    'parts/widgets.tsx': [
      'export function Ask({onConfirm: accept, onClose}) {return <>',
      ' <button onClick={accept}/><button onClick={onClose}/></>}',
      'export default function Toggle(props){return <button role="switch" onClick={()=>props.onChange(true)}/>}',
    ].join('\n'),
    'page.tsx': [
      'import Switch, {Ask as Confirm} from "./parts/widgets"',
      'import * as W from "./parts/widgets.js"',
      'const Local = ({onPage}) => <button onClick={()=>onPage(next)}/>',
      'function Screen(){return <><Confirm onConfirm={run} onClose={cancel}/>',
      '<W.Ask onClose={cancel}/><Switch onChange={select}/><Local onPage={next}/></>}',
    ].join('\n'),
  })
  assert.deepEqual(r.summary.controlTags, { button: 4 })
  assert.equal(r.summary.linkedSites, 4)
  assert.equal(r.summary.componentSites, 4)
  assert.equal(r.components[0].definition, 'parts/widgets.tsx#Ask')
  assert.deepEqual(r.components[0].bindings, ['onConfirm=run', 'onClose=cancel'])
  assert.deepEqual(r.components[1].review, ['check omitted callback onConfirm'])
  assert.equal(r.components[2].definition, 'parts/widgets.tsx#Toggle')
  assert.equal(r.components[3].definition, 'page.tsx#Local')
  assert.equal(r.summary.reviewSites, 1)
})

test('marks repeated templates, computed choices and unresolved libraries, excluding decorative icons', () => {
  const r = inspect([
    'import {FancyButton, Icon} from "library"',
    'const As = linked ? "a" : "button"',
    'function Page(){return <><Icon/><As/><FancyButton onClick={run}/>',
    '{ok && items.map(i=><button data-testid={"run-"+i.id} disabled={!i.active} onClick={()=>choose(i)}/>)}',
    '</>}',
  ].join('\n'))
  assert.equal(r.native.length, 1)
  assert.equal(r.components.length, 2)
  assert.equal(r.components[0].flags.includes('computed-tag'), true)
  assert.equal(r.summary.linkedSites, 0)
  assert.equal(r.summary.reviewSites, 2)
  assert.deepEqual(r.native[0].flags.sort(), ['conditional', 'dynamic-testid', 'gated', 'repeated'])
  assert.equal(r.summary.repeatedSites, 1)
})

test('stable order, safe paths, escaped snippets and syntax failure without evaluating sources', () => {
  const a = 'throw Error("never executed"); const item = <button onClick={fn} title="C:/secret/fixture"/>'
  const b = 'const second = <button onClick={fn} aria-label="/private/fixture"/>'
  const r = inventory({ 'two.tsx': b, 'one.tsx': a })
  assert.deepEqual(r, inventory({ 'one.tsx': a, 'two.tsx': b }))
  assert.match(r.sources[0].sha256, /^[a-f0-9]{64}$/)
  assert.doesNotMatch(JSON.stringify(r), /secret|private|C:|never executed/)
  for (const file of ['../bad.tsx', 'C:/bad.tsx', '/bad.tsx', 'dir\\bad.tsx']) {
    assert.throws(() => inventory({ [file]: a }), /relative UI source/)
  }
  assert.throws(() => inspect('const broken = <button>'), /malformed source/)
})
