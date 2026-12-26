"""«Требует действия» (#1020, срез 21.12): отклонения, вкладки и обзор недели на выдуманных данных."""

import time

from gas_pult import access, attention

NOW = time.mktime(time.strptime("2027-01-20 12:00", "%Y-%m-%d %H:%M"))
H = 3600


def ts(hours_ago: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW - hours_ago * H))


def task(i="a1", **kw):
    return {"id": i, "title": "Сверить смету", "status": "todo", "by": "owner", "created": NOW - 9 * 86400, **kw}


def trk(i="T1", to="Анна Иванова", state="передана", hours=1.0, **kw):
    return {"id": i, "what": "Прислать акт", "to": to, "state": state, "open": state != "закрыта",
            "created": ts(hours + 1), "updated": ts(hours), "window": "", "owner": False, **kw}


KNOWN = frozenset({"анна иванова", "пётр петров"})


def build(tasks=(), tracks=()):
    return attention.build(list(tasks), list(tracks), now=NOW, known=KNOWN)


def keys(lst):
    return [i["key"] for i in lst]


def test_overdue_and_due_today_come_first_then_no_reply():
    out = build([task("a", due="2027-01-18"), task("b", due="2027-01-20"), task("c", due="2027-02-01")],
                [trk("T1", hours=60), trk("T2", hours=5)])
    assert keys(out["deviations"]) == ["t:a", "t:b", "r:T1"]                # срок позже и свежий ответ — не отклонения
    assert [i["label"] for i in out["deviations"]] == ["Просрочено", "Срок сегодня", "Нет ответа"]
    assert out["counts"]["deviations"] == 3


def test_three_tabs_split_by_who_holds_the_ball():
    out = build([task("a", due="2027-02-01")],
                [trk("W", state="передана"), trk("P", state="принята"), trk("O", state="нужно_решение", owner=True,
                                                                           to="владелец")])
    assert keys(out["tabs"]["waiting"]) == ["r:W"] and keys(out["tabs"]["promised_to_me"]) == ["r:P"]
    assert sorted(keys(out["tabs"]["promised_by_me"])) == ["r:O", "t:a"]


def test_one_responsible_name_due_and_check_date_on_every_item():
    out = build([task("a", due="2027-01-18")], [trk("W", hours=60)])
    t, r = out["tabs"]["promised_by_me"][0], out["tabs"]["waiting"][0]
    assert (t["who"], t["who_kind"], t["due"], t["check"]) == ("владелец", "owner", "2027-01-18", "2027-01-18")
    assert (r["who"], r["who_kind"]) == ("Анна Иванова", "contact") and r["check"] == "2027-01-20"


def test_agents_are_counted_apart_and_never_fill_the_lists():
    agents = [trk(f"A{i}", to="окно gas-pult-2", state="в_работе", hours=100) for i in range(30)]
    out = build([], [*agents, trk("W", hours=60)])
    assert out["system"] == {"agent_open": 30, "agent_silent": 30, "owner_tasks_other": 0, "bugs_stale": 0}
    assert keys(out["deviations"]) == ["r:W"] and not out["tabs"]["promised_to_me"]


def test_agent_tasks_without_deadline_are_not_promises():
    out = build([task("a", by="gas-pult-1"), task("b", team_to="t:1", text="ошибка", by="x"),
                 task("c", by="gas-pult-1", due="2027-01-18")])
    assert out["system"]["owner_tasks_other"] == 2 and keys(out["tabs"]["promised_by_me"]) == ["t:c"]


def test_done_by_executor_is_not_closed_until_owner_accepts():
    out = build([], [trk("D", state="готово", hours=3), trk("C", state="закрыта", hours=3)])
    assert keys(out["tabs"]["promised_to_me"]) == ["r:D"] and out["deviations"][0]["label"] == "Примите результат"
    assert sorted(keys(out["week"]["done"])) == ["r:C", "r:D"]


def test_unknown_name_is_shown_as_is_without_guessing_a_contact():
    out = build([], [trk("U", to="Кто-то", hours=60)])
    assert out["tabs"]["waiting"][0]["who"] == "Кто-то" and out["tabs"]["waiting"][0]["who_kind"] == "unknown"


def test_week_review_lists_done_stuck_and_to_remind():
    out = build([task("a", due="2027-01-10"), task("z", status="done", done_at=NOW - 2 * 86400),
                 task("old", status="done", done_at=NOW - 20 * 86400)], [trk("W", hours=70)])
    assert keys(out["week"]["done"]) == ["t:z"]
    assert sorted(keys(out["week"]["stuck"])) == ["r:W", "t:a"] and keys(out["week"]["remind"]) == ["r:W"]


def test_draft_is_text_only_and_item_offers_four_actions():
    r = build([], [trk("W", hours=60, window="gas-pult-3")])["tabs"]["waiting"][0]
    assert r["draft"].startswith("Напоминаю: «Прислать акт»") and r["acts"] == ["done", "remind", "move", "chat"]


def test_empty_and_broken_input_do_not_fail():
    out = attention.build([{}, {"id": ""}], [{}, {"id": ""}], now=NOW)
    assert out["deviations"] == [] and out["counts"] == {"deviations": 0, "promised_by_me": 0, "promised_to_me": 0,
                                                         "waiting": 0}


def test_route_is_owner_only():
    assert "/api/attention" in access.OWNER_ONLY


def test_snooze_hides_until_day(tmp_path):
    """Отложенное поручение команды не показывается до назначенного дня (T398)."""
    p = tmp_path / "attention_snooze.json"
    attention.snooze(p, "t:k1", "2999-01-01")
    assert attention.snoozed(p).get("t:k1") == "2999-01-01"


def test_stale_bug_reports_are_counted_for_owner_t108():
    old = task("b1", by="bug", team_to="w:@5", updated=NOW - 4 * 86400, title="Ошибка: фото не уходит")
    fresh = task("b2", by="bug", team_to="w:@5", updated=NOW - 5 * H, title="Ошибка: другое")
    done = task("b3", by="bug", team_to="w:@5", status="done", done_at=NOW, updated=NOW - 9 * 86400)
    out = build([old, fresh, done])
    assert out["system"]["bugs_stale"] == 1 and out["system"]["owner_tasks_other"] == 2   # старый отчёт, свежий — нет
