"""Просьба агента в Telegram — словами и целиком (владелец 30.12: «если предлагается что-то подтвердить, нужно иметь
возможность его полностью прочитать»). Раньше приходил снимок экрана в 24 строки: от длинной команды, письма или плана
был виден только конец, а отвечать приходилось цифрами «1 2 3».

``card(ask, title, wid, url)`` — сообщение: что агент хочет сделать, сама команда, «Кому», «Тема», «Текст», правка,
план или вопрос со всеми вариантами. До ``ROOM`` знаков — прямо в чате, длиннее — начало и весь текст файлом. Кнопка
помнит номер пункта в просьбе и её отпечаток (``sig``): нажатие сработает, только пока на экране именно она
(``botparts/asks.py``). Чистые функции: ни сети, ни окон.
"""

from __future__ import annotations

import html
import re

from gas_pult import askfull

ROOM, HEAD = 10_000, 2_500                              # знаков: целиком в чате; начало, когда весь текст — файлом
CODE = ("diff", "content", "append", "code", "one")     # поля, где важны отступы
WHO = {"antigravity": "Antigravity", "codex": "Codex"}  # кто просит; без имени — Claude
TABLE = re.compile(r"[│┌├└╭╰]")                         # план: таблица, нарисованная знаками
ICONS = {"type": "✏️ ", "chat": "💬 ", "plan-change": "✏️ ", "next": "➡️ ", "submit": "➡️ "}
TAGS = re.compile(r"</?(?:b|pre|code|blockquote)>")
CAPTION = "Весь текст просьбы"
COMPOSE = {"plan-change": "Напишите, что поправить в плане", "chat": "Напишите, что хотите обсудить"}


def good(ask: dict | None) -> bool:
    """Известно, что именно просят, — можно показать словами. Остальное (меню, вопросы про аккаунт, незнакомый вид) —
    снимком экрана с клавишами, как раньше."""
    return bool(ask and ask.get("known") and (ask["kind"] in ("question", "submit") or ask.get("fields")
                                              or ask.get("target")))


def _esc(s: str) -> str:
    return html.escape(s, quote=False)


def _field(f: dict) -> str:
    name, v = f"<b>{_esc(f['ru'])}:</b>", _esc(f["v"].strip("\n"))
    if f["k"] in CODE:
        return f"{name}\n<pre>{v}</pre>"
    return f"{name}\n<blockquote>{v}</blockquote>" if "\n" in v or len(v) > 100 else f"{name} {v or '—'}"


def _plan(text: str) -> str:
    """План — обычным текстом; таблица, нарисованная знаками, — моноширинно, иначе столбцы разъедутся."""
    out: list[tuple[bool, list[str]]] = []
    for x in text.split("\n"):
        table = bool(TABLE.search(x))
        if not out or out[-1][0] != table:
            out.append((table, []))
        out[-1][1].append(_esc(x))
    return "\n".join(f"<pre>{t}</pre>" if table else t for table, rows in out if (t := "\n".join(rows)) or not table)


def _num(o: dict) -> str:
    """Номер пункта в меню агента: его нажимают цифрой или стрелками."""
    send = o["send"]
    return send.get("n") or (send["key"] if send.get("key", "").isdigit() else "")


def _text(ask: dict, title: str) -> str:
    kind, name, who = ask["kind"], _esc(title[:100]), WHO.get(ask.get("by") or "", "Claude")
    if ask.get("sub"):
        who = "помощник " + who
    if kind == "question":
        out = [f"❓ {name}: {who} спрашивает",
               (f"<b>{_esc(ask['header'])}.</b> " if ask.get("header") else "") + _esc(ask["title_ru"])]
        out += [f"<b>{_num(o) or '•'}. {_esc(o['label_ru'])}</b>" + (
            f"\n{_esc(o['note_ru'])}" if o.get("note_ru") else "") for o in ask["options"] if o.get("raw")]
    elif kind == "submit":
        out = [f"❓ {name}: отправить {who} ваши ответы?", _esc(ask.get("said") or "")]
    elif kind == "plan":
        out = [f"❓ {name}: {who} составил план. Начинать?"]
    else:
        out = [f"❓ {name}: {who} просит разрешения\n{_esc(ask['title_ru'])}" + (":" if ask.get("target") else "")]
        if what := _esc(ask.get("target") or ""):
            tag = "pre" if "\n" in what or len(what) > 100 else "code"
            out[0] += f"\n<{tag}>{what}</{tag}>"
        if ask.get("why"):
            out[0] += f"\n<b>Зачем:</b> {_esc(ask['why'])}"
    fields = [_plan(f["v"]) if f["k"] == "plan" else _field(f) for f in ask.get("fields") or []]
    if fields:
        out.append("\n".join(fields))
    if ask.get("cut"):
        out.append(f"⚠️ {_esc(ask['cut']['ru'])}")
    return "\n\n".join(x for x in out if x)


def _label(o: dict) -> str:
    if o["key"] in ("yes", "yes-proceed"):
        return "✅ " + o["label_ru"]
    if o["key"] in ("no", "no-tell"):
        return "⛔ " + o["label_ru"]
    mark = ("✅ " if o["on"] else "☐ ") if "on" in o else ICONS.get(o["key"], "")
    full = mark + (f"{n}. " if o.get("raw") and (n := _num(o)) else "") + o["label_ru"]
    return full if len(full) <= 60 else full[:59].rstrip() + "…"        # целиком пункт — в тексте сообщения


def buttons(ask: dict, wid: str, url: str = "") -> dict:
    """Кнопки: «Да» и «Нет» рядом, остальные пункты — каждый своей строкой с полной подписью; ниже — сам чат и экран."""
    pair, rows = [], []
    for i, o in enumerate(ask["options"]):
        if "show" in o["send"]:
            continue
        b = {"text": _label(o), "callback_data": f"key:{wid}|o{i}|{ask['sig']}"}
        if ask["kind"] in ("question", "submit", "plan") or o["key"] not in ("yes", "yes-proceed", "no", "no-tell"):
            rows.append([b])
        else:
            pair.append(b)
    more = [{"text": "📱 Открыть чат", "web_app": {"url": url}}] if url else []
    return {"inline_keyboard": [x for x in (pair, *rows, [*more, {"text": "🖥 Экран", "callback_data": f"scr:{wid}"}])
                                if x]}


def card(ask: dict, title: str, wid: str, url: str = "", room: int = ROOM) -> tuple[str, dict, tuple | None]:
    """(текст HTML, параметры отправки, файл со всем текстом или None). ``room=0`` — весь текст, без файла."""
    text, doc = _text(ask, title), None
    if 0 < room < len(text):
        plain = html.unescape(TAGS.sub("", text))
        doc = ("plan.txt" if ask["kind"] == "plan" else "prosba.txt", ("\ufeff" + plain).encode())
        text = _text(askfull.short(ask, HEAD), title) + "\n\n⬆️ Это начало. Весь текст — в файле выше."
    return text, {"parse_mode": "HTML", "reply_markup": buttons(ask, wid, url)}, doc


def option(ask: dict | None, i: int) -> dict | None:
    """Пункт, который помнит кнопка."""
    o = ask["options"][i] if ask and 0 <= i < len(ask["options"]) else None
    return o if o and "show" not in o["send"] else None


def done(o: dict) -> str:
    """Подпись вместо кнопок, когда человек ответил."""
    s = f"✓ Вы ответили: {o['label_ru']}"
    return s if len(s) <= 60 else s[:59].rstrip() + "…"


def compose(o: dict, title: str) -> str:
    """Пункт «своими словами»: куда писать."""
    return f"✏️ {COMPOSE.get(o['key'], 'Напишите свой ответ')} — ответом на это сообщение. Он уйдёт в чат «{title}»."
