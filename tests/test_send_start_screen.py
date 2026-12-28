"""P0 28.12: сообщение, отправленное в только что открытое окно, пропало — вставка ушла в стартовый экран Claude
(«Press Enter to continue»), а пульт принял пустое поле за отправку. Теперь: на стартовом экране текст не вставляется,
а ждёт в очереди (``outbox``: ``queued``) и уходит сам, один раз; не дождались — «Не дошло» видно с любого устройства
и после перезагрузки; повтор не даёт дублей. Владелец и человек пространства (0015). Данные выдуманные."""

import time
from types import SimpleNamespace

import pytest
from test_people_login import call, server  # noqa: F401 — тот же сервер панели
from test_tenant_testers import (  # noqa: F401 — world: фикстура пространства
    TESTER,
    open_tester_session,
    world,
)
from test_tenant_testers import call as tcall

from gas_pult import outbox
from gas_pult.botparts.base import StartScreen
from gas_pult.botparts.windows import WindowsPart

START = """ Login successful. Press Enter to continue…

──────────────────────────────
❯
──────────────────────────────
  ⏵⏵ auto mode on"""
READY = "● готово\n──────\n❯ \n──────\n  ⏵⏵ auto mode on"
TEXT = "Синтетическое сообщение для проверки очереди"


def part(screens):
    p = WindowsPart.__new__(WindowsPart)
    it = iter(screens)
    last = [screens[0]]

    def screen(wid, n=40):
        last[0] = next(it, last[0])
        return last[0].splitlines()
    p.tmux = SimpleNamespace(window=lambda wid: {"id": wid, "harness": "claude"}, keys=lambda *a: None, screen=screen)
    return p


def test_text_is_not_typed_into_the_start_screen():
    """Старый код видел «❯» и вставлял текст в стартовый экран; новый — StartScreen (ни клавиш, ни вставки)."""
    p = part([START])
    with pytest.raises(StartScreen):
        p.ready_for_text("@1", limit=2)
    assert not p.start_ready("@1")
    assert part([READY]).start_ready("@1")
    part([READY]).ready_for_text("@1", limit=2)                        # обычное окно — как раньше


def test_window_without_input_box_waits_instead_of_a_plain_error():
    p = part(["Welcome to Claude Code\nChoose the text style\n"])
    p.tmux.window = lambda wid: {"id": wid, "harness": "claude"}
    import gas_pult.botparts.windows as W
    old, W.time = W.time, SimpleNamespace(sleep=lambda s: None, time=time.time, monotonic=time.monotonic)
    try:
        with pytest.raises(StartScreen):
            p.ready_for_text("@1", limit=3)
    finally:
        W.time = old


def test_owner_message_waits_in_the_queue_then_goes_once(server, monkeypatch):  # noqa: F811
    panel, base = server
    owner = panel.auth.issue(1)
    log = []
    ready = {"yes": False}
    monkeypatch.setattr(panel, "window", lambda wid: {"id": wid, "path": "/tmp", "name": "w", "sid": ""})
    monkeypatch.setattr(panel.tmux, "window", lambda wid: {"id": wid, "path": "/tmp", "name": "w", "sid": ""})
    monkeypatch.setattr(panel, "confirm_delivery", lambda w, mid, text, base_n: log.append(("watch", mid)))
    monkeypatch.setattr(panel.pult, "start_ready", lambda wid: ready["yes"])

    def send(w, text, mid=""):
        if not ready["yes"]:
            raise StartScreen("стартовый экран")
        log.append(("paste", mid, text))
        return False
    monkeypatch.setattr(panel, "send", send)
    monkeypatch.setattr(panel, "QUEUE_STEP", 0.02)
    code, d, _ = call(base, "/api/send", {"w": "@1", "text": TEXT, "id": "q-1"}, owner)
    assert code == 200 and d["queued"] is True and d["state"] == "queued"
    assert outbox.get(panel.cfg.data, "q-1")["status"] == "queued" and not log        # ничего не вставлено
    code, d, _ = call(base, "/api/send", {"w": "@1", "text": TEXT, "id": "q-1"}, owner)  # повтор страницы
    assert d["dup"] is True and not log
    ready["yes"] = True
    deadline = time.time() + 5
    while time.time() < deadline and ("watch", "q-1") not in log:
        time.sleep(0.02)
    assert log == [("paste", "q-1", TEXT), ("watch", "q-1")]                                    # ушло само, один раз


def test_queue_gives_up_as_unconfirmed_and_is_visible_from_another_device(server, monkeypatch):  # noqa: F811
    panel, base = server
    owner = panel.auth.issue(1)
    monkeypatch.setattr(panel.tmux, "window", lambda wid: {"id": wid, "path": "/tmp", "name": "w", "sid": ""})
    monkeypatch.setattr(panel, "window", lambda wid: {"id": wid, "path": "/tmp", "name": "w", "sid": ""})
    monkeypatch.setattr(panel.pult, "start_ready", lambda wid: False)
    monkeypatch.setattr(panel, "send", lambda w, t, mid="": (_ for _ in ()).throw(StartScreen("стартовый экран")))
    monkeypatch.setattr(panel, "QUEUE_STEP", 0.01)
    monkeypatch.setattr(panel, "QUEUE_WAIT", 0.1)
    call(base, "/api/send", {"w": "@1", "text": TEXT, "id": "q-2"}, owner)
    deadline = time.time() + 5
    while time.time() < deadline and outbox.get(panel.cfg.data, "q-2")["status"] == "queued":
        time.sleep(0.02)
    assert outbox.get(panel.cfg.data, "q-2")["status"] == "unconfirmed"
    monkeypatch.setattr(panel, "activity", lambda wid: {"phase": "idle"})
    code, d, _ = call(base, "/api/activity?lost=1&w=%401", token=owner)        # другое устройство, пустая очередь
    assert code == 200
    assert [(m["id"], m["text"], m["status"]) for m in d["lost"]] == [("q-2", TEXT, "unconfirmed")]
    code, d, _ = call(base, "/api/activity?w=%401", token=owner)                              # без lost — как раньше
    assert "lost" not in d
    # «Отправить ещё раз» тем же id: после успешной вставки из списка не дошедших уходит
    monkeypatch.setattr(panel, "send", lambda w, t, mid="": False)
    monkeypatch.setattr(panel, "confirm_delivery", lambda *a: None)
    code, d, _ = call(base, "/api/send", {"w": "@1", "text": TEXT, "id": "q-2"}, owner)
    assert code == 200 and d["state"] == "pasted"
    assert call(base, "/api/activity?lost=1&w=%401", token=owner)[1]["lost"] == []


def test_stale_queue_after_restart_shows_as_lost_and_failed_sync_errors_do_not(tmp_path):
    data = tmp_path
    for mid, status in (("a", "queued"), ("b", "failed"), ("c", "unconfirmed"), ("d", "confirmed")):
        outbox.accept(data, mid, "текст " + mid, wid="@1", uid=7)
        outbox.mark(data, mid, status)
    now = time.time()
    got = outbox.lost(data, "@1", 7, clock=lambda: now)
    assert [m["id"] for m in got] == ["c"]                    # очередь свежая, failed показала страница
    got = outbox.lost(data, "@1", 7, clock=lambda: now + outbox.QUEUE_STALE + 5)
    assert sorted(m["id"] for m in got) == ["a", "c"]  # очередь потеряна (перезапуск)
    assert outbox.lost(data, "@1", 8, clock=lambda: now) == [] and outbox.lost(data, "@2", 7) == []     # чужие — нет
    assert [m["id"] for m in outbox.lost(data, "@1", None, clock=lambda: now)] == ["c"]                 # владелец — все


def test_space_member_message_waits_and_is_visible_only_to_the_author(world, monkeypatch):  # noqa: F811
    """Человек пространства (0015): то же поведение; чужой человек и чужое пространство «не дошедшее» не видят."""
    w = world
    wid = open_tester_session(w)
    panel = w["p"]
    monkeypatch.setattr(panel.pult, "start_ready", lambda x: False)

    def send(win, text, mid=""):
        raise StartScreen("стартовый экран")
    monkeypatch.setattr(panel, "send", send)
    monkeypatch.setattr(panel, "QUEUE_STEP", 0.01)
    monkeypatch.setattr(panel, "QUEUE_WAIT", 0.1)
    code, d = tcall(w, "/api/send", {"w": wid, "text": TEXT, "id": "s-1"}, TESTER)
    assert code == 200 and d["queued"] is True
    deadline = time.time() + 5
    while time.time() < deadline and outbox.get(panel.cfg.data, "s-1")["status"] == "queued":
        time.sleep(0.02)
    code, d = tcall(w, "/api/activity?lost=1&w=" + wid.replace(":", "%3A").replace("@", "%40"), None, TESTER)
    assert code == 200 and [m["id"] for m in d["lost"]] == ["s-1"]
