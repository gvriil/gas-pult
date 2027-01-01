"""Хук выгрузки в настройках Claude Code: поставить, убрать, проверить. По умолчанию его нет.

Правила — как у ``secrets_guard.install``: второй запуск ничего не меняет, перед правкой — бэкап рядом, чужие записи
остаются. Запускается и на сервере пульта, и внутри пространства (от его пользователя).
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import time
from pathlib import Path

MARK = "gas_pult.workspace hook"
KEYS = ("GAS_WS_ID", "GAS_WS_ROOT", "GAS_OFFLOAD_MIN")


def command(env: dict, python: str = "") -> str:
    """Команда хука: где лежит код и чья это рабочая память."""
    lib = str(Path(__file__).resolve().parents[2])
    pairs = [f"PYTHONPATH={shlex.quote(lib)}", *(f"{k}={shlex.quote(str(env[k]))}" for k in KEYS if env.get(k))]
    return f"env {' '.join(pairs)} {shlex.quote(python or sys.executable or 'python3')} -m {MARK}"


def _ours(group) -> bool:
    hooks = group.get("hooks") if isinstance(group, dict) else None
    return any(isinstance(h, dict) and MARK in str(h.get("command", "")) for h in hooks or [])


def _read(f: Path) -> tuple[str, dict]:
    raw = f.read_text(encoding="utf-8") if f.exists() else ""
    data = json.loads(raw) if raw.strip() else {}
    if not isinstance(data, dict):
        raise ValueError(f"{f.name}: не объект JSON — не трогаю")
    return raw, data


def installed(config_dir) -> bool:
    try:
        s = _read(Path(config_dir) / "settings.json")[1]
        return any(_ours(g) for g in (s.get("hooks") or {}).get("PostToolUse") or [])
    except (OSError, ValueError, AttributeError):
        return False


def install(config_dir, cmd: str = "", remove: bool = False) -> dict:
    """``{"changed": …, "backup": путь или None}``."""
    d = Path(config_dir)
    f = d / "settings.json"
    raw, old = _read(f)
    new = json.loads(json.dumps(old))
    hooks = new.get("hooks") if isinstance(new.get("hooks"), dict) else {}
    post = [g for g in hooks.get("PostToolUse") or [] if not _ours(g)]
    if not remove:
        post.append({"matcher": "mcp__.*", "hooks": [{"type": "command", "command": cmd, "timeout": 20}]})
    hooks = {**hooks, "PostToolUse": post} if post else {k: v for k, v in hooks.items() if k != "PostToolUse"}
    if hooks:
        new["hooks"] = hooks
    else:
        new.pop("hooks", None)
    if new == old:
        return {"changed": False, "backup": None}
    bak = None
    if raw:
        bak = f.with_name(f"settings.json.bak-{time.strftime('%Y%m%d-%H%M%S')}-offload")
        shutil.copy2(f, bak)
    d.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name("settings.json.offload-tmp")
    tmp.write_text(json.dumps(new, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, (f.stat().st_mode & 0o777) if raw else 0o600)
    os.replace(tmp, f)
    return {"changed": True, "backup": str(bak) if bak else None}
