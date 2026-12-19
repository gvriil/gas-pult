"""Интеграции на чат (владелец 19.11: «как у Claude: текстовое окно, можно выбрать много настроек, интеграции»).

Человек выключает интеграцию в новом чате или посреди чата — Claude Code этого чата запускается с
``--disallowedTools mcp__<сервер>``: инструменты выключенного сервера модели не видны, остальные — как были.
Проверено 19.11 на Claude Code 2.1.328: с запретом ``mcp__claude_ai_Gmail`` инструментов Gmail 0, Calendar 9; без
запрета — 31 и 9. ``--strict-mcp-config`` не годится: убирает и коннекторы claude.ai.

Набор выключенных — у разговора (id сессии Claude Code), файл ``<данные>/chat-mcp.json`` (0600): перезапуск,
«Продолжить» и смена поставщика его сохраняют. Только Claude Code; у Pi, OpenCode, Hermes — свой способ, здесь нет.

Чат тестового профиля владельца (``lab.py``) — здесь же, пометкой: ``GUEST`` — вместо подключений владельца только
гостевые, ``NONE`` — никаких. Тут ``--strict-mcp-config`` к месту: он убирает и коннекторы claude.ai.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

from gas_pult import store
from gas_pult.config import write_private

MAX = 64
GUEST, NONE = "@guest", "@none"


def prefix(name: str) -> str:
    """Имя сервера из ``claude mcp list`` → начало имён его инструментов: «claude.ai Gmail» → mcp__claude_ai_Gmail."""
    return "mcp__" + re.sub(r"[^A-Za-z0-9_-]", "_", str(name or "").strip())


def norm(off) -> list[str]:
    if not isinstance(off, (list, tuple)):
        return []
    out = []
    for x in off:
        x = " ".join(str(x or "").split())[:120]
        if x and x not in out:
            out.append(x)
    return out[:MAX]


def _load(path: Path) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def get(path: Path, sid: str) -> list[str]:
    return norm(_load(path).get(str(sid or ""))) if sid else []


def shown(off) -> list[str]:
    """Для панели: выключенное человеком — без пометок пульта."""
    return [x for x in norm(off) if x not in (GUEST, NONE)]


def _mark(off) -> list[str]:
    return [x for x in norm(off) if x in (GUEST, NONE)][:1]


def put(path: Path, sid: str, off, mark: str = "") -> list[str]:
    """Записать набор разговора. Пометка чата профиля при этом остаётся; новая (``mark``) — только от ``seal``. Бот и
    панель — разные процессы: читаем и пишем под замком файла."""
    if not sid:
        return []
    with store.locked(path):
        d = _load(path)
        was = d.get(str(sid))
        names = shown(was if off is None else off)
        off = ([mark] if mark else _mark(was) or _mark(off)) + names
        if off:
            d[str(sid)] = off
        else:
            d.pop(str(sid), None)
        write_private(Path(path), json.dumps(d, ensure_ascii=False))
    return off


def seal(path: Path, sid: str, tools: bool) -> list[str]:
    """Чат тестового профиля: подключений владельца в нём нет — только гостевые (``tools``) или никаких."""
    return put(path, sid, None, GUEST if tools else NONE)


def flags(off, deny=()) -> str:
    """Добавка к команде claude. Значения ``--disallowedTools`` — одним аргументом (у Claude Code действует последний
    такой ключ, поэтому и выключенные подключения, и ``deny`` — инструменты режима «Только текст» — идут вместе);
    дальше идут только флаги."""
    off, own = norm(off), shown(off)
    names = [*(prefix(x) for x in own), *deny]
    out = f" --disallowedTools {shlex.quote(' '.join(names))}" if names else ""
    if len(own) < len(off):
        from gas_pult import guest_agents  # не наверху: он тянет настройки агентов
        out += f" --strict-mcp-config --mcp-config={shlex.quote(str(guest_agents.claude_mcp(NONE not in off)))}"
    return out
