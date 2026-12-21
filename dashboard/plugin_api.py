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


class Session:
    def __init__(self, resume):
        self.handle = secrets.token_urlsafe(32)
        self.sid = resume
        self.proc = self.reader = self.timer = None
        self.pending = self.permission = None
        self.rpc_id = self.cursor = self.size = 0
        self.events = deque()
        self.models = {}
        self.model = ''
        self.busy = self.cancelled = self.dead = False
        self.phase = 'opening'

    def expire_in(self, seconds):
        if self.timer:
            self.timer.cancel()
        self.timer = asyncio.get_running_loop().call_later(
            seconds, lambda: asyncio.create_task(self.close()))

    def event(self, kind, text):
        if not isinstance(text, str) or not text:
            return
        self.cursor += 1
        self.events.append({'type': kind, 'text': text})
        self.size += len(text)
        while len(self.events) > 4096 or self.size > 1048576:
            self.size -= len(self.events.popleft()['text'])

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
            title = update.get('title') or update.get('kind') or 'Tool'
            self.event('tool', f"{title}: {update.get('status') or 'pending'}")
        elif kind == 'config_option_update':
            self.configure(update['configOptions'])
        elif kind == 'current_mode_update' and update['currentModeId'] != 'default':
            raise ValueError('Unsafe permission mode')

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
                elif method == 'session/update' and self.sid and params.get('sessionId') == self.sid:
                    self.update(params['update'])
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
    if body.model not in s.models or not body.text.strip() or body.text.lstrip().startswith(('!', '/')):
        raise HTTPException(400, 'Choose a listed model and provide a plain text prompt')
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
    return dict(events=events, cursor=s.cursor, model=s.model, busy=s.busy, permission=s.permission)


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
