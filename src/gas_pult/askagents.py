"""Просьбы Antigravity и Codex целиком — до «Да» (владелец 30.12: «если предлагается что-то подтвердить, нужно иметь
возможность его полностью прочитать»).

В окне 80×24 они видны не полностью. Antigravity сворачивает команду из нескольких строк («⋯ (9 lines hidden)»), а у
инструмента (письмо, сообщение) пишет только имя: ни получателя, ни текста. Codex прячет хвост команды за
«[… 68 lines] ^a view all», а правку — за «+ Show details». Зато обе программы записывают вызов в журнал разговора ДО
ответа человека. Полный текст берём оттуда — и только если он сходится с тем, что видно на экране. Не сошёлся —
показываем видимое и честно пишем, что это не всё.

Меню узнаём по точным словам программы: в его пунктах бывает начало чужой команды («Yes, and always allow … '…'»), и оно
не должно подделать ни номер, ни подпись кнопки. Команда из коротких строк так выталкивает за верх окна и себя, и сам
вопрос — тогда узнаём её по этому началу (``_begins``). Проверено 30.12.2026 на Antigravity CLI 1.6.6 и codex-cli
0.167.0. Только стандартная библиотека.
"""

from __future__ import annotations

import contextlib
import difflib
import json
import re
import threading
from pathlib import Path

from gas_pult import humanize
from gas_pult.askfull import field, own, pack, squeeze
from gas_pult.codex_approve import ALL, FOOTER, TITLE
from gas_pult.codex_approve import width as width_of

_lock = threading.Lock()
_calls: dict[str, tuple] = {}                           # что прочитали и откуда → (размер и время журнала, итог)

ITEM = re.compile(r"^(?:[>❯]| ) (\d)\. (.+)$")
NAVIGATE = re.compile(r"^\s*↑/↓ Navigate\b")            # последние два ряда просьбы Antigravity
CANCEL = re.compile(r"^\s*esc to cancel\b")
HIDDEN = re.compile(r"^\s*(?:⋯ \(\d+ lines? hidden\)|… \d+ more lines? \(f for full diff\))$")
DIFF = re.compile(r"^ *\d+ {2}([+-]) {2}(.*)$")
COUNT = re.compile(r" {2}[+-]\d+(?: [+-]\d+)*$")        # в широком окне за путём файла: «  +2 -2»
_TOOL = ("{0}, and always {1} tool '…' in this conversation", "{0}, and always {1} tool '…' (Persist to settings.json)")
_SITE = tuple(x.replace("tool", "access to") for x in _TOOL)
# Вопрос Antigravity → (заголовок над ним, пункты меню). «…» — чужой текст: начало команды, имя инструмента, адрес.
AGY = {
    "Run this command?": ("Command", (
        "Yes, run command", "Yes, and always allow in this conversation for commands that start with '…'",
        "Yes, and always allow for commands that start with '…' (Persist to settings.json)", "No, cancel")),
    "Allow creation of this file?": ("Create file", ("Yes, allow creation", "No, deny creation")),
    "Accept this file edit?": ("Pending edit", ("Yes, accept this change", "No, reject this change")),
    "Allow calling this tool?": ("MCP", (
        "Yes, allow tool call", *(x.format("Yes", "allow") for x in _TOOL),
        "No, deny tool call", *(x.format("No", "deny") for x in _TOOL))),
    "Allow access to this URL?": ("Browser action", (
        "Yes, allow access", *(x.format("Yes", "allow") for x in _SITE),
        "No, deny access", *(x.format("No", "deny") for x in _SITE))),
}


RUN = "Run this command?"
THIRD = ["3.", "Yes,", "and", "always", "allow", "for", "commands", "that", "start", "with", "'"]
PERSIST = re.compile(r"'\s+\(Persist\s+to\s+settings\.json\)$")
DOTS = re.compile(r"\ufffd*\.\.\.$")                    # обрыв; посреди буквы программа рисует ещё и «\ufffd»


# ---------- журнал ----------
def _back(f: Path):
    """Записи журнала с конца к началу: просьба — в последних, а сам журнал бывает большим."""
    with f.open("rb") as fh:
        pos, rest = fh.seek(0, 2), b""
        while pos > 0:
            step = min(1 << 18, pos)
            pos -= step
            fh.seek(pos)
            rows = (fh.read(step) + rest).split(b"\n")
            rest = rows.pop(0) if pos else b""          # начало строки — в предыдущем куске
            for x in reversed(rows):
                with contextlib.suppress(ValueError):   # пустая или ещё не дописанная строка
                    e = json.loads(x)
                    if isinstance(e, dict):
                        yield e


def _waiting(f: Path, read) -> list:
    """``read(записи с конца)`` — вызовы, на которые ещё нет ответа. Экран спрашивают каждую секунду — журнал читаем,
    только когда он изменился."""
    name = f"{read.__name__} {f}"
    try:
        st = f.stat()
        key = (st.st_ino, st.st_size, st.st_mtime_ns)
        with _lock:
            if (c := _calls.get(name)) and c[0] == key:
                return c[1]
        out = read(_back(f))
    except OSError:
        return []
    with _lock:
        _calls.pop(name, None)
        _calls[name] = (key, out)
        while len(_calls) > 256:
            _calls.pop(next(iter(_calls)))
    return out


def agy_calls(rows) -> list[dict]:
    """Последний ответ модели Antigravity — его вызовы без результата. Результаты журнал пишет по порядку вызовов
    (30.12: 1 390 ответов с несколькими вызовами, все — подряд), поэтому сделанные — всегда первые."""
    done = 0
    for e in rows:
        if e.get("type") == "GENERIC":
            done += 1
        elif e.get("type") == "PLANNER_RESPONSE":
            calls = [c for c in e.get("tool_calls") or [] if isinstance(c, dict)][done:]
            return [{**c, "cut": True} for c in calls] if e.get("truncated_fields") else calls
        elif e.get("type") == "USER_INPUT":
            break
    return []


def _plain(v) -> str:
    if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
        return ", ".join(v)
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, indent=2)


def _args(call: dict) -> dict:
    """Параметры вызова; до версии 1.6 каждая строка лежала в журнале ещё раз в кавычках JSON."""
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    texts = [v for v in args.values() if isinstance(v, str)]
    if texts and all(len(v) > 1 and v[0] == v[-1] == '"' for v in texts):
        with contextlib.suppress(ValueError):
            return {k: json.loads(v) if isinstance(v, str) else v for k, v in args.items()}
    return args


def _changes(old: str, new: str) -> str:
    """Правка построчно: «-» — было, «+» — стало."""
    a, b = old.split("\n") if old else [], new.split("\n") if new else []
    if len(a) * len(b) > 4_000_000:                     # тысячи строк: сравнивать долго — сначала прежнее, потом новое
        return "\n".join([*("-" + x for x in a), *("+" + x for x in b)])
    out: list[str] = []
    for op, i, j, k, n in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        out += [" " + x for x in a[i:j]] if op == "equal" else ["-" + x for x in a[i:j]] + ["+" + x for x in b[k:n]]
    return "\n".join(out)


def _what(call: dict) -> dict:
    """Вызов Antigravity — тем, что показывают человеку: {kind, target, why, fields}; ``was`` и ``now`` — текст правки
    до и после."""
    a = _args(call)
    out = {"kind": "", "target": "", "why": "", "fields": [], "cut": bool(call.get("cut"))}
    path = next((a[k] for k in ("Path", "TargetFile", "AbsolutePath") if isinstance(a.get(k), str)), "")
    if "CommandLine" in a:
        extra = [own("sandbox", f"BypassSandbox: {_plain(a['BypassSandbox'])}")] if a.get("BypassSandbox") else []
        return {**out, "kind": "bash", "target": _plain(a["CommandLine"]), "why": _plain(a.get("toolSummary") or ""),
                "fields": extra}
    if a.get("ToolName"):
        given = a.get("Arguments")
        with contextlib.suppress(TypeError, ValueError):
            given = json.loads(given)
        rows = given.items() if isinstance(given, dict) else [("", given)] if given else []
        return {**out, "kind": "mcp", "target": f"{a.get('ServerName') or ''}/{a['ToolName']}",
                "fields": [field(k, _plain(v)) for k, v in rows]}
    if path and "Content" in a:
        text = _plain(a["Content"])
        over = [own("over", path)] if a.get("Overwrite") else []       # на экране это «Create file», как у нового
        return {**out, "kind": "file", "target": path, "was": "", "now": text,
                "fields": [*over, own("append" if a.get("Append") else "content", text)]}
    if path and ("Edits" in a or "Replacement" in a):
        edits = [e for e in a["Edits"] if isinstance(e, dict)] if isinstance(a.get("Edits"), list) else [a]
        pairs = [(_plain(e.get("Target") or ""), _plain(e.get("Replacement") or "")) for e in edits]
        return {**out, "kind": "file", "target": path, "was": "\n".join(x for x, _ in pairs),
                "now": "\n".join(x for _, x in pairs),
                "fields": [own("diff", "\n ···\n".join(_changes(*x) for x in pairs), diff=True)]}
    return {**out, "kind": "fetch" if a.get("Url") else "", "target": _plain(a.get("Url") or path),
            "fields": [field(k, _plain(v)) for k, v in a.items() if k not in ("Url", "toolSummary") and v != path]}


# ---------- экран Antigravity ----------
def _menu(rows: list[str], want: tuple[str, ...]) -> int | None:
    """Под вопросом — ровно меню программы: все пункты по порядку и её словами. Чужой текст («…») занимает и следующие
    ряды, и в нём бывает что угодно, даже «3. …». Ответ — выделенный пункт (0 — ни один); None — это другое меню."""
    got: list[str] = []
    sel = 0
    for x in rows:
        if not x.strip():
            continue
        m, n = ITEM.match(x), len(got)
        stem = want[n].partition("…")[0] if n < len(want) else ""
        if m and int(m[1]) == n + 1 and stem and (
                m[2] == want[n] or (stem != want[n] and (m[2].startswith(stem) or stem.startswith(m[2])))):
            got.append(m[2])
            sel = n + 1 if x[0] != " " else sel
        elif not n or "…" not in want[n - 1]:
            return None
        else:
            got[-1] += x
    ends = [squeeze(w).partition("…") for w in want]
    return sel if len(got) == len(want) and all(
        squeeze(g).startswith(a) and squeeze(g).endswith(b) for g, (a, _, b) in zip(got, ends, strict=True)) else None


def _begins(rows: list[str]) -> tuple[str, bool] | None:
    """Начало команды — из пункта меню «3. … for commands that start with '…' (Persist to settings.json)»: первые 80
    знаков со всеми переносами. False — сам пункт выше окна, и виден только конец. None — это не тот пункт."""
    text = "\n".join(rows)
    if not (end := PERSIST.search(text)):
        return None
    text = text[:end.start()]
    for i in range(len(THIRD)):                         # пункт начинается выше окна — от его слов остались последние
        words = r"\s+".join(map(re.escape, THIRD[i:]))
        if hit := re.match(r"\s*" + words, text) if i else next(reversed(list(re.finditer(words, text))), None):
            return text[hit.end():], not i
    return text, False


def agy_split(rows: list[str]) -> dict | None:
    """Просьба Antigravity внизу экрана: {title, question, menu, sel, target, seen, marks, cut, open, lost} — или None.
    ``lost`` — просьба выше окна: название, сама команда или путь, а то и вопрос ушли за верхний край. Команду тогда
    узнаём по её началу в пункте меню (``begins``), файл — по видимым строкам."""
    rows = [x.rstrip() for x in rows if x.strip()]
    if len(rows) < 5 or not (NAVIGATE.match(rows[-2]) and CANCEL.match(rows[-1])):
        return None
    # вопрос — самый нижний, под которым сходится всё меню: похожий ряд внутри команды стоит выше настоящего
    ask, sel = next(((i, n) for i in range(len(rows) - 3, -1, -1)
                     if rows[i] in AGY and (n := _menu(rows[i + 1:-2], AGY[rows[i]][1])) is not None), (-1, 0))
    if ask < 0 and (RUN in rows or not (m := ITEM.match(rows[-3])) or m.groups() != ("4", AGY[RUN][1][3])):
        return None
    question = rows[ask] if ask >= 0 else RUN           # вопроса не видно: всё окно заняли пункты с началом команды
    title, menu = AGY[question]
    top = next((i for i in range(ask - 1) if rows[i] == title and humanize.RULE.match(rows[i + 1])), -1)
    lost = top < 0
    begins = _begins(rows[ask + 1:-3]) if lost and title == "Command" else None
    if lost and (title in ("MCP", "Browser action") or (title == "Command" and not begins)
                 or any(humanize.RULE.match(x) for x in rows[1:max(ask, 0)])):
        return None                                     # черта на месте, а название над ней незнакомое
    width, body = max(map(width_of, rows)) if lost else len(rows[top + 1]), rows[0 if lost else top + 2:max(ask, 0)]
    if lost and body and humanize.RULE.match(body[0]):
        body = body[1:]
    out = {"title": title, "question": question, "menu": menu, "sel": sel, "target": "", "marks": [],
           "cut": lost or any(HIDDEN.match(x) for x in body), "open": lost, "lost": lost}
    body = [x for x in body if not HIDDEN.match(x)]
    if begins:
        return {**out, "target": begins[0].replace("\ufffd", ""), "seen": squeeze(DOTS.sub("", begins[0])),
                "whole": begins[1]}
    if title == "Command":
        body = body[1:] if body and body[0].strip() == "Requesting permission for:" else body
        text = ""
        for i, x in enumerate(body):                    # свои строки команды — с отступом 3, перенос — без отступа
            wrap = "" if width_of(body[i - 1]) >= width - 6 else " "
            text += x[3:] if not i else "\n" + x[3:] if x.startswith("   ") else wrap + x
        ends = DOTS.search(text)                        # команда может и сама кончаться на «...» — решит журнал
        out.update(target=text.replace("\ufffd", "") if ends else text, open=bool(ends) or out["cut"],
                   seen=squeeze(text[:ends.start()] if ends else text))
        return {**out, "cut": out["open"]}
    if title in ("Create file", "Overwrite file", "Pending edit"):
        for x in body:
            if m := DIFF.match(x):
                out["marks"].append((m[1], m[2]))
            elif out["marks"] and x.startswith("      "):
                out["marks"].append((out["marks"][-1][0], x.strip()))
            elif not out["marks"] and x[:1] != " ":
                out["open"] = lost or width_of(x) >= width               # путь обрезан по краю окна
                out["target"] += COUNT.sub("", x)
        return {**out, "seen": squeeze(out["target"]), "cut": out["cut"] or out["open"]}
    out["target"] = " ".join(x.strip() for x in body)
    return {**out, "seen": squeeze(out["target"]), "cut": True}      # инструмент и адрес: что передаст, на экране нет


def _fits(part: dict, what: dict) -> bool:
    """Тот ли это вызов: всё, что видно на экране, есть и в нём (пробелы не считаем — их меняет перенос строк)."""
    want, kind = squeeze(what["target"]), part["title"]
    if part["lost"] and not part["marks"] and len(part["seen"]) < 8:
        return False                                    # по паре видимых знаков просьбу не узнать
    if kind == "Command":
        return what["kind"] == "bash" and (part["seen"] in want if not part.get("whole", True) else
                                           want.startswith(part["seen"]) if part["open"] else want == part["seen"])
    if kind == "MCP":
        return what["kind"] == "mcp" and want == part["seen"]
    if kind == "Browser action":
        return what["kind"] == "fetch" and part["seen"] in want
    if what["kind"] != "file" or not (want.startswith(part["seen"]) if part["open"] else want == part["seen"]):
        return False
    text = {"-": squeeze(what["was"]), "+": squeeze(what["now"])}
    return all(squeeze(x) in text[sign] for sign, x in part["marks"])


def _flat(what: dict) -> str:
    return "\n".join([what["target"], *(f"{f['ru']}: {f['v']}" for f in what["fields"])])


def _told(ask: dict, target: str, found: list[dict]) -> dict | None:
    """Просьба с полным текстом из журнала; ``target`` — как её зовут на экране. None — такого вызова в журнале нет."""
    one = [w for i, w in enumerate(found) if w not in found[:i]]
    if len(one) > 1:                                    # какой из них сейчас на экране, не видно: показываем все
        name = humanize.text("ask.field.one")
        every = [{"k": "one", **{x: t.format(i=i, n=len(one)) for x, t in name.items()}, "v": _flat(w)}
                 for i, w in enumerate(one, 1)]
        return pack(ask, target, "", every, "several")
    return next((pack(ask, w["target"], w["why"], w["fields"], "hidden" if w["cut"] else "") for w in one), None)


def agy(rows: list[str], log: Path | None) -> dict | None:
    """Просьба Antigravity на экране — вопросом ``humanize.parse`` с полным текстом из журнала разговора ``log``. None —
    просьбы нет или вид незнакомый (его разберёт ``humanize.parse``, как раньше)."""
    part = agy_split(rows)
    if not part:
        return None
    menu = [f"{'>' if i == part['sel'] else ' '} {i}. {x.replace('…', 'x')}" for i, x in enumerate(part["menu"], 1)]
    ask = humanize.parse([part["title"], "", part["question"], *menu, "", "  ↑/↓ Navigate", "esc to cancel"], True)
    ask = ask and {**ask, "by": "antigravity"}
    calls = _waiting(log.with_name("transcript_full.jsonl"), agy_calls) if log else []
    if not ask or (full := _told(ask, part["target"], [w for c in calls if _fits(part, w := _what(c))])):
        return full if ask else None
    edit = part["title"] == "Pending edit"
    marks = "\n".join((sign if edit else "") + x for sign, x in part["marks"])
    seen = [own("diff", marks, diff=True) if edit else own("content", marks)] if marks else []
    # журнал есть, а такого вызова в нём нет — на экране может быть не та просьба: честно говорим «не всё»
    return pack(ask, part["target"], "", seen, "hidden" if part["cut"] or calls else "")


# ---------- помощник Antigravity ----------
# Помощник (субагент) просит разрешения в блоке над полем ввода; у файла там только путь, у длинной просьбы — только
# конец. Свой журнал есть у каждого помощника, а его адрес — в журнале того, кто помощника запустил.
KID = re.compile(r'"conversationId":\s*"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})"')
CARD_ID = re.compile(r"^\s*ID: ([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\s*$")
CALLED = re.compile(r"^●\s*([\w.-]+/[\w.-]+)\((\{.*\})\)$", re.S)
ALONE = re.compile(r"\b1 subagent\b.*\bneeds you\b")


def agy_kids(rows) -> list[str]:
    """Помощники, которых запустил этот разговор, последние — первыми."""
    out: list[str] = []
    for i, e in enumerate(rows):
        if e.get("type") == "GENERIC" and "Created the following subagent" in (said := str(e.get("content") or "")):
            out += [x for x in KID.findall(said) if x not in out]
        if i > 5000 or len(out) >= 20:
            break
    return out


def _kid(log: Path, cid: str) -> Path:
    return log.parents[3] / cid / ".system_generated" / "logs" / "transcript_full.jsonl"


def _kids(log: Path) -> list[Path]:
    """Журналы помощников разговора — и тех, кого запустили они сами."""
    out: list[Path] = []
    queue = [log.with_name("transcript_full.jsonl")]
    while queue and len(out) < 40:
        for cid in _waiting(queue.pop(0), agy_kids):
            if (f := _kid(log, cid)) not in out:
                out.append(f)
                queue.append(f)
    return out


def _bare(s: str) -> str:
    """Для сравнения: без пробелов; знаки <, > и & программа пишет в параметрах кодами."""
    s = squeeze(s)
    for a, b in (("\\u003c", "<"), ("\\u003e", ">"), ("\\u0026", "&")):
        s = s.replace(a, b)
    return s


def _seen(s: dict, call: dict, what: dict) -> bool:
    """Тот ли это вызов помощника: ``s`` — просьба на экране (``humanize.subagent``), бывает — только её конец."""
    got, name, kind = _bare(s["said"]), _bare(what["target"]), what["kind"]
    if kind == "mcp":
        given = _args(call).get("Arguments")
        with contextlib.suppress(TypeError, ValueError):
            given = json.loads(given)
        want = [f"●{name}({_bare(json.dumps(given, ensure_ascii=False, separators=(',', ':'), sort_keys=x))})"
                for x in (False, True)]
    elif kind == "file":
        want = [f"{x}:{name}" for x in ("Write", "Edit", "Create")]
    elif kind == "bash":
        want = [name, f"●Bash({name})"]
    else:                                               # чтение, адрес: вида этих просьб в 1.6.6 не видели
        return bool(name) and name in got and s["kind"] not in ("bash", "edit", "create", "mcp")
    return any(x.endswith(got) if s["cut"] else x == got for x in want)


def _kind(what: dict, other: str) -> str:
    """Вид просьбы — по самому вызову: шапка с названием действия бывает за верхом экрана."""
    if what["kind"] == "file":
        return "edit" if any(f["k"] == "diff" for f in what["fields"]) else "create"
    return what["kind"] or other


def agy_helper(rows: list[str], log: Path | None) -> dict | None:
    """Просьба помощника с полным текстом из его журнала."""
    s = humanize.subagent(rows)
    if not s:
        return None
    found = [w for f in (_kids(log) if log and s["said"] else []) for c in _waiting(f, agy_calls)
             if _seen(s, c, w := _what(c))]
    if found and s["cut"]:
        s = {**s, "kind": _kind(found[0], s["kind"])}
    ask = {**humanize.sub_ask(s, True), "by": "antigravity", "who": s["who"]}
    if full := _told(ask, s["target"], found):
        return full
    target, fields = s["target"], []
    if m := CALLED.match(s["said"]):                    # инструмент с параметрами одной строкой — по полям
        with contextlib.suppress(ValueError):
            fields = [field(k, _plain(v)) for k, v in json.loads(m[2]).items()]
            target = m[1]
    return pack(ask, target, "", fields, "window" if s["cut"] else "hidden" if s["kind"] in ("edit", "create") else "")


def agy_manage(rows: list[str], log: Path | None) -> dict | None:
    """Открытая карточка помощника (alt+j): просьба на ней — одним обрезанным рядом, а то и за краем. Полный текст — в
    журнале помощника, его номер на карточке есть. None — карточка другого вида (её разберёт ``humanize.parse``)."""
    rows = [x for x in rows if x.strip()]
    if not log or not any(humanize.AGY_CARD.match(x) for x in rows[-3:]):
        return None
    cid = next((m[1] for x in rows if (m := CARD_ID.match(x))), "")
    found = [_what(c) for c in _waiting(_kid(log, cid), agy_calls)] if cid else []
    # «Approval Required» за краем: верим журналу, только если помощник один, — иначе ждать может и другой
    if not found or not (any("Approval Required" in x for x in rows) or ALONE.search(rows[-1])):
        return None
    ask = humanize.sub_ask({"kind": _kind(found[0], "mcp"), "target": found[0]["target"], "sig": ""}, True)
    return _told({**ask, "by": "antigravity", "card": True}, found[0]["target"], found)


# ---------- вопрос Antigravity с вариантами ----------
QUESTION = re.compile(r"^Question (\d+)/(\d+): ")
PICK = re.compile(r"^([>❯ ]) (\d+)\. (?:\[(.)\] )?(.*)$")
WRITE_IN = "Write-in..."                                # последний пункт — свой ответ: его добавляет сама программа


def _quiz(log: Path | None) -> list[tuple[str, str, list[str]]]:
    """Вопросы, на которые Antigravity ждёт ответа: («1/3», вопрос, варианты)."""
    out = []
    for c in _waiting(log.with_name("transcript_full.jsonl"), agy_calls) if log else []:
        quiz = _args(c).get("questions")
        quiz = [q for q in quiz if isinstance(q, dict)] if isinstance(quiz, list) else []
        for i, q in enumerate(quiz, 1):
            names = q.get("options") if isinstance(q.get("options"), list) else []
            out.append((f"{i}/{len(quiz)}", _plain(q.get("question") or ""), [_plain(x) for x in names]))
    return out


def agy_question(rows: list[str], log: Path | None) -> dict | None:
    """Вопрос с вариантами. Цифра сразу выбирает вариант и открывает следующий вопрос; с отметками — ставит отметку, а
    дальше ведёт Enter. «Write-in...» открывает поле своего ответа: пока человек пишет, цифра попала бы в текст."""
    rows = [x.rstrip() for x in rows if x.strip()]
    mine = humanize.agy_typing(rows)
    if len(rows) < 4 or not CANCEL.match(rows[-1]) or (
            mine is None and not (NAVIGATE.match(rows[-2]) and "esc Skip" in rows[-2])):
        return None
    top = next((i for i in range(len(rows) - 3, 0, -1) if QUESTION.match(rows[i]) and humanize.RULE.match(rows[i - 1])),
               -1)
    body = rows[max(top, 0):-2]
    if mine is not None:
        body = body[:max(i for i, x in enumerate(body) if humanize.AGY_ANSWER.match(x))]
    picks, said, ahead = [], [], []
    for x in body:
        m = PICK.match(x)
        if m and (int(m[2]) == picks[-1]["n"] + 1 if picks else int(m[2]) == 1 or top < 0):
            picks.append({"n": int(m[2]), "text": m[4], "on": m[3], "sel": m[1] != " "})
            said.append(f"{m[2]}.{m[4]}")
        else:
            if picks:
                picks[-1]["text"] += " " + x.strip()
            else:
                ahead.append(x)
            said.append(x)
    if not picks:
        return None
    got = squeeze("".join(said))
    found = []
    for no, title, names in _quiz(log):
        want = squeeze(f"Question {no}: {title}" + "".join(f"{n}.{x}" for n, x in enumerate([*names, WRITE_IN], 1)))
        if want == got if top > 0 else want.endswith(got):
            found.append((no, title, names))
    whole = len(found) == 1
    if whole:
        no, title, names = found[0]
    else:                                                # журнала нет или не сошёлся — то, что видно
        head = QUESTION.match(body[0])
        no = f"{head[1]}/{head[2]}" if head else ""
        title = QUESTION.sub("", " ".join(x.strip() for x in ahead))
        names = [p["text"] for p in picks if p["text"] != WRITE_IN]
    first = 1 if whole else picks[0]["n"]
    marks = {p["n"]: p["on"] != " " for p in picks if p["on"] is not None}

    def press(n: int, **more) -> dict:                   # клавишей — только 1–9; дальше ответит сам экран
        return {"key": str(n), **more} if n < 10 else {"show": "details"}

    options = [{"key": f"q{n}", "label_ru": x, "label_en": x, "send": press(n), "level": 1, "note_ru": "",
                "note_en": "", "raw": True, **({"on": marks.get(n, False)} if marks else {})}
               for n, x in enumerate(names, first)]
    last = first + len(names)
    options.append(humanize.chip("type", press(last, compose=True)))
    if marks:
        options.append(humanize.chip("next", {"key": "Enter"}))
    if mine is not None:
        options = [humanize.chip("back", {"key": "Escape"})]
    ask = {**humanize.question(title, options, "" if no.endswith("/1") else no), "by": "antigravity"}
    if mine is not None:
        ask["typing"] = True
    elif sel := next((p["n"] for p in picks if p["sel"]), 0):
        ask["selected"] = "type" if sel == last else f"q{sel}"
    return pack(ask, None, "", [], "" if whole or top > 0 else "window")


# ---------- Codex ----------
# Модель пишет код на JavaScript и передаёт его одним вызовом ``exec``: ``tools.exec_command({cmd: "…"})``,
# ``tools.apply_patch("…")``. Строка в коде дословная — это и есть полный текст просьбы (30.12 в журналах — 34 просьбы
# из 38). Собрана вычислением — показываем сам код: он короткий, и по нему видно, что получится.
ROW = re.compile(r"^[›❯> ] (\d)\. (.+)$")
HEAD = re.compile(r"^ {2}([A-Z][A-Za-z ]*):(?: (.*))?$")
# Пункт меню Codex → (клавиша, те же слова Claude Code: по ним ``humanize`` даёт подпись и пояснение)
CODEX = (("Yes, proceed", "y", "Yes"),
         ("Yes, and don't ask again for these files", "a", "Yes, and don't ask again this session"),
         ("Yes, and don't ask again", "p", "Yes, and don't ask again"),
         ("No, and tell Codex", "Escape", "No, and tell Claude what to do differently"))
LITERAL = re.compile(r"(String\.raw\s*)?(`(?:[^`\\]|\\.)*`|\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*')", re.S)
SKIP = re.compile(r"//[^\n]*|/\*.*?\*/|" + LITERAL.pattern, re.S)
NAME = re.compile(r"[\w$]+")
ESCAPE = re.compile(r"\\(u\{[0-9a-fA-F]{1,6}\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|\r?\n|.)", re.S)
SIGNS = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0", "\n": "", "\r\n": ""}
FILE = re.compile(r"^\*\*\* (Add|Update|Delete) File: (.+)$")
MOVE = "*** Move to: "


def codex_calls(rows) -> list[dict]:
    """Код, который модель запустила в этом ходе, последний — первым: {code, open} (``open`` — ответа ещё нет)."""
    done, out = set(), []
    for e in rows:
        p = e.get("payload") if isinstance(e.get("payload"), dict) else {}
        if p.get("type") == "custom_tool_call_output":
            done.add(p.get("call_id"))
        elif p.get("type") == "custom_tool_call" and p.get("name") == "exec":
            out.append({"code": str(p.get("input") or ""), "open": p.get("call_id") not in done})
        elif p.get("type") == "task_started":
            break
    return out


def _literal(m: re.Match) -> str | None:
    """Строка JavaScript → её текст; None — внутри вычисление ``${…}``."""
    s = m[2][1:-1]
    if m[2][0] == "`" and re.search(r"(?<!\\)(?:\\\\)*\$\{", s):
        return None
    if m[1]:                                            # String.raw: обратная черта — просто знак
        return s

    def sign(x: re.Match) -> str:
        c = x[1]
        return chr(min(int(c[1:].strip("{}"), 16), 0x10FFFF)) if c[0] in "ux" and c[1:] else SIGNS.get(c, c)

    return ESCAPE.sub(sign, s).encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _given(code: str) -> list[dict]:
    """Что код передаёт инструментам: {cmd, workdir} или {patch}. None вместо строки — её вычисляет код."""
    # строки (кроме имён полей) и комментарии закрываем: слова внутри них — не вызовы
    bare = SKIP.sub(lambda m: " " * len(m[0]) if m[0][0] == "/" else m[0] if re.match(
        r"\s*:", code[m.end():m.end() + 9]) else "¤" * len(m[0]), code)

    def text(at: int) -> str | None:
        if m := LITERAL.match(code, at):
            said = _literal(m)
        elif m := NAME.match(bare, at):
            said = const.get(m[0])
        else:
            return None
        # дальше «+» или «.join(…)» — значит, строку ещё собирают
        return said if re.match(r"\s*(?:[,;})\]]|\n\s*[\w$]|$)", bare[m.end():]) else None

    const: dict[str, str | None] = {}
    for m in re.finditer(r"\bconst\s+([\w$]+)\s*=\s*", bare):
        const[m[1]] = None if m[1] in const else text(m.end())
    out, calls = [], [*re.finditer(r"\b(exec_command|apply_patch)\s*\(\s*", bare)]
    for i, m in enumerate(calls):
        if m[1] == "apply_patch":
            out.append({"patch": text(m.end())})
            continue
        row, end = {"cmd": None}, calls[i + 1].start() if i + 1 < len(calls) else len(bare)
        for k in re.finditer(r"[{,]\s*[\"']?(cmd|workdir)[\"']?\s*(?:(:)\s*|(?=[,}]))", bare[m.end():end]):
            if row.get(k[1]) is None:
                row[k[1]] = text(m.end() + k.end()) if k[2] else const.get(k[1])
        out.append(row)
    return out


def codex_split(rows: list[str]) -> dict | None:
    """Просьба Codex внизу экрана: {options, sel, said, cut} — или None. ``said`` — чтения одного экрана снизу вверх:
    строка «Would you like to run…?» бывает и внутри самой команды, и в переписке выше, а какая настоящая — решит
    журнал."""
    rows = [x.rstrip() for x in rows]
    while rows and not rows[-1]:
        rows.pop()
    first = next((i for i in range(len(rows) - 1, 0, -1) if (m := ROW.match(rows[i])) and m[1] == "1"), 0)
    if not first or not rows[-1].strip().startswith(FOOTER):
        return None
    options, sel = [], -1
    for x in rows[first:-1]:
        if m := ROW.match(x):
            o = next((o for o in CODEX if m[2].startswith(o[0])), None)
            if not o or int(m[1]) != len(options) + 1:
                return None
            sel = len(options) if x[0] != " " else sel
            options.append(o)
    if not options or options[0][1] != "y":
        return None
    if options[-1][1] != "Escape":                      # пункт не поместился, но отказ есть всегда: Esc — в подвале
        options.append(CODEX[-1])
    rows = "\n".join(rows[:first]).rstrip().split("\n")
    if cut := bool(ALL.match(rows[-1])):
        rows.pop()
    kinds = {"run the following command": "command", "make the following edits": "edits"}
    said = [{"kind": kinds.get(m[1], "input"), **_codex_body(rows[i + 1:])}
            for i in range(len(rows) - 1, -1, -1) if (m := TITLE.fullmatch(rows[i].strip()))]
    if any(o[1] == "a" for o in options):               # «…for these files» бывает только у правки
        said = [x for x in said if x["kind"] == "edits"]
    return {"options": options, "sel": sel, "said": said, "cut": cut} if said else None


def _codex_body(rows: list[str]) -> dict:
    """Просьба под вопросом: {text, why, paths, note}. Шапка — «Имя: значение», команда — с ряда «$ …» и до меню."""
    out, name = {"text": "", "why": "", "paths": "", "note": ""}, ""
    for i, x in enumerate(rows):
        if x.startswith("  $ "):
            return {**out, "text": "\n".join([x[4:], *(y[2:] for y in rows[i + 1:])])}
        m = HEAD.match(x)
        name, v = (m[1], m[2] or "") if m else (name, x.strip())
        if name == "Reason":
            out["why"] = f"{out['why']} {v}".strip()
        elif name == "Destination":                     # путь переносится по знакам, а не по словам
            out["paths"] += v
        elif x.strip() not in ("", "Environment: local", "Description: Apply proposed file edits"):
            out["note"] = f"{out['note']}\n{x.strip()}".strip()
    return out


def _patch(text: str) -> list[dict]:
    """Правка Codex («*** Update File: …») — по файлам: {op, path, move, text}."""
    out: list[dict] = []
    for x in text.split("\n"):
        if m := FILE.match(x):
            out.append({"op": m[1], "path": m[2].strip(), "move": "", "rows": []})
        elif out and x.startswith(MOVE):
            out[-1]["move"] = x[len(MOVE):].strip()
        elif out and not x.startswith(("*** End Patch", "*** End of File")):
            out[-1]["rows"].append(x)
    for f in out:
        new = f["op"] == "Add"                          # у нового файла «+» — в каждой строке: человеку он не нужен
        f["text"] = "\n".join(x[1:] if new else x for x in f.pop("rows")).rstrip("\n")
    return out


def _codex_what(call: dict, said: dict, cut: bool) -> list[dict]:
    """Просьбы из кода, которые сходятся с экраном, — с полным текстом. Команда видна целиком — должна совпасть вся;
    обрезана — начинаться с видимого, и ни одной вычисленной в этом коде быть не должно: на экране могла быть она."""
    out, given = [], _given(call["code"])
    seen, paths = squeeze(said["text"]), squeeze(said["paths"])
    for x in given:
        if said["kind"] == "command" and x.get("cmd"):
            want = squeeze(x["cmd"])
            if seen and (want == seen if not cut else want.startswith(seen) and all(y.get("cmd", "") for y in given)):
                out.append({"target": x["cmd"], "fields": [field("workdir", x["workdir"])] if x.get("workdir") else []})
        elif said["kind"] == "edits" and x.get("patch") and (files := _patch(x["patch"])) and all(
                squeeze(f["path"]).removeprefix("./") in paths for f in files):
            fields = []
            for f in files:
                fields += [own("file", f["path"])] if len(files) > 1 else []
                fields += [own("move", f["move"])] if f["move"] else []
                fields += [own("drop", f["path"])] if f["op"] == "Delete" else [] if not f["text"] else [
                    own("content", f["text"]) if f["op"] == "Add" else own("diff", f["text"], diff=True)]
            out.append({"target": said["paths"], "fields": fields, "new": all(f["op"] == "Add" for f in files)})
    return out


def codex(rows: list[str], log: Path | None) -> dict | None:
    """Просьба Codex на экране — вопросом ``humanize.parse`` с полным текстом из журнала. None — просьбы нет или вид
    незнакомый (его разберёт ``codex_approve``, как раньше)."""
    part = codex_split(rows)
    if not part:
        return None
    calls = _waiting(log, codex_calls) if log else []
    live = [c for c in calls if c["open"]]

    def ask(kind: str, new: bool = False) -> dict:
        quiz = ["Bash command", "", "Do you want to proceed?"] if kind != "edits" else [
            "", "Allow creation of this file?" if new else "Accept this file edit?"]
        menu = [f"{'❯' if i == part['sel'] else ' '} {i + 1}. {o[2]}" for i, o in enumerate(part["options"])]
        out = humanize.parse([*quiz, *menu, "", "Esc to cancel"], True)
        for o, (_, key, _) in zip(out["options"], part["options"], strict=False):
            o["send"] = {"key": key}
        return {**out, "by": "codex"}

    def note(said: dict) -> list[dict]:
        return [own("note", said["note"])] if said["note"] else []

    for some in (live, calls):                          # ответа ещё нет — это она; долгий код мог уже ответить частью
        found: list[dict] = []
        for said in part["said"]:                       # то же действие в чтении с верхнего вопроса — не второе
            found += [{**w, "said": said} for c in some for w in _codex_what(c, said, part["cut"])
                      if not any(w == {k: x[k] for k in w} for x in found)]
        if found:
            full = [{"target": w["target"], "why": w["said"]["why"], "cut": False,
                     "fields": [*w["fields"], *note(w["said"])]} for w in found]
            return _told(ask(found[0]["said"]["kind"], all(w.get("new") for w in found)), full[0]["target"], full)
    said = part["said"][-1]                             # не нашли — видимое от самого верхнего вопроса и код вызова
    cut = part["cut"] or len(part["said"]) > 1 or said["kind"] == "edits"
    fields = note(said)
    if cut:
        fields += [own("code", c["code"]) for c in live or calls[:1]]
    return pack(ask(said["kind"]), said["text"] or said["paths"], said["why"], fields,
                "code" if cut and calls else "hidden" if cut else "")


# ---------- чья просьба на экране ----------
def whose(rows: list[str]) -> str:
    """Чью просьбу видно внизу экрана: "codex", "antigravity" или "" — по подсказке под ней."""
    tail = [x for x in rows if x.strip()][-3:]
    if tail and tail[-1].strip().startswith(FOOTER):
        return "codex"
    asks = len(tail) > 1 and NAVIGATE.match(tail[-2]) and CANCEL.match(tail[-1])
    return "antigravity" if asks or humanize.agy_waits(rows) else ""


def read(name: str, rows: list[str], log: Path | None) -> dict | None:
    """Просьба агента ``name`` на экране — целиком, с текстом из журнала разговора ``log``."""
    if name == "codex":
        return codex(rows, log)
    return agy(rows, log) or agy_question(rows, log) or agy_manage(rows, log) or agy_helper(rows, log)
