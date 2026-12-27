'use strict'

// Read-only source inventory. Parse JSX without loading the app, compiling,
// resolving node_modules imports, evaluating handlers or reading a project.
// node acceptance/ui_inventory.cjs [--json | --review]
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')
const ts = require('typescript')

const scope = 'Static JSX sites in ui/src. No controls were operated. A binding does not prove a result.'
const limits = [
  'Native sites and component call sites overlap. Counts are source locations, not rendered instances or test coverage.',
  'Exercise repeated items, conditional states, permissions, busy/disabled transitions and keyboard access in the running app.',
  'Only direct local component definitions and ordinary relative imports are linked. Computed props, aliases, wrappers, generated DOM and external components may require inspection.',
  'No type checking, backend verification, build, Electron menus or native dialog testing is performed.',
]
const htmlControls = new Set(['button', 'input', 'textarea', 'select', 'summary', 'a', 'area'])
const widget = /^(button|link|switch|checkbox|radio|tab|textbox|combobox|listbox|option|searchbox|slider|spinbutton|menuitem(?:checkbox|radio)?|treeitem|scrollbar)$/
const events = /^on(?:Click|DoubleClick|Submit|Reset|Input|Change|Cancel|Close|Key(?:Down|Up|Press)|Pointer(?:Down|Up)|Mouse(?:Down|Up)|Touch(?:Start|End)|Drop|DragStart|Toggle)(?:Capture)?$/
const componentName = /(?:Button|Toggle|Switch|Selector|Select|Input|TextArea|Checkbox|Radio|Link|MenuItem|Slider|Confirm|Control)$/
const sourceName = /\.(?:[jt]sx?|[cm][jt]s)$/i
const unique = values => [...new Set(values)]

function visit(node, fn) {
  fn(node)
  ts.forEachChild(node, child => visit(child, fn))
}
function text(node, n = 76) {
  if (!node) return ''
  const value = node.getText().replace(/\s+/g, ' ').trim()
  // Never emit a machine-specific path from a string literal or span.
  if (/(?:^|[\s'"(=])(?:[A-Za-z]:[\\/]|\\\\|\/[A-Za-z._~])/.test(value)) return '[path omitted]'
  return value.length > n ? value.slice(0, n - 1) + '…' : value
}
function value(attr) {
  const init = attr?.initializer
  return init && ts.isJsxExpression(init) ? init.expression : init
}
function string(attr) {
  const node = value(attr)
  if (node && ts.isStringLiteralLike(node)) return text(node).replace(/^['"\x60]|['"\x60]$/g, '')
  return text(node) || (attr ? 'true' : '')
}
function jsx(node) {
  return ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)
}
function attributes(node) {
  return new Map(node.attributes.properties.filter(ts.isJsxAttribute).map(a => [a.name.getText(), a]))
}
function parentTag(node, tag) {
  for (let p = node.parent; p; p = p.parent) {
    if (ts.isJsxElement(p) && p.openingElement.tagName.getText() === tag) return p.openingElement
  }
}
function context(node) {
  const flags = new Set()
  let owner
  for (let p = node.parent; p; p = p.parent) {
    if (ts.isCallExpression(p) && /(?:^|\.)(?:map|flatMap|from)$/.test(p.expression.getText())) flags.add('repeated')
    if (ts.isConditionalExpression(p) || ts.isIfStatement(p) ||
      (ts.isBinaryExpression(p) && [ts.SyntaxKind.AmpersandAmpersandToken, ts.SyntaxKind.BarBarToken].includes(p.operatorToken.kind))) flags.add('conditional')
    if (ts.isClassDeclaration(p) || ts.isFunctionDeclaration(p) ||
      (ts.isVariableDeclaration(p) && p.initializer && (ts.isArrowFunction(p.initializer) || ts.isFunctionExpression(p.initializer)))) {
      owner = p
      break
    }
  }
  return { owner, flags: [...flags] }
}
function label(node, attrs) {
  for (const name of ['aria-label', 'label', 'confirm', 'title', 'placeholder']) {
    if (attrs.has(name)) return string(attrs.get(name))
  }
  // Skip status icons preceding a translated label. Inspect only visible
  // descendants of the element, never the body of its event handlers.
  function visible(children) {
    const candidates = []
    for (const child of children) {
      if (ts.isJsxText(child) && child.text.trim()) candidates.push(text(child))
      if (ts.isJsxExpression(child) && child.expression) {
        const expr = text(child.expression, 120)
        if (!/<[A-Za-z]/.test(expr)) candidates.push(expr)
      }
      if (ts.isJsxElement(child) && ['span', 'b', 'strong', 'em'].includes(child.openingElement.tagName.getText())) {
        candidates.push(visible(child.children))
      }
    }
    return candidates.find(c => /\bt\(/.test(c)) || candidates.find(Boolean) || ''
  }
  const labelOwner = parentTag(node, 'label')
  return (ts.isJsxOpeningElement(node) && visible(node.parent.children)) ||
    (labelOwner ? visible(labelOwner.parent.children) : '')
}

// A callback reference is evidence of wiring only. Flag simple mistakes
// without guessing what a named function or its backend will actually do.
function handler(attr, review) {
  const name = attr.name.getText()
  const expr = value(attr)
  let target = text(expr)
  if (!expr || /^(?:undefined|null|false|true|0|void 0)$/.test(target) || ts.isStringLiteralLike(expr)) {
    review.push(name + ' is not a callback')
  } else if (ts.isArrowFunction(expr) || ts.isFunctionExpression(expr)) {
    const { body } = expr
    const calls = []
    visit(body, n => { if (ts.isCallExpression(n)) calls.push(text(n.expression, 35)) })
    if ((ts.isBlock(body) && !body.statements.length) || ts.isIdentifier(body) || ts.isPropertyAccessExpression(body) ||
        /^(?:null|false|true|void 0)$/.test(text(body))) review.push(name + ' appears inert')
    target = calls.length ? unique(calls).slice(0, 4).join(', ') : 'inline'
  } else if (ts.isCallExpression(expr) || ts.isConditionalExpression(expr) || ts.isBinaryExpression(expr)) {
    review.push(name + ' is computed')
  }
  return name + '=' + (target || '?')
}

function classify(site, forms) {
  const { node, attrs, tag, row } = site
  const get = name => string(attrs.get(name))
  const type = get('type').toLowerCase()
  const role = get('role')
  const active = [...attrs.keys()].filter(name => events.test(name))
  const is = (...names) => active.some(name => names.includes(name.replace(/Capture$/, '')))
  const editable = attrs.has('contentEditable') && get('contentEditable') !== 'false'
  if (tag === 'input' && type === 'hidden') return
  const reasons = row.review
  const bindings = active.map(key => handler(attrs.get(key), reasons))
  let kind = 'control'
  let via
  const form = attrs.has('form') ? forms.get(get('form')) : parentTag(node, 'form')
  const submission = form && attributes(form)
  const submit = tag === 'button' && !type || ['button', 'input'].includes(tag) && ['submit', 'image'].includes(type)
  if (tag === 'form' || tag === 'dialog') {
    kind = 'container'
    via = bindings.length ? 'handler' : get('action') ? 'form-action' : 'native-container'
  } else if (tag === 'option') {
    // An option is selected through its parent select, not a standalone click handler.
    kind = 'choice'
    via = 'parent-selection'
  } else if (tag === 'summary') {
    const details = parentTag(node, 'details')
    const summaries = details?.parent.children.filter(c => ts.isJsxElement(c) && c.openingElement.tagName.getText() === 'summary')
    if (!details) reasons.push('summary outside details')
    else if (summaries[0]?.openingElement !== node) reasons.push('check first summary in details')
    else via = 'native-disclosure'
  } else if (tag === 'details') {
    if (ts.isJsxOpeningElement(node) && node.parent.children.some(c =>
      ts.isJsxElement(c) && c.openingElement.tagName.getText() === 'summary')) return
    via = 'implicit-disclosure'
  } else if (['a', 'area'].includes(tag) && get('href')) {
    via = 'href'
    if (/^(?:#|javascript:)/i.test(get('href'))) reasons.push('placeholder or scripted link')
  } else if (['input', 'select', 'textarea'].includes(tag) && !(tag === 'input' && ['submit', 'button', 'image', 'reset'].includes(type))) {
    if (get('readOnly') === 'true') { kind = 'read-only'; via = 'read-only' }
    else if (is('onChange', 'onInput')) via = 'field-handler'
    else if (submission && get('name') && !attrs.has('checked') &&
      (!attrs.has('value') || ['checkbox', 'radio'].includes(type))) via = 'form-field'
    else reasons.push('check input binding')
  } else if (is('onClick', 'onDoubleClick')) via = 'handler'
  else if (submit && (submission?.has('onSubmit') || submission?.has('action') || get('formAction'))) {
    via = 'form-submit'
  } else if (form && type === 'reset') via = 'form-reset'
  else if (get('popovertarget') || get('popoverTarget')) via = 'native-popover'
  else if (widget.test(role) || htmlControls.has(tag) || editable || active.length) {
    if (active.length) via = 'other-handler'
    if (tag === 'button' || !active.length) reasons.push('check activation')
  } else if (attrs.has('tabIndex') && get('tabIndex') !== '-1') {
    kind = 'focus-region'
    via = 'keyboard-focus'
  } else return
  if (kind === 'control' && !htmlControls.has(tag) && tag !== 'details' && !editable &&
      (!is('onKeyDown', 'onKeyUp', 'onKeyPress') || !attrs.has('tabIndex'))) reasons.push('check keyboard access')
  if (!via && !reasons.length) reasons.push('no binding found')
  return { ...row, kind, type, role, via: via || 'unresolved', bindings }
}

function componentDefinition(source, owner) {
  const name = owner?.name?.getText()
  if (!name) return
  const fn = ts.isVariableDeclaration(owner) ? owner.initializer : owner
  const arg = fn.parameters?.[0]?.name
  const props = new Map()
  if (arg && ts.isObjectBindingPattern(arg)) {
    for (const e of arg.elements) if (!e.initializer) props.set(e.name.getText(), (e.propertyName || e.name).getText())
  }
  return { file: source.fileName, name, props, arg: arg && ts.isIdentifier(arg) ? arg.text : null,
    isDefault: Boolean(owner.modifiers?.some(m => m.kind === ts.SyntaxKind.DefaultKeyword)), lines: [], callbacks: new Set() }
}
function noteCallbacks(def, attrs) {
  function record(n) {
    if (ts.isIdentifier(n) && def.props.has(n.text)) def.callbacks.add(def.props.get(n.text))
    if (ts.isPropertyAccessExpression(n) && n.expression.getText() === def.arg) def.callbacks.add(n.name.text)
  }
  for (const [name, attr] of attrs) {
    const expr = value(attr)
    if (!expr || !events.test(name)) continue
    record(expr)
    visit(expr, n => { if (ts.isCallExpression(n)) record(n.expression) })
  }
}

function importsOf(source) {
  const imports = new Map()
  for (const s of source.statements) {
    if (!ts.isImportDeclaration(s) || !s.importClause || !ts.isStringLiteral(s.moduleSpecifier)) continue
    const { name, namedBindings } = s.importClause
    const spec = s.moduleSpecifier.text
    const file = spec.startsWith('.') ? path.posix.join(path.posix.dirname(source.fileName), spec) : null
    if (name) imports.set(name.text, { file, exported: 'default' })
    if (namedBindings && ts.isNamedImports(namedBindings)) {
      for (const e of namedBindings.elements) imports.set(e.name.text, { file, exported: (e.propertyName || e.name).text })
    } else if (namedBindings) imports.set(namedBindings.name.text, { file, exported: '*' })
  }
  return imports
}

// Inputs are UTF-8 source strings keyed by relative POSIX filenames. No file
// or import is accessed when this function is used with a synthetic fixture.
function inventory(files) {
  const sources = [], native = [], components = [], pending = []
  const defs = new Map()
  for (const file of Object.keys(files).sort()) {
    if (!sourceName.test(file) || /[:\\\x00-\x1f]/.test(file) || file.split('/').some(p => !p || p === '..' || p === '.')) {
      throw new Error('Expected a relative UI source name')
    }
    const source = ts.createSourceFile(file, files[file], ts.ScriptTarget.Latest, true)
    if (source.parseDiagnostics.length) throw new Error('Cannot inventory malformed source: ' + file)
    sources.push({ file, sha256: createHash('sha256').update(files[file]).digest('hex') })
    const imports = importsOf(source)
    const forms = new Map(), linkedTags = new Set()
    visit(source, node => {
      if (jsx(node) && node.tagName.getText() === 'form' && attributes(node).has('id')) forms.set(string(attributes(node).get('id')), node)
      if (ts.isVariableDeclaration(node) && node.initializer && ts.isIdentifier(node.name) && /^[A-Z]/.test(node.name.text)) {
        const inspect = expr => {
          if (ts.isStringLiteralLike(expr) && htmlControls.has(expr.text)) linkedTags.add(node.name.text)
          else if (ts.isConditionalExpression(expr)) { inspect(expr.whenTrue); inspect(expr.whenFalse) }
        }
        inspect(node.initializer)
      }
    })
    visit(source, node => {
      if (!jsx(node)) return
      const tag = node.tagName.getText()
      const attrs = attributes(node)
      const { owner, flags } = context(node)
      const { line, character } = source.getLineAndCharacterOfPosition(node.getStart(source))
      const review = []
      const test = attrs.get('data-testid')
      if (test && value(test) && !ts.isStringLiteralLike(value(test))) flags.push('dynamic-testid')
      if (attrs.has('disabled')) {
        if (string(attrs.get('disabled')) === 'true') review.push('always disabled')
        else if (string(attrs.get('disabled')) !== 'false') flags.push('gated')
      }
      if (node.attributes.properties.some(ts.isJsxSpreadAttribute)) review.push('inspect spread props')
      const row = { file, line: line + 1, column: character + 1, owner: owner?.name?.getText() || '-',
        tag, label: label(node, attrs), testId: string(test), flags, review }
      if (!/^[a-z][\w-]*$/.test(tag)) {
        if (linkedTags.has(tag)) flags.push('computed-tag')
        pending.push({ row, attrs, imports })
        return
      }
      const result = classify({ node, tag, attrs, row }, forms)
      if (!result) return
      native.push(result)
      const key = file + '#' + row.owner
      const def = defs.get(key) || componentDefinition(source, owner)
      if (def) {
        defs.set(key, def)
        if (def.isDefault) defs.set(file + '#default', def)
        def.lines.push(row.line)
        noteCallbacks(def, attrs)
      }
    })
  }
  for (const { row, attrs, imports } of pending) {
    const [name, member] = row.tag.split('.')
    const entry = imports.get(name)
    const target = entry?.exported === '*' ? member : entry?.exported || name
    const src = entry ? entry.file : row.file
    const base = src?.replace(sourceName, '')
    const def = src && [src, base + '.tsx', base + '.jsx', base + '/index.tsx', base + '/index.jsx']
      .map(file => defs.get(file + '#' + target)).find(Boolean)
    const props = [...attrs.keys()].filter(k => /^on[A-Z]/.test(k) || def?.callbacks.has(k))
    if (!def && !props.length && !componentName.test(row.tag) && !widget.test(string(attrs.get('role'))) &&
        !row.flags.includes('computed-tag')) continue
    if (!def) row.review.push('inspect indirect or external component')
    else for (const callback of def.callbacks) {
      if (!attrs.has(callback)) row.review.push('check omitted callback ' + callback)
    }
    components.push({ ...row, kind: 'component', definition: def ? def.file + '#' + def.name : null,
      templates: def ? unique(def.lines) : [], bindings: props.map(name => handler(attrs.get(name), row.review)) })
  }
  const tally = (items, key) => Object.fromEntries(unique(items.map(r => r[key])).sort()
    .map(value => [value, items.filter(r => r[key] === value).length]))
  const rows = [...native, ...components]
  const controls = native.filter(r => r.kind === 'control')
  return {
    format: 'agent-blackbox.ui-inventory.v1', scope, limits, typescript: ts.version, sources,
    summary: { files: sources.length, nativeSites: native.length, nativeKinds: tally(native, 'kind'),
      controlTags: tally(controls, 'tag'), controlBindings: tally(controls, 'via'),
      componentSites: components.length, linkedSites: components.filter(r => r.definition).length,
      repeatedSites: rows.filter(r => r.flags.includes('repeated')).length,
      conditionalSites: rows.filter(r => r.flags.includes('conditional')).length,
      gatedSites: rows.filter(r => r.flags.includes('gated')).length,
      reviewSites: rows.filter(r => r.review.length).length },
    native, components,
  }
}

function collect(dir, prefix = '', files = Object.create(null)) {
  if (!fs.lstatSync(dir).isDirectory()) throw Error('Unexpected UI directory')
  for (const item of fs.readdirSync(dir, { withFileTypes: true })) {
    const file = path.join(dir, item.name)
    if (item.isSymbolicLink()) throw Error('Unexpected link in UI source')
    if (item.isDirectory()) collect(file, prefix + item.name + '/', files)
    else if (item.isFile() && sourceName.test(item.name) && !/\.(?:test|spec|d)\.[^.]+$/i.test(item.name)) {
      files[prefix + item.name] = fs.readFileSync(file, 'utf8')
    }
  }
  return files
}
function render(report, reviewOnly) {
  const s = report.summary
  const counts = table => Object.entries(table).map(([key, value]) => value + ' ' + key).join(', ')
  const lines = [
    report.scope, report.sources.length + ' source files · TypeScript ' + report.typescript,
    'Native JSX sites · ' + counts(s.nativeKinds),
    'Control tags · ' + counts(s.controlTags),
    'Binding evidence · ' + counts(s.controlBindings),
    'Component call sites · ' + s.componentSites + ' found, ' + s.linkedSites + ' linked to local definitions',
    'Overlapping runtime checks · ' + s.repeatedSites + ' repeated, ' + s.conditionalSites + ' conditional, ' +
      s.gatedSites + ' with a disabled condition',
    'Manual review flags · ' + s.reviewSites + ' sites' + (reviewOnly ? ' (only these are listed below)' : ''),
    '', ...report.limits,
  ]
  for (const key of ['native', 'components']) {
    lines.push('', '## ' + key)
    for (const r of report[key]) {
      if (reviewOnly && !r.review.length) continue
      const target = r.definition ? r.definition + ' lines ' + r.templates.join(',') : r.via
      lines.push([r.file + ':' + r.line + ':' + r.column, r.owner, r.kind + ' <' + r.tag + '>',
        r.type && 'type=' + r.type, r.role && 'role=' + r.role,
        r.testId && 'test=' + r.testId, r.label, target, r.bindings.join(' '), r.flags.join(','),
        r.review.length && 'REVIEW ' + r.review.join('; ')].filter(Boolean).join(' | '))
    }
  }
  return lines.join('\n')
}
module.exports = { inventory, render }
if (require.main === module) {
  try {
    const options = process.argv.slice(2)
    if (options.some(opt => !['--json', '--review'].includes(opt)) || options.length > 1) {
      throw Error('Use --json or --review')
    }
    const result = inventory(collect(path.resolve(__dirname, '..', 'ui', 'src')))
    if (!result.native.length) throw Error('No native sites found')
    console.log(options.includes('--json') ? JSON.stringify(result, null, 2) : render(result, options.includes('--review')))
  } catch (error) {
    console.error(error.code ? 'Unable to read UI sources' : error.message)
    process.exitCode = 1
  }
}
