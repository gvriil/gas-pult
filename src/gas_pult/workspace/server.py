"""MCP-сервер ``lagoda-memory`` (stdio) — точечный доступ к артефактам и поиск по файлам своего пространства.

Чьё это пространство, решает запуск, а не модель: ``GAS_WS_ID`` — номер, ``GAS_WS_ROOT`` — папка рабочей памяти,
``GAS_WS_FILES`` — папки с файлами (через ``:``). Параметра «пространство» у инструментов нет.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

from gas_pult.connectors import _core
from gas_pult.workspace import NAME, kb, store


def context(env=None) -> tuple[store.Store, list[Path]]:
    """Рабочая память и папки файлов из окружения. Не задано — владелец пульта, без папок."""
    env = os.environ if env is None else env
    ws = env.get("GAS_WS_ID") or "owner"
    data = Path(env.get("GAS_PULT_DATA_DIR") or Path.home() / ".local/share/gas-pult")
    root = Path(env["GAS_WS_ROOT"]) if env.get("GAS_WS_ROOT") else store.folder(data, ws)
    roots = [Path(p).expanduser() for p in (env.get("GAS_WS_FILES") or "").split(os.pathsep) if p]
    return store.Store(root, ws), roots


def _do(fn):
    try:
        s, roots = context()
    except (store.Isolation, ValueError, OSError, sqlite3.Error) as e:
        raise _core.ToolError(f"рабочая память не открылась: {e}") from None
    try:
        return fn(s, roots)
    except store.NotFound as e:
        raise _core.ToolError(str(e)) from None
    finally:
        s.close()


def _obj(v) -> dict | None:
    if isinstance(v, str) and v.strip():                   # часть моделей присылает объект строкой
        v = json.loads(v)
    if v and not isinstance(v, dict):
        raise ValueError("where — объект {поле: значение}")
    return v or None


def search_artifact(a: dict) -> dict:
    return _do(lambda s, _: s.search(a["artifact_id"], str(a.get("query") or ""), _obj(a.get("where")),
                                     a.get("limit") or 8))


def slice_artifact(a: dict) -> dict:
    f = a.get("fields")
    f = [x.strip() for x in f.split(",")] if isinstance(f, str) else f
    return _do(lambda s, _: s.slice(a["artifact_id"], a.get("start") or 0, a.get("count") or 20, f,
                                    _obj(a.get("where"))))


def summary(a: dict) -> str:
    return _do(lambda s, _: store.human(s.passport(a["artifact_id"])))


def kb_search(a: dict) -> str:
    def go(s: store.Store, roots: list[Path]) -> str:
        if not str(a.get("query") or "").strip():
            raise _core.ToolError("нужен вопрос: query")
        left = 0
        if roots and time.time() - float(s.meta("kb_sync") or 0) > kb.FRESH:
            left = kb.sync(s, roots, kb.BUDGET)["left"]
        text = kb.human(kb.search(s, str(a["query"]), a.get("limit") or 5))
        return text + (f"\nИндекс ещё строится: не прочитано файлов — {left}. Повторите вопрос чуть позже." if left
                       else "")
    return _do(go)


# Описания короткие нарочно: они едут в каждый ход каждого чата (замер — tools/workspace-bench.py)
ART = {"artifact_id": {"type": "string"}}
WHERE = {"where": {"type": "object", "description": "Точные значения полей: {\"status\": \"open\"}"}}
RO = {"readOnlyHint": True, "openWorldHint": False}


def _tool(name, about, props, need, fn):
    return {"name": name, "description": about, "annotations": RO, "fn": fn,
            "inputSchema": {"type": "object", "properties": props, "required": need}}


SERVER = {
    "name": NAME,
    "instructions": "Большой ответ приходит паспортом с artifact_id: нужное доставай search_artifact и slice_artifact. "
                    "Вопрос по документам — workspace_kb_search: отвечай только цитатами; insufficient_evidence: true "
                    "— скажи, что в файлах этого нет.",
    "tools": [
        _tool("search_artifact", "Найти записи в сохранённом ответе по словам и полям; found — сколько всего.",
              {**ART, "query": {"type": "string"}, **WHERE, "limit": {"type": "integer"}}, ["artifact_id"],
              search_artifact),
        _tool("slice_artifact", "Записи сохранённого ответа подряд с номера start; fields — только эти поля.",
              {**ART, "start": {"type": "integer"}, "count": {"type": "integer"},
               "fields": {"type": "array", "items": {"type": "string"}}, **WHERE}, ["artifact_id"], slice_artifact),
        _tool("get_artifact_summary", "Паспорт сохранённого ответа ещё раз.", ART, ["artifact_id"], summary),
        _tool("workspace_kb_search", "Поиск по файлам пространства: точные цитаты с документом, страницей и разделом "
              "или insufficient_evidence.", {"query": {"type": "string"}, "limit": {"type": "integer"}}, ["query"],
              kb_search),
    ],
}
