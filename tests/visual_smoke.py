"""Visual regression checks: Lucide assets, badges and card heights at desktop and mobile widths."""
import os
import sys
import tempfile
import threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from playwright.sync_api import sync_playwright, expect
from app import connection, initialize, make_server

def verify_icons(page):
    assert page.locator('button:visible').evaluate_all(
        'buttons => buttons.every(b => b.querySelector(".ui-icon use"))'
    )
    assert not page.locator('.ui-icon use').evaluate_all(
        'uses => uses.map(x=>x.getAttribute("href")).filter(id=>!document.getElementById(id.slice(1)))'
    )

def verify_grid(page):
    assert page.locator('.board .card').count() >= 5
    for target in ('.board .card:visible','.metric'):
        assert len(set(page.locator(target).evaluate_all('els => els.map(e=>e.getBoundingClientRect().height)')))==1
    assert page.locator('.board .pill:visible').evaluate_all("""els => els.every(e => {
      const r=e.getBoundingClientRect(), c=e.lastElementChild.getBoundingClientRect();
      return Math.abs((r.top+r.bottom-c.top-c.bottom)/2)<1 && getComputedStyle(e).textAlign==='center';
    })""")
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    assert page.locator('.board .card-actions:visible').evaluate_all("""els=>els.every(e=>
      Array.from(e.children).every(b=>b.getBoundingClientRect().bottom<=e.closest('.card').getBoundingClientRect().bottom-5))""")
    verify_icons(page)

with tempfile.TemporaryDirectory() as temp:
    path=Path(temp)/'visual.sqlite'
    initialize(path)
    with connection(path,True) as db:
        db.execute("UPDATE visits SET accepted_at='2026-12-13T08:00' WHERE kind IN ('survey','install')")
        db.execute("UPDATE leads SET stage='Новая' WHERE id IN (1,2)")
        db.execute("UPDATE leads SET title=?,stage='Отменена' WHERE id=4",
                   ('Обслуживание оборудования после монтажа на участке с уточнением подробностей',))
        db.execute("INSERT INTO leads(site_id,title,stage,notes,needs_survey) VALUES(3,'Монтаж','Завершена','',0)")
        db.execute("UPDATE leads SET stage='Замер' WHERE id=2")
        db.execute("INSERT INTO leads(site_id,title,stage,notes,needs_survey) VALUES(3,'Монтаж на участке','Монтаж','',0)")
    server=make_server(path,0)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    base=f'http://127.0.0.1:{server.server_port}'
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_BIN'))
            for width,height,key in ((1440,1020,'desktop'),(1024,800,'compact'),(768,1024,'tablet'),(390,844,'mobile'),(320,640,'small')):
                page=browser.new_page(viewport={'width':width,'height':height})
                errors=[]
                page.on('pageerror',lambda e: errors.append(str(e)))
                page.goto(base)
                expect(page.get_by_role('button',name='Диспетчер',exact=True)).to_be_visible()
                verify_icons(page)
                page.get_by_role('button',name='Диспетчер',exact=True).click()
                expect(page.locator('.board')).to_be_visible()
                verify_grid(page)
                if width<=1000:
                    expect(page.get_by_role('group',name='Этапы заявок')).to_be_visible()
                    expect(page.locator('.board .lane:visible')).to_have_count(1)
                    stage=page.get_by_role('button',name='Показать этап: Замер',exact=True)
                    stage.click()
                    expect(stage).to_have_attribute('aria-pressed','true')
                    expect(page.locator('.board [data-stage="Замер"]')).to_be_visible()
                    expect(page.locator('.board [data-stage="Новая"]')).not_to_be_visible()
                    expect(page.locator('.board [data-stage="Замер"]').get_by_text('Монтаж принят',exact=True)).to_be_visible()
                    if width==320:
                        page.get_by_role('button',name='Перевести в «Монтаж»',exact=True).click()
                        expect(page.get_by_role('button',name='Показать этап: Монтаж',exact=True)).to_have_attribute('aria-pressed','true')
                        expect(page.locator('.board [data-stage="Монтаж"] [data-lead-id="2"]')).to_be_visible()
                    page.get_by_role('button',name='Показать этап: Новая',exact=True).click()
                else:
                    expect(page.get_by_role('group',name='Этапы заявок')).not_to_be_visible()
                    expect(page.locator('.board .lane:visible')).to_have_count(5)
                prefix=os.environ.get('CRM_VISUAL_PROOF')
                if prefix:
                    page.screenshot(path=f'{prefix}-{key}.png')
                    print(f'{prefix}-{key}.png',flush=True)
                page.locator('.board .lane:visible').get_by_role('button',name='Открыть заявку',exact=True).first.click()
                expect(page.get_by_role('dialog')).to_be_visible()
                verify_icons(page)
                page.get_by_role('button',name='Назначить выезд',exact=True).click()
                expect(page.get_by_label('Исполнитель')).to_be_visible()
                verify_icons(page)
                assert page.get_by_role('dialog').evaluate('d => d.scrollWidth <= d.clientWidth+1')
                if width<=680:
                    assert page.get_by_label('Исполнитель').evaluate('e=>e.getBoundingClientRect().height >= 44')
                if prefix and width==390:
                    page.screenshot(path=f'{prefix}-form.png')
                page.get_by_role('button',name='Закрыть',exact=True).click()
                page.get_by_role('button',name='Календарь',exact=True).click()
                expect(page.locator('.calendar')).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                if width<=480:
                    assert page.locator('.calendar').evaluate("e => getComputedStyle(e).gridTemplateColumns.split(' ').length") == 1
                assert not errors,errors
                page.close()
            browser.close()
        print('PASS: icon references, all visible buttons, badge centering, identical card heights, responsive stages, touch transfer, calendar and forms at five viewport widths.')
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
