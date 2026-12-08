"""Политика данных поставщиков и агентов (GAS-79): какой класс данных кому можно отдавать и кто закрыт совсем.

Файл штаба — JSON: ``GAS_PULT_PROVIDERS_POLICY`` (путь), иначе ``providers-policy.json`` в папке настроек пульта;
нет файла — политики нет, у всех класс «unknown». Формат::

    {"items": {"<id>": {"class": "PUBLIC|INTERNAL|CONFIDENTIAL", "blocked": false, "why": "…", "source": "https://…"}}}

``class`` — самый высокий класс данных, который этому поставщику или агенту можно отдавать; ``blocked: true`` —
закрыт совсем: реестр (``executors.py``) показывает «ограничен политикой», панель не запускает и не перезапускает с ним
(``Panel.check``), запасные его не выбирают (``fallback.reason``). Можно и списком ``[{"id": …}]``. ``<id>`` — как в
``GET /api/executors`` (claude, openrouter, zai, deepseek, fcc, codex, pi…). Читается заново, только если файл
изменился.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from gas_pult.config import config_dir

CLASSES = ("PUBLIC", "INTERNAL", "CONFIDENTIAL")
FILE = "providers-policy.json"
_cache: dict = {"key": None, "data": {}, "path": ""}


def path() -> Path:
    """Где файл: ``GAS_PULT_PROVIDERS_POLICY`` или ``<папка настроек>/providers-policy.json``."""
    env = os.environ.get("GAS_PULT_PROVIDERS_POLICY", "").strip()
    return Path(os.path.expanduser(env)) if env else config_dir() / FILE


def parse(raw) -> dict:
    """{id: {class, blocked, why, source}} из разобранного JSON; непонятное — пропускаем."""
    rows = raw.get("items", raw.get("providers", raw)) if isinstance(raw, dict) else raw
    if isinstance(rows, list):
        rows = {str(x.get("id")): x for x in rows if isinstance(x, dict) and x.get("id")}
    out = {}
    for k, v in rows.items() if isinstance(rows, dict) else ():
        if isinstance(v, dict):
            cls = str(v.get("class") or v.get("max") or "").upper()
            out[str(k)] = {"class": cls if cls in CLASSES else "unknown", "blocked": v.get("blocked") is True,
                           "why": str(v.get("why") or "")[:200], "source": str(v.get("source") or "")[:300]}
    return out


def load(p: Path | None = None) -> dict:
    """Политика из файла (кэш по времени изменения); нет файла или не разобрать — {}."""
    p = p or path()
    try:
        st = p.stat()
    except OSError:
        return {}
    key = (str(p), st.st_mtime_ns, st.st_size)
    if _cache["key"] != key:
        try:
            data = parse(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):            # файл есть, но битый (правят руками): закрытое не открываем —
            data = _cache["data"] if _cache.get("path") == str(p) else {}   # остаётся последняя разобранная
        _cache.update(key=key, data=data, path=str(p))
    return _cache["data"]


def of(pol: dict, iid: str) -> dict:
    """Поле ``policy`` строки реестра: класс, почему, источник."""
    x = pol.get(iid)
    return {"class": x["class"], "why": x["why"], "source": x["source"]} if x else \
        {"class": "unknown", "why": "", "source": ""}


def blocked(iid: str, pol: dict | None = None) -> str:
    """Закрыт ли политикой: текст причины («ограничен политикой данных: …») или «»."""
    x = (load() if pol is None else pol).get(iid or "claude")
    if not x or not x["blocked"]:
        return ""
    return "ограничен политикой данных" + (f": {x['why']}" if x["why"] else "")
