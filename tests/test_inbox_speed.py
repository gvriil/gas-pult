"""«Входящие» быстро (26.12, владелец: «долго грузится»): мосты и ящики опрашиваются одновременно, молчащий
мост — строкой «не отвечает», лента в кэше на минуту (устаревшая отдаётся сразу, обновляется фоном)."""
import time

from gas_pult import inbox, mailsetup
from gas_pult import messengers as M


def _bridges(monkeypatch, delays):
    """Мосты-заглушки: сервис → (задержка, ответ или ошибка)."""
    monkeypatch.setattr(M, "SERVICES", tuple(delays))
    monkeypatch.setattr(M, "consented", lambda svc: True)
    monkeypatch.setattr(M, "account", lambda svc: True)
    monkeypatch.setitem(M.TITLES, "slow", "MAX")
    monkeypatch.setitem(M.TITLES, "fast", "WhatsApp")

    def call(svc, op, timeout=0, **kw):
        d, res = delays[svc]
        time.sleep(d)
        if isinstance(res, Exception):
            raise res
        return {"items": res}
    monkeypatch.setattr(M, "call", call)


def test_bridges_polled_in_parallel_and_silent_one_is_reported(monkeypatch):
    _bridges(monkeypatch, {"slow": (0.6, M.BridgeError("нет ответа")),
                           "fast": (0.0, [{"chat": "1", "id": "a", "text": "привет", "ts": 5, "from": "Анна"}])})
    t0 = time.time()
    items, status = M.recent(0, timeout=3)
    assert [x["svc"] for x in items] == ["fast"]
    assert {s["id"]: s["state"] for s in status} == {"msg:slow": "error", "msg:fast": "ok"}
    assert time.time() - t0 < 1.0


def test_two_slow_bridges_cost_one_wait_not_two(monkeypatch):
    _bridges(monkeypatch, {"slow": (0.5, []), "fast": (0.5, [])})
    t0 = time.time()
    M.recent(0, timeout=3)
    assert time.time() - t0 < 0.95


def test_mail_boxes_polled_in_parallel(monkeypatch, tmp_path):
    for n in "abc":
        (tmp_path / f"mail-{n}.json").write_text("{}")
    monkeypatch.setattr(mailsetup, "key_dir", lambda: tmp_path)

    def box(p, since, limit):
        time.sleep(0.4)
        return [{"id": "1", "box": p.name[5:-5], "from": "x", "subject": "s", "ts": ord(p.name[5])}]
    monkeypatch.setattr(mailsetup, "_unseen_box", box)
    t0 = time.time()
    got = mailsetup.unseen()
    assert [m["box"] for m in got] == ["c", "b", "a"] and time.time() - t0 < 0.9


def test_feed_cache_fresh_stale_and_problem_line(monkeypatch, tmp_path):
    inbox.forget()
    calls = []
    row = {"id": "whatsapp:1:a", "svc": "whatsapp", "chat": "1", "from": "Анна", "ts": 100.0, "line": "привет",
           "reply": True}

    def gather_ex(now=None, mail=True):
        calls.append(1)
        return [dict(row)], [{"svc": "max", "title": "MAX"}]
    monkeypatch.setattr(inbox, "gather_ex", gather_ex)
    f = inbox.feed(tmp_path, now=1000.0)
    assert f["problems"] == [{"svc": "max", "title": "MAX"}] and len(calls) == 1
    inbox.feed(tmp_path, now=1010.0)                        # свежая — без опроса
    assert len(calls) == 1
    inbox.feed(tmp_path, now=1000.0 + inbox.FRESH + 5)      # устаревшая — отдаём сразу, обновление фоном
    for _ in range(50):
        if len(calls) == 2:
            break
        time.sleep(0.05)
    assert len(calls) == 2
    inbox.forget()


def test_panel_shows_non_responding_channel():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "inbox.js").read_text("utf-8")
    assert "data.problems" in js and "не отвечает" in js


def test_slow_bridge_rows_arrive_into_cache_later(monkeypatch, tmp_path):
    inbox.forget()
    row = {"chat": "1", "id": "m1", "text": "из MAX", "ts": 50, "from": "Игорь"}

    def recent(since, timeout=12.0, only=None):
        if only:                                            # долгий опрос — мост наконец ответил
            time.sleep(0.4)
            return [{**row, "svc": "maxweb"}], [{"id": "msg:maxweb", "state": "ok"}]
        return [], [{"id": "msg:maxweb", "label": "MAX", "state": "error", "note": "время вышло"}]
    monkeypatch.setattr(M, "recent", recent)
    monkeypatch.setattr(inbox, "_mail_rows", lambda: [])
    monkeypatch.setitem(M.TITLES, "maxweb", "MAX")
    f = inbox.feed(tmp_path, now=1000.0)
    assert f["problems"] and f["items"] == []              # на экране — «MAX не отвечает», остальное сразу
    for _ in range(60):
        rows, problems = inbox.cached(1010.0)
        if rows:
            break
        time.sleep(0.05)
    assert [r["line"] for r in rows] == ["из MAX"] and problems == []
    inbox.forget()


def test_bridges_and_mail_run_at_once(monkeypatch):
    inbox.forget()

    def recent(since, timeout=12.0, only=None):
        time.sleep(0.5)
        return [], []

    def mail():
        time.sleep(0.5)
        return []
    monkeypatch.setattr(M, "recent", recent)
    monkeypatch.setattr(inbox, "_mail_rows", mail)
    t0 = time.time()
    inbox.gather_ex(1000.0)
    assert time.time() - t0 < 0.9


def test_warm_tick_refreshes_only_recently_used_and_stale(monkeypatch, tmp_path):
    inbox.forget()
    calls = []
    monkeypatch.setattr(inbox, "gather_ex", lambda now=None, mail=True: (calls.append(1) or [], []))
    assert inbox.warm_tick(5000.0) == []                       # никто не смотрел — не греем
    inbox.cached(1000.0)                                       # посмотрели: первый опрос
    assert len(calls) == 1
    assert inbox.warm_tick(1000.0 + 10) == []                  # свежая — не греем
    t = time.time()
    assert inbox.warm_tick(1000.0 + 50) == ["owner"]           # устаревает — прогрев
    for _ in range(40):
        if len(calls) >= 2:
            break
        time.sleep(0.05)
    assert len(calls) == 2
    inbox._used["owner"] = (t - inbox.WARM_FOR - 1, inbox._used["owner"][1])
    assert inbox.warm_tick(time.time()) == [] and "owner" not in inbox._used     # давно не смотрели — перестаём
    inbox.forget()


def test_warm_owner_prepares_feed_at_start(monkeypatch):
    inbox.forget()
    monkeypatch.setattr(inbox, "gather_ex", lambda now=None, mail=True: ([{"id": "x", "svc": "mail", "ts": 1.0}], []))
    inbox.warm_owner()
    for _ in range(40):
        if inbox._cache.get("owner", {}).get("rows"):
            break
        time.sleep(0.05)
    assert [r["id"] for r in inbox._cache["owner"]["rows"]] == ["x"]
    inbox.forget()
