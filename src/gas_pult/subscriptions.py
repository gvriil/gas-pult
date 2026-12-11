"""«Подписки и лимиты» одним окном (GAS-78, владелец 08.12: «отрубилась подписка, система показала провал; заранее
знать по всем подпискам, когда кончаются»). 07.12 в 22:53 Claude Code ответил ошибкой ``oauth_org_not_allowed``
(подписка не оплачена) — предупреждения заранее не было. Только чтение, ничего не пишем и в сеть не ходим:

- ``registry`` — реестр сроков (markdown-таблицы с колонкой «Когда кончается»): дней до даты и уровень;
- ``claude_access`` — закрыт ли Claude Code: по хвостам журналов ``~/.claude/projects/*/*.jsonl`` (ошибка доступа
  новее последнего обычного ответа модели);
- ``week`` — неделя подписки Claude (``ctxsnap.limits``): кончится ли раньше сброса;
- ``report`` — всё вместе для ``GET /api/subscriptions`` (только владельцу) и экрана «Расход».

Разбор таблиц — общий с ``deadlines.py`` (экран «Сегодня»): ``_cells``, ``_plain``, ``DATE``. Только стандартная
библиотека.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
from pathlib import Path

from gas_pult import ctxsnap, transcripts
from gas_pult.deadlines import COL, DATE, _cells, _plain

URL = re.compile(r"https://[^\s|<>\"'`)\]]+")
NAME_MAX, AMOUNT_MAX = 120, 60
TAIL = 256 * 1024                                  # сколько читаем с конца каждого журнала
WINDOW = 48 * 3600                                 # журналы старше — не смотрим
BILLING = "https://claude.ai/settings/billing"
CLOSED_TEXT = "Подписка Claude не оплачена — Claude Code не может ей пользоваться"
RANK = {"bad": 3, "warn": 2, "info": 1, "ok": 0}   # «неизвестно» худшим не считается: иначе сводка всегда красная


def level(days: int | None) -> str:
    """bad — сегодня, завтра и просрочено; warn — до 3 дней; info — до недели; ok — дальше; unknown — даты нет."""
    if days is None:
        return "unknown"
    return "bad" if days <= 1 else "warn" if days <= 3 else "info" if days <= 7 else "ok"


def _cell(head: list[str], c: list[str], name: str) -> str:
    """Ячейка колонки ``name``; нет такой колонки или строка короче — пусто."""
    i = head.index(name) if name in head else -1
    return c[i] if 0 <= i < len(c) else ""


def _url(cell: str) -> str:
    m = URL.search(cell)
    return m[0].rstrip(".,;:!?") if m else ""


def registry(path: str, today: dt.date | None = None) -> list[dict]:
    """Строки таблиц реестра с колонкой «Когда кончается»: name, date (ISO или ""), days (до даты; минус — просрочено),
    amount (до 60 знаков), url (первая ссылка https из колонки «Где»), level. Нет даты («не найдено», «—») — тоже
    строка: level "unknown" — «дата не известна». Файла нет — пустой список."""
    today = today or dt.date.today()
    try:
        text = Path(os.path.expanduser(path)).read_text(encoding="utf-8", errors="replace") if path else ""
    except (OSError, ValueError):
        return []
    out, head = [], None
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            head = None
            continue
        cells = _cells(line)
        if head is None:                                 # первая строка таблицы — заголовок; берём таблицы сроков
            head = cells if COL in cells else []
            continue
        if not head or set("".join(cells)) <= set("-: "):   # чужая таблица или строка-разделитель |---|
            continue
        c = cells + [""] * (len(head) - len(cells))
        name = _plain(c[0])[:NAME_MAX]
        if not name:
            continue
        date, days = "", None
        if m := DATE.search(_cell(head, c, COL)):
            try:
                d = dt.date(int(m[3]), int(m[2]), int(m[1]))
                date, days = d.isoformat(), (d - today).days
            except ValueError:                           # 31.02.2027 — дата не известна
                pass
        out.append({"name": name, "date": date, "days": days, "level": level(days),
                    "amount": _plain(_cell(head, c, "Сколько стоит"))[:AMOUNT_MAX],
                    "url": _url(_cell(head, c, "Где"))})
    return out


_seen: dict[str, tuple] = {}                         # файл → ((mtime, размер), ошибка, ответ): хвост не читаем заново


def _epoch(entry: dict, fallback: float) -> float:
    try:
        return dt.datetime.fromisoformat(str(entry.get("timestamp"))).timestamp()
    except ValueError:
        return fallback


def _is_denied(e: dict) -> bool:
    if not e.get("isApiErrorMessage"):
        return False
    msg = e.get("message")
    return e.get("error") == "oauth_org_not_allowed" or "payment is past due" in transcripts.text_of(
        msg.get("content") if isinstance(msg, dict) else "")


def _scan(f: Path, mtime: float) -> tuple[float, float]:
    """Время самой свежей ошибки доступа и самого свежего ответа модели Claude в хвосте журнала (0 — нет)."""
    with f.open("rb") as fh:
        size = fh.seek(0, os.SEEK_END)
        fh.seek(max(0, size - TAIL))
        data = fh.read()
    lines = data.split(b"\n")
    if size > TAIL:
        lines = lines[1:]                                # первая строка хвоста оборвана
    err = ok = 0.0
    for raw in reversed(lines):                          # с конца: нужны только самые свежие
        if err and ok:
            break
        want_err = not err and (b'"isApiErrorMessage":true' in raw or b'"isApiErrorMessage": true' in raw)
        want_ok = not ok and b'"claude-' in raw
        if not (want_err or want_ok):
            continue
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        if want_err and _is_denied(e):
            err = _epoch(e, mtime)
        elif want_ok and e.get("type") == "assistant" and not e.get("isApiErrorMessage") and isinstance(
                e.get("message"), dict) and str(e["message"].get("model") or "").startswith("claude-"):
            ok = _epoch(e, mtime)
    return err, ok


def claude_access(root: Path | None = None, now: float | None = None) -> dict:
    """Закрыт ли Claude Code на подписке: ошибка доступа (``oauth_org_not_allowed`` или «payment is past due»)
    новее последнего обычного ответа модели в журналах за 48 часов → {state: "closed", at, text, url}; иначе
    {state: "ok", at — время последнего ответа}. ``<synthetic>`` ответом модели не считается."""
    now = time.time() if now is None else now
    base = root if root is not None else transcripts.CLAUDE_PROJECTS
    err = ok = 0.0
    seen = 0
    live = set()
    try:
        files = list(Path(base).glob("*/*.jsonl"))
    except OSError:
        files = []
    for f in files:
        try:
            st = f.stat()
            if now - st.st_mtime > WINDOW:
                continue
            key, hit = str(f), _seen.get(str(f))
            if not hit or hit[0] != (st.st_mtime_ns, st.st_size):
                hit = _seen[key] = ((st.st_mtime_ns, st.st_size), *_scan(f, st.st_mtime))
            live.add(key)
        except OSError:
            continue
        seen += 1
        err, ok = max(err, hit[1]), max(ok, hit[2])
    for k in set(_seen) - live:                          # ушедшие и устаревшие файлы из памяти убираем
        _seen.pop(k, None)                               # параллельные запросы: ключ мог уйти уже
    if err and err > ok:
        try:
            cred = Path(base).parent / ".credentials.json"
            if cred.is_file() and cred.stat().st_mtime > err:
                return {"state": "unknown", "reason": "вход в Claude обновился после прошлой ошибки"}
        except OSError:
            pass
        return {"state": "closed", "at": err, "text": CLOSED_TEXT, "url": BILLING}
    if not (err or ok):
        return {"state": "unknown", "reason": "не проверено: за 48 часов нет ответов Claude в журналах"
                if not seen else "не проверено: в журналах нет ответов моделей Claude"}
    return {"state": "ok", "at": ok, "hint": "по последнему ответу Claude; ответы через ключ API не отличаются"}


def week(lim: dict | None = None, now: float | None = None) -> dict | None:
    """Неделя подписки Claude из лимитов (``ctxsnap.limits``): used, proj (к сбросу при нынешнем темпе, %),
    resets_at, out_at (когда кончится, если раньше сброса), level: bad — кончится раньше сброса, warn — прогноз
    выше 100 % или занято 70 % и больше. Нет данных — None."""
    now = time.time() if now is None else now
    try:
        lim = ctxsnap.limits(now=now) if lim is None else lim
        w = ctxsnap.week(((lim or {}).get("limits") or {}).get("seven_day"), now)
    except (AttributeError, TypeError, ValueError, KeyError) as e:
        return {"level": "unknown", "reason": f"не проверено: лимиты не читаются ({type(e).__name__})"}
    if not w:
        return None
    lv = "bad" if w["out_at"] else "warn" if (w["proj"] or 0) > 100 or w["used"] >= 70 else "ok"
    return {"used": w["used"], "proj": w["proj"], "resets_at": w["resets_at"], "out_at": w["out_at"], "level": lv}


def paths(cfg) -> list[str]:
    """Где реестр сроков: ``GAS_PULT_DEADLINES``, иначе ``deadlines_file``, иначе прежний список ``deadlines``
    (его читает и экран «Сегодня»: отдельной настройки заводить не нужно)."""
    one = os.environ.get("GAS_PULT_DEADLINES", "").strip() or getattr(cfg, "deadlines_file", "") or ""
    return [one] if one else [p for p in getattr(cfg, "deadlines", None) or [] if p]


def report(cfg, today: dt.date | None = None) -> dict:
    """Всё одним ответом: доступ Claude, неделя, строки реестра (просроченные и ближайшие сверху, «дата не известна»
    в конце) и худший уровень (bad | warn | info | ok)."""
    items, reasons = [], []
    for p in paths(cfg):
        try:
            items += registry(p, today)
        except Exception as e:                           # битый реестр не роняет остальное
            reasons.append(f"не проверено: реестр не читается ({type(e).__name__})")
    items.sort(key=lambda x: (x["days"] is None, x["days"] if x["days"] is not None else 0))   # sort устойчив
    try:
        acc = claude_access()
    except Exception as e:
        acc = {"state": "unknown", "reason": f"не проверено: журналы не читаются ({type(e).__name__})"}
    try:
        wk = week()
    except Exception as e:
        wk = {"level": "unknown", "reason": f"не проверено: лимиты не читаются ({type(e).__name__})"}
    levels = [x["level"] for x in items] + ([wk["level"]] if wk else []) + (["bad"] if acc["state"] == "closed" else [])
    out = {"access": acc, "week": wk, "items": items, "worst": max(["ok", *levels], key=lambda v: RANK.get(v, 0))}
    return {**out, "items_reason": "; ".join(reasons)} if reasons else out
