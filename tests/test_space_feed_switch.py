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

    def space_chain(self, w):
        return [w["prev"]] if w.get("prev") else []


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


def test_feed_before_new_agent_has_its_own_session(monkeypatch):
    """Только что сменили агента: у Gemini своей сессии ещё нет — видна прежняя переписка, а не «Сообщений пока нет»."""
    old = Fake("Claude Code", {"c1": msgs(("user", "привет"), ("assistant", "здравствуйте"))})
    new = Fake("Gemini", {})
    monkeypatch.setattr(harness, "HARNESSES", {"claude": old, "antigravity": new})
    monkeypatch.setattr(harness, "of", lambda w: new)
    items, _ = Part().chat_history({"space": "s", "path": "/p", "sid": "", "prev": "c1"})
    assert [i["text"] for i in items] == ["привет", "здравствуйте", "Модель сменена на Gemini"]


def test_switch_prev_follows_the_chat():
    from gas_pult import space_agy
    from gas_pult.panel.spaces import SpacesPart
    f = SpacesPart._switch_prev
    assert f({"sid": "c1"}, space_agy.MARK, False) == "c1"                       # Claude → Gemini
    assert f({"sid": "g1", "prev": "c1"}, "claude", True) == "g1"                # Gemini → Claude
    assert f({"sid": "g1", "prev": "c1"}, space_agy.MARK, True) == "c1"          # Gemini → Gemini: цепочка прежняя
    assert f({}, space_agy.MARK, False) == ""


def timed(*rows):
    return [{"role": r, "text": t, "ts": f"2026-12-19 {ts}"} for ts, r, t in rows]


def test_feed_is_ordered_by_time_across_many_switches(monkeypatch):
    """Claude → Gemini → Claude → Gemini: один журнал Claude (``--continue``) рвётся двумя журналами Gemini — лента по
    времени, отметка в каждой точке смены."""
    claude = Fake("Claude Code", {"c1": timed(("10:00", "user", "c-1"), ("10:01", "assistant", "c-2"),
                                              ("12:00", "user", "c-3"), ("12:01", "assistant", "c-4"))})
    gem = Fake("Gemini", {"g1": timed(("11:00", "user", "g-1"), ("11:01", "assistant", "g-2")),
                          "g2": timed(("13:00", "user", "g-3"), ("13:01", "assistant", "g-4"))})
    monkeypatch.setattr(harness, "HARNESSES", {"claude": claude, "antigravity": gem})
    monkeypatch.setattr(harness, "of", lambda w: gem)

    class P(Part):
        def space_chain(self, w):
            return ["c1", "g1", "c1"]

    items, _ = P().chat_history({"space": "s", "path": "/p", "sid": "g2", "prev": "c1"})
    assert [i["text"] for i in items] == [
        "c-1", "c-2", "Модель сменена на Gemini", "g-1", "g-2", "Модель сменена на Claude Code", "c-3", "c-4",
        "Модель сменена на Gemini", "g-3", "g-4"]


def test_chain_is_kept_from_window_to_window(tmp_path):
    import threading
    from types import SimpleNamespace

    from gas_pult.panel.spaces import SpacesPart

    class P(SpacesPart):
        cfg = SimpleNamespace(data=tmp_path)
        SWITCH_LOCK = threading.Lock()

    p = P()
    p.space_chain_move({"id": "t:s:@1"}, "t:s:@2", "c1")                    # Claude → Gemini
    p.space_chain_move({"id": "t:s:@2", "prev": "c1"}, "t:s:@3", "g1")      # Gemini → Claude
    assert p.space_chain({"id": "t:s:@3", "prev": "g1"}) == ["c1", "g1"]
    assert p.space_chain({"id": "t:s:@3", "prev": "zzz"}) == ["zzz"]        # чужая запись — не верим
    assert p.space_chain({"id": "t:s:@2", "prev": "c1"}) == ["c1"]          # прежнюю запись убрали — только prev
