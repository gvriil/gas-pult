"""Просьба Claude Code целиком — до «Да» (владелец 30.12: «если предлагается что-то подтвердить, нужно иметь возможность
его полностью прочитать»).

Claude Code 2.1.358 рисует вопрос по высоте окна. В окне 80×24 от длинной команды, письма или правки виден только
конец и строка «↑ 111 more lines», от плана — окошко в девять строк. Здесь два шага:

* ``read(rows)`` — разбор просьбы на экране: команда, поля инструмента («Кому», «Тема», «Текст»), правка, новый файл,
  план. Ряды, которые разрезала ширина окна, склеены обратно;
* ``Reader.ask(tmux, wid)`` — если на экране видно не всё, окно на 0,1–0,5 с становится высоким (400×1000), пульт
  читает просьбу и возвращает прежний размер. В окно ничего не нажимает и не пишет: Claude Code только перерисовывает
  вопрос. Прочитанное помнит, пока просьба та же. Прежний размер вернёт и сам tmux, даже если пульт в этот миг
  остановили (``GUARD``); остальные читатели экрана это время ждут (``Tmux.capture``).

Ответ — вопрос ``humanize.parse`` (вид, пункты) и к нему: ``target`` (команда, файл, адрес, «сервер/инструмент»),
``fields`` — [{k, ru, en, v}] по порядку, ``why`` (описание команды от модели), ``size`` — знаков всего, ``cut`` —
почему показано не всё, ``sig`` — отпечаток всего текста: «Да» уходит, только пока на экране именно эта просьба.

Модель не может подделать рамку просьбы: её текст Claude Code всегда рисует с отступом, а границы здесь ищутся с нулевой
колонки. Antigravity и Codex — ``askagents.py``, старые виды экранов — ``humanize.parse``. Только стандартная
библиотека.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import re
import secrets
import time
from pathlib import Path

from gas_pult import humanize, termwin
from gas_pult.codex_approve import width as width_of
from gas_pult.safecmd import public_text
from gas_pult.tmux import trust_keys

# ---------- рамки просьбы (Claude Code 2.1.358) ----------
RULE = humanize.RULE                                    # верх просьбы — черта во всю ширину окна, с нулевой колонки
ROOF = re.compile(r"^▔{20,}\s*$")                       # верх плана; такой же — у меню /theme и /export
DASH = re.compile(r"^╌{20,}\s*$")                       # тело просьбы — между первой и последней такой чертой
EDGE = re.compile(r"^ {2}[─╌]{10,}\s*$")                # верх и низ текста плана
MORE = re.compile(r"^\s*↑ \d+ more lines?\b")           # «выше ещё N строк»: на экран не поместилось
SCROLL = re.compile(r"^ {4}[↑↓] \d+ more$")              # варианты вопроса прокручены: на экране не все
ARROW = re.compile(r"\s[↑↓]$")                          # план прокручен: стрелка в последней колонке крайнего ряда
END = re.compile(r"\besc to cancel$")                   # подсказка внизу (в узком окне — на 2–4 рядах)
OPTION = re.compile(r"^\s*(?:❯\s*)?1\. \S")
ABOUT = re.compile(r"^ About the .*:$")
QUOTED = re.compile(r"^\s*│")
TOOL = re.compile(r"^(.+?) — (.+?) Tool: \(MCP\)$")
CALL = re.compile(r"^([A-Z][\w ]*?)\((.*)\)$", re.S)
KEY = re.compile(r"^ ([^\s:│][^:│]{0,80}):(?: (.*))?$")
ARG = re.compile(r"^ {3}│ ?(.*)$")
NUMBER = re.compile(r"^ *\d+(?= |$)")

# Claude Code сам говорит, что показал не всё, — человеку это важнее самой просьбы
CUTS = (("places", re.compile(r"^\s*The diff (?:doesn['’]t|may not) show all|can change more than one place in the "
                              r"file|One-time Yes only: (?:places not|not all) shown", re.I)),
        ("hidden", re.compile(r"^\s*This edit is too large to preview|took too long to diff|One-time Yes only:|"
                              r"Make the terminal taller to approve|more lines of this prompt are above", re.I)))

# Имена полей инструментов → подпись ``ask.field.<ключ>`` в словарях; незнакомое поле показываем под его именем
FIELDS = {"to": "to", "recipient": "to", "recipients": "to", "receiver": "to", "phone": "to", "cc": "cc", "bcc": "bcc",
          "from": "from", "sender": "from", "chat": "chat", "chat_id": "chat", "channel": "chat", "channel_id": "chat",
          "subject": "subject", "body": "text", "text": "text", "message": "text", "content": "text", "title": "title",
          "name": "title", "url": "url", "query": "query", "prompt": "prompt", "path": "file", "file": "file",
          "file_path": "file", "notebook_path": "file", "workdir": "workdir"}
EDITS = ("Edit file", "Overwrite file", "Edit notebook")
TITLES = re.compile(r"^(?:(?:Bash|Shell|PowerShell) command|Tool use|(?:Edit|Create|Overwrite|Read|Write) file|"
                    r"Edit notebook|Fetch)$")


# ---------- склейка рядов ----------
def _word(s: str) -> int:
    return width_of((s.split(None, 1) or [""])[0])


def _full(prev: str, row: str, limit: int) -> bool:
    """Ряд заполнен до края: разрезано само слово (знак в две клетки мог не поместиться в последнюю)."""
    return width_of(prev) == limit or (width_of(prev) == limit - 1 and width_of(row[:1]) == 2)


def glue(rows: list[str], limit: int, code: bool = False) -> str:
    """Ряды, которые Claude Code перенёс по ширине ``limit``, — обратно в строки. Перенос — это когда первое слово
    следующего ряда не поместилось бы в предыдущий. ``code`` — команда: пробел переноса она оставляет в начале ряда, а
    два пробела и больше — уже отступ, то есть настоящая новая строка."""
    out: list[str] = []
    prev = ""
    for row in rows:
        spaced, tight = row[:1] == " ", width_of(prev) + 1 + _word(row) > limit
        if not out or not prev or not row.strip():
            out.append(row)
        elif code:
            joined = (tight and row[1:2] != " ") if spaced else _full(prev, row, limit)
            out[-1:] = [out[-1] + row] if joined else [out[-1], row]
        elif (spaced and width_of(prev) >= limit) or (not spaced and _full(prev, row, limit)):
            out[-1] += row
        elif tight:
            out[-1] += " " + row.strip()
        else:
            out.append(row)
        prev = row
    return "\n".join(x.rstrip() for x in out).strip("\n")


def _numbered(rows: list[str], width: int, diff: bool) -> str | None:
    """Правка или новый файл: ряды «  12 -старое». Номер не показываем, знак «+», «-» или пробел — первым в строке.
    Длинная строка режется по знакам и продолжается рядом без номера. None — это не нумерованные ряды."""
    ends = [m.end() for x in rows if (m := NUMBER.match(x))]
    if not ends:
        return None
    nw = min(ends)
    text = nw + 2 if diff else nw + 1                   # после номера пробел, у правки ещё знак
    full = width - text - (0 if diff else 1)
    out: list[str] = []
    last = ""                                           # прежний ряд: пробелы у его края экран не отдаёт
    for row in rows:
        sign, part = (row[nw + 1:nw + 2] or " ") if diff else "", row[text:]
        if row[:nw].strip() or not out:
            out.append(sign + part if NUMBER.match(row) or not row[:nw].strip() else (sign and " ") + row)
        else:
            rest = full - width_of(last)
            out[-1] += " " * (0 if rest == 1 and width_of(part[:1]) == 2 else max(0, rest)) + part
        last = part
    return "\n".join(out).rstrip("\n")


def _value(v: str) -> str:
    """Значение поля: строка в кавычках — без них, список строк — через запятую, остальное — как на экране."""
    v = v.strip()
    if v[:1] in ('"', "["):
        try:
            got = json.loads(v)
        except ValueError:
            return v
        if isinstance(got, str):
            return got
        if isinstance(got, list) and got and all(isinstance(x, str) for x in got):
            return ", ".join(got)
    return v


def _args(rows: list[str], width: int) -> list[tuple[str, str]]:
    """Поля инструмента: « ключ: значение», длинное значение — рядами «   │ …» под ключом. Ни один ряд не теряем:
    непонятный — продолжение предыдущего поля."""
    out: list[list] = []                                # [ключ, значение в строке, ряды блока]
    prev = ""
    for row in rows:
        if m := ARG.match(row):
            if not out:
                out.append(["", "", []])                # начало поля осталось выше экрана
            out[-1][2].append(m[1])
        elif m := KEY.match(row):
            out.append([m[1].strip(), m[2] or "", []])
        elif row.strip():
            if not out:
                out.append(["", "", []])
            sep = "" if not out[-1][1] or width_of(prev) >= width - 1 else " "
            out[-1][1] += sep + row.strip()
        prev = row
    return [(k, "\n".join(x for x in (_value(v), glue(block, width - 10)) if x)) for k, v, block in out]


# ---------- просьба на экране ----------
def split(rows: list[str]) -> dict | None:
    """Просьба внизу экрана: {type: ask | plan | question, head, body, tail, at, width, cut} (``at`` — с какого ряда
    экрана начинаются пункты) — или None: вопроса нет или это другой вид экрана (старый Claude Code, меню, Antigravity,
    Codex) — его разбирает ``humanize.parse``."""
    rows = [x.rstrip() for x in rows]
    while rows and not rows[-1]:
        rows.pop()
    if not END.search(" ".join(x.strip() for x in rows[-4:])):
        return None
    top = next((i for i in range(len(rows) - 1, -1, -1) if RULE.match(rows[i]) or ROOF.match(rows[i])), -1)
    block = rows[top + 1:]
    dash = [i for i, x in enumerate(block) if DASH.match(x)]
    width = len(rows[top]) if top >= 0 else len(block[dash[0]]) if dash else 0
    more = any(MORE.match(x) for x in block[-6:])
    out = {"width": width, "cut": top < 0 or more, "head": [], "body": [], "at": top + 1}
    if top >= 0 and ROOF.match(rows[top]):
        if not any(re.match(r"^\s*Ready to code\?", x) for x in block[:3]):
            return None                                 # меню, которое человек открыл сам
        edge = [i for i, x in enumerate(block) if EDGE.match(x)]
        if len(edge) < 2:
            return None
        body = block[edge[0] + 1:edge[1]]
        while body and not body[-1]:
            body.pop()
        ends = [x for x in body if x][:1] + [x for x in body if x][-1:]
        scrolled = any(ARROW.search(x) and width_of(x) >= width - 4 for x in ends)
        body = [ARROW.sub("", x).rstrip() if x in ends and width_of(x) >= width - 4 else x for x in body]
        return {**out, "type": "plan", "body": body, "tail": block[edge[-1] + 1:], "at": top + edge[-1] + 2,
                "cut": scrolled}
    if any(humanize.ASK_HEAD.match(x) for x in block[:7]) if top >= 0 else any(
            re.search(r"\d\. (?:\[.\] )?Type something else$", x) for x in block):
        return {**out, "type": "question", "tail": block, "cut": out["cut"] or any(SCROLL.match(x) for x in block)}
    if not dash:
        if top < 0 or _title(block, True) != "Tool use":            # инструмент без параметров: рамок нет вовсе
            return {**out, "type": "ask", "tail": block} if more else None
        about = next((i for i, x in enumerate(block) if ABOUT.match(x) or OPTION.match(x)), len(block))
        return {**out, "type": "ask", "head": [x for x in block[:about] if x], "tail": block[about:],
                "at": top + about + 1}
    a, b = dash[0], dash[-1]
    head, body = (block[:a], block[a + 1:b]) if a != b else ([], block[:b]) if top < 0 else (block[:1], block[1:b])
    return {**out, "type": "ask", "head": [x for x in head if x], "body": body, "tail": block[b + 1:],
            "at": top + b + 2}


def _title(head: list[str], whole: bool) -> str:
    """Заголовок просьбы — первый ряд под чертой. Черта не видна (``whole`` — нет) — верим только известному."""
    first = re.sub(r"\s{2,}ctrl\+x r\b.*$", "", next((x for x in head if x.strip()), "")).strip()
    return first if whole or TITLES.match(first) else ""


def _tool(name: str) -> str:
    """«uchebny — Mail Propose Send Tool: (MCP)» → «uchebny/mail_propose_send» — так карточка узнаёт сервис; имя сервера
    с пробелами оставляем словами."""
    m = TOOL.match(name)
    if not m:
        return name
    tool = m[2].strip().lower().replace(" ", "_")
    ok = re.match(r"^[\w.-]+$", m[1]) and re.match(r"^[\w.-]+$", tool)
    return f"{m[1]}/{tool}" if ok else f"{m[1]} — {m[2]}"


def field(key: str, value: str, **more) -> dict:
    known = FIELDS.get(key.lower()) if key else "ask"
    name = {"ru": key, "en": key} if not known else humanize.text(f"ask.field.{known}")
    return {"k": known or key, **name, "v": value, **more}


def own(key: str, value: str, **more) -> dict:
    return {"k": key, **humanize.text(f"ask.field.{key}"), "v": value, **more}


def _content(part: dict, title: str, question: str) -> tuple[str, str, list[dict]]:
    """(что именно, зачем, поля) просьбы — по её шапке и телу."""
    head, body, w = part["head"], part["body"], part["width"]
    rest = head[1:] if title else head
    name = " ".join(x.strip() for x in rest)
    if re.match(r"^(Bash|Shell|PowerShell) command$", title) or (
            not title and body and all(x.startswith(" │") for x in body)):
        quoted = all(x.startswith(" │") for x in body)
        return glue([x[3:] if quoted else x[1:] for x in body], w - 4, code=True), name, []
    asked = re.search(r"(?:edit to|create|overwrite|write to)\s+(.+?)\?$", question, re.I)
    if asked or title in (*EDITS, "Create file"):
        path, notes = "", []
        for i, x in enumerate(rest):                    # путь — первый ряд и его продолжения во всю ширину
            if i == 0 or (path and not notes and width_of(rest[i - 1]) >= w - 2):
                path += x.strip()
            else:
                notes.append(x.strip())
        new = title == "Create file" or (not title and "create" in question.lower())
        text = _numbered(body, w, diff=not new)
        fields = [own("act", " ".join(notes))] if notes else []
        if text is None:
            text, new = "\n".join(x[1:] for x in body).strip("\n"), True
        if text:
            fields.append(own("content", text) if new else own("diff", text, diff=True))
        return path or (asked[1] if asked else ""), "", fields
    if title == "Tool use" and rest and (m := re.match(r"^\s*│ Claude wants to search the web for: (.+)$", rest[0])):
        return m[1].strip(), "", []
    call = CALL.match(" ".join(x.strip() for x in body))
    if call and title in ("Read file", "Tool use", "Web Search", ""):
        return _value(call[2]), "", []
    fields = [field(k, v) for k, v in _args(body, w)]
    if title == "Fetch":
        url = next((f["v"] for f in fields if f["k"] == "url"), "")
        return url or name, "", [f for f in fields if f["k"] != "url"]
    if TOOL.match(name) or title == "Tool use" or any(ABOUT.match(x) for x in part["tail"]):
        return _tool(name), "", fields
    said = "\n".join([*(x.strip() for x in rest), *(x[1:] for x in body)]).strip("\n")      # незнакомый вид — как есть
    return "", "", [own("ask", said)] if said else []


def read(rows: list[str]) -> dict | None:
    """Просьба на экране → вопрос ``humanize.parse`` с полным текстом (см. начало файла); None — разбирать нечем.
    ``part`` в ответе — сами ряды просьбы: по ним узнают, что на экране всё ещё она."""
    part = split(rows)
    if not part:
        return None
    title, tail = _title(part["head"], not part["cut"]), part["tail"]
    cuts = [key for key, rx in CUTS if any(rx.search(x) for x in tail)]
    if part["type"] == "question":
        ask = humanize.parse(rows, target=True)
        if not ask or ask["kind"] not in ("question", "submit"):
            return None
        target, why, fields = None, "", []
    elif part["type"] == "plan":
        ask = humanize.parse(["Would you like to proceed?", *tail], target=True)
        text = glue([x[3:] if x.startswith("   ") else x for x in part["body"]], part["width"] - 6)
        target, why, fields = None, "", [own("plan", text)] if text else []
    else:
        first = next((i for i, x in enumerate(tail) if OPTION.match(x)), len(tail))
        above = [x.strip() for x in tail[:first] if x and not QUOTED.match(x) and not ABOUT.match(x)]
        while above and "?" not in above[-1]:
            above.pop()
        asked = max((i for i, x in enumerate(above) if x.startswith("Do you want to ")), default=max(0, len(above) - 1))
        question, notes = " ".join(above[asked:]), above[:asked]
        target, why, fields = _content(part, title, question)
        hint = "Web Search" if any("search the web for:" in x for x in part["head"]) else title
        if not hint and any(ABOUT.match(x) for x in tail):
            hint = "Tool use"
        if not hint and part["body"] and all(x.startswith(" │") for x in part["body"]):
            hint = "Bash command"
        ask = humanize.parse([hint, "", question, *tail[first:]], target=True)
        fields += [own("note", x) for x in notes if not any(rx.search(x) for _, rx in CUTS)]
    if not ask:
        return None
    if part["cut"]:
        cuts.insert(0, "window")
    return pack(ask, target, why, fields, cuts[0] if cuts else "")


def pack(ask: dict, target: str | None, why: str, fields: list[dict], cut: str = "") -> dict:
    """Вопрос с полным текстом: размер, пометка «показано не всё», отпечаток. Отпечаток не зависит от ширины окна
    (пробелы и переносы не считаются) и берётся до скрытия секретов."""
    raw = [(o["label_ru"], o["note_ru"]) if o.get("raw") else () for o in ask["options"]]     # варианты пишет модель
    said = [ask["kind"], ask["title_ru"], ask.get("said", ""), target or "", [(f["k"], f["v"]) for f in fields],
            [(o["key"], o["send"], *x) for o, x in zip(ask["options"], raw, strict=True)],
            *(ask[k] for k in ("header", "who") if ask.get("by") and ask.get(k))]    # второй такой же вопрос подряд
    what = re.sub(r"\s+", "", json.dumps(said, ensure_ascii=False).replace("\\n", ""))
    texts = [target or "", ask.get("said", ""), *(f["v"] for f in fields), *(t for x in raw for t in x)]
    out = {**ask, "sig": hashlib.sha256(what.encode()).hexdigest()[:12], "fields": fields,
           "size": sum(map(len, texts)) + (len(ask["title_ru"]) if ask["kind"] == "question" else 0)}
    out.pop("target", None)
    if target is not None:
        out["target"] = target
    if why:
        out["why"] = why
    if cut:
        out["cut"] = {"key": cut, **humanize.text(f"ask.cut.{cut}")}
    return out


def stamp(ask: dict) -> dict:
    """Вопрос, который целиком виден на экране (старый Claude Code, Antigravity): в отпечаток входит и то, что именно
    просят, — у двух команд подряд пункты одинаковые."""
    if ask.get("sub") or "fields" in ask or "target" not in ask:
        return ask
    what = json.dumps([ask["kind"], ask["target"], [o["send"] for o in ask["options"]]])
    return {**ask, "sig": hashlib.sha256(what.encode()).hexdigest()[:12]}


def _texts(ask: dict, change) -> dict:
    """Все тексты просьбы — через ``change``, в том порядке, в котором их читают."""
    out = dict(ask)
    if ask["kind"] == "question":
        out["title_ru"] = out["title_en"] = change(ask["title_ru"])
    if ask.get("said"):                                 # ``rev`` у сводки ответов — её же текст: отдаём отпечатком
        out["rev"] = hashlib.sha256(ask["said"].encode()).hexdigest()[:12]
    out.update({k: change(ask[k]) for k in ("why", "target", "said") if ask.get(k)})
    if "fields" in ask:
        out["fields"] = [{**f, "v": change(f["v"])} for f in ask["fields"]]
    return out


def public(ask: dict) -> dict:
    """Просьба для показа: секреты в тексте скрыты (``safecmd.public_text``); ``sig`` — от полного текста."""
    return _texts(ask, public_text)


SMALL = 200                                             # знаков: поле, которое не сокращаем


def short(ask: dict, limit: int) -> dict:
    """Начало просьбы — около ``limit`` знаков (опрос экрана, карточка в Telegram); остальное (``more``) — по просьбе
    человека. Короткие поля («Кому», «Тема») — целиком: пустое место на их месте читалось бы как «ничего нет»."""
    left, more = {True: limit, False: limit}, False

    def some(v: str) -> str:
        nonlocal more
        small = len(v) <= SMALL
        out, more = v[:left[small]], more or len(v) > left[small]
        left[small] -= len(out)
        return out + "…" if len(out) < len(v) else out

    out = _texts(ask, some)
    return {**out, "more": True} if more else out


# ---------- нажать пункт ----------
def choose(tmux, wid: str, target: str = "", n: str = "", go: bool = True, mark: str = "❯", same=None,
           wait: float = 1.5) -> list[str]:
    """Пункт меню: двигаем ❯ стрелками до строки с этим текстом (или номером ``n``) и жмём Enter; ``go=False`` — только
    выделить. Цифрой не выбираем — не всякое меню Claude её принимает. Выше меню бывают прошлые сообщения с «❯» и
    «1. …» — номер ищем снизу и только под просьбой, а выделение — ближайшее к пункту. ``same`` вызываем прямо перед
    Enter: на экране уже другая просьба — она бросит ошибку, и нажатия не будет. Окно держит тот, кто вызвал
    (``Pult.hold``)."""
    target = target.strip()[:200]
    for _ in range(30):
        lines = tmux.screen(wid, 60)
        part = split(lines) or {"at": 0, "tail": []}
        if n.isdigit():
            num = re.compile(rf"^\s*({mark}\s*)?{int(n)}\.\s")
            tgt = next((i for i in reversed(range(part["at"], len(lines))) if num.match(lines[i])), None)
            row = re.compile(rf"^\s*{mark}\s*(\d+\.\s|({'|'.join(humanize.GO)})\s*$)")   # «❯ Next» — тоже пункт
            sel = next((i for i in reversed(range(len(lines))) if row.match(lines[i])), None)
            if tgt is None and sel is not None and any(SCROLL.match(x) for x in part["tail"]):   # пункт прокручен
                now = re.search(r"(\d+)\.\s", lines[sel])
                tgt = len(lines) if now and int(now[1]) < int(n) else -1
        else:
            # точный текст пункта — снизу: меню внизу экрана, а слово («Continue») бывает и в переписке выше
            tgt = next((i for i in reversed(range(len(lines)))
                        if target and lines[i].replace("❯", "").strip() == target), None)
            if tgt is None:
                tgt = next((i for i, x in enumerate(lines) if target and target in x), None)
            if tgt is None and target:                  # узкое окно перенесло пункт на две строки
                tgt = next((i for i, x in enumerate(lines) if len(c := x.replace("❯", "").strip()) >= 6
                            and target.startswith(c)), None)
            marks = [i for i, x in enumerate(lines) if "❯" in x]
            sel = min(marks, key=lambda i: abs(i - tgt)) if marks and tgt is not None else None
        if (sel is None or tgt is None) and re.match(r"Yes, I trust", target, re.I) and \
                (keys := trust_keys("\n".join(lines))):   # «Да, доверяю» — как автоответ (25.11)
            for k in keys:
                tmux.keys(wid, k)
                time.sleep(0.1)
            time.sleep(wait)
            return tmux.screen(wid, 40)
        if sel is None or tgt is None:
            raise ValueError("пункт не найден на экране — обновите экран")
        if sel == tgt:
            if not go:
                return lines[-40:]
            if same:
                same()
            tmux.keys(wid, "Enter")
            time.sleep(wait)
            return tmux.screen(wid, 40)
        tmux.keys(wid, "Down" if tgt > sel else "Up")
        time.sleep(0.25)
    raise ValueError("не получилось выбрать этот пункт — выберите стрелками ↑ ↓ и ⏎")


# ---------- просьба, которая не поместилась на экран ----------
SIZES = ((400, 1000), (400, 6000))                      # колонки и ряды: вторая попытка — для правок в тысячи строк
GUARD = 3                                               # с: если пульт остановили, прежний размер вернёт сам tmux
WAIT, STEP, SETTLE = 2.2, 0.04, 0.6                     # с: ждём перерисовку; как часто смотрим; ждём обычный экран
AGAIN, AGAIN_MAX = 15.0, 600.0                          # с: в окне что-то сменилось, а просьба с виду та же
HISTORY = 3000                                          # рядов истории, если Claude Code рисует не на отдельном экране
TALL, SAME = "@pult_tall", "@pult_same"                 # метки окна: «сейчас высокое» и «с тех пор ничего не менялось»
WINDOW = re.compile(r"^@\d+$")
INFO = "\t".join(f"#{{{x}}}" for x in ("window_width", "window_height", "alternate_on", "window_panes",
                                       "window_activity", SAME, TALL))


def _look(tm, raw: str) -> dict | None:
    """Экран окна и его размеры одним снимком; None — окна нет. Просьбу уже читает другой процесс — ждём его."""
    until = time.monotonic() + GUARD + 1
    while True:
        info, _, screen = tm.run("display-message", "-p", "-t", raw, INFO, ";",
                                 "capture-pane", "-p", "-J", "-t", raw).partition("\n")
        got = info.split("\t")
        if len(got) != 7 or not got[0].isdigit():
            return None
        if not got[6] or time.monotonic() > until:
            break
        time.sleep(STEP)
    epoch, _, act = got[5].rpartition(" ")              # последним окно трогал пульт — для просьбы ничего не менялось
    return {"cols": int(got[0]), "high": int(got[1]), "alt": got[2] == "1", "one": got[3] == "1", "stuck": bool(got[6]),
            "epoch": epoch if epoch and act == got[4] else got[4], "rows": screen.split("\n")}


def _view(rows: list[str]) -> str:
    """Просьба на экране без выделения «❯» и подсказок под пунктами — чтобы узнать её после перерисовки."""
    part = split(rows)
    if not part:
        return ""
    tail = part["tail"]
    end = next((i for i in range(len(tail) - 1, -1, -1) if not tail[i] or MORE.match(tail[i])), len(tail))
    return "\n".join([str(part["width"]), *part["head"], *part["body"], *tail[:end + 1]]).replace("❯", " ")


def _grow(tm, raw: str, now: dict) -> tuple[list[str] | None, bool]:
    """Экран окна, пока оно высокое: (ряды, вся ли просьба видна). Размер возвращаем сразу, при любой ошибке."""
    own = tm.run("show-options", "-w", "-v", "-t", raw, "window-size").strip() == "manual"  # размер держит терминал
    back = ["resize-window", "-t", raw, "-x", str(now["cols"]), "-y", str(now["high"])]
    free = [] if own else [";", "set-option", "-w", "-u", "-t", raw, "window-size"]
    was, rows, whole = _view(now["rows"]), None, False
    try:
        for cols, high in SIZES:
            mark = f"{now['cols']}x{now['high']}:{int(own)}:{secrets.token_hex(4)}"
            undo = " ".join([*back, *free, ";", "set-option", "-w", "-u", "-t", raw, TALL])
            tm.run("set-option", "-w", "-t", raw, TALL, mark, ";",
                   "run-shell", "-b", "-d", str(GUARD), "-t", raw, "-C",
                   f"if-shell -F -t {raw} '##{{==:##{{{TALL}}},{mark}}}' '{undo}'", ";",
                   "resize-window", "-t", raw, "-x", str(cols), "-y", str(high))
            last, until = "", time.monotonic() + WAIT
            got = None
            while got is None and time.monotonic() < until:     # два одинаковых снимка новой ширины подряд
                time.sleep(STEP)
                seen = tm.run("capture-pane", "-p", "-J", "-t", raw).split("\n")
                part = split(seen)
                view = _view(seen) if part and part["width"] == cols else ""
                got, last = seen if view and view == last else None, view
            if got is None:
                break
            rows, whole = got, not split(got)["cut"]
            if whole:
                break
    finally:
        tm.run(*back, *free)
        until = time.monotonic() + SETTLE               # пока экран не станет прежним, читателей держим (``TALL``)
        while time.monotonic() < until:
            time.sleep(STEP)
            if _view(tm.run("capture-pane", "-p", "-J", "-t", raw).split("\n")) == was:
                break
        tm.run("set-option", "-w", "-F", "-t", raw, SAME, now["epoch"] + " #{window_activity}", ";",
               "set-option", "-w", "-u", "-t", raw, TALL)
    return rows, whole


def squeeze(s: str) -> str:
    return re.sub(r"\s+", "", s)


class Reader:
    """Просьба окна целиком, даже если на экране видно не всё. Помнит прочитанное: пока просьба та же, окно второй раз
    не трогает. Текст — только в памяти процесса."""

    def __init__(self, locks: Path):
        self.locks, self.seen = Path(locks), {}         # окно → {ask, looks, epoch, at, wait}

    def forget(self, wid: str) -> None:
        self.seen.pop(wid, None)

    def ask(self, tmux, wid: str, fresh: bool = False) -> dict | None:
        """Просьба на экране окна (``read``) или None. ``fresh`` — перед самым нажатием: прочитать заново."""
        tm, raw = termwin.resolve(tmux, wid)
        if not WINDOW.match(raw):
            return None
        for turn in (False, True):                      # сначала без очереди: просьба видна целиком или уже прочитана
            with self._turn(wid) if turn else contextlib.nullcontext(True) as mine:
                now = _look(tm, raw)
                part = split(now["rows"]) if now else None
                ask = read(now["rows"]) if part else None       # None — не видно и первого варианта: читаем высоким
                if not part or not (part["cut"] or (ask and (ask.get("cut") or {}).get("key") == "hidden")):
                    self.forget(wid)
                    return ask
                look = (ask["sig"] if ask else hashlib.sha256(_view(now["rows"]).encode()).hexdigest()[:12]) + next(
                    (x for x in reversed(now["rows"]) if MORE.match(x)), "").strip()
                if (not fresh or not mine) and self._known(wid, now, ask, look):
                    return self._live(self.seen[wid]["ask"], ask)
                if turn:
                    return self._read(tm, raw, wid, now, ask, look, fresh) if mine else (
                        None if fresh else self._stay(wid, now, ask, look)) or ask
        return None

    def _known(self, wid: str, now: dict, ask: dict | None, look: str) -> bool:
        """Просьба уже прочитана, и на экране всё ещё она."""
        old = self.seen.get(wid)
        if not old:
            return False
        same = look in old["looks"] or bool(ask and old["ask"] and ask["kind"] == "plan" and all(     # план прокрутили
            squeeze(f["v"]) in squeeze(g["v"]) for f, g in zip(ask["fields"], old["ask"]["fields"], strict=False)))
        return same and (now["epoch"] == old["epoch"] or time.monotonic() - old["at"] < old["wait"])

    @staticmethod
    def _live(full: dict | None, ask: dict | None) -> dict | None:
        """К полному тексту — то, что меняется на экране: выделенный пункт и отметки «✔»."""
        if not full or not ask:
            return full
        out = {**full, **({"selected": ask["selected"]} if "selected" in ask else {})}
        if "rev" in full and "rev" in ask:
            marks = {json.dumps(o["send"]): o["on"] for o in ask["options"] if "on" in o}
            out["options"] = [{**o, "on": marks.get(json.dumps(o["send"]), o["on"])} if "on" in o else o
                              for o in full["options"]]
            out["rev"] = "".join(str(int(o["on"])) for o in out["options"] if "on" in o)
        return out

    def _stay(self, wid: str, now: dict, ask: dict | None, look: str) -> dict | None:
        """Перечитать не вышло, а с виду на экране та же просьба: остаёмся при прочитанном тексте. Для показа этого
        хватит; перед самым нажатием (``fresh``) — нет: конец у двух длинных команд бывает одинаковым."""
        old = self.seen.get(wid)
        if not old or not old["ask"] or look not in old["looks"]:
            return None
        self.seen[wid] = {**old, "epoch": now["epoch"], "at": time.monotonic(), "wait": AGAIN}
        return self._live(old["ask"], ask)

    def _read(self, tm, raw: str, wid: str, now: dict, ask: dict | None, look: str, fresh: bool) -> dict | None:
        rows = None
        if not now["alt"]:                              # всё напечатанное есть в истории окна
            rows = tm.run("capture-pane", "-p", "-J", "-S", str(-HISTORY), "-t", raw).split("\n")
        elif now["one"] and not now["stuck"]:
            rows, _ = _grow(tm, raw, now)
        full = read(rows) if rows else None
        old = self.seen.get(wid)
        if not full or (ask and full["kind"] != ask["kind"]):    # не вышло
            if (not fresh or (old and old["epoch"] == now["epoch"])) and (stay := self._stay(wid, now, ask, look)):
                return stay
            if fresh:
                return ask
            full = ask
        again = bool(old and old["ask"] and full) and old["ask"]["sig"] == full["sig"]
        self.seen[wid] = {"ask": full, "looks": {look, *(old["looks"] if again else ())}, "epoch": now["epoch"],
                          "at": time.monotonic(), "wait": min(old["wait"] * 2, AGAIN_MAX) if again else AGAIN}
        return self._live(full, ask)

    @contextlib.contextmanager
    def _turn(self, wid: str):
        """Высоким окно делает кто-то один: замок — файл (бот и панель — разные процессы). False — не дождались."""
        self.locks.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.locks / ("tall-" + re.sub(r"[^\w@-]", "_", wid) + ".lock"), "a") as f:
            until, mine = time.monotonic() + 2 * GUARD, False
            while not mine and time.monotonic() < until:
                with contextlib.suppress(BlockingIOError):
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    mine = True
                if not mine:
                    time.sleep(STEP)
            yield mine
