"""Окна tmux: список, экран, вставка текста, новые окна с Claude Code."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import ClassVar

from gas_pult.models import profile_of

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

# Вопрос Claude Code «доверять папке?» в новой сессии. Папку выбрал или создал сам человек через пульт — это
# техническая подробность, человека ею не грузим (владелец 18.11): пульт отвечает «да» сам. Жмём Enter, только если
# курсор стоит на пункте «Yes, I trust…» — другой диалог или другой пункт не трогаем.
TRUST_ASK = re.compile(r"Do you trust the files in this folder\?|Is this a project you (created|trust)|"
                       r"Quick safety check|Trust this folder\?", re.I)    # последнее — Codex 0.167 (GAS-79)
TRUST_YES = re.compile(r"^\s*❯\s*1\.\s*Yes, I trust", re.I | re.M)
# Claude Code 2.1.330 (21.11): пункты без номеров и первым — «❯ No, exit» (курсор на «нет»). Старый шаблон не
# совпадал — вопрос доходил до человека, а Enter выбирал «No, exit» (владелец 21.11: «технический вопрос в чате»).
# Теперь ищем строку «Yes, I trust …» и строку с курсором «❯» среди пунктов и двигаем курсор стрелками.
# Codex: «› 1. Trust and continue» / «2. Back to Agent Command Center» (курсор «›») — то же решение владельца 18.11.
TRUST_OPT = re.compile(r"^\s*([❯›]\s*)?(\d+\.\s*)?(Yes, I trust|No, exit|No\b|Trust and continue|Back to Agent "
                       r"Command Center|Open restricted|Open\b)", re.I)
TRUST_OK = re.compile(r"Yes, I trust|Trust and continue", re.I)


def trust_keys(text: str) -> list[str] | None:
    """Клавиши, чтобы ответить «да» на вопрос о доверии папке: [«Down»…, «Enter»]; не вопрос о доверии или не
    понятно, где «Yes» и курсор, — None (тогда ничего не нажимаем: Enter на «No, exit» закрыл бы Claude)."""
    if not TRUST_ASK.search(" ".join(text.split())):     # узкое окно переносит вопрос на две строки (25.11)
        return None
    lines = text.splitlines()
    opts = [i for i, x in enumerate(lines) if TRUST_OPT.match(x)]
    yes = next((i for i in opts if TRUST_OK.search(lines[i])), None)
    cur = next((i for i in opts if lines[i].lstrip().startswith(("❯", "›"))), None)
    if yes is None or cur is None:
        return None
    step = opts.index(yes) - opts.index(cur)
    return ["Down"] * step + ["Up"] * -step + ["Enter"]
TRUST_WAIT = 30.0                  # с: столько после запуска окна ждём вопрос о доверии

# Мало свободной памяти — перед новой или проснувшейся сессией усыпить простаивающие (claude-sleep, если стоит).
LOW_MB = int(os.environ.get("GAS_PULT_LOW_MB", "2000"))
ROOM_IDLE_H = "0.25"               # ч: при нехватке памяти спят сессии без активности дольше 15 минут (обычно — 2 ч)


def free_mb(meminfo: str = "/proc/meminfo") -> int | None:
    """Доступная память (MemAvailable), МБ; не Linux или не прочитать — None."""
    try:
        for line in Path(meminfo).read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def sleeper() -> str:
    """Путь к claude-sleep (спящий режим простаивающих сессий) или ""."""
    p = shutil.which("claude-sleep") or os.path.expanduser("~/.local/bin/claude-sleep")
    return p if os.access(p, os.X_OK) else ""


SLEEP_EVERY = 300                  # с: как часто проверять сессии, ждущие ответа (sleep_waiting)


def sleep_waiting(minutes: int) -> bool:
    """Сессии, которые ждут ответа человека дольше ``minutes`` минут (ход закончен, окно и журнал не менялись), —
    уснуть: ``claude-sleep auto`` с этим порогом (GAS-25 п.2; владелец 19.11 — «идеи сейчас»). Сам claude-sleep не
    трогает занятые сессии (ход, вопрос, дочерний процесс) и список «не усыплять»; проснётся сессия от первого
    сообщения или открытия в панели (``claude --resume``, #298). True — запустили."""
    exe = sleeper()
    if minutes <= 0 or not exe:
        return False
    subprocess.Popen([exe, "auto"], env={**os.environ, "CLAUDE_SLEEP_HOURS": f"{minutes / 60:.3f}"},
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return True


def make_room(low_mb: int | None = None) -> bool:
    """Памяти меньше порога — в фоне усыпить сессии, которые простаивают дольше 15 минут (не те, что в списке
    «не усыплять» claude-sleep). Ничего не спрашиваем: сессия проснётся от клика или сообщения. True — запустили."""
    free, exe = free_mb(), sleeper()
    if free is None or free >= (LOW_MB if low_mb is None else low_mb) or not exe:
        return False
    subprocess.Popen([exe, "auto"], env={**os.environ, "CLAUDE_SLEEP_HOURS": ROOM_IDLE_H},
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return True


def live_sid(pid: int | str, proc: str = "/proc") -> str:
    """id сессии, которую ведёт работающий процесс Claude Code: он сам пишет ``<папка Claude>/sessions/<pid>.json``
    с ``sessionId`` (и меняет его после ``/clear`` и ``/resume``). Папка Claude — из окружения процесса
    (``CLAUDE_CONFIG_DIR``, иначе ``$HOME/.claude``). Это точнее метки окна и «последнего журнала папки»: рядом в той
    же папке пишут другие окна и плановые запуски — их журнал оказывался «свежее», и окно показывало чужую переписку.
    Не прочитать (чужой пользователь, процесс завершился, старый Claude Code) — ""."""
    try:
        raw = Path(f"{proc}/{int(pid)}/environ").read_bytes().decode(errors="replace")
        env = dict(x.split("=", 1) for x in raw.split("\0") if "=" in x)
    except (OSError, ValueError):
        return ""
    base = env.get("CLAUDE_CONFIG_DIR") or (env.get("HOME", "") and os.path.join(env["HOME"], ".claude"))
    if not base:
        return ""
    try:
        sid = str(json.loads((Path(base) / "sessions" / f"{int(pid)}.json").read_text()).get("sessionId") or "")
    except (OSError, ValueError, AttributeError):
        return ""
    return sid if UUID.match(sid) else ""


def model_arg(argv: list[str]) -> str:
    """Модель из аргументов запуска (``--model X`` или ``--model=X``); не задана — ""."""
    for i, a in enumerate(argv):
        if a == "--model" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--model="):
            return a.split("=", 1)[1]
    return ""


def effort_arg(argv: list[str]) -> str:
    """Усилие из запуска: ``--effort X`` (Claude Code, Antigravity) или ``-c model_reasoning_effort="x"`` (Codex)."""
    for i, a in enumerate(argv):
        if a == "--effort" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--effort="):
            return a.split("=", 1)[1]
        if a.startswith("model_reasoning_effort=") or (a == "-c" and i + 1 < len(argv)
                                                       and argv[i + 1].startswith("model_reasoning_effort=")):
            return (a if a.startswith("model_") else argv[i + 1]).split("=", 1)[1].strip("\"'")
    return ""


def agent_model_arg(argv: list[str]) -> str:
    """Модель агента из запуска: ``--model X`` (Claude Code, Antigravity) или ``-m X`` (Codex)."""
    if m := model_arg(argv):
        return m
    return next((argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "-m"), "")


def is_claude(argv: list[str]) -> bool:
    """claude (нативный установщик), node …/@anthropic-ai/claude-code/cli.js (npm), bash /path/claude (обёртка)."""
    return any(os.path.basename(a) == "claude" or "/@anthropic-ai/claude-code/" in a for a in argv[:2])


SHELLS = {"bash", "zsh", "sh", "fish", "dash", "ksh"}


ANSI = re.compile(r"\x1b\[[0-9;]*m")
HINT = re.compile(r"❯[\s\u00a0]*\x1b\[(?:2|38;5;(?:23[89]|24[0-2]))m(.*?)(?:\x1b\[|$)")


def prompt_hint(lines: list[str]) -> str:
    """Подсказка Claude Code в строке ввода: бледный текст (ESC[2m) сразу после «❯» в последней строке ввода.
    Общие заглушки вида «Try "…"» — не подсказка."""
    for raw in reversed(lines[-20:]):
        if not ANSI.sub("", raw).lstrip().startswith("❯"):
            continue
        m = HINT.search(raw)
        text = " ".join(m.group(1).split()) if m else ""
        return "" if not text or text.startswith('Try "') else text[:300]
    return ""


BOX = re.compile(r"^[\s─━═╭╮╰╯│┃]*$")              # рамка поля ввода Claude Code (линии без текста)
RULE = re.compile(r"[─━═]{3}")                     # в строке-рамке есть сама линия, а не только «│»
SGR = re.compile(r"\x1b\[([0-9;]*)m")


def _rule(line: str) -> bool:
    t = ANSI.sub("", line)
    return bool(t.strip()) and bool(BOX.match(t)) and bool(RULE.search(t))


def _ghost(kind: str, n: list[str]) -> bool:
    """Тёмно-серый, которым Claude Code рисует подсказку в светлой теме (2.1.350; набранное — обычным цветом)."""
    v = [int(x or 0) for x in n]
    return 238 <= v[0] <= 242 if kind == "5" else max(v) == min(v) and 80 <= v[0] <= 109


def _first_dim(after: str) -> bool:
    """Первый видимый знак после «❯» — бледный (ESC[2m, в светлой теме — серый)? Курсор (инверсия ESC[7m на пробеле) и
    пробелы пропускаем: пустое поле Claude Code рисует как «❯ <курсор><бледная заглушка>»."""
    dim, grey, i = False, False, 0
    while i < len(after):
        m = SGR.match(after, i)
        if m:
            codes = iter((m.group(1) or "0").split(";"))
            for code in codes:
                if code in ("38", "48"):                # цвет: 38;5;N или 38;2;R;G;B — эти числа не коды
                    kind = next(codes, "")
                    n = [next(codes, "") for _ in range(1 if kind == "5" else 3)]
                    grey = _ghost(kind, n) if code == "38" else grey
                elif code in ("0", ""):
                    dim = grey = False
                elif code == "2":
                    dim = True
                elif code == "22":
                    dim = False
                elif code == "39":
                    grey = False
            i = m.end()
            continue
        if after[i] in " \u00a0":
            i += 1
            continue
        return dim or grey
    return False


def prompt_field(lines: list[str]) -> int:
    """Номер строки «❯» поля ввода Claude Code; нет — -1.

    «❯» Claude Code ставит не только в поле ввода, но и у выбранного пункта любого списка: панель фоновых агентов
    под полем («❯● main»), подсказки файлов после «@», меню. Поле ввода — та строка «❯», над которой рамка и чей текст
    кончается рамкой. Берём последнюю такую; рамок на экране нет (другая программа, старый вид) — последнюю «❯»."""
    marks = [i for i in range(len(lines) - 1, max(-1, len(lines) - 40), -1)
             if ANSI.sub("", lines[i]).lstrip().lstrip("│┃ ").startswith("❯")]
    for i in marks:
        above = next((lines[j] for j in range(i - 1, -1, -1) if ANSI.sub("", lines[j]).strip()), "")
        if not _rule(above):
            continue
        for nxt in lines[i + 1:]:
            if _rule(nxt):
                return i
            if not ANSI.sub("", nxt).strip() or BOX.match(ANSI.sub("", nxt)):
                break
    return marks[0] if marks else -1


def prompt_draft(lines: list[str], dim: bool = False) -> str:
    """Неотправленный текст в поле ввода Claude Code: текст после «❯» в поле ввода (``prompt_field``) и его
    продолжение до нижней рамки. Бледный текст сразу после «❯» — подсказка или заглушка, не черновик; ``dim=True`` —
    отдать и его: так проверяют, не висит ли там НАШ текст (поле не в фокусе Claude Code рисует бледным, а заглушка
    с нашим текстом не совпадёт никогда)."""
    i = prompt_field(lines)
    if i < 0:
        return ""
    after = lines[i].split("❯", 1)[1]
    if (not dim and _first_dim(after)) or not ANSI.sub("", after).strip():
        return ""
    out = [ANSI.sub("", after).strip(" \u00a0│┃")]
    for nxt in lines[i + 1:]:
        t = ANSI.sub("", nxt)
        if BOX.match(t) or not t.strip():
            break
        out.append(t.strip(" │┃"))
    return "\n".join(x.rstrip() for x in out).strip()[:4000]


def is_ours(draft: str, text: str) -> bool:
    """Черновик в поле ввода — это наш вставленный текст: свёрнутая вставка («[Pasted text #1 …]» у Claude Code) или
    начало текста (пробелы и переносы не считаем). Чужой черновик (человек печатает в окне сам) — не трогаем.

    Длинный текст (стенд 17.12): Codex сворачивает его в «[Pasted Content 2520 chars]», часто вместе с несвёрнутым
    началом, а Antigravity показывает с середины — видимый кусок ищем внутри нашего текста."""
    m = re.search(r"\[Pasted (?:text #\d+|Content (\d+) chars)", draft)
    if m and (not m[1] or abs(int(m[1]) - len(text.strip())) <= 2):
        return True
    a, b = (re.sub(r"\s+", "", x) for x in (draft, text))
    n = min(len(a), len(b), 40)
    return n > 0 and (a[:n] == b[:n] or (n == 40 and a[:n] in b))


def window_name(name: str) -> str:
    """Имя сессии (окна tmux): 1–40 знаков, без «:» и «.» — в tmux это разделители цели (сессия:окно.панель)."""
    name = " ".join(str(name).split())
    if not name or len(name) > 40 or re.search(r"[:.]", name):
        raise ValueError("имя — от 1 до 40 знаков, без «:» и «.»")
    return name


def proc_started(pid: int | str, proc: str = "/proc") -> float:
    """Когда запущен процесс (секунды эпохи, точность — около секунды); не прочитать — 0."""
    try:
        ticks = int(Path(f"{proc}/{int(pid)}/stat").read_text().rsplit(")", 1)[1].split()[19])   # поле starttime
        boot = next(int(x.split()[1]) for x in Path(f"{proc}/stat").read_text().splitlines() if x.startswith("btime "))
    except (OSError, ValueError, IndexError, StopIteration):
        return 0.0
    return boot + ticks / os.sysconf("SC_CLK_TCK")


def tty_procs(ttys: list[str]) -> dict[str, list[list[str]]]:
    """Процессы терминалов окон одним вызовом ``ps``: {``pts/3``: [[pid, *argv], …]}. Раньше ``ps`` запускался на каждое
    окно, а каждый ``ps`` читает все процессы машины: 13 окон — около секунды процессора на один список окон."""
    names = sorted({t.removeprefix("/dev/") for t in ttys if t})
    if not names:
        return {}
    # -ww: без него ps режет строку до 80 знаков, и длинный путь к Claude (npm: node …/cli.js) не узнаётся
    ps = subprocess.run(["ps", "-ww", "-t", ",".join(names), "-o", "tty=,pid=,args="], capture_output=True,
                        text=True)
    out: dict[str, list[list[str]]] = {}
    for line in ps.stdout.splitlines():
        if len(parts := line.split()) >= 3:
            out.setdefault(parts[0], []).append(parts[1:])
    return out



def commands_of(pids: list[int]) -> list[str]:
    """Команды агента, которые ещё идут (сборка или сервер в фоне): дочерние оболочки Claude Code, их узнаём по снимку
    окружения ``shell-snapshots`` в строке запуска. Серверы инструментов (MCP) — не команды."""
    ps = subprocess.run(["ps", "-ww", "-e", "-o", "ppid=,args="], capture_output=True, text=True)
    mine, rows = {str(p) for p in pids}, (line.split(None, 1) for line in ps.stdout.splitlines())
    return [x[1] for x in rows if len(x) == 2 and x[0] in mine and "shell-snapshots" in x[1]]


# Авто-сжатие разговора раньше (владелец 20.11: «контекст 92 %, а договаривались сжимать автоматически»). У моделей
# с окном 1M Claude Code сжимает сам около 967K (~96,7 %, code.claude.com/docs/en/model-config); переменная
# CLAUDE_AUTOCOMPACT_PCT_OVERRIDE (1–100, только понижает порог, code.claude.com/docs/en/env-vars) — 80 % окна
# авто-сжатия. Есть в Claude Code 2.1.329 (строка в бинарнике). Задаём окну tmux (-e), а не в команде: selftest
# запускает команду без оболочки.
# Владелец 28.12: сжимать на 250 тыс. токенов во всех окнах. Claude Code берёт процент от окна авто-сжатия за вычетом
# 20 тыс. на ответ (в журнале effectiveWindow): (332500 − 20000) × 80 % = 250000; у моделей с окном меньше порог ниже
# сам. Antigravity (``agy``) — своя переменная, число токенов. Codex — ключом запуска (harness.Codex.COMPACT).
COMPACT_WINDOW, COMPACT_TOKENS = "332500", "250000"
WINDOW_ENV = (("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", "80"), ("CLAUDE_CODE_AUTO_COMPACT_WINDOW", COMPACT_WINDOW),
              ("AGY_CLI_AUTO_COMPACT_OVERRIDE", COMPACT_TOKENS))

class Tmux:
    def __init__(self, session: str, socket: str = "", user: str = "", home: str = "", tmux: str = "tmux"):
        """``socket`` (или ``GAS_PULT_TMUX_SOCKET``) — свой сервер tmux по пути сокета (``tmux -S``): тесты и проверки
        работают только с ним и не видят боевой сервер. Пусто — сервер tmux по умолчанию.

        ``user`` — окна пространства (``tenants.py``): каждая команда tmux идёт как ``sudo -n -u <user> <tmux> -S
        <socket>``, ``home`` — папка, где открывается сессия, оболочка — /bin/bash. Без ``user`` всё как раньше."""
        self.session = session
        self.socket = socket or os.environ.get("GAS_PULT_TMUX_SOCKET", "")
        self.user, self.home = user, home
        self.tmux = ["tmux", "-S", self.socket] if self.socket else ["tmux"]
        if user:
            if not socket:
                raise ValueError("у пространства должен быть свой сокет tmux")
            self.tmux = ["sudo", "-n", "-u", user, tmux, "-S", socket]

    # Сколько секунд список окон можно отдавать из памяти (0 — всегда заново, как раньше). Панель ставит 2 с: за
    # один цикл опроса браузера (сессии, подсказка, история, строка статуса) список нужен 3–4 раза, а у пространства
    # каждый вызов — ``sudo`` (и запись в системный журнал). Любая команда, кроме чтения, забывает запомненное.
    ttl = 0.0
    SPACE_TTL_X = 3.0         # у пространства каждый опрос — sudo и строка в журнале (26.12: ≈440 вызовов в минуту):
    #                           список окон держим втрое дольше; любая запись (новое окно, имя, метка) его забывает
    SESSION_OK_FOR = 10.0     # «сессия main есть» помним 10 с: has-session на каждую запись — лишний sudo
    READ_ONLY: ClassVar = frozenset({"list-windows", "capture-pane", "has-session", "show-options",
                                     "display-message", "-V"})
    # общее для всех Tmux одного сервера: tenants.tmux_of создаёт новый объект на каждый вызов
    _WINS: ClassVar[dict[tuple, tuple[float, list[dict]]]] = {}
    _FORGOT: ClassVar[dict[tuple, float]] = {}            # когда список последний раз устарел
    _WINS_LOCK: ClassVar = threading.Lock()

    def _key(self) -> tuple:
        return (*self.tmux, self.session)

    def forget(self):
        """Список окон изменился (новое окно, имя, метка) — следующий ``windows()`` читает заново."""
        with self._WINS_LOCK:
            self._WINS.pop(self._key(), None)
            self._FORGOT[self._key()] = time.monotonic()

    def run(self, *args: str, input: str | None = None) -> str:
        if not args or args[0] in self.READ_ONLY:
            return subprocess.run([*self.tmux, *args], capture_output=True, text=True, input=input).stdout
        self.forget()
        try:
            return subprocess.run([*self.tmux, *args], capture_output=True, text=True, input=input).stdout
        finally:
            self.forget()                     # и после: соседний запрос мог запомнить список во время команды

    def _ttl(self) -> float:
        return self.ttl * self.SPACE_TTL_X if self.user and self.ttl else self.ttl

    def windows(self) -> list[dict]:
        if self.ttl and (c := self._WINS.get(self._key())) and time.monotonic() - c[0] < self._ttl():
            return [dict(w) for w in c[1]]
        t0 = time.monotonic()
        ws = self._windows()
        if self.ttl:
            with self._WINS_LOCK:                 # пока читали, окна менялись — не запоминаем
                if self._FORGOT.get(self._key(), -1.0) < t0:
                    self._WINS[self._key()] = (t0, [dict(w) for w in ws])
        return ws

    def _windows(self) -> list[dict]:
        out = self.run("list-windows", "-t", self.session, "-F", "#{window_id}\t#{window_index}\t#{window_name}\t"
                       "#{pane_current_command}\t#{pane_current_path}\t#{pane_tty}\t#{@gas_pult}\t#{@gas_pult_by}\t"
                       "#{@gas_pult_sid}\t#{@gas_pult_from}\t#{@gas_pult_focus}\t#{@gas_pult_prev}\t#{start_time}")
        # from — окно, из которого это открыли командой tmux (spawned.py): видно по фокус-ссылке родителя
        # sid — id сессии Claude Code (``--session-id``): у окна свой журнал, а не «последний в папке»
        # focus — id фокус-ссылки, по которой окно открыли (``set_focus``): по ссылке на проект видны только такие
        # prev — id прежней сессии чата: агент окна сменился, своей сессии у нового ещё нет (``set_prev``)
        # tm — когда запущен этот tmux: после перезапуска те же номера окон — у других чатов (``focus_window``)
        keys = ("id", "idx", "name", "cmd", "path", "tty", "mark", "by", "sid", "from", "focus", "prev", "tm")
        ws = [dict(zip(keys, line.split("\t"), strict=False)) for line in out.splitlines()]
        procs = tty_procs([w.get("tty", "") for w in ws])
        for w in ws:  # Claude может быть запущен через bash -c — смотрим все процессы терминала окна
            procs_w = procs.get(w.get("tty", "").removeprefix("/dev/"), [])        # [[pid, argv…], …]
            claude = [p[1:] for p in procs_w if is_claude(p[1:])]
            # спящее окно (claude-sleep): заглушка с argv0 «claude» ждёт первое сообщение — файла сессии у неё нет,
            # id разговора — в её аргументах: … claude-sleep stub <id> <папка>
            stub = next((a for a in claude if "stub" in a and any(x.endswith("claude-sleep") for x in a)), None)
            if stub:
                i = stub.index("stub")
                sid = stub[i + 1] if len(stub) > i + 1 and UUID.match(stub[i + 1]) else ""
                w["sleep"] = True
                if sid:
                    w["tag"], w["sid"] = w.get("sid", ""), sid
            # журнал окна — по самому процессу Claude (sessions/<pid>.json), а не по метке или «последнему в папке»
            live = next((sid for p in procs_w if is_claude(p[1:]) and (sid := live_sid(p[0]))), "")
            if live:
                w["tag"], w["sid"], w["live"] = w.get("sid", ""), live, True
            if claude:
                w["cmd"] = "claude"
                with contextlib.suppress(OSError, ValueError, StopIteration):   # когда запущен агент (окна старше MCP)
                    w["born"] = proc_started(next(p[0] for p in procs_w if is_claude(p[1:])))
            w["harness"] = "claude" if claude else ""      # какой агент в окне (harness.py); "" — агента нет
            if not claude:                                  # другой агент (Pi, …): окно, его сессия и «работает»
                from gas_pult import harness
                other = [(p, h) for p in procs_w if (h := harness.detect(p[1:])) and h.name != "claude"]
                if other:
                    (pid, *_), h = other[0]
                    w["harness"], w["cmd"] = h.name, h.name
                    w["born"] = proc_started(pid)             # разговор окна — не раньше (harness.bind)
                    argv = other[0][0][1:]
                    w["asked"], w["asked_effort"] = agent_model_arg(argv), effort_arg(argv)
                    if sid := next((s for p, x in other if x is h and (s := h.live_sid(p[0]))), ""):
                        w["tag"], w["sid"], w["live"] = w.get("sid", ""), sid, True
            w["profile"] = profile_of(claude[0]) if claude else ""   # у какого поставщика модели (models.py)
            if claude or "asked" not in w:                           # у другого агента — из его запуска (выше)
                w["asked"] = model_arg(claude[0]) if claude else ""  # с какой моделью запущен (--model)
                w["asked_effort"] = effort_arg(claude[0]) if claude else ""     # и с каким усилием (--effort)
            w["channel"] = any("--channels" in p for p in claude)   # у окна свой Telegram — не дублируем
            # окно открыл пульт (метка — поставщик), а Claude в нём завершился и осталась оболочка — «остановлена»
            w["stopped"] = not w["harness"] and bool(w.get("mark")) and w["cmd"] in SHELLS
        return ws

    def capture(self, wid: str, *flags: str) -> str:
        """Экран окна. Длинную просьбу агента пульт читает в высоком окне (``askfull``, метка ``@pult_tall``) — это доли
        секунды: ждём обычный вид, иначе поле ввода или вопрос не найдутся."""
        until = time.monotonic() + self.TALL_WAIT
        while True:
            tall, _, screen = self.run("display-message", "-p", "-t", wid, "#{@pult_tall}", ";",
                                       "capture-pane", "-p", *flags, "-t", wid).partition("\n")
            if not tall or time.monotonic() > until:
                return screen
            time.sleep(0.05)

    def draft(self, wid: str, dim: bool = False) -> str:
        """Неотправленный текст в поле ввода окна (``prompt_draft``); нет — пусто."""
        return prompt_draft(self.capture(wid, "-e", "-J").splitlines(), dim=dim)

    def field(self, wid: str) -> tuple[str, str]:
        """Поле ввода одним снимком: (черновик, он же вместе с бледным текстом) — см. ``prompt_draft``."""
        lines = self.capture(wid, "-e", "-J").splitlines()
        return prompt_draft(lines), prompt_draft(lines, dim=True)

    def hint(self, wid: str) -> str:
        """Что Claude Code предлагает написать следующим (бледный текст в строке ввода); нет — пусто."""
        return prompt_hint(self.capture(wid, "-e", "-J").splitlines())

    def rename(self, wid: str, name: str) -> str:
        """Переименовать окно. Снимок claude-restore берёт имя из tmux — новое имя переживёт перезапуск."""
        name = window_name(name)
        self.forget()
        r = subprocess.run([*self.tmux, "rename-window", "-t", wid, name], capture_output=True, text=True)
        self.forget()
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "tmux rename-window не сработал")
        return name

    def window(self, wid: str) -> dict | None:
        return next((w for w in self.windows() if w["id"] == wid), None)

    def screen(self, wid: str, n: int = 25) -> list[str]:
        # -J склеивает строки, перенесённые по ширине окна (длинные ссылки, пути) — читаются целиком
        return [line.rstrip() for line in self.capture(wid, "-J").splitlines() if line.strip()][-n:]

    TALL_WAIT = 4.0                     # с: дольше высоким окно не бывает (``askfull.GUARD`` вернёт размер сам)
    SUBMIT_TRIES = (1.0, 2.0, 3.5)      # с после вставки: проверить, ушёл ли текст; не ушёл — Enter ещё раз
    AGENT_TRIES = (1.0, 2.0, 3.5, 6.0, 10.0)        # Codex на холодном старте теряет Enter до 10 с (стенд 17.12)
    BLIND = 3.5                         # с: столько ждём поле, которого не видно; дальше на экране вопрос агента

    def paste(self, wid: str, text: str, sleep=time.sleep, box=None) -> bool:
        """Bracketed paste: многострочный текст не отправится раньше времени; Enter — отдельно. Ушёл — True; так и
        висит в поле ввода после повторов Enter — False. Подробности (сколько повторов, что в поле) — ``paste_ex``;
        итог последней вставки этого потока — ``last_paste.r`` (для журнала доставок)."""
        r = self.last_paste.r = self.paste_ex(wid, text, sleep, box)
        return r["ok"]

    last_paste = threading.local()

    def paste_ex(self, wid: str, text: str, sleep=time.sleep, box=None) -> dict:
        """Под нагрузкой Claude Code ещё разбирает длинную вставку («[Pasted text #1 +N lines]»), когда приходит
        Enter, — и Enter теряется: текст остаётся в поле ввода неотправленным, а пульт пишет «Доставлено». Поэтому
        после Enter смотрим поле ввода (``field``, вместе с бледным текстом — поле не в фокусе рисуется бледным): там
        всё ещё наш текст — Enter ещё раз (до трёх).

        Текст — та самая подсказка Claude Code в строке ввода (💡 в боте и в панели) — принимаем её клавишей Tab, а не
        вставкой: так Claude Code засчитывает подсказку использованной. Вставку он считает «неиспользованной», и после
        20 таких подряд показывает подсказки реже (Claude Code 2.1.332: «Showing fewer prompt suggestions»; 27.11).

        ``box`` — что в поле ввода другого агента (``harness.input_box``); без него поле Codex и Antigravity всегда
        казалось пустым: просьба пульта ждала Enter 10 с, и следующее сообщение человека приклеивалось к ней (17.12).

        ``{"ok": bool, "result": "sent" | "retried N" | "stuck", "after": "empty" | "ours" | "other"}``."""
        if self.hint(wid) == " ".join(text.split()):
            self.keys(wid, "Tab")                        # принять подсказку (документация Claude Code: Tab)
        else:
            self.run("load-buffer", "-b", "gas-pult", "-", input=text)
            self.run("paste-buffer", "-p", "-d", "-b", "gas-pult", "-t", wid)
        sleep(0.5)
        self.keys(wid, "Enter")
        waited, tries = 0.0, 0

        def done(seen: tuple[str, str]) -> dict | None:
            plain, left = seen
            if left and is_ours(left, text):
                return None
            return {"ok": True, "result": f"retried {tries}" if tries else "sent",
                    "after": "other" if plain else "empty"}

        def look(last: bool = False) -> tuple[str, str] | None:
            """None — поля на экране нет (вопрос агента, перерисовка): смотрим ещё раз, Enter вслепую не жмём."""
            if not box:
                return self.field(wid)
            now = box()
            return None if now is None and not last else (now or "",) * 2

        for at in self.AGENT_TRIES if box else self.SUBMIT_TRIES:
            sleep(at - waited)
            waited = at
            if (seen := look(last=at >= self.BLIND)) is None:
                continue
            if r := done(seen):
                return r
            self.keys(wid, "Enter")
            tries += 1
        sleep(0.8)
        return done(look(last=True)) or {"ok": False, "result": "stuck", "after": "ours"}

    def wake(self, wid: str, text: str):
        """Разбудить спящее окно сообщением: заглушка читает строки, а не вставку (маркеры bracketed paste попали бы
        в текст) — набираем текст как с клавиатуры и Enter; claude --resume стартует уже с этим сообщением."""
        self.run("send-keys", "-t", wid, "-l", text)
        self.run("send-keys", "-t", wid, "Enter")

    def owner_tmux(self) -> bool:
        """Обычный tmux владельца (не пространство и не отдельный сокет тестов) — только тут трогаем чужие окна."""
        return not self.socket and not self.user

    def wake_open(self, wid: str):
        """Человек открыл спящую сессию — будим её без сообщения (пустой Enter заглушке claude-sleep)."""
        if self.owner_tmux():
            make_room()
        self.run("send-keys", "-t", wid, "Enter")
        self.watch_trust(wid)

    def accept_trust(self, wid: str, wait: float = TRUST_WAIT, step: float = 0.3, settle: float = 2.0) -> bool:
        """Ждать до ``wait`` с вопрос «доверять папке?» в окне и ответить «да». True — ответили и вопроса больше нет.

        25.11 (владелец: «доверять» не сработало, человек не смог написать): нажатия, отправленные пока Claude Code
        ещё рисует экран, теряются — раньше пульт после первой попытки переставал следить. Теперь опрос каждые 0,3 с,
        после нажатий ждём до ``settle`` с, что вопрос исчез, иначе отвечаем снова."""
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if keys := trust_keys("\n".join(self.screen(wid, 30))):
                for k in keys:
                    self.run("send-keys", "-t", wid, k)
                    time.sleep(0.05)
                gone = time.monotonic() + settle
                while time.monotonic() < gone:
                    time.sleep(step)
                    if not TRUST_ASK.search(" ".join("\n".join(self.screen(wid, 30)).split())):
                        return True
                continue
            time.sleep(step)
        return False

    def watch_trust(self, wid: str):
        threading.Thread(target=self.accept_trust, args=(wid,), daemon=True, name=f"trust-{wid}").start()

    def type(self, wid: str, text: str):
        self.run("send-keys", "-t", wid, "-l", text)

    def keys(self, wid: str, *keys: str):
        self.run("send-keys", "-t", wid, *keys)

    def kill(self, wid: str):
        self.run("kill-window", "-t", wid)

    def shell(self) -> str:
        """Оболочка после выхода Claude: у пространства — /bin/bash (у его пользователя входа нет), иначе $SHELL."""
        return "/bin/bash" if self.user else os.environ.get("SHELL", "/bin/bash")

    _SESS: ClassVar[dict[tuple, float]] = {}

    def ensure_session(self):
        if self.user and time.monotonic() - self._SESS.get(self._key(), -1e9) < self.SESSION_OK_FOR:
            return                                  # недавно видели — не спрашиваем снова (sudo)
        if subprocess.run([*self.tmux, "has-session", "-t", self.session], capture_output=True).returncode == 0:
            self._SESS[self._key()] = time.monotonic()
            return
        cmd = [*self.tmux, "new-session", "-d", "-s", self.session, "-c", self.home or os.path.expanduser("~")]
        if sys.platform == "linux" and shutil.which("systemd-run") and not self.socket:
            # сервер tmux — в своей группе systemd: иначе перезапуск службы пульта убьёт все окна
            cmd = ["systemd-run", "--user", "--scope", "--quiet", "--collect",
                   f"--unit=gas-pult-tmux-{int(time.time())}", *cmd]
        subprocess.run(cmd, check=True)
        self.spawn_hook()

    def spawn_hook(self) -> bool:
        """Хук «окно открыли из окна» (spawned.py) — только на tmux владельца: у пространств свой сервер, и окно
        пространства по ссылке владельца не видно. True — поставлен."""
        if not self.owner_tmux():
            return False
        from gas_pult import spawned
        try:
            return spawned.install(self.run)
        except OSError:
            return False

    def env_args(self) -> list[str]:
        return [x for k, v in WINDOW_ENV for x in ("-e", f"{k}={v}")]

    def new_shell(self, name: str, path: str) -> str:
        """Окно с обычной оболочкой (без Claude и без метки сессии) — вкладка терминала отладчика в песочнице. Для
        tmux пространства оболочка — /bin/bash его пользователя (``shell``), а не владельца. Возвращает id окна."""
        self.ensure_session()
        self.forget()
        r = subprocess.run([*self.tmux, "new-window", "-P", "-F", "#{window_id}", "-t", f"{self.session}:",
                            "-n", name, "-c", path, f"exec {shlex.quote(self.shell())}"],
                           capture_output=True, text=True)
        self.forget()
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "tmux new-window не сработал")
        return r.stdout.split()[0]

    def new_window(self, name: str, path: str, command: str, mark: str = "claude", by: str = "", sid: str = "") -> str:
        """Новое окно с командой (Claude); после её выхода остаётся шелл. Возвращает id окна.

        ``mark`` (поставщик модели) пишется в опцию окна ``@gas_pult``: по ней видно, что окно — сессия пульта, даже
        когда Claude в нём завершился (тогда сессия «остановлена», а не пропадает). ``by`` — Telegram ID человека,
        открывшего окно со своей папкой Claude Code (``@gas_pult_by``); пусто — окно владельца.
        Памяти мало — сначала усыпляем простаивающие сессии; вопрос «доверять папке?» пульт закрывает сам."""
        if self.owner_tmux():
            make_room()
        self.ensure_session()
        shell = self.shell()
        self.forget()
        r = subprocess.run([*self.tmux, "new-window", "-P", "-F", "#{window_id}", "-t", f"{self.session}:",
                            "-n", name, "-c", path, *self.env_args(), f"{command}; exec {shlex.quote(shell)}"],
                           capture_output=True, text=True)
        self.forget()
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "tmux new-window не сработал")
        wid = r.stdout.split()[0]
        self.run("set-option", "-w", "-t", wid, "@gas_pult", mark or "claude")
        if by:
            self.run("set-option", "-w", "-t", wid, "@gas_pult_by", str(by))
        if sid:
            self.set_sid(wid, sid)
        self.watch_trust(wid)
        return wid

    def set_focus(self, wid: str, rid: str):
        """Метка окна ``@gas_pult_focus`` — фокус-ссылка, по которой его открыли. Живёт и гаснет вместе с окном: новое
        окно с тем же номером (после перезапуска tmux) метки не получит."""
        self.run("set-option", "-w", "-t", wid, "@gas_pult_focus", rid)

    def set_prev(self, wid: str, sid: str):
        """Метка окна ``@gas_pult_prev`` — чей чат продолжает новый агент; пусто — снять (сессию связали с чатом)."""
        if sid:
            self.run("set-option", "-w", "-t", wid, "@gas_pult_prev", sid)
        else:
            self.run("set-option", "-w", "-u", "-t", wid, "@gas_pult_prev")

    def set_sid(self, wid: str, sid: str):
        """Метка окна ``@gas_pult_sid`` — id сессии Claude Code, чей журнал читать; пусто — снять (старый способ)."""
        if sid:
            self.run("set-option", "-w", "-t", wid, "@gas_pult_sid", sid)
        else:
            self.run("set-option", "-w", "-u", "-t", wid, "@gas_pult_sid")

    def respawn(self, wid: str, path: str, command: str, mark: str = "claude", sid: str | None = None):
        """Запустить Claude заново в том же окне (то же имя и id): оболочку — закрыть, команду — запустить."""
        if self.owner_tmux():
            make_room()
        shell = self.shell()
        self.forget()
        r = subprocess.run([*self.tmux, "respawn-window", "-k", "-t", wid, "-c", path, *self.env_args(),
                            f"{command}; exec {shlex.quote(shell)}"], capture_output=True, text=True)
        self.forget()
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "tmux respawn-window не сработал")
        self.run("set-option", "-w", "-t", wid, "@gas_pult", mark or "claude")
        if sid is not None:                              # None — метку окна не трогаем
            self.set_sid(wid, sid)
