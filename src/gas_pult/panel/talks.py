"""Лента чата в панели — из своей истории (``talks.py``), а не из журнала одного поставщика (часть ``Panel``)."""

from __future__ import annotations

import sqlite3
import time
from functools import cached_property
from pathlib import Path

from gas_pult import chat_trash, harness, outbox, projects, transcripts
from gas_pult.talks import Talks


class TalksPart:
    """История чата по всем его техническим сессиям: смена модели, аккаунта и агента её не обрывает."""

    @cached_property
    def talks(self) -> Talks:
        return Talks(self.cfg.data)

    def chat_history(self, w: dict, limit: int = 30, before: int | None = None) -> tuple[list[dict], bool]:
        """Страница ленты окна. База недоступна или выключена — журнал нынешнего агента, как раньше."""
        home = self.pult.home_of(w)
        got = self.talks.history(self.project_data(), w, home, limit, before)
        if got is None:
            got = harness.of(w).history(w["path"], limit, before, home=home, sid=w.get("sid") or "")
        return got if before is not None else (got[0] + self.on_the_way(w, got[0]), got[1])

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

    def closed_history(self, f: Path, limit: int = 30, before: int | None = None) -> tuple[list[dict], bool]:
        """Страница ленты завершённого чата — по файлу его последнего журнала."""
        home = f.parent.parent.parent
        w = {"sid": f.stem, "path": "", "harness": harness.DEFAULT}
        got = self.talks.history(self.project_data(), w, None if home == transcripts.CLAUDE_PROJECTS.parent else home,
                                 limit, before)
        return got if got is not None else transcripts.history("", limit, before, file=f)

    def forget_purged(self, gone: list[str]):
        """Корзина стёрла журнал окончательно — стираем чат и у себя. Чат жив — не трогаем: журнал ещё где-то есть (чат
        перенесли в другой проект) или разговор продолжился в новой сессии (сменили модель), а стёрли прежнюю."""
        d = self.project_data(fresh=True)
        for tid in gone:
            sid = transcripts.valid_sid(tid.split("__", 1)[-1][:36])
            if sid and projects.canonical_sid(d, sid) == sid and not any(
                    transcripts.current("", home, sid) for home in self.claude_homes()):
                self.talks.store.forget(self.talks.store.conversation_of(harness.DEFAULT, sid) or sid)

    def purge_trash(self, now: float | None = None) -> list[str]:
        gone = chat_trash.purge(self.cfg.data, now)
        self.forget_purged(gone)
        return gone
