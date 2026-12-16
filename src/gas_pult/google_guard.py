"""Данные Google — только моделям, которые на них не учатся (правило владельца 17.11, Google API Limited Use).

Окно профиля, которому правило запрещает данные Google (``base_mcp.learns_on_data``: FCC «:free», DeepSeek напрямую,
NVIDIA, OpenRouter без подтверждённых deny и zdr), запускается так (``models.command``):

Почта, календарь и память поиска (``narrow``): из почты уходят только ящики Gmail, из календаря — только календари
Google, остальные остаются (сервер окна заменяется своим stdio с меткой ``GAS_*_SKIP_GOOGLE``; общий шлюз окружения
окна не видит); ``rag-memory`` убирается, если в его индексе есть файлы из папки Google Диска. Telegram, бизнес-чат и
браузеры не убираются — решает владелец.

1. ``--strict-mcp-config --mcp-config <файл>`` — Claude Code берёт серверы MCP только из файла пульта. Файл — копия
   серверов из ``.claude.json`` (как их сливает Claude Code: пользователь → одобренные ``.mcp.json`` папки → локальные
   серверы папки; отключённые в папке — нет) **без серверов Google** (``google_reason``). Коннекторы claude.ai и
   серверы плагинов в таком окне не грузятся. Файл 0600 в данных пульта (в нём могут быть заголовки с ключами),
   пишется заново при каждом запуске окна.
2. Хук ``PreToolUse`` в настройках профиля (``--settings``, не общий ``~/.claude/settings.json``):
   ``secrets_guard.py drive-hook`` — отказ любому инструменту с путём в ``~/drive`` или в точке монтирования rclone.

Claude на подписке (профиль «claude») — без изменений.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlsplit

from gas_pult import secrets_guard
from gas_pult.config import data_dir, write_private
from gas_pult.connectors import _core

CONNECTORS = Path(_core.__file__).parent

# Почему сервер — Google (список и обоснование — docs/CONNECTORS.md, «Данные Google»):
# имя сервера — Google-сервис (gdrive, google-drive, gmail, gcal, google-*);
NAME = re.compile(r"google|gdrive|g-drive|gmail|gcal|gdocs|gsheets?|gslides|youtube", re.I)
# адрес HTTP/SSE — домены Google (официальный сервер Диска drivemcp.googleapis.com и любые *.googleapis.com);
HOSTS = ("googleapis.com", "google.com", "googleusercontent.com", "gstatic.com")
# команда stdio — Диск через rclone (наш base_mcp.py drive, сам rclone) или переменные rclone/Диска пульта.
DRIVE_ENV = ("RCLONE_CONFIG", "GAS_DRIVE_REMOTE", "GAS_DRIVE_RCLONE", "GAS_DRIVE_DIR")


def claude_json(home: Path | None) -> Path:
    """Настройки Claude Code, откуда берутся серверы: у человека — его папка (``CLAUDE_CONFIG_DIR``), у владельца —
    ``~/.claude.json`` (``GAS_PULT_CLAUDE_JSON`` — тесты)."""
    if home:
        return Path(home) / ".claude.json"
    if f := os.environ.get("GAS_PULT_CLAUDE_JSON"):
        return Path(f)
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home()) / ".claude.json"


def _load(f: Path) -> dict:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def google_reason(name: str, cfg: dict, roots=()) -> str | None:
    """Почему сервер MCP отдаёт данные Google (или None)."""
    if NAME.search(name or ""):
        return "имя — сервис Google"
    cfg = cfg if isinstance(cfg, dict) else {}
    host = (urlsplit(str(cfg.get("url") or "")).hostname or "").lower()
    if any(host == h or host.endswith("." + h) for h in HOSTS):
        return f"адрес Google ({host})"
    args = [str(a) for a in cfg.get("args") or []]
    words = [str(cfg.get("command") or ""), *args]
    if any(os.path.basename(w) in ("rclone", "rclone.exe") for w in words):
        return "rclone"
    if any(w.endswith("base_mcp.py") for w in words) and "drive" in args:
        return "Диск пульта через rclone (base_mcp.py drive)"
    env = cfg.get("env") if isinstance(cfg.get("env"), dict) else {}
    if any(k in env for k in DRIVE_ENV):
        return "переменные rclone"
    text = json.dumps(cfg, ensure_ascii=False)
    if NAME.search(" ".join(words)) or "googleapis.com" in text:
        return "команда Google"
    if any(r in text for r in roots):
        return "работает с папкой Google Диска"            # например, «Документы» по ~/drive/…
    return None


def servers(home: Path | None, path: str = "") -> dict:
    """Серверы MCP окна, как их видит Claude Code в папке ``path``: пользователь, одобренные .mcp.json, локальные."""
    d = _load(claude_json(home))
    out = dict(d.get("mcpServers") or {})
    proj = ((d.get("projects") or {}).get(str(path)) or {}) if path else {}
    if path:
        settings = _load(Path(home) / "settings.json" if home else Path.home() / ".claude" / "settings.json")
        allow_all = proj.get("enableAllProjectMcpServers") or settings.get("enableAllProjectMcpServers")
        enabled = set(proj.get("enabledMcpjsonServers") or []) | set(settings.get("enabledMcpjsonServers") or [])
        off = set(proj.get("disabledMcpjsonServers") or []) | set(settings.get("disabledMcpjsonServers") or [])
        shared = _load(Path(path) / ".mcp.json").get("mcpServers") or {}
        out.update({n: c for n, c in shared.items() if (allow_all or n in enabled) and n not in off})
        out.update(proj.get("mcpServers") or {})
        for n in proj.get("disabledMcpServers") or []:
            out.pop(n, None)
    return {n: c for n, c in out.items() if isinstance(c, dict)}


def _json_files(folder: Path, mask: str) -> list[dict]:
    return [_load(f) for f in sorted(folder.glob(mask))]


def _is(name: str, cfg: dict, server: str, script: str) -> bool:
    return name == server or any(str(a).endswith(script) for a in cfg.get("args") or [])


def _own(script: str, env: dict) -> dict:
    """Свой stdio-сервер пульта вместо общего: окружение окна и метки до него доходят."""
    return {"type": "stdio", "command": sys.executable, "args": [str(CONNECTORS / script)], "env": env}


def _narrow_box(name, cfg, script, prefix, mask, is_google, folders) -> tuple[dict | None, str]:
    """(замена сервера или None, что пропало). Данных Google в папках ключей нет — ("как есть", "")."""
    env = cfg.get("env") if isinstance(cfg.get("env"), dict) else {}
    if env.get(f"{prefix}_KEY_DIR"):
        folders = [Path(env[f"{prefix}_KEY_DIR"]).expanduser()]
    found = {d: _json_files(d, mask) for d in folders if d.is_dir()}
    if not any(is_google(x) for xs in found.values() for x in xs):
        return cfg, ""
    other = next((d for d, xs in found.items() if any(x and not is_google(x) for x in xs)), None)
    if other is None:
        return None, "только данные Google"
    write = str(env.get(f"{prefix}_WRITE") or "1")            # отправка и запись всё равно только после «Да»
    return _own(script, {f"{prefix}_KEY_DIR": str(other), f"{prefix}_SKIP_GOOGLE": "1", f"{prefix}_WRITE": write}), \
        "данные Google убраны, остальное работает"


def rag_has_drive(roots) -> bool:
    """Есть ли в индексе поиска файлы из папки Google Диска (по путям, без чтения содержимого). Индекс не читается —
    считаем, что есть: сомнение в пользу запрета."""
    db = Path(os.environ.get("GAS_RAG_DB") or Path.home() / ".local/state/gas-rag/memory.sqlite")
    if not db.is_file():
        return False
    try:
        con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            return any(con.execute("SELECT 1 FROM docs WHERE path LIKE ? LIMIT 1",
                                   (r.rstrip("/") + "/%",)).fetchone() for r in roots)
        finally:
            con.close()
    except sqlite3.Error:
        return True


def narrow(name: str, cfg: dict, roots) -> tuple[dict | None, str]:
    """Сервер с данными Google внутри: (что оставить или None, что пропало)."""
    if _is(name, cfg, "mail", "mail_mcp.py"):
        return _narrow_box(name, cfg, "mail_mcp.py", "GAS_MAIL", "mail-*.json", _core.gmail_box, [_core.SECRETS_DIR])
    if _is(name, cfg, "calendar", "calendar_mcp.py"):
        folders = [_core.SECRETS_DIR, *sorted((data_dir() / "integrations").glob("*calendar*"))]
        return _narrow_box(name, cfg, "calendar_mcp.py", "GAS_CAL", "calendar-*.json", _core.google_calendar, folders)
    if _is(name, cfg, "rag-memory", "rag_memory.py") and rag_has_drive(roots):
        return None, "в индексе есть файлы Google Диска"
    return cfg, ""


def safe_servers(home: Path | None, path: str = "") -> tuple[dict, dict]:
    """(разрешённые серверы, {убранный: почему})."""
    roots = secrets_guard.drive_roots()
    keep, cut = {}, {}
    for n, c in servers(home, path).items():
        if why := google_reason(n, c, roots):
            cut[n] = why
            continue
        left, lost = narrow(n, c, roots)
        if left is not None:
            keep[n] = left
        if lost:
            cut[n] = lost
    return keep, cut


def config_file(profile: str, home: Path | None, path: str) -> Path:
    tag = hashlib.sha256(f"{home or ''}\0{path}".encode()).hexdigest()[:12]
    return data_dir() / "mcp-no-google" / f"{profile}-{tag}.json"


def flags(profile: str, home: Path | None = None, path: str = "") -> str:
    """Добавка к команде claude: только серверы без Google. Файл пишется заново при каждом запуске окна."""
    keep, _ = safe_servers(home, path)
    f = config_file(profile, home, path)
    write_private(f, json.dumps({"mcpServers": keep}, ensure_ascii=False, indent=1))
    return f" --strict-mcp-config --mcp-config {shlex.quote(str(f))}"


def hooks() -> dict:
    """Хук для настроек профиля: отказ инструментам с путём в папке Google Диска (правило — secrets_guard)."""
    files = shlex.quote(f"--files={data_dir() / secrets_guard.FILES_DIR}")     # текст файлов, которые прислал человек
    cmd = (f"{shlex.quote(sys.executable)} {shlex.quote(secrets_guard.__file__)} drive-hook {files} "
           + " ".join(shlex.quote(r) for r in secrets_guard.drive_roots()))
    return {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": cmd.strip(), "timeout": 20}]}]}
