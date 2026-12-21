"""Local single-user Desktop API. One stdio ACP agent per opaque handle."""
import asyncio
import json
import os
import re
import secrets
import signal
from collections import deque
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field


class Body(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Open(Body):
    cwd: str = Field(min_length=1, max_length=4096)
    resume: str | None = Field(None, pattern=r"^[a-zA-Z0-9_-]{1,128}$")


class Handle(Body):
    handle: str = Field(min_length=1, max_length=128)


class Send(Handle):
    model: str = Field(min_length=1, max_length=256)
    effort: str | None = Field(None, max_length=32)
    text: str = Field(min_length=1, max_length=65536)
    confirmed: bool = False


class State(Handle):
    since: int = Field(ge=0)


class Decision(Handle):
    id: str = Field(min_length=1, max_length=128)
    allow: bool


COMMAND = ('/usr/bin/agy', 'acp', '--sandbox', '--disable-telemetry',
           '--include-default-customizations=false')
MAX_SESSIONS = 4
IDLE = 60
LEASE = 20
TURN = 1200


def commands_from(items: object) -> dict[str, dict[str, str]]:
    commands = {}
    seen = {'shell', 'bang', 'schedule', 'goal'}
    for item in objects(items):
        name = item.get('name')
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,127}', name):
            continue
        key = name.lower()
        if key in seen:
            commands.pop(key, None)
            continue
        seen.add(key)
        description = item.get('description')
        spec = item.get('input')
        hint = spec.get('hint') if isinstance(spec, dict) else ''
        if isinstance(description, str) and isinstance(hint, str) and (spec is None or isinstance(spec, dict)):
            commands[key] = dict(name=name, description=description, hint=hint)
    return {cmd['name']: cmd for cmd in commands.values()}


def objects(value: object) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


class Session:
    def __init__(self, resume):
        self.handle = secrets.token_urlsafe(32)
        self.sid = resume
        self.proc = self.reader = self.timer = None
        self.pending = self.permission = None
        self.rpc_id = self.cursor = self.size = 0
        self.events = deque()
        self.commands: dict[str, dict[str, str]] = {}
        self.early_commands = {}
        self.tools: dict[str, tuple[bool, str]] = {}
        self.models = {}
        self.model = ''
        self.busy = self.cancelled = self.dead = False
        self.phase = 'opening'

    def expire_in(self, seconds):
        if self.timer:
            self.timer.cancel()
        self.timer = asyncio.get_running_loop().call_later(
            seconds, lambda: asyncio.create_task(self.close()))

    def event(self, kind: str, text: object, title: str = "") -> None:
        if not isinstance(text, str) or not text:
            return
        self.cursor += 1
        event = dict(type=kind, text=text)
        if title:
            event['title'] = title
        self.events.append(event)
        self.size += len(text) + len(title)
        while len(self.events) > 4096 or self.size > 1048576:
            expired = self.events.popleft()
            self.size -= len(expired['text']) + len(expired.get('title', ''))

    def validate_prompt(self, body: Send) -> None:
        text = body.text
        if not text.strip() or text.lstrip().startswith('!') or '\x00' in text:
            raise HTTPException(400, 'Expected a plain text prompt')
        if text.lstrip().startswith('/'):
            token, _, args = text.partition(' ')
            if (not token.startswith('/') or token[1:] not in self.commands or
                    not text.isprintable() or args.lstrip().startswith(('/', '!'))):
                raise HTTPException(400, 'Unsupported or malformed slash command')
            if not body.confirmed:
                raise HTTPException(400, 'Confirm the slash command first')

    def configure(self, options):
        config = {o['id']: o for o in options}
        if config['mode']['currentValue'] != 'default':
            raise HTTPException(409, 'agy must use default permission mode')
        self.effort = config.get('thought_level', {}).get('currentValue')
        self.levels = [v['value'] for v in config.get('thought_level', {}).get('options', [])]
        model = config['model']
        self.models = {o['value']: o['name'] for o in model['options']}
        self.model = model['currentValue']
        if self.model not in self.models:
            raise ValueError('Unavailable model')

    async def start(self, cwd):
        env = {k: os.environ[k] for k in ('HOME', 'XDG_RUNTIME_DIR',
               'DBUS_SESSION_BUS_ADDRESS', 'TMPDIR') if k in os.environ}
        env.update(PATH='/usr/bin', LANG='C.UTF-8')
        self.proc = await asyncio.create_subprocess_exec(
            *COMMAND, cwd=cwd, env=env, start_new_session=True,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, limit=1048576)
        self.reader = asyncio.create_task(self.read())
        info = await self.call('initialize', dict(protocolVersion=1, clientCapabilities={}))
        if info['protocolVersion'] != 1:
            raise ValueError('ACP version')
        params = dict(cwd=cwd, mcpServers=[])
        if self.sid:
            result = await self.call('session/load', dict(params, sessionId=self.sid))
            if result.get('sessionId', self.sid) != self.sid:
                raise ValueError('Different session')
        else:
            result = await self.call('session/new', params)
            self.sid = result['sessionId']
            if not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', self.sid):
                raise ValueError('Bad session ID')
            self.commands = self.early_commands.get(self.sid, {})
            self.early_commands.clear()
        self.configure(result['configOptions'])
        self.phase = 'idle'
        self.expire_in(IDLE)

    def write(self, **message):
        if self.dead or self.proc.stdin.is_closing():
            raise HTTPException(410, 'agy stopped; reopen the session')
        self.proc.stdin.write((json.dumps(dict(jsonrpc='2.0', **message)) + '\n').encode())

    async def call(self, method, params):
        # Only one outbound RPC in flight. Permission replies and cancel are one-way.
        self.rpc_id += 1
        self.pending = asyncio.get_running_loop().create_future()
        try:
            self.write(id=self.rpc_id, method=method, params=params)
            await self.proc.stdin.drain()
            reply = await self.pending
            if self.dead or 'error' in reply:
                raise HTTPException(502, f'agy rejected {method}')
            return reply['result']
        finally:
            self.pending = None

    def update(self, update):
        kind = update['sessionUpdate']
        if kind in ('agent_message_chunk', 'user_message_chunk'):
            content = update['content']
            if content.get('type') == 'text' and (kind == 'agent_message_chunk' or self.phase == 'opening'):
                self.event('text' if kind == 'agent_message_chunk' else 'user', content['text'])
        elif kind in ('tool_call', 'tool_call_update'):
            self.tool_update(update)
        elif kind == 'available_commands_update':
            self.commands = commands_from(update.get('availableCommands'))
        elif kind == 'plan':
            for entry in objects(update.get('entries')):
                status, text = entry.get('status'), entry.get('content')
                if status in ('pending', 'in_progress', 'completed') and isinstance(text, str):
                    self.event('plan', f'{status}: {text}')
        elif kind == 'config_option_update':
            self.configure(update['configOptions'])
        elif kind == 'current_mode_update' and update['currentModeId'] != 'default':
            raise ValueError('Unsafe permission mode')

    def tool_update(self, update: dict) -> None:
        call = update.get('toolCallId')
        if not isinstance(call, str) or len(call) > 256:
            call = ''
        swarm, title = self.tools.get(call, (False, ''))
        status = update.get('status')
        if status not in ('pending', 'in_progress', 'completed', 'failed'):
            status = 'pending'
        named_swarm = update.get('name') in ('swarm', 'Swarm')
        # An unknown incremental update may belong to an evicted swarm call.
        if update.get('sessionUpdate') == 'tool_call_update' and call not in self.tools and not named_swarm:
            self.event('tool', f'Tool: {status}')
            return
        if swarm or named_swarm:
            # A completed dispatch says nothing about the worker's progress.
            if not swarm:
                title = 'Swarm'
            swarm = True
            raw = update.get('rawInput')
            if isinstance(raw, dict):
                action, worker = raw.get('action'), raw.get('name')
                if isinstance(action, str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', action):
                    title = f'Swarm {action}'
                    if isinstance(worker, str) and re.fullmatch(r'[a-zA-Z0-9_. -]{1,96}', worker):
                        title += f' ({worker})'
            self.event('worker', f"{title or 'Swarm'} · tool status: {status}")
        else:
            label = update.get('title') or title or update.get('kind') or 'Tool'
            title = label[:256] if isinstance(label, str) else 'Tool'
            self.event('tool', f'{title}: {status}')
            for location in objects(update.get('locations')):
                self.event('output', location.get('path'), title)
            for item in objects(update.get('content')):
                block = item.get('content')
                if item.get('type') == 'content' and isinstance(block, dict) and block.get('type') == 'text':
                    self.event('output', block.get('text'), title)
                elif item.get('type') == 'diff':
                    path, old, new = item.get('path'), item.get('oldText'), item.get('newText')
                    if isinstance(path, str) and isinstance(new, str) and (old is None or isinstance(old, str)):
                        lines = ['-' + line for line in (old or '').splitlines()]
                        lines.extend('+' + line for line in new.splitlines())
                        self.event('diff', '\n'.join(lines), path)
        if call:
            self.tools[call] = swarm, title
            if len(self.tools) > 512:
                self.tools.pop(next(iter(self.tools)))

    def ask(self, rid, params):
        options = params['options']
        choices = {o['kind']: o['optionId'] for o in options}
        tool = params['toolCall']
        detail = json.dumps({k: tool[k] for k in ('kind', 'locations', 'rawInput', 'content')
                             if k in tool}, ensure_ascii=False, indent=2)
        if (not str(tool.get('title') or '').strip() or
                not any(tool.get(k) for k in ('rawInput', 'locations', 'content')) or
                self.phase != 'prompt' or self.cancelled or self.permission or
                params.get('sessionId') != self.sid or not choices.get('allow_once') or
                len(set(choices.values())) != len(options) or len(detail) > 65536):
            self.write(id=rid, result={'outcome': {'outcome': 'cancelled'}})
            self.event('status', 'Permission request declined')
            return
        self.permission = dict(id=secrets.token_urlsafe(20), title=tool.get('title') or 'Tool', detail=detail)
        self.request_id, self.choices = rid, choices

    def decide(self, allow):
        option = self.choices.get('allow_once' if allow else 'reject_once')
        outcome = dict(outcome='selected', optionId=option) if option else dict(outcome='cancelled')
        self.write(id=self.request_id, result=dict(outcome=outcome))
        self.permission = None

    async def read(self):
        try:
            async for line in self.proc.stdout:
                msg = json.loads(line)
                method, rid = msg.get('method'), msg.get('id')
                params = msg.get('params', {})
                if not method:
                    if rid == self.rpc_id and self.pending and not self.pending.done():
                        self.pending.set_result(msg)
                elif rid is not None:
                    if method == 'session/request_permission':
                        self.ask(rid, params)
                    else:
                        self.write(id=rid, error=dict(code=-32601, message='Unsupported'))
                    await self.proc.stdin.drain()
                elif method == 'session/update':
                    update = params['update']
                    if self.sid and params.get('sessionId') == self.sid:
                        self.update(update)
                    elif not self.sid and update.get('sessionUpdate') == 'available_commands_update':
                        # Notifications can arrive before session/new returns its ID.
                        sid = params.get('sessionId')
                        if isinstance(sid, str) and (sid in self.early_commands or len(self.early_commands) < 4):
                            self.early_commands[sid] = commands_from(update.get('availableCommands'))
        except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError, HTTPException):
            pass
        finally:
            if not self.dead:
                self.event('error', 'ACP connection lost. Reopen the session.')
                await self.stop()

    async def turn(self, body):
        try:
            async with asyncio.timeout(TURN):
                if self.cancelled or self.dead:
                    return
                if body.model != self.model:
                    result = await self.call('session/set_config_option', dict(
                        sessionId=self.sid, configId='model', value=body.model))
                    self.configure(result['configOptions'])
                if self.cancelled:
                    self.event('status', 'cancelled')
                    return
                if self.model != body.model:
                    raise HTTPException(409, 'agy did not confirm selected model')
                if body.effort and self.effort != body.effort:
                    if body.effort not in self.levels:
                        raise HTTPException(409, 'Unsupported reasoning level')
                    result = await self.call('session/set_config_option', dict(
                        sessionId=self.sid, configId='thought_level', value=body.effort))
                    self.configure(result['configOptions'])
                    if self.effort != body.effort or self.model != body.model:
                        raise HTTPException(409, 'agy did not confirm reasoning level')
                if self.cancelled:
                    return
                self.validate_prompt(body)  # Configuration may have changed the command list.
                self.phase = 'prompt'
                self.event('user', body.text)
                result = await self.call('session/prompt', dict(
                    sessionId=self.sid, prompt=[dict(type='text', text=body.text)]))
                self.event('status', result['stopReason'])
        except HTTPException as exc:
            self.event('error', exc.detail)
        except Exception:
            self.event('error', 'ACP turn failed or timed out; reopen the session')
            await self.stop()
        finally:
            self.busy = False
            self.permission = None
            self.phase = 'idle'
            if not self.dead:
                self.expire_in(IDLE)

    async def stop(self):
        if self.dead:
            return
        self.dead = True
        self.permission = None
        if self.pending and not self.pending.done():
            self.pending.set_result({'error': {}})
        if self.proc:
            self.proc.stdin.close()
            with suppress(ProcessLookupError):
                os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(self.proc.wait(), 1)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    os.killpg(self.proc.pid, signal.SIGKILL)
            await self.proc.wait()

    async def close(self):
        if self.timer:
            self.timer.cancel()
        await self.stop()
        sessions.pop(self.handle, None)


sessions: dict[str, Session] = {}


@asynccontextmanager
async def lifespan(app):
    try:
        yield
    finally:
        await asyncio.gather(*(s.close() for s in list(sessions.values())))


async def local(request: Request):
    if (not request.client or request.client.host not in ('127.0.0.1', '::1') or
            any(k in request.headers for k in ('forwarded', 'x-forwarded-for', 'x-real-ip'))):
        raise HTTPException(403, 'Direct local Desktop connections only')
    if request.headers.get('content-type', '').split(';')[0].strip() != 'application/json':
        raise HTTPException(415, 'JSON required')


router = APIRouter(lifespan=lifespan, dependencies=[Depends(local)])


def lookup(body):
    session = sessions.get(body.handle)
    if not session or session.phase == 'opening':
        raise HTTPException(404, 'Unknown session handle')
    if not session.dead and not session.busy:
        session.expire_in(IDLE)
    return session


@router.post('/open')
async def open_session(body: Open):
    try:
        path = Path(body.cwd)
        if not path.is_absolute() or not path.is_dir():
            raise ValueError
        cwd = str(path.resolve(strict=True))
    except (ValueError, OSError, RuntimeError):
        raise HTTPException(400, 'Expected an existing absolute workspace directory') from None
    if len(sessions) >= MAX_SESSIONS:
        raise HTTPException(429, 'Close another session first')
    if body.resume and any(s.sid == body.resume for s in sessions.values()):
        raise HTTPException(409, 'Session already open')
    s = Session(body.resume)
    sessions[s.handle] = s
    try:
        async with asyncio.timeout(25):
            await s.start(cwd)
        if s.dead:
            raise HTTPException(502, 'agy disconnected during startup')
        return dict(handle=s.handle, sessionId=s.sid, model=s.model, effort=s.effort, levels=s.levels,
                    models=[dict(id=k, name=v) for k, v in s.models.items()])
    except BaseException as exc:
        await s.close()
        if isinstance(exc, HTTPException) or not isinstance(exc, Exception):
            raise
        raise HTTPException(502, 'Cannot start agy ACP; check native sign-in and workspace') from None


@router.post('/send')
async def send(body: Send):
    s = lookup(body)
    if s.dead:
        raise HTTPException(410, 'Reopen the session')
    if s.busy:
        raise HTTPException(409, 'Turn in progress')
    if body.model not in s.models:
        raise HTTPException(400, 'Choose a listed model')
    s.validate_prompt(body)
    s.busy, s.cancelled, s.phase = True, False, 'config'
    s.expire_in(LEASE)
    s.task = asyncio.create_task(s.turn(body))
    return {}


@router.post('/state')
async def state(body: State):
    s = lookup(body)
    if s.busy and not s.cancelled:
        s.expire_in(LEASE)
    if body.since > s.cursor:
        raise HTTPException(400, 'Cursor ahead of session')
    offset = body.since - (s.cursor - len(s.events))
    events = list(s.events)[max(0, offset):]
    if offset < 0:
        events.insert(0, dict(type='status', text='Earlier events expired'))
    return dict(events=events, cursor=s.cursor, model=s.model, busy=s.busy, permission=s.permission,
                commands=list(s.commands.values()))


@router.post('/permission')
async def permission(body: Decision):
    s = lookup(body)
    if not s.permission or s.permission['id'] != body.id or s.cancelled:
        raise HTTPException(409, 'No matching permission request')
    s.decide(body.allow)
    return {}


@router.post('/cancel')
async def cancel(body: Handle):
    s = lookup(body)
    if s.busy and not s.cancelled:
        s.cancelled = True
        if s.phase == 'prompt':
            s.write(method='session/cancel', params=dict(sessionId=s.sid))
            if s.permission:
                s.decide(False)
        s.expire_in(10)
    return {}


@router.post('/close')
async def close(body: Handle):
    if session := sessions.get(body.handle):
        await session.close()
    return {}
