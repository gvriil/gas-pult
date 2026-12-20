"""«Данные»: личный Google Календарь (адрес iCal) — у каждого человека свой ключ в его папке, чужим он не виден."""
import json
import subprocess
from pathlib import Path

import pytest

from gas_pult import mcp
from gas_pult.connectors import _core, calendar_mcp

URL_A = "https://calendar.google.com/calendar/ical/a%40example.test/private-aaaa1111/basic.ics"
URL_B = "https://calendar.google.com/calendar/ical/b%40example.test/private-bbbb2222/basic.ics"


class Claude:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, home=None, env=None):
        self.calls.append((args, home))
        return subprocess.CompletedProcess(args, 0, "", "")


@pytest.fixture
def claude(monkeypatch, tmp_path):
    c = Claude()
    monkeypatch.setattr(mcp, "_claude", c)
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    return c


def home(tmp_path, uid):
    h = tmp_path / "data" / "people" / str(uid) / "claude"
    h.mkdir(parents=True)
    return h


def adds(claude):
    return [c for c in claude.calls if c[0][0] == "add-json"]


def key_dir(claude, i):
    return Path(json.loads(adds(claude)[i][0][2])["env"]["GAS_CAL_KEY_DIR"])


def test_each_person_has_own_key_dir(claude, tmp_path):
    a, b = home(tmp_path, 1001), home(tmp_path, 1002)
    mcp.Mcp().add("gcal-ics", "gcal", {"url": URL_A}, home=a)
    mcp.Mcp().add("gcal-ics", "gcal", {"url": URL_B}, home=b)
    owner = mcp.Mcp().add("gcal-ics", "gcal", {"url": URL_A}, home=None)       # владелец — своя папка настроек
    assert owner
    ka, kb, ko = key_dir(claude, 0), key_dir(claude, 1), key_dir(claude, 2)
    assert len({ka, kb, ko}) == 3
    assert a.parent in ka.parents and b.parent in kb.parents and (tmp_path / "cfg") in ko.parents
    assert json.loads((ka / "calendar-google.json").read_text())["url"] == URL_A
    assert json.loads((kb / "calendar-google.json").read_text())["url"] == URL_B
    for k in (ka, kb, ko):
        assert k.stat().st_mode & 0o777 == 0o700 and (k / "calendar-google.json").stat().st_mode & 0o777 == 0o600
    # адрес человека не попал в параметры запуска claude и не лежит у других
    first, second = (json.dumps(x, default=str) for x in adds(claude)[:2])
    assert URL_B not in first and URL_A not in second
    assert not list(a.parent.rglob("*bbbb2222*")) and URL_B not in (ka / "calendar-google.json").read_text()


def test_calendar_server_reads_only_own_dir(claude, tmp_path, monkeypatch):
    a, b = home(tmp_path, 1001), home(tmp_path, 1002)
    mcp.Mcp().add("gcal-ics", "gcal", {"url": URL_A}, home=a)
    mcp.Mcp().add("gcal-ics", "gcal", {"url": URL_B}, home=b)
    monkeypatch.setenv("GAS_CAL_KEY_DIR", str(key_dir(claude, 0)))
    name, cfg = calendar_mcp._cal(None)
    assert name == "google" and cfg["url"] == URL_A


def test_google_flag_set_so_guard_applies(claude, tmp_path):
    mcp.Mcp().add("gcal-ics", "gcal", {"url": URL_A}, home=home(tmp_path, 1001))
    cfg = json.loads((key_dir(claude, 0) / "calendar-google.json").read_text())
    assert _core.google_calendar(cfg), "календарь помечен как Google — фильтр модели его применит"


def test_validates_url_and_leaves_nothing(claude, tmp_path):
    h = home(tmp_path, 1001)
    for bad in ("https://evil.example/x/private-1/basic.ics",
                "https://calendar.google.com/calendar/ical/x/public/basic.ics",
                "", "ftp://calendar.google.com/x/private-1/basic.ics"):
        with pytest.raises(ValueError):
            mcp.Mcp().add("gcal-ics", "gcal", {"url": bad}, home=h)
    assert adds(claude) == []


def test_remove_wipes_key(claude, tmp_path):
    h = home(tmp_path, 1001)
    mcp.Mcp().add("gcal-ics", "gcal", {"url": URL_A}, home=h)
    kd = key_dir(claude, 0)
    mcp.Mcp().remove("gcal", home=h)
    assert not (kd / "calendar-google.json").exists() and not kd.exists()


def test_tile_hidden_for_owner_only():
    js = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/connections.js").read_text(encoding="utf-8")
    assert 'p.id === "gcal-ics" && meta?.role === "owner" && !meta?.space' in js
