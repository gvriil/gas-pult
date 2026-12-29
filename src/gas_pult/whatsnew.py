"""«Что нового» панели: ``web/whatsnew.json`` плюс фрагменты ``web/whatsnew.d/<id>.json`` (по одному на изменение).

Каждый PR кладёт свой файл-фрагмент вместо правки общего списка: параллельные ветки больше не конфликтуют в одном
месте (19.12). Фрагмент — один объект ``{"id", "title", "items"}``; ``id`` начинается с даты, новее — выше. При выпуске
``tools/changelog_build.py`` переносит фрагменты в ``whatsnew.json``."""

from __future__ import annotations

import json
from importlib import resources


def load() -> list[dict]:
    """Список записей «Что нового»: фрагменты (новее — выше), затем ``whatsnew.json``; повторный ``id`` — один раз."""
    web = resources.files("gas_pult").joinpath("web")
    base = json.loads(web.joinpath("whatsnew.json").read_text(encoding="utf-8"))
    frag_dir = web.joinpath("whatsnew.d")
    frags = []
    if frag_dir.is_dir():
        for f in frag_dir.iterdir():
            if f.name.endswith(".json"):
                try:
                    e = json.loads(f.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    continue          # исчез между iterdir и чтением (выкладка, параллельный тест)
                except ValueError:
                    continue          # битый фрагмент не роняет панель; его ловит tools/changelog_build.py --check
                if isinstance(e, dict) and e.get("id"):
                    frags.append(e)
    frags.sort(key=lambda e: str(e["id"]), reverse=True)
    seen: set[str] = set()
    out = []
    for e in [*frags, *base]:
        if e.get("id") not in seen:
            seen.add(e.get("id"))
            out.append(e)
    return out
