"""Контракт переноса ядра задач (#1020, этап A): решения D1–D14 на выдуманных данных.

Тест без метки — поведение, которое уже соблюдается (#661 на текущем main). ``xfail(strict=True)`` — пробел между
#661 и постановкой #1020: строгая метка заставит снять её в том PR, который закроет пробел. Боевых данных нет."""

import json
import sqlite3

import pytest

from gas_pult import taskcore as tc

NOW = 1_800_000_000.0
GAP = pytest.mark.xfail(strict=True, reason="пробел #661 → #1020, см. docs/TASK_CORE_CONTRACT.md")


def task(i="a1", **kw):
    return {"id": i, "title": "Проверить прайс", "next": "открыть таблицу", "kind": "check", "status": "todo",
            "by": "owner", "created": NOW, **kw}


def track(i="T1", to="Иван Петров", state="передана", **kw):
    return {"id": i, "what": "Сверить цены", "to": to, "watch": "", "pr": "", "window": "", "state": state,
            "created": "2027-01-15 10:00", "updated": "2027-01-15 10:05", "seen": 0,
            "log": [{"at": "2027-01-15 10:00", "state": "передана", "note": "", "by": "track"},
                    {"at": "2027-01-15 10:05", "state": state, "note": "", "by": "track"}], **kw}


def con(tasks=()):
    c = sqlite3.connect(":memory:", isolation_level=None)
    c.execute("CREATE TABLE kv (collection TEXT NOT NULL, key TEXT NOT NULL, json TEXT NOT NULL, "
              "updated INTEGER NOT NULL, PRIMARY KEY (collection, key)) WITHOUT ROWID")
    for t in tasks:
        c.execute("INSERT INTO kv VALUES ('tasks.json', ?, ?, 1)", (t["id"], json.dumps(t, ensure_ascii=False)))
    return c


def one(tasks=(), tracks=(), **kw):
    """Перенос в виде плана: {id: запись}."""
    return {r["id"]: r for r in tc.plan(list(tasks), list(tracks), **kw)["records"]}


# ---------- D1: важность и срочность раздельно ----------

def test_d1_urgent_and_important_are_kept_apart_in_the_record():
    r = one([task(urgent=True, important=False)])["t-a1"]
    assert (r["urgent"], r["important"]) == (True, False)


def test_d1_priority_is_still_derived_and_legacy_keeps_both_values():
    r = one([task(urgent=True, important=False)])["t-a1"]
    assert r["priority"] == "now" and r["legacy"]["rec"]["urgent"] is True and r["legacy"]["rec"]["important"] is False


# ---------- D2: готовое не открывается заново, приёмка не выдумывается ----------

def test_d2_done_track_stays_done_and_gets_no_acceptance():
    r = one(tracks=[track(state="готово")])["r-T1"]
    assert r["status"] == "done" and r["track"]["state"] == "готово"
    assert not r.get("accepted_by") and not r.get("accept_at")          # «принято» никто не отмечал


def test_d2_ambiguous_done_is_marked_for_review():
    r = one(tracks=[track(state="готово")])["r-T1"]
    assert r.get("review") == "done_unconfirmed"                        # «готово» у track — не приёмка


# ---------- D3: неизвестный постановщик остаётся неизвестным ----------

def test_d3_unknown_author_is_not_replaced_by_owner():
    r = one(tracks=[track()])["r-T1"]
    assert r["by"] is None
    t = one([task(team_to="t:1", text="сломалось")])["t-a1"]
    assert t["by"] is None


# ---------- D4: ответ, решение и ошибка — разные состояния ----------

def test_d4_wait_reasons_are_distinct():
    rs = one(tracks=[track("A", state="ответ_получен"), track("B", state="нужно_решение"),
                     track("C", state="провал")])
    assert len({rs[f"r-{k}"].get("wait_reason") for k in "ABC"}) == 3


# ---------- D5: старые отчёты об ошибках — в закрытом разделе владельца ----------

def test_d5_error_report_without_sender_space_is_owner_only():
    r = one([task(team_to="t:1", text="x")])["t-a1"]
    assert r["space"] == "" and r["source"]["kind"] == "error_report"
    assert tc.visible(r, {"role": "owner"})
    assert not tc.visible(r, {"role": "member", "space": "client", "person": "p-x"})


# ---------- D6: неоднозначный адресат — в «Разобрать», контакт не создаётся ----------

def test_d6_ambiguous_assignee_goes_to_sort_and_creates_no_person():
    pl = tc.plan([], [track(to="Иван / Пётр")])
    r = pl["records"][0]
    assert r["assignee"] is None and r["segment"] == "sort"
    assert not [p for p in pl["persons"] if p["kind"] in ("contact", "member")]


# ---------- D7: «Готово» у поручения с приёмкой — «На проверке» ----------

@GAP
def test_d7_done_with_acceptance_goes_to_review_first():
    r = tc.new_assignment("Смета", assignee="p-ivan", done_when="смета в PDF")
    assert tc.finish(r, proof="смета.pdf")["status"] == "review"       # закрывает уполномоченный принимающий


# ---------- D14: проект необязателен ----------

def test_d14_human_order_without_project_is_still_an_order():
    pl = tc.plan([task(by="owner")], [], members=[{"uid": "1", "name": "Иван Петров"}])
    assert pl["records"][0]["segment"] == "orders"                      # сейчас — «Разобрать» из-за пустого проекта


def test_d14_report_shows_all_three_variants():
    rep = tc.plan([task()], [track()])["report"]
    assert {"views_by_window", "views_any_project"} <= set(rep)         # строгий проект / по окну / необязателен


# ---------- кто поручил и кто исполняет: человеческое поручение через агента ----------

def test_origin_human_order_executed_by_agent_stays_human():
    r = one(tracks=[track(to="окно gas-pult-2", window="gas-pult-1", by="владелец")])["r-T1"]
    assert r["origin"] == "human" and r["segment"] == "orders"          # исполняет агент, но поручил человек


def test_agent_task_is_system_not_orders():
    pl = tc.plan([task(by="gas-pult-1", chat="w", proj="gas-pult")], [])
    assert pl["records"][0]["segment"] == "system"


def test_d14_agent_task_without_project_is_system_not_sort():
    pl = tc.plan([task(by="gas-pult-1", chat="w")], [])
    assert pl["records"][0]["segment"] == "system"                      # сейчас пустой проект уводит её в «Разобрать»


# ---------- тёзки и постоянный ID ----------

def test_namesakes_with_different_login_get_different_ids():
    members = [{"uid": "100", "name": "Иван Петров"}, {"uid": "200", "name": "Иван Петров"}]
    book = tc.PersonBook(members)
    assert len({p["id"] for p in book.items.values() if p["kind"] == "member"}) == 2


@GAP
def test_namesakes_in_tracks_with_different_telegram_chats_are_not_merged():
    pl = tc.plan([], [track("A", to="Иван Петров", watch="tg:111"), track("B", to="Иван Петров", watch="tg:222")])
    a, b = (r["assignee"] for r in pl["records"])
    assert a and b and a != b                                           # сейчас id = вид + имя


@GAP
def test_same_name_in_two_spaces_gets_two_ids():
    a = tc.PersonBook(space="a").ref("Иван Петров", "contact")
    b = tc.PersonBook(space="b").ref("Иван Петров", "contact")
    assert a != b


@GAP
def test_permanent_id_includes_space_source_and_old_id():
    r = tc.plan([task("x1")], [], space="demo")["records"][0]
    assert r["id"] != "t-x1" and r["source"]["ext"] == "demo:task:x1"   # «пространство + источник + старый ID»


# ---------- повторный импорт, конфликты, откат ----------

def test_second_import_adds_nothing():
    c, tasks, tracks = con(), [task()], [track()]
    pl = tc.plan(tasks, tracks)
    assert tc.apply(c, pl, "b1")["assignments"] == 2
    n = tc.apply(c, pl, "b2")
    assert n["assignments"] == 0 and n["skipped"] == 2 and tc.verify(c, tasks, tracks) == []


@GAP
def test_event_arriving_during_transition_is_not_lost():
    c = con()
    t1 = track(state="передана")
    tc.apply(c, tc.plan([], [t1]), "b1")
    t2 = {**t1, "state": "принята", "updated": "2027-01-15 11:00",
          "log": t1["log"] + [{"at": "2027-01-15 11:00", "state": "принята", "note": "", "by": "x"}]}
    tc.apply(c, tc.plan([], [t2]), "b2")
    assert c.execute("SELECT status FROM assignments WHERE id='r-T1'").fetchone()[0] == "doing"


def test_same_title_is_not_merged_without_evidence():
    rs = one([task("a")], [track("T1"), track("T2")])
    assert len(rs) == 3                                                 # одинаковый текст — не доказательство дубля


def test_duplicate_id_in_one_list_is_refused():
    with pytest.raises(ValueError):
        tc.plan([task("a"), task("a")], [])


def test_rollback_restores_state_and_keeps_other_batches():
    c, tasks, tracks = con([task("old")]), [task("n1")], [track()]
    tc.ensure(c)
    tc.apply(c, tc.plan([task("old")], []), "keep")
    before = tc.fingerprint(c)
    tc.apply(c, tc.plan(tasks, tracks), "try")
    assert tc.rollback(c, "try")["assignments"] == 2
    assert c.execute("SELECT count(*) FROM assignments").fetchone()[0] == 1       # партия «keep» цела
    assert tc.fingerprint(c) == before


# ---------- происхождение и исполнитель — два разных поля ----------

def test_origin_and_executor_are_separate_fields():
    rs = one([task("o", by="owner"), task("g", by="gas-pult-1", chat="w"), task("e", team_to="t:1")],
             [track("H", to="Иван Петров", watch="tg:1"), track("U", to="окно gas-pult-2")])
    assert [rs[k]["origin"] for k in ("t-o", "t-g", "t-e", "r-H", "r-U")] == ["human", "system", "system",
                                                                              "unknown", "unknown"]
    assert rs["r-H"]["executor"] == "contact" and rs["r-U"]["executor"] == "agent"     # кто исполняет — вид человека
    assert rs["r-U"]["by"] is None                                                      # D3: владельца не подставляем


def test_unknown_origin_with_agent_executor_stays_in_system_view():
    pl = tc.plan([], [track(to="окно gas-pult-2")])
    assert pl["records"][0]["origin"] == "unknown" and pl["records"][0]["segment"] == "system"
