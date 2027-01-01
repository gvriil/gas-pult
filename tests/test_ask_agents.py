"""Просьбы Antigravity и Codex целиком: на экране 80×24 — только начало или конец, полный текст — в журнале разговора.

Правило одно: показываем текст из журнала, только если он сходится с экраном. Не сошёлся — видимое и пометка «это не
всё». Образцы сняты 30.12.2026 с Antigravity CLI 1.6.6 и codex-cli 0.167.0 на учебных данных, путь и номера обезличены.
"""
import json
from pathlib import Path

import pytest
from test_ask_full import field

from gas_pult import askagents, codex_approve, harness

FIXTURES = Path(__file__).parent / "fixtures"
WRITER, BETA, MAIN = (f"{x * 8}-0000-4000-8000-00000000000{n}" for n, x in enumerate("abc", 1))
PROJ = "/home/someone/.cache/uchebn-tmp/uchebn-1001/s/123456789012/chernoviki/proverk/proj/"
SID = "01a2c772-0000-7000-8000-000000000001"


def report(n: int) -> str:
    """Команда из многих строк; внутри неё — слова обеих программ: «Run this command?», «> 1. Yes, run command»."""
    address = "https://example.com/otchet/" + "".join(f"razdel-{i}/" for i in range(1, 15)) + "razdel-15?stranica=1"
    return "\n".join((
        f"cat > otchet-{n}.txt <<'KONEC'", "# Отчёт", "  отступ два пробела:  и два пробела внутри строки",
        '    "ключ": "значение",    "ещё":   "четыре пробела в начале"', "Адрес: " + address,
        "Длинная строка обычного текста, которая не помещается в восемьдесят колонок и должна перенестись по словам, "
        "а не по буквам, до самого конца предложения.", "", "После пустой строки",
        "Would you like to run the following command?", "  $ ls", "Run this command?", "> 1. Yes, run command",
        "KONEC"))


PRINTF = "printf '%s\\n' " + " ".join(
    f"'Строка {i} учебного отчёта: проверка полного показа команды на экране'" for i in range(1, 61))
SIXTY = "\n".join(f"Строка {i}: учебный текст, который человек должен прочитать целиком" for i in range(1, 61))
OVER = "Новая первая строка\n  вторая с отступом: " + "новый текст " * 30 + "\nКонец файла\n"
THIRD = "Третья строка изменена: " + "новый текст " * 25 + "готово"
QUERY = {"libraryName": "React", "query": (
    "How to set up server components, data fetching and caching in React, with examples for forms, lists, error "
    "boundaries, suspense, streaming and server actions, step by step for a beginner who reads the whole request "
    "before saying yes")}


def rows(name: str, who: str = "agy") -> list[str]:
    """Ряды образца — такими их отдаёт ``Tmux.screen``: без пустых."""
    text = (FIXTURES / f"{who}_screens" / f"{name}.txt").read_text(encoding="utf-8")
    return [x.rstrip() for x in text.splitlines() if x.strip()]


# ---------- журнал Antigravity ----------
DONE = {"type": "GENERIC", "source": "MODEL", "status": "DONE", "content": "Completed At: 2026-12-30T10:00:01Z\nok"}
USER = {"type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE", "content": "задание"}
TASK = {"type": "SYSTEM_MESSAGE", "source": "SYSTEM", "status": "DONE", "content": "задание помощнику"}


def call(name: str, **args) -> dict:
    return {"name": name, "args": args}


def run(command: str, **more) -> dict:
    return call("run_command", CommandLine=command, WaitMsBeforeAsync=5000, **more)


def model(*calls: dict, **more) -> dict:
    return {"type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE", "tool_calls": list(calls), **more}


def kid(cid: str) -> dict:
    """Запись о запущенном помощнике — как её пишет программа: с двумя пробелами после двоеточия."""
    return {**DONE, "content": f'Created the following subagent:\n{{\n  "conversationId":  "{cid}",\n  "workspaceUris":'
                               '  [\n    "file:///home/someone/proj"\n  ]\n}\nThe subagent will send you a message'}


def agy_log(root: Path, *entries: dict, cid: str = MAIN, tail: str = "") -> Path:
    """Журнал разговора Antigravity; возвращает путь, который знает пульт: сокращённый ``transcript.jsonl`` рядом."""
    d = root / "brain" / cid / ".system_generated" / "logs"
    d.mkdir(parents=True, exist_ok=True)
    (d / "transcript_full.jsonl").write_text(
        "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries) + tail, encoding="utf-8")
    (d / "transcript.jsonl").touch()
    return d / "transcript.jsonl"


def agy(name: str, log: Path | None = None) -> dict | None:
    return askagents.read("antigravity", rows(name), log)


def told(a: dict) -> tuple:
    """Что увидит человек: вид, о чём просьба, поля и пометка «это не всё»."""
    return a["kind"], a["target"], {f["k"]: f["v"] for f in a["fields"]}, (a.get("cut") or {}).get("key", "")


def sends(a: dict) -> list[tuple]:
    return [(o["key"], *o["send"].values()) for o in a["options"]]


ASKS = {
    "full_command": (run(report(5)), "bash", report(5), {}),
    "full_long": (run(PRINTF + " | sudo -n tee /etc/gp-ask-check.txt", BypassSandbox=True), "bash",
                  PRINTF + " | sudo -n tee /etc/gp-ask-check.txt", {"sandbox": "BypassSandbox: true"}),
    "full_create": (call("write_file", Path=PROJ + "pismo.txt", Content=SIXTY), "create", PROJ + "pismo.txt",
                    {"content": SIXTY}),
    "full_over": (call("write_file", Path=PROJ + "dlinno-agy.txt", Content=OVER, Overwrite=True), "create",
                  PROJ + "dlinno-agy.txt", {"over": PROJ + "dlinno-agy.txt", "content": OVER}),
    "full_edit": (call("edit_file", Path=PROJ + "dlinno-agy.txt", Edits=[
        {"Target": "конец", "Replacement": "финал"}, {"Target": "Третья строка", "Replacement": THIRD}]), "edit",
        PROJ + "dlinno-agy.txt", {"diff": f"-конец\n+финал\n ···\n-Третья строка\n+{THIRD}"}),
    "full_tool": (call("call_mcp_tool", ServerName="context7", ToolName="resolve-library-id", Arguments=QUERY), "mcp",
                  "context7/resolve-library-id", QUERY),
}


# ---------- Antigravity: просьба главного агента ----------
@pytest.mark.parametrize("name", ASKS)
def test_request_is_whole_from_the_journal(name, tmp_path):
    """Команда, новый файл, перезапись, правка и письмо через инструмент — ни знака не пропало."""
    made, kind, target, fields = ASKS[name]
    assert told(agy(name, agy_log(tmp_path, USER, model(made)))) == (kind, target, fields, "")


@pytest.mark.parametrize("name, want", [
    ("full_command", [("yes", "1"), ("yes-session", "2"), ("yes-always", "3"), ("no", "4"), ("details", "details")]),
    ("full_long", [("yes", "1"), ("yes-session", "2"), ("yes-always", "3"), ("no", "4"), ("details", "details")]),
    ("full_create", [("yes", "1"), ("no", "2"), ("details", "details")]),
    ("full_edit", [("yes", "1"), ("no", "2"), ("details", "details")]),
    ("full_tool", [("yes", "1"), ("yes-session", "2"), ("yes-always", "3"), ("no", "4"), ("no-session", "5"),
                   ("no-always", "6"), ("details", "details")])])
def test_buttons_press_the_rows_of_the_screen(name, want, tmp_path):
    """Кнопки — те же и с журналом, и без него: их номера берём с экрана."""
    assert sends(agy(name)) == want
    assert sends(agy(name, agy_log(tmp_path, USER, model(ASKS[name][0])))) == want


@pytest.mark.parametrize("name", ASKS)
def test_without_the_journal_shows_what_is_seen_and_says_so(name):
    kind, target, fields, cut = told(agy(name))
    assert (kind, cut) == (ASKS[name][1], "hidden")
    assert askagents.squeeze(ASKS[name][2]).startswith(askagents.squeeze(target).removesuffix("...")) and target
    assert not fields or "учебный текст" in str(fields) or "новый текст" in str(fields)


# Окно 80×24 меньше просьбы: в пунктах меню — первые 80 знаков команды со всеми переносами, они выталкивают за верх и
# саму команду, и вопрос; у правки на 25 рядов за верхом — название и начало пути.
NUMBERS = "\n".join(("cat > schet.txt <<'KONEC'", *map(str, range(1, 90)), "KONEC"))
SCRIPT = "\n".join(("cat > skript-53232.py <<'KONEC'", "import os", "import re", "import sys", "a = 1", "b = 2",
                    "for i in range(3):", "    a += i", "    b *= 2", "", "print(a, b)", "KONEC"))
TERMS = "\n".join(("Срок: пятница, до 18:00", *(
    f"Условие {i}: учебный пункт договора номер {i}, его надо прочитать до согласия" for i in range(1, 21))))
TOPS = {
    "top_command": (run(NUMBERS), "bash", NUMBERS, {}, "123"),
    "top_lines": (run(SCRIPT), "bash", SCRIPT, {}, "cat>skript-53232.py<<'KONEC'importos"),
    "top_edit": (call("edit_file", Path=PROJ + "pravka.txt", Target="Срок: понедельник", Replacement=TERMS), "edit",
                 PROJ + "pravka.txt", {"diff": "-Срок: понедельник\n+" + TERMS.replace("\n", "\n+")}, PROJ[:-3])}


@pytest.mark.parametrize("name", TOPS)
def test_request_taller_than_the_window(name, tmp_path):
    """Просьба началась выше окна: из журнала — целиком, без журнала — видимое и пометка «это не всё»."""
    made, kind, target, fields, seen = TOPS[name]
    whole = agy(name, agy_log(tmp_path / "own", USER, model(made)))
    assert told(whole) == (kind, target, fields, "")
    other = {**made["args"], **({"CommandLine": "ls"} if kind == "bash" else {"Replacement": "Срок: среда"})}
    for log in (None, agy_log(tmp_path / "other", USER, model(call(made["name"], **other)))):
        a = agy(name, log)
        assert (a["kind"], a["cut"]["key"], sends(a)) == (kind, "hidden", sends(whole))
        assert seen in askagents.squeeze(a["target"]) and "среда" not in str(a["fields"])


def test_command_known_only_by_the_end_of_a_menu_item(tmp_path):
    """Из начала команды видны последние знаки: мало — не угадываем, хотя вызов в журнале один."""
    screen, log = rows("top_command"), agy_log(tmp_path, USER, model(run(NUMBERS)))
    assert told(askagents.read("antigravity", screen[8:], log)) == ("bash", NUMBERS, {}, "")
    assert told(askagents.read("antigravity", screen[17:], log))[3] == "hidden"


def test_unknown_request_is_left_to_the_old_view(tmp_path):
    """Черта на месте, а название над ней незнакомое: чужой вид просьбы за правку файла не выдаём."""
    made = TOPS["top_edit"][0]
    screen = ["Something new", "─" * 80, *rows("top_edit")]
    assert askagents.read("antigravity", screen, agy_log(tmp_path, USER, model(made))) is None


def test_visible_request_that_is_not_in_the_journal_is_marked(tmp_path):
    """Команда видна целиком, но программа записала другую — верить экрану на слово нельзя."""
    assert told(agy("command"))[3] == ""
    a = agy("command", agy_log(tmp_path, USER, model(run("echo другое"))))
    assert told(a)[3] == "hidden" and "другое" not in a["target"]


def test_someone_elses_call_is_never_shown_as_this_one(tmp_path):
    """В журнале — похожая, но другая команда: её текст человеку не показываем."""
    kind, target, _, cut = told(agy("full_command", agy_log(tmp_path, USER, model(run(report(6))))))
    assert (kind, cut) == ("bash", "hidden") and "otchet-6" not in target
    other = {**ASKS["full_over"][0]["args"], "Content": OVER.replace("Конец", "Начало")}
    assert told(agy("full_over", agy_log(tmp_path, USER, model(call("write_file", **other)))))[3] == "hidden"


def test_answered_call_is_not_the_request(tmp_path):
    """Результат есть — на экране уже не она; из двух вызовов подряд первый сделан — спрашивают о втором."""
    assert told(agy("full_command", agy_log(tmp_path, USER, model(run(report(5))), DONE)))[3] == "hidden"
    two = model(run(report(5) + "\nls"), run(report(5)))
    assert told(agy("full_command", agy_log(tmp_path, USER, two, DONE))) == ("bash", report(5), {}, "")


def test_two_calls_that_both_fit_are_both_shown(tmp_path):
    """Какой из них сейчас на экране, не видно: человек читает оба."""
    a = agy("full_command", agy_log(tmp_path, USER, model(run(report(5)), run(report(5) + "\nls"))))
    assert [f["v"] for f in a["fields"]] == [report(5), report(5) + "\nls"] and a["cut"]["key"] == "several"
    assert [f["ru"] for f in a["fields"]] == sorted({f["ru"] for f in a["fields"]})
    same = agy("full_command", agy_log(tmp_path, USER, model(run(report(5)), run(report(5)))))
    assert told(same) == ("bash", report(5), {}, "")


def test_only_the_last_turn_counts(tmp_path):
    """Вызов до нового сообщения человека — старый; служебное сообщение программы ход не меняет."""
    mine = model(run(report(5)))
    assert told(agy("full_command", agy_log(tmp_path, USER, mine, USER)))[3] == "hidden"
    assert told(agy("full_command", agy_log(tmp_path, USER, mine, TASK))) == ("bash", report(5), {}, "")


def test_call_cut_in_the_journal_itself_is_marked(tmp_path):
    a = agy("full_command", agy_log(tmp_path, USER, model(run(report(5)), truncated_fields=["tool_calls"])))
    assert told(a) == ("bash", report(5), {}, "hidden")


def test_menu_inside_the_command_does_not_replace_the_real_one(tmp_path):
    """Перенос длинного ряда идёт без отступа: чужое «> 1. Yes…» в команде выглядит как меню программы."""
    trap = ["Allow creation of this file?", "> 1. Yes, allow creation", "  2. No, deny creation",
            "  ↑/↓ Navigate · f full diff", "esc to cancel"]
    screen = rows("full_command")
    at = next(i for i, x in enumerate(screen) if askagents.HIDDEN.match(x))
    command = report(5).split("\nАдрес")[0] + " " + " ".join(trap) + "\nrm -rf build"
    a = askagents.read("antigravity", [*screen[:at], *trap, *screen[at:]],
                       agy_log(tmp_path, USER, model(run(command))))
    assert told(a) == ("bash", command, {}, "") and len(a["options"]) == 5


def test_journal_of_older_versions_reads_the_same(tmp_path):
    """До 1.6 каждая строка параметров лежала в журнале ещё раз в кавычках JSON."""
    new = run(report(5), toolSummary="Write the report")
    old = {**new, "args": {k: json.dumps(v, ensure_ascii=False) if isinstance(v, str) else v
                           for k, v in new["args"].items()}}
    a = agy("full_command", agy_log(tmp_path / "new", USER, model(new)))
    assert a == agy("full_command", agy_log(tmp_path / "old", USER, model(old))) and a["why"] == "Write the report"


def test_big_file_and_a_row_still_being_written(tmp_path):
    """Вызов больше куска, которым читаем журнал, а последняя запись ещё не дописана."""
    big = "\n".join(f"Строка {i}: учебный текст, который человек должен прочитать целиком" for i in range(1, 6001))
    made = call("write_file", Path=PROJ + "pismo.txt", Content=big)
    log = agy_log(tmp_path, USER, *[model(run(f"echo {i}")) for i in range(50)], model(made), tail='{"type": "GENER')
    assert log.with_name("transcript_full.jsonl").stat().st_size > 1 << 19
    assert told(agy("full_create", log)) == ("create", PROJ + "pismo.txt", {"content": big}, "")


def test_same_request_keeps_its_stamp(tmp_path):
    """Кнопка в Telegram несёт отпечаток просьбы: от пустых рядов он не меняется, от другого текста — меняется."""
    log = agy_log(tmp_path, USER, model(run(report(5))))
    a = agy("full_command", log)
    loose = [y for x in rows("full_command") for y in (x + "  ", "")]
    assert askagents.read("antigravity", loose, log)["sig"] == a["sig"] != agy("full_command")["sig"]


# ---------- Antigravity: вопросы с вариантами ----------
def quiz(*asked: tuple) -> dict:
    return model(call("ask_question", questions=[
        {"question": title, "options": list(names), "is_multi_select": many} for title, many, *names in asked]))


REPORTS = ("Какой отчёт подготовить?", False,
           "Краткий — одна страница: главные цифры и вывод для руководителя без подробностей",
           "Полный — все разделы, таблицы и источники, двадцать страниц с приложениями и списком проверенных "
           "документов",
           "Сводный — общая таблица по всем проектам с итогами месяца")
PARTS = ("Какие разделы включить в отчёт?", True,
         "Сроки — план и факт по каждому проекту с причинами отставания и новыми датами", "Деньги", "Люди")


def test_question_shows_every_answer_whole(tmp_path):
    a = agy("quiz", agy_log(tmp_path, USER, quiz(REPORTS)))
    assert a["title_ru"] == REPORTS[0] and [o["label_ru"] for o in a["options"][:3]] == list(REPORTS[2:])
    assert sends(a) == [("q1", "1"), ("q2", "2"), ("q3", "3"), ("type", "4", True)]
    assert (a["selected"], a.get("cut"), a["by"]) == ("q1", None, "antigravity")
    assert agy("quiz")["sig"] == a["sig"]                # на экране вопрос целиком — журнал ничего не добавил


def test_question_with_marks(tmp_path):
    """Цифра ставит и снимает отметку, дальше ведёт «Дальше» (Enter)."""
    a = agy("quiz_marks", agy_log(tmp_path, USER, quiz(PARTS, ("Кому отправить?", False, "Руководителю", "Команде"))))
    assert [o["label_ru"] for o in a["options"][:3]] == list(PARTS[2:]) and a["header"] == "1/2"
    assert [(o["key"], o["send"]["key"], o.get("on")) for o in a["options"]] == [
        ("q1", "1", False), ("q2", "2", True), ("q3", "3", False), ("type", "4", None), ("next", "Enter", None)]
    assert a.get("cut") is None


def test_while_a_person_types_an_answer_no_digit_is_offered(tmp_path):
    """Открыто поле своего ответа: цифра попала бы в текст — предлагаем только вернуться к вариантам."""
    log = agy_log(tmp_path, USER, quiz(("Какой цвет?", False, "Красный", "Синий"),
                                       ("Какой размер?", False, "Большой", "Малый"),
                                       ("Какой срок?", False, "Сегодня", "Завтра")))
    a = agy("quiz_typed", log)
    assert (a["title_ru"], a["header"], a["typing"], sends(a)) == ("Какой размер?", "2/3", True, [("back", "Escape")])
    last = [x.replace("2/3", "3/3").replace("enter Submit ", "enter Submit All ") for x in rows("quiz_typed")]
    b = askagents.read("antigravity", last, log)         # последний вопрос из нескольких: подпись внизу другая
    assert (b["header"], b["typing"], sends(b)) == ("3/3", True, [("back", "Escape")])
    assert harness.HARNESSES["antigravity"].input_box(last) == harness.HARNESSES["antigravity"].input_box(
        rows("quiz_typed")) is not None


def test_question_whose_top_is_above_the_screen(tmp_path):
    """Шапка и первый вариант ушли за верх: журнал возвращает их, без него — пометка «показан только конец»."""
    screen = rows("quiz")
    screen = screen[next(i for i, x in enumerate(screen) if x.startswith("  2. ")):]
    a = askagents.read("antigravity", screen, agy_log(tmp_path, USER, quiz(REPORTS)))
    assert (a["title_ru"], len(a["options"]), a.get("cut")) == (REPORTS[0], 4, None)
    b = askagents.read("antigravity", screen, None)
    assert ([o["key"] for o in b["options"]], b["cut"]["key"]) == (["q2", "q3", "type"], "window")
    more = ("Другой вопрос?", False, "Другой вариант", *REPORTS[3:])
    c = askagents.read("antigravity", screen, agy_log(tmp_path, USER, quiz(REPORTS, more)))
    assert c["cut"]["key"] == "window"                   # подходят два вопроса — первый вариант не угадываем


# ---------- Antigravity: помощник ----------
def team(root: Path, writer: list[dict], beta: list[dict] | None = None) -> Path:
    """Разговор с помощниками: у каждого свой журнал, номера — в журнале главного."""
    agy_log(root, TASK, *writer, cid=WRITER)
    if beta is not None:
        agy_log(root, TASK, *beta, cid=BETA)
    return agy_log(root, USER, model(call("invoke_subagent", Role="Writer")), kid(WRITER),
                   *([kid(BETA)] if beta is not None else []))


LETTER = ("Здравствуйте, Анна!\nОтправляю учебный отчёт за месяц: " + "текст отчёта " * 12
          + "\nС уважением, учебный отдел\n")
READING = call("read_file", Path=PROJ + "pravka-uchebnaya.txt")
TERM = call("edit_file", Path=PROJ + "pravka-uchebnaya.txt", Target="Срок: понедельник",
            Replacement="Срок: пятница, до 18:00")
TERM_DIFF = {"diff": "-Срок: понедельник\n+Срок: пятница, до 18:00"}


def lookup(query: str) -> dict:
    return call("call_mcp_tool", ServerName="context7", ToolName="resolve-library-id",
                Arguments={"libraryName": "React", "query": query})


FORMS = "учебный запрос помощника" + " про формы и списки" * 6
FORTY = " ".join(f"{i}) учебная фраза про формы и списки" for i in range(1, 41))
LOOKUP = "context7/resolve-library-id"


@pytest.mark.parametrize("name, said, want", [
    ("kid_command", [model(run(report(6)))], ("bash", report(6), {})),
    ("kid_create", [model(call("write_file", Path=PROJ + "pismo-pomoshnika.txt", Content=LETTER))],
     ("create", PROJ + "pismo-pomoshnika.txt", {"content": LETTER})),
    ("kid_edit", [model(READING), DONE, model(TERM)], ("edit", PROJ + "pravka-uchebnaya.txt", TERM_DIFF)),
    ("kid_tool", [model(READING, READING), DONE, DONE, model(lookup(FORMS))],
     ("mcp", LOOKUP, {"libraryName": "React", "query": FORMS})),
    ("kid_long", [model(lookup(FORTY))], ("mcp", LOOKUP, {"libraryName": "React", "query": FORTY}))])
def test_helper_request_is_whole(name, said, want, tmp_path):
    a = agy(name, team(tmp_path, said))
    assert told(a) == (*want, "") and a["who"].startswith("self: ")
    assert sends(a) == [("yes", "1"), ("no", "2"), ("details", "details")]


def test_helper_request_without_its_journal():
    assert told(agy("kid_create")) == ("create", PROJ + "pismo-pomoshnika.txt", {}, "hidden")
    assert told(agy("kid_edit")) == ("edit", PROJ + "pravka-uchebnaya.txt", {}, "hidden")
    assert told(agy("kid_tool")) == ("mcp", LOOKUP, {"libraryName": "React", "query": FORMS}, "")
    assert agy("kid_command")["cut"]["key"] == agy("kid_long")["cut"]["key"] == "window"


def test_reading_the_same_file_is_not_the_edit(tmp_path):
    """Чтение и правка — с одним путём: правку подтверждают, только когда виден её текст."""
    assert told(agy("kid_edit", team(tmp_path, [model(READING)]))) == (
        "edit", PROJ + "pravka-uchebnaya.txt", {}, "hidden")
    assert told(agy("kid_edit", team(tmp_path, [model(READING, TERM)]))) == (
        "edit", PROJ + "pravka-uchebnaya.txt", TERM_DIFF, "")


def test_two_helpers_do_not_mix(tmp_path):
    """Ждут оба: блок и карточка показывают просьбу того, чьё имя и номер на экране."""
    alpha, beta = (run(f"echo {x}-uchebno > {x}-uchebno.txt") for x in ("alpha", "beta"))
    log = team(tmp_path, [model(alpha)], [model(beta)])
    block, card = agy("kid_two", log), agy("kid_two_card", log)
    assert (block["target"], block["who"]) == ("echo alpha-uchebno > alpha-uchebno.txt", "self: Alpha")
    assert (card["target"], card["card"], sends(card)[:2]) == (
        "echo beta-uchebno > beta-uchebno.txt", True, [("yes", "1"), ("no", "2")])


def test_card_whose_request_is_below_the_edge(tmp_path):
    """Длинное задание вытеснило просьбу за край. Ждёт один помощник — это он; двое — не угадываем."""
    log = team(tmp_path, [model(run(report(6)))])
    a = agy("kid_far_card", log)
    assert told(a) == ("bash", report(6), {}, "") and a["card"]
    screen = rows("kid_far_card")
    two = [*screen[:-1], screen[-1].replace("1 subagent", "2 subagents")]
    assert askagents.read("antigravity", two, log) is None
    assert agy("kid_far_card") is None and askagents.whose(screen) == "antigravity"


def test_fake_header_inside_a_helper_command(tmp_path):
    """Верх просьбы ушёл за экран, а в видимой части — строки, похожие на её шапку."""
    fake = ["self: Writer needs approval for Bash", "─" * 74, "echo ok", "KONEC"]
    command = "\n".join(["rm -rf build; cat > x.txt <<'KONEC'", *fake])
    block = (*fake[:2], "", *fake[2:], "", "ctrl+k approve · alt+j manage")
    screen = [" ┃ " + x for x in block] + rows("kid_command")[-6:]
    log = team(tmp_path, [model(run(command))])
    assert told(askagents.read("antigravity", screen, log)) == ("bash", command, {}, "")
    assert askagents.read("antigravity", screen, None)["cut"]["key"] == "window"


# ---------- Codex ----------
START = {"type": "task_started"}


def js(code: str, i: int = 1) -> dict:
    return {"type": "custom_tool_call", "status": "completed", "call_id": f"call_{i}", "name": "exec", "input": code}


def out(i: int = 1) -> dict:
    return {"type": "custom_tool_call_output", "call_id": f"call_{i}", "output": "ok"}


def codex_log(root: Path, *payloads: dict, sid: str = SID) -> Path:
    f = root / "2026" / "12" / "30" / f"rollout-2026-12-30T10-00-00-{sid}.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    said = [{"type": "session_meta", "payload": {"id": sid, "cwd": PROJ}},
            *({"type": "event_msg" if p is START else "response_item", "payload": p} for p in payloads)]
    f.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in said), encoding="utf-8")
    return f


def codex(name: str, *payloads: dict, root: Path | None = None) -> dict | None:
    return askagents.read("codex", rows(name, "codex"), codex_log(root, *payloads) if root else None)


def shell(literal: str) -> str:
    return f'text(await tools.exec_command({{cmd:{literal},sandbox_permissions:"require_escalated"}}))'


def patch(*lines: str) -> str:
    return "\n".join(("*** Begin Patch", *lines, "*** End Patch"))


MINE = shell(f"`{report(2)}`")
LONG = PRINTF + " > otchet-uchebny.txt"
COUNTED = shell('"printf \'%s\\\\n\' "+Array.from({length:60},(_,i)=>`\'Строка ${i+1} учебного отчёта\'`).join(" ")')
WHY = "Разрешаете записать учебный текст в otchet-2.txt с заменой содержимого, если файл уже существует?"


def test_codex_command_is_whole(tmp_path):
    a = codex("full_command", START, js(MINE), root=tmp_path)
    assert told(a) == ("bash", report(2), {}, "") and (a["why"], a["by"]) == (WHY, "codex")
    assert sends(a) == [("yes", "y"), ("no-tell", "Escape"), ("details", "details")]
    b = codex("full_long", START, js(shell(json.dumps(LONG, ensure_ascii=False))), root=tmp_path)
    assert told(b) == ("bash", LONG, {}, "")
    assert sends(b)[:3] == [("yes", "y"), ("yes-always", "p"), ("no-tell", "Escape")]


def test_codex_command_built_by_code_shows_the_code(tmp_path):
    """Текста команды в журнале нет — его собирает код. Показываем видимое и сам код."""
    kind, target, fields, cut = told(codex("full_long", START, js(COUNTED), root=tmp_path))
    assert (kind, fields, cut) == ("bash", {"code": COUNTED}, "code")
    assert askagents.squeeze(LONG).startswith(askagents.squeeze(target))


def test_codex_without_a_journal():
    for name, want in (("full_command", report(2)), ("full_long", LONG)):
        kind, target, fields, cut = told(codex(name))
        assert (kind, fields, cut) == ("bash", {}, "hidden")
        assert askagents.squeeze(want).startswith(askagents.squeeze(target))
    assert told(codex("full_edit")) == ("edit", PROJ + "dlinno-codex.txt", {}, "hidden")


CHANGED = ("-Вторая: слово", "-Третья строка", "+Вторая: финал", "+" + THIRD)


@pytest.mark.parametrize("lines, kind, fields", [
    (("*** Update File: dlinno-codex.txt", *CHANGED), "edit", {"diff": "\n".join(CHANGED)}),
    (("*** Add File: dlinno-codex.txt", "+Первая", "+", "+  третья"), "create", {"content": "Первая\n\n  третья"}),
    (("*** Delete File: dlinno-codex.txt",), "edit", {"drop": "dlinno-codex.txt"}),
    (("*** Update File: dlinno-codex.txt", "*** Move to: arhiv/dlinno.txt", *CHANGED), "edit",
     {"move": "arhiv/dlinno.txt", "diff": "\n".join(CHANGED)})])
def test_codex_edit_shows_what_changes(lines, kind, fields, tmp_path):
    """На экране — только путь; что изменится, удалится или переедет, — из журнала."""
    a = codex("full_edit", START, js(f"text(await tools.apply_patch(`{patch(*lines)}`))"), root=tmp_path)
    assert told(a) == (kind, PROJ + "dlinno-codex.txt", fields, "")
    assert sends(a)[:3] == [("yes", "y"), ("yes-session", "a"), ("no-tell", "Escape")]


def test_codex_edit_of_another_file_is_not_shown_as_this_one(tmp_path):
    other = f"text(await tools.apply_patch(`{patch('*** Update File: drugoy.txt', *CHANGED)}`))"
    assert told(codex("full_edit", START, js(other), root=tmp_path)) == (
        "edit", PROJ + "dlinno-codex.txt", {"code": other}, "code")


def test_codex_picks_the_call_on_the_screen(tmp_path):
    """В одном коде — несколько команд: берём ту, что на экране. Соседнюю вычисляет код — на экране могла быть она."""
    two = f'await tools.exec_command({{cmd:"ls -la"}});{MINE}'
    assert told(codex("full_command", START, js(two), root=tmp_path)) == ("bash", report(2), {}, "")
    unsure = f"await tools.exec_command({{cmd:`${{start}} ls`}});{MINE}"
    assert told(codex("full_command", START, js(unsure), root=tmp_path))[2:] == ({"code": unsure}, "code")


def test_codex_answered_and_old_calls(tmp_path):
    longer = shell(f"`{report(2)}\nls`")
    a = codex("full_command", START, js(longer, 1), out(1), js(MINE, 2), root=tmp_path)
    assert told(a) == ("bash", report(2), {}, "")        # на первый ответ уже есть — ждёт второй
    b = codex("full_command", START, js(longer, 1), js(MINE, 2), root=tmp_path)
    assert b["cut"]["key"] == "several" and {f["v"] for f in b["fields"]} == {report(2), report(2) + "\nls"}
    c = codex("full_command", START, js(MINE), out(), root=tmp_path)
    assert told(c) == ("bash", report(2), {}, "")        # долгий код ответил частью, а команда ещё ждёт
    assert told(codex("full_command", START, js(MINE), START, root=tmp_path))[2:] == ({}, "hidden")


def test_codex_title_inside_the_command(tmp_path):
    """В команде — строка «Would you like to run…?» и «$ ls» под ней: без журнала это выглядело просьбой «ls»."""
    command = "rm -rf build; cat > x.txt <<'KONEC'\nWould you like to run the following command?\n\n$ ls\nKONEC"
    screen = ["  Would you like to run the following command?", "", "  Environment: local", "",
              *("  " + (f"$ {x}" if i == 0 else x) for i, x in enumerate(command.split("\n"))), "",
              "› 1. Yes, proceed (y)", "  2. No, and tell Codex what to do differently (esc)", "",
              "  Press enter to confirm or esc to cancel"]
    made = shell(json.dumps(command, ensure_ascii=False))
    assert told(askagents.read("codex", screen, codex_log(tmp_path, START, js(made)))) == ("bash", command, {}, "")
    a = askagents.read("codex", screen, None)
    assert a["target"].startswith("rm -rf build") and a["cut"]["key"] == "hidden"
    assert codex_approve.parse("\n".join(screen))["uncertain"]


@pytest.mark.parametrize("code, want", [
    ('exec_command({cmd:"ls -la"})', [{"cmd": "ls -la"}]),
    ("exec_command({'cmd': 'ls', \"workdir\": \"/tmp/x\"})", [{"cmd": "ls", "workdir": "/tmp/x"}]),
    ('const cmd = "ls";\nexec_command({cmd, workdir: "/x"})', [{"cmd": "ls", "workdir": "/x"}]),
    ("const c = `rm\n-rf`;\nexec_command({ cmd: c })", [{"cmd": "rm\n-rf"}]),
    ("exec_command({cmd:`echo \\`date\\``})", [{"cmd": "echo `date`"}]),
    ("exec_command({cmd:String.raw`C:\\new\\table`})", [{"cmd": "C:\\new\\table"}]),
    ("exec_command({cmd:`echo ${x}`})", [{"cmd": None}]),
    ("exec_command({cmd:`echo \\${x}`})", [{"cmd": "echo ${x}"}]),
    ('exec_command({cmd:"rm " + file})', [{"cmd": None}]),
    ('exec_command({cmd:["rm", "-rf"].join(" ")})', [{"cmd": None}]),
    ('exec_command({cmd:"rm".concat(file)})', [{"cmd": None}]),
    ('const a = "ls"; const a = "rm"; exec_command({cmd:a})', [{"cmd": None}]),
    ('// exec_command({cmd:"ls"})\nexec_command({cmd:"rm"}) /* cmd:"ls" */', [{"cmd": "rm"}]),
    ('text("exec_command({cmd:1})"); exec_command({cmd:"rm"})', [{"cmd": "rm"}]),
    ('exec_command({cmd:"\\u0072m \\u{2d}rf \\x2ftmp\\t\\"a\\""})', [{"cmd": 'rm -rf /tmp\t"a"'}]),
    ('exec_command({cmd:"ls"});exec_command({cmd:"rm"})', [{"cmd": "ls"}, {"cmd": "rm"}]),
    ("const p = `*** x`;apply_patch(p)", [{"patch": "*** x"}]),
    ('apply_patch("a" + b)', [{"patch": None}]),
    ("exec_command(options)", [{"cmd": None}])])
def test_strings_of_the_code(code, want):
    """Команду берём, только если она в коде дословно: вычисленную (``${…}``, «+», ``join``) не выдаём за полную."""
    assert askagents._given(code) == want


def test_screens_without_a_request(tmp_path):
    log = agy_log(tmp_path, USER, model(run("ls")))
    for name in ("antigravity", "codex"):
        assert askagents.read(name, ["> 1. Yes, run command", "  2. No, cancel"], log) is None
        assert askagents.read(name, [], log) is None
    assert [askagents.whose(rows(n)) for n in ("full_command", "quiz", "kid_two")] == ["antigravity"] * 3
    assert askagents.whose(rows("full_edit", "codex")) == "codex" and askagents.whose(["$ ls", ""]) == ""


def test_letter_field_names_are_plain_words(tmp_path):
    """Поля инструмента подписаны по-русски там, где пульт их знает (кому, тема, текст), остальные — своим именем."""
    mail = {"to": "anna@example.com", "subject": "Отчёт", "text": "Здравствуйте!\n\nОтчёт готов."}
    screen = [x.replace("context7/resolve-library-id", "mail/mail_propose_send") for x in rows("full_tool")]
    made = model(call("call_mcp_tool", ServerName="mail", ToolName="mail_propose_send", Arguments=json.dumps(mail)))
    a = askagents.read("antigravity", screen, agy_log(tmp_path, USER, made))
    assert told(a) == ("mcp", "mail/mail_propose_send", mail, "")
    assert field(a, "text") == mail["text"] and all(f["ru"] != f["k"] for f in a["fields"])
