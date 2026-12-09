"""Пилот, Н5 (аудит 06.12): одно правило «срочно» в шапке, сводке навигации и шторке «Задачи».

«Срочно» — группа «Срочно» списка (срок прошёл, отмечено срочным или ждёт вас); «ждут вас» — часть «срочно», это
сказано в подписи. Задачи «Выполнить команду», которые шторка без режима разработчика не показывает, в счётчик того же
человека не входят. Неизвестная важность — «не разобрано», а не «срочно, не важно — делегировать»."""

import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gas_pult import tasks

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
YESTERDAY = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
# демо считает «просрочено» по дате UTC (demo.js: toISOString) — e2e берёт «вчера» так же, иначе с полуночи
# по местному времени до полуночи UTC тест красный
YESTERDAY_UTC = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 86400))


def three(t):
    t.add({"title": "ждёт без важности", "next": "x", "status": "waiting"})
    t.add({"title": "срок вчера", "next": "x", "due": YESTERDAY})
    t.add({"title": "срочно и важно", "next": "x", "urgent": True, "important": True})


def test_three_tasks_one_rule(tmp_path):
    t = tasks.Tasks(tmp_path / "tasks.json")
    three(t)
    c = t.open_count()
    assert c["open"] == 3 and c["waiting"] == 1 and c["urgent"] == 3              # «срочно» — все три
    assert sum(x["group"] == "urgent" for x in t.list()) == c["urgent"]   # шторка: группа «Срочно»
    assert c["command"] == {"open": 0, "waiting": 0, "doing": 0, "urgent": 0}
    assert c["q1"] == 1                                          # поле осталось (API — только добавлением)


def test_one_waiting_task(tmp_path):
    t = tasks.Tasks(tmp_path / "tasks.json")
    t.add({"title": "ждёт без важности", "next": "x", "status": "waiting"})
    c = t.open_count()
    assert c["urgent"] == c["waiting"] == sum(x["group"] == "urgent" for x in t.list()) == 1


def test_unknown_importance_is_not_delegate(tmp_path):
    t = tasks.Tasks(tmp_path / "tasks.json")
    three(t)
    t.add({"title": "блокер пилота", "next": "x", "urgent": True})
    q = {x["title"]: x["q"] for x in t.list()}
    assert q["блокер пилота"] == 0 and q["срок вчера"] == 0 and q["ждёт без важности"] == 0   # «не разобрано», не 3
    assert q["срочно и важно"] == 1
    assert tasks.quadrant({"urgent": True, "important": False}) == 3   # «не важно» сказано явно
    assert tasks.quadrant({"urgent": False, "important": True}) == 2


def test_command_counted_separately(tmp_path):
    t = tasks.Tasks(tmp_path / "tasks.json")
    t.add({"title": "перезапуск", "kind": "command", "cmd": "true", "next": "x", "urgent": True})
    t.add({"title": "ответить", "next": "x", "status": "waiting"})
    c = t.open_count()
    assert c["urgent"] == 2 and c["command"]["urgent"] == 1 and c["command"]["open"] == 1


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


JS_NUMS = """() => {
  tasksInfo = demoTaskCount(); tasksTop(); tasksCount();
  const nav = document.getElementById('navTasks');
  return { top: +(document.querySelector('#tasksTop b')?.textContent || 0),
    topLab: document.getElementById('tasksTop').getAttribute('aria-label'),
    nav: +(nav.querySelector('.sdot.tq-r')?.parentElement.textContent || 0), navLab: nav.getAttribute('aria-label') };
}"""


def sheet_urgent(pg):
    pg.evaluate("tasksOpen()")
    pg.wait_for_selector(".sheet[data-tasks]", timeout=5000)
    g = pg.locator('.sheet[data-tasks] .tsk-g[data-fold="urgent"] em')
    n = int(g.text_content()) if g.count() else 0
    pg.evaluate("document.querySelectorAll('.sheet-bg').forEach((x) => x.remove())")
    return n


def task(i, **kw):
    return {"id": i, "title": i, "kind": "other", "status": "todo", "next": "x", "created": time.time(), **kw}


def test_e2e_header_nav_sheet_same_number():
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": 1366, "height": 860})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&noscroll")
            pg.wait_for_timeout(1500)
            pg.evaluate("meta.role = 'owner'; paintSpaces(); part('tasks')")
            pg.wait_for_timeout(300)
            # 1) одна задача «ждёт вас» без важности
            pg.evaluate("(l) => { demoApi.tasks = l; }", [task("w", status="waiting")])
            n = pg.evaluate(JS_NUMS)
            assert n["top"] == n["nav"] == sheet_urgent(pg) == 1, n
            assert "срочно 1 (из них ждут вас 1)" in n["topLab"] and "срочно 1 (из них ждут вас 1)" in n["navLab"]
            # 2) три задачи аудита + «Выполнить команду»: без режима разработчика её нет ни в шторке, ни в числах
            pg.evaluate("(l) => { demoApi.tasks = l; }", [
                task("a", status="waiting"), task("b", due=YESTERDAY_UTC), task("c", urgent=True, important=True),
                task("d", kind="command", urgent=True, cmd="true")])
            n = pg.evaluate(JS_NUMS)
            assert n["top"] == n["nav"] == sheet_urgent(pg) == 4, n                  # разработчик видит и команду
            pg.evaluate("document.body.classList.add('nocap-dev_terminal')")         # простой режим
            n = pg.evaluate(JS_NUMS)
            assert n["top"] == n["nav"] == sheet_urgent(pg) == 3, n
            assert not errs, errs
            br.close()
    finally:
        srv.shutdown()
