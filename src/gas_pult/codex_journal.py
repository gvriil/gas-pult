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
            out = {"id": str(p.get("id") or ""), "cwd": str(p.get("cwd") or "")}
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


def models(base: Path | None = None) -> list[str]:
    """Модели подписки — из ``~/.codex/models_cache.json`` (его пишет сам Codex); вход и ключи не читаем."""
    f = (base or root().parent) / "models_cache.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(m.get("slug") or m.get("id") or "") for m in d.get("models") or [] if isinstance(m, dict)
            and (m.get("slug") or m.get("id"))]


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
