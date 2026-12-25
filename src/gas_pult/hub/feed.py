"""Чтение для экрана «Мессенджер»: огоньки каналов, чаты без привязки, подсказки, переписка человека одной лентой.

Источник один — те же «Входящие» (``inbox.gather``, ``inbox.thread``) и состояние мостов (``messengers.states``);
второго хранилища сообщений нет. Тексты переписки здесь не логируются и в базу ``hub`` не копируются. Только чтение."""

from __future__ import annotations

from gas_pult import inbox
from gas_pult import messengers as M
from gas_pult.hub import store

LIGHTS = {"ok": "на связи", "wait": "переподключается", "login": "нужен вход"}


def lights(states: dict | None = None) -> list[dict]:
    """Огоньки подключённых и начатых каналов: ``ok`` — на связи, ``wait`` — мост не запущен, ``login`` — нужен вход."""
    states = M.states() if states is None else states
    out = []
    for s in states.get("services", []):
        if s.get("connected"):
            st = "ok" if s.get("running") else "wait"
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
