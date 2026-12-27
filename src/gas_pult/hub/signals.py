"""Признаки контакта для объединения (PR 1 из «Объединение контактов», 27.12): телефон, почта, ник, имя — по каждому
чату моста и адресу почты, с источником и датой. Сами по себе ничего не объединяют: сопоставляет ``hub/match.py``,
объединяет человек. Здесь только приведение к одному виду, сбор и хранение (таблица ``signals`` в базе hub).

Правила: телефон — только цифры, «8…» и «+7…» одинаковы, внутренний номер WhatsApp (lid) раскрывается в телефон по
``auth/lid-mapping-*_reverse.json`` и по парам моста ``phones.json``; почта — в нижнем регистре, общие ящики (info@,
office@…) помечаются ``shared`` и в сопоставление не идут; ник — без «@» и адреса профиля. Значения наружу (логи, PR,
отчёты) не выводятся — только числа. Данные Google (Gmail) обрабатывает только этот код, внешним моделям не уходят."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from gas_pult import messengers as M

KINDS = ("phone", "email", "nick", "name")
SHARED_BOX = {"info", "office", "support", "sales", "admin", "noreply", "no-reply", "donotreply", "hello", "mail",
              "contact", "contacts", "team", "hr", "help", "service", "orders", "order", "billing", "accounts", "post",
              "reception", "security", "news", "newsletter", "notifications", "postmaster", "webmaster", "welcome",
              "zakaz", "buh"}
_EMAIL = re.compile(r"^[^@\s<>,;\"]+@[^@\s<>,;\"]+\.[^@\s<>,;\"]+$")
_PHONE_IN_TEXT = re.compile(r"(?<![\w@])(?:\+|00)?\d[\d\s().\-]{8,17}\d(?![\w@])")
TEXT_MAX = 6000


def norm_phone(s) -> str:
    """«+7 (912) 345-67-89», «8 912 345 67 89», «79123456789@s.whatsapp.net» → «79123456789». Не телефон — ''."""
    d = re.sub(r"\D", "", str(s or "").split("@")[0].split(":")[0])
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 11 and d[0] == "8":
        d = "7" + d[1:]
    elif len(d) == 10 and d[0] == "9":                       # без кода страны — российский мобильный
        d = "7" + d
    return d if 10 <= len(d) <= 15 else ""


def norm_email(s) -> str:
    m = re.search(r"<([^<>]+)>", str(s or ""))
    e = (m.group(1) if m else str(s or "")).strip().lower()
    return e if _EMAIL.match(e) else ""


def shared_email(e: str) -> bool:
    """Общий ящик (info@, office@, no-reply@…): принадлежит не человеку, а организации."""
    return e.split("@")[0].split("+")[0] in SHARED_BOX


def norm_nick(s) -> str:
    t = str(s or "").strip().lower()
    t = re.sub(r"^(https?://)?(www\.)?(t\.me|telegram\.me|vk\.com|vk\.ru|max\.ru)/", "", t).strip("/@ ")
    return t if re.fullmatch(r"[\w.\-]{3,40}", t) else ""


def phones_in_text(text: str) -> list[str]:
    """Телефоны из подписи письма: только то, что похоже на номер (10–15 цифр); порядок и повторы убираются."""
    out: list[str] = []
    for m in _PHONE_IN_TEXT.finditer(str(text or "")[:TEXT_MAX]):
        raw = m.group(0).strip()
        if re.search(r"(?:19|20)\d{2}[-./]\d{1,2}[-./]\d{1,2}", raw):          # дата или номер заказа с датой
            continue
        p = norm_phone(raw)
        if not p or (not raw.startswith(("+", "00")) and not (len(p) == 11 and p[0] == "7")):
            continue                                                          # без «+»: только российский вид, 11 цифр
        if p not in out:
            out.append(p)
    return out


# ---------- WhatsApp: телефон по внутреннему номеру ----------
def lid_map(d: Path) -> dict[str, str]:
    """{lid-jid: телефон}: пары моста (``phones.json``) и файлы ``auth/lid-mapping-<lid>_reverse.json``."""
    out: dict[str, str] = {}
    for a, b in M.phones_read(d).items():
        p = norm_phone(b)
        if str(a).endswith("@lid") and p:
            out[str(a)] = p
    for f in (d / "auth").glob("lid-mapping-*_reverse.json"):
        lid = f.name[len("lid-mapping-"):-len("_reverse.json")]
        try:
            p = norm_phone(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
        if lid.isdigit() and p:
            out.setdefault(lid + "@lid", p)
    return out


def wa_phone(jid: str, lids: dict[str, str]) -> str:
    jid = str(jid)
    if jid.endswith("@s.whatsapp.net"):
        return norm_phone(jid)
    return lids.get(jid, "") if jid.endswith("@lid") else ""


def whatsapp_rows(d: Path, jids) -> list[dict]:
    lids, names = lid_map(d), M.names_read(d)
    out = []
    for j in sorted({str(x) for x in jids if x}):
        if j.endswith(("@g.us", "@broadcast")):
            continue
        if p := wa_phone(j, lids):
            out.append(row("whatsapp", j, "phone", p, "jid" if j.endswith("@s.whatsapp.net") else "lid-mapping"))
        if n := names.get(j):
            out.append(row("whatsapp", j, "name", n, "contacts"))
    return out


# ---------- остальные каналы ----------
def row(svc: str, chat: str, kind: str, value: str, source: str) -> dict:
    return {"svc": svc, "chat": str(chat), "kind": kind, "value": str(value), "source": source}


def bridge_rows(svc: str, items) -> list[dict]:
    """Ответ операции ``contacts`` моста (MAX, Telegram) → признаки: телефон, ник, имя."""
    out = []
    for it in items or []:
        chat = str(it.get("chat") or "")
        if not chat:
            continue
        if p := norm_phone(it.get("phone")):
            out.append(row(svc, chat, "phone", p, "profile"))
        if n := norm_nick(it.get("nick")):
            out.append(row(svc, chat, "nick", n, "profile"))
        if (n := " ".join(str(it.get("name") or "").split())[:80]):
            out.append(row(svc, chat, "name", n, "profile"))
    return out


def mail_rows(items, bodies: dict[str, str] | None = None) -> list[dict]:
    """Письма «Входящих» → признаки по адресу отправителя (чат почты — сам адрес): почта и имя из заголовка; телефон из
    подписи — если передан текст письма (``bodies``: адрес → текст). Общие ящики получают источник ``shared``."""
    out, seen = [], set()
    for it in items or []:
        e = norm_email(it.get("addr"))
        if not e or e in seen:
            continue
        seen.add(e)
        src = "shared" if shared_email(e) else "header"
        out.append(row("mail", e, "email", e, src))
        if (n := " ".join(str(it.get("from") or "").split())[:80]) and "@" not in n:
            out.append(row("mail", e, "name", n, src))
        for p in phones_in_text((bodies or {}).get(e, "")):
            out.append(row("mail", e, "phone", p, "signature"))
    return out


def inbox_names(items) -> list[dict]:
    """Имя собеседника из «Входящих» для мессенджеров без отдельной книги контактов (MAX, Telegram, Signal, VK): подпись
    чата. Свои сообщения («Вы») и группы не берём."""
    out, seen = [], set()
    for it in items or []:
        svc, chat = str(it.get("svc") or ""), str(it.get("chat") or "")
        n = " ".join(str(it.get("from") or "").split())[:80]
        if svc in ("mail", "whatsapp", "pult") or not chat or (svc, chat) in seen or not n or n == "Вы" or "@" in n:
            continue
        seen.add((svc, chat))
        out.append(row(svc, chat, "name", n, "inbox"))
    return out


def mail_bodies(items, limit: int = 25, thread=None) -> dict[str, str]:
    """Тексты последних писем по адресам отправителей — только чтобы найти телефон в подписи (``phones_in_text``);
    текст дальше не хранится и не логируется. Чтение ``BODY.PEEK``: отметки «прочитано» нет. Сбой письма — пропуск."""
    if thread is None:
        from gas_pult import inbox
        thread = inbox.thread
    out: dict[str, str] = {}
    for it in items or []:
        e = norm_email(it.get("addr"))
        if not e or e in out or shared_email(e) or len(out) >= limit:
            continue
        try:
            msgs = thread("mail", it["chat"], 1)["messages"]
        except (ValueError, LookupError, OSError, KeyError):
            continue
        out[e] = str((msgs[-1] if msgs else {}).get("text") or "")[:TEXT_MAX]
    return out


def collect(hub, rows_inbox: list[dict], call=None, bodies: dict[str, str] | None = None) -> dict:
    """Собрать признаки со всех подключённых каналов человека и записать. Возвращает только числа. Мост не ответил —
    канал пропускается (сбор не ломается)."""
    call = M.call if call is None else call
    got: dict[str, int] = {}
    wa = {r["chat"] for r in rows_inbox if r.get("svc") == "whatsapp"}
    try:
        wa |= {str(j) for j in M.names_read(M.svc_dir("whatsapp"))}
    except (OSError, ValueError):
        pass
    batch = []
    if wa and M.account("whatsapp"):
        batch += whatsapp_rows(M.svc_dir("whatsapp"), wa)
    for svc in ("maxweb", "telegram"):
        if not M.account(svc):
            continue
        try:
            r = call(svc, "contacts", timeout=30)
        except (M.BridgeError, M.ConsentRequired, M.NotInstalled, OSError, ValueError):
            continue
        batch += bridge_rows("max" if svc == "maxweb" else svc, (r or {}).get("contacts"))
    batch += mail_rows([r for r in rows_inbox if r.get("svc") == "mail"], bodies)
    batch += inbox_names(rows_inbox)
    for r in batch:
        got[r["kind"]] = got.get(r["kind"], 0) + 1
    hub.signal_put(batch)
    return {"signals": len(batch), "by_kind": got, "at": int(time.time())}
