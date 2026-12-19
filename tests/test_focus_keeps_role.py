"""Владелец 19.12: «фокус-ссылки не должны резать права у других пользователей». Фокус-ссылка только ДОБАВЛЯЕТ доступ
к своей сессии/проекту: у вошедшего человека (участник, админ) /api/meta отдаёт его роль и его uid, а фокус — отдельным
полем. Гость без входа и демо — как раньше."""
import pytest
from test_focus import FX, call, open_link, owner, server  # noqa: F401

from gas_pult import webauth


def mine(s, uid, role):
    s["p"].people.add(uid, role, f"u{uid}")
    return f"{webauth.COOKIE}={s['p'].auth.issue(uid)}"


@pytest.mark.parametrize("role", ["member", "admin"])
def test_logged_in_person_keeps_own_role_on_focus_link(server, role):  # noqa: F811
    s = server
    fcookie = open_link(s)[2]
    own = mine(s, 7, role)
    code, m, _ = call(s["base"], "/api/meta", None, f"{own}; {fcookie}", FX)
    assert code == 200, m
    assert m["role"] == role and m["uid"] == 7, m      # своя роль, а не «owner» ссылки
    assert m["via"] == "focus" and m.get("focus"), m    # фокус — дополнительное поле


def test_guest_without_login_gets_link_role(server):  # noqa: F811
    s = server
    fcookie = open_link(s)[2]
    code, m, _ = call(s["base"], "/api/meta", None, fcookie, FX)
    assert code == 200 and m["role"] == "owner" and m["uid"] is None and m["via"] == "focus"


def test_viewer_gets_link_access_but_keeps_note_of_own_role(server):  # noqa: F811
    s = server
    fcookie = open_link(s)[2]
    own = mine(s, 8, "viewer")
    code, m, _ = call(s["base"], "/api/meta", None, f"{own}; {fcookie}", FX)
    assert code == 200 and m["role"] == "owner" and m["own_role"] == "viewer", m   # ссылка дала запись; своя роль видна


def test_owner_logged_in_keeps_owner(server):  # noqa: F811
    s = server
    fcookie = open_link(s)[2]
    code, m, _ = call(s["base"], "/api/meta", None, f"{owner(s)}; {fcookie}", FX)
    assert code == 200 and m["role"] == "owner" and m["uid"] == 1, m
