"""Владелец 18.12: в карточке человека в «Людях» — от какого пользователя Ubuntu пульт запускает его окна tmux, и
переназначение («одному пользователю веб-панели — один пользователь Ubuntu с одним пространством»): выбор,
предпросмотр, перевод, журнал, «Вернуть как было». Окна при переводе не закрываются и не удаляются."""
import json
import os
from pathlib import Path

from test_tenant_testers import MEMBER, OWNER, TESTER, call, world  # noqa: F401

from gas_pult import adminlog, tenants

JS = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/people.js").read_text(encoding="utf-8")


def test_with_space_is_space_user():
    assert tenants.linux_user("demo-space", "owner") == {
        "name": "pult_t_demo_space", "via": "space", "space": "demo-space"}


def test_without_space_is_panel_user():
    assert tenants.linux_user(None, "owner") == {"name": "owner", "via": "panel"}
    assert tenants.linux_user("", "owner") == {"name": "owner", "via": "panel"}


def test_broken_space_name_is_not_guessed():
    assert tenants.linux_user("Bad Name", "owner") == {"name": "", "via": "space", "space": "Bad Name"}


def test_panel_user_is_process_user():
    import pwd
    assert tenants.panel_user() == pwd.getpwuid(os.geteuid()).pw_name


def test_card_shows_it_owner_changes_it():
    card = JS[JS.index("export function personSheet(p)"):]
    assert "...(owner || dev() ? [linuxRow(p, owner)] : [])," in card
    row = JS[JS.index("const linuxRow"):JS.index("const linuxWhere")]
    assert '"Пользователь Ubuntu: "' in row and "owner ? { run: () => linuxPick(p) } : { info: true }" in row
    assert 'label: "Вернуть как было: " + p.undo.name' in card                  # откат — в той же карточке


def sessions(w, who):
    return {s["id"] for s in call(w, "/api/sessions", who=who)[1]["sessions"]}


def test_choices_owner_only(world):  # noqa: F811
    w = world
    st, d = call(w, f"/api/people/linux?id={TESTER}", who=OWNER)
    assert st == 200, d
    assert d["current"] == {"name": "pult_t_demo", "via": "space", "space": "demo"}
    by = {c["slug"]: c for c in d["choices"]}
    assert set(by) == {"", "demo", "other"}
    assert by[""]["name"] == tenants.panel_user() and by[""]["people"] == ["Сотрудник"] and by[""]["why"] == ""
    assert by["other"]["name"] == "pult_t_other" and by["other"]["ready"] and by["other"]["why"] == ""
    for who in (MEMBER, TESTER):
        assert call(w, f"/api/people/linux?id={TESTER}", who=who)[0] == 403
        assert call(w, "/api/people/linux", {"id": TESTER, "slug": "other", "apply": True}, who=who)[0] == 403
    assert w["p"].people.tenant(TESTER) == "demo"


def test_preview_changes_nothing(world):  # noqa: F811
    w = world
    st, r = call(w, "/api/people/linux", {"id": TESTER, "slug": "other"}, who=OWNER)
    assert st == 200, r
    assert r["was"]["name"] == "pult_t_demo" and r["now"]["name"] == "pult_t_other" and not r["same"]
    assert r["gain"] == 1 and "applied" not in r and "people" in r and r["people"] == []
    assert w["p"].people.tenant(TESTER) == "demo"


def test_move_shows_new_windows_and_back(world):  # noqa: F811
    w = world
    assert w["other_w"] not in sessions(w, TESTER)
    st, r = call(w, "/api/people/linux", {"id": TESTER, "slug": "other", "apply": True}, who=OWNER)
    assert st == 200 and r["applied"], r
    assert w["p"].people.tenant(TESTER) == "other"
    me = next(x for x in r["people"] if x["id"] == TESTER)
    assert me["linux_user"]["name"] == "pult_t_other"
    assert w["other_w"] in sessions(w, TESTER)                        # сразу, со следующего запроса
    assert w["other_w"] in sessions(w, OWNER) and w["owner_w"] in sessions(w, OWNER)    # у владельца — как было
    log = adminlog.tail(5, TESTER)
    assert log[0]["what"] == "linux_user" and log[0]["was"] == "pult_t_demo" and log[0]["now"] == "pult_t_other"
    assert log[0]["by"] == OWNER
    # «Вернуть как было» — тот же вызов со старым пространством
    assert call(w, "/api/people/linux", {"id": TESTER, "slug": "demo", "apply": True}, who=OWNER)[0] == 200
    assert w["p"].people.tenant(TESTER) == "demo" and w["other_w"] not in sessions(w, TESTER)


def test_to_owner_user_and_back(world):  # noqa: F811
    w = world
    st, r = call(w, "/api/people/linux", {"id": TESTER, "slug": "", "apply": True}, who=OWNER)
    assert st == 200 and r["now"] == {"name": tenants.panel_user(), "via": "panel"}, r
    assert w["p"].people.tenant(TESTER) is None
    assert call(w, "/api/people/linux", {"id": TESTER, "slug": "demo", "apply": True}, who=OWNER)[0] == 200
    assert w["p"].people.tenant(TESTER) == "demo"


def test_refused(world, monkeypatch):  # noqa: F811
    w = world
    guest = w["p"].people.add_guest("Гость", "member", "demo")
    st, r = call(w, "/api/people/linux", {"id": guest, "slug": "", "apply": True}, who=OWNER)
    assert st != 200 and "гость" in json.dumps(r, ensure_ascii=False)
    assert w["p"].people.tenant(guest) == "demo"
    # между пространствами гостя переводить можно
    assert call(w, "/api/people/linux", {"id": guest, "slug": "other", "apply": True}, who=OWNER)[0] == 200
    st, r = call(w, "/api/people/linux", {"id": TESTER, "slug": "nope", "apply": True}, who=OWNER)
    assert st != 200 and w["p"].people.tenant(TESTER) == "demo"
    monkeypatch.setattr(tenants, "ready", lambda slug, base_root=None, runner=None, now=None: False)
    st, r = call(w, "/api/people/linux", {"id": TESTER, "slug": "other", "apply": True}, who=OWNER)
    assert st != 200 and "sudo" in json.dumps(r, ensure_ascii=False)
    assert w["p"].people.tenant(TESTER) == "demo"
    w["p"].people.add(7600, "admin", "Админ")
    st, r = call(w, "/api/people/linux", {"id": 7600, "slug": "demo", "apply": True}, who=OWNER)
    assert st != 200 and "админ" in json.dumps(r, ensure_ascii=False)
