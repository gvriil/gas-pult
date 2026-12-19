"""``gas-pult smoke session`` (smoke_session.py): синтетический участник пространства и его сеанс на 90 дней в файл
0600; куки не попадают на экран; повтор — тот же участник; «Завершить» в «Сеансах» гасит сеанс."""

import argparse
import stat
import time

import pytest

from gas_pult import cli, config, smoke_session, tenants, webauth
from gas_pult.config import Config
from gas_pult.people import People


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    home = tmp_path / "tenant-home"
    home.mkdir()
    monkeypatch.setattr(tenants, "paths",
                        lambda slug, base_root=None: {"home": home if slug == "e2e-smoke" else tmp_path / "none"})
    monkeypatch.setattr(config, "load", lambda: Config(token="1:T", owners=[1]))
    (tmp_path / "data").mkdir()
    return tmp_path


def test_person_is_created_once_and_marked_synthetic(env):
    people = People(env / "data" / "people.json", [1])
    uid, made = smoke_session.ensure_person(people, "e2e-smoke")
    assert made and people.tenant(uid) == "e2e-smoke" and people.role(uid) == "member"
    assert people._get(uid).get("synthetic") is True and people._get(uid).get("kind") == "guest"
    assert people.level(uid) == "ambassador"                  # как у живого участника: ему открыт /api/space/models
    people.set_level(uid, "tester")                           # заведён раньше тестировщиком — повторный запуск чинит
    assert smoke_session.ensure_person(people, "e2e-smoke") == (uid, False)
    assert people.level(uid) == "ambassador"


def test_unknown_space_is_refused_and_nothing_created(env):
    people = People(env / "data" / "people.json", [1])
    with pytest.raises(ValueError, match="нет"):
        smoke_session.ensure_person(people, "no-such")
    assert not (env / "data" / "people.json").exists() or people.synthetic_of("no-such") is None


def test_session_lives_90_days_and_reissue_drops_the_old_one(env):
    auth = webauth.Auth(env / "data" / "web_sessions.json")
    t1 = smoke_session.issue(auth, 77)
    assert auth.uid(t1) == 77
    s = next(iter(auth._load().values()))
    assert 89 * 86400 < s["exp"] - time.time() <= 90 * 86400 and s["ua"].startswith("space-smoke")
    t2 = smoke_session.issue(auth, 77)
    assert auth.uid(t1) is None and auth.uid(t2) == 77


def test_cli_writes_private_cookie_and_prints_no_secret(env, capsys):
    cli.cmd_smoke(argparse.Namespace(action="session", space="e2e-smoke", out=""))
    f = env / "cfg" / smoke_session.COOKIE_FILE
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    line = f.read_text().strip()
    name, _, token = line.partition("=")
    assert name == webauth.COOKIE and len(token) > 30
    out = capsys.readouterr()
    assert token not in out.out + out.err and "90 дней" in out.out
    auth = webauth.Auth(env / "data" / "web_sessions.json")
    uid = auth.uid(token)
    assert uid is not None and People(env / "data" / "people.json", [1]).synthetic_of("e2e-smoke") == uid
    assert auth.end_session([uid], next(s["id"] for s in auth.sessions_of([uid])))      # «Завершить» в «Сеансах»
    assert auth.uid(token) is None


def test_cli_unknown_space_exits_with_message(env):
    with pytest.raises(SystemExit, match="Сеанс проверки"):
        cli.cmd_smoke(argparse.Namespace(action="session", space="no-such", out=""))
