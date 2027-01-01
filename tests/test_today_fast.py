"""«Сегодня» 01.01.2027: источники спрашиваем все сразу; календарь, подключённый кнопкой в «Подключениях», виден, но
сам не включается — один вопрос «Показывать события?»; решённый пункт уходит сразу и не возвращается из начатого раньше
сбора; длинный список решений — под нажатием. Календари, ящики и люди здесь — выдуманные."""

import json
import threading
import time
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from gas_pult import attention, brief, config, webapp
from gas_pult.connectors import _core, calendar_mcp
from gas_pult.reminders import day_words

WEB = Path(webapp.__file__).parent / "web"
NOW = datetime(2026, 12, 21, 7, 30)


def wait(ok, sec=5.0):
    till = time.time() + sec
    while not ok() and time.time() < till:
        time.sleep(0.01)
    return ok()


# ---------- календари из «Подключений» ----------
@pytest.fixture
def keys(tmp_path, monkeypatch):
    """Свои ключи сервера — пусто; iCloud подключён кнопкой: его ключ лежит в папке подключения."""
    own, conf = tmp_path / "own", tmp_path / "conf"
    icloud = conf / "integrations" / "icloud.calendar"
    own.mkdir()
    icloud.mkdir(parents=True)
    (icloud / "calendar-icloud.json").write_text(json.dumps(
        {"kind": "caldav", "url": "https://caldav.example.org/", "user": "me@example.org",
         "app_password": "aaaa-bbbb-cccc-dddd"}), encoding="utf-8")
    monkeypatch.delenv("GAS_CAL_KEY_DIR", raising=False)
    monkeypatch.delenv("GAS_CAL_SKIP_GOOGLE", raising=False)
    monkeypatch.setattr(_core, "SECRETS_DIR", own)
    monkeypatch.setattr(config, "config_dir", lambda: conf)
    return own, icloud


def test_connected_calendar_is_visible_only_inside_the_block(keys):
    own, icloud = keys
    assert calendar_mcp.calendars() == []                                    # окну агента чужая папка не видна
    with calendar_mcp.also(icloud):
        assert calendar_mcp.calendars() == ["icloud"]
        assert calendar_mcp._cal("icloud")[0] == "icloud"
        assert any("aaaa-bbbb-cccc-dddd" in s for s in calendar_mcp._secrets())   # пароль прячем и отсюда
    assert calendar_mcp.calendars() == []
    with pytest.raises(_core.ToolError):
        calendar_mcp._cal("icloud")
    (own / "calendar-icloud.json").write_text(json.dumps(
        {"kind": "caldav", "url": "https://own.example.org/", "user": "own@example.org", "app_password": "x"}),
        encoding="utf-8")
    with calendar_mcp.also(icloud):                                          # одно имя — один календарь, свой первый
        assert calendar_mcp.calendars() == ["icloud"]
        assert calendar_mcp._key_files() == [own / "calendar-icloud.json"]


def test_available_shows_connected_calendar_with_human_title(keys):
    got = brief.available(SimpleNamespace(digest_github="", data=keys[0]))
    assert got["calendars"] == ["icloud"] and got["cal_titles"] == {"icloud": "iCloud"}


def test_events_from_connected_calendar_sorted_by_time(keys, monkeypatch):
    def events(a):
        assert calendar_mcp.calendars() == ["icloud"]                        # папка подключения видна и в потоке
        if a["calendar"] == "work":
            return {"events": [{"summary": "Планёрка", "start": "2026-12-21T10:00", "end": "2026-12-21T10:30"}]}
        return {"events": [{"summary": "Ужин", "start": "2026-12-21T19:00", "end": "2026-12-21T20:00"},
                           {"summary": "Зарядка", "start": "2026-12-21T08:00", "end": "2026-12-21T08:20"}]}
    monkeypatch.setattr(calendar_mcp, "list_events", events)
    rows, status = brief.calendar_rows(["icloud", "work"], "2026-12-21")
    assert [r["text"] for r in rows] == ["08:00–08:20 · Зарядка", "10:00–10:30 · Планёрка", "19:00–20:00 · Ужин"]
    assert rows[0]["source"]["label"] == "Календарь · iCloud" and [s["state"] for s in status] == ["ok", "ok"]


def test_offer_once_yes_adds_no_keeps(tmp_path):
    p, avail = brief.Prefs(tmp_path / "brief_prefs.json"), {"calendars": ["icloud", "work"]}
    assert brief.new_calendars(p.get(1), avail) == []                        # выбора ещё не было — спросит его экран
    p.set(1, ["mail", "pult"], ["gmail"], ["work"])
    assert brief.new_calendars(p.get(1), avail) == ["icloud"]
    rec = p.offer(1, ["icloud"], True)
    assert rec["calendars"] == ["work", "icloud"] and rec["sources"] == ["mail", "calendar", "pult"]
    assert rec["boxes"] == ["gmail"] and brief.new_calendars(rec, avail) == []
    p.set(2, ["mail"], ["gmail"], [])
    rec = p.offer(2, ["icloud"], False)
    assert rec["calendars"] == [] and rec["sources"] == ["mail"] and brief.new_calendars(rec, avail) == ["work"]
    p.set(3, ["mail"], [], [], seen=["icloud", "work"])                      # видел на экране выбора — не спрашиваем
    assert brief.new_calendars(p.get(3), avail) == []


# ---------- все источники сразу ----------
def test_sources_are_asked_at_the_same_time(monkeypatch):
    """Барьер на пятерых: пойди хоть один источник после другого — он не откроется, и тест упадёт по времени."""
    gate = threading.Barrier(5, timeout=5)

    def slow(out):
        return lambda *a, **kw: (gate.wait(), out)[1]
    monkeypatch.setattr(brief, "mail_items", slow(([], [])))
    monkeypatch.setattr(brief, "calendar_rows", slow(([], [])))
    monkeypatch.setattr(brief, "linear", slow(([], [])))
    monkeypatch.setattr(brief, "merged", lambda *a: [])
    monkeypatch.setattr(brief.alerts, "main_ci", slow(None))
    sel = {"sources": ["mail", "calendar", "linear", "github", "pult"], "boxes": ["gmail"], "calendars": ["work"]}
    b = brief.collect(SimpleNamespace(digest_github="me"), sel=sel, digest_items=slow([]), tasks_list=[], now=NOW)
    assert b["headline"].startswith("Решений от вас не ждут") and not gate.broken


def test_at_once_keeps_order_and_raises():
    assert brief.at_once([lambda: (time.sleep(0.05), 1)[1], lambda: 2, lambda: 3]) == [1, 2, 3]
    assert brief.at_once([]) == []

    def bad():
        raise RuntimeError("нет связи")
    with pytest.raises(RuntimeError, match="нет связи"):
        brief.at_once([lambda: 1, bad])


def test_one_broken_source_does_not_hide_others(monkeypatch):
    def down(*a):
        raise RuntimeError("Linear не ответил")
    monkeypatch.setattr(brief, "linear", down)
    monkeypatch.setattr(brief, "calendar_rows", lambda names, day: (
        [brief.row("10:00 · Планёрка", {"kind": "calendar", "label": "Календарь · work"}, at="10:00")], []))
    b = brief.collect(SimpleNamespace(digest_github=""), sel={"sources": ["calendar", "linear"], "calendars": ["work"]},
                      digest_items=[], tasks_list=[], now=NOW)
    assert [r["text"] for r in b["today"]] == ["10:00 · Планёрка"]
    assert {s["id"]: s["state"] for s in b["sources"]}["linear"] == "error"


# ---------- готовый «Сегодня» в панели ----------
@pytest.fixture
def panel(tmp_path, monkeypatch):
    """Панель с тремя решениями; сбор можно придержать (``hold``) и посчитать (``n``)."""
    p = webapp.Panel.__new__(webapp.Panel)
    box = SimpleNamespace(n=0, hold=threading.Event(), left=["a", "b", "c"], day=NOW)
    box.hold.set()

    def now(uid=None):
        box.n += 1
        keys_ = list(box.left)
        box.hold.wait(5)
        return brief.assemble(now=box.day, decisions=[
            brief.row("пункт " + k, {"kind": "pult", "label": "Пульт"}, key=k) for k in keys_])
    p.cfg = SimpleNamespace(brief_at="07:30", owners=[1], data=tmp_path)
    p.pult = SimpleNamespace(brief_prefs=brief.Prefs(tmp_path / "brief_prefs.json"), brief_now=now,
                             brief_zone=lambda uid: None)
    p.people = SimpleNamespace(tour=lambda uid: {})
    monkeypatch.setattr(webapp.morning_brief, "available", lambda cfg: {
        "boxes": [], "calendars": ["icloud"], "cal_titles": {"icloud": "iCloud"}, "linear": False, "github": False})
    monkeypatch.setattr(webapp.morning_brief, "act",
                        lambda pult, uid, key, act, sure: box.left.remove(key) or {"done": "Убрал на месяц"})
    p.pult.brief_prefs.set(1, ["pult"], [], [])

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return box.day
    monkeypatch.setattr("gas_pult.panel.work.datetime", Clock)
    return p, box


def shown(d):
    return [r["key"] for r in d["brief"]["decisions"]]


def test_two_opens_make_one_collection(panel):
    p, box = panel
    box.hold.clear()
    got = []
    ts = [threading.Thread(target=lambda: got.append(p.brief_get(1))) for _ in range(3)]
    for t in ts:
        t.start()
    assert wait(lambda: box.n == 1)
    time.sleep(0.05)
    box.hold.set()
    for t in ts:
        t.join(5)
    assert box.n == 1 and [shown(d) for d in got] == [["a", "b", "c"]] * 3


def test_decided_item_leaves_at_once_and_does_not_come_back(panel):
    p, box = panel
    assert shown(p.brief_get(1)) == ["a", "b", "c"]
    box.hold.clear()
    p.brief_refresh(1)                                                       # фоновый сбор начался со всеми тремя
    assert wait(lambda: box.n == 2)
    out = p.brief_act(1, {"key": "b", "act": "no"})
    assert out["headline"] == "Ждут вас 2 решения. Ночью срочного не было."
    d = p.brief_get(1)
    assert shown(d) == ["a", "c"] and d["stale"] is True                     # сразу без решённого, свежий — в фоне
    box.hold.set()
    assert wait(lambda: not p.brief_busy)
    assert shown(p.brief_get(1)) == ["a", "c"] and box.n == 3                # начатый раньше сбор его не вернул


def test_yesterdays_copy_is_not_shown(panel):
    p, box = panel
    assert p.brief_get(1)["brief"]["at"].startswith("2026-12-21")
    box.day = datetime(2026, 12, 22, 0, 5)
    d = p.brief_get(1)
    assert d["brief"]["at"].startswith("2026-12-22") and box.n == 2 and "stale" not in d


def test_warm_collects_before_it_is_opened(panel):
    p, box = panel
    p.brief_warm()
    assert wait(lambda: box.n == 1 and not p.brief_busy)
    p.brief_warm()                                                           # готовый за сегодня есть — не собираем
    p.brief_get(1)
    assert box.n == 1
    p.cfg.owners = [1, 2]                                                    # источники не выбраны — собирать нечего
    p.brief_warm()
    assert box.n == 1


def test_offer_answer_changes_only_calendars(panel):
    p, box = panel
    assert p.brief_get(1)["offer"] == ["icloud"] and box.n == 1
    out = p.brief_set(1, {"offer": "no", "names": ["icloud"]})
    assert out["offer"] == [] and out["sel"]["sources"] == ["pult"]
    assert p.brief_get(1)["offer"] == [] and box.n == 1                      # «Не нужно» — собирать заново незачем
    p.pult.brief_prefs.set(1, ["pult"], [], [], seen=[])
    p.brief_set(1, {"offer": "yes", "names": ["icloud", "чужой"]})
    d = p.brief_get(1)
    assert d["sel"]["calendars"] == ["icloud"] and d["sel"]["sources"] == ["calendar", "pult"]
    assert d["offer"] == [] and box.n == 2                                   # «Показывать» — собрали уже с событиями


# ---------- даты словами, короткий список ----------
def test_dates_are_words():
    assert day_words("2026-12-18", "2026-12-21") == "18 декабря"
    assert day_words("2026-03-01", "2026-12-21") == "1 марта 2026"
    assert day_words("к пятнице", "2026-12-21") == "к пятнице"
    text = attention.draft({"title": "Договор", "due": "2026-12-18"}, "2026-12-21")
    assert "Срок — 18 декабря." in text and "2026-" not in text


def test_screen_source():
    js = (WEB / "js" / "brief.js").read_text(encoding="utf-8")
    assert "const DEC_MAX = 5;" in js and "list.slice(DEC_MAX)" in js        # остальное — под «…и ещё N», не пропадает
    assert 'dayWords(i.due)' in js and 'dayWords(i.check)' in js
    assert '"apple"' not in js and "offer: yes, names" in js


# ---------- то же в браузере (демо, выдуманные данные) ----------
@pytest.fixture(scope="module")
def browser():
    sync = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    srv.RequestHandlerClass.log_message = lambda *a: None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with sync.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:                                               # нет браузера Playwright
            srv.shutdown()
            pytest.skip(f"нет Chromium для Playwright: {e}")
        yield b, f"http://127.0.0.1:{srv.server_address[1]}/?demo&dev&theme=light"
        b.close()
    srv.shutdown()


@pytest.fixture
def today(browser):
    """Открыть «Сегодня» на телефоне; ``tracks`` — подменить поручения штаба. Ошибок страницы быть не должно."""
    b, url = browser
    pg, errs = b.new_page(viewport={"width": 390, "height": 844}), []
    pg.on("pageerror", lambda e: errs.append(str(e)))

    def show(query="", tracks=None):
        pg.goto(url + query)
        pg.wait_for_function("typeof part === 'function'")
        pg.wait_for_timeout(600)
        if tracks is not None:
            pg.evaluate("""(t) => { const real = window.api;
              window.api = (p, d) => p === "/api/tracks" ? Promise.resolve({ tasks: t }) : real(p, d); }""", tracks)
        pg.evaluate('part("brief").then((m) => m.briefOpen("fresh"))')
        pg.wait_for_selector(".brief .bl")
        return pg
    yield show
    assert not errs, errs
    pg.close()


def test_browser_offer_yes_shows_events_in_place(today):
    pg = today("&brief=offer")
    card, day = pg.locator('.brief [data-group="offer"]'), pg.locator('.brief [data-group="today"]')
    assert "Календарь iCloud подключён" in card.inner_text() and "Ужин с семьёй" not in day.inner_text()
    assert min(x.bounding_box()["height"] for x in card.locator("button").all()) >= 44      # палец не промахнётся
    card.locator('[data-of="yes"]').click()
    day.get_by_text("Ужин с семьёй").wait_for(timeout=5000)                  # событие появилось, экран не закрылся
    assert card.count() == 0


def test_browser_offer_no_just_leaves(today):
    pg = today("&brief=offer")
    card = pg.locator('.brief [data-group="offer"]')
    card.locator('[data-of="no"]').click()
    card.wait_for(state="detached", timeout=5000)
    assert "Ужин с семьёй" not in pg.locator('.brief [data-group="today"]').inner_text()
    assert today().locator('.brief [data-group="offer"]').count() == 0       # нового календаря нет — вопроса нет


def test_browser_long_decisions_are_folded(today):
    rows = [{"id": f"T{i}", "what": f"Решение {i}", "owner": True, "age_h": 30 + i,
             "state": "готово" if i == 11 else "нужно_решение"} for i in range(12)]
    box = today(tracks=rows).locator("#decideBox")
    box.locator("summary.more").wait_for(timeout=5000)
    seen = [x.inner_text() for x in box.locator("li b").all() if x.is_visible()]
    assert seen == [f"Решение {i}" for i in (10, 9, 8, 7, 6)]                # самые старые; «готово» — после решений
    assert "…и ещё 7" in box.locator("summary.more").inner_text()
    box.locator("summary.more").click()
    seen = [x.inner_text() for x in box.locator("li b").all() if x.is_visible()]
    assert len(seen) == 12 and seen[-1] == "Решение 11"                      # ничего не пропало
