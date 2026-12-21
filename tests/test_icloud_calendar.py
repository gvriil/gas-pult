"""Календарь iCloud (CalDAV, пароль приложения Apple): у каждого человека свой ключ; «Проверить» ничего не сохраняет."""
import json
import subprocess
from pathlib import Path

import pytest

from gas_pult import calkeys, mcp
from gas_pult.connectors import _core
from gas_pult.connectors import calendar_mcp as cal

APW = "abcd" + "efgh" + "ijkl" + "mnop"                      # заведомо ненастоящий пароль приложения
APW2 = "wxyz" + "wxyz" + "wxyz" + "wxyz"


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


def kdir(claude, i):
    return Path(json.loads(adds(claude)[i][0][2])["env"]["GAS_CAL_KEY_DIR"])


def test_two_modes_person_and_owner_have_separate_keys(claude, tmp_path):
    a, b = home(tmp_path, 1001), home(tmp_path, 1002)
    for h, user, pw in ((a, "a@icloud.com", APW), (b, "b@icloud.com", APW2), (None, "o@icloud.com", APW)):
        mcp.Mcp().add("icloud", "icloud", {"user": user, "token": pw, "write": "0"}, home=h)
    ka, kb, ko = (kdir(claude, i) for i in range(3))
    assert len({ka, kb, ko}) == 3
    assert a.parent in ka.parents and b.parent in kb.parents and (tmp_path / "cfg") in ko.parents
    got = json.loads((ka / "calendar-icloud.json").read_text())
    assert got == {"kind": "caldav", "url": "https://caldav.icloud.com/", "user": "a@icloud.com", "app_password": APW}
    assert (ka / "calendar-icloud.json").stat().st_mode & 0o777 == 0o600 and ka.stat().st_mode & 0o777 == 0o700
    for i, secret in ((0, APW2), (1, APW)):                     # чужой пароль не виден ни в запуске, ни у соседа
        assert secret not in json.dumps(adds(claude)[i], default=str)
    assert "b@icloud.com" not in (ka / "calendar-icloud.json").read_text()
    assert json.loads(adds(claude)[0][0][2])["env"]["GAS_CAL_WRITE"] == "0"


def test_calendar_program_reads_only_own_dir(claude, tmp_path, monkeypatch):
    a, b = home(tmp_path, 1001), home(tmp_path, 1002)
    mcp.Mcp().add("icloud", "icloud", {"user": "a@icloud.com", "token": APW, "write": "0"}, home=a)
    mcp.Mcp().add("icloud", "icloud", {"user": "b@icloud.com", "token": APW2, "write": "0"}, home=b)
    monkeypatch.setenv("GAS_CAL_KEY_DIR", str(kdir(claude, 0)))
    name, cfg = cal._cal(None)
    assert name == "icloud" and cfg["user"] == "a@icloud.com" and cfg["app_password"] == APW


def test_creds_validation_shared():
    assert mcp.icloud_creds(" Me@iCloud.com ", "ABCD efgh ijkl MNOP") == ("Me@iCloud.com", APW)
    for user, pw in (("not-an-email", APW), ("a@icloud.com", "обычный-пароль-от-apple"), ("a@icloud.com", "")):
        with pytest.raises(ValueError):
            mcp.icloud_creds(user, pw)


def test_check_does_not_store_and_hides_password(monkeypatch, tmp_path, claude):
    seen = {}

    def ok(cfg):
        seen.update(cfg)
        return [{"name": "Дом"}, {"name": "Работа"}]

    monkeypatch.setattr(cal, "_collections", ok)
    r = calkeys.icloud_check("a@icloud.com", APW)
    assert r["ok"] and r["calendars"] == 2 and APW not in json.dumps(r) and seen["url"] == "https://caldav.icloud.com/"
    assert not (tmp_path / "cfg").exists() and not claude.calls                # ничего не записано и не запущено

    def denied(cfg):
        raise _core.ToolError(f"календарь «iCloud»: сервер ответил 401 — вход не удался ({cfg['app_password']})")

    monkeypatch.setattr(cal, "_collections", denied)
    with pytest.raises(ValueError) as e:
        calkeys.icloud_check("a@icloud.com", APW)
    assert APW not in str(e.value) and "account.apple.com" in str(e.value)

    def down(cfg):
        raise _core.ToolError(f"календарь «iCloud»: сервер недоступен: timed out {cfg['app_password']}")

    monkeypatch.setattr(cal, "_collections", down)
    with pytest.raises(ValueError) as e2:
        calkeys.icloud_check("a@icloud.com", APW)
    assert APW not in str(e2.value) and "iCloud" in str(e2.value)


def test_check_route_is_member_level_and_open_to_space_person():
    from gas_pult import access
    assert "/api/calendars/icloud/check" in access.MEMBER_ONLY      # наблюдателю — нет
    assert "/api/calendars/icloud/check" in access.SPACE_OK         # человеку пространства — да (ничего не сохраняет)
