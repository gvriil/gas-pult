"""«Уведомления чата» — свои у человека (владелец 19.12). Уровень человека (all / input / muted) — в people.json по
чату; /api/notify/level для не владельца пишет его настройку для его окна и не трогает бот владельца (state.json).
Пуш человеку — по его окнам и его уровню (``MonitorPart.person_notify``); владельцу рассылка прежняя. Стенд маршрутов —
tests/test_project_chats.py."""
import json
from types import SimpleNamespace

import pytest
from test_project_chats import OPEN, call
from test_project_chats import server as server

from gas_pult import fallback, notifylevel, people
from gas_pult.botparts.monitor import MonitorPart


def test_store_set_inherit_and_role_change_keeps_it(tmp_path):
    p = people.People(tmp_path / "people.json", [1])
    p.add(5, "member", "Ольга")
    assert p.notify_levels(5) == {} and p.set_notify_level(5, "chat-a", "muted") == "muted"
    p.add(5, "viewer", "Ольга")                                              # смена роли — не сброс
    assert p.notify_levels(5) == {"chat-a": "muted"}
    assert p.set_notify_level(5, "chat-a", "inherit") == "all" and p.notify_levels(5) == {}
    for bad in (("chat-a", "loud"), ("", "all")):
        with pytest.raises(ValueError):
            p.set_notify_level(5, *bad)
    with pytest.raises(ValueError):
        p.set_notify_level(99, "chat-a", "all")


def test_member_sets_own_level_and_nothing_else_changes(server):
    p, base, wins, _, _ = server
    wins.wins[0]["by"] = "2"                                                  # окно @1 — участника 2
    p.people.add(4, "member", "Ольга")
    p.people.accept(4)
    mem, other, own = p.auth.issue(2), p.auth.issue(4), p.auth.issue(1)
    before = json.dumps(p.pult.state().get("notify_levels") or {}, sort_keys=True)
    code, d = call(base, "/api/notify/level", {"w": "@1", "level": "muted"}, mem)
    assert code == 200 and d["notify"] == "muted" and d["own"] is True, d
    assert p.people.notify_levels(2) == {OPEN: "muted"}                       # ключ — id разговора окна
    assert json.dumps(p.pult.state().get("notify_levels") or {}, sort_keys=True) == before   # бот владельца цел
    assert p.people.notify_levels(4) == {} and p.people.notify_levels(1) == {}
    sess = {x["id"]: x for x in call(base, "/api/sessions", None, mem)[1]["sessions"]}
    assert sess["@1"]["notify"] == "muted" and sess["@1"]["notify_own"] is True
    sess = {x["id"]: x for x in call(base, "/api/sessions", None, own)[1]["sessions"]}
    assert sess["@1"]["notify"] == "all" and sess["@1"]["notify_own"] is False         # у владельца — как было
    assert call(base, "/api/notify/level", {"w": "@1", "level": "all"}, other)[0] == 404   # чужое окно
    assert p.people.notify_levels(2) == {OPEN: "muted"} and p.people.notify_levels(4) == {}
    assert call(base, "/api/notify/level", {"w": "@1", "level": "inherit"}, mem)[1]["notify"] == "all"


def test_owner_level_still_goes_to_state_and_viewer_is_refused(server):
    p, base, _, _, _ = server
    code, d = call(base, "/api/notify/level", {"w": "@1", "level": "input"}, p.auth.issue(1))
    assert code == 200 and d["notify"] == "input"
    assert notifylevel.own(p.pult.state(), "@1") == "input" and p.people.notify_levels(1) == {}
    assert call(base, "/api/notify/level", {"w": "@1", "level": "all"}, p.auth.issue(3))[0] == 403


class Pushes:
    def __init__(self, tmp_path, owners=(1,)):
        self.people = people.People(tmp_path / "people.json", list(owners))
        self.people.add(2, "member", "Иван")
        self.people.add(3, "member", "Анна")
        self.cfg = SimpleNamespace(owners=list(owners))
        self.sent = []

    def push_one(self, uid, text, w="", title=""):
        self.sent.append((uid, text, w))

    def label(self, w):
        return w.get("name", "")

    def person_notify(self, w, kind, text):                 # настоящий метод — на заглушке
        MonitorPart.person_notify(self, w, kind, text)


def win(by, wid="@1", sid=OPEN):
    return {"id": wid, "name": "чат", "by": by, "sid": sid}


def test_push_goes_to_the_person_by_window_and_level(tmp_path):
    m = Pushes(tmp_path)
    MonitorPart.person_notify(m, win("2"), "answer", "готово")
    MonitorPart.person_notify(m, win("2"), "dialog", "вопрос")
    assert [(u, t) for u, t, _ in m.sent] == [(2, "готово"), (2, "вопрос")]
    m.sent.clear()
    m.people.set_notify_level(2, notifylevel.key_of(win("2")), "input")           # только вопросы
    MonitorPart.person_notify(m, win("2"), "answer", "готово")
    MonitorPart.person_notify(m, win("2"), "dialog", "вопрос")
    assert [(u, t) for u, t, _ in m.sent] == [(2, "вопрос")]
    m.sent.clear()
    m.people.set_notify_level(2, notifylevel.key_of(win("2")), "muted")
    MonitorPart.person_notify(m, win("2"), "dialog", "вопрос")
    assert m.sent == []


def test_no_push_for_owner_windows_other_people_or_unknown(tmp_path):
    m = Pushes(tmp_path)
    m.people.set_notify_level(3, notifylevel.key_of(win("3")), "muted")
    for w in (win(""), win("1"), win("99"), win("x")):                         # окно владельца, владельца, чужое, мусор
        MonitorPart.person_notify(m, w, "answer", "текст")
    assert m.sent == []                                                          # владельцу — прежний путь, не этот
    MonitorPart.person_notify(m, win("2"), "answer", "текст")
    assert [u for u, _, _ in m.sent] == [2]                                      # только владельцу окна, не Анне (3)


def test_dialog_push_once_per_screen(tmp_path):
    m = Pushes(tmp_path)
    w = win("2")
    for scr, waiting in (("меню А", True), ("меню А", True), ("меню Б", True), ("", False), ("меню Б", True)):
        MonitorPart.person_dialog(m, w, scr, waiting)
    assert len(m.sent) == 3 and all(t == "Нужен ваш ответ в чате" for _, t, _ in m.sent)   # без текста экрана


def test_fallback_error_goes_to_the_person_by_level_and_in_plain_words(tmp_path):
    m = Pushes(tmp_path)
    m.person_fallback = lambda w, line: MonitorPart.person_fallback(m, w, line)
    sw = fallback.Switcher(None, lambda: {}, "claude", say=lambda line: None, on_tell=m.person_fallback)
    line = "Поставщик Claude не отвечает (лимит) — чат «чат» продолжает OpenRouter"
    sw.tell(win("2"), line, "claude", "openrouter", "limit", 429)
    assert [(u, t) for u, t, _ in m.sent] == [(2, line)]                       # понятное — как есть
    m.sent.clear()
    sw.tell(win("2"), "Новую сессию начать не вышло: OSError: [Errno 2] /usr/bin/claude", "claude", "", "journal", 0)
    assert len(m.sent) == 1 and "/usr/bin" not in m.sent[0][1] and "OSError" not in m.sent[0][1]   # без строк программ
    m.sent.clear()
    m.people.set_notify_level(2, notifylevel.key_of(win("2")), "muted")
    sw.tell(win("2"), line, "claude", "openrouter", "limit", 429)
    sw.tell(win(""), line, "claude", "openrouter", "limit", 429)                # окно владельца — ему свой say
    sw.tell(win("1"), line, "claude", "openrouter", "limit", 429)
    assert m.sent == []
    m.people.set_notify_level(2, notifylevel.key_of(win("2")), "input")         # «вопросы и ошибки» — ошибка идёт
    sw.tell(win("2"), line, "claude", "openrouter", "limit", 429)
    assert [u for u, _, _ in m.sent] == [2]


def test_owner_say_is_unchanged_without_hook():
    said = []
    sw = fallback.Switcher(None, lambda: {}, "claude", say=said.append)
    sw.tell(win("2"), "строка", "claude", "openrouter", "limit", 429)
    assert said == ["строка"]
