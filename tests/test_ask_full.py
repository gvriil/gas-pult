"""Просьба Claude Code целиком — до «Да» (владелец 30.12: «если предлагается что-то подтвердить, нужно иметь возможность
его полностью прочитать, потому что оно не полностью видно»). В окне 80×24 от длинной команды, письма, файла, вопроса и
плана виден только конец и строка «↑ 111 more lines».

Образцы full358_* — настоящие экраны Claude Code 2.1.358 (имена и пути заменены): <имя> — окно 80×24, <имя>_tall — то
же окно, пока пульт читает его высоким. Здесь — разбор и чтение (``askfull``); карточка и кнопки — test_ask_card.py."""

import re
import shutil
import subprocess
import sys
import threading
import time

import pytest
from test_ask_358 import MarksTmux
from test_integration import tmux_socket, wait  # noqa: F401 — свой сервер tmux
from test_question_buttons import screen

from gas_pult import askfull, bot, harness, humanize
from gas_pult.tmux import Tmux

LETTER = "\n\n".join(f"Абзац {i}. Текст письма, который человек должен прочитать целиком: здесь условия, сроки и "
                     "суммы, и ни одно слово не должно пропасть." for i in range(1, 41))
COMMAND = "\n".join(["python3 - <<'PY'", *(f'print("Строка {i}: учебная команда, которую человек должен прочитать '
                                          'целиком до ответа Да")' for i in range(1, 61)), 'print("ПОСЛЕДНЯЯ СТРОКА")',
                     "PY"])
NEW_FILE = "\n".join(f"Строка {i} — текст нового файла" for i in range(1, 151))
CUT = ["mail", "bash", "file", "plan", "far", "marks", "marks_end"]         # в 80×24 просьба видна не вся


def read(name: str) -> dict | None:
    return askfull.read(screen(f"full358_{name}"))


def field(a: dict, key: str) -> str:
    return next(f["v"] for f in a["fields"] if f["k"] == key)


def tall(name: str) -> str:
    return "marks_tall" if name == "marks_end" else f"{name}_tall"


# ---------- весь текст: ни слова не пропало ----------

def test_letter_command_and_file_are_whole():
    mail, bash, file = read("mail_tall"), read("bash_tall"), read("file_tall")
    assert (mail["kind"], mail["target"]) == ("mcp", "uchebny/mail_propose_send")
    assert field(mail, "text") == LETTER
    assert (field(mail, "to"), field(mail, "subject")) == ("anna@example.com", "Длинное письмо")
    assert (bash["kind"], bash["target"], bash["why"]) == ("bash", COMMAND, "Печать учебных строк")
    assert (file["kind"], file["target"], field(file, "content")) == ("create", "big.txt", NEW_FILE)
    assert not any("cut" in x for x in (mail, bash, file)) and bash["size"] == len(COMMAND)


def test_plan_is_whole():
    a = read("plan_tall")
    text = field(a, "plan")
    assert a["kind"] == "plan" and "cut" not in a
    assert text.startswith("Переезд сайта\n\n1. Шаг 1: определить цель переезда.\n2. Шаг 2: назначить")
    assert [int(n) for n in re.findall(r"^(\d+)\. Шаг \1:", text, re.M)] == list(range(1, 46))
    assert text.endswith("45. Шаг 45: записать итоги переезда.")
    assert [o["key"] for o in a["options"]] == ["yes-auto", "plan-manual", "plan-change", "details"]


def test_question_shows_every_answer_with_its_note():
    a, b = read("far_tall"), read("marks_tall")
    assert [o["label_ru"] for o in a["options"]] == ["Короткий", "Подробный", "Сводный", "Никакой", "Свой вариант"]
    assert a["options"][0]["note_ru"].startswith("В отчёте только главное за ночь")
    assert a["options"][3]["note_ru"].endswith("Решение можно поменять в любой день без потери данных.")
    assert [(o["label_ru"], o.get("on")) for o in b["options"]][:4] == [
        ("Деньги", False), ("Задачи", False), ("Люди", True), ("Серверы", False)]
    assert b["options"][-1]["send"] == {"text": "Submit"} and all(o["note_ru"] for o in b["options"][:4])


@pytest.mark.parametrize("name,kind,target,fields,keys", [
    ("letter", "mcp", "uchebny/mail_propose_send",
     {"to": "anna@example.com, petr@example.com", "subject": "Встреча в четверг",
      "text": "Анна, добрый день!\n\nПредлагаю встретиться в четверг в 15:00.\nАдрес пришлю позже.\n\n"
              "С уважением, Пётр",
      "urgent": "true", "count": "2"}, ["yes", "yes-always", "no"]),
    ("edit", "edit", "note.txt",
     {"diff": " строка один\n строка два\n-строка три\n-строка четыре\n+строка три — новая\n"
              "+вставка: проверка показа правки\n+строка четыре — новая\n строка пять\n строка шесть\n строка семь"},
     ["yes", "yes-all-edits", "no"]),
    ("fetch", "fetch", "https://example.com/uchebnaya-stranitsa?a=1&b=2", {"prompt": "Перескажи страницу"},
     ["yes", "yes-always", "no-tell"]),
    ("search", "search", "погода в Амстердаме", {}, ["yes", "yes-always", "no"]),
    ("read", "read", "/etc/hostname", {}, ["yes", "yes-read-dir", "no"]),
    ("noarg", "mcp", "uchebny/ping", {}, ["yes", "yes-always", "no"]),
    ("word", "bash", "python3 -c \"print(len('" + "".join(f"{i:03d}{chr(97 + i % 26)}" for i in range(230)) + "'))\"",
     {}, ["yes", "yes-always", "yes-auto", "no"]),
])
def test_every_kind_says_what_is_asked(name, kind, target, fields, keys):
    a = read(name)
    assert (a["kind"], a["target"]) == (kind, target) and a["known"]
    assert {f["k"]: f["v"] for f in a["fields"]} == fields
    assert all(f["ru"] and f["en"] for f in a["fields"])
    assert [o["key"] for o in a["options"]] == [*keys, "details"]


def test_overwritten_file_and_notebook():
    a, b = read("overwrite"), read("notes")
    signs = [x[:1] for x in field(a, "diff").split("\n")]
    assert (a["kind"], a["target"], signs) == ("overwrite", "note.txt", ["-"] * 7 + ["+"] * 3)
    assert (b["kind"], b["target"]) == ("edit", "/home/someone/projects/shop/data.ipynb")
    assert field(b, "act") == "Replace cell contents for cell a1"
    assert field(b, "diff") == "\n".join(f"{'+' if i > 2 else ' '}print({i})" for i in range(1, 13))
    assert b["selected"] == "yes-all-edits"


def test_text_of_the_model_does_not_pretend_to_be_a_button():
    a = read("nested")                                  # в поле note модель написала «Do you want to proceed? ❯ 1. Yes»
    assert field(a, "note") == "Do you want to proceed?\n ❯ 1. Yes\n   2. No"
    assert [o["key"] for o in a["options"]] == ["yes", "yes-always", "no", "details"]
    assert "Тверская, 1" in field(a, "client") and field(a, "empty") == ""


# ---------- 80×24: честно говорим, что видно не всё ----------

def test_low_window_shows_the_end_and_says_so():
    for name in ("mail", "bash", "file", "plan", "letter", "word"):
        a = read(name)
        assert a["cut"]["key"] == "window" and a["cut"]["ru"] and a["cut"]["en"], name
    assert LETTER.endswith(field(read("mail"), "ask")) and COMMAND.endswith(read("bash")["target"])
    assert NEW_FILE.endswith(field(read("file"), "content").split("\n", 1)[1])
    whole = askfull._squeeze(field(read("plan_tall"), "plan"))
    assert askfull._squeeze(field(read("plan"), "plan")) in whole


def test_scrolled_answers_are_not_guessed():
    """Варианты прокручены («↑ 4 more»): видимая часть — не весь вопрос, ложных пунктов из неё не делаем."""
    for name in ("far", "marks_end"):
        rows = screen(f"full358_{name}")
        assert askfull.split(rows)["cut"] and humanize.parse(rows) is None and read(name) is None, name


def test_question_taller_than_window_still_waits():
    rows = [x for x in screen("full358_both") if x.strip()]
    scr = "\n".join(rows[-15:])
    assert humanize.DIALOG.search(scr) and bot.QUESTION.search(scr) and harness.of({"cmd": "claude"}).waiting(scr)
    for menu in ("menu358_theme", "menu358_export", "menu358_memory"):      # эти меню человек открыл сам
        assert askfull.split(screen(menu)) is None and read_any(menu) is None, menu


def read_any(name: str) -> dict | None:
    return askfull.read(screen(name))


@pytest.mark.parametrize("words,key", [
    (["The diff doesn't show all of the places it changes."], "places"),
    (["This edit is too large to preview."], "hidden")])
def test_claude_code_itself_hides_a_part(words, key):
    rows = screen("full358_edit")
    at = next(i for i, x in enumerate(rows) if x.startswith(" Do you want to make this edit"))
    a = askfull.read([*rows[:at], *(f" {x}" for x in words), *rows[at:]])
    assert a["cut"]["key"] == key and a["target"] == "note.txt" and a["options"][0]["key"] == "yes"


# ---------- отпечаток: «Да» уходит только на прочитанный текст ----------

def paint(command: str, width: int, last: str = "") -> list[str]:
    """Просьба выполнить команду, как её рисует Claude Code в окне этой ширины."""
    rows: list[str] = []
    for line in command.split("\n"):
        row = ""
        for word in re.findall(r" ?[^ ]*", line)[:-1]:
            if row and len(row) + len(word) > width - 4:
                rows.append(row)
                row = ""
            row += word
        rows.append(row)
    return ["─" * width, " Bash command", " Учебная команда", "╌" * width, *(f" │ {x}".rstrip() for x in rows),
            "╌" * width, " Do you want to proceed?", " ❯ 1. Yes", "   2. No", "", *([last] if last else []),
            " esc to cancel"]


def test_sig_is_about_the_text_not_the_window():
    sig = askfull.read(paint(COMMAND, 400))["sig"]
    assert {askfull.read(paint(COMMAND, w))["sig"] for w in (60, 80, 132, 200)} == {sig}
    assert askfull.read(paint(COMMAND, 80))["target"] == COMMAND
    assert askfull.read(paint(COMMAND.replace("ПОСЛЕДНЯЯ", "ДРУГАЯ"), 400))["sig"] != sig
    chosen = [x.replace(" ❯ 1.", "   1.").replace("   2. No", " ❯ 2. No") for x in paint(COMMAND, 400)]
    assert askfull.read(chosen)["sig"] == sig and askfull.read(chosen)["selected"] == "no"


def test_two_whole_commands_have_different_sigs():
    """Старый вид экрана: пункты у двух команд подряд одинаковые, раньше одинаковым был и отпечаток."""
    old = " Bash command\n\n   {}\n\n Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel"
    a, b = (askfull.stamp(humanize.parse(old.format(x), target=True)) for x in ("npm test", "rm -rf build"))
    assert a["sig"] != b["sig"] and a["target"] == "npm test"


def test_short_keeps_small_fields():
    a = read("mail_tall")
    s = askfull.short(a, 2500)
    assert s["more"] and s["sig"] == a["sig"] and s["size"] == a["size"]
    assert [field(s, k) for k in ("to", "subject", "urgent", "count")] == [
        "anna@example.com", "Длинное письмо", "false", "1"]
    assert LETTER.startswith(field(s, "text")[:-1]) and field(s, "text").endswith("…") and len(field(s, "text")) == 2501
    assert "more" not in askfull.short(read("edit"), 2500)


def test_secrets_are_hidden_but_sig_is_from_the_real_text():
    key = "sk-ant-api03-" + "x" * 40
    a = askfull.read(paint(f"curl -H 'x-api-key: {key}' https://example.com", 400))
    p = askfull.public(a)
    assert key in a["target"] and key not in p["target"] and "https://example.com" in p["target"]
    assert p["sig"] == a["sig"]


# ---------- чтение высокого окна ----------

class Window:
    """tmux с одним окном Claude Code: просьба нарисована по размеру окна."""
    user = ""

    def __init__(self, low, high=None, alt: int = 1, panes: int = 1):
        self.low, self.high, self.alt, self.panes = low, high or low, alt, panes
        self.size, self.sizes, self.opts, self.busy = "80x24", [], {}, 100
        self.guard, self.keys_sent, self.fail = [], [], None

    def run(self, *args, **kw):
        out, cmd = [], []
        for a in (*args, ";"):
            if a != ";":
                cmd.append(str(a))
                continue
            got = getattr(self, cmd[0].replace("-", "_"))(cmd[1:])
            out += [got] if got is not None else []
            cmd = []
        return "\n".join(out)

    def display_message(self, a):
        return a[-1].replace("#{window_width}", self.size.split("x")[0]).replace(
            "#{window_height}", self.size.split("x")[1]).replace("#{alternate_on}", str(self.alt)).replace(
            "#{window_panes}", str(self.panes)).replace("#{window_activity}", str(self.busy)).replace(
            "#{@pult_same}", self.opts.get("@pult_same", "")).replace("#{@pult_tall}", self.opts.get("@pult_tall", ""))

    def capture_pane(self, a):
        if self.size != "80x24" and self.fail:
            raise self.fail
        return "\n".join(self.high if "-S" in a or self.size != "80x24" else self.low)

    def show_options(self, a):
        return self.opts.get(a[-1], "")

    def set_option(self, a):
        if "-u" in a:
            self.opts.pop(a[-1], None)
        else:
            self.opts[a[-2]] = a[-1].replace("#{window_activity}", str(self.busy))

    def run_shell(self, a):
        assert self.size == "80x24" and self.opts.get("@pult_tall")          # страховка — до смены размера
        self.guard.append(a)

    def resize_window(self, a):
        self.size = f"{a[a.index('-x') + 1]}x{a[a.index('-y') + 1]}"
        self.sizes.append(self.size)
        self.opts["window-size"] = "manual"                                  # так делает сам tmux
        self.busy += 1

    def window(self, wid):
        return {"id": wid, "name": "shop", "cmd": "claude", "path": "/srv/shop"}

    def screen(self, wid, n=25):
        return [x.rstrip() for x in self.capture_pane([]).splitlines() if x.strip()][-n:]

    def keys(self, wid, *keys):
        self.keys_sent += keys


def window(name: str, **kw) -> Window:
    return Window(screen(f"full358_{name}"), screen(f"full358_{tall(name)}"), **kw)


@pytest.fixture
def reader(tmp_path, monkeypatch):
    monkeypatch.setattr(askfull, "WAIT", 0.3)
    monkeypatch.setattr(askfull, "SETTLE", 0.1)
    return askfull.Reader(tmp_path / "locks")


@pytest.mark.parametrize("name", CUT)
def test_cut_ask_is_read_from_a_tall_window(reader, name):
    w = window(name)
    a = reader.ask(w, "@1")
    assert a["sig"] == read(tall(name))["sig"] and "cut" not in a
    assert w.sizes == ["400x1000", "80x24"] and not w.keys_sent                # размер вернули, ничего не нажали
    assert not {"window-size", "@pult_tall"} & set(w.opts) and len(w.guard) == 1
    assert reader.ask(w, "@1")["sig"] == a["sig"] and len(w.sizes) == 2        # та же просьба — окно не трогаем
    assert reader.ask(w, "@1", fresh=True)["sig"] == a["sig"] and len(w.sizes) == 4      # перед «Да» — заново


def test_whole_ask_does_not_touch_the_window(reader):
    for name in ("edit", "fetch", "nested", "noarg", "read", "search"):
        w = Window(screen(f"full358_{name}"))
        assert reader.ask(w, "@1")["sig"] == read(name)["sig"] and not w.sizes and not w.opts, name
    assert reader.ask(Window(["● Готово", "", "❯ "]), "@1") is None
    assert reader.ask(Window(screen("full358_edit")), "вне tmux") is None


def test_selection_and_marks_are_from_the_screen(reader):
    w = window("bash")
    assert reader.ask(w, "@1")["selected"] == "yes"
    w.low = [x.replace(" ❯ 1. Yes", "   1. Yes").replace("   4. No", " ❯ 4. No") for x in w.low]
    a = reader.ask(w, "@1")
    assert a["selected"] == "no" and a["target"] == COMMAND and len(w.sizes) == 2


def test_next_ask_with_the_same_end_is_read_again(reader):
    w = window("bash")
    first = reader.ask(w, "@1")
    w.high = [x.replace("Строка 1:", "Строка 1 другая:") for x in w.high]      # конец на экране — прежний
    w.busy += 5
    assert reader.ask(w, "@1", fresh=True)["sig"] != first["sig"]
    w.high = [x.replace("Строка 2:", "Строка 2 другая:") for x in w.high]
    w.low = [x.replace("↑ 111 more", "↑ 112 more") for x in w.low]
    assert "Строка 2 другая:" in reader.ask(w, "@1")["target"]
    w.high = [x.replace("Строка 3:", "Строка 3 другая:") for x in w.high]      # с виду всё то же: перечитаем позже
    w.busy += 5
    assert "Строка 3 другая:" not in reader.ask(w, "@1")["target"]
    reader.seen["@1"]["at"] -= askfull.AGAIN + 1
    assert "Строка 3 другая:" in reader.ask(w, "@1")["target"]


def test_window_that_did_not_grow(reader):
    """Не вышло прочитать — показываем видимое и честно говорим, что это не всё."""
    w = Window(screen("full358_mail"))
    a = reader.ask(w, "@1")
    assert a["cut"]["key"] == "window" and LETTER.endswith(field(a, "ask"))
    assert w.size == "80x24" and not {"window-size", "@pult_tall"} & set(w.opts)
    two = window("mail", panes=2)                                              # в окне несколько панелей — не трогаем
    assert reader.ask(two, "@2")["cut"]["key"] == "window" and not two.sizes
    plain = window("mail", alt=0)                                             # без отдельного экрана всё есть в истории
    assert field(reader.ask(plain, "@3"), "text") == LETTER and not plain.sizes


def test_already_read_text_stays_when_reading_fails(reader):
    w = window("mail")
    whole = reader.ask(w, "@1")
    w.high, w.busy = w.low, w.busy + 5
    reader.seen["@1"]["at"] -= askfull.AGAIN + 1
    assert reader.ask(w, "@1")["sig"] == whole["sig"]                          # для показа — прочитанное
    w.busy += 5
    a = reader.ask(w, "@1", fresh=True)                                        # перед «Да» — только то, что видно
    assert a["cut"]["key"] == "window" and a["sig"] != whole["sig"]


def test_size_returns_after_any_error(reader):
    w = window("mail")
    w.fail = RuntimeError("tmux пропал")
    with pytest.raises(RuntimeError):
        askfull._grow(w, "@1", askfull._look(w, "@1"))
    assert w.size == "80x24" and w.sizes[0] == "400x1000"
    w = window("mail")
    w.opts["window-size"] = "manual"                                           # размером управляет терминал человека
    assert field(reader.ask(w, "@2"), "text") == LETTER and w.opts["window-size"] == "manual"
    assert "-u -t @2 window-size" not in " ".join(w.guard[0])


# ---------- то же на настоящем tmux ----------

PAINTER = """
import os, signal, sys, time
low, high = (open(x, encoding="utf-8").read().split("\\n") for x in sys.argv[1:3])
def draw(*_):
    rows = low if os.get_terminal_size().lines < 100 else high
    sys.stdout.write("\\033[?1049h\\033[2J\\033[H" + "\\r\\n".join(rows).rstrip())
    sys.stdout.flush()
signal.signal(signal.SIGWINCH, draw)
draw()
while True:
    time.sleep(60)
"""


@pytest.fixture
def live(tmp_path, tmux_socket):  # noqa: F811
    if not shutil.which("tmux"):
        pytest.skip("нужен tmux")
    prog = tmp_path / "painter.py"
    prog.write_text(PAINTER, encoding="utf-8")
    for x in ("mail", "mail_tall"):
        (tmp_path / x).write_text("\n".join(screen(f"full358_{x}")), encoding="utf-8")
    subprocess.run(["tmux", "-S", tmux_socket, "new-session", "-d", "-s", "t", "-x", "80", "-y", "24",
                    f"{sys.executable} {prog} {tmp_path / 'mail'} {tmp_path / 'mail_tall'}"], check=True)
    t = Tmux("t", socket=tmux_socket)
    wid = t.run("list-windows", "-t", "t", "-F", "#{window_id}").strip()
    assert wait(lambda: "esc to cancel" in "\n".join(t.screen(wid)))
    return t, wid


def state(t: Tmux, wid: str) -> str:
    return t.run("display-message", "-p", "-t", wid, "#{window_width}x#{window_height} #{@pult_tall}").strip() + \
        t.run("show-options", "-w", "-v", "-t", wid, "window-size").strip()


def test_real_tmux_reads_whole_letter_and_returns_size(live, tmp_path):
    t, wid = live
    r = askfull.Reader(tmp_path / "locks")
    assert field(r.ask(t, wid), "text") == LETTER
    assert state(t, wid) == "80x24"
    assert t.screen(wid, 60) == [x for x in screen("full358_mail") if x.strip()]


def test_real_tmux_returns_size_itself(live, monkeypatch):
    """Пульт остановили, пока окно высокое: прежний размер через ``GUARD`` возвращает сам tmux."""
    t, wid = live
    monkeypatch.setattr(askfull, "GUARD", 1)
    now, real, seen = askfull._look(t, wid), t.run, []

    def run(*args, **kw):
        if "resize-window" in seen:                                            # после смены размера пульта больше нет
            raise KeyboardInterrupt
        seen.extend(args)
        return real(*args, **kw)
    monkeypatch.setattr(t, "run", run)
    with pytest.raises(KeyboardInterrupt):
        askfull._grow(t, wid, now)
    monkeypatch.undo()
    assert state(t, wid).startswith("400x1000 80x24:0:")
    began = time.monotonic()
    assert "esc to cancel" in "\n".join(t.screen(wid)) and time.monotonic() - began > 0.3   # читатель дождался
    assert state(t, wid) == "80x24"


def test_two_readers_take_turns(live, tmp_path):
    """Бот и панель читают одно окно сразу: оба видят весь текст, размер — прежний."""
    t, wid = live
    got: list = []
    rs = [askfull.Reader(tmp_path / "locks") for _ in range(3)]
    ts = [threading.Thread(target=lambda r=r: got.append(field(r.ask(t, wid), "text"))) for r in rs]
    for x in ts:
        x.start()
    for x in ts:
        x.join(20)
    assert got == [LETTER] * 3 and state(t, wid) == "80x24"


# ---------- нажать пункт ----------

class Scrolled:
    """Вопрос, у которого на экран помещается один вариант: остальные — «↑ 2 more», «↓ 1 more»."""

    def __init__(self, *names: str):
        self.names, self.at, self.keys_sent = names, 0, []

    def screen(self, wid, n=60):
        up, down = self.at, len(self.names) - self.at - 1
        return ["● Раньше в переписке: 2. Подробный", "─" * 80, "  Ask · Отчёт", "  Какой отчёт присылать?",
                *([f"    ↑ {up} more"] if up else []), f"  ❯ {self.at + 1}. {self.names[self.at]}",
                *([f"    ↓ {down} more"] if down else []), "  ↑/↓ to navigate · enter to select · esc to cancel"]

    def keys(self, wid, *keys):
        self.keys_sent += keys
        self.at = max(0, min(len(self.names) - 1, self.at + {"Down": 1, "Up": -1}.get(keys[0], 0)))


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(askfull.time, "sleep", lambda s: None)


def test_choose_scrolls_to_a_hidden_answer(quick):
    t = Scrolled("Короткий", "Подробный", "Сводный", "Никакой")
    askfull.choose(t, "@1", n="3")
    assert t.keys_sent == ["Down", "Down", "Enter"] and t.at == 2
    askfull.choose(t, "@1", n="1")
    assert t.keys_sent[3:] == ["Up", "Up", "Enter"]
    with pytest.raises(ValueError):
        askfull.choose(Scrolled("Короткий", "Подробный"), "@1", n="7")


def test_choose_takes_the_button_not_the_quote(quick):
    t = MarksTmux([x for x in screen("full358_nested") if x.strip()])           # «2. No» есть и в тексте модели
    askfull.choose(t, "@1", n="2")
    assert t.keys_sent == ["Down", "Enter"]
    assert "2. Yes, and don't ask again" in next(x for x in reversed(t.lines) if "❯" in x)


def test_choose_stops_when_the_ask_has_changed(quick):
    def same():
        raise ValueError("другая просьба")
    t = MarksTmux([x for x in screen("full358_edit") if x.strip()])
    with pytest.raises(ValueError, match="другая просьба"):
        askfull.choose(t, "@1", n="3", same=same)
    assert "Enter" not in t.keys_sent
