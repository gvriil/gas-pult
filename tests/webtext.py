"""Текст страницы для тестов, читающих исходники: index.html и вынесенная из него панель чатов (js/nav.js, T755)."""

from pathlib import Path


def read_page(path) -> str:
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    nav = p.with_name("js") / "nav.js"
    return text + "\n" + nav.read_text(encoding="utf-8") if p.name == "index.html" and nav.exists() else text
