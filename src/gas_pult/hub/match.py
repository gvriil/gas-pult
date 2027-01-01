"""Сопоставление контактов (T609, PR 2): кто, скорее всего, один человек в разных каналах и в почте. Только предлагает —
объединяет человек (``Hub.merge`` после предпросмотра). Ничего не меняет и не удаляет; «Разные люди» запоминается.

Уровни:
* ``exact`` («Точно») — один телефон (8/+7 и внутренний номер WhatsApp приведены к телефону) или одна почта человека,
  и имена не противоречат (общий токен имени, либо у одной стороны имени нет). Один телефон при совсем разных именах —
  не «Точно»: так бывает с общим номером (офис, семья) — это ``probable`` с причиной.
* ``probable`` («Вероятно») — то же ФИО в другом порядке; краткое имя (Костя — Константин) при той же фамилии; латиница
  и кириллица; тот же ник; телефон из подписи письма; то же ФИО, если у обоих нет телефона.
* ``namesake`` («возможно, тёзки») — то же ФИО, но телефоны есть у обоих и разные: в «Точно» и «Вероятно» не попадает,
  показывается отдельно.
Не предлагаем: имя без фамилии, общие ящики (info@, office@…), группы, пары, которые человек пометил «Разные люди»,
пары, уже объединённые. Тексты переписки не читаем; наружу (логи, отчёты) — только числа."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from gas_pult.hub import signals, store

LEVELS = ("exact", "probable", "namesake")
SHORT = {  # краткое имя → полное (все формы в нижнем регистре, «е» вместо «ё»)
    "костя": "константин", "саша": "александр", "шура": "александр", "сашка": "александр", "женя": "евгений",
    "миша": "михаил", "коля": "николай", "дима": "дмитрий", "леша": "алексей", "алёша": "алексей", "алеша": "алексей",
    "серёжа": "сергей", "сережа": "сергей", "петя": "петр", "ваня": "иван", "вова": "владимир", "володя": "владимир",
    "паша": "павел", "гена": "геннадий", "гоша": "георгий", "жора": "георгий", "толя": "анатолий", "слава": "вячеслав",
    "игорек": "игорь", "андрюша": "андрей", "юра": "юрий", "боря": "борис", "витя": "виктор", "стас": "станислав",
    "макс": "максим", "тема": "артем", "артём": "артем", "рома": "роман", "лёша": "алексей", "лена": "елена",
    "катя": "екатерина", "оля": "ольга", "таня": "татьяна", "наташа": "наталья", "маша": "мария", "даша": "дарья",
    "настя": "анастасия", "аня": "анна", "света": "светлана", "ира": "ирина", "юля": "юлия", "вера": "вера",
    "люда": "людмила", "галя": "галина", "надя": "надежда", "лиза": "елизавета", "соня": "софия", "ксюша": "ксения",
}
_CYR = dict(zip("абвгдезийклмнопрстуфхцыэ", "abvgdezi" "iklmnoprstufhcie", strict=True))
_CYR.update({"ж": "j", "ч": "q", "ш": "w", "щ": "x", "ъ": "", "ь": "", "ю": "u", "я": "a", "ё": "e"})
_LOOSE = (("shch", "x"), ("sch", "x"), ("zh", "j"), ("kh", "h"), ("ts", "c"), ("ch", "q"), ("sh", "w"), ("yu", "u"),
          ("ya", "a"), ("ye", "e"), ("yo", "e"), ("iy", "i"), ("yy", "i"), ("ii", "i"), ("y", "i"), ("w", "w"))


def tokens(name: str) -> list[str]:
    return [t for t in store.norm(name).replace("-", " ").split() if t]


def loose(tok: str) -> str:
    """Ключ слова для сравнения кириллицы и латиницы: «Константин» и «Konstantin» — один ключ."""
    t = tok.lower().replace("ё", "е")
    t = "".join(_CYR.get(ch, ch) for ch in t)
    for a, b in _LOOSE:
        t = t.replace(a, b)
    t = re.sub(r"(.)\1+", r"\1", t)                          # двойные буквы: «Анна» — «Ana»
    return re.sub(r"[^a-z0-9]", "", t)


def given(tok: str) -> str:
    return SHORT.get(tok.replace("ё", "е"), SHORT.get(tok, tok))


@dataclass
class Unit:
    """Один человек (сущность хаба) или один чат/адрес, ещё не привязанный к человеку."""
    key: str
    name: str = ""
    entity: str = ""
    refs: list = field(default_factory=list)                 # [(svc, chat)] — чем объединять и что импортировать
    keys: set = field(default_factory=set)                   # «svc|chat» (для «Разные люди»)
    phones: dict = field(default_factory=dict)               # телефон → источник
    emails: set = field(default_factory=set)
    nicks: set = field(default_factory=set)
    names: set = field(default_factory=set)

    def toks(self) -> list[list[str]]:
        return [t for t in (tokens(n) for n in {self.name, *self.names}) if t]


def build(hub: store.Hub, rows: list[dict] | None = None) -> list[Unit]:
    """Единицы сопоставления: живые люди хаба (все их каналы вместе) и чаты/адреса с признаками без привязки."""
    rows = hub.signal_rows() if rows is None else rows
    units: dict[str, Unit] = {}
    by_chat: dict[tuple[str, str], Unit] = {}
    for e in hub.listing():
        if e["kind"] != "human":
            continue
        u = units[e["id"]] = Unit(key=e["id"], name=e["name"], entity=e["id"])
        u.keys.add("e|" + e["id"])
        for c in e["channels"]:
            if c["chat"]:
                by_chat[(c["svc"], c["chat"])] = u
                u.refs.append((c["svc"], c["chat"]))
                u.keys.add(f"{c['svc']}|{c['chat']}")
            if c["value"]:
                _add(u, c["svc"], "value", c["value"], "manual")
    for r in rows:
        if r["chat"].endswith(("@g.us", "@broadcast")):
            continue
        k = (r["svc"], r["chat"])
        u = by_chat.get(k)
        if u is None:
            u = by_chat[k] = units[f"{r['svc']}|{r['chat']}"] = Unit(key=f"{r['svc']}|{r['chat']}", refs=[k],
                                                                     keys={f"{r['svc']}|{r['chat']}"})
        _add(u, r["svc"], r["kind"], r["value"], r["source"])
    for u in units.values():
        if not u.name and u.names:
            u.name = sorted(u.names, key=lambda n: (-len(tokens(n)), n))[0]
    return [u for u in units.values() if u.phones or u.emails or u.nicks or tokens(u.name)]


def _add(u: Unit, svc: str, kind: str, value: str, source: str) -> None:
    if kind == "value":
        kind = "email" if svc == "mail" or "@" in value else "phone"
    if kind == "phone":
        if p := signals.norm_phone(value):
            u.phones.setdefault(p, source)
    elif kind == "email":
        if (e := signals.norm_email(value)) and source != "shared" and not signals.shared_email(e):
            u.emails.add(e)
    elif kind == "nick":
        if n := signals.norm_nick(value):
            u.nicks.add(n)
    elif kind == "name":
        u.names.add(" ".join(str(value).split())[:80])


def _compatible(a: Unit, b: Unit) -> bool:
    """Имена не противоречат: есть общее слово (с краткой формой и транслитом) или у одной стороны имени нет."""
    ta, tb = a.toks(), b.toks()
    if not ta or not tb:
        return True
    A = {loose(given(t)) for x in ta for t in x}
    B = {loose(given(t)) for x in tb for t in x}
    return bool(A & B)


def _same_fio(a: Unit, b: Unit) -> str:
    """'' — не одно ФИО; иначе причина. Нужны минимум два слова с каждой стороны (только имя — не предлагаем)."""
    best = ""
    for x in a.toks():
        for y in b.toks():
            if len(x) < 2 or len(y) < 2:
                continue
            if sorted(x) == sorted(y):
                return "то же ФИО" if x == y else "то же ФИО в другом порядке"
            lx, ly = sorted(loose(t) for t in x), sorted(loose(t) for t in y)
            if lx == ly:
                best = "то же ФИО латиницей и кириллицей"
            elif len(x) == len(y) and best == "" and _short_form(x, y):
                best = "то же ФИО, имя в краткой форме"
    return best


def _short_form(x: list[str], y: list[str]) -> bool:
    """Та же фамилия (самое длинное слово) и имя равно или в краткой форме: Костя Иванов — Константин Иванов."""
    for sx in x:
        for sy in y:
            if loose(sx) != loose(sy) or sx in SHORT or sy in SHORT:
                continue
            gx, gy = [t for t in x if t != sx], [t for t in y if t != sy]
            if gx and gy and {loose(given(t)) for t in gx} & {loose(given(t)) for t in gy}:
                return True
    return False


def pair_key(a: Unit, b: Unit) -> tuple[str, str]:
    return tuple(sorted((a.key, b.key)))  # type: ignore[return-value]


def find(hub: store.Hub, rows: list[dict] | None = None) -> dict:
    """{exact, probable, namesake, counts}; пара — {a, b, level, why, reason}, a и b — {key, name, entity, refs}."""
    units = build(hub, rows)
    diff = hub.distinct_set()
    seen: dict[tuple[str, str], dict] = {}

    def put(a: Unit, b: Unit, level: str, reason: str, why: str):
        if a.key == b.key or (a.entity and a.entity == b.entity):
            return
        if _different(a, b, diff) or (not a.entity and not b.entity and _both_whatsapp(a, b)):
            return                                          # дубли WhatsApp сворачиваются при импорте, не здесь
        k = pair_key(a, b)
        old = seen.get(k)
        if old is None or LEVELS.index(level) < LEVELS.index(old["level"]):
            seen[k] = {"a": _card(a), "b": _card(b), "level": level, "reason": reason, "why": why}

    idx: dict[tuple[str, str], list[Unit]] = {}
    for u in units:
        for p in u.phones:
            idx.setdefault(("phone", p), []).append(u)
        for e in u.emails:
            idx.setdefault(("email", e), []).append(u)
        for n in u.nicks:
            idx.setdefault(("nick", n), []).append(u)
    for (kind, val), grp in idx.items():
        if len(grp) < 2 or len(grp) > 12:                   # телефон у десятка «людей» — общий номер, не предлагаем
            continue
        for i, a in enumerate(grp):
            for b in grp[i + 1:]:
                if kind == "nick":
                    put(a, b, "probable", "nick", "тот же ник")
                elif kind == "phone" and "signature" in (a.phones[val], b.phones[val]):
                    put(a, b, "probable", "signature", "телефон из подписи письма")
                elif _compatible(a, b):
                    put(a, b, "exact", kind, "тот же телефон" if kind == "phone" else "та же почта")
                else:
                    put(a, b, "probable", kind + "_names", "тот же телефон, но имена разные — проверьте"
                        if kind == "phone" else "та же почта, но имена разные — проверьте")
    by_sur: dict[str, list[Unit]] = {}
    for u in units:
        for x in u.toks():
            if len(x) >= 2:
                for t in x:
                    if u not in by_sur.setdefault(loose(t), []):
                        by_sur[loose(t)].append(u)
    for grp in by_sur.values():
        if len(grp) < 2 or len(grp) > 250:
            continue
        for i, a in enumerate(grp):
            for b in grp[i + 1:]:
                if (why := _same_fio(a, b)) and pair_key(a, b) not in seen:
                    if a.phones and b.phones and not (set(a.phones) & set(b.phones)):
                        put(a, b, "namesake", "namesake", "возможно, тёзки: ФИО то же, телефоны разные")
                    else:
                        put(a, b, "probable", "name", why)
    out: dict = {lv: [] for lv in LEVELS}
    for p in seen.values():
        out[p["level"]].append(p)
    for lv in LEVELS:
        out[lv].sort(key=lambda p: (p["a"]["name"].lower(), p["b"]["name"].lower()))
    out["counts"] = {lv: len(out[lv]) for lv in LEVELS}
    return out


def _both_whatsapp(a: Unit, b: Unit) -> bool:
    return all(svc == "whatsapp" for u in (a, b) for svc, _ in u.refs)


def _different(a: Unit, b: Unit, diff: set) -> bool:
    return any((x, y) in diff or (y, x) in diff for x in a.keys for y in b.keys)


def _card(u: Unit) -> dict:
    return {"key": u.key, "name": u.name, "entity": u.entity, "refs": [list(r) for r in u.refs]}


# ---------- действия по предложению: только после подтверждения человека, всё обратимо ----------
APPLY_MAX = 50
ADDRESS_SVC = ("mail",)                                      # у почты «чат» — сам адрес: привязываем как значение


def _pick(hub: store.Hub, a_key: str, b_key: str, rows=None) -> dict:
    res = find(hub, rows)
    for lv in LEVELS:
        for p in res[lv]:
            if {p["a"]["key"], p["b"]["key"]} == {a_key, b_key}:
                return p
    raise LookupError("такого предложения уже нет — обновите список")


def _plan(hub: store.Hub, p: dict) -> dict:
    a, b = p["a"], p["b"]
    ents = [x for x in (a, b) if x["entity"]]
    if len(ents) == 2:
        e = {x["id"]: x for x in hub.listing()}
        first, second = sorted(ents, key=lambda x: (not e[x["entity"]]["user"], -len(e[x["entity"]]["channels"]),
                                                    x["name"]))
        pv = hub.merge_preview(first["entity"], second["entity"])
        return {"act": "merge", "into": first["entity"], "from": second["entity"], "moves": len(pv["moves"])}
    if ents:
        other = b if ents[0] is a else a
        return {"act": "link", "into": ents[0]["entity"], "refs": other["refs"], "moves": len(other["refs"])}
    return {"act": "new", "name": max((a["name"], b["name"]), key=len), "refs": a["refs"] + b["refs"],
            "moves": len(a["refs"]) + len(b["refs"])}


def preview(hub: store.Hub, pairs: list, rows=None) -> list[dict]:
    """Что произойдёт с каждой отмеченной парой — без изменений (для окна «Объединить выбранные»)."""
    out = []
    for ka, kb in list(pairs)[:APPLY_MAX]:
        try:
            p = _pick(hub, str(ka), str(kb), rows)
            out.append({"a": p["a"]["name"], "b": p["b"]["name"], "level": p["level"], "why": p["why"],
                        **_plan(hub, p)})
        except (LookupError, ValueError) as e:
            out.append({"error": str(e)[:120], "keys": [str(ka), str(kb)]})
    return out


def _link(hub: store.Hub, eid: str, refs: list) -> list[str]:
    cids = []
    for svc, chat in refs:
        if hub.owner_of(svc, chat) is not None:
            continue
        ch = (hub.add_channel(eid, svc, value=chat, confirmed=True) if svc in ADDRESS_SVC
              else hub.add_channel(eid, svc, chat=chat, confirmed=True))
        cids.append(ch["id"])
    return cids


def merge_pairs(hub: store.Hub, pairs: list, confirmed: bool = False, rows=None) -> dict:
    """Объединить отмеченные пары — только с ``confirmed``. Ничего не удаляется: сущности объединяются флагом, чаты
    привязываются каналом. Один сбой не отменяет остальных. ``undo`` — обратные действия для кнопки «Отменить»."""
    if not confirmed:
        raise PermissionError("объединяет человек: подтвердите")
    done, skipped, undo = [], [], []
    for ka, kb in list(pairs)[:APPLY_MAX]:
        try:
            p = _pick(hub, str(ka), str(kb), rows)
            plan = _plan(hub, p)
            if plan["act"] == "merge":
                hub.merge(plan["into"], plan["from"], confirmed=True)
                undo.append({"op": "unmerge", "id": plan["from"]})
            elif plan["act"] == "link":
                undo += [{"op": "unlink", "id": c} for c in _link(hub, plan["into"], plan["refs"])]
            else:
                eid = hub.add_entity("human", plan["name"])["id"]
                undo.append({"op": "archive", "id": eid})
                undo += [{"op": "unlink", "id": c} for c in _link(hub, eid, plan["refs"])]
            done.append({"keys": [str(ka), str(kb)], "act": plan["act"]})
        except (LookupError, ValueError, PermissionError) as e:
            skipped.append({"keys": [str(ka), str(kb)], "why": str(e)[:120]})
    return {"done": done, "skipped": skipped, "undo": undo}


def undo(hub: store.Hub, ops: list) -> dict:
    """«Отменить»: вернуть как было — снять флаг объединения, закрыть привязку, убрать созданного человека в архив
    (данные остаются). Только эти три действия."""
    n = 0
    for o in list(ops or [])[:APPLY_MAX * 6]:
        try:
            if o.get("op") == "unmerge":
                hub.unmerge(str(o["id"]))
            elif o.get("op") == "unlink":
                hub.unlink(str(o["id"]))
            elif o.get("op") == "archive":
                hub.edit_entity(str(o["id"]), archived=True)
            else:
                continue
            n += 1
        except (LookupError, ValueError, KeyError):
            continue
    return {"undone": n}


def _keys(card: dict) -> set:
    return {f"{s}|{ch}" for s, ch in card["refs"]} | ({"e|" + card["entity"]} if card["entity"] else set())


def different(hub: store.Hub, pairs: list, rows=None) -> dict:
    """«Разные люди»: запомнить отмеченные пары; больше не предлагаем."""
    n = 0
    for ka, kb in list(pairs)[:APPLY_MAX]:
        try:
            p = _pick(hub, str(ka), str(kb), rows)
        except LookupError:
            continue
        n += hub.distinct_add(_keys(p["a"]), _keys(p["b"]))
    return {"marked": n}
