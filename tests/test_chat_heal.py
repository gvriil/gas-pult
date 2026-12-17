"""Чат сам восстанавливается, если поставщик не принял переписку (владелец 17.12, GemoGuide: «API Error: 400
messages.87.content.2.tool_use.id: String should match pattern» на каждое сообщение гостя).

Пульт начинает новую сессию того же поставщика с той же моделью и историей чата, модель сразу отвечает на то, что
осталось без ответа, а человек видит только ответ: записка пульта в ленте не видна, ошибка — простыми словами.
Журналы синтетические, ни сети, ни tmux, ни настоящего claude."""

import shlex
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_continuation import KIMI, OLD, decide, home, owned, state_ok  # noqa: F401 — фикстура home
from test_conversation import PATH, bot, journal, u, user, win

from gas_pult import continuation, conversation, fallback, humanize, transcripts
from gas_pult.conversation import Row

TOOL_ID = "API Error: 400 messages.87.content.2.tool_use.id: String should match pattern '^[a-zA-Z0-9_-]+$'"
W = {"id": "@7", "name": "Мелкие задачи", "path": "/p/gemo", "profile": "claude", "sid": "s-old", "asked": "sonnet"}


def err(text, status=400, error="unknown", at=None):
    """Запись-ошибка, как её пишет Claude Code (поля — как в журнале GemoGuide 17.12)."""
    when = datetime.fromtimestamp(at, UTC) if at else datetime.now(UTC)
    return {"type": "assistant", "isApiErrorMessage": True, "apiErrorStatus": status, "error": error,
            "timestamp": when.isoformat().replace("+00:00", "Z"),
            "message": {"model": "<synthetic>", "role": "assistant", "stop_reason": "stop_sequence",
                        "content": [{"type": "text", "text": text}]}}


@pytest.mark.parametrize("text,status,want", [
    (TOOL_ID, 400, ("journal", 400)),
    ("API Error: 400 messages.3: `tool_use` ids were found without `tool_result` blocks immediately after", 400,
     ("journal", 400)),
    ("API Error: 400 messages.5.content.0: Invalid `signature` in `thinking` block", 400, ("journal", 400)),
    ("API Error: 400 messages.2.content.0: unexpected `tool_use_id` found in `tool_result` blocks: toolu_01", 400,
     ("journal", 400)),
    ("API Error: 400 messages.3.content.1: `thinking` or `redacted_thinking` blocks in the latest assistant message "
     "cannot be modified", 400, ("journal", 400)),
    # новая сессия не лечит — не трогаем (рецензия 17.12)
    ("API Error: 400 messages.3.content.1.image.source.base64: image exceeds 5 MB maximum", 400, None),
    ("API Error: 400 messages.0.content.0: unsupported image format", 400, None),
    ("API Error: 400 thinking block is not supported by this model", 400, None),
    ("API Error: 400 tool_result exceeds maximum allowed size", 400, None),
    ("API Error: 422 tool_use_id is not allowed for this endpoint", 422, None),
    ("API Error: 400 prompt is too long: 212000 tokens > 200000 maximum", 400, None),    # сокращает сам Claude Code
    ("API Error: 413 request_too_large", 413, None),
    ("There's an issue with the selected model (claude-x). It may not exist", 404, None),   # настройка — как было
    ("API Error: 400 max_tokens: 64000 > 32000, which is the maximum allowed", 400, None),
])
def test_journal_errors_are_recognised(text, status, want):
    assert fallback.classify_entry(err(text, status)) == want


class Tmux:
    def __init__(self):
        self.calls = []

    def respawn(self, wid, path, cmd, mark="claude", sid=None):
        self.calls.append({"wid": wid, "path": path, "cmd": cmd, "mark": mark, "sid": sid})


@pytest.fixture
def sw(monkeypatch, tmp_path):
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path))
    state = {"window_models": {"@7": "sonnet"}, "window_efforts": {"@7": "high"}}
    said, logged, now, made = [], [], [datetime.now(UTC).timestamp()], []

    def go_on(w, where, profile, model="", fresh=False):
        step = SimpleNamespace(plan=SimpleNamespace(fresh=fresh and not state.get("refuse")), sid="s-new",
                               tail=" --session-id s-new --append-system-prompt-file /ctx/s-new.md", carried=[],
                               joined=[])
        step.carry = lambda uid=None, interrupted=False: step.carried.append(interrupted) or dict(state.get("carried", {
            "messages": 5, "of": 5}))
        step.join = lambda effort=None, own=None: step.joined.append(effort)
        made.append((w["id"], profile, model, fresh, step))
        return step

    s = fallback.Switcher(Tmux(), lambda: state, "claude", "NL", say=said.append, log=logged.append,
                          clock=lambda: now[0], go_on=go_on)
    s.st, s.said, s.logged, s.now, s.made = state, said, logged, now, made
    return s


def test_rejected_journal_restarts_same_model_in_new_session_and_answers(sw):
    sw.seen("@7", err(TOOL_ID))
    assert sw.step(W, idle=False) is None and sw.tmux.calls == []        # пока человек набирает — ждём
    line = sw.step(W, idle=True)
    assert line == ("Claude не принял переписку чата «Мелкие задачи» (400) — начата новая сессия с историей чата, "
                    "модель отвечает на оставшееся без ответа")
    (wid, profile, model, fresh, step), = sw.made
    assert (wid, profile, model, fresh) == ("@7", "claude", "sonnet", True)    # тот же поставщик и та же модель
    call, = sw.tmux.calls
    assert (call["wid"], call["mark"], call["sid"]) == ("@7", "claude", "s-new")
    assert " --model sonnet --effort high --session-id s-new --append-system-prompt-file /ctx/s-new.md " in call["cmd"]
    assert "--resume" not in call["cmd"]                                   # прежний журнал не открываем
    assert call["cmd"].endswith(" " + shlex.quote(transcripts.note(fallback.HEAL)))
    assert step.carried == [True] and step.joined == ["high"]              # «ответ прерван» — в контексте
    assert sw.logged[0]["kind"] == "journal" and sw.said == [line]


def test_heal_only_once_then_ordinary_fallback(sw):
    sw.seen("@7", err(TOOL_ID))
    sw.step(W, idle=True)
    sw.now[0] += fallback.Switcher.COOLDOWN + 1
    sw.seen("@7", err(TOOL_ID, at=sw.now[0]))
    line = sw.step({**W, "sid": "s-new"}, idle=True)
    assert len(sw.tmux.calls) == 1 and "запасных нет" in line              # не по кругу: второй раз — как отказ
    sw.now[0] += fallback.Switcher.FORGET + 1
    sw.seen("@7", err(TOOL_ID, at=sw.now[0]))
    assert "начата новая сессия" in sw.step({**W, "sid": "s-new"}, idle=True)   # через час — снова можно


def test_heal_waits_for_owner_when_history_is_from_other_login(sw):
    """Рецензия 17.12: отказ не тратит попытку и не уводит чат к запасному поставщику; владельцу — одна строка в час."""
    sw.st["refuse"] = True
    sw.st["fallback_chain"] = ["deepseek", "claude"]
    sw.seen("@7", err(TOOL_ID))
    line = sw.step(W, idle=True)
    assert sw.tmux.calls == [] and "откроет ваше одобрение входа Claude" in line
    for _ in range(2):
        sw.now[0] += fallback.Switcher.COOLDOWN + 1
        sw.seen("@7", err(TOOL_ID, at=sw.now[0]))
        assert sw.step(W, idle=True) is None and sw.tmux.calls == []         # тихо и без запасного
    sw.st["refuse"] = False                                                 # владелец одобрил вход
    sw.now[0] += fallback.Switcher.COOLDOWN + 1
    sw.seen("@7", err(TOOL_ID, at=sw.now[0]))
    assert "начата новая сессия" in sw.step(W, idle=True) and len(sw.tmux.calls) == 1


def test_heal_needs_history(sw):
    """Рецензия 17.12: контекст не собрался — без истории модель не знает, на что отвечать: окно не трогаем."""
    sw.st["carried"] = {"error": "база недоступна", "messages": 0}
    sw.seen("@7", err(TOOL_ID))
    assert "историю чата собрать не вышло" in sw.step(W, idle=True) and sw.tmux.calls == []


def test_heal_without_session_says_so(sw):
    sw.seen("@7", err(TOOL_ID))
    assert "начать нечем" in sw.step({**W, "sid": ""}, idle=True) and sw.tmux.calls == []


def test_pult_note_is_hidden_and_starts_a_new_turn():
    n = transcripts.note(fallback.HEAL)
    assert transcripts.is_service(n) and transcripts.is_note(n) and not transcripts.is_note("привет <pult-note>")
    assert transcripts.is_service(fallback.go_note("DeepSeek"))          # «продолжай» после смены — тоже не в ленте
    turns = transcripts.Turns()
    assert turns.feed(err(TOOL_ID)) is None
    assert turns.feed({"type": "user", "message": {"role": "user", "content": n}}) is None
    done = {"type": "assistant", "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Да."}]}}
    assert turns.feed(done) == "Да."                                     # ошибку в Telegram с ответом не шлём


def rows(*items):
    return [Row(f"k{n}", role, text, f"2026-12-17T07:0{n}:00", meta=meta) for n, (role, text, meta) in
            enumerate(items)]


def test_feed_keeps_error_apart_and_says_it_plainly():
    feed = conversation.fold(rows(("user", "Ты документы получил?", {}), ("assistant", TOOL_ID, {"error": 1}),
                                  ("assistant", "Да, все три файла.", {})))
    assert [x["text"] for x in feed] == ["Ты документы получил?", TOOL_ID, "Да, все три файла."]   # не склеены
    last = humanize.mark_errors(conversation.fold(rows(("user", "Ты готов?", {}),
                                                       ("assistant", TOOL_ID, {"error": 1}))))
    assert last[-1]["human"]["key"] == "request"                          # ещё не ответили — как было
    healed = humanize.mark_errors(feed)
    assert healed[1]["human"] == {"key": "healed", "ru": "Ответ задержался — чат продолжен.",
                                  "en": "The reply was delayed — the chat went on."}
    assert "human" not in healed[2] and healed[1]["text"] == TOOL_ID     # владельцу исходный текст остаётся
    guest = humanize.mark_errors(conversation.fold(rows(("assistant", TOOL_ID, {"error": 1}))), raw=False)
    assert guest[0]["text"] == "" and guest[0]["human"]["key"] == "request"   # гостю — только простые слова
    quote = humanize.mark_errors(conversation.fold(rows(("user", "Покажи пример ошибки", {}),
                                                        ("assistant", TOOL_ID, {}))))
    assert "human" not in quote[1]                                        # ответ модели с примером — это ответ
    switch = humanize.mark_errors([{"role": "assistant", "text": TOOL_ID, "error": 1},
                                   {"role": "note", "text": "Чат продолжен.", "note": "switch"},
                                   {"role": "assistant", "text": TOOL_ID, "error": 1}])
    assert [x["human"]["key"] for x in switch if x.get("human")] == ["request", "request"]   # ответа не было
    long = "API Error: 400 " + "x" * 600
    assert humanize.mark_errors([{"role": "assistant", "text": long, "error": 1}], raw=False)[0]["text"] == ""


def test_decide_broken_journal_gives_new_session(home):  # noqa: F811
    plan, sid = decide(home, [bot("а", KIMI)], "claude")
    assert plan.why == "provider"
    plan = continuation.Continuation(home / "data").decide(PATH, sid, None, "claude", {}, broken=True)
    assert plan.fresh and plan.why == "broken" and plan.old == sid
    same, sid2 = decide(home, [bot("а")], "claude")
    assert not same.fresh                                                 # без ошибки — та же сессия, как было
    assert continuation.Continuation(home / "data").decide(PATH, sid2, None, "claude", {}, broken=True).why == "broken"


def test_decide_broken_never_hands_other_login_history_silently(home):  # noqa: F811
    sid = u()
    journal(sid, owned(OLD), user("тайна"), bot("понял"))
    c = continuation.Continuation(home / "data")
    c.talks.history({}, win(sid))                                         # история чата — в базе пульта
    assert not c.decide(PATH, sid, None, "claude", {}, broken=True).fresh   # вход не одобрен — решает владелец
    assert c.decide(PATH, sid, None, "claude", state_ok(), broken=True).why == "broken"


def test_switch_line_is_plain_for_people():
    assert continuation.told("broken", "claude", "sonnet", {"messages": 3, "of": 100, "short": True}) == \
        "Чат продолжен."


def test_page_shows_plain_error_in_normal_view():
    html = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/index.html").read_text(encoding="utf-8")
    assert 'const aiMsg = (m) => m.human ? `<div class="msg ai" data-i="${m.i}"><div class="s-err"' in html


def test_journal_feed_marks_error_apart(tmp_path):
    """Лента прямо из журнала (завершённые чаты, пространства): ошибка — отдельной репликой с пометкой."""
    import json
    f = tmp_path / "s.jsonl"
    rows = [{"type": "user", "message": {"role": "user", "content": "Ты готов?"}, "timestamp": "2026-12-17T06:57:20Z"},
            {**err(TOOL_ID), "timestamp": "2026-12-17T06:57:21Z"},
            {"type": "assistant", "timestamp": "2026-12-17T07:20:00Z",
             "message": {"model": "claude-sonnet-5-5", "stop_reason": "end_turn",
                         "content": [{"type": "text", "text": "Да."}]}}]
    f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    items, _ = transcripts.history("", file=f)
    assert [(x["role"], x["text"], x.get("error")) for x in items] == [
        ("user", "Ты готов?", None), ("assistant", TOOL_ID, 1), ("assistant", "Да.", None)]
    healed = {"key": "healed", **humanize.text("err.healed")}
    assert humanize.mark_errors(items, raw=False)[1] == {**items[1], "text": "", "human": healed}
