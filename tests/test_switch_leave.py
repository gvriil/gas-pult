"""Смена модели закрывает прежнее окно — одно правило для панели и бота (``Pult.leave``); P0 16.12.

До этого: «Claude не вышел за 20 с» ровно тогда, когда поставщик не отвечает; бот обрывал фоновые задачи без спроса.
"""

import contextlib
import os
import subprocess
import sys
import threading
import time
import uuid
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from gas_pult import fallback, projects, session_ops, webapp
from gas_pult.bot import Pult
from gas_pult.botparts import windows
from gas_pult.config import Config
from gas_pult.conversation import Ref
from gas_pult.panel.sessions import SessionsPart
from gas_pult.talks import Talks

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


@pytest.fixture
def agent(monkeypatch):
    """Настоящий процесс «агента»: рядом сервер инструментов и, по желанию, команда в фоне, как у Claude Code."""
    made = []

    def start(*children):
        code = "import subprocess as s, sys, time\nfor c in sys.argv[1:]: s.Popen(['bash', '-c', c])\ntime.sleep(60)"
        p = subprocess.Popen([sys.executable, "-c", code, *children])
        made.append(p)
        monkeypatch.setattr(windows, "tty_procs", lambda ttys: {"pts/9": [[str(p.pid), "claude"]]})
        monkeypatch.setattr(windows.WindowsPart, "_gone", staticmethod(lambda pids: None))
        end = time.time() + 5
        while time.time() < end and len(children) > int(subprocess.run(
                ["pgrep", "-c", "-P", str(p.pid)], capture_output=True, text=True).stdout or 0):
            time.sleep(0.05)
        return {"id": "@1", "tty": "/dev/pts/9"}
    yield start
    for p in made:
        subprocess.run(["pkill", "-P", str(p.pid)])
        p.kill()
        p.wait()


MCP, JOB = "sleep 30; : mcp-server", "source ~/.claude/shell-snapshots/snapshot-bash-1.sh; sleep 30; pwd"


@pytest.mark.parametrize("screen,result", [(ASK, "closed"), (IDLE, "busy")])
def test_running_command_is_never_stopped_silently(pult, agent, screen, result):
    """Вопрос на экране или Claude Code не отвечает на /exit — спросить его о фоновых задачах нельзя, смотрим сами
    (рецензия 17.12: сборка в фоне останавливалась без спроса)."""
    p, w = pult(screen, result), agent(MCP, JOB)
    assert p.leave(w) == "background" and p.tmux.killed == []
    assert p.leave(w, force=True) == "closed" and p.tmux.killed == ["@1"]
    p, w = pult(screen, result), agent(MCP)                              # сервер инструментов — не задача человека
    assert p.leave(w) == "closed" and p.tmux.killed == ["@1"]


def test_terminal_draft_survives_in_panel_and_bot(tmp_path, monkeypatch):
    """Текст, набранный в самом терминале: смена агента и бот его теряли."""
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    p = pult_with(tmp_path, w := chat_window("@1", ""))
    p.tmux.screen, p.tmux.draft = lambda wid, n=40: IDLE, lambda wid: "не успел отправить"
    assert p.unsent_draft(w) == "не успел отправить"
    p.tmux.screen = lambda wid, n=40: ASK
    assert p.unsent_draft(w) == ""                                       # пункты меню — не черновик
    sent, b = [], Pult(Config(token="1:T", owners=[1]))
    b.api, b.tmux, b.edit_or_send = lambda *a, **kw: {}, p.tmux, lambda chat, mid, text, **kw: sent.append(text)
    monkeypatch.setattr(session_ops, "apply_bot_choice", lambda *a, **kw: {
        "executor": "claude", "provider": "zai", "model": "", "effort": "", "draft": "не успел отправить",
        "warn": "Прежнюю часть не получила."})
    monkeypatch.setattr(session_ops.BOT_MENU, "step", lambda *a: ("", [], {
        "wid": "@1", "executor": "claude", "provider": "zai", "model": "", "effort": "", "keep": True, "force": False}))
    b.on_callback({"id": "1", "from": {"id": 1}, "message": {"message_id": 5, "chat": {"id": 1}}, "data": "mx:aa:go:1"})
    assert "не успел отправить" in sent[-1] and "Прежнюю часть не получила" in sent[-1] and "чистого листа" in sent[-1]


@pytest.mark.skipif(sys.platform != "linux", reason="конец процесса проверяется по /proc (сервер пульта — Linux)")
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
                    pg.click(".mpick #spBody [data-p='claude'][data-m='sonnet']")
                    pg.click(".mpick #spOk")
                    pg.click("button.danger:has-text('Остановить и продолжить')")
                    pg.wait_for_function("() => __sent.length === 2")
                    assert pg.evaluate("__sent.map((b) => !!b.force)") == [False, True]
                assert not errs, (w, q, errs)
                pg.close()
        br.close()


# ---------- один чат — одна смена за раз (рецензия и стенд 17.12: два выбора сразу открывали два окна) ----------
class Wins:
    def __init__(self, *wins):
        self.wins = list(wins)

    def windows(self):
        return [dict(w) for w in self.wins]

    def window(self, wid):
        return next((dict(w) for w in self.wins if w["id"] == wid), None)

    def forget(self):
        pass


def pult_with(tmp_path, *wins):
    p = Pult.__new__(Pult)
    p.locks, p.home, p.tmux = tmp_path / "locks", str(tmp_path), Wins(*wins)
    p.cfg = SimpleNamespace(data=tmp_path)
    return p


def chat_window(wid, sid, **kw):
    return {"id": wid, "name": "shop", "path": "/p", "sid": sid, "profile": "claude", "harness": "claude", **kw}


def test_second_switch_waits_and_continues_from_the_new_window(tmp_path):
    """Телефон выбрал Kimi, компьютер через миг — GLM: второй ждёт первого и берёт окно, где чат теперь. Другой чат не
    ждёт никого."""
    old, new = (str(uuid.UUID(int=n)) for n in (1, 2))
    a, b, x = chat_window("@1", old), chat_window("@2", new, profile="openrouter"), chat_window("@9", "z" * 8)
    p, log, inside = pult_with(tmp_path, a, x), [], threading.Event()

    def first():
        with p.switching(a) as now:
            log.append(("first", now["id"]))
            inside.set()
            time.sleep(0.5)
            projects.Store(tmp_path / projects.FILE, str(tmp_path)).supersede(old, new)
            p.tmux.wins = [b, x]
            log.append(("first", "done"))

    t = threading.Thread(target=first)
    t.start()
    inside.wait(5)
    with p.switching(x) as now:
        log.append(("other", now["id"]))
    with p.switching(a) as now:
        log.append(("second", now["id"], now["profile"]))
    t.join()
    assert log == [("first", "@1"), ("other", "@9"), ("first", "done"), ("second", "@2", "openrouter")]


def test_lock_is_by_chat_and_gives_up_politely(tmp_path):
    old, new = (str(uuid.UUID(int=n)) for n in (1, 2))
    projects.Store(tmp_path / projects.FILE, str(tmp_path)).supersede(old, new)
    codex = chat_window("@3", "", prev=new, harness="codex")             # у нового агента своей сессии ещё нет
    p = pult_with(tmp_path, codex)
    assert p.chat_key(codex) == p.chat_key(chat_window("@1", old)) == old and p.chat_key(chat_window("@7", "")) == "@7"
    with p.switching({"sid": old}) as now:
        assert now["id"] == "@3"
        with pytest.raises(ValueError, match="уже переключают"), p.switching({"sid": new}, wait=0):
            pass
    with p.switching({"sid": new}, wait=0) as now:                       # отпустили — снова можно
        assert now["id"] == "@3"
    with p.switching({"sid": str(uuid.UUID(int=5))}) as now:
        assert now is None                                               # чат ни в каком окне не открыт


def test_pages_are_told_that_the_chat_is_moving(tmp_path):
    """Окно исчезло: чат закрыли или он меняет модель? Страница это больше не угадывает (раньше — ждала 10 с)."""
    a, x = chat_window("@1", str(uuid.UUID(int=1)), focus="r1", cmd="claude"), chat_window("@9", "z" * 8)
    p = pult_with(tmp_path, a, x)
    assert p.moving() == []
    with pytest.raises(RuntimeError), p.switching(a):
        assert p.moving() == [{k: a[k] for k in ("id", "sid", "path", "focus", "harness")}]
        p.tmux.wins = [x]                                                # прежнее окно закрыто, нового ещё нет
        assert [w["id"] for w in p.moving()] == ["@1"]
        raise RuntimeError("смена не удалась")
    assert p.moving() == []
    with p.switching({"sid": str(uuid.UUID(int=5))}):
        assert p.moving() == []                                          # чат ни в каком окне — страницам ждать нечего
    stale = tmp_path / "locks/moving/@3.json"                            # процесс убили посреди смены
    stale.write_text('{"id": "@3"}')
    os.utime(stale, (time.time() - 600,) * 2)
    assert p.moving() == []


def test_window_number_of_another_chat_is_not_taken(tmp_path):
    """Сервер перезагрузили: под номером «@1» уже другой чат. Замок находит окно по номеру чата, а не берёт чужое."""
    mine, other = chat_window("@1", str(uuid.UUID(int=1))), chat_window("@1", str(uuid.UUID(int=9)))
    p = pult_with(tmp_path, other, chat_window("@4", mine["sid"]))
    with p.switching(mine) as now:
        assert now["id"] == "@4"
    p.tmux.wins = [other]
    with p.switching(mine) as now:
        assert now is None


def test_message_waits_for_the_switch_and_goes_to_the_new_window(tmp_path):
    """Написали из бота ровно тогда, когда панель меняла модель: сообщение уходило в закрываемое окно и оставалось без
    ответа. Теперь ждёт и уходит в новое окно чата; другой чат никого не ждёт."""
    old, new = (str(uuid.UUID(int=n)) for n in (1, 2))
    a, x = chat_window("@1", old), chat_window("@9", "z" * 8)
    p, inside = pult_with(tmp_path, a, x), threading.Event()

    def switch():
        with p.switching(a):
            inside.set()
            time.sleep(0.5)
            projects.Store(tmp_path / projects.FILE, str(tmp_path)).supersede(old, new)
            p.tmux.wins = [chat_window("@2", new), x]

    t = threading.Thread(target=switch)
    t.start()
    inside.wait(5)
    assert p.settled(x) is x and p.settled({"id": "@7", "space": "alpha"})["id"] == "@7"
    assert p.settled(a)["id"] == "@2"
    t.join()
    p.CHAT_WAIT = 1.0          # не меньше: метке верят CHAT_WAIT × 2, а пауза в 0,3 с на macOS бывает длиннее
    with p.switching(p.tmux.wins[0]), pytest.raises(windows.NotReady, match="меняет модель"):
        p.settled(chat_window("@2", new))


def test_state_of_the_turn_is_read_when_nobody_is_typing(tmp_path, monkeypatch):
    """Сообщение вставляют прямо сейчас: сначала оно уходит агенту, потом смотрим, идёт ли ход."""
    p, log = pult_with(tmp_path, w := chat_window("@1", "")), []
    monkeypatch.setattr(p, "turn_running", lambda win: bool(log), raising=False)
    monkeypatch.setattr(p, "unsent_draft", lambda win: "", raising=False)
    inside = threading.Event()

    def paste():
        with p.hold("@1"):
            inside.set()
            time.sleep(0.3)
            log.append("ушло")

    t = threading.Thread(target=paste)
    t.start()
    inside.wait(5)
    assert p.left_open(w) == (True, "") and p.left_open(w, False) == (False, "")
    t.join()


@pytest.mark.parametrize("was", ["claude", "codex"])
def test_second_thought_right_after_changing_the_agent(tmp_path, was):
    """Выбрали другого агента, он не запустился или передумали: своей сессии у него ещё нет, продолжаем прежний
    разговор. Раньше чат начинался с нуля."""
    old = str(uuid.UUID(int=1))
    p = pult_with(tmp_path, w := chat_window("@3", "", prev=old, mark="pi", harness="pi", profile="pi"))
    p.carry = SimpleNamespace(talks=(t := Talks(tmp_path)))
    t.store.link(old, [Ref(old, was, "/p")])
    got = p.as_chat(w)
    assert (got["sid"], got["harness"], got["mark"], got["prev"], got["id"]) == (old, was, was, "", "@3")
    own = {**w, "sid": "pi-session"}
    assert p.as_chat(own) is own and p.as_chat(chat_window("@5", "")) == chat_window("@5", "")
    assert t.refs({}, w)[0] == old                                       # и лента в его окне — этого чата, а не пустая


def test_choice_of_another_chat_under_the_same_number_is_dropped(tmp_path):
    """После перезагрузки номера окон те же, а чаты другие: модель, усилие и тишина прежнего «@5» новому чату не
    достаются."""
    st = {"window_models": {"@5": "чужая", "@7": "её"}, "window_efforts": {"@5": "max"},
          "notify_levels": {"@5": "mute", "@7": "all"}}
    pult = SimpleNamespace(edit_state=lambda change: st.update(change(st)))
    session_ops.keep_choice(pult, "", "@5")
    assert st["window_models"] == {"@7": "её"} and st["window_efforts"] == {} and st["notify_levels"] == {"@7": "all"}
    session_ops.keep_choice(pult, "@7", "@5", "новая")
    assert st["window_models"] == {"@5": "новая"} and st["notify_levels"] == {"@5": "all"}


def test_error_is_not_forgotten_when_the_chat_is_busy(tmp_path):
    """Поставщик отказал, а чат в этот миг держит панель. Человек передумал — запасной подхватит в следующий обход."""
    @contextlib.contextmanager
    def busy(win, wait=None):
        raise ValueError("уже переключают")
        yield
    sw = fallback.Switcher(None, dict, "claude", switching=busy)
    sw.pending["@1"] = {"kind": "overload", "code": 529, "t": 1.0, "text": "Overloaded"}
    assert sw.step({"id": "@1", "name": "shop"}, idle=True) is None
    assert sw.pending["@1"]["code"] == 529


def restarting(tmp_path, now, state=None):
    """Панель, у которой замок отдаёт окно ``now``; настоящая смена — запись в ``done``."""
    done = []
    pult = SimpleNamespace(switching=lambda w, wait=None: contextlib.nullcontext(now), state=lambda: state or {})
    panel = SimpleNamespace(pult=pult, _restart=lambda w, prof, *a, **kw: done.append((w["id"], prof)) or {"id": "@9"})
    panel.runs_already = partial(SessionsPart.runs_already, panel)
    return partial(SessionsPart.restart, panel), done


def test_last_choice_wins_and_double_tap_is_one_restart(tmp_path):
    w, kimi = chat_window("@1", "a"), chat_window("@2", "b", profile="openrouter", mark="openrouter")
    state = {"window_models": {"@2": "moonshotai/kimi-k2.7-code"}}
    restart, done = restarting(tmp_path, kimi, state)
    assert restart(w, "openrouter", model="moonshotai/kimi-k2.7-code") == {"id": "@2", "existing": True} and not done
    assert restart(w, "zai") == {"id": "@9"} and done == [("@2", "zai")]
    restart(w, "openrouter", False)                                      # «начать заново» — это не то же самое окно
    assert done[-1] == ("@2", "openrouter")
    with pytest.raises(ValueError, match="повторите перенос"):           # журнал готовили для прежнего окна
        restart(w, "claude", closed=lambda: None)
    restart, done = restarting(tmp_path, None)
    assert restart(w, "zai") == {"id": "@9"} and done == [("@1", "zai")]   # окно закрыли — чат всё равно продолжаем


def test_fallback_stands_aside_when_a_person_switches(tmp_path):
    """Человек уже меняет модель или сменил — запасной поставщик окно не трогает."""
    w, spawned = chat_window("@1", "a"), []
    tm = SimpleNamespace(respawn=lambda *a, **kw: spawned.append(a))

    def switcher(now=None, busy=False):
        @contextlib.contextmanager
        def switching(win, wait=None):
            assert wait == 0                                             # цикл монитора не ждёт
            if busy:
                raise ValueError("этот чат уже переключают")
            yield now
        return fallback.Switcher(tm, lambda: {"fallback_chain": ["zai"]}, "claude", say=lambda line: None,
                                 keys=lambda: {"zai": "k"}, switching=switching)

    assert switcher(busy=True).act(w, "overload", 529) is None
    assert switcher(now=None).act(w, "overload", 529) is None
    assert switcher(now={**w, "profile": "openrouter"}).act(w, "overload", 529) is None and not spawned
    assert switcher(now=w).act(w, "overload", 529)


def test_space_message_waits_for_the_switch_and_goes_to_the_new_window(tmp_path):
    """В пространстве Claude → Gemini: сообщение, написанное во время смены, уходило в закрываемое окно и пропадало
    (стенд 19.12). Теперь ждёт и уходит в новое окно."""
    a = {**chat_window("@1", str(uuid.UUID(int=1))), "space": "alpha"}
    p, inside = pult_with(tmp_path, a), threading.Event()

    def switch():
        with p.switching(a):
            inside.set()
            time.sleep(0.5)
            p.tmux.wins = [{**chat_window("@2", ""), "space": "alpha"}]
            p.note_moved("@1", "@2")

    t = threading.Thread(target=switch)
    t.start()
    inside.wait(5)
    assert p.settled(a)["id"] == "@2"
    t.join()
