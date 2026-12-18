"""«Чёрный ящик» сообщений (P0 14.12: 33 тысячи знаков расшифровки пропали — пульт хранил только длину и отпечаток):
текст на диске до вставки, повтор не вставляется дважды и после перезапуска, подтверждение — по разговору агента."""

import json
import sqlite3
import stat

import pytest
from test_people_login import call, server  # noqa: F401 — тот же сервер панели

from gas_pult import outbox

LONG = "Расшифровка длинной записи. " * 1200                       # ~33 тысячи знаков, как 14.12


def test_accept_keeps_full_text_private_and_idempotent(tmp_path):
    rec = outbox.accept(tmp_path, "m1", LONG, wid="@132", uid=1, src="panel")
    assert rec["known"] is False and rec["status"] == "accepted" and rec["text"] == LONG
    assert stat.S_IMODE((tmp_path / "pult.sqlite3").stat().st_mode) == 0o600
    assert outbox.accept(tmp_path, "m1", LONG, wid="@132")["known"] is False   # ещё не вставлено — можно
    outbox.mark(tmp_path, "m1", "pasted", sid="s-1")
    again = outbox.accept(tmp_path, "m1", LONG, wid="@132")
    assert again["known"] is True and again["status"] == "pasted" and again["sid"] == "s-1"
    outbox.mark(tmp_path, "m1", "unconfirmed", "нет в разговоре")
    assert outbox.accept(tmp_path, "m1", LONG, wid="@140")["retry"] is True     # «Отправить ещё раз»
    assert outbox.states(tmp_path, ["m1", "нет"]) == {"m1": {"status": "accepted", "error": ""}}
    assert outbox.recent(tmp_path, wid="@140")[0]["text"] == LONG
    with pytest.raises(ValueError):
        outbox.mark(tmp_path, "m1", "готово")


def test_prune_after_retention(tmp_path):
    outbox.accept(tmp_path, "old", "старое", clock=lambda: 1000.0)
    outbox.accept(tmp_path, "new", "новое", clock=lambda: 40 * 86400.0)
    outbox._pruned.clear()
    outbox.prune(tmp_path, 30, clock=lambda: 40 * 86400.0)
    assert [r["mid"] for r in outbox.recent(tmp_path)] == ["new"]


def test_count_ignores_wrapping_and_guest_mark():
    from gas_pult.focus import guest_unmark
    text = "Где взять список комнат?\nМы только получили таблицу"
    items = [{"role": "assistant", "text": text}, {"role": "user", "text": text.replace("\n", "  \n ")}]
    assert outbox.count(items, text) == 1 and guest_unmark(text) == text
    assert outbox.count([], text) == 0 and outbox.count(items, "другое") == 0
    assert outbox.watchable(text) and not outbox.watchable("/compact") and not outbox.watchable(" !ls")


def run_watch(tmp_path, seen: list, baseline=0):
    outbox.accept(tmp_path, "m", "текст")
    t = [0.0]

    def sleep(s):
        t[0] += s
    state = outbox.watch(tmp_path, "m", "текст", lambda: seen.pop(0) if len(seen) > 1 else seen[0], baseline,
                         sleep=sleep, clock=lambda: t[0])
    return state, t[0]


def test_watch_confirms_only_by_journal(tmp_path):
    assert run_watch(tmp_path, [(0, False, ""), (1, False, "s")]) == ("confirmed", 3.0)
    assert outbox.get(tmp_path, "m")["sid"] == "s"


def test_watch_marks_swallowed_paste_unconfirmed(tmp_path):
    state, took = run_watch(tmp_path, [(0, False, "")])
    assert state == "unconfirmed" and took == 30.0
    assert outbox.get(tmp_path, "m")["text"] == "текст"                  # текст цел


def test_watch_waits_while_agent_busy(tmp_path):
    """Ход идёт — сообщение в очереди агента: «не дошло» не говорим, пока он занят."""
    seen = [(0, True, "")] * 30 + [(1, False, "")]
    state, took = run_watch(tmp_path, seen)
    assert state == "confirmed" and took > 250
    assert run_watch(tmp_path, [None])[0] == "unconfirmed"               # окна больше нет


def test_send_stores_text_before_paste(server, monkeypatch):  # noqa: F811
    panel, base = server
    owner = panel.auth.issue(1)
    seen = []
    monkeypatch.setattr(panel, "window", lambda wid: {"id": wid, "path": "/tmp", "name": "w", "sid": ""})
    monkeypatch.setattr(panel, "confirm_delivery", lambda w, mid, text, base_n: seen.append(("watch", mid)))

    def broken(w, text, mid=""):                          # в окно не вставилось — текст уже на диске
        seen.append(("paste", outbox.get(panel.cfg.data, mid)["status"]))
        raise RuntimeError("tmux упал")
    monkeypatch.setattr(panel, "send", broken)
    code, d, _ = call(base, "/api/send", {"w": "@1", "text": LONG, "id": "m-1"}, owner)
    assert code >= 400 and seen == [("paste", "accepted")]
    rec = outbox.get(panel.cfg.data, "m-1")
    assert rec["status"] == "failed" and "tmux упал" in rec["error"] and rec["text"] == LONG.strip()

    monkeypatch.setattr(panel, "send", lambda w, text, mid="": seen.append(("sent", mid)) and False)
    code, d, _ = call(base, "/api/send", {"w": "@1", "text": LONG, "id": "m-1"}, owner)     # «ещё раз» — тем же id
    assert code == 200 and d["state"] == "pasted" and ("watch", "m-1") in seen
    outbox.mark(panel.cfg.data, "m-1", "pasted")
    n = len(seen)
    code, d, _ = call(base, "/api/send", {"w": "@1", "text": LONG, "id": "m-1"}, owner)
    assert d["dup"] is True and len(seen) == n                                          # второй раз не вставили


def test_outbox_api_owner_only(server):  # noqa: F811
    panel, base = server
    outbox.accept(panel.cfg.data, "m-9", "секретный текст", wid="@1")
    code, d, _ = call(base, "/api/outbox", token=panel.auth.issue(1))
    assert code == 200 and d["messages"][0]["text"] == "секретный текст"
    assert call(base, "/api/outbox", token=panel.auth.issue(2))[0] == 403            # участнику — нет


def test_sends_survive_broken_database(server, monkeypatch):  # noqa: F811
    panel, base = server

    def boom(*a, **kw):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(outbox, "accept", boom)
    monkeypatch.setattr(panel, "confirm_delivery", lambda *a: None)
    code, d, _ = call(base, "/api/send", {"w": "@1", "text": "привет", "id": "m-2"}, panel.auth.issue(1))
    assert code == 200 and d["ok"]


def test_unconfirmed_clears_delivered_status(monkeypatch, tmp_path):
    """Агент «проглотил» вставку: в разговоре сообщения нет → ``unconfirmed``, «Доставлено» в статусе снимается."""
    from gas_pult import activity, webapp
    from gas_pult.config import Config
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    w = {"id": "@7", "path": "/tmp", "sid": "", "harness": "pi"}
    p.pult.sends = sends = activity.Sends()
    sends.sent("@7", "привет")
    monkeypatch.setattr(p.tmux, "window", lambda wid: w)
    monkeypatch.setattr(p, "delivery_items", lambda cur: ([], ""))
    monkeypatch.setattr(p, "agent_busy", lambda cur: False)
    monkeypatch.setattr(outbox, "CHECK", (0.0,))
    threads = []
    monkeypatch.setattr("threading.Thread.start", lambda self: threads.append(self))
    outbox.accept(tmp_path, "m-u", "привет", wid="@7")
    p.confirm_delivery(w, "m-u", "привет", 0)
    assert outbox.get(tmp_path, "m-u")["status"] == "pasted" and len(threads) == 1
    threads[0].run()
    assert outbox.get(tmp_path, "m-u")["status"] == "unconfirmed" and sends.get("@7") is None


@pytest.mark.parametrize("arrived, status", [(True, "confirmed"), (False, "unconfirmed")])
def test_model_changed_right_after_sending(monkeypatch, tmp_path, arrived, status):
    """Отправили и сразу сменили модель: чат ведёт уже другая сессия. Сообщение ищем в той, куда отправили: иначе —
    ложное «Не дошло», «Отправить ещё раз» и второе действие (стенд 17.12: 30 из 88)."""
    from gas_pult import transcripts, webapp
    from gas_pult.config import Config
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    old, new = "0cf4a7d2-3b1e-4f5a-9c86-2d7e8f901a2b", "1df5b8e3-4c2f-4a6b-8d97-3e8f9a012b3c"
    journal = transcripts.project_dir("/p/a") / f"{old}.jsonl"
    journal.parent.mkdir(parents=True)
    said = {"type": "user", "uuid": new, "timestamp": "2026-12-17T10:00:00Z", "message": {
        "role": "user", "content": "Заплати поставщику" if arrived else "другое"}}
    journal.write_text(json.dumps(said, ensure_ascii=False) + "\n", encoding="utf-8")
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    monkeypatch.setattr(p.tmux, "window", lambda wid: None)
    monkeypatch.setattr(p.tmux, "windows", lambda: [{"id": "@8", "path": "/p/a", "sid": new}])
    monkeypatch.setattr(outbox, "CHECK", (0.0,))
    threads = []
    monkeypatch.setattr("threading.Thread.start", lambda self: threads.append(self))
    outbox.accept(tmp_path, "m-s", "Заплати поставщику", wid="@7")
    p.confirm_delivery({"id": "@7", "path": "/p/a", "sid": old}, "m-s", "Заплати поставщику", 0)
    threads[0].run()
    assert outbox.get(tmp_path, "m-s")["status"] == status


@pytest.mark.parametrize(("box", "eats", "presses"), [
    ("Проверь отчёт по навигации и пришли список", 0, 1), ("Проверь отчёт по навигации и пришли список", 1, 2),
    ("Проверь отчёт по навигации и пришли список", 99, 3), ("чужой черновик", 0, 0)])
def test_lost_enter_in_agent_box(monkeypatch, tmp_path, box, eats, presses):
    """agy/Codex: текст остался в поле ввода — пульт нажимает Enter, пока он там (не больше трёх раз: холодный Codex
    теряет и второй); ушёл — больше не жмёт. В диалог и в чужой черновик — нет."""
    from gas_pult import webapp
    from gas_pult.config import Config
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    text = "Проверь отчёт по навигации и пришли список"
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    w = {"id": "@7", "path": "/tmp", "sid": "", "harness": "codex"}
    keys = []
    monkeypatch.setattr(p.tmux, "window", lambda wid: w)
    monkeypatch.setattr(p.tmux, "screen", lambda wid, n=25: [
        f"› {box if len(keys) <= eats else 'Ask Codex to do anything'}", "  GPT · ~/p"])
    monkeypatch.setattr(p.tmux, "keys", lambda wid, k: keys.append(k))
    monkeypatch.setattr(p, "delivery_items", lambda cur: ([], ""))
    monkeypatch.setattr(p, "agent_busy", lambda cur: False)
    monkeypatch.setattr(outbox, "CHECK", (0.0,) * 7)
    threads = []
    monkeypatch.setattr("threading.Thread.start", lambda self: threads.append(self))
    outbox.accept(tmp_path, "m-e", text, wid="@7")
    p.confirm_delivery(w, "m-e", text, 0)
    threads[0].run()
    assert keys == ["Enter"] * presses


def test_lost_enter_is_seen_under_the_guest_mark():
    """Сообщение по ссылке: первую строку поля Codex занимает пометка агенту — текст человека ниже. Экран — как был на
    стенде 17.12: пульт писал «Не дошло», а текст ждал Enter."""
    from pathlib import Path

    from gas_pult import harness
    scr = (Path(__file__).parent / "fixtures/codex_screens/lost_enter.txt").read_text(encoding="utf-8")
    box = harness.HARNESSES["codex"].input_box([x.rstrip() for x in scr.splitlines() if x.strip()])
    assert outbox.in_box(box, "Сколько паллет в зале? Ответь одной строкой.") and "GPT-6.3" not in box
    assert not outbox.in_box(box, "Сколько коробок?")
