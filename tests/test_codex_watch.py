"""Сторож окон Codex (GAS-79, 08.12). Экраны — настоящие, сняты с окна Codex 0.167, открытого как пультом
(tests/fixtures/codex_screens/, пути заменены): вопрос об обновлении, доверии папке, разрешении команды, ожидание сети,
выход после kill -9, без сети при запуске, штатный выход."""

import json
import os
from contextlib import contextmanager
from pathlib import Path

import pytest

from gas_pult import agent_watch, codex_journal, focus, harness, lab, tmux
from gas_pult.botparts import monitor
from gas_pult.botparts.base import NotReady
from gas_pult.botparts.windows import WindowsPart

SCR = Path(__file__).parent / "fixtures" / "codex_screens"
SID = "01a254e5-05e9-7333-9462-9d1a4fb3c65f"
EXEC = "01a254e9-6a35-7f50-87c3-36b38ffd2b0e"


def screen(name: str) -> str:
    return (SCR / f"{name}.txt").read_text(encoding="utf-8")


def rollout(d: Path, sid: str, cwd: str, rows=(), source="cli") -> Path:
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"rollout-2026-12-08T10-03-45-{sid}.jsonl"
    meta = {"timestamp": "2026-12-08T09:03:45Z", "type": "session_meta", "payload": {"id": sid, "cwd": cwd,
                                                                                     "source": source}}
    f.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in (meta, *rows)) + "\n", encoding="utf-8")
    return f


def ev(kind, ts="2026-12-08T09:04:38Z", **payload):
    return {"timestamp": ts, "type": "event_msg", "payload": {"type": kind, **payload}}


def user(text, ts="2026-12-08T09:04:38Z"):
    return {"timestamp": ts, "type": "response_item",
            "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}


# ---------- экран: что показывает Codex и почему он вышел ----------
@pytest.mark.parametrize(("name", "live", "gone"), [
    ("update", "update", ""), ("trust", "trust", ""), ("approval", "approval", ""), ("network", "network", ""),
    ("idle", "", ""), ("interrupted", "", ""), ("killed", "", "killed"), ("boot", "", "boot"),
    ("normal_exit", "", "normal"), ("update_exit", "", "update")])
def test_screen_and_exit_kinds_on_real_screens(name, live, gone):
    s = screen(name)
    assert codex_journal.exit_kind(s) == gone
    if not gone:
        assert codex_journal.screen_kind(s) == live


def test_login_screens():
    assert codex_journal.screen_kind("Sign in with ChatGPT to use Codex as part of your paid plan") == "login"
    tail = "Error: Your access token could not be refreshed. Please log out and sign in again.\nu@host:~$"
    assert codex_journal.exit_kind(tail) == "login"


def test_pult_does_not_paste_into_codex_questions():
    """08.12: вставка пульта в вопрос «Update available» = Enter на «Update now» → npm install -g и выход Codex."""
    for name, word in (("update", "обновиться"), ("trust", "доверять"), ("approval", "разрешить")):
        assert word in codex_journal.blocked(screen(name))
    assert codex_journal.blocked(screen("idle")) == "" and codex_journal.blocked(screen("network")) == ""
    assert harness.HARNESSES["codex"].blocked(screen("update")) and harness.HARNESSES["pi"].blocked("x") == ""


def test_ready_for_text_refuses_codex_question():
    from gas_pult import bot
    p = bot.Pult.__new__(bot.Pult)
    w = {"id": "@3", "harness": "codex", "cmd": "codex", "path": "/p"}
    p.tmux = type("T", (), {"window": lambda self, wid: w,
                            "screen": lambda self, wid, n=25: screen("update").splitlines()})()
    with pytest.raises(NotReady, match="обновиться"):
        p.ready_for_text("@3")
    p.tmux.screen = lambda wid, n=25: screen("idle").splitlines()
    assert p.ready_for_text("@3") is None                              # поле ввода свободно — вставляем


def test_model_nudge_is_closed_and_the_message_goes_on(monkeypatch):
    """Лимит Codex кончается — он предлагает модель дешевле и закрывает поле ввода (стенд 17.12). Сообщение человека не
    ждёт: вопрос закрываем Esc, модель остаётся прежней. Новые окна этого вопроса не показывают вовсе."""
    h, scr, sent = harness.HARNESSES["codex"], [screen("nudge")], []

    class Tm:
        def window(self, wid):
            return {"id": wid, "harness": "codex"}

        def screen(self, wid, n=40):
            return scr[0].splitlines()

        def keys(self, wid, *keys):
            sent.append(keys)
            scr[0] = screen("idle")
    pult = WindowsPart.__new__(WindowsPart)
    pult.tmux = Tm()
    assert h.input_box(screen("nudge").splitlines()) is None
    pult.ready_agent("@1", h, sleep=lambda s: None)
    assert sent == [("Escape",)]
    for other in ("approval", "trust", "update", "idle", "network", "lost_enter"):
        assert h.dismiss(screen(other).splitlines()) == [], other                  # чужие вопросы не трогаем
    assert h.dismiss([*screen("nudge").splitlines(), "", *screen("idle").splitlines()]) == []      # вопрос уже закрыли
    monkeypatch.setattr(h, "binary", lambda: "/bin/codex")
    assert " -c notice.hide_rate_limit_model_nudge=true" in h.launch("")


def test_trust_answered_for_codex_too():
    """Решение владельца 18.11 («папку выбрал человек — пульт отвечает «да» сам») — и для вопроса Codex."""
    assert tmux.trust_keys(screen("trust")) == ["Enter"]
    on_back = screen("trust").replace("› 1. Trust", "  1. Trust").replace("  2. Back", "› 2. Back")
    assert tmux.trust_keys(on_back) == ["Up", "Enter"]
    assert tmux.trust_keys(screen("approval")) is None and tmux.trust_keys(screen("update")) is None


def test_launch_without_update_question(monkeypatch, tmp_path):
    fake = tmp_path / "codex"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.setenv("GAS_PULT_CODEX", str(fake))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "home"))
    h = harness.HARNESSES["codex"]
    cmd = (f"{fake} -c check_for_update_on_startup=false -a on-request -s workspace-write"
           " -c notice.hide_rate_limit_model_nudge=true -c model_auto_compact_token_limit=250000"
           """ -c 'project_doc_fallback_filenames=["CLAUDE.md"]'""")          # правила проекта, если нет AGENTS.md
    assert h.launch("") == cmd
    assert h.launch(SID, resume=True) == f"{cmd} resume {SID}"


def test_approval_title_names_codex():
    assert monitor.ask_title(screen("approval")).startswith("❓ Codex просит разрешения")


# ---------- какой разговор у окна: по процессу, а не «свежий журнал папки» ----------
def test_live_sid_from_open_journal_not_newest_in_folder(tmp_path):
    """08.12: после codex exec в той же папке пульт показывал и слал в Telegram чужой разговор (ответ «ЭКЗЕК»)."""
    day = tmp_path / "sessions" / "2026" / "12" / "08"
    mine = rollout(day, SID, "/p")
    sub = rollout(day, "01a254e6-0000-7000-8000-000000000001", "/p", source={"subagent": {"thread_spawn": {}}})
    other = rollout(day, EXEC, "/p", source="exec")
    os.utime(mine, (1, 1))                                              # чужой exec — самый свежий в папке
    assert codex_journal.current("/p", tmp_path / "sessions") == other
    fd = tmp_path / "proc" / "77" / "fd"
    fd.mkdir(parents=True)
    os.symlink(mine, fd / "60")
    os.symlink(sub, fd / "61")                                         # журнал помощника — не разговор окна
    os.symlink(tmp_path / "x.lock", fd / "3")
    assert codex_journal.live_sid(77, proc=str(tmp_path / "proc")) == SID
    assert codex_journal.current("/p", tmp_path / "sessions", sid=SID) == mine      # журнал окна — его, не exec


def test_live_sid_from_resume_args_before_journal(tmp_path):
    proc = tmp_path / "proc" / "9"
    (proc / "fd").mkdir(parents=True)
    (proc / "cmdline").write_bytes(b"/x/codex\0-c\0check_for_update_on_startup=false\0-a\0on-request\0"
                                  b"-s\0workspace-write\0resume\0" + SID.encode() + b"\0")
    assert codex_journal.live_sid(9, proc=str(tmp_path / "proc")) == SID
    (proc / "cmdline").write_bytes(b"/x/codex\0")
    assert codex_journal.live_sid(9, proc=str(tmp_path / "proc")) == ""
    assert codex_journal.live_sid(12345678, proc=str(tmp_path / "proc")) == ""      # процесса нет


def test_open_turn_and_limits(tmp_path):
    rl = {"primary": {"used_percent": 100.0, "resets_at": 1796429035}, "secondary": {"used_percent": 8.0},
          "rate_limit_reached_type": "primary"}
    f = rollout(tmp_path, SID, "/p", [ev("task_started", turn_id="t1"), user("Сделай отчёт"),
                                      ev("task_complete", turn_id="t1"), ev("task_started", turn_id="t2"),
                                      user("Почини тесты"), ev("token_count", rate_limits=rl)])
    assert codex_journal.open_turn(f) == "t2" and codex_journal.last_user(f) == "Почини тесты"
    assert codex_journal.limit_hit(codex_journal.limits(f)) == 1796429035
    assert codex_journal.limit_hit({"primary": {"used_percent": 9.0}}) == -1.0
    done = rollout(tmp_path / "b", SID, "/p", [ev("task_started", turn_id="t1"), ev("turn_aborted", turn_id="t1")])
    assert codex_journal.open_turn(done) == "" and codex_journal.open_turn(None) == ""


# ---------- сторож: решения ----------
def win(stopped=False, sid=SID, live=True, tag=""):
    if stopped:
        return {"id": "@3", "name": "shop-1003", "path": "/p", "mark": "codex", "harness": "", "stopped": True,
                "sid": tag}
    return {"id": "@3", "name": "shop-1003", "path": "/p", "mark": "codex", "harness": "codex", "stopped": False,
            "sid": sid, "live": live, "tag": tag}


def fresh():
    return agent_watch.entry(win(), "codex", "boot-1")


def test_backoff_grows_and_is_capped():
    assert [agent_watch.backoff(n) for n in range(5)] == [15, 45, 135, 405, 600]


def test_live_window_gets_its_conversation_label():
    e = fresh()
    assert agent_watch.decide(e, win(tag=""), screen("idle"), lambda: None, 100.0) == [("pin", SID)]
    assert e["sid"] == SID
    assert agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: None, 105.0) == []   # метка уже та же


def test_kill9_restart_same_conversation_then_one_nudge(tmp_path):
    """kill -9 посреди хода: одно сообщение, перезапуск через 15 с с тем же id, одна просьба продолжить."""
    f = rollout(tmp_path, SID, "/p", [ev("task_started", turn_id="t9"), user("Запусти sleep 30 и ответь")])
    e = fresh()
    assert agent_watch.decide(e, win(tag=""), screen("network"), lambda: f, 990.0) == [("pin", SID)]   # жив, идёт ход
    acts = agent_watch.decide(e, win(stopped=True, tag=SID), screen("killed"), lambda: f, 1000.0)
    assert [a[0] for a in acts] == ["tell"] and "попытка 1 из 3" in acts[0][1] and "Запусти sleep 30" in acts[0][1]
    assert agent_watch.decide(e, win(stopped=True, tag=SID), screen("killed"), lambda: f, 1010.0) == []   # пауза
    assert agent_watch.decide(e, win(stopped=True, tag=SID), screen("killed"), lambda: f, 1016.0) == \
        [("restart", SID)]
    # окно снова живо: строка в чате; просьба продолжить — когда поле ввода свободно, один раз на ход
    acts = agent_watch.decide(e, win(tag=SID), screen("interrupted"), lambda: f, 1018.0)
    assert acts == [("note", "Codex снова работает: разговор тот же.")]
    assert agent_watch.decide(e, win(tag=SID), screen("network"), lambda: f, 1030.0) == []   # идёт ход — ждём
    acts = agent_watch.decide(e, win(tag=SID), screen("interrupted"), lambda: f, 1031.0)
    assert acts == [("nudge", agent_watch.NUDGE)]
    assert agent_watch.decide(e, win(tag=SID), screen("interrupted"), lambda: f, 1040.0) == []   # без дубля
    # тот же ход снова оборвался — повторной просьбы нет (защита от дублей задачи)
    agent_watch.decide(e, win(stopped=True, tag=SID), screen("killed"), lambda: f, 1100.0)
    assert e["turn"] == ""


def test_normal_exit_and_unknown_screen_are_left_alone():
    e = fresh()
    for name in ("normal_exit", "idle"):
        assert agent_watch.decide(e, win(stopped=True, tag=SID), screen(name), lambda: None, 50.0) == []
    assert e["next"] == 0 and e["fails"] == []


def test_breaker_after_three_failed_restarts_then_human_resets():
    e = fresh()
    e["sid"], e["alive"], t, out = SID, True, 0.0, []
    for _ in range(40):
        t += 20
        out += agent_watch.decide(e, win(stopped=True, tag=SID), screen("boot"), lambda: None, t)
    kinds = [a[0] for a in out]
    assert kinds.count("restart") == 3 and kinds.count("tell") == 2   # первое сообщение и предохранитель
    assert out[-1][0] == "tell" and "3 перезапуска не помогли" in out[-1][1] and "сеть" in out[-1][1]
    assert e["open"] is True
    assert agent_watch.decide(e, win(stopped=True, tag=SID), screen("boot"), lambda: None, t + 5000) == []
    assert agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: None, t + 5010) == \
        [("note", "Codex снова работает: разговор тот же.")]                # перезапустил человек — снят
    assert e["open"] is False


def test_login_is_told_once_and_never_restarted():
    e = fresh()
    e["alive"] = True
    tail = "Error: Your access token could not be refreshed. Please log out and sign in again.\nu@host:~$"
    acts = agent_watch.decide(e, win(stopped=True), tail, lambda: None, 10.0)
    assert len(acts) == 1 and "codex login" in acts[0][1]
    assert agent_watch.decide(e, win(stopped=True), tail, lambda: None, 100.0) == []


def test_network_wait_told_once_and_recovery(tmp_path):
    e = fresh()
    assert agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1000.0) == []
    acts = agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1061.0)
    assert len(acts) == 1 and "ждёт сеть" in acts[0][1]
    assert agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1200.0) == []
    assert agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: None, 1210.0) == []   # ждём NET_OK
    assert agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: None, 1241.0) == \
        [("tell", "📡 связь вернулась — Codex продолжает.")]
    assert agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: None, 1300.0) == []   # и один раз


def test_network_flicker_between_retries_is_not_recovery():
    """Приёмка 08.12 в бою: между «Reconnecting… 5/5» и «waiting for network» Codex на 2–3 с пишет «Working»
    (экран записан: fixtures/codex_screens/network_flicker.txt). Это не возврат связи: ни ложного «вернулась»,
    ни второго «нет связи», и счёт минут без сети не сбрасывается."""
    flicker = screen("network_flicker")
    assert codex_journal.screen_kind(flicker) == ""
    e = fresh()
    assert agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1000.0) == []
    assert len(agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1061.0)) == 1   # «нет связи»
    for t in (1090.0, 1093.0, 1096.0):                                                   # мигание — молчим
        assert agent_watch.decide(e, win(tag=SID), flicker, lambda: None, t) == []
    assert agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1099.0) == []   # снова ждёт сеть
    assert e["nett"] is True and e["net"] == 1000.0 and e["netok"] == 0.0


LOGIN_SCR = "Sign in with ChatGPT to use Codex as part of your paid plan"


def test_login_screen_mid_outage_does_not_repeat_network_message():
    """Ревью Codex 08.12: вход и лимит пишут в told — признак «о сети сказали» у сети свой, второго «нет связи» нет."""
    e = fresh()
    agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1000.0)
    assert len(agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1061.0)) == 1
    acts = agent_watch.decide(e, win(tag=SID), LOGIN_SCR, lambda: None, 1066.0)
    assert len(acts) == 1 and "codex login" in acts[0][1]                        # о входе — своё сообщение
    acts = agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1072.0)
    assert not any("нет связи" in a[1] for a in acts)


def test_recovery_clock_restarts_after_crash_mid_outage():
    """Ревью Codex 08.12: отсчёт NET_OK начался, Codex упал — время простоя не засчитываем в «связь вернулась»."""
    back = ("tell", "📡 связь вернулась — Codex продолжает.")
    e = fresh()
    agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1000.0)
    agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1061.0)            # «нет связи»
    agent_watch.decide(e, win(tag=SID), screen("network_flicker"), lambda: None, 1070.0)    # отсчёт пошёл
    agent_watch.decide(e, win(stopped=True, tag=SID), screen("killed"), lambda: None, 1075.0)
    assert e["netok"] == 0.0
    assert back not in agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: None, 1200.0)   # заново
    assert back in agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: None, 1231.0)


def test_old_record_with_network_in_told_is_migrated():
    """Запись agent-watch.json до 08.12: told == "network" — признак переезжает, второго «нет связи» нет."""
    e = fresh()
    e.pop("netok"), e.pop("nett")
    e.update(net=1000.0, told="network")
    assert agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1100.0) == []
    assert e["nett"] is True and e["told"] == ""


def test_network_flicker_before_tell_keeps_the_clock():
    """Мигание до первого сообщения не сбрасывает отсчёт: владелец узнаёт о сбое через NET_TELL с, а не позже."""
    e = fresh()
    agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1000.0)
    agent_watch.decide(e, win(tag=SID), screen("network_flicker"), lambda: None, 1030.0)
    acts = agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1061.0)
    assert len(acts) == 1 and "ждёт сеть" in acts[0][1]


def test_limit_from_journal_told_once(tmp_path):
    rl = {"primary": {"used_percent": 100.0, "resets_at": 1796429035}, "rate_limit_reached_type": "primary"}
    f = rollout(tmp_path, SID, "/p", [ev("token_count", rate_limits=rl)])
    e = fresh()
    acts = agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: f, 1796420000.0)
    assert len(acts) == 1 and "лимит подписки" in acts[0][1] and " до " in acts[0][1]
    assert agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: f, 1796420100.0) == []


# ---------- сторож: обход окон пульта ----------
class FakeTmux:
    def __init__(self, ws, screens):
        self.ws, self.screens, self.did = ws, screens, []

    def windows(self):
        return [dict(w) for w in self.ws]

    def screen(self, wid, n=25):
        return self.screens[wid].splitlines()

    def window(self, wid):
        return next((dict(w) for w in self.ws if w["id"] == wid), None)

    def set_sid(self, wid, sid):
        self.did.append(("set_sid", wid, sid))

    def respawn(self, wid, path, command, mark="claude", sid=None):
        self.did.append(("respawn", wid, command, mark, sid))


class FakePult:
    def __init__(self, tmp_path, ws, screens):
        self.cfg = type("C", (), {"data": tmp_path})()
        self.tmux, self.told, self.sent, self.events = FakeTmux(ws, screens), [], [], []

    def label(self, w):
        return "Магазин"

    def broadcast(self, text, kind="error", **kw):
        self.told.append(text)

    @contextmanager
    def via(self, src):
        yield

    def to_claude(self, w, text):
        self.sent.append((w["id"], text))

    def ev(self, name, mid="", **kw):
        self.events.append((name, kw))


def fake_codex(tmp_path, monkeypatch) -> Path:
    """Своя «программа codex» для теста: /bin/true на macOS нет (там /usr/bin/true)."""
    f = tmp_path / "bin" / "codex"
    f.parent.mkdir(exist_ok=True)
    f.write_text("#!/bin/sh\n")
    f.chmod(0o755)
    monkeypatch.setenv("GAS_PULT_CODEX", str(f))
    return f


def test_tick_restarts_killed_window_and_keeps_state(tmp_path, monkeypatch):
    codex = fake_codex(tmp_path, monkeypatch)
    monkeypatch.setattr(agent_watch, "boot_id", lambda: "b1")
    p = FakePult(tmp_path, [win(tag=SID)], {"@3": screen("network")})
    agent_watch.tick(p, now=990.0)                                     # окно живо, идёт ход
    p.tmux.ws, p.tmux.screens = [win(stopped=True, tag=SID)], {"@3": screen("killed")}
    del p._aw_at
    agent_watch.tick(p, now=1000.0)
    assert len(p.told) == 1 and p.told[0].startswith("[Магазин] ⚠️")
    assert agent_watch.tick(p, now=1001.0) == []                        # раньше EVERY — без обхода
    st = json.loads((tmp_path / agent_watch.FILE).read_text())
    assert st["@3"]["sid"] == SID and st["@3"]["next"] == 1015.0
    assert oct((tmp_path / agent_watch.FILE).stat().st_mode & 0o777) == "0o600"
    del p._aw_at                                                        # служба пульта перезапущена — состояние с диска
    agent_watch.tick(p, now=1016.0)
    (did,) = p.tmux.did
    assert (did[0], did[1], *did[3:]) == ("respawn", "@3", "codex", SID)
    assert did[2].startswith(f"{codex} -c check_for_update_on_startup=false ") and did[2].endswith(f" resume {SID}")
    p.tmux.ws, p.tmux.screens = [win(tag=SID)], {"@3": screen("idle")}
    agent_watch.tick(p, now=1030.0)
    assert ("agent_watch", {"w": "@3", "act": "note", "why": "", "tries": 1}) in p.events
    p.tmux.ws = []                                                      # окно закрыли — запись прочь
    agent_watch.tick(p, now=1040.0)
    assert json.loads((tmp_path / agent_watch.FILE).read_text()) == {}


@pytest.mark.parametrize("opened", [True, False])
def test_codex_closed_to_a_profile_is_not_restarted(tmp_path, monkeypatch, opened):
    """Codex тестовому профилю закрыли, пока его чат лежал упавшим, — сторож его не поднимает (приёмка 17.12)."""
    monkeypatch.setattr(agent_watch, "boot_id", lambda: "b1")
    p = FakePult(tmp_path, [win(tag=SID)], {"@3": screen("idle")})
    p.focus = focus.Focus(tmp_path / "focus.json")
    rules = lab.of(p.cfg)
    rules.switch(True, 1)
    me = rules.put({"name": "Мария", "open": ["codex"] if opened else ["claude"]})["id"]
    link = p.focus.new({"id": "", "path": "/p", "name": "Мария"}, 1, proj="p1", profile=me)["id"]
    p.tmux.ws[0]["focus"] = link
    agent_watch.tick(p, now=990.0)
    p.tmux.ws, p.tmux.screens = [{**win(stopped=True, tag=SID), "focus": link}], {"@3": screen("killed")}
    del p._aw_at
    agent_watch.tick(p, now=1000.0)
    assert bool(p.told) is opened


def test_tick_ignores_other_agents_and_spaces(tmp_path):
    ws = [{"id": "@1", "name": "a", "path": "/a", "harness": "claude", "mark": "claude", "stopped": False},
          {"id": "@2", "name": "b", "path": "/b", "harness": "", "mark": "codex", "stopped": True, "space": "demo"},
          {"id": "@4", "name": "c", "path": "/c", "harness": "", "mark": "pi", "stopped": True}]
    p = FakePult(tmp_path, ws, {})
    assert agent_watch.tick(p, now=10.0) == [] and p.told == []
    assert not (tmp_path / agent_watch.FILE).exists()                  # нечего хранить — файл не создаём


def test_nudge_retried_when_window_busy_then_given_up(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_watch, "boot_id", lambda: "b1")
    rollout(tmp_path / "s" / "2026" / "12" / "08", SID, "/p", [ev("task_started", turn_id="t9"), user("Задача")])
    monkeypatch.setattr(codex_journal, "root", lambda: tmp_path / "s")
    p = FakePult(tmp_path, [win(tag=SID)], {"@3": screen("interrupted")})
    e = agent_watch.entry(win(), "codex", "b1")
    e.update(sid=SID, tsid=SID, turn="t9", up=0.0)
    (tmp_path / agent_watch.FILE).write_text(json.dumps({"@3": e}))
    calls = []

    def busy(w, text):
        calls.append(text)
        raise NotReady("занято")
    p.to_claude = busy
    for i in range(agent_watch.NUDGE_TRIES):
        agent_watch.tick(p, now=100.0 + 10 * i)
    assert len(calls) == agent_watch.NUDGE_TRIES
    assert p.told and "напишите в чат сами" in p.told[-1]
    agent_watch.tick(p, now=500.0)
    assert len(calls) == agent_watch.NUDGE_TRIES                       # больше не пытается


def test_new_kind_of_failure_is_told_and_note_waits_for_ready_codex():
    """Живая проверка 08.12: после kill -9 и перезапуска Codex через 5 минут не поднялся без сети — это новая беда,
    о ней тоже одно сообщение; «снова работает» — только когда поле ввода Codex на экране."""
    e = fresh()
    e["sid"], e["alive"] = SID, True
    assert agent_watch.decide(e, win(stopped=True, tag=SID), screen("killed"), lambda: None, 100.0)[0][0] == "tell"
    assert agent_watch.decide(e, win(stopped=True, tag=SID), screen("killed"), lambda: None, 116.0) == \
        [("restart", SID)]
    assert agent_watch.decide(e, win(tag=SID), "  >_ OpenAI Codex (v0.167.0)", lambda: None, 117.0) == []   # грузится
    assert agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: None, 125.0)[0][0] == "note"
    acts = agent_watch.decide(e, win(stopped=True, tag=SID), screen("boot"), lambda: None, 400.0)
    assert len(acts) == 1 and "нет связи" in acts[0][1] and "попытка 2 из 3" in acts[0][1]


def test_notice_names_chat_by_first_message(tmp_path, monkeypatch):
    """«[Новый чат] …» владельцу ничего не говорит: без своего названия — первое сообщение разговора."""
    f = rollout(tmp_path / "s" / "2026" / "12" / "08", SID, "/p", [user("Собери отчёт по продажам за ноябрь")])
    monkeypatch.setattr(codex_journal, "root", lambda: tmp_path / "s")
    p = FakePult(tmp_path, [], {})
    p.label = lambda w: "Новый чат"
    e = fresh()
    e["sid"] = SID
    assert agent_watch.title(p, win(), e, harness.HARNESSES["codex"]) == "Собери отчёт по продажам за ноябрь"
    assert f.exists() and agent_watch.title(p, win(), fresh(), harness.HARNESSES["codex"]) == "shop-1003"


# ---------- замечания независимой проверки (codex exec, 08.12) ----------
def test_no_false_restarts():
    """Старый текст в оболочке, окно вышло не при стороже, неизвестный разговор — сам не перезапускает."""
    worked = screen("killed") + "\nu@host:~$ ls\nREADME.md\nu@host:~$ git status\nnothing to commit\nu@host:~$"
    assert codex_journal.exit_kind(worked) == ""                       # человек уже работает в оболочке
    e = fresh()
    e["sid"] = SID
    assert agent_watch.decide(e, win(stopped=True, tag=SID), screen("killed"), lambda: None, 10.0) == []   # не при нас
    e = fresh()
    e["alive"] = True                                                   # жил, но id разговора так и не узнали
    acts = agent_watch.decide(e, win(stopped=True, tag=""), screen("killed"), lambda: None, 10.0)
    assert len(acts) == 1 and acts[0][0] == "tell" and "не знает" in acts[0][1] and e["next"] == 0


def test_nudge_dropped_when_human_already_continued(tmp_path):
    f = rollout(tmp_path, SID, "/p", [ev("task_started", turn_id="t9"), user("Задача"),
                                      ev("task_started", turn_id="t10"), user("Я сам продолжил"),
                                      ev("task_complete", turn_id="t10")])
    e = fresh()
    e.update(sid=SID, tsid=SID, turn="t9", up=0.0, alive=True)
    assert agent_watch.decide(e, win(tag=SID), screen("interrupted"), lambda: f, 100.0) == []
    assert e["turn"] == "" and e["nudged"] == []
    g = rollout(tmp_path / "b", EXEC, "/p", [ev("task_started", turn_id="t9")])
    e = fresh()                                                         # в окне уже другой разговор — не просим
    e.update(sid=SID, tsid=SID, turn="t9", up=0.0, alive=True)
    assert agent_watch.decide(e, win(sid=EXEC, tag=SID), screen("interrupted"), lambda: g, 100.0) == [("pin", EXEC)]


def test_expired_limit_snapshot_is_not_told(tmp_path):
    rl = {"primary": {"used_percent": 100.0, "resets_at": 1000}, "rate_limit_reached_type": "primary"}
    f = rollout(tmp_path, SID, "/p", [ev("token_count", rate_limits=rl)])
    assert agent_watch.decide(fresh(), win(tag=SID), screen("idle"), lambda: f, 5000.0) == []


def test_live_sid_never_returns_helper(tmp_path):
    sub = rollout(tmp_path / "s", "01a254e6-0000-7000-8000-000000000001", "/p", source={"subagent": {}})
    fd = tmp_path / "proc" / "5" / "fd"
    fd.mkdir(parents=True)
    os.symlink(sub, fd / "9")
    assert codex_journal.live_sid(5, proc=str(tmp_path / "proc")) == ""


def test_restart_skipped_if_human_already_started(tmp_path, monkeypatch):
    fake_codex(tmp_path, monkeypatch)
    p = FakePult(tmp_path, [win(tag=SID)], {"@3": screen("idle")})     # «Продолжить» уже нажали — окно живо
    e = fresh()
    e["sid"] = SID
    assert agent_watch.run(p, win(stopped=True, tag=SID), e, harness.HARNESSES["codex"], ("restart", SID))
    assert p.tmux.did == []


def test_login_after_outage_is_not_recovery():
    """Ревью Codex 08.12 (круг 2): после обрыва Codex просит войти — «связь вернулась, Codex продолжает» не шлём."""
    back = ("tell", "📡 связь вернулась — Codex продолжает.")
    e = fresh()
    agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1000.0)
    agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1061.0)            # «нет связи»
    for t in (1070.0, 1100.0, 1150.0):
        assert back not in agent_watch.decide(e, win(tag=SID), LOGIN_SCR, lambda: None, t)
    assert back not in agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: None, 1160.0)  # вошёл — отсчёт
    assert back in agent_watch.decide(e, win(tag=SID), screen("idle"), lambda: None, 1191.0)


def test_normal_exit_closes_network_episode():
    """Ревью Codex 08.12 (круг 2): человек вышел сам до NET_OK — о новом обрыве после запуска снова скажем."""
    e = fresh()
    agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1000.0)
    agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 1061.0)            # «нет связи»
    agent_watch.decide(e, win(stopped=True, tag=SID), screen("normal_exit"), lambda: None, 1070.0)
    assert e["nett"] is False and e["net"] == 0.0
    agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 2000.0)
    acts = agent_watch.decide(e, win(tag=SID), screen("network"), lambda: None, 2061.0)
    assert len(acts) == 1 and "ждёт сеть" in acts[0][1]
