"""Режим «Фокус» (задача 41): ссылка на одну сессию, привязка устройства, всё остальное API — 403, «Завершить» гасит
ссылку, «Отозвать», срок, ссылка не в адресе запроса (после «#»)."""

import contextlib
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from gas_pult import focus, webapp, webauth
from gas_pult.config import Config

W1 = {"id": "@1", "name": "shop", "path": "/srv/shop", "cmd": "claude", "sid": "chat-shop", "tm": "100"}
W2 = {"id": "@2", "name": "other", "path": "/srv/other", "cmd": "claude", "sid": "chat-other", "tm": "100"}


def test_store_binds_first_device_and_keeps_only_hashes(tmp_path, stored):
    f = focus.Focus(tmp_path / "focus.json")
    link = f.new(W1, by=1)
    raw = stored.text(tmp_path / "focus.json")
    assert link["token"] not in raw and stored.mode(tmp_path / "focus.json") == 0o600
    cookie, rec = f.open(link["token"], "", "iPhone · Safari")
    assert rec["w"] == "@1" and cookie.split(".")[1] not in stored.text(tmp_path / "focus.json")
    assert f.open(link["token"], cookie)[0] == cookie                       # то же устройство — снова можно
    c2, _ = f.open(link["token"], "", "Telegram")                            # 20.11: ещё два устройства того же
    c3, _ = f.open(link["token"], "", "Chrome")                              # человека — можно
    assert len({cookie, c2, c3}) == 3 and f.by_cookie(c2)["w"] == "@1" and f.by_cookie(cookie)["w"] == "@1"
    with pytest.raises(focus.Gone, match=f"на {focus.FOCUS_MAX} устройствах"):
        f.open(link["token"], "")                                           # четвёртое — нет
    with pytest.raises(focus.Gone):
        f.by_cookie(link["id"] + ".чужой")
    assert f.by_cookie(cookie)["w"] == "@1"
    assert f.listing()[0]["device"] == "Chrome" and "h" not in f.listing()[0]          # последнее открывшее


def test_recipient_bound_space_requires_fresh_second_factor_and_keeps_scope(tmp_path, stored):
    f = focus.Focus(tmp_path / "focus.json")
    addr = "Guest@example.test"
    space = {**W1, "space": "sandbox"}
    a = f.new(space, 1, mode=focus.SPACE, rights="read", recipient=addr)
    b = f.new(space, 1, mode=focus.SPACE, recipient=addr)
    now = time.time()
    for proof in (None, focus.RecipientProof(a["id"], "other@example.test", "webauthn", now),
                  focus.RecipientProof(b["id"], addr, "webauthn", now),
                  focus.RecipientProof(a["id"], addr, "email", now),
                  focus.RecipientProof(a["id"], addr, "webauthn", now - focus.PROOF_TTL - 1)):
        with pytest.raises(focus.Gone) as exc:
            f.open(a["token"], "", proof=proof)
        assert exc.value.why == "identity"
    assert addr not in stored.text(tmp_path / "focus.json")
    proof = focus.RecipientProof(a["id"], addr, "webauthn", now)
    cookie, rec = f.open(a["token"], "", proof=proof)
    assert rec["space"] == "sandbox" and rec["rights"] == "read"
    assert f.open(a["token"], cookie)[0] == cookie
    with pytest.raises(focus.Gone):
        f.open(b["token"], cookie, proof=proof)
    f.revoke(a["id"])
    with pytest.raises(focus.Gone):
        f.open(a["token"], cookie, proof=proof)
    with pytest.raises(focus.Gone):
        f.by_cookie(cookie)


def test_protected_invite_cannot_target_owner_or_non_client_link(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    for mode, audience in (("", "client"), (focus.DEMO, "client"), (focus.SPACE, "self")):
        with pytest.raises(ValueError):
            f.new(W1, 1, mode=mode, audience=audience, recipient="guest@example.test")


def test_store_ends_moves_revokes_and_expires(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    a, b = f.new(W1, 1), f.new(W2, 1)
    ca, _ = f.open(a["token"], "")
    cb, _ = f.open(b["token"], "")
    assert f.move("@1", "@7") == 1 and f.by_cookie(ca)["w"] == "@7"          # перезапуск с другой моделью
    assert f.end_window("@7") == 1
    with pytest.raises(focus.Gone, match="Чат завершён"):
        f.by_cookie(ca)
    assert f.revoke(b["id"]) and not f.listing()
    with pytest.raises(focus.Gone, match="отозвал"):
        f.by_cookie(cb)
    old = f.new(W1, 1, ttl=-1)
    with pytest.raises(focus.Gone, match="Срок"):
        f.open(old["token"], "")
    assert focus.TTL == 7 * 86400


class Wins:
    """Окна tmux для панели: только то, что нужно фокусу."""
    def __init__(self):
        self.w = {"@1": dict(W1), "@2": dict(W2)}

    def window(self, wid):
        return self.w.get(str(wid))

    def windows(self):
        return list(self.w.values())

    def set_focus(self, wid, rid):
        self.w[wid]["focus"] = rid

    @contextlib.contextmanager
    def scope(self, slug):
        yield

    all_spaces = contextlib.nullcontext


@pytest.fixture
def server(monkeypatch):
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    p.people.accept(1)
    p.people.set_country(1, chosen="NL")
    wins = Wins()
    monkeypatch.setattr(p, "tmux", wins)
    monkeypatch.setattr(p, "window", lambda wid: wins.window(wid))
    monkeypatch.setattr(p, "sessions",
                        lambda pool=None, who=None, only=None: [{"id": w["id"], "name": w["name"]}
                                                                for w in wins.windows()])
    sent, closed, tg = [], [], []
    monkeypatch.setattr(p, "send", lambda w, text, mid="": sent.append((w["id"], text)) or False)
    monkeypatch.setattr(p, "check", lambda profile, uid: None)

    def close_ex(w):
        closed.append(w["id"])
        wins.w.pop(w["id"], None)
        return {"result": "закрыто", "draft": ""}
    monkeypatch.setattr(p, "close_ex", close_ex)
    monkeypatch.setattr(p.pult, "api", lambda method, **kw: tg.append((method, kw)) or {})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.handler(p))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield {"p": p, "base": base, "tok": p.auth.issue(1), "wins": wins, "sent": sent, "closed": closed, "tg": tg}
    srv.shutdown()


def call(base, path, body=None, cookie="", headers=None, raw=False):
    req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type": "application/json", "Cookie": cookie, **(headers or {})})
    try:
        with urllib.request.urlopen(req) as r:
            data = r.read()
            return r.status, (data if raw else json.loads(data)), r.headers.get("Set-Cookie", "")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), ""


FX = {focus.HEADER: "1"}


def owner(s):
    return f"{webauth.COOKIE}={s['tok']}"


def open_link(s, wid="@1"):
    code, d, _ = call(s["base"], "/api/focus/new", {"w": wid, "base": s["base"]}, owner(s))
    assert code == 200, d
    token = d["url"].split("#focus=")[1]
    code, r, setc = call(s["base"], "/api/focus/open", {"token": token, "privacy": True}, "", FX)
    assert code == 200 and r["ok"], r
    return d, token, setc.split(";")[0]


def test_link_is_fragment_and_cookie_is_strict(server):
    d, token, cookie = open_link(server)
    assert d["url"] == f"{server['base']}/#focus={token}"        # токен после «#»: не уходит на сервер и в журналы
    assert cookie.startswith(focus.COOKIE + "=")
    _, _, setc = call(server["base"], "/api/focus/open", {"token": token, "privacy": True}, cookie, FX)
    for attr in ("HttpOnly", "Secure", "SameSite=Strict", "Path=/"):
        assert attr in setc
    for _ in range(focus.FOCUS_MAX - 1):                                     # ещё два устройства — можно
        assert call(server["base"], "/api/focus/open", {"token": token, "privacy": True}, "", FX)[0] == 200
    code, r, _ = call(server["base"], "/api/focus/open", {"token": token, "privacy": True}, "", FX)   # четвёртое — нет
    assert code == 410 and r["code"] == "focus_gone" and "устройствах" in r["error"]


def test_focus_sees_only_its_session(server):
    s = server
    _, _, cookie = open_link(s)
    code, d, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200 and [x["id"] for x in d["sessions"]] == ["@1"]
    code, d, _ = call(s["base"], "/api/meta", None, cookie, FX)
    assert code == 200 and d["focus"]["w"] == "@1" and d["via"] == "focus" and d["projects"] == []
    code, _, _ = call(s["base"], "/api/send", {"w": "@1", "text": "привет"}, cookie, FX)
    assert code == 200 and s["sent"] == [("@1", focus.guest_note("shop") + "\n\nпривет")]   # 23.11: пометка агенту
    for path, body in (("/api/send", {"w": "@2", "text": "x"}), ("/api/key", {"w": "@2", "key": "Enter"}),
                       ("/api/new", {"i": 0}), ("/api/people", None), ("/api/focus/list", None),
                       ("/api/rename", {"w": "@2", "name": "x"}), ("/api/active", {"w": "@1"}),
                       ("/api/keys", {"provider": "x", "key": "y"}), ("/api/mcp/add", {"preset": "http"})):
        code, r, _ = call(s["base"], path, body, cookie, FX)
        assert code == 403 and r["code"] == "focus_scope", (path, code, r)
    code, r, _ = call(s["base"], "/api/history?w=@2", None, cookie, FX)
    assert code == 403
    # без заголовка фокуса cookie фокуса ничего не открывает — тоже 403, не вход
    code, r, _ = call(s["base"], "/api/sessions", None, cookie)
    assert code == 403 and r["code"] == "focus_scope"
    assert [(w, focus.guest_unmark(t)) for w, t in s["sent"]] == [("@1", "привет")]


RUN_PATHS = (("/api/run", {"w": "@1", "i": 0, "sha": "x"}), ("/api/run/term", {"w": "@1", "i": 0, "sha": "x"}),
             ("/api/commands/run", {"id": "x"}), ("/api/commands/term", {"id": "x"}),
             ("/api/term/type", {"w": "@1", "text": "ls"}), ("/api/tty/type", {"w": "@1", "text": "ls"}))


def test_focus_never_runs_commands_on_server(server, monkeypatch):
    """Решение владельца 10.11: «Выполнить» из фокуса убрано — ни по ссылке на сессию, ни на проект, даже в своём."""
    assert not (webapp.FOCUS_POST | webapp.FOCUS_PROJ_POST) & (webapp.CONFIRM | set(webapp.TERM))
    s = server
    ran = []
    monkeypatch.setattr(s["p"], "run", lambda *a, **k: ran.append(a) or {})
    _, _, cookie = open_link(s)
    proj_server(s, monkeypatch)
    _, pcookie = proj_link(s)
    for c in (cookie, pcookie):
        for path, body in RUN_PATHS:
            code, r, _ = call(s["base"], path, body, c, FX)
            assert code == 403 and r["code"] == "focus_scope", (path, code, r)
    assert ran == []


def test_owner_cookie_does_not_widen_focus(server):
    s = server
    _, _, cookie = open_link(s)
    both = cookie + "; " + owner(s)                    # в том же браузере владелец вошёл в пульт
    code, _, _ = call(s["base"], "/api/people", None, both, FX)
    assert code == 403
    code, d, _ = call(s["base"], "/api/sessions", None, both)       # без заголовка — обычный пульт владельца
    assert code == 200 and len(d["sessions"]) == 2


def test_close_in_focus_ends_link(server):
    s = server
    _, _, cookie = open_link(s)
    code, d, _ = call(s["base"], "/api/close", {"w": "@1"}, cookie, FX)
    assert code == 200 and d["result"] == "закрыто" and s["closed"] == ["@1"]
    code, r, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 410 and r["code"] == "focus_gone" and "Чат завершён" in r["error"]


def test_close_from_panel_or_window_gone_ends_link(server, monkeypatch):
    s = server
    _, _, c1 = open_link(s, "@1")
    _, _, c2 = open_link(s, "@2")
    code, d, _ = call(s["base"], "/api/close", {"w": "@1"}, owner(s))             # владелец завершил в пульте
    assert code == 200 and d["result"] == "закрыто"
    assert call(s["base"], "/api/sessions", None, c1, FX)[0] == 410
    s["wins"].w.pop("@2")                                                          # окно пропало (убили в tmux)
    code, r, _ = call(s["base"], "/api/sessions", None, c2, FX)
    assert code == 503 and r["code"] == "focus_wait"            # сначала — как при перезапуске: ссылка жива
    monkeypatch.setattr(focus, "GRACE", 0)                       # окна нет дольше GRACE — сессия завершена
    code, r, _ = call(s["base"], "/api/sessions", None, c2, FX)
    assert code == 410 and "Чат завершён" in r["error"]
    assert not s["p"].focus.listing()


def test_restart_keeps_link_on_same_chat(server):
    s = server
    _, _, cookie = open_link(s)
    s["wins"].w["@5"] = {**s["wins"].w.pop("@1"), "id": "@5"}                      # перезапуск: новое окно, тот же чат
    code, d, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200 and [x["id"] for x in d["sessions"]] == ["@5"]
    assert call(s["base"], "/api/send", {"w": "@5", "text": "x"}, cookie, FX)[0] == 200


def test_link_never_shows_another_chat_of_the_folder(server):
    """В папке два чата, ссылка — на один. Он меняет модель: окна на миг нет — гость ждёт, а не попадает в другой чат
    владельца (было: видел его и мог туда писать; опыт 17.12). Потом — свой чат в новом окне, у другой модели."""
    s = server
    private = {**W1, "id": "@7", "name": "личное", "sid": "chat-private"}
    s["wins"].w["@7"] = private
    _, _, cookie = open_link(s)
    old = s["wins"].w.pop("@1")
    for path, body in (("/api/sessions", None), ("/api/history?w=@7", None), ("/api/send", {"w": "@7", "text": "x"})):
        code, r, _ = call(s["base"], path, body, cookie, FX)
        assert code == 503 and r["code"] == "focus_wait", (path, r)
    s["p"].projects.supersede("chat-shop", "chat-shop-on-kimi")                     # модель другая — чат тот же
    s["wins"].w["@8"] = {**old, "id": "@8", "sid": "chat-shop-on-kimi"}
    code, d, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200 and [x["id"] for x in d["sessions"]] == ["@8"]
    assert call(s["base"], "/api/send", {"w": "@7", "text": "x"}, cookie, FX)[0] == 403 and not s["sent"]


def test_long_switch_does_not_end_the_link(server, monkeypatch):
    """Длинный чат меняет модель дольше полуминуты: ссылка ждёт, пока сервер его переключает, а не гаснет насовсем."""
    s = server
    _, _, cookie = open_link(s)
    w = s["wins"].w.pop("@1")
    monkeypatch.setattr(s["p"].pult, "moving", lambda: [w])
    monkeypatch.setattr(focus, "GRACE", -1)
    assert call(s["base"], "/api/sessions", None, cookie, FX)[0] == 503 and s["p"].focus.listing()
    monkeypatch.setattr(s["p"].pult, "moving", list)
    assert call(s["base"], "/api/sessions", None, cookie, FX)[0] == 410 and not s["p"].focus.listing()


def test_window_numbers_start_over_after_tmux_restart(server):
    """Сервер перезагрузили: окна открыты заново, номер окна гостя теперь у другого чата той же папки."""
    s = server
    _, _, cookie = open_link(s)
    s["wins"].w = {"@1": {**W1, "sid": "chat-private", "tm": "200"}, "@2": {**W1, "id": "@2", "tm": "200"}}
    code, d, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200 and [x["id"] for x in d["sessions"]] == ["@2"]
    s["wins"].w = {"@1": {**W1, "sid": "chat-private", "tm": "300"}}               # чат гостя не открыт — ждём
    assert call(s["base"], "/api/sessions", None, cookie, FX)[0] == 503


def test_old_link_without_marks_trusts_only_the_same_tmux(server):
    """Ссылка выдана до правки: разговора и метки tmux в записи нет. Tmux тот же — окно её; запущен позже ссылки — номер
    окна мог достаться другому чату, и гость его не видит."""
    s = server
    _, _, cookie = open_link(s)
    rid = s["p"].focus.listing()[0]["id"]
    s["p"].focus.know(rid, {"sid": "", "tm": ""})
    s["wins"].w["@1"]["tm"] = str(int(time.time()) + 60)
    assert call(s["base"], "/api/sessions", None, cookie, FX)[0] == 503
    s["wins"].w["@1"]["tm"] = "100"
    assert [x["id"] for x in call(s["base"], "/api/sessions", None, cookie, FX)[1]["sessions"]] == ["@1"]
    assert s["p"].focus._load()[rid]["sid"] == "chat-shop"                         # запомнила — дальше по номеру чата


def test_new_talk_in_the_same_window_stays_with_the_guest(server):
    """Гость начал разговор заново (/clear) — окно то же; после перезапуска ссылка идёт уже за новым разговором."""
    s = server
    _, _, cookie = open_link(s)
    s["wins"].w["@1"]["sid"] = "chat-shop-2"
    assert call(s["base"], "/api/sessions", None, cookie, FX)[0] == 200
    s["wins"].w = {"@3": {**W1, "id": "@3", "sid": "chat-shop-2", "tm": "200"}}
    assert [x["id"] for x in call(s["base"], "/api/sessions", None, cookie, FX)[1]["sessions"]] == ["@3"]


def test_restart_gap_keeps_link(server):
    """Перезапуск закрывает окно раньше, чем открывает новое (вживую — секунды): опрос страницы в этот промежуток
    не гасит ссылку (было: 410 «Чат завершён» посреди смены модели), а после — ссылка уже на новом окне."""
    s = server
    _, _, cookie = open_link(s)
    w = s["wins"].w.pop("@1")                                                      # старое окно закрыто, нового нет
    code, r, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 503 and r["code"] == "focus_wait"
    assert call(s["base"], "/api/history?w=@1", None, cookie, FX)[0] == 503
    assert s["p"].focus.listing()                                                  # ссылка жива
    s["wins"].w["@6"] = {**w, "id": "@6"}                                          # новое окно той же папки
    code, d, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200 and [x["id"] for x in d["sessions"]] == ["@6"]
    assert not s["p"].focus_gap


def test_gone_link_open_is_one_response(server):
    """Погасшая ссылка — ровно один ответ 410 (было: 410, а следом в то же соединение — ещё «200 null»)."""
    import socket
    s = server
    host, port = s["base"].removeprefix("http://").split(":")
    body = json.dumps({"token": "x" * 40}).encode()
    with socket.create_connection((host, int(port))) as c:
        c.sendall(b"POST /api/focus/open HTTP/1.0\r\nContent-Type: application/json\r\nX-Gp-Focus: 1\r\n"
                  b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        raw = b""
        while chunk := c.recv(65536):
            raw += chunk
    assert raw.startswith(b"HTTP/1.0 410") and raw.count(b"HTTP/1.") == 1, raw


def test_owner_list_revoke_qr_and_send_to_telegram(server):
    s = server
    d, token, cookie = open_link(s)
    code, r, _ = call(s["base"], "/api/focus/list", None, owner(s))
    assert code == 200 and r["links"][0]["name"] == "shop" and token not in json.dumps(r)
    code, png, _ = call(s["base"], "/api/focus/qr", {"url": d["url"]}, owner(s), raw=True)
    assert code == 200 and png[:4] == b"\x89PNG"
    code, _, _ = call(s["base"], "/api/focus/send", {"url": d["url"]}, owner(s))
    method, kw = s["tg"][-1]
    assert code == 200 and method == "sendMessage" and kw["chat_id"] == 1 and d["url"] in kw["text"]
    buttons = [b for row in kw["reply_markup"]["inline_keyboard"] for b in row]
    assert {"url": d["url"]} == {"url": buttons[0]["url"]} and buttons[1]["web_app"]["url"] == d["url"]
    code, r, _ = call(s["base"], "/api/focus/revoke", {"id": d["id"]}, owner(s))
    assert code == 200 and r["ok"] and r["links"] == []
    code, r, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 410 and "отозвал" in r["error"]
    code, r, _ = call(s["base"], "/api/focus/send", {"url": d["url"]}, owner(s))   # погасшую — не шлём
    assert code == 404


def test_only_owner_issues_links(server):
    s = server
    # с 19.12 ссылку на своё окно/проект выпускает и человек (свои — tests/test_own_focus_links.py); владельцу остались
    # «Просят доступ», «Браузер», «Новые окна папки» и «Без срока»
    assert {"/api/focus/asks", "/api/focus/browser", "/api/focus/auto", "/api/focus/forever"} <= webapp.OWNER_ONLY
    assert not {"/api/focus/new", "/api/focus/list", "/api/focus/revoke"} & webapp.OWNER_ONLY
    code, _, _ = call(s["base"], "/api/focus/new", {"w": "@1", "base": s["base"]})
    assert code == 401


def test_expired_link(server, monkeypatch):
    s = server
    _, _, cookie = open_link(s)
    real = time.time
    monkeypatch.setattr(focus.time, "time", lambda: real() + focus.TTL + 5)
    code, _r, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200                                    # то же устройство: вышедший срок продлевается сам (T359)
    assert s["p"].focus.by_cookie(cookie.split("=", 1)[1])["exp"] > time.time() + 29 * 86400
    assert call(s["base"], "/api/sessions", None, "", FX)[0] in (401, 403, 410)   # без cookie срок не помогает


def test_e2e_focus_in_browser():
    import importlib.util
    import shutil
    from functools import partial
    from http.server import SimpleHTTPRequestHandler
    from pathlib import Path

    pytest.importorskip("playwright.sync_api")
    if not shutil.which("google-chrome") and not shutil.which("chrome"):
        pytest.skip("нет Chrome для Playwright")
    web = Path(webapp.__file__).resolve().parent / "web"
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(web)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    e2e = Path(__file__).resolve().parent / "e2e" / "focus_demo.py"
    spec = importlib.util.spec_from_file_location("focus_demo", e2e)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        mod.run(f"http://127.0.0.1:{srv.server_address[1]}/?demo&dev")
    finally:
        srv.shutdown()


def test_e2e_focus_live():
    """Сценарий вживую (tests/e2e/focus_live.py): своя панель, свой tmux, два браузера; без Chrome/tmux — пропуск."""
    import importlib.util
    import shutil
    from pathlib import Path

    pytest.importorskip("playwright.sync_api")
    if not (shutil.which("google-chrome") or shutil.which("chrome")) or not shutil.which("tmux"):
        pytest.skip("нет Chrome или tmux для проверки вживую")
    e2e = Path(__file__).resolve().parent / "e2e" / "focus_live.py"
    spec = importlib.util.spec_from_file_location("focus_live", e2e)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert len(mod.run()) == 7


# ---------- фокус на проект: все его сессии, новая сессия в нём, остальное — 403 ----------
def proj_server(s, monkeypatch):
    """Два проекта: «shop» (окна @1 и новые) и «other» (окно @2); проект окна — по папке."""
    p, wins = s["p"], s["wins"]
    data = {"projects": {"p-shop": {"id": "p-shop", "name": "Магазин", "path": "/srv/shop"},
                         "p-other": {"id": "p-other", "name": "Другое", "path": "/srv/other"}}, "sessions": {}}
    monkeypatch.setattr(p, "project_data", lambda wins=None: data)
    of = {"/srv/shop": "p-shop", "/srv/other": "p-other"}
    monkeypatch.setattr(p, "project_of", lambda d, w: of.get(w.get("path"), ""))
    monkeypatch.setattr(p, "sessions", lambda pool=None, who=None, only=None: [
        {"id": w["id"], "name": w["name"], "project": of.get(w["path"], "")} for w in wins.windows()])
    made = []

    def project_session(pid, profile="", person=None, uid=None, model="", mcp_off=None, effort="", guest=False,
                        focus_rec=None):
        wid = f"@{len(wins.w) + 1}"
        wins.w[wid] = {"id": wid, "name": "shop-2", "path": data["projects"][pid]["path"], "cmd": "claude"}
        made.append((pid, wid))
        return {"id": wid, "project": pid, "sid": f"sid-{wid[1:]}"}
    monkeypatch.setattr(p, "project_session", project_session)
    monkeypatch.setattr(p, "project_info", lambda pid, who="owner": {"id": pid, "name": data["projects"][pid]["name"]})
    done = ["owner-old", "sid-3"]                        # завершённые журналы проекта: чат владельца и чат ссылки

    def project_chats(pid, q="", before=None, person=None, only=None):
        return {"chats": [{"sid": x} for x in done if only is None or x in only], "more": False}
    monkeypatch.setattr(p, "project_chats", project_chats)
    monkeypatch.setattr(p, "project_history", lambda pid, sid, before=None: {"items": [], "sid": sid})
    monkeypatch.setattr(p, "project_resume", lambda pid, sid, person=None, uid=None, guest=False, focus_rec=None:
                        {"id": "@9", "sid": sid, "guest": guest})
    return data, made


def proj_link(s, pid="p-shop"):
    code, d, _ = call(s["base"], "/api/focus/new", {"base": s["base"], "proj": pid}, owner(s))
    assert code == 200 and d["proj"] == pid and d["name"] == "Магазин", d
    code, _, setc = call(s["base"], "/api/focus/open", {"token": d["url"].split("#focus=")[1], "privacy": True}, "", FX)
    assert code == 200
    return d, setc.split(";")[0]


def test_project_link_sees_its_project_only(server, monkeypatch):
    s = server
    data, made = proj_server(s, monkeypatch)
    d, cookie = proj_link(s)
    code, m, _ = call(s["base"], "/api/meta", None, cookie, FX)
    assert code == 200 and m["focus"]["proj"] == "p-shop" and m["focus"]["exp"] >= d["exp"] and m["focus"]["w"] == ""
    code, r, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert r["sessions"] == []                          # окно владельца в папке проекта (@1) по ссылке не видно (25.11)
    for path, body in (("/api/history?w=@1", None), ("/api/send", {"w": "@1", "text": "x"})):
        assert call(s["base"], path, body, cookie, FX)[0] == 403, path
    assert call(s["base"], "/api/project?id=p-shop", None, cookie, FX)[0] == 200
    assert call(s["base"], "/api/project/sessions?id=p-shop", None, cookie, FX)[0] == 200   # завершённые чаты
    # новая сессия в проекте — и она сразу доступна
    code, r, _ = call(s["base"], "/api/project/session", {"id": "p-shop"}, cookie, FX)
    assert code == 200 and made == [("p-shop", r["id"])]
    assert call(s["base"], "/api/send", {"w": r["id"], "text": "привет"}, cookie, FX)[0] == 200
    code, ss, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert [x["id"] for x in ss["sessions"]] == [r["id"]]                            # только открытое по ссылке
    # чужой проект и его окно — 403; общий список проектов, люди, новая папка — 403
    for path, body in (("/api/project?id=p-other", None), ("/api/project/sessions?id=p-other", None),
                       ("/api/project/session", {"id": "p-other"}),
                       ("/api/project/resume", {"id": "p-other", "sid": "x"}),
                       ("/api/send", {"w": "@2", "text": "x"}), ("/api/history?w=@2", None), ("/api/projects", None),
                       ("/api/people", None), ("/api/new", {"i": 0}), ("/api/focus/list", None),
                       ("/api/project/chat", {"id": "p-shop", "sid": "x", "hidden": True})):
        code, r2, _ = call(s["base"], path, body, cookie, FX)
        assert code == 403 and r2.get("code") == "focus_scope", (path, code, r2)
    assert made == [("p-shop", r["id"])]                                            # в чужом проекте ничего не создано
    # «Завершить» своё окно проекта — ссылка на проект живёт; окно владельца — нельзя
    assert call(s["base"], "/api/close", {"w": "@1"}, cookie, FX)[0] == 403
    code, c, _ = call(s["base"], "/api/close", {"w": r["id"]}, cookie, FX)
    assert code == 200 and c["result"] == "закрыто" and s["closed"] == [r["id"]]
    code, ss, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200
    assert call(s["base"], "/api/close", {"w": "@2"}, cookie, FX)[0] == 403          # окно другого проекта — нет
    # проект удалили из списка — ссылка гаснет
    data["projects"].pop("p-shop")
    code, r3, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 410 and "Проект" in r3["error"]


def test_guest_is_told_only_about_own_chats_moving(server, monkeypatch):
    s = server
    proj_server(s, monkeypatch)
    d, cookie = proj_link(s)
    mine = {**W1, "id": "@8", "focus": d["id"]}
    monkeypatch.setattr(s["p"].pult, "moving", lambda: [dict(W1), dict(W2), mine])
    assert call(s["base"], "/api/sessions", None, cookie, FX)[1]["moving"] == ["@8"]
    assert call(s["base"], "/api/sessions", None, owner(s))[1]["moving"] == ["@1", "@2", "@8"]


def test_project_link_finished_chats_only_its_own(server, monkeypatch):
    """Штаб 25.11 (GemoGuide): по ссылке на проект — завершённые чаты, начатые по ней; чаты владельца в той же папке
    (его серверы, почта, задачи) — не видны, не читаются и не продолжаются."""
    s = server
    proj_server(s, monkeypatch)
    _, cookie = proj_link(s)
    code, r, _ = call(s["base"], "/api/project/sessions?id=p-shop", None, cookie, FX)
    assert code == 200 and r["chats"] == []                                         # до первого чата — пусто
    for path, body in (("/api/project/history?id=p-shop&sid=owner-old", None),
                       ("/api/project/resume", {"id": "p-shop", "sid": "owner-old"})):
        code, r2, _ = call(s["base"], path, body, cookie, FX)
        assert code == 403 and r2.get("code") == "focus_scope", (path, code, r2)
    code, n, _ = call(s["base"], "/api/project/session", {"id": "p-shop"}, cookie, FX)   # новый чат по ссылке
    assert code == 200 and n["sid"] == "sid-3"
    code, r, _ = call(s["base"], "/api/project/sessions?id=p-shop", None, cookie, FX)
    assert [c["sid"] for c in r["chats"]] == ["sid-3"]                               # свой — виден, чужой — нет
    assert call(s["base"], "/api/project/history?id=p-shop&sid=sid-3", None, cookie, FX)[0] == 200
    code, rr, _ = call(s["base"], "/api/project/resume", {"id": "p-shop", "sid": "sid-3"}, cookie, FX)
    assert code == 200 and rr["sid"] == "sid-3" and rr["guest"] is True              # окно — гостя, не владельца
    code, r, _ = call(s["base"], "/api/project/sessions?id=p-shop", None, owner(s))   # владелец видит всё
    assert [c["sid"] for c in r["chats"]] == ["owner-old", "sid-3"]


def test_store_add_chat(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    rid = f.new({"id": "", "path": "/p", "name": "p"}, 1, proj="p")["id"]
    assert f.add_chat(rid, "a") is True and f.add_chat(rid, "a") is False and f.add_chat(rid, "") is False
    assert f.add_chat("нет", "b") is False
    assert focus.Focus.chats(f._load()[rid]) == {"a"}


def test_session_link_cannot_open_project(server, monkeypatch):
    """Старая ссылка на одну сессию — как раньше: проект и другие окна проекта закрыты."""
    s = server
    proj_server(s, monkeypatch)
    s["wins"].w["@3"] = {"id": "@3", "name": "shop-3", "path": "/srv/shop", "cmd": "claude"}
    _, _, cookie = open_link(s)
    for path, body in (("/api/project?id=p-shop", None), ("/api/project/session", {"id": "p-shop"}),
                       ("/api/send", {"w": "@3", "text": "x"})):
        code, r, _ = call(s["base"], path, body, cookie, FX)
        assert code == 403 and r["code"] == "focus_scope", (path, code, r)
    code, r, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert [x["id"] for x in r["sessions"]] == ["@1"]
    code, m, _ = call(s["base"], "/api/meta", None, cookie, FX)
    assert m["focus"]["proj"] is None and m["focus"]["w"] == "@1"


def test_project_link_owner_only_and_unknown_project(server, monkeypatch):
    s = server
    proj_server(s, monkeypatch)
    assert call(s["base"], "/api/focus/new", {"base": s["base"], "proj": "p-nope"}, owner(s))[0] == 404
    _, cookie = proj_link(s)
    assert call(s["base"], "/api/focus/new", {"base": s["base"], "proj": "p-shop"}, cookie, FX)[0] == 403
    links = call(s["base"], "/api/focus/list", None, owner(s))[1]["links"]
    assert links[0]["proj"] == "p-shop" and links[0]["name"] == "Магазин"


def test_store_project_link_survives_window_end(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    link = f.new({"id": "", "path": "/srv/shop", "name": "Магазин"}, 1, proj="p-shop")
    cookie, rec = f.open(link["token"], "")
    assert rec["proj"] == "p-shop" and rec["w"] == ""
    assert f.end_window("") == 0 and f.move("", "@9") == 0
    assert f.by_cookie(cookie)["proj"] == "p-shop"


def test_e2e_focus_project_live():
    """Фокус на проект вживую (tests/e2e/focus_project_live.py); без Chrome/tmux — пропуск."""
    import importlib.util
    import shutil
    import sys
    from pathlib import Path

    pytest.importorskip("playwright.sync_api")
    if not (shutil.which("google-chrome") or shutil.which("chrome")) or not shutil.which("tmux"):
        pytest.skip("нет Chrome или tmux для проверки вживую")
    e2e = Path(__file__).resolve().parent / "e2e" / "focus_project_live.py"
    sys.path.insert(0, str(e2e.parent))
    spec = importlib.util.spec_from_file_location("focus_project_live", e2e)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert len(mod.run()) == 6


# ---------- демо-ссылка: несколько устройств, только просмотр и выбор вариантов ----------
MENU = ["Какой вариант выбрать?", "❯ 1. Первый", "  2. Второй", "Enter to select · Esc to cancel"]


def demo_server(s, monkeypatch, screen):
    """Экран окна — из списка ``screen`` (меняется в тесте); выбор пункта — запись в ``picked``, вопрос закрывается."""
    p, picked = s["p"], []
    s["wins"].screen = lambda wid, n=40: list(screen)

    def select(w, text, n="", go=True):
        time.sleep(0.2)                                    # как настоящий выбор: стрелки и Enter не мгновенны
        picked.append((w["id"], n, go))
        if go:
            screen[:] = ["❯ "]
        return list(screen)
    monkeypatch.setattr(p, "select", select)
    monkeypatch.setattr(p, "key", lambda w, key: picked.append((w["id"], key, True)) or list(screen))
    return picked


def demo_link(s, wid="@1"):
    code, d, _ = call(s["base"], "/api/focus/new", {"w": wid, "base": s["base"], "mode": "demo"}, owner(s))
    assert code == 200 and d["mode"] == "demo", d
    return d, d["url"].split("#focus=")[1]


def demo_open(s, token, device=""):
    code, r, setc = call(s["base"], "/api/focus/open", {"token": token, "privacy": True}, device, FX)
    assert code == 200, r
    return setc.split(";")[0]


def test_store_demo_link_many_devices_limit_and_revoke(tmp_path, stored):
    f = focus.Focus(tmp_path / "focus.json")
    link = f.new(W1, 1, mode="demo")
    cookies = [f.open(link["token"], "", f"устройство {i}")[0] for i in range(focus.DEMO_MAX)]
    assert len(set(cookies)) == focus.DEMO_MAX and all(f.by_cookie(c)["w"] == "@1" for c in cookies)
    assert f.open(link["token"], cookies[0])[0] == cookies[0]           # то же устройство — его cookie, не новое
    with pytest.raises(focus.Gone, match="устройствах"):
        f.open(link["token"], "")                                        # больше DEMO_MAX — нет
    item = f.listing()[0]
    assert item["mode"] == "demo" and item["devices"] == focus.DEMO_MAX and item["opens"] == focus.DEMO_MAX
    raw = stored.text(tmp_path / "focus.json")
    assert link["token"] not in raw and all(c.split(".")[1] not in raw for c in cookies)
    assert f.revoke(link["id"])
    for c in cookies:
        with pytest.raises(focus.Gone, match="отозвал эту демо-ссылку"):
            f.by_cookie(c)
    plain = f.new(W1, 1)                                                 # обычная — до FOCUS_MAX (3) устройств
    for _ in range(focus.FOCUS_MAX):
        f.open(plain["token"], "")
    with pytest.raises(focus.Gone, match="устройствах"):
        f.open(plain["token"], "")
    assert "mode" not in f.listing()[0] and focus.TTL == 7 * 86400


def test_demo_link_two_devices_view_only(server, monkeypatch):
    s = server
    screen = ["❯ "]
    picked = demo_server(s, monkeypatch, screen)
    d, token = demo_link(s)
    a, b = demo_open(s, token), demo_open(s, token)
    assert a != b
    for c in (a, b):                                                     # оба видят сессию
        code, r, _ = call(s["base"], "/api/sessions", None, c, FX)
        assert code == 200 and [x["id"] for x in r["sessions"]] == ["@1"]
        code, m, _ = call(s["base"], "/api/meta", None, c, FX)
        assert m["focus"]["mode"] == "demo" and m["role"] == "viewer" and m["models"] == [] and m["keys"] == []
    for path, body in (("/api/send", {"w": "@1", "text": "привет"}), ("/api/upload", None),
                       ("/api/stt", None), ("/api/model", {"w": "@1", "name": "opus"}),
                       ("/api/effort", {"w": "@1", "level": "high"}), ("/api/restart", {"w": "@1"}),
                       ("/api/close", {"w": "@1"}), ("/api/command", {"w": "@1", "i": 0}),
                       ("/api/revive", {"w": "@1"}), ("/api/resend", {"w": "@1"}),
                       ("/api/repos/add", {"w": "@1", "repo": "x/y"}), ("/api/mcp", None),
                       ("/api/mcp/finish", {"w": "@1"}), ("/api/space/upload", None), ("/api/cmds", None),
                       ("/api/run", {"w": "@1", "i": 0, "sha": "x"}), ("/api/focus/new", {"w": "@1"}),
                       ("/api/key", {"w": "@1", "key": "Escape"}), ("/api/key", {"w": "@1", "key": "C-c"}),
                       ("/api/send", {"w": "@2", "text": "x"}), ("/api/history?w=@2", None)):
        code, r, _ = call(s["base"], path, body, a, FX)
        assert code == 403 and r.get("code") == "focus_scope", (path, code, r)
    assert s["sent"] == [] and s["closed"] == [] and picked == []
    # вопроса на экране нет — выбор и стрелки тоже 403
    code, r, _ = call(s["base"], "/api/select", {"w": "@1", "text": "", "n": "1"}, a, FX)
    assert code == 403 and r["code"] == "focus_scope" and picked == []
    assert call(s["base"], "/api/key", {"w": "@1", "key": "Down"}, a, FX)[0] == 403
    # вопрос есть — кнопка проходит
    screen[:] = MENU
    code, r, _ = call(s["base"], "/api/select", {"w": "@1", "text": "", "n": "1", "go": False}, b, FX)
    assert code == 200 and picked == [("@1", "1", False)]
    code, r, _ = call(s["base"], "/api/select", {"w": "@1", "text": "", "n": "1"}, b, FX)
    assert code == 200 and picked[-1] == ("@1", "1", True)
    # второе устройство жмёт после ответа — «уже ответили», в окно ничего не уходит
    code, r, _ = call(s["base"], "/api/select", {"w": "@1", "text": "", "n": "2"}, a, FX)
    assert code == 409 and r["code"] == "answered" and "Уже ответили" in r["error"] and len(picked) == 2
    # «Отозвать» гасит оба устройства
    assert call(s["base"], "/api/focus/revoke", {"id": d["id"]}, owner(s))[0] == 200
    for c in (a, b):
        code, r, _ = call(s["base"], "/api/sessions", None, c, FX)
        assert code == 410 and "отозвал" in r["error"]


def test_demo_link_guests_answer_at_once_first_wins(server, monkeypatch):
    s = server
    screen = list(MENU)
    picked = demo_server(s, monkeypatch, screen)
    _, token = demo_link(s)
    cookies = [demo_open(s, token) for _ in range(4)]
    out: list[int] = []

    def tap(c, n):
        out.append(call(s["base"], "/api/select", {"w": "@1", "text": "", "n": n}, c, FX)[0])
    ts = [threading.Thread(target=tap, args=(c, str(i % 2 + 1))) for i, c in enumerate(cookies)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(out) == [200, 409, 409, 409] and len(picked) == 1


def test_demo_link_owner_only_and_listing(server, monkeypatch):
    s = server
    demo_server(s, monkeypatch, ["❯ "])
    d, token = demo_link(s)
    a = demo_open(s, token)
    demo_open(s, token)
    assert call(s["base"], "/api/focus/new", {"w": "@1", "base": s["base"], "mode": "demo"}, a, FX)[0] == 403
    assert call(s["base"], "/api/focus/new", {"w": "@1", "base": s["base"], "mode": "x"}, owner(s))[0] == 400
    links = call(s["base"], "/api/focus/list", None, owner(s))[1]["links"]
    assert links[0]["mode"] == "demo" and links[0]["devices"] == 2
    # «Отправить себе» — текст о демо
    assert call(s["base"], "/api/focus/send", {"url": d["url"]}, owner(s))[0] == 200
    assert "Демо-ссылка" in s["tg"][-1][1]["text"] and "только просмотр" in s["tg"][-1][1]["text"]


def test_e2e_focus_demo_live():
    """Демо-ссылка вживую (tests/e2e/focus_demo_live.py); без Chrome/tmux — пропуск."""
    import importlib.util
    import shutil
    import sys
    from pathlib import Path

    pytest.importorskip("playwright.sync_api")
    if not (shutil.which("google-chrome") or shutil.which("chrome")) or not shutil.which("tmux"):
        pytest.skip("нет Chrome или tmux для проверки вживую")
    e2e = Path(__file__).resolve().parent / "e2e" / "focus_demo_live.py"
    sys.path.insert(0, str(e2e.parent))
    spec = importlib.util.spec_from_file_location("focus_demo_live", e2e)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert len(mod.run()) == 5


def test_focus_renames_own_session_demo_cannot(server, monkeypatch):
    """Владелец 19.11 (GAS-13 п.4): по фокус-ссылке можно переименовать свою сессию; чужую — нет; демо — 403."""
    s = server
    names = []
    monkeypatch.setattr(s["wins"], "rename", lambda wid, name: names.append((wid, name)) or name, raising=False)
    _, _, cookie = open_link(s)
    code, r, _ = call(s["base"], "/api/rename", {"w": "@1", "name": "Смета клиента"}, cookie, FX)
    assert code == 200 and r["name"] == "Смета клиента" and names == [("@1", "Смета клиента")]
    assert call(s["base"], "/api/rename", {"w": "@2", "name": "x"}, cookie, FX)[0] == 403
    _, token = demo_link(s)
    dc = demo_open(s, token)
    code, r, _ = call(s["base"], "/api/rename", {"w": "@1", "name": "y"}, dc, FX)
    assert code == 403 and r["code"] == "focus_scope" and names == [("@1", "Смета клиента")]


def test_focus_starters_without_owner_connectors(server, monkeypatch):
    """Бейджики в фокусе — только сценарии без почты и календаря владельца."""
    from gas_pult.connectors import calendar_mcp, mail_mcp
    s = server
    monkeypatch.setattr(mail_mcp, "boxes", lambda: ["x"])
    monkeypatch.setattr(calendar_mcp, "calendars", lambda: ["y"])
    _, _, cookie = open_link(s)
    code, d, _ = call(s["base"], "/api/starters", None, cookie, FX)
    ids = [x["id"] for x in d["starters"]]
    assert code == 200 and "day-plan" in ids and "mail" not in ids and "meeting" not in ids
    code, d, _ = call(s["base"], "/api/starter", {"id": "day-plan", "w": "@1"}, cookie, FX)
    assert code == 200 and d["prompt"].startswith("«План на день»")


def test_focus_ease_menu_in_page():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
    page = (root / "index.html").read_text(encoding="utf-8")
    assert 'data-act="ease" class="focus-only"' in page and 'part("ease")' in page
    ease = (root / "js/ease.js").read_text(encoding="utf-8")
    assert 'store("theme", m)' in ease and "renameSession" in ease and "!FOCUS_DEMO()" in ease


def test_focus_desktop_nav_and_chat_names():
    """Владелец 19.11: фокус на компьютере — та же раскладка (боковая панель, правая кнопка и «⋯»); служебное имя
    окна человеку не показывается — название чата; демо-ссылка — без панели."""
    from pathlib import Path
    page = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/index.html").read_text(encoding="utf-8")
    assert 'const navOn = () => (!FOCUS || meta?.focus?.mode !== "demo")' in page
    assert 'const split = () => (!FOCUS || meta?.focus?.mode !== "demo")' in page
    assert "const dn = (s) => s.name;" in page and "const named = (x) =>" in page   # имя — название по смыслу
    for use in ("<b>${esc(dn(s))}</b>", 'setText($("title"), dn(s))'):
        assert use in page, use
    assert 'if (FOCUS) return [{ label: "Переименовать"' in page and "body.focus #navMoreBtn" in page


def test_focus_media_only_from_link_folders(server, tmp_path, monkeypatch):
    """papasan 19.11: в фокусе картинки переписки не грузились (403). Теперь — только из папки чата или проекта
    ссылки и его папки на Диске; inbox пульта и чужие папки — нет."""
    s = server
    proj = tmp_path / "shop"
    (proj / "img").mkdir(parents=True)
    (proj / "img" / "a.png").write_bytes(b"\x89PNG\r\n\x1a\nx")
    other = tmp_path / "Pictures"
    other.mkdir()
    (other / "me.png").write_bytes(b"\x89PNG\r\n\x1a\ny")
    rec = {"path": str(proj)}
    monkeypatch.setattr(s["p"].cfg, "drive_folder", lambda path: None, raising=False)
    roots = s["p"].focus_roots(rec)
    assert roots == [str(proj.resolve())]
    ctype, data, _ = s["p"].media(str(proj / "img" / "a.png"), roots=roots)
    assert ctype == "image/png" and data.endswith(b"x")
    import pytest as _p
    with _p.raises(LookupError):
        s["p"].media(str(other / "me.png"), roots=roots)
    with _p.raises(LookupError):
        s["p"].media(str(proj / ".." / "Pictures" / "me.png"), roots=roots)
    assert "/api/media" in webapp.FOCUS_GET and "/api/media" in webapp.FOCUS_NO_W


def test_focus_rail_back_after_collapse():
    """Selivan 19.11: свернул панель в фокусе — после обновления полосы с ⇥ не было. Полоса в фокусе видна (кроме
    демо), без «Новый чат» и «Настройки»; панель свёрнута, а полосы нет — разворачиваем."""
    from pathlib import Path
    page = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/index.html").read_text(encoding="utf-8")
    assert "body.focus #rail," not in page and "body.focus-demo #rail" in page
    assert "body.focus #railNew, body.focus #railSettings" in page
    assert "if (sideMini && split() && !$(\"rail\").offsetWidth) setMini(false);" in page


def test_names_hide_window_names_and_status_titles():
    """Слепая проверка #334: название-статус не показывается нигде (title очищается), список фокус-ссылок — по
    названию чата, а не по имени окна."""
    from pathlib import Path
    page = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/index.html").read_text(encoding="utf-8")
    assert 'title: ok ? x.title : ""' in page and 'name: ok ? x.title : "Новый чат"' in page
    links = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/focuslinks.js").read_text(encoding="utf-8")
    assert 'if (!x.proj) x.name = sessions.find((y) => y.id === x.w)?.name || x.name || "Чат"' in links   # 21.11: часть


def test_window_owned_by_mark_list_or_adopted_chat(server, monkeypatch):
    """Штаб 25.11 («восстанови сессии в фокус-ссылках»): окно видно ссылке, если в метке её id (меток несколько —
    через пробел) или если его разговор владелец вернул ссылке (sids); чужое окно — по-прежнему нет."""
    s = server
    proj_server(s, monkeypatch)
    d, cookie = proj_link(s)
    rid = d["id"]
    s["wins"].w["@1"].update(focus="другая " + rid)                      # метка двух ссылок
    s["wins"].w["@3"] = {"id": "@3", "name": "shop-3", "path": "/srv/shop", "cmd": "claude", "sid": "old-chat"}
    s["wins"].w["@4"] = {"id": "@4", "name": "shop-4", "path": "/srv/shop", "cmd": "claude", "sid": "owner-chat"}
    assert s["p"].focus.add_chat(rid, "old-chat") is True              # вернули чат ссылке
    code, r, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200 and sorted(x["id"] for x in r["sessions"]) == ["@1", "@3"], r
    assert call(s["base"], "/api/history?w=@3", None, cookie, FX)[0] == 200
    assert call(s["base"], "/api/history?w=@4", None, cookie, FX)[0] == 403   # окно владельца — скрыто
    assert focus.Focus.owns_window({"id": "x"}, {"focus": "xy"}) is False      # «x» не совпадает с частью «xy»


def test_owner_link_sees_whole_project(server, monkeypatch):
    """Личная ссылка владельца (owner_link, штаб 25.11: ссылки владельца на штаб) — весь проект, как до #517: окна
    владельца, все завершённые чаты, история и «Продолжить». Без флага — только своё."""
    s = server
    proj_server(s, monkeypatch)
    d, cookie = proj_link(s)
    assert [x["id"] for x in call(s["base"], "/api/sessions", None, cookie, FX)[1]["sessions"]] == []
    data = s["p"].focus._load()
    data[d["id"]]["owner_link"] = True
    s["p"].focus._save(data)
    code, r, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200 and [x["id"] for x in r["sessions"]] == ["@1"]
    code, r, _ = call(s["base"], "/api/project/sessions?id=p-shop", None, cookie, FX)
    assert code == 200 and [c["sid"] for c in r["chats"]] == ["owner-old", "sid-3"]
    assert call(s["base"], "/api/project/history?id=p-shop&sid=owner-old", None, cookie, FX)[0] == 200
    assert call(s["base"], "/api/project?id=p-other", None, cookie, FX)[0] == 403     # чужой проект — всё равно нет


def test_owner_window_in_client_project_goes_to_its_links(server, monkeypatch):
    """Владелец 25.11: окно, которое владелец открывает в проекте клиента, не теряется для ссылки клиента — его
    разговор сразу в ссылке, окно помечено. Окно без разговора (оболочка) — не отдаём; ссылка владельца — не трогаем."""
    s = server
    proj_server(s, monkeypatch)
    d, cookie = proj_link(s)
    p = s["p"]
    monkeypatch.setattr(p.projects, "of_path", lambda data, path: "p-shop" if path.startswith("/srv/shop") else None)
    s["wins"].w["@7"] = {"id": "@7", "name": "shop-7", "path": "/srv/shop", "cmd": "claude", "sid": "owner-new"}
    assert p.focus_adopt_new("/srv/shop", "@7", "owner-new") == [d["id"]]
    assert "owner-new" in focus.Focus.chats(p.focus._load()[d["id"]]) and s["wins"].w["@7"]["focus"] == d["id"]
    code, r, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200 and "@7" in [x["id"] for x in r["sessions"]]
    assert p.focus_adopt_new("/srv/shop", "@8", "") == []                      # оболочка без разговора — нет
    assert p.focus_adopt_new("/srv/other", "@9", "x") == []                    # чужой проект — нет


def test_owner_window_hidden_when_auto_adopt_off(server, monkeypatch):
    """Флаг ссылки auto_adopt (владелец 25.11: по умолчанию вкл.): выключен — новое окно владельца человеку не видно."""
    s = server
    proj_server(s, monkeypatch)
    d, cookie = proj_link(s)
    p = s["p"]
    monkeypatch.setattr(p.projects, "of_path", lambda data, path: "p-shop" if path.startswith("/srv/shop") else None)
    assert next(x for x in p.focus.listing() if x["id"] == d["id"])["auto_adopt"] is True     # по умолчанию — вкл.
    code, r, _ = call(s["base"], "/api/focus/auto", {"id": d["id"], "on": False}, owner(s))
    assert code == 200 and r["ok"] is True
    assert call(s["base"], "/api/focus/auto", {"id": d["id"], "on": True}, cookie, FX)[0] == 403   # не по ссылке
    s["wins"].w["@7"] = {"id": "@7", "name": "shop-7", "path": "/srv/shop", "cmd": "claude", "sid": "owner-new"}
    assert p.focus_adopt_new("/srv/shop", "@7", "owner-new") == []
    code, r, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200 and "@7" not in [x["id"] for x in r["sessions"]]


def test_extend_keeps_history(tmp_path):
    """«Продлить» (владелец 30.11): та же ссылка и её чаты, новый срок; истёкшая видна в списке и продлевается,
    отозванную — нельзя. Раньше по истечении выпускали новую ссылку, и у человека «пропадали» чаты."""
    f = focus.Focus(tmp_path / "focus.json")
    rid = f.new({"id": "", "path": "/p", "name": "p"}, 1, proj="p")["id"]
    f.add_chat(rid, "чат-1")
    now = time.time()
    d = f._load()
    d[rid]["exp"] = now - 3600                                          # срок вышел час назад
    f._save(d)
    assert not focus.Focus.live(f._load()[rid])
    assert [x["id"] for x in f.listing()] == []                          # действующих нет
    old = [x for x in f.listing(expired=True) if x["id"] == rid]
    assert old and old[0]["expired"] is True                             # но истёкшую видно — её можно продлить
    r = f.extend(rid, 7, now=now)
    rec = f._load()[rid]
    assert r["exp"] == int(now + 7 * 86400) and focus.Focus.live(rec) and focus.Focus.chats(rec) == {"чат-1"}
    assert f.extend(rid, 1, now=now)["exp"] == int(now + 8 * 86400)     # действующей — прибавляется к сроку
    with pytest.raises(ValueError):
        f.extend(rid, 3)
    f.revoke(rid)
    with pytest.raises(LookupError):
        f.extend(rid, 7)                                                 # отозванную не продлить
    assert f.listing(expired=True) == []                                 # и в списке её нет


def test_extend_owner_only():
    from gas_pult import access
    assert "/api/focus/extend" not in access.OWNER_ONLY        # с 19.12 — своя ссылка человека (own_link), чужая — 404


def test_labeled_window_chat_survives_link_change(server, monkeypatch):
    """GemoGuide 17.12: окно видно ссылке по метке, потом перешло на новую сессию (ветка, /clear). Разговор окна должен
    попасть в ссылку и в реестр человека — иначе с концом этой ссылки чат пропадает, а новая ссылка его не наследует."""
    s = server
    proj_server(s, monkeypatch)
    d, cookie = proj_link(s)
    rid, branch = d["id"], "6f4c4809-d28c-4bd0-8ea1-7aee32e6a0b2"
    s["wins"].w["@5"] = {"id": "@5", "name": "shop-5", "path": "/srv/shop", "cmd": "claude", "sid": branch,
                         "focus": rid}                                    # видно только по метке
    assert branch not in focus.Focus.chats(s["p"].focus._load()[rid])
    code, r, _ = call(s["base"], "/api/sessions", None, cookie, FX)
    assert code == 200 and "@5" in [x["id"] for x in r["sessions"]]
    assert branch in focus.Focus.chats(s["p"].focus._load()[rid])           # записан в ссылку
    d2, _ = proj_link(s)                                                    # тому же человеку — новая ссылка
    assert branch in focus.Focus.chats(s["p"].focus._load()[d2["id"]])      # и чат с ним
    s["wins"].w["@6"] = {"id": "@6", "name": "shop-6", "path": "/srv/shop", "cmd": "claude",
                         "sid": "7f5e1d2a-0000-4000-8000-000000000006"}     # окно без метки — не наше
    call(s["base"], "/api/sessions", None, cookie, FX)
    assert "7f5e1d2a-0000-4000-8000-000000000006" not in focus.Focus.chats(s["p"].focus._load()[rid])
