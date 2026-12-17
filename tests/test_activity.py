"""Живая строка статуса: журнал Claude Code → что агент делает сейчас; фазы до хода; API панели; правки в боте.

Журналы — выдуманные, во временной папке. Живой tmux и настоящий Claude не нужны."""

import json
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime
from http.server import ThreadingHTTPServer

import pytest

from gas_pult import activity as a
from gas_pult import bot, transcripts, webapp, webauth
from gas_pult.config import Config
from gas_pult.telegram import TelegramError

T0 = 1793520000.0                    # 2026-11-02 08:00:00 UTC


def ts(sec: float) -> str:
    return datetime.fromtimestamp(T0 + sec, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def jsonl(*entries) -> str:
    return "".join(json.dumps(e) + "\n" for e in entries)


def prompt(text, t=0):
    return {"type": "user", "timestamp": ts(t), "message": {"role": "user", "content": text}}


def use(name, arg, tid="t1", t=1, stop="tool_use"):
    return {"type": "assistant", "timestamp": ts(t),
            "message": {"stop_reason": stop, "content": [{"type": "tool_use", "id": tid, "name": name, "input": arg}]}}


def result(tid="t1", t=2):
    return {"type": "user", "timestamp": ts(t),
            "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}}


def think(t=1, stop="tool_use"):
    return {"type": "assistant", "timestamp": ts(t), "message": {"stop_reason": stop,
                                                               "content": [{"type": "thinking", "thinking": "…"}]}}


def say(text, t=3, stop="end_turn"):
    return {"type": "assistant", "timestamp": ts(t), "message": {"stop_reason": stop,
                                                               "content": [{"type": "text", "text": text}]}}


# ---------- разбор журнала ----------
@pytest.mark.parametrize("name, arg, want", [
    ("Read", {"file_path": "/home/u/projects/x/src/web/index.html"}, "Читает файл index.html"),
    ("Edit", {"file_path": "/a/b/bot.py", "old_string": "x"}, "Правит файл bot.py"),
    ("MultiEdit", {"file_path": "/a/b/bot.py"}, "Правит файл bot.py"),
    ("Write", {"file_path": "/a/b/new.md", "content": "…"}, "Создаёт файл new.md"),
    ("NotebookEdit", {"notebook_path": "/a/n.ipynb"}, "Правит файл n.ipynb"),
    ("Grep", {"pattern": "def to_claude"}, "Ищет в коде: def to_claude"),
    ("Glob", {"pattern": "**/*.py"}, "Ищет в коде: **/*.py"),
    ("WebSearch", {"query": "погода в Амстердаме"}, "Ищет в интернете: погода в Амстердаме"),
    ("WebFetch", {"url": "https://www.site.ru/path/page?token=abc"}, "Открывает ссылку site.ru"),
    ("Bash", {"command": "pytest -q", "description": "Прогнать тесты"}, "Выполняет команду: Прогнать тесты"),
    ("Bash", {"command": "ls -la"}, "Выполняет команду: ls -la"),
    ("Agent", {"description": "Разобрать журнал", "prompt": "…"}, "Запустил помощника: Разобрать журнал"),
    ("Task", {"description": "Поиск"}, "Запустил помощника: Поиск"),
    ("TodoWrite", {"todos": []}, "Обновляет план"),
    ("mcp__claude_ai_Notion__notion-search", {"query": "x"}, "Работает с Notion"),
    ("mcp__github__get_me", {}, "Работает с github"),
    ("FancyNewTool", {}, "Работает: FancyNewTool"),
])
def test_tool_words(name, arg, want):
    st = a.parse([prompt("сделай"), use(name, arg)])
    assert st["phase"] == "working" and st["text"] == want and st["tool"] == name
    assert st["since"] == pytest.approx(T0 + 1, abs=0.01)


def test_open_vs_closed_tool_use():
    entries = [prompt("сделай"), use("Read", {"file_path": "/x/a.py"})]
    assert a.parse(entries)["phase"] == "working"
    entries.append(result())                                    # инструмент вернул результат — снова думает
    st = a.parse(entries)
    assert st["phase"] == "thinking" and st["text"] == "Думает…"
    entries.append(use("Bash", {"command": "make"}, "t2", 4))   # следующий инструмент — он «сейчас»
    assert a.parse(entries)["text"] == "Выполняет команду: make"


def test_thinking_started_and_done():
    assert a.parse([prompt("привет")])["phase"] == "started"
    assert a.parse([prompt("привет")])["text"] == "Взял в работу"
    st = a.parse([prompt("привет"), think(1, "end_turn")])     # размышление с end_turn — ход ещё не закончен
    assert st["phase"] == "thinking"
    st = a.parse([prompt("привет"), think(1, "end_turn"), say("Готово, всё сделал.", 5)])
    assert st["phase"] == "done" and st["text"] == "Готово" and st["since"] == pytest.approx(T0 + 5, abs=0.01)
    st = a.parse([prompt("привет"), say("Сейчас посмотрю", 1, "tool_use")])
    assert st["phase"] == "thinking"


def test_turn_duration_and_interrupt_end_turn():
    e = [prompt("x"), use("Bash", {"command": "sleep 100"})]
    assert a.parse([*e, {"type": "system", "subtype": "turn_duration", "timestamp": ts(9)}])["phase"] == "done"
    st = a.parse([*e, prompt("[Request interrupted by user]", 9)])                # остановили — не «Готово»
    assert st["phase"] == "stopped" and st["text"] == "Выполнение остановлено"


def refusal(text, t=1.0, code="unknown"):
    return {"type": "assistant", "timestamp": ts(t), "isApiErrorMessage": True, "error": code, "message": {
        "model": "<synthetic>", "stop_reason": "stop_sequence", "content": [{"type": "text", "text": text}]}}


@pytest.mark.parametrize("text,code,error,state", [
    ("Login expired · Please run /login", "authentication_failed", "auth", "WAITING_FOR_AUTH"),
    ("Your account is on hold and can't use Claude Code.", "account_on_hold", "hold", "WAITING_FOR_AUTH"),
    ("You've hit your 5-hour limit · resets 3pm", "rate_limit", "limit", "FAILED"),
    ("API Error: 529 Overloaded", "overloaded", "overloaded", "FAILED"),
])
def test_refused_turn_is_not_done(text, code, error, state):
    """Ход кончился ошибкой поставщика — «Требуется повторный вход», а не «Готово» (101 такой ход за 14 дней)."""
    e = [prompt("x"), refusal(text, 2, code), {"type": "system", "subtype": "turn_duration", "timestamp": ts(3)}]
    st = a.combine(a.parse(e), None, {"busy": False, "dialog": False}, T0 + 600)
    assert (st["phase"], st["error"], st["action"], st["state"]) == ("failed", error, "switch", state)
    assert st["key"] == f"fail.{error}" and "API" not in st["text"] and "Login" not in st["text"]
    st = a.combine(a.parse([*e, prompt("ещё раз", 700)]), None, {"busy": True}, T0 + 701)        # новый ход — с нуля
    assert st["phase"] == "started" and not st.get("error") and st["state"] == "RUNNING"


def test_provider_retry_is_visible():
    """Claude Code повторяет запрос минутами: раньше всё это время — «Взял в работу»."""
    lines = ["❯ вопрос", "✻ 503 busy · retrying in 5s · attempt 4/10", "", "❯ ", "  esc to interrupt"]
    assert a.retrying(lines) == (4, 10) and a.retrying(["✻ Pondering… (5s · esc to interrupt)"]) is None
    assert a.retrying(["  ⎿ API Error (529) · Retrying in 12 seconds… (attempt 2/10)"]) == (2, 10)
    st = a.combine(a.parse([prompt("x")]), None, {"busy": True, "retry": (4, 10)}, T0 + 200)
    assert st["phase"] == "retrying" and st["text"] == "Модель временно недоступна. Повтор 4 из 10"
    assert st["action"] == "switch" and st["args"] == {"n": 4, "m": 10} and st["state"] == "RETRYING"


def test_endless_retry_is_called_a_failure():
    """Рецензия 17.12: «Повтор 9 из 10» мог висеть сколько угодно. Дольше 5 минут — отказ и «Сменить модель»."""
    scr = {"busy": True, "retry": (9, 10)}
    st = a.combine(a.parse([prompt("x")]), None, scr, T0 + 400)
    assert (st["phase"], st["error"], st["action"], st["state"]) == ("failed", "nostart", "switch", "TIMED_OUT")
    mid = a.parse([prompt("x"), use("Bash", {"command": "make"})])       # отказ посреди работы
    st = a.combine(mid, None, scr, T0 + 400)
    assert (st["phase"], st["error"], st["state"]) == ("failed", "overloaded", "FAILED")
    assert st["text"] == "Модель временно недоступна"


def test_ask_user_question_is_waiting():
    st = a.parse([prompt("x"), use("AskUserQuestion", {"questions": []})])
    assert st["phase"] == "waiting" and st["text"] == "Ждёт вашего ответа"


def test_sidechain_ignored_and_empty():
    assert a.parse([])["phase"] == "idle"
    st = a.parse([prompt("x"), {**use("Read", {"file_path": "/s.py"}), "isSidechain": True}])
    assert st["phase"] == "started"


def test_subagent_activity_added():
    st = a.parse([prompt("x"), use("Agent", {"description": "Проверка"})],
                 subagent={"phase": "working", "text": "Читает файл bot.py"})
    assert st["text"] == "Запустил помощника: Проверка · Читает файл bot.py"


def test_mask_secrets_in_commands():
    cmd = ('TOKEN=abc123 curl -H "Authorization: Bearer sk-ant-api03-aaaaaaaaaaaa" '
           "https://user:hunter2@example.com/?api_key=zzz --password hunter2 ghp_abcdefghijklmnop12345")
    out = a.mask(cmd)
    for secret in ("abc123", "sk-ant", "hunter2", "zzz", "ghp_abc"):
        assert secret not in out
    assert "curl" in out and "example.com" in out
    assert a.mask("ls -la src") == "ls -la src"
    st = a.parse([prompt("x"), use("Bash", {"command": "export OPENAI_API_KEY=sk-proj-0123456789abcdef && run"})])
    assert "sk-proj" not in st["text"] and "0123456789" not in st["text"]


def test_long_text_clipped():
    st = a.parse([prompt("x"), use("Bash", {"command": "echo " + "a b " * 100})])
    assert len(st["text"]) <= len("Выполняет команду: ") + 50 and st["text"].endswith("…")
    st = a.parse([prompt("x"), use("Read", {"file_path": "/x/" + "долгое-имя-" * 10 + ".py"})])
    assert len(st["text"]) <= len("Читает файл ") + 48


def test_spinner_from_screen():
    assert a.spinner(["", "✻ Pondering… (12s · ↓ 1.2k tokens · esc to interrupt)", "❯ "]) == "Pondering… · 12s"
    assert a.spinner(["· Thinking… (esc to interrupt)"]) == "Thinking…"
    assert a.spinner(["● Bash(npm test)", "  ⎿  24 passed", "❯ "]) == ""


def test_journal_reads_tail_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    d = transcripts.project_dir("/w/proj")
    d.mkdir(parents=True)
    f = d / "s1.jsonl"
    f.write_text("\n".join(json.dumps(x) for x in [prompt("x"), use("Read", {"file_path": "/w/a.py"})]) + "\n")
    j = a.Journal()
    calls = []
    real = a.parse
    monkeypatch.setattr(a, "parse", lambda *x, **k: calls.append(1) or real(*x, **k))
    assert j.status("/w/proj")["text"] == "Читает файл a.py"
    assert j.status("/w/proj")["text"] == "Читает файл a.py" and len(calls) == 1      # тот же размер — из кэша
    with open(f, "a") as fh:
        fh.write(json.dumps(result()) + "\n")
    assert j.status("/w/proj")["phase"] == "thinking" and len(calls) == 2
    # у участника — своя папка Claude Code (home): журналы владельца ему не видны
    home = tmp_path / "people" / "7" / "claude"
    assert j.status("/w/proj", home)["phase"] == "idle"


def blob(kb: int) -> dict:
    """Служебная запись Claude Code 2.1.350: описание запроса к модели, десятки и сотни КБ."""
    return {"type": "api-request-shape", "timestamp": ts(1), "tools": "я" * (kb * 512)}


def test_new_chat_with_heavy_service_records_is_not_stuck(tmp_path, monkeypatch):
    """16.12: вопрос человека — дальше 256 КБ от конца: у нового чата «Не видно реакции», хотя ответ уже пришёл."""
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    d = transcripts.project_dir("/w/new")
    d.mkdir(parents=True)
    f = d / "s1.jsonl"
    f.write_text(jsonl(prompt("Привет", 1), blob(200), blob(100), say("Здравствуйте", 3, "end_turn")), encoding="utf-8")
    assert f.stat().st_size > a.TAIL
    j, s = a.Journal(), a.Sends(clock=Clock())
    s.sent("@1", "Привет")
    s.delivered("@1")
    st = a.combine(j.status("/w/new"), s.get("@1"), {"busy": False}, T0 + 40, sends=s, wid="@1")
    assert st["phase"] == "done" and s.get("@1") is None
    assert transcripts.last_model("/w/new") == transcripts.last_model("/w/new", tail=4 << 20)


def test_long_turn_is_followed_without_rereading(tmp_path, monkeypatch):
    """Ход на мегабайты: начало находим один раз, дальше дочитываем только прирост."""
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    d = transcripts.project_dir("/w/long")
    d.mkdir(parents=True)
    f = d / "s1.jsonl"
    f.write_text(jsonl(prompt("старый", 0), say("ответ", 1, "end_turn"), prompt("собери всё", 5), blob(400),
                       use("Bash", {"command": "make"})), encoding="utf-8")
    seen, real = [], a.turn_start
    monkeypatch.setattr(a, "turn_start", lambda f, x, y, known: seen.append(y - x) or real(f, x, y, known))
    j = a.Journal()
    st = j.status("/w/long")
    assert st["turn"] == pytest.approx(T0 + 5, abs=0.01) and st["phase"] == "working"
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(jsonl(result(), blob(3)))
    assert j.status("/w/long")["turn"] == pytest.approx(T0 + 5, abs=0.01)
    assert len(seen) == 2 and seen[1] < 20_000                                  # второй раз — только прирост
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(jsonl(say("Готово", 8, "end_turn"), prompt("следующий вопрос", 20), blob(400)))
    st = j.status("/w/long")
    assert st["turn"] == pytest.approx(T0 + 20, abs=0.01) and st["phase"] == "started"


def test_unfinished_action_far_from_the_end_is_not_lost(tmp_path, monkeypatch):
    """Письмо отправляли, рядом другой инструмент вернул мегабайт, и процесс убили. Вызов письма — дальше хвоста
    журнала: пульт говорил «ответ прервался — продолжить», а надо «итог действия неизвестен — проверьте»."""
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    d = transcripts.project_dir("/w/far")
    d.mkdir(parents=True)
    f = d / "s1.jsonl"
    mail = use("mcp__mail__send", {"to": "a@example.com"}, "t-mail", 6)
    read = use("Read", {"file_path": "/w/скан.png"}, "t-read", 6)
    f.write_text(jsonl(prompt("старый", 0), use("Bash", {"command": "ls"}, "t-old", 1), say("ответ", 2, "end_turn"),
                       prompt("отправь письмо", 5), mail, read, blob(400), result("t-read", 7)), encoding="utf-8")
    j, dead = a.Journal(), {"busy": False}
    st = j.status("/w/far")
    assert (st["phase"], st["tool"]) == ("working", "mcp__mail__send")
    assert a.combine(st, None, dead, T0 + 3600)["state"] == "RECONCILIATION_REQUIRED"
    with open(f, "a", encoding="utf-8") as fh:                             # итог пришёл — действие закрыто
        fh.write(jsonl(result("t-mail", 8), blob(400)))
    assert j.status("/w/far")["phase"] == "thinking"


def test_second_message_is_not_taken_by_the_first(tmp_path):
    """Два сообщения подряд: первое начало ход, второе через секунду осталось в поле ввода. Раньше второе считалось
    принятым — «Не отправлено» исчезало, и поручение терялось."""
    clock = Clock()
    s = a.Sends(clock=clock)
    clock.t = T0 + 1.3
    s.sent("@1", "второе поручение")
    s.delivered("@1")
    s.unsent("@1")
    j = a.parse([prompt("первое", 0.6), say("делаю", 2)])
    assert a.combine(j, s.get("@1"), {"busy": True}, T0 + 12, sends=s, wid="@1")["phase"] == "unsent"
    assert s.get("@1")
    coarse = {**j, "turn": T0 + 1.0}                                        # у части агентов время — до секунды
    a.combine(coarse, s.get("@1"), {"busy": True}, T0 + 12, sends=s, wid="@1")
    assert s.get("@1") is None


def test_old_poll_does_not_drop_the_next_message():
    """Пока опрос читал журнал по первому сообщению, человек отправил второе: снимаем только первое."""
    clock = Clock()
    s = a.Sends(clock=clock)
    clock.t = T0 + 1
    s.sent("@1", "первое")
    seen = s.get("@1")
    clock.t = T0 + 3
    s.sent("@1", "второе")
    a.combine(a.parse([prompt("первое", 2)]), seen, {"busy": True}, T0 + 3, sends=s, wid="@1")
    assert s.get("@1")["hash"] == a.fingerprint("второе")


def test_journal_subagent(tmp_path, monkeypatch):
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    d = transcripts.project_dir("/w/p")
    (d / "s1" / "subagents").mkdir(parents=True)
    (d / "s1.jsonl").write_text(jsonl(prompt("x"), use("Agent", {"description": "Ревью"})))
    (d / "s1" / "subagents" / "agent-1.jsonl").write_text(jsonl(prompt("задание"), use("Grep", {"pattern": "TODO"})))
    assert a.Journal().status("/w/p")["text"] == "Запустил помощника: Ревью · Ищет в коде: TODO"


# ---------- фазы до хода ----------
class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


def test_phases_sent_delivered_taken():
    clock = Clock(T0 + 100)
    s = a.Sends(clock)
    journal = a.parse([prompt("старое", 0), say("ответ", 3)])          # прошлый ход закончен
    s.sent("@1", "новое")
    assert a.combine(journal, s.get("@1"), {}, clock.t)["phase"] == "sent"
    clock.t += 1
    s.delivered("@1")
    st = a.combine(journal, s.get("@1"), {}, clock.t)
    assert st["phase"] == "delivered" and st["text"] == "Доставлено в чат" and st["since"] == clock.t
    clock.t += 2                                                       # в журнале появился наш запрос
    journal = a.parse([prompt("старое", 0), say("ответ", 3), prompt("новое", 102)])
    st = a.combine(journal, s.get("@1"), {}, clock.t, sends=s, wid="@1")
    assert st["phase"] == "started" and st["text"] == "Взял в работу"
    assert s.get("@1") is None                                         # дальше — только журнал


def test_no_reaction_busy_vs_stuck():
    clock = Clock(T0 + 100)
    s = a.Sends(clock)
    s.sent("@1", "x")
    s.delivered("@1")
    idle = a.parse([prompt("старое", 0), say("ответ", 3)])
    clock.t += 19
    assert a.combine(idle, s.get("@1"), {"busy": False}, clock.t)["phase"] == "delivered"
    clock.t += 2                                                       # 21 с без нового хода
    st = a.combine(idle, s.get("@1"), {"busy": False}, clock.t)
    assert st["phase"] == "stuck" and st["action"] == "screen" and "показать экран" in st["text"]
    st = a.combine(idle, s.get("@1"), {"busy": True}, clock.t)          # окно занято прошлой задачей
    assert st["phase"] == "queued" and "в очереди" in st["text"]
    working = a.parse([prompt("старое", 0), use("Bash", {"command": "make"}, t=90)])
    assert a.combine(working, s.get("@1"), None, clock.t)["phase"] == "queued"


def test_queue_in_claude_code_then_picked():
    clock = Clock(T0 + 100)
    s = a.Sends(clock)
    s.sent("@1", "ещё")
    s.delivered("@1")
    busy = [prompt("старое", 0), use("Bash", {"command": "make"}, t=90)]
    enq = {"type": "queue-operation", "operation": "enqueue", "timestamp": ts(101), "content": "ещё"}
    st = a.combine(a.parse([*busy, enq]), s.get("@1"), {"busy": True}, clock.t + 2)
    assert st["phase"] == "queued" and "в очереди" in st["text"]              # честно сразу, не ждём 20 с
    picked = {"type": "attachment", "timestamp": ts(110), "attachment": {"type": "queued_command", "prompt": "ещё"}}
    rm = {"type": "queue-operation", "operation": "remove", "timestamp": ts(110)}
    st = a.combine(a.parse([*busy, enq, rm, picked]), s.get("@1"), {"busy": True}, clock.t + 12, sends=s, wid="@1")
    assert st["phase"] == "working" and s.get("@1") is None                  # прочитал по ходу работы — взял


def test_send_failed_forgets():
    s = a.Sends()
    s.sent("@1", "x")
    s.failed("@1")
    assert s.get("@1") is None


def test_dialog_on_screen_is_waiting_and_spinner():
    j = a.parse([prompt("x"), use("Bash", {"command": "rm -rf dist"})])
    st = a.combine(j, None, {"busy": False, "dialog": True}, T0 + 2)
    assert st["phase"] == "waiting" and st["action"] == "answer"
    st = a.combine(j, None, {"busy": True, "dialog": False, "spinner": "Pondering… · 3s"}, T0 + 2)
    assert st["phase"] == "working" and st["spinner"] == "Pondering… · 3s"


def test_stale_journal_with_idle_screen_is_interrupted():
    j = a.parse([prompt("x"), use("Bash", {"command": "make"})])
    assert a.combine(j, None, {"busy": False}, T0 + 5)["phase"] == "working"     # только что — верим журналу
    st = a.combine(j, None, {"busy": False}, T0 + 60)                            # экран давно свободен — прерван
    assert st["phase"] == "interrupted" and st["action"] == "continue" and "посреди действия" in st["text"]
    assert st["state"] == "RECONCILIATION_REQUIRED"                              # чем кончилось действие — неизвестно
    st = a.combine(a.parse([prompt("x"), say("Сейчас", 1, "tool_use")]), None, {"busy": False}, T0 + 60)
    assert st["phase"] == "interrupted" and st["state"] == "INTERRUPTED" and "История сохранена" in st["text"]
    assert a.combine(j, None, {"busy": False}, T0 + 60, sure=False)["phase"] == "done"   # агент без признака «занят»


def test_turn_that_never_starts_is_a_failure():
    st = a.combine(a.parse([prompt("x")]), None, {"busy": True}, T0 + a.NO_START + 1)
    assert st["phase"] == "failed" and st["state"] == "TIMED_OUT" and st["action"] == "switch"


def test_bot_line():
    st = {"phase": "working", "text": "Читает файл X", "since": T0, "spinner": ""}
    assert a.line(st, T0 + 12, started=True) == "✅ Взял в работу · Читает файл X · 12 с"
    assert a.line({"phase": "sent"}) == "⏳ Отправлено"
    assert a.elapsed(75) == "1 мин 15 с" and a.elapsed(3700) == "1 ч 1 мин"


def test_to_claude_records_delivery(monkeypatch, tmp_path):
    p = bot.Pult.__new__(bot.Pult)
    p.sends, p.locks = a.Sends(), tmp_path / "locks"
    p.tmux = type("T", (), {"paste": lambda self, wid, text: None})()
    monkeypatch.setattr(p, "ready_for_text", lambda wid: None)
    assert p.to_claude({"id": "@1"}, "привет") is True
    assert p.sends.get("@1")["delivered_at"]
    p.tmux = type("T", (), {"paste": lambda self, wid, text: (_ for _ in ()).throw(RuntimeError("нет"))})()
    with pytest.raises(RuntimeError):
        p.to_claude({"id": "@1"}, "ещё")
    assert p.sends.get("@1") is None                          # не дошло — «Доставлено» не покажем


# ---------- бот: одно сообщение, правки по фазам ----------
def follower(phases, clock):
    p = bot.Pult.__new__(bot.Pult)
    p.lock, p.following, p.pause_until, p.calls = threading.Lock(), {}, 0.0, []
    seq = iter(phases)

    def api(method, **kw):
        p.calls.append((method, kw.get("text", "")))
        return {"message_id": 5}

    def step():
        ph = next(seq)
        if isinstance(ph, dict):
            return {"since": clock.t - 4, "spinner": "", **ph}
        return {"phase": ph, "text": a.TEXTS.get(ph) or "Читает файл x.py", "since": clock.t - 4, "spinner": "",
                "action": ""}

    p.api, p.activity = api, lambda w: step()
    return p


def test_bot_edits_one_message_and_throttles():
    clock = Clock()
    p = follower(["delivered", "delivered", "started", "working", "working", "done"], clock)
    sleeps = []

    def sleep(sec):
        sleeps.append(sec)
        clock.t += sec

    p.follow(1, 5, {"id": "@1"}, clock=clock, sleep=sleep)
    methods = {m for m, _ in p.calls}
    assert methods == {"editMessageText"}                     # ни одного нового сообщения
    texts = [t for _, t in p.calls]
    assert texts[0].startswith("📨 Доставлено в чат")
    assert any(t.startswith("✅ Взял в работу") for t in texts)
    assert texts[-1].startswith("✅ Готово")
    assert len(texts) == len(set(texts))                      # одинаковый текст второй раз не правим
    assert all(s >= bot.Pult.FOLLOW_EVERY for s in sleeps)    # не чаще раза в 3 с
    assert p.following == {}


def test_bot_stops_quietly_when_message_deleted():
    clock = Clock()
    p = follower(["delivered", "started", "working"], clock)

    def api(method, **kw):
        p.calls.append(method)
        raise TelegramError(method, "Bad Request: message to edit not found")

    p.api = api
    p.follow(1, 5, {"id": "@1"}, clock=clock, sleep=lambda s: setattr(clock, "t", clock.t + s))
    assert p.calls == ["editMessageText"]


def test_bot_stuck_has_screen_button():
    clock = Clock()
    p = follower(["stuck", "done"], clock)
    kws = []
    p.api = lambda method, **kw: kws.append(kw) or {}
    p.FOLLOW_MAX = 7
    p.follow(1, 5, {"id": "@1"}, clock=clock, sleep=lambda s: setattr(clock, "t", clock.t + s))
    assert "scr:@1" in json.dumps(kws[0]["reply_markup"])


@pytest.mark.parametrize("last,words,button", [
    (a.phrase("failed", "fail.auth", "switch", error="auth"), "⚠️ Требуется повторный вход. История", "mx:open:@1"),
    (a.phrase("stopped", "status.stopped"), "⏹ Выполнение остановлено", ""),
    (a.phrase("interrupted", "status.interrupted", "continue"), "⚠️ Ответ прервался", ""),
])
def test_bot_says_why_there_is_no_answer(last, words, button):
    """Раньше после отказа поставщика бот писал «✅ Готово», а ответа не было."""
    clock = Clock()
    p = follower(["started", last, "done"], clock)
    kws = []
    p.api = lambda method, **kw: kws.append(kw) or {}
    p.follow(1, 5, {"id": "@1"}, clock=clock, sleep=lambda s: setattr(clock, "t", clock.t + s))
    assert kws[-1]["text"].startswith(words) and not any("Готово" in k["text"] for k in kws)
    assert (button in json.dumps(kws[-1].get("reply_markup") or {})) if button else "reply_markup" not in kws[-1]


def test_bot_live_send_sends_status_once(monkeypatch):
    p = bot.Pult.__new__(bot.Pult)
    p.pause_until, sent, started = 0.0, [], []
    p.api = lambda method, **kw: sent.append((method, kw.get("text"))) or {"message_id": 9}
    monkeypatch.setattr(p, "to_claude", lambda w, text: True)
    monkeypatch.setattr(bot.threading, "Thread", lambda target, args, daemon: type(
        "Th", (), {"start": lambda self: started.append(args)})())
    p.to_claude_live(1, {"id": "@1"}, "привет")
    assert sent == [("sendMessage", "⏳ Отправлено")] and started == [(1, 9, {"id": "@1"})]
    monkeypatch.setattr(p, "to_claude", lambda w, text: (_ for _ in ()).throw(bot.NotReady("занято")))
    sent.clear()
    with pytest.raises(bot.NotReady):
        p.to_claude_live(1, {"id": "@1"}, "привет")
    assert [m for m, _ in sent] == ["sendMessage", "deleteMessage"]   # не дошло — служебное убрали


# ---------- API панели ----------
@pytest.fixture
def server(monkeypatch, tmp_path):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    p.people.add(3, "viewer")
    for uid in (1, 3):
        p.people.accept(uid)
        p.people.set_country(uid, chosen="NL")
    d = transcripts.project_dir("/w/proj")
    d.mkdir(parents=True)
    (d / "s.jsonl").write_text(jsonl(prompt("x"), use("Read", {"file_path": "/w/a.py"})))
    wins, screens = [], []
    monkeypatch.setattr(p.tmux, "windows", lambda: wins.append(1) or [
        {"id": "@1", "path": "/w/proj", "cmd": "claude", "by": "", "name": "proj"}])
    monkeypatch.setattr(p.tmux, "screen", lambda wid, n=25: screens.append(1) or [
        "✻ Pondering… (3s · esc to interrupt)", "❯ "])
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.handler(p))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    p.wins_calls, p.screen_calls = wins, screens
    yield p, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def get(base, path, token=""):
    req = urllib.request.Request(base + path, headers={"Cookie": f"{webauth.COOKIE}={token}"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_api_activity_rights_and_format(server):
    panel, base = server
    assert get(base, "/api/activity?w=@1")[0] == 401                    # без входа — нет
    code, d = get(base, "/api/activity?w=@1", panel.auth.issue(3))        # наблюдатель видит
    assert code == 200
    assert d["phase"] == "working" and d["text"] == "Читает файл a.py" and d["tool"] == "Read"
    assert d["spinner"] == "Pondering… · 3s" and d["since"] and d["now"] and d["rev"]
    assert get(base, "/api/activity?w=@9", panel.auth.issue(1))[0] == 404
    # опрос раз в 1,5 с: окна и экран не перечитываются на каждый запрос
    n_win, n_scr = len(panel.wins_calls), len(panel.screen_calls)
    for _ in range(3):
        get(base, "/api/activity?w=@1", panel.auth.issue(1))
    assert len(panel.wins_calls) == n_win and len(panel.screen_calls) == n_scr


def test_api_send_marks_delivered(server, monkeypatch):
    panel, base = server
    monkeypatch.setattr(panel.pult, "ready_for_text", lambda wid: None)
    monkeypatch.setattr(panel.tmux, "paste", lambda wid, text: None)
    panel.send({"id": "@1", "path": "/w/proj"}, "новое")
    panel.screens.clear()
    code, d = get(base, "/api/activity?w=@1", panel.auth.issue(1))
    assert code == 200 and d["phase"] == "delivered" and d["text"] == "Доставлено в чат"
