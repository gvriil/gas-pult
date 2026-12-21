"""Ядро задач (T129, шаг 1): модель, пробный перенос на копии, «ничего не потеряно», откат, видимость.

Данные — выдуманные."""

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from gas_pult import taskcore as tc

NOW = 1_800_000_000.0


def task(i="a1", **kw):
    return {"id": i, "title": "Проверить прайс", "next": "открыть таблицу", "kind": "check", "status": "todo",
            "by": "gas-pult-1", "created": NOW, "link": "https://example.test/x", **kw}


def track(i="T1", state="передана", **kw):
    return {"id": i, "what": "Сверить цены", "to": "окно gas-pult-2", "watch": "", "pr": "", "window": "gas-pult-1",
            "created": "2027-01-15 10:00", "updated": "2027-01-15 10:05", "state": state, "seen": 0,
            "log": [{"at": "2027-01-15 10:00", "state": "передана", "note": "", "by": "track"},
                    {"at": "2027-01-15 10:05", "state": state, "note": "ок", "by": "gas-pult-2"}], **kw}


def book():
    return tc.PersonBook()


def db(tasks=(), members=()):
    con = sqlite3.connect(":memory:", isolation_level=None)
    con.execute("CREATE TABLE kv (collection TEXT NOT NULL, key TEXT NOT NULL, json TEXT NOT NULL, "
                "updated INTEGER NOT NULL, PRIMARY KEY (collection, key)) WITHOUT ROWID")
    for t in tasks:
        con.execute("INSERT INTO kv VALUES ('tasks.json', ?, ?, 1)", (t["id"], json.dumps(t, ensure_ascii=False)))
    for k, m in members:
        con.execute("INSERT INTO kv VALUES ('people.json', ?, ?, 1)", (k, json.dumps(m, ensure_ascii=False)))
    return con


# ---------- модель ----------

def test_priority_one_value_from_two_old_ones():
    p = tc.priority_of
    assert (p(True, True), p(True, False), p(True, None)) == ("now", "now", "now")
    assert (p(False, True), p(None, True)) == ("week", "week")
    assert (p(False, False), p(None, False)) == ("later", "later")
    assert p(None, None) is None


def test_task_waiting_is_ball_with_owner_and_history_is_kept():
    r, ev = tc.from_task(task(status="waiting", urgent=True, important=False, team_to="t:1", device="Телефон",
                              text="не грузится", proj="Магазин"), book())
    assert (r["status"], r["waiting_on"], r["assignee"], r["priority"]) == ("waiting", tc.OWNER, tc.OWNER, "now")
    assert r["source"]["kind"] == "error_report" and r["report"]["text"] == "не грузится" and r["project"] == "Магазин"
    assert r["id"] == "t-a1" and r["source"]["ext"] == "task:a1" and r["legacy"]["rec"]["urgent"] is True
    assert r["by"] is None                                    # отчёт писал человек из чата — автор не определён
    assert [e["kind"] for e in ev] == ["created"]
    r, ev = tc.from_task(task(status="done", done_at=NOW + 60), book())
    assert r["status"] == "done" and r["done_at"] == NOW + 60 and [e["new"] for e in ev] == ["", "done"]


def test_task_time_kinds_are_separate():
    r, _ = tc.from_task(task(due="2027-02-01", remind_at="2027-01-30T09:00", tz="Europe/Berlin"), book())
    assert (r["due"], r["remind_at"], r["defer_until"], r["tz"]) == ("2027-02-01", "2027-01-30T09:00", None,
                                                                    "Europe/Berlin")
    d = {**r, "defer_until": "2027-02-10"}
    assert tc.hidden_now(d, "2027-01-15") and tc.hidden_now({"defer_until": "2027-02-10"}, "2027-01-15")
    assert not tc.hidden_now(d, "2027-02-01")                                         # срок наступил — видно
    assert not tc.hidden_now({"defer_until": "2027-02-10", "due": "2027-01-10"}, "2027-01-15")   # просрочено — видно
    assert not tc.hidden_now({"defer_until": "2027-01-10"}, "2027-01-15") and not tc.hidden_now({}, "2027-01-15")


@pytest.mark.parametrize("state,status,ball", [
    ("передана", "new", False), ("принята", "doing", False), ("в_работе", "doing", False), ("готово", "done", False),
    ("закрыта", "done", False), ("ответ_получен", "waiting", True), ("нужно_решение", "waiting", True),
    ("провал", "waiting", True)])
def test_track_states(state, status, ball):
    r, ev = tc.from_track(track(state=state), book())
    assert r["status"] == status and (r["waiting_on"] == tc.OWNER) is ball
    assert r["track"]["state"] == state and r["by"] is None and r["id"] == "r-T1"
    assert [e["kind"] for e in ev] == ["created", "status"] and ev[1]["new"] == state and ev[1]["old"] == "передана"


def test_track_keeps_what_track_watch_needs():
    r, _ = tc.from_track(track(pr="owner/repo#5", watch="tg:1", prstate="open"), book())
    assert r["track"] == {"watch": "tg:1", "pr": "owner/repo#5", "window": "gas-pult-1", "prstate": "open",
                          "seen": 0, "state": "передана"}
    assert r["source"]["link"] == "owner/repo#5"
    assert r["done_at"] is None and tc.from_track(track(state="готово"), book())[0]["done_at"] > 0


def test_people_kinds():
    g = tc.guess_person
    assert g("владелец")[0] == "owner" and g("Владелец и штаб")[0] == "owner"
    assert g("окно gas-pult-2") == ("agent", "gas-pult-2", False) and g("штаб")[0] == "agent"
    assert g("botsmith-site-c5") == ("agent", "botsmith-site-c5", False)
    assert g("Анна Иванова")[0] == "unknown"                                   # без доказательства — не контакт
    assert g("Анна Иванова", {"анна иванова"}) == ("contact", "Анна Иванова", False)
    assert g("Анна (Telegram)")[0] == "contact" and g("a.b@example.test")[0] == "contact"
    assert g("владелец → окно gas-pult-2")[:2] == ("agent", "gas-pult-2")        # после стрелки — получатель
    b = book()
    assert b.ref("продавец с доски объявлений") is None
    one = b.ref("окно gas-pult-2")
    assert b.ref("gas-pult-2") == one and b.ref("владелец") == tc.OWNER and b.ref("") is None


def test_members_from_panel_people():
    b = tc.PersonBook([{"uid": "42", "name": "Алексей", "role": "member"}])
    m = [p for p in b.items.values() if p["kind"] == "member"]
    assert len(m) == 1 and m[0]["uid"] == "42" and m[0]["name"] == "Алексей"


def test_quadrant_from_priority_and_due():
    q = tc.quadrant
    assert q({"priority": "now"}, "2027-01-01") == 1 and q({"priority": "week"}, "2027-01-01") == 2
    assert q({"priority": "later", "due": "2026-12-31"}, "2027-01-01") == 3          # срок прошёл — срочно
    assert q({"priority": "later"}, "2027-01-01") == 4 and q({}, "2027-01-01") == 0


# ---------- перенос ----------

def sample():
    tasks = [task("a1"), task("a2", status="waiting", urgent=True, important=True), task("a3", status="done",
             done_at=NOW + 1, due="2027-02-01"), task("a4", team_to="t:9", proj="П", by="owner")]
    tracks = [track("T1"), track("T2", "готово", to="Анна Иванова"), track("T3", "ответ_получен", to="владелец")]
    return tasks, tracks


def test_plan_is_pure_and_deterministic():
    tasks, tracks = sample()
    snap = json.dumps([tasks, tracks], sort_keys=True)
    a, b = tc.plan(tasks, tracks), tc.plan(tasks, tracks)
    assert json.dumps([tasks, tracks], sort_keys=True) == snap                       # исходные данные не тронуты
    assert [r["id"] for r in a["records"]] == [r["id"] for r in b["records"]]
    assert [r["id"] for r in a["records"]] == ["t-a1", "t-a2", "t-a3", "t-a4", "r-T1", "r-T2", "r-T3"]
    rep = a["report"]
    assert rep["source"] == {"tasks": 4, "tasks_open": 3, "tracks": 3, "tracks_open": 3, "log_entries": 6}
    assert rep["target"]["assignments"] == 7 and rep["by_status"]["waiting"] == 2
    assert {d["id"]: d["count"] for d in rep["disputed"]} == {"D1": 0, "D2": 1, "D3": 3, "D4": 1, "D5": 1, "D6": 1}
    assert rep["legacy_only"] == {"task": {}, "track": {}}
    with pytest.raises(ValueError, match="повторяющийся"):
        tc.plan([task("a1"), task("a1")], [])


def test_unknown_field_is_reported_and_kept_in_legacy():
    t = task("a1", wild_field=5)
    pl = tc.plan([t], [])
    assert pl["report"]["legacy_only"]["task"] == {"wild_field": 1}
    assert pl["records"][0]["legacy"]["rec"]["wild_field"] == 5


def test_apply_verify_rollback_lossless():
    tasks, tracks = sample()
    con = db(tasks)
    before = tc.fingerprint(con)
    pl = tc.plan(tasks, tracks)
    n = tc.apply(con, pl, "b1")
    assert n["assignments"] == 7 and n["skipped"] == 0 and n["events"] == sum(len(v) for v in pl["events"].values())
    assert tc.verify(con, tasks, tracks, "b1") == []
    assert tc.apply(con, pl, "b2") == {"assignments": 0, "persons": 0, "events": 0, "skipped": 7}  # без дублей
    assert tc.fingerprint(con) == before                                             # старые данные не тронуты
    assert tc.rollback(con, "b1")["assignments"] == 7
    left = [con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ("assignments", "assignment_events", "persons")]
    assert left == [0, 0, 0] and tc.fingerprint(con) == before


def test_verify_catches_loss_and_change():
    tasks, tracks = sample()
    con = db(tasks)
    tc.apply(con, tc.plan(tasks, tracks), "b1")
    con.execute("DELETE FROM assignments WHERE id = 't-a2'")
    assert any("потеряна запись task:a2" in p for p in tc.verify(con, tasks, tracks)), "потеря не замечена"
    con = db(tasks)
    tc.apply(con, tc.plan(tasks, tracks), "b1")
    changed = [{**tasks[0], "title": "Другое"}, *tasks[1:]]
    assert any("не совпадает" in p for p in tc.verify(con, changed, tracks))
    con.execute("UPDATE assignments SET status = 'hidden' WHERE id = 'r-T1'")
    assert any("недопустимый статус" in p for p in tc.verify(con, tasks, tracks))


def test_events_are_append_only_but_batch_can_be_rolled_back():
    con = db()
    tc.ensure(con)
    con.execute("INSERT INTO assignment_events (assignment_id, at, kind) VALUES ('x', 1, 'comment')")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        con.execute("UPDATE assignment_events SET note = 'правка'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        con.execute("DELETE FROM assignment_events")
    con.execute("INSERT INTO assignment_events (assignment_id, at, kind, batch) VALUES ('y', 1, 'created', 'b')")
    assert tc.rollback(con, "b")["assignment_events"] == 1
    assert con.execute("SELECT count(*) FROM assignment_events").fetchone()[0] == 1


# ---------- видимость и изоляция ----------

def test_visibility_default_is_closed():
    own = {"id": "1", "space": "", "assignee": tc.OWNER, "waiting_on": None, "title": "Свои", "card": {"cmd": "ls"},
           "legacy": {"rec": {"text": "секрет"}}, "report": {"team_to": "t:1"}}
    shared = {**own, "id": "2", "space": "s-guest", "title": "Для гостя"}
    mine = {**own, "id": "3", "assignee": "p-guest"}
    waits = {**own, "id": "4", "waiting_on": "p-guest"}
    recs = [own, shared, mine, waits]
    ids = lambda v: [r["id"] for r in tc.view_for(recs, v)]  # noqa: E731
    assert ids(tc.OWNER_VIEW) == ["1", "2", "3", "4"]
    guest = {"role": "focus", "space": "s-guest", "person": "p-guest"}
    assert ids(guest) == ["2", "3", "4"]
    assert ids({"role": "focus", "space": "s-other", "person": ""}) == []
    assert ids({"role": "focus", "space": "", "person": ""}) == []                    # без пространства — ничего
    assert ids({"role": "member", "space": "s-guest"}) == ["2"]
    assert ids({"role": "token", "space": "s-guest"}) == ["2"]
    assert ids({"role": "viewer", "space": "s-guest", "person": "p-guest"}) == []     # наблюдатель задач не видит
    assert ids({"role": "admin", "space": "s-guest", "person": "p-guest"}) == []      # админ — не владелец задач
    assert ids({}) == [] and ids({"role": "???"}) == []
    seen = tc.view_for(recs, guest)
    for r in seen:
        assert not ({"card", "legacy", "report", "source", "by"} & set(r)), "владельческие поля ушли человеку"


# ---------- ответ на поручение в чате (перенесено из «Моих поручений») ----------

Q = "Сравни цены двух поставщиков кофе"


def u(text, ts=NOW + 5):
    return {"role": "user", "text": text, "ts": ts}


def a(text, ts=NOW + 9):
    return {"role": "assistant", "text": text, "ts": ts}


def st(items, status="idle", now=NOW + 60):
    r = tc.reply_state({"text": Q, "at": NOW}, items, status, now)
    return r["state"], r["answer"]


def test_reply_states_by_journal_and_window():
    assert st([]) == ("sent", "") and st([], now=NOW + 700) == ("lost", "")
    assert st([u(Q)], "busy") == ("work", "")
    assert st([u(Q), a("Читаю прайс")], "busy") == ("work", "")
    assert st([u(Q), a("Первый дешевле")]) == ("done", "Первый дешевле")
    assert st([u(Q), a("Кого выбираем?")]) == ("ask", "Кого выбираем?")
    assert st([u(Q)], "dialog") == ("ask", "")


def test_reply_belongs_to_this_order_only():
    items = [u("старое"), a("старый ответ"), u(Q), a("Первый дешевле"), u("а чай?"), a("Чай не сравнивал")]
    assert st(items) == ("done", "Первый дешевле") and st(items, "busy") == ("done", "Первый дешевле")
    assert st([u(Q, NOW - 9000), a("давний ответ", NOW - 8990)]) == ("sent", "")
    assert st([u("  сравни ЦЕНЫ двух  поставщиков кофе\nФайл", "2027-01-15T08:00:05Z"), a("ок")]) == ("done", "ок")


# ---------- пробный прогон на копии ----------

def make_copy(tmp_path, tasks, tracks, members=()):
    con = db(tasks, members)
    path = tmp_path / "copy.sqlite3"
    out = sqlite3.connect(path)
    con.backup(out)
    out.close()
    (tmp_path / "tracks.json").write_text(json.dumps({"next": 9, "tasks": tracks}, ensure_ascii=False))
    return str(path), str(tmp_path / "tracks.json")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def test_trial_on_copy_leaves_copy_untouched(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "live"))
    tasks, tracks = sample()
    dbp, trp = make_copy(tmp_path, tasks, tracks, [("42", {"name": "Гость", "role": "member"})])
    before = (sha(dbp), sha(trp))
    rep = tc.trial(dbp, trp)
    assert (sha(dbp), sha(trp)) == before                                    # копия не изменилась ни на байт
    t = rep["trial"]
    assert t["problems"] == [] and t["restored"] and t["rerun_added"] == 0 and t["rerun_skipped"] == 7
    assert t["applied"]["assignments"] == 7 and t["rolled_back"]["assignments"] == 7
    assert t["new_tables"] == {"outreach": 0, "calendar_events": 0, "notes": 0}     # таблицы шага 1б — пустыми
    assert rep["target"]["persons"] >= 4                                      # владелец, участник, окна, контакт
    md = tc.markdown(rep)
    assert "пройдена" in md and "D1" in md and "Проверить прайс" not in md     # в таблице — числа, не тексты задач


def test_trial_refuses_live_files(tmp_path, monkeypatch, capsys):
    live = tmp_path / "live"
    live.mkdir()
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(live))
    tasks, tracks = sample()
    dbp, trp = make_copy(tmp_path, tasks, tracks)
    (live / "pult.sqlite3").write_bytes(Path(dbp).read_bytes())
    with pytest.raises(PermissionError, match="боевой"):
        tc.trial(str(live / "pult.sqlite3"), trp)
    link = tmp_path / "ln.sqlite3"
    link.symlink_to(live / "pult.sqlite3")                                  # ссылка на боевой файл — тоже отказ
    assert tc.main(["preview", "--db", str(link), "--tracks", trp]) == 2
    assert "боевой" in capsys.readouterr().err
    xdg = tmp_path / "state"
    (xdg / "tracks").mkdir(parents=True)
    (xdg / "tracks" / "tracks.json").write_bytes(Path(trp).read_bytes())
    monkeypatch.setenv("XDG_STATE_HOME", str(xdg))
    with pytest.raises(PermissionError):
        tc.trial(dbp, str(xdg / "tracks" / "tracks.json"))


def test_cli_writes_private_report(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "live"))
    tasks, tracks = sample()
    dbp, trp = make_copy(tmp_path, tasks, tracks)
    out = tmp_path / "r.md"
    assert tc.main(["preview", "--db", dbp, "--tracks", trp, "--out", str(out)]) == 0
    assert "Предпросмотр переноса" in out.read_text() and out.stat().st_mode & 0o777 == 0o600
    assert tc.main(["preview", "--db", dbp, "--tracks", trp, "--json", "--out", str(out)]) == 0
    assert json.loads(out.read_text())["trial"]["restored"] is True


# ---------- вид «Система»: отчёты об ошибках и задачи агентов — отдельно, без потерь ----------

def test_system_view_splits_agents_from_people_and_hides_nothing():
    tasks = [task("a1", by="gas-pult-1"), task("a2", team_to="t:1", by="bug"), task("a3", by="owner"),
             task("a4", by="gas-pult-1", status="waiting")]
    tracks = [track("T1", to="окно gas-pult-2"), track("T2", to="Анна Иванова"), track("T3", to="владелец")]
    tasks = [{**t, "proj": "п1"} for t in tasks]
    tracks[1]["watch"], tracks[2]["window"] = "tg:1", "gas-pult-1"
    pl = tc.plan(tasks, tracks, projects={"gas-pult"})
    kinds = {p["id"]: p["kind"] for p in pl["persons"]}
    got = {r["id"]: tc.view_of(r, kinds) for r in pl["records"]}
    assert got == {"t-a1": "system", "t-a2": "system", "t-a3": "orders", "t-a4": "system", "r-T1": "system",
                   "r-T2": "orders", "r-T3": "system"}       # D14: проект не нужен; track владельцу — задача агента
    v = pl["report"]["views"]
    assert sum(v[k]["all"] for k in tc.SEGMENTS) == len(pl["records"]) == 7              # ничего не пропало
    assert v["system"] == {"all": 4, "open": 4, "owner_ball": 1} and v["orders"]["all"] == 1       # t-a4 ждёт владельца
    rec = {r["id"]: r for r in pl["records"]}
    assert rec["t-a4"]["owner_action"] == "answer" and rec["r-T1"]["owner_action"] is None
    sysrec = [r for r in pl["records"] if got[r["id"]] == "system"]
    assert not tc.view_for(sysrec, {"role": "focus", "space": "s-1", "person": "p-guest"})   # человеку не видна
    assert len(tc.view_for(sysrec, tc.OWNER_VIEW)) == 5
    loose = pl["report"]["views_any_project"]
    assert (loose["orders"]["all"], loose["system"]["all"], loose["sort"]["all"]) == (2, 5, 0)
    trial = {"applied": {"assignments": 7, "persons": 1, "events": 1}, "new_tables": {}, "problems": [],
             "rerun_added": 0, "rerun_skipped": 7, "rolled_back": {}, "restored": True}
    assert "| Разобрать |" in tc.markdown({**pl["report"], "trial": trial})


def test_not_people_never_become_contacts_and_unclear_goes_to_sort():
    names = ["штаб (сам)", "штаб (отчёт)", "gas-pult-7f (карточка ~40 мин)", "gvriil/gas-pult", "штаб shtap-2030",
             "два субагента в окне gas-pult-1311", "штаб / окно gas-pult", "штаб, gas-pult", "штаб → gas-pult-p0"]
    tracks = [track(f"T{i}", to=n, window="") for i, n in enumerate(names)]
    tracks += [track("T50", to="окно tgi-9", window=""), track("T51", to="Кто-то, Ещё кто-то", window=""),
               track("T52", to="Пётр Петров", watch="tg:5", window=""), track("T53", to="Пётр Петров", window="")]
    pl = tc.plan([], tracks, projects={"tgi", "gas-pult"})
    assert [p["name"] for p in pl["persons"] if p["kind"] == "contact"] == ["Пётр Петров"]   # доказан перепиской
    rec = {r["id"]: r for r in pl["records"]}
    assert not any(rec[f"r-T{i}"]["segment"] == "orders" for i in range(len(names)))
    assert (rec["r-T50"]["segment"], rec["r-T50"]["project"]) == ("system", "tgi")
    assert rec["r-T51"]["assignee"] is None and rec["r-T51"]["sort_why"] == ["адресат"]
    assert rec["r-T53"]["assignee"] == rec["r-T52"]["assignee"] and not rec["r-T53"].get("sort_why")


def test_preview_report_has_no_names_and_names_file_is_private(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_DATA", str(tmp_path / "live"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    db_file, tr_file, names = tmp_path / "copy.sqlite3", tmp_path / "tracks.json", tmp_path / "names.tsv"
    mem, disk = db([task("a1")]), sqlite3.connect(db_file)
    mem.backup(disk)
    disk.close()
    tr_file.write_text(json.dumps({"tasks": [track("T1", to="Пётр Петров", watch="tg:5")]}), encoding="utf-8")
    rep = tc.trial(str(db_file), str(tr_file), names_out=str(names))
    assert "Петров" not in json.dumps(rep, ensure_ascii=False) and "Петров" not in tc.markdown(rep)
    assert "Пётр Петров" in names.read_text(encoding="utf-8") and names.stat().st_mode & 0o777 == 0o600
