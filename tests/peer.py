"""Synthetic ACP peer. No networking or real agent calls."""
import json
import os
import sys

assert not {'GEMINI_API_KEY','GOOGLE_API_KEY','HERMES_HOME'} & set(os.environ)


def emit(**msg):
    print(json.dumps(dict(jsonrpc='2.0', **msg)), flush=True)


def update(event, **fields):
    emit(method='session/update', params=dict(sessionId='native', update=dict(sessionUpdate=event, **fields)))


def config(model):
    return [dict(id='mode', currentValue='default'), dict(id='model', currentValue=model,
            options=[dict(value=k, name=k.upper()) for k in ('one','two')])]


for line in sys.stdin:
    msg = json.loads(line)
    rid, method, p = msg.get('id'), msg.get('method'), msg.get('params')
    if method == 'initialize':
        assert p['clientCapabilities'] == {}
        emit(id=rid, result=dict(protocolVersion=1))
    elif method in ('session/load', 'session/new'):
        assert p['cwd'] == os.getcwd() and p['mcpServers'] == []
        if method == 'session/load':
            if p['sessionId'] != 'native':
                emit(id=rid, error=dict(code=-32000, message='private'))
                continue
            update('user_message_chunk', content=dict(type='text', text='history'))
        update('available_commands_update', availableCommands=[
            dict(name='swarm', description='Parallel tasks'),
            dict(name='run-workflow', description='Workflow', input=dict(hint='task')),
            *[dict(name=n, description='Blocked') for n in
              ('shell', 'bang', 'schedule', 'goal', 'bad name', '/bad', 'dup', 'DUP')]])
        emit(id=rid, result=dict(sessionId='native', configOptions=config('one')))
        emit(method='session/update', params=dict(sessionId='foreign', update=dict(
            sessionUpdate='available_commands_update', availableCommands=[])))
    elif method == 'session/set_config_option':
        assert p == dict(sessionId='native', configId='model', value='two')
        update('available_commands_update', availableCommands=[])
        emit(id=rid, result=dict(configOptions=config('two')))
    elif method == 'session/prompt':
        turn = rid
        update('agent_thought_chunk', content=dict(type='text', text='hidden'))
        if p['prompt'][0]['text'].startswith('/'):
            assert p == dict(sessionId='native', prompt=[dict(type='text', text='/swarm check tests')])
            update('plan', entries=[dict(status='in_progress', content='Check tests', priority='high')])
            update('tool_call', toolCallId='s', kind='other', name='swarm', status='pending',
                   title='hidden', rawInput=dict(action='dispatch', name='reviewer', brief='hidden'))
            update('tool_call_update', toolCallId='s', status='completed', rawOutput='hidden',
                   content=[dict(type='content', content=dict(type='text', text='hidden'))])
            update('tool_call', toolCallId='e', title='Edit', locations=[dict(path='sample.py')])
            update('tool_call_update', toolCallId='e', status='completed', rawOutput='hidden', content=[
                dict(type='content', content=dict(type='text', text='Result')),
                dict(type='content', content=dict(type='resource', resource=dict(text='hidden'))),
                dict(type='diff', path='sample.py', oldText='before', newText='after')])
            update('available_commands_update', availableCommands=[])
        update('agent_message_chunk', content=dict(type='text', text='visible'))
        update('tool_call', toolCallId='edit', title='Edit', status='pending')
        emit(id=55, method='session/request_permission', params=dict(sessionId='native',
             toolCall=dict(title='Edit', rawInput=dict(path='test')),
             options=[dict(kind=k, optionId=v) for k,v in [('allow_always','never'),
                      ('allow_once','yes'),('reject_once','no')]]))
    elif method == 'session/cancel':
        assert rid is None and p['sessionId'] == 'native'
        emit(id=turn, result=dict(stopReason='cancelled'))
        turn = None
    else:
        assert rid == 55
        choice = msg['result']['outcome']['optionId']
        assert choice in ('yes','no')
        if turn:
            update('tool_call_update', toolCallId='edit', title=choice, status='completed')
            emit(id=turn, result=dict(stopReason='end_turn'))
