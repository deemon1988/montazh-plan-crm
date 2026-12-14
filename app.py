"""Portable, loopback-only CRM demo. Python 3.11+, no third-party packages."""
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
PASSWORD = 'demo1234'
STAGES = ('Новая', 'Замер', 'Монтаж', 'Завершена', 'Отменена')
KINDS = {'survey': 'Замер', 'install': 'Монтаж', 'service': 'Обслуживание'}
TEAM = {'survey': 'engineer', 'install': 'crew'}
ACCOUNTS = (
    ('dispatcher', 'Диспетчер', 'dispatcher'), ('engineer', 'Инженер Алексей', 'engineer'),
    ('engineer2', 'Инженер Мария', 'engineer'), ('crew', 'Бригада №1', 'crew'),
    ('crew2', 'Бригада №2', 'crew'),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, login TEXT UNIQUE, name TEXT, role TEXT, salt TEXT, pw TEXT);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), expires INTEGER);
CREATE TABLE IF NOT EXISTS clients(id INTEGER PRIMARY KEY, name TEXT NOT NULL, contact TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sites(id INTEGER PRIMARY KEY, client_id INTEGER NOT NULL REFERENCES clients(id), address TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS leads(id INTEGER PRIMARY KEY, site_id INTEGER NOT NULL REFERENCES sites(id), title TEXT NOT NULL, stage TEXT NOT NULL, notes TEXT NOT NULL, needs_survey INTEGER CHECK(needs_survey IN (0,1)), survey_after INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS visits(id INTEGER PRIMARY KEY, site_id INTEGER NOT NULL REFERENCES sites(id), lead_id INTEGER REFERENCES leads(id), kind TEXT NOT NULL, assignee INTEGER NOT NULL REFERENCES users(id), start TEXT NOT NULL, end TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'planned', notes TEXT NOT NULL, result TEXT NOT NULL DEFAULT '', started_at TEXT, accepted_at TEXT);
CREATE INDEX IF NOT EXISTS visit_calendar ON visits(assignee, status, start, end);
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, client_id INTEGER NOT NULL REFERENCES clients(id), actor TEXT NOT NULL, created TEXT NOT NULL, event TEXT NOT NULL, details TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS stage_requests(id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id), from_stage TEXT NOT NULL, to_stage TEXT NOT NULL, actor TEXT NOT NULL, payload TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'pending');
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_stage ON stage_requests(lead_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS stage_approvals(request_id INTEGER NOT NULL REFERENCES stage_requests(id), user_id INTEGER NOT NULL REFERENCES users(id), decision TEXT NOT NULL DEFAULT 'pending', PRIMARY KEY(request_id,user_id));
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY);
"""
VISITS = """SELECT v.*, s.address, c.name AS client, c.contact, c.id AS client_id, u.name AS worker
FROM visits v JOIN sites s ON s.id=v.site_id JOIN clients c ON c.id=s.client_id JOIN users u ON u.id=v.assignee"""
LEADS = """SELECT l.*, s.address, c.name AS client, c.id AS client_id FROM leads l
JOIN sites s ON s.id=l.site_id JOIN clients c ON c.id=s.client_id"""

class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message

def invalid(message):
    raise Problem(400, message)

def textval(body, key, label, size, required=True):
    val = body.get(key, '')
    if not isinstance(val, str):
        invalid(f'Поле «{label}» должно быть текстом.')
    val = val.strip()
    if required and not val:
        invalid(f'Заполните поле «{label}».')
    if len(val) > size:
        invalid(f'Поле «{label}»: не больше {size} символов.')
    return val

def ident(body, key, optional=False):
    val = body.get(key)
    if optional and val in (None, ''):
        return None
    if isinstance(val, bool) or not re.fullmatch(r'[1-9][0-9]{0,15}', str(val)):
        invalid('Выберите запись из списка.')
    return int(val)

def stamp(body, key, label):
    value = textval(body, key, label, 16)
    try:
        if not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d', value):
            raise ValueError
        datetime.fromisoformat(value)
    except ValueError:
        invalid(f'Укажите корректные дату и время: «{label}».')
    return value

def many(db, sql, args=()):
    return [dict(row) for row in db.execute(sql, args)]

def one(db, sql, args=()):
    row = db.execute(sql, args).fetchone()
    if row is None:
        raise Problem(404, 'Запись не найдена или недоступна.')
    return dict(row)

def password(value, salt):
    return hashlib.pbkdf2_hmac('sha256', value.encode(), bytes.fromhex(salt), 160_000).hex()

def tokenhash(value):
    return hashlib.sha256(value.encode()).hexdigest()

def event(db, user, client_id, label, details):
    db.execute('INSERT INTO history(client_id, actor, created, event, details) VALUES(?,?,?,?,?)',
               (client_id, user['name'], datetime.now().isoformat(timespec='minutes'), label, details))

def insert(db, sql, args):
    return db.execute(sql, args).lastrowid

@contextmanager
def connection(path, write=False):
    with closing(sqlite3.connect(path, timeout=8)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        if write:
            db.execute('BEGIN IMMEDIATE')
        yield db


def initialize(path, seed=True):
    with connection(path) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript(SCHEMA)
    with connection(path, True) as db:
        fields = {row['name'] for row in db.execute('PRAGMA table_info(leads)')}
        if 'needs_survey' not in fields:
            db.execute('ALTER TABLE leads ADD COLUMN needs_survey INTEGER CHECK(needs_survey IN (0,1))')
        if 'survey_after' not in fields:
            db.execute('ALTER TABLE leads ADD COLUMN survey_after INTEGER NOT NULL DEFAULT 0')
        if 'started_at' not in {row['name'] for row in db.execute('PRAGMA table_info(visits)')}:
            db.execute('ALTER TABLE visits ADD COLUMN started_at TEXT')
        if 'accepted_at' not in {row['name'] for row in db.execute('PRAGMA table_info(visits)')}:
            db.execute('ALTER TABLE visits ADD COLUMN accepted_at TEXT')
            db.execute("UPDATE visits SET accepted_at=started_at WHERE kind='survey' AND started_at IS NOT NULL")
        # Preserve historical decisions; retire pending requests from the old workflow.
        db.execute("UPDATE stage_requests SET status='cancelled' WHERE status='pending'")
        # Older builds could close a lead without releasing its appointments.
        orphaned = many(db,VISITS+" JOIN leads l ON l.id=v.lead_id WHERE l.stage='Отменена' AND v.status='planned'")
        cancel_visits(db,{'name':'Система'},orphaned)
        for login, name, role in ACCOUNTS:
            if not db.execute('SELECT 1 FROM users WHERE login=?', (login,)).fetchone():
                salt = secrets.token_hex(16)
                db.execute('INSERT INTO users(login,name,role,salt,pw) VALUES(?,?,?,?,?)',
                           (login, name, role, salt, password(PASSWORD, salt)))
        if not seed or db.execute("SELECT 1 FROM meta WHERE key='seed'").fetchone():
            return
        db.execute("INSERT INTO meta VALUES('seed')")
        today = date.today()
        samples = [
            ('Ирина, демо', '+7 000 000-00-01', 'Демо-посёлок, участок 12', 'Замер для нового септика', 'Замер', 'survey', 2, 9, 0),
            ('Сергей, демо', '+7 000 000-00-02', 'Демо-посёлок, участок 24', 'Монтаж на участке', 'Монтаж', 'install', 4, 12, 0),
            ('Анна, демо', '+7 000 000-00-03', 'Демо-посёлок, участок 36', 'Установка для дачи', 'Новая', None, 2, 10, 0),
            ('Павел, демо', '+7 000 000-00-04', 'Демо-посёлок, участок 48', 'Обслуживание после монтажа', 'Завершена', 'service', 3, 10, 1),
        ]
        for name, contact, address, title, stage, kind, assignee, hour, offset in samples:
            c = insert(db, 'INSERT INTO clients(name,contact) VALUES(?,?)', (name, contact))
            s = insert(db, 'INSERT INTO sites(client_id,address) VALUES(?,?)', (c, address))
            l = insert(db, 'INSERT INTO leads(site_id,title,stage,notes) VALUES(?,?,?,?)', (s, title, stage, ''))
            db.execute('UPDATE leads SET needs_survey=? WHERE id=?',(int(kind in ('survey',None)),l))
            event(db, {'name':'Демонстрационные данные'}, c, 'Создана заявка', f'{address} · {title} · {stage}')
            if kind:
                d = today + timedelta(days=offset)
                start, end = f'{d}T{hour:02}:00', f'{d}T{hour+2:02}:00'
                db.execute('INSERT INTO visits(site_id,lead_id,kind,assignee,start,end,notes) VALUES(?,?,?,?,?,?,?)',
                           (s, None if kind=='service' else l, kind, assignee, start, end, ''))
                event(db, {'name':'Демонстрационные данные'}, c, 'Назначен выезд', f'{address} · {KINDS[kind]} · {start.replace("T"," ")}')

def dispatcher(user):
    if user['role'] != 'dispatcher':
        raise Problem(403, 'Это действие доступно только диспетчеру.')

def survey_value(body):
    value = body.get('needs_survey')
    if value not in ('yes','no'):
        invalid('Укажите, нужен ли замер.')
    return int(value == 'yes')

def survey_label(value):
    return {0:'Замер не нужен',1:'Нужен замер',None:'Не уточнено'}.get(value,'Не уточнено')

def survey_done_id(db, lead):
    return db.execute(
        "SELECT MAX(id) FROM visits WHERE lead_id=? AND kind='survey' AND status='done' AND id>?",
        (lead['id'],lead['survey_after'])
    ).fetchone()[0]

def survey_pending(db, lead):
    return db.execute(
        "SELECT 1 FROM visits WHERE lead_id=? AND kind='survey' AND status='planned' LIMIT 1",
        (lead['id'],)
    ).fetchone() is not None

def survey_can_enter(lead):
    return lead['needs_survey']==1 and (
        lead['stage'] in ('Новая','Замер') or (lead['stage']=='Монтаж' and bool(lead['survey_after'])))

def getvisit(db, user, key):
    if user['role'] == 'dispatcher':
        return one(db, VISITS+' WHERE v.id=?', (key,))
    return one(db, VISITS+' WHERE v.id=? AND v.assignee=?', (key, user['id']))

def active_team(db, lead_id):
    return {row['assignee'] for row in many(db,
        "SELECT DISTINCT assignee FROM visits WHERE lead_id=? AND kind IN ('survey','install') AND status='planned'",
        (lead_id,))}

def cancel_visits(db, user, visits):
    for visit in visits:
        db.execute("UPDATE visits SET status='cancelled' WHERE id=?",(visit['id'],))
        event(db,user,visit['client_id'],'Выезд отменён',f"{KINDS[visit['kind']]} · {visit['start']} · {visit['worker']} · заявка отменена")

def cancel_lead(db, user, lead, reason):
    if lead['stage'] in ('Завершена','Отменена'):
        raise Problem(409,'Заявка уже закрыта.')
    apply_stage(db,user,lead,'Отменена',{})
    cancel_visits(db,user,many(db,VISITS+" WHERE v.lead_id=? AND v.status='planned'",(lead['id'],)))
    event(db,user,lead['client_id'],'Заявка отменена',f"{lead['title']} · {reason}")
    return {'id':lead['id'], 'pending':False}

def installs_pending(db, lead_id, exclude=0):
    return db.execute("SELECT 1 FROM visits WHERE lead_id=? AND kind='install' AND status='planned' AND id!=?",(lead_id,exclude)).fetchone() is not None

def require_install_ready(db, lead):
    if lead['needs_survey'] is None:
        raise Problem(409,'Диспетчеру нужно уточнить, требуется ли замер.')
    if lead['needs_survey']==1 and (not survey_done_id(db,lead) or survey_pending(db,lead)):
        raise Problem(409,'Сначала завершите назначенные замеры и сохраните результат.')

def validate_stage(db, lead, stage):
    if stage not in STAGES:
        invalid('Выберите этап заявки.')
    if stage == lead['stage']:
        return
    if lead['stage'] in ('Завершена','Отменена'):
        raise Problem(409,'Закрытую заявку нельзя вернуть в работу.')
    if stage == 'Замер':
        if lead['needs_survey'] != 1:
            raise Problem(409, 'По заявке замер не нужен или не уточнён. Измените это в карточке заявки.')
        if survey_done_id(db,lead):
            raise Problem(409, 'Замер уже завершён. Для возврата запросите повторный замер.')
    if stage in ('Монтаж','Завершена') and lead['needs_survey'] is None:
        raise Problem(409,'Сначала уточните в заявке, нужен ли замер.')
    if stage in ('Монтаж','Завершена') and lead['needs_survey']==1 and not survey_done_id(db,lead):
        raise Problem(409, f'Для этой заявки нужен замер. Отметьте результат замера перед переходом в «{stage}».')
    if stage == 'Завершена' and not db.execute("SELECT 1 FROM visits WHERE lead_id=? AND kind='install' AND status='done'", (lead['id'],)).fetchone():
        raise Problem(409, 'Сначала необходимо завершить монтаж и сохранить его результат.')

def apply_stage(db, user, lead, stage, payload):
    if payload:
        db.execute('UPDATE leads SET title=?,notes=?,needs_survey=?,survey_after=?,stage=? WHERE id=?', (payload['title'],payload['notes'],payload['needed'],payload['after'],stage,lead['id']))
    else:
        db.execute('UPDATE leads SET stage=? WHERE id=?',(stage,lead['id']))
    event(db,user,lead['client_id'],'Изменён этап заявки',f"{lead['address']} · {lead['title']}: {lead['stage']} → {stage}" + (f" · Причина: {payload['reason']}" if payload.get('reason') else ''))

def endpoints(db, user, method, path, body):
    if method == 'GET' and path == '/api/state':
        lead, clients, sites, workers = [], [], [], []
        if user['role'] == 'dispatcher':
            lead = many(db, LEADS+' ORDER BY l.id DESC')
            clients = many(db, 'SELECT * FROM clients ORDER BY id DESC')
            sites = many(db, 'SELECT * FROM sites ORDER BY id')
            workers = many(db, "SELECT id,name,role FROM users WHERE role!='dispatcher' ORDER BY id")
            visits = many(db, VISITS+' ORDER BY v.start')
        else:
            visits = many(db, VISITS+' WHERE v.assignee=? ORDER BY v.start', (user['id'],))
        return dict(user={k:user[k] for k in ('id','name','role')}, stages=STAGES, kinds=KINDS,
                    clients=clients, sites=sites, leads=lead, workers=workers, visits=visits)
    m = re.fullmatch(r'/api/(clients|leads|visits)/(\d+)(?:/(stage|edit|accept|start|finish|close|cancel|cancel-lead))?', path)
    if method == 'GET' and m and not m[3]:
        key = int(m[2])
        if m[1] == 'visits':
            visit = getvisit(db,user,key)
            if visit['lead_id'] and visit['kind'] in TEAM:
                lead = one(db,'SELECT * FROM leads WHERE id=?',(visit['lead_id'],))
                visit['lead_stage'] = lead['stage']
                visit['last_install'] = visit['kind']=='install' and not installs_pending(db,lead['id'],visit['id'])
                visit['can_close'] = (visit['kind']=='install' and visit['status']=='done' and bool(visit['result'])
                    and lead['stage']=='Монтаж' and not installs_pending(db,lead['id'])
                    and (lead['needs_survey']==0 or bool(survey_done_id(db,lead))))
            return visit
        dispatcher(user)
        if m[1] == 'clients':
            return dict(client=one(db,'SELECT * FROM clients WHERE id=?',(key,)),
                        sites=many(db,'SELECT * FROM sites WHERE client_id=? ORDER BY id',(key,)),
                        leads=many(db,LEADS+' WHERE c.id=? ORDER BY l.id DESC',(key,)),
                        visits=many(db,VISITS+' WHERE c.id=? ORDER BY v.start DESC',(key,)),
                        history=many(db,'SELECT * FROM history WHERE client_id=? ORDER BY id DESC',(key,)))
        lead = one(db,LEADS+' WHERE l.id=?',(key,))
        lead['survey_done'] = bool(survey_done_id(db,lead))
        lead['has_assignee'] = bool(active_team(db,lead['id']))
        return lead
    if method != 'POST':
        raise Problem(404,'Страница не найдена.')
    if path == '/api/clients':
        dispatcher(user)
        name = textval(body,'name','Имя',100)
        contact = textval(body,'contact','Контакт',130)
        address = textval(body,'address','Адрес объекта',200)
        c = insert(db,'INSERT INTO clients(name,contact) VALUES(?,?)',(name,contact))
        insert(db,'INSERT INTO sites(client_id,address) VALUES(?,?)',(c,address))
        event(db,user,c,'Создана карточка клиента',address)
        return {'id':c}
    if path == '/api/sites':
        dispatcher(user)
        c = ident(body,'client_id')
        one(db,'SELECT id FROM clients WHERE id=?',(c,))
        address = textval(body,'address','Адрес объекта',200)
        s = insert(db,'INSERT INTO sites(client_id,address) VALUES(?,?)',(c,address))
        event(db,user,c,'Добавлен объект',address)
        return {'id':s}
    if path == '/api/leads':
        dispatcher(user)
        s = one(db,'SELECT * FROM sites WHERE id=?',(ident(body,'site_id'),))
        title = textval(body,'title','Название заявки',120)
        notes = textval(body,'notes','Примечание',2000,False)
        needed = survey_value(body)
        l = insert(db,'INSERT INTO leads(site_id,title,stage,notes,needs_survey) VALUES(?,?,?,?,?)',
                   (s['id'],title,STAGES[0],notes,needed))
        event(db,user,s['client_id'],'Создана заявка',f"{s['address']} · {title} · {survey_label(needed)}")
        return {'id':l}
    if m and m[1]=='leads' and m[3]=='edit':
        dispatcher(user)
        l = one(db, LEADS+' WHERE l.id=?',(int(m[2]),))
        title = textval(body,'title','Название заявки',120)
        notes = textval(body,'notes','Примечание',2000,False)
        needed = survey_value(body)
        repeat = body.get('repeat_survey') == 'yes'
        changed = needed != l['needs_survey']
        reason = textval(body,'reason','Причина изменения',300,repeat or changed)
        after = l['survey_after']
        if repeat:
            if l['stage'] in ('Завершена','Отменена'):
                raise Problem(409,'Нельзя запросить повторный замер для закрытой заявки.')
            if needed != 1:
                invalid('Для повторного замера выберите «Да, нужен».')
            latest = survey_done_id(db,l)
            if latest is None:
                raise Problem(409,'Завершённого замера в текущем цикле нет. Назначьте обычный замер.')
            if db.execute("SELECT 1 FROM visits WHERE lead_id=? AND kind='install' AND status='planned' AND started_at IS NOT NULL",(l['id'],)).fetchone():
                raise Problem(409,'Монтаж уже начат. Нельзя назначить повторный замер во время работ.')
            after = latest
        elif changed and needed == 0:
            if survey_pending(db,l):
                raise Problem(409,'Сначала отмените запланированный замер в календаре.')
            if survey_done_id(db,l) and l['stage']=='Замер':
                raise Problem(409,'Замер выполнен. Результат сохранён; можно назначить монтаж.')
        if not (repeat or changed or title!=l['title'] or notes!=l['notes']):
            return {'id':l['id']}
        db.execute('UPDATE leads SET title=?,notes=?,needs_survey=?,survey_after=? WHERE id=?',
                   (title,notes,needed,after,l['id']))
        details = [l['address'],title]
        if title!=l['title']:
            details.append(f"Название: {l['title']} → {title}")
        if notes!=l['notes']:
            details.append('Обновлено примечание')
        if changed:
            details.append(f"{survey_label(l['needs_survey'])} → {survey_label(needed)}")
        if reason:
            details.append(f"Причина: {reason}")
        event(db,user,l['client_id'],'Запрошен повторный замер' if repeat else 'Заявка обновлена',' · '.join(details))
        return {'id':l['id']}
    if m and m[1]=='leads' and m[3]=='stage':
        dispatcher(user)
        lead = one(db, LEADS+' WHERE l.id=?',(int(m[2]),))
        stage = body.get('stage')
        if stage == 'Отменена':
            if active_team(db,lead['id']):
                raise Problem(403,'Заявку может отменить назначенный исполнитель из карточки своего выезда.')
            return cancel_lead(db,user,lead,textval(body,'reason','Причина отмены',300))
        if stage == lead['stage']:
            return {'id':lead['id'], 'pending':False}
        if stage == 'Замер':
            if not survey_can_enter(lead):
                raise Problem(409,'На текущем этапе эту заявку нельзя перевести в «Замер».')
            validate_stage(db,lead,stage)
            accepted=db.execute("SELECT 1 FROM visits WHERE lead_id=? AND kind='survey' AND status='planned' AND accepted_at IS NOT NULL AND id>? LIMIT 1",
                                (lead['id'],lead['survey_after'])).fetchone()
            if not accepted:
                raise Problem(409,'Назначенный инженер ещё не подтвердил замер.')
            apply_stage(db,user,lead,stage,{})
            return {'id':lead['id'], 'pending':False}
        if stage == 'Монтаж':
            validate_stage(db,lead,stage)
            require_install_ready(db,lead)
            accepted=db.execute("SELECT 1 FROM visits WHERE lead_id=? AND kind='install' AND status='planned' AND (accepted_at IS NOT NULL OR started_at IS NOT NULL) LIMIT 1",
                                (lead['id'],)).fetchone()
            if not accepted:
                raise Problem(409,'Назначенный бригадир ещё не подтвердил монтаж.')
            apply_stage(db,user,lead,stage,{})
            return {'id':lead['id'], 'pending':False}
        raise Problem(403,'Этот этап нельзя изменить вручную.')
    if m and m[1]=='visits' and m[3] in ('accept','start','finish','close','cancel','cancel-lead'):
        visit = getvisit(db,user,int(m[2]))
        action = m[3]
        team_visit = visit['kind'] in TEAM and bool(visit['lead_id'])
        lead = one(db,LEADS+' WHERE l.id=?',(visit['lead_id'],)) if team_visit else None
        stage = KINDS[visit['kind']]
        label = f"{visit['address']} · {stage} · {visit['start'].replace('T',' ')}"
        if team_visit and action != 'cancel':
            if user['id'] != visit['assignee'] or user['role'] != TEAM[visit['kind']]:
                raise Problem(403,'Действие доступно только назначенному исполнителю.')
            if action == 'cancel-lead':
                if visit['status']!='planned':
                    raise Problem(409,'Для отмены откройте действующий назначенный выезд.')
                return cancel_lead(db,user,lead,textval(body,'reason','Причина отмены',300))
            if lead['stage'] in ('Завершена','Отменена'):
                raise Problem(409,'Заявка уже закрыта.')
            if action == 'close':
                if visit['kind']!='install' or visit['status']!='done' or not visit['result'] or lead['stage']!='Монтаж' or installs_pending(db,lead['id']):
                    raise Problem(409,'Сначала завершите все монтажные выезды и сохраните результат.')
                validate_stage(db,lead,'Завершена')
                apply_stage(db,user,lead,'Завершена',{})
                return {'id':visit['id'], 'lead_closed':True}
            if visit['status']!='planned':
                raise Problem(409,'Выезд уже завершён или отменён.')
            accepted = visit['accepted_at'] or visit['started_at']
            if action == 'accept':
                if visit['kind']=='survey' and (not survey_can_enter(lead) or visit['id']<=lead['survey_after'] or (lead['stage']!='Замер' and survey_done_id(db,lead))):
                    raise Problem(409,'Этот замер нельзя подтвердить на текущем этапе заявки.')
                if not accepted:
                    db.execute('UPDATE visits SET accepted_at=? WHERE id=?',(datetime.now().isoformat(timespec='minutes'),visit['id']))
                    event(db,user,visit['client_id'],'Инженер подтвердил замер' if visit['kind']=='survey' else 'Бригадир подтвердил монтаж',label)
                return {'id':visit['id']}
            if action == 'start':
                raise Problem(409,f'Нажмите «Подтвердить {stage.lower()}» в карточке выезда.')
            if visit['kind']=='survey':
                if not visit['accepted_at'] or lead['stage']!='Замер' or visit['id']<=lead['survey_after']:
                    raise Problem(409,'Сначала подтвердите замер и дождитесь перевода заявки в «Замер».')
            else:
                if not accepted or lead['stage']!='Монтаж':
                    raise Problem(409,'Сначала подтвердите монтаж и дождитесь перевода заявки в «Монтаж».')
                require_install_ready(db,lead)
        elif action in ('accept','start','close','cancel-lead'):
            raise Problem(409,'Для этого действия нужен назначенный замер или монтаж по заявке.')

        if visit['status'] != 'planned':
            raise Problem(409,'Выезд уже завершён или отменён.')
        if action == 'finish':
            result = textval(body,'result','Результат выезда',2000)
            db.execute("UPDATE visits SET status='done',result=? WHERE id=?",(result,visit['id']))
            event(db,user,visit['client_id'],'Выезд завершён',f'{label} · {result}')
            closed = team_visit and visit['kind']=='install' and not installs_pending(db,lead['id'])
            if closed:
                validate_stage(db,lead,'Завершена')
                apply_stage(db,user,lead,'Завершена',{})
            return {'id':visit['id'], 'lead_closed':closed}
        dispatcher(user)
        if visit['started_at']:
            raise Problem(409,'Начатый выезд может отменить только исполнитель из карточки выезда.')
        reason = textval(body,'reason','Причина отмены',300,False)
        db.execute("UPDATE visits SET status='cancelled' WHERE id=?",(visit['id'],))
        event(db,user,visit['client_id'],'Выезд отменён',label+(f' · {reason}' if reason else ''))
        return {'id':visit['id']}
    if path == '/api/visits' or (m and m[1]=='visits' and not m[3]):
        dispatcher(user)
        old = getvisit(db,user,int(m[2])) if m else None
        if old and (old['status'] != 'planned' or old['started_at']):
            raise Problem(409,'Перенос возможен только для запланированного выезда.')
        s = one(db,'SELECT * FROM sites WHERE id=?',(old['site_id'] if old else ident(body,'site_id'),))
        lead = old['lead_id'] if old else ident(body,'lead_id',True)
        kind = old['kind'] if old else textval(body,'kind','Тип выезда',12)
        if kind not in KINDS:
            invalid('Выберите тип выезда.')
        if kind in TEAM and not lead:
            invalid('Для замера или монтажа выберите заявку.')
        if lead:
            l = one(db,'SELECT * FROM leads WHERE id=? AND site_id=?',(lead,s['id']))
            if l['stage']=='Отменена':
                raise Problem(409,'По отменённой заявке нельзя назначить или перенести выезд.')
            if not old and kind=='survey':
                if l['needs_survey'] != 1:
                    raise Problem(409,'Перед назначением замера укажите в заявке «Да, нужен».')
                if survey_done_id(db,l):
                    raise Problem(409,'Замер уже завершён. Сначала запросите повторный замер в карточке заявки.')
            if not old and kind!='service' and l['stage'] in ('Завершена','Отменена'):
                invalid('Для нового замера или монтажа нужна открытая заявка.')
        worker = one(db,'SELECT id,role,name FROM users WHERE id=? AND role!=?',(ident(body,'assignee'),'dispatcher'))
        if kind in TEAM and worker['role'] != TEAM[kind]:
            invalid('Для замера выберите инженера, для монтажа выберите бригаду.')
        start, end = stamp(body,'start','Начало'), stamp(body,'end','Окончание')
        if end <= start:
            invalid('Окончание должно быть позже начала.')
        notes = textval(body,'notes','Примечание',2000,False)
        # Started visits keep the planned status until their result is saved.
        clash = db.execute("SELECT start,end FROM visits WHERE assignee=? AND status='planned' AND start<? AND end>? AND id!=? ORDER BY start LIMIT 1",
                           (worker['id'],end,start,old['id'] if old else 0)).fetchone()
        if clash:
            raise Problem(409,f"У исполнителя уже есть выезд: {clash['start'].replace('T',' ')} — {clash['end'].replace('T',' ')}.")
        if old:
            key = old['id']
            if (worker['id'],start,end,notes)==(old['assignee'],old['start'],old['end'],old['notes']):
                return {'id':key}
            keep_acceptance=(worker['id'],start,end)==(old['assignee'],old['start'],old['end'])
            db.execute('UPDATE visits SET assignee=?,start=?,end=?,notes=?,accepted_at=? WHERE id=?',
                       (worker['id'],start,end,notes,old['accepted_at'] if keep_acceptance else None,key))
            previous = f"{old['worker']}: {old['start'].replace('T',' ')} – {old['end'].replace('T',' ')} → "
        else:
            key = insert(db,'INSERT INTO visits(site_id,lead_id,kind,assignee,start,end,notes) VALUES(?,?,?,?,?,?,?)',
                         (s['id'],lead,kind,worker['id'],start,end,notes))
            previous = ''
        event(db,user,s['client_id'],'Выезд изменён' if old else 'Назначен выезд',
              f"{s['address']} · {KINDS[kind]} · {previous}{worker['name']}: {start.replace('T',' ')} – {end.replace('T',' ')}")
        return {'id':key}
    raise Problem(404,'Страница не найдена.')

def make_server(path, port=8000, *, host='127.0.0.1', demo_key=None, public_origin=None):
    if host not in ('127.0.0.1','localhost','::1') and (not demo_key or not public_origin):
        raise ValueError('Hosted demo requires private access and an HTTPS origin.')
    if demo_key is not None and (not public_origin or not demo_key.isascii()
                                 or not 32 <= len(demo_key) <= 256
                                 or any(not 33 <= ord(c) <= 126 for c in demo_key)):
        raise ValueError('Hosted demo requires a strong access key and an HTTPS origin.')
    hosted = demo_key is not None
    access_digest = hashlib.sha256(demo_key.encode()).digest() if hosted else None
    cookie_name = '__Host-mp_demo_session' if hosted else 'crm_session'
    secure = '; Secure' if public_origin else ''

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def send(self, code, payload, kind='application/json; charset=utf-8', cookie=None):
            data = json.dumps(payload,ensure_ascii=False).encode() if kind.startswith('application/json') else payload
            self.send_response(code)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            if hosted:
                self.send_header('X-Robots-Tag','noindex, nofollow')
            self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
            if cookie:
                self.send_header('Set-Cookie',cookie+secure)
            self.end_headers()
            self.wfile.write(data)

        def start_session(self, db, account_id, now, old_token=None):
            if old_token:
                db.execute('DELETE FROM sessions WHERE token=?',(tokenhash(old_token),))
            token = secrets.token_urlsafe(32)
            db.execute('DELETE FROM sessions WHERE expires<=?',(now,))
            db.execute('INSERT INTO sessions VALUES(?,?,?)',(tokenhash(token),account_id,now+28800))
            db.commit()
            return self.send(200,{'ok':True},cookie=f'{cookie_name}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=28800')

        def handle_request(self, method):
            url = urlsplit(self.path).path
            try:
                if hosted and method=='GET' and url=='/healthz':
                    return self.send(200,{'ok':True})
                resources = {'/':'index.html','/app.js':'app.js','/style.css':'style.css'}
                if method=='GET' and url in resources:
                    types = {'/':'text/html','/app.js':'application/javascript','/style.css':'text/css'}
                    data = (ROOT/'static'/resources[url]).read_bytes()
                    if hosted and url=='/':
                        data = data.replace(b'<html lang="ru">',b'<html lang="ru" data-hosted-demo="true">',1)
                    return self.send(200,data,types[url]+'; charset=utf-8')
                if not url.startswith('/api/'):
                    raise Problem(404,'Страница не найдена.')
                body = {}
                if method=='POST':
                    origin = self.headers.get('Origin')
                    if (public_origin and origin != public_origin) or (
                            not public_origin and origin and urlsplit(origin).netloc != self.headers.get('Host')):
                        raise Problem(403,'Этот запрос недоступен.')
                    if self.headers.get_content_type() != 'application/json':
                        raise Problem(415,'Ожидается JSON.')
                    length = int(self.headers.get('Content-Length','0'))
                    if not 0 < length <= 32000:
                        invalid('Некорректный объём запроса.')
                    body = json.loads(self.rfile.read(length))
                    if not isinstance(body,dict):
                        invalid('Некорректный запрос.')
                with connection(path, method=='POST') as db:
                    now = int(time.time())
                    cookies = SimpleCookie(self.headers.get('Cookie',''))
                    token = cookies.get(cookie_name)
                    if url=='/api/login' and method=='POST':
                        login = textval(body,'login','Логин',40)
                        pw = textval(body,'password','Пароль',256 if hosted else 100)
                        if hosted and not hmac.compare_digest(hashlib.sha256(pw.encode()).digest(),access_digest):
                            raise Problem(401,'Неверный пароль демо.')
                        account = db.execute('SELECT * FROM users WHERE login=?',(login,)).fetchone()
                        if not account or (not hosted and not hmac.compare_digest(account['pw'],password(pw,account['salt']))):
                            raise Problem(401,'Неверный логин или пароль.')
                        return self.start_session(db,account['id'],now,token.value if token else None)
                    if not token:
                        raise Problem(401,'Войдите в систему.')
                    user = db.execute('SELECT u.id,u.name,u.role FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?',
                                      (tokenhash(token.value),now)).fetchone()
                    if not user:
                        raise Problem(401,'Сессия истекла. Войдите снова.')
                    if hosted and url=='/api/demo-role' and method=='POST':
                        target = textval(body,'login','Логин',40)
                        if target not in {account[0] for account in ACCOUNTS}:
                            invalid('Выберите демо-роль.')
                        account = db.execute('SELECT id FROM users WHERE login=?',(target,)).fetchone()
                        if not account:
                            raise Problem(404,'Демо-роль недоступна.')
                        return self.start_session(db,account['id'],now,token.value)
                    if url=='/api/logout' and method=='POST':
                        db.execute('DELETE FROM sessions WHERE token=?',(tokenhash(token.value),))
                        db.commit()
                        return self.send(200,{'ok':True},cookie=f'{cookie_name}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0')
                    result = endpoints(db,dict(user),method,url,body)
                    if method=='POST':
                        db.commit()
                self.send(200,result)
            except Problem as err:
                self.send(err.status,{'error':err.message})
            except (ValueError, UnicodeError):
                self.send(400,{'error':'Некорректный запрос.'})
            except sqlite3.Error:
                self.send(500,{'error':'Не удалось сохранить данные. Повторите попытку.'})

        def do_GET(self): self.handle_request('GET')
        def do_POST(self): self.handle_request('POST')
    return ThreadingHTTPServer((host, port), Handler)

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Локальная демо-CRM «Монтаж.План».')
    parser.add_argument('--port',type=int,default=8000)
    parser.add_argument('--db',type=Path,default=ROOT/'data'/'crm.sqlite3')
    args = parser.parse_args()
    args.db.parent.mkdir(exist_ok=True,parents=True)
    initialize(args.db)
    with make_server(args.db,args.port) as server:
        print(f'Монтаж.План: http://127.0.0.1:{args.port}',flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
