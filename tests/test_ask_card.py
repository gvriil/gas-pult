"""Карточка просьбы агента — в Telegram и в панели (владелец 30.12: «если предлагается что-то подтвердить, нужно иметь
возможность его полностью прочитать»).

Бот: просьба приходит словами и целиком, длинная — файлом; кнопка отвечает только на ту просьбу, которую человек
прочитал. Сервер: /api/ask и /api/screen отдают полный текст, нажатие с чужим отпечатком (``sig``) не проходит.
Страница: начало просьбы и «Прочитать полностью» — окно со всем текстом и кнопками решения. Чтение самого экрана —
tests/test_ask_full.py."""

import contextlib
import html
import json
import re
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_ask_full import COMMAND, LETTER, NEW_FILE, Window, field, paint, read, screen, tall
from test_question_buttons import ROOT, web  # noqa: F401
from test_simple_mode import call, dirs, server  # noqa: F401

from gas_pult import askcard, askfull, humanize, tglinks
from gas_pult.bot import Pult
from gas_pult.routes import sessions as routes
from gas_pult.telegram import TelegramError

sys.path.insert(0, str(ROOT / "tools"))
import ask_demo  # образцы для демо — tools/ask_demo.py

URL = "https://pult.example.com/?win=shop"
DONE = ["● Готово", "", "❯ "]
CHANGED = "Этот запрос уже изменился — обновите экран"


class Chat(Window):
    """Окно, в котором можно ответить: стрелки двигают ❯, Enter ставит отметку или закрывает просьбу, Esc закрывает."""
    all_spaces = contextlib.nullcontext

    def scope(self, slug):
        return contextlib.nullcontext()

    def windows(self):
        return [self.window("@1")]

    def show(self, low, high=None):
        self.low, self.high, self.busy = low, high or low, self.busy + 1

    def keys(self, wid, *keys):
        super().keys(wid, *keys)
        for k in keys:
            self.show(*(self.after(x, k) for x in (self.low, self.high)))

    @staticmethod
    def after(rows: list[str], key: str) -> list[str]:
        ask = max(i for i, x in enumerate(rows) if re.search(r"Do you want|Would you like|\?$", x))
        items = [i for i, x in enumerate(rows) if i > ask and (
            re.match(r"\s*(❯ )?\d+\. ", x) or x.replace("❯", "").strip() == "Submit")]
        cur, out = next(i for i in items if "❯" in rows[i]), list(rows)
        if key in ("Up", "Down"):
            to = items[items.index(cur) + (1 if key == "Down" else -1)]
            out[cur], out[to] = out[cur].replace("❯", " ", 1), re.sub(r"  (\S)", r"❯ \1", out[to], count=1)
        elif key == "Enter" and "[" in rows[cur]:
            out[cur] = rows[cur].replace("[ ]", "[+]").replace("[✔]", "[ ]").replace("[+]", "[✔]")
        else:
            out = DONE
        return out


def chat(name: str) -> Chat:
    return Chat(screen(f"full358_{name}"), screen(f"full358_{tall(name)}"))


def demo(name: str) -> Chat:
    return Chat(ask_demo.screens()[name])


def plain(text: str) -> str:
    return html.unescape(askcard.TAGS.sub("", text))


def labels(markup: dict) -> list[list[str]]:
    return [[b["text"] for b in row] for row in markup["inline_keyboard"]]


# ---------- образцы демо — тот же разбор, что на сервере ----------

def test_demo_page_has_the_same_asks():
    js = (ROOT / "src/gas_pult/web/js/demo.js").read_text(encoding="utf-8")
    assert ask_demo.line() in js.splitlines(), "обновите: PYTHONPATH=src python tools/ask_demo.py"
    a = ask_demo.asks()
    assert field(a["mail"], "text") == ask_demo.LETTER and a["command"]["target"] == ask_demo.COMMAND
    assert field(a["plan"], "plan") == ask_demo.PLAN and "+Срок работ — 5 рабочих дней." in field(a["edit"], "diff")
    assert all(x in a["ask"]["title_ru"] for x in ask_demo.REPORT)
    assert not any("cut" in x for x in a.values())


# ---------- карточка в Telegram: весь текст, целые теги, короткие данные кнопок ----------

@pytest.mark.parametrize("name,whole", [
    ("mail", [ask_demo.LETTER, "Кому: anna@example.com\nТема: Переезд сайта на новый сервер: сроки и стоимость"]),
    ("command", [ask_demo.COMMAND, "Зачем: Собрать магазин и выложить на сервер"]), ("plan", [ask_demo.PLAN]),
    ("edit", ["predlozhenie.md", "-Стоимость — 62 000 ₽, предоплата 100 %.",
              "+Стоимость — 48 000 ₽, предоплата 50 %."]),
    ("ask", [*ask_demo.REPORT,
             "2. Краткая сводка\nОдин экран телефона: решения, готовое и застрявшее по одной строке."]),
    ("many", ["Какие разделы нужны в отчёте?", "3. Люди\nКому ответить сегодня и кто ждёт дольше двух дней."])])
def test_card_has_the_whole_text(name, whole):
    text, kw, doc = askcard.card(ask_demo.asks()[name], "Магазин <b> & сайт", "@1", URL)
    assert doc is None and kw["parse_mode"] == "HTML" and "Магазин <b> & сайт" in plain(text)
    assert all(x in plain(text) for x in whole)
    data = [b.get("callback_data", "") for row in kw["reply_markup"]["inline_keyboard"] for b in row]
    assert all(len(x.encode()) <= 64 for x in data)                            # предел Telegram
    assert labels(kw["reply_markup"])[-1] == ["📱 Открыть чат", "🖥 Экран"]


def test_long_letter_goes_in_several_messages_with_whole_tags():
    text = askcard.card(read("mail_tall"), "Магазин", "@1")[0]
    parts = tglinks.split_html(text)
    assert len(parts) == 2 and all(len(x.encode("utf-16-le")) // 2 <= 4096 for x in parts)
    for x in parts:
        opened = []
        for close, tag in re.findall(r"<(/?)(b|pre|code|blockquote)>", x):
            assert not close or opened.pop() == tag
            opened += [] if close else [tag]
        assert not opened
    assert re.sub(r"\s", "", LETTER) in re.sub(r"\s", "", "".join(plain(x) for x in parts))


def test_very_long_ask_is_a_file_and_its_beginning():
    big = "\n".join(f"echo '<{i}> строка большой команды & ещё немного текста'" for i in range(1, 401))
    a = askfull.read(paint(big, 400))
    text, _, doc = askcard.card(a, "Магазин", "@1")
    assert doc[0] == "prosba.txt" and big in doc[1].decode("utf-8-sig") and doc[1].startswith("\ufeff".encode())
    assert len(text) < 4096 and "echo '<1> строка" in plain(text) and plain(text).endswith("Весь текст — в файле выше.")
    whole, _, none = askcard.card(a, "Магазин", "@1", room=0)                  # файл не ушёл — всё сообщениями
    assert none is None and big in plain(whole)


def test_buttons_are_words():
    rows = {k: labels(askcard.buttons(a, "@1", URL))[:-1] for k, a in ask_demo.asks().items()}
    assert rows["mail"] == [["✅ Да", "⛔ Нет"], ["Да, и больше не спрашивать о таком"]]
    assert rows["plan"] == [["Да, и дальше пусть решает сам"], ["Да, но спрашивать перед правками"],
                            ["✏️ Поправить план"]]
    assert rows["ask"] == [["1. Только решения"], ["2. Краткая сводка"], ["3. Полный отчёт"], ["✏️ Свой вариант"]]
    assert rows["many"] == [["✅ 1. Деньги"], ["☐ 2. Задачи"], ["✅ 3. Люди"], ["✏️ Свой вариант"],
                            ["➡️ Отправить ответы"]]


# ---------- бот: одна просьба — одно сообщение, ответ — только на прочитанное ----------

@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setattr(askfull, "WAIT", 0.3)
    monkeypatch.setattr(askfull, "SETTLE", 0.1)
    monkeypatch.setattr(Pult, "GONE", 0.4)
    p = Pult.__new__(Pult)
    p.cfg, p.home, p.locks = SimpleNamespace(owners=[1], data=tmp_path), str(tmp_path), tmp_path / "locks"
    p.hold = lambda _wid: contextlib.nullcontext()
    p.label = lambda _w: "Магазин"
    p.channels = lambda _chat, _kind: {"telegram", "push"}
    p.panel_url = lambda _view="": "https://pult.example.com/"
    p.push_one, p.product_pick, p.api = Mock(), Mock(), Mock(return_value={"message_id": 90})
    ids = iter(range(41, 99))
    p.send = Mock(side_effect=lambda *_a, **_k: {"message_id": next(ids)})
    p.shown = {}
    return p


def look(p):
    """Монитор бота увидел экран."""
    p.show_dialog(p.tmux.window("@1"), "\n".join(p.tmux.low), p.shown)


def card(p, n: int = -1) -> tuple[str, dict]:
    return plain(p.send.call_args_list[n].args[1]), p.send.call_args_list[n].kwargs.get("reply_markup")


def press(p, label: str, markup: dict, uid: int = 1):
    data = next(b["callback_data"] for row in markup["inline_keyboard"] for b in row if b["text"] == label)
    p.on_callback({"id": "q", "from": {"id": uid}, "data": data, "message": {"chat": {"id": 1}, "message_id": 41}})


def under(p) -> list[str]:
    """Подписи кнопок, которые бот поставил под карточкой последними."""
    edits = [c for c in p.api.call_args_list if c.args[0] == "editMessageReplyMarkup"]
    return [x for row in labels(edits[-1].kwargs["reply_markup"]) for x in row] if edits else []


def test_letter_comes_whole_and_once(bot):
    bot.tmux = chat("mail")                                                    # на экране 80×24 — только конец письма
    assert "Абзац 1." not in "\n".join(bot.tmux.low)
    look(bot)
    look(bot)
    text, markup = card(bot)
    assert LETTER in text and "Кому: anna@example.com\nТема: Длинное письмо" in text
    assert labels(markup)[0] == ["✅ Да", "⛔ Нет"] and markup["inline_keyboard"][-1][0]["web_app"]["url"] == URL
    bot.send.assert_called_once()
    bot.push_one.assert_called_once()
    bot.tmux.show(screen("full358_bash"), screen("full358_bash_tall"))         # следующая просьба — новое сообщение
    look(bot)
    assert bot.send.call_count == bot.push_one.call_count == 2 and COMMAND in card(bot)[0]


def test_yes_is_pressed_once_and_the_card_says_so(bot):
    bot.tmux = chat("mail")
    look(bot)
    markup, keys, twice = card(bot)[1], bot.tmux.keys, []

    def slow(wid, *k):                                                         # второе нажатие, пока идёт первое
        if not twice:
            twice.append(1)
            press(bot, "✅ Да", markup)
        keys(wid, *k)
    bot.tmux.keys = slow
    press(bot, "✅ Да", markup, uid=2)                                          # не владелец
    assert not bot.tmux.keys_sent
    press(bot, "✅ Да", markup)
    assert bot.tmux.keys_sent == ["Enter"] and under(bot) == ["✓ Вы ответили: Да"]
    bot.product_pick.assert_called_once_with(1, "@1", n="1", key="")
    press(bot, "✅ Да", markup)                                                 # старая карточка
    assert bot.tmux.keys_sent == ["Enter"] and under(bot) == ["Уже не ждёт ответа"]
    assert bot.send.call_count == 1


def test_no_is_reached_with_arrows(bot):
    bot.tmux = chat("bash")
    look(bot)
    press(bot, "⛔ Нет", card(bot)[1])
    assert bot.tmux.keys_sent == ["Down", "Down", "Down", "Enter"] and under(bot) == ["✓ Вы ответили: Нет"]


def test_yes_does_not_go_to_another_letter_with_the_same_end(bot):
    """На экране 80×24 конец письма прежний, а получатель уже другой: «Да» нажимать нельзя."""
    bot.tmux = chat("mail")
    look(bot)
    markup = card(bot)[1]
    bot.tmux.high = [x.replace("anna@example.com", "boris@example.com") for x in bot.tmux.high]
    press(bot, "✅ Да", markup)
    assert not bot.tmux.keys_sent and under(bot) == ["Запрос изменился — ответ не отправлен"]
    look(bot)                                                                  # новая просьба — новым сообщением
    assert bot.send.call_count == 2 and "Кому: boris@example.com" in card(bot)[0]


def test_yes_waits_until_the_letter_is_read_again(bot):
    bot.tmux = chat("mail")
    look(bot)
    markup, bot.tmux.panes = card(bot)[1], 2                                   # окно разделили: целиком не прочитать,
    bot.tmux.busy += 1                                                         # а в нём что-то уже напечатано
    press(bot, "✅ Да", markup)
    assert not bot.tmux.keys_sent and not under(bot) and card(bot)[0] == Pult.UNREAD + "."
    bot.tmux.panes = 1
    press(bot, "✅ Да", markup)
    assert bot.tmux.keys_sent == ["Enter"] and under(bot) == ["✓ Вы ответили: Да"]


def test_window_is_closed(bot):
    bot.tmux = chat("mail")
    look(bot)
    bot.tmux.window = lambda _wid: None
    press(bot, "✅ Да", card(bot)[1])
    assert under(bot) == ["Этого окна уже нет"] and not bot.tmux.keys_sent


def test_marks_change_only_the_buttons(bot):
    bot.tmux = demo("many")
    look(bot)
    markup = card(bot)[1]
    press(bot, "☐ 2. Задачи", markup)
    assert under(bot)[:3] == ["✅ 1. Деньги", "✅ 2. Задачи", "✅ 3. Люди"] and bot.tmux.keys_sent == ["Down", "Enter"]
    bot.tmux.show(ask_demo.screens()["many"])                                  # отметку сняли в самом окне
    look(bot)
    assert under(bot)[1] == "☐ 2. Задачи" and bot.send.call_count == bot.push_one.call_count == 1
    press(bot, "➡️ Отправить ответы", markup)
    assert bot.tmux.low == DONE and under(bot) == ["✓ Вы ответили: Отправить ответы"]


def test_plan_can_be_corrected_with_words(bot):
    bot.tmux = chat("plan")
    look(bot)
    text, markup = card(bot)
    assert "45. Шаг 45: записать итоги переезда." in text
    press(bot, "✏️ Поправить план", markup)
    assert bot.tmux.keys_sent == ["Escape"] and under(bot) == ["✓ Вы ответили: Поправить план"]
    text, markup = card(bot)
    assert text.startswith("✏️ Напишите, что поправить в плане — ответом на это сообщение") and markup == {
        "force_reply": True}


def test_same_command_asked_again_is_a_new_message(bot):
    bot.tmux = chat("bash")
    look(bot)
    press(bot, "✅ Да", card(bot)[1])
    bot.tmux.show(screen("full358_bash"), screen("full358_bash_tall"))         # агент просит о том же ещё раз
    look(bot)
    look(bot)
    assert bot.send.call_count == 2 and COMMAND in card(bot)[0]


def test_file_did_not_go_so_the_text_does(bot):
    big = "\n".join(f"echo 'строка {i}: большая учебная команда'" for i in range(1, 401))
    bot.tmux = Chat(paint(big, 400))
    look(bot)
    doc = bot.api.call_args
    assert doc.args[0] == "sendDocument" and big in doc.kwargs["files"]["document"][1].decode("utf-8-sig")
    assert big not in card(bot)[0]
    bot.shown, bot.api = {}, Mock(side_effect=TelegramError("sendDocument", "сбой"))
    look(bot)
    assert big in card(bot)[0]


def test_unread_ask_is_still_shown(bot, capsys):
    """Окно не прочиталось — человек всё равно узнаёт: снимком экрана, как раньше. Готовую карточку снимок не меняет."""
    bot.tmux = chat("mail")
    bot.screen_msg = Mock(return_value=("снимок", {"parse_mode": "HTML"}))
    good, bot.card_ask = bot.card_ask, Mock(side_effect=OSError("tmux"))
    look(bot)
    assert card(bot)[0] == "снимок" and "ask: OSError" in capsys.readouterr().out
    bot.card_ask = good
    look(bot)
    assert LETTER in card(bot)[0] and bot.send.call_count == 2                 # прочиталось — карточка новым сообщением
    bot.card_ask = Mock(side_effect=OSError("tmux"))
    look(bot)
    assert bot.send.call_count == 2


# ---------- сервер: полный текст и защита нажатия ----------

@pytest.fixture
def panel(server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(askfull, "WAIT", 0.3)
    monkeypatch.setattr(askfull, "SETTLE", 0.1)
    p, base, _ = server
    t = chat("mail")
    monkeypatch.setattr(p, "tmux", t)
    monkeypatch.setattr(p.pult, "tmux", t)

    def ask(path, body=None, uid=1):
        return call(base, path, body, p.auth.issue(uid))
    return SimpleNamespace(tmux=t, call=ask)


def test_panel_gets_the_whole_text(panel, monkeypatch):
    code, d = panel.call("/api/screen?w=@1")
    assert code == 200 and field(d["ask"], "text") == LETTER and "Абзац 1." not in "\n".join(d["lines"])
    monkeypatch.setattr(routes, "ASK_PART", 1000)                              # опрос экрана — с началом просьбы
    a = panel.call("/api/ask?w=@1", uid=3)[1]["ask"]
    assert a["more"] and len(field(a, "text")) < 1100 and field(a, "to") == "anna@example.com"
    full = panel.call("/api/ask?w=@1&full=1", uid=3)[1]["ask"]                 # «Прочитать полностью» — и наблюдателю
    assert "more" not in full and field(full, "text") == LETTER and full["sig"] == a["sig"] == d["ask"]["sig"]


def test_secrets_do_not_reach_the_page(panel):
    key = "sk-ant-api03-" + "x" * 40
    panel.tmux.show(paint(f"curl -H 'x-api-key: {key}' https://example.com", 400))
    a = panel.call("/api/ask?w=@1&full=1")[1]["ask"]
    assert key not in json.dumps(a) and "https://example.com" in a["target"]


def test_press_only_on_the_ask_that_was_read(panel):
    sig = panel.call("/api/ask?w=@1")[1]["ask"]["sig"]
    high = panel.tmux.high
    panel.tmux.high = [x.replace("anna@example.com", "boris@example.com") for x in high]
    for path, body in (("/api/select", {"n": "1", "go": True}), ("/api/key", {"key": "Escape"})):
        code, d = panel.call(path, {"w": "@1", "sig": sig, **body})
        assert code == 400 and d["error"] == CHANGED and not panel.tmux.keys_sent, path
    panel.tmux.high = high
    assert panel.call("/api/select", {"w": "@1", "n": "1", "sig": sig}, uid=3)[0] == 403      # наблюдатель не отвечает
    assert panel.call("/api/select", {"w": "@1", "n": "1", "go": True, "sig": sig})[0] == 200
    assert panel.tmux.keys_sent == ["Enter"]
    assert panel.call("/api/key", {"w": "@1", "key": "Escape", "sig": sig})[0] == 400          # уже ответили
    assert panel.tmux.keys_sent == ["Enter"]


# ---------- страница: «Прочитать полностью» и кнопки решения ----------

SPY = """() => { window.__sent = []; const f = window.demoApi; window.demoApi = (p, b) => {
  if (p === "/api/select" || p === "/api/key") {
    __sent.push({ p, ...b });
    if (window.__other) { window.__next = window.__other; window.__other = null;
      return Promise.reject(new Error("Этот запрос уже изменился — обновите экран")); } }
  if (window.__next && p.startsWith("/api/ask")) return Promise.resolve({ ask: window.__next });
  return f(p, b); }; }"""
FITS = """() => { const s = document.querySelector(".ask-read .sheet").getBoundingClientRect(),
  g = document.querySelector(".ask-read .ar-go").getBoundingClientRect(), b = document.querySelector(".ask-read .ar-b");
  b.scrollTop = b.scrollHeight;
  return [s.top >= 0 && s.bottom <= innerHeight, g.height > 40 && g.bottom <= innerHeight,
    b.scrollHeight - b.clientHeight, document.documentElement.scrollWidth <= innerWidth]; }"""


@pytest.fixture
def pages(web):  # noqa: F811
    sync_api = pytest.importorskip("playwright.sync_api")
    errs = []
    with sync_api.sync_playwright() as p:
        br = p.chromium.launch()

        def go(args: str, card: str, w: int = 390, h: int = 844):
            pg = br.new_page(viewport={"width": w, "height": h})
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"{web}&{args}")
            pg.wait_for_selector(card, timeout=10000)
            pg.evaluate(SPY)
            return pg
        yield go
        br.close()
    assert not errs, errs


def open_read(pg, where: str):
    pg.click(f"{where} [data-askread]")
    pg.wait_for_selector(".ask-read [data-ar]:not([disabled])", timeout=5000)
    pg.wait_for_function("() => document.querySelector('.ask-read .sheet').getAnimations().every("
                         "(a) => a.playState === 'finished')")                 # окно выехало до конца


def test_e2e_read_and_answer(pages):
    asks = ask_demo.asks()
    for args, box in (("open=@2&tool=mail", ".ask.tc"), ("simple=1&open=@2&ask=mail", ".s-ask")):
        for w, h in ((390, 844), (1440, 900)):
            pg = pages(args, f"{box} [data-askread]", w, h)
            size = f"{asks['mail']['size']:,}".replace(",", "\u00a0")
            assert pg.inner_text(f"{box} .ab-read").strip() == f"Прочитать полностью · {size} зн."
            assert "Кому: anna@example.com" in pg.inner_text(box)              # главное видно и на карточке
            assert pg.locator(box).bounding_box()["height"] <= h * 0.61        # переписку карточка не закрывает
            open_read(pg, box)
            assert ask_demo.LETTER in pg.evaluate("() => document.querySelector('.ask-read .ab-text').textContent")
            inside, buttons, scrolls, narrow = pg.evaluate(FITS)
            assert inside and buttons and narrow and (scrolls > 0 or w > 390)  # кнопки на месте, пока текст листают
            pg.click(".ask-read .ar-go .scn-opt.yes")
            pg.wait_for_selector(".ask-read", state="detached", timeout=5000)
            assert pg.evaluate("() => __sent.map((x) => [x.p, x.w, x.n, x.sig])") == [
                ["/api/select", "@2", "1", asks["mail"]["sig"]]]
            pg.close()


def test_e2e_ask_changed_while_reading(pages):
    """Пока человек читал письмо, агент попросил о другом: «Да» не ушло, в окне — новая просьба."""
    asks = ask_demo.asks()
    pg = pages("open=@2&tool=mail", ".ask.tc [data-askread]")
    open_read(pg, ".ask.tc")
    assert pg.evaluate("() => document.querySelector('.ask-read .sheet').contains(document.activeElement)")
    pg.evaluate("a => { window.__other = a; }", asks["command"])
    pg.click(".ask-read .ar-go .scn-opt.yes")
    pg.wait_for_function("t => document.querySelector('.ask-read .tc-target')?.textContent === t", arg=ask_demo.COMMAND)
    assert "Просьба изменилась — прочитайте новую" in pg.inner_text("body")
    pg.click(".ask-read .ar-go .scn-opt.yes:not([disabled])")
    pg.wait_for_selector(".ask-read", state="detached", timeout=5000)
    assert pg.evaluate("() => __sent.map((x) => x.sig)") == [asks["mail"]["sig"], asks["command"]["sig"]]


def test_e2e_plan_and_question(pages):
    pg = pages("open=@2&tool=plan", ".ask.cc [data-askread]")
    open_read(pg, ".ask.cc")
    text = pg.evaluate("() => document.querySelector('.ask-read .ar-b').textContent")
    assert "5. Ночью переключить адрес и смотреть за ошибками две недели." in text
    assert "адрес обновится не сразу" in text
    pg.click(".ask-read [data-armore]")                                        # «Ещё» — пункты «без вопросов»
    assert "Да, и дальше пусть решает сам" in pg.inner_text(".ask-read .ar-opts")
    pg.focus(".ask-read .ar-b")
    pg.keyboard.press("Escape")                                                # фокус — туда, откуда открыли
    assert pg.locator(".ask-read").count() == 0
    assert pg.evaluate("() => document.activeElement.matches('[data-askread]')")
    assert pg.evaluate("() => __sent.length") == 0
    pg.close()
    pg = pages("simple=1&open=@2&ask=ask", ".s-ask [data-askread]")            # вопрос: варианты — сразу под ним
    open_read(pg, ".s-ask")
    assert all(x in pg.inner_text(".ask-read .ar-q") for x in ask_demo.REPORT)
    pg.click(".ask-read .ar-opts .scn-opt >> text=Краткая сводка")
    pg.wait_for_selector(".ask-read", state="detached", timeout=5000)
    assert pg.evaluate("() => __sent.map((x) => x.n)") == ["2"]


def test_e2e_list_of_waiting_and_viewer(pages):
    """«Ждут вашего Да»: письмо другого агента читается, не уходя из своего чата. Наблюдатель читает, но не отвечает."""
    pg = pages("simple=1&open=@3&ask=mail", "#sYes [data-askread]")
    assert pg.locator("#sYes [data-yes]").count() == 1
    open_read(pg, "#sYes")
    assert pg.inner_text(".ask-read .ar-from").startswith("из чата «")
    pg.click(".ask-read .ar-go .scn-opt.yes")
    pg.wait_for_selector(".ask-read", state="detached", timeout=5000)
    assert pg.evaluate("() => [__sent.map((x) => x.w), SIM.w]") == [["@2"], "@3"]
    pg.close()
    pg = pages("simple=1&open=@2&ask=mail", ".s-ask [data-askread]")
    pg.evaluate("() => { meta.role = 'viewer'; document.getElementById('sAsk').dataset.sig = ''; sAsk(); }")
    pg.click(".s-ask [data-askread]")
    pg.wait_for_function("t => document.querySelector('.ask-read .ar-b')?.textContent.includes(t)",
                         arg=ask_demo.LETTER[-60:])
    assert pg.inner_text(".ask-read .ar-go").strip() == "Доступ только на просмотр"
    assert pg.locator(".ask-read [data-ar]").count() == 0


def test_e2e_new_file_is_not_only_a_name(pages):
    """Новый файл: раньше на карточке было только его имя."""
    pg = pages("open=@2&tool=mail", ".ask.tc [data-askread]")
    pg.evaluate("a => { setAsk(toolCard(a), 'file'); window.__next = a; }", read("file_tall"))
    assert "Строка 1 — текст нового файла" in pg.inner_text(".ask.tc")
    open_read(pg, ".ask.tc")
    assert NEW_FILE in pg.evaluate("() => document.querySelector('.ask-read .ar-b').textContent")


# Пометка «видно не всё»: не в прокрутке, целиком на экране и выше кнопок решения; последнее — высота карточки.
NOTE = """(q) => { const box = document.querySelector(q), top = (x) => x.getBoundingClientRect().top;
  const n = box.querySelector(".ab-cut"), r = n.getBoundingClientRect();
  return [!n.closest(".ask-b"), r.height > 0 && r.top >= top(box) && r.bottom <= innerHeight,
    [...box.querySelectorAll("button:not([data-askread])")].every((b) => top(b) >= r.bottom),
    box.getBoundingClientRect().height]; }"""
PUT = {".ask.tc": "a => { setAsk(toolCard(a), 'cut'); window.__next = a; }",
       ".s-ask": "a => { SIM.ask = window.__next = a; document.getElementById('sAsk').dataset.sig = ''; sAsk(); }"}


@pytest.mark.parametrize("key", ["window", "hidden", "several", "code"])
def test_e2e_not_everything_is_seen_before_yes(pages, key):
    """Показана не вся просьба — человек узнаёт об этом до «Да», ничего не листая: пометка была последней строкой в
    прокрутке (снимки 30.12)."""
    a = {**ask_demo.asks()["command"], "cut": {"key": key, **humanize.text(f"ask.cut.{key}")}}
    for args, box in (("open=@2&tool=command", ".ask.tc"), ("simple=1&open=@2&ask=command", ".s-ask")):
        for w, h in ((390, 844), (1440, 900)):
            pg = pages(args, f"{box} [data-askread]", w, h)
            pg.evaluate(PUT[box], a)
            assert pg.inner_text(f"{box} .ab-cut").strip() == a["cut"]["ru"]
            outside, seen, above, height = pg.evaluate(NOTE, box)
            assert outside and seen and above and height <= h * 0.61, (box, w, outside, seen, above, height)
            open_read(pg, box)
            assert pg.evaluate("() => document.querySelector('.ask-read .ar-b > *').className") == "ab-cut"
            assert pg.inner_text(".ask-read .ab-cut").strip() == a["cut"]["ru"]
            pg.close()
