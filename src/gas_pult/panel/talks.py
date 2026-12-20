"""Лента чата в панели — из своей истории (``talks.py``), а не из журнала одного поставщика (часть ``Panel``)."""

from __future__ import annotations

import contextlib
import sqlite3
import time
from functools import cached_property

from gas_pult import handoff, harness, outbox, projects, transcripts
from gas_pult.talks import Talks


class TalksPart:
    """История чата по всем его техническим сессиям: смена модели, аккаунта и агента её не обрывает."""

    @cached_property
    def talks(self) -> Talks:
        return Talks(self.cfg.data)

    def space_filled(self, w: dict) -> dict:
        """Окно пространства с агентом без метки сессии — с найденным разговором (``space_window_sid``)."""
        if w.get("space") and not w.get("sid") and harness.of(w).name in harness.JOURNAL_ONLY:
            sid = self.space_window_sid(w)
            done = self.__dict__.setdefault("_labeled", set())     # (окно, разговор): метку уже ставили
            if sid and (w["id"], sid) not in done:               # метка окна — как у владельца (0015), один раз на пару
                done.add((w["id"], sid))
                self.label_sid(w, sid)
            return {**w, "sid": sid}
        return w

    def chat_history(self, w: dict, limit: int = 30, before: int | None = None) -> tuple[list[dict], bool]:
        """Страница ленты окна. База недоступна или выключена — журнал нынешнего агента, как раньше."""
        home = self.pult.home_of(w)
        w = self.space_filled(w)
        if w.get("space") and w.get("prev") and w["prev"] != w.get("sid"):
            return self.space_feed(w, home, limit, before)
        got = self.talks.history(self.project_data(), w, home, limit, before)
        if got is None:
            got = harness.of(w).history(w["path"], limit, before, home=home, sid=w.get("sid") or "")
        return got if before is not None else (got[0] + self.on_the_way(w, got[0]), got[1])

    SPACE_AGENTS = ("claude", "antigravity")          # агенты, чьи журналы лежат в папке пространства

    def space_agents(self, w: dict) -> list:
        """Чей журнал искать у сессии окна пространства. Журналы OpenCode и Hermes — базы владельца на сервере:
        их ``journal()`` отвечает путём на любой id (стенд 19.12: лента Gemini брала пустой «журнал» OpenCode, а в
        пространстве читать базу владельца вообще нельзя), поэтому — только агенты пространства и агент самого окна."""
        names = dict.fromkeys([*self.SPACE_AGENTS, harness.of(w).name])
        return [harness.HARNESSES[n] for n in names if n in harness.HARNESSES]

    @staticmethod
    def without_handoff(items: list[dict]) -> list[dict]:
        """Переписка, которую пульт передал новому агенту при смене модели (``space_context``), и его короткое «готов» —
        не слова человека и не ответ ему: в ленте их нет."""
        out, skip = [], False
        for it in items:
            if it.get("role") == "user" and str(it.get("text") or "").startswith(handoff.MARK):
                skip = True
                continue
            if skip and it.get("role") == "assistant":
                skip = False
                continue
            skip = skip and it.get("role") != "user"
            out.append(it)
        return out

    def space_feed(self, w: dict, home, limit: int, before: int | None) -> tuple[list[dict], bool]:
        """Чат пространства после смены агента: журналы всех его сессий одной лентой по времени записей, в точках смены
        агента — отметка «Модель сменена на …». Общую историю (``talks``) пространства не используют — их данные не
        покидают их папку, поэтому журналы читаются на месте, из домашней папки пространства. Цепочка сессий — запись
        ``space_chain`` (окно → сессии прежних агентов), нынешняя сессия — последняя."""
        cur, sids = str(w.get("sid") or ""), self.space_chain(w)
        parts: list[tuple[str, list[dict]]] = []              # (название агента, записи) по сессиям
        for sid in dict.fromkeys([*sids, *([cur] if cur else [])]):
            for h in self.space_agents(w):
                with contextlib.suppress(OSError, ValueError, LookupError, sqlite3.Error):
                    if h.journal(w["path"], home, sid) and (
                            items := h.history(w["path"], 10**6, home=home, sid=sid)[0]):
                        parts.append((h.title, self.without_handoff(items)))
                        break
        keyed = []                                            # запись без времени остаётся за предыдущей своей сессии
        for n, (_, items) in enumerate(parts):
            last = ""
            for k, it in enumerate(items):
                last = str(it.get("ts") or last)
                keyed.append((last, n, k, it))
        keyed.sort(key=lambda x: (x[0], x[1], x[2]))
        merged, at = [], None
        for _, n, _, it in keyed:
            if at is not None and n != at and len(parts) > 1:
                merged.append({"role": "note", "note": "switch", "text": f"Модель сменена на {parts[n][0]}"})
            merged.append(it)
            at = n
        if merged and parts[at][0] != (title := harness.of(w).title):    # последняя запись — прежнего агента
            merged.append({"role": "note", "note": "switch", "text": f"Модель сменена на {title}"})
        items = [{**it, "i": n} for n, it in enumerate(merged)]
        end = len(items) if before is None else max(0, min(before, len(items)))
        start = max(0, end - limit)
        got = items[start:end]
        return (got + self.on_the_way(w, got), start > 0) if before is None else (got, start > 0)

    SETTLE = 20.0                                       # с: раньше фоновая проверка доставки ещё работает сама
    ON_THE_WAY = 2 * 3600.0                             # с: дольше не ждём — у сообщения уже есть «Не дошло»

    def on_the_way(self, w: dict, items: list[dict]) -> list[dict]:
        """Отправленное, которого в разговоре агента ещё нет: у нового чата журнал появляется только с первым ответом, и
        после перезагрузки страницы вопрос пропадал с экрана (стенд 16.12). Берём из журнала отправки (outbox.py)."""
        try:
            rows = outbox.recent(self.cfg.data, 10, w["id"], ("accepted", "pasted"))
        except (OSError, sqlite3.Error):
            return []
        now, last = time.time(), [x for x in items if x.get("role") == "user"][-10:]
        for r in rows:               # служба перезапустилась (выкладка) посреди проверки: текст уже в разговоре
            if now - r["created_at"] > self.SETTLE and outbox.watchable(r["text"]) and outbox.count(last, r["text"]):
                self.outbox_mark(r["mid"], "confirmed")
        rows = [r for r in rows if now - r["created_at"] < self.ON_THE_WAY and outbox.watchable(r["text"])
                and (not r["sid"] or r["sid"] == w.get("sid")) and not outbox.count(last, r["text"])]
        n = items[-1]["i"] + 1 if items and "i" in items[-1] else len(items)
        return [{"role": "user", "text": transcripts.shown(r["text"]), "queued": "wait", "i": n + k,
                 "ts": time.strftime("%Y-%m-%d %H:%M", time.gmtime(r["created_at"]))}
                for k, r in enumerate(sorted(rows, key=lambda r: r["created_at"]))]

    def queued_states(self, w: dict, ids: list[int]) -> dict[str, str]:
        """Нынешнее состояние очереди у сообщений ленты с номерами ``ids``: "wait" — ещё в очереди, "read" — прочитано
        по ходу работы, "" — в очереди больше нет (взято ходом или убрано). Панель снимает по нему плашку."""
        items, _ = self.chat_history(w, 100000, None)
        now = {it.get("i"): it.get("queued") or "" for it in items}
        return {str(i): now.get(i, "") for i in ids}

    def chat_rev(self, w: dict, home=None) -> str:
        """Версия ленты чата — версия журнала его нынешней сессии и сколько сессий до неё: связали прежнюю — лента уже
        другая, хотя журнал не менялся (агент Codex получает свою сессию после первого ответа)."""
        sid = str((w := self.space_filled(w)).get("sid") or "")
        rev = harness.of(w).revision(w["path"], home, sid)
        older = len(projects.chain(self.project_data(), sid)) - 1 if rev and sid else 0
        return f"{older}~{rev}" if older > 0 else rev
