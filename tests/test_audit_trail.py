"""Журнал подтверждений (пилот, Н9): в ``chat-events.jsonl`` у «Да» / «Нет» черновика, ответа на вопрос агента и
решения по задаче — что (id, сервис, действие, вопрос коротко), кто (uid), где (space), откуда (via) и итог (res).
Содержимого письма и параметров черновика в журнале нет. Все id — выдуманные."""

import json

from test_drafts import CONF, put, three  # noqa: F401
from test_tenant_testers import OWNER, TESTER, call, world  # noqa: F401

from gas_pult import chatlog, humanize
from gas_pult.botparts import asks, windows

ASK = {"kind": "question", "title_ru": "Отправить счёт клиенту? " + "x" * 300,
       "options": [{"key": "yes", "label_ru": "Да, отправить", "send": {"n": "1"}},
                   {"key": "no", "label_ru": "Нет", "send": {"key": "Escape"}}]}


def events(w, ev):
    f = w["p"].cfg.data / "chat-events.jsonl"
    lines = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    return [r for r in map(json.loads, lines) if r["ev"] == ev]


def test_draft_yes_no_who_where_what(three):  # noqa: F811
    w, _own, ids = three
    code, _ = call(w, "/api/drafts/yes", {"svc": "moysklad", "id": ids["demo"]}, who=TESTER)
    assert code == 200
    code, d = call(w, "/api/drafts/no", {"svc": "moysklad", "id": ids["owner"]}, who=OWNER)
    assert code == 200 and d == {"ok": True}, d                  # ответ API прежний: действие — только в журнал
    yes, = events(w, "draft_yes")
    assert yes["mid"] == ids["demo"] and yes["svc"] == "moysklad" and yes["act"] == "create_order"
    assert yes["uid"] == TESTER and yes["space"] == "demo" and yes["via"] == "browser" and yes["res"] == "granted"
    no, = events(w, "draft_no")
    assert no["mid"] == ids["owner"] and no["uid"] == OWNER and no["act"] == "create_order"
    assert no["res"] == "rejected" and "space" not in no                 # владелец — без пространства
    raw = (w["p"].cfg.data / "chat-events.jsonl").read_text(encoding="utf-8")
    assert "Заказ" not in raw and '"sum"' not in raw                    # ни описания, ни параметров черновика


def test_draft_check_logged_with_id(three, tmp_path):  # noqa: F811
    w, _own, ids = three
    call(w, "/api/drafts/yes", {"svc": "moysklad", "id": ids["demo"]}, who=TESTER)
    from test_drafts import space_token
    tok = space_token(w, "demo", tmp_path).read_text()
    import urllib.request
    for _ in range(2):                                                    # второй раз «Да» уже забрано
        req = urllib.request.Request(w["base"] + "/api/drafts/check", json.dumps(
            {"svc": "moysklad", "id": ids["demo"], "digest": "0" * 16}).encode(),
            {"Content-Type": "application/json", "X-GP-Space-Token": tok})
        urllib.request.urlopen(req).read()
    ck = events(w, "draft_check")
    assert [x["mid"] for x in ck] == [ids["demo"]] * 2
    assert all(x["space"] == "demo" and x["via"] == "connector" and x["res"] == "denied" for x in ck)


def test_pick_in_chat(world, monkeypatch):  # noqa: F811
    w = world
    monkeypatch.setattr(humanize, "parse", lambda *a, **k: ASK)
    code, d = call(w, "/api/select", {"w": w["owner_w"], "n": "1"}, who=OWNER)
    assert code == 400 and not events(w, "pick"), d                   # пункт не нажался — ответа в журнале нет
    monkeypatch.setattr(w["p"], "select", lambda *a, **k: ["ok"])
    code, d = call(w, "/api/select", {"w": w["owner_w"], "n": "1"}, who=OWNER)
    assert code == 200, d
    p, = events(w, "pick")
    assert p["w"] == w["owner_w"] and p["n"] == "1" and p["res"] == "yes" and p["opt"] == "Да, отправить"
    assert p["q"].startswith("Отправить счёт клиенту?") and len(p["q"]) == chatlog.Q_MAX
    assert p["uid"] == OWNER and p["via"] == "browser" and p["kind"] == "question" and "dev" in p


def test_decision_answer(world):  # noqa: F811
    w = world
    code, t = call(w, "/api/tasks/add", {"title": "Согласовать скидку", "kind": "decision",
                                              "next": "Ответить", "question": "Дать скидку 5%?",
                                              "options": ["Да", "Нет"]}, who=OWNER)
    assert code == 200, t
    tid = t["id"]
    code, _ = call(w, "/api/tasks/update", {"id": tid, "status": "done", "answer": "Да",
                                            "answer_at": "2030-01-01 10:00"}, who=OWNER)
    assert code == 200
    d, = events(w, "decision")
    assert d["mid"] == tid and d["res"] == "Да" and d["status"] == "done" and d["kind"] == "decision"
    assert d["uid"] == OWNER and d["via"] == "browser"
    call(w, "/api/tasks/update", {"id": tid, "title": "Скидка 5%"}, who=OWNER)   # правка без ответа — не решение
    assert len(events(w, "decision")) == 1


class FakeTmux:
    def screen(self, wid, n):
        return ""

    def window(self, wid):
        return {"id": wid, "space": "demo"}


class FakeBot(asks.AsksPart):                                           # чтение просьбы — настоящее
    def __init__(self, tmp_path):
        self.tmux, self.events, self.got = FakeTmux(), chatlog.Log(tmp_path / "chat-events.jsonl"), []

    def product(self, ev, uid, via=""):
        self.got.append((ev, uid, via))


def bot_pick():
    return next(v for v in vars(windows).values()
                if isinstance(v, type) and "product_pick" in vars(v)).product_pick


def test_pick_in_bot(tmp_path, monkeypatch):
    monkeypatch.setattr(humanize, "parse", lambda *a, **k: ASK)
    b = FakeBot(tmp_path)
    b.funnel = object()
    bot_pick()(b, 4242, "@9", key="Escape")
    bot_pick()(b, 4242, "@9", key="Down")                               # стрелка — не ответ
    r, = [json.loads(x) for x in (tmp_path / "chat-events.jsonl").read_text().splitlines()]
    assert r["ev"] == "pick" and r["uid"] == 4242 and r["via"] == "bot" and r["space"] == "demo"
    assert r["key"] == "Escape" and r["res"] == "no" and r["opt"] == "Нет"
    assert b.got == [("no", 4242, "bot")]


def test_pick_fields_empty():
    assert chatlog.pick_fields(None, n="1") == {}
    assert chatlog.pick_fields(ASK, n="7") == {"q": ASK["title_ru"][:chatlog.Q_MAX], "kind": "question"}
