"""Экран «Обзор» (GAS-79, владелец 08.12): одно место, где видно состояние всей системы — что работает, что нет, что
нестабильно, расход и лимиты, что система восстановила сама и где нужно решение владельца. «Для каждого показателя
должны существовать источник, время последнего обновления и возможность перейти к деталям… Если состояние неизвестно,
показывай «Не проверено»».

Только чтение и без сети: ``build`` собирает ответ ``GET /api/overview`` из того, что уже лежит на диске. Окна агентов
(«Сейчас выполняется», «Остановилось») панель берёт из своего списка сессий — сюда они не дублируются.

- **Файл сборщика** (формат v1 ниже): ``GAS_PULT_STATUS_FILE``, иначе ``status_file`` в config.toml, иначе
  ``~/.local/state/system-status/status.json``. Файла нет — его разделов нет (у клиента пульта сборщика может не
  быть); старше ``STALE`` — его пункты «Не проверено (данные устарели, N мин)»; не читается или другая версия —
  пункт «Сборщик состояния» не работает.
- **Пульт**: отметки жизни ``heartbeat-bot`` / ``heartbeat-web`` (``alerts.beat``), самопроверка поставщиков
  (``selftest.json``) и отметки «нет денег» (``balance``), подключения — ``connhealth.json`` (проверка вызовом) и
  ``connwatch_state.json`` (рукопожатие), лимиты подписки (``ctxsnap``) и расхода (``usage``), реестр сроков
  (``subscriptions.registry``) и доступ Claude Code к подписке (``subscriptions.claude_access``), расход (``spend`` и
  итог дня из журналов), запасные переключения (``fallback_log`` в state.json),
  события подключений и ошибки панели (``chat-events.jsonl``), задачи «ждут вас» (``tasks``).

Честность: «работает» — только со временем проверки. Статус не из списка, нет времени проверки или проверка старше
своего срока — «Не проверено» (``unknown``) с причиной ``note``; неизвестное худшим не считается — иначе сводка всегда
красная. Тексты пульта — из словарей панели (``web/i18n``, ключи ``ov.*``), язык — параметр ``lang``.

Формат файла сборщика v1::

    {"version": 1, "generated_at": "ISO8601", "host": "ubuntu",
     "sections": [{"id": "infra|agents|models|processes|projects|finance|security|incidents|integrations",
       "title": "…", "items": [{"id": "…", "title": "…", "status": "ok|warn|bad|unknown", "value": "…",
         "detail": "…", "source": "…", "checked_at": "ISO8601", "action": {"text": "…", "url": "…"} | null,
         "history": [[unix_ts, число], …] | null}]}],
     "events": [{"at": "ISO8601", "level": "bad|warn|info|recovered", "title": "…", "source": "…"}],
     "decisions": [{"title": "…", "why": "…", "action": "…", "url": "…"}]}

Пункт поставщика — ``id`` вида ``prov.<поставщик>.<что>`` (``prov.claude.access``): по нему блок «Поставщики и
окна» знает, к какому поставщику пункт относится. Один показатель — один раз: если свежий файл уже показывает
показатель пульта (тот же источник и имя, подтверждённый статус со временем проверки), пункт пульта не добавляется;
решение пульта убирается, только если такое же решение есть в файле.

Только стандартная библиотека.
"""

from __future__ import annotations

import functools
import json
import math
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from gas_pult import balance, ctxsnap, humanize, models, selftest, spend, store, subscriptions, usage
from gas_pult.alerts import route as api_route
from gas_pult.secrets_guard import redact

ENV = "GAS_PULT_STATUS_FILE"
DEFAULT = "~/.local/state/system-status/status.json"
VERSION = 1
STALE = 15 * 60                      # с: файл сборщика старше — его пункты «Не проверено (данные устарели)»
BEAT_OK = 3 * 60                     # с: отметка жизни службы пишется раз в минуту; старше трёх минут — не отвечает
SELFTEST_FRESH = 2 * 86400           # с: самопроверка поставщиков — раз в сутки; старше двух суток — не проверено
WATCH_FRESH = 2 * 3600               # с: сторож подключений — раз в 30 минут; старше двух часов — не проверено
PROBE_FRESH = 86400                  # с: проверка вызовом (connhealth) — свежая сутки
RECENT = 7 * 86400                   # с: события и «Восстановлено само» — за неделю
DAY = 86400
TAIL = 512 * 1024                    # байт с конца chat-events.jsonl: события подключений и ошибки панели
MAX_BYTES = 4 << 20                  # файл сборщика больше — не читаем
SECTIONS = ("infra", "agents", "models", "processes", "projects", "finance", "security", "incidents", "integrations")
STATUSES = ("bad", "warn", "unknown", "ok")              # порядок внутри раздела: сначала то, что требует внимания
LEVELS = ("bad", "warn", "info", "recovered")
HARNESS = {"claude": "Claude Code", "pi": "Pi", "opencode": "OpenCode", "hermes": "Hermes", "codex": "Codex"}
MAX = {"sections": 20, "items": 200, "events": 200, "decisions": 50, "history": 500, "tasks": 50}
CUT = {"id": 80, "title": 160, "value": 80, "detail": 600, "source": 200, "why": 400, "action": 80, "host": 60}
SAFE_URL = re.compile(r"(?:https?://|/(?![/\\]))[^\s<>\"'`\\]*")
PAY = ("оплат", "оплач", "billing", "unpaid", "pay")      # решение сборщика об оплате Claude
CONN = {"ok": "ok", "degraded": "warn", "needs_reauth": "bad", "failed": "bad"}   # connhealth → статус обзора
WATCH = {"ok": "ok", "needs_auth": "bad", "failed": "bad"}                       # connwatch → статус обзора


# ---------- словарь панели ----------
@functools.lru_cache(maxsize=2)
def _dict(lang: str) -> dict:
    return humanize.dictionary(lang)


def tr(lang: str, key: str, **kw) -> str:
    """Текст из словаря панели (``web/i18n/<lang>.json``); нет ключа в языке — русский, нет и там — сам ключ."""
    s = _dict(lang).get(key) or _dict("ru").get(key) or key
    for k, v in kw.items():
        s = s.replace("{" + k + "}", str(v))
    return s


# ---------- разбор полей файла сборщика ----------
def text(v, n: int) -> str:
    """Строка без лишних пробелов, не длиннее ``n`` (длиннее — с «…»); число — строкой; остальное — пусто."""
    if v is None or isinstance(v, bool):
        return ""
    if isinstance(v, (int, float)):
        v = str(v).removesuffix(".0") if math.isfinite(v) else ""
    if not isinstance(v, str):
        return ""
    s = " ".join(v.split())
    return s[: n - 1] + "…" if len(s) > n else s


def when(v, now: float | None = None) -> float | None:
    """ISO 8601 (или время Unix) → время Unix. Не время, раньше 2000 года или в будущем дальше 5 минут — None:
    такой отметке «проверено» верить нельзя. Время без пояса — местное время сервера."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        t = float(v)
    elif isinstance(v, str) and v.strip():
        try:
            t = datetime.fromisoformat(v.strip().replace("Z", "+00:00")).timestamp()
        except (ValueError, OverflowError, OSError):
            return None
    else:
        return None
    if not math.isfinite(t) or t < 946684800 or (now is not None and t > now + 300):
        return None
    return t


def link(v) -> str:
    """Ссылка действия: только http(s) или путь панели от корня (не «//…»); остальное (javascript: и т. п.) — пусто."""
    s = v.strip() if isinstance(v, str) else ""
    return s if len(s) <= 500 and SAFE_URL.fullmatch(s) else ""


def ident(v, fallback: str) -> str:
    s = re.sub(r"[^\w.:-]+", "-", text(v, CUT["id"])).strip("-")
    return s or fallback


def history(v) -> list[list[float]] | None:
    """[[время Unix, число], …] по времени; не больше ``MAX["history"]`` последних; меньше двух точек — None."""
    if not isinstance(v, list):
        return None
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)   # noqa: E731
    pts = [[float(p[0]), float(p[1])] for p in v[-4 * MAX["history"]:]
           if isinstance(p, (list, tuple)) and len(p) == 2 and num(p[0]) and num(p[1])]
    pts.sort(key=lambda p: p[0])
    pts = pts[-MAX["history"]:]
    return pts if len(pts) >= 2 else None


def action(v) -> dict | None:
    if not isinstance(v, dict):
        return None
    t, u = text(v.get("text"), CUT["action"]), link(v.get("url"))
    return {"text": t or u, "url": u} if t or u else None


def item(raw, now: float) -> dict | None:
    """Пункт файла сборщика. Статус не из списка — ``unknown`` («статус не указан»); «работает» без времени
    проверки — ``unknown`` («нет времени проверки»)."""
    if not isinstance(raw, dict) or not (title := text(raw.get("title"), CUT["title"])):
        return None
    given, at = raw.get("status"), when(raw.get("checked_at"), now)
    st, note = (given, None) if given in STATUSES else ("unknown", {"code": "status"})
    if st == "ok" and at is None:
        st, note = "unknown", {"code": "no_time"}
    elif st == "ok" and not text(raw.get("source"), CUT["source"]):
        st, note = "unknown", {"code": "no_source"}                  # источник — обязателен (владелец 08.12)
    out = {"id": ident(raw.get("id"), ident(title, "item")), "title": title, "status": st,
           "value": text(raw.get("value"), CUT["value"]), "detail": text(raw.get("detail"), CUT["detail"]),
           "source": text(raw.get("source"), CUT["source"]), "checked_at": at, "action": action(raw.get("action")),
           "history": history(raw.get("history")), "origin": "file"}
    if note:
        out["note"] = note
    return out


def outdated(it: dict, age: int | None) -> dict:
    """Файл сборщика устарел: пункт — «Не проверено (данные устарели, N мин)», прежний статус — в ``was``; нет
    времени сборки — «в файле нет времени сборки»."""
    if it["status"] != "unknown":
        it["was"] = it["status"]
    it["status"] = "unknown"
    it["note"] = {"code": "stale", "n": age} if age is not None else {"code": "no_gen"}
    return it


def path(cfg=None) -> Path:
    """Где файл сборщика: ``GAS_PULT_STATUS_FILE``, иначе ``status_file`` из config.toml, иначе по умолчанию."""
    raw = os.environ.get(ENV, "").strip() or str(getattr(cfg, "status_file", "") or "").strip() or DEFAULT
    return Path(os.path.expanduser(raw))


def read_status(p: Path, now: float) -> dict:
    """Файл сборщика → ``state``: missing (нет файла) · invalid (не читается, не та версия; ``error`` — код причины) ·
    stale (старше ``STALE`` или без ``generated_at``) · ok. Пункты, события и решения — уже очищенные."""
    out = {"state": "missing", "name": p.name, "generated_at": None, "age_min": None, "host": "", "error": None,
           "sections": [], "events": [], "decisions": []}
    try:
        with open(p, "rb") as f:                           # предел — в самом чтении: файл могли подменить после stat
            raw, mtime = f.read(MAX_BYTES + 1), os.fstat(f.fileno()).st_mtime
    except FileNotFoundError:
        return out
    except OSError:
        return {**out, "state": "invalid", "error": {"code": "read"}}
    if len(raw) > MAX_BYTES:
        return {**out, "state": "invalid", "error": {"code": "big"}}
    try:
        d = json.loads(raw)
    except (ValueError, RecursionError):
        return {**out, "state": "invalid", "error": {"code": "json"}}
    if not isinstance(d, dict):
        return {**out, "state": "invalid", "error": {"code": "shape"}}
    if d.get("version") != VERSION:
        return {**out, "state": "invalid", "error": {"code": "version", "v": text(d.get("version"), 20) or "—"}}
    gen = when(d.get("generated_at"), now)
    if gen is not None:
        gen = min(gen, mtime)                              # файл не новее своей записи на диск
    age = None if gen is None else max(0, int((now - gen) // 60))
    stale = gen is None or now - gen > STALE
    out.update(state="stale" if stale else "ok", generated_at=gen, age_min=age, host=text(d.get("host"), CUT["host"]))
    for s in (d.get("sections") if isinstance(d.get("sections"), list) else [])[: MAX["sections"]]:
        if not isinstance(s, dict):
            continue
        sid = ident(s.get("id"), "")
        items, seen = [], set()
        for x in (s.get("items") if isinstance(s.get("items"), list) else [])[: MAX["items"]]:
            if (it := item(x, now)) and it["id"] not in seen:
                seen.add(it["id"])
                if gen is not None and it["checked_at"] and it["checked_at"] > gen:
                    it["checked_at"] = gen                 # проверено не позже, чем собран файл
                items.append(outdated(it, age) if stale else it)
        if sid and items:
            out["sections"].append({"id": sid, "title": text(s.get("title"), CUT["title"]) or sid, "items": items})
    for e in (d.get("events") if isinstance(d.get("events"), list) else [])[: MAX["events"]]:
        if isinstance(e, dict) and (at := when(e.get("at"), now)) and (title := text(e.get("title"), CUT["title"])):
            out["events"].append({"at": at, "level": e.get("level") if e.get("level") in LEVELS else "info",
                                  "title": title, "source": text(e.get("source"), CUT["source"]), "origin": "file"})
    for x in (d.get("decisions") if isinstance(d.get("decisions"), list) else [])[: MAX["decisions"]]:
        if isinstance(x, dict) and (title := text(x.get("title"), CUT["title"])):
            out["decisions"].append({"kind": "file", "title": title, "why": text(x.get("why"), CUT["why"]),
                                     "action": text(x.get("action"), CUT["action"]), "url": link(x.get("url")),
                                     "source": p.name, **({"stale": age if age is not None else -1} if stale else {})})
    return out


# ---------- источники пульта ----------
def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if math.isfinite(x) else None


def stamp(v, now: float) -> float | None:
    """Отметка времени из файлов пульта: число, конечное, не раньше 2000 года и не из будущего (дальше 5 минут)."""
    x = _num(v)
    return x if x is not None and 946684800 <= x <= now + 300 else None


def clean(v, n: int = 200) -> str:
    """Текст ошибки — без секретов (``secrets_guard.redact``) и не длиннее ``n``."""
    return text(redact(text(v, 2000))[0], n)


def mk(iid: str, title: str, status: str, *, value: str = "", detail: str = "", source: str = "",
       checked_at: float | None = None, action: dict | None = None, note: dict | None = None, **extra) -> dict:
    out = {"id": iid, "title": title, "status": status, "value": value, "detail": detail, "source": source,
           "checked_at": checked_at, "action": action, "history": None, "origin": "pult", **extra}
    if note:
        out["note"] = note
    return out


def collector_item(f: dict, t) -> dict | None:
    """«Сборщик состояния»: свежий — работает, устарел — нестабильно, не читается — не работает; нет файла — нет."""
    if f["state"] == "missing":
        return None
    base = {"source": f["name"], "checked_at": f["generated_at"]}
    if f["state"] == "invalid":
        err = f["error"] or {"code": "read"}
        return mk("status.file", t("ov.it.collector"), "bad", detail=t("ov.col." + err["code"], v=err.get("v", "")),
                  **base)
    if f["state"] == "stale":
        n = "?" if f["age_min"] is None else f["age_min"]
        return mk("status.file", t("ov.it.collector"), "warn", detail=t("ov.col.stale", n=n), **base)
    return mk("status.file", t("ov.it.collector"), "ok", detail=t("ov.col.ok", n=f["age_min"], host=f["host"] or "—"),
              **base)


def beat_item(data: Path, name: str, title: str, now: float, t) -> dict:
    """Отметка жизни службы пульта (``alerts.beat``): «время_Unix ISO» раз в минуту."""
    p = data / f"heartbeat-{name}"
    try:
        at = stamp(p.read_text().split()[0], now)
    except (OSError, ValueError, IndexError):
        at = None
    if at is None:
        return mk("pult." + name, title, "unknown", detail=t("ov.beat.none"), source=p.name, note={"code": "no_beat"})
    if now - at <= BEAT_OK:
        return mk("pult." + name, title, "ok", detail=t("ov.beat.ok"), source=p.name, checked_at=at)
    return mk("pult." + name, title, "bad", detail=t("ov.beat.late", n=int((now - at) // 60)), source=p.name,
              checked_at=at)


def model_items(data: Path, state: dict, now: float, t) -> list[dict]:
    """Поставщики моделей с ключом: суточная самопроверка (selftest.json) и отметка «нет денег» (balance)."""
    pub = selftest.public(data, state)                     # сбой — пункт «не проверено» (``safe`` в ``build``)
    broke = balance.marked(state, now)
    out = []
    for p in pub["profiles"]:
        pid, at = p["id"], stamp(p.get("t"), now)
        base = {"source": "selftest.json", "profile": pid,
                "action": {"text": t("ov.act.models"), "go": "go:models"}}
        if pid in broke:
            out.append(mk("model." + pid, p["title"], "bad", value=t("ov.mod.money"), detail=t("ov.mod.money.d"),
                          checked_at=stamp(broke[pid], now), **{**base, "source": "state.json · no_balance"}))
            continue
        if not at:
            out.append(mk("model." + pid, p["title"], "unknown", detail=t("st.never"), note={"code": "never"}, **base))
            continue
        checks = p.get("checks") or {}
        failed = [c for c in pub["checks"] if not checks.get(c)]
        st = "ok" if p["ok"] else "bad"
        value = t("ov.mod.n", n=len(pub["checks"]) - len(failed), of=len(pub["checks"]))
        detail = t("ov.mod.ok") if st == "ok" else t("ov.mod.bad", what=", ".join(t("st.check." + c) for c in failed))
        if p.get("error"):
            detail += " " + t("st.err", text=clean(p["error"]))
        if now - at > SELFTEST_FRESH:                      # самопроверка не шла двое суток — результату не верим
            out.append(mk("model." + pid, p["title"], "unknown", value=value, detail=detail, checked_at=at,
                          note={"code": "old"}, was=st, **base))
            continue
        out.append(mk("model." + pid, p["title"], st, value=value, detail=detail, checked_at=at, **base))
    return out


def _conn_title(key: str) -> str:
    h, _, name = key.partition(":")
    return f"{name} · {HARNESS.get(h, h)}" if name else key


def conn_items(data: Path, now: float, t) -> list[dict]:
    """Подключения: ``connhealth.json`` (проверка вызовом — сильнее) и ``connwatch_state.json`` (рукопожатие
    ``… mcp list`` раз в 30 минут). Оба свежие и спорят — «нестабильно», если плохой ответ старше хорошего.
    «ok» в connhealth без времени проверки — это значение по умолчанию при заведении, не проверка."""
    dict_of = lambda x: x if isinstance(x, dict) else {}                                     # noqa: E731
    ch = dict_of(dict_of(store.load_json(data / "connhealth.json")).get("conns"))
    cw_st = dict_of(store.load_json(data / "connwatch_state.json"))
    cw, checked = dict_of(cw_st.get("conns")), stamp(cw_st.get("checked"), now)
    per = any(isinstance(v, dict) and "at" in v for v in cw.values())   # сторож пишет время каждого подключения
    keys = list(dict.fromkeys(k for src in (ch, cw) for k in src if isinstance(src[k], dict)))
    out = []
    for k in keys:
        a, b = ch.get(k) if isinstance(ch.get(k), dict) else None, cw.get(k) if isinstance(cw.get(k), dict) else None
        if a and a.get("status") == "disabled":
            continue                                       # выключено владельцем — не показатель
        got = []                                           # (статус, время, подробность, источник)
        if a and (at := stamp(a.get("last_check"), now)) and now - at <= PROBE_FRESH and a.get("status") in CONN:
            d = {"ok": t("ov.conn.ok"), "degraded": t("ov.conn.degraded"), "needs_reauth": t("ov.conn.auth"),
                 "failed": t("ov.conn.failed", err=clean(a.get("last_error")) or "—")}
            got.append((CONN[a["status"]], at, d[a["status"]], "connhealth.json"))
        b_at = (stamp(b.get("at"), now) if per else checked) if b else None   # прежний сторож — общее время прохода
        if b and b_at and now - b_at <= WATCH_FRESH and b.get("state") in WATCH:
            d = {"ok": t("ov.conn.hand"), "needs_auth": t("ov.conn.auth"), "failed": t("ov.conn.down")}
            got.append((WATCH[b["state"]], b_at, d[b["state"]], "connwatch_state.json"))
        tid = str((a or {}).get("owner_task_id") or (b or {}).get("task") or "")
        act = ({"text": t("ov.act.task"), "task": tid} if tid else
               {"text": t("ov.act.conns"), "go": "go:integrations"})
        title = _conn_title(k)
        if not got:
            last = max([x for x in (stamp((a or {}).get("last_check"), now), b_at) if x] or [0]) or None
            out.append(mk("conn." + k, title, "unknown", detail=t("ov.conn.none"), checked_at=last,
                          source=" · ".join(s for s, x in (("connhealth.json", a), ("connwatch_state.json", b)) if x),
                          note={"code": "old" if last else "never"}, action=act))
            continue
        got.sort(key=lambda g: -g[1])                       # новее — первым
        rank = {"ok": 0, "warn": 1, "bad": 2}
        worst = max(got, key=lambda g: rank[g[0]])
        st = worst[0]
        if len(got) == 2 and st == "bad" and got[0][0] == "ok" and got[0][1] > worst[1]:
            st = "warn"                                    # плохое — раньше хорошего: было и прошло или мигает
        detail = " ".join(dict.fromkeys(g[2] for g in got))
        out.append(mk("conn." + k, title, st, detail=detail, checked_at=got[0][1],
                      source=" · ".join(g[3] for g in got), action=act if st != "ok" else
                      {"text": t("ov.act.conns"), "go": "go:integrations"}))
    return out


def limit_items(state: dict, cost: dict | None, now: float, t, lim: dict | None = None) -> list[dict]:
    """Лимиты: подписка Claude (5 часов и неделя — снимок строки статуса, ``ctxsnap``) и дневной лимит расхода
    (``usage.limits``), сессии на паузе по расходу. Нет данных — пункта нет (у клиента может не быть подписки)."""
    out = []
    lim = ctxsnap.limits(now=now) if lim is None else lim
    got = (lim or {}).get("limits") or {}
    if (x := got.get("five_hour")) and x.get("used") is not None:
        used = int(x["used"])
        st = "bad" if used > ctxsnap.BAD else "warn" if used >= ctxsnap.WARN else "ok"
        out.append(mk("limit.five_hour", t("ov.lim.5h"), st, value=f"{used} %", detail=t("ov.lim.5h.d"),
                      source="claude-ctx", checked_at=_num(lim.get("at")), profile="claude",
                      meter={"used": used, "of": 100, "unit": "%", "resets_at": _num(x.get("resets_at"))}))
    w = lim.get("week") if lim else None
    if w and w.get("used") is not None:
        st = "bad" if w.get("out_at") else "warn" if (w.get("proj") or 0) > 100 or w["used"] >= 70 else "ok"
        detail = t("ov.lim.week.proj", n=w["proj"]) if w.get("proj") is not None else t("ov.lim.week.early")
        out.append(mk("limit.seven_day", t("ov.lim.week"), st, value=f"{w['used']} %", detail=detail,
                      source="claude-ctx", checked_at=_num(lim.get("at")), profile="claude",
                      meter={"used": w["used"], "of": 100, "unit": "%", "resets_at": w.get("resets_at"),
                             "proj": w.get("proj"), "out_at": w.get("out_at")}))
    day = usage.limits(state).get("day")
    if day:
        today = (cost or {}).get("today") or {}
        spent = today.get("usd")
        part = bool(today.get("unknown"))                  # у части ответов цены нет: сумма — нижняя граница
        if spent is None or (part and spent / day < 0.8):
            out.append(mk("limit.day", t("ov.lim.day"), "unknown", detail=t("ov.lim.day.unknown"),
                          source="usage.py · state.json", note={"code": "no_price"},
                          meter={"used": None, "of": day, "unit": "$"},
                          action={"text": t("ov.act.limits"), "go": "go:settings.limits"}))
        else:
            pct = spent / day * 100
            st = "bad" if pct >= 100 else "warn" if pct >= 80 else "ok"
            out.append(mk("limit.day", t("ov.lim.day"), st, value=f"${spent:.2f} / ${day:g}", detail=t("ov.lim.day.d"),
                          source="usage.py · state.json", checked_at=now,
                          meter={"used": round(spent, 2), "of": day, "unit": "$"},
                          action={"text": t("ov.act.limits"), "go": "go:settings.limits"}))
    if n := len(state.get("cost_paused") or {}):
        out.append(mk("limit.paused", t("ov.lim.paused"), "warn", value=str(n), detail=t("ov.lim.paused.d"),
                      source="state.json · cost_paused", checked_at=now,
                      action={"text": t("ov.act.limits"), "go": "go:settings.limits"}))
    return out


def registry(files: list[str], now: float, t) -> tuple[dict | None, list[dict]]:
    """Реестр сроков — тот же, что у «Подписок и лимитов» (``subscriptions.registry``, #607; пути —
    ``subscriptions.paths``): один пункт-сводка и решения «Срок: …» (кнопка «Продлить», как в «Расходе», — если в
    колонке «Где» есть ссылка) для просроченного и того, что кончается в ближайшие три дня."""
    paths = [Path(os.path.expanduser(f)) for f in files if isinstance(f, str) and f.strip()]
    if not paths:
        return None, []
    have = [p for p in paths if p.is_file()]
    miss = [p.name for p in paths if not p.is_file()]
    names = " · ".join(p.name for p in paths)
    more = {"text": t("ov.act.subs"), "go": "spend"}           # весь реестр — «Подписки и лимиты» в «Расходе»
    if not have:
        return mk("deadlines", t("ov.dl.title"), "unknown", detail=t("ov.dl.nofile"), source=names,
                  note={"code": "no_file"}), []
    today = datetime.fromtimestamp(now).date()
    rows = sorted((r for p in have for r in subscriptions.registry(str(p), today)),
                  key=lambda r: (r["days"] is None, r["days"] if r["days"] is not None else 0))
    dated = [r for r in rows if r["days"] is not None]
    if not dated:                                          # таблицы сроков нет или ни одной даты — не проверить
        return mk("deadlines", t("ov.dl.title"), "unknown", detail=t("ov.dl.nodates"), source=names,
                  note={"code": "no_dates"}, action=more), []
    soon = [r for r in dated if r["level"] in ("bad", "warn")]   # просрочено, сегодня-завтра, до трёх дней
    over = [r for r in soon if r["days"] < 0]
    st = "bad" if any(r["level"] == "bad" for r in soon) else "warn" if soon else "ok"
    value = t("ov.dl.v", over=len(over), soon=len(soon) - len(over))
    if undated := len(rows) - len(dated):                   # строки без даты видны числом: их срок не проверить
        value += " · " + t("ov.dl.v.nodate", n=undated)
    detail = "; ".join(f"{r['name']} — {due_text(r['days'], t)}" for r in dated[:3])
    note = None
    if miss:                                               # часть реестра не прочитана — «работает» не ставим
        detail = t("ov.dl.miss", files=", ".join(miss)) + (" " + detail if detail else "")
        st, note = (st, None) if st != "ok" else ("unknown", {"code": "part_reg"})
    summary = mk("deadlines", t("ov.dl.title"), st, value=value, detail=detail, source=names,
                 checked_at=now if st != "unknown" else None, note=note, action=more)
    decs = [{"kind": "deadline", "title": t("ov.dec.due", what=text(r["name"], 120)),
             "why": due_text(r["days"], t) + (f" · {r['amount']}" if r.get("amount") else ""),
             "url": (u := link(r.get("url"))), "action": t("ov.act.renew") if u else "", "source": names,
             "level": r["level"], "name": text(r["name"], 120)} for r in soon]
    return summary, decs


def access_item(now: float, t) -> tuple[dict, list[dict]]:
    """Доступ Claude Code к подписке (``subscriptions.claude_access``, #607): в журналах ошибка «не оплачена» новее
    последнего ответа модели — не работает, и решение «Оплатить»; ответы есть — работает; ответов нет — не проверено."""
    acc = subscriptions.claude_access(now=now)
    base = {"source": "~/.claude/projects", "profile": "claude"}
    more = {"text": t("ov.act.subs"), "go": "spend"}
    state, at = acc.get("state"), stamp(acc.get("at"), now)
    if state == "closed" and at is not None:
        url = link(acc.get("url"))
        act = {"text": t("ov.act.pay"), "url": url} if url else more
        return (mk("claude.access", t("ov.it.access"), "bad", value=t("ov.acc.v.closed"), detail=t("ov.acc.closed"),
                   checked_at=at, action=act, **base),
                [{"kind": "sub", "title": t("ov.dec.pay"), "why": t("ov.acc.closed"), "url": url,
                  "action": t("ov.act.pay"), "source": base["source"], "level": "bad"}])
    if state == "ok" and at is not None:                   # время — последнего ответа Claude, а не запроса
        return mk("claude.access", t("ov.it.access"), "ok", value=t("ov.acc.v.ok"), detail=t("ov.acc.ok"),
                  checked_at=at, action=more, **base), []
    if state in ("closed", "ok"):                          # время в журнале не распознано — не утверждаем
        return mk("claude.access", t("ov.it.access"), "unknown", detail=t("ov.acc.unknown.t"),
                  note={"code": "no_time"}, action=more, **base), []
    return mk("claude.access", t("ov.it.access"), "unknown", detail=t("ov.acc.unknown"), note={"code": "no_replies"},
              action=more, **base), []


def due_text(days: int | None, t) -> str:
    if days is None:
        return t("ov.dl.nodate")
    if days < 0:
        return t("ov.dl.over", n=-days)
    return t("ov.dl.today") if days == 0 else t("ov.dl.in", n=days)


# ---------- журнал событий пульта: подключения и ошибки ----------
_tail: dict = {}
_tail_lock = threading.Lock()
WANT = ("connector_down", "connector_up", "connector_degraded", "connector_expiring", "connector_relogin",
        "server_error", "js_error")


def tail_events(f: Path) -> tuple[list[dict] | None, float | None]:
    """События ``WANT`` из хвоста ``chat-events.jsonl`` (до ``TAIL`` байт) и с какого времени хвост (None — файл
    прочитан целиком). Файла нет — ([], None); не читается — (None, None). Кэш — по времени изменения и размеру:
    опрос не перечитывает файл без записей."""
    if not f.exists():
        return [], None
    try:
        st = f.stat()
        key = (str(f), st.st_mtime_ns, st.st_size)
        with _tail_lock:
            if _tail.get("key") == key:
                return _tail["rows"], _tail["since"]
        with open(f, "rb") as h:
            h.seek(max(0, st.st_size - TAIL))
            raw = h.read(TAIL)
    except OSError:
        return None, None
    lines = raw.decode("utf-8", "replace").splitlines()
    since = None
    if st.st_size > TAIL:
        lines = lines[1:]                                  # первая строка хвоста — оборвана
        for ln in lines[:20]:                              # с какого времени хвост — по первой целой записи
            try:
                since = _num(json.loads(ln).get("ts"))
            except (ValueError, AttributeError):
                continue
            if since:
                break
        since = since or 0.0
    rows = []
    for ln in lines:
        if '"ev"' not in ln or not any(w in ln for w in WANT):
            continue
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("ev") in WANT and (ts := _num(r.get("ts"))) and ts >= 946684800:
            rows.append({**r, "ts": ts})
    with _tail_lock:
        _tail.update(key=key, rows=rows, since=since)
    return rows, since


def error_items(rows: list[dict] | None, since: float | None, now: float, t, have: bool) -> list[dict]:
    """Ошибки панели за сутки: сервера (обработчик упал) и браузера (ошибка JS) — без текстов, только маршруты.
    Журнал не прочитался — «не проверено»; хвост короче суток и ошибок в нём нет — тоже: сутки целиком не видны."""
    if not have:
        return []
    out = []
    lower = since is not None and now - since < DAY        # хвост журнала короче суток — число «не меньше»
    for ev, iid, key in (("server_error", "errors.server", "ov.err.server"), ("js_error", "errors.js", "ov.err.js")):
        if rows is None:
            out.append(mk(iid, t(key), "unknown", detail=t("ov.err.read"), source="chat-events.jsonl",
                          note={"code": "read"}))
            continue
        xs = [r for r in rows if r["ev"] == ev and now - r["ts"] <= DAY]
        n = ("≥ " if lower else "") + str(len(xs))
        where: dict[str, int] = {}
        for r in xs:
            w = api_route(r.get("path", "")) if ev == "server_error" else text(r.get("screen"), 30) or "?"
            where[w] = where.get(w, 0) + 1
        top = ", ".join(f"{w} ×{c}" for w, c in sorted(where.items(), key=lambda kv: -kv[1])[:4])
        if not xs and lower:
            out.append(mk(iid, t(key), "unknown", value=n, detail=t("ov.err.part"), source="chat-events.jsonl",
                          checked_at=now, note={"code": "part"}))
            continue
        out.append(mk(iid, t(key), "warn" if xs else "ok", value=n,
                      detail=t("ov.err.where", where=top) if xs else t("ov.err.none"),
                      source="chat-events.jsonl", checked_at=now))
    return out


def pult_events(rows: list[dict], state: dict, now: float, t) -> list[dict]:
    """События пульта за неделю: подключения (упало, вернулось, через запасной путь, вошёл сам) и переключения на
    запасного поставщика (``fallback_log``) — они «восстановлено само»."""
    out = []
    rows = rows or []
    lv = {"connector_down": "bad", "connector_up": "recovered", "connector_degraded": "warn",
          "connector_expiring": "warn", "connector_relogin": "recovered"}
    for r in rows:
        if r["ev"] not in lv or now - r["ts"] > RECENT:
            continue
        if r["ev"] == "connector_relogin" and r.get("result") != "clicked":
            continue                                       # вошёл сам — только «clicked»; остальное ждёт человека
        name = _conn_title(f"{text(r.get('harness'), 20)}:{text(r.get('name'), 80)}")
        out.append({"at": r["ts"], "level": lv[r["ev"]], "title": t("ov.ev." + r["ev"].removeprefix("connector_"),
                                                                  name=name), "source": "chat-events.jsonl",
                    "origin": "pult"})
    for x in state.get("fallback_log") or []:
        if isinstance(x, dict) and (at := stamp(x.get("ts"), now)) and now - at <= RECENT:
            name = text(x.get("name"), 60) or "?"
            if not x.get("to"):                            # запасного не нашлось или переключить не вышло — сбой
                out.append({"at": at, "level": "bad", "source": "state.json · fallback_log", "origin": "pult",
                            "title": t("ov.ev.nofallback", name=name)})
                continue
            to = (models.BY_ID.get(str(x["to"])) or {}).get("title") or text(x["to"], 40)
            out.append({"at": at, "level": "recovered", "source": "state.json · fallback_log", "origin": "pult",
                        "title": t("ov.ev.fallback", name=name, to=to)})
    return out


# ---------- расход ----------
def spend_block(cost: dict | None, now: float) -> dict:
    """Сегодня — итог дня из журналов агентов (то же число, что в меню); 7 дней — почасовая сводка (``spend.py``,
    отстаёт до часа). Сводки нет — ``updated`` None: график не рисуем."""
    today = (cost or {}).get("today")
    week = spend.summary("7d", datetime.fromtimestamp(now))
    have = {r["day"].isoformat() for r in spend.records()}              # дни, за которые сводка была
    days = [{**d, "seen": d["date"] in have} for d in week["days"]]
    return {"today": {k: today.get(k) for k in ("usd", "estimate", "unknown")} if isinstance(today, dict) else None,
            "week": {"total": week["total"], "days": days, "updated": week["updated"] if any(d["seen"] for d in days)
                     else None, "missing": sum(not d["seen"] for d in days)}}


# ---------- всё вместе ----------
def counts(items: list[dict]) -> dict:
    n = dict.fromkeys(("ok", "bad", "warn", "unknown"), 0)
    for x in items:
        n[x["status"]] += 1
    return n


def worst(n: dict) -> str:
    """Худшее: не работает → нестабильно → работает; «не проверено» — только если больше ничего нет."""
    return next((s for s in ("bad", "warn", "ok") if n.get(s)), "unknown")


def twin(files: list[dict], src: tuple, names: tuple = (), must: tuple = ()) -> dict | None:
    """Свежий сборщик уже показывает этот показатель пульта: подтверждённый пункт (не «не проверено», со временем
    проверки) из того же источника и, если заданы имена, о том же (имя — в id или заголовке; слова ``must`` — все).
    Один показатель — один раз. Ответ — пункт сборщика или None."""
    for x in files:
        if x["status"] == "unknown" or x.get("checked_at") is None or not any(k in x["source"].lower() for k in src):
            continue
        hay = (x["id"] + " " + x["title"]).lower()
        if all(m in hay for m in must) and (not names or any(n and n in hay for n in names)):
            return x
    return None


def hints(it: dict, registries: tuple) -> tuple | None:
    """По какому источнику и имени искать двойника пункта пульта у сборщика (``twin``)."""
    iid, title = it["id"], it["title"].lower()
    if iid.startswith("pult."):
        return ("heartbeat-" + iid.removeprefix("pult."),), ()
    if iid.startswith("model."):
        return ("selftest", "no_balance"), (iid.removeprefix("model."), title)
    if iid == "limit.seven_day":
        return ("ctxsnap", "claude-ctx"), ("week", "seven", "недел")
    if iid == "limit.five_hour":
        return ("ctxsnap", "claude-ctx"), ("five", "5h", "5 ч", "пят")
    if iid == "deadlines":
        return registries, ()
    if iid == "claude.access":
        return ("журнал", "claude/projects", "claude_access"), ("access", "доступ", "подписк"), ("claude",)
    if iid.startswith("conn."):
        return ("connhealth", "connwatch"), (iid.partition(":")[2].lower(),)
    if iid in ("errors.server", "errors.js"):
        return ("chat-events",), (("server", "сервер") if iid == "errors.server" else ("js", "браузер"))
    return None


def safe(fn, fallback, *a):
    """Источник пульта сломан (битый файл, неожиданный вид) — не роняем весь ответ: вместо него ``fallback``."""
    try:
        return fn(*a)
    except Exception as e:                                 # один источник не валит «Обзор»
        print("обзор: источник не читается:", fn.__name__, type(e).__name__, flush=True)
        return fallback(e) if callable(fallback) else fallback


def task_decisions(tasks: list[dict]) -> list[dict]:
    """Задачи «ждут вас» — в порядке списка задач (срочность и важность); у решения — карточка в «Задачах»."""
    return [{"kind": "task", "task": x.get("id"), "title": text(x.get("title"), CUT["title"]),
             "why": text(x.get("next") or x.get("question"), CUT["why"]), "task_kind": x.get("kind") or "other",
             "source": "tasks"} for x in tasks if x.get("status") == "waiting" and x.get("id")]


def build(cfg, state: dict, tasks: list[dict], cost: dict | None = None, *, lang: str = "ru",
          now: float | None = None) -> dict:
    """Ответ ``GET /api/overview``: сводка, разделы с пунктами, события, решения, расход. ``cost`` — итог дня
    пула владельца (``Panel.cost_summary("owner")``), ``tasks`` — список задач (``Tasks.list``)."""
    now = time.time() if now is None else now
    lang = lang if lang in ("ru", "en") else "ru"
    t = functools.partial(tr, lang)
    data = Path(cfg.data)
    f = read_status(path(cfg), now)
    files = [x for sec in f["sections"] for x in sec["items"]] if f["state"] == "ok" else []
    reg_files = [x for x in safe(subscriptions.paths, [], cfg) if isinstance(x, str) and x.strip()]   # один реестр
    regs = tuple(Path(os.path.expanduser(x)).name.lower() for x in reg_files)   # на «Сегодня», «Расход» и «Обзор»
    fail = lambda iid, key: lambda e: [mk(iid, t(key), "unknown", detail=t("ov.src.fail", err=type(e).__name__),   # noqa: E731
                                          note={"code": "read"})]
    rows, since = safe(tail_events, (None, None), data / "chat-events.jsonl")
    dl_item, dl_decs = safe(registry, lambda e: (fail("deadlines", "ov.dl.title")(e)[0], []), reg_files, now, t)
    acc_item, acc_decs = safe(access_item, lambda e: (fail("claude.access", "ov.it.access")(e)[0], []), now, t)
    limits = safe(limit_items, [], state, cost, now, t)   # полосы «Ближайшие лимиты» — всегда, в сводку — без дублей
    mine = {
        "infra": [x for x in (collector_item(f, t), beat_item(data, "bot", t("ov.it.bot"), now, t),
                              beat_item(data, "web", t("ov.it.web"), now, t)) if x],
        "models": [acc_item, *safe(model_items, fail("models", "ov.sec.models"), data, state, now, t)],
        "finance": [*limits, *([dl_item] if dl_item else [])],
        "incidents": safe(error_items, fail("errors", "ov.err.server"), rows, since, now, t,
                          (data / "chat-events.jsonl").exists()),
        "integrations": safe(conn_items, fail("conns", "ov.sec.integrations"), data, now, t),
    }
    twins: dict[str, dict] = {}
    for sid, xs in mine.items():                           # двойник у свежего сборщика — пункт пульта не добавляем
        keep = []
        for x in xs:
            if (tw := twin(files, *h) if (h := hints(x, regs)) else None) is None:
                keep.append(x)
                continue
            twins[x["id"]] = tw
            if x.get("profile") and not tw.get("profile"):    # «Поставщики и окна»: пункт сборщика — того же поставщика
                tw["profile"] = x["profile"]
        mine[sid] = keep
    said = [(d["title"] + " " + d["why"]).lower() for d in f["decisions"] if "stale" not in d]
    # решение пульта убираем, только если такое же есть у свежего сборщика: срок — по имени строки реестра
    keys = [d.pop("name", "")[:30].lower() for d in dl_decs]
    dl_decs = [d for d, k in zip(dl_decs, keys, strict=True) if not (k and any(k in x for x in said))]
    if ((tw := twins.get("claude.access")) and tw["status"] != "bad") or any(
            "claude" in x and any(w in x for w in PAY) for x in said):
        acc_decs = []                                      # доступ Claude: сборщик не согласен или «Оплатить» уже есть
    by: dict[str, dict] = {}
    for s in f["sections"]:
        if s["id"] in by:
            have = {y["id"] for y in by[s["id"]]["items"]}
            by[s["id"]]["items"] += [x for x in s["items"] if x["id"] not in have]
        else:
            by[s["id"]] = {"id": s["id"], "title": s["title"], "items": list(s["items"])}
    for sid, xs in mine.items():                           # пункты пульта — к разделам сборщика с тем же id
        if xs:
            sec = by.setdefault(sid, {"id": sid, "title": sid, "items": []})
            have = {y["id"] for y in sec["items"]}
            sec["items"] += [x if x["id"] not in have else {**x, "id": x["id"] + "~pult"} for x in xs]
    order = [*(s for s in SECTIONS if s in by), *(s for s in by if s not in SECTIONS)]
    sections = []
    for sid in order:
        s = by[sid]
        if sid in SECTIONS:
            s["title"] = t("ov.sec." + sid)
        s["items"].sort(key=lambda x: STATUSES.index(x["status"]))   # сортировка устойчивая: порядок внутри — как был
        s["counts"] = counts(s["items"])
        s["worst"] = worst(s["counts"])
        sections.append(s)
    total = counts([x for s in sections for x in s["items"]])
    events = sorted([*f["events"], *safe(pult_events, [], rows, state, now, t)], key=lambda e: -e["at"])
    events = [e for e in events if now - e["at"] <= RECENT][: MAX["events"]]
    waiting = task_decisions(tasks)
    dl_decs = sorted(dl_decs, key=lambda d: d["level"] != "bad")
    decisions = [*acc_decs, *f["decisions"], *dl_decs, *waiting[: MAX["tasks"]]]
    return {"now": now, "lang": lang, "counts": total, "worst": worst(total),
            "file": {k: f[k] for k in ("state", "name", "generated_at", "age_min", "host", "error")},
            "sections": sections, "events": events, "decisions": decisions,
            "decisions_total": len(acc_decs) + len(f["decisions"]) + len(dl_decs) + len(waiting),
            "spend": safe(spend_block, {"today": None, "week": {"total": 0, "days": [], "updated": None,
                                                                 "missing": 7}}, cost, now), "limits": limits}


def brief(d: dict) -> dict:
    """Для красной точки в меню (опрос раз в 5 минут): только сводка."""
    return {"now": d["now"], "counts": d["counts"], "worst": d["worst"]}
