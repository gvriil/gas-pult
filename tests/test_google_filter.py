"""T141: окно на чужой модели без deny+zdr не получает данных Google; остальное остаётся. Данные выдуманные."""

import json
import os
import sqlite3
import time

import pytest

from gas_pult import base_mcp, google_guard, models
from gas_pult.connectors import _core, calendar_mcp, mail_mcp

OPENROUTER = {"ANTHROPIC_BASE_URL": "https://openrouter.ai/api", "ANTHROPIC_MODEL": "vendor/model"}
GMAIL = {"host": "imap.gmail.com", "user": "a@example.test", "app_password": "x"}
OTHER = {"host": "imap.yandex.ru", "user": "b@example.test", "app_password": "x"}


@pytest.fixture
def keys(tmp_path, monkeypatch):
    d = tmp_path / "keys"
    d.mkdir()
    monkeypatch.setattr(_core, "SECRETS_DIR", d)
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GAS_RAG_DB", str(tmp_path / "rag.sqlite"))
    for k in (*base_mcp.MODEL_KEYS, "ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "GAS_GOOGLE_OK", "GAS_CAL_GOOGLE_OK",
              "GAS_MAIL_KEY_DIR", "GAS_CAL_KEY_DIR", "GAS_MAIL_SKIP_GOOGLE", "GAS_CAL_SKIP_GOOGLE"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "data").mkdir()
    return d


def put(d, name, obj):
    (d / name).write_text(json.dumps(obj), encoding="utf-8")


def gateway(name):
    return {"type": "http", "url": f"http://127.0.0.1:1/{name}/mcp", "headers": {"Authorization": "x"}}


def test_only_gmail_leaves_other_boxes_stay(keys):
    put(keys, "mail-g.json", GMAIL)
    put(keys, "mail-y.json", OTHER)
    left, lost = google_guard.narrow("mail", gateway("mail"), [])
    assert lost and left["type"] == "stdio" and left["args"][0].endswith("mail_mcp.py")
    assert left["env"]["GAS_MAIL_SKIP_GOOGLE"] == "1" and left["env"]["GAS_MAIL_KEY_DIR"] == str(keys)


def test_mail_without_google_is_untouched_and_gmail_only_is_cut(keys):
    put(keys, "mail-y.json", OTHER)
    assert google_guard.narrow("mail", gateway("mail"), []) == (gateway("mail"), "")
    (keys / "mail-y.json").unlink()
    put(keys, "mail-g.json", {"host": "mail.example.test", "user": "c@gmail.com"})
    assert google_guard.narrow("mail", gateway("mail"), []) == (None, "только данные Google")


def test_mail_server_itself_hides_gmail(keys, monkeypatch):
    put(keys, "mail-g.json", GMAIL)
    put(keys, "mail-y.json", OTHER)
    assert mail_mcp.boxes() == ["g", "y"]
    monkeypatch.setenv("GAS_MAIL_SKIP_GOOGLE", "1")
    assert mail_mcp.boxes() == ["y"]
    monkeypatch.delenv("GAS_MAIL_SKIP_GOOGLE")
    for k, v in OPENROUTER.items():
        monkeypatch.setenv(k, v)
    assert mail_mcp.boxes() == ["y"]                              # и без метки: по модели окна


def test_google_calendar_only(keys, monkeypatch):
    put(keys, "calendar-i.json", {"kind": "caldav", "url": "https://caldav.icloud.com/"})
    assert google_guard.narrow("calendar", gateway("calendar"), [])[1] == ""
    put(keys, "calendar-g.json", {"kind": "ics", "url": "https://calendar.google.com/calendar/ical/x/basic.ics"})
    left, lost = google_guard.narrow("calendar", gateway("calendar"), [])
    assert lost and left["env"]["GAS_CAL_SKIP_GOOGLE"] == "1"
    monkeypatch.setenv("GAS_CAL_SKIP_GOOGLE", "1")
    monkeypatch.setenv("GAS_CAL_KEY_DIR", str(keys))
    assert calendar_mcp.calendars() == ["i"]


def test_calendar_uses_the_same_rule_as_drive(keys, monkeypatch):
    for k, v in OPENROUTER.items():
        monkeypatch.setenv(k, v)
    assert "deny и zdr" in calendar_mcp.google_block_reason()      # раньше OpenRouter проходил без подтверждения
    monkeypatch.setenv("GAS_CAL_GOOGLE_OK", "1")
    assert calendar_mcp.google_block_reason() is None


def test_rag_cut_only_when_index_has_drive(keys, tmp_path):
    con = sqlite3.connect(tmp_path / "rag.sqlite")
    con.execute("CREATE TABLE docs (path TEXT)")
    con.execute("INSERT INTO docs VALUES ('/h/projects/a.md')")
    con.commit()
    assert google_guard.narrow("rag-memory", gateway("rag-memory"), ["/h/drive"])[1] == ""
    con.execute("INSERT INTO docs VALUES ('/h/drive/x.md')")
    con.commit()
    assert google_guard.narrow("rag-memory", gateway("rag-memory"), ["/h/drive"])[0] is None


def test_messengers_and_browsers_are_left_for_the_owner(keys):
    for n in ("tg-owner", "tgbiz", "shared-browser", "playwright"):
        assert google_guard.narrow(n, gateway(n), []) == (gateway(n), "")


def test_account_zdr_relaxes_only_fresh_positive_line(keys, tmp_path):
    f = tmp_path / "data" / base_mcp.ZDR_FILE
    assert base_mcp.learns_on_data(OPENROUTER)
    f.write_text("**ZDR аккаунта OpenRouter:** ✗ аккаунт НЕ требует ZDR.\n", encoding="utf-8")
    assert base_mcp.learns_on_data(OPENROUTER)
    f.write_text("**ZDR аккаунта OpenRouter:** ✓ аккаунт требует ZDR.\n", encoding="utf-8")
    assert base_mcp.learns_on_data(OPENROUTER) is None
    assert base_mcp.learns_on_data({**OPENROUTER, "ANTHROPIC_MODEL": "x/y:free"})      # бесплатные — всё равно нет
    os.utime(f, (time.time() - 30 * 86400,) * 2)
    assert base_mcp.learns_on_data(OPENROUTER)                                        # старая проверка не считается


def test_connector_copy_of_the_rule_matches_the_core(keys, tmp_path):
    bases = ("", "https://openrouter.ai/api", "https://api.deepseek.com/anthropic", "https://integrate.api.nvidia.com/v1")
    names = ("", "claude-x", "deepseek/deepseek-v4", "deepseek-chat", "vendor/model", "x/y:free")
    marks = ({}, {"GAS_GOOGLE_OK": "1"}, {"GAS_CAL_GOOGLE_OK": "1"}, {"OPENROUTER_MODEL": "a/b"})
    for zdr in (False, True):
        if zdr:
            (tmp_path / "data" / base_mcp.ZDR_FILE).write_text("ZDR аккаунта OpenRouter: ✓\n", encoding="utf-8")
        for base in bases:
            for name in names:
                for mark in marks:
                    env = {"ANTHROPIC_BASE_URL": base, "ANTHROPIC_MODEL": name, **mark,
                           "GAS_PULT_DATA_DIR": str(tmp_path / "data")}
                    assert bool(_core.window_learns(env)) == bool(base_mcp.learns_on_data(env)), (zdr, env)
                    for prof in ("claude", "zai", "gigachat", "openrouter"):
                        env2 = {**env, "GAS_PULT_PROFILE": prof}
                        assert bool(_core.window_learns(env2)) == bool(base_mcp.learns_on_data(env2)), (zdr, env2)


def test_google_filter_is_closed_by_default(keys, tmp_path, monkeypatch):
    """Владелец 19.12: фильтр включён у любого профиля, кроме claude, zai и openrouter с deny+zdr; новый — тоже."""
    base = {"ANTHROPIC_BASE_URL": "http://gw.example/v1", "ANTHROPIC_MODEL": "some-model"}
    for prof in ("gigachat", "yandexgpt", "deepseek", "fcc", "invented-profile"):   # шлюзы без метки не ловились
        env = {**base, "GAS_PULT_PROFILE": prof}
        assert base_mcp.learns_on_data(env), prof
        assert _core.window_learns(env), prof
    for prof in ("claude", "zai"):
        assert base_mcp.learns_on_data({**base, "GAS_PULT_PROFILE": prof}) is None, prof
        assert _core.window_learns({**base, "GAS_PULT_PROFILE": prof}) is None, prof
    # openrouter: как прежде — только при deny+zdr
    orr = {"ANTHROPIC_BASE_URL": "https://openrouter.ai/api", "GAS_PULT_PROFILE": "openrouter"}
    assert base_mcp.learns_on_data(orr)
    assert base_mcp.learns_on_data({**orr, "GAS_GOOGLE_OK": "1"}) is None
    # реальные профили пульта: метку ставит models.env_of, у всех, кроме разрешённых, окно получает фильтр
    for p in models.PROFILES:
        env = models.env_of(p, "k", {})
        assert env["GAS_PULT_PROFILE"] == p["id"]
        if p["id"] in ("gigachat", "yandexgpt"):
            assert base_mcp.learns_on_data(env), p["id"]
        if p["id"] == "zai":
            assert base_mcp.learns_on_data(env) is None
    fake = {"id": "newmodel", "title": "N", "key": "n", "env": {"ANTHROPIC_BASE_URL": "http://x"}}
    assert base_mcp.learns_on_data(models.env_of(fake, "k", {}))
    # то, что получает окно: метка пропуска у почты/календаря и сервера Диска нет
    monkeypatch.setenv("GAS_PULT_PROFILE", "gigachat")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://gw.example/v1")
    assert base_mcp.google_block_reason()
