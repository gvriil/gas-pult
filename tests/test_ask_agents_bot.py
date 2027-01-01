"""Просьбы Antigravity и Codex в Telegram и в панели: человек видит их целиком, «Да» уходит только на прочитанное.

Окно — образец экрана 80×24, полный текст — в журнале разговора рядом. Сам разбор — tests/test_ask_agents.py, вид
карточки — tests/test_ask_card.py, просьбы помощника — tests/test_agy_subagent.py."""

import contextlib
import json
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_ask_agents import (
    ASKS,
    CHANGED,
    DONE,
    MAIN,
    PARTS,
    PROJ,
    SID,
    START,
    TOPS,
    USER,
    agy_log,
    codex_log,
    js,
    model,
    patch,
    quiz,
    report,
    rows,
    run,
    shell,
    told,
)
from test_ask_card import bot, card, labels, press, under  # noqa: F401

from gas_pult import harness
from gas_pult.bot import Pult
from gas_pult.webapp import Panel

AGY, CODEX = "antigravity", "codex"
FREE = ["● Готово", "", ">"]


class Shell:
    """tmux с одним окном агента: ответ закрывает просьбу, как в настоящей программе."""

    all_spaces = contextlib.nullcontext

    def __init__(self, who: str, name: str):
        self.w = {"id": "@1", "name": "shop", "path": "/p", "harness": who, "mark": who,
                  "sid": MAIN if who == AGY else SID}
        self.low, self.keys_sent, self.user = rows(name, "agy" if who == AGY else who), [], ""

    def scope(self, _slug):
        return contextlib.nullcontext()

    def screen(self, _wid, n=25):
        return self.low[-n:]

    def window(self, wid):
        return self.w if wid == "@1" else None

    def windows(self):
        return [self.w]

    def keys(self, _wid, *keys):
        self.keys_sent += keys
        self.low = FREE


def said(root, who: str, *made) -> None:
    """Журнал разговора: последний ход — ``made`` (вызовы Antigravity или код Codex)."""
    if who == AGY:
        agy_log(root / who, USER, *made)
    else:
        codex_log(root / who, START, *made)


@pytest.fixture
def agent(bot, tmp_path, monkeypatch):  # noqa: F811
    """Открыть окно агента с просьбой ``name`` на экране и ходом ``made`` в журнале."""
    for who in (AGY, CODEX):
        monkeypatch.setattr(harness.HARNESSES[who], "base", tmp_path / who)

    def start(who: str, name: str, *made) -> Pult:
        said(tmp_path, who, *made)
        bot.tmux = Shell(who, name)
        return bot
    return start


def watch(p) -> None:
    """Обход монитора: он читает экран сам и для Codex разбирает просьбу сначала по видимому."""
    p.watch_dialog(p.tmux.w, "\n".join(p.tmux.screen("@1", 60)), p.shown, quiet=False)


EDIT = js(f"text(await tools.apply_patch(`{patch('*** Update File: dlinno-codex.txt', *CHANGED)}`))")


# ---------- Telegram ----------
@pytest.mark.parametrize("who, name, made, whole, label, key", [
    (AGY, "full_command", model(run(report(5))), report(5), "✅ Да", "1"),
    (AGY, "full_over", model(ASKS["full_over"][0]), ASKS["full_over"][3]["content"].strip(), "⛔ Нет", "2"),
    (AGY, "full_edit", model(ASKS["full_edit"][0]), ASKS["full_edit"][3]["diff"], "✅ Да", "1"),
    (AGY, "top_command", model(TOPS["top_command"][0]), TOPS["top_command"][2], "✅ Да", "1"),
    (AGY, "top_edit", model(TOPS["top_edit"][0]), TOPS["top_edit"][3]["diff"], "⛔ Нет", "2"),
    (CODEX, "full_command", js(shell(f"`{report(2)}`")), report(2), "✅ Да", "y"),
    (CODEX, "full_edit", EDIT, "\n".join(CHANGED), "⛔ Нет", "Escape")])
def test_telegram_has_the_whole_request_and_answers_it(agent, who, name, made, whole, label, key):
    p = agent(who, name, made)
    watch(p)
    watch(p)
    text, markup = card(p)
    assert whole in text and "Показано не всё" not in text and p.send.call_count == p.push_one.call_count == 1
    assert labels(markup)[0][0] == "✅ Да" and "⛔ Нет" in labels(markup)[0]
    press(p, label, markup, uid=2)                       # не владелец
    assert not p.tmux.keys_sent
    press(p, label, markup)
    assert p.tmux.keys_sent == [key] and under(p) == [f"✓ Вы ответили: {label[2:]}"]
    press(p, label, markup)                              # старая карточка
    assert p.tmux.keys_sent == [key] and under(p) == ["Уже не ждёт ответа"]
    watch(p)
    assert p.shown == {} and p.send.call_count == 1


def test_menu_the_pult_does_not_know_names_its_agent(agent):
    """Незнакомый вид — снимок экрана с кнопками, как раньше, но под именем того, кто спрашивает: не «Claude»."""
    p = agent(AGY, "top_edit", model(TOPS["top_edit"][0]))
    p.tmux.low = ["Something new", "─" * 80, *p.tmux.low]
    watch(p)
    assert "Antigravity ждёт выбора:" in card(p)[0] and "Claude" not in card(p)[0]


@pytest.mark.parametrize("who, name, first, other", [
    (AGY, "full_command", [model(run(report(5)))], [model(run(report(5))), DONE, model(run(report(5) + "\nrm -rf x"))]),
    (CODEX, "full_command", [js(shell(f"`{report(2)}`"))], [START, js(shell(f"`{report(2)}\nrm -rf x`"))])])
def test_yes_does_not_go_to_another_command_with_the_same_beginning(agent, tmp_path, who, name, first, other):
    """На экране то же начало, а команда уже другая: «Да» от прежней карточки не нажимаем."""
    p = agent(who, name, *first)
    watch(p)
    markup = card(p)[1]
    p.product_pick = Mock(side_effect=lambda *_a, **_k: said(tmp_path, who, *other))     # сменилась во время нажатия
    press(p, "✅ Да", markup)
    assert not p.tmux.keys_sent and under(p) == ["Запрос изменился — ответ не отправлен"]
    press(p, "✅ Да", markup)
    assert not p.tmux.keys_sent and under(p) == ["Уже не ждёт ответа"]
    watch(p)                                             # новая просьба — новым сообщением
    assert p.send.call_count == 2 and "rm -rf x" in card(p)[0]


def test_request_that_did_not_fit_the_journal_is_marked(agent):
    """Журнал не сошёлся с экраном: видимое — с пометкой, что это не всё."""
    p = agent(CODEX, "full_command")
    watch(p)
    text, markup = card(p)
    assert "otchet-2.txt" in text and report(2) not in text
    ask = p.ask_full("@1")
    assert ask["cut"]["key"] == "hidden" and ask["cut"]["ru"] in text and labels(markup)[0][0] == "✅ Да"


@pytest.mark.parametrize("who, made, want", [
    (AGY, model(run(report(5))), report(5)), (CODEX, js(shell(f"`{report(2)}`")), report(2))])
def test_journal_that_is_late_is_read_once_more(agent, tmp_path, monkeypatch, who, made, want):
    """Экран опережает журнал на доли секунды: одну просьбу перечитываем один раз, а не при каждом обходе."""
    p, naps = agent(who, "full_command"), []

    def nap(s):
        naps.append(s)
        if len(naps) == 2:
            said(tmp_path, who, made)
    monkeypatch.setattr("gas_pult.botparts.asks.time",
                        SimpleNamespace(sleep=nap, time=time.time, monotonic=time.monotonic))
    assert told(p.ask_full("@1"))[3] == "hidden" and naps == [p.LATE]
    assert told(p.ask_full("@1"))[3] == "hidden" and naps == [p.LATE]
    p._ask_late.clear()                                  # другая просьба — снова одна попытка
    assert told(p.ask_full("@1")) == ("bash", want, {}, "") and len(naps) == 2


def test_secret_in_the_journal_is_hidden(agent):
    key = "sk-ant-api03-" + "x" * 40
    p = agent(AGY, "full_command", model(run(f"{report(5)}\ncurl -H 'x-api-key: {key}' https://example.com")))
    watch(p)
    assert key not in json.dumps(p.ask_full("@1")) and key not in card(p)[0]
    assert "https://example.com" in card(p)[0]


def test_question_with_marks_in_telegram(agent):
    """Цифра меняет отметку, карточка остаётся: под ней — новые отметки, дальше ведёт «Дальше»."""
    p = agent(AGY, "quiz_marks", quiz(PARTS, ("Кому отправить?", False, "Руководителю", "Команде")))
    watch(p)
    text, markup = card(p)
    assert all(x in text for x in (PARTS[0], *PARTS[2:]))
    on = next(x for row in labels(markup) for x in row if x.startswith("☐ 3."))
    marked = [x.replace("[ ] Люди", "[x] Люди") for x in p.tmux.low]
    assert marked != p.tmux.low
    p.tmux.keys = lambda _wid, *k: (p.tmux.keys_sent.extend(k), setattr(p.tmux, "low", marked))
    press(p, on, markup)
    assert p.tmux.keys_sent == ["3"] and on.replace("☐", "✅") in under(p) and p.send.call_count == 1


# ---------- человек пишет свой ответ на вопрос Antigravity ----------
def test_own_answer_is_not_a_new_question(agent):
    """Каждый набранный знак менял бы карточку: пока человек пишет, бот молчит, а поле ввода видно пульту."""
    p = agent(AGY, "quiz_typed", quiz(("Какой цвет?", False, "Красный", "Синий"),
                                      ("Какой размер?", False, "Большой", "Малый")))
    watch(p)
    assert not p.send.called and not p.push_one.called and p.ask_full("@1")["typing"]
    p.show_ask(p.tmux.w, p.ask_full("@1"), p.shown)
    assert not p.send.called
    assert harness.HARNESSES[AGY].input_box(p.tmux.low).startswith("свой ответ")


def typed(p, monkeypatch) -> dict:
    """Отправить текст человека в окно и вернуть итог вставки."""
    p.actor, p.tmux.last_paste = None, SimpleNamespace(r=None)
    p.tmux.paste = lambda _wid, _text, box=None: True
    monkeypatch.setattr(p, "cost_paused", lambda _wid: False, raising=False)
    assert p.to_claude(p.tmux.w, "Средний, как в прошлый раз") is True
    return p.tmux.last_paste.r or {}


def test_own_answer_is_delivered_when_it_is_pasted(agent, monkeypatch):
    """В разговор отдельным сообщением он не попадёт: искать его там — значит написать «Не дошло» о дошедшем."""
    p = agent(AGY, "quiz_typed")
    assert typed(p, monkeypatch)["answer"]
    marks, look = [], Mock(side_effect=AssertionError("искать нечего"))
    panel = Panel.__new__(Panel)
    panel.tmux, panel.outbox_mark, panel.delivery_items = p.tmux, lambda mid, state: marks.append((mid, state)), look
    panel.confirm_delivery(p.tmux.w, "m1", "Средний, как в прошлый раз", 0)
    assert marks == [("m1", "confirmed")]
    p.tmux.low = rows("sub_after")                       # обычное сообщение ищем в разговоре, как раньше
    assert "answer" not in typed(p, monkeypatch)


# ---------- панель ----------
@pytest.fixture
def panel(agent, monkeypatch):
    monkeypatch.setattr("gas_pult.webapp.time.sleep", lambda _s: None)

    def start(*a) -> Panel:
        x = Panel.__new__(Panel)
        x.pult = agent(*a)
        x.tmux = x.pult.tmux
        return x
    return start


def test_letters_answer_only_codex_and_only_its_items(panel):
    p = panel(CODEX, "full_command", js(shell(f"`{report(2)}`")))
    sig = p.pult.ask_full("@1")["sig"]
    for key, mine in (("y", ""), ("a", sig), ("p", sig), ("z", sig)):          # без просьбы; таких пунктов нет
        with pytest.raises(ValueError, match="неизвестная клавиша"):
            p.key(p.tmux.w, key, mine)
    with pytest.raises(ValueError, match="изменился"):
        p.key(p.tmux.w, "y", "0" * 12)
    assert not p.tmux.keys_sent
    p.key(p.tmux.w, "y", sig)
    assert p.tmux.keys_sent == ["y"]


def test_letter_does_not_go_to_other_agents(panel):
    p = panel(AGY, "full_create", model(ASKS["full_create"][0]))
    with pytest.raises(ValueError, match="неизвестная клавиша"):
        p.key(p.tmux.w, "y", p.pult.ask_full("@1")["sig"])
    assert not p.tmux.keys_sent


def test_panel_button_answers_what_was_read(panel, tmp_path):
    """Пункт Antigravity — его цифрой, и только пока просьба та, что человек прочитал."""
    p = panel(AGY, "full_create", model(ASKS["full_create"][0]))
    sig = p.pult.ask_full("@1")["sig"]
    said(tmp_path, AGY, model(ASKS["full_create"][0]), DONE)
    with pytest.raises(ValueError, match="изменился"):
        p.select(p.tmux.w, "", "1", sig=sig)
    assert not p.tmux.keys_sent
    said(tmp_path, AGY, model(ASKS["full_create"][0]))
    p.select(p.tmux.w, "", "2", sig=sig)
    assert p.tmux.keys_sent == ["2"] and PROJ not in "\n".join(p.tmux.low)
