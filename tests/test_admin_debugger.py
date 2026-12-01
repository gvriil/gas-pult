"""Админ-отладчик (владелец 01.12: «админ видит терминал и браузер; изолированно»): терминал админа — вкладка в
песочнице-пространстве (отдельный пользователь Linux), а не оболочка владельца. Выдаёт владелец на срок, снимает
одной кнопкой; всё в журнале. Без выдачи, после срока и после снятия — терминала нет."""
import os
import time

from test_tenant_testers import MEMBER, OWNER, call, q, world  # noqa: F401

from gas_pult import adminlog, spaces, tenants, webauth

ADMIN = 7501


def setup(w):
    p = w["p"]
    p.people.add(ADMIN, "admin", "Алексей")
    p.people.accept(ADMIN)
    p.people.set_country(ADMIN, chosen="NL")
    w["tok"][ADMIN] = p.auth.issue(ADMIN)
    for u in (OWNER, ADMIN, MEMBER):                          # код подтверждения — как у живого входа
        assert p.auth.confirm_hash(webauth._h(w["tok"][u]))
    return p


def grant(w, slug="demo", days=30):
    return call(w, "/api/people/debug", {"id": ADMIN, "slug": slug, "days": days}, who=OWNER)


def screen(w, wid, text):
    raw = spaces.split(wid)[1]
    for _ in range(25):
        if text in "\n".join(tenants.tmux_of("demo").screen(raw, 40)):
            return True
        time.sleep(0.2)
    return False


def test_no_grant_no_terminal(world):  # noqa: F811
    w = world
    setup(w)
    for who in (ADMIN, MEMBER):
        assert call(w, "/api/debug/shells", who=who)[0] == 403
        assert call(w, "/api/debug/shell/new", {}, who=who)[0] == 403
    assert call(w, f"/api/tty?w={q(w['owner_w'])}", who=ADMIN)[0] == 403       # окно владельца — нет
    assert call(w, "/api/people/debug", {"id": ADMIN, "slug": "demo"}, who=ADMIN)[0] == 403   # выдаёт только владелец
    assert call(w, "/api/people/debug", {"id": ADMIN, "slug": "demo"}, who=MEMBER)[0] == 403


def test_grant_gives_shell_only_in_sandbox(world):  # noqa: F811
    w = world
    p = setup(w)
    st, d = grant(w)
    assert st == 200, d
    live = p.people.debug(ADMIN)
    assert live["slug"] == "demo" and live["until"] > time.time() + 29 * 86400
    st, d = call(w, "/api/debug/shell/new", {}, who=ADMIN)
    assert st == 200 and d["id"].startswith("t:demo:@"), d
    wid = d["id"]
    assert [t["id"] for t in call(w, "/api/debug/shells", who=ADMIN)[1]["tabs"]] == [wid]
    assert call(w, "/api/tty/type", {"w": wid, "text": "echo ISO-OK"}, who=ADMIN)[0] == 200
    assert call(w, "/api/tty/key", {"w": wid, "key": "Enter"}, who=ADMIN)[0] == 200
    assert screen(w, wid, "ISO-OK")
    for target in (w["owner_w"], w["other_w"]):                                # чужое — «окна нет»
        assert call(w, f"/api/tty?w={q(target)}", who=ADMIN)[0] == 404
        assert call(w, "/api/tty/type", {"w": target, "text": "x"}, who=ADMIN)[0] == 404
    assert call(w, "/api/debug/shell/end", {"id": wid}, who=ADMIN)[0] == 200
    assert call(w, "/api/debug/shells", who=ADMIN)[1]["tabs"] == []


def test_journal_and_mode(world):  # noqa: F811
    w = world
    setup(w)
    grant(w)
    wid = call(w, "/api/debug/shell/new", {}, who=ADMIN)[1]["id"]
    call(w, "/api/tty/type", {"w": wid, "text": "ls /"}, who=ADMIN)
    whats = [r["what"] for r in adminlog.tail(20)]
    assert {"debug_on", "shell_new", "tty/type"} <= set(whats)
    assert (os.stat(adminlog.path()).st_mode & 0o777) == 0o600
    st, d = call(w, "/api/people/debug/log", who=OWNER)
    assert st == 200 and any(r["what"] == "tty/type" and r["text"] == "ls /" for r in d["log"])
    assert call(w, "/api/people/debug/log", who=ADMIN)[0] == 403              # журнал читает только владелец


def test_expiry_and_revoke(world):  # noqa: F811
    w = world
    p = setup(w)
    grant(w)
    d = p.people._load()
    d[str(ADMIN)]["debug"]["until"] = int(time.time()) - 5                      # срок вышел
    p.people._save(d)
    assert call(w, "/api/debug/shells", who=ADMIN)[0] == 403
    grant(w)
    assert call(w, "/api/debug/shells", who=ADMIN)[0] == 200
    assert call(w, "/api/people/debug", {"id": ADMIN, "on": False}, who=OWNER)[0] == 200   # «Снять»
    assert call(w, "/api/debug/shells", who=ADMIN)[0] == 403
    assert "debug_off" in [r["what"] for r in adminlog.tail(5)]


def test_only_admin_and_real_sandbox(world):  # noqa: F811
    w = world
    p = setup(w)
    assert call(w, "/api/people/debug", {"id": MEMBER, "slug": "demo"}, who=OWNER)[0] == 400    # не админ
    assert call(w, "/api/people/debug", {"id": ADMIN, "slug": "нет-такого"}, who=OWNER)[0] == 400
    assert call(w, "/api/people/debug", {"id": ADMIN, "slug": "demo", "days": 99}, who=OWNER)[0] == 400
    grant(w)
    p.people.add(ADMIN, "member", "Алексей")                                      # роль сменили — выдача не действует
    assert p.people.debug(ADMIN) is None
    assert call(w, "/api/debug/shells", who=ADMIN)[0] == 403


def test_isocheck_verdict():
    from gas_pult import isocheck
    closed = [("ls", "ls: cannot open directory '/home/x': Permission denied", True), ("id", "pult_t_demo", None)]
    assert isocheck.verdict(closed)
    leaked = [("ls", ".config\ndrive", True)]
    assert not isocheck.verdict(leaked)
