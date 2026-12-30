"""Вопросы и план Claude Code 2.1.358 (30.12): подсказки внизу стали строчными («↑/↓ to navigate · enter to select · esc
to cancel»), шапка — «Ask · Отчёт», у варианта — пояснение на несколько строк, а в вопросе с несколькими ответами —
отметки «[✔]» и строка «Next» / «Submit» без номера. Пульт такой экран вопросом не считал: в Telegram и в список чатов
он не попадал, а сообщение, посланное в окно, закрывало его клавишей Esc — вопрос или план пропадал.

Образцы — настоящие экраны (tests/fixtures/cc_screens/ask358_*, plan358_*; число — ширина окна, имя в пути заменено)."""

import contextlib
import types

import pytest
from test_question_buttons import CC, ROOT, MenuTmux, screen, web  # noqa: F401

from gas_pult import bot, harness, humanize, webapp
from gas_pult.panel import sessions as panel_sessions

ASKS = ["ask358_long", "ask358_long_full", "ask358_two", "ask358_marks", "ask358_answers", "ask358_one", "ask358_46",
        "ask358_38", "ask358_typed", "ask358_typed_multi"]
PLANS = ["plan358_80", "plan358_60", "plan358_46", "plan358_38"]


def rows(name: str) -> list[str]:
    return [x for x in screen(name) if x.strip()]             # tmux.screen пустые строки выбрасывает


def opts(a: dict) -> list[tuple]:
    return [(o["key"], o["label_ru"], o["send"]) for o in a["options"]]


# ---------- окно «ждёт ответа», а текст человека его не закрывает ----------

@pytest.mark.parametrize("name", ASKS + PLANS)
def test_window_waits_for_answer(name):
    scr = "\n".join(rows(name)[-15:])
    assert humanize.DIALOG.search(scr) and bot.QUESTION.search(scr) and not bot.free(scr)
    assert harness.of({"cmd": "claude"}).waiting(scr)


@pytest.mark.parametrize("name", ["ask358_long", "ask358_marks", "ask358_answers", "plan358_80", "plan358_38"])
def test_text_does_not_close_question(name):
    sent = []
    p = bot.Pult.__new__(bot.Pult)
    p.tmux = types.SimpleNamespace(window=lambda wid: {"id": wid, "cmd": "claude"},
                                   screen=lambda wid, n=15: rows(name)[-n:],
                                   keys=lambda *a: sent.append(a), paste=lambda *a, **k: sent.append(a))
    with pytest.raises(bot.AwaitsChoice):
        p.ready_for_text("@1")
    assert sent == []                                        # ни Esc, ни вставки


@pytest.mark.parametrize("name", ["menu358_theme", "menu358_export", "menu358_memory"])
def test_menu_opened_by_human_is_not_a_question(name):
    """/theme, /export, /memory — с той же подсказкой, но их открыл человек: не уведомляем, перед текстом закрываем."""
    sent, menu = [], rows(name)
    p = bot.Pult.__new__(bot.Pult)
    p.tmux = types.SimpleNamespace(window=lambda wid: {"id": wid, "cmd": "claude"},
                                   screen=lambda wid, n=15: ["❯ ", "  ? for shortcuts"] if sent else menu[-n:],
                                   keys=lambda *a: sent.append(a))
    assert not harness.of({"cmd": "claude"}).waiting("\n".join(menu))
    p.ready_for_text("@1")
    assert sent == [("@1", "Escape")]


def test_own_answer_typed_in_terminal():
    a, b = humanize.parse(rows("ask358_typed")), humanize.parse(rows("ask358_typed_multi"))
    assert a["kind"] == b["kind"] == "question" and a["options"][-1]["label_ru"] == "мой ответ словами"
    assert [(o["label_ru"], o.get("on")) for o in b["options"]][-2:] == [("мой ответ словами", True),
                                                                       ("Отправить ответы", None)]


def test_hint_inside_a_sentence_is_not_a_question():
    scr = "● Внизу меню написано: ↑/↓ to navigate · enter to select · esc to cancel\n\n❯ \n  ? for shortcuts"
    assert not humanize.DIALOG.search(scr) and not bot.QUESTION.search(scr)


# ---------- вопрос целиком, пояснения и отметки ----------

def test_long_question_with_notes():
    a = humanize.parse(rows("ask358_long_full"))
    assert a["kind"] == "question" and a["header"] == "Отчёт"
    assert a["title_ru"].startswith("Утренний отчёт задаёт порядок") and a["title_ru"].endswith("каждый день?")
    assert "│" not in a["title_ru"] and len(a["title_ru"]) > 700
    assert [o["label_ru"] for o in a["options"]] == ["Только решения", "Краткая сводка", "Полный отчёт",
                                                     "Сводка и файл", "Свой вариант"]
    assert a["options"][1]["note_ru"].startswith("Отчёт покажет решения") and \
        a["options"][1]["note_ru"].endswith("Подробности будут доступны по ссылкам.")


def test_question_cut_by_window_height_says_so():
    a = humanize.parse(rows("ask358_long"))                    # 80×24: начало вопроса за верхним краем окна
    assert a["kind"] == "question" and a["title_ru"].startswith("…") and a["title_ru"].endswith("каждый день?")
    assert a["options"][0]["note_ru"].endswith("сами, когда захотите.") and len(a["options"]) == 5


def test_two_questions_and_words_in_chat_above():
    a = humanize.parse(rows("ask358_two"))                     # выше в переписке — те же слова «Формат отчёта?»
    assert (a["header"], a["title_ru"]) == ("Формат, Срок", "Формат отчёта?") and "rev" not in a
    assert opts(a) == [("q1", "PDF", {"n": "1"}), ("q2", "Word", {"n": "2"}),
                       ("type", "Свой вариант", {"key": "Escape", "compose": True})]


def test_several_answers_have_marks_and_next():
    a = humanize.parse(rows("ask358_marks"))
    assert a["title_ru"] == "Срок отчёта?" and [o.get("on") for o in a["options"]] == [False, True, None, None]
    assert a["options"][-1]["key"] == "next" and a["options"][-1]["send"] == {"text": "Next"}
    other = [x.replace("[ ] Сегодня", "[✔] Сегодня") for x in rows("ask358_marks")]
    b = humanize.parse(other)
    assert b["sig"] == a["sig"] and (a["rev"], b["rev"]) == ("01", "11")       # вопрос тот же, сменились отметки


def test_single_question_with_marks_ends_with_submit():
    a = humanize.parse(rows("ask358_one"))                     # ❯ стоит на строке «Submit» без номера
    assert (a["header"], a["title_ru"]) == ("Отчёты", "Какие отчёты присылать утром?")
    assert a["options"][-1]["key"] == "submit" and a["options"][-1]["send"] == {"text": "Submit"}


def test_answers_are_shown_before_submit():
    a = humanize.parse(rows("ask358_answers"))
    assert a["kind"] == "submit" and a["said"] == "Формат: PDF\nСрок: Сегодня"
    assert opts(a) == [("submit", "Отправить ответы", {"n": "1"}), ("cancel", "Отмена", {"n": "2"})]
    assert humanize.parse(screen("submit"))["said"] == "● Формат? → PDF\n● Срок? → Сегодня"      # вид 2.1.330


@pytest.mark.parametrize("name", ["ask358_46", "ask358_38"])
def test_narrow_window(name):
    a = humanize.parse(rows(name))
    assert (a["header"], a["title_ru"]) == ("Срок", "Когда прислать отчёт?")
    assert [(o["label_ru"], o["note_ru"]) for o in a["options"][:2]] == [("Сегодня", "До вечера."),
                                                                         ("Завтра", "Утром.")]


def test_words_of_the_question_do_not_change_its_kind():
    """Вопрос пишет модель: «Do you want to proceed?» в его тексте — не разрешение на команду."""
    text = [x.replace("Формат отчёта?", "Bash command: Do you want to proceed?") for x in rows("ask358_two")]
    a = humanize.parse(text, target=True)
    assert a["kind"] == "question" and "target" not in a


def test_menu_longer_than_nine_items():
    menu = [" Do you want to choose?"] + [f" {'❯' if i == 1 else ' '}{i:>2}. Пункт {i}" for i in range(1, 12)]
    got, first = humanize._options([humanize.tidy(x) for x in menu], menu)
    assert [o["n"] for o in got] == list(range(1, 12)) and first == 1


@pytest.mark.parametrize("name", PLANS)
def test_plan(name):
    a = humanize.parse(rows(name))
    assert a["kind"] == "plan"
    assert [o["key"] for o in a["options"]] == ["yes-auto", "plan-manual", "plan-change", "details"]


def test_curly_apostrophe_in_permission():
    """2.1.358 пишет «don’t» типографским апострофом — раньше пункт «больше не спрашивать» не узнавался."""
    a = humanize.parse([" Bash command", "   python3 -V", " Do you want to proceed?", " ❯ 1. Yes",
                        "   2. Yes, and don’t ask again for: python3 *", "   3. No"])
    assert [o["key"] for o in a["options"]] == ["yes", "yes-always", "no", "details"]


# ---------- нажатие ----------

class MarksTmux(MenuTmux):
    """То же меню, но в нём есть строка «Next» / «Submit» без номера — стрелки проходят и через неё."""
    def keys(self, wid, *keys):
        self.keys_sent += keys
        items = [i for i, x in enumerate(self.lines)
                 if humanize.OPT.match(x.strip()) or x.replace("❯", "").strip() in humanize.GO]
        cur = max(i for i in items if "❯" in self.lines[i])
        for k in keys:
            if k in ("Down", "Up"):
                nxt = items[items.index(cur) + (1 if k == "Down" else -1)]
                self.lines[cur] = self.lines[cur].replace("❯", " ", 1)
                self.lines[nxt] = self.lines[nxt].replace("  ", "❯ ", 1)
                cur = nxt


@pytest.mark.parametrize("name,text,n,keys", [
    ("ask358_marks", "", "2", ["Down", "Enter"]), ("ask358_marks", "Next", "", ["Down", "Down", "Down", "Enter"]),
    ("ask358_one", "Submit", "", ["Enter"]), ("ask358_one", "", "3", ["Up", "Up", "Enter"])])
def test_select_reaches_marks_and_next(monkeypatch, name, text, n, keys):
    monkeypatch.setattr(panel_sessions.time, "sleep", lambda s: None)
    t = MarksTmux(rows(name))
    me = types.SimpleNamespace(tmux=t, pult=types.SimpleNamespace(hold=lambda wid: contextlib.nullcontext()))
    webapp.Panel.select(me, {"id": "@1"}, text, n, True)
    assert t.keys_sent == keys


# ---------- карточка: полный и простой режим ----------

def test_e2e_cards(web):  # noqa: F811
    sync_api = pytest.importorskip("playwright.sync_api")
    marks, one, full, said = (humanize.parse(rows(x)) for x in ("ask358_marks", "ask358_one", "ask358_long_full",
                                                               "ask358_answers"))
    with sync_api.sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 390, "height": 844})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{web}&open=@2&ask=question")
        pg.wait_for_selector(".ask.cc", timeout=10000)
        draw = "a => { document.getElementById('ask').innerHTML = toolCard(a); }"
        pg.evaluate(draw, marks)
        assert [pg.locator(".ask.cc [role=checkbox]").nth(i).get_attribute("aria-checked") for i in (0, 1)] == \
            ["false", "true"]
        assert "Прислать завтра." in pg.inner_text(".ask.cc")
        accent = "() => [...document.querySelectorAll('.ask.cc .pri > span')].map((s) => s.firstChild.data)"
        assert pg.evaluate(accent) == ["Дальше"]               # акцент один: не на отметке и не на «без вопросов»
        for name, label in (("plan358_80", "Да, но спрашивать перед правками"), ("ask358_answers", "Отправить ответы")):
            pg.evaluate(draw, humanize.parse(rows(name)))
            assert pg.evaluate(accent) == [label], name
        pg.evaluate(draw, full)                                # длинный вопрос прокручивается, ленту не закрывает
        q = pg.evaluate("() => { const q = document.querySelector('.ask.cc .q');"
                        " return [q.scrollHeight, q.clientHeight]; }")
        assert q[0] > q[1] and q[1] <= 844 * 0.31              # варианты под ним видны сразу
        assert pg.evaluate("() => { const c = document.querySelector('.ask.cc').getBoundingClientRect(), b = "
                           "document.querySelector('.ask.cc .opt').getBoundingClientRect();"
                           " return b.bottom < c.bottom && c.height <= innerHeight * 0.61; }")
        assert full["title_ru"] in pg.evaluate("() => document.querySelector('.ask.cc .q').textContent")
        pg.evaluate(draw, said)
        assert "Формат: PDF\nСрок: Сегодня" in pg.inner_text(".ask.cc .cc-d")
        pg.goto(f"{web}&simple=1&open=@2&ask=question")        # простой режим
        pg.wait_for_selector(".s-ask", timeout=10000)
        assert "Выручка, машины, средний чек" in pg.inner_text(".s-ask .s-lst")
        pg.evaluate("a => { SIM.ask = a; sAsk(); }", one)
        assert pg.locator(".s-ask [aria-checked=true]").inner_text() == "✓ Задачи"
        pg.evaluate("a => { SIM.ask = a; sAsk(); }", said)
        assert "Формат: PDF\nСрок: Сегодня" in pg.inner_text(".s-ask .s-said")
        assert pg.evaluate("() => document.documentElement.scrollWidth") <= 390 and not errs
        br.close()


def test_fixtures_are_anonymous():
    assert ROOT and all("someone" in f.read_text(encoding="utf-8") or "/home/" not in f.read_text(encoding="utf-8")
                        for f in CC.glob("*358_*.txt"))
