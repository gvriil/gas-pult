"""«Поручения» (владелец 27.11, GAS-60 Ф1; решение portfolio-hq 0011): что отправлено, кому и что с этим сейчас.

Пишет одна команда — ``track`` штаба (``~/.local/state/tracks/tracks.json``): у неё замок и формат. Пульт файл сам
не пишет — читает его; действия владельца с карточки (``act``: принять, вернуть в работу, изменить) — ТОЛЬКО запуском
``track state`` (запись в журнал поручения; «удалить» нет: «закрыта» с итогом — решение штаба 20.12).
Для владельца — состояние, когда обновлено, как проверяется; открытое без движения дольше суток —
``stale`` (панель рисует красным). Закрытые не прячутся — отдаются тоже. ``owner`` — ждёт владельца
(«владелец» в «кому» или «нужно решение»): блок «Решить сегодня» на экране «Сегодня», ``age_h`` — сколько часов ждёт.
Только стандартная библиотека.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

STALE_H = 24                                     # без движения дольше — красным
OPEN_NOT = ("закрыта",)                          # состояния, после которых поручение не «висит»
STATES = ("передана", "принята", "в_работе", "готово", "ответ_получен", "нужно_решение", "провал", "закрыта")


def path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "tracks" / "tracks.json"


def _ts(s: str) -> float:
    try:
        return time.mktime(time.strptime(str(s or "")[:16], "%Y-%m-%d %H:%M"))
    except (ValueError, OverflowError):
        return 0.0


def check_of(t: dict) -> str:
    """Как проверяется — словами, без номеров чатов."""
    watch = str(t.get("watch") or "")
    if watch.startswith("tg:"):
        return "ответ в Telegram — проверка раз в 5 минут"
    if t.get("pr"):
        return "пулл-реквест " + str(t["pr"])
    if t.get("window"):
        return "чат «" + str(t["window"]) + "» отметит готово"
    return "отметит штаб"


def listing(f: Path | None = None, now: float | None = None) -> dict:
    """Все поручения, открытые сверху (по времени обновления, свежие первыми). Файла нет — пусто, ``src: False``."""
    f, now = f or path(), time.time() if now is None else now
    try:
        raw = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"src": False, "tasks": []}
    out = []
    for t in raw.get("tasks") or [] if isinstance(raw, dict) else []:
        if not isinstance(t, dict) or not t.get("id"):
            continue
        state = str(t.get("state") or "передана")
        upd = _ts(t.get("updated") or t.get("created"))
        log = [x for x in t.get("log") or [] if isinstance(x, dict)]
        is_open = state not in OPEN_NOT
        to = str(t.get("to") or "")
        out.append({"id": str(t["id"]), "what": str(t.get("what") or ""), "to": to,
                    "owner": is_open and ("владелец" in to.lower() or state == "нужно_решение"),   # «Решить сегодня»
                    "age_h": round((now - (_ts(t.get("created")) or now)) / 3600, 1),
                    "state": state, "open": is_open, "created": str(t.get("created") or ""),
                    "updated": str(t.get("updated") or ""), "check": check_of(t),
                    "window": str(t.get("window") or ""),
                    "last": str(log[-1].get("note") or "") if log else "",
                    "stale": is_open and bool(upd) and now - upd > STALE_H * 3600})
    out.sort(key=lambda x: (not x["open"], -_ts(x["updated"])))
    return {"src": True, "tasks": out}


def red_count(f: Path | None = None, now: float | None = None) -> int:
    """Поручения «требуют внимания» (красные в шторке «Задачи»): открытые и без движения больше суток, в провале или
    ждущие решения. Их число прибавляется к красному счётчику «Задач» в шапке (T418): он равен красному в окне."""
    red = ("провал", "нужно_решение")
    return sum(1 for t in listing(f, now)["tasks"]
               if t["open"] and t["state"] != "готово" and (t["stale"] or t["state"] in red))   # «готово» — в «Сделано»


# ---------- действия владельца на карточке: только через команду track ----------
ACTS = ("done", "reopen", "change")
BY = "владелец (пульт)"
_ID = re.compile(r"^T\d{3,6}$")
_DUE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def binary() -> str:
    return shutil.which("track") or str(Path.home() / ".local" / "bin" / "track")


def act(tid: str, what: str, text: str = "", due: str = "", f: Path | None = None, run=subprocess.run) -> dict:
    """Действие владельца над поручением. ``done`` — «закрыта» с итогом; ``reopen`` — «в_работе» (нужен комментарий);
    ``change`` — запись «изменено» в журнал (состояние то же). Только команда ``track state``; ничего не удаляется.
    Возвращает ``{task, say}``: ``say`` — что сообщить исполнителю (пусто — не надо)."""
    tid, text, due = str(tid or "").strip().upper(), " ".join(str(text or "").split())[:500], str(due or "").strip()
    if not _ID.match(tid):
        raise ValueError("нет такого поручения")
    if what not in ACTS:
        raise ValueError("такого действия нет")
    if due and not _DUE.match(due):
        raise ValueError("срок — дата вида 2026-12-31")
    t = next((x for x in listing(f)["tasks"] if x["id"] == tid), None)
    if t is None:
        raise ValueError("нет такого поручения")
    if what in ("reopen", "change") and not text:
        raise ValueError("напишите комментарий — он уйдёт исполнителю" if what == "reopen"
                         else "напишите, что изменить")
    if what == "done":
        state, note, say = "закрыта", "Принято владельцем" + (": " + text if text else ""), ""
    elif what == "reopen":
        state, note = "в_работе", "Возвращено владельцем: " + text
        say = f"Владелец вернул поручение {tid} в работу: {text}"
    else:
        state, note = t["state"], "Изменено владельцем: " + text + (f"; срок {due}" if due else "")
        say = f"Владелец изменил поручение {tid}: {text}" + (f" (срок {due})" if due else "")
    r = run([binary(), "state", tid, state, note], capture_output=True, text=True, timeout=60,
            env={**os.environ, "TRACK_BY": BY})
    if r.returncode != 0:
        why = ((r.stderr or r.stdout).strip().splitlines() or ["?"])[-1][:200]
        raise ValueError("команда track не приняла действие: " + why)
    return {"task": next((x for x in listing(f)["tasks"] if x["id"] == tid), t), "say": say}
