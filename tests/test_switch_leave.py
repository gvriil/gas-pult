"""Смена модели закрывает прежнее окно — одно правило для панели и бота (``Pult.leave``); P0 16.12.

До этого: «Claude не вышел за 20 с» ровно тогда, когда поставщик не отвечает; бот обрывал фоновые задачи без спроса.
"""

import subprocess
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gas_pult import session_ops, webapp
from gas_pult.botparts import windows
from gas_pult.config import Config

BUSY, IDLE, ASK = ["✻ Думаю… (esc to interrupt)"], ["❯ "], ["Do you want to proceed?", " ❯ 1. Yes", "   2. No"]


class Tmux:
    def __init__(self, screen):
        self.scr, self.sent, self.killed, self.alive = screen, [], [], True

    def screen(self, wid, n=40):
        return self.scr

    def keys(self, wid, *ks):
        self.sent += ks
        if "Escape" in ks and self.scr is BUSY:
            self.scr = IDLE

    def kill(self, wid):
        self.killed.append(wid)
        self.alive = False

    def window(self, wid):
        return {"id": wid} if self.alive else None


@pytest.fixture
def pult(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(windows, "tty_procs", lambda ttys: {})

    def make(screen, result="closed"):
        p = windows.WindowsPart.__new__(windows.WindowsPart)
        p.tmux, p.waits = Tmux(screen), []

        def quit_ex(w, wait=None):
            p.waits.append(wait)
            if result == "closed":
                p.tmux.alive = False
            return {"result": result, "draft": ""}
        p.quit_ex = quit_ex
        return p
    return make


def test_busy_agent_is_interrupted_and_leaves(pult):
    p = pult(BUSY)
    assert p.leave({"id": "@1"}) == "closed" and p.tmux.sent == ["Escape"] and p.tmux.killed == []
    assert p.waits == [p.SWITCH_WAIT] and p.SWITCH_WAIT < p.QUIT_WAIT


def test_stuck_agent_is_closed_anyway(pult):
    """Поставщик не отвечает, Claude Code повторяет запрос и /exit не слышит — окно закрываем, а не отказываем."""
    p = pult(IDLE, "busy")
    assert p.leave({"id": "@1"}) == "closed" and p.tmux.killed == ["@1"]


def test_question_is_never_answered_for_the_person(pult):
    p = pult(ASK)
    assert p.leave({"id": "@1"}) == "closed" and p.tmux.sent == [] and p.waits == [] and p.tmux.killed == ["@1"]


def test_background_tasks_stop_only_with_consent(pult):
    p = pult(IDLE, "background")
    assert p.leave({"id": "@1"}) == "background" and p.tmux.killed == []
    assert p.leave({"id": "@1"}, force=True) == "closed" and p.tmux.killed == ["@1"]


def test_old_process_is_gone_before_the_new_one_starts(pult, monkeypatch):
    """T07/T21: процесс прежней модели живёт после закрытия окна — останавливаем, запоздалого ответа не будет."""
    stubborn = subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGHUP, "
                                 "signal.SIG_IGN); time.sleep(60)"])
    monkeypatch.setattr(windows, "tty_procs", lambda ttys: {"pts/9": [[str(stubborn.pid), "claude"]]})
    p = pult(IDLE)
    monkeypatch.setattr(p, "_gone", lambda pids: windows.WindowsPart._gone(pids, wait=0.2), raising=False)
    assert p.leave({"id": "@1", "tty": "/dev/pts/9"}) == "closed" and stubborn.wait(5) == -9


def test_panel_asks_before_stopping_background_tasks(tmp_path, monkeypatch):
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    left = []
    monkeypatch.setattr(p.pult, "leave",
                        lambda w, force=False: left.append(force) or ("closed" if force else "background"))
    with pytest.raises(session_ops.NeedForce, match="фоновые задачи"):
        p.leave({"id": "@1"})
    assert p.leave({"id": "@1"}, True) is None and left == [False, True]


# ---------- e2e: демо, 390 и 1440 ----------

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
NOTE = "Дальше чат ведёт Kimi K2.7 Code (OpenRouter). Передано: весь разговор — 12 сообщ."
SPY = """(note) => { const f = window.demoApi; window.__sent = [];
  window.demoApi = async (p, b) => {
    if (p === "/api/model") {
      __sent.push(b);
      if (!b.force) throw Object.assign(new Error("У чата есть фоновые задачи"), { code: "force" });
    }
    const d = await f(p, b), line = { role: "note", note: "switch", i: 900, ts: "", text: note };
    if (p.startsWith("/api/history") && d.items) d.items = [...d.items, line];
    return d; }; }"""


@pytest.fixture
def web():
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo"
    srv.shutdown()


def test_e2e_switch_line_is_not_an_answer_and_background_is_asked(web):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        br = p.chromium.launch()
        for w, h in ((390, 844), (1440, 900)):
            for q in ("dev&noscroll&open=@1", "simple=1"):
                pg = br.new_page(viewport={"width": w, "height": h})
                errs = []
                pg.on("pageerror", lambda e, errs=errs: errs.append(str(e)))
                pg.goto(f"{web}&{q}")
                pg.wait_for_function("() => !!window.demoApi && (SIM.on ? SIM.hist.length : hist.length)")
                pg.evaluate(SPY, NOTE)
                pg.evaluate("() => SIM.on ? (SIM.rev = '', sHist(true)) : (histRev = '', hist = [], loadContent())")
                pg.wait_for_selector(".sysline:visible")
                assert pg.inner_text(".sysline:visible").strip() == NOTE
                assert pg.locator(".sysline button").count() == 0             # «Прослушать», «Копировать» — у ответов
                assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if "dev" in q:
                    pg.evaluate("() => ACTIONS.models()")
                    pg.click(".mpick #mpModels [data-m='sonnet']")
                    pg.click(".mpick [data-apply]")
                    pg.click("button.danger:has-text('Остановить и продолжить')")
                    pg.wait_for_function("() => __sent.length === 2")
                    assert pg.evaluate("__sent.map((b) => !!b.force)") == [False, True]
                assert not errs, (w, q, errs)
                pg.close()
        br.close()
