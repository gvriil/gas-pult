"""Экран «Шаги» (GAS-16, слой 7; владелец 17.11: «возьми и примени всё»): что агент делал в чате — для отладки и
доверия. Из журнала любого агента (спецификация «На автопилоте», 14.12): сообщение человека → инструменты (что
сделал, удачно ли, кусок результата) → ответ. Секреты в тексте скрываются тем же правилом, что в строке статуса
(``activity.mask``). Только чтение, только стандартная библиотека; у Claude Code — хвост журнала не больше ``TAIL``.
"""

from __future__ import annotations

from pathlib import Path

from gas_pult import activity, transcripts

TAIL = 4 * 1024 * 1024          # байт хвоста журнала: последние десятки ходов
TURNS = 40                      # ходов в ответе
OUT = 300                       # знаков результата инструмента
PROMPT = 400                    # знаков сообщения человека и ответа


def _text(v) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return "\n".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in v)
    return "" if v is None else str(v)


def _short(text: str, n: int) -> str:
    t = activity.mask(" ".join(str(text or "").split()))
    return t if len(t) <= n else t[:n - 1].rstrip() + "…"


# Имена инструментов других агентов → ближайшее имя Claude Code: одни подписи и значки у всех (подписи строит
# ``activity.describe``, панель без режима разработчика — по имени инструмента).
ALIASES = {
    "run_command": "Bash", "exec": "Bash", "exec_command": "Bash", "shell": "Bash", "local_shell": "Bash",
    "terminal": "Bash", "bash": "Bash", "read_file": "Read", "view_file": "Read", "read": "Read", "edit_file": "Edit",
    "edit": "Edit", "apply_patch": "Edit", "patch": "Edit", "write_file": "Write", "write": "Write",
    "write_to_file": "Write", "grep": "Grep", "grep_search": "Grep", "search_files": "Grep", "glob": "Glob",
    "find": "Glob", "search_web": "WebSearch", "web_search": "WebSearch", "websearch": "WebSearch",
    "read_url_content": "WebFetch", "webfetch": "WebFetch", "web_extract": "WebFetch", "invoke_subagent": "Task",
    "spawn_agent": "Task", "task": "Task", "delegate_task": "Task", "update_plan": "TodoWrite",
    "todowrite": "TodoWrite", "todo": "TodoWrite",
}
ARG_KEYS = (("file_path", ("path", "Path", "AbsolutePath", "filePath", "TargetFile")),
            ("command", ("CommandLine", "cmd")), ("pattern", ("Pattern", "Query", "query")),
            ("query", ("Query", "q")), ("url", ("Url", "URL")))


def tool(name: str) -> str:
    return ALIASES.get(str(name or ""), str(name or ""))


def describe(name: str, arg) -> str:
    """Что сделал агент, человеческими словами, — по имени и аргументам инструмента любого агента."""
    a = dict(arg) if isinstance(arg, dict) else {}
    for dst, keys in ARG_KEYS:
        if not a.get(dst):
            a[dst] = next((a[k] for k in keys if a.get(k)), "")
    return activity.describe(tool(name), a)


def build(events, q: str = "", limit: int = TURNS) -> list[dict]:
    """События журнала → ходы, новые сверху: {at, prompt, steps: [{at, tool, what, ok, out, dur}], answer, dur,
    plan?}. Событие: {"k": "prompt"|"call"|"result"|"text"|"plan"|"tick", "at", …}. Все вызовы по порядку — ни один
    не теряется между опросами панели (раньше у agy был виден только последний)."""
    out: list[dict] = []
    cur: dict | None = None
    tools: dict[str, dict] = {}
    for e in events:
        k, at = e["k"], e.get("at") or 0.0
        if k == "prompt":
            cur = {"at": at, "prompt": _short(e.get("text"), PROMPT), "steps": [], "answer": "", "end": at}
            out.append(cur)
            continue
        if cur is None:
            continue
        if k == "call":
            name = str(e.get("name") or "")
            st = {"at": at, "tool": tool(name), "what": describe(name, e.get("arg")), "ok": None, "out": ""}
            tools[str(e.get("id", ""))] = st
            cur["steps"].append(st)
        elif k == "result" and (st := tools.get(str(e.get("id", "")))):
            st["ok"] = bool(e.get("ok", True))
            st["out"] = _short(_text(e.get("out")), OUT)
            st["dur"] = round(max(0.0, at - st["at"]), 1)
        elif k == "text" and str(e.get("text") or "").strip():
            cur["answer"] = _short(e["text"], PROMPT)
        elif k == "plan" and e.get("steps"):
            cur["plan"] = [{"title": _short(x.get("title"), 120), "status": str(x.get("status") or "")}
                           for x in e["steps"]]
        cur["end"] = max(cur["end"], at)
    for t in out:
        t["dur"] = round(max(0.0, t.pop("end") - t["at"]), 1)
    if q := " ".join(str(q or "").lower().split()):
        hay = lambda t: " ".join([t["prompt"], t["answer"], *(s["what"] + " " + s["out"] for s in t["steps"])])  # noqa: E731
        out = [t for t in out if q in hay(t).lower()]
    return list(reversed(out))[:limit]


def claude_events(f: Path | None):
    """События журнала Claude Code (ветки помощников пропускаем)."""
    if not f:
        return
    for e in activity.read_tail(f, TAIL):
        if e.get("isSidechain"):
            continue
        at = activity.stamp(e.get("timestamp", ""))
        kind = e.get("type")
        if kind == "user" and transcripts.is_real_prompt(e):
            text = transcripts.PASTED.sub("", transcripts.text_of((e.get("message") or {}).get("content")))
            yield {"k": "prompt", "at": at, "text": text}
            continue
        for b in activity._blocks(e):
            if kind == "assistant" and b.get("type") == "tool_use":
                yield {"k": "call", "at": at, "id": b.get("id", ""), "name": b.get("name", ""), "arg": b.get("input")}
            elif kind == "assistant" and b.get("type") == "text":
                yield {"k": "text", "at": at, "text": b.get("text", "")}
            elif kind == "user" and b.get("type") == "tool_result":
                yield {"k": "result", "at": at, "id": b.get("tool_use_id", ""), "ok": not b.get("is_error"),
                       "out": b.get("content")}
        yield {"k": "tick", "at": at}


def turns(f: Path | None, q: str = "", limit: int = TURNS) -> list[dict]:
    """Ходы чата Claude Code (``build``); ``q`` — поиск по сообщению, шагам, результатам и ответу."""
    return build(claude_events(f), q, limit)
