import { createElement as h, useEffect, useRef, useState } from 'react'
import { Button, Input, Textarea, host, useValue, useQuery, ROUTES_AREA, SIDEBAR_NAV_AREA, PALETTE_AREA } from '@hermes/plugin-sdk'

const path = '/agy-native'
const preferred = 'gemini-4-neon-high'
const row = { display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 8 }
const muted = { color: 'var(--ui-text-secondary)', fontSize: 12 }
const panel = { border: '1px solid var(--ui-stroke-secondary)', borderRadius: 10, padding: 12 }
const page = { display: 'flex', flexDirection: 'column', height: '100%', boxSizing: 'border-box',
  maxWidth: 880, margin: 'auto', padding: '48px 20px 16px', gap: 14, overflow: 'auto', overflowWrap: 'anywhere' }
const local = owner => owner?.connectionId === 'local' && owner.profile === 'default'
const message = e => String(e.detail ?? e.message ?? e)
const button = (label, onClick, disabled, variant = 'outline') =>
  h(Button, { type: 'button', onClick, disabled, variant }, label)

async function post(ctx, route, body) {
  if (!local(host.state.focusedSessionOwner.get())) throw Error('Select the default local agent.')
  return ctx.rest(route, { method: 'POST', body })
}

function Page({ ctx }) {
  const owner = useValue(host.state.focusedSessionOwner)
  return local(owner) ? h(Workspace, { ctx }) : h('div', { style: page }, 'Select the default local agent to use Antigravity.')
}

function Workspace({ ctx }) {
  // Only the last {cwd, sessionId} survives navigation. Handles belong to this mount.
  const [last, setLast] = useState(() => ctx.storage.get('last', null))
  const [cwd, setCwd] = useState(last?.cwd || '')
  const [confirmed, confirm] = useState(false)
  const [session, setSession] = useState(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const mounted = useRef(false)
  const active = useRef(null)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      if (active.current) void post(ctx, '/close', { handle: active.current }).catch(() => {})
    }
  }, [ctx])

  async function open(resume) {
    if (!confirmed || pending || !cwd.startsWith('/') || (resume && last?.cwd !== cwd)) return
    setPending(true)
    setError('')
    try {
      const result = await post(ctx, '/open', resume ? { cwd, resume } : { cwd })
      if (!mounted.current) return await post(ctx, '/close', { handle: result.handle })
      active.current = result.handle
      setSession(result)
      const saved = { cwd, sessionId: result.sessionId }
      setLast(saved)
      ctx.storage.set('last', saved)
    } catch (e) { setError(message(e)) }
    finally { setPending(false) }
  }

  async function close() {
    setPending(true)
    try {
      await post(ctx, '/close', { handle: session.handle }).catch(e => setError(message(e)))
      active.current = null
      setSession(null)
      confirm(false)
    } catch (e) { setError(message(e)) }
    finally { setPending(false) }
  }

  const valid = cwd.startsWith('/') && cwd === cwd.trim()
  return h('main', { style: page },
    h('header', { style: row }, h('strong', { style: { flex: 1, fontSize: 18 } }, 'Antigravity'),
      h('span', { style: muted }, 'Local · default'), session && button('Close session', close, pending)),
    error && h('div', { role: 'alert' }, error, button('Dismiss', () => setError(''))),
    session ? h(Chat, { ctx, session, cwd, pending }) :
      h('section', { style: { ...panel, display: 'grid', gap: 14, margin: 'auto 0' } },
        h('strong', null, 'Choose a workspace'),
        h('p', { style: muted }, 'Antigravity can use files and tools in this folder. Hermes chat and memory are not sent. Stay on this page while working. Disconnected turns stop after 20 seconds.'),
        h(Input, { 'aria-label': 'Absolute workspace path', placeholder: '/absolute/path/to/project', value: cwd,
          disabled: pending, onChange: e => { setCwd(e.target.value); confirm(false) } }),
        h('label', { style: row }, h('input', { type: 'checkbox', checked: confirmed, disabled: pending || !valid,
          onChange: e => confirm(e.target.checked) }), valid ? `Use ${cwd}` : 'Enter an absolute path'),
        h('div', { style: row }, button(pending ? 'Opening…' : 'New session', () => open(), pending || !confirmed, 'default'),
          last?.cwd === cwd && last.sessionId && button(`Resume ${last.sessionId}`, () => open(last.sessionId), pending || !confirmed))))
}

function append(previous, events) {
  const rows = previous.slice()
  for (const event of events) {
    const tail = rows.at(-1)
    if (event.type === 'text' && tail?.type === 'text') rows[rows.length - 1] = { type: 'text', text: tail.text + event.text }
    else rows.push(event)
  }
  return rows
}

function Chat({ ctx, session, cwd, pending }) {
  const { handle, models, sessionId } = session
  const [model, choose] = useState(models.some(m => m.id === preferred) ? preferred : models.some(m => m.id === 'gemini-4-neon') ? 'gemini-4-neon' : session.model || models[0]?.id)
  const [effort, setEffort] = useState(session.levels?.includes('high') ? 'high' : session.effort)
  const [draft, edit] = useState('')
  const [events, setEvents] = useState([])
  const [error, setError] = useState('')
  const [acting, setActing] = useState(false)
  const [revision, refresh] = useState(0)
  const [key] = useState(() => crypto.randomUUID())
  const cursor = useRef(0)
  const log = useRef(null)
  const follow = useRef(true)
  const state = useQuery({
    queryKey: ['agy-native', key, revision], gcTime: 0, retry: false,
    refetchIntervalInBackground: true,
    enabled: !acting && !pending, refetchOnWindowFocus: false,
    refetchInterval: q => q.state.error ? false : q.state.data?.busy ? 450 : 10000,
    queryFn: async ({ signal }) => {
      const next = await post(ctx, '/state', { handle, since: cursor.current })
      if (!signal.aborted) {
        cursor.current = next.cursor
        if (next.events.length) setEvents(old => append(old, next.events))
      }
      return { busy: next.busy, permission: next.permission, model: next.model }
    }
  })
  useEffect(() => { if (follow.current) log.current.scrollTop = log.current.scrollHeight }, [events])

  const permission = state.data?.permission
  const busy = state.data?.busy || !!permission
  const locked = acting || pending
  const ready = !locked && !busy && state.isSuccess && !!model && !!draft.trim()
  async function act(route, payload = {}) {
    if (locked) return
    setActing(true)
    setError('')
    try {
      await post(ctx, route, { handle, ...payload })
      if (route === '/send') { edit(''); follow.current = true }
      refresh(n => n + 1)
    } catch (e) { setError(message(e)) }
    finally { setActing(false) }
  }
  const send = () => ready && act('/send', { model, text: draft, ...(model === 'gemini-4-neon' && effort ? { effort } : {}) })
  const decide = allow => act('/permission', { id: permission.id, allow })
  const labels = { user: 'You', text: 'Antigravity', tool: 'Tool', status: 'Status', error: 'Error' }
  return h('section', { style: { display: 'flex', flexDirection: 'column', gap: 12, flex: 1, minHeight: 300 } },
    h('div', { style: muted }, cwd, ' · ', sessionId),
    h('div', { role: 'log', ref: log, style: { flex: 1, overflow: 'auto', whiteSpace: 'pre-wrap' },
      onScroll: ({ currentTarget: el }) => { follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48 } },
      events.map(({ type, text }, index) => h('article', { key: index, style: { marginBottom: 14, lineHeight: 1.55,
        ...(type === 'user' ? { ...panel, marginLeft: '12%' } : {}),
        ...(['status', 'tool'].includes(type) ? muted : {}), ...(type === 'error' ? { color: 'var(--dt-destructive)' } : {}) } },
        h('strong', { style: { ...muted, display: 'block' } }, labels[type]), text))),
    (error || state.error) && h('div', { role: 'alert', style: row }, error || message(state.error),
      state.error ? button('Retry', () => state.refetch(), locked) : button('Dismiss', () => setError(''))),
    permission && !state.error && h('aside', { key: permission.id, style: panel },
      h('strong', null, 'Permission requested · ', permission.title),
      h('pre', { style: { whiteSpace: 'pre-wrap', maxHeight: '20vh', overflow: 'auto' } }, permission.detail),
      h('div', { style: row }, button('Deny', () => decide(false), locked), button('Allow once', () => decide(true), locked))),
    h(Textarea, { value: draft, disabled: locked, 'aria-label': 'Message', placeholder: 'Message Antigravity · Shift+Enter for a new line',
      onChange: e => edit(e.target.value), onKeyDown: e => {
        if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send() }
      } }),
    h('div', { style: row }, h('select', { 'aria-label': 'Model', value: model, disabled: locked || busy,
      style: { ...panel, padding: 6, maxWidth: '70%', background: 'var(--background)', color: 'inherit' },
      onChange: e => choose(e.target.value) }, models.map(m => h('option', { key: m.id, value: m.id }, m.name || m.id))),
      model === 'gemini-4-neon' && session.levels?.length > 0 && h('select', {
        'aria-label': 'Neon reasoning', value: effort, disabled: locked || busy,
        style: { ...panel, padding: 6, background: 'var(--background)', color: 'inherit' },
        onChange: e => setEffort(e.target.value) }, session.levels.map(level => h('option', { key: level, value: level }, level))),
      h('span', { role: 'status', style: { ...muted, flex: 1 } }, busy ? permission ? 'Waiting for permission' : `Working · ${state.data.model}` : ''),
      busy || state.error ? button('Cancel', () => act('/cancel'), locked) : button('Send', send, !ready, 'default')))
}

export default {
  id: 'agy-native', name: 'Antigravity',
  register(ctx) {
    ctx.register({ id: 'chat', area: ROUTES_AREA, data: { path }, render: () => h(Page, { ctx }) })
    ctx.register({ id: 'nav', area: SIDEBAR_NAV_AREA, data: { path, label: 'Antigravity', codicon: 'rocket' } })
    ctx.register({ id: 'open', area: PALETTE_AREA, data: { id: 'agy-native.open', label: 'Open Antigravity',
      keywords: ['agy', 'gemini', 'native'], run: () => host.navigate(path) } })
  }
}
