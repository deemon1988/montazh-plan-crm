import base64
import json
import secrets
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

from app import initialize, make_server, PASSWORD

class HostedDemoTest(unittest.TestCase):
    def test_gateway_and_secure_demo_session(self):
        external='https://demo.example'
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'demo.sqlite3'
            initialize(path)
            key=secrets.token_urlsafe(32)
            headers={'Authorization':'Basic '+base64.b64encode(('demo:'+key).encode()).decode()}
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
                    for url in ('/','/app.js','/api/state'):
                        code,h,_=req('GET',url)
                        self.assertEqual(code,401)
                        self.assertIn('WWW-Authenticate',h)
                    self.assertEqual(req('GET','/',headers)[0],200)
                    self.assertEqual(req('GET','/api/state',headers)[0],401)
                    code,h,_=req('POST','/api/login',{**headers,'Content-Type':'application/json','Origin':external},
                                json.dumps({'login':'dispatcher','password':PASSWORD}))
                    self.assertEqual(code,200)
                    self.assertIn('; Secure',h['Set-Cookie'])
                    code,_,body=req('GET','/api/state',{**headers,'Cookie':h['Set-Cookie'].split(';')[0]})
                    self.assertEqual(code,200)
                    self.assertEqual(json.loads(body)['user']['role'],'dispatcher')
                finally:
                    server.shutdown()
                    thread.join()

    def test_listener_refuses_external_bind_without_auth(self):
        with self.assertRaises(ValueError):
            make_server(Path('unused.sqlite3'),0,host='0.0.0.0')
