"""Один /api/upload для владельца и человека пространства (0015, владелец 19.12): у человека пространства файл
ложится в inbox ЕГО пространства (``spaceinbox``), не в inbox владельца и не в чужое пространство; чужое окно — 404."""

import json
import urllib.error
import urllib.request

from test_tenant_testers import (  # noqa: F401 — world: фикстура
    MEMBER,
    OWNER,
    TESTER,
    open_tester_session,
    q,
    world,
)

from gas_pult import webauth


def up(w, who, name, data=b"DATA", wid=""):
    req = urllib.request.Request(w["base"] + "/api/upload" + (f"?w={q(wid)}" if wid else ""), data,
                                 {"Cookie": f"{webauth.COOKIE}={w['tok'][who]}", "X-File-Name": name,
                                  "Content-Type": "application/octet-stream"})
    try:
        r = urllib.request.urlopen(req)
    except urllib.error.HTTPError as e:
        r = e
    return r.status if hasattr(r, "status") else r.code, json.loads(r.read() or b"{}")


def inbox(w, slug):
    d = w["root"] / slug / "inbox"
    d.mkdir(exist_ok=True)
    return d


def files(d):
    return sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file())


def test_tester_file_goes_to_own_space_inbox_not_to_owner_or_other_space(world):  # noqa: F811
    w = world
    mine, theirs = inbox(w, "demo"), inbox(w, "other")
    code, out = up(w, TESTER, "note.txt", b"hello")
    assert code == 200 and out["path"].startswith(str(mine))
    assert files(mine) == ["new/note.txt"] and (mine / "new/note.txt").read_bytes() == b"hello"
    assert files(theirs) == []                                                    # чужое пространство — пусто
    assert not list((w["p"].cfg.data / "inbox").glob("*"))                        # inbox владельца — пусто


def test_tester_file_with_own_chat_goes_into_that_chat_folder(world):  # noqa: F811
    w = world
    wid = open_tester_session(w)                                                    # id окна своего пространства
    mine = inbox(w, "demo")
    code, out = up(w, TESTER, "a.png", b"PNG", wid)
    assert code == 200 and out["path"].startswith(str(mine))
    assert len(files(mine)) == 1 and files(mine)[0].endswith("/a.png")


def test_foreign_window_is_not_found_and_nothing_is_written(world):  # noqa: F811
    w = world
    mine, theirs = inbox(w, "demo"), inbox(w, "other")
    for wid in (w["owner_w"], w["other_w"]):                                    # окно владельца и чужого пространства
        code, out = up(w, TESTER, "x.txt", b"X", wid)
        assert code == 404 and "окна уже нет" in out.get("error", ""), (wid, code, out)
    assert files(mine) == [] and files(theirs) == [] and not list((w["p"].cfg.data / "inbox").glob("*"))


def test_space_without_inbox_is_refused_never_falls_back_to_owner(world):  # noqa: F811
    w = world
    code, out = up(w, TESTER, "x.txt")                                             # папки inbox у пространства нет
    assert code == 400 and "нет папки" in out.get("error", "")
    assert not list((w["p"].cfg.data / "inbox").glob("*")) and not (w["root"] / "demo" / "inbox").exists()


def test_owner_upload_is_unchanged_and_never_touches_spaces(world):  # noqa: F811
    w = world
    mine, theirs = inbox(w, "demo"), inbox(w, "other")
    code, out = up(w, OWNER, "o.txt", b"owner")
    assert code == 200 and "tenants" not in out["path"]
    assert files(mine) == [] and files(theirs) == []


def test_plain_member_without_space_keeps_old_behaviour(world):  # noqa: F811
    w = world
    mine = inbox(w, "demo")
    code, _ = up(w, MEMBER, "m.txt", b"m")
    assert code in (200, 403)                                                  # как раньше; в пространство не попадает
    assert files(mine) == []
