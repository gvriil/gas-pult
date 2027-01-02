"""Чтение для экрана «Мессенджер»: огоньки каналов, чаты без привязки, подсказки, переписка человека одной лентой.

Источник один — те же «Входящие» (``inbox.gather``, ``inbox.thread``) и состояние мостов (``messengers.states``);
второго хранилища сообщений нет. Тексты переписки здесь не логируются и в базу ``hub`` не копируются. Только чтение."""

from __future__ import annotations

import contextvars
import time
from concurrent.futures import ThreadPoolExecutor

from gas_pult import inbox
from gas_pult import messengers as M
from gas_pult.hub import store

LIGHTS = {"ok": "на связи", "wait": "переподключается", "login": "нужен вход"}


def _status(svc: str, probe) -> dict | None:
    """Ответ ``status`` моста или None: не отвечает."""
    try:
        r = probe(svc, "status", timeout=3)
    except (M.BridgeError, M.ConsentRequired, M.NotInstalled, OSError, ValueError):
        return None
    return r if isinstance(r, dict) else {}


def _needs_login(r: dict | None) -> bool:
    """Вход слетел: мост ждёт QR или говорит, что устройство не привязано. Так бывает у MAX («QR authentication
    expired», 25.12): ``account.json`` на месте, мост запущен, но связи нет и не будет, пока человек
    не отсканирует QR заново. Переписка и данные на диске остаются как были."""
    return bool(r) and (bool(r.get("qr")) or r.get("linked") is False)


def lights(states: dict | None = None, probe=None) -> list[dict]:
    """Огоньки подключённых и начатых каналов: ``ok`` — на связи, ``wait`` — мост не запущен или не готов, ``login`` —
    нужен вход. Запущенный мост проверяется ``status`` (``probe`` — вызов моста; по умолчанию ``messengers.call``)."""
    states = M.states() if states is None else states
    probe = M.call if probe is None else probe
    out = []
    for s in states.get("services", []):
        lost = (s.get("lamp") or {}).get("state") == "login"
        if s.get("connected") and (lost or s.get("shared")):   # вход слетел; вход агентов — процесса моста не ждём
            st = "login" if lost else "ok"
        elif s.get("connected"):
            st = "ok" if s.get("running") else "wait"
            if s.get("running"):
                r = _status(s["id"], probe)
                if _needs_login(r):
                    st = "login"
                elif st == "ok" and (r is None or ("ready" in r and not r["ready"])):
                    st = "wait"
        elif s.get("consented"):
            st = "login"
        else:
            continue
        out.append({"svc": s["id"], "title": s.get("title") or s["id"], "state": st, "text": LIGHTS[st],
                    "who": str(s.get("who") or "")[:60], **({"action": "login"} if st == "login" else {})})
    return out


def unlinked(rows: list[dict], hub: store.Hub) -> list[dict]:
    """Чаты «Входящих», не привязанные ни к человеку, ни к агенту: по одному на (канал, чат), свежий сверху."""
    seen: dict[tuple[str, str], dict] = {}
    for r in rows:
        key = (r["svc"], r["chat"])
        if key in seen:
            continue
        if hub.owner_of(*key) is None:
            seen[key] = {"svc": r["svc"], "chat": r["chat"], "title": str(r.get("from") or "")[:80], "ts": r["ts"],
                         "line": r.get("line", ""), "channel": inbox._title(r["svc"])}
    return sorted(seen.values(), key=lambda x: -x["ts"])


MAIL_LOGOS = (("gmail", ("gmail.", "google")), ("yandex", ("yandex",)), ("mailru", ("mail.ru",)),
              ("icloud", ("icloud.", "me.com")))


def mail_boxes() -> list[dict]:
    """Ящики человека для фильтра «куда пришло»: имя, адрес (с маской) и логотип поставщика — по серверу ящика, поэтому
    и у своего домена на Яндексе знак Яндекса."""
    from gas_pult import mailsetup
    out = []
    for b in mailsetup.boxes():
        host = str(b.get("host") or "").lower()
        logo = next((k for k, marks in MAIL_LOGOS if any(m in host for m in marks)), "mail")
        out.append({"box": b["box"], "who": str(b.get("who") or b["box"])[:60], "logo": logo})
    return out


CHATS_FRESH = 60.0                    # список чатов мессенджеров: минуту — без повторного опроса мостов
CHATS_WAIT = 8.0                      # мост не ответил — берём прежний список, остальные каналы показываем
_chats: dict[tuple[str, str], tuple[float, list[dict]]] = {}


def _bridge_chats(svcs: list[str]) -> list[dict]:
    """Чаты подключённых мессенджеров, личные и группы, даже без новых сообщений; мосты — одновременно."""
    who, now = str(M.person_base() or "owner"), time.time()

    def one(svc: str) -> list[dict]:
        at, rows = _chats.get((who, svc), (0.0, []))
        if now - at < CHATS_FRESH:
            return rows
        try:
            got = M.call(svc, "chats", timeout=CHATS_WAIT, limit=150).get("chats") or []
        except (M.BridgeError, M.ConsentRequired, M.NotInstalled, OSError, ValueError):
            return rows
        rows = [{**c, "svc": svc} for c in got if c.get("id")]
        _chats[(who, svc)] = (now, rows)
        return rows
    svcs = [s for s in svcs if s in M.SERVICES]
    if not svcs:
        return []
    with ThreadPoolExecutor(max_workers=len(svcs)) as pool:
        jobs = [pool.submit(contextvars.copy_context().run, one, s) for s in svcs]
        return [c for j in jobs for c in j.result()]


def all_chats(free: list[dict], hub: store.Hub, svcs: list[str]) -> list[dict]:
    """Чаты без карточки: из «Входящих» и из списков самих мессенджеров. ``kind`` — user, group или channel; группа
    названа именем группы, а не автором последнего сообщения. Чаты людей с карточкой не повторяем."""
    known = {(c["svc"], c["chat"]) for c in hub.open_chats()}
    by = {(c["svc"], c["chat"]): c for c in free}
    for c in free:
        c["kind"] = "group" if c["chat"].endswith("@g.us") else "user"
        if c["kind"] == "group":
            c["title"] = c["title"].split(" · ")[0]
    for x in _bridge_chats(svcs):
        key = (x["svc"], str(x["id"]))
        if key in known:
            continue
        kind = str(x.get("kind") or "user")
        c = by.get(key)
        if c is None:
            c = by[key] = {"svc": key[0], "chat": key[1], "title": "", "ts": float(x.get("last") or 0), "line": "",
                           "channel": inbox._title(key[0])}
        c["kind"] = kind
        c["title"] = str(x.get("name") or c["title"] or key[1])[:80]
    return sorted(by.values(), key=lambda c: -c["ts"])


def suggest(cands: list[dict], ents: list[dict]) -> list[dict]:
    """Подсказки «это один человек»: чат без привязки и сущность с тем же именем (без регистра, «ё» = «е»). Пульт только
    предлагает — связывает человек; тёзок не склеиваем: если имя подходит двум сущностям, подсказки нет."""
    by: dict[str, list[dict]] = {}
    for e in ents:
        by.setdefault(store.norm(e["name"]), []).append(e)
    out = []
    for c in cands:
        hit = by.get(store.norm(c["title"]), [])
        if len(hit) == 1 and store.norm(c["title"]):
            out.append({"svc": c["svc"], "chat": c["chat"], "entity": hit[0]["id"], "name": hit[0]["name"],
                        "why": "то же имя"})
    return out


def timeline(ent: dict, limit: int = 30) -> dict:
    """Переписка сущности одной лентой по её каналам с чатом; у каждого сообщения — источник (``svc``, ``channel``).
    Сбой одного канала не ломает остальные: он попадает в ``errors``."""
    msgs, errs = [], []
    for ch in ent["channels"]:
        if not ch["chat"]:
            continue
        try:
            for m in inbox.thread(ch["svc"], ch["chat"], limit)["messages"]:
                msgs.append({**m, "svc": ch["svc"], "channel": inbox._title(ch["svc"]), "cid": ch["id"]})
        except (ValueError, LookupError, OSError) as e:
            errs.append({"cid": ch["id"], "svc": ch["svc"], "error": str(e)[:160]})
    msgs.sort(key=lambda m: m["ts"])
    return {"messages": msgs[-limit * 2:], "errors": errs}


def candidates(rows: list[dict], hub: store.Hub) -> list[dict]:
    """Кого можно импортировать галочками: чаты «Входящих» без привязки и контакты WhatsApp из книги имён моста, с
    которыми ещё нет переписки. Группы показываем, но помечаем (``group``): человеком они не становятся."""
    out = unlinked(rows, hub)
    seen = {(c["svc"], c["chat"]) for c in out} | {(r["svc"], r["chat"]) for r in rows}
    try:
        names = M.names_read(M.svc_dir("whatsapp"))
    except (OSError, ValueError):
        names = {}
    for jid, name in names.items():
        jid = str(jid)
        if not (jid.endswith("@s.whatsapp.net") and name) or ("whatsapp", jid) in seen:
            continue
        if hub.owner_of("whatsapp", jid) is None:
            out.append({"svc": "whatsapp", "chat": jid, "title": str(name)[:80], "ts": 0.0, "line": "",
                        "channel": inbox._title("whatsapp"), "source": "contacts"})
    for c in out:
        c["group"] = c["chat"].endswith("@g.us")
    return fold_whatsapp(out)[:300]


def fold_whatsapp(items: list[dict]) -> list[dict]:
    """Один человек в WhatsApp записан дважды — по телефону и по внутреннему номеру (lid): сворачиваем в одну строку.
    Остаётся чат с перепиской (самый свежий), остальные — в ``also`` (список чатов; при импорте привязываются к тому же
    человеку). Группы и чаты без известного телефона не трогаем. Телефон наружу не выдаётся."""
    from gas_pult.hub import signals
    try:
        lids = signals.lid_map(M.svc_dir("whatsapp"))
    except (OSError, ValueError):
        lids = {}
    by: dict[str, list[dict]] = {}
    for c in items:
        p = signals.wa_phone(c["chat"], lids) if c["svc"] == "whatsapp" and not c["group"] else ""
        if p:
            by.setdefault(p, []).append(c)
    drop: set[int] = set()
    for group in by.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda c: -c["ts"])
        group[0]["also"] = [c["chat"] for c in group[1:]]
        drop |= {id(c) for c in group[1:]}
    return [c for c in items if id(c) not in drop]
