"""Программа агента упала посреди ответа — чат поднимается и заканчивает его сам (panel/crash.py). Экраны и журналы —
как на стенде 17.12 (``kill -9`` между командами агента)."""

import json
import time

import pytest
from test_project_chats import OPEN, call, server, user  # noqa: F401 — фикстура

from gas_pult import activity, agent_watch, codex_journal, conversation, harness, humanize, session_ops, transcripts
from gas_pult.panel import crash

DEAD = ["──────────────", "❯ bash: line 1: 774342 Killed                     claude --model haiku", "u@host:~/shop$"]
CALL = {"type": "assistant", "timestamp": "", "message": {"role": "assistant", "stop_reason": "tool_use", "content": [
    {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "echo ШАГ-1 >> журнал.txt"}}]}}
DONE = {"type": "assistant", "timestamp": "", "message": {"role": "assistant", "stop_reason": "end_turn", "content": [
    {"type": "text", "text": "Готово."}]}}


def stamp(ago: float = 0) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - ago))


@pytest.fixture
def chat(server, monkeypatch):                                                    # noqa: F811
    """Окно владельца @1 с чатом ``OPEN``: ``.turn(запись)`` — чем кончился журнал, ``.die()`` — программа упала."""
    p, _, wins, _, shop = server
    w, said, told, up = wins.wins[0], [], [], []
    w.update(harness="claude", sid=OPEN, live=True)
    monkeypatch.setattr(p, "_deliver_handoff", lambda wid, text, src="": said.append((wid, text, src)))
    monkeypatch.setattr(p.pult, "broadcast", lambda text, **kw: told.append(text))
    monkeypatch.setattr(p.pult, "label", lambda w: "Склад" if harness.is_agent(w) else "Терминал")

    def revive(wid, uid=None):
        up.append(wid)
        w.update(stopped=False, harness=w["mark"] if w["mark"] in harness.JOURNAL_ONLY else "claude")
        return {"id": wid}
    monkeypatch.setattr(p, "revive", revive)

    class Chat:
        panel, window, nudged, owner, revived = p, w, said, told, up
        screen = DEAD

        def turn(self, last, ago=0):
            rows = [{**user("Собери отчёт"), "timestamp": stamp(ago + 5)}, {**last, "timestamp": stamp(ago)}]
            f = transcripts.project_dir(str(shop)) / f"{OPEN}.jsonl"
            f.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows), encoding="utf-8")

        def die(self, screen=None):
            self.screen = screen or DEAD
            w.update(stopped=True, harness="")
    me = Chat()
    monkeypatch.setattr(wins, "screen", lambda wid, n=25: me.screen[-n:], raising=False)
    return me


def test_cut_off_answer_goes_on_by_itself(chat):
    """Упал между командами: через паузу — тот же разговор и одна скрытая записка; владельцу — одна строка."""
    chat.turn(CALL)
    now = time.time()
    assert chat.panel.crash_tick(now) == []                                  # программа жива
    chat.die()
    assert chat.panel.crash_tick(now + 5) == [("@1", "wait")] and not chat.revived
    assert chat.panel.crash_tick(now + 7) == []                              # пауза: система убирает за процессом
    assert chat.panel.crash_tick(now + 11) == [("@1", "revived")] and chat.revived == ["@1"]
    assert chat.nudged == [("@1", crash.NUDGE, "watch")] and len(chat.owner) == 1
    assert "Claude Code упал посреди ответа" in chat.owner[0] and chat.owner[0].startswith("[Склад]")
    assert [chat.panel.crash_tick(now + t) for t in (15, 20, 60)] == [[], [], []]


@pytest.mark.parametrize(("last", "screen", "why"), [
    (DONE, DEAD, "ответ был — чат спит и проснётся от сообщения"),
    (CALL, ["Resume this session with:", f"claude --resume {OPEN}", "u@host:~/shop$"], "вышли сами"),
    (CALL, ["bash: line 1: 774342 Terminated      claude", "u@host:~/shop$"], "попросили выйти"),
])
def test_not_a_crash(chat, last, screen, why):
    chat.turn(last)
    now = time.time()
    chat.panel.crash_tick(now)
    chat.die(screen)
    assert [chat.panel.crash_tick(now + t) for t in (5, 20, 60)] == [[], [], []], why
    assert not chat.revived and not chat.owner


def test_three_times_and_no_more(chat):
    """Падает по кругу (не хватает памяти): три запуска с растущими паузами, дальше — одна просьба к владельцу."""
    chat.turn(CALL)
    now, gaps = time.time(), []
    for pause in (5, 15, 45):
        chat.panel.crash_tick(now)
        chat.die()
        assert chat.panel.crash_tick(now + 1) == [("@1", "wait")]
        assert chat.panel.crash_tick(now + pause) == []
        assert chat.panel.crash_tick(now + pause + 2) == [("@1", "revived")]
        gaps.append(pause)
        now += 100
    chat.panel.crash_tick(now)
    chat.die()
    assert chat.panel.crash_tick(now + 1) == [("@1", "off")]
    assert chat.panel.crash_tick(now + 500) == [] and len(chat.revived) == 3
    assert len(chat.owner) == 2 and "Сам больше не поднимаю" in chat.owner[1]
    chat.window.update(stopped=False, harness="claude")                       # человек поднял чат — полчаса спустя
    chat.panel.crash_tick(now + 2000)
    chat.die()
    assert chat.panel.crash_tick(now + 2001) == [("@1", "wait")]               # счёт — заново


def test_person_was_faster(chat, monkeypatch):
    """Человек успел поднять чат сам: второй раз не запускаем и от себя ничего не пишем."""
    chat.turn(CALL)
    now = time.time()
    chat.panel.crash_tick(now)
    chat.die()
    chat.panel.crash_tick(now + 1)
    monkeypatch.setattr(chat.panel, "revive", lambda wid, uid=None: {"id": wid, "existing": True})
    assert chat.panel.crash_tick(now + 10) == [("@1", "revived")] and not chat.nudged


@pytest.mark.parametrize(("ago", "up"), [(60, True), (3600, False)])
def test_panel_itself_was_restarted(chat, ago, up):
    """Пульт запустился и видит остановленное окно: свежий обрыв поднимаем, вчерашний — нет."""
    chat.turn(CALL, ago)
    chat.die()
    now = time.time()
    assert chat.panel.crash_tick(now) == ([("@1", "wait")] if up else [])


def test_revive_failed(chat, monkeypatch):
    """Не запустилось — ещё раз с растущей паузой, не больше трёх раз; владельцу — одно сообщение с причиной в конце."""
    tries = []

    def no(wid, uid=None):
        tries.append(wid)
        raise ValueError("нет ключа поставщика")
    monkeypatch.setattr(chat.panel, "revive", no)
    chat.turn(CALL)
    now = time.time()
    chat.panel.crash_tick(now)
    chat.die()
    assert [chat.panel.crash_tick(now + t) for t in (1, 7, 12, 23, 40, 69, 75, 200)] == [
        [("@1", "wait")], [("@1", "wait")], [], [("@1", "wait")], [], [("@1", "failed")], [], []]
    assert len(tries) == 3 and not chat.nudged
    assert len(chat.owner) == 2 and "нет ключа поставщика" in chat.owner[-1]


def test_journal_not_readable_for_a_moment(chat, monkeypatch):
    """Журнал не прочитался с первого раза — чат не бросаем: смотрим ещё раз; не читается совсем — не крутимся."""
    chat.turn(CALL)
    now, real, left = time.time(), chat.panel.pult.acts.status, [2]

    def status(*a, **k):
        if left[0]:
            left[0] -= 1
            raise OSError("занято")
        return real(*a, **k)
    monkeypatch.setattr(chat.panel.pult.acts, "status", status)
    chat.panel.crash_tick(now)
    chat.die()
    assert [chat.panel.crash_tick(now + t) for t in (5, 10, 15)] == [[], [], [("@1", "wait")]]
    chat.window.update(stopped=False, harness="claude")
    chat.panel.crash_tick(now + 20)
    left[0] = 99
    chat.die()
    for t in range(10):
        assert chat.panel.crash_tick(now + 25 + 5 * t) == []
    assert left[0] == 99 - crash.TRIES - 1


@pytest.mark.parametrize(("agent", "up"), [("antigravity", True), ("codex", False), ("pi", False)])
def test_other_agents(chat, monkeypatch, agent, up):
    """Antigravity — так же; Codex сторожит бот (agent_watch); Pi — когда его сбой воспроизведём."""
    monkeypatch.setattr(type(harness.HARNESSES[agent]), "journal", lambda *a, **k: None)
    monkeypatch.setattr(type(harness.HARNESSES[agent]), "status",
                        lambda self, f: {"phase": "working", "last": time.time(), "turn": 1.0})
    chat.window.update(mark=agent, profile=agent, harness=agent)
    now = time.time()
    chat.panel.crash_tick(now)
    chat.die(["> bash: line 1: 777235 Killed                     env HOME=/x agy", "u@host:~/shop$"])
    assert chat.panel.crash_tick(now + 1) == ([("@1", "wait")] if up else [])


@pytest.mark.parametrize("when", ["before", "while waiting"])
def test_closed_model_is_not_revived(chat, when):
    """Профилю закрыли Claude, пока его чат лежал упавшим: сам пульт его не поднимает (на стенде 17.12 — поднял)."""
    p = chat.panel
    p.lab.switch(True, 1)
    me = p.lab.put({"name": "Мария"})["id"]
    chat.window["focus"] = p.focus.new({"id": "", "path": "/p", "name": "Мария"}, 1, proj="p1", profile=me)["id"]
    chat.turn(CALL)
    now = time.time()
    p.crash_tick(now)
    if when == "before":
        p.lab.put({"open": ["codex"]}, me)
    chat.die()
    assert p.crash_tick(now + 1) == ([] if when == "before" else [("@1", "wait")])
    p.lab.put({"open": ["codex"]}, me)
    assert p.crash_tick(now + 10) == ([] if when == "before" else [("@1", "off")]) and not chat.revived
    p.lab.put({"open": ["claude"]}, me)                                         # открыли снова — человек напишет сам
    assert p.crash_tick(now + 20) == [] and not chat.nudged


def test_history_is_there_while_the_program_starts(chat, server):                   # noqa: F811
    """Программу поднимают: секунду в окне ещё никого — переписка всё равно на месте, а не «окна уже нет»."""
    base, tok = server[1], chat.panel.auth.issue(1)
    chat.turn(DONE)
    for now in ({"harness": "claude", "cmd": "claude"}, {"harness": "", "cmd": "bash", "stopped": True},
                {"harness": "", "cmd": "env", "stopped": False}):
        chat.window.update(now)
        code, d = call(base, "/api/history?w=%401", tok=tok)
        assert code == 200 and "Готово." in [x["text"] for x in d["items"]], (now, d)
    chat.window["mark"] = ""                                                   # просто терминал — не чат
    assert call(base, "/api/history?w=%401", tok=tok)[0] == 404


def test_link_window_is_told_in_plain_words(chat):
    chat.turn(CALL)
    chat.window["focus"] = "abc123abc123"
    now = time.time()
    chat.panel.crash_tick(now)
    chat.die()
    chat.panel.crash_tick(now + 1)
    line = chat.panel.team_for(chat.window)[-1]["text"]
    assert line == humanize.text("err.agent.late")["ru"] and "Claude" not in line and "памят" not in line, line


def test_notes_to_the_agent_are_not_in_the_feed():
    """Записки пульта агенту человек в ленте не видит: до 17.12 «Пульт перезапустил окно…» стояло там как его слова."""
    for text in (session_ops.CONTINUE_TURN, crash.NUDGE, agent_watch.NUDGE):
        assert transcripts.is_note(text)
        entry = {"type": "user", "uuid": "u1", "timestamp": stamp(), "message": {"role": "user", "content": text}}
        assert not transcripts.is_real_prompt(entry)
        assert [r.role for r in conversation.claude_rows(entry)] == ["mark"]
        st = activity.parse([{**user("Вопрос"), "timestamp": stamp(60)}, {**DONE, "timestamp": stamp(50)}, entry])
        assert st["phase"] == "started" and st["turn"] > time.time() - 10      # а ход от неё начался


def test_owner_is_told_the_task_not_the_note(tmp_path):
    f = tmp_path / "r.jsonl"
    rows = [{"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
        {"type": "input_text", "text": t}]}} for t in ("Почини тесты", agent_watch.NUDGE)]
    f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    assert codex_journal.last_user(f) == "Почини тесты"


def test_filler_of_claude_code_is_not_an_answer(chat):
    """Поднимая оборванный чат, Claude Code сам дописывает «No response requested.» (стенд 17.12). В ленте, в Telegram и
    в предпросмотре этого нет, и ход не считается законченным: «Готово» вместо «прервался» было бы неправдой."""
    filler = {"type": "assistant", "uuid": "f1", "timestamp": stamp(2), "isApiErrorMessage": False, "message": {
        "role": "assistant", "model": "<synthetic>", "stop_reason": "stop_sequence",
        "content": [{"type": "text", "text": "No response requested."}]}}
    said = {**filler, "uuid": "f2", "message": {**filler["message"], "model": "claude-haiku-5-5"}}
    rows = [{**user("Собери отчёт"), "uuid": "u1", "timestamp": stamp(60)},
            {**CALL, "uuid": "c1", "timestamp": stamp(50)}, filler]
    assert conversation.claude_rows(filler) == [] and len(conversation.claude_rows(said)) == 1
    assert activity.parse(rows)["phase"] == "working"
    turns = transcripts.Turns()
    assert [turns.feed(e) for e in (*rows, {**DONE, "timestamp": stamp()})][-1] == "Готово."
    chat.turn(filler)
    path = chat.window["path"]
    texts = [transcripts.preview(path, sid=OPEN), transcripts.last_answer(path, sid=OPEN),
             *(x["text"] for x in transcripts.history(path, sid=OPEN)[0])]
    assert texts and not [t for t in texts if "No response" in t]


def test_turn_finished_during_the_pause_gets_no_nudge(chat):
    """Жалоба 9d1e1ab1: «пришло сообщение из-за перезагрузки, хотя чат был завершён». Если за паузу ход в журнале уже
    закончен, окно поднимается, но записки в чат нет."""
    chat.turn(CALL)
    now = time.time()
    chat.panel.crash_tick(now)
    chat.die()
    assert chat.panel.crash_tick(now + 5) == [("@1", "wait")]
    chat.turn(DONE)                                                          # пока ждали паузу — ход закончен
    assert chat.panel.crash_tick(now + 11) == [("@1", "revived")] and chat.revived == ["@1"]
    assert chat.nudged == []
