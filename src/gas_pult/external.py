"""Что агент сделал вовне в последнем ходе чата — для «Ответить ещё раз» (GAS-122 PR3c, docs/MEMORY-MATRIX.md §11).

Повтор ответа не должен молча повторить письмо, отправку, удаление или правку. Поэтому по журналу Claude Code
(``steps``-способом: хвост журнала → последний ход → инструменты) считаем, что в ходе было:

- ``external`` — действие вовне или непонятное: инструмент подключения не из «читающих» (отправить, создать, обновить,
  удалить, применить…), команда оболочки не из безопасных (``safecmd``), помощник (``Task``), неизвестный инструмент.
  Неизвестное считаем внешним: лишнее предупреждение лучше повторного письма;
- ``files`` — правки файлов (``Write``, ``Edit``…): повтор допустим, но человека предупреждаем;
- остальное (чтение, поиск, справочные подключения) — безопасно и в список не попадает.

Только чтение журнала; тексты — через ``activity.describe`` (секреты скрыты). Стандартная библиотека."""

from __future__ import annotations

import re
from pathlib import Path

from gas_pult import activity, safecmd, transcripts

TAIL = 4 * 1024 * 1024
READ_TOOLS = frozenset({"Read", "Grep", "Glob", "LS", "WebSearch", "WebFetch", "TodoWrite", "TaskCreate", "TaskUpdate",
                        "TaskList", "TaskGet", "AskUserQuestion", "ExitPlanMode", "NotebookRead", "ToolSearch",
                        "BashOutput", "SlashCommand", "Skill"})
FILE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
SHELL = frozenset({"Bash", "PowerShell"})
# MCP: имя инструмента после «mcp__сервер__». «Читающие» начинаются с этих слов; всё остальное — действие.
MCP_READ = re.compile(r"^(get|list|search|read|query|fetch|find|describe|show|view|resolve|retrieve|check|status|"
                      r"whoami|stats|lookup|count|browse)([_\-A-Z0-9]|$)", re.I)


def kind(name: str, arg: dict | None, root: str) -> str:
    """``read`` | ``files`` | ``external`` для одного вызова инструмента."""
    a = arg if isinstance(arg, dict) else {}
    if name in READ_TOOLS:
        return "read"
    if name in FILE_TOOLS:
        return "files"
    if name in SHELL:
        return "read" if safecmd.safe(str(a.get("command") or ""), root) else "external"
    if name.startswith("mcp__"):
        tool = name.split("__", 2)[-1]
        return "read" if MCP_READ.match(tool) else "external"
    return "external"                                    # Task, неизвестное — осторожно


def last_turn(f: Path | None, root: str) -> dict:
    """Последний ход: ``{"prompt", "external", "files"}`` — по строке «что сделал» на вызов, без повторов."""
    out = {"prompt": "", "external": [], "files": []}
    if not f:
        return out
    cur: dict | None = None
    for e in activity.read_tail(f, TAIL)[0]:
        if e.get("isSidechain"):
            continue
        k = e.get("type")
        if k == "user" and transcripts.is_real_prompt(e):
            raw = transcripts.text_of((e.get("message") or {}).get("content"))
            text = transcripts.shown(transcripts.PASTED.sub("", raw).strip())
            cur = {"prompt": " ".join(text.split())[:400], "external": [], "files": []}
            continue
        if cur is None or k != "assistant":
            continue
        for b in activity._blocks(e):
            if b.get("type") != "tool_use":
                continue
            name, inp = str(b.get("name", "")), b.get("input")
            what = activity.describe(name, inp)
            c = kind(name, inp, root)
            if c in ("external", "files") and what not in cur[c]:
                cur[c].append(what)
    return cur or out
