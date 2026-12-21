"""Synthetic ACP peer. No networking or real agent calls."""
import json
import os
import sys

assert not {'GEMINI_API_KEY','GOOGLE_API_KEY','HERMES_HOME'} & set(os.environ)


def emit(**msg):
    print(json.dumps(dict(jsonrpc='2.0', **msg)), flush=True)


def update(kind, **fields):
    emit(method='session/update', params=dict(sessionId='native', update=dict(sessionUpdate=kind, **fields)))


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
        emit(id=rid, result=dict(sessionId='native', configOptions=config('one')))
    elif method == 'session/set_config_option':
        assert p == dict(sessionId='native', configId='model', value='two')
        emit(id=rid, result=dict(configOptions=config('two')))
    elif method == 'session/prompt':
        turn = rid
        update('agent_thought_chunk', content=dict(type='text', text='hidden'))
        update('agent_message_chunk', content=dict(type='text', text='visible'))
        update('tool_call', title='Edit', status='pending')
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
            update('tool_call_update', title=choice, status='completed')
            emit(id=turn, result=dict(stopReason='end_turn'))
