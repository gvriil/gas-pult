"""Человек по ссылке видит простые слова, владелец — подробности (17.12): отказы сервера и сообщения сторожа агентов."""

import json

import pytest
from test_gate import ask, guest
from test_gate import house as _house  # noqa: F401 — фикстура
from test_project_chats import call, server  # noqa: F401 — фикстура

from gas_pult import agent_watch, continuation, gate, humanize

PLAIN = humanize.text("err.plain")["ru"]


@pytest.mark.parametrize("said", [
    continuation.FOREIGN, "tmux new-window не сработал", "can't find window: @12", "[Errno 2] No such file",
    "bwrap: setting up uid map: Permission denied", "нет файла /home/user/x/CLAUDE.md", "ошибка в config.toml",
    "Command '['git', 'pull']' returned non-zero exit status 1.", "разговор 019b2d1c-0000-7000 не найден", "",
    "Claude Code не отвечает: откройте терминал сервера"])
def test_technical_refusals_become_plain(said):
    assert humanize.public(said) == PLAIN


@pytest.mark.parametrize("said", [
    gate.CLOSED, gate.NOTHING, gate.OWNER, "Чат завершён.", "окна уже нет", "файл больше 50 МБ",
    "Этот сервис недоступен в вашей стране по условиям поставщика", "файл report.json не открылся — пришлите ещё раз",
    "Codex ждёт вашего решения — ответьте на вопрос в чате", "дайте чату название"])
def test_clear_refusals_stay(said):
    assert humanize.public(said) == said


def test_refusal_by_link_is_plain_and_the_owner_sees_the_reason(_house, monkeypatch, capsys):     # noqa: F811
    p, base, _, pid, shop, _ = _house
    ck = guest(p, pid, shop)

    def broken(*a, **k):
        raise ValueError(continuation.FOREIGN)
    monkeypatch.setattr(p, "restart", broken)
    code, d = ask(base, ck, "/api/restart", {"w": "@1", "profile": "openrouter"})
    assert (code, d["error"]) == (400, PLAIN)
    assert "gas-pult chats account approve" in capsys.readouterr().err                # причина — в журнале службы
    log = [json.loads(x) for x in (p.cfg.data / "chat-events.jsonl").read_text().splitlines()]
    assert [x["path"] for x in log if x["ev"] == "plain_error"] == ["/api/restart"]
    code, d = call(base, "/api/restart", {"w": "@1", "profile": "openrouter"}, p.auth.issue(1))
    assert code == 400 and "gas-pult chats account approve" in d["error"]             # владельцу — как есть


class Bot:
    def __init__(self, tmp_path):
        self.cfg, self.told = type("C", (), {"data": tmp_path})(), []

    def broadcast(self, text, kind=""):
        self.told.append(text)


@pytest.mark.parametrize(("line", "chat"), [
    ("⚠️ процесс Codex завершился аварийно. Перезапускаю тот же разговор через 15 с (попытка 1 из 3).", "late"),
    ("⛔ Codex вышел, чтобы обновиться — 3 перезапуска не помогли. Что сделать: npm install -g @openai/codex", "off"),
    ("🔑 нужен повторный вход в ChatGPT. Что сделать: в терминале сервера — codex login", "off"),
    ("⏳ лимит подписки ChatGPT исчерпан до 14:00.", "limit"), ("📡 нет связи с OpenAI 1 мин", "net"),
    ("📡 связь вернулась — Codex продолжает.", "back")])
def test_watchdog_speaks_plainly_in_a_chat_by_link(tmp_path, line, chat):
    from gas_pult import teammsg
    p, e = Bot(tmp_path), {"sid": "", "label": "Чат"}
    agent_watch.run(p, {"id": "@5", "focus": "abc", "harness": "codex"}, e, None, ("tell", line))
    said = [x["text"] for x in teammsg.TeamMsgs(tmp_path / teammsg.FILE).for_window({"id": "@5"}, "", sids=[])]
    assert said == [humanize.text(f"err.agent.{chat}")["ru"]] and humanize.public(said[0]) == said[0]
    assert line in p.told[0]                                                            # владельцу — подробности
    agent_watch.run(p, {"id": "@6"}, e, None, ("tell", line))                           # чат владельца — как раньше
    said = [x["text"] for x in teammsg.TeamMsgs(tmp_path / teammsg.FILE).for_window({"id": "@6"}, "", sids=[])]
    assert said == [line.lstrip("⚠️⛔📡🔑⏳ ").strip()]
    agent_watch.run(p, {"id": "@7", "focus": "abc"}, e, None, ("note", "Codex снова работает: разговор тот же."))
    assert not teammsg.TeamMsgs(tmp_path / teammsg.FILE).for_window({"id": "@7"}, "", sids=[])     # молчим
