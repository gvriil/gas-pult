"""Рабочая память пространства: выгрузка больших ответов, поиск по файлам, черновики дайджестов (docs/WORKSPACE.md).

Одно пространство — одна папка и одна база ``context.sqlite3`` (``store.py``). Номер пространства записан в самой базе и
в каждой строке: чужая база не откроется, чужая строка не найдётся. Инструменты модели номера пространства не принимают:
его задаёт тот, кто запустил сервер, а не модель.

- ``store.py``  — база и артефакты (большие ответы, расшифровки, выгрузки): паспорт в чат, остальное — по запросу;
- ``shape.py``  — разбор артефакта на записи, схема и сводка без модели;
- ``kb.py``     — поиск по файлам пространства с точной цитатой или явным «в документах ответа нет»;
- ``worker.py`` — фоновый разбор: новые чаты, заметки и расшифровки → черновики; ``sources.py`` — чтение журналов,
  ``promises.py`` — обещания, поручения и сроки, ``drafts.py`` — черновики и решения человека;
- ``server.py`` — MCP-сервер ``lagoda-memory`` (stdio): ``search_artifact``, ``slice_artifact``,
  ``get_artifact_summary``, ``workspace_kb_search``;
- ``hook.py``   — хук Claude Code: длинный ответ чужого MCP-сервера → паспорт;
- ``wrap.py``   — то же для любого агента: обёртка над чужим stdio MCP-сервером;
- ``setup.py``  — поставить и убрать хук (по умолчанию его нет);
- ``words.py``  — слова, основы, маскирование персональных данных в журналах.

Только стандартная библиотека. Папку вместе с ``secrets_guard``, ``doctext``, ``config`` и ``connectors/_core`` пульт
копирует в пространство (``pack()``): там она работает от пользователя пространства, его данные не покидают его папку.
"""

from __future__ import annotations

from pathlib import Path

NAME = "lagoda-memory"                  # не «workspace»: это имя занято в Claude Code, такой сервер он не загружает
PACK = ("config.py", "secrets_guard.py", "doctext.py", "connectors/_core.py")


def pack() -> dict[str, str]:
    """Файлы для копии в пространство: ``{путь внутри папки lib: текст}``."""
    pkg = Path(__file__).resolve().parents[1]
    names = [*PACK, *(f"workspace/{p.name}" for p in sorted((pkg / "workspace").glob("*.py")))]
    out = {f"gas_pult/{n}": (pkg / n).read_text(encoding="utf-8") for n in names}
    return {"gas_pult/__init__.py": "", "gas_pult/connectors/__init__.py": "", **out}
