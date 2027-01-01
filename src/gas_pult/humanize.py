"""Простой режим панели: английские экраны Claude Code → человеческий русский (и английский) с кнопками-чипами.

Словарь известных шаблонов (docs/SIMPLE-MODE.md): вопросы разрешений («Do you want to proceed?», правка, создание,
команда, веб-доступ, MCP), доверие к папке, план, вопросы агента (AskUserQuestion — тексты пишет сама модель, их
оставляем, а служебные пункты «Type something», «Other», «Submit», «Cancel» переводим), «Press Enter to continue»,
ошибки и фразы строки статуса. Тексты — не здесь, а в словарях панели ``web/i18n/ru.json`` и ``en.json`` (ключи
``ask.*``, ``opt.*``, ``err.*``, ``status.*``): один источник для панели и тестов.

Разбор экрана ``parse(lines)`` → ``{kind, known, title_ru, title_en, detail_ru, detail_en, options, sig}``; у пункта
``{key, label_ru, label_en, send, level, note_ru, note_en}``. ``send`` — что нажать через существующие ``/api/select``
и ``/api/key``: ``{"n": "1"}`` (пункт по номеру), ``{"text": …}`` (пункт без номера), ``{"key": "Enter"|"Escape"}``,
``{"show": "details"}`` (подсказка на экране, в окно ничего не уходит); ``compose: true`` — после нажатия поставить
курсор в поле ввода (ответить своими словами). ``level: 2`` — опасные пункты («больше не спрашивать», «разрешить все
правки»): панель прячет их во второй уровень с пояснением. Неизвестное — общая фраза «Агент спрашивает разрешение» и
чипы «Разрешить» / «Не разрешать» / «Показать подробности», без сырого текста.

Только стандартная библиотека.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
from importlib import resources

# Имена собственные, которые можно писать латиницей и в русском простом режиме (и самоназвание языка в
# переключателе). Тест «нет латиницы на экране» берёт белый список отсюда — одно место.
LATIN_OK = ("Claude", "Telegram", "Google", "Ozon", "WB", "Wildberries", "GigaChat", "YandexGPT", "ElevenLabs",
            "GASTECH", "iPhone", "Android", "OpenRouter", "DeepSeek", "GLM", "Notion", "Gmail", "Excel", "PDF",
            "HoReCa", "Face ID", "Яндекс ID", "English", "Lagoda", "LGD")      # латиницей — brand.NAME
# В английском — ни одной кириллической буквы, кроме самоназвания языка в переключателе.
CYRILLIC_OK = ("Русский",)

# ---------- признаки диалога ----------
BOX = re.compile(r"^[\s│┃|╭╮╰╯─━┌┐└┘]+|[\s│┃|╭╮╰╯─━┌┐└┘]+$")
HINT = r"(?:[^·\n]{1,40}·\s*)*"
FOOT = re.compile(r"^\s*" + HINT + r"(Enter to (confirm|select)|Esc to (cancel|close|exit|go back|decline)|"
                  r"↑/↓ to choose|↑/↓ (?:to )?navigate)", re.I)
# Меню и вопросы Claude Code узнаём по подсказке внизу («Enter to confirm/select», «Esc to …»). Нумерованная строка
# сама по себе — не признак: Claude Code показывает ваши прошлые сообщения с «❯», и «❯ 1. Сделай…» — это вы, не меню.
# Antigravity (agy): любой запрос (команда, правка, новый файл, вопрос) — строка «↑/↓ Navigate · …» над «esc to cancel»;
# сама «esc to cancel» есть и у рабочего экрана — по ней не узнаём. Образцы: tests/fixtures/agy_screens.
# Подсказка со строчной буквы («enter to confirm · esc to cancel») — меню Claude Code 2.1.349 (вопросы про аккаунт)
# Вопрос с вариантами и план в 2.1.358 (30.12): подсказка внизу у них та же, что у меню /theme, /export, /mcp («↑/↓ to
# navigate · enter to select · esc to cancel»), а меню человек открыл сам. Поэтому узнаём вопрос по шапке «Ask · …» или
# по пункту над подсказкой («Type something else», «Submit answers»), а план и свой ответ, который человек уже печатает,
# — по «ctrl+g to edit in …» (в узком окне подсказка на 2–3 строках). Без этого пульт не звал человека к вопросу, а на
# его сообщение закрывал вопрос клавишей Esc, как обычное меню. Длинный вопрос с длинными пояснениями в окно 80×24 не
# помещается ни шапкой, ни последним пунктом: у него над подсказкой стоит «↑ 8 more lines», у меню такой строки нет.
ASKED = (r"^[ ]{0,4}Ask(?: · \S[^\n]*|[ ]{2,}\S[^\n]*[ ]{2,}Submit)[ ]*\n[\s\S]*?· esc to \w+\s*$|"
         r"^\s*(?:❯\s*)?\d{1,2}\. (?:(?:\[[ ✔]\] )?Type something else|Submit answers\s*\n\s*(?:❯\s*)?2\. Cancel)\s*\n"
         r"(?:\s*(?:❯\s*)?(?:Next|Submit)\s*\n)?(?:\s*↑ \d+ more lines?\s*\n)?[^\n]*· esc to \w+\s*$|"
         r"^\s*↑ \d+ more lines?\s*\n[^\n]*· esc to \w+\s*$|"
         r"^[^\n]*\bctrl\+g to edit in\b[^\n]*(?:\n[^\n]*){0,3}?\besc\s+to\s+cancel\s*$")
DIALOG = re.compile(r"^\s*(Do you (want|trust)|Select model|Review your answers\s*$|↑/↓ Navigate\b|"
                    r"⚠ Approval Required\s*$|This session belongs to another account\s*$)|^\s*" + HINT +
                    r"(Enter to (confirm|select)|Esc to (cancel|close|go back)|"
                    r"(?:enter to confirm|↑/↓ to choose) · esc to \w+\s*$)|" + ASKED, re.M)
# Claude работает (из bot.py, 22.11: нужен panel/*); Antigravity — спиннер из точек Брайля («⣽  Generating...»)
BUSY = re.compile(r"esc to interrupt|^\s*[\u2800-\u28ff]\s+\S.*(?:\.\.\.|…)\s*$", re.I | re.M)
OPT = re.compile(r"^([❯>]\s*)?(\d{1,2})\.\s+(?:\[(?P<box>[ ✔✓x×])\]\s*)?(?P<text>.+?)$")   # «>» — у Antigravity
PLAIN_SEL = re.compile(r"^❯\s*(?!\d+\.)(\S.*)$")
SCROLLED = re.compile(r"^[↑↓] \d+ more$")
QUESTION = re.compile(r"\?\s*$")
CONTINUE = re.compile(r"Press Enter to continue", re.I)
# без подсказки внизу; «Review your answers» — сводка ответов Claude Code 2.1 без строки «Enter to …» (образец
# tests/fixtures/cc_screens/submit.txt, 22.11)
ASKS = re.compile(r"^(Do you (want|trust)|Would you like to proceed|Ready to submit|Review your answers$)", re.I)
TABS = re.compile(r"[☐☒✔✓]\s+\S")                       # шапка вопросов агента: «☐ Формат  ☐ Срок  ✔ Submit»
# Та же шапка в Claude Code 2.1.358: «Ask · Отчёт» (один вопрос) или «Ask  Формат ✔   Срок   Submit»; над ней — черта
# во всю ширину, в режиме плана между ними ещё «Planning: <файл>». Длинный вопрос идёт под шапкой строками «│ …».
ASK_HEAD = re.compile(r"^\s{0,4}Ask(?: · (\S.*?)|\s{2,}(\S.*?)\s{2,}Submit)\s*$", re.M)
RULE = re.compile(r"^─{20,}\s*$")
GO = ("Next", "Submit")                                 # строка без номера под вариантами с отметками: «дальше»
# Разговор начат под одним аккаунтом Claude, вход — под другим (Claude Code 2.1, образец cc_screens/account.txt).
# Выбран по умолчанию «Exit»: Enter и Esc закрывают Claude, поэтому «Разрешить / Не разрешать» сюда не годятся.
# Вопроса два: после «Copy to …» Claude Code просит подтвердить, что история станет доступна другому аккаунту
# (account_copy.txt), и там выбран «Go Back». На каждый отвечает человек своим нажатием — сам пульт не соглашается.
ACCOUNT = re.compile(r"^\s*This session belongs to another account\s*$", re.M)
ACCOUNT_COPY = re.compile(r"^\s*Copy this session to \S", re.M)
# «Copy to <почта> and continue» или «Copy to API key (ANTHROPIC_AUTH_TOKEN) and continue» (подписка → ключ)
ACCOUNT_OPTIONS = (("account-copy", re.compile(r"^(?:❯\s*)?(Copy to \S.*)$"), 1),
                   ("account-always", re.compile(r"^(?:❯\s*)?(Continue, and don['’]t ask again)\b"), 2),
                   ("account-exit", re.compile(r"^(?:❯\s*)?(Exit Claude Code)$"), 1))
ACCOUNT_COPY_OPTIONS = (("account-share", re.compile(r"^(?:❯\s*)?(Continue)$"), 1),
                        ("account-back", re.compile(r"^(?:❯\s*)?(Go Back)$", re.I), 1))


def account_ask(tail: list[str]) -> dict | None:
    """Вопросы про другой аккаунт → понятные кнопки; None — на экране другое. Пункт выбираем по его тексту (стрелками),
    адреса почты в подписи не выносим."""
    for kind, rx_head, rows in (("account-copy", ACCOUNT_COPY, ACCOUNT_COPY_OPTIONS),
                                ("account", ACCOUNT, ACCOUNT_OPTIONS)):
        head = next((i for i in range(len(tail) - 1, -1, -1) if rx_head.match(tail[i])), -1)
        if head < 0 or not any(FOOT.search(x) for x in tail[head:]):
            continue
        options = []
        for key, rx, level in rows:
            if found := next((m for x in tail[head:] if (m := rx.match(x))), None):
                lab, note = text(f"opt.{key}.label"), text(f"opt.{key}.note")
                options.append({"key": key, "label_ru": lab["ru"], "label_en": lab["en"],
                                "send": {"text": found.group(1)}, "level": level, "note_ru": note["ru"],
                                "note_en": note["en"]})
        if options:
            return _result(kind, options)
    return None


# ---------- субагент Antigravity просит разрешения ----------
# Блок над полем ввода (agy 1.5.32 и 1.6.6, образцы tests/fixtures/agy_screens/sub_*.txt): «self needs approval for
# Bash», сама просьба, внизу «ctrl+k approve · alt+j manage». Это не меню: поле ввода свободно, главному агенту можно
# писать — ``DIALOG`` здесь молчит, а субагент стоит, пока не ответят (17.12 два субагента простояли 37 минут: пульт
# показывал «работает»). Ответ — клавишами самой программы, ``Pult.agy_answer``. Длинная просьба не помещается в окно
# 80×24 и уходит за верх вместе с шапкой: кто и чего ждёт, тогда говорит ряд под полем ввода («● Agent(…) … Blocked»).
SUB_FOOT = re.compile(r"^[\s┃│]*ctrl\+k approve\b.*\balt\+j manage\s*$", re.I)
SUB_HEAD = re.compile(r"^\s*[┃│]\s*(\S.*?) needs approval for (\S.*?)\s*$")
SUB_KIND = {"bash": "bash", "edit": "edit", "write": "create", "create": "create", "read": "read", "fetch": "fetch",
            "webfetch": "fetch", "websearch": "search"}
SUB_BAR = re.compile(r"^\s*[┃│]\s?")
SUB_LINE = re.compile(r"^\s*─{5,}\s*$")
SUB_ROW = re.compile(r"^\s*●\s*Agent\((.+?)\) · .*?\bBlocked · (.+?) · \d[\dhms ]*$")
AGY_CARD = re.compile(r"^\s*↑/↓ navigate · / select · enter confirm · esc cancel\s*$")      # карточка субагента (alt+j)
# человек пишет свой ответ на вопрос («Write-in...»); «Submit All» — у последнего вопроса из нескольких
AGY_TYPING = re.compile(r"^\s*enter Submit(?: All)? · esc Back\s*$")
AGY_ANSWER = re.compile(r"^\s+Your answer:\s*$")


def subagent(screen: list[str] | str) -> dict | None:
    """Запрос субагента на экране: {who, tool, kind, target, said, cut, sig} или None. ``said`` — просьба, как она
    видна; ``cut`` — её начало за верхом экрана; ``sig`` — отпечаток: перед нажатием сверяем, что это всё ещё он."""
    lines = screen.splitlines() if isinstance(screen, str) else list(screen)
    foot = next((i for i in range(len(lines) - 1, -1, -1) if SUB_FOOT.match(lines[i])), -1)
    top = foot
    while top > 0 and SUB_BAR.match(lines[top - 1]):
        top -= 1
    if foot < 0 or top == foot:
        return None
    # шапка — над чертой; выше неё в блоке бывает только цитата из переписки (пустые ряды между ними не видны)
    head = next((i for i in range(top, foot) if SUB_HEAD.match(lines[i])
                 and SUB_LINE.match(SUB_BAR.sub("", lines[i + 1]))), -1)
    if head < 0 and top:
        return None                                      # блок начат на экране, а шапки нет — это не просьба
    if head >= 0:
        who, tool = SUB_HEAD.match(lines[head]).groups()
    else:
        rest = [m for x in lines[foot + 1:] if (m := SUB_ROW.match(x))]
        names, tools = {m[1] for m in rest}, {m[2] for m in rest}
        who, tool = "".join(names) if len(names) == 1 else "", "".join(tools) if len(tools) == 1 else ""
    said, tool = "", tool.strip()
    for x in lines[head + 2 if head >= 0 else top:foot]:
        if x := SUB_BAR.sub("", x).strip():             # перенос после дефиса пробела не съедает
            said += ("" if not said or re.search(r"\w-$", said) else " ") + x
    target = said
    if call := re.match(r"^●\s*[\w ]+\((.*)\)$", said, re.S):     # «● Bash(команда)» → команда (1.5.32)
        target = call[1]
    kind = SUB_KIND.get(tool.lower().replace(" ", ""), "mcp")
    if kind in ("edit", "create") and (file := re.match(r"^(?:Write|Edit|Create): (.+)$", said, re.S)):
        target = file[1]
    return {"who": who, "tool": tool, "kind": kind, "target": _whole(target), "said": said, "cut": top == 0,
            "sig": hashlib.sha256("\n".join([who, tool, target]).encode()).hexdigest()[:12]}


def chip(key: str, send: dict, level: int = 1) -> dict:
    """Пункт с подписью и пояснением из словаря (``opt.<key>``)."""
    lab, note = text(f"opt.{key}.label"), text(f"opt.{key}.note")
    return {"key": key, "label_ru": lab["ru"], "label_en": lab["en"], "send": send, "level": level,
            "note_ru": note["ru"], "note_en": note["en"]}


def sub_ask(screen: list[str] | str | dict, target: bool = False) -> dict | None:
    """Запрос субагента (экран или уже разобранный ``subagent``) — таким же вопросом, как остальные: «Да», «Нет»,
    подробности."""
    s = screen if isinstance(screen, dict) else subagent(screen)
    if not s:
        return None
    out = {**_result(s["kind"], [chip("yes", {"n": "1"}), chip("no", {"n": "2"})]), "sub": True, "sig": s["sig"]}
    if target:
        out["target"] = s["target"]
    return out


def agy_typing(screen: list[str] | str) -> str | None:
    """Свой ответ, который человек пишет в поле «Your answer:» под вопросом Antigravity; None — такого поля нет."""
    lines = [x.rstrip() for x in (screen.splitlines() if isinstance(screen, str) else screen) if x.strip()]
    if len(lines) < 3 or not AGY_TYPING.match(lines[-2]):
        return None
    at = next((i for i in range(len(lines) - 3, -1, -1) if AGY_ANSWER.match(lines[i])), -1)
    return " ".join(x.strip() for x in lines[at + 1:-2]) if at >= 0 else None


def agy_waits(screen: list[str] | str) -> bool:
    """Antigravity ждёт человека, а обычного меню («↑/↓ Navigate») на экране нет: просьба субагента, его карточка или
    поле своего ответа."""
    lines = [x for x in (screen.splitlines() if isinstance(screen, str) else screen) if x.strip()]
    if subagent(lines) or agy_typing(lines) is not None:
        return True
    return any(AGY_CARD.match(x) for x in lines[-3:]) and (
        "needs you" in lines[-1] or any("Approval Required" in x for x in lines))


def question(title: str, options: list[dict], header: str = "") -> dict:
    """Вопрос с вариантами, который разобрали не здесь (``askagents``): вид, заголовок и отметки — как у ``parse``."""
    out = _result("question", options, title=title)
    if header:
        out["header"] = header
    if marks := "".join(str(int(o["on"])) for o in options if "on" in o):
        out["rev"] = marks
    return out


# ---------- словарь шаблонов ----------
# Вопрос диалога: (kind, где искать: "q" — строка-вопрос, "ctx" — блок над пунктами, регулярка). Порядок важен.
DIALOGS: list[tuple[str, str, re.Pattern]] = [
    # меняет права всех будущих сессий Claude Code, а не этого чата — решает только владелец (``OWNER_ONLY``)
    ("automode", "ctx", re.compile(r"Make auto mode your default permission mode\?", re.I)),
    # подключённый репозиторий (``--add-dir``) при запуске: Esc здесь закрывает Claude Code, «нет» — только пунктом
    ("adddir", "ctx", re.compile(r"^Adding a new directory:", re.I | re.M)),
    # выход из Claude Code при фоновых задачах (2.1.350): сам пульт жмёт Esc — останавливать их решает человек
    ("exittasks", "ctx", re.compile(r"^Background work is running$", re.I | re.M)),
    ("trust", "ctx", re.compile(r"Do you trust the files in this folder\?|Is this a project you (created|trust)|"
                                r"Quick safety check|Yes, I trust this folder", re.I)),
    ("plan", "ctx", re.compile(r"Would you like to proceed\?.*|keep planning|auto-accept edits", re.I)),
    ("submit", "ctx", re.compile(r"Ready to submit your answers\?|Review your answers|Submit answers", re.I)),
    ("edit", "q", re.compile(r"^(?:Do you want to make this edit to .+|Accept this file edit)\?$", re.I)),
    ("create", "q", re.compile(r"^(?:Do you want to create .+|Allow creation of this file)\?$", re.I)),
    ("overwrite", "q", re.compile(r"^(?:Do you want to (?:overwrite|write to) .+|Allow overwriting this file)\?$",
                                  re.I)),
    ("fetch", "ctx", re.compile(r"Do you want to allow Claude to fetch this content\?|^Fetch$|"
                                r"Claude wants to fetch content", re.I | re.M)),
    ("search", "ctx", re.compile(r"^Web ?Search$", re.I | re.M)),
    ("fetch", "q", re.compile(r"^Allow access to this URL\?$", re.I)),      # Antigravity: «Browser action» (24.12)
    ("bash", "q", re.compile(r"^Run this command\?$", re.I)),
    ("mcp", "q", re.compile(r"^Allow calling this tool\?$", re.I)),         # Antigravity 1.6 (снимок владельца 24.12)
    ("bash", "ctx", re.compile(r"^(Bash|Shell|PowerShell) command$|^⚠ Approval Required\n> Bash$", re.I | re.M)),
    ("mcp", "ctx", re.compile(r"\(MCP\)|^Tool use$|mcp__|^Requesting permission for:$|^⚠ Approval Required$",
                              re.I | re.M)),
    ("read", "ctx", re.compile(r"^Read (file|files)$|allow reading from", re.I | re.M)),
    ("notebook", "ctx", re.compile(r"^Edit notebook$|Do you want to make this edit to .+\.ipynb", re.I | re.M)),
    ("proceed", "q", re.compile(r"^Do you want to proceed\?$", re.I)),
]

# Пункты: (key, регулярка по тексту пункта, уровень). Ключ → подписи opt.<key>.label / .note в словарях.
OPTIONS: list[tuple[str, re.Pattern, int]] = [
    ("automode-yes", re.compile(r"^Yes, set auto mode", re.I), 2),
    ("automode-no", re.compile(r"^No, keep manual mode", re.I), 1),
    ("yes", re.compile(r"^Yes(?:\.?|, (?:run command|accept this change|allow creation|"
                       r"allow(?: once| this| tool call| access)?|approve))$", re.I), 1),
    ("yes-proceed", re.compile(r"^Yes, (proceed|continue)\.?$", re.I), 1),
    ("trust-yes", re.compile(r"^Yes, I trust (this|the) folder", re.I), 1),
    ("adddir-yes", re.compile(r"^Yes, add it$", re.I), 1),
    ("adddir-no", re.compile(r"^No, start without it$", re.I), 1),
    ("exit-stop", re.compile(r"^Exit and stop tasks$", re.I), 2),
    ("exit-keep", re.compile(r"^Move to background and exit$", re.I), 1),
    ("exit-stay", re.compile(r"^Stay$", re.I), 1),
    ("yes-session", re.compile(r"^Yes, and (?:don['’]?t ask again (?:for )?this session|"
                               r"always allow in this conversation\b|"
                               r"always allow (?:tool|access to) .+ in this conversation\b)",
                               re.I), 2),
    ("yes-always", re.compile(r"^Yes, and (?:don['’]?t ask again|always allow (?:for commands\b|tool\b|"
                              r"access to '[^/']+'))", re.I), 2),
    ("yes-dir", re.compile(r"^Yes, and (?:always )?allow access to\b", re.I), 2),
    ("yes-auto", re.compile(r"^Yes, and (?:switch to|use) auto mode\b", re.I), 2),      # только этот чат, не настройка
    ("yes-domain", re.compile(r"^Yes, and always allow", re.I), 2),
    ("yes-all-edits", re.compile(r"^Yes, (?:allow all edits|and switch to accept edits)", re.I), 2),
    ("yes-read-dir", re.compile(r"^Yes, allow reading from", re.I), 2),
    ("plan-bypass", re.compile(r"^Yes, and bypass permissions", re.I), 2),
    ("plan-auto", re.compile(r"^Yes, and auto-accept edits", re.I), 2),
    ("plan-manual", re.compile(r"^Yes, (and )?manually approve edits", re.I), 1),
    ("plan-keep", re.compile(r"^No, keep planning", re.I), 1),
    ("plan-change", re.compile(r"^(?:Type here to tell|Tell) Claude what to change", re.I), 1),
    ("no-tell", re.compile(r"^No, and tell Claude what to do differently", re.I), 1),
    ("no-exit", re.compile(r"^No, exit", re.I), 1),
    ("no-session", re.compile(r"^No, and always deny (?:tool|access to) .+ in this conversation\b", re.I), 2),
    ("no-always", re.compile(r"^No, and always deny (?:tool|access to)\b", re.I), 2),
    ("no", re.compile(r"^No(?:\.?|, (?:cancel|reject this change|"
                      r"deny(?: creation| this| tool call| access)?))$", re.I), 1),
    ("submit", re.compile(r"^Submit( answers)?$", re.I), 1),
    ("next", re.compile(r"^Next$"), 1),
    ("cancel", re.compile(r"^Cancel$", re.I), 1),
    ("type", re.compile(r"^Type something(?: else)?\.?$", re.I), 1),
    ("other", re.compile(r"^Other$", re.I), 1),
    ("chat", re.compile(r"^Chat about this$", re.I), 1),
]
OWNER_ONLY = {"automode-yes"}
# Служебные пункты вопроса агента, которые значат «ответить своими словами»: Esc закрывает вопрос, курсор — в поле
# ввода (иначе пульт не примет текст, пока на экране вопрос).
COMPOSE = {"type", "other", "chat", "plan-change"}

# Ошибки и служебные строки Claude Code (журнал и экран) → err.<key>.
ERRORS: list[tuple[str, re.Pattern]] = [
    ("account", re.compile(r"session belongs to another account", re.I)),
    ("hold", re.compile(r"account is on hold|account_on_hold", re.I)),
    ("unpaid", re.compile(r"payment is past due|can['’]t use your Claude subscription|oauth_org_not_allowed", re.I)),
    ("model", re.compile(r"issue with the selected model|model_not_found", re.I)),
    ("credit", re.compile(r"Credit balance is too low", re.I)),
    # у поставщика закончились деньги: Z.ai — 429 с кодом 1113, DeepSeek — 402 (balance.py); раньше «limit» (429)
    ("balance", re.compile(r'"code"\s*:\s*"?1113\b|insufficient[ _](account[ _])?balance|API Error:\s*402\b|'
                           r"Payment Required", re.I)),
    ("limit", re.compile(r"usage limit reached|limit reached\b|hit your (?:[\w-]+ )?limit|rate[_ ]limit|"
                         r"API Error:\s*429|Request rejected \(429\)|Too many requests", re.I)),
    ("overloaded", re.compile(r"Overloaded|API Error:\s*5\d\d|overloaded_error|internal server error", re.I)),
    ("auth", re.compile(r"Invalid API key|Please run /login|(?:OAuth|Login|session)[\w ]* expired|API Error:\s*40[13]|"
                        r"authentication_error|Failed to authenticate|Not logged in", re.I)),
    ("network", re.compile(r"Connection (?:error|refused|lost|reset)|Request timed out|ECONNRE(?:SET|FUSED)|ETIMEDOUT|"
                           r"ENOTFOUND|fetch failed|socket hang up", re.I)),
    ("context", re.compile(r"Prompt is too long|Context low|Context left until auto-compact|"
                           r"context (window|length) exceeded", re.I)),
    ("interrupted", re.compile(r"Interrupted by user|Request interrupted|^\s*Interrupted\b", re.I | re.M)),
    ("request", re.compile(r"API Error:\s*4(?:00|04|13|22)\b", re.I)),
    ("api", re.compile(r"^\s*API Error\b", re.I | re.M)),
]
# Поле ``error`` записи-ошибки в журнале Claude Code — когда по тексту вид не узнали
ERROR_CODES = {"account_on_hold": "hold", "oauth_org_not_allowed": "unpaid", "authentication_failed": "auth",
               "model_not_found": "model", "rate_limit": "limit", "billing_error": "credit", "overloaded": "overloaded",
               "server_error": "overloaded", "invalid_request": "request"}

# Строка статуса: инструмент Claude Code → обобщённое действие (status.<key>): имена файлов и команды в простом
# режиме не показываем. Тот же список — в index.html (SIMPLE_TOOL), тест сверяет.
TOOLS = {"Read": "reads", "Grep": "reads", "Glob": "reads", "LS": "reads",
         "Edit": "edits", "MultiEdit": "edits", "Write": "writes", "NotebookEdit": "edits",
         "Bash": "acts", "PowerShell": "acts", "BashOutput": "acts", "KillShell": "acts", "Skill": "acts",
         "WebSearch": "web", "WebFetch": "web", "Task": "helper", "Agent": "helper",
         "TodoWrite": "plans", "TaskCreate": "plans", "TaskUpdate": "plans",
         "AskUserQuestion": "waiting", "ExitPlanMode": "waiting"}
PHASES = ("sent", "delivered", "started", "working", "thinking", "waiting", "done", "queued", "stuck", "idle",
          "stopped", "interrupted")


@functools.cache
def dictionary(lang: str) -> dict:
    """Словарь панели ``web/i18n/<lang>.json`` (ru или en)."""
    if lang not in ("ru", "en"):
        raise ValueError("язык — ru или en")
    return json.loads(resources.files("gas_pult").joinpath(f"web/i18n/{lang}.json").read_text(encoding="utf-8"))


def text(key: str) -> dict:
    """{ru, en} по ключу словаря (нет ключа — KeyError: тест ловит пропуски)."""
    return {"ru": dictionary("ru")[key], "en": dictionary("en")[key]}


def tidy(line: str) -> str:
    return BOX.sub("", line.replace(" ", " ")).strip()


def _options(lines: list[str], raw: list[str]) -> tuple[list[dict], int]:
    """Нумерованные пункты внизу экрана: последний блок 1…N. Между пунктами — их пояснения: строки с большим отступом,
    чем номер (``raw`` — те же строки с отступами), — сколько угодно, в Claude Code 2.1.358 это 3–4 ряда; прочие — до 3.
    Возвращает (пункты, индекс строки первого пункта) или ([], -1)."""
    last = next((i for i in range(len(lines) - 1, -1, -1) if OPT.match(lines[i])), -1)
    if last < 0:
        return [], -1
    num = re.search(r"\d", raw[last]).start()          # столбец номера: он общий у всех пунктов

    def row(m: re.Match, note: list[str]) -> dict:
        out = {"n": int(m.group(2)), "text": m["text"].strip(), "sel": bool(m.group(1)), "note": " ".join(note)}
        return {**out, "on": m["box"] != " "} if m["box"] else out

    found = [row(OPT.match(lines[last]), [])]
    first, gap, note = last, 0, []
    for i in range(last - 1, -1, -1):
        if found[0]["n"] == 1:
            break
        if len(raw[i]) - len(raw[i].lstrip()) > num + 1:    # пояснение: его «?» и «2. …» — не меню («+ 1» — ряд « 9.»)
            note.insert(0, lines[i])
            continue
        m = OPT.match(lines[i])
        if m and int(m.group(2)) == found[0]["n"] - 1:
            found.insert(0, row(m, [x for x in note if x]))
            first, gap, note = i, 0, []
            continue
        gap += 1
        if m or gap > 3 or QUESTION.search(lines[i]):
            return [], -1
    if found[0]["n"] != 1 or len(found) < 2:
        return [], -1
    return found, first


def _plain(lines: list[str], foot: int) -> tuple[list[dict], int]:
    """Меню без номеров (старый вид доверия к папке): строка с ❯ и соседние строки того же отступа."""
    sel = next((i for i in range(foot - 1, -1, -1) if PLAIN_SEL.match(lines[i])), -1)
    if sel < 0:
        return [], -1
    a = z = sel
    while a > 0 and lines[a - 1] and not QUESTION.search(lines[a - 1]) and len(lines[a - 1]) < 60:
        a -= 1
    while z < foot - 1 and lines[z + 1]:
        z += 1
    opts = [{"n": 0, "text": x.removeprefix("❯").strip(), "sel": x.startswith("❯")} for x in lines[a:z + 1]]
    opts = [o for o in opts if o["text"]]
    if any(SCROLLED.match(o["text"]) for o in opts):    # вопрос с длинными пояснениями прокручен: первых пунктов нет
        return [], -1
    return (opts, a) if len(opts) >= 2 else ([], -1)


def _option(o: dict, kind: str) -> dict | None:
    """Пункт меню → чип. Вопрос агента: незнакомый пункт — текст модели как есть; разрешение: незнакомый пункт
    «Yes…»/«No…» — общие слова, остальное не показываем (сырого английского в простом режиме нет)."""
    key, level = None, 1
    for k, rx, lv in OPTIONS:
        if rx.search(o["text"]):
            key, level = k, lv
            break
    send: dict = {"n": str(o["n"])} if o["n"] else {"text": o["text"]}
    if key in COMPOSE:
        send = {"key": "Escape", "compose": True}
    if key:
        lab, note = text(f"opt.{key}.label"), text(f"opt.{key}.note")
        return {"key": key, "label_ru": lab["ru"], "label_en": lab["en"], "send": send, "level": level,
                "note_ru": note["ru"], "note_en": note["en"]}
    if kind == "question":                               # текст и пояснение варианта пишет модель — как есть
        return {"key": f"q{o['n']}", "label_ru": o["text"], "label_en": o["text"], "send": send, "level": 1,
                "note_ru": o.get("note", ""), "note_en": o.get("note", ""), "raw": True,
                **({"on": o["on"]} if "on" in o else {})}
    if re.match(r"^Yes\b", o["text"], re.I):
        lab, note = text("opt.yes-other.label"), text("opt.yes-other.note")
        return {"key": "yes-other", "label_ru": lab["ru"], "label_en": lab["en"], "send": send, "level": 2,
                "note_ru": note["ru"], "note_en": note["en"]}
    if re.match(r"^No\b", o["text"], re.I):
        lab = text("opt.no.label")
        return {"key": "no-other", "label_ru": lab["ru"], "label_en": lab["en"], "send": send, "level": 1,
                "note_ru": "", "note_en": ""}
    return None


def _details_chip() -> dict:
    lab = text("opt.details.label")
    return {"key": "details", "label_ru": lab["ru"], "label_en": lab["en"], "send": {"show": "details"}, "level": 1,
            "note_ru": "", "note_en": ""}


TARGET_KINDS = ("bash", "edit", "create", "overwrite", "notebook", "fetch", "search", "mcp", "read")
WHOLE = 20_000                                           # знаков: на это отвечают «Да» — целиком (владелец 30.12)


def _whole(s: str) -> str:
    """Текст просьбы — как есть; длиннее ``WHOLE`` — с честным «…» в конце, а не молчаливым обрезком."""
    return s if len(s) <= WHOLE else s[:WHOLE].rstrip() + " …"


def _target(kind: str, above: list[str], q: str) -> str:
    """Что именно хочет сделать агент — для карточки инструмента в ленте (#258): команда, файл, адрес, инструмент MCP.
    Правка и создание — имя файла из вопроса или блок после заголовка Antigravity (Pending edit / Create file);
    остальное — все строки между заголовком диалога (или «Requesting permission for:») и вопросом."""
    asked = next((i for i in range(len(above) - 1, -1, -1) if QUESTION.search(above[i])), -1)    # сам вопрос: не цель

    def rows(head: int) -> list[str]:
        return [x for i, x in enumerate(above) if i > head and x and i != asked]

    if kind in ("edit", "create", "overwrite", "notebook"):
        m = re.search(r"(?:edit to|create|overwrite|write to)\s+(.+?)\?$", q, re.I)
        if m:
            return m.group(1).strip()
        head = next((i for i in range(len(above) - 1, -1, -1)
                     if re.match(r"^(?:Pending edit|Create file|Overwrite file)$", above[i], re.I)), -1)
        if head >= 0:
            return _whole("\n".join(x for x in rows(head) if not re.match(r"^shift\+tab\b", x, re.I)))
        return ""
    req = next((i for i in range(len(above) - 1, -1, -1) if re.match(r"^Requesting permission for:$", above[i], re.I)),
               -1)
    if req >= 0:
        return _whole("\n".join(rows(req)))
    if kind == "mcp" and re.match(r"^Allow calling this tool\?$", q, re.I):       # «MCP», черта, «сервер/инструмент»
        return next((x for x in reversed(above) if re.match(r"^[\w.-]+/[\w.-]+$", x)), "")
    if kind == "fetch" and re.match(r"^Allow access to this URL\?$", q, re.I):
        return next((x for x in reversed(above) if re.match(r"^\S+\.\S+$", x)), "")
    rx = next((r for k, w, r in DIALOGS if k == kind and w == "ctx"), None)
    head = next((i for i in range(len(above) - 1, -1, -1) if rx and rx.search(above[i])), -1)
    return _whole("\n".join(rows(head))) if head >= 0 else ""


def _result(kind: str, options: list[dict], known: bool = True, title: str | None = None) -> dict:
    t = text(f"ask.{kind}.title") if title is None else {"ru": title, "en": title}
    d = text(f"ask.{kind}.detail")
    if kind not in ("question", "submit", "continue") and not any(o["key"] == "details" for o in options):
        options = [*options, _details_chip()]
    sig = hashlib.md5(json.dumps([kind, t["ru"], [(o["key"], o["send"]) for o in options]],
                                 ensure_ascii=False).encode()).hexdigest()[:12]
    return {"kind": kind, "known": known, "title_ru": t["ru"], "title_en": t["en"], "detail_ru": d["ru"],
            "detail_en": d["en"], "options": options, "sig": sig}


AFFIRM = re.compile(r"^(Yes|Continue|Allow|Proceed|OK|Accept|Confirm|Approve|Trust|Run)\b", re.I)


def picked(ask: dict | None, n: str = "", key: str = "", text: str = "") -> str:
    """Ключ пункта, который нажмёт этот запрос: номер, текст пункта или Enter на выделенном (для ``OWNER_ONLY``)."""
    if not ask:
        return ""
    if key == "Enter":
        return str(ask.get("selected") or "")
    want = {"n": str(n)} if n else {"text": text}
    return next((o["key"] for o in ask["options"] if (o.get("send") or {}) == want), "")


def unknown(opts: list[dict] | None = None) -> dict:
    """Незнакомый диалог: «Агент спрашивает разрешение» и три чипа. «Разрешить» — первый пункт (обычно «Yes»),
    без пунктов — Enter; «Не разрешать» — Esc (в вопросах Claude Code это «нет»). В меню без номеров Enter жмёт
    выделенный пункт, а это бывает «Go Back» или «Exit»: «Разрешить» — только пункт, который звучит как согласие;
    нет такого — не гадаем и ведём человека на «Экран»."""
    allow: dict | None = {"n": "1"} if opts and opts[0]["n"] == 1 else {"key": "Enter"}
    if opts and not opts[0]["n"]:
        yes = next((o["text"] for o in opts if AFFIRM.match(o["text"])), "")
        allow = {"text": yes} if yes else None
    if not allow:
        return _result("choose", [_details_chip()], known=False)
    a, n = text("opt.allow.label"), text("opt.deny.label")
    return _result("unknown", [
        {"key": "allow", "label_ru": a["ru"], "label_en": a["en"], "send": allow, "level": 1, "note_ru": "",
         "note_en": ""},
        {"key": "deny", "label_ru": n["ru"], "label_en": n["en"], "send": {"key": "Escape"}, "level": 1,
         "note_ru": "", "note_en": ""},
        _details_chip()], known=False)


def _answers(above: list[str]) -> str:
    """Сводка ответов перед «Отправить»: «Формат: PDF» — в строке (2.1.358) или «● Формат?» и «→ PDF» (2.1.330)."""
    top = next((i for i in range(len(above) - 1, -1, -1)
                if ASK_HEAD.match(above[i]) or re.match(r"^Review your answers$", above[i], re.I)), -1)
    rows = [re.sub(r"\s{2,}", " ", x) for x in above[top + 1:] if x and not ASKS.match(x)] if top >= 0 else []
    return _whole("\n".join(rows).replace("\n→", " →"))


def _ask_top(raw: list[str]) -> int:
    """Строка шапки «Ask · …» (2.1.358) под последней чертой экрана; -1 — вопроса нового вида на экране нет. Черта выше
    шапки есть всегда, поэтому «Ask · …» в переписке или в тексте самого вопроса за шапку не примем."""
    rule = next((i for i in range(len(raw) - 1, -1, -1) if RULE.match(raw[i])), len(raw))
    return next((i for i in range(rule + 1, min(rule + 7, len(raw))) if ASK_HEAD.match(raw[i])), -1)


def _ask_text(above: list[str], raw: list[str]) -> tuple[str, str]:
    """Вопрос агента (AskUserQuestion) целиком: заголовки вкладок («☐ Раунд  ✔ Submit», «Ask · Раунд») и все строки
    между ними и пунктами — длинный вопрос переносится на несколько строк, а в конце бывает пояснение в скобках без «?»
    (владелец 24.11: «варианты ответа видно, а вопроса не видно»). Абзацы сохраняем. Шапка ушла за верх окна — видимый
    конец вопроса, с «…» в начале. Ничего нет — ("", ""). ``raw`` — те же строки, как на экране."""
    new = ASK_HEAD.match(raw[0]) if raw else None
    i = 0 if new else next((k for k in range(len(above) - 1, -1, -1)
                            if TABS.search(above[k]) and not raw[k].lstrip().startswith("│")), -1)
    if new:
        tabs = [new[1]] if new[1] else re.split(r"\s*✔\s*|\s{2,}", new[2])
    else:                                                                        # «← ☐ Отчёт ✔ Submit →»
        tabs = [t.strip(" ←→") for t in re.split(r"[☐☒✔✓]", above[i])] if i >= 0 else []
    cut = i < 0
    if cut:
        i = next((k for k in range(len(raw) - 1, -1, -1) if not raw[k].lstrip().startswith("│")), -1)
    head = ", ".join(t for t in tabs if t and t.lower() != "submit")
    rows = "\n".join(re.sub(r"^[─━]{5,}$", "", x.strip()) for x in above[i + 1:]).strip()
    body = "\n\n".join(" ".join(x.split("\n")) for x in re.split(r"\n{2,}", rows))
    return head, ("…" if cut and body else "") + _whole(body)


def parse(lines: list[str] | str, target: bool = False) -> dict | None:
    """Экран окна Claude Code → вопрос простыми словами или None (вопроса на экране нет). ``target`` — добавить, что
    именно хочет сделать агент (команда, файл): только для режима кода (#258); в простом режиме имён файлов нет."""
    raw = lines.splitlines() if isinstance(lines, str) else list(lines)
    top = _ask_top(raw)                              # вопрос с вариантами (2.1.358): только его блок, любой длины
    raw = raw[top:] if top >= 0 else raw[-45:]
    tail = [tidy(x) for x in raw]
    while tail and not tail[-1]:
        tail.pop()
    if not tail:
        return None
    if ask := account_ask(tail[-14:]):               # вопрос внизу экрана, не цитата из переписки выше
        return ask
    if ask := sub_ask(lines, target):                # субагент Antigravity ждёт разрешения (поле ввода свободно)
        return ask
    if any(CONTINUE.search(x) for x in tail[-4:]):
        lab = text("opt.continue.label")
        return _result("continue", [{"key": "continue", "label_ru": lab["ru"], "label_en": lab["en"],
                                     "send": {"key": "Enter"}, "level": 1, "note_ru": "", "note_en": ""}])
    foot = next((i for i in range(len(tail) - 1, max(-1, len(tail) - 8), -1) if FOOT.search(tail[i])), -1)
    opts, first = _options(tail, raw)
    has_q = any(ASKS.match(x) for x in tail[-25:])
    if not opts and foot >= 0:
        opts, first = _plain(tail, foot)
    if not opts or not (foot >= 0 or has_q):
        return None                                    # нумерованные строки без меню — это ваши сообщения
    since = 0 if top >= 0 else max(0, first - 25)
    above = tail[since:first]
    q = next((x for x in reversed(above) if QUESTION.search(x)), "")
    ctx = "\n".join(above)
    if any(re.match(r"^Submit answers$", o["text"], re.I) for o in opts):
        kind = "submit"
    elif top >= 0 or any(re.match(r"^Type something\b", o["text"], re.I) for o in opts):
        kind = "question"                                # слова вопроса пишет модель: по ним вид не угадываем
    else:
        kind = next((k for k, where, rx in DIALOGS if rx.search(q if where == "q" else ctx)), None)
    if kind == "plan" and not re.search(r"keep planning|auto-accept|manually approve|bypass", "\n".join(
            o["text"] for o in opts), re.I):
        kind = None
    if kind is None and (TABS.search(ctx) or any(re.match(r"^(Other|Chat about this)\b", o["text"], re.I)
                                                 for o in opts)):
        kind = "question"
    if kind is None:
        return unknown(opts)
    chips = [c for c in (_option(o, kind) for o in opts) if c]
    if kind != "question" and not any(c["level"] == 1 and not c["send"].get("show") for c in chips):
        return unknown(opts)
    if kind == "question":
        if any("on" in o for o in opts) and (go := next((x for x in tail[first:] if x.lstrip("❯ ") in GO), "")):
            chips.append(_option({"n": 0, "text": go.lstrip("❯ ")}, kind))      # отметили варианты — «Дальше»
        head, body = _ask_text(above, raw[since:first])
        if body or q:                                    # вопрос написала модель — оставляем как есть
            out = _result("question", chips, title=body or q)
            if head:
                out["header"] = head                     # заголовок вкладки: «Раунд» (☐ Раунд)
            if marks := "".join(str(int(c["on"])) for c in chips if "on" in c):
                out["rev"] = marks                       # вопрос тот же (``sig``), сменились отметки — перерисовать
            return out
    out = _result(kind, chips)
    if kind == "submit" and (said := _answers(above)):   # что именно отправляем — вместо общих слов
        out["said"] = out["rev"] = said
    if sel := next((o for o in opts if o["sel"]), None):
        out["selected"] = (_option(sel, kind) or {}).get("key", "")      # что сделает Enter
    if target and kind in TARGET_KINDS:                  # что именно: команда, файл, адрес (режим кода, #258)
        out["target"] = _target(kind, above, q)
    return out


# Ответ в журнале — это служебная строка Claude Code, а не текст агента, если начинается так (для переписки: обычный
# ответ агента про «rate limit» ошибкой не считаем).
ERROR_LINE = re.compile(r"^\s*(API Error|Credit balance|Claude AI usage limit|\d+-hour limit|You'?ve hit your|"
                        r"Invalid API key|OAuth token|\[?Request interrupted|Interrupted by user|Prompt is too long|"
                        r"Context low|Please run /login|Not logged in|Login expired|Failed to authenticate|"
                        r"Your account is on hold|Claude Code can['’]t use your|There['’]s an issue with the selected|"
                        r"This session belongs to another account)", re.I)


def error(message: str, strict: bool = False) -> dict | None:
    """Ошибка или служебная строка Claude Code → {key, ru, en}; не похоже на ошибку — None. ``strict`` — только
    короткая строка, которая начинается как служебная (ответы агента в переписке)."""
    s = str(message or "")[:600]
    if strict and (len(s) > 400 or not ERROR_LINE.match(s)):
        return None
    for key, rx in ERRORS:
        if rx.search(s):
            t = text(f"err.{key}")
            return {"key": key, "ru": t["ru"], "en": t["en"]}
    return None


def mark_errors(items: list[dict], raw: bool = True) -> list[dict]:
    """Ошибки Claude Code в ленте (реплика с пометкой ``error`` — из журнала, а не по тексту: ответ модели с примером
    ошибки остаётся ответом) → простые слова (``human``). Ниже уже есть ответ модели — «ответ задержался», без совета
    что-то делать: пульт справился сам (владелец 17.12: люди не должны разбираться в технике). ``raw`` — исходный текст
    ошибки оставить (владельцу); остальным он не уходит вовсе."""
    went_on = False
    for it in reversed(items):
        if it.get("role") != "assistant" or it.get("note"):
            continue
        h = error(it.get("text") or "") if it.get("error") else None
        if h:
            it["human"] = {"key": "healed", **text("err.healed")} if went_on else h
            if not raw:
                it["text"] = ""
        else:
            went_on = True                              # настоящий ответ модели после ошибки — чат продолжился
    return items


# Что человеку по ссылке не говорит ничего: команды сервера, пути, имена программ и файлов, строки чужих программ
TECH = re.compile(r"gas-pult |\btmux\b|\bsudo\b|systemctl|npm |codex login|\bagy |\bstderr\b|Traceback|Exception|Errno|"
                  r"\bexit (?:code|status)\b|config\.toml|\.(?:py|jsonl|sock)\b|терминал|\b[0-9a-f]{8}-[0-9a-f]{4}-|"
                  r"\bHTTP \d{3}\b|\bE(?:CONN\w+|NOTFOUND|TIMEDOUT|AI_AGAIN|PIPE|ACCES|NOENT|PERM)\b|"
                  r"(?:^|[\s«(\"'])/(?:home|srv|tmp|usr|etc|proc|run|var|opt)/", re.I)
CYRILLIC = re.compile(r"[а-яё]", re.I)


def public(message: str) -> str:
    """Текст отказа для человека по ссылке: понятный — как есть; с командой, путём или строкой чужой программы — общими
    словами и с тем, что делать. Подробности остаются владельцу (``webapp.H.dispatch`` — в журнал)."""
    s = str(message or "")
    return s if s and CYRILLIC.search(s) and not TECH.search(s) else text("err.plain")["ru"]


# Сторож агентов (``agent_watch``) говорит владельцу причину и команду; в чате по ссылке — то же простыми словами.
AGENT_SAYS = {"📡 связь": "back", "📡": "net", "🔑": "off", "⏳": "limit", "⛔": "off", "⚠️": "late"}


def agent_says(line: str) -> str:
    """Сообщение сторожа → строка для чата по ссылке; неизвестное (например «снова работает») — пусто: промолчать."""
    key = next((k for head, k in AGENT_SAYS.items() if line.startswith(head)), "")
    return text(f"err.agent.{key}")["ru"] if key else ""


def error_key(message: str, code: str = "") -> str:
    """Вид ошибки поставщика (``err.<вид>``, ``fail.<вид>``): по тексту; текст общий — по коду записи журнала."""
    s = str(message or "")[:600]
    key = next((k for k, rx in ERRORS if rx.search(s)), "api")
    return key if key != "api" else ERROR_CODES.get(str(code or ""), "api")


def status_key(phase: str, tool: str = "") -> str:
    """Фаза строки статуса и инструмент → ключ ``status.*`` словаря (без имён файлов и команд)."""
    if phase == "working":
        if tool.startswith("mcp__"):
            return "status.service"
        return "status." + TOOLS.get(tool, "works")
    return "status." + (phase if phase in PHASES else "idle")


def templates_count() -> dict:
    """Сколько шаблонов в словаре (для документации и PR): диалоги — DIALOGS и ещё «вопрос агента», «нажмите
    Enter», «неизвестное»; пункты — OPTIONS и общие «Да (другой)», «Нет (другой)», «Разрешить», «Не разрешать»,
    «Показать подробности», «Продолжить»."""
    return {"dialogs": len(DIALOGS) + 3, "options": len(OPTIONS) + 6, "errors": len(ERRORS),
            "tools": len(TOOLS)}


# ---------- демо панели (?demo&simple=1): готовый разбор тех же экранов ----------
DEMO_SCREENS = {
    "bash": ["● Bash(npm test)", "  ⎿  24 passed", "", " Bash command", "   rm -rf dist && npm run build",
             "   Remove dist and rebuild", "", " Do you want to proceed?", " ❯ 1. Yes",
             "   2. Yes, and don't ask again for rm commands in /home/u/projects/icon",
             "   3. No, and tell Claude what to do differently (esc)"],
    "edit": [" Edit file", " report.md", "  12 - Выручка: 120", "  12 + Выручка: 128", "",
             " Do you want to make this edit to report.md?", " ❯ 1. Yes",
             "   2. Yes, allow all edits during this session (shift+tab)",
             "   3. No, and tell Claude what to do differently (esc)"],
    "question": ["←  ☐ Отчёт  ✔ Submit  →", "", "Какой отчёт прислать утром?", "", "❯ 1. Короткий — три цифры",
                 "     Выручка, машины, средний чек", "  2. Подробный — по каждой мойке", "  3. Type something.",
                 "", "Enter to select · Tab/Arrow keys to navigate · Esc to cancel"],
    "unknown": [" Something new", "", " Allow the experimental thing?", " ❯ 1. Sure", "   2. Nope", "",
                " Enter to confirm · Esc to cancel"],
}


def demo_json() -> str:
    """Одна строка для index.html: ``const SIMPLE_DEMO = {…};`` — разбор демо-экранов (тест сверяет)."""
    return json.dumps({k: parse(v) for k, v in DEMO_SCREENS.items()}, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":       # python -m gas_pult.humanize — обновить демо-разбор в index.html после правки словаря
    from pathlib import Path
    page = Path(__file__).with_name("web") / "index.html"
    src = page.read_text(encoding="utf-8")
    new, n = re.subn(r"^const SIMPLE_DEMO = .*;$", lambda _: f"const SIMPLE_DEMO = {demo_json()};", src, flags=re.M)
    if n != 1:
        raise SystemExit("в index.html нет строки const SIMPLE_DEMO = …;")
    page.write_text(new, encoding="utf-8")
    print(f"демо простого режима обновлено: {', '.join(DEMO_SCREENS)} → {page}")
