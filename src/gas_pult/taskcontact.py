"""Связь с человеком и обратная связь (T129, шаг 1б): каналы, обращение, страница ответа, календарь, заметки, повтор.

Слова владельца 16.12: «подключал каждому участнику возможные каналы связи и выбирал через что связаться … и обратную
связь тоже получал». Путь одного поручения: карточка → «Связаться» (каналы человека, предпочтительный первым) →
готовый текст → личная ссылка ответа «Принял / Вопрос / Готово» → ответ в той же карточке → владелец принял результат.

Здесь — **только модель** (чистые функции и таблицы для пробного переноса на копии); ручек API, страницы ответа и
отправки пока нет — они отдельным PR-черновиком, проба — на тестовом получателе. Ничего не отправляется.

- **Каналы** человека (``persons.data``): ``telegram`` · ``whatsapp`` · ``email`` · ``sms`` · ``phone`` · ``max``; по
  одному на вид; предпочтительный; часы тишины; согласие по каналу. Значения (телефон, ник, почта) — только в базе.
- **Два способа связаться.** ``manual`` — пульт собирает готовый текст и ссылку ``wa.me`` / ``mailto:`` / ``sms:`` /
  ``tel:`` / Telegram; сообщение отправляет сам владелец в своём приложении (подключать ничего не нужно). ``auto`` —
  отправляет пульт (Telegram-бот, почта; WhatsApp — только официальный Cloud API, позже): нужны согласие человека,
  не часы тишины и «Да» владельца на этот текст. Неофициальные мосты (Baileys) не включаем — решение 23.11.
- **Обращение** (``outreach``): канал, способ, черновик, ``draft → ready → sent → opened → replied``; личная ссылка
  ответа — те же параметры, что у ссылок анкеты (``onboarding.Links``: 25 знаков из 62, 148 бит; в базе только хеш,
  срок, без входа). Ответ ``accepted`` / ``question`` / ``done`` / ``declined`` / ``text`` меняет поручение и пишется в
  его историю.
- **Событие календаря**, **заметка** (превращается в поручение одной кнопкой), **напоминание с повтором и «отложить»**.

Только стандартная библиотека.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import string
import time
from datetime import UTC, date, datetime, timedelta
from urllib.parse import quote

from gas_pult import reminders, taskcore

CHANNELS = ("telegram", "whatsapp", "email", "sms", "phone", "max")
CHANNEL_TITLES = {"telegram": "Telegram", "whatsapp": "WhatsApp", "email": "Почта", "sms": "SMS", "phone": "Позвонить",
                  "max": "MAX"}
AUTO_CHANNELS = ("telegram", "email")        # пульт отправляет сам; WhatsApp — Cloud API позже, MAX — не подключён
CONSENT_HOW = ("link", "oral", "written")    # по ссылке, устно (записал владелец), письменно
MAX_CHANNELS = len(CHANNELS)

PHONE = re.compile(r"^\+\d{7,15}$")
TG_USER = re.compile(r"^@[A-Za-z][A-Za-z0-9_]{4,31}$")
EMAIL = re.compile(r"^[^@\s,;<>()]{1,64}@[^@\s,;<>()]{1,200}\.[A-Za-z]{2,24}$")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# ---------- каналы человека ----------

def clean_channel(c: dict) -> dict:
    """Один канал: ``{kind, value}``. Телефон — в международном виде (+…); Telegram — ``@ник`` или телефон; почта —
    одна, без списков. Лишнее отбрасывается, ошибка — ValueError с понятным текстом."""
    kind, value = str(c.get("kind") or ""), " ".join(str(c.get("value") or "").split())
    if kind not in CHANNELS:
        raise ValueError("канал: " + ", ".join(CHANNELS))
    if kind in ("whatsapp", "sms", "phone") or (kind == "telegram" and not value.startswith("@")):
        value = re.sub(r"[\s().-]", "", value)
        if not PHONE.match(value):
            raise ValueError("телефон — в международном виде: +79990000000")
    elif kind == "telegram":
        if not TG_USER.match(value):
            raise ValueError("Telegram — @ник (от 5 знаков) или телефон")
    elif kind == "email":
        if not EMAIL.match(value):
            raise ValueError("почта: адрес@домен")
        value = value.rsplit("@", 1)[0] + "@" + value.rsplit("@", 1)[1].lower()
    else:
        value = value[:80]
        if not value:
            raise ValueError("укажите, как найти человека в MAX")
    return {"kind": kind, "value": value}


def clean_contact(d: dict) -> dict:
    """Каналы, предпочтительный, часы тишины и согласие человека → то, что кладётся в ``persons.data``."""
    chans, seen = [], set()
    for c in d.get("channels") or []:
        ch = clean_channel(c)
        if ch["kind"] in seen:
            raise ValueError(f"канал «{CHANNEL_TITLES[ch['kind']]}» уже есть: по одному каналу каждого вида")
        seen.add(ch["kind"])
        chans.append(ch)
    pref = d.get("preferred")
    if pref and pref not in seen:
        raise ValueError("предпочтительный канал не подключён")
    out = {"channels": chans, "preferred": pref or (chans[0]["kind"] if chans else None)}
    if d.get("title"):
        out["title"] = " ".join(str(d["title"]).split())[:80]        # «управляющий, Терраса» — как человека называть
    q = d.get("quiet")
    if q:
        if not (HHMM.match(str(q.get("from"))) and HHMM.match(str(q.get("to")))) or q["from"] == q["to"]:
            raise ValueError("часы тишины: с ЧЧ:ММ до ЧЧ:ММ")
        reminders.zone(q.get("tz"))                                  # неизвестный пояс — ValueError
        out["quiet"] = {"from": q["from"], "to": q["to"], "tz": q.get("tz") or ""}
    consent = {}
    for kind, c in (d.get("consent") or {}).items():
        if kind not in seen or c.get("how") not in CONSENT_HOW:
            raise ValueError("согласие: канал подключён, способ — " + ", ".join(CONSENT_HOW))
        consent[kind] = {"at": float(c.get("at") or 0), "how": c["how"]}
    out["consent"] = consent
    return out


def order_channels(contact: dict) -> list[dict]:
    """Каналы для экрана «Связаться»: предпочтительный первым, остальные — в порядке подключения."""
    pref = contact.get("preferred")
    return sorted(contact.get("channels") or [], key=lambda c: c["kind"] != pref)


def quiet_until(contact: dict, now: datetime) -> str:
    """Идут часы тишины — «ЧЧ:ММ», когда они кончатся (по поясу человека); иначе пусто. ``now`` — aware."""
    q = contact.get("quiet")
    if not q:
        return ""
    local = now.astimezone(reminders.zone(q.get("tz")))
    cur, a, b = local.strftime("%H:%M"), q["from"], q["to"]
    inside = a <= cur < b if a < b else (cur >= a or cur < b)          # «22:00–08:00» переходит через полночь
    return b if inside else ""


def can_send(contact: dict, kind: str, mode: str, approved: bool, now: datetime) -> tuple[bool, str]:
    """Можно ли сейчас связаться. ``manual`` — отправляет владелец сам: только подсказка про часы тишины, запрета нет.
    ``auto`` — отправляет пульт: канал подключён и допускает автоотправку, есть согласие, не часы тишины, есть «Да»."""
    if kind not in {c["kind"] for c in contact.get("channels") or []}:
        return False, "канал не подключён"
    if mode == "manual":
        q = quiet_until(contact, now)
        return True, f"у человека часы тишины до {q}" if q else ""
    if mode != "auto":
        return False, "способ: manual или auto"
    if kind not in AUTO_CHANNELS:
        return False, "через этот канал пульт пока не отправляет сам — откройте приложение с готовым текстом"
    if kind not in (contact.get("consent") or {}):
        return False, "нет согласия человека на сообщения от пульта"
    if q := quiet_until(contact, now):
        return False, f"часы тишины до {q}"
    if not approved:
        return False, "нет «Да» владельца на этот текст"
    return True, ""


def open_link(kind: str, value: str, text: str, subject: str = "") -> dict:
    """Ссылка, которая открывает нужное приложение с готовым текстом: ``{url, copy}``. ``copy`` — приложение не
    принимает текст в ссылке (Telegram по нику, MAX): экран копирует текст в буфер и просит вставить."""
    text = text[:1000]
    digits = value.lstrip("+")
    if kind == "whatsapp":
        return {"url": f"https://wa.me/{digits}?text={quote(text, safe='')}", "copy": False}
    if kind == "telegram":
        url = "https://t.me/+" + digits if not value.startswith("@") else "https://t.me/" + value[1:]
        return {"url": url, "copy": True}
    if kind == "email":
        return {"url": f"mailto:{value}?subject={quote(subject, safe='')}&body={quote(text, safe='')}", "copy": False}
    if kind == "sms":
        return {"url": f"sms:{value}?&body={quote(text, safe='')}", "copy": False}
    if kind == "phone":
        return {"url": "tel:" + value, "copy": False}
    return {"url": "", "copy": True}


def draft(title: str, *, name: str = "", asker: str = "", due: str = "", done_when: str = "", url: str = "") -> str:
    """Готовый текст человеку: коротко, без служебных слов; ссылка ответа — последней строкой."""
    lines = [f"Здравствуйте{', ' + name if name else ''}!",
             f"{asker + ' просит' if asker else 'Просьба'}: {' '.join(title.split())[:200]}."]
    if due:
        lines.append(f"Срок: {due}.")
    if done_when:
        lines.append(f"Готово, когда: {' '.join(done_when.split())[:200]}.")
    if url:
        lines.append(f"Ответьте одним нажатием: {url}")
    return "\n".join(lines)[:900]


# ---------- обращение и ссылка ответа ----------

OUT_STATES = ("draft", "ready", "sent", "opened", "replied", "failed", "expired")
OUT_NEXT = {"draft": {"ready", "sent", "failed"}, "ready": {"draft", "sent", "failed"},
            "sent": {"opened", "replied", "failed", "expired"}, "opened": {"replied", "expired"},
            "replied": {"replied"}, "failed": {"draft"}, "expired": set()}
REPLIES = {"accepted": "Принял", "question": "Есть вопрос", "done": "Готово", "declined": "Не смогу",
           "text": "Сообщение"}
NEED_TEXT = ("question", "text")
REPLY_MAX, TEXT_MAX, LINK_DAYS = 20, 1000, 14
CODE_ALPHABET, CODE_LEN = string.ascii_letters + string.digits, 25     # как у onboarding.Links: 148 бит


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))


def new_outreach(assignment_id: str, person_id: str, channel: str, mode: str, text: str, now: float,
                 days: int = LINK_DAYS) -> tuple[dict, str]:
    """Обращение и личный код (``код`` показывается один раз — в тексте; в записи только хеш)."""
    if channel not in CHANNELS or mode not in ("manual", "auto"):
        raise ValueError("канал или способ неверен")
    code = new_code()
    out = {"id": "o-" + secrets.token_hex(5), "assignment_id": assignment_id, "person_id": person_id,
           "channel": channel, "mode": mode, "state": "draft", "text": text[:2000], "token_hash": code_hash(code),
           "exp": now + max(1, min(int(days), 90)) * 86400, "created": now, "sent_at": None, "opened_at": None,
           "replied_at": None, "replies": []}
    return out, code


def advance(out: dict, state: str, now: float) -> dict:
    """Перевести обращение дальше по графу; назад и в сторону нельзя. Ставит отметки времени."""
    if state not in OUT_NEXT.get(out["state"], ()):
        raise ValueError(f"из «{out['state']}» в «{state}» нельзя")
    out = {**out, "state": state}
    stamp = {"sent": "sent_at", "opened": "opened_at", "replied": "replied_at"}.get(state)
    if stamp and not out.get(stamp):
        out[stamp] = now
    return out


def status_label(rec: dict, *, sent: bool = False, view: str = "orders") -> str:
    """Подпись статуса на экране — словами владельца: «Ждём ответа», «Примите результат», «Есть вопрос», «В работе»,
    «Не отправлено», «Готово». ``sent`` — исполнителю уже написали (обращение ``sent`` и позже). В «Системе» вместо
    «Есть вопрос» — «Ждёт вас»."""
    st = rec["status"]
    if st == "done":
        return "Готово"
    if st == "cancelled":
        return "Отменено"
    act = rec.get("owner_action")
    if st == "waiting" and rec.get("waiting_on") == taskcore.OWNER:
        if act == "accept":
            return "Примите результат"
        return "Есть вопрос" if view == "orders" else "Ждёт вас"
    if st == "waiting":
        return "Ждём ответа"
    if st == "doing":
        return "В работе"
    if rec.get("assignee") not in (None, taskcore.OWNER):
        return "Ждём ответа" if sent else "Не отправлено"
    return "Новое"


def reply_view(rec: dict, out: dict, asker: str = "") -> dict:
    """Всё, что видит получатель на странице ответа: одно поручение, без остальных данных пульта."""
    return {"title": rec["title"], "due": rec.get("due"), "done_when": rec.get("done_when") or "", "asker": asker,
            "status": rec["status"], "actions": [] if rec["status"] in ("done", "cancelled") else list(REPLIES),
            "replied": [{"kind": r["kind"], "at": r["at"]} for r in out.get("replies", [])]}


def apply_reply(rec: dict, out: dict, kind: str, text: str, now: float) -> tuple[dict, dict, dict]:
    """Ответ получателя → (поручение, обращение, событие истории). Ответ меняет только это поручение:

    - ``accepted`` — «в работе»; ``question`` / ``declined`` / ``done`` — «ждём владельца» (``waiting_on`` — он;
      «готово» — приёмка за ним, поручение закрывает владелец); ``text`` — только запись в истории.
    - закрытое поручение статус не меняет — ответ остаётся в истории; обращение не ``sent``/``opened``/``replied`` или
      со сроком в прошлом — ответ не принимается; не больше ``REPLY_MAX`` ответов на ссылку.
    """
    if kind not in REPLIES:
        raise ValueError("ответ: " + ", ".join(REPLIES))
    text = " ".join(str(text or "").split())[:TEXT_MAX]
    if kind in NEED_TEXT and not text:
        raise ValueError("напишите, что именно")
    if out["state"] not in ("sent", "opened", "replied") or now > out["exp"]:
        raise ValueError("ссылка не действует")
    if rec["id"] != out["assignment_id"]:
        raise ValueError("ссылка относится к другому поручению")
    if len(out.get("replies", [])) >= REPLY_MAX:
        raise ValueError("слишком много ответов по этой ссылке")
    old, new = rec["status"], rec["status"]
    rec = {**rec, "updated": now}
    if rec["status"] not in ("done", "cancelled"):
        if kind == "accepted" and rec["status"] == "new":
            new, rec["status"] = "doing", "doing"
        elif kind in ("question", "declined", "done"):
            new, rec["status"], rec["waiting_on"] = "waiting", "waiting", taskcore.OWNER
            rec["owner_action"] = "accept" if kind == "done" else "answer"     # «Примите результат» / «Есть вопрос»
    out = {**out, "replies": [*out.get("replies", []), {"kind": kind, "text": text, "at": now}]}
    if out["state"] != "replied":
        out = advance(out, "replied", now)
    ev = {"at": now, "by": out["person_id"], "kind": "reply", "old": old, "new": new,
          "note": (REPLIES[kind] + (": " + text if text else ""))[:500]}
    return rec, out, ev


# ---------- событие календаря ----------

def _local(at: str, tz: str) -> datetime:
    return datetime.strptime(reminders.normalize(at), "%Y-%m-%dT%H:%M").replace(tzinfo=reminders.zone(tz))


def new_event(title: str, start: str, tz: str, *, minutes: int = 60, place: str = "", remind: tuple = (15,),
              scope: str = "work", assignment_id: str | None = None, space: str = "", now: float | None = None) -> dict:
    """Событие календаря, связанное с поручением. ``remind`` — за сколько минут напомнить (в самом событии, VALARM)."""
    if not str(title).strip():
        raise ValueError("нужно название события")
    if scope not in reminders.SCOPES:
        raise ValueError("личное или рабочее: personal / work")
    if not 1 <= int(minutes) <= 24 * 60:
        raise ValueError("длительность: от 1 минуты до суток")
    if any(not 0 <= int(m) <= 7 * 24 * 60 for m in remind):
        raise ValueError("напоминание: от 0 минут до недели")
    _local(start, tz)
    eid = "e-" + secrets.token_hex(5)
    return {"id": eid, "assignment_id": assignment_id, "title": " ".join(str(title).split())[:200],
            "start": reminders.normalize(start), "tz": tz, "minutes": int(minutes), "place": str(place)[:200],
            "remind": [int(m) for m in remind][:5], "scope": scope, "space": space, "uid": eid + "@gas-pult",
            "calendar": "", "created": time.time() if now is None else now}


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _fold(line: str) -> list[str]:
    """Строка iCalendar длиннее 75 байт переносится (RFC 5545, 3.1); многобайтовый знак не рвётся."""
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode()) > (75 if not out else 74):
            out.append(cur)
            cur = ch
        else:
            cur += ch
    out.append(cur)
    return [out[0], *(" " + x for x in out[1:])]


def ics(ev: dict, now: datetime | None = None) -> str:
    """Файл ``.ics`` одного события: время в UTC (без описания пояса — телефон покажет местное), напоминания внутри
    события (``VALARM``) — то, чего не хватало в записи через «Да» (354: «напоминание внутри события — нет»)."""
    start = _local(ev["start"], ev["tz"]).astimezone(UTC)
    end = start + timedelta(minutes=ev["minutes"])
    fmt = "%Y%m%dT%H%M%SZ"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//gas-pult//task-core//RU", "CALSCALE:GREGORIAN",
             "BEGIN:VEVENT", f"UID:{ev['uid']}", f"DTSTAMP:{(now or datetime.now(UTC)).astimezone(UTC).strftime(fmt)}",
             f"DTSTART:{start.strftime(fmt)}", f"DTEND:{end.strftime(fmt)}", f"SUMMARY:{_esc(ev['title'])}"]
    if ev.get("place"):
        lines.append(f"LOCATION:{_esc(ev['place'])}")
    for m in ev.get("remind") or []:
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(ev['title'])}",
                  f"TRIGGER:-PT{int(m)}M" if m else "TRIGGER:PT0S", "END:VALARM"]
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(x for ln in lines for x in _fold(ln)) + "\r\n"


# ---------- «Сегодня» одной лентой ----------

def timeline(recs: list[dict], events: list[dict], day: str) -> dict:
    """Встречи и поручения одной лентой по времени + отдельно «Ждём ответа». ``day`` — ``ГГГГ-ММ-ДД``. В ленту идут:
    события дня; напоминания дня; поручения со сроком в этот день (без времени — внизу, «в течение дня»). Закрытые и
    отложенные («не показывать до») не показываются; просроченные — всегда. «Ждём ответа» — те, где мяч у другого."""
    feed, waiting = [], []
    for e in events:
        if e["start"][:10] == day:
            feed.append({"at": e["start"][11:16], "kind": "event", "id": e["id"], "title": e["title"],
                         "scope": e.get("scope", "work")})
    for r in recs:
        if r["status"] in ("done", "cancelled"):
            continue
        if r["status"] == "waiting" and r.get("waiting_on") not in (None, taskcore.OWNER):
            waiting.append({"id": r["id"], "title": r["title"], "waiting_on": r["waiting_on"],
                            "since": r.get("updated") or r.get("created")})
            continue
        if taskcore.hidden_now(r, day):
            continue
        if r.get("remind_at") and str(r["remind_at"])[:10] == day:
            feed.append({"at": str(r["remind_at"])[11:16], "kind": "remind", "id": r["id"], "title": r["title"]})
        elif r.get("due") and str(r["due"]) <= day:
            feed.append({"at": None, "kind": "overdue" if str(r["due"]) < day else "due", "id": r["id"],
                         "title": r["title"]})
    feed.sort(key=lambda x: (x["at"] is None, x["at"] or "", x["kind"], x["id"]))
    waiting.sort(key=lambda x: x["since"] or 0)
    return {"day": day, "feed": feed, "waiting": waiting}


# ---------- заметка ----------

NOTE_MAX = 5000


def new_note(text: str, *, by: str = taskcore.OWNER, space: str = "", voice: str = "",
             now: float | None = None) -> dict:
    """Заметка — текст или голос без срока и исполнителя; поручением становится одной кнопкой (``note_to_assignment``).
    """
    text = str(text or "").strip()[:NOTE_MAX]
    if not text and not voice:
        raise ValueError("пустая заметка")
    return {"id": "n-" + secrets.token_hex(5), "text": text, "voice": voice, "by": by, "space": space,
            "created": time.time() if now is None else now, "converted_to": None}


def note_to_assignment(note: dict, *, title: str = "", now: float | None = None) -> tuple[dict, dict]:
    """(поручение, заметка с ``converted_to``). Заметка остаётся (ничего не пропадает); источник поручения — заметка."""
    if note.get("converted_to"):
        raise ValueError("заметка уже стала поручением")
    now = time.time() if now is None else now
    ttl = " ".join((title or note["text"]).split())[:200] or "Из голосовой заметки"
    rec = taskcore.new_assignment(ttl, by=note["by"], space=note["space"], now=now,
                                  source={"kind": "manual", "ext": "note:" + note["id"]})
    return rec, {**note, "converted_to": rec["id"]}


# ---------- напоминание с повтором и «отложить» ----------

FREQ = ("daily", "weekly", "monthly")


def clean_repeat(r: dict | None) -> dict | None:
    """Правило повтора: ``freq`` daily|weekly|monthly, ``interval`` ≥ 1, ``byday`` (0 — понедельник) для недельного,
    ``until`` дата
    или ``count`` — не больше одного из двух; без ограничения — до отмены."""
    if not r:
        return None
    if r.get("freq") not in FREQ:
        raise ValueError("повтор: " + ", ".join(FREQ))
    interval = int(r.get("interval", 1))
    if not 1 <= interval <= 365:
        raise ValueError("повтор: интервал от 1 до 365")
    out = {"freq": r["freq"], "interval": interval}
    if r.get("byday"):
        if r["freq"] != "weekly" or any(int(d) not in range(7) for d in r["byday"]):
            raise ValueError("дни недели — только у недельного повтора, 0–6")
        out["byday"] = sorted({int(d) for d in r["byday"]})
    if r.get("until") and r.get("count"):
        raise ValueError("повтор: либо «до даты», либо «столько раз»")
    if r.get("until"):
        out["until"] = date.fromisoformat(str(r["until"])).isoformat()
    if r.get("count"):
        out["count"] = max(1, min(int(r["count"]), 1000))
    return out


def set_repeat(rec: dict, rule: dict | None) -> dict:
    """Повтор у напоминания: правило проверено, первое время запомнено (``anchor``) — по нему считаются недели, месяцы и
    «столько раз», даже когда ``remind_at`` уже сдвинулось на следующий раз."""
    rule = clean_repeat(rule)
    if rule and not rec.get("remind_at"):
        raise ValueError("повтор — у напоминания: сначала время")
    return {**rec, "repeat": {**rule, "anchor": rec["remind_at"]} if rule else None}


def _add_months(d: date, n: int, day: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    last = (date(y + (m + 1) // 12, (m + 1) % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m + 1, min(day, last))


def _dates(base: date, rule: dict):
    """Даты повтора по порядку, начиная с ``base`` (включая её, если подходит)."""
    k, step = 0, rule["interval"]
    if rule["freq"] == "daily":
        while True:
            yield base + timedelta(days=k * step)
            k += 1
    elif rule["freq"] == "weekly":
        week0 = base - timedelta(days=base.weekday())
        days = rule.get("byday") or [base.weekday()]
        while True:
            for d in days:
                x = week0 + timedelta(weeks=k * step, days=d)
                if x >= base:
                    yield x
            k += 1
    else:
        while True:
            yield _add_months(base.replace(day=1), k * step, base.day)
            k += 1


def next_occurrence(rec: dict, after: datetime) -> datetime | None:
    """Ближайшее время повтора строго после ``after`` (aware); конец правила — None. Местное время человека не
    сдвигается при смене лета и зимы — берётся заново на каждую дату."""
    rule = rec.get("repeat")
    if not rule or not rec.get("remind_at"):
        return None
    first = reminders.when({**rec, "remind_at": rule.get("anchor") or rec["remind_at"]})   # отсчёт — от первого раза
    zone, hhmm = first.tzinfo, first.strftime("%H:%M")
    last = date.fromisoformat(rule["until"]) if rule.get("until") else None
    for n, d in enumerate(_dates(first.date(), rule), 1):
        if (rule.get("count") and n > rule["count"]) or (last and d > last) or n > 20000:
            return None
        at = datetime.strptime(f"{d.isoformat()}T{hhmm}", "%Y-%m-%dT%H:%M").replace(tzinfo=zone)
        if at > after:
            return at
    return None


def effective_remind(rec: dict) -> datetime | None:
    """Когда напомнить: «отложено до» важнее назначенного; закрытое и уже напомненное (без повтора) — никогда."""
    if rec.get("status") in ("done", "cancelled"):
        return None
    if rec.get("snoozed_until"):
        return _local(rec["snoozed_until"], rec.get("tz"))
    if rec.get("reminded_at"):                     # текущее время уже отправлено (с повтором ``fire`` его чистит)
        return None
    return reminders.when(rec)


def snooze(rec: dict, now: datetime, *, minutes: int | None = None, until: str | None = None) -> dict:
    """«Отложить»: на N минут или до времени ``ГГГГ-ММ-ДД ЧЧ:ММ`` (в поясе записи); время и повтор остаются."""
    if bool(minutes) == bool(until):
        raise ValueError("отложить: либо на N минут, либо до времени")
    zone = reminders.zone(rec.get("tz"))
    at = now.astimezone(zone) + timedelta(minutes=int(minutes)) if minutes else _local(until, rec.get("tz"))
    if at <= now:
        raise ValueError("время «отложить» уже прошло")
    return {k: v for k, v in rec.items() if k != "reminded_at"} | {"snoozed_until": at.strftime("%Y-%m-%dT%H:%M")}


def fire(rec: dict, now: datetime) -> dict:
    """Напоминание ушло: снять «отложено»; с повтором — следующее время (``reminded_at`` чистится), без — отметка."""
    rec = {k: v for k, v in rec.items() if k != "snoozed_until"}
    nxt = next_occurrence(rec, now) if rec.get("repeat") else None
    if nxt:
        rec.pop("reminded_at", None)
        rec["remind_at"] = nxt.strftime("%Y-%m-%dT%H:%M")
    else:
        rec["reminded_at"] = now.timestamp()
    return rec


# ---------- таблицы для пробного переноса на копии ----------

TABLES = ("outreach", "calendar_events", "notes")
DDL = [
    """CREATE TABLE IF NOT EXISTS outreach (id TEXT PRIMARY KEY, assignment_id TEXT NOT NULL, person_id TEXT NOT NULL,
        channel TEXT NOT NULL, mode TEXT NOT NULL, state TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
        exp REAL NOT NULL, created REAL NOT NULL, sent_at REAL, opened_at REAL, replied_at REAL, batch TEXT,
        data TEXT NOT NULL DEFAULT '{}')""",
    "CREATE INDEX IF NOT EXISTS outreach_assignment ON outreach (assignment_id)",
    """CREATE TABLE IF NOT EXISTS calendar_events (id TEXT PRIMARY KEY, assignment_id TEXT, start TEXT NOT NULL,
        tz TEXT NOT NULL, space TEXT NOT NULL DEFAULT '', batch TEXT, data TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY, space TEXT NOT NULL DEFAULT '', created REAL NOT NULL,
        converted_to TEXT, batch TEXT, data TEXT NOT NULL)""",
]


def ensure(con: sqlite3.Connection):
    for sql in DDL:
        con.execute(sql)


def save_outreach(con: sqlite3.Connection, out: dict, batch: str | None = None):
    """Записать обращение: текст, ответы и прочее — в ``data``; поля для поиска — колонками."""
    data = {k: out[k] for k in ("text", "replies") if k in out}
    con.execute("INSERT OR REPLACE INTO outreach (id, assignment_id, person_id, channel, mode, state, token_hash, exp,"
                " created, sent_at, opened_at, replied_at, batch, data) VALUES (" + ", ".join("?" * 14) + ")",
                (out["id"], out["assignment_id"], out["person_id"], out["channel"], out["mode"], out["state"],
                 out["token_hash"], out["exp"], out["created"], out["sent_at"], out["opened_at"], out["replied_at"],
                 batch, json.dumps(data, ensure_ascii=False)))


def find_by_code(con: sqlite3.Connection, code: str, now: float) -> dict | None:
    """Обращение по личному коду; неверный, неизвестный и просроченный код — одинаково None (не выдаём, что есть)."""
    if not re.fullmatch(rf"[A-Za-z0-9]{{{CODE_LEN}}}", str(code or "")):
        return None
    r = con.execute("SELECT id, assignment_id, person_id, channel, mode, state, token_hash, exp, created, sent_at,"
                    " opened_at, replied_at, data FROM outreach WHERE token_hash = ?", (code_hash(code),)).fetchone()
    if not r or now > r[7]:
        return None
    keys = ("id", "assignment_id", "person_id", "channel", "mode", "state", "token_hash", "exp", "created", "sent_at",
            "opened_at", "replied_at")
    return {**dict(zip(keys, r[:12], strict=True)), **json.loads(r[12] or "{}")}
