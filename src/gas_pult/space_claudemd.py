"""Памятка агенту в ``CLAUDE.md`` пространства для персоны «владелец бизнеса» (T-К6, штаб 19.12).

Что агент знает без напоминаний: отвечать по-русски, кто он (помощник владельца бизнеса), как его зовут (поле
``assistant`` в ``tenant.json``, по умолчанию «Лагода») и главное правило — людям ничего не писать и не отправлять без
«да» владельца пространства.

Блок стоит между метками ``<!-- lagoda:persona -->`` … ``<!-- /lagoda:persona -->``. Остальной текст ``CLAUDE.md``
(в том числе блок ``napomni``, ``space_remind.py``) не трогаем: блок есть — обновляем между метками, нет — дописываем
в конец. Раскладывает ``pult-tenant create`` и ``pult-tenant agents``. Только стандартная библиотека.
"""

from __future__ import annotations

import re

BEGIN, END = "<!-- lagoda:persona -->", "<!-- /lagoda:persona -->"
DEFAULT_NAME = "Лагода"
PERSONA = "business_owner"
NAME_MAX = 30
BAD = re.compile(r"[<>`\[\]{}\\\x00-\x1f\x7f]")


def check_name(name) -> str:
    """Имя помощника: до 30 знаков, без разметки и управляющих знаков (оно попадает в ``CLAUDE.md``)."""
    s = " ".join(str(name or "").split())
    if not s:
        raise ValueError("имя помощника не может быть пустым")
    if len(s) > NAME_MAX or BAD.search(s):
        raise ValueError(f"имя помощника — до {NAME_MAX} знаков, без скобок, кавычек-обратных и управляющих знаков")
    return s


def block(t: dict) -> str:
    """Блок памятки для пространства ``t`` (описание из ``tenant.json``)."""
    name = check_name(t.get("assistant") or DEFAULT_NAME)
    return f"""{BEGIN}
## Кто ты и как отвечаешь
- Тебя зовут {name}. Ты помощник владельца бизнеса: помогаешь с делами его компании, заметками, документами и
  напоминаниями. Так и представляйся, если спросят.
- Отвечай по-русски — короткими предложениями, без технических терминов. Если человек пишет на другом языке —
  отвечай на нём.
- Людям (клиентам, сотрудникам, партнёрам) ничего не пиши и ничего не отправляй — ни письма, ни сообщения, ни
  заявки — пока владелец этого пространства не сказал «да» именно на это действие. Подготовь текст и покажи ему.
- Не уверен — спроси владельца одним коротким вопросом.
{END}"""


def applies(t: dict) -> bool:
    return (t.get("persona") or "") == PERSONA


def merge(text: str, blk: str) -> str:
    """``text`` с блоком ``blk``: метки есть — заменить то, что между ними; нет — дописать в конец. Идемпотентно."""
    if BEGIN in text and END in text and text.index(BEGIN) < text.index(END):
        return text[:text.index(BEGIN)] + blk + text[text.index(END) + len(END):]
    return (text.rstrip() + "\n\n" if text.strip() else "") + blk + "\n"
