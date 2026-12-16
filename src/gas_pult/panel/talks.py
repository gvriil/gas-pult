"""Лента чата в панели — из своей истории (``talks.py``), а не из журнала одного поставщика (часть ``Panel``)."""

from __future__ import annotations

from functools import cached_property
from pathlib import Path

from gas_pult import chat_trash, harness, transcripts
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
        if got is not None:
            return got
        return harness.of(w).history(w["path"], limit, before, home=home, sid=w.get("sid") or "")

    def closed_history(self, f: Path, limit: int = 30, before: int | None = None) -> tuple[list[dict], bool]:
        """Страница ленты завершённого чата — по файлу его последнего журнала."""
        home = f.parent.parent.parent
        w = {"sid": f.stem, "path": "", "harness": harness.DEFAULT}
        got = self.talks.history(self.project_data(), w, None if home == transcripts.CLAUDE_PROJECTS.parent else home,
                                 limit, before)
        return got if got is not None else transcripts.history("", limit, before, file=f)

    def forget_purged(self, gone: list[str]):
        """Корзина стёрла журнал окончательно — стираем чат и у себя. Журнал ещё где-то есть (чат перенесли в другой
        проект) — чат жив, не трогаем."""
        for tid in gone:
            sid = transcripts.valid_sid(tid.split("__", 1)[-1][:36])
            if sid and not any(transcripts.current("", home, sid) for home in self.claude_homes()):
                self.talks.store.forget(self.talks.store.conversation_of(harness.DEFAULT, sid) or sid)

    def purge_trash(self, now: float | None = None) -> list[str]:
        gone = chat_trash.purge(self.cfg.data, now)
        self.forget_purged(gone)
        return gone
