"""Фоновый разбор пространства (Background Digest Worker): новые чаты, заметки и расшифровки → черновики.

Один проход — одно пространство: база, папка журналов и папки файлов заданы запуском. Что делает проход:

- чат затих на ``QUIET`` секунд — итог чата: о чём просили и чем закончилось;
- обещания и поручения из чатов, заметок и расшифровок, для которых не нашлось задачи;
- закончилась неделя (или день) — черновик отчёта.

Работает правилами, без модели: тексты никуда не уходят, проход ничего не стоит. Чего проход не умеет — нарочно: сети,
отправки и записи куда-либо, кроме своей базы, в этом модуле нет (проверяет тест). Источники открываются на чтение.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta
from pathlib import Path

from gas_pult import secrets_guard
from gas_pult.workspace import drafts, kb, promises, shape, sources
from gas_pult.workspace import store as st

QUIET = 20 * 60                         # чат молчит столько — разговор закончен, можно подводить итог
BACK = 7 * 86400                        # первый проход смотрит на неделю назад, не на всю историю
BUDGET = 60                             # секунд на журналы за проход; остальное — в следующий
ASKS = 12
QUOTE = 300


def _clip(text: str, n: int = QUOTE) -> str:
    return shape.clip(" ".join(text.split()), n)


def _day(iso: str) -> str:
    """ГГГГ-ММ-ДД → ДД.ММ — для людей."""
    return ".".join(reversed(str(iso)[:10].split("-")[1:]))


def _seen(s: st.Store, src: str) -> tuple[int, int] | None:
    return s.con.execute("SELECT pos, mtime FROM seen WHERE ws = ? AND src = ?", (s.ws, src)).fetchone()


def _mark(s: st.Store, src: str, pos: int, mtime: int):
    s.con.execute("INSERT INTO seen VALUES (?,?,?,?) ON CONFLICT (ws, src) DO UPDATE SET pos = excluded.pos, "
                  "mtime = excluded.mtime", (s.ws, src, pos, mtime))


def _chat(s: st.Store, f: Path, msgs: list[dict]) -> bool:
    """Итог чата. Прошлый итог ещё не рассмотрен — дополняем его, рассмотрен — новый только о новом."""
    said = [m for m in msgs if m["who"] == "human" and sources.words_of(m)]
    if not said:
        return False
    n, old = 0, None
    while (d := drafts.by_key(s, f"chat:{f.stem}:{n}")) and d["state"] != "draft":
        n += 1
    old = d
    ref = lambda m, q: {"chat": f.stem, "project": f.parent.name, "message": m["id"], "ts": m["ts"],  # noqa: E731
                        "quote": _clip(q)}
    asks = [x for x in (old or {}).get("items", []) if x["label"] == "asked"]
    asks += [{"label": "asked", "text": _clip(w, 200), "ref": ref(m, w)} for m in said for w in [sources.words_of(m)]]
    more, end = max(0, len(asks) - ASKS), next((m for m in reversed(msgs) if m["who"] == "agent"), None)
    items = asks[:2] + asks[-(ASKS - 2):] if more else asks
    if end:
        items = [*items, {"label": "ended", "text": _clip(end["text"], 600), "ref": ref(end, end["text"])}]
    elif old:
        items = [*items, *(x for x in old["items"] if x["label"] == "ended")]
    said_all = (old or {}).get("said", 0) + len(said)
    first = (old or {}).get("from") or msgs[0]["ts"]
    title = (old or {}).get("title") or _clip(sources.words_of(said[0]), 100)
    return drafts.save(s, "chat", f"chat:{f.stem}:{n}", title,
                       {"items": items, "said": said_all, "more": (old or {}).get("more", 0) + more, "from": first,
                        "to": msgs[-1]["ts"]})


def _promise(s: st.Store, src: str, p: dict, ref: dict, tasks: list[dict] | None) -> bool:
    if tasks is not None and promises.task_for(p["text"], tasks):
        return False
    key = "promise:" + hashlib.sha256(f"{src}\n{' '.join(p['text'].lower().split())}".encode()).hexdigest()[:24]
    if drafts.by_key(s, key):
        return False
    return drafts.save(s, "promise", key, p["text"], {
        "what": p["kind"], "who": p["who"], "due": p["due"], "tasks_checked": tasks is not None,
        "items": [{"label": p["kind"], "text": p["text"], "ref": ref}]})


def _chats(s: st.Store, root: Path, tasks, now: float, budget: float, out: dict):
    stop = time.perf_counter() + budget
    for f in sources.journals(root):
        info = f.stat()
        src, was = f"chat:{f.parent.name}/{f.name}", None
        if info.st_mtime < now - BACK or ((was := _seen(s, src)) and was[0] >= info.st_size):
            continue
        if now - info.st_mtime < QUIET:
            out["waiting"] += 1
            continue
        pos = was[0] if was else 0
        if out["chats"] and time.perf_counter() > stop:
            out["left"] += 1
            continue
        msgs, end = sources.read_chat(f, pos)
        msgs = [m for m in msgs if m["ts"] >= now - BACK]
        s.con.execute("BEGIN IMMEDIATE")                    # черновики и отметка — вместе: обрыв не даст ни дублей,
        try:                                                # ни пропуска
            if msgs:
                out["chats"] += _chat(s, f, msgs)
            for m in msgs:
                if m["who"] == "human":
                    for p in promises.find(sources.words_of(m), m["ts"], orders=False):
                        out["promises"] += _promise(s, f.stem, p, {
                            "chat": f.stem, "project": f.parent.name, "message": m["id"], "ts": m["ts"],
                            "quote": _clip(p["text"])}, tasks)
            _mark(s, src, end, int(info.st_mtime))
            s.con.execute("COMMIT")
        except BaseException:
            s.con.execute("ROLLBACK")
            raise


def _notes(s: st.Store, roots: list[Path], tasks, now: float, out: dict):
    for root in roots:
        if not Path(root).is_dir():
            continue
        for f in kb.files(root):
            info = f.stat()
            if f.suffix.lower() not in sources.NOTES or info.st_mtime < now - BACK or info.st_size > kb.MAX_FILE:
                continue
            rel = f"{Path(root).name}/{f.relative_to(Path(root).resolve())}"
            src, sig = f"file:{rel}", info.st_mtime_ns // 1000
            was = _seen(s, src)
            if was and was == (info.st_size, sig):
                continue
            text = secrets_guard.redact(kb.text_of(f)[0])[0]
            for p in promises.find(text, info.st_mtime):
                out["promises"] += _promise(s, src, p, {"file": rel, "line": p["line"], "ts": info.st_mtime,
                                                        "quote": _clip(p["text"])}, tasks)
            _mark(s, src, info.st_size, sig)
            out["files"] += 1


def period(now: float, kind: str = "week") -> tuple[str, float, float]:
    """Последний закончившийся период: ``(ключ, начало, конец)``; неделя — с понедельника."""
    day = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "day":
        a, b = day - timedelta(days=1), day
        return f"report:{a:%Y-%m-%d}", a.timestamp(), b.timestamp()
    b = day - timedelta(days=day.weekday())
    a = b - timedelta(days=7)
    y, w, _ = a.isocalendar()
    return f"report:{y}-W{w:02d}", a.timestamp(), b.timestamp()


def _report(s: st.Store, tasks: list[dict] | None, now: float, kind: str) -> bool:
    key, a, b = period(now, kind)
    if drafts.by_key(s, key):
        return False
    rows = [d for state in ("draft", "accepted") for d in drafts.listing(s, state, 500)]
    chats = sorted((d for d in rows if d["kind"] == "chat" and a <= d["to"] < b), key=lambda d: d["to"])
    open_ = [d for d in rows if d["kind"] == "promise" and a <= d["items"][0]["ref"]["ts"] < b]
    if not chats and not open_:
        return False
    items = []
    for d in chats:
        end = next((x for x in d["items"] if x["label"] == "ended"), d["items"][-1])
        items.append({"label": "done", "text": f"{d['title']} — {_clip(end['text'], 200)}", "ref": end["ref"]})
    items += [{"label": "promise", "text": d["title"] + (f" (срок {_day(d['due'])})" if d["due"] else ""),
               "ref": d["items"][0]["ref"]} for d in open_]
    today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    items += [{"label": "overdue", "text": f"{t.get('title', '')} (срок {_day(t['due'])})",
               "ref": {"task": str(t["id"])}}
              for t in tasks or [] if t.get("due") and t["due"] < today and t.get("state") != "done"]
    title = f"Отчёт за {datetime.fromtimestamp(a):%d.%m}–{datetime.fromtimestamp(b - 1):%d.%m.%Y}"
    return drafts.save(s, "report", key, title, {"items": items, "from": a, "to": b,
                                                 "tasks_checked": tasks is not None})


def run(s: st.Store, chats: Path | None, roots: list[Path], tasks: list[dict] | None = None, *,
        report: str = "week", budget: float = BUDGET) -> dict:
    """Один проход. ``tasks`` — задачи этого пространства (``id, title, due, state``); ``None`` — списка нет, и
    черновики честно помечены «задачи не проверены»."""
    t0, now = time.perf_counter(), s.clock()
    out = {"chats": 0, "promises": 0, "files": 0, "report": 0, "waiting": 0, "left": 0}
    if chats and Path(chats).is_dir():
        _chats(s, Path(chats), tasks, now, budget, out)
    _notes(s, roots, tasks, now, out)
    if not out["left"]:                                     # разобрано не всё — отчёт был бы неполным
        out["report"] = int(_report(s, tasks, now, report))
    s.meta("digest_at", now)
    out["ms"] = round((time.perf_counter() - t0) * 1000)
    s.log("digest", **out)
    return out


def overview(s: st.Store) -> dict:
    """Для экрана: черновики, недавно решённые и когда был последний проход."""
    at = s.meta("digest_at")
    done = sorted(drafts.listing(s, "accepted", 20) + drafts.listing(s, "dismissed", 20), key=lambda d: -d["updated"])
    return {"items": drafts.listing(s), "recent": done[:20], "at": float(at) if at else 0}


def tasks_from(text: str) -> list[dict] | None:
    """Задачи со стандартного ввода: JSON-список или ничего (``None`` — не проверяли)."""
    got = json.loads(text) if text.strip() else None
    if got is not None and not isinstance(got, list):
        raise ValueError("задачи — список")
    return [t for t in got if isinstance(t, dict) and t.get("id")] if got is not None else None

