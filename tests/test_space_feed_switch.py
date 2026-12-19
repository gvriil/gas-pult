"""Чат пространства после смены агента (Claude → Gemini): одна лента — прежний журнал, отметка о смене, нынешний."""
from pathlib import Path

from gas_pult import harness
from gas_pult.panel.talks import TalksPart


class Fake:
    def __init__(self, title, logs):
        self.title, self.logs = title, logs

    def journal(self, path, home=None, sid=""):
        return Path("/x") / sid if sid in self.logs else None

    def history(self, path, limit=30, before=None, home=None, sid="", file=None):
        return list(self.logs.get(sid, [])), False


class Part(TalksPart):
    class pult:
        home_of = staticmethod(lambda w: None)

    def on_the_way(self, w, items):
        return []


def msgs(*pairs):
    return [{"role": r, "text": t} for r, t in pairs]


def test_feed_joins_both_agents_with_switch_note(monkeypatch):
    old = Fake("Claude Code", {"c1": msgs(("user", "привет"), ("assistant", "здравствуйте"))})
    new = Fake("Gemini", {"g1": msgs(("user", "а теперь ты"), ("assistant", "я Gemini"))})
    monkeypatch.setattr(harness, "HARNESSES", {"claude": old, "antigravity": new})
    monkeypatch.setattr(harness, "of", lambda w: new)
    w = {"space": "s", "path": "/p", "sid": "g1", "prev": "c1"}
    items, more = Part().chat_history(w)
    texts = ["привет", "здравствуйте", "Модель сменена на Gemini", "а теперь ты", "я Gemini"]
    assert [i["text"] for i in items] == texts
    assert items[2]["role"] == "note" and items[2]["note"] == "switch"
    assert [i["i"] for i in items] == [0, 1, 2, 3, 4] and more is False
    page, more = Part().chat_history(w, 2, 3)
    assert [i["text"] for i in page] == ["здравствуйте", "Модель сменена на Gemini"] and more is True


def test_feed_without_old_journal_has_no_note(monkeypatch):
    new = Fake("Gemini", {"g1": msgs(("user", "вопрос"))})
    monkeypatch.setattr(harness, "HARNESSES", {"claude": Fake("Claude Code", {}), "antigravity": new})
    monkeypatch.setattr(harness, "of", lambda w: new)
    items, _ = Part().chat_history({"space": "s", "path": "/p", "sid": "g1", "prev": "c1"})
    assert [i["text"] for i in items] == ["вопрос"]
