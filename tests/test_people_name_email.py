"""Владелец 18.12: на странице «Люди» — email человека и правка имени. Имя меняет владелец (любого) и админ (участника и
наблюдателя), как роль; запись — в журнале админов. Почта — личные данные: её отдаём только владельцу (как ID и страну
в карточке), админу /api/people приходит без адресов."""
from pathlib import Path

from test_tenant_testers import MEMBER, OWNER, TESTER, call, world  # noqa: F401

from gas_pult import adminlog, webauth

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
USERS = (WEB / "js/users.js").read_text(encoding="utf-8")
PEOPLE = (WEB / "js/people.js").read_text(encoding="utf-8")
ADMIN, ADMIN2 = 7501, 7502


def admins(w):
    p = w["p"]
    for uid, name in ((ADMIN, "Админ"), (ADMIN2, "Второй админ")):
        p.people.add(uid, "admin", name)
        p.people.accept(uid)
        p.people.set_country(uid, chosen="NL")
        w["tok"][uid] = p.auth.issue(uid)
        assert p.auth.confirm_hash(webauth._h(w["tok"][uid]))
    return p


def name_of(w, uid):
    return next(x for x in w["p"].people.list() if x["id"] == uid).get("name")


def test_owner_renames_and_it_is_logged(world):  # noqa: F811
    w = world
    st, d = call(w, "/api/people/name", {"id": TESTER, "name": "  Алексей \t Васильевич\x00 "}, who=OWNER)
    assert st == 200, d
    assert name_of(w, TESTER) == "Алексей Васильевич"                       # пробелы схлопнуты, управляющих нет
    assert any(x["id"] == TESTER and x["name"] == "Алексей Васильевич" for x in d["people"])
    assert w["p"].people.tenant(TESTER) == "demo"                          # пространство и роль — на месте
    rec = adminlog.tail(3, TESTER)[0]
    assert rec["what"] == "name" and rec["by"] == OWNER
    assert rec["was"] == "Тестировщик" and rec["now"] == "Алексей Васильевич"
    assert call(w, "/api/people/name", {"id": TESTER, "name": "я" * 80}, who=OWNER)[0] == 200
    assert name_of(w, TESTER) == "я" * 60


def test_refused(world):  # noqa: F811
    w = world
    admins(w)
    st, d = call(w, "/api/people/name", {"id": TESTER, "name": "   "}, who=OWNER)
    assert st != 200 and "имя" in d.get("error", "")
    assert call(w, "/api/people/name", {"id": OWNER, "name": "Я"}, who=OWNER)[0] != 200          # владельца — нет
    assert call(w, "/api/people/name", {"id": TESTER, "name": "x"}, who=MEMBER)[0] == 403        # участнику — нет
    assert call(w, "/api/people/name", {"id": MEMBER, "name": "x"}, who=TESTER)[0] == 403        # тестировщику — нет
    assert call(w, "/api/people/name", {"id": MEMBER, "name": "Сотрудник Иван"}, who=ADMIN)[0] == 200  # участника — да
    st, d = call(w, "/api/people/name", {"id": ADMIN2, "name": "x"}, who=ADMIN)                # админ — не админа
    assert st != 200 and "владелец" in d.get("error", "")
    assert name_of(w, ADMIN2) == "Второй админ" and name_of(w, MEMBER) == "Сотрудник Иван"


def test_email_only_to_owner(world):  # noqa: F811
    w = world
    admins(w)
    w["p"].people.set_email(MEMBER, address="member@example.com", second_factor=True)
    own = call(w, "/api/people", who=OWNER)[1]["people"]
    assert next(x for x in own if x["id"] == MEMBER)["email"]["address"] == "member@example.com"
    for path, body in (("/api/people", None), ("/api/people/name", {"id": MEMBER, "name": "Иван"})):
        st, d = call(w, path, body, who=ADMIN)
        assert st == 200 and d["people"] and not any("email" in x for x in d["people"]), path


def test_page_and_card():
    assert '...(wide() ? [{ k: "email", l: "Email"' in USERS                   # столбец — владельцу и разработчику
    assert 'p.email?.address' in USERS.split("const hit")[1].split("\n")[0]    # поиск — и по почте
    assert ('const editable = (p) => p.role !== "owner" && (meta?.role === "owner" || '
            '["member", "viewer"].includes(p.role));') in USERS
    assert 'data-a="name"' in USERS and 'personRename(p, () => load(bg))' in USERS
    assert "export function personRename(p, done)" in PEOPLE
    assert 'api("/api/people/name", { id: p.id, name: t })' in PEOPLE
    assert '{ label: "Имя: " + (p.name || "не задано"), icon: "edit"' in PEOPLE
