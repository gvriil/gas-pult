"""Небольшие журналы пульта на общем читателе (jsonl.rows/save): запись со «странным» знаком, битая строка и сбой диска
не стирают чужие записи и не глушат мост. Всё синтетическое, во временной папке."""

import asyncio
import contextlib
import json
import textwrap

import pytest

from gas_pult import adminlog, apitokens, bridge, chatlog, helper, jsonl, tgbiz_bot
from gas_pult import messengers as M
from gas_pult.workspace import shape

ODD = "до\u2028после\u2029ещё\u0085конец"        # по этим знакам делит str.splitlines(), а журнал — только по \n
BAD = '{"оборвано": \n'


def msg(i, text="привет", **kw):
    return {"id": f"m{i}", "chat": "a", "name": "А", "from": "А", "ts": float(i), "text": text, **kw}


def add(f, *rows):
    """Дописать строки как есть: записи — JSON без экранирования, строка — как пришла (битая)."""
    with open(f, "a", encoding="utf-8") as fh:
        fh.writelines(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False) + "\n" for x in rows)


# ---------- входящие мессенджеров ----------
def test_message_with_odd_separators_survives_every_rewrite(tmp_path):
    """Раньше при следующем же сообщении такая строка рвалась на куски и пропадала навсегда."""
    M.inbox_append(tmp_path, [msg(1, ODD)])
    M.inbox_append(tmp_path, [msg(2)])
    M.inbox_append(tmp_path, [msg(3), msg(1, ODD)])                       # повтор истории — без дублей
    assert [x["text"] for x in M.inbox_read(tmp_path)] == [ODD, "привет", "привет"]
    assert (tmp_path / "inbox.jsonl").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("fail", ["entries", "save"])
def test_disk_error_keeps_the_file_and_the_new_message(tmp_path, monkeypatch, capsys, fail):
    """Не прочиталось — прежний файл цел; не записалось — сообщение ждёт в памяти и ложится со следующим."""
    M.inbox_append(tmp_path, [msg(1)])
    before = (tmp_path / "inbox.jsonl").read_bytes()

    def broken(*a):
        raise OSError(28, "No space left on device")
    with monkeypatch.context() as m:
        m.setattr(jsonl, fail, broken)
        M.inbox_append(tmp_path, [msg(2, "тайна")])
        M.inbox_append(tmp_path, [msg(3)])
    assert (tmp_path / "inbox.jsonl").read_bytes() == before
    err = capsys.readouterr().err
    assert "не записались" in err and "тайна" not in err                  # в журнал службы — без текста
    M.inbox_append(tmp_path, [msg(4)])
    assert [x["id"] for x in M.inbox_read(tmp_path)] == ["m1", "m2", "m3", "m4"]
    M.inbox_append(tmp_path, [])
    assert len(M.inbox_read(tmp_path)) == 4                               # отложенное дописано один раз


def test_whatsapp_keeps_listening_after_a_bad_event(tmp_path, monkeypatch, capsys):
    """Раньше любая ошибка в одном событии молча останавливала чтение: «подключён», а сообщения не приходят."""
    from gas_pult.messengers import wa
    monkeypatch.setattr(wa, "LINE_MAX", 1 << 12)
    node = tmp_path / "node"
    node.write_text("#!/usr/bin/env python3\n" + textwrap.dedent("""
        import json, sys
        good = {"ev": "msg", "id": "A1", "chat": "49@s.whatsapp.net", "from": "Анна", "ts": 5, "text": "дошло"}
        bad = [{"ev": "msg", "ts": "вчера", "text": "тайна"}, {"ev": "names", "list": 7},
               {"ev": "msg", "text": "д" * 5000}]
        for x in ("не json", "[1]", *map(json.dumps, bad), json.dumps(good)):
            print(x, flush=True)
        for line in sys.stdin:
            pass
    """), encoding="utf-8")
    node.chmod(0o755)
    (tmp_path / "mods").mkdir()
    M.consent("whatsapp", 1, True)
    d = M.svc_dir("whatsapp")

    async def go():
        w = wa.WhatsApp(d, str(node), tmp_path / "mods")
        with contextlib.suppress(TimeoutError):                            # QR поддельный мост не выдаёт
            await asyncio.wait_for(w.link(), 1)
        for _ in range(100):
            if M.inbox_read(d):
                break
            await asyncio.sleep(0.05)
        alive = not w.reader.done()
        await w.stop()
        return alive
    assert asyncio.run(go())
    assert [x["text"] for x in M.inbox_read(d)] == ["дошло"]
    err = capsys.readouterr().err
    assert "событие «msg» пропущено: ValueError" in err and "тайна" not in err


def test_signal_message_with_odd_separators(tmp_path, monkeypatch):
    from gas_pult.messengers.signal_cli import Signal
    env = {"sourceNumber": "+4917", "sourceName": "Анна", "timestamp": 5000, "dataMessage": {"message": ODD}}
    s = Signal(tmp_path, "signal-cli")

    async def run(*a, **kw):
        return json.dumps({"envelope": env}, ensure_ascii=False) + "\n" + BAD
    monkeypatch.setattr(s, "_run", run)
    monkeypatch.setattr(s, "_number", lambda: "+4917")
    asyncio.run(s._receive())
    assert [x["text"] for x in M.inbox_read(tmp_path)] == [ODD]


# ---------- журналы панели и ботов: одна битая строка — минус одна запись, а не весь журнал ----------
def test_one_broken_line_does_not_empty_a_log(tmp_path, monkeypatch):
    log = apitokens.Log(tmp_path / "api.jsonl")
    log.write("t1", "GET", "/api/v1/a", 200)
    add(log.path, BAD)
    log.write("t1", "GET", "/api/v1/b", 200)
    assert [r["p"] for r in log.read("t1")] == ["/api/v1/a", "/api/v1/b"]

    hub = bridge.Hub(tmp_path / "bridge.jsonl", clock=lambda: 1000.0)
    call = {"method": "tools/call", "params": {"name": "browser_click"}}
    hub.journal("d1", call, {"result": {}})
    add(hub.log, BAD)
    hub.journal("d1", call, {"error": {"message": ODD}})
    assert [(r["ok"], r.get("err")) for r in hub.history("d1")] == [(False, ODD), (True, None)]

    monkeypatch.setattr(adminlog, "path", lambda: tmp_path / "admin.jsonl")
    add(tmp_path / "admin.jsonl", {"uid": 1, "n": 1}, BAD, {"uid": 2, "n": 2}, {"uid": 1, "n": 3, "what": ODD})
    assert [r["n"] for r in adminlog.tail(uid=1)] == [3, 1] and [r["n"] for r in adminlog.tail(2)] == [3, 2]

    log = chatlog.Log(tmp_path / "chat.jsonl")
    add(log.path, {"mid": "a", "ev": "sent", "ts": 1}, BAD, {"mid": "a", "ev": "read", "ts": 2, "why": ODD})
    assert [r["ev"] for r in log.trail("a")] == ["sent", "read"] == [r["ev"] for r in log.since(0, {"sent", "read"})]


def test_bridge_journal_error_does_not_break_the_call(tmp_path, monkeypatch, capsys):
    """Журнал не прочитался — действие на устройстве идёт, прежние записи целы."""
    hub = bridge.Hub(tmp_path / "bridge.jsonl", clock=lambda: 1000.0)
    call = {"method": "tools/call", "params": {"name": "browser_click"}}
    hub.journal("d1", call, {})
    with monkeypatch.context() as m:
        m.setattr(jsonl, "entries", lambda f, need=b"": (_ for _ in ()).throw(OSError(5, "I/O error")))
        hub.journal("d1", call, {})
    assert len(hub.history("d1")) == 1 and "bridge.jsonl" in capsys.readouterr().err


def test_old_rows_go_and_odd_ones_stay(tmp_path, monkeypatch):
    f = tmp_path / "updates.jsonl"
    monkeypatch.setattr(tgbiz_bot, "journal", lambda: f)
    now = 10.0 * tgbiz_bot.KEEP
    add(f, {"at": 1, "update": {"update_id": 1}}, BAD, {"at": now, "update": {"update_id": 2, "text": ODD}})
    assert [u["update_id"] for u in tgbiz_bot.read(now=now)] == [2]
    assert tgbiz_bot.prune(now=now) == 1 and tgbiz_bot.read(now=now)[0]["text"] == ODD
    same = f.stat().st_mtime_ns
    assert tgbiz_bot.prune(now=now) == 0 and f.stat().st_mtime_ns == same          # нечего убирать — не пишем

    log = helper.Log(tmp_path / "help.jsonl")
    add(log.path, {"t": "2020-01-01 00:00", "q": "старое"}, {"t": "2099-01-01 00:00", "q": ODD})
    log.purge()
    assert [r["q"] for r in log.read()] == [ODD]


def test_json_by_lines_is_recognised_with_odd_separators():
    rows = [{"имя": "а", "текст": ODD}, {"имя": "б", "текст": "обычный"}]
    kind, got, _ = shape.records("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
    assert kind == "json" and got == rows
