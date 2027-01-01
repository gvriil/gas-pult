"""Артефакт → записи, схема и короткая сводка. Без модели: только то, что видно в самих данных."""

from __future__ import annotations

import csv
import io
import json
import re

LONG_LINE = 600                         # строка длиннее — режем по предложениям: иначе «запись» — это весь текст
SAMPLE = 160                            # знаков на запись в паспорте
FIELDS = 14
_SPEAKER = re.compile(r"^\s*(?:\[?\d{1,2}:\d{2}(?::\d{2})?\]?\s*)?([А-ЯЁA-Z][\w .\-]{1,40}):\s")


def clip(s, n: int) -> str:
    s = re.sub(r"\s+", " ", str(s)).strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def dump(x) -> str:
    return x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)


def _main_list(d: dict, path: str = "", depth: int = 0) -> tuple[str, list] | None:
    """Самый большой список внутри ответа: ``{"total": 512, "items": […]}`` → ``("items", […])``."""
    best = None
    for k, v in d.items():
        here = f"{path}.{k}" if path else str(k)
        got = (here, v) if isinstance(v, list) and v else _main_list(v, here, depth + 1) \
            if isinstance(v, dict) and depth < 3 else None
        if got and (best is None or len(got[1]) > len(best[1])):
            best = got
    return best


def _table(text: str) -> list[dict] | None:
    lines = text.strip().splitlines()
    if len(lines) < 3:
        return None
    sep = max(";\t,", key=lines[0].count)
    if lines[0].count(sep) < 2:
        return None
    rows = list(csv.reader(io.StringIO(text.strip()), delimiter=sep))
    head = rows[0]
    if len(set(head)) != len(head) or not all(h.strip() for h in head):
        return None
    if sum(len(r) == len(head) for r in rows) < 0.95 * len(rows):
        return None
    return [dict(zip(head, r, strict=False)) for r in rows[1:]]


def records(text: str) -> tuple[str, list, dict]:
    """(вид, записи, остальное). Вид: ``json`` — список объектов или значений, ``table`` — CSV, ``text`` — строки."""
    s = text.strip()
    if s[:1] in "[{":
        try:
            data = json.loads(s)
        except ValueError:
            data = None
            rows = []
            try:
                rows = [json.loads(x) for x in s.split("\n") if x.strip()]        # JSON по строкам; U+2028 — не строка
            except ValueError:
                pass
            if len(rows) > 1:
                return "json", rows, {}
        if isinstance(data, list):
            return "json", data, {}
        if isinstance(data, dict):
            got = _main_list(data)
            if got and len(got[1]) > 1:
                rest = {k: v for k, v in data.items() if not isinstance(v, (list, dict))}
                return "json", got[1], {"список": got[0], **rest}
            return "json", [{k: v} for k, v in data.items()], {}
    if rows := _table(s):
        return "table", rows, {}
    out: list[str] = []
    for line in s.splitlines():
        if len(line) <= LONG_LINE:
            if line.strip():
                out.append(line.rstrip())
            continue
        buf = ""
        for part in re.split(r"(?<=[.!?…])\s+", line):
            if buf and len(buf) + len(part) > LONG_LINE:
                out.append(buf)
                buf = ""
            buf = f"{buf} {part}".strip()
            while len(buf) > 2 * LONG_LINE:                # без знаков препинания: режем по длине
                out.append(buf[:LONG_LINE])
                buf = buf[LONG_LINE:]
        if buf:
            out.append(buf)
    return "text", out, {}


def schema(rows: list) -> list[dict]:
    """Поля записей: сколько заполнено, тип; мало разных значений — сами значения и сколько их."""
    objs = [r for r in rows if isinstance(r, dict)]
    if not objs or len(objs) < 0.5 * len(rows):
        return []
    names: dict[str, None] = {}
    for r in objs:
        for k in r:
            names.setdefault(str(k))
    out = []
    for name in list(names)[:60]:
        vals = [r[name] for r in objs if r.get(name) not in (None, "", [], {})]
        f = {"name": name, "filled": len(vals), "type": type(vals[0]).__name__ if vals else "пусто"}
        flat = [dump(v) for v in vals if not isinstance(v, (dict, list))]
        kinds: dict[str, int] = {}
        for v in flat:
            kinds[v] = kinds.get(v, 0) + 1
            if len(kinds) > 12:
                break
        if flat and len(kinds) <= 12 and len(kinds) < len(flat) and max(map(len, kinds)) <= 40:
            f["values"] = dict(sorted(kinds.items(), key=lambda x: -x[1]))
        elif flat and re.fullmatch(r"\d{4}-\d\d-\d\d.*", flat[0]):
            f["min"], f["max"] = min(flat)[:19], max(flat)[:19]
        out.append(f)
    return out


def speakers(rows: list) -> dict[str, int]:
    """Кто говорит в расшифровке («Анна: …», «00:12 Борис: …») и сколько реплик."""
    n: dict[str, int] = {}
    for r in rows:
        if isinstance(r, str) and (m := _SPEAKER.match(r)):
            n[m.group(1).strip()] = n.get(m.group(1).strip(), 0) + 1
    few = {k: v for k, v in n.items() if v > 1}
    return dict(sorted(few.items(), key=lambda x: -x[1])[:12]) if sum(few.values()) >= 0.3 * max(1, len(rows)) else {}


def summary(text: str, top: int = 5) -> dict:
    kind, rows, rest = records(text)
    out = {"kind": kind, "records": len(rows)}
    if rest:
        out["about"] = {k: clip(dump(v), 80) for k, v in list(rest.items())[:8]}
    if f := schema(rows):
        out["fields"] = f
    if who := speakers(rows):
        out["speakers"] = who
    heads = [clip(r, 80) for r in rows if isinstance(r, str) and re.match(r"#{1,4} \S", r)]
    if heads:
        out["headings"] = heads[:12]
    out["top"] = [clip(dump(r), SAMPLE) for r in rows[:top]]
    return out


def fields_line(fields: list[dict]) -> str:
    out = []
    for f in fields[:FIELDS]:
        if v := f.get("values"):
            out.append(f"{f['name']} ({', '.join(f'{k}: {n}' for k, n in list(v.items())[:6])})")
        elif "min" in f:
            out.append(f"{f['name']} ({f['min']} … {f['max']})")
        else:
            out.append(f["name"])
    more = f" и ещё {len(fields) - FIELDS}" if len(fields) > FIELDS else ""
    return "; ".join(out) + more
