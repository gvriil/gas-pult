"""«Сегодня» в брифинге — по поясу человека (#831 «Часовой пояс»), а не по поясу сервера (владелец 19.12).
Порядок: пояс в расписании брифинга → «Настройки → Часовой пояс» → пояс пространства → пояс сервера.
Режимы хранения (0015): ``GAS_PULT_TEST_STORAGE=json|dual|sqlite``."""

from datetime import UTC, datetime
from types import SimpleNamespace

from gas_pult import bot, brief
from gas_pult.people import People


def make(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    p = bot.Pult.__new__(bot.Pult)
    p.cfg = SimpleNamespace(owners=[1], brief_at="07:30", digest_at="09:00", data=tmp_path)
    p.people = People(tmp_path / "people.json", [1])
    p.brief_prefs = brief.Prefs(tmp_path / "brief_prefs.json")
    p.alerts = brief.Alerts(tmp_path / "brief_alerts.json")
    p.digest = SimpleNamespace(fresh=lambda xs, now: xs)
    p.digest_items = lambda: []
    p.tasks = SimpleNamespace(list=lambda: [])
    got = {}
    monkeypatch.setattr(brief, "available", lambda cfg: {})
    monkeypatch.setattr(brief, "collect", lambda cfg, **kw: got.update(kw) or {"at": "x", "decisions": []})
    return p, got


def test_today_follows_the_person_timezone_not_the_server(tmp_path, monkeypatch):
    p, got = make(tmp_path, monkeypatch)
    p.people.set_prefs(1, tz="Asia/Dubai")                              # UTC+4
    p.brief_now(datetime(2026, 12, 19, 22, 30, tzinfo=UTC), uid=1)
    assert got["now"].date().isoformat() == "2026-12-20" and got["now"].utcoffset().total_seconds() == 4 * 3600
    assert got["now"].timestamp() == datetime(2026, 12, 19, 22, 30, tzinfo=UTC).timestamp()      # тот же момент


def test_schedule_zone_beats_settings_zone_and_unknown_zone_is_ignored(tmp_path, monkeypatch):
    p, got = make(tmp_path, monkeypatch)
    p.people.set_prefs(1, tz="Asia/Dubai")
    p.brief_prefs.set_schedule(1, "07:30", "daily", None, "Europe/Moscow")
    assert p.brief_zone_name(1) == "Europe/Moscow"
    p.brief_now(datetime(2026, 12, 19, 22, 30, tzinfo=UTC), uid=1)
    assert got["now"].utcoffset().total_seconds() == 3 * 3600
    assert brief.zone_name("Nope/Zone", "", None, "Asia/Dubai") == "Asia/Dubai"
    assert brief.zone_name(None, "", "Nope/Zone") == ""


def test_without_any_zone_the_server_zone_stays(tmp_path, monkeypatch):
    p, got = make(tmp_path, monkeypatch)
    now = datetime(2026, 12, 19, 22, 30)
    assert p.brief_zone(1) is None
    p.brief_now(now, uid=1)
    assert got["now"] == now                                            # как было: местное время сервера


def test_morning_comes_by_the_person_zone(tmp_path, monkeypatch):
    p, _ = make(tmp_path, monkeypatch)
    p.people.set_prefs(1, tz="Asia/Dubai")
    sent = []
    p.send_brief = lambda uid: sent.append(uid)
    p.digest = SimpleNamespace(due=lambda *a: False)
    p.morning_tick(datetime(2026, 12, 20, 3, 40, tzinfo=UTC))           # суббота: 07:40 в Дубае, но выходной
    assert sent == []
    p.morning_tick(datetime(2026, 12, 21, 3, 40, tzinfo=UTC))           # понедельник 07:40 в Дубае, на сервере ещё ночь
    assert sent == [1]


def test_assemble_keeps_naive_local_clock_of_the_person():
    aware = datetime(2026, 12, 20, 2, 30, tzinfo=brief._zone("Asia/Dubai"))
    assert brief.assemble(now=aware)["at"] == "2026-12-20T02:30"
