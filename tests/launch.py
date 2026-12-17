"""Команда запуска агента — для тестов, которые сверяют её целиком."""

import re


def bare(cmd: str) -> str:
    """Без права читать файлы чата (``doctext.open_flag``). Чат известен (есть id сессии) — право обязано быть."""
    out, n = re.subn(r" --allowedTools 'Read\(//\S+/files/[0-9a-f-]{36}/\*\*\)'", "", cmd)
    assert n == bool(re.search(r" --(session-id|resume) ", cmd)), cmd
    return out
