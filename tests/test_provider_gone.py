"""Поставщик исчез вместе с программой (17.12): чат виден и читается, «Продолжить» открывает его и без неё, рядом с
причиной — «Сменить модель». Раньше ответом было «Claude Code не установлен», и другую модель выбрать было негде."""

import os
import uuid
from pathlib import Path

import pytest
from test_chatstats import put as put_rows
from test_project_chats import OLD, ai, call, put, server, user  # noqa: F401 — server: фикстура

from gas_pult import harness, transcripts, webapp, webauth
from gas_pult.continuation import Continuation
from gas_pult.conversation import Ref

# адрес браузера берём до того, как фикстура подменит домашнюю папку
BROWSERS = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ".cache" / "ms-playwright")
GONE = "Claude Code на сервере не установлен — главная → «Claude не готов» → «Инструкция»"


@pytest.fixture
def gone(server, monkeypatch):                                                     # noqa: F811
    """Программы нет: окно чата открывается с одной оболочкой — «остановленным»."""
    p, base, wins, pid, shop = server
    said = [user("Цены конкурентов"), ai("вот"), user("ещё"), ai("готово про паллеты")]
    put(transcripts.project_dir(str(shop)), OLD, [{**x, "uuid": str(uuid.uuid4())} for x in said], 86400)

    def need():
        raise ValueError(GONE)
    real = wins.new_window

    def new_window(name, path, cmd, **kw):
        wid = real(name, path, cmd, **kw)
        wins.wins[-1].update(cmd="bash", harness="", stopped=cmd == "true")
        return wid
    done = {"stdout": "main\n", "stderr": "", "returncode": 0}
    monkeypatch.setattr(webapp.subprocess, "run", lambda *a, **k: type("R", (), done)())
    monkeypatch.setattr(p, "need_claude", need)
    monkeypatch.setattr(wins, "new_window", new_window)
    wins.set_sid, wins.hint, wins.target = lambda *a: None, lambda *a: "", lambda wid: wid
    return p, base, wins, pid, shop, p.auth.issue(1)


def test_finished_chat_opens_without_the_program(gone):
    _, base, wins, pid, shop, tok = gone
    code, d = call(base, "/api/project/resume", {"id": pid, "sid": OLD}, tok)
    assert code == 200 and d["idle"] and d["sid"] == OLD
    assert wins.opened[-1]["cmd"] == "true" and wins.opened[-1]["sid"] == OLD      # ничего не запускаем
    row = next(x for x in call(base, "/api/sessions", tok=tok)[1]["sessions"] if x["id"] == d["id"])
    assert (row["status"], row["title"], row["chat"]) == ("stopped", "Цены конкурентов", OLD)
    code, h = call(base, f"/api/history?w=%40{d['id'][1:]}", tok=tok)
    assert code == 200 and [x["text"] for x in h["items"]] == ["Цены конкурентов", "вот", "ещё", "готово про паллеты"]
    transcripts.project_dir(str(shop)).joinpath(f"{OLD}.jsonl").unlink()           # журнала тоже не стало
    assert call(base, f"/api/history?w=%40{d['id'][1:]}", tok=tok)[1]["items"] == h["items"]
    row = next(x for x in call(base, "/api/sessions", tok=tok)[1]["sessions"] if x["id"] == d["id"])
    assert row["title"] == "Цены конкурентов"
    assert call(base, f"/api/screen?w=%40{d['id'][1:]}", tok=tok)[0] == 404         # экран — командная строка сервера
    again = call(base, "/api/project/resume", {"id": pid, "sid": OLD}, tok)[1]
    assert again["id"] == d["id"] and len(wins.opened) == 1                        # второе нажатие — то же окно
    code, e = call(base, "/api/revive", {"w": d["id"]}, tok)
    assert code == 400 and "Переписка сохранена" in e["error"] and "Сменить модель" in e["error"]


def test_new_chat_still_says_how_to_install(gone):
    _, base, wins, pid, _, tok = gone
    code, e = call(base, "/api/project/session", {"id": pid}, tok)
    assert code == 400 and e["error"] == GONE and not wins.opened


def test_refusal_comes_before_the_window_closes(gone, monkeypatch):
    """Программы того, кого выбрали, нет: отказ — до закрытия окна, чат остаётся как был. Kimi, GLM и DeepSeek идут
    через ту же программу, что Claude; Codex — через свою."""
    p, base, wins, _, shop, tok = gone
    monkeypatch.setattr(p, "leave", lambda *a: pytest.fail("окно закрывать нельзя"))
    for profile in ("openrouter", "zai", "claude", ""):
        code, e = call(base, "/api/restart", {"w": "@1", "profile": profile}, tok)
        assert code == 400 and "продолжит другой агент" in e["error"], profile
    monkeypatch.setattr(type(harness.HARNESSES["codex"]), "binary", lambda self: "")
    code, e = call(base, "/api/restart", {"w": "@1", "profile": "codex"}, tok)
    assert code == 400 and "Codex на сервере не установлен" in e["error"] and not wins.opened
    # у окна Codex «claude» без handoff — перезапуск его же: программа Claude Code для этого не нужна
    monkeypatch.setattr(type(harness.HARNESSES["codex"]), "binary", lambda self: "/bin/codex")
    monkeypatch.setattr(p, "leave", lambda *a: "закрыто")
    sid = str(uuid.uuid4())
    w = {"id": "@9", "name": "x", "path": str(shop), "mark": "codex", "harness": "codex", "cmd": "codex", "by": "",
         "sid": sid}
    wins.wins.append(w)
    assert p.restart(w, "claude", uid=1)["id"] and wins.opened[-1]["cmd"].startswith("/bin/codex ")


def test_chat_of_another_agent_opens_without_its_program(gone, monkeypatch):
    p, _, wins, _, shop, _ = gone
    for name in ("codex", "opencode"):
        monkeypatch.setattr(type(harness.HARNESSES[name]), "binary", lambda self: "")
        d = p._launch_in(str(shop), name, None, 1, "его-сессия", "", "", None, "", False)
        assert d["idle"] and wins.wins[-1]["mark"] == name and wins.opened[-1]["sid"] == "его-сессия"
        row = next(x for x in p.sessions() if x["id"] == d["id"])
        assert (row["status"], row["harness"]) == ("stopped", name)                # «Сменить модель» знает, с кого
        with pytest.raises(ValueError, match="не установлен"):                     # новый чат — по-прежнему отказ
            p._launch_in(str(shop), name, None, 1, "", "", "", None, "", False)


def test_next_model_gets_the_talk_of_a_stopped_agent(tmp_path, monkeypatch):
    """Чат вёл Codex, его программы и журнала больше нет (окно остановлено): Claude получает всю историю. Раньше её
    искали у Claude Code — контекст приходил пустым, и модель отвечала по чужим записям."""
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "claude")
    monkeypatch.setattr(type(harness.HARNESSES["codex"]), "revision", lambda *a, **k: "")      # журнала нет
    sid, go = str(uuid.uuid4()), Continuation(tmp_path)
    (_, i), = go.talks.store.link(sid, [Ref(sid, "codex", "/p")])
    put_rows(go.talks.store, i, [{"role": r, "text": t, "ts": "2026-12-17 04:00", "model": ""} for r, t in (
        ("user", "Код склада К-6693"), ("assistant", "принято"))])
    w = {"id": "@1", "sid": sid, "mark": "codex", "harness": "", "stopped": True, "path": "/p"}
    assert harness.of(w).name == "codex" and harness.of({**w, "mark": "claude"}).name == "claude"
    assert harness.of({**w, "stopped": False}).name == "codex"     # и без остановки: процесса не видно, чат его (17.12)
    text, conv, ids, report = go.gather({}, w, None, profile="claude", state={})
    assert "К-6693" in text and (conv, ids) == (sid, [i]) and report["messages"] == 2


def until(pg, box: list):
    """Ждать запроса страницы не дольше 10 с."""
    for _ in range(200):
        if box:
            return
        pg.wait_for_timeout(50)
    pytest.fail("страница не сделала запрос")


def test_e2e_stopped_chat_shows_the_talk_and_the_way_out(gone, monkeypatch):
    sync_api = pytest.importorskip("playwright.sync_api")
    if BROWSERS.is_dir():
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSERS))
    p, base, wins, pid, _, tok = gone
    wid = call(base, "/api/project/resume", {"id": pid, "sid": OLD}, tok)[1]["id"]
    with sync_api.sync_playwright() as pw:
        br = pw.chromium.launch()
        for w, h, dark in ((390, 844, False), (1440, 900, True)):
            ctx = br.new_context(viewport={"width": w, "height": h}, color_scheme="dark" if dark else "light")
            ctx.add_cookies([{"name": webauth.COOKIE, "value": tok, "url": base}])
            ctx.route(lambda url: not url.startswith(base), lambda r: r.abort())              # чужие сайты — не ждём
            pg, errs = ctx.new_page(), []
            pg.on("pageerror", lambda e, errs=errs: errs.append(str(e)))
            pg.goto(base + "/")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 1")
            pg.wait_for_timeout(500)                                                         # страница открыла своё
            pg.evaluate("(w) => openSession(w)", wid)
            pg.wait_for_function("""() => [...document.querySelectorAll('#ask button')].map((b) => b.innerText.trim())
                .join('|') === 'Разбудить снова|Сменить модель' && !WAKING.size""", timeout=10000)
            assert "Переписка сохранена" in pg.inner_text("#ask")
            assert pg.locator("#content .msg").count() == 4, (w, pg.inner_text("#content"))      # переписка — на экране
            pg.evaluate("document.querySelector('#ask button').dataset.same = '1'; loadContent()")
            pg.wait_for_timeout(400)
            assert pg.get_attribute("#ask button", "data-same") == "1"                       # опрос кнопку не меняет
            pg.click("#ask [data-askswitch]")
            pg.wait_for_selector(".sheet-bg")                                                # выбор, кто продолжит
            assert not errs, (w, errs)
            ctx.close()
        next(x for x in wins.wins if x["id"] == wid)["by"] = "2"       # его чат: чужие окна участник не будит (#783)
        ctx, two = br.new_context(viewport={"width": 390, "height": 844}), p.auth.issue(2)
        assert call(base, "/api/prefs", {"simple": True}, two)[1]["simple"]                  # участник, простой режим
        # после #882 роль простой режим не включает: без выбора роли участник сначала видит её выбор, а не чат
        assert call(base, "/api/persona", {"persona": "developer"}, two)[0] == 200
        ctx.add_cookies([{"name": webauth.COOKIE, "value": two, "url": base}])
        ctx.route(lambda url: not url.startswith(base), lambda r: r.abort())
        pg = ctx.new_page()
        pg.goto(base + "/")
        pg.wait_for_function("typeof SIM !== 'undefined' && SIM.on && SIM.list.length > 1")
        pg.evaluate("(w) => sPick(w)", wid)
        pg.wait_for_selector("#sFeed :text('готово про паллеты')")
        pg.fill("#sInput", "Продолжим?")
        pg.evaluate("void sSend()")
        pg.wait_for_selector(":text('Переписка сохранена')")
        assert pg.input_value("#sInput") == "Продолжим?"                                     # текст не потерян
        # рецензия 17.12: пока чат просыпается, человек пишет дальше или открывает другой чат
        hold, sent = [], []
        pg.route("**/api/revive", lambda r: hold.append(r))
        pg.route("**/api/send", lambda r: (sent.append(r.request.post_data_json), r.fulfill(json={"ok": True})))
        pg.evaluate("void sSend()")
        pg.fill("#sInput", "и ещё одно")
        until(pg, hold)
        hold.pop().fulfill(status=400, json={"error": "не вышло"})
        pg.wait_for_function("document.querySelector('#sInput').value.includes('Продолжим?')")
        assert pg.input_value("#sInput") == "Продолжим?\n\nи ещё одно"                      # оба текста на месте
        pg.fill("#sInput", "Это — первому чату")
        pg.evaluate("void sSend()")
        until(pg, hold)
        pg.evaluate("sPick('@1')")                                                           # открыли другой чат
        next(x for x in wins.wins if x["id"] == wid).update(stopped=False, cmd="claude", harness="claude")
        hold.pop().fulfill(json={"id": wid})
        until(pg, sent)
        assert [(x["w"], x["text"]) for x in sent] == [(wid, "Это — первому чату")] and not pg.input_value("#sInput")
        br.close()
