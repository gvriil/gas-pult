"""Список по фокус-ссылке собирается только из её окон (T754): гость опрашивает его раз в 3 с, а окон у владельца
десятки — экран, журнал и ветку git чужих окон ради одной строки не читаем. Права ссылки от этого не меняются."""

import pytest
from test_project_chats import NEW, OLD
from test_project_chats import server as server

from gas_pult import focus


@pytest.fixture
def many(server, monkeypatch):
    p, _base, wins, pid, shop = server
    wins.wins += [{"id": f"@{i}", "name": f"shop-{i}", "cmd": "claude", "mark": "claude", "path": str(shop), "by": "",
                   "sid": sid, "channel": False, "profile": "claude"} for i, sid in ((2, OLD), (3, NEW))]
    for w in wins.wins:                                     # разговор назвал сам процесс Claude — искать его не нужно
        w.update(live=True, tag=w["sid"])
    seen = []
    monkeypatch.setattr(wins, "screen", lambda wid, n=25: seen.append(wid) or [])

    def link(**more):
        f = p.focus.new({"id": "@1", "path": str(shop), "name": "Мария"}, 1, **more)
        return lambda: {**p.focus._load()[f["id"]], "id": f["id"]}
    return p, wins, pid, seen, link


def test_link_to_one_chat_reads_only_its_window(many):
    p, _wins, _pid, seen, link = many
    assert [s["id"] for s in p.sessions(None)] == ["@1", "@2", "@3"] == seen      # владельцу — все окна, как раньше
    seen.clear()
    row, = p.focus_sessions(link()())
    assert seen == ["@1"] and row["id"] == "@1" and row["title"] == "Открытый чат"


def test_link_to_project_reads_only_windows_opened_by_it(many):
    p, wins, pid, seen, link = many
    rec = link(proj=pid)
    assert p.focus_sessions(rec()) == [] == seen                                   # окна владельца — не этой ссылки
    wins.wins[1]["focus"] = rec()["id"]
    wins.wins[2]["from"] = "@2"                                                    # агент ссылки открыл ещё окно
    assert [s["id"] for s in p.focus_sessions(rec())] == ["@2", "@3"] == seen


def test_window_that_started_another_chat_meanwhile_stays_hidden(many, monkeypatch):
    """Окно видно по разговору, записанному в ссылке. Пока собирали список, в окне начали новый разговор (``/clear``) —
    он не этой ссылки: не показываем и в ссылку не записываем."""
    p, wins, pid, _seen, link = many
    rec = link(proj=pid)
    p.focus.add_chat(rec()["id"], OLD)
    assert [s["id"] for s in p.focus_sessions(rec())] == ["@2"]
    real, fresh = p.sessions, "00000000-0000-0000-0000-0000000000aa"

    def slow(pool=None, who="owner", only=None):
        out = real(pool, who, only)
        wins.wins[1]["sid"] = fresh
        return [{**s, "sid": fresh} for s in out]
    monkeypatch.setattr(p, "sessions", slow)
    assert p.focus_sessions(rec()) == []
    assert fresh not in focus.Focus.chats(rec())
