"""Каналы (WhatsApp, MAX, Telegram, Signal, VK, почта) — во все harness владельца (владелец 21.12: «все подключённые
мессенджеры доступны всем чатам»). При привязке пульт регистрирует stdio-сервер ``msg-<канал>`` в конфигах Codex,
Antigravity, Hermes и OpenCode (Claude Code — ``messengers.panel.ensure_mcp``), при «Отключить» снимает.

Правки минимальные и обратимые: файл harness должен существовать (иначе harness не установлен — пропуск); перед первой
правкой — копия ``<файл>.bak-<дата>-gas-pult``; запись целиком, рядом и с заменой; чужие записи не трогаются; повтор —
без изменений. В конфиге — только команда, аргументы и пути (``PYTHONPATH``, ``GAS_MSG_DIR``): ключей и токенов там нет.
Открытые окна инструменты не получают, пока их не перезапустили (перезапуск — решение человека, не пульта).

Пути можно переопределить: ``GAS_CODEX_CONFIG``, ``GAS_AGY_MCP``, ``GAS_HERMES_CONFIG``, ``GAS_OPENCODE_CONFIG``.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path

NAME = re.compile(r"^msg-[a-z0-9-]{1,24}$")


def _paths() -> dict[str, Path]:
    h = Path.home()
    env = os.environ.get
    return {"codex": Path(env("GAS_CODEX_CONFIG") or h / ".codex" / "config.toml"),
            "antigravity": Path(env("GAS_AGY_MCP") or h / ".gemini" / "config" / "mcp_config.json"),
            "hermes": Path(env("GAS_HERMES_CONFIG") or h / ".hermes" / "config.yaml"),
            "opencode": Path(env("GAS_OPENCODE_CONFIG") or h / ".config" / "opencode" / "opencode.json")}


def _backup(f: Path) -> None:
    b = f.with_name(f"{f.name}.bak-{time.strftime('%Y%m%d')}-gas-pult")
    if not b.exists():
        b.write_bytes(f.read_bytes())
        b.chmod(0o600)


def _write(f: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=".gp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(text)
        os.chmod(tmp, f.stat().st_mode & 0o777)
        os.replace(tmp, f)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _mark(name: str) -> tuple[str, str]:
    return f"# gas-pult:{name} begin", f"# gas-pult:{name} end"


def _cut(text: str, name: str) -> str:
    b, e = _mark(name)
    return re.sub(rf"\n?{re.escape(b)}\n.*?{re.escape(e)}\n?", "\n", text, flags=re.S)


# ---------- форматы ----------
def _toml_block(name: str, cfg: dict) -> str:
    b, e = _mark(name)
    q = json.dumps
    lines = [b, f"[mcp_servers.{q(name)}]", f"command = {q(cfg['command'])}",
             f"args = {q(list(cfg.get('args') or []))}"]
    if cfg.get("env"):
        lines += [f"[mcp_servers.{q(name)}.env]"] + [f"{k} = {q(str(v))}" for k, v in cfg["env"].items()]
    return "\n".join([*lines, e]) + "\n"


def _yaml_block(name: str, cfg: dict) -> str:
    b, e = _mark(name)
    q = json.dumps
    lines = [b, f"  {name}:", f"    command: {q(cfg['command'])}", "    args:"]
    lines += [f"      - {q(a)}" for a in cfg.get("args") or []]
    if cfg.get("env"):
        lines += ["    env:"] + [f"      {k}: {q(str(v))}" for k, v in cfg["env"].items()]
    return "\n".join([*lines, "  " + e]) + "\n"


def _codex(f: Path, name: str, cfg: dict | None) -> bool:
    old = f.read_text(encoding="utf-8")
    new = _cut(old, name).rstrip("\n") + "\n"
    if cfg:
        new += "\n" + _toml_block(name, cfg)
    return _put(f, old, new)


def _hermes(f: Path, name: str, cfg: dict | None) -> bool:
    old = f.read_text(encoding="utf-8")
    base = _cut(old, name)
    if cfg:
        m = re.search(r"^mcp_servers:[ \t]*\n", base, re.M)
        block = _yaml_block(name, cfg)
        # в существующий раздел — первой записью, остальное не трогаем; раздела нет — в конец
        new = base[:m.end()] + block + base[m.end():] if m else base.rstrip("\n") + "\nmcp_servers:\n" + block
    else:
        new = base
    return _put(f, old, new)


def _json(f: Path, name: str, cfg: dict | None, key: str, shape) -> bool:
    old = f.read_text(encoding="utf-8")
    d = json.loads(old or "{}")
    box = d.setdefault(key, {})
    if cfg:
        box[name] = shape(cfg)
    else:
        box.pop(name, None)
    indent = 2 if "\n  " in old else None
    return _put(f, old, json.dumps(d, ensure_ascii=False, indent=indent) + ("\n" if old.endswith("\n") else ""))


def _put(f: Path, old: str, new: str) -> bool:
    if new == old:
        return False
    _backup(f)
    _write(f, new)
    return True


def _agy(cfg):
    return {k: v for k, v in {"command": cfg["command"], "args": list(cfg.get("args") or []),
                              "env": cfg.get("env") or None}.items() if v is not None}


def _opencode(cfg):
    return {"type": "local", "command": [cfg["command"], *(cfg.get("args") or [])], "enabled": True,
            **({"environment": cfg["env"]} if cfg.get("env") else {})}


def apply(name: str, cfg: dict | None) -> dict:
    """Зарегистрировать (``cfg`` — {command, args, env}) или снять (``cfg`` None) сервер ``name`` во всех установленных
    harness. Ответ — {harness: "добавлено" | "обновлено" | "снято" | "без изменений" | "нет harness" | "ошибка: …"}."""
    if not NAME.match(name):
        raise ValueError("имя сервера канала — msg-<канал>")
    if cfg is not None and not (isinstance(cfg.get("command"), str) and cfg["command"]):
        raise ValueError("нужна команда запуска")
    fns = {"codex": lambda f: _codex(f, name, cfg), "hermes": lambda f: _hermes(f, name, cfg),
           "antigravity": lambda f: _json(f, name, cfg, "mcpServers", _agy),
           "opencode": lambda f: _json(f, name, cfg, "mcp", _opencode)}
    out = {}
    for h, f in _paths().items():
        if not f.is_file():
            out[h] = "нет harness"
            continue
        try:
            changed = fns[h](f)
            out[h] = "без изменений" if not changed else ("добавлено" if cfg else "снято")
        except (OSError, ValueError) as e:
            out[h] = f"ошибка: {type(e).__name__}"
    return out


def register(name: str, cfg: dict) -> dict:
    return apply(name, cfg)


def unregister(name: str) -> dict:
    return apply(name, None)
