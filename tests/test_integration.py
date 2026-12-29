"""Сквозной тест без сети: настоящий tmux (изолированный сервер), фальшивый `claude`, фальшивый Telegram."""

import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
from fakeproc import guard

from gas_pult import bot, transcripts
from gas_pult.bot import Pult
from gas_pult.config import Config


@pytest.fixture(autouse=True)
def _window_name_as_label(monkeypatch):
    """20.11: бот показывает название чата, не имя окна. Здесь проверяются маршруты и кнопки, поэтому подпись —
    имя окна из заглушки; сами подписи — tests/test_bot_labels.py."""
    monkeypatch.setattr(bot.Pult, "label", lambda self, w: w.get("name", ""))


pytestmark = pytest.mark.skipif(not shutil.which("tmux"), reason="нужен tmux")


class FakeApi:
    def __init__(self):
        self.calls = []

    def __call__(self, method, files=None, **params):
        self.calls.append((method, params))
        return {"username": "test_bot"} if method == "getMe" else {}

    def redact(self, text):
        return str(text)

    def texts(self):
        return [p.get("text", "") for m, p in self.calls if m == "sendMessage"]


def wait(cond, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.2)
    return False


@pytest.fixture
def tmux_socket(monkeypatch):
    """Свой сервер tmux по короткому сокету (`tmux -S`). 31.10 13:27 проверка с TMUX_TMPDIR в длинном каталоге:
    путь сокета не поместился (лимит ~104 знака), и остановка «тестового» сервера закрыла боевой с 5 окнами.
    Поэтому — только явный `-S` с коротким путём и проверкой длины; без `-S` tmux в тестах не вызываем."""
    d = tempfile.mkdtemp(prefix="gp-", dir="/tmp")
    sock = os.path.join(d, "s")
    assert len(sock) < 100
    monkeypatch.setenv("GAS_PULT_TMUX_SOCKET", sock)
    monkeypatch.delenv("TMUX", raising=False)
    yield sock
    subprocess.run(["tmux", "-S", sock, "kill-server"], capture_output=True)
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def pult(tmp_path, monkeypatch, tmux_socket):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "claude-projects")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "claude"            # «Claude»: показывает приглашение и печатает всё введённое
    fake.write_text("#!/usr/bin/env bash\nwhile true; do printf '❯ '; read -r line; echo \"got: $line\"; done\n")
    guard(fake)
    fake.chmod(0o755)
    proj = tmp_path / "projects" / "demo"
    proj.mkdir(parents=True)
    cfg = Config(token="t", owners=[1], session="test", claude=str(fake), host="box",
                 project_roots=[str(tmp_path / "projects")])
    p = Pult(cfg)
    p.api = FakeApi()
    p.home = str(tmp_path)
    assert p.tmux.socket == tmux_socket                 # не боевой сервер
    yield p, proj


def msg(text):
    return {"message_id": 1, "chat": {"id": 1}, "from": {"id": 1}, "text": text}


def test_new_session_send_and_receive(pult):
    p, proj = pult
    p.open_session(1, "demo-1", str(proj))
    assert wait(lambda: (p.active() or {}).get("path") == str(proj))   # tmux узнаёт папку не мгновенно
    w = p.active()
    assert w["cmd"] == "claude" and w["name"] == "demo-1"
    assert any("активно" in t for t in p.api.texts())

    p.on_message(msg("привет, Claude"))                      # Telegram → окно
    assert wait(lambda: "got: привет, Claude" in "\n".join(p.tmux.screen(w["id"])))

    stop = threading.Event()                                 # монитор не должен пережить тест: его опрос list-windows
    first = p.after_pause                                    # попал бы в чужие тесты (test_poll_load, 29.12, #1318)

    class Stop(BaseException):                               # не Exception — цикл монитора его не перехватит
        pass

    def gate():
        if stop.is_set():
            raise Stop
        first()

    def run_monitor():
        try:
            p.monitor()
        except Stop:
            pass
    p.after_pause = gate
    mon = threading.Thread(target=run_monitor, daemon=True)
    mon.start()                                              # транскрипт → Telegram
    try:
        time.sleep(1)
        d = transcripts.project_dir(str(proj))
        d.mkdir(parents=True)
        def ans(text):
            return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}],
                                                     "stop_reason": "end_turn"}}
        rows = [{"type": "user", "message": {"content": "вопрос"}}, ans("."), ans("Готово:\n```bash\necho ok\n```")]
        (d / "s.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        assert wait(lambda: any(t.startswith("[demo-1]\nГотово") for t in p.api.texts()))
        assert not any(t == "[demo-1]\n." for t in p.api.texts())            # точку не прислали
        assert wait(lambda: any("команда 1/1" in t for t in p.api.texts()))  # команда — отдельным сообщением
    finally:
        stop.set()
        mon.join(10)
        assert not mon.is_alive(), "монитор не остановился"


def test_settings_reject_unknown_values(pult):
    p, _ = pult
    p.on_callback({"id": "q", "from": {"id": 1}, "message": {"chat": {"id": 1}}, "data": "set:notify=everything"})
    p.on_callback({"id": "q", "from": {"id": 1}, "message": {"chat": {"id": 1}}, "data": "set:owners=1"})
    assert p.state()["notify"] == "all" and "owners" not in p.state()
    p.on_callback({"id": "q", "from": {"id": 1}, "message": {"chat": {"id": 1}}, "data": "set:notify=off"})
    assert p.state()["notify"] == "off"


@pytest.mark.parametrize("argv, ok", [
    (["claude", "--resume"], True),
    (["/home/u/.local/bin/claude"], True),
    (["node", "/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js"], True),
    (["bash", "/tmp/claude"], True),
    (["bash"], False),
    (["vim", "claude.md"], False),
])
def test_is_claude(argv, ok):
    from gas_pult.tmux import is_claude
    assert is_claude(argv) is ok


def test_one_window_per_project(pult):
    p, proj = pult
    p.open_session(1, "demo-1", str(proj))
    assert wait(lambda: (p.active() or {}).get("path") == str(proj))
    first = p.active()["id"]
    p.open_session(1, "demo-2", str(proj))                  # вторая сессия в той же папке — не создаётся
    assert p.active()["id"] == first
    assert len([w for w in p.tmux.windows() if w["cmd"] == "claude"]) == 1
    assert "уже работает «demo-1»" in p.api.texts()[-1]


class Screens:
    """tmux, у которого экран меняется по сценарию; запоминает нажатые клавиши и вставки."""
    def __init__(self, *screens, cmd="claude"):
        self.screens, self.keys_sent, self.pasted, self.cmd = list(screens), [], [], cmd

    def window(self, wid):
        return {"id": wid, "cmd": self.cmd, "mark": "claude"}

    def screen(self, wid, n=25):
        return self.screens[0].splitlines()

    def keys(self, wid, *keys):
        self.keys_sent += keys
        if len(self.screens) > 1:
            self.screens.pop(0)

    def paste(self, wid, text):
        self.pasted.append(text)


def make_pult(monkeypatch, tm):
    from gas_pult import bot
    p = bot.Pult.__new__(bot.Pult)
    p.tmux = tm
    p.locks = Path(tempfile.mkdtemp(prefix="gas-pult-locks-"))
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)
    return p, bot


PROMPT = "● готово\n──────\n❯ \n──────\n  ⏵⏵ auto mode on"
PANEL = "  Settings   Status   Config   Usage   Stats\n  Current session\n  Esc to cancel"


def test_text_after_open_menu_closes_menu_first(monkeypatch):
    tm = Screens(PANEL, PROMPT)
    p, _ = make_pult(monkeypatch, tm)
    p.to_claude({"id": "@1"}, "привет")
    assert tm.keys_sent == ["Escape"] and tm.pasted == ["привет"]


def test_question_is_not_answered_for_human(monkeypatch):
    tm = Screens(" Do you want to proceed?\n ❯ 1. Yes\n   2. No")
    p, bot = make_pult(monkeypatch, tm)
    with pytest.raises(bot.NotReady, match="ждёт ответа"):
        p.to_claude({"id": "@1"}, "привет")
    assert tm.keys_sent == [] and tm.pasted == []          # ни Esc, ни вставки


def test_busy_claude_still_takes_queued_text(monkeypatch):
    tm = Screens("✻ Working… (12s · esc to interrupt)\n──────\n❯ \n──────")
    p, _ = make_pult(monkeypatch, tm)
    p.to_claude({"id": "@1"}, "ещё")
    assert tm.keys_sent == [] and tm.pasted == ["ещё"]


def test_not_ready_is_reported_not_pasted_blind(monkeypatch):
    tm = Screens("Loading…")
    p, bot = make_pult(monkeypatch, tm)
    with pytest.raises(bot.NotReady, match="не готово"):
        p.to_claude({"id": "@1"}, "привет")
    assert tm.pasted == []


def test_open_menu_is_one_message_edited_in_place(monkeypatch):
    from gas_pult import bot
    p = bot.Pult.__new__(bot.Pult)
    p.cfg = type("C", (), {"owners": [1]})()
    calls = []
    p.api = lambda method, **kw: calls.append((method, kw.get("message_id"))) or {"message_id": 77}
    p.screen_msg = lambda w, title: (title, {})
    clock = iter([100, 101, 110, 120])
    monkeypatch.setattr(bot.time, "time", lambda: next(clock))
    shown, w = {}, {"id": "@1"}
    p.show_dialog(w, "❯ 1. Opus\n  2. Sonnet\n  🤖 Opus · ctx used 10%", shown)       # новое меню — одно сообщение
    p.show_dialog(w, "❯ 1. Opus\n  2. Sonnet\n  🤖 Opus · ctx used 11%", shown)       # статус сменился — ничего
    p.show_dialog(w, "  1. Opus\n❯ 2. Sonnet\n  🤖 Opus · ctx used 11%", shown)       # сдвинули выбор — правим
    assert calls == [("sendMessage", None), ("editMessageText", 77)]


def test_own_numbered_message_is_not_a_question(monkeypatch):
    echo = "❯ 1. Слить PR #10 и перезапустить панель?\n  2. Начинать волну 2?\n● Понял, делаю.\n──────\n❯ \n──────"
    tm = Screens(echo)
    p, bot = make_pult(monkeypatch, tm)
    assert not bot.DIALOG.search(echo)
    p.to_claude({"id": "@1"}, "ещё")
    assert tm.pasted == ["ещё"] and tm.keys_sent == []


def test_real_menus_still_recognised():
    from gas_pult import bot
    picker = " Select model\n ❯ 1. Default\n   2. Opus\n Enter to confirm · Esc to exit"
    ask = " Какой вариант?\n ❯ 1. Первый\n   2. Второй\n Enter to select · ↑/↓ to navigate · Esc to cancel"
    perm = " Do you want to proceed?\n ❯ 1. Yes\n   2. No"
    assert all(bot.DIALOG.search(x) and bot.QUESTION.search(x) for x in (picker, ask, perm))


def test_prose_about_hints_is_not_a_menu():
    from gas_pult import bot
    prose = "● Настоящее меню узнаём по подсказке внизу («Enter to confirm», «Esc to cancel»).\n──────\n❯ \n──────"
    assert not bot.DIALOG.search(prose) and not bot.QUESTION.search(prose) and not bot.PANEL.search(prose)


def test_text_never_goes_to_bare_shell(monkeypatch):
    tm = Screens("user@host:~/p$ \n❯ ", cmd="zsh")             # Claude вышел, в окне оболочка (и даже с «❯»)
    p, bot = make_pult(monkeypatch, tm)
    with pytest.raises(bot.NotReady, match="остановлен"):
        p.to_claude({"id": "@1"}, "rm -rf что-нибудь")
    assert tm.pasted == []


def test_tests_never_touch_default_tmux_server():
    """Страховка: в тестах tmux — только с явным `-S` (свой сокет); голый kill-server закрыл бы окна владельца."""
    import pathlib
    import re
    for f in pathlib.Path(__file__).parent.glob("*.py"):
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if re.search(r"kill-server|kill-session", line) and "-S" not in line and "re.search" not in line:
                raise AssertionError(f"{f.name}:{n}: tmux без -S — заденет боевой сервер")


def test_claude_with_long_path_is_recognised(tmp_path, tmux_socket):
    """ps без -ww режет строку до 80 знаков: Claude по длинному пути (npm, глубокая папка) не узнавался."""
    from gas_pult.tmux import Tmux
    deep = tmp_path / ("очень-длинная-папка-" * 4) / "bin"
    deep.mkdir(parents=True)
    fake = deep / "claude"
    fake.write_text("#!/usr/bin/env bash\nwhile true; do read -r line; done\n")
    guard(fake)
    fake.chmod(0o755)
    assert len(str(fake)) > 120
    t = Tmux("long")
    wid = t.new_window("long", str(tmp_path), str(fake))
    assert wait(lambda: (t.window(wid) or {}).get("cmd") == "claude")


def test_bot_rename_flow(tmp_path):
    """20.11: «✏️ Переименовать» в боте меняет название чата (как в панели), имя окна tmux не трогает."""
    from gas_pult import bot
    p = bot.Pult.__new__(bot.Pult)
    p.cfg, p.home = type("C", (), {"data": tmp_path})(), str(tmp_path)
    p.waiting, sent, renamed = {}, [], []
    sid = "0f3c8a2e-1111-4222-8333-444455556666"
    p.send = lambda chat, text, **kw: sent.append(text)
    p.to = lambda chat: (lambda text, **kw: sent.append(text))
    p.tmux = type("T", (), {"window": lambda self, wid: {"id": wid, "name": "old", "cmd": "claude", "sid": sid,
                                                         "path": str(tmp_path)},
                            "rename": lambda self, wid, name: renamed.append((wid, name)) or name})()
    p.waiting[1] = "ren:@4"
    p.on_message({"message_id": 1, "chat": {"id": 1}, "from": {"id": 1}, "text": "магазин"})
    assert renamed == [] and sent[-1] == "✏️ Теперь чат называется «магазин»."


def test_bot_adds_hint_button_to_answer(monkeypatch):
    """Подсказка Claude появляется после ответа — бот дописывает к ответу кнопку «💡 …», нажатие — отправить её."""
    from gas_pult import bot
    p = bot.Pult.__new__(bot.Pult)
    p.cfg = type("C", (), {"owners": [1]})()
    p.lock, p.counter, p.hint_wait, p.hints, calls, pasted = threading.Lock(), 0, {}, {}, [], []
    p.api = lambda method, **kw: calls.append((method, kw)) or {"message_id": 5}
    p.hint_wait["@2"] = {"t": time.time(), "msgs": {1: 5}, "rows": [[("🔊", "say:1")]]}
    hint = [""]
    p.tmux = type("T", (), {"hint": lambda self, wid: hint[0],
                            "window": lambda self, wid: {"id": wid, "name": "shop"}})()
    p.offer_hints()
    assert calls == [] and "@2" in p.hint_wait                     # подсказки ещё нет — ждём
    hint[0] = "запусти тесты"
    p.offer_hints()
    method, kw = calls[-1]
    data = kw["reply_markup"]["inline_keyboard"][-1][0]
    assert method == "editMessageReplyMarkup" and data["text"] == "💡 запусти тесты" and "@2" not in p.hint_wait
    p.to_claude = lambda w, text: pasted.append((w["id"], text))
    p.to = lambda chat: (lambda text, **kw: None)
    p.on_callback({"id": "q", "from": {"id": 1}, "message": {"chat": {"id": 1}}, "data": data["callback_data"]})
    assert pasted == [("@2", "запусти тесты")]


def locked(path) -> bool:
    """Занят ли замок окна — проверка из отдельного процесса, как его увидел бы бот при открытой панели."""
    probe = "import fcntl, sys; fcntl.flock(open(sys.argv[1], 'a'), fcntl.LOCK_EX | fcntl.LOCK_NB)"
    return subprocess.run([sys.executable, "-c", probe, str(path)], capture_output=True).returncode != 0


def test_window_lock_is_seen_by_other_process(monkeypatch):
    p, _ = make_pult(monkeypatch, Screens(PROMPT))
    with p.hold("@1"):
        assert locked(p.locks / "@1.lock")              # бот и панель — разные процессы
        assert not locked(p.locks / "@2.lock")          # другое окно свободно
    assert not locked(p.locks / "@1.lock")


def test_second_writer_waits_for_the_first(monkeypatch):
    p, _ = make_pult(monkeypatch, Screens(PROMPT))
    got = []

    def second():
        with p.hold("@1"):
            got.append("второй")

    with p.hold("@1"):
        t = threading.Thread(target=second)
        t.start()
        t.join(0.3)
        assert got == []                                 # ждёт, пока первый не допишет
    t.join(2)
    assert got == ["второй"]


def test_text_is_pasted_under_window_lock(monkeypatch):
    tm = Screens(PROMPT)
    p, _ = make_pult(monkeypatch, tm)
    seen = []

    def paste(wid, text):
        with open(p.locks / "@1.lock", "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                seen.append("свободно")
            except BlockingIOError:
                seen.append("под замком")

    tm.paste = paste
    p.to_claude({"id": "@1"}, "привет")
    assert seen == ["под замком"]
