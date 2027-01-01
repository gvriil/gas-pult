"""Напоминание на время (персональная «Лагода», 14.12): «Напомни завтра в десять уточнить у Саши смету».

Напоминание — обычная задача пульта (``tasks.py``) с полями:

- ``remind_at`` — местное время человека ``ГГГГ-ММ-ДДTЧЧ:ММ``; ``tz`` — его часовой пояс (IANA, «Europe/Moscow»);
  пояса нет — пояс сервера на момент постановки (записываем явно, чтобы смена пояса сервера ничего не сдвинула);
- ``scope`` — ``personal`` (личное) или ``work`` (рабочее): личное не попадает в рабочую сводку (``brief.py``);
- ``reminded_at`` — когда напоминание ушло (отметка ставится ДО отправки: бот и панель не пришлют его дважды).

Перенос — новое ``remind_at``/``tz``: отметка снимается, напоминание придёт в новое время. Отмена — задача
«выполнено» или удалена: такие не напоминаются. Дубль — та же формулировка, то же время и тот же вид у открытой
задачи: ``Tasks.add`` вернёт уже существующую (``dup: true``), второй записи нет.

Отправка — только самому человеку (владельцу) через общую точку доставки (``notifyroute``): телефон, Telegram,
почта — что он выбрал. Другим людям напоминание ничего не отправляет.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

AT = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})$")
SCOPES = {"personal": "личное", "work": "рабочее"}
LATE = timedelta(hours=12)        # сервер лежал дольше — всё равно пришлём, но с пометкой «опоздало»
MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
          "ноября", "декабря")
DAYS = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")


def day_words(iso: str, today: str) -> str:
    """«2026-12-18» → «18 декабря»; год — только если до даты больше полугода. Не дата — как есть."""
    try:
        d = date.fromisoformat(str(iso)[:10])
        far = abs((d - date.fromisoformat(today)).days) > 180
    except ValueError:
        return str(iso)
    return f"{d.day} {MONTHS[d.month - 1]}" + (f" {d.year}" if far else "")


def zone(name: str | None):
    """Пояс по имени IANA; пусто — пояс сервера. Неизвестное имя — ValueError с понятным текстом."""
    if not name:
        return datetime.now().astimezone().tzinfo
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        return ZoneInfo(str(name))
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"неизвестный часовой пояс «{name}» — например, Europe/Moscow") from None


def server_tz_name() -> str:
    """Имя пояса сервера для записи в задачу: ``TZ``, ``/etc/timezone`` или смещение («UTC+01:00»)."""
    import os
    name = os.environ.get("TZ", "").strip().lstrip(":")
    if not name:
        try:
            name = Path("/etc/timezone").read_text(encoding="utf-8").strip()
        except OSError:
            name = ""
    if name:
        try:
            zone(name)
            return name
        except ValueError:
            pass
    try:
        name = os.path.realpath("/etc/localtime").split("zoneinfo/", 1)[1]
        zone(name)
        return name
    except (IndexError, ValueError, OSError):
        return "UTC"


def default_tz(data=None) -> str:
    """Пояс по умолчанию: тот, что владелец выбрал для брифинга (``brief_prefs.json``; у всех владельцев один), —
    человек живёт по нему; нет — пояс сервера. Сервер в Нидерландах, а человек в Москве: без этого «в десять»
    пришло бы в 12:00 по Москве."""
    if data is not None:
        try:
            from gas_pult import store
            d = store.load(Path(data) / "brief_prefs.json")
            zones = {str(r.get("tz")) for r in d.values() if isinstance(r, dict) and r.get("tz")}
            if len(zones) == 1:
                name = zones.pop()
                zone(name)
                return name
        except (OSError, ValueError, AttributeError):
            pass
    return server_tz_name()


def normalize(at: str) -> str:
    """«2026-12-15 10:00» и «2026-12-15T10:00» → ``2026-12-15T10:00``; иначе ValueError."""
    m = AT.match(str(at or "").strip())
    if not m:
        raise ValueError("время напоминания: ГГГГ-ММ-ДД ЧЧ:ММ")
    y, mo, d, h, mi = (int(x) for x in m.groups())
    datetime(y, mo, d, h, mi)                      # 2026-02-30 или 25:00 — ValueError
    return f"{y:04d}-{mo:02d}-{d:02d}T{h:02d}:{mi:02d}"


def when(t: dict) -> datetime | None:
    """Момент напоминания (aware) или None, если у задачи его нет."""
    at = t.get("remind_at")
    if not at:
        return None
    return datetime.strptime(normalize(at), "%Y-%m-%dT%H:%M").replace(tzinfo=zone(t.get("tz")))


def human(t: dict) -> str:
    """«вторник, 15 декабря 2026, 10:00 (Europe/Moscow)» — точная дата для подтверждения человеку."""
    w = when(t)
    if w is None:
        return ""
    return f"{DAYS[w.weekday()]}, {w.day} {MONTHS[w.month - 1]} {w.year}, {w:%H:%M} ({t.get('tz') or 'пояс сервера'})"


def short(t: dict) -> str:
    """«15.12 10:00» — для карточки и списков."""
    w = when(t)
    return f"{w:%d.%m %H:%M}" if w else ""


def pending(t: dict) -> bool:
    """Ждёт отправки: есть время, задача открыта, ещё не отправляли."""
    return bool(t.get("remind_at")) and t.get("status") != "done" and not t.get("reminded_at")


def due(items: list[dict], now: datetime) -> list[dict]:
    """Что пора отправить к моменту ``now`` (aware или наивное местное)."""
    now = now if now.tzinfo else now.astimezone()
    out = []
    for t in items:
        if not pending(t):
            continue
        try:
            w = when(t)
        except ValueError:
            continue                               # испорченная запись не мешает остальным
        if w is not None and w <= now:
            out.append(t)
    return out


def message(t: dict, now: datetime | None = None) -> str:
    """Текст напоминания: что сделать и когда просили; опоздало — честно пишем об этом."""
    w = when(t)
    now = (now or datetime.now(UTC))
    now = now if now.tzinfo else now.astimezone()
    late = w is not None and now - w > LATE
    head = "Напоминание" + (f" (опоздало, просили на {short(t)})" if late else "")
    body = str(t.get("title") or "").strip()
    nxt = str(t.get("next") or "").strip()
    if nxt and nxt != body and not nxt.startswith("напомнить"):
        body += f"\nДальше: {nxt}"
    return f"{head}: {body}"


def check(t: dict) -> dict:
    """Проверка полей напоминания внутри ``tasks.check``: формат, пояс, вид."""
    if t.get("remind_at"):
        t["remind_at"] = normalize(t["remind_at"])
        zone(t.get("tz"))
    if t.get("scope") and t["scope"] not in SCOPES:
        raise ValueError("вид: personal (личное) или work (рабочее)")
    return t


def same(a: dict, b: dict) -> bool:
    """Дубль: открытая задача с той же формулировкой, тем же временем и поясом и тем же видом."""
    key = lambda t: (" ".join(str(t.get("title") or "").lower().split()), t.get("remind_at") or "",  # noqa: E731
                     t.get("tz") or "", t.get("scope") or "")
    return bool(a.get("remind_at")) and a.get("status") != "done" and key(a) == key(b)


def in_future(t: dict, now: datetime | None = None, grace: timedelta = timedelta(minutes=1)) -> bool:
    """Время ещё не прошло (минута запаса — «через минуту» не отклоняем из-за секунд)."""
    w = when(t)
    now = now or datetime.now(UTC)
    now = now if now.tzinfo else now.astimezone()
    return w is None or w + grace > now
