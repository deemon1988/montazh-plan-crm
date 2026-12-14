import json
import secrets
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

from app import initialize, make_server, PASSWORD

class HostedDemoTest(unittest.TestCase):
    def test_in_app_password_and_secure_demo_session(self):
        external='https://demo.example'
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'demo.sqlite3'
            initialize(path)
            key=secrets.token_urlsafe(32)
            headers={'Content-Type':'application/json','Origin':external}
            with make_server(path,0,demo_key=key,public_origin=external) as server:
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                def req(method,url,headers=None,data=None):
                    c=HTTPConnection('127.0.0.1',server.server_port,timeout=10)
                    try:
                        c.request(method,url,data,headers or {})
                        r=c.getresponse()
                        return r.status,dict(r.getheaders()),r.read()
                    finally:
                        c.close()
                try:
                    self.assertEqual(req('GET','/healthz')[0],200)
                    for url in ('/','/app.js','/style.css'):
                        code,h,_=req('GET',url)
                        self.assertEqual(code,200)
                        self.assertNotIn('WWW-Authenticate',h)
                        self.assertIn('noindex',h['X-Robots-Tag'])
                    self.assertIn(b'data-hosted-demo="true"',req('GET','/')[2])
                    self.assertNotIn(key.encode(),req('GET','/app.js')[2])
                    self.assertEqual(req('GET','/api/state')[0],401)
                    def post(path, body, extra=None):
                        return req('POST','/api/'+path,{**headers,**(extra or {})},json.dumps(body))
                    self.assertEqual(post('demo-role',{'login':'dispatcher'})[0],401)
                    self.assertEqual(post('login',{'login':'dispatcher','password':PASSWORD})[0],401)
                    self.assertEqual(post('login',{'login':'dispatcher','password':key},
                                          {'Origin':'https://other.example'})[0],403)
                    code,h,_=post('login',{'login':'dispatcher','password':key})
                    self.assertEqual(code,200)
                    self.assertTrue(h['Set-Cookie'].startswith('__Host-mp_demo_session='))
                    for flag in ('Secure','HttpOnly','SameSite=Strict','Path=/'):
                        self.assertIn(flag,h['Set-Cookie'])
                    session={'Cookie':h['Set-Cookie'].split(';')[0]}
                    def role(session):
                        code,_,body=req('GET','/api/state',session)
                        self.assertEqual(code,200)
                        return json.loads(body)['user']['role']
                    self.assertEqual(role(session),'dispatcher')
                    self.assertEqual(req('GET','/api/state',
                                         {'Cookie':session['Cookie'].replace('__Host-mp_demo_session','crm_session')})[0],401)
                    self.assertEqual(post('demo-role',{'login':'not-a-demo-user'},session)[0],400)
                    code,h,_=post('demo-role',{'login':'engineer'},session)
                    self.assertEqual(code,200)
                    next_session={'Cookie':h['Set-Cookie'].split(';')[0]}
                    self.assertEqual(req('GET','/api/state',session)[0],401)
                    self.assertEqual(role(next_session),'engineer')
                    self.assertEqual(post('logout',{},next_session)[0],200)
                    self.assertEqual(req('GET','/api/state',next_session)[0],401)
                finally:
                    server.shutdown()
                    thread.join()

    def test_listener_refuses_external_bind_without_auth(self):
        with self.assertRaises(ValueError):
            make_server(Path('unused.sqlite3'),0,host='0.0.0.0')
