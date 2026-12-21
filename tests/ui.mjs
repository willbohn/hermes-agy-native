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
mod.exports.default.register({ storage, register: c => areas[c.area] = c,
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
      return { events: events.slice(body.since), cursor: events.length, permission, busy, model }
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
