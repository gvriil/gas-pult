"""Личные списки задач участника и админа (T550, «да» владельца 26.12): свой файл на человека, тот же код, что у
владельца; чужого не видно и не тронуть (и прямым запросом по номеру); «Поручения», доска и запуск — владельцу."""
import json
import stat

from test_easy_login import OWNER, dirs, guest_ready, req, web  # noqa: F401 — фикстуры и помощники того же сервера

from gas_pult import mytasks, sqlstore

A, B, ADM, VIEW = 7501, 7502, 7503, 7504


def setup(p):
    for uid, role in ((A, "member"), (B, "member"), (ADM, "admin"), (VIEW, "viewer")):
        p.people.add(uid, role, f"u{uid}")
        guest_ready(p, uid)
    return {u: p.auth.issue(u) for u in (OWNER, A, B, ADM, VIEW)}


def titles(base, tok):
    st, _, d = req(base, "/api/tasks", token=tok)
    assert st == 200, d
    return sorted(t["title"] for t in d["tasks"])


def test_each_person_has_own_list_and_owner_list_is_untouched(web):  # noqa: F811
    p, base = web
    tk = setup(p)
    mine = p.tasks.add({"title": "Дело владельца", "next": "сделать"}, by="owner")
    before = p.tasks.path.read_bytes() if p.tasks.path.exists() else b""
    before_list = p.tasks.list()
    for uid, name in ((A, "задача А"), (B, "задача Б"), (ADM, "задача админа")):
        st, _, d = req(base, "/api/tasks/add", {"title": name, "next": "шаг"}, tk[uid])
        assert st == 200 and d["title"] == name, d
    assert titles(base, tk[A]) == ["задача А"] and titles(base, tk[B]) == ["задача Б"]
    assert titles(base, tk[ADM]) == ["задача админа"]
    assert titles(base, tk[OWNER]) == ["Дело владельца"]                    # личных списков у владельца нет
    assert p.tasks.list() == before_list                                    # список владельца — как был
    assert (p.tasks.path.read_bytes() if p.tasks.path.exists() else b"") == before
    assert mine["id"] in {t["id"] for t in p.tasks.list()}


def test_foreign_task_ids_are_404_and_nothing_changes(web):  # noqa: F811
    p, base = web
    tk = setup(p)
    owner_t = p.tasks.add({"title": "Дело владельца", "next": "сделать"}, by="owner")
    b_t = req(base, "/api/tasks/add", {"title": "Б", "next": "шаг"}, tk[B])[2]
    snap_owner, snap_b = json.dumps(p.tasks.list(), sort_keys=True), json.dumps(
        mytasks.book(p.cfg.data, B).list(), sort_keys=True)
    for foreign in (owner_t["id"], b_t["id"]):                              # прямой запрос по номеру
        assert req(base, "/api/tasks/update", {"id": foreign, "title": "взлом"}, tk[A])[0] == 404
        assert req(base, "/api/tasks/update", {"id": foreign, "status": "done"}, tk[A])[0] == 404
        assert req(base, "/api/tasks/remove", {"id": foreign}, tk[A])[0] == 404
    assert json.dumps(p.tasks.list(), sort_keys=True) == snap_owner         # владелец не изменился
    assert json.dumps(mytasks.book(p.cfg.data, B).list(), sort_keys=True) == snap_b
    assert req(base, "/api/tasks/update", {"id": b_t["id"], "title": "Б2"}, tk[B])[0] == 200   # своё — можно
    assert req(base, "/api/tasks/remove", {"id": b_t["id"]}, tk[B])[0] == 200
    assert titles(base, tk[B]) == []


def test_uid_comes_from_session_not_from_request(web):  # noqa: F811
    p, base = web
    tk = setup(p)
    req(base, "/api/tasks/add", {"title": "Б", "next": "шаг"}, tk[B])
    st, _, d = req(base, f"/api/tasks?uid={B}&user={B}", token=tk[A])
    assert st == 200 and d["tasks"] == []                                   # чужой uid в запросе ничего не даёт
    req(base, "/api/tasks/add", {"title": "А", "next": "шаг", "uid": B, "by": "owner", "list": "owner"}, tk[A])
    assert titles(base, tk[B]) == ["Б"] and titles(base, tk[A]) == ["А"] and titles(base, tk[OWNER]) == []


def test_owner_only_parts_stay_closed_to_people(web):  # noqa: F811
    p, base = web
    tk = setup(p)
    for uid in (A, ADM):
        for path in ("/api/tracks", "/api/board", "/api/deadlines", "/api/attention", "/api/overview"):
            assert req(base, path, token=tk[uid])[0] == 403, path
        for path in ("/api/tasks/run", "/api/tracks/act", "/api/attention/snooze"):
            assert req(base, path, {"id": "x"}, tk[uid])[0] == 403, path
    t = req(base, "/api/tasks/add", {"title": "А", "next": "шаг"}, tk[A])[2]
    for bad in ({"kind": "command", "cmd": "ls", "title": "x", "next": "y"},
                {"title": "x", "next": "y", "cmd": "ls"}):
        assert req(base, "/api/tasks/add", bad, tk[A])[0] == 400            # команды — владельцу
    assert req(base, "/api/tasks/update", {"id": t["id"], "act": "take", "who": "я"}, tk[A])[0] == 400
    for k in ("chat", "sid", "team_to", "remind_at", "src"):                # чаты владельца и рассылки — нет
        d = req(base, "/api/tasks/update", {"id": t["id"], k: "x" * 5}, tk[A])[2]
        assert not d.get(k), k


def test_viewer_and_anonymous_are_refused(web):  # noqa: F811
    p, base = web
    tk = setup(p)
    assert req(base, "/api/tasks", token=tk[VIEW])[0] == 403
    assert req(base, "/api/tasks/add", {"title": "x", "next": "y"}, tk[VIEW])[0] == 403
    assert req(base, "/api/tasks")[0] == 401


def test_files_private_and_survive_removal_and_backup(web, tmp_path):  # noqa: F811
    p, base = web
    tk = setup(p)
    req(base, "/api/tasks/add", {"title": "Б", "next": "шаг"}, tk[B])
    d = p.cfg.data / "tasks"
    assert stat.S_IMODE(d.stat().st_mode) == 0o700
    f = d / f"{B}.json"
    assert f.is_file() and stat.S_IMODE(f.stat().st_mode) == 0o600
    assert not (p.cfg.data / "tasks.json").exists() or B not in str((p.cfg.data / "tasks.json").read_text())
    p.people.remove(B)                                                      # человека отключили — список остаётся
    assert f.is_file() and json.loads(f.read_text())[0]["title"] == "Б"
    assert [x.name for x in mytasks.files(p.cfg.data)] == [f.name]          # попадает в копию и проверку хранилища
    dest = sqlstore.backup(p.cfg.data, force=True)
    assert (dest / "tasks" / f.name).read_text() == f.read_text()
    assert sqlstore.status(p.cfg.data).get("personal_tasks", {}).get("files", 1) == 1


def test_bad_key_refused():
    for bad in (None, "", "../x", "a/b", "x" * 50):
        try:
            mytasks.key(bad)
        except PermissionError:
            continue
        raise AssertionError(bad)


def test_header_counts_are_personal(web):  # noqa: F811
    p, base = web
    tk = setup(p)
    p.tasks.add({"title": "Дело владельца", "next": "сделать"}, by="owner")
    for _ in range(2):
        req(base, "/api/tasks/add", {"title": "А", "next": "шаг"}, tk[A])
    count = lambda tok: (req(base, "/api/sessions", token=tok)[2].get("tasks") or {}).get("open")  # noqa: E731
    assert count(tk[OWNER]) == 1 and count(tk[A]) == 2 and count(tk[B]) == 0 and count(tk[ADM]) == 0
    assert req(base, "/api/sessions", token=tk[VIEW])[2].get("tasks") is None      # наблюдателю счётчика нет


def test_ui_shows_button_to_people_and_skips_tracks():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
    html, js = (root / "index.html").read_text("utf-8"), (root / "js" / "tasks.js").read_text("utf-8")
    assert "b.hidden = !PERS() || SIM.on;" in html and 'sb.hidden = !PERS() || !SIM.on;' in html
    assert 'if (meta?.role === "owner") api("/api/tracks")' in js                  # «Поручения» — только владельцу

def test_inbox_make_task_goes_to_personal_list(web, monkeypatch):  # noqa: F811
    from gas_pult import inbox
    p, base = web
    tk = setup(p)
    row = {"id": "mail:a:9", "svc": "mail", "chat": "a:9", "from": "Магазин", "ts": 5.0, "line": "Счёт", "reply": True}
    monkeypatch.setattr(inbox, "cached", lambda now=None: ([dict(row)], []))
    before = p.tasks.list()
    st, _, t = req(base, "/api/inbox/task", {"id": "mail:a:9"}, tk[A])
    assert st == 200 and t["src"] == "mail:a:9" and t["by"] == "member"
    assert req(base, "/api/inbox/task", {"id": "mail:a:9"}, tk[A])[2].get("dup") is True       # второй раз — та же
    assert titles(base, tk[A]) == [t["title"]] and titles(base, tk[B]) == [] and p.tasks.list() == before
    assert req(base, "/api/inbox/task", {"id": "mail:a:9"}, tk[VIEW])[0] == 403
