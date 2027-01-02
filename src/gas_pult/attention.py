"""«Требует действия» (#1020, срез P0 21.12): что у владельца просрочено, что на сегодня и от кого нет ответа.

Читает **текущие** данные — задачи пульта (``tasks.py``) и поручения команды ``track`` (``tracks.py``) — и ничего не
пишет и не переносит. Действия над пунктами идут существующими адресами: ``/api/tasks/update`` и ``/api/tracks/act``.

Три вкладки по правилам GTD «Waiting For» и «один ответственный» (DRI):
``promised_by_me`` («Я обещал»), ``promised_to_me`` («Мне обещали»), ``waiting`` («Жду ответа»). У пункта одно имя
ответственного (``who``), срок (``due``), дата проверки (``check``). Экран «Сегодня» берёт только отклонения
(``deviations``): просрочено, срок сегодня, «Жду ответа» без ответа дольше двух суток. Поручения агентам (окна, штаб)
считаются отдельно (``system``) и в списки людей не попадают — иначе сто зависших записей закроют настоящие.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path

from gas_pult import taskcore
from gas_pult.reminders import day_words

NO_REPLY_H = 48                    # без ответа дольше — отклонение
WEEK_H = 7 * 24
CHECK_AFTER_H = 48                 # дата проверки у поручения без срока: через двое суток после последнего движения
CLOSED = ("закрыта",)
DONE_TRACK = ("готово", "закрыта")
LABELS = {"overdue": "Просрочено", "due_today": "Срок сегодня", "accept": "Примите результат",
          "no_reply": "Нет ответа"}


BUG_STALE_H = 72                       # отчёт об ошибке без движения дольше — напомнить владельцу (T108)


def _ts(s) -> float:
    try:
        return time.mktime(time.strptime(str(s or "")[:16], "%Y-%m-%d %H:%M"))
    except (ValueError, OverflowError):
        return 0.0


def _day(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _name(to: str, known) -> tuple[str, str]:
    """(имя, вид): ``contact`` / ``agent`` / ``owner`` / ``unknown`` — по тем же правилам, что и при переносе."""
    kind, name, _ = taskcore.guess_person(to, known)
    return (name or taskcore.recipient(to) or "—"), kind


def _task_item(t: dict, today: str) -> dict:
    due = str(t.get("due") or "")
    other = str(t.get("to") or t.get("with") or "")
    return {"key": "t:" + str(t["id"]), "src": "task", "id": str(t["id"]), "rev": int(t.get("rev") or 0),
            "title": str(t.get("title") or ""),
            "who": "владелец", "who_kind": "owner", "with": other, "due": due,
            "check": due or str(t.get("remind_at") or "")[:10],
            "state": str(t.get("status") or "todo"), "chat": str(t.get("chat_now") or ""),
            "reason": "overdue" if due and due < today else "due_today" if due == today else ""}


def _track_item(t: dict, known, now: float) -> dict:
    who, kind = _name(t.get("to"), known)
    upd = _ts(t.get("updated") or t.get("created"))
    return {"key": "r:" + str(t["id"]), "src": "track", "id": str(t["id"]), "title": str(t.get("what") or ""),
            "who": who, "who_kind": kind, "with": "", "due": "",
            "check": _day(upd + CHECK_AFTER_H * 3600) if upd else "", "state": str(t.get("state") or "передана"),
            "chat": str(t.get("window") or ""), "silent_h": round((now - upd) / 3600, 1) if upd else 0.0,
            "reason": ""}


def known_from(raw_tracks: list[dict], members: list[dict] | None = None) -> frozenset[str]:
    """Кого считать человеком: кому уже писали в Telegram (``watch = tg:…``) и участники пульта. По имени без такого
    доказательства контакт не заводим (D6): пункт остаётся с именем как есть и видом ``unknown``."""
    return frozenset(taskcore.known_people(raw_tracks, members, None))


def draft(it: dict, today: str) -> str:
    """Черновик напоминания: текст готов, отправляет владелец сам (по «Да»); пульт его никуда не шлёт."""
    due = f" Срок — {day_words(it['due'], today)}." if it.get("due") else ""
    return f"Напоминаю: «{it['title'][:160]}».{due} Как продвигается? Нужно ли что-то от меня?"


KEY = re.compile(r"[tr]:[\w.-]{1,64}")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def snoozed(path: Path) -> dict:
    """«Перенести» у поручения команды: поля срока у него нет (учёт ведёт только ``track``), поэтому дату «не показывать
    до…» панель хранит у себя: карточка скрыта до неё, поручение не меняется и исполнителю ничего не уходит."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(v, str) and KEY.fullmatch(k) and DAY.fullmatch(v)} \
        if isinstance(d, dict) else {}


def snooze(path: Path, key: str, until: str, *, now: float | None = None) -> dict:
    if not KEY.fullmatch(str(key or "")):
        raise ValueError("нет такого пункта")
    if not DAY.fullmatch(str(until or "")) or until <= _day(time.time() if now is None else now):
        raise ValueError("дата — не раньше завтрашнего дня, вида 2026-12-31")
    d = snoozed(path)
    d[key] = until
    today = _day(time.time() if now is None else now)
    d = {k: v for k, v in d.items() if v > today}                      # прошедшие даты — убираем
    Path(path).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "until": until}


def build(tasks: list[dict], track_list: list[dict], *, now: float | None = None, known=frozenset(),
          snooze_until: dict | None = None) -> dict:
    """``tasks`` — ``panel.task_list()``, ``track_list`` — ``tracks.listing()["tasks"]``; ``known`` — имена людей с
    доказательством (``taskcore.known_people``). Возвращает вкладки, отклонения, обзор недели и счётчики."""
    now = time.time() if now is None else now
    today = _day(now)
    tabs: dict[str, list] = {"promised_by_me": [], "promised_to_me": [], "waiting": []}
    week: dict[str, list] = {"done": [], "stuck": [], "remind": []}
    system = {"agent_open": 0, "agent_silent": 0, "owner_tasks_other": 0, "bugs_stale": 0}

    for t in tasks:
        if not isinstance(t, dict) or not t.get("id"):
            continue
        if t.get("status") == "done":
            if now - float(t.get("done_at") or 0) <= WEEK_H * 3600:
                week["done"].append({**_task_item(t, today), "reason": ""})
            continue
        it = _task_item(t, today)
        if t.get("team_to") or not (t.get("by") == "owner" or it["due"]):
            system["owner_tasks_other"] += 1                # отчёты и дела агентов без срока — не «обещания»
            if t.get("team_to") and now - float(t.get("updated") or t.get("created") or now) >= BUG_STALE_H * 3600:
                system["bugs_stale"] += 1                   # отчёты об ошибках без движения дольше 3 суток (T108)
            continue
        tabs["promised_by_me"].append(it)

    for t in track_list:
        if not isinstance(t, dict) or not t.get("id"):
            continue
        state = str(t.get("state") or "передана")
        it = _track_item(t, known, now)
        upd = _ts(t.get("updated") or t.get("created"))
        if state in DONE_TRACK:
            if upd and now - upd <= WEEK_H * 3600:
                week["done"].append(it)
            if state == "готово" and it["who_kind"] != "agent":     # исполнитель закончил, владелец не принял (D2)
                it["reason"] = "accept"
                tabs["promised_to_me"].append(it)
            continue
        if not t.get("open", True):
            continue
        if it["who_kind"] == "agent":
            system["agent_open"] += 1
            system["agent_silent"] += it["silent_h"] >= NO_REPLY_H
            continue
        if t.get("owner"):                                 # мяч у владельца: они ответили или ждут решения
            tabs["promised_by_me"].append(it)
        elif state == "передана":
            if it["silent_h"] >= NO_REPLY_H:
                it["reason"] = "no_reply"
            tabs["waiting"].append(it)
        else:
            tabs["promised_to_me"].append(it)

    hide = snooze_until or {}
    dev = [i for tab in tabs.values() for i in tab if i["reason"] in LABELS and hide.get(i["key"], "") <= today]
    order = {"overdue": 0, "due_today": 1, "accept": 2, "no_reply": 3}
    dev.sort(key=lambda i: (order[i["reason"]], i["due"] or "9", -i.get("silent_h", 0.0)))
    for i in dev:
        i["label"] = LABELS[i["reason"]]
    for tab in tabs.values():
        tab.sort(key=lambda i: (i["due"] or "9999", -i.get("silent_h", 0.0)))
    for i in (*tabs["promised_to_me"], *tabs["waiting"], *tabs["promised_by_me"]):
        if i["reason"] == "no_reply":
            week["remind"].append(i)
        if i["reason"] in ("overdue",) or (i["src"] == "track" and i.get("silent_h", 0) >= NO_REPLY_H):
            week["stuck"].append(i)
    for tab in tabs.values():
        for i in tab:
            i["draft"] = draft(i, today)
            i["acts"] = ["done", "remind", "move"] + (["chat"] if i["chat"] else [])
    for lst in (*week.values(), dev):
        for i in lst:
            i.setdefault("draft", draft(i, today))
            i.setdefault("acts", ["done", "remind", "move"] + (["chat"] if i["chat"] else []))
    return {"today": today, "deviations": dev, "tabs": tabs, "week": week, "system": system,
            "counts": {"deviations": len(dev), **{k: len(v) for k, v in tabs.items()}}}
