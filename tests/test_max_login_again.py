"""MAX сам отозвал вход: пульт говорит «нужен вход» и даёт «Войти заново», а не молчит.

Было: «Входящие» писали «MAX не отвечает — откройте позже» (сам он не ответит никогда), карточка канала показывала
состояние без кнопки входа, бот каждую минуту поднимал мост, а мост запрашивал коды, которых никто не видел. Код
живёт около двух минут, а страница через 20 секунд писала «Обновляю код…»."""

import json
import re
import threading
import time
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gas_pult import inbox
from gas_pult import messengers as M
from gas_pult.hub import feed
from gas_pult.messengers import host as H

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
NOW = time.time()


def no_bridge(*a, **kw):
    raise AssertionError("мост со слетевшим входом спрашивать незачем")


@pytest.fixture
def data(tmp_path, monkeypatch):
    """Папка данных владельца: MAX подключён, переписка накоплена, но сервис отозвал вход."""
    d = tmp_path / "data"
    monkeypatch.setenv("GAS_MSG_DIR", str(d / "messengers"))
    monkeypatch.delenv("GAS_MSG_IDLE", raising=False)
    M.consent("maxweb", 1, True)
    box = M.svc_dir("maxweb")
    M.write_private(box / "account.json", json.dumps({"connected": True, "who": "***"}))
    M.inbox_append(box, [{"id": "a", "chat": "1", "from": "Анна К.", "text": "накопленное", "ts": NOW - 60},
                         {"id": "b", "chat": "1", "from": "я", "text": "своё", "ts": NOW - 50, "me": True}])
    M.set_link_state(box, "login")
    inbox.forget()
    yield d
    inbox.forget()


# ---------- состояние канала: без запроса к мосту, одно и то же везде ----------
def test_state_says_login_needed_without_asking_the_bridge(data, monkeypatch):
    monkeypatch.setattr(M, "running", lambda svc: svc == "maxweb")
    monkeypatch.setattr(M, "_talk", no_bridge)
    lamp = M.lamp("maxweb")
    assert lamp["state"] == "login" and "войдите заново" in lamp["why"] and "переписка останется" in lamp["why"]
    assert M.card("maxweb")["state"] == "connected"                # переписка и выбор человека на месте
    got = [x for x in feed.lights(M.states(), probe=no_bridge) if x["svc"] == "maxweb"]
    assert [(x["state"], x["action"]) for x in got] == [("login", "login")]


def test_bridge_is_not_woken_and_does_not_stay_awake_until_login(data, monkeypatch):
    started = []
    monkeypatch.setattr(M, "spawn", lambda svc, wait=15.0: started.append(svc))
    monkeypatch.setattr(M, "running", lambda svc: False)
    host = H.Host("maxweb", M.svc_dir("maxweb"), object())
    assert M.keepalive(data) == [] and started == [] and not host.keep_awake()
    M.set_link_state(M.svc_dir("maxweb"))                          # человек вошёл — всё как у подключённого канала
    assert M.keepalive(data) == ["maxweb"] and started == ["maxweb"] and host.keep_awake()


def test_disconnect_clears_the_mark_and_keeps_messages(data, monkeypatch):
    monkeypatch.setattr(M, "running", lambda svc: False)
    M.disconnect("maxweb")
    assert M.link_state(M.svc_dir("maxweb")) == {} and not M.login_lost("maxweb")
    assert [x["text"] for x in M.inbox_read(M.svc_dir("maxweb"))] == ["накопленное", "своё"]


# ---------- «Входящие»: накопленное на месте, причина названа, моста не ждём ----------
def test_inbox_keeps_old_messages_and_names_the_reason(data, monkeypatch):
    monkeypatch.setattr(M, "call", no_bridge)
    items, status = M.recent(NOW - 3600)
    assert [x["text"] for x in items] == ["накопленное"]
    assert [(s["id"], s["state"], s["login"]) for s in status] == [("msg:maxweb", "error", True)]
    rows, problems = inbox.gather_ex(mail=False)
    assert [r["line"] for r in rows] == ["накопленное"]
    assert problems == [{"svc": "maxweb", "title": M.TITLES["maxweb"], "login": True}]


@pytest.mark.parametrize("lost", [True, False])
def test_second_try_only_for_a_silent_bridge(data, monkeypatch, tmp_path, lost):
    """Молчащий мост спрашиваем ещё раз подольше. Слетевший вход сам не ответит — второго запроса нет."""
    asked = threading.Event()
    monkeypatch.setattr(inbox, "_mail_rows", list)
    monkeypatch.setattr(inbox, "_late", lambda key, svcs: asked.set())
    if not lost:
        M.set_link_state(M.svc_dir("maxweb"))

        def silent(*a, **kw):
            raise M.BridgeError("нет ответа")
        monkeypatch.setattr(M, "call", silent)
    got = inbox.feed(tmp_path)
    assert [bool(p.get("login")) for p in got["problems"]] == [lost]
    assert asked.wait(0.5) is not lost


# ---------- экран ----------
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@contextmanager
def page(width=390, query=""):
    """Демо пульта: 390 — телефон с касанием, 1280 — компьютер."""
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    touch = width < 700
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": width, "height": 844}, has_touch=touch, is_mobile=touch)
            pg.set_default_timeout(15000)
            pg.route("**/telegram-web-app.js", lambda r: r.fulfill(body="", content_type="text/javascript"))
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev{query}")
            pg.wait_for_function("typeof start === 'function' && start.done === true")
            yield pg
            assert errs == []
            br.close()
    finally:
        srv.shutdown()


TITLE = "Войти заново: MAX"
PHONE_HINT = "Код нужно показать на другом экране"
PHONE_LINK = "Открыть в MAX на этом телефоне"
# кнопка «В задачу» стоит под текстом сообщения и внутри карточки: длинная строка под неё не попадёт
MISPLACED = """() => [...document.querySelectorAll('#ibBox .ib-w')].filter((w) => {
  const box = (sel) => w.querySelector(sel).getBoundingClientRect(), b = box('.ib-mk');
  return b.top < box('.l').bottom || b.bottom > box('.ib-row').bottom;
}).length"""
# сколько строк занимает надпись на кнопке
LINES = """(b) => {
  const r = document.createRange();
  r.selectNodeContents(b);
  return new Set([...r.getClientRects()].map((t) => Math.round(t.top))).size;
}"""


def top(pg):
    return pg.locator(".sheet-bg").last


def show_code(pg):
    """Галочка «Принимаю» → «Показать QR-код» → крупный код и срок его жизни."""
    top(pg).locator("#mcAgree").check()
    top(pg).locator("#waQr").click()
    top(pg).locator(".msg-qr.big").wait_for()
    note = top(pg).locator("#waQrNote").inner_text()
    sec = re.fullmatch(r"Код обновится через (\d+) с", note)          # у MAX прежний код после нового не годится
    assert sec and 100 <= int(sec[1]) <= 120, note
    assert (PHONE_LINK in top(pg).inner_text()) == (pg.viewport_size["width"] < 700)


@pytest.mark.parametrize("width", [390, 1280])
def test_channel_sheet_offers_login_and_shows_a_code(width):
    with page(width, "&view=integrations&msg=maxweb-login") as pg:
        pg.locator("[data-relogin]").wait_for()
        assert "войдите заново" in top(pg).inner_text()
        pg.locator("[data-relogin]").click()
        pg.locator("#waQr").wait_for()
        assert pg.locator(".sheet-bg").count() == 1                   # карточка вместо листа, а не поверх
        text = top(pg).inner_text()
        assert TITLE in text and top(pg).locator(".chip.bad").inner_text() == "нужен вход"
        assert top(pg).locator("h3").evaluate("(h) => h.scrollWidth <= h.clientWidth")      # заголовок не обрезан
        assert (PHONE_HINT in text) == (width < 700)                  # на компьютере подсказка лишняя
        show_code(pg)


@pytest.mark.parametrize("width", [390, 1280])
def test_inbox_line_leads_to_login_and_back(width):
    with page(width, "&msg=maxweb-login") as pg:
        pg.evaluate("part('inbox').then((m) => m.open())")
        line = pg.locator(".ib-bad")
        line.wait_for()
        assert "вход слетел, новых сообщений нет" in line.inner_text() and "не отвечает" not in line.inner_text()
        btn = line.locator("[data-relogin]")
        box = btn.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width and box["height"] >= 32
        assert btn.evaluate(LINES) == 1
        assert pg.locator("#ibBox .ib-w").count() > 2 and pg.evaluate(MISPLACED) == 0
        btn.click()
        pg.locator("#waQr").wait_for()
        assert pg.locator(".sheet-bg").count() == 2 and TITLE in top(pg).inner_text()
        show_code(pg)
        top(pg).locator("[data-close]").last.click()
        pg.wait_for_function("document.querySelectorAll('.sheet-bg').length === 1")
        assert pg.locator("#ibBox .ib-row").count() > 0               # человек остался во «Входящих»


def test_first_login_has_no_login_again_words():
    with page(1280, "&view=integrations&msg=maxweb") as pg:
        pg.locator("#waQr").wait_for()
        text = top(pg).inner_text()
        assert "Подключить MAX (личный аккаунт)" in text and "Войти заново" not in text and "нужен вход" not in text
        show_code(pg)
