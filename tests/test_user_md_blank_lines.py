"""Жучок 8ee02322: в сообщении человека с Markdown появлялись пустые строки — переводы строк между тегами
(`<ol>\\n<li>`) показывались, потому что у пузыря стояло `white-space: pre-wrap`."""

import re
from pathlib import Path

INDEX = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text(encoding="utf-8")


def test_md_bubble_of_user_does_not_keep_newlines_between_tags():
    assert re.search(r"\.chat \.me \.bubble\.md \{ white-space: normal; \}", INDEX)
    assert re.search(r"\.chat \.me \.bubble\.md p \{ white-space: pre-wrap; \}", INDEX)   # строка внутри абзаца — на месте
    assert INDEX.index(".chat .me .bubble.md {") > INDEX.index(".chat .me .bubble {")         # правило идёт после общего
