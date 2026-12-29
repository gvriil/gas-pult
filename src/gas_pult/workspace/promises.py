"""Обещания и поручения в тексте — правилами, без модели: кто, что, к какому сроку, дословная фраза.

Правила нарочно строгие: лучше пропустить, чем завалить человека ложными черновиками. Вопросы, отрицания и условия
(«если…») обещаниями не считаются.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from gas_pult.workspace import words

# Точные формы, а не основы: «передам» — обещание, «передаём» — рассказ о том, что делается
_ONE = """сделаю пришлю отправлю подготовлю позвоню напишу проверю передам скину вышлю уточню согласую закажу оплачу
выставлю заберу привезу договорюсь узнаю доделаю закончу обновлю соберу добавлю оформлю перезвоню отвечу назначу проведу
покажу введу внесу подпишу найду созвонюсь составлю рассчитаю посчитаю организую куплю""".split()     # noqa: SIM905
_WE = """сделаем пришлем отправим подготовим позвоним напишем проверим передадим скинем вышлем уточним согласуем закажем
оплатим выставим заберем привезем договоримся доделаем закончим обновим соберем добавим оформим перезвоним ответим
назначим проведем покажем введем внесем подпишем найдем созвонимся составим рассчитаем посчитаем организуем
купим""".split()                                                                                       # noqa: SIM905
MINE = re.compile(rf"(?<![а-я])(?:{'|'.join(_ONE)})(?![а-я])")
OURS = re.compile(rf"(?<![а-я])(?:{'|'.join(_WE)})(?![а-я])")
MINE_EN = re.compile(r"\b(?:I|we)(?:'ll| will)\s+(?!not\b)[a-z]+", re.I)
ORDER = re.compile(r"(?<![а-яё])(?:поруча[а-яё]+|поручен[а-яё]+|нужно|надо|необходимо|должн?[аы]?|просьба|прошу"
                   r"|пожалуйста)(?![а-яё])", re.I)
NAMED = re.compile(r"^([А-ЯЁ][а-яё]{2,}),\s+[а-яё]+(?:те|й|и|ь)(?![а-яё])")      # «Анна, подготовьте…»
NO = re.compile(r"(?<![а-яё])(?:не|нельзя|если|чтобы|бы|вряд|давай|давайте)(?![а-яё])", re.I)
BOX = re.compile(r"^\s*[-*]\s+\[ \]\s+(.{4,})$")
SPEAKER = re.compile(r"^\s*(?:\[?\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?\]?\s*)?([А-ЯЁA-Z][\wё .\-]{1,40}?)\s*:\s+(\S.*)$")
SENT = re.compile(r"(?<=[.!?…])\s+|\n+")

_DAYS = {"понедельник": 0, "вторник": 1, "сред": 2, "четверг": 3, "пятниц": 4, "суббот": 5, "воскресень": 6}
_MONTHS = ("январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")
_WD = re.compile(rf"(?<![а-яё])(?:до|к|ко|в|во)\s+(?:конца\s+)?({'|'.join(_DAYS)})[а-яё]*", re.I)
_DM = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})(?:\.(\d{4}|\d{2}))?(?!\d|\.\d)")
_DMW = re.compile(rf"(?<!\d)(\d{{1,2}})\s+({'|'.join(_MONTHS)})(?:[а-яё]{{1,3}})(?![а-яё])", re.I)


def _date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def due(text: str, ts: float) -> str:
    """Срок из фразы (ГГГГ-ММ-ДД), считая от дня, когда её сказали; не понят — пусто."""
    base, low = datetime.fromtimestamp(ts).date(), text.lower()
    for w, n in (("послезавтра", 2), ("завтра", 1), ("сегодня", 0)):
        if re.search(rf"(?<![а-яё]){w}(?![а-яё])", low):
            return str(base + timedelta(days=n))
    if m := _DMW.search(low):
        mon = next(i for i, x in enumerate(_MONTHS, 1) if m[2].startswith(x) and (x != "ма" or m[2] == "ма"))
        got = _date(base.year, mon, int(m[1]))
    elif m := _DM.search(low):
        y = int(m[3]) if m[3] else base.year
        got = _date(y + 2000 if y < 100 else y, int(m[2]), int(m[1]))
        if m[3]:
            return str(got or "")
    elif m := _WD.search(low):
        return str(base + timedelta(days=(_DAYS[m[1]] - base.weekday()) % 7 or 7))
    else:
        return ""
    if got and got < base - timedelta(days=60):             # «15 января», сказанное в декабре, — следующий год
        got = _date(base.year + 1, got.month, got.day)
    return str(got or "")


def find(text: str, ts: float, who: str = "", *, orders: bool = True) -> list[dict]:
    """``[{kind: promise|order, who, text, due, line}]``. ``orders=False`` — чат с агентом: только обещания самого
    человека («пришлю»); «надо сделать» и «проверим» там — просьба агенту, она выполняется там же."""
    out, seen = [], set()
    for n, raw in enumerate(text.splitlines(), 1):
        said, line = who, raw.strip()
        if orders and (m := BOX.match(raw)):
            out.append({"kind": "order", "who": said, "text": m[1].strip()[:300], "due": due(m[1], ts), "line": n})
            continue
        if orders and (m := SPEAKER.match(line)):
            said, line = m[1].strip(), m[2]
        for s in (x.strip() for x in SENT.split(line)):
            if not 8 <= len(s) <= 400 or s.endswith("?") or NO.search(s) or s in seen:
                continue
            when = due(s, ts)
            low = s.lower().replace("ё", "е")
            if MINE.search(low) or MINE_EN.search(s) or (orders and OURS.search(low)):
                kind = "promise"
            elif orders and ((m := NAMED.match(s)) or (ORDER.search(s) and when)):
                kind = "order"
                said = m[1] if m else ""
            else:
                continue
            seen.add(s)
            out.append({"kind": kind, "who": said, "text": s[:300], "due": when, "line": n})
    return out


_COMMON = frozenset(words.stems("сделать нужно надо поручение задача пожалуйста сегодня завтра отправить прислать "
                                "подготовить проверить"))


def task_for(text: str, tasks: list[dict]) -> dict | None:
    """Задача о том же: совпали хотя бы два значимых слова и большая часть более короткой формулировки."""
    mine = set(words.stems(text, stop=True)) - _COMMON
    best, score = None, 0.0
    for t in tasks:
        his = set(words.stems(str(t.get("title") or ""), stop=True)) - _COMMON
        both = len(mine & his)
        if both >= 2 and (r := both / min(len(mine), len(his))) >= 0.6 and r > score:
            best, score = t, r
    return best
