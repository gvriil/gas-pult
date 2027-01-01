"""Слова и основы для поиска без модели; маскирование персональных данных в журналах."""

from __future__ import annotations

import re
from functools import lru_cache

from gas_pult import secrets_guard

WORD = re.compile(r"[a-zа-я0-9]+(?:[-./][a-zа-я0-9]+)*", re.I)

# Служебные и вопросительные слова: сами по себе ответа в документе не означают
STOP = frozenset("""
а без более бы был была были было быть в вам вас ваш весь во вот все всего всех вы где да для до его ее если есть еще
же за и из или им их к как какая какие какого какой какова каковы каком какую ко когда который которая которые кто куда
ли либо меня мне много может мой мы на над надо нам нас наш не него нее нет ни них но ну о об обо один он она они оно от
очень по под подскажи покажи после почему при про расскажи с сам сколько со так также такой там те тем то того тоже той
только том ты у уже чего чей чем что чтобы чья эта эти это этого этой этом этот я найди скажи
a an and are as at be by do does for from has have how in is it its me my no not of on or our please show that the their
there this to was we were what when where which who why will with you your
""".split())   # noqa: SIM905

_VOWEL = "аеиоуыэюя"
_GERUND = re.compile(r"((ив|ивши|ившись|ыв|ывши|ывшись)|((?<=[ая])(в|вши|вшись)))$")
_REFLEX = re.compile(r"(с[яь])$")
_ADJ = re.compile(r"(ее|ие|ые|ое|ими|ыми|ей|ий|ый|ой|ем|им|ым|ом|его|ого|ему|ому|их|ых|ую|юю|ая|яя|ою|ею)$")
_PART = re.compile(r"((ивш|ывш|ующ)|((?<=[ая])(ем|нн|вш|ющ|щ)))$")
_VERB = re.compile(r"((ила|ыла|ена|ейте|уйте|ите|или|ыли|ей|уй|ил|ыл|им|ым|ен|ило|ыло|ено|ят|ует|уют|ит|ыт|ены|ить|ыть"
                   r"|ишь|ую|ю)|((?<=[ая])(ла|на|ете|йте|ли|й|л|ем|н|ло|но|ет|ют|ны|ть|ешь|нно)))$")
_NOUN = re.compile(r"(а|ев|ов|ие|ье|е|иями|ями|ами|еи|ии|и|ией|ей|ой|ий|й|иям|ям|ием|ем|ам|ом|о|у|ах|иях|ях|ы|ь|ию|ью|ю"
                   r"|ия|ья|я)$")


@lru_cache(maxsize=50_000)
def stem(word: str) -> str:
    """Основа слова: русский — алгоритм Snowball, латиница — только частые окончания, числа и коды — как есть."""
    w = word.lower().replace("ё", "е")
    if any(c.isdigit() for c in w):
        return w
    if w.isascii():
        for end in ("ings", "ing", "ies", "ed", "es", "s"):
            if w.endswith(end) and len(w) - len(end) >= 3:
                return w[:-len(end)] + ("y" if end == "ies" else "")
        return w
    i = next((n for n, c in enumerate(w) if c in _VOWEL), None)
    if i is None:
        return w
    pre, rv = w[:i + 1], w[i + 1:]
    new = _GERUND.sub("", rv)
    if new == rv:
        rv = _REFLEX.sub("", rv)
        new = _ADJ.sub("", rv)
        if new != rv:
            rv = _PART.sub("", new)
        else:
            new = _VERB.sub("", rv)
            rv = new if new != rv else _NOUN.sub("", rv)
    else:
        rv = new
    rv = re.sub("и$", "", rv)
    if re.search(f"[^{_VOWEL}][{_VOWEL}]+[^{_VOWEL}]+[{_VOWEL}].*ость?$", pre + rv):
        rv = re.sub("ость?$", "", rv)
    rv = re.sub("(ейше|ейш)$", "", rv)
    rv = rv[:-1] if rv.endswith("нн") else re.sub("ь$", "", rv)
    return pre + rv


def stems(text: str, stop: bool = False) -> list[str]:
    """Основы слов по порядку; ``stop`` — без служебных слов (для запроса)."""
    words = (w.lower().replace("ё", "е") for w in WORD.findall(text))
    return [stem(w) for w in words if not (stop and (w in STOP or (len(w) == 1 and not w.isdigit())))]


_PD = (
    (re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+"), "[почта]"),
    (re.compile(r"(?<![\w])(?:\+7|8|7)[\s(\-]*\d{3}[\s)\-]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)"), "[телефон]"),
    (re.compile(r"(?<![\w])\+\d[\d\s()\-]{8,16}\d(?!\d)"), "[телефон]"),
    (re.compile(r"(?<!\d)(?:\d{4}[ \-]?){3}\d{4}(?!\d)"), "[карта]"),
    (re.compile(r"(?<!\d)\d{3}-\d{3}-\d{3}[ \-]\d{2}(?!\d)"), "[снилс]"),
    (re.compile(r"(?<!\d)\d{2} ?\d{2} \d{6}(?!\d)"), "[паспорт]"),
    (re.compile(r"(?<!\d)(?:\d{20}|\d{12}|\d{10})(?!\d)"), "[номер]"),
    (re.compile(r"(?<![А-Яа-яЁё])[А-ЯЁ][а-яё]+(?:\s+[А-ЯЁ][а-яё]+){1,2}(?![а-яё])"), "[имя]"),
    (re.compile(r"(?<![А-Яа-яЁё])[А-ЯЁ][а-яё]+\s+[А-ЯЁ]\.\s?(?:[А-ЯЁ]\.)?"), "[имя]"),
)


def mask_pd(text: str) -> str:
    """Строка для журнала: без секретов, почт, телефонов, карт, номеров документов, счетов и имён из двух-трёх слов.
    Одиночное имя («Анна») правило не узнаёт — поэтому тексты в журнал не пишем вовсе, только короткий запрос."""
    text = secrets_guard.redact(str(text or ""))[0]
    for rx, label in _PD:
        text = rx.sub(label, text)
    return text
