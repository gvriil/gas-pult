"""«Входящие» с колокольчиком (#1007, владелец 20.12): одна лента новых сообщений из подключённых каналов — почта,
WhatsApp, Telegram, MAX (личный и бот), VK, Signal. Второго хранилища сообщений нет: данные — из ``inbox.jsonl`` мостов
(``messengers.recent``) и непрочитанных писем IMAP (``mailsetup.unseen``, только чтение).

«Прочитано» — только в пульте (``inbox_read.json``, 0600): отметка на канал «всё до времени T» и список отдельных id; в
сервисе (письмо, мессенджер) отметку не ставим. Первое обращение запоминает время — старая переписка не считается
«новой». Ответ — черновик (``connectors._core.propose``) и «Да» человека; сам ничего не отправляет.
Вкладка «Пульт» — уведомления пульта (``webpush`` inbox), без расходования очереди устройств.
"""

from __future__ import annotations

import contextvars
import json
import threading
import time
from pathlib import Path

from gas_pult import messengers as M

IDS_MAX = 2000
LINE_MAX = 140
WINDOW = 14 * 86400                                   # лента — за две недели
BRIDGE_WAIT = 3.0                                     # мост не ответил за 3 с — «не отвечает», остальное показываем
FRESH = 60.0                                          # лента свежая минуту: повторный показ — без опроса каналов
STALE = 900.0                                         # старше — ждём новый опрос; моложе — сразу, обновление в фоне


def _file(data: Path) -> Path:
    return data / "inbox_read.json"


def _state(data: Path) -> dict:
    d = M.read_json(_file(data), {})
    d = d if isinstance(d, dict) else {}
    d.setdefault("marks", {})
    d.setdefault("ids", [])
    return d


def _save(data: Path, st: dict):
    st["ids"] = st["ids"][-IDS_MAX:]
    M.write_private(_file(data), json.dumps(st, ensure_ascii=False))


def _line(text: str) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= LINE_MAX else t[:LINE_MAX - 1].rstrip() + "…"


def _title(svc: str) -> str:
    return {"mail": "Почта"}.get(svc) or M.TITLES.get(svc, svc)


def _bridge_rows(items: list[dict]) -> list[dict]:
    out = []
    for x in items:
        svc, chat = x["svc"], str(x.get("chat", ""))
        names = M.names_read(M.svc_dir(svc)) if svc == "whatsapp" else {}
        who = x.get("from") or x.get("name") or M.chat_label(chat, names)
        if svc == "whatsapp" and chat.endswith("@g.us"):
            who = f"{M.chat_label(chat, names)} · {who}" if who else M.chat_label(chat, names)
        out.append({"id": f"{svc}:{chat}:{x.get('id') or int(float(x.get('ts') or 0))}", "svc": svc, "chat": chat,
                    "from": str(who)[:80], "ts": float(x.get("ts") or 0), "line": _line(x.get("text")), "reply": True})
    return out


def _mail_rows() -> list[dict]:
    try:
        from gas_pult import mailsetup
        return [{"id": f"mail:{m['box']}:{m['id']}", "svc": "mail", "chat": f"{m['box']}:{m['id']}",
                 "from": str(m["from"])[:80], "addr": m.get("addr", ""), "ts": m["ts"],
                 "line": _line(m["subject"]), "reply": bool(m.get("addr"))} for m in mailsetup.unseen()]
    except Exception:                                       # почта недоступна — лента остальных каналов не страдает
        return []


def gather_ex(now: float | None = None, mail: bool = True) -> tuple[list[dict], list[dict]]:
    """Сырые строки из мостов и почты (без отметок «прочитано») и список каналов, что не ответили:
    ({id, svc, chat, from, ts, line, reply}, [{svc, title[, login]}]; ``login`` — вход слетел). Мосты и почта —
    одновременно (26.12: 3 с + 4 с подряд)."""
    now = time.time() if now is None else now
    mail_run = None
    if mail:
        from concurrent.futures import ThreadPoolExecutor
        pool = ThreadPoolExecutor(max_workers=1)
        mail_run = pool.submit(contextvars.copy_context().run, _mail_rows)
        pool.shutdown(wait=False)
    items, status = M.recent(now - WINDOW, timeout=BRIDGE_WAIT)
    problems = [{"svc": str(st["id"]).split(":", 1)[-1], "title": _title(str(st["id"]).split(":", 1)[-1]),
                 **({"login": True} if st.get("login") else {})} for st in status if st.get("state") == "error"]
    out = _bridge_rows(items) + (mail_run.result() if mail_run else [])
    return sorted(out, key=lambda r: -r["ts"]), problems


def gather(now: float | None = None, mail: bool = True) -> list[dict]:
    return gather_ex(now, mail)[0]


# Кэш ленты на человека (26.12, «Входящие» грузились ≈20 с): свежая — отдаём сразу; не очень свежая — отдаём и
# обновляем фоном; старой нет — считаем сейчас (мосты и ящики опрашиваются одновременно, мост ждём не дольше 3 с).
_cache: dict[str, dict] = {}
_cache_lock = threading.Lock()


_used: dict[str, tuple[float, contextvars.Context]] = {}   # кто смотрел ленту: когда и в каком контексте (человек)
WARM_EVERY = 45.0                                     # прогрев — пока человек смотрел ленту за последние 15 минут
WARM_FOR = 900.0


def _key() -> str:
    return str(M.person_base() or "owner")


LATE_WAIT = 20.0                                      # медленному мосту (MAX ≈10 с) — фоновое дополнение ленты


def _late(key: str, svcs: list[str]):
    """Мост не уложился в 3 с — спрашиваем его ещё раз подольше и дописываем его строки в кэш, когда придут."""
    try:
        items, status = M.recent(time.time() - WINDOW, timeout=LATE_WAIT, only=svcs)
        rows = _bridge_rows(items)
        ok = {str(st["id"]).split(":", 1)[-1] for st in status if st.get("state") == "ok"}
    except Exception:
        return
    with _cache_lock:
        c = _cache.get(key)
        if not c or not ok:
            return
        have = {r["id"] for r in c["rows"]}
        c["rows"] = sorted(c["rows"] + [r for r in rows if r["id"] not in have], key=lambda r: -r["ts"])
        c["problems"] = [p for p in c["problems"] if p["svc"] not in ok]


def _refresh(key: str, now: float | None = None):
    late = []
    try:
        rows, problems = gather_ex()
        res = {"at": time.time() if now is None else now, "rows": rows, "problems": problems, "busy": False}
        late = [p["svc"] for p in problems if not p.get("login")]    # слетевший вход сам не ответит
    except Exception:                                       # опрос упал — остаётся прежнее, повтор при следующем показе
        res = None
    with _cache_lock:
        cur = _cache.get(key, {})
        _cache[key] = res or {**cur, "busy": False}
    if late:
        threading.Thread(target=contextvars.copy_context().run, args=(_late, key, late), daemon=True).start()


def cached(now: float | None = None) -> tuple[list[dict], list[dict]]:
    """Лента из кэша человека (``rows``, ``problems``); копии — вызывающий отметки добавляет на месте."""
    now = time.time() if now is None else now
    key = _key()
    _used[key] = (time.time(), contextvars.copy_context())
    with _cache_lock:
        c = _cache.get(key)
        age = now - c["at"] if c and c.get("at") else None
        if c and c.get("at") and age < FRESH:
            return [dict(r) for r in c["rows"]], list(c["problems"])
        if c and c.get("at") and age < STALE:
            if not c.get("busy"):                           # одно обновление за раз, в фоне
                c["busy"] = True
                threading.Thread(target=contextvars.copy_context().run, args=(_refresh, key, now), daemon=True).start()
            return [dict(r) for r in c["rows"]], list(c["problems"])
        _cache[key] = {**(c or {}), "busy": True}
    _refresh(key, now)
    with _cache_lock:
        c = _cache[key]
    return [dict(r) for r in c.get("rows", [])], list(c.get("problems", []))


def forget():
    """Сбросить кэш (после «прочитано — всё» или в тестах)."""
    with _cache_lock:
        _cache.clear()
    _used.clear()


def warm_tick(now: float | None = None) -> list[str]:
    """Прогрев (26.12: первый показ после перезапуска панели — 4,4 с): ленту тех, кто смотрел её за последние 15 минут,
    обновляем в фоне, пока она не стала старой: человек открывает «Входящие» с готовой лентой. Возвращает ключи."""
    now = time.time() if now is None else now
    todo = []
    for key, (seen, ctx) in list(_used.items()):
        if now - seen > WARM_FOR:
            _used.pop(key, None)
            continue
        with _cache_lock:
            c = _cache.get(key)
            if c and (c.get("busy") or now - c.get("at", 0) < FRESH * 0.7):
                continue
            _cache[key] = {**(c or {}), "busy": True}
        todo.append((key, ctx))
    for key, ctx in todo:
        threading.Thread(target=ctx.run, args=(_refresh, key, now), daemon=True, name="inbox-warm").start()
    return [k for k, _ in todo]


def warm_owner():
    """Один раз при старте панели: лента владельца (без контекста человека) готова до первого открытия."""
    ctx = contextvars.copy_context()
    _used.setdefault("owner", (time.time(), ctx))
    with _cache_lock:
        if "owner" in _cache:
            return
        _cache["owner"] = {"busy": True}
    threading.Thread(target=ctx.run, args=(_refresh, "owner"), daemon=True, name="inbox-warm").start()


def connected_count() -> int:
    """Сколько каналов подключено у человека: мессенджеры со входом и почтовые ящики (для пустого экрана «Входящих»)."""
    n = sum(1 for svc in M.SERVICES if M.account(svc))
    try:
        from gas_pult import mailsetup
        n += len(mailsetup.boxes())
    except Exception:                                       # почта не настроена — считаем только мессенджеры
        pass
    return n


def feed(data: Path, channel: str = "", limit: int = 50, now: float | None = None, rows: list[dict] | None = None,
         ) -> dict:
    """Лента с отметками: {items, counts: {канал: новых}, total, channels: [{id, title, n}]}."""
    now = time.time() if now is None else now
    problems: list[dict] = []
    if rows is None:
        rows, problems = cached(now)
    st = _state(data)
    for svc in {r["svc"] for r in rows}:                    # первое обращение к каналу: всё прежнее — уже «видено»
        st["marks"].setdefault(svc, now)
    _save(data, st)
    seen = set(st["ids"])
    for r in rows:
        r["unread"] = r["ts"] > st["marks"].get(r["svc"], now) and r["id"] not in seen
        r["channel"] = _title(r["svc"])
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["svc"]] = counts.get(r["svc"], 0) + (1 if r["unread"] else 0)
    shown = [r for r in rows if not channel or r["svc"] == channel]
    return {"items": shown[:max(1, min(int(limit), 200))], "counts": counts, "total": sum(counts.values()),
            "channels": [{"id": s, "title": _title(s), "n": counts[s]} for s in sorted(counts)],
            "problems": problems,                           # каналы, что не ответили (мост молчит) — строкой в панели
            "connected": connected_count()}                 # 0 — ни одного канала: пустой экран зовёт подключить


def mark_read(data: Path, ids=None, svc: str = "", everything: bool = False, now: float | None = None) -> dict:
    """«Прочитано» только в пульте: отдельные ``ids``, весь канал ``svc`` (до сих пор) или всё."""
    now = time.time() if now is None else now
    st = _state(data)
    if everything:
        for s in list(st["marks"]):
            st["marks"][s] = now
        for r in cached(now)[0]:
            st["marks"].setdefault(r["svc"], now)
            st["marks"][r["svc"]] = now
    elif svc:
        st["marks"][str(svc)] = now
    for i in ids or []:
        if isinstance(i, str) and i not in st["ids"]:
            st["ids"].append(i[:200])
    _save(data, st)
    return {"ok": True}


def pult_tab(push, uid, limit: int = 30) -> list[dict]:
    """Уведомления пульта (готово, ждёт «Да»…): последние из ящика Web Push, очередь устройств не расходуется."""
    try:
        box = push._load("inbox.json").get(str(uid), [])
    except Exception:
        box = []
    return [{"id": x.get("id"), "ts": x.get("t"), "title": x.get("title", ""), "line": _line(x.get("body")),
             "w": x.get("w", "")} for x in reversed(box[-limit:])]


REPLY_MAX = 4000                                      # одно сообщение мессенджера


def reply(row: dict, text: str) -> dict:
    """Ответ на строку ленты — черновик, который человек подтверждает «Да» в панели. Сам ничего не отправляет."""
    from gas_pult.connectors import _core
    if M.person_base() is not None:
        raise ValueError("ответ из «Входящих» у участника — следующим шагом: черновики и «Да» по человеку")
    text = str(text or "").strip()
    if not text:
        raise ValueError("пустой ответ")
    svc, chat = row["svc"], row["chat"]
    if svc == "mail":
        box, uid = chat.split(":", 1)
        from gas_pult.connectors import mail_mcp
        if not row.get("addr"):
            raise ValueError("у письма нет адреса отправителя — ответить нельзя")
        return mail_mcp.propose_send({"box": box, "to": [row["addr"]], "body": text, "reply_to_uid": uid})
    if svc not in M.SERVICES:
        raise ValueError("на этот канал ответить нельзя")
    if len(text) > REPLY_MAX:                          # хвост не режем молча: человек подтверждает весь текст
        raise ValueError(f"ответ длиннее {REPLY_MAX} знаков — сократите или отправьте двумя сообщениями")
    return _core.propose(svc, "send", {"chat": chat, "text": text},
                         f"Отправить в {_title(svc)} «{row['from']}»: {text[:300]}")


def thread(svc: str, chat: str, limit: int = 30) -> dict:
    """Переписка по нажатию на строку ленты: {messages: [{from, ts, text, mine}]}, от старых к новым. Мессенджер —
    операция ``messages`` моста; почта (``chat`` = «ящик:uid») — письмо целиком (``BODY.PEEK``, отметку «прочитано»
    в почте не ставим). Только чтение."""
    limit = max(1, min(int(limit), 100))
    if svc == "mail":
        box, _, uid = str(chat).partition(":")
        from gas_pult import mailsetup
        from gas_pult.connectors import _core, mail_mcp
        tok = mail_mcp.KEY_DIR.set(mailsetup.key_dir() if M.person_base() is not None else None)   # ящик человека
        try:
            m = mail_mcp.get_message({"box": box, "uid": uid, "max_chars": 6000})
        except _core.ToolError as e:
            raise ValueError(str(e)) from None
        finally:
            mail_mcp.KEY_DIR.reset(tok)
        return {"messages": [{"from": m["from"], "ts": _ts(m.get("date")), "text": m["text"], "mine": False,
                              "subject": m["subject"]}]}
    if svc not in M.SERVICES:
        raise ValueError("нет такого канала")
    try:
        got = M.call(svc, "messages", timeout=60, chat=str(chat), limit=limit).get("messages") or []
    except (M.BridgeError, M.ConsentRequired, M.NotInstalled) as e:
        raise ValueError(str(e)) from None
    out = []
    for x in got:
        mine = bool(x.get("me") or x.get("out") or x.get("from") == "Вы")
        row = {"from": "Вы" if mine else str(x.get("from") or x.get("chat_name") or ""),
               "ts": float(x.get("ts") or 0), "text": str(x.get("text") or "")[:4000], "mine": mine}
        if x.get("id"):                                # вложения: id, вид, имя/размер файла, есть ли что скачать (T621)
            row["id"] = str(x["id"])[:128]
        if x.get("kind") and x["kind"] != "text":
            row["kind"] = str(x["kind"])[:20]
        if isinstance(x.get("file"), dict):
            row["file"] = {k: x["file"][k] for k in ("name", "mime", "size", "seconds") if x["file"].get(k) is not None}
        if x.get("has_media"):
            row["has_media"] = True
        out.append(row)
    return {"messages": sorted(out, key=lambda r: r["ts"])[-limit:]}


def _ts(iso) -> float:
    import datetime
    try:
        return datetime.datetime.fromisoformat(str(iso)).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _own_file(data: Path) -> Path:
    return data / "inbox_drafts.json"


def mark_own(data: Path, svc: str, pid: str) -> None:
    """Запомнить: этот черновик создан ответом из «Входящих» — после «Да» владельца его выполнит панель сама (агента
    и окна у такого черновика нет)."""
    d = M.read_json(_own_file(data), {})
    d = d if isinstance(d, dict) else {}
    d[f"{svc}:{pid}"] = time.time()
    d = dict(sorted(d.items(), key=lambda kv: kv[1])[-200:])
    M.write_private(_own_file(data), json.dumps(d))


def is_own(data: Path, svc: str, pid: str) -> bool:
    d = M.read_json(_own_file(data), {})
    return isinstance(d, dict) and f"{svc}:{pid}" in d


# «Да» исполняет код панели, не модель: сервис → действия. Остальное выполняет агент — панель пишет ему в чат
AUTO_SVC = {"mail": ("send", "draft"), "tgself": ("send",), "whatsapp": ("send",), "maxweb": ("send",),
            "cal": ("create",)}
_running: set[str] = set()          # уже запущено: второе нажатие «Да» не запускает вторую отправку
_run_lock = threading.Lock()


def run_own(svc: str, pid: str) -> None:
    """Выполнить подтверждённый «Да» черновик (из «Входящих» или из чата, ``AUTO_SVC``). Итог (.done / .failed) пишет
    сам исполнитель; сбой — «Не удалось» и «Повторить» в панели. Один черновик — один запуск."""
    from gas_pult.connectors import _core
    key = f"{svc}:{pid}"
    with _run_lock:
        if key in _running:
            return
        _running.add(key)
    try:
        if svc == "mail":
            from gas_pult.connectors import mail_mcp
            res = mail_mcp.apply_by_panel(pid)
            _core.settle(svc, pid, result=json.dumps(res, ensure_ascii=False))
        elif svc == "tgself":
            from gas_pult.connectors import tgself_mcp
            res = tgself_mcp.apply_by_panel(pid, M.telethon_python())
            _core.settle(svc, pid, result=json.dumps(res, ensure_ascii=False))
        elif svc == "cal":
            from gas_pult import brief
            from gas_pult.connectors import calendar_mcp
            with calendar_mcp.also(*brief._cal_dirs()):        # календари из «Подключений» — те же, что у агента
                res = calendar_mcp.apply_by_panel(pid)
            _core.settle(svc, pid, result=json.dumps(res, ensure_ascii=False))
        else:
            M.call(svc, "apply", timeout=90, id=pid)
    except Exception as e:
        msg = (str(e) or type(e).__name__)[:200]
        _core.settle(svc, pid, error=msg)
        _core.fail_pending(svc, pid, msg)         # не удалось даже взять черновик (мост не запущен): видно, а не тишина
    finally:
        with _run_lock:
            _running.discard(key)


def make_task(row: dict, tasks, by: str = "owner") -> dict:
    """«Сделать задачей» из строки ленты: одна запись ``tasks.add`` (ядро задач, без новых таблиц): название — первая
    строка (≤80), «что дальше» — ответить или прочитать, ``src`` — id строки ленты. Уже есть незакрытая задача с тем же
    ``src`` — возвращаем её (``dup``), второй не заводим."""
    src = row["id"][:200]
    old = next((t for t in tasks.list() if t.get("src") == src and t.get("status") != "done"), None)
    if old:
        return {**old, "dup": True}
    who = f"{row['from']}: " if row.get("from") else ""
    return tasks.add({"title": (who + row.get("line", ""))[:80] or "Сообщение", "status": "todo", "kind": "other",
                      "next": "Прочитать письмо" if row["svc"] == "mail" else "Ответить", "src": src}, by=by)


def running() -> set[str]:
    return set(_running)
