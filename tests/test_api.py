import concurrent.futures
import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest import TestCase

from app import connection, initialize, make_server, PASSWORD, SCHEMA


class APITest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = Path(cls.tmp.name) / 'crm.sqlite'
        initialize(cls.db, seed=False)
        cls.server = make_server(cls.db, 0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.tmp.cleanup()

    def req(self, method, uri, data=None, cookie='', expected=200, **headers):
        if data is not None:
            data = json.dumps(data).encode()
            headers['Content-Type'] = 'application/json'
        if cookie:
            headers['Cookie'] = cookie
        c = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            c.request(method, uri, body=data, headers=headers)
            r = c.getresponse()
            raw = r.read()
            if expected is not None:
                self.assertEqual(expected, r.status, raw.decode()[:500])
            result = json.loads(raw) if 'application/json' in r.getheader('Content-Type','') else raw
            return result, r.status if expected is None else r.getheader('Set-Cookie','').split(';')[0]
        finally:
            c.close()

    def login(self, account):
        return self.req('POST','/api/login',{'login':account,'password':PASSWORD})[1]

    def post(self, url, data, user, code=200):
        return self.req('POST','/api/'+url,data,user,code)[0]

    def get(self, url, user, code=200):
        return self.req('GET','/api/'+url,cookie=user,expected=code)[0]

    def setup_client(self, admin, needs="yes"):
        cl = self.post('clients',{'name':'Условный клиент','contact':'без реальных данных','address':'Демо-объект 1'},admin)['id']
        s = self.get('clients/'+str(cl),admin)['sites'][0]['id']
        l = self.post('leads',{'site_id':s,'title':'Установка септика','needs_survey':needs},admin)['id']
        return cl,s,l

    @staticmethod
    def v(s,l,assignee=2,kind='survey',start='2032-05-01T10:00',end='2032-05-01T11:00'):
        return dict(site_id=s,lead_id=l,assignee=assignee,kind=kind,start=start,end=end,notes='Согласовать время')

    def test_entry_auth_and_validation(self):
        html, _ = self.req('GET','/')
        self.assertIn(b'/app.js',html)
        self.req('GET','/api/state',expected=401)
        self.req('POST','/api/login',{'login':'engineer','password':'wrong'},expected=401)
        u = self.login('dispatcher')
        self.req('POST','/api/clients',{},u,403,Origin='https://invalid.example')
        self.post('clients',{'name':' ', 'address':'demo'},u,400)
        self.post('logout',{},u)
        self.get('state',u,401)

    def test_intake_to_service_and_history(self):
        a,e,b=map(self.login,('dispatcher','engineer','crew'))
        cid,site,lead=self.setup_client(a)
        survey=self.post('visits',self.v(site,lead),a)['id']
        install=self.post('visits',self.v(site,lead,4,'install','2032-05-02T10:00','2032-05-02T11:00'),a)['id']
        self.post(f'leads/{lead}/stage',{'stage':'Замер'},a,409)
        self.assertEqual(self.get(f'leads/{lead}',a)['stage'],'Новая')
        self.post(f'visits/{install}/accept',{},e,404)
        self.post(f'visits/{install}/accept',{},a,403)
        self.post(f'visits/{install}/accept',{},b)
        self.assertEqual(self.get(f'leads/{lead}',a)['stage'],'Новая')
        self.post(f'leads/{lead}/stage',{'stage':'Монтаж'},a,409)
        self.post(f'visits/{survey}/accept',{},a,403)
        self.post(f'visits/{survey}/accept',{},b,404)
        self.post(f'visits/{survey}/finish',{'result':'Без начала'},e,409)
        self.post(f'visits/{survey}/accept',{},e)
        self.assertTrue(self.get(f'visits/{survey}',e)['accepted_at'])
        self.assertEqual(self.get(f'leads/{lead}',a)['stage'],'Новая')
        self.post(f'visits/{survey}/finish',{'result':'Без перевода'},e,409)
        self.post(f'leads/{lead}/stage',{'stage':'Замер'},e,403)
        self.post(f'leads/{lead}/stage',{'stage':'Замер'},a)
        self.assertEqual(self.get(f'leads/{lead}',a)['stage'],'Замер')
        self.post(f'leads/{lead}/stage',{'stage':'Новая'},a,403)
        self.post(f'visits/{survey}/finish',{'result':'Замер выполнен'},e)
        self.assertEqual(self.get(f'leads/{lead}',a)['stage'],'Замер')
        self.assertTrue(self.get(f'visits/{install}',b)['accepted_at'])
        self.post(f'visits/{install}/finish',{'result':'Без перевода'},b,409)
        self.post(f'leads/{lead}/stage',{'stage':'Монтаж'},b,403)
        self.post(f'leads/{lead}/stage',{'stage':'Монтаж'},a)
        self.assertEqual(self.get(f'leads/{lead}',a)['stage'],'Монтаж')
        self.post(f'visits/{install}/finish',{'result':' '},b,400)
        self.assertTrue(self.post(f'visits/{install}/finish',{'result':'Септик установлен'},b)['lead_closed'])
        self.assertEqual(self.get(f'leads/{lead}',a)['stage'],'Завершена')
        self.assertIn('Септик установлен',' '.join(h['details'] for h in self.get(f'clients/{cid}',a)['history']))

    def test_conflict_move_cancel_and_adjacent_slots(self):
        a=self.login('dispatcher')
        c,s,l=self.setup_client(a)
        v=self.v(s,l,3,start='2033-01-03T10:00',end='2033-01-03T12:00')
        vid=self.post('visits',v,a)['id']
        self.post('visits',{**v,'start':'2033-01-03T11:50','end':'2033-01-03T12:10'},a,409)
        self.post('visits',{**v,'end':'2033-01-03T09:00'},a,400)
        next_vid=self.post('visits',{**v,'start':'2033-01-03T12:00','end':'2033-01-03T13:00'},a)['id']
        self.post(f'visits/{next_vid}', {**v,'start':'2033-01-03T10:00','end':'2033-01-03T11:00'},a,409)
        self.post(f'visits/{vid}', {**v,'start':'2033-01-03T14:00','end':'2033-01-03T15:00'},a)
        self.assertEqual(self.get(f'visits/{vid}',a)['start'],'2033-01-03T14:00')
        self.post(f'visits/{vid}/cancel',{'reason':'Перенесено на другой день'},a)
        self.post('visits',{**v,'start':'2033-01-03T14:00','end':'2033-01-03T15:00'},a)
        hist = self.get(f'clients/{c}',a)['history']
        moved = next(x for x in hist if x['event']=='Выезд изменён')['details']
        self.assertIn('10:00',moved)
        self.assertIn('14:00',moved)
        self.assertTrue(any(x['event']=='Выезд отменён' for x in hist))

    def test_completed_visit_no_longer_blocks_same_engineer(self):
        a,e=map(self.login,('dispatcher','engineer'))
        _,site,lead=self.setup_client(a)
        _,site2,lead2=self.setup_client(a)
        first=dict(start='2045-01-03T09:00',end='2045-01-03T11:00')
        overlapping=dict(start='2045-01-03T09:00',end='2045-01-03T10:00')
        v=self.post('visits',self.v(site,lead,**first),a)['id']
        new=self.v(site2,lead2,**overlapping)
        self.post('visits',new,a,409)
        self.post(f'visits/{v}/accept',{},e)
        self.post(f'leads/{lead}/stage',{'stage':'Замер'},a)
        self.post('visits',new,a,409)
        self.post(f'visits/{v}/finish',{'result':'Замер сохранён'},e)
        new_v=self.post('visits',new,a)['id']
        self.assertEqual(self.get(f'visits/{new_v}',e)['status'],'planned')
        prior=self.get(f'visits/{v}',e)
        self.assertEqual((prior['status'],prior['result']),('done','Замер сохранён'))

    def test_conflict_during_simultaneous_booking(self):
        a=self.login('dispatcher')
        _,s,l=self.setup_client(a)
        v=self.v(s,l,3,start='2034-01-05T08:00',end='2034-01-05T09:00')
        def book():
            return self.req('POST','/api/visits',v,a,expected=None)[1]
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            result = list(pool.map(lambda _:book(),range(2)))
        self.assertCountEqual(result,[200,409])

    def test_repeat_survey_is_prepared_by_dispatcher_and_accepted_by_engineer(self):
        a,e,b=map(self.login,('dispatcher','engineer','crew'))
        _,site,lead=self.setup_client(a)
        v=self.post('visits',self.v(site,lead,start='2040-01-02T09:00',end='2040-01-02T10:00'),a)['id']
        self.post(f'visits/{v}/accept',{},e)
        self.post(f'leads/{lead}/stage',{'stage':'Замер'},a)
        self.post(f'visits/{v}/finish',{'result':'Первый замер'},e)
        self.post(f'leads/{lead}/stage',{'stage':'Монтаж'},a,409)
        self.post(f'leads/{lead}/stage',{'stage':'Завершена'},a,403)
        self.post(f'leads/{lead}/edit',{'title':'Установка септика','needs_survey':'yes','repeat_survey':'yes','reason':'Изменился участок'},a)
        self.assertFalse(self.get(f'leads/{lead}',a)['survey_done'])
        self.assertEqual(self.get(f'visits/{v}',e)['result'],'Первый замер')
        v2=self.post('visits',self.v(site,lead,start='2040-01-03T09:00',end='2040-01-03T10:00'),a)['id']
        self.post(f'visits/{v2}/accept',{},e)
        self.post(f'visits/{v2}/finish',{'result':'Повторный замер'},e)
        self.assertTrue(self.get(f'leads/{lead}',a)['survey_done'])

    def test_cancel_lead_by_assignee_or_dispatcher_without_assignee(self):
        a,e,other,b=map(self.login,('dispatcher','engineer','engineer2','crew'))
        cid,site,lead=self.setup_client(a)
        survey=self.post('visits',self.v(site,lead,start='2041-01-02T09:00',end='2041-01-02T10:00'),a)['id']
        install=self.post('visits',self.v(site,lead,4,'install','2041-01-03T09:00','2041-01-03T10:00'),a)['id']
        reason={'reason':'Клиент отменил заказ'}
        self.post(f'leads/{lead}/stage',{'stage':'Отменена',**reason},a,403)
        self.post(f'visits/{survey}/cancel-lead',reason,other,404)
        self.post(f'visits/{survey}/cancel-lead',{},e,400)
        self.post(f'visits/{survey}/accept',{},e)
        self.post(f'visits/{survey}/cancel-lead',reason,e)
        self.assertEqual(self.get(f'leads/{lead}',a)['stage'],'Отменена')
        self.assertEqual(self.get(f'visits/{survey}',e)['status'],'cancelled')
        self.assertEqual(self.get(f'visits/{install}',b)['status'],'cancelled')
        self.post(f'visits/{install}/start',{},b,409)
        self.assertTrue(any(x['event']=='Заявка отменена' and x['actor']=='Инженер Алексей' and reason['reason'] in x['details']
                            for x in self.get(f'clients/{cid}',a)['history']))
        _,_,unassigned=self.setup_client(a)
        self.post(f'leads/{unassigned}/stage',{'stage':'Отменена',**reason},a)
        self.assertEqual(self.get(f'leads/{unassigned}',a)['stage'],'Отменена')

    def test_complete_after_last_install_without_survey(self):
        a,b=map(self.login,('dispatcher','crew'))
        _,site,lead=self.setup_client(a,'no')
        first=self.post('visits',self.v(site,lead,4,'install','2042-01-02T09:00','2042-01-02T10:00'),a)['id']
        last=self.post('visits',self.v(site,lead,4,'install','2042-01-03T09:00','2042-01-03T10:00'),a)['id']
        self.post(f'leads/{lead}/stage',{'stage':'Монтаж'},a,409)
        self.post(f'visits/{first}/accept',{},b)
        self.post(f'leads/{lead}/stage',{'stage':'Монтаж'},a)
        self.assertFalse(self.post(f'visits/{first}/finish',{'result':'Первый выезд'},b)['lead_closed'])
        self.assertEqual(self.get(f'leads/{lead}',a)['stage'],'Монтаж')
        self.post(f'visits/{last}/accept',{},b)
        self.assertTrue(self.post(f'visits/{last}/finish',{'result':'Второй выезд'},b)['lead_closed'])

    def test_legacy_cancelled_lead_frees_calendar_and_preserves_results(self):
        a,b=map(self.login,('dispatcher','crew'))
        cid,site,lead=self.setup_client(a,'no')
        body=self.v(site,lead,4,'install','2044-01-03T09:00','2044-01-03T10:00')
        stale=self.post('visits',body,a)['id']
        with connection(self.db,True) as db:
            db.execute("UPDATE leads SET stage='Отменена' WHERE id=?",(lead,))
            done=db.execute("""INSERT INTO visits(site_id,lead_id,kind,assignee,start,end,status,notes,result)
                VALUES(?,?,'install',4,'2044-01-02T09:00','2044-01-02T10:00','done','','Результат сохранён')""",
                (site,lead)).lastrowid
        initialize(self.db,seed=False)
        initialize(self.db,seed=False)
        fixed=self.get(f'visits/{stale}',b)
        self.assertEqual((fixed['status'],fixed['lead_stage']),('cancelled','Отменена'))
        self.assertEqual(self.get(f'visits/{done}',b)['result'],'Результат сохранён')
        self.assertEqual(self.get(f'visits/{done}',b)['status'],'done')
        self.assertEqual(sum(row['event']=='Выезд отменён' for row in self.get(f'clients/{cid}',a)['history']),1)
        self.post('visits',{**body,'kind':'service'},a,409)
        _,site2,lead2=self.setup_client(a,'no')
        self.post('visits',{**body,'site_id':site2,'lead_id':lead2},a)

    def test_moving_a_confirmed_survey_requires_a_fresh_confirmation(self):
        a,e,other=map(self.login,('dispatcher','engineer','engineer2'))
        _,site,lead=self.setup_client(a)
        body=self.v(site,lead,start='2046-01-03T09:00',end='2046-01-03T11:00')
        vid=self.post('visits',body,a)['id']
        self.post(f'visits/{vid}/accept',{},e)
        self.post(f'visits/{vid}',{**body,'notes':'Уточнили адрес'},a)
        self.assertTrue(self.get(f'visits/{vid}',e)['accepted_at'])
        self.post(f'visits/{vid}',{**body,'assignee':3},a)
        self.assertIsNone(self.get(f'visits/{vid}',other)['accepted_at'])
        self.post(f'leads/{lead}/stage',{'stage':'Замер'},a,409)
        self.post(f'visits/{vid}/accept',{},e,404)
        self.post(f'visits/{vid}/accept',{},other)
        self.post(f'leads/{lead}/stage',{'stage':'Замер'},a)
        self.assertEqual(self.get(f'leads/{lead}',a)['stage'],'Замер')

    def test_rescheduled_install_requires_fresh_confirmation(self):
        a,b=map(self.login,('dispatcher','crew'))
        _,site,lead=self.setup_client(a,'no')
        body=self.v(site,lead,4,'install','2047-01-03T09:00','2047-01-03T10:00')
        vid=self.post('visits',body,a)['id']
        self.post(f'visits/{vid}/accept',{},b)
        self.post(f'visits/{vid}',{**body,'start':'2047-01-03T12:00','end':'2047-01-03T13:00'},a)
        self.assertIsNone(self.get(f'visits/{vid}',b)['accepted_at'])
        self.post(f'leads/{lead}/stage',{'stage':'Монтаж'},a,409)
        self.post(f'visits/{vid}/accept',{},b)
        self.post(f'leads/{lead}/stage',{'stage':'Монтаж'},a)
        self.assertEqual(self.get(f'leads/{lead}',a)['stage'],'Монтаж')

    def test_existing_database_migration_keeps_unknown_and_original_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'old.sqlite'
            old=SCHEMA.replace(', needs_survey INTEGER CHECK(needs_survey IN (0,1)), survey_after INTEGER NOT NULL DEFAULT 0','').replace(', started_at TEXT, accepted_at TEXT','')
            with connection(path) as db:
                db.executescript(old)
                db.execute("INSERT INTO clients VALUES(1,'Демо','контакт')")
                db.execute("INSERT INTO sites VALUES(1,1,'Объект')")
                db.execute("INSERT INTO leads VALUES(1,1,'Старая заявка','Монтаж','')")
                db.execute("INSERT INTO history VALUES(1,1,'Диспетчер','2035-01-01T10:00','Старое событие','Детали')")
                db.execute("INSERT INTO stage_requests(lead_id,from_stage,to_stage,actor) VALUES(1,'Монтаж','Отменена','Диспетчер')")
            initialize(path,seed=False)
            initialize(path,seed=False)
            with connection(path) as db:
                self.assertEqual(tuple(db.execute('SELECT title,stage,needs_survey,survey_after FROM leads').fetchone()),
                                 ('Старая заявка','Монтаж',None,0))
                self.assertEqual(tuple(db.execute('SELECT details FROM history').fetchone()),('Детали',))
                self.assertTrue({'started_at','accepted_at'}<={row['name'] for row in db.execute('PRAGMA table_info(visits)')})
                self.assertEqual(db.execute('SELECT status FROM stage_requests').fetchone()[0],'cancelled')

if __name__ == '__main__':
    unittest.main()
