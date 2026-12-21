// node tests/ui.mjs. Use Desktop's installed dependencies, no gateway or file writes.
import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { setTimeout as wait } from 'node:timers/promises'
const load = createRequire(process.env.HERMES_AGENT_REPO ? process.env.HERMES_AGENT_REPO + '/apps/desktop/package.json' : import.meta.url)
const { window } = new (load('jsdom').JSDOM)('<main></main>')
Object.assign(globalThis, { window, document: window.document, IS_REACT_ACT_ENVIRONMENT: true })
const { createElement: h, act } = load('react')
const { createRoot } = load('react-dom/client')
const { QueryClient, QueryClientProvider, useQuery } = load('@tanstack/react-query')
const client = new QueryClient()
let owner = { profile: 'default', connectionId: 'remote' }, destination
const sdk = {
  Button: 'button', Input: 'input', Textarea: 'textarea', useQuery, useValue: atom => atom.get(),
  ROUTES_AREA: 'route', SIDEBAR_NAV_AREA: 'nav', PALETTE_AREA: 'palette',
  host: { state: { focusedSessionOwner: { get: () => owner } }, navigate: p => destination = p }
}
const source = readFileSync(new URL('../desktop/plugin.js', import.meta.url), 'utf8')
const mod = {}
Function('module', 'require', load('esbuild').transformSync(source, { format: 'cjs' }).code)(mod,
  name => name === '@hermes/plugin-sdk' ? sdk : load(name))
const areas = {}, calls = [], storage = new Map()
const handle = 'volatile', cwd = '/project', sessionId = 'native-id', model = 'other'
const preferred = 'gemini-4-neon-high'
let busy = false, permission = null, fail = true, events = []
const clipboard = []
const swarm = { name: 'swarm', description: 'Delegate tasks', hint: '<task>' }
let commands = [{ name: 'help', description: 'Show help', hint: '' }, swarm]
mod.exports.default.register({ storage, os: { writeClipboard: async text => clipboard.push(text) > 1 }, register: c => areas[c.area] = c,
  async rest(route, { method, body }) {
    calls.push({ route, method, body })
    if (route === '/open') return { handle, sessionId, model, models: [model, preferred].map(id => ({ id, name: id })) }
    if (route === '/send') {
      if (fail) { fail = false; throw Error('403: blocked') }
      busy = true
      events = [{ type: 'user', text: body.text }, { type: 'tool', text: 'Inspect' }, { type: 'text', text: 'hel' }]
    }
    if (route === '/state') {
      if (busy && body.since === 3) {
        events.push({ type: 'text', text: 'lo' })
        permission = { id: 'a', title: 'Write', detail: '<img src=x>' }
      }
      return { commands, events: events.slice(body.since), cursor: events.length, permission, busy, model }
    }
    if (route === '/permission') permission = body.allow ? { ...permission, id: 'b', title: 'Read' } : null
    if (route === '/cancel') busy = false
    return {}
  } })
areas.palette.data.run()
assert.equal(destination, areas.route.data.path)
assert.equal(areas.nav.data.path, destination)
const $ = selector => document.querySelector(selector)
const root = createRoot($('main'))
const render = () => act(async () => root.render(h(QueryClientProvider, { client }, areas.route.render())))
const btn = text => [...document.querySelectorAll('button')].find(b => b.textContent === text)
const tick = ms => act(async () => { await wait(ms) })
async function click(target) {
  await act(async () => (typeof target === 'string' ? btn(target) : target).click())
  await tick(20)
}
const fill = (sel, value) => act(async () => {
  const el = $(sel)
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set.call(el, value)
  el.dispatchEvent(new window.Event(sel === 'select' ? 'change' : 'input', { bubbles: true }))
})
const bodies = route => calls.filter(c => c.route === route).map(c => c.body)
await render()
assert.equal($('input'), null)
owner = { profile: 'default', connectionId: 'local' }
await render()
await fill('input', cwd)
assert(btn('New session').disabled && !calls.length)
await click($('[type=checkbox]'))
await click('New session')
assert.equal($('select').value, preferred)
assert.deepEqual([...storage.values()], [{ cwd, sessionId }])
await fill('select', model)
await fill('textarea', 'prompt')
await click('Send')
assert.match($('[role=alert]').textContent, /403: blocked/)
assert.equal($('textarea').value, 'prompt')
await click('Send')
assert.deepEqual(bodies('/send').at(-1), { handle, model, text: 'prompt' })
assert.match($('[role=log]').textContent, /Inspect.*hel$/)
await tick(520)
assert.match($('[role=log]').textContent, /hello$/)
assert.equal($('img'), null)
assert.deepEqual(bodies('/permission'), [])
await click('Allow once')
await click('Deny')
assert.deepEqual(bodies('/permission'), [{ handle, id: 'a', allow: true }, { handle, id: 'b', allow: false }])
await click('Cancel')
assert.deepEqual(bodies('/cancel'), [{ handle }])
const press = (key, target = $('textarea')) => act(async () => {
  target.dispatchEvent(new window.KeyboardEvent('keydown', { key, bubbles: true }))
})
const enter = () => press('Enter')
const poll = async () => {
  await act(async () => { await client.refetchQueries({ type: 'active' }) })
  await tick(20)
}
const raw = '/swarm unexpected\n<img src=x>\n!run'
events.push({ type: 'output', title: 'Build <img>', text: raw }, { type: 'plan', text: 'Plan steps' },
  { type: 'worker', text: 'Worker A' }, { type: 'diff', title: 'Changes', text: '+new' })
await poll()
await fill('textarea', '/')
assert.equal($('[aria-label="Slash commands"] button').textContent, '/swarm')
assert.match($('[aria-label="Slash commands"]').textContent, /Delegate tasks.*<task>/)
await press('ArrowDown')
assert.equal(document.activeElement, btn('/swarm'))
await press('ArrowDown', document.activeElement)
assert.equal(document.activeElement, btn('/help'))
await press('Escape', document.activeElement)
assert.equal(document.activeElement, $('textarea'))
await fill('textarea', '/sw')
assert(!btn('/help'))
await click('/swarm')
assert.equal($('textarea').value, '/swarm ')
await fill('textarea', '  /swarm first\n<task> second')
await enter()
assert(btn('Review command').disabled && !btn('Confirm and send'))
const full = '/swarm first <task> second'
await fill('textarea', full)
await enter()
assert.equal($('[aria-label="Confirm command"] pre').textContent, full)
await enter()
await fill('textarea', full + ' changed')
await fill('textarea', full)
assert(!btn('Confirm and send'))
await click('Review command')
await fill('select', preferred)
assert(!btn('Confirm and send'))
await fill('select', model)
await click('Review command')
commands = commands.slice(0, 1)
await poll()
assert(!btn('Confirm and send'))
assert(btn('Review command').disabled)
await enter()
commands = [...commands, swarm]
await poll()
assert(!btn('Confirm and send'))
await fill('textarea', '\u0085/unknown')
await enter()
assert(btn('Review command').disabled)
await fill('textarea', '/help')
await enter()
await click('Cancel')
assert(!btn('Confirm and send'))
await enter()
await click('Output')
assert.equal(document.querySelectorAll('details').length, 5)
assert.equal($('img'), null)
const search = '[aria-label="Search output"]'
await fill(search, 'DIFF')
assert.equal($('details pre').textContent, '+new')
await fill(search, 'missing')
assert.equal($('details'), null)
await fill(search, 'unexpected')
assert.equal($('details pre').textContent, raw)
await fill(search, 'BUILD')
await click($('summary'))
await click('Copy')
assert.match($('[aria-label="Output history"]').textContent, /Could not copy/)
await click('Copy')
assert.deepEqual(clipboard, [raw, raw])
await click('Quote in message')
assert(!btn('Confirm and send'))
assert.equal($('textarea').value, 'Referenced output:\n> /swarm unexpected\n> <img src=x>\n> !run\n\n/help')
assert.equal(document.activeElement, $('textarea'))
assert.equal(bodies('/send').length, 2)
await fill('textarea', full)
await click('Review command')
await click('Confirm and send')
assert.deepEqual(bodies('/send').slice(2), [{ handle, model, text: full, confirmed: true }])
await click('Close session')
await fill('input', '/other')
assert(!btn('Resume native-id'))
await fill('input', cwd)
assert(btn('Resume native-id').disabled)
await click($('[type=checkbox]'))
await click('Resume native-id')
assert.deepEqual(bodies('/open'), [{ cwd }, { cwd, resume: sessionId }])
await act(async () => root.unmount())
assert.deepEqual(bodies('/close'), [{ handle }, { handle }])
assert(calls.every(c => c.method === 'POST'))
client.clear()
window.close()
console.log('PASS agy-native offline UI')
