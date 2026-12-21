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

const labels = { user: 'You', text: 'Antigravity', tool: 'Tool', status: 'Status', error: 'Error',
  output: 'Output', diff: 'Diff', plan: 'Plan', worker: 'Worker' }
const preview = { whiteSpace: 'pre-wrap', overflow: 'auto', maxHeight: '25vh', userSelect: 'text', margin: '8px 0' }

function Output({ ctx, events, quote, locked }) {
  const [search, filter] = useState('')
  const [notice, notify] = useState('')
  const query = search.trim().toLowerCase()
  const matches = events.map((event, index) => ({ ...event, index }))
    .filter(({ type, title, text }) => type !== 'user' && type !== 'text' &&
      [type, title, text].some(value => value?.toLowerCase().includes(query))).reverse()
  async function copy(text) {
    try {
      const ok = await ctx.os.writeClipboard(text)
      notify(ok ? 'Copied' : 'Could not copy output')
    } catch { notify('Could not copy output') }
  }
  return h('section', { 'aria-label': 'Output history', style: { display: 'flex', flexDirection: 'column', gap: 8, flex: 1, minHeight: 160 } },
    h(Input, { type: 'search', 'aria-label': 'Search output', placeholder: 'Search by type, title or content',
      value: search, onChange: e => { filter(e.target.value); notify('') } }),
    h('div', { role: 'status', style: muted }, matches.length ? `${matches.length} results · Newest first` :
      query ? 'No matching output' : 'Tool activity and output will appear here.', notice && ` · ${notice}`),
    h('div', { style: { overflow: 'auto' } }, matches.map(({ type, title, text, index }) =>
      h('details', { key: index, style: { ...panel, marginBottom: 8 } },
        h('summary', { style: { cursor: 'pointer' } }, h('strong', null, labels[type] || type),
          h('span', { style: muted }, ' · ', title || text.split('\n', 1)[0].slice(0, 90))),
        h('pre', { style: preview, tabIndex: 0 }, text),
        h('div', { style: row }, button('Quote in message', () => quote(text), locked), button('Copy', () => copy(text)))))))
}

function Commands({ commands, draft, insert, locked, picker, composer }) {
  const prefix = draft.trimStart().slice(1).toLowerCase()
  const matches = commands.filter(c => c.name.toLowerCase().startsWith(prefix))
    .sort((a, b) => Number(b.name === 'swarm') - Number(a.name === 'swarm') || a.name.localeCompare(b.name))
  if (!matches.length) return null
  return h('section', { ref: picker, 'aria-label': 'Slash commands', onKeyDown: e => {
    if (!['ArrowUp', 'ArrowDown', 'Escape'].includes(e.key)) return
    e.preventDefault()
    const buttons = [...picker.current.querySelectorAll('button')]
    const index = buttons.indexOf(e.target) + (e.key === 'ArrowDown' ? 1 : -1)
    if (e.key === 'Escape' || index < 0) composer.current.focus()
    else buttons[index % buttons.length].focus()
  }, style: { ...panel, maxHeight: '24vh', overflow: 'auto', flexShrink: 0 } },
    h('div', { style: muted }, '↓ to browse · Enter to insert · Esc to return'),
    matches.map(({ name, description, hint }) => h('div', { key: name, style: { ...row, marginTop: 8 } },
      button(`/${name}`, () => insert(`/${name} `), locked),
      h('div', { style: { flex: '1 1 180px' } }, description, hint && h('div', { style: muted }, hint)))))
}

function Chat({ ctx, session, cwd, pending }) {
  const { handle, models, sessionId } = session
  const [model, choose] = useState(models.some(m => m.id === preferred) ? preferred : models.some(m => m.id === 'gemini-4-neon') ? 'gemini-4-neon' : session.model || models[0]?.id)
  const [effort, setEffort] = useState(session.levels?.includes('high') ? 'high' : session.effort)
  const [draft, setDraft] = useState('')
  const [review, setReview] = useState(null)
  const [output, showOutput] = useState(false)
  const composer = useRef(null)
  const picker = useRef(null)
  function edit(value) {
    setReview(null)
    setDraft(value)
  }
  function insert(value) {
    edit(value)
    composer.current.focus()
  }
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
      return { busy: next.busy, permission: next.permission, model: next.model, commands: next.commands ?? [] }
    }
  })
  useEffect(() => { if (!output && follow.current) log.current.scrollTop = log.current.scrollHeight }, [events, output])

  const permission = state.data?.permission
  const busy = state.data?.busy || !!permission
  const locked = acting || pending
  const commands = state.data?.commands ?? []
  // Include the extra whitespace accepted by Python's lstrip at the send boundary.
  const token = draft.replace(/^[\s\u001c-\u001f\u0085]+/, '').split(/\s/, 1)[0]
  const slash = token.startsWith('/')
  const command = slash && commands.find(c => `/${c.name}` === token)
  const invalid = slash && command && (!draft.startsWith('/') || /[\p{C}\p{Zl}\p{Zp}]/u.test(draft) || /^\/\S+ +[!\/]/.test(draft))
  const ready = !locked && !busy && state.isSuccess && !!model && !!token && (!slash || (!!command && !invalid))
  const reviewing = ready && command && review?.command === command && review.text === draft &&
    review.model === model && review.effort === effort
  useEffect(() => { if (!reviewing) setReview(null) }, [reviewing])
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
  function send() {
    if (!ready) return
    if (slash) return setReview({ command, text: draft, model, effort })
    submit()
  }
  function submit() {
    if (!ready || (slash && !reviewing)) return
    setReview(null)
    return act('/send', { model, text: draft, ...(slash ? { confirmed: true } : {}),
      ...(model === 'gemini-4-neon' && effort ? { effort } : {}) })
  }
  const decide = allow => act('/permission', { id: permission.id, allow })
  return h('section', { style: { display: 'flex', flexDirection: 'column', gap: 12, flex: 1, minHeight: 300 } },
    h('div', { style: row }, h('span', { style: { ...muted, flex: 1 } }, cwd, ' · ', sessionId),
      h(Button, { type: 'button', variant: output ? 'default' : 'outline', 'aria-pressed': output,
        onClick: () => showOutput(!output) }, 'Output')),
    output && h(Output, { ctx, events, locked, quote: text => {
      const quoted = text.split(/\r\n|[\r\n\u2028\u2029]/).map(line => `> ${line}`).join('\n')
      insert(`Referenced output:\n${quoted}\n\n${draft}`)
      showOutput(false)
    } }),
    h('div', { role: 'log', hidden: output, ref: log, style: { flex: 1, minHeight: 100, overflow: 'auto', whiteSpace: 'pre-wrap' },
      onScroll: ({ currentTarget: el }) => { follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48 } },
      events.map(({ type, title, text }, index) => h('article', { key: index, style: { marginBottom: 14, lineHeight: 1.55,
        ...(type === 'user' ? { ...panel, marginLeft: '12%' } : {}),
        ...(['status', 'tool'].includes(type) ? muted : {}), ...(type === 'error' ? { color: 'var(--dt-destructive)' } : {}) } },
        h('strong', { style: { ...muted, display: 'block' } }, labels[type] || type, title && ` · ${title}`), text))),
    (error || state.error) && h('div', { role: 'alert', style: row }, error || message(state.error),
      state.error ? button('Retry', () => state.refetch(), locked) : button('Dismiss', () => setError(''))),
    permission && !state.error && h('aside', { key: permission.id, style: panel },
      h('strong', null, 'Permission requested · ', permission.title),
      h('pre', { style: { whiteSpace: 'pre-wrap', maxHeight: '20vh', overflow: 'auto' } }, permission.detail),
      h('div', { style: row }, button('Deny', () => decide(false), locked), button('Allow once', () => decide(true), locked))),
    slash && !reviewing && !/\s/.test(draft.trimStart()) && commands.length > 0 &&
      h(Commands, { commands, draft, insert, locked, picker, composer }),
    slash && !command && state.isSuccess && h('div', { role: 'status', style: muted },
      !commands.length ? 'No commands available' : commands.some(c => `/${c.name}`.startsWith(token))
        ? 'Select a command to continue' : 'Unknown command. Type / to see available commands.'),
    invalid && h('div', { role: 'alert' }, 'Use one line starting with / and plain text arguments.'),
    command && h('div', { style: muted }, command.description, command.hint && ` · ${command.hint}`,
      command.name === 'swarm' && ' · High quota use. Assign separate tasks and verify the combined result.'),
    reviewing && h('section', { style: panel, 'aria-label': 'Confirm command' },
      h('strong', null, 'Run this command in Antigravity?'),
      h('pre', { style: preview, tabIndex: 0, autoFocus: true, 'aria-label': 'Full command draft' }, review.text),
      h('div', { style: row }, button('Cancel', () => { setReview(null); composer.current.focus() }),
        button('Confirm and send', submit, !ready, 'default'))),
    h(Textarea, { ref: composer, value: draft, disabled: locked, 'aria-label': 'Message', placeholder: 'Message Antigravity · / for commands · Shift+Enter for a new line',
      onChange: e => edit(e.target.value), onKeyDown: e => {
        if (e.nativeEvent.isComposing) return
        if (e.key === 'ArrowDown' && picker.current?.querySelector('button')) {
          e.preventDefault()
          picker.current.querySelector('button').focus()
        }
        if (e.key === 'Escape' && reviewing) setReview(null)
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
      } }),
    h('div', { style: row }, h('select', { 'aria-label': 'Model', value: model, disabled: locked || busy,
      style: { ...panel, padding: 6, maxWidth: '70%', background: 'var(--background)', color: 'inherit' },
      onChange: e => choose(e.target.value) }, models.map(m => h('option', { key: m.id, value: m.id }, m.name || m.id))),
      model === 'gemini-4-neon' && session.levels?.length > 0 && h('select', {
        'aria-label': 'Neon reasoning', value: effort, disabled: locked || busy,
        style: { ...panel, padding: 6, background: 'var(--background)', color: 'inherit' },
        onChange: e => setEffort(e.target.value) }, session.levels.map(level => h('option', { key: level, value: level }, level))),
      h('span', { role: 'status', style: { ...muted, flex: 1 } }, busy ? permission ? 'Waiting for permission' : `Working · ${state.data.model}` : ''),
      busy || state.error ? button('Cancel', () => act('/cancel'), locked) : !reviewing && button(slash ? 'Review command' : 'Send', send, !ready, 'default')))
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
