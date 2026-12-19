"""«Инструкции» пространства и его проектов: описание и файлы-контекст, доставка агенту пространства.

Хранение — то же, что у владельца (``instructions.py``): уровень ``space`` — ключ ``<пространство>``, уровень
``project`` — ключ ``s:<пространство>:<папка>``. Файлы агента лежат в ``home`` пространства — пульту он закрыт, поэтому
блоки пишет команда от пользователя пространства (``space_sessions.sh``; скрипт — ``instructions.tenant_script``):

- Claude Code: ``home/CLAUDE.md`` (пространство; родительские ``CLAUDE.md`` он читает) и ``CLAUDE.md`` папки проекта;
- Antigravity (читает только ``GEMINI.md`` самой папки): блок «пространство + проект» в ``GEMINI.md`` каждой папки.
"""

from __future__ import annotations

from pathlib import Path

from gas_pult import instructions as store
from gas_pult import space_projects, space_sessions, tenants

TEXT_LEVEL = "space"
FOLDERS_MAX = 60                                # папок проектов, куда рассылается уровень «пространство»


def resolve(level: str, key: str, allowed: str | None) -> tuple[str, str, str, Path | None]:
    """Уровень и ключ из запроса → (уровень, ключ хранилища, пространство, папка проекта | None).
    ``allowed`` — пространство тестировщика (чужое — «проекта нет»); None — владелец или админ."""
    if level == "space":
        slug = tenants.check_slug(str(key or allowed or ""))
        if allowed is not None and slug != allowed:
            raise LookupError(space_projects.NOT_FOUND)
        return "space", slug, slug, None
    if level == "project":
        slug, folder, path = space_projects.parse(key, allowed)
        return "project", space_projects.pid_of(slug, folder), slug, path
    raise ValueError("инструкции этого уровня пока недоступны")


def _put(slug: str, folder: Path, name: str, composed: str):
    space_sessions.sh(slug, store.tenant_script(str(folder), name, composed), timeout=20)


def deliver(data: Path, slug: str, folder: Path | None = None) -> list[str]:
    """Положить инструкции в пространство. ``folder`` — только этот проект; None — ``home`` и все папки проектов."""
    home = tenants.paths(slug)["home"]
    space = [("space", slug)]
    done = []
    if folder is None:
        _put(slug, home, "CLAUDE.md", store.compose(data, space))
        done.append("home/CLAUDE.md")
    if folder is None:
        names = [x["folder"] for x in space_projects.listing(slug, fresh=True)][:FOLDERS_MAX]
        folders = [space_sessions.check_folder(slug, n) for n in names]
    else:
        folders = [folder]
    for f in folders:
        pid = space_projects.pid_of(slug, f.name)
        if folder is not None:
            _put(slug, f, "CLAUDE.md", store.compose(data, [("project", pid)], project_text=""))
        _put(slug, f, "GEMINI.md", store.compose(data, [*space, ("project", pid)], project_text="{{OWN}}"))
        done.append(f.name)
    return done


def get(data: Path, level: str, key: str, allowed: str | None) -> dict:
    lv, k, _slug, _path = resolve(level, key, allowed)
    return {**store.get(data, lv, k), "level": lv, "id": k, "has_folder": True,
            "limits": {"files": store.FILES_MAX, "file_mb": store.FILE_RAW // 1048576}}


def _after(data: Path, lv: str, slug: str, path: Path | None) -> list[str]:
    return deliver(data, slug, path if lv == "project" else None)


def set_text(data: Path, level: str, key: str, text: str, allowed: str | None) -> dict:
    lv, k, slug, path = resolve(level, key, allowed)
    if lv != "space":
        raise ValueError("описание проекта — в «О проекте и инструкции»")
    store.set_text(data, lv, k, text)
    return {"applied": _after(data, lv, slug, path), **get(data, level, key, allowed)}


def file_add(data: Path, level: str, key: str, name: str, raw: bytes, allowed: str | None) -> dict:
    lv, k, slug, path = resolve(level, key, allowed)
    rec = store.add_file(data, lv, k, name, raw)
    return {"file": rec, "applied": _after(data, lv, slug, path), **get(data, level, key, allowed)}


def file_remove(data: Path, level: str, key: str, fid: str, allowed: str | None) -> dict:
    lv, k, slug, path = resolve(level, key, allowed)
    store.remove_file(data, lv, k, fid)
    return {"applied": _after(data, lv, slug, path), **get(data, level, key, allowed)}
