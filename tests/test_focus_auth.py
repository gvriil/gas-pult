"""«Сохранить вход» по фокус-ссылке (владелец 12.12): почта или свой Telegram, потом тот же чат на новом устройстве
без ссылки. Это не вход в пульт: ни роли, ни прав сверх самой ссылки."""

import contextlib
import json
import re
import threading
import time
import urllib.error
import urllib.request

import pytest

from gas_pult import bot, focus, webapp, webauth
from gas_pult.botparts.screens import public
from gas_pult.config import Config

SMTP = {"host": "smtp.example.test", "user": "u@example.test", "password": "x", "from": "u@example.test"}
FX = {focus.HEADER: "1"}


class Wins:
    """Два окна tmux — без настоящего tmux."""

    def __init__(self):
        self.w = {"@1": {"id": "@1", "name": "shop", "path": "/tmp/shop"},
                  "@2": {"id": "@2", "name": "other", "path": "/tmp/other"}}

    def window(self, wid):
        if wid not in self.w:
            raise LookupError("нет окна")
        return self.w[wid]

    def windows(self):
        return list(self.w.values())

    scope = staticmethod(lambda slug=None: contextlib.nullcontext())
    all_spaces = contextlib.nullcontext


@pytest.fixture
def server(tmp_path, monkeypatch):
    p = webapp.Panel(Config(token="1:T", owners=[1], email=dict(SMTP)))
    p.people.accept(1)
    p.people.set_country(1, chosen="NL")
    wins = Wins()
    monkeypatch.setattr(p, "tmux", wins)
    monkeypatch.setattr(p, "window", wins.window)
    monkeypatch.setattr(p, "bot_username", lambda: "test_bot")
    outbox, tg = [], []
    p.email.background = False
    p.email.sender = lambda smtp, msg: outbox.append(msg)
    monkeypatch.setattr(p.pult, "broadcast", lambda text, **kw: tg.append(text))
    monkeypatch.setattr(p.pult, "api", lambda method, **kw: {})  # T688: кнопки меню нет, в Telegram не ходим
    srv = webapp.Server(("127.0.0.1", 0), webapp.handler(p))  # очередь 128, как в бою (24.12)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield {"p": p, "base": f"http://127.0.0.1:{srv.server_address[1]}", "tok": p.auth.issue(1), "outbox": outbox,
           "tg": tg}
    srv.shutdown()


def call(base, path, body=None, cookie="", headers=None):
    req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type": "application/json", "Cookie": cookie, **(headers or {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read()), r.headers.get("Set-Cookie", "").split(";")[0]
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), ""


def open_link(s, wid="@1"):
    code, d, _ = call(s["base"], "/api/focus/new", {"w": wid, "base": s["base"]}, f"{webauth.COOKIE}={s['tok']}")
    assert code == 200, d
    token = d["url"].split("#focus=")[1]
    code, r, cookie = call(s["base"], "/api/focus/open", {"token": token, "privacy": True}, "", FX)
    assert code == 200 and r["ok"], r
    return d["id"], cookie


def code_of(msg) -> str:
    return re.search(r"\b(\d{6})\b", msg.get_content()).group(1)


def test_email_saved_then_new_device_opens_the_same_chat(server):
    s, base = server, server["base"]
    rid, dev = open_link(s)
    assert call(base, "/api/focus/auth", None, dev, FX)[1] == {"email": True, "tg": True, "key": False, "saved": {}}
    assert call(base, "/api/focus/auth/email", {"email": "Ann@Example.test"}, dev, FX)[0] == 200
    code, d, _ = call(base, "/api/focus/auth/email/verify",
                      {"email": "ann@example.test", "code": code_of(s["outbox"][-1])}, dev, FX)
    assert code == 200 and d["saved"] == {"email": "a***@example.test"}, d            # гостю — скрытый адрес
    assert any("ann@example.test" in t for t in s["tg"])                             # владельцу — кто сохранил
    _, links, _ = call(base, "/api/focus/list", None, f"{webauth.COOKIE}={s['tok']}")
    assert links["links"][0]["saved"] == {"email": "ann@example.test"}

    # новое устройство: ни ссылки, ни cookie
    assert call(base, "/api/focus/back")[1] == {"email": True, "tg": True, "key": False}
    s["p"].email.codes.clock = lambda: time.time() + 120        # минута между кодами на адрес прошла
    code, d, _ = call(base, "/api/focus/back/email", {"email": "ann@example.test"})
    assert code == 200, d
    code, d, new = call(base, "/api/focus/back/email/verify",
                        {"email": "ann@example.test", "code": code_of(s["outbox"][-1])})
    assert code == 200 and new.startswith(focus.COOKIE + "="), d
    code, sessions, _ = call(base, "/api/meta", None, new, FX)
    assert code == 200 and sessions["focus"]["id"] == rid and sessions["via"] == "focus"
    # прав не прибавилось: чужая сессия и пульт закрыты
    assert call(base, "/api/history?w=@2", None, new, FX)[0] == 403
    assert call(base, "/api/people", None, new, FX)[0] == 403
    assert call(base, "/api/focus/list", None, new)[0] == 403


def test_unknown_address_gets_same_answer_and_no_mail(server):
    s, base = server, server["base"]
    _, dev = open_link(s)
    call(base, "/api/focus/auth/email", {"email": "ann@example.test"}, dev, FX)
    call(base, "/api/focus/auth/email/verify", {"email": "ann@example.test", "code": code_of(s["outbox"][-1])}, dev, FX)
    s["p"].email.codes.clock = lambda: time.time() + 120
    before = len(s["outbox"])
    known = call(base, "/api/focus/back/email", {"email": "ann@example.test"})
    stranger = call(base, "/api/focus/back/email", {"email": "eve@example.test"})
    assert known[:2] == stranger[:2] and len(s["outbox"]) == before + 1
    code, _, cookie = call(base, "/api/focus/back/email/verify", {"email": "eve@example.test", "code": "000000"})
    assert code == 400 and not cookie


def test_second_address_is_refused(server):
    s, base = server, server["base"]
    _, dev = open_link(s)
    call(base, "/api/focus/auth/email", {"email": "ann@example.test"}, dev, FX)
    call(base, "/api/focus/auth/email/verify", {"email": "ann@example.test", "code": code_of(s["outbox"][-1])}, dev, FX)
    code, d, _ = call(base, "/api/focus/auth/email", {"email": "eve@example.test"}, dev, FX)
    assert code == 409 and d["code"] == "auth_taken"


def test_revoked_link_stops_saved_login(server):
    s, base = server, server["base"]
    rid, dev = open_link(s)
    call(base, "/api/focus/auth/email", {"email": "ann@example.test"}, dev, FX)
    call(base, "/api/focus/auth/email/verify", {"email": "ann@example.test", "code": code_of(s["outbox"][-1])}, dev, FX)
    assert s["p"].focus.revoke(rid)
    s["p"].email.codes.clock = lambda: time.time() + 120
    before = len(s["outbox"])
    assert call(base, "/api/focus/back/email", {"email": "ann@example.test"})[0] == 200
    assert len(s["outbox"]) == before                                  # письма по отозванной ссылке нет


def test_devices_never_exceed_the_limit(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    made = f.new({"id": "@1", "name": "shop"}, by=1)
    cookies = [f.open(made["token"], "", f"d{i}")[0] for i in range(focus.FOCUS_MAX)]
    f.bind_auth(made["id"], "tg", 77, "@ann")
    new, _ = f.grant(made["id"], "новое")
    assert f.by_cookie(new) and f.seats(made["id"])["used"] == focus.FOCUS_MAX
    with pytest.raises(focus.Gone):
        f.by_cookie(cookies[0])                                        # вытеснено самое давнее устройство


def test_demo_and_meeting_links_do_not_save_login(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    for kw in ({"mode": focus.DEMO}, {"mode": focus.MEETING, "mt": "m1"}):
        made = f.new({"id": "@1", "name": "x"}, by=1, **kw)
        with pytest.raises(focus.Denied):
            f.bind_auth(made["id"], "tg", 77, "@ann")


def test_telegram_entry_of_one_kind_cannot_be_spent_as_another(tmp_path):
    """Подтверждение «открыть чат по ссылке» нельзя обменять на вход в пульт с ролью человека."""
    logins = webauth.TgLogins(tmp_path / "tg_logins.json")
    for kw, kind in (({"back": True}, "back"), ({"focus": "abc"}, "focus")):
        rid, nonce = logins.start(**kw)
        assert logins.decide(nonce, 1, True)
        assert logins.poll(rid) == ("expired", None)                  # вход в пульт — нет
        assert logins.poll(rid, kind) == ("ok", 1)
    rid, nonce = logins.start()
    logins.decide(nonce, 1, True)
    assert logins.poll(rid, "back") == ("expired", None) and logins.poll(rid) == ("ok", 1)


def pult(tmp_path):
    """Бот без сети: только то, что нужно для «Сохранить вход»."""
    p = bot.Pult.__new__(bot.Pult)
    p.cfg = Config(token="1:T", owners=[1])                  # данные — в папке теста (conftest)
    p.logins = webauth.TgLogins(tmp_path / "tg_logins.json")
    sent, broad = [], []
    p.to = lambda chat: lambda text, **kw: sent.append((chat, text, kw))
    p.broadcast = lambda text, **kw: broad.append(text)
    return p, sent, broad


def test_bot_saves_telegram_and_lets_back_in_without_a_role(tmp_path):
    p, sent, broad = pult(tmp_path)
    made = p.focus.new({"id": "@1", "name": "shop"}, by=1)
    guest = {"id": 555, "username": "ann"}
    assert public({"message": {"text": "/start login_x"}})
    assert public({"callback_query": {"data": "fa:ok:x"}})

    rid, nonce = p.logins.start(focus=made["id"])
    p.login_request({"from": guest, "chat": {"id": 555}}, nonce)
    assert "Сохранить вход в чат «shop»" in sent[-1][1]
    p.focus_login_done(555, guest, "ok", nonce)
    assert p.focus.record(made["id"])["auth"]["tg"] == 555 and "@ann" in broad[-1]
    assert p.logins.poll(rid, "focus") == ("ok", 555)

    rid, nonce = p.logins.start(back=True)
    p.login_request({"from": guest, "chat": {"id": 555}}, nonce)
    assert "Открыть ваш чат" in sent[-1][1]
    p.focus_login_done(555, guest, "ok", nonce)
    assert p.logins.poll(rid, "back") == ("ok", 555)

    stranger = {"id": 666}
    rid, nonce = p.logins.start(back=True)
    p.login_request({"from": stranger, "chat": {"id": 666}}, nonce)
    assert "нет сохранённого чата" in sent[-1][1] and p.logins.poll(rid, "back")[0] == "no"


# ---------- Face ID / ключ: ключ привязан к записи ссылки (штаб 21.12) ----------
@pytest.fixture
def keyed(server, monkeypatch):
    """Ключи включены; само устройство подменено: ``login_verify`` возвращает номер ссылки, чей ключ «предъявлен»."""
    from gas_pult import passkeys
    monkeypatch.setattr(passkeys.Passkeys, "enabled", property(lambda self: True))
    p = server["p"]
    shown = {"rid": None}
    monkeypatch.setattr(p.fkeys, "login_options", lambda ip="": {"id": "c1", "options": {"challenge": "AAAA"}})
    monkeypatch.setattr(p.fkeys, "login_verify",
                        lambda cid, cred, ip="": focus.vuid(shown["rid"]) if shown["rid"] else (_ for _ in ()).throw(
                            ValueError("Не удалось войти по ключу.")))
    monkeypatch.setattr(p.fkeys, "register_options", lambda uid, label="", ip="": {"id": "r1", "options": {"x": 1}})
    monkeypatch.setattr(p.fkeys, "register_verify", lambda uid, cid, cred, name="", ip="": None)
    server["shown"] = shown
    return server


def test_key_back_opens_exactly_its_link_and_adds_no_rights(keyed):
    s, base = keyed, keyed["base"]
    rid, dev = open_link(s)
    assert call(base, "/api/focus/auth", None, dev, FX)[1]["key"] is True
    assert call(base, "/api/focus/auth/key", {}, dev, FX)[0] == 200
    assert call(base, "/api/focus/auth/key/verify", {"id": "r1", "credential": {}}, dev, FX)[0] == 200
    s["shown"]["rid"] = rid
    assert call(base, "/api/focus/back")[1]["key"] is True
    assert call(base, "/api/focus/back/key", {})[0] == 200
    code, d, new = call(base, "/api/focus/back/key/verify", {"id": "c1", "credential": {}})
    assert code == 200 and new.startswith(focus.COOKIE + "="), d
    code, meta, _ = call(base, "/api/meta", None, new, FX)
    assert code == 200 and meta["focus"]["id"] == rid and meta["via"] == "focus"
    assert call(base, "/api/history?w=@2", None, new, FX)[0] == 403              # чужая сессия
    assert call(base, "/api/people", None, new, FX)[0] == 403                     # пульт закрыт


def test_key_of_one_link_never_opens_another(keyed):
    s, base = keyed, keyed["base"]
    rid1, _ = open_link(s, "@1")
    rid2, _ = open_link(s, "@2")
    s["shown"]["rid"] = rid1
    code, _, new = call(base, "/api/focus/back/key/verify", {"id": "c1", "credential": {}})
    code, meta, _ = call(base, "/api/meta", None, new, FX)
    assert meta["focus"]["id"] == rid1 != rid2
    s["shown"]["rid"] = None                                                      # ключ неизвестен
    code, _, cookie = call(base, "/api/focus/back/key/verify", {"id": "c1", "credential": {}})
    assert code == 400 and not cookie


def test_revoked_link_stops_key_login(keyed):
    s, base = keyed, keyed["base"]
    rid, _ = open_link(s)
    s["shown"]["rid"] = rid
    assert call(base, "/api/focus/revoke", {"id": rid}, f"{webauth.COOKIE}={s['tok']}")[0] == 200
    code, _, cookie = call(base, "/api/focus/back/key/verify", {"id": "c1", "credential": {}})
    assert code in (400, 403, 410) and not cookie


def test_link_keys_live_apart_from_panel_keys(keyed):
    p = keyed["p"]
    assert p.fkeys.store != p.keys.store and p.fkeys.store.name == "passkeys_focus.json"
    from gas_pult import passkeys
    assert passkeys.LinkPeople().role(focus.vuid("0000000000ab")) == "link"
    assert p.people.role(focus.vuid("0000000000ab")) is None                      # в пульт этим номером не войти


def test_key_not_offered_for_demo_and_space_links(tmp_path):
    f = focus.Focus(tmp_path / "f.json")
    assert not f.may_auth({"mode": focus.DEMO}) and not f.may_auth({"mode": focus.MEETING})


# ---------- вход — только предложение, не блокировка (владелец 21.12) ----------
def test_link_works_without_touching_save_login(server, monkeypatch):
    s, base = server, server["base"]
    monkeypatch.setattr(s["p"], "send", lambda w, text, mid="": False)
    rid, dev = open_link(s)
    code, meta, _ = call(base, "/api/meta", None, dev, FX)
    assert code == 200 and meta["focus"]["id"] == rid and meta["via"] == "focus"
    assert call(base, "/api/send", {"w": "@1", "text": "привет, пишу сразу"}, dev, FX)[0] == 200   # без входа


def test_any_email_saved_at_once_as_unconfirmed_and_work_goes_on(server, monkeypatch):
    s, base = server, server["base"]
    monkeypatch.setattr(s["p"], "send", lambda w, text, mid="": False)
    _rid, dev = open_link(s)
    code, d, _ = call(base, "/api/focus/auth/email", {"email": "Any.Person@Mail.example"}, dev, FX)
    assert code == 200 and d["pending"] is True, d
    assert d["saved"] == {"email_pending": "a***@mail.example"} and "email" not in d["saved"], d       # без кода
    assert call(base, "/api/send", {"w": "@1", "text": "работаю дальше"}, dev, FX)[0] == 200           # не блокирует
    _, links, _ = call(base, "/api/focus/list", None, f"{webauth.COOKIE}={s['tok']}")
    assert links["links"][0]["saved"] == {"email_pending": "any.person@mail.example"}                 # владельцу виден
    # код не пришёл (письма не доходят) — это не мешает: адрес остаётся неподтверждённым
    s["p"].email.sender = lambda smtp, msg: (_ for _ in ()).throw(OSError("нет связи"))
    assert call(base, "/api/focus/auth/email", {"email": "other@mail.example"}, dev, FX)[0] == 200


def test_unconfirmed_email_never_opens_a_new_device(server):
    s, base = server, server["base"]
    rid, dev = open_link(s)
    call(base, "/api/focus/auth/email", {"email": "ann@example.test"}, dev, FX)
    assert s["p"].focus.by_auth("email", "ann@example.test") is None                                   # входа нет
    s["p"].email.codes.clock = lambda: time.time() + 120
    before = len(s["outbox"])
    call(base, "/api/focus/back/email", {"email": "ann@example.test"})
    assert len(s["outbox"]) == before                                                                  # и код не уходит
    code, _, cookie = call(base, "/api/focus/back/email/verify", {"email": "ann@example.test", "code": "123456"})
    assert code == 400 and not cookie
    # подтвердила кодом — вот теперь вход с другого устройства есть, а «не подтверждён» исчез
    call(base, "/api/focus/auth/email", {"email": "ann@example.test"}, dev, FX)
    code, d, _ = call(base, "/api/focus/auth/email/verify",
                      {"email": "ann@example.test", "code": code_of(s["outbox"][-1])}, dev, FX)
    assert code == 200 and d["saved"] == {"email": "a***@example.test"}, d
    assert s["p"].focus.by_auth("email", "ann@example.test") == rid


# ---------- ссылка не гаснет, пока ею пользуются (T359, владелец 21.12: «разблокируй доступ») ----------
def _expire(s, rid):
    d = s["p"].focus._load()
    d[rid]["exp"] = int(time.time()) - 600                                  # срок вышел 10 минут назад
    s["p"].focus._save(d)


def test_lapsed_link_on_the_same_device_opens_and_owner_is_told(server, monkeypatch):
    s, base = server, server["base"]
    monkeypatch.setattr(s["p"], "send", lambda w, text, mid="": False)
    rid, dev = open_link(s)
    _expire(s, rid)
    code, meta, _ = call(base, "/api/meta", None, dev, FX)
    assert code == 200 and meta["focus"]["id"] == rid                       # не 410: то же устройство
    assert call(base, "/api/send", {"w": "@1", "text": "работаю"}, dev, FX)[0] == 200
    rec = s["p"].focus.record(rid)
    assert rec and rec["exp"] > time.time() + 29 * 86400 and rec["autoext"]  # +30 дней
    assert any("продлено автоматически" in t for t in s["tg"])               # владельцу — строка
    _, links, _ = call(base, "/api/focus/list", None, f"{webauth.COOKIE}={s['tok']}")
    assert links["links"][0]["autoext"]


def test_lapsed_link_does_not_open_on_a_new_device_or_after_revoke(server):
    s, base = server, server["base"]
    rid, dev = open_link(s)
    _expire(s, rid)
    assert call(base, "/api/meta", None, "", FX)[0] in (401, 403, 410)       # другое устройство — без cookie — нет
    s["p"].focus.revoke(rid)
    code, d, _ = call(base, "/api/meta", None, dev, FX)
    assert code == 410 and d["why"] == "revoked"                              # отзыв действует как раньше


def test_use_slides_the_term_forward(server, monkeypatch):
    s, base = server, server["base"]
    rid, dev = open_link(s)
    d = s["p"].focus._load()
    d[rid]["exp"] = int(time.time()) + 86400                                 # остался день
    s["p"].focus._save(d)
    assert call(base, "/api/meta", None, dev, FX)[0] == 200
    assert s["p"].focus.record(rid)["exp"] > time.time() + 29 * 86400


def test_forever_and_space_links_are_not_slid(tmp_path):
    f = focus.Focus(tmp_path / "f.json")
    assert not f.slides({"mode": focus.SPACE}) and not f.slides({"mode": focus.DEMO})
    assert not f.slides({"forever": True})
    assert f.slides({"mode": "", "w": "@1"})


def test_back_email_without_working_mail_says_what_to_do(server):
    s, base = server, server["base"]
    s["p"].email.section = {}                                                # почта не настроена
    code, d, _ = call(base, "/api/focus/back/email/verify", {"email": "ann@example.test", "code": "123456"})
    assert code == 400 and "Попросить доступ" in d["error"], (code, d)       # человеческий текст, не 503


def test_ask_then_owner_lets_in_with_one_tap_and_device_claims_it(server, monkeypatch):
    s, base = server, server["base"]
    monkeypatch.setattr(s["p"], "send", lambda w, text, mid="": False)
    rid, _dev = open_link(s)
    _expire(s, rid)
    code, a, _ = call(base, "/api/focus/ask", {"id": rid, "why": "expired", "note": "Селиван"})
    assert code == 200 and a["ask"] and a["secret"], a
    st = lambda secret: call(base, f"/api/focus/ask/state?id={a['ask']}&secret={secret}")   # noqa: E731
    assert st(a["secret"])[1] == {"state": "wait"}                              # пока владелец не нажал — ждём
    code, r, _ = call(base, "/api/focus/ask/allow", {"id": a["ask"]}, f"{webauth.COOKIE}={s['tok']}")
    assert code == 200 and r["ok"], r
    assert st("wrong-secret")[2] == "" and st("wrong-secret")[1] == {"state": "wait"}   # без секрета доступа нет
    code, d, cookie = st(a["secret"])
    assert code == 200 and d == {"state": "ok"} and cookie.startswith(focus.COOKIE + "="), (code, d)
    code, meta, _ = call(base, "/api/meta", None, cookie, FX)
    assert code == 200 and meta["focus"]["id"] == rid                           # вошёл, срок продлён «Пустить»
    assert st(a["secret"])[1] == {"state": "wait"}                              # одноразово


def test_ask_allow_is_owner_only_and_revoked_link_cannot_be_claimed(server):
    s, base = server, server["base"]
    rid, _ = open_link(s)
    code, a, _ = call(base, "/api/focus/ask", {"id": rid, "why": "nodevice", "note": "кто-то"})
    assert code == 200 and a.get("ask"), (code, a)                              # при сбое — виден ответ сервера
    assert call(base, "/api/focus/ask/allow", {"id": a["ask"]})[0] in (401, 403)           # гость — нельзя
    assert call(base, "/api/focus/ask/allow", {"id": a["ask"]}, f"{webauth.COOKIE}={s['tok']}")[0] == 200
    s["p"].focus.revoke(rid)                                                    # отозвали после «Пустить»
    code, _, cookie = call(base, f"/api/focus/ask/state?id={a['ask']}&secret={a['secret']}")
    assert not cookie and code in (200, 410)


def test_saved_key_and_end_screen_order_in_source():
    from pathlib import Path
    web = Path(__file__).resolve().parent.parent / "src" / "gas_pult" / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    assert 'KEYK = "gp.focus.key"' in html                                      # ключ ссылки — на устройстве
    assert "localStorage.setItem(KEYK, FOCUS_TOKEN)" in html
    fa = (web / "js" / "focusauth.js").read_text(encoding="utf-8")
    back = fa.split("export async function back")[1]
    assert "el.append(box)" in back and "data-fa-before" not in back            # ниже «Попросить доступ»


def test_ask_without_network_still_answers_200_and_tells_owner_without_buttons_t688(server, monkeypatch):
    """T688: адреса панели нет и сеть недоступна (getChatMenuButton → «Connection reset by peer») — просьба не падает
    в 400: ответ 200 с ask, владельцу уходит сообщение без кнопок «Пустить»."""
    s, base, p = server, server["base"], server["p"]
    p.public_url = ""

    def down(method, **kw):
        raise urllib.error.URLError(ConnectionResetError(104, "Connection reset by peer"))

    sent = []
    monkeypatch.setattr(p.pult, "api", down)
    monkeypatch.setattr(p.pult, "broadcast", lambda text, **kw: sent.append((text, kw)))
    assert p.pult.panel_url() == "" and p.pult.panel_url("brief") == ""
    rid, _ = open_link(s)
    code, a, _ = call(base, "/api/focus/ask", {"id": rid, "why": "nodevice", "note": "кто-то"})
    assert code == 200 and a.get("ask") and a.get("secret"), (code, a)
    assert len(sent) == 1 and "Просят доступ" in sent[0][0] and "reply_markup" not in sent[0][1]
