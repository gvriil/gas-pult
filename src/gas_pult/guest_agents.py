"""Домашние папки Codex и Antigravity для окон гостей (фокус-ссылка).

Окно гостя работает под входом владельца (демо для своих тестеров, решение владельца 12.12), но получает не его
подключения (MCP), а только гостевые — из ``<config>/guest-mcp.json``::

    {"codex": {"имя": {"url": "…", "headers": {"Authorization": "Bearer …"}}}, "antigravity": {…}}

Нет файла — окно гостя без подключений. Остальное из домашней папки агента (вход, разговоры, настройки) — ссылками на
папку владельца: журнал окна пульт читает там же, что и раньше.

Это разделение настройками, а не изоляция: агент гостя работает тем же пользователем Linux.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import tomllib
from pathlib import Path

from gas_pult import approve_hook, lab
from gas_pult.config import config_dir, data_dir, write_private

AGENTS = ("codex", "antigravity")
# Codex с входом владельца получил бы и то, что привязано к его аккаунту ChatGPT и машине: приложения (почта, Диск),
# плагины, управление браузером и компьютером, память о разговорах владельца. Гостю это выключено.
CODEX_OFF = ("apps", "plugins", "remote_plugin", "computer_use", "browser_use", "browser_use_external",
             "browser_use_full_cdp_access", "in_app_browser", "memories")
MCP_FILE = "guest-mcp.json"
TABLE = re.compile(r"""^\s*\[\[?\s*[A-Za-z0-9_."'-]+\s*\]\]?\s*(#.*)?$""")          # заголовок таблицы TOML
MCP_TABLE = re.compile(r"""^\s*\[\[?\s*["']?mcp_servers\b""")


def servers(agent: str) -> dict:
    """Гостевые подключения агента: {имя: {url, headers}}. У Claude нет своих — те же, что у Codex: сервер один."""
    try:
        d = json.loads((config_dir() / MCP_FILE).read_text())
    except (OSError, ValueError):
        return {}
    s = (d.get(agent) or (d.get("codex") if agent == "claude" else None)) if isinstance(d, dict) else None
    return {k: v for k, v in s.items() if isinstance(v, dict) and v.get("url")} if isinstance(s, dict) else {}


def mirror(src: Path, dst: Path, skip: tuple[str, ...] = ()):
    """Всё из ``src`` — ссылками в ``dst``, кроме имён с началом из ``skip`` и файлов WAL (их SQLite ведёт сам рядом с
    настоящей базой)."""
    dst.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not src.is_dir():
        return
    for e in src.iterdir():
        link = dst / e.name
        if not (e.name.startswith(skip) or e.name.endswith(("-wal", "-shm")) or link.is_symlink() or link.exists()):
            with contextlib.suppress(FileExistsError):          # второе окно открывают в ту же секунду
                link.symlink_to(e)


def codex_config(owner: str, tools: bool = True) -> str:
    """``config.toml`` гостя: настройки владельца без его ``mcp_servers`` и с гостевыми (``tools``). Не получилось
    убрать чужие подключения наверняка — настройки владельца не берём вовсе."""
    out, drop = [], False
    for line in owner.splitlines():
        if TABLE.match(line):
            drop = MCP_TABLE.match(line) is not None
        if not drop and not re.match(r"\s*mcp_servers\s*[.=]", line):
            out.append(line)
    text = "\n".join(out).rstrip() + "\n"
    try:
        if "mcp_servers" in tomllib.loads(text):
            text = ""
    except tomllib.TOMLDecodeError:
        text = ""
    for name, s in (servers("codex") if tools else {}).items():
        text += f"\n[mcp_servers.{json.dumps(name)}]\nurl = {json.dumps(s['url'])}\n"
        if headers := s.get("headers"):
            pairs = ", ".join(f"{json.dumps(k)} = {json.dumps(v)}" for k, v in headers.items())
            text += f"http_headers = {{ {pairs} }}\n"
    return text


def codex_home(tools: bool = True) -> Path:
    """``CODEX_HOME`` окна гостя. ``tools=False`` — вовсе без подключений (тестовый профиль без «Инструментов»)."""
    src = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    dst = data_dir() / "guest-agents" / ("codex" if tools else "codex-bare")
    mirror(src, dst, skip=("config.toml",))                   # и копии настроек: в них ключи владельца
    try:
        owner = (src / "config.toml").read_text()
    except OSError:
        owner = ""
    write_private(dst / "config.toml", codex_config(owner, tools))
    return dst


def agy_home(tools: bool = True) -> Path:
    """``HOME`` окна гостя для ``agy``: его ``~/.gemini`` — вход и разговоры владельца, подключения — гостевые."""
    src = Path.home() / ".gemini"
    dst = data_dir() / "guest-agents" / ("antigravity" if tools else "antigravity-bare")
    mirror(src, dst / ".gemini", skip=("config", "settings.json"))
    mirror(src / "config", dst / ".gemini" / "config", skip=("mcp_config.json",))
    hooks = dst / ".gemini" / "config" / "hooks.json"          # файл хука может появиться позже — ссылка уже на месте
    if not (hooks.is_symlink() or hooks.exists()):
        with contextlib.suppress(FileExistsError):
            hooks.symlink_to(src / "config" / "hooks.json")
    body = {"mcpServers": {n: {"serverUrl": s["url"], "headers": s.get("headers") or {}}
                           for n, s in (servers("antigravity") if tools else {}).items()}}
    write_private(dst / ".gemini" / "config" / "mcp_config.json", json.dumps(body, indent=2) + "\n")
    return dst


def claude_mcp(tools: bool = True) -> Path:
    """Файл подключений Claude Code для окна тестового профиля (``chatmcp.GUEST``): гостевые или никаких. Вместе с
    ``--strict-mcp-config`` серверов владельца и коннекторов его аккаунта claude.ai в таком окне нет."""
    f = data_dir() / "guest-agents" / ("claude-mcp.json" if tools else "claude-mcp-none.json")
    write_private(f, json.dumps({"mcpServers": {n: {"type": "http", "url": s["url"], "headers": s.get("headers") or {}}
                                                for n, s in (servers("claude") if tools else {}).items()}}) + "\n")
    return f


def own(w: dict | None, owners) -> bool:
    """Окно владельца: нового ещё нет (``None``) или в метке его ID. Непонятная метка — не владелец."""
    by = str((w or {}).get("by") or "")
    return not by or (by.isascii() and by.isdigit() and int(by) in {int(x) for x in owners or ()})


def kw(agent: str, links, w: dict | None = None, guest: bool | dict = False, cfg=None) -> dict:
    """Добавка к запуску агента. Окну гостя (``guest`` — запускает гость: запись его ссылки или ``True``; ``w`` — окно
    открыто по действующей ссылке, ``links.shares``) — ``guest_home``. Окну владельца — ``auto``: безопасное программа
    решает сама, без вопроса (Codex — своей автопроверкой, Antigravity — хуком ``approve_hook``). Окну тестового профиля
    владельца (``lab.py``) — и то и другое: пишет владелец, а его почты и Диска в таком окне нет. Остальным — пусто; и
    окну с меткой прежней ссылки: в его разговоре есть слова гостя."""
    shares = getattr(links, "shares", None)                    # нет реестра ссылок (бот без панели) — не гость
    if agent not in AGENTS:
        return {}
    auto = getattr(cfg, "auto_approve", False)
    # окно профиля — его навсегда: и ссылку отозвали, и перезапускает владелец — его подключений там быть не должно
    marked = cfg is not None and (w or {}).get("focus")
    rec = guest if isinstance(guest, dict) else lab.of(cfg).of_window(links, w) if marked else None
    if guest or rec or (w is not None and shares is not None and shares(w)):
        only, home = (rec or {}).get("only"), codex_home if agent == "codex" else agy_home
        out = {"guest_home": home() if only is None or "tools" in only else home(tools=False)}
        return {**out, "auto": approve_hook.launch_env(cfg.data, only=True)} if auto and agent in (only or ()) else out
    if not auto or (w or {}).get("focus") or not own(w, getattr(cfg, "owners", ())):
        return {}
    return {"auto": approve_hook.launch_env(cfg.data, cfg.roots() if hasattr(cfg, "roots") else ())}
