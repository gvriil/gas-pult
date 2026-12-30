"""То, что человек подтверждает, видно целиком (владелец 30.12: «если предлагается что-то подтвердить … нужно иметь
возможность его полностью прочитать»): уведомление бота, карточка, окно «Прочитать полностью», мост к компьютеру."""

import html
import json
import re
import sqlite3
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from gas_pult import bridge, drafts, inbox, tglinks
from gas_pult.botparts import monitor, telegram
from gas_pult.connectors import _core, tgself_mcp
from gas_pult.messengers import mcp_server
from gas_pult.telegram import TelegramError

WEB = Path(monitor.__file__).parents[1] / "web"


# ---------- уведомление бота ----------
class Bot(telegram.TelegramPart, monitor.MonitorPart):
    """Бот без сети: что ушло в Telegram, на телефон и почтой."""

    def __init__(self, data, via=("telegram",)):
        self.cfg, self.via = SimpleNamespace(data=data, owners=[1]), set(via)
        self.sent, self.pushed, self.mailed, self.fail = [], [], [], None

    def channels(self, uid, kind, action=False):
        return self.via

    def panel_url(self):
        return "https://p.example/"

    def api(self, method, **kw):
        if self.fail:
            raise self.fail
        self.sent.append(kw)
        return {"message_id": len(self.sent)}

    def push_one(self, uid, text, w="", title=""):
        self.pushed.append((text, w))
        return 1

    def mail_one(self, uid, text, subject=""):
        self.mailed.append(text)


def tick(bot):
    bot._dn_at = 0
    bot.drafts_notify_tick()


def plain(parts):
    return html.unescape(re.sub(r"</?blockquote>", "", "".join(parts)))


def utf16(s):
    return len(s.encode("utf-16-le")) // 2


LONG = "Здравствуйте! Срок < 11 месяцев & ставка 185 000 ₽ 🙂. " * 180                       # ≈9 900 знаков


def test_notice_carries_the_whole_text_and_opens_this_draft(tmp_path, monkeypatch):
    item = {"svc": "whatsapp", "id": "aaaaaaaaaaaa", "head": "Отправить в WhatsApp «Анна»", "summary": "обрезок",
            "text": LONG.strip(), "to_id": "79001234567@s.whatsapp.net"}
    monkeypatch.setattr(drafts, "listing", lambda _=None: {"drafts": [item]})
    bot = Bot(tmp_path, via=("telegram", "push", "email"))
    tick(bot)
    texts = [m["text"] for m in bot.sent]
    assert len(texts) > 1 and all(utf16(t) <= 4000 for t in texts)                          # Telegram примет каждое
    assert all(t.count("<blockquote>") == t.count("</blockquote>") for t in texts)          # теги не разорваны
    assert "".join(LONG.split()) in "".join(plain(texts).split())                            # ни один знак не потерян
    assert "WhatsApp — Отправить в WhatsApp «Анна»" in texts[0] and "79001234567" in texts[0]
    assert all("reply_markup" not in m for m in bot.sent[:-1])                              # кнопка — под последним
    btn = bot.sent[-1]["reply_markup"]["inline_keyboard"][0][0]
    assert btn["web_app"]["url"] == "https://p.example/?draft=whatsapp:aaaaaaaaaaaa"
    assert bot.pushed[0][1] == "draft:whatsapp:aaaaaaaaaaaa" and LONG.strip() in bot.mailed[0]


def test_notice_is_repeated_until_telegram_takes_it_and_the_sixth_draft_is_not_lost(tmp_path, monkeypatch):
    items = [{"svc": "mail", "id": f"{i:012x}", "head": f"письмо {i}", "text": "т"} for i in range(6)]
    monkeypatch.setattr(drafts, "listing", lambda _=None: {"drafts": items})
    bot = Bot(tmp_path)
    bot.fail = TelegramError("sendMessage", "Too Many Requests", 30)
    tick(bot)
    assert json.loads((tmp_path / "drafts_notified.json").read_text() or "{}") == {}         # не дошло — не «показан»
    bot.fail, bot.pause_until = None, 0
    tick(bot)
    assert len(bot.sent) == 5
    tick(bot)
    assert len(bot.sent) == 6 and "письмо 5" in bot.sent[-1]["text"]
    tick(bot)
    assert len(bot.sent) == 6                                                                # про каждый — один раз


def test_notice_says_when_even_the_panel_does_not_have_everything(tmp_path, monkeypatch):
    item = {"svc": "docs", "id": "b" * 12, "head": "Документ", "text": "я" * 200, "text_cut": True}
    monkeypatch.setattr(drafts, "listing", lambda _=None: {"drafts": [item]})
    bot = Bot(tmp_path)
    tick(bot)
    assert "«Да» закрыто" in bot.sent[-1]["text"]


def test_unparsed_markup_falls_back_to_plain_text_without_losses():
    bot = Bot(None)
    calls = []

    def api(method, **kw):
        calls.append(kw)
        if kw.get("parse_mode"):
            raise TelegramError(method, "Bad Request: can't parse entities")
        return {"message_id": 1}

    bot.api = api
    bot.send_quote(1, "Кому: Анна", LONG, reply_markup={"k": 1})
    got = [c for c in calls if not c.get("parse_mode")]
    assert "".join(c["text"] for c in got) == f"Кому: Анна\n{LONG}" and got[-1]["reply_markup"] == {"k": 1}


@pytest.mark.parametrize("text", ["", "а" * 9001, "🙂" * 5000, "<&>" * 3000, "слово " * 2000, "строка\n" * 1500])
def test_pieces_lose_nothing_and_fit(text):
    got = tglinks.pieces(text)
    assert "".join(got) == text and all(tglinks._cost(p) <= tglinks.LIMIT for p in got)


# ---------- кому и что: черновики ----------
def test_owner_telegram_draft_names_the_person_not_the_number(tmp_path, monkeypatch):
    sess = tmp_path / "owner"
    db = sqlite3.connect(f"{sess}.session")
    db.execute("CREATE TABLE entities (id integer primary key, hash integer, username text, phone integer, name text)")
    db.execute("INSERT INTO entities VALUES (777001, 1, 'ira_test', NULL, 'Ирина  Тестова')")
    db.commit()
    db.close()
    monkeypatch.setattr(tgself_mcp, "session_file", lambda: sess)
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path / "confirm"))
    assert tgself_mcp.known_name("777001") == tgself_mcp.known_name("@Ira_Test") == "Ирина Тестова"
    assert tgself_mcp.known_name("5") == ""
    _core.propose("tgself", "send", {"chat": "777001", "text": "Добрый день"}, "Telegram → 777001: Добрый день")
    d = drafts.listing(None)["drafts"][0]                                                    # черновик старого вида
    assert d["head"] == "Telegram → Ирина Тестова" and d["to_id"] == "777001" and d["text"] == "Добрый день"


def test_long_messages_are_refused_not_silently_cut(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path))
    monkeypatch.setattr(mcp_server, "_open", lambda *a: None)
    tools = mcp_server.server("whatsapp")["tools"]
    draft = next(t for n, t in (tools.items() if isinstance(tools, dict) else ((t["name"], t) for t in tools))
                 if n.endswith("draft"))
    fn = next(v for v in (draft.values() if isinstance(draft, dict) else draft) if callable(v))
    with pytest.raises(_core.ToolError, match="длиннее 4000"):
        fn({"chat": "1@s.whatsapp.net", "text": "я" * 4001})
    with pytest.raises(ValueError, match="длиннее 4000"):
        inbox.reply({"svc": "whatsapp", "chat": "1@s.whatsapp.net", "from": "Анна"}, "я" * 4001)
    assert not list(tmp_path.glob("**/*.json"))                                              # черновика нет
    inbox.reply({"svc": "whatsapp", "chat": "1@s.whatsapp.net", "from": "Анна"}, "я" * 4000)
    assert len(drafts.listing(None)["drafts"][0]["text"]) == 4000


# ---------- мост к компьютеру ----------
def test_bridge_drafts_show_note_code_and_files_whole(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path / "confirm"))
    body = "Пункт списка покупок. " * 60
    args, summ = bridge.write_draft("notes_create", {"title": "Покупки", "body": body})
    assert body.strip() in summ and "…" not in summ
    _core.propose(bridge.CONFIRM_SVC, "notes_create", {"device": "d1", "tool": "notes_create", "args": args}, summ)
    d = drafts.listing(None)["drafts"][0]
    assert d["text"] == body.strip() and body[:60] not in d["head"]
    assert d["head"].startswith("СОЗДАТЬ заметку «Покупки»")
    hub = bridge.Hub(tmp_path / "log.jsonl")
    code = "() => { " + "document.title; " * 80 + "}"
    assert code in hub.risky("d1", "browser_evaluate", {"function": code})
    paths = [f"/Users/u/документ номер {i}.pdf" for i in range(40)]
    assert paths[-1] in hub.risky("d1", "browser_file_upload", {"paths": paths})


def test_bridge_shows_typed_text_but_never_a_password(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path / "confirm"))
    hub = bridge.Hub(tmp_path / "log.jsonl")
    msg = "Добрый день! Направляю счёт. " * 30
    shown = hub.risky("d1", "browser_type", {"element": "Сообщение", "target": "#m", "text": msg, "submit": True})
    assert msg in shown
    for field in ("Пароль", "Код из SMS", "Password", "CVC"):
        args = {"element": field, "target": "#p", "text": "sekret-77", "submit": True}
        summ = hub.risky("d1", "browser_type", args)
        assert "sekret-77" not in summ and "скрыто" in summ
        _core.propose(bridge.CONFIRM_SVC, "browser_type", {"device": "d1", "tool": "browser_type", "args": args}, summ)
    assert "sekret-77" not in json.dumps(drafts.listing(None), ensure_ascii=False)           # ни в карточке, ни в боте


# ---------- панель ----------
def test_push_and_bot_link_lead_to_the_reader():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'o?.startsWith("draft:")) readDraft(o.slice(6))' in page and '!FOCUS && params.get("draft")' in page
    from gas_pult.webapp import SW_JS
    assert '"/?draft=" + encodeURIComponent(id.slice(6))' in SW_JS


@pytest.fixture(scope="module")
def demo():
    pw = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        yield b, f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&drafts"
        b.close()
    srv.shutdown()


@pytest.mark.parametrize("size", [(390, 844), (1440, 900)])
def test_e2e_link_opens_the_whole_text_with_buttons_in_sight(demo, size):
    b, url = demo
    pg = b.new_page(viewport={"width": size[0], "height": size[1]})
    try:
        pg.goto(url + "&draft=mail:5a4b3c2d1e0f")
        pg.wait_for_selector(".drf-read .drf-text")
        assert "draft=mail" not in pg.url                                                    # один раз
        find = "(id) => api('/api/drafts').then((r) => r.drafts.find((d) => d.id === id).text)"
        want = pg.evaluate(find, "5a4b3c2d1e0f")
        box = pg.locator(".drf-read .drf-text")
        assert box.text_content().strip() == want.strip() and len(want) > 1000
        assert box.evaluate("(e) => getComputedStyle(e).webkitLineClamp") == "none"
        assert box.evaluate("(e) => e.scrollHeight <= e.clientHeight + 1")                   # сам текст не обрезан
        end = "(e) => { e.scrollTop = e.scrollHeight; return e.scrollTop + e.clientHeight >= e.scrollHeight - 2; }"
        assert pg.locator(".drf-read .s-yc").evaluate(end)                                   # долистывается до конца
        for sel in ("[data-drf-yes]", "[data-drf-no]", "[data-close]"):                      # кнопки всегда на экране
            r = pg.locator(f".drf-read {sel}").bounding_box()
            assert r and r["y"] >= 0 and r["y"] + r["height"] <= size[1] and r["height"] >= 40
        assert pg.locator(".drf-read h3").evaluate("(e) => e.scrollHeight <= e.clientHeight + 1")    # не сплющен
        assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        pg.keyboard.press("Escape")
        pg.wait_for_selector(".drf-read", state="detached")
    finally:
        pg.close()


def test_e2e_card_button_reads_and_no_closes_the_window_and_the_card(demo):
    b, url = demo
    pg = b.new_page(viewport={"width": 390, "height": 844})
    try:
        pg.goto(url)
        card = pg.locator('.s-yc.drf[data-drf="whatsapp:7c6d5e4f3a2b"]').first
        card.wait_for()
        btn = card.locator("[data-drf-more]")
        assert "Прочитать полностью" in btn.inner_text()
        btn.click()
        pg.wait_for_selector(".drf-read")
        pg.locator(".drf-read [data-drf-no]").click()
        pg.wait_for_selector(".drf-read", state="detached")
        card.wait_for(state="detached")                                                      # и карточка — тоже
    finally:
        pg.close()


def test_e2e_link_to_a_decided_draft_says_so(demo):
    b, url = demo
    pg = b.new_page(viewport={"width": 390, "height": 844})
    try:
        pg.goto(url + "&draft=mail:000000000000")
        pg.wait_for_function("document.body.innerText.includes('уже решён или снят')")
        assert not pg.query_selector(".drf-read")
    finally:
        pg.close()
