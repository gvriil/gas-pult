"""Общий читатель журналов (jsonl.py): записи не теряются, а память не растёт вместе с файлом.

Журналы синтетические, во временной папке."""

import json
import time
import tracemalloc
from datetime import UTC, datetime

import pytest

from gas_pult import jsonl, projects, transcripts, usage

ODD = "до\u2028после\u2029ещё\u0085конец"        # по этим знакам делит str.splitlines(), а журнал — только по \n
PROJ = "/home/u/proj"
SID = "11111111-2222-4333-8444-555555555555"
NEW = "66666666-7777-4888-8999-000000000000"


def user(text):
    return {"type": "user", "sessionId": SID, "message": {"role": "user", "content": text}}


def said(text, model="claude-opus-5-6", **kw):
    content = [{"type": "text", "text": text}]
    return {"type": "assistant", "sessionId": SID,
            "message": {"role": "assistant", "model": model, "stop_reason": "end_turn", "content": content, **kw}}


def tool(i, text="ок"):
    """Вызов инструмента чужой модели и его ответ: такой id Anthropic не принимает — журнал переводят."""
    return [{"type": "assistant", "sessionId": SID, "message": {"role": "assistant", "model": "kimi", "content": [
                {"type": "tool_use", "id": f"functions.Read:{i}", "name": "Read", "input": {}}]}},
            {"type": "user", "sessionId": SID, "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": f"functions.Read:{i}", "content": text}]}}]


def put(f, rows, tail=""):
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        fh.write(tail)
    return f


@pytest.fixture
def journal(tmp_path, monkeypatch):
    """Журнал проекта PROJ: ``journal(записи, хвост)`` → файл."""
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path)
    return lambda rows, tail="": put(transcripts.project_dir(PROJ) / f"{SID}.jsonl", rows, tail)


@pytest.mark.parametrize("block", [1, 7, 64, 1 << 18])
def test_back_is_the_same_journal_from_the_end(tmp_path, monkeypatch, block):
    monkeypatch.setattr(jsonl, "BLOCK", block)
    f = tmp_path / "a.jsonl"
    rows = [{"n": 1}, {"n": 2, "text": ODD}, {"n": 3, "text": "я" * 40}]
    good = [json.dumps(r, ensure_ascii=False) for r in rows]
    f.write_text("\n".join([good[0], "", "не json", good[1], "[1, 2]", good[2]]), encoding="utf-8")   # конец без \n
    assert list(jsonl.entries(f)) == rows
    assert list(jsonl.back(f)) == rows[::-1]
    f.write_text("")
    assert list(jsonl.back(f)) == list(jsonl.entries(f)) == []


def test_lines_from_offset_wait_for_the_end_of_line(tmp_path):
    f = put(tmp_path / "a.jsonl", [{"n": 1}, {"text": ODD}], tail='{"n":')
    rows = list(jsonl.lines(f))
    assert [jsonl.parse(x) for x in rows] == [{"n": 1}, {"text": ODD}]
    at = sum(map(len, rows))
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(" 3}\n")
    assert [jsonl.parse(x) for x in jsonl.lines(f, at)] == [{"n": 3}]


def test_tail_drops_the_cut_line_and_says_if_there_is_more(tmp_path):
    f = put(tmp_path / "a.jsonl", [{"n": i} for i in range(10)])           # {"n": 0}\n — 9 байт
    rows, more = jsonl.tail(f, 9 * 3 + 4)
    assert more and [e for x in rows if (e := jsonl.parse(x))] == [{"n": 7}, {"n": 8}, {"n": 9}]
    rows, more = jsonl.tail(f, 10_000)
    assert not more and jsonl.parse(rows[0]) == {"n": 0}


def test_odd_line_separators_do_not_lose_a_message(journal):
    """Вставка из Word или PDF приносит U+2028: запись с ним пропадала из озвучки, превью и перенесённого журнала."""
    f = journal([user("вопрос"), said("старое", "claude-sonnet-5-6"), user(ODD), said(ODD)])
    tail = transcripts.Tail()
    tail.track(f, from_start=True)
    assert [transcripts.text_of(e["message"]["content"]) for e in tail.read(f)] == ["вопрос", "старое", ODD, ODD]
    assert transcripts.last_answer(PROJ, sid=SID) == ODD
    assert transcripts.last_model(PROJ, sid=SID) == "claude-opus-5-6"
    assert transcripts.preview(PROJ, sid=SID) == "до"        # превью — первая строка последнего ответа


def test_copy_for_another_provider_keeps_every_record(journal):
    f = journal([user(ODD), *tool(0, ODD), said(ODD)], tail="обрывок")
    assert transcripts.handoff_copy(PROJ, SID, None, "claude") not in ("", SID)
    assert transcripts.handoff_copy(PROJ, SID, None, "claude", NEW) == NEW
    new = f.with_name(f"{NEW}.jsonl")
    rows = list(jsonl.entries(new))
    assert [e["type"] for e in rows] == ["user", "assistant", "user", "assistant"]
    assert {e["sessionId"] for e in rows} == {NEW}
    call, answer = (rows[i]["message"]["content"][0] for i in (1, 2))
    assert call["id"] == answer["tool_use_id"] != "functions.Read:0"
    assert rows[0]["message"]["content"] == answer["content"] == ODD
    assert new.stat().st_mode & 0o777 == 0o600
    assert transcripts.handoff_build(PROJ, SID, None, "claude", NEW)[1] == new.read_text(encoding="utf-8")


def test_copy_leaves_nothing_when_not_needed_or_failed(journal, monkeypatch):
    f = journal([user("раз"), said("два")])
    assert transcripts.handoff_copy(PROJ, SID, None, "claude") == ""
    journal([user("раз"), *tool(0)])

    def full(*_):
        raise OSError("нет места")
    monkeypatch.setattr(transcripts.os, "replace", full)
    with pytest.raises(OSError, match="нет места"):
        transcripts.handoff_copy(PROJ, SID, None, "claude")
    assert list(f.parent.iterdir()) == [f]


def test_bot_does_not_replay_a_journal_copied_for_another_model(tmp_path):
    """Смена модели кладёт рядом копию журнала. Бот читал её с начала: старые ответы шли как новые."""
    def at(ago):
        return {"timestamp": datetime.fromtimestamp(time.time() - ago, UTC).isoformat().replace("+00:00", "Z")}
    tail = transcripts.Tail()
    tail.watch("p", [])
    copy = put(tmp_path / "copy.jsonl", [{"mode": "x"}, {"n": 1, **at(3600)}, {"n": 2, **at(5)}])
    fresh = put(tmp_path / "fresh.jsonl", [{"mode": "x"}, {"n": 1, **at(60)}])
    plain = put(tmp_path / "plain.jsonl", [{"n": 1}])                       # времени нет — считаем новой сессией
    tail.watch("p", [copy, fresh, plain])
    assert [len(list(tail.read(f))) for f in (copy, fresh, plain)] == [0, 2, 1]
    with open(copy, "a", encoding="utf-8") as fh:
        fh.write('{"n": "новое"}\n')
    assert list(tail.read(copy)) == [{"n": "новое"}]


def test_when_reads_the_time_of_a_record():
    half = datetime(2026, 12, 31, 23, 0, 0, 500000, UTC).timestamp()
    assert jsonl.when({"timestamp": "2026-12-31T23:00:00.500Z"}) == half
    assert jsonl.when({}) == jsonl.when({"timestamp": "вчера"}) == jsonl.when({"timestamp": 5}) == 0


@pytest.mark.parametrize("what", ["answer", "copy", "spend", "bot"])
def test_memory_does_not_grow_with_the_journal(journal, tmp_path, what):
    """31.12: журнал в 315 МБ стоил панели 700 МБ памяти на каждый «последний ответ», перевод журнала — 1,6 ГБ."""
    pad = "слово " * 2000                                   # ~22 КБ в записи, ~24 МБ в журнале
    rows = (e for i in range(280) for e in (user(pad), *tool(i, pad), said(pad, usage={"input_tokens": 1}, id=f"m{i}")))
    f = journal(rows)
    size = f.stat().st_size
    assert size > 18_000_000
    tracemalloc.start()
    try:
        if what == "answer":
            assert transcripts.last_answer(PROJ, sid=SID) == pad.strip()
        elif what == "copy":
            assert transcripts.handoff_copy(PROJ, SID, None, "claude", NEW) == NEW
        elif what == "spend":
            assert len(usage.Meter(tmp_path).read(f).msgs) == 280
        else:
            tail = transcripts.Tail()
            tail.track(f, from_start=True)
            assert sum(1 for _ in tail.read(f)) == 280 * 4
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < size / 8, f"{what}: пик {peak / 1e6:.1f} МБ на журнале {size / 1e6:.0f} МБ"


def test_prompts_reads_only_new_lines(tmp_path, monkeypatch):
    """Список проектов на каждый показ перечитывал журнал открытого чата целиком: 300 МБ — 0,6 с (01.01)."""
    f = put(tmp_path / "a.jsonl", [user("первое сообщение"), said("ответ"), {**user("помощник"), "isSidechain": True}])
    starts, lines = [], jsonl.lines
    monkeypatch.setattr(jsonl, "lines", lambda p, start=0: starts.append(start) or lines(p, start))
    assert projects.prompts(f) == 1 and projects.prompts(f) == 1
    size = f.stat().st_size
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(user("второе " + ODD), ensure_ascii=False))          # строка ещё пишется
        fh.flush()
        assert projects.prompts(f) == 1
        fh.write("\n")
    assert projects.prompts(f) == 2
    assert starts == [0, size, size]                                             # прочитанное второй раз не читаем
    put(f, [user("журнал переписан")])                                           # стал короче — считаем заново
    assert projects.prompts(f) == 1 and starts[-1] == 0
    f.unlink()
    assert projects.prompts(f) == 0


def test_search_in_journal_keeps_memory_small(tmp_path):
    f = put(tmp_path / "a.jsonl", [said("слово " * 400) for _ in range(3000)] + [user("Договор с «Ромашкой»")])
    tracemalloc.start()
    try:
        assert projects.contains(f, "договор с «ромашкой»") and not projects.contains(f, "такого здесь нет")
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert f.stat().st_size > 12_000_000 and peak < 2_000_000
    assert not projects.contains(f, "ромашкой", limit=1_000_000)                 # дальше предела не ищем
    for plain in (True, False):                                                  # кириллица бывает записана кодами
        f.write_text(json.dumps(user('Договор "Аренда" 🏠'), ensure_ascii=plain) + "\n", encoding="utf-8")
        assert all(projects.contains(f, w) for w in ("договор", '"аренда"', "🏠"))


def test_title_survives_odd_separators(tmp_path):
    f = put(tmp_path / "a.jsonl", [user("Собери отчёт " + ODD)])
    assert projects._head_title(f, f.stat(), 65536)["first"].startswith("Собери отчёт до")
