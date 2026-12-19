"""«Активные сеансы» (devices.py, routes/devices.py; владелец 19.12): список входов человека, «завершить» один и «все,
кроме этого»; свои — любому вошедшему, чужие — владельцу и админу (админу — не админов и не владельца). В списке нет
токенов — только хэш-идентификатор. Режимы хранения — ``GAS_PULT_TEST_STORAGE=json|dual|sqlite`` (0015)."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from gas_pult import devices, webapp, webauth
from gas_pult.config import Config

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Safari/605.1.15"
WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"


@pytest.fixture
def srv(monkeypatch, tmp_path):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    for uid, role in ((2, "member"), (3, "viewer"), (4, "admin"), (5, "admin"), (6, "member")):
        p.people.add(uid, role, f"Человек {uid}")
    for uid in range(1, 7):
        p.people.accept(uid)
        p.people.set_country(uid, chosen="NL")
    s = ThreadingHTTPServer(("127.0.0.1", 0), webapp.handler(p))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield {"p": p, "base": f"http://127.0.0.1:{s.server_address[1]}"}
    s.shutdown()


def call(srv, path, token, body=None):
    req = urllib.request.Request(srv["base"] + path, json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type": "application/json", "Cookie": f"{webauth.COOKIE}={token}"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def login(srv, uid, ua=WIN):
    return srv["p"].auth.issue(uid, ua)


def test_list_shows_device_first_last_current_and_no_secrets(srv):
    a, b = login(srv, 2, IPHONE), login(srv, 2, WIN)
    code, d = call(srv, "/api/devices", a)
    assert code == 200 and [s["current"] for s in d["sessions"]] == [True, False]
    cur = d["sessions"][0]
    assert cur["device"] == "iPhone · Safari" and cur["place"] == "IP скрыт" and cur["first"] <= cur["last"]
    assert d["sessions"][1]["device"] == "Windows · Chrome"
    raw = json.dumps(d)
    assert a not in raw and b not in raw and webauth._h(a) not in raw       # ни токена, ни полного хэша
    assert all(len(s["id"]) == 16 for s in d["sessions"])
    assert d["keys"] == [] and d["apps"][0]["kind"] == "miniapp"


def test_end_one_session_and_unknown_is_404(srv):
    a, b = login(srv, 2, IPHONE), login(srv, 2, WIN)
    _, d = call(srv, "/api/devices", a)
    other = next(s for s in d["sessions"] if not s["current"])
    assert call(srv, "/api/devices/end", a, {"id": other["id"]})[0] == 200
    assert not srv["p"].auth.check(b) and srv["p"].auth.check(a)
    assert call(srv, "/api/devices/end", a, {"id": other["id"]})[0] == 404
    assert call(srv, "/api/devices/end", a, {"id": "x"})[0] == 404


def test_end_others_keeps_current_and_never_touches_other_people(srv):
    a, b, c = login(srv, 2), login(srv, 2), login(srv, 2)
    stranger = login(srv, 6)
    code, d = call(srv, "/api/devices/end-others", a, {})
    assert code == 200 and d["ended"] == 2
    assert srv["p"].auth.check(a) and not srv["p"].auth.check(b) and not srv["p"].auth.check(c)
    assert srv["p"].auth.check(stranger)
    sid = call(srv, "/api/devices", stranger)[1]["sessions"][0]["id"]
    assert call(srv, "/api/devices/end", a, {"id": sid})[0] == 404          # чужой сеанс по id не завершить


def test_everyone_sees_own_list_including_viewer_and_admin(srv):
    for uid in (2, 3, 4, 6):
        assert call(srv, "/api/devices", login(srv, uid))[0] == 200, uid


def test_member_cannot_look_at_other_people(srv):
    a = login(srv, 2)
    login(srv, 6)
    assert call(srv, "/api/devices?uid=6", a)[0] == 400                        # PermissionError → 400, как везде
    assert call(srv, "/api/devices/end-others", a, {"uid": 6})[0] == 400
    assert call(srv, "/api/devices?uid=2", a)[0] == 200                        # себя по uid — можно


def test_owner_sees_and_ends_any_person_but_admin_only_staff_below_admin(srv):
    owner, admin = login(srv, 1), login(srv, 4)
    m1, m2 = login(srv, 2), login(srv, 2)
    other_admin = login(srv, 5)
    _, d = call(srv, "/api/devices?uid=2", owner)
    assert len(d["sessions"]) == 2 and not any(s["current"] for s in d["sessions"])      # «этого» у чужого нет
    assert call(srv, "/api/devices?uid=2", admin)[0] == 200                  # админ — участника
    assert call(srv, "/api/devices?uid=5", admin)[0] == 400                  # другого админа — нет
    assert call(srv, "/api/devices?uid=1", admin)[0] == 400                  # владельца — нет
    assert call(srv, "/api/devices?uid=5", owner)[0] == 200
    code, d = call(srv, "/api/devices/end-others", admin, {"uid": 2})
    assert code == 200 and d["ended"] == 2
    assert not srv["p"].auth.check(m1) and not srv["p"].auth.check(m2) and srv["p"].auth.check(other_admin)


def test_owner_code_login_is_listed_under_owner(srv):
    legacy = srv["p"].auth.issue(webauth.LEGACY, IPHONE)
    tg = login(srv, 1)
    _, d = call(srv, "/api/devices", tg)
    assert len(d["sessions"]) == 2
    legacy_id = next(s["id"] for s in d["sessions"] if not s["current"])
    assert call(srv, "/api/devices/end", tg, {"id": legacy_id})[0] == 200
    assert not srv["p"].auth.check(legacy)


def test_last_seen_is_written_rarely(tmp_path, stored):
    a = webauth.Auth(tmp_path / "web_sessions.json")
    t = a.issue(2, IPHONE)
    now = a._load()[webauth._h(t)]["created"]
    assert a.touch(t, now + 60) is False                                      # свежая — ничего не пишем
    assert "last" not in a._load()[webauth._h(t)]
    assert a.touch(t, now + webauth.SEEN_EVERY + 1) is False               # срок не продлевался, «последний раз» — да
    assert a._load()[webauth._h(t)]["last"] == pytest.approx(now + webauth.SEEN_EVERY + 1)
    s = a.sessions_of(2, t)[0]
    assert s["last"] >= s["first"] and s["current"]
    assert a.touch(t, now + webauth.SEEN_EVERY + 5) is False                  # ещё раз сразу — без записи
    assert a._load()[webauth._h(t)]["last"] == pytest.approx(now + webauth.SEEN_EVERY + 1)


def test_listing_without_keys_module_has_no_keys_group(tmp_path):
    a = webauth.Auth(tmp_path / "web_sessions.json")
    a.issue(2, WIN)

    class NoKeys:
        def list(self, uid):
            raise OSError("нет")

    d = devices.listing(a, NoKeys(), 2, miniapp=False)
    assert d["keys"] == [] and d["apps"] == [] and len(d["sessions"]) == 1


def test_counts_for_users_table_owner_and_admin_only(srv):
    login(srv, 2), login(srv, 2), login(srv, 3)
    srv["p"].auth.issue(webauth.LEGACY, IPHONE)                        # вход кодом владельцу — первому владельцу
    code, d = call(srv, "/api/devices/counts", login(srv, 1))
    assert code == 200 and d["counts"]["2"] == 2 and d["counts"]["3"] == 1 and d["counts"]["1"] == 2
    assert call(srv, "/api/devices/counts", login(srv, 4))[0] == 200  # админ
    assert call(srv, "/api/devices/counts", login(srv, 2))[0] == 403  # участник — нет (путь владельца и админа)
    assert call(srv, "/api/devices/counts", login(srv, 3))[0] == 403
