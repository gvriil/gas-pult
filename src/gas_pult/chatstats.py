"""Показатели чатов по своей истории: чем кончаются ходы, скоро ли отвечает модель, удачны ли смены (P0 16.12).

Только чтение: ``conversations.sqlite3`` и журнал отправки (``outbox.py``). Текстов разговоров в выводе нет — номера,
модели, времена и счётчики. ``gas-pult chats stats [--days 14] [--json]`` — все чаты за период; ``gas-pult chats show
<чат>`` — один чат: его сессии, смены и последние ходы, чтобы по номеру найти, где сломалось.

Ход — от сообщения человека до следующего. Чем кончился — ``ENDS``. Процесс, убитый сразу после промежуточной фразы
агента, выглядит завершённым: причину конца журнал агента не хранит. Ответ другого агента на служебную просьбу пульта
(«прочитай переписку и продолжай») — тоже ход, но служебный (``Turn.service``): в счёт ходов человека он не идёт.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from gas_pult import humanize, models, sqlstore, transcripts, usage
from gas_pult.conversation import CLAUDE, Store, owner_mark

ENDS = {"done": "ответ получен", "failed": "отказ поставщика", "stopped": "остановил человек",
        "switched": "прерван сменой модели", "cut": "оборван на действии", "silent": "агент не ответил",
        "running": "идёт сейчас"}
NO_ANSWER = ("failed", "cut", "silent")
RUNNING = 1800.0                        # с: последний ход чата моложе — возможно, ещё идёт
LOGIN = {owner_mark(k): "по ключу" for k in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY")}   # иначе отметка аккаунта
PROVIDER = {"anthropic": "claude"}      # поставщик по id модели (usage.py) → профиль пульта
WHY = {"provider": "другой поставщик", "agent": "другой агент", "account": "другой аккаунт Claude",
       "lost": "журнала поставщика нет"}
API = {"in": "input_tokens", "out": "output_tokens", "cr": "cache_read_input_tokens",
       "cw": "cache_creation_input_tokens"}


@dataclass
class Turn:
    ses: int                            # сессия поставщика (conversations.sqlite3, session.id)
    msg: int                            # № сообщения человека
    at: float
    end: str = "silent"
    error: str = ""                     # вид отказа (humanize.ERRORS)
    model: str = ""                     # кто ответил на самом деле
    first: float | None = None          # с до первого слова или действия
    last: float = 0.0
    tools: int = 0
    open: list[tuple] = field(default_factory=list)      # действия без итога: выполнились или нет — неизвестно
    calls: list[tuple] = field(default_factory=list)
    agent: str = CLAUDE                 # чья программа вела сессию (harness)
    service: bool = False               # просьба пульта, а не человека
    use: Counter = field(default_factory=Counter)        # токены: in, out, cr, cw
    usd: float | None = None            # цена: счёт OpenRouter или оценка по тарифу; ни того, ни другого — None

    @property
    def who(self) -> str:
        """Кто отвечал: другой агент — он сам, у Claude Code — поставщик модели."""
        got = self.agent if self.agent != CLAUDE else usage.provider_of(self.model)
        return PROVIDER.get(got, got) or "—"


def _when(ts: str) -> float:
    """Время записи. Без пояса — UTC: так его пишут адаптеры других агентов (до минуты)."""
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return (t if t.tzinfo else t.replace(tzinfo=UTC)).timestamp()


def bills(data: Path) -> dict[str, float]:
    """Счета OpenRouter — их собирает «Расход» панели. Конец номера генерации — тот же, что у номера ответа."""
    try:
        d = json.loads((Path(data) / "openrouter-costs.json").read_text())
        return {g.rsplit("-", 1)[-1]: v for g, v in d.items() if v is not None}
    except (OSError, ValueError, AttributeError):
        return {}


def price(model: str, u: dict) -> float | None:
    """Оценка цены одного ответа по тарифу поставщика; без субагентов и наценки за часовой кэш."""
    prov = usage.provider_of(model)
    return usage.cost(model, {API[k]: v for k, v in u.items()}) if prov == "anthropic" else \
        models.estimate(prov, model, u)


def turns(con: sqlite3.Connection, conv: str, paid: dict[str, float] | None = None) -> list[Turn]:
    """Ходы чата по всем его сессиям. Текст читаем только у отказов — чтобы назвать причину. ``paid`` — ``bills``."""
    out, seen = [], set()
    for ses, agent, i, role, state, ts, model, meta, text in con.execute(
            """SELECT e.session, s.harness, m.id, m.role, m.state, m.ts, m.model, m.meta,
                      CASE WHEN m.role = 'assistant' AND m.meta LIKE '%"error"%' THEN m.text ELSE '' END
               FROM session s JOIN entry e ON e.session = s.id JOIN message m ON m.id = e.msg
               WHERE s.conv = ? AND m.state != 'void' ORDER BY s.n, s.id, e.pos""", (conv,)):
        if i in seen:
            continue
        seen.add(i)
        meta, at, cur = json.loads(meta) if meta else {}, _when(ts), out[-1] if out else None
        if role == "user" and state in ("", "taken") and not meta.get("stop"):
            out.append(Turn(ses, i, at, last=at, agent=agent))
        elif role == "mark" and agent != CLAUDE:         # служебная просьба пульта новому агенту
            out.append(Turn(ses, i, at, last=at, agent=agent, service=True))
        elif cur is None:
            continue
        elif role == "user" and meta.get("stop"):
            cur.end = "stopped"
        elif role == "note" and meta.get("kind") == "switch" and cur.end in ("silent", "cut"):
            cur.end = "switched"
        elif role in ("assistant", "tool"):
            cur.last = max(cur.last, at, _when(meta.get("done") or ""))
            cur.first = max(0.0, at - cur.at) if cur.first is None and at and cur.at else cur.first
            if role == "tool":
                call = (meta.get("name"), meta.get("arg"))
                cur.end, cur.tools = "cut", cur.tools + 1
                (cur.calls if "done" in meta else cur.open).append(call)
            elif meta.get("error"):
                cur.end, cur.error = "failed", humanize.error_key(text)
            else:
                cur.end = "done"
            if model and not model.startswith("<"):
                cur.model = model
            if u := meta.get("usage"):
                cur.use.update(u)
                usd = (paid or {}).get(str(meta.get("mid") or "").removeprefix("msg_"), price(model, u))
                cur.usd = cur.usd if usd is None else (cur.usd or 0) + usd
    if out and out[-1].end in ("silent", "cut") and time.time() - out[-1].last < RUNNING:
        out[-1].end = "running"
    return out


def same_model(profile: str, model: str, real: str) -> bool:
    """Ответила та модель, которую выбрали. Имя модели не задано — сверяем поставщика; шлюз без имени — не знаем, да."""
    real = real.split("[")[0].lower()
    if model:
        want = model.split("[")[0].lower()
        return want == real or (transcripts.is_claude_model(want) and want in real)
    got = usage.provider_of(real)
    return not got or profile not in models.BY_ID or PROVIDER.get(got, got) == profile


def switches(con: sqlite3.Connection, conv: str, since: float, done: list[Turn]) -> list[dict]:
    """Смены модели, аккаунта и агента: что передали и что ответила новая модель. Другой агент называет свою сессию сам
    и позже — она следующая в чате после прежней."""
    sid = {s: (i, n) for i, s, n in con.execute("SELECT id, sid, n FROM session WHERE conv = ?", (conv,))}
    nth = {n: i for i, n in sid.values()}
    out = []
    for at, old, new, why, profile, model, who, report in con.execute(
            """SELECT at, old, new, why, profile, model, who, report FROM switch WHERE conv = ? AND at >= ?
               ORDER BY id""", (conv, since)):
        rep = json.loads(report) if report else {}
        ses = sid.get(new, (0, 0))[0] or nth.get(sid.get(old, (0, -2))[1] + 1)
        t = next((t for t in done if (t.ses == ses if ses else t.at >= at)), None)
        before = [x for t2 in done if t2.ses == sid.get(old, (0, 0))[0] for x in t2.open]
        out.append({"at": at, "old": old, "new": new, "why": why, "profile": profile, "model": model, "who": who,
                    "messages": rep.get("messages"), "tokens": rep.get("tokens"), "budget": rep.get("budget"),
                    "context_error": rep.get("error"),
                    "end": t.end if t else "", "error": t.error if t else "", "first": t.first if t else None,
                    "answered_by": t.model if t else "",
                    "mismatch": bool(t and t.model and not same_model(profile, model, t.model)),
                    "repeated": sum(c in before for c in (t.calls + t.open)) if t else 0})
    return out


def _mid(xs: list[float], part: float = 0.5) -> float | None:
    return round(sorted(xs)[min(len(xs) - 1, int(len(xs) * part))], 1) if xs else None


def stats(data: Path, days: float = 14, now: float | None = None) -> dict:
    """Показатели всех чатов за ``days`` дней."""
    con, since = Store(data).db(), (time.time() if now is None else now) - days * 86400
    ends, errors, by, first, usd = Counter(), Counter(), defaultdict(Counter), defaultdict(list), Counter()
    moves: list[dict] = []
    convs, paid = [c for (c,) in con.execute("SELECT id FROM conversation")], bills(data)
    for conv in convs:
        all_turns = turns(con, conv, paid)
        for t in all_turns:
            if t.at < since or t.service:
                continue
            ends[t.end] += 1
            by[t.who][t.end] += 1
            usd[t.who] += t.usd or 0
            if t.error:
                errors[t.error] += 1
            if t.first is not None and t.end != "failed" and t.agent == CLAUDE:      # у остальных время — до минуты
                first[t.who].append(t.first)
        moves += switches(con, conv, since, all_turns)
    tried = [m for m in moves if m["end"] not in ("", "running", "switched")]    # не спросили или уже сменили снова
    try:
        sent = dict(sqlstore.connect(data).execute(
            "SELECT status, count(*) FROM outbox_messages WHERE created_at >= ? GROUP BY status", (since,)).fetchall())
    except (OSError, sqlite3.Error):
        sent = {}
    n = sum(ends.values()) - ends["running"]
    return {
        "days": days, "chats": len(convs), "turns": sum(ends.values()), "ends": dict(ends), "errors": dict(errors),
        "no_answer": round(sum(ends[x] for x in NO_ANSWER) / n, 4) if n else None,
        "providers": {p: {"turns": sum(c.values()), "done": c["done"], "no_answer": sum(c[x] for x in NO_ANSWER),
                          "first_p50": _mid(first[p]), "first_p90": _mid(first[p], 0.9),
                          "usd": round(usd[p], 2) or None}
                      for p, c in sorted(by.items(), key=lambda x: -sum(x[1].values()))},
        "switches": {"all": len(moves), "tried": len(tried), "ok": sum(m["end"] in ("done", "stopped") for m in tried),
                     "with_context": sum(bool(m["messages"]) for m in moves),
                     "context_errors": sum(bool(m["context_error"]) for m in moves),
                     "why": dict(Counter(m["why"] for m in moves)), "mismatch": sum(m["mismatch"] for m in moves),
                     "repeated": sum(m["repeated"] for m in moves),
                     "first_p50": _mid([m["first"] for m in tried if m["first"] is not None])},
        "sent": sent,
        "lost_journals": con.execute("SELECT count(*) FROM session WHERE lost > 0").fetchone()[0]}


def _share(a: int, b: int) -> str:
    return f"{a} из {b} ({a / b:.0%})" if b else "0"


def report(r: dict) -> str:
    """Показатели словами — для терминала."""
    n, s, sent = r["turns"], r["switches"], r["sent"]
    out = [f"За {r['days']:g} дн.: чатов в истории {r['chats']}, ходов {n}"]
    out += [f"  {ENDS[k]}: {_share(v, n)}" for k, v in sorted(r["ends"].items(), key=lambda x: -x[1])]
    if r["errors"]:
        names = {k: humanize.text(f"fail.{k}")["ru"] or k for k in r["errors"]}
        out.append("Отказы: " + "; ".join(f"{names[k]} — {v}" for k, v in sorted(r["errors"].items(),
                                                                                  key=lambda x: -x[1])))
    out.append("Кто отвечал (до первого слова: обычно / у медленных):")
    out += [f"  {p if p != '—' else 'не успел никто'}: ходов {x['turns']}, без ответа {x['no_answer']}, "
            f"{x['first_p50'] or '—'} с / {x['first_p90'] or '—'} с"
            + (f", ≈ {usage.money(x['usd'])} по ценам API" if x["usd"] else "") for p, x in r["providers"].items()]
    out.append(f"Смены модели, аккаунта, агента: {s['all']}; новая модель ответила — {_share(s['ok'], s['tried'])}; "
               f"с историей чата — {s['with_context']}; ответила не та модель — {s['mismatch']}; "
               f"повторено действий с неизвестным итогом — {s['repeated']}")
    out.append("Отправка: " + (", ".join(f"{k} {v}" for k, v in sorted(sent.items())) or "нет данных"))
    out.append(f"Журналов поставщика исчезло: {r['lost_journals']} — их чаты читаются из истории пульта")
    return "\n".join(out)


def login(s: dict) -> str:
    """Каким входом вели сессию: отметка аккаунта Claude (не сам id), ключ поставщика или свой вход другого агента."""
    own = s["owner"]
    return LOGIN.get(own, f"аккаунт Claude {own}") if own else "вход агента" if s["harness"] != CLAUDE else "вход —"


def sender(data: Path, con: sqlite3.Connection, conv: str, t: Turn) -> str:
    """Кто прислал сообщение хода — по журналу отправки: тот же чат, те же слова. Писали в терминале или запись уже
    стёрта — неизвестно."""
    text = con.execute("SELECT text FROM message WHERE id = ?", (t.msg,)).fetchone()[0]
    try:
        hit = sqlstore.connect(data).execute(
            """SELECT uid, src FROM outbox_messages WHERE chat_id = ? AND substr(trim(text), 1, 40) = ?
               ORDER BY abs(created_at - ?) LIMIT 1""", (conv, text.strip()[:40], t.at)).fetchone()
    except (OSError, sqlite3.Error):
        hit = None
    return f"{hit[0] or 'владелец'}" + (f" ({hit[1]})" if hit[1] else "") if hit else "—"


def show(data: Path, conv: str, last: int = 10) -> str:
    """Один чат для разбора сбоя: кто спросил, какой вход и адаптер, какой контекст получила новая модель, кто ответил,
    действия, время, токены, цена и причина отказа. Слов разговора нет; номера «№» находят запись в истории."""
    st = Store(data)
    con = st.db()
    title, project = con.execute("SELECT title, project FROM conversation WHERE id = ?", (conv,)).fetchone() or ("", "")
    done = turns(con, conv, bills(data))
    day = lambda t: time.strftime("%d.%m %H:%M:%S", time.localtime(t)) if t else "—"                   # noqa: E731
    out = [f"Чат {conv}" + (f" · {title}" if title else "") + (f" · проект {project}" if project else ""), "Сессии:"]
    for s in st.sessions(conv):
        n = con.execute("SELECT count(*) FROM entry WHERE session = ?", (s["id"],)).fetchone()[0]
        lost = con.execute("SELECT lost FROM session WHERE id = ?", (s["id"],)).fetchone()[0]
        out.append(f"  {s['harness']} {s['sid']} · {login(s)} · записей {n}"
                   + (" · журнала поставщика нет" if lost else ""))
    if moves := switches(con, conv, 0, done):
        out.append("Смены:")
    for m in moves:
        sent = f"передано сообщений {m['messages'] or 0}" + (
            f", {m['tokens']} токенов из {m['budget']}" if m["tokens"] and m["budget"] else "")
        out.append(f"  {day(m['at'])} → {m['profile']} {m['model']} · {WHY.get(m['why'], m['why'])} · выбрал "
                   f"{m['who'] or '—'} · {sent} · ответила {m['answered_by'] or '—'}"
                   + (" · НЕ ТА МОДЕЛЬ" if m["mismatch"] else ""))
    out.append("Последние ходы:")
    for t in [x for x in done if not x.service][-last:]:
        took = f"{t.last - t.at:.0f} с" if t.last > t.at else "—"
        did = ", ".join(f"{k} {v}" for k, v in Counter(str(n) for n, _ in t.calls + t.open).most_common())
        out.append(f"  №{t.msg} · {day(t.at)} · от {sender(data, con, conv, t)} · {ENDS[t.end]}"
                   + (f" ({t.error})" if t.error else "") + f" · {t.model or '—'} · {took} · действий {t.tools}"
                   + (f" ({did})" if did else "") + (f", без итога {len(t.open)}" if t.open else "")
                   + (f" · токенов {usage.short(t.use['in'] + t.use['cr'] + t.use['cw'])} → {usage.short(t.use['out'])}"
                      if t.use else "") + (f" · ≈ ${t.usd:.3f}" if t.usd else ""))
    return "\n".join(out)
