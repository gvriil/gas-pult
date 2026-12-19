"""Чат пространства после смены агента (Claude → Gemini): одна лента — прежний журнал, отметка о смене, нынешний."""
from pathlib import Path

from gas_pult import harness
from gas_pult.panel.talks import TalksPart


class Fake:
    name = ""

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


class Agent(Fake):
    """Агент без метки сессии: журнал открывается только по id (как у Antigravity), id — из ``started``."""

    def __init__(self, title, logs, found):
        super().__init__(title, logs)
        self.found, self.name = found, "antigravity"

    def journal(self, path, home=None, sid=""):
        return super().journal(path, home, sid) if sid else None

    def started(self, path, since, home=None):
        return self.found


def live_part(wins, data=None):
    from types import SimpleNamespace

    from gas_pult.panel.spaces import SpacesPart

    class P(SpacesPart, Part):
        cfg = SimpleNamespace(data=data)
        pult = SimpleNamespace(home_of=lambda w: None, deliv=None)

        def space_windows(self, slug):
            return wins

        def window_journal_sid(self, *a):
            return ""

        def project_data(self):
            return {}

        def label_sid(self, w, sid):
            pass

        talks = SimpleNamespace(history=lambda *a: None)          # общая история в пространствах не участвует

    return P()


def test_agent_window_in_space_without_label_shows_its_conversation(monkeypatch, tmp_path):
    """Стенд 19.12: окно Gemini в пространстве метки сессии не имеет, ``/proc`` его процесса пульту закрыт — лента была
    пустой (``journal`` без id у Antigravity — None). Разговор берём из индекса программы: новейший в папке окна."""
    from gas_pult import tenants
    monkeypatch.setattr(tenants, "paths", lambda slug, base_root=None: {"claude": tmp_path})
    agy = Agent("Gemini", {"g1": msgs(("user", "два?"), ("assistant", "два"))}, [("g1", 100.0)])
    monkeypatch.setattr(harness, "HARNESSES", {"claude": Fake("Claude Code", {}), "antigravity": agy})
    monkeypatch.setattr(harness, "JOURNAL_ONLY", ("antigravity",))
    w = {"id": "t:s:@45", "space": "s", "mark": "antigravity", "path": "/p"}
    p = live_part([w], tmp_path)
    assert p.space_window_sid(w) == "g1"
    items, _ = p.chat_history(w)
    assert [i["text"] for i in items] == ["два?", "два"]
    other = {"id": "t:s:@46", "space": "s", "mark": "antigravity", "path": "/p", "sid": "g1"}
    assert live_part([w, other], tmp_path).space_window_sid(w) == ""      # занят другим окном — не берём


def test_feed_does_not_ask_owner_databases(monkeypatch):
    """Стенд 19.12: ``journal()`` у OpenCode и Hermes отвечает путём на любой id и стояла раньше Antigravity — лента
    Gemini брала их пустой «журнал». В пространстве нужны только агенты пространства (и базы владельца там читать
    нельзя вообще)."""
    class Greedy(Fake):
        name = "opencode"

        def journal(self, path, home=None, sid=""):
            return Path("/owner/opencode.db#" + sid)

    old = Fake("Claude Code", {"c1": msgs(("user", "раз"), ("assistant", "раз."))})
    new = Fake("Google Antigravity", {"g1": msgs(("user", "два?"), ("assistant", "два"))})
    new.name = "antigravity"
    monkeypatch.setattr(harness, "HARNESSES", {"claude": old, "opencode": Greedy("OpenCode", {}), "antigravity": new})
    monkeypatch.setattr(harness, "of", lambda w: new)
    items, _ = Part().chat_history({"space": "s", "path": "/p", "sid": "g1", "prev": "c1"})
    assert [i["text"] for i in items] == ["раз", "раз.", "Модель сменена на Google Antigravity", "два?", "два"]


def test_space_window_gets_the_same_label_as_owner_window(monkeypatch):
    """Окно пространства получает метку сессии тем же кодом, что окно владельца: ``follow_sid`` → ``label_sid`` →
    tmux пространства (а не tmux владельца)."""
    from types import SimpleNamespace

    from gas_pult import tenants
    from gas_pult.panel.sessions import SessionsPart

    put = []
    space_tmux = SimpleNamespace(set_sid=lambda wid, sid: put.append(("space", wid, sid)))
    monkeypatch.setattr(tenants, "tmux_of", lambda slug, *a, **k: space_tmux)

    class P(SessionsPart):
        tmux = SimpleNamespace(set_sid=lambda wid, sid: put.append(("owner", wid, sid)))

    P().label_sid({"id": "t:alexey:@45", "space": "alexey"}, "g1")
    P().label_sid({"id": "@7"}, "c1")
    assert put == [("space", "@45", "g1"), ("owner", "@7", "c1")]


def test_found_conversation_is_labelled_once(monkeypatch, tmp_path):
    """Окно Gemini после смены: разговор найден при чтении ленты — метка ``@gas_pult_sid`` ставится (0015),
    один раз на пару «окно — разговор»."""
    from gas_pult import tenants
    monkeypatch.setattr(tenants, "paths", lambda slug, base_root=None: {"claude": tmp_path})
    agy = Agent("Gemini", {"g1": msgs(("user", "два?"), ("assistant", "два"))}, [("g1", 100.0)])
    monkeypatch.setattr(harness, "HARNESSES", {"claude": Fake("Claude Code", {}), "antigravity": agy})
    monkeypatch.setattr(harness, "JOURNAL_ONLY", ("antigravity",))
    w = {"id": "t:s:@47", "space": "s", "mark": "antigravity", "path": "/p"}
    p = live_part([w], tmp_path)
    put = []
    p.label_sid = lambda win, sid: put.append((win["id"], sid))
    p.chat_history(w)
    p.chat_history(w)
    assert put == [("t:s:@47", "g1")]


def test_new_agent_gets_the_conversation_before_the_switch(monkeypatch, tmp_path):
    """P1 (стенд 19.12): Gemini после смены с Claude не знал, какое слово просили запомнить, — лента полная, а сам агент
    прежнего разговора не видел. Теперь первый ход нового агента несёт переписку до смены; секреты вычищены."""
    from gas_pult import handoff, tenants
    monkeypatch.setattr(tenants, "paths", lambda slug, base_root=None: {"claude": tmp_path})
    leaked = "мой ключ sk-ant-api03-" + "x" * 40
    claude = Fake("Claude Code", {"c1": msgs(("user", "Запомни слово: БАРХАТ"), ("assistant", "Запомнил: БАРХАТ"),
                                            ("user", leaked), ("assistant", "не показываю"))})
    gem = Fake("Gemini", {})
    monkeypatch.setattr(harness, "HARNESSES", {"claude": claude, "antigravity": gem})
    monkeypatch.setattr(harness, "of", lambda w: claude)
    w = {"id": "t:s:@1", "space": "s", "mark": "claude", "path": "/p"}
    text = live_part([w], tmp_path).space_context("s", w, "c1")
    assert text.startswith(handoff.MARK) and "разговор до смены модели" in text
    assert "БАРХАТ" in text and "sk-ant-api03" not in text
    assert live_part([w], tmp_path).space_context("s", w, "") == ""              # переписки нет — нечего передавать


def test_feed_hides_what_the_pult_passed_to_the_new_agent():
    from gas_pult import handoff
    from gas_pult.panel.talks import TalksPart
    items = [{"role": "user", "text": handoff.MARK + " Это разговор до смены модели …"},
             {"role": "assistant", "text": "Готов продолжать."},
             {"role": "user", "text": "Какое слово я просил запомнить?"}, {"role": "assistant", "text": "БАРХАТ"}]
    assert [i["text"] for i in TalksPart.without_handoff(items)] == ["Какое слово я просил запомнить?", "БАРХАТ"]


def switch_part(tmp_path, monkeypatch, got):
    from types import SimpleNamespace

    from gas_pult import space_agy, tenants

    p = live_part([], tmp_path)
    p.pult = SimpleNamespace(home_of=lambda w: None, deliv=None, unsent_draft=lambda w: "", state=lambda: {})
    p.leave = lambda w, force: None
    p.space_window_sid = lambda w: "c1"
    p.space_context = lambda slug, w, sid: "CTX"
    p._deliver_handoff = lambda wid, text, src="": got.append((wid, text))
    p.space_claude_check = lambda slug, raw: None
    p.space_chain_move = lambda *a: None
    monkeypatch.setattr(space_agy, "new_window", lambda *a, **k: "@9")
    monkeypatch.setattr(tenants, "new_window", lambda *a, **k: "@9")
    monkeypatch.setattr(tenants, "tmux_of", lambda *a, **k: SimpleNamespace(set_prev=lambda *x: None))
    return p


def test_switch_delivers_the_conversation_to_the_new_agent(monkeypatch, tmp_path):
    from gas_pult import space_agy
    got = []
    p = switch_part(tmp_path, monkeypatch, got)
    w = {"id": "t:sp:@1", "space": "sp", "name": "n", "path": "/p", "mark": "claude", "sid": "c1"}
    p._space_switch_agent("sp", w, space_agy.MARK, "", True, False, False)                # Claude → Gemini
    assert got == [("t:sp:@9", "CTX")]
    got.clear()
    g = {**w, "mark": space_agy.MARK, "sid": "5b0c8f49-5d3a-4f0e-9a9e-3c1d3b9e0a11"}
    p._space_switch_agent("sp", g, "claude", "", True, False, True)                       # Gemini → Claude
    assert got == [("t:sp:@9", "CTX")]
    got.clear()
    p._space_switch_agent("sp", g, space_agy.MARK, "", True, False, True)  # Gemini → Gemini: тот же
    assert got == []


def test_chat_title_skips_the_handoff_the_pult_passed_on(tmp_path):
    """Стенд 19.12: после смены модели чат назывался «[Пульт: чат продолжает другой агент]…» — передача #922 попала в
    название и в список «Чаты». Название — из первого сообщения человека; служебные передачи пропускаются."""
    import json

    from gas_pult import handoff, projects
    log = tmp_path / "a.jsonl"
    rows = [{"type": "user", "message": {"content": handoff.MARK + " Это разговор до смены модели. Читайте ниже"}},
            {"type": "user", "message": {"content": "Составь меню на неделю для кафе"}}]
    log.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    assert projects.title_of(log) == "Составь меню на неделю для кафе"


def test_chat_title_of_an_agent_skips_the_handoff():
    from types import SimpleNamespace

    from gas_pult import handoff
    from gas_pult.panel.projects import ProjectsPart
    items = [{"role": "user", "text": handoff.MARK + " Это разговор до смены модели"},
             {"role": "assistant", "text": "Готов продолжать."},
             {"role": "user", "text": "Какое слово я просил запомнить?"}]
    h = SimpleNamespace(name="antigravity", journal=lambda *a: "/f", history=lambda *a, **k: (items, False))
    p = ProjectsPart.__new__(ProjectsPart)
    assert p.chat_title({}, "/p", None, "5b0c8f49-5d3a-4f0e-9a9e-3c1d3b9e0a11", h) == "Какое слово я просил запомнить?"
