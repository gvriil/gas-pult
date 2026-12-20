"""Напоминания в пространстве клиента (space_remind.py): команда ``napomni`` внутри пространства — отдельная программа
на стандартной библиотеке; пульт раз в минуту забирает наступившие и шлёт их только людям этого пространства."""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from gas_pult import space_remind
from gas_pult.botparts.monitor import MonitorPart

MSK = ZoneInfo("Europe/Moscow")


@pytest.fixture
def napomni(tmp_path):
    """``napomni`` как в пространстве: свой файл, свой HOME, без пакета gas_pult на пути."""
    exe = tmp_path / "napomni"
    exe.write_text(space_remind.source(), encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()

    def run(*args):
        env = {"HOME": str(home), "PATH": os.environ.get("PATH", ""), "TZ": "UTC"}
        r = subprocess.run([sys.executable, "-I", str(exe), *args], capture_output=True, text=True, env=env,
                           cwd=str(tmp_path), timeout=30)
        return r.returncode, r.stdout + r.stderr
    run.home = home
    return run


def soon(minutes=1):
    return (datetime.now(MSK) + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")


def test_add_list_dup_move_cancel(napomni):
    assert napomni("tz", "Europe/Moscow")[0] == 0
    at = soon(60 * 24)
    code, out = napomni("Уточнить у Саши смету по летней террасе", "--at", at, "--personal")
    assert code == 0 and out.startswith("напомню: ") and "(Europe/Moscow) · личное · id " in out, out
    tid = out.rsplit("id ", 1)[1].strip()
    code, out = napomni("уточнить у  Саши смету по летней террасе", "--at", at, "--personal")
    assert "уже стоит" in out and tid in out                                    # без дубля
    code, out = napomni("list", "терраса")
    assert code == 0 and tid in out and "личное" in out                         # «Что у меня по террасе?»
    assert napomni("list", "банк")[1].strip() == "ничего не найдено"
    code, out = napomni("move", tid, "--at", soon(60 * 48))
    assert code == 0 and out.startswith("перенесено, напомню: ")
    assert napomni("cancel", tid)[0] == 0
    assert napomni("list")[1].strip() == "напоминаний нет"
    data = json.loads((napomni.home / ".lagoda" / "reminders.json").read_text())
    assert len(data) == 1 and data[0]["status"] == "done"
    assert oct((napomni.home / ".lagoda" / "reminders.json").stat().st_mode & 0o777) == "0o600"


def test_refuses_past_unclear_and_bad_zone(napomni):
    assert "уже прошло" in napomni("x", "--at", "2020-01-01 10:00", "--tz", "Europe/Moscow")[1]
    assert "ГГГГ-ММ-ДД ЧЧ:ММ" in napomni("x", "--at", "завтра в десять")[1]
    assert "часовой пояс" in napomni("x", "--at", soon(90), "--tz", "Moscow/Nowhere")[1]
    assert "когда напомнить" in napomni("x")[1]
    assert not (napomni.home / ".lagoda" / "reminders.json").exists()


def test_due_marks_once(napomni):
    reminders = napomni.home / ".lagoda" / "reminders.json"
    napomni("Позвонить в банк", "--at", soon(90), "--tz", "Europe/Moscow")
    data = json.loads(reminders.read_text())
    data[0]["remind_at"] = "2026-01-01T10:00"                                  # срок наступил
    reminders.write_text(json.dumps(data))
    out = napomni("due")[1]
    res = json.loads(out.strip().splitlines()[-1][len(space_remind.TAG):])
    assert res["v"] == space_remind.VERSION and len(res["sent"]) == 1
    assert res["sent"][0]["text"].startswith("Напоминание (опоздало, просили на 01.01 10:00): Позвонить в банк")
    again = json.loads(napomni("due")[1].strip().splitlines()[-1][len(space_remind.TAG):])
    assert again["sent"] == []                                                  # второй раз — ничего


def test_collect_installs_when_missing(monkeypatch):
    calls, installed = [], []

    def sh(slug, script, timeout=30):
        calls.append(script)
        if not installed:
            return space_remind.TAG + '{"v": 0}\n'
        sent = [{"id": "a1", "text": "Напоминание: x"}]
        return space_remind.TAG + json.dumps({"v": space_remind.VERSION, "sent": sent})
    monkeypatch.setattr(space_remind.space_sessions, "sh", sh)
    monkeypatch.setattr(space_remind, "install", lambda slug, timeout=30: installed.append(slug))
    assert space_remind.collect("alex") == [{"id": "a1", "text": "Напоминание: x"}]
    assert installed == ["alex"] and len(calls) == 2


def test_hint_block_replaced_not_duplicated(tmp_path):
    md = tmp_path / "CLAUDE.md"
    md.write_text("# Моё\n")
    p = {"src": "#!/usr/bin/env python3\n", "hint": space_remind.HINT, "begin": space_remind.HINT_BEGIN,
         "end": space_remind.HINT_END, "claude": str(tmp_path)}
    env = {"HOME": str(tmp_path), "PATH": os.environ.get("PATH", "")}
    for _ in range(2):
        r = subprocess.run([sys.executable, "-I", "-c", space_remind.INSTALL], input=json.dumps(p), text=True,
                           capture_output=True, env=env, timeout=30)
        assert r.returncode == 0 and '"ok": true' in r.stdout, r.stderr
    text = md.read_text()
    assert text.startswith("# Моё") and text.count(space_remind.HINT_BEGIN) == 1 and "napomni list" in text
    assert os.access(tmp_path / ".local" / "bin" / "napomni", os.X_OK)


def test_bot_sends_only_to_space_people(monkeypatch):
    ppl = SimpleNamespace(list=lambda: [{"id": 11, "tenant": "alex", "role": "member"},
                                        {"id": 22, "tenant": "other", "role": "member"},
                                        {"id": 33, "role": "member"}])
    monkeypatch.setattr("gas_pult.botparts.monitor.tenants.enabled", lambda *a, **k: True)
    got = {"alex": [{"id": "a1", "text": "Напоминание: смета"}], "other": []}
    monkeypatch.setattr(space_remind, "collect", lambda slug: got[slug])
    sent, pushed = [], []
    bot = SimpleNamespace(people=ppl, channels=lambda uid, kind: {"telegram", "push"},
                          send=lambda uid, text: sent.append((uid, text)),
                          push_one=lambda uid, text: pushed.append((uid, text)) or 1,
                          panel_notice=lambda *a: None)
    assert MonitorPart.space_remind_tick(bot, datetime.now(MSK)) == 1
    assert sent == [(11, "Напоминание: смета")] and pushed == [(11, "Напоминание: смета")]


def test_bot_skips_when_spaces_off(monkeypatch):
    monkeypatch.setattr("gas_pult.botparts.monitor.tenants.enabled", lambda *a, **k: False)
    bot = SimpleNamespace(people=SimpleNamespace(list=lambda: 1 / 0))
    assert MonitorPart.space_remind_tick(bot, datetime.now(MSK)) == 0
