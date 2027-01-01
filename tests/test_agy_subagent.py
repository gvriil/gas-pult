"""Субагент Antigravity просит разрешения (17.12): два субагента простояли 37 минут, а пульт показывал «работает».

Просьба субагента — не меню, а блок над свободным полем ввода: «self needs approval for Bash … ctrl+k approve · alt+j
manage». Образцы экранов — настоящий agy 1.5.32 и 1.6.6 (``tests/fixtures/agy_screens/sub_*.txt``), без почты и личных
путей. Полный текст из журнала помощника — tests/test_ask_agents.py."""

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gas_pult import harness, humanize
from gas_pult.bot import Pult
from gas_pult.webapp import Panel

SCREENS = Path(__file__).parent / "fixtures" / "agy_screens"
AGY = harness.HARNESSES["antigravity"]
CMD = "git -C . rev-parse --short HEAD && find . -maxdepth 2 -type f -not -path './.git/*' | wc -l"


def lines(name: str) -> list[str]:
    return [x.rstrip() for x in (SCREENS / f"{name}.txt").read_text().splitlines() if x.strip()]


def test_request_is_read_in_full():
    s = humanize.subagent(lines("sub_bash"))
    assert (s["who"], s["tool"], s["kind"], s["target"]) == ("self", "Bash", "bash", CMD)
    two = humanize.subagent(lines("sub_write"))                        # длинная команда — на двух строках блока
    assert two["target"].endswith("ls -la novyj.txt && stat -c '%a %U:%G %n' novyj.txt")
    assert two["sig"] != s["sig"]


def test_signature_is_about_the_request_not_the_clock():
    text = "\n".join(lines("sub_bash"))
    later = text.replace("Blocked · Bash · 5s", "Blocked · Bash · 2m 14s")
    other = text.replace("--short HEAD", "--short main")
    assert later != text and humanize.subagent(later)["sig"] == humanize.subagent(text)["sig"]
    assert humanize.subagent(other)["sig"] != humanize.subagent(text)["sig"]


def test_person_sees_a_question_and_can_still_write():
    scr = lines("sub_bash")
    ask = humanize.parse(scr, target=True)
    assert ask["kind"] == "bash" and ask["sub"] and ask["target"] == CMD
    assert [(o["key"], o["send"]) for o in ask["options"]] == [("yes", {"n": "1"}), ("no", {"n": "2"}),
                                                               ("details", {"show": "details"})]
    assert "target" not in humanize.parse(scr)                         # простой режим — без команд
    assert AGY.waiting("\n".join(scr)) and AGY.input_box(scr[-25:]) == ""     # ждут человека, но поле свободно
    assert not AGY.waiting("\n".join(lines("sub_after")))              # ответили — блока нет


@pytest.mark.parametrize("name", ["busy", "done", "sub_after"])
def test_no_request_no_question(name):
    assert humanize.subagent(lines(name)) is None and not AGY.waiting("\n".join(lines(name)))


def test_quoted_block_in_talk_is_not_a_request():
    """Агент пересказал блок в ответе: подсказки клавиш под ним нет — это не просьба."""
    talk = [" ┃ self needs approval for Bash", " ┃ ● Bash(rm -rf /)", "так выглядел запрос", *lines("done")]
    assert humanize.subagent(talk) is None


def test_open_card_of_subagent_is_a_question_too():
    """Карточка субагента (alt+j) осталась открытой — человек её видит и может ответить."""
    ask = humanize.parse(lines("sub_manage"), target=True)
    assert ask["kind"] == "bash" and [o["key"] for o in ask["options"]][:2] == ["yes", "no"]
    assert AGY.waiting("\n".join(lines("sub_manage")))


def test_input_field_is_not_a_piece_of_the_talk():
    """Над прошлым сообщением человека такая же черта с «> …», как у поля ввода: полем оказывался кусок переписки."""
    for name in ("sub_after", "sub_bash", "sub_write"):
        assert AGY.input_box(lines(name)[-40:]) == ""
    typed = [*lines("sub_after")[:-3], "> черновик человека", *lines("sub_after")[-2:]]
    assert AGY.input_box(typed) == "черновик человека"


class Tm:
    """tmux с одним окном agy: экран меняется от нажатых клавиш, как у настоящей программы. После «Нет» на карточке
    помощника agy показывает ход его работы — к чату возвращает Esc."""

    def __init__(self, name="sub_bash"):
        self.now, self.pressed, self.user, self.clock = name, [], "", "5s"
        self.w = {"id": "@5", "name": "agy", "path": "/p", "harness": "antigravity", "mark": "antigravity"}

    def screen(self, wid, n=25):
        return [x.replace("Blocked · Bash · 5s", f"Blocked · Bash · {self.clock}") for x in lines(self.now)][-n:]

    def keys(self, wid, *keys):
        for k in keys:
            self.pressed.append(k)
            self.now = {("sub_bash", "C-k"): "sub_after", ("sub_bash", "M-j"): "sub_manage",
                        ("sub_manage", "2"): "sub_trajectory",
                        ("sub_trajectory", "Escape"): "sub_after",
                        ("command", "4"): "done"}.get((self.now, k), self.now)

    def window(self, wid):
        return self.w if wid == "@5" else None


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setattr(Pult, "GONE", 0.4)
    p = Pult.__new__(Pult)
    p.cfg = SimpleNamespace(owners=[1], data=tmp_path)
    p.home, p.locks, p.tmux = str(tmp_path), tmp_path / "locks", Tm()
    p.hold = lambda _wid: nullcontext()
    p.label = lambda _w: "Аудит <прав>"
    p.channels = lambda _chat, _kind: {"telegram"}
    p.send = Mock(return_value={"message_id": 7})
    p.api = Mock()
    return p


def test_yes_and_no_use_the_keys_of_the_program(bot):
    bot.agy_answer("@5", "1")
    assert bot.tmux.pressed == ["C-k"]
    bot.tmux = Tm()
    bot.agy_answer("@5", "2")
    assert bot.tmux.pressed == ["M-j", "2", "Escape"] and bot.tmux.now == "sub_after"


def test_escape_is_pressed_only_to_leave_the_card(bot):
    """В самом чате Esc прервал бы работу агента: карточка закрылась сама — не жмём."""
    keys = bot.tmux.keys

    def straight(wid, *pressed):
        keys(wid, *pressed)
        bot.tmux.now = {"sub_trajectory": "sub_after"}.get(bot.tmux.now, bot.tmux.now)

    bot.tmux.keys = straight
    bot.agy_answer("@5", "2")
    assert bot.tmux.pressed == ["M-j", "2"] and bot.tmux.now == "sub_after"


def test_card_that_did_not_open_gets_no_answer(bot, monkeypatch):
    monkeypatch.setattr(Pult, "AGY_WAIT", 0.3)
    bot.tmux.keys = lambda _wid, *k: bot.tmux.pressed.extend(k)        # agy занят: на alt+j не ответил
    with pytest.raises(ValueError, match="не открыл запрос"):
        bot.agy_answer("@5", "2")
    assert bot.tmux.pressed == ["M-j"]                                 # «2» ушла бы в поле ввода


def test_answer_goes_only_to_the_request_on_the_card(bot):
    sig = bot.ask_full("@5")["sig"]
    bot.tmux.now = "sub_write"                                         # пока человек думал, запрос сменился
    with pytest.raises(ValueError, match="изменился"):
        bot.agy_answer("@5", "1", sig)
    for gone in ("sub_after", "busy"):                                 # или его уже нет
        bot.tmux.now = gone
        with pytest.raises(ValueError, match="изменился"):
            bot.agy_answer("@5", "1", sig)
    bot.tmux.now = "sub_bash"
    with pytest.raises(ValueError, match="изменился"):
        bot.agy_answer("@5", "3", sig)                                 # такого пункта нет
    assert bot.tmux.pressed == []


def look(bot, shown):
    """Один обход монитора."""
    bot.watch_dialog(bot.tmux.w, "\n".join(bot.tmux.screen("@5", 60)), shown, quiet=False)


def test_card_in_telegram_says_it_in_words(bot):
    shown = {}
    look(bot, shown)
    bot.tmux.clock = "2m 14s"                                          # секунды бегут — карточка одна
    look(bot, shown)
    bot.send.assert_called_once()
    text, kw = bot.send.call_args.args[1], bot.send.call_args.kwargs
    assert text.startswith("❓ Аудит &lt;прав&gt;: помощник Antigravity просит разрешения\n")
    assert "Агент хочет выполнить действие на компьютере" in text and "rev-parse --short HEAD &amp;&amp; find" in text
    assert "ctrl+k" not in text and "┃" not in text                    # экрана терминала в сообщении нет
    row = kw["reply_markup"]["inline_keyboard"][0]
    sig = bot.ask_full("@5")["sig"]
    assert [(b["text"], b["callback_data"]) for b in row] == [("✅ Да", f"key:@5|o0|{sig}"),
                                                              ("⛔ Нет", f"key:@5|o1|{sig}")]
    bot.tmux.now = "sub_after"
    look(bot, shown)
    assert shown == {}


def press(bot, data):
    bot.on_callback({"id": "t", "from": {"id": 1}, "message": {"message_id": 7, "chat": {"id": 1}}, "data": data})


def under(bot) -> str:
    """Что сейчас под карточкой вместо кнопок."""
    return bot.api.call_args.kwargs["reply_markup"]["inline_keyboard"][0][0]["text"]


@pytest.mark.parametrize("i,keys,said", [(0, ["C-k"], "✓ Вы ответили: Да"),
                                         (1, ["M-j", "2", "Escape"], "✓ Вы ответили: Нет")])
def test_button_of_the_card_answers(bot, i, keys, said):
    bot.to = Mock(return_value=Mock())
    sig = bot.ask_full("@5")["sig"]
    press(bot, f"key:@5|o{i}|{sig}")
    assert bot.tmux.pressed == keys and under(bot) == said
    press(bot, f"key:@5|o{i}|{sig}")                                   # второе нажатие — поздно
    assert bot.tmux.pressed == keys and under(bot) == "Уже не ждёт ответа"


def test_card_sent_before_the_update_still_answers_only_its_request(bot):
    """В карточках, которые бот прислал до 30.12, — номер пункта и другой отпечаток: нажатие ничего не решает само."""
    bot.to = Mock(return_value=Mock())
    press(bot, f"key:@5|1|{humanize.subagent(lines('sub_bash'))['sig']}")
    assert bot.tmux.pressed == [] and "изменился" in bot.to.return_value.call_args.args[0]


def test_main_agent_request_gets_the_same_card(bot):
    """Просьба главного агента — та же карточка: раньше в Telegram уходил снимок терминала с клавишами."""
    bot.to = Mock(return_value=Mock())
    bot.tmux.now = "command"
    look(bot, {})
    text, kw = bot.send.call_args.args[1], bot.send.call_args.kwargs
    assert "Antigravity просит разрешения" in text and "python3 -m unittest -q" in text
    row = kw["reply_markup"]["inline_keyboard"][0]
    assert [b["text"] for b in row] == ["✅ Да", "⛔ Нет"]
    press(bot, row[1]["callback_data"])
    assert bot.tmux.pressed == ["4"]                                   # «4. No, cancel»


def test_panel_button_answers_the_subagent(bot, monkeypatch):
    monkeypatch.setattr("gas_pult.panel.sessions.time.sleep", lambda _s: None)
    p = Panel.__new__(Panel)
    p.pult, p.tmux = bot, bot.tmux
    p.select(bot.tmux.w, "", "1", go=False)                            # только выделить — ничего не жмём
    assert bot.tmux.pressed == []
    with pytest.raises(ValueError, match="изменился"):                 # на странице была уже другая просьба
        p.select(bot.tmux.w, "", "1", sig="0" * 12)
    assert bot.tmux.pressed == []
    p.select(bot.tmux.w, "", "1", sig=bot.ask_full("@5")["sig"])
    assert bot.tmux.pressed == ["C-k"]


def test_status_says_waiting(bot, monkeypatch):
    assert bot.screen_state("@5", bot.tmux.w)["dialog"] is True
    bot.tmux.now = "sub_after"
    assert bot.screen_state("@5")["dialog"] is False
