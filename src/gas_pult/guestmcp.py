"""Сессии людей по фокус-ссылке — без приватных подключений владельца (владелец 01.12: «документы создаются под моей
учёткой — у Наташи»). Раньше окно по ссылке запускалось с пользовательскими MCP владельца (почта, Диск, iCloud, Notion,
Linear, GitHub, браузер Mac) и коннекторами claude.ai; защита была текстом в шапке. Теперь окно, начатое по ссылке
(``guest``), запускается:

1. ``--strict-mcp-config --mcp-config <файл>`` — серверы только из файла: из пользовательских — белый список
   ``ALLOW_USER`` (поиск, документация), плюс серверы самого проекта (``.mcp.json`` папки и локальные) без Google.
   Коннекторы claude.ai и плагины в таком окне не грузятся (как в ``google_guard``). Новый сервер владельца сюда
   не попадёт сам — белый список, а не запретный.
2. Хук ``PreToolUse`` (``--settings``): отказ инструментам с путём в папках с ключами владельца и на Диске
   (``OWNER_DIRS``, ``~/drive``). Это вторая линия, не изоляция: Bash агента — оболочка владельца; настоящая изоляция —
   песочница пространства (``tenants.py``).
Своё подключение человека — отдельный этап («Мои подключения»)."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import sys
from pathlib import Path

from gas_pult import google_guard, secrets_guard
from gas_pult.config import data_dir, write_private

ALLOW_USER = ("searxng", "context7")           # из пользовательских MCP владельца — только это (общедоступные)
OWNER_DIRS = ("~/.config", "~/.ssh", "~/.gnupg", "~/.aws", "~/.local/share", "~/Shared", "~/.claude.json")


def servers(home: Path | None, path: str = "") -> tuple[dict, dict]:
    """(разрешённые серверы, {убранный: почему}) для окна по ссылке в папке ``path``."""
    full = google_guard.servers(home, path)
    user = google_guard.servers(home, "")
    roots = secrets_guard.drive_roots()
    keep, cut = {}, {}
    for n, c in full.items():
        if n in user and user[n] == c:                        # пользовательский сервер владельца
            if n in ALLOW_USER:
                keep[n] = c
            else:
                cut[n] = "подключение владельца"
        elif why := google_guard.google_reason(n, c, roots):  # сервер проекта, но Google — нет
            cut[n] = why
        else:
            keep[n] = c
    return keep, cut


def config_file(home: Path | None, path: str) -> Path:
    tag = hashlib.sha256(f"{home or ''}\0{path}".encode()).hexdigest()[:12]
    return data_dir() / "mcp-guest" / f"{tag}.json"


def flags(home: Path | None = None, path: str = "") -> str:
    """Добавка к команде claude: только разрешённые серверы. Файл 0600, пишется заново при каждом запуске окна."""
    keep, _ = servers(home, path)
    f = config_file(home, path)
    write_private(f, json.dumps({"mcpServers": keep}, ensure_ascii=False, indent=1))
    return f" --strict-mcp-config --mcp-config {shlex.quote(str(f))}"


def hooks() -> dict:
    """Хук настроек окна: отказ путям в папках ключей владельца и на Диске (``secrets_guard.py drive-hook``)."""
    extra = [os.path.expanduser(d) for d in OWNER_DIRS]
    cmd = (f"{shlex.quote(sys.executable)} {shlex.quote(secrets_guard.__file__)} drive-hook "
           + " ".join(shlex.quote(r) for r in [*secrets_guard.drive_roots(), *extra]))
    return {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": cmd.strip(), "timeout": 20}]}]}


def settings_file() -> Path:
    """Файл настроек только с хуком — для профиля «claude» (у остальных хук идёт в файл профиля)."""
    f = data_dir() / "mcp-guest" / "settings.json"
    write_private(f, json.dumps({"hooks": hooks()}, ensure_ascii=False))
    return f
