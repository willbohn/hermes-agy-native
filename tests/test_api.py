import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from dashboard import plugin_api as api


class Backend(unittest.TestCase):
    def setUp(self):
        self.cwd = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=self.cwd, GEMINI_API_KEY='fake', GOOGLE_API_KEY='fake'))
        self.assertEqual(api.COMMAND[:3], ('/usr/bin/agy','acp','--sandbox'))
        self.enterContext(patch.object(api, 'COMMAND', (sys.executable, '-I', str(Path(__file__).with_name('peer.py').resolve()))))
        app = FastAPI()
        app.include_router(api.router, prefix='/api/plugins/agy-native')
        self.c = self.enterContext(TestClient(app, client=('127.0.0.1',1234)))

    def post(self, route, code=200, **body):
        r = self.c.post('/api/plugins/agy-native/'+route, json=body)
        self.assertEqual(r.status_code, code, r.text)
        if code != 200:
            self.assertIn('detail', r.json())
        return r.json()

    def poll(self, handle, waiting, since=0):
        for _ in range(100):
            state = self.post('state', handle=handle, since=since)
            if bool(state['permission']) == waiting and state['busy'] == waiting:
                return state
            time.sleep(.01)
        self.fail(state)

    def test_missing_details_and_expired_close(self):
        s = api.Session('native')
        s.phase = 'prompt'
        with patch.object(s, 'write') as write:
            s.ask(1, dict(sessionId='native', toolCall={'title':'Edit'},
                          options=[dict(kind='allow_once',optionId='yes')]))
            self.assertIsNone(s.permission)
            write.assert_called_once_with(id=1, result={'outcome':{'outcome':'cancelled'}})
        self.post('close',handle='expired')

    def test_decisions_and_cancel(self):
        data = self.post('open', cwd=self.cwd)
        h = data['handle']
        self.assertNotEqual(h, data['sessionId'])
        self.assertEqual(data['models'][1], dict(id='two',name='TWO'))
        cursor = 0
        for choice, result in [(True,'yes: completed'), (False,'no: completed'), (None,'cancelled')]:
            self.post('send', handle=h, model='two', text='hello')
            s = self.poll(h, True, cursor)
            self.assertEqual(s['model'], 'two')
            self.assertEqual([e['text'] for e in s['events']], ['hello','visible','Edit: pending'])
            self.post('send',409,handle=h,model='one',text='busy')
            self.post('permission',409,handle=h,id='wrong',allow=True)
            token = s['permission']['id']
            if choice is None:
                self.post('cancel',handle=h)
            else:
                self.post('permission',handle=h,id=token,allow=choice)
            self.post('permission',409,handle=h,id=token,allow=True)
            done = self.poll(h, False, s['cursor'])
            self.assertEqual(done['events'][0]['text'], result)
            cursor = done['cursor']
        proc = api.sessions[h].proc
        self.post('close',handle=h)
        self.assertIsNotNone(proc.returncode)
        self.post('state',404,handle=h,since=0)

    def test_resume(self):
        self.assertNotIn('private', str(self.post('open',502,cwd=self.cwd,resume='unknown')))
        self.assertFalse(api.sessions)
        h = self.post('open',cwd=self.cwd,resume='native')['handle']
        self.assertEqual(self.poll(h,False)['events'],[dict(type='user',text='history')])
        self.post('open',409,cwd=self.cwd,resume='native')
        with patch.object(api,'MAX_SESSIONS',1):
            self.post('open',429,cwd=self.cwd)

    def test_boundary(self):
        self.post('open',400,cwd='relative')
        self.post('open',422,cwd=self.cwd,command='other')
        self.post('open',422,cwd=self.cwd,resume='../other')
        self.post('cancel',404,handle='unknown')
        self.c.headers['x-forwarded-for']='192.0.2.1'
        self.post('open',403,cwd=self.cwd)
        del self.c.headers['x-forwarded-for']
        h = self.post('open',cwd=self.cwd)['handle']
        self.post('send',400,handle=h,model='other',text='hello')
        self.post('send',400,handle=h,model='one',text='!command')
        self.post('state',422,handle=h,since=True)
        self.post('permission',422,handle=h,id='x',allow='true')
