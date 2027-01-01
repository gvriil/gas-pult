"""Карточка человека (владелец 26.12: «открыть любого пользователя и сразу понимать, чем он располагает, что ему
разрешено и что у него фактически работает»). Только собирает то, что уже знают другие модули: люди, сеансы, бюджет,
готовность пространства (``space_setup.health``). Своих настроек и хранилища нет. Не проверили — ``unknown``.

Строка: ``allowed`` — разрешено ли человеку, ``state`` — что есть на самом деле, ``text`` — словами, ``fix`` — что
сделать, ``at`` — когда проверено."""

from __future__ import annotations

import time

from gas_pult import space_setup, tenants
from gas_pult.people import TITLES, expired

MODELS = tuple(space_setup.SOURCES)


def _day(ts) -> str:
    return time.strftime("%d.%m.%Y", time.localtime(ts))


def general(panel, p: dict) -> list[dict]:
    slug, uid = p.get("tenant"), p["id"]
    mail, nick = (p.get("email") or {}).get("address"), p.get("username")
    contacts = [x for x in (mail, f"@{nick}" if nick else "") if x]
    last = p.get("last") or {}
    n = panel.auth.counts().get(uid, 0)
    role = TITLES.get(p["role"], p["role"])
    if slug:
        role += ", сам выбирает модель" if p.get("level") == "ambassador" else ", модель задаёте вы"
    until = p.get("access_until")
    if p.get("paused"):
        access = "на паузе"
    elif not until:
        access = "бессрочный"
    else:
        access = ("закончился " if expired(p) else "до ") + _day(until)
        if p.get("renew_days"):
            access += f", продлевается сам на {p['renew_days']} дней"
    rows = [("Контакты", ", ".join(contacts) or "не указаны"), ("Роль", role), ("Доступ", access),
            ("Последний вход", f"{_day(last['at'])}, {last.get('device') or 'устройство не определено'}"
             if last.get("at") else "ещё не входил"), ("Устройств со входом", str(n))]
    if slug:
        t = tenants.load(slug) or {}
        rows.insert(1, ("Пространство", t.get("title") or slug))
        try:
            rows.append(("Открытых чатов", str(len(panel.space_windows(slug)))))
        except Exception:                       # tmux или sudo не ответили: карточка всё равно нужна
            rows.append(("Открытых чатов", "неизвестно"))
    return [{"k": k, "v": v} for k, v in rows]


def money(panel, p: dict, m: space_setup.Setup) -> list[dict]:
    slug, rows = p["tenant"], []
    paid = bool(p.get("paid_models"))
    rows.append(("Платный API", f"до ${p.get('paid_daily_usd') or 1:g} в день, платите вы" if paid else "выключен"))
    b = panel.space_budget(slug)
    if b:
        rows.append(("Запас пространства", b["text"]))
    rows.append(("Если вход модели выпадет", "чат сам перейдёт на OpenRouter" if "openrouter" in m.keys(slug)
                 else "запасной модели нет, придёт сообщение вам"))
    return [{"k": k, "v": v} for k, v in rows]


def card(panel, uid: int) -> dict:
    """Всё о человеке одним ответом. Без пространства — только общие сведения: он работает на сервере владельца."""
    p = next((x for x in panel.people_list() if x["id"] == int(uid)), None)
    if not p:
        raise LookupError("такого человека нет в списке")
    slug = p.get("tenant")
    out = {"id": p["id"], "name": p.get("name") or ("Владелец" if p["role"] == "owner" else f"ID {p['id']}"),
           "role": p["role"], "space": slug or "", "paused": bool(p.get("paused")),
           "renew_days": p.get("renew_days") or 0, "access_until": p.get("access_until") or 0,
           "general": general(panel, p), "money": [], "models": [], "tools": []}
    if not slug:
        return out
    m = panel.space_setup
    if not tenants.load(slug):
        out["note"] = "Пространство в архиве или убрано с сервера."
        return out
    who = "ваше подключение", "отдельный вход"
    for r in m.health(slug)["rows"]:
        if r["id"] in MODELS:
            ok = panel.people.provider_ok(uid, r["id"])
            if r["id"] == "openrouter":
                ok = ok and bool(p.get("paid_models"))
            mine = r["id"] == "openrouter" or (r["id"] == "claude" and m.claude_file(slug))
            text = f"{r['text']}, {who[0] if mine else who[1]}" if r["state"] == "ok" else r["text"]
            out["models"].append({**r, "allowed": ok, "text": text})
        else:
            out["tools"].append({**r, "allowed": True})
    out["money"] = money(panel, p, m)
    return out
