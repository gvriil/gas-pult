"""Фоновый разбор со стороны пульта: у кого включён, когда запускать, черновики для «Входящих».

Сам разбор — ``workspace/worker.py``, отдельным процессом с низким приоритетом: один процесс — одно пространство. У
владельца и участника — от пользователя сервера, но только с их папками; у пространства — от его пользователя Linux
внутри песочницы, поэтому чужое он не прочтёт и при ошибке в коде.

Включает человек сам, для себя (``digests.json``); по умолчанию выключено. Задачи для сверки даёт ``tasks_for`` —
единственное место, куда подключается другой источник задач (OpenProject): поля ``id, title, due, state``.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

from gas_pult import mcp, mytasks, space_mcp, space_sessions, tenants
from gas_pult.config import write_private
from gas_pult.workspace import drafts, store, worker

EVERY = 15 * 60
TIMEOUT = 300
NEED = "Сначала подключите «Рабочая память» в «Подключениях» — разбор работает внутри вашего пространства"
_running: set[str] = set()
_lock = threading.Lock()


def _file(data: Path) -> Path:
    return Path(data) / "digests.json"


def prefs(data: Path) -> dict:
    try:
        d = json.loads(_file(data).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def ws_of(role: str, uid, space: str | None) -> str:
    """Чьё пространство — по входу: владелец, участник или его изолированное пространство."""
    if space:
        return f"s:{space}"
    if role == "owner":
        return "owner"
    if not isinstance(uid, int) or uid <= 0:
        raise PermissionError("разбор — только вошедшему человеку")
    return f"m:{uid}"


def _place(data: Path, ws: str) -> dict:
    """Папки владельца или участника: журналы чатов, файлы, база."""
    if ws == "owner":
        claude, files = mcp.claude_dir(), [Path("~/Документы").expanduser(), Path(data) / "meetings"]
    else:
        base = Path(data) / "people" / str(int(ws[2:]))
        claude, files = base / "claude", [base / "documents"]
    return {"root": store.folder(data, ws), "chats": claude / "projects", "files": files}


def _space(ws: str, *args: str, stdin: str = "/dev/null", timeout: int = 60) -> dict:
    """Команда рабочей памяти внутри пространства, от его пользователя."""
    slug = ws[2:]
    p, lib = tenants.paths(slug), f"{space_mcp._paths(slug)['dir']}/lib"
    env = {"GAS_WS_ID": ws, "GAS_WS_ROOT": str(p["data"] / "workspace"), "PYTHONPATH": lib,
           "GAS_WS_FILES": f"{p['home'] / 'Документы'}:{p['inbox']}"}
    q = " ".join(f"{k}={shlex.quote(v)}" for k, v in env.items())
    out = space_sessions.sh(slug, f"if [ -f {shlex.quote(lib)}/gas_pult/workspace/worker.py ]; then env {q} nice -n 15 "
                                  f"/usr/bin/python3 -m gas_pult.workspace {shlex.join(args)} < {stdin}; "
                                  "else echo '{\"need\": 1}'; fi", timeout)
    got = json.loads(out)
    if got.get("need"):
        raise LookupError(NEED)
    return got


def tasks_for(panel, ws: str) -> list[dict] | None:
    """Задачи пространства для сверки; ``None`` — списка задач там нет, и черновик честно скажет «не проверены»."""
    if ws.startswith("s:"):
        return None
    book = panel.tasks if ws == "owner" else mytasks.book(panel.cfg.data, int(ws[2:]))
    return [{"id": t["id"], "title": t.get("title", ""), "due": t.get("due", ""), "state": t.get("status", "todo")}
            for t in book.list()]


def run(panel, ws: str) -> dict:
    """Один проход. Второй одновременно для того же пространства не начинаем."""
    with _lock:
        if ws in _running:
            return {"running": True}
        _running.add(ws)
    try:
        if ws.startswith("s:"):
            return _space(ws, "digest", "--chats", str(tenants.paths(ws[2:])["claude"] / "projects"), timeout=TIMEOUT)
        p = _place(panel.cfg.data, ws)
        env = {**os.environ, "GAS_WS_ID": ws, "GAS_WS_ROOT": str(p["root"]),
               "GAS_WS_FILES": os.pathsep.join(map(str, p["files"])),
               "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
        r = subprocess.run(["nice", "-n", "15", sys.executable, "-m", "gas_pult.workspace", "digest", "--chats",
                            str(p["chats"])], input=json.dumps(tasks_for(panel, ws), ensure_ascii=False), env=env,
                           capture_output=True, text=True, timeout=TIMEOUT)
        if r.returncode:
            raise RuntimeError(r.stderr.strip()[-300:] or "разбор не удался")
        return json.loads(r.stdout)
    finally:
        with _lock:
            _running.discard(ws)


def tick(panel) -> dict:
    """Проход по всем, кто включил разбор. Сбой у одного остальным не мешает."""
    out = {}
    for ws, p in prefs(panel.cfg.data).items():
        if isinstance(p, dict) and p.get("on"):
            try:
                out[ws] = run(panel, ws)
            except Exception as e:                          # в журнал — вид ошибки, не текст: в тексте бывают данные
                out[ws] = {"error": type(e).__name__}
                print(f"фоновый разбор {ws}: {type(e).__name__}", flush=True)
    return out


def switch(panel, ws: str, on: bool) -> dict:
    """Включить или выключить у себя. Выключение ничего не стирает: черновики остаются."""
    if on and ws.startswith("s:"):
        names = {x.get("name") for x in space_mcp.listing(ws[2:])}      # заодно обновит копию кода в пространстве
        if mcp.WORKSPACE not in names:
            raise LookupError(NEED)
    with _lock:
        d = prefs(panel.cfg.data)
        d[ws] = {"on": bool(on), "at": time.time()}
        write_private(_file(panel.cfg.data), json.dumps(d, ensure_ascii=False))
    if on:
        start(panel, ws)
    return view(panel, ws)


def start(panel, ws: str):
    def go():
        try:
            run(panel, ws)
        except Exception as e:
            print(f"фоновый разбор {ws}: {type(e).__name__}", flush=True)
    threading.Thread(target=go, daemon=True).start()


def view(panel, ws: str) -> dict:
    on = bool((prefs(panel.cfg.data).get(ws) or {}).get("on"))
    base = {"on": on, "running": ws in _running, "tasks": not ws.startswith("s:"), "items": [], "recent": [], "at": 0}
    if ws.startswith("s:"):
        return {**base, **_space(ws, "drafts")} if on else base
    root = _place(panel.cfg.data, ws)["root"]
    if not (root / store.DB).exists():
        return base
    with store.Store(root, ws) as s:
        return {**base, **worker.overview(s)}


def act(panel, ws: str, did: str, what: str) -> dict:
    """Решение человека. «В задачи» — задача в его же списке; больше ничего не меняется и никуда не уходит."""
    if not re.fullmatch(drafts.ID, str(did or "")) or what not in (*drafts.ACTS, "task"):
        raise ValueError("нужны черновик и действие: accept, dismiss, restore или task")
    if ws.startswith("s:"):
        if what == "task":
            raise PermissionError("списка задач в этом пространстве пока нет")
        return {"draft": _space(ws, "draft", did, what)}
    with store.Store(_place(panel.cfg.data, ws)["root"], ws) as s:
        if what != "task":
            return {"draft": drafts.act(s, did, what)}
        d, src = drafts.get(s, did), f"draft:{did}"
        book = panel.tasks if ws == "owner" else mytasks.book(panel.cfg.data, int(ws[2:]))
        t = next((x for x in book.list() if x.get("src") == src), None)
        if t is None:
            rec = {"title": d["title"][:80], "status": "todo", "kind": "other", "src": src,
                   "next": "Выполнить обещанное" if d.get("what") == "promise" else "Поручить и проверить результат"}
            if d.get("due"):
                rec["due"] = d["due"]
            t = book.add(rec, by="owner" if ws == "owner" else "member")
        return {"draft": drafts.act(s, did, "accept"), "task": t}
