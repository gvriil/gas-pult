import pytest

from gas_pult import webauth
from gas_pult.webauth import Auth


def test_code_login_and_logout(tmp_path, stored):
    a = Auth(tmp_path / "web_sessions.json")
    rid, code = a.start()
    assert len(code) == 6 and code.isdigit()
    token = a.verify(rid, code, "test")
    assert a.check(token) and not a.check("чужой")
    raw = stored.text(tmp_path / "web_sessions.json")
    assert code not in raw and token not in raw
    a.logout(token)
    assert not a.check(token)


def test_code_is_single_use_and_limited(tmp_path):
    a = Auth(tmp_path / "web_sessions.json")
    rid, code = a.start()
    for _ in range(webauth.CODE_TRIES):
        with pytest.raises(ValueError):
            a.verify(rid, "000000" if code != "000000" else "111111")
    with pytest.raises(ValueError, match="попыток"):
        a.verify(rid, code)                     # после 5 ошибок верный код уже не спасает


def test_start_rate_limit(tmp_path):
    a = Auth(tmp_path / "web_sessions.json")
    for _ in range(webauth.START_LIMIT[0]):
        a.start()
    with pytest.raises(ValueError, match="много"):
        a.start()


def test_cookie_helpers():
    assert webauth.cookie_value("a=1; gp_session=xyz; b=2") == "xyz"
    assert "HttpOnly" in webauth.set_cookie("t") and "Secure" in webauth.set_cookie("t")


DAY = 86400


def _clock(monkeypatch, t0=1_800_000_000.0):
    box = {"t": t0}
    monkeypatch.setattr(webauth.time, "time", lambda: box["t"])
    return box


def test_session_has_hard_cap_90_days(tmp_path, monkeypatch):
    """T072 п.4 (04.12): скользящий срок не бесконечный — через 90 дней с входа сессия кончается, как бы ни продлевали."""
    clock = _clock(monkeypatch)
    a = Auth(tmp_path / "s.json")
    tok = a.issue(7)
    assert webauth.ABSOLUTE_MAX == 90 * DAY
    for day in range(1, 90):                                  # человек заходит каждый день ровно до 89-го
        clock["t"] += DAY
        a.touch(tok)
        assert a.uid(tok) == 7, day
    clock["t"] += DAY                                         # 90-й день
    a.touch(tok)
    assert a.uid(tok) is None and not a.check(tok)            # предел — вход заново (сессия не оживает)
    clock["t"] += DAY
    assert a.touch(tok) is False and a.uid(tok) is None


def test_touch_never_extends_past_cap(tmp_path, monkeypatch):
    clock = _clock(monkeypatch)
    a = Auth(tmp_path / "s.json")
    tok = a.issue(7)
    created = clock["t"]
    for _ in range(80):                                       # заходит каждый день — сессия живёт и продлевается
        clock["t"] += DAY
        a.touch(tok)
    exp = a._load()[webauth._h(tok)]["exp"]
    assert exp == created + webauth.ABSOLUTE_MAX              # 80 + 30 = 110 > 90 → обрезано до 90-го дня


def test_old_session_without_created_gets_cap_from_first_touch(tmp_path, monkeypatch):
    clock = _clock(monkeypatch)
    a = Auth(tmp_path / "s.json")
    tok = a.issue(7)
    d = a._load()
    d[webauth._h(tok)].pop("created")                         # запись, сделанная до этого правила
    a._save(d)
    clock["t"] += 10 * DAY
    a.touch(tok)
    rec = a._load()[webauth._h(tok)]
    assert rec["created"] == clock["t"] and rec["exp"] <= clock["t"] + webauth.ABSOLUTE_MAX
