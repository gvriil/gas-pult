"""Входящие файлы пространства клиента (T072 п.7): ``/srv/pult/tenants/<имя>/inbox/<чат>/``.

Пишет пульт (пользователь сервера, группа pult-ro), читает агент пространства (ACL на папке, ставит
``pult-tenant ensure``). Файл — 0660. Общий ``<данные>/inbox`` для клиентов не используется: файл одного
пространства не лежит рядом с чужим. Папки inbox нет (пространство без ensure) — ``None``, вызывающий
остаётся на прежнем пути."""

import re
import shutil
from pathlib import Path
from typing import BinaryIO

from . import drive_inbox, tenants

MODE = 0o660


def _safe(s: str, dflt: str) -> str:
    s = re.sub(r"[^\w.\-]+", "_", str(s or "")).lstrip(".")[-80:]
    return s or dflt


def dest(slug: str, chat) -> Path | None:
    """Папка чата внутри inbox пространства (создаётся) или None, если у пространства нет inbox."""
    try:
        box = tenants.paths(slug)["inbox"]
    except ValueError:
        return None
    if not box.is_dir():
        return None
    d = box / _safe(chat, "chat")
    try:
        d.mkdir(exist_ok=True, mode=0o2770)
        d.chmod(0o2770)
    except OSError:
        return None
    return d


def _unique(d: Path, name: str) -> Path:
    p = d / name
    i = 1
    while p.exists():
        p = d / f"{p.stem.rsplit('~', 1)[0]}~{i}{Path(name).suffix}"
        i += 1
    return p


def save(src: BinaryIO, name: str, *, slug: str, chat, size: int | None = None) -> Path | None:
    d = dest(slug, chat)
    if d is None:
        return None
    path = _unique(d, _safe(Path(str(name)).name, "file"))
    with open(path, "wb") as f:
        drive_inbox.copy_stream(src, f, size)
    path.chmod(MODE)
    return path


def place(local: Path, *, slug: str, chat) -> Path | None:
    """Перенести уже скачанный файл в inbox пространства; None — папки нет, файл остаётся где был."""
    d = dest(slug, chat)
    if d is None:
        return None
    path = _unique(d, _safe(local.name, "file"))
    shutil.move(str(local), path)
    path.chmod(MODE)
    return path
