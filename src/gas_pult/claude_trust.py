"""Папки, которые человек создал или выбрал через пульт, — доверенные для Claude Code заранее (владелец 25.11:
«диалог “доверять папке?” не должен появляться вообще»).

Claude Code хранит согласие в своём файле настроек (``<CLAUDE_CONFIG_DIR>/.claude.json`` или ``~/.claude.json``):
``projects[<папка>].hasTrustDialogAccepted``. Пульт ставит этот флаг до запуска окна — тогда вопроса нет, и не нужно
отвечать на него нажатиями (их Claude Code может не принять, пока не готов; узкое окно переносит пункты).

Границы:
- только папки ВНУТРИ корней проектов (``project_roots``): не сам корень, не домашняя папка, не ``/`` — согласие на
  родительскую папку Claude Code распространяет на все вложенные (проверено 25.11 на 2.1.332);
- файл настроек не создаём: его нет — Claude ещё не запускали, ответит автоответ (``tmux.accept_trust``). Исключение —
  пространство клиента (``ensure_space``): у только что созданного пространства файла нет вовсе, а первое сообщение
  нажимало Enter на «No, exit» (ночная проверка e2e-smoke 19.12), поэтому там файл создаётся минимальным — это его
  собственный конфиг, и пишет его пользователь пространства (пульт папку Claude пространства не пишет);
- запись атомарная (временный файл рядом и ``os.replace``) под своим замком, права файла сохраняются; другие ключи не
  трогаем. Любая ошибка — ``False``, окно всё равно откроется, а вопрос закроет автоответ.
"""
from __future__ import annotations

import fcntl
import json
import os
import shlex
import tempfile
import time
from pathlib import Path


def config_file(home: str | Path | None = None) -> Path:
    """Файл настроек Claude Code: папка ``home`` (своя папка Claude участника) → ``$CLAUDE_CONFIG_DIR`` → ``~``."""
    base = home or os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~")
    return Path(base) / ".claude.json"


def inside(path: str | Path, roots: list[Path]) -> bool:
    """Папка строго внутри одного из корней проектов (сам корень — нет: согласие на него — на всё внутри)."""
    p = Path(os.path.abspath(os.path.expanduser(str(path))))
    for r in roots:
        r = Path(os.path.abspath(os.path.expanduser(str(r))))
        if p != r and r in p.parents:
            return True
    return False


def trusted(path: str | Path, home: str | Path | None = None) -> bool:
    try:
        d = json.loads(config_file(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    key = os.path.abspath(os.path.expanduser(str(path)))
    return bool(((d.get("projects") or {}).get(key) or {}).get("hasTrustDialogAccepted"))


def ensure(path: str | Path, roots: list[Path], home: str | Path | None = None) -> bool:
    """Отметить папку доверенной до запуска Claude Code. True — флаг стоит (уже был или поставили)."""
    if not inside(path, roots):
        return False
    key = os.path.abspath(os.path.expanduser(str(path)))
    f = config_file(home)
    if not f.is_file():
        return False
    if trusted(key, home):
        return True
    try:
        from gas_pult.config import data_dir  # замок — у пульта, не мусорим в домашней папке
        with open(data_dir() / "claude-trust.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            d = json.loads(f.read_text(encoding="utf-8"))        # перечитать под замком: файл пишет и Claude Code
            if not isinstance(d, dict):
                return False
            projects = d.setdefault("projects", {})
            entry = projects.setdefault(key, {})
            if entry.get("hasTrustDialogAccepted") is True:
                return True
            entry["hasTrustDialogAccepted"] = True
            mode = f.stat().st_mode & 0o777
            fd, tmp = tempfile.mkstemp(prefix=".claude.json.", dir=str(f.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as out:
                    json.dump(d, out, ensure_ascii=False, indent=2)
                    out.flush()
                    os.fsync(out.fileno())
                os.chmod(tmp, mode)
                os.replace(tmp, f)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        return trusted(key, home)
    except (OSError, ValueError):
        return False


# ---------- пространство клиента ----------
# Выполняется внутри пространства от имени его пользователя (``space_sessions.sh``): файл ``.claude.json`` папки Claude
# пространства — его собственный, пульт его не читает и не пишет. Нет файла — создаётся минимальный; есть — дописывается
# только ``projects[<папка>].hasTrustDialogAccepted``, остальные ключи не трогаются. Запись атомарная, права 0600.
SPACE_SCRIPT = r"""
import json, os, sys, tempfile
f, paths = sys.argv[1], sys.argv[2:]
try:
    d = json.load(open(f, encoding="utf-8"))
    d = d if isinstance(d, dict) else {}
except (OSError, ValueError):
    d = {}
pr = d.get("projects") if isinstance(d.get("projects"), dict) else {}
d["projects"] = pr
changed = False
for p in paths:
    e = pr.get(p) if isinstance(pr.get(p), dict) else {}
    pr[p] = e
    if e.get("hasTrustDialogAccepted") is not True:
        e["hasTrustDialogAccepted"] = True
        changed = True
if changed or not os.path.exists(f):
    os.makedirs(os.path.dirname(f), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".claude.json.", dir=os.path.dirname(f))
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(d, out, ensure_ascii=False, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, f)
print("GPTRUST:ok")
"""
def merge(d: object, paths: list[str]) -> tuple[dict, bool]:
    """Файл настроек Claude Code ``d`` с флагом доверия у ``paths`` (остальные ключи не трогаем). Второй результат —
    изменилось ли что-то. Тот же шаг, что в ``SPACE_SCRIPT`` (там — внутри пространства); здесь — при создании."""
    d = d if isinstance(d, dict) else {}
    pr = d.get("projects") if isinstance(d.get("projects"), dict) else {}
    d["projects"], changed = pr, False
    for p in paths:
        e = pr.get(p) if isinstance(pr.get(p), dict) else {}
        pr[p] = e
        if e.get("hasTrustDialogAccepted") is not True:
            e["hasTrustDialogAccepted"], changed = True, True
    return d, changed


SPACE_TTL = 600.0                                   # с: одну и ту же папку пространства не проверяем чаще
_space_seen: dict[tuple[str, str], float] = {}


def space_paths(slug: str, path: str | Path, base_root: Path | None = None) -> list[str]:
    """Что отметить доверенным: корень ``home/projects`` пространства (согласие на него — на всё внутри) и сама папка
    окна, если она внутри домашней папки пространства."""
    from gas_pult import tenants
    p = tenants.paths(slug, base_root)
    root, home = str(p["home"] / "projects"), str(p["home"])
    out = [root]
    key = os.path.abspath(str(path)) if path else ""
    if key and (key == home or key.startswith(home + os.sep)) and key not in out:
        out.append(key)
    return out


def ensure_space(slug: str, path: str | Path, run=None, clock=time.monotonic, base_root: Path | None = None) -> bool:
    """Отметить папку пространства доверенной до запуска Claude Code (у владельца это ``ensure``). True — флаг стоит.
    Любая ошибка — ``False``: окно всё равно откроется, вопрос закроет автоответ."""
    from gas_pult import tenants
    paths = space_paths(slug, path, base_root)
    key = (slug, paths[-1])
    now = clock()
    if now - _space_seen.get(key, -1e9) < SPACE_TTL:
        return True
    try:
        if run is None:
            from gas_pult import space_sessions
            run = space_sessions.sh
        f = tenants.paths(slug, base_root)["claude"] / ".claude.json"
        out = run(slug, f"python3 -c {shlex.quote(SPACE_SCRIPT)} {shlex.quote(str(f))} "
                        + " ".join(shlex.quote(x) for x in paths))
    except (OSError, RuntimeError, ValueError):
        return False
    ok = "GPTRUST:ok" in str(out)
    if ok:
        _space_seen[key] = now
    return ok
