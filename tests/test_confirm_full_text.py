"""То, что человек подтверждает, видно целиком (владелец 30.12: «если предлагается что-то подтвердить … нужно иметь
возможность его полностью прочитать»): уведомление бота, карточка, окно «Прочитать полностью», мост к компьютеру,
пункты «Ждут «да»» в сводке и на экране «Сегодня», опасные команды."""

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

from gas_pult import bridge, brief, digest, drafts, inbox, tglinks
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


# ---------- «Ждут «да»»: сводка, брифинг, экран «Сегодня» ----------
def handoff(tmp_path, text):
    (tmp_path / "shop").mkdir(exist_ok=True)
    (tmp_path / "shop" / "HANDOFF.md").write_text(text, encoding="utf-8")
    return digest.handoffs([tmp_path])


def test_handoff_item_is_whole_and_keeps_its_old_key(tmp_path):
    subs = [f"пункт {i}: " + "подробность " * 8 + f"конец {i}" for i in range(12)]
    got = handoff(tmp_path, "- Ждут «да» владельца:\n" + "".join(f"  - {s}\n" for s in subs) + "- Сделано: другое\n")
    assert len(got) == 1 and all(s in got[0]["text"] for s in subs) and "другое" not in got[0]["text"]
    old = " ".join(["Ждут «да» владельца:", *subs[:3]])[:300]
    assert got[0]["key"] == digest.key("yes", "shop", old)                                # «закрыть» и «позже» — в силе


def test_endless_handoff_item_says_it_is_not_whole(tmp_path):
    text = handoff(tmp_path, "- Ждёт «да»: " + "слово " * 3000 + "\n")[0]["text"]
    assert text.endswith("… (показано не всё — целиком в HANDOFF.md)") and len(text) < digest.TEXT_MAX + 60


def test_digest_brief_and_question_never_shorten_what_waits_for_yes(tmp_path):
    text = "Ждут «да»: " + "выкатить рассылку клиентам, " * 40 + "конец пункта."
    yes = {"kind": "yes", "key": "k1", "project": "shop", "path": "/p", "text": text}
    pr = {"kind": "pr", "key": "k2", "repo": "shop/site", "n": 42, "title": "Витрина: " + "новые цены " * 20 + "итог",
          "url": "https://x/42", "age": 3, "ci": "SUCCESS", "ok": True}
    msg, kbd = digest.render([yes, pr])
    assert text in msg and pr["title"] in msg and len(kbd["inline_keyboard"]) == 2
    assert brief.decision(yes)["text"] == text and pr["title"] in brief.decision(pr)["text"]
    assert digest.question(yes) == f"Передать «да» в окно «shop»?\n{text}"
    assert digest.question(pr) == f"Слить shop/site#42 «{pr['title']}»?"
    letter = {"kind": "mail", "key": "k3", "box": "work", "subject": "Договор " * 30 + "итог", "from": "Анна"}
    assert letter["subject"] in brief.decision(letter)["text"]


# ---------- длинный HTML бота ----------
TAG = re.compile(r"<(/?)(\w+)[^>]*>")


def closed(part):
    """Каждый открытый тег закрыт, вложенность верная — иначе Telegram не примет сообщение."""
    stack = []
    for m in TAG.finditer(part):
        if not m.group(1):
            stack.append(m.group(2))
        elif not stack or stack.pop() != m.group(2):
            return False
    return not stack


@pytest.mark.parametrize("text", [
    "<b>Заголовок</b>\n<code>" + "команда &lt;файл&gt; &amp; дальше " * 400 + "</code>\nхвост",
    "<blockquote><b>" + "🙂" * 5000 + "</b></blockquote>",
    '<a href="https://a.example/x">' + "я" * 9000 + "</a> конец",
    '<pre><code class="language-sh">' + "echo 1\n" * 2000 + "</code></pre>",
    "&amp;" * 3000, "слово " * 3000, "<b>" * 1500 + "т" + "</b>" * 1500])
def test_split_html_loses_nothing_and_keeps_tags_and_entities_whole(text):
    got = tglinks.split_html(text)
    assert got and all(closed(p) for p in got)
    assert "".join(TAG.sub("", p) for p in got) == TAG.sub("", text)
    assert not any("&" in re.sub(r"&\w+;", "", p) for p in got)                               # «&amp;» не разрезано
    if text.count("<b>") < 1000:                                                             # разумная вложенность
        assert len(got) > 1 and all(utf16(p) <= tglinks.LIMIT for p in got)


def test_short_html_is_sent_as_is():
    assert tglinks.split_html("<b>да</b>") == ["<b>да</b>"] and tglinks.split_html("") == [""]


def test_long_html_message_reaches_telegram_in_valid_parts():
    bot = Bot(None)
    cmd = "git log --oneline && " * 600
    bot.send(1, f"❓ Окно\n<code>{html.escape(cmd, quote=False)}</code>", parse_mode="HTML", reply_markup={"k": 1})
    assert len(bot.sent) > 1 and all(m["parse_mode"] == "HTML" and closed(m["text"]) for m in bot.sent)
    assert cmd in html.unescape("".join(TAG.sub("", m["text"]) for m in bot.sent))
    assert [("reply_markup" in m) for m in bot.sent] == [False] * (len(bot.sent) - 1) + [True]


# ---------- опасные команды и удаление ----------
def test_confirm_windows_get_the_whole_text():
    for f in [WEB / "index.html", *sorted((WEB / "js").glob("*.js"))]:
        for line in f.read_text(encoding="utf-8").splitlines():
            if "confirmDanger(" in line:
                assert not re.search(r"\.slice\(0, \d{2,}\)", line), f"{f.name}: {line.strip()[:160]}"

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


@pytest.mark.parametrize("size", [(390, 844), (1440, 900)])
def test_e2e_today_reads_the_whole_item_and_asks_with_the_whole_text(demo, size):
    b, url = demo
    pg = b.new_page(viewport={"width": size[0], "height": size[1]})
    try:
        pg.goto(url.replace("&drafts", "&dev&brief=long"))
        pg.wait_for_function("typeof part === 'function'")
        pg.evaluate('part("brief").then((m) => m.briefOpen("fresh"))')
        card = pg.locator(".brief .dec").nth(2)
        card.wait_for()
        cut = "(e) => e.scrollHeight > e.clientHeight + 1"
        assert pg.locator(".brief .dec").first.locator(".rd").count() == 0                   # короткому кнопка не нужна
        text, btn = card.locator(".dt"), card.locator(".rd")
        if size[0] < 900:                                                                    # узкий экран — кнопка
            assert btn.inner_text().startswith("Прочитать полностью · ") and btn.bounding_box()["height"] >= 36
            assert text.evaluate(cut)
            btn.click()
            assert btn.inner_text() == "Свернуть" and btn.get_attribute("aria-expanded") == "true"
        else:                                                                                # широкий — влез и так
            assert btn.count() == 0
        assert not text.evaluate(cut) and text.inner_text().endswith("Последняя строка пункта.")
        assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        card.locator('[data-a="yes"]').click()
        note = pg.locator(".sheet.ask .ask-note")
        assert note.inner_text().endswith("Последняя строка пункта.") and len(note.inner_text()) > 400
        end = "(e) => { e.scrollTop = e.scrollHeight; return e.scrollTop + e.clientHeight >= e.scrollHeight - 2; }"
        assert note.evaluate(end)                                                            # долистывается до конца
        for sel in ("[data-no]", "[data-yes]"):                                              # а кнопки всегда на экране
            r = pg.locator(f".sheet.ask {sel}").bounding_box()
            assert r and r["y"] >= 0 and r["y"] + r["height"] <= size[1]
        assert "danger" not in pg.locator(".sheet.ask [data-yes]").get_attribute("class")    # ничего не удаляется
        pg.locator(".sheet.ask [data-no]").click()
        assert pg.locator(".brief .dec").count() == 3
    finally:
        pg.close()


def test_e2e_item_being_read_survives_the_quiet_refresh(demo):
    b, url = demo
    pg = b.new_page(viewport={"width": 390, "height": 844})
    try:
        pg.goto(url.replace("&drafts", "&dev&brief=long"))
        pg.wait_for_function("typeof part === 'function'")
        pg.evaluate('part("brief").then((m) => m.briefOpen("fresh"))')
        pg.wait_for_selector(".brief .dec .rd")
        pg.click(".brief [data-bx]")
        pg.evaluate("""() => { const was = window.api;
          window.api = (p, b) => p.split("?")[0] !== "/api/brief" ? was(p, b)
            : was(p, b).then((d) => ({ ...d, brief: { ...d.brief, headline: "Обновилось." } })); }""")
        pg.evaluate("""() => part("brief").then((m) => { m.briefOpen();
          document.querySelector(".brief .dec .rd").click(); })""")
        pg.wait_for_function("document.querySelector('.brief .bl')?.innerText.includes('Обновилось')")
        assert pg.locator(".brief .dec.open .rd").inner_text() == "Свернуть"                 # человек дочитывает
    finally:
        pg.close()
