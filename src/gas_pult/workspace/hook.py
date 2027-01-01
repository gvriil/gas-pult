"""Хук Claude Code ``PostToolUse``: длинный ответ MCP-сервера → артефакт, модели — паспорт.

Ответ больше своего предела (25 000 токенов) Claude Code сам пишет в файл ``tool-results`` сессии, а хуку отдаёт только
сообщение с путём. Такой файл читаем (``_saved``) и выгружаем так же.

Не трогаем: свой сервер ``lagoda-memory``; ошибки; ответы сервисов Google (``GOOGLE``) — артефакт переживает окно, а в
другом окне пространства модель может быть из тех, кому данные Google нельзя. Не сохранилось — ответ идёт как был.

Рядом работает хук секретов (``secrets_guard``) и тоже может заменить ответ. Чей ответ возьмёт Claude Code, не
обещано, и оба исхода безопасны: паспорт и артефакт — уже без секретов, ответ того хука — просто полный.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

from gas_pult.workspace import NAME, server, store

GOOGLE = re.compile(r"google|gdrive|g-drive|gmail|gcal|gdocs|gsheets?|gslides|youtube|drive|calendar|mail|brief", re.I)
OWN = f"mcp__{NAME}__"
SAVED = re.compile(r"Output has been saved to (/.+?/tool-results/[\w.\-]+\.(?:txt|json))\b")


def _text(resp) -> tuple[str, list]:
    """(текст ответа, нетекстовые блоки). Форма ответа MCP — строка или список блоков ``content``."""
    if isinstance(resp, dict) and isinstance(resp.get("content"), list):
        resp = resp["content"]
    if isinstance(resp, str):
        return resp, []
    if not isinstance(resp, list):
        return "", []
    plain = [isinstance(b, dict) and b.get("type") == "text" for b in resp]
    return ("\n".join(str(b.get("text") or "") for b, t in zip(resp, plain, strict=True) if t),
            [b for b, t in zip(resp, plain, strict=True) if not t])


def _saved(text: str, data: dict) -> str:
    """Полный ответ из файла, куда его убрал Claude Code. Сервер мог подделать само сообщение, поэтому файл — только из
    папки этого проекта, только ответ этого же инструмента и только что записанный."""
    m, log = SAVED.search(text[:2000]), str(data.get("transcript_path") or "")
    if not m or not log:
        return text
    f, room = Path(os.path.realpath(m[1])), Path(os.path.realpath(os.path.dirname(log)))
    mine = re.sub(r"[^a-z0-9]+", "-", str(data.get("tool_name")).lower()) + "-"
    try:
        st = f.stat()
        if f.parent.name != "tool-results" or f.parents[2] != room or st.st_size > store.MAX_ONE \
                or not re.sub(r"[^a-z0-9]+", "-", f.name.lower()).startswith(mine) or time.time() - st.st_mtime > 60:
            return text
        full = f.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return text
    try:                                                   # блоки ответа целиком — берём их текст
        blocks = json.loads(full)
    except ValueError:
        return full
    return _text(blocks)[0] or full


def handle(data: dict, env=None) -> dict | None:
    tool = str(data.get("tool_name") or "")
    resp = data.get("tool_response")
    if data.get("hook_event_name") != "PostToolUse" or not tool.startswith("mcp__") or tool.startswith(OWN) \
            or GOOGLE.search(tool.split("__")[1]) or (isinstance(resp, dict) and resp.get("isError")):
        return None
    text, rest = _text(resp)
    text = _saved(text, data)
    if len(text) <= store.threshold(env) // 4:             # заведомо короче порога: базу не открываем
        return None
    with server.context(env)[0] as s:
        got = store.offload(s, text, source=tool, limit=store.threshold(env))
    if not got:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                   "updatedToolOutput": [{"type": "text", "text": got}, *rest]}}


def main() -> int:
    try:
        out = handle(json.loads(sys.stdin.read() or "{}"))
    except (ValueError, OSError, sqlite3.Error) as e:      # хук не ломает сессию: ответ останется как был
        print(f"gas-pult-offload: {type(e).__name__}", file=sys.stderr)
        return 0
    if out:
        sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0
