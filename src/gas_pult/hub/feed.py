"""Чтение для экрана «Мессенджер»: огоньки каналов, чаты без привязки, подсказки, переписка человека одной лентой.

Источник один — те же «Входящие» (``inbox.gather``, ``inbox.thread``) и состояние мостов (``messengers.states``);
второго хранилища сообщений нет. Тексты переписки здесь не логируются и в базу ``hub`` не копируются. Только чтение."""

from __future__ import annotations

from gas_pult import inbox
from gas_pult import messengers as M
from gas_pult.hub import store

LIGHTS = {"ok": "на связи", "wait": "переподключается", "login": "нужен вход"}


def _ready(svc: str, probe) -> bool | None:
    """Готов ли мост принимать запросы: операция ``status`` быстрая (доли секунды). True — готов; False — не готов или
    не отвечает; None — мост этого не сообщает (считаем по запуску). Проверено на настоящем MAX 26.12: мост «запущен»,
    но ждёт QR (``ready: false``) — все запросы за чатами висят до таймаута, а огонёк был зелёным."""
    try:
        r = probe(svc, "status", timeout=3)
    except (M.BridgeError, M.ConsentRequired, M.NotInstalled, OSError, ValueError):
        return False
    return bool(r["ready"]) if isinstance(r, dict) and "ready" in r else None


def lights(states: dict | None = None, probe=None) -> list[dict]:
    """Огоньки подключённых и начатых каналов: ``ok`` — на связи, ``wait`` — мост не запущен или не готов, ``login`` —
    нужен вход. Запущенный мост проверяется ``status`` (``probe`` — вызов моста; по умолчанию ``messengers.call``)."""
    states = M.states() if states is None else states
    probe = M.call if probe is None else probe
    out = []
    for s in states.get("services", []):
        if s.get("connected"):
            st = "ok" if s.get("running") else "wait"
            if st == "ok" and _ready(s["id"], probe) is False:
                st = "wait"
        elif s.get("consented"):
            st = "login"
        else:
            continue
        out.append({"svc": s["id"], "title": s.get("title") or s["id"], "state": st, "text": LIGHTS[st],
                    "who": str(s.get("who") or "")[:60]})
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
