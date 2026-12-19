"""Лента чата в панели — из своей истории (``talks.py``), а не из журнала одного поставщика (часть ``Panel``)."""

from __future__ import annotations

import contextlib
import sqlite3
import time
from functools import cached_property

from gas_pult import harness, outbox, projects, transcripts
from gas_pult.talks import Talks


class TalksPart:
    """История чата по всем его техническим сессиям: смена модели, аккаунта и агента её не обрывает."""

    @cached_property
    def talks(self) -> Talks:
        return Talks(self.cfg.data)

    def chat_history(self, w: dict, limit: int = 30, before: int | None = None) -> tuple[list[dict], bool]:
        """Страница ленты окна. База недоступна или выключена — журнал нынешнего агента, как раньше."""
        home = self.pult.home_of(w)
        if w.get("space") and w.get("prev") and w["prev"] != w.get("sid"):
            return self.space_feed(w, home, limit, before)
        got = self.talks.history(self.project_data(), w, home, limit, before)
        if got is None:
            got = harness.of(w).history(w["path"], limit, before, home=home, sid=w.get("sid") or "")
        return got if before is not None else (got[0] + self.on_the_way(w, got[0]), got[1])

    def space_feed(self, w: dict, home, limit: int, before: int | None) -> tuple[list[dict], bool]:
        """Чат пространства после смены агента: журнал прежнего агента, отметка о смене и журнал нынешнего — одной
        лентой. Общую историю (``talks``) пространства не используют — их данные не покидают их папку, поэтому
        читаем оба журнала на месте, из домашней папки пространства."""
        sid, prev = str(w.get("sid") or ""), str(w["prev"])
        old: list[dict] = []
        for h in (harness.HARNESSES["claude"], *(x for n, x in harness.HARNESSES.items() if n != "claude")):
            with contextlib.suppress(OSError, ValueError, LookupError, sqlite3.Error):
                if h.journal(w["path"], home, prev):
                    old = h.history(w["path"], 10**6, home=home, sid=prev)[0]
                    break
        new = harness.of(w).history(w["path"], 10**6, home=home, sid=sid)[0] if sid else []
        mark = [{"role": "note", "note": "switch", "text": f"Модель сменена на {harness.of(w).title}"}] if old else []
        items = [{**it, "i": n} for n, it in enumerate([*old, *mark, *new])]
        end = len(items) if before is None else max(0, min(before, len(items)))
        start = max(0, end - limit)
        got = items[start:end]
        return (got + self.on_the_way(w, got), start > 0) if before is None else (got, start > 0)

    ON_THE_WAY = 2 * 3600.0                             # с: дольше не ждём — у сообщения уже есть «Не дошло»

    def on_the_way(self, w: dict, items: list[dict]) -> list[dict]:
        """Отправленное, которого в разговоре агента ещё нет: у нового чата журнал появляется только с первым ответом, и
        после перезагрузки страницы вопрос пропадал с экрана (стенд 16.12). Берём из журнала отправки (outbox.py)."""
        try:
            rows = outbox.recent(self.cfg.data, 10, w["id"], ("accepted", "pasted"))
        except (OSError, sqlite3.Error):
            return []
        now, last = time.time(), [x for x in items if x.get("role") == "user"][-10:]
        rows = [r for r in rows if now - r["created_at"] < self.ON_THE_WAY and outbox.watchable(r["text"])
                and (not r["sid"] or r["sid"] == w.get("sid")) and not outbox.count(last, r["text"])]
        n = items[-1]["i"] + 1 if items and "i" in items[-1] else len(items)
        return [{"role": "user", "text": transcripts.shown(r["text"]), "queued": "wait", "i": n + k,
                 "ts": time.strftime("%Y-%m-%d %H:%M", time.gmtime(r["created_at"]))}
                for k, r in enumerate(sorted(rows, key=lambda r: r["created_at"]))]

    def chat_rev(self, w: dict, home=None) -> str:
        """Версия ленты чата — версия журнала его нынешней сессии и сколько сессий до неё: связали прежнюю — лента уже
        другая, хотя журнал не менялся (агент Codex получает свою сессию после первого ответа)."""
        sid = str(w.get("sid") or "")
        rev = harness.of(w).revision(w["path"], home, sid)
        older = len(projects.chain(self.project_data(), sid)) - 1 if rev and sid else 0
        return f"{older}~{rev}" if older > 0 else rev
