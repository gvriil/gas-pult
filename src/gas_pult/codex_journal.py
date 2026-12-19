"""Журнал Codex (OpenAI, codex-cli): ``~/.codex/sessions/ГГГГ/ММ/ДД/rollout-…-<id>.jsonl`` — JSON построчно.

Первая строка — ``session_meta`` (``id`` сессии, ``cwd`` — папка). Дальше: ``turn_context`` (модель),
``response_item`` (``message`` с ролью user/assistant/developer, вызовы инструментов), ``event_msg`` (``task_started``,
``task_complete`` с ``last_agent_message``). Пульт только читает журнал: лента окна, статус хода, ответы для Telegram.
Вход Codex (``~/.codex/auth.json``) пульт не открывает. Владелец 30.11: Codex — участник работы пульта.
Только стандартная библиотека.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from gas_pult.transcripts import is_note, shown

_lock = threading.Lock()
_cache: dict[str, tuple] = {}
_meta: dict[str, tuple] = {}
SID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SERVICE = ("<environment_context", "<user_instructions", "# AGENTS.md", "<permissions", "<skills_instructions")


def root() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"


def valid_sid(sid) -> str:
    sid = str(sid or "").strip().lower()
    return sid if SID.match(sid) else ""


def meta(f: Path) -> dict:
    """``session_meta`` файла: id и папка (кэш по размеру и времени)."""
    try:
        st = f.stat()
    except OSError:
        return {}
    key = (st.st_size, st.st_mtime_ns)
    with _lock:
        c = _meta.get(str(f))
        if c and c[0] == key:
            return c[1]
    out = {}
    try:
        with f.open(encoding="utf-8") as fh:
            e = json.loads(fh.readline() or "{}")
        if e.get("type") == "session_meta":
            p = e.get("payload") or {}
            out = {"id": str(p.get("id") or ""), "cwd": str(p.get("cwd") or ""),
                   # помощник Codex (spawn_agent: «review» и т. п.) пишет свой журнал — это не разговор окна
                   "sub": isinstance(p.get("source"), dict) and "subagent" in p["source"]}
    except (OSError, ValueError):
        pass
    with _lock:
        _meta[str(f)] = (key, out)
    return out


def current(path: str, base: Path | None = None, sid: str = "") -> Path | None:
    """Журнал окна: сессия ``sid``; без неё — самая свежая сессия папки ``path``."""
    base = base or root()
    try:
        files = sorted(base.glob("*/*/*/rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return None
    sid = valid_sid(sid)
    want = os.path.realpath(path) if path else ""
    for f in files:
        m = meta(f)
        if sid and m.get("id") == sid:
            return f
        if not sid and want and m.get("cwd") and os.path.realpath(m["cwd"]) == want:
            return f
    return None


def _rows(f: Path):
    try:
        with f.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict):
                    yield e
    except OSError:
        return


def _text(content) -> str:
    if isinstance(content, str):
        return content.strip()
    return "\n".join(str(b.get("text") or "") for b in content or [] if isinstance(b, dict)
                     and b.get("type") in ("input_text", "output_text", "text")).strip()


def parse(f: Path) -> tuple[list[dict], str]:
    """(лента [{role, text, ts}], модель). Служебные вставки Codex (AGENTS.md, окружение, роль developer) — не лента."""
    st = f.stat()
    key = (st.st_ino, st.st_size, st.st_mtime_ns)
    with _lock:
        c = _cache.get(str(f))
        if c and c[0] == key:
            return c[1], c[2]
    items: list[dict] = []
    model = ""
    for e in _rows(f):
        p, ts = e.get("payload") or {}, str(e.get("timestamp", ""))[:16].replace("T", " ")
        if e.get("type") == "turn_context":
            model = str(p.get("model") or model)
        if e.get("type") != "response_item" or p.get("type") != "message":
            continue
        role, t = p.get("role"), _text(p.get("content"))
        if not t or role not in ("user", "assistant") or (role == "user" and t.startswith(SERVICE)):
            continue
        if role == "assistant" and items and items[-1]["role"] == "assistant":
            items[-1]["text"] += "\n\n" + t
        else:
            items.append({"role": role, "text": t, "ts": ts})
    with _lock:
        _cache[str(f)] = (key, items, model)
        if len(_cache) > 32:
            _cache.pop(next(iter(_cache)))
    return items, model


def history(f: Path | None, limit: int = 30, before: int | None = None) -> tuple[list[dict], bool]:
    if not f:
        return [], False
    items, _ = parse(f)
    end = len(items) if before is None else max(0, min(before, len(items)))
    start = max(0, end - limit)
    return [{**it, "i": n} for n, it in enumerate(items[start:end], start)], start > 0


def status(f: Path | None) -> dict:
    """Статус хода в форме ``activity.parse``: ``task_started`` — ход начат, вызов инструмента без ответа — работает,
    ``reasoning`` — думает, ``task_complete`` — готово."""
    from gas_pult import activity
    turn = last = said = 0.0
    done, state, open_tools = True, "idle", {}
    for e in _rows(f) if f else ():
        p, ts = e.get("payload") or {}, activity.stamp(e.get("timestamp", ""))
        last = ts or last
        t, pt = e.get("type"), p.get("type")
        if t == "event_msg" and pt == "task_started":
            turn, done, state, open_tools = ts, False, "started", {}
        elif t == "event_msg" and pt == "task_complete":
            done, state, open_tools = True, "done", {}
        elif t == "response_item" and pt in ("function_call", "custom_tool_call"):
            open_tools[str(p.get("call_id"))] = (str(p.get("name", "")), ts)
            state = "tool"
        elif t == "response_item" and pt in ("function_call_output", "custom_tool_call_output"):
            open_tools.pop(str(p.get("call_id")), None)
            state = "thinking"
        elif t == "response_item" and pt == "reasoning":
            state = "thinking"
        elif t == "response_item" and pt == "message" and p.get("role") == "assistant" and _text(p.get("content")):
            state, said = "text", ts or said
    out = {"turn": turn, "last": last, "said": said, "prompt": "", "queued": 0, "enq": 0.0, "picked": 0.0, "tool": ""}
    T = activity.TEXTS
    if not turn and not last:
        return {**out, "phase": "idle", "text": "", "since": 0.0}
    if done:
        return {**out, "phase": "done", "text": T["done"], "since": last}
    if open_tools:
        name, ts = list(open_tools.values())[-1]
        return {**out, "phase": "working", "text": activity.describe(name, {}), "tool": name, "since": ts or last}
    if state == "started":
        return {**out, "phase": "started", "text": T["started"], "since": turn}
    return {**out, "phase": "thinking", "text": T["thinking"], "since": last}


def answers_at(f: Path | None) -> list[tuple[float, str]]:
    """Законченные ответы: ``task_complete.last_agent_message`` с временем (для Telegram — как у Pi)."""
    from gas_pult import activity
    out = []
    for e in _rows(f) if f else ():
        p = e.get("payload") or {}
        msg = str(p.get("last_agent_message") or "").strip()
        if e.get("type") == "event_msg" and p.get("type") == "task_complete" and msg:
            out.append((activity.stamp(e.get("timestamp", "")), msg))
    return out


# ---------- окно Codex: чей разговор ведёт процесс и что на экране (сторож agent_watch.py, GAS-79, 08.12) ----------
ROLLOUT = re.compile(r"/rollout-[^/]*-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl$")


def _mtime(f: Path) -> float:
    try:
        return f.stat().st_mtime
    except OSError:
        return 0.0


def live_sid(pid, proc: str = "/proc") -> str:
    """Разговор работающего процесса Codex — по журналу ``rollout-…-<id>.jsonl``, который процесс держит открытым
    (``/proc/<pid>/fd``), как у Claude Code по ``sessions/<pid>.json``. Не «самый свежий журнал папки»: там бывает
    чужой ``codex exec`` (второе мнение, проверка PR) — 08.12 пульт показывал его вместо разговора окна. Журнал
    помощника (spawn_agent) — не разговор окна. Журнала ещё нет (новое окно до первого сообщения) — id из
    аргументов ``codex resume <id>``; нет и его — ""."""
    base = Path(proc) / str(pid)
    found: list[tuple[Path, str]] = []
    try:
        for fd in (base / "fd").iterdir():
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            if m := ROLLOUT.search(target):
                found.append((Path(target), m.group(1)))
    except (OSError, ValueError):
        pass
    main = [x for x in found if (m := meta(x[0])) and not m.get("sub") and m.get("id") == x[1]]
    if main:
        return max(main, key=lambda x: _mtime(x[0]))[1]
    try:
        argv = (base / "cmdline").read_bytes().decode(errors="replace").split("\0")
    except (OSError, ValueError):
        return ""
    return resume_arg(argv)


def resume_arg(argv: list[str]) -> str:
    """``codex … resume <id>`` → id; иначе ""."""
    if "resume" in argv:
        i = argv.index("resume")
        return next((s for a in argv[i + 1:] if (s := valid_sid(a))), "")
    return ""


def open_turn(f: Path | None) -> str:
    """Ход, который начат и не закончен (``task_started`` без ``task_complete``/``turn_aborted``): id хода или ""."""
    turn = ""
    for e in _rows(f) if f else ():
        p = e.get("payload") or {}
        if e.get("type") != "event_msg":
            continue
        if p.get("type") == "task_started":
            turn = str(p.get("turn_id") or "") or "?"
        elif p.get("type") in ("task_complete", "turn_aborted"):
            turn = ""
    return turn


_limits: dict[str, tuple] = {}


def limits(f: Path | None) -> dict:
    """Последний снимок лимитов подписки из журнала (``token_count.rate_limits``, его пишет сам Codex): ``{}`` — нет.
    Сторож спрашивает раз в 5 с — журнал перечитывается, только когда он изменился."""
    if not f:
        return {}
    try:
        st = f.stat()
    except OSError:
        return {}
    key = (st.st_size, st.st_mtime_ns)
    with _lock:
        if (c := _limits.get(str(f))) and c[0] == key:
            return c[1]
    last: dict = {}
    for e in _rows(f):
        p = e.get("payload") or {}
        if e.get("type") == "event_msg" and p.get("type") == "token_count" and isinstance(p.get("rate_limits"), dict):
            last = p["rate_limits"]
    with _lock:
        _limits[str(f)] = (key, last)
        if len(_limits) > 32:
            _limits.pop(next(iter(_limits)))
    return last


def limit_hit(rl: dict) -> float:
    """Лимит подписки исчерпан — время сброса (секунды; 0.0 — неизвестно); не исчерпан — -1.0."""
    windows = [w for w in (rl.get("primary"), rl.get("secondary")) if isinstance(w, dict)]
    full = [w for w in windows if (w.get("used_percent") or 0) >= 100]
    if not (rl.get("rate_limit_reached_type") or full):
        return -1.0
    at = [float(w.get("resets_at") or 0) for w in full or windows]
    return max(at) if at else 0.0


# Экран окна Codex (Codex 0.167, образцы — tests/fixtures/codex_screens/). Вопрос на экране «съедает» вставку пульта:
# Enter в окне «Update available» запускал обновление Codex (npm install -g) и выход — сообщение терялось, окно падало.
ASK_RUN = re.compile(r"Would you like to (run the following command|make the following edits|send input to the "
                     r"existing terminal)\?|Press enter to confirm or esc to cancel", re.I)
ASK_UPDATE = re.compile(r"Update available\b.*\d+\.\d+|Update now \(runs", re.I)
ASK_TRUST = re.compile(r"Trust this folder\?")
LOGIN = re.compile(r"Sign in with ChatGPT|sign in again|could not be refreshed|Sign-in required", re.I)
LIMIT = re.compile(r"You[’']ve hit your usage limit", re.I)
NET_WAIT = re.compile(r"Reconnecting(?:\.\.\.|…).*esc to interrupt", re.I)
READY = re.compile(r"\? for shortcuts")                # поле ввода Codex свободно (подсказка внизу экрана)
# После выхода процесса — что напечатано в окне (оболочка): штатный выход, убит сигналом, не поднялся без сети.
EXIT_OK = re.compile(r"To continue this session, run")
# bash: «bash: line 1: 733297 Killed   /…/codex …» (kill -9, OOM), «… Segmentation fault (core dumped)»; паника Rust
EXIT_SIGNAL = re.compile(r"(?:^|\s)(?:\S+: line \d+: )?\d+\s+(Killed|Terminated|Aborted|Segmentation fault|Bus error|"
                         r"Hangup)\b|panicked at", re.M)
EXIT_BOOT = re.compile(r"^Error: .+", re.M)
EXIT_UPDATE = re.compile(r"Updating Codex via")

WHY = {
    "approval": "Codex ждёт вашего решения: разрешить команду или правку. Ответьте в окне (1 — да, Esc — нет), "
                "потом пишите",
    "update": "Codex предлагает обновиться и ждёт ответа. Обновление делает владелец; в окне выберите «2. Skip» "
              "(или Esc), потом пишите",
    "trust": "Codex спрашивает, доверять ли папке. Ответьте в окне (1 — доверять), потом пишите",
    "login": "Codex просит войти в ChatGPT заново. Пульт вход не выполняет: в терминале сервера — codex login, "
             "затем «Перезапустить» сессию",
}


def screen_kind(text: str) -> str:
    """Что показывает живое окно Codex: approval · update · trust · login · limit · network (ждёт сеть) · ""."""
    if ASK_UPDATE.search(text):
        return "update"
    if ASK_TRUST.search(text):
        return "trust"
    if ASK_RUN.search(text):
        return "approval"
    if NET_WAIT.search(text):
        return "network"
    if LIMIT.search(text):
        return "limit"
    if LOGIN.search(text) and not re.search(r"esc to interrupt", text, re.I):
        return "login"
    return ""


def blocked(text: str) -> str:
    """Вставлять текст в окно нельзя — причина для человека (вопрос Codex на экране); можно — ""."""
    return WHY.get(screen_kind(text), "")


def exit_kind(text: str) -> str:
    """Почему Codex вышел (экран окна с оболочкой): normal — штатно (/exit, Ctrl+C), killed — убит сигналом или
    упал, login — нужен вход, boot — не поднялся (обычно нет сети: «account/read failed during TUI bootstrap»),
    update — вышел ради обновления; "" — не понять (тогда сторож ничего не делает)."""
    lines = [x for x in text.strip().splitlines() if x.strip()]
    tail = "\n".join(lines[-12:])                             # «To continue…» — 4–5 строк над приглашением оболочки
    last = "\n".join(lines[-4:])                              # признак сбоя — прямо над приглашением: дальше человек
    if EXIT_OK.search(tail):                                  # уже работал в оболочке — это не наш случай
        return "normal"
    if EXIT_SIGNAL.search(last):
        return "killed"
    if EXIT_UPDATE.search(last):
        return "update"
    if m := EXIT_BOOT.search(last):
        return "login" if LOGIN.search(m.group(0)) else "boot"
    return ""


def last_user(f: Path | None) -> str:
    """Последнее сообщение человека в разговоре — кратко, для уведомления «какая задача прервалась»."""
    items = parse(f)[0] if f else []
    return shown(next((x["text"] for x in reversed(items) if x["role"] == "user" and not is_note(x["text"])), ""))


def models(base: Path | None = None) -> list[str]:
    """Модели подписки — из ``~/.codex/models_cache.json`` (его пишет сам Codex); вход и ключи не читаем."""
    f = (base or root().parent) / "models_cache.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(m.get("slug") or m.get("id") or "") for m in d.get("models") or [] if isinstance(m, dict)
            and (m.get("slug") or m.get("id"))]


def catalog(base: Path | None = None) -> list[dict]:
    """Модели подписки Codex для выбора: ``[{id, name, efforts, effort}]`` по порядку программы (``priority``), без
    скрытых (``visibility`` не ``list``). ``efforts`` — уровни ``model_reasoning_effort`` этой модели, ``effort`` — её
    уровень по умолчанию. Из ``~/.codex/models_cache.json`` (его пишет сам Codex)."""
    f = (base or root().parent) / "models_cache.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = [m for m in d.get("models") or [] if isinstance(m, dict) and (m.get("slug") or m.get("id"))
            and m.get("visibility", "list") == "list"]
    rows.sort(key=lambda m: m.get("priority") if isinstance(m.get("priority"), (int, float)) else 10**6)
    out = []
    for m in rows:
        levels = [str(x.get("effort")) for x in m.get("supported_reasoning_levels") or [] if isinstance(x, dict)
                  and x.get("effort")]
        slug = str(m.get("slug") or m.get("id"))
        out.append({"id": slug, "name": str(m.get("display_name") or slug), "efforts": levels,
                    "effort": str(m.get("default_reasoning_level") or (levels[0] if levels else ""))})
    return out


def prefs(state: dict | None) -> dict:
    """Настройки Codex владельца из состояния пульта (``codex_prefs``): ``{"model", "effort"}``, пусто — не выбрано."""
    raw = (state or {}).get("codex_prefs") or {}
    return {"model": str(raw.get("model") or ""), "effort": str(raw.get("effort") or "")}


def set_prefs(state: dict | None, model=None, effort=None) -> dict:
    """Новое значение ``codex_prefs``: меняются только переданные поля (проверка — при запуске, ``choose``)."""
    cur = prefs(state)
    if model is not None:
        cur["model"] = str(model or "")
    if effort is not None:
        cur["effort"] = str(effort or "")
    return cur


def choose(model: str = "", effort: str = "", base: Path | None = None) -> tuple[str, str]:
    """Явные модель и усилие для запуска: выбор человека, если он есть в каталоге Codex; иначе первая модель каталога
    и её уровень по умолчанию (без молчаливого «как у программы»). Каталога нет (кэша ещё нет) — ("", "")."""
    cat = catalog(base)
    if not cat:
        return "", ""
    m = next((x for x in cat if x["id"] == model), cat[0])
    return m["id"], effort if effort in m["efforts"] else m["effort"]


def login_check(binary: str, run=None) -> tuple[bool | None, str]:
    """``codex login status``: (вошли ли, первая строка ответа без ключей). True — вошли; False — Codex ответил
    «не вошли» (код не 0); None — проверить не удалось (нет программы, не запустилась, не ответила за 10 с). Файл
    входа пульт не открывает."""
    import subprocess
    if not binary:
        return None, ""
    try:
        out = (run or subprocess.run)([binary, "login", "status"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None, ""
    line = (out.stdout or out.stderr or "").strip().splitlines()[:1]
    return out.returncode == 0, line[0][:120] if line else ""


def login_state(binary: str, run=None) -> str:
    """«Вход: по подписке ChatGPT» — по ``codex login status`` (одна строка, без ключей); пусто — не вошли или нет
    Codex."""
    ok, line = login_check(binary, run)
    return line if ok else ""
