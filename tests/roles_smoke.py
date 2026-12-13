"""Role handoff through real browser UI and a fresh SQLite database."""
import os
import sys
import tempfile
import threading
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from playwright.sync_api import sync_playwright, expect
from app import initialize, make_server

def click(p,label):
    p.get_by_role('button',name=label,exact=True).click()

def switch(p,role):
    click(p,'Сменить демо-роль')
    click(p,role)
    expect(p.get_by_role('dialog')).not_to_be_visible()
    expect(p.locator('.account').get_by_text(role,exact=True)).to_be_visible()

def schedule(p,worker,start,end):
    dlg=p.get_by_role('dialog')
    dlg.get_by_label('Исполнитель').select_option(label=worker)
    today=date.today().isoformat()
    dlg.get_by_label('Начало',exact=True).fill(today+'T'+start)
    dlg.get_by_label('Окончание',exact=True).fill(today+'T'+end)
    click(p,'Назначить')
    expect(dlg.get_by_role('link',name='Прямая ссылка на выезд')).to_be_visible()

def result(p,text,field_name):
    d=p.get_by_role('dialog')
    field=d.get_by_label(field_name,exact=True)
    expect(field).to_be_visible()
    action='Сохранить результат и завершить заявку' if field_name=='Результат монтажа' else 'Сохранить результат и завершить выезд'
    save=d.get_by_role('button',name=action,exact=True)
    save.click()
    expect(field).to_be_visible()
    field.fill(text)
    save.click()
    expect(d.get_by_text(text,exact=True)).to_be_visible()
    expect(d.get_by_role('heading',name='Результат сохранён',exact=True)).to_be_visible()
    expect(field).to_have_count(0)
    expect(save).to_have_count(0)

with tempfile.TemporaryDirectory() as tmp:
    path=Path(tmp)/'roles.sqlite'
    initialize(path,seed=False)
    h=make_server(path,0)
    th=threading.Thread(target=h.serve_forever,daemon=True)
    th.start()
    base=f'http://127.0.0.1:{h.server_port}'
    try:
        with sync_playwright() as pw:
            b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_BIN'))
            p=b.new_page(viewport={'width':1366,'height':920})
            errors=[]
            p.on('pageerror',lambda e: errors.append(str(e)))
            p.goto(base)
            click(p,'Диспетчер')
            click(p,'Клиенты')
            click(p,'+ Новый клиент')
            d=p.get_by_role('dialog')
            d.get_by_label('Имя или название').fill('Демо-клиент')
            d.get_by_label('Телефон, почта или другой контакт').fill('Без персональных данных')
            d.get_by_label('Адрес первого объекта').fill('Учебный участок')
            click(p,'Создать')
            click(p,'+ Заявка')
            d.get_by_label('Название заявки').fill('Монтаж на участке')
            d.get_by_label('Нужен замер?').select_option('yes')
            click(p,'Создать')
            click(p,'Назначить замер')
            schedule(p,'Инженер Алексей','09:00','10:00')
            click(p,'Закрыть')
            click(p,'Заявки')
            click(p,'Открыть заявку')
            expect(d.get_by_text('Этап заявки:',exact=False)).to_contain_text('Новая')
            expect(d.get_by_role('button',name='Отменить заявку',exact=True)).to_have_count(0)
            click(p,'Закрыть')
            switch(p,'Инженер Мария')
            expect(p.get_by_text('Пока нет назначенных выездов',exact=False)).to_be_visible()
            switch(p,'Инженер Алексей')
            expect(p.get_by_role('heading',name='Мои выезды',exact=True)).to_be_visible()
            click(p,'Открыть выезд')
            expect(d.get_by_label('Результат замера',exact=True)).to_have_count(0)
            click(p,'Подтвердить замер')
            expect(d.get_by_role('heading',name='Замер принят',exact=True)).to_be_visible()
            click(p,'Закрыть')
            switch(p,'Диспетчер')
            expect(p.locator('[data-stage="Новая"] [data-lead-id="1"]').get_by_text('Замер принят',exact=True)).to_be_visible()
            click(p,'Открыть заявку')
            d.get_by_role('button',name='Перевести в «Замер»',exact=True).click()
            expect(d.get_by_text('Этап заявки:',exact=False)).to_contain_text('Замер')
            click(p,'Закрыть')
            switch(p,'Инженер Алексей')
            click(p,'Открыть выезд')
            result(p,'Замер выполнен: размеры участка подтверждены','Результат замера')
            click(p,'Закрыть')
            expect(p.get_by_text('Пока нет назначенных выездов',exact=False)).to_be_visible()
            switch(p,'Диспетчер')
            click(p,'Открыть заявку')
            expect(d.locator('.next-step').get_by_text('Замер выполнен: размеры участка подтверждены',exact=False)).to_be_visible()
            expect(d.get_by_text('Этап заявки:',exact=False)).to_contain_text('Замер')
            click(p,'Назначить монтаж')
            schedule(p,'Бригада №1','12:00','13:00')
            click(p,'Закрыть')
            switch(p,'Бригада №2')
            expect(p.get_by_text('Пока нет назначенных выездов',exact=False)).to_be_visible()
            switch(p,'Бригада №1')
            click(p,'Открыть выезд')
            click(p,'Подтвердить монтаж')
            expect(d.get_by_role('heading',name='Монтаж принят',exact=True)).to_be_visible()
            expect(d.get_by_label('Результат монтажа',exact=True)).to_have_count(0)
            click(p,'Закрыть')
            switch(p,'Диспетчер')
            expect(p.locator('[data-stage="Замер"] [data-lead-id="1"]').get_by_text('Монтаж принят',exact=True)).to_be_visible()
            click(p,'Открыть заявку')
            d.get_by_role('button',name='Перевести в «Монтаж»',exact=True).click()
            expect(d.get_by_text('Этап заявки:',exact=False)).to_contain_text('Монтаж')
            click(p,'Закрыть')
            switch(p,'Бригада №1')
            click(p,'Открыть выезд')
            result(p,'Септик установлен, запуск выполнен','Результат монтажа')
            click(p,'Закрыть')
            switch(p,'Диспетчер')
            click(p,'Открыть заявку')
            expect(d.get_by_text('Этап заявки:',exact=False)).to_contain_text('Завершена')
            click(p,'История клиента')
            expect(d.locator('.timeline').get_by_text('Септик установлен, запуск выполнен',exact=False)).to_be_visible()
            expect(d.locator('.timeline').get_by_text('Замер выполнен: размеры участка подтверждены',exact=False)).to_be_visible()
            assert not errors, errors
            b.close()
        print('PASS: role switch, dispatcher, assigned engineer, assigned crew, isolated work lists and audit history.')
    finally:
        h.shutdown()
        h.server_close()
        th.join()
