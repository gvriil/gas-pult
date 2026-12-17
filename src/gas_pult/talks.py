"""Чат целиком: какие технические сессии у него были и лента по всем сразу.

Хранилище — ``conversation.py`` (своя история, не зависит от поставщика). Здесь — связка: окно и ``projects.json`` →
номер чата и цепочка его журналов (``projects.chain``) → дочитать журналы → лента. Журнал нынешнего агента — только
источник новых записей: сменили поставщика, аккаунт или агента, журнал стёрт — чат виден целиком.

Ошибка базы чат не ломает: ``history`` вернёт None, и панель покажет журнал, как раньше.

Журналы Claude Code сам стирает через ``cleanupPeriodDays`` дней (по умолчанию 30, без сообщения; 16.12 так исчезли 280
журналов) — ``keep_journals`` ставит большой срок там, где человек свой не выбрал.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from gas_pult import conversation, harness, projects, transcripts
from gas_pult.conversation import CLAUDE, Ref

KEEP_DAYS = 3650                            # Claude Code: 0 не принимает, «для долгого хранения — 3650»
LOCK = ".conversations-import.lock"


def scope_of(home) -> str:
    """Чья история: владельца или участника (его папка Claude — ``people/<id>/claude``)."""
    return f"member:{Path(home).parent.name}" if home else "owner"


class Talks:
    """История чатов поверх журналов агентов. Пространства клиентов — не здесь: их данные не покидают их папку."""

    def __init__(self, data: Path):
        self.store = conversation.Store(data)
        self._rev: dict[tuple[str, str], str] = {}               # журнал другого агента: что уже прочитано

    # ---------- какие сессии у чата ----------
    def as_chat(self, w: dict) -> dict:
        """Чей разговор в окне. Агента только что сменили, и своей сессии у нового ещё нет: это прежний разговор и
        прежний агент — для ленты и для следующей смены. Раньше «передумал» сразу после смены начинало чат с нуля:
        вернуться с неработающего Codex значило потерять переписку (рецензия 17.12)."""
        prev = str(w.get("prev") or "")
        if w.get("sid") or not prev:
            return w
        try:
            h = self.store.harness_of(prev) or CLAUDE
        except sqlite3.Error:
            h = CLAUDE
        agent = h in harness.JOURNAL_ONLY
        return {**w, "sid": prev, "prev": "", "harness": h, "mark": h if agent else CLAUDE,
                "profile": h if agent else ""}

    def refs(self, d: dict, w: dict, home=None) -> tuple[str, list[Ref]]:
        """Номер чата окна и его журналы по порядку до нынешнего включительно."""
        w = self.as_chat(w)
        sid = str(w.get("sid") or "").strip()
        if not sid or w.get("space"):
            return "", []
        h = harness.of(w).name
        rec = (d.get("sessions") or {}).get(sid) or {}
        if not rec.get("chat_id") and (conv := self.store.conversation_of(h, sid)) not in ("", sid):
            # список чатов о прошлом этой сессии не знает (его изменил другой процесс или он потерян) — помнит база
            mine = [Ref(s["sid"], s["harness"], s["path"], s["home"], s["file"]) for s in self.store.sessions(conv)]
            return conv, mine[:next(n for n, r in enumerate(mine, 1) if r.sid == sid)]
        sids = projects.chain(d, sid)
        sids = sids[:sids.index(sid) + 1] if sid in sids else [*sids, sid]
        meta, out = d.get("sessions") or {}, []
        for s in sids:
            name = h if s == sid else str((meta.get(s) or {}).get("harness") or self.store.harness_of(s) or CLAUDE)
            out.append(Ref(s, name, str(w.get("path") or ""), str(home or "")))
        return projects.chat_id_of(d, sid), out

    def open(self, d: dict, w: dict, home=None) -> list[int]:
        """Дочитать журналы чата в хранилище; вернуть id его сессий по порядку. Пусто — у окна разговора ещё нет."""
        conv, refs = self.refs(d, w, home)
        if not refs:
            return []
        rec = (d.get("sessions") or {}).get(refs[-1].sid) or {}
        got = self.store.link(conv, refs, scope_of(home), str(rec.get("project") or ""), str(rec.get("title") or ""))
        for ref, i in got:
            self.sync(i, ref)
        return [i for _, i in got]

    def known(self, sids) -> bool:
        """Есть ли у нас разговор хоть одной из этих сессий."""
        try:
            return self.store.has(list(sids))
        except sqlite3.Error:
            return False

    def first(self, sids: list[str]) -> str:
        """С чего начали разговор — когда журнала первой сессии уже нет."""
        try:
            return self.store.first(sids)
        except sqlite3.Error:
            return ""

    def sync(self, ses: int, ref: Ref) -> int:
        """Дочитать один журнал. Журнала нет — записи остаются, отмечаем потерю."""
        home = Path(ref.home) if ref.home else None
        if ref.harness == CLAUDE:
            f = Path(ref.file) if ref.file else transcripts.current(ref.path, home, ref.sid)
            return self.store.sync_claude(ses, f) if f else self.store.lost(ses)
        h = harness.HARNESSES.get(ref.harness)
        if not h:
            return 0
        rev = h.revision(ref.path, home, ref.sid)
        if not rev:
            return self.store.lost(ses)
        if self._rev.get((ref.harness, ref.sid)) == rev:
            return 0
        n = self.store.sync_items(ses, h.history(ref.path, 10**6, home=home, sid=ref.sid)[0],
                                  h.last_model(ref.path, home=home, sid=ref.sid))
        self._rev[(ref.harness, ref.sid)] = rev
        return n

    # ---------- лента ----------
    def history(self, d: dict, w: dict, home=None, limit: int = 30, before: int | None = None):
        """Страница ленты чата ``([{i, role, text, ts, …}], есть ли раньше)`` по всем его сессиям; None — показать
        журнал по-старому (выключено, пространство клиента, в истории пусто, база недоступна)."""
        if not conversation.enabled():
            return None
        try:
            ids = self.open(d, w, home)
            return self.page(ids, limit, before) if ids and self.store.feed(ids) else None
        except (OSError, ValueError, LookupError, sqlite3.Error) as e:
            print("история чата:", type(e).__name__, e, file=sys.stderr, flush=True)
            return None

    def page(self, ids: list[int], limit: int = 30, before: int | None = None) -> tuple[list[dict], bool]:
        items = self.store.feed(ids)
        end = len(items) if before is None else max(0, min(before, len(items)))
        start = max(0, end - limit)
        return [{**it, "i": n} for n, it in enumerate(items[start:end], start)], start > 0

    # ---------- все журналы сразу ----------
    def import_all(self, d: dict, homes=(None,), extra: Path | None = None, pace: float = 0.0, out=None) -> dict:
        """Журналы Claude Code владельца и участников → хранилище. ``extra`` — папка с восстановленными журналами
        (любой вложенности). Повтор дёшев: у неизменённого журнала — одна проверка размера. ``pace`` — сколько
        отдыхать после каждого журнала (доля его времени), чтобы не занимать сервер."""
        found: dict[str, tuple[Path, object]] = {}
        for home in homes:
            base = home / "projects" if home else transcripts.CLAUDE_PROJECTS
            for f in sorted(base.glob("*/*.jsonl")):
                found.setdefault(f.stem, (f, home))
        for f in sorted(extra.rglob("*.jsonl")) if extra else ():
            found.setdefault(f.stem, (f, None))                  # тот же журнал на месте — он новее
        chats: dict[str, list[str]] = {}
        for sid, (f, _) in found.items():
            if transcripts.valid_sid(sid) and not transcripts.is_batch(f):
                chats.setdefault(projects.chat_id_of(d, sid), []).append(sid)
        total = {"chats": 0, "sessions": 0, "new": 0}
        for conv, sids in chats.items():
            order = [s for s in projects.chain(d, sids[0]) if s in sids]
            order += [s for s in sids if s not in order]
            home = found[order[-1]][1]
            refs = [Ref(s, CLAUDE, "", str(found[s][1] or ""), str(found[s][0])) for s in order]
            rec = (d.get("sessions") or {}).get(order[-1]) or {}
            got = self.store.link(conv, refs, scope_of(home), str(rec.get("project") or ""),
                                  str(rec.get("title") or ""))
            for ref, i in got:
                t0 = time.monotonic()
                total["new"] += (n := self.store.sync_claude(i, Path(ref.file)))
                if n and pace:
                    time.sleep((time.monotonic() - t0) * pace)
                if n and out:
                    out(f"  {ref.sid[:8]}: +{n}")
            total["chats"] += bool(got)
            total["sessions"] += len(got)
        return total


@contextlib.contextmanager
def alone(data: Path):
    """Один импорт на сервер: второй сразу уходит (вернёт False)."""
    f = Path(data) / LOCK
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "w", encoding="utf-8") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def keep_journals(config_dir: Path | None = None, days: int = KEEP_DAYS) -> bool:
    """Не давать Claude Code стирать журналы: ``cleanupPeriodDays`` в его ``settings.json``, если человек не выбрал свой
    срок. Рядом — копия прежнего файла. True — записали."""
    f = Path(config_dir or Path.home() / ".claude") / "settings.json"
    try:
        raw = f.read_text(encoding="utf-8")
    except FileNotFoundError:
        raw = ""
    settings = json.loads(raw) if raw.strip() else {}
    if not isinstance(settings, dict) or not f.parent.is_dir() or settings.get("cleanupPeriodDays"):
        return False
    if raw:
        shutil.copy2(f, f.with_name(f"settings.json.bak-{time.strftime('%Y%m%d-%H%M%S')}-keep"))
    mode = f.stat().st_mode & 0o777 if raw else 0o600
    tmp = f.with_name(f".settings.json.{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({**settings, "cleanupPeriodDays": days}, ensure_ascii=False, indent=2) + "\n")
    os.replace(tmp, f)
    return True


def loop(data: Path, every: float = 300.0):
    """Фоновый цикл бота: раз в 5 минут дочитать журналы агентов. Отдельным процессом с низким приоритетом: первый
    импорт — около минуты процессора, бот в это время отвечает как обычно."""
    for home in homes(data):
        try:
            keep_journals(home)                                  # Claude Code не стирает журналы через 30 дней
        except (OSError, ValueError) as e:
            print("срок журналов:", type(e).__name__, flush=True)
    while conversation.enabled():
        try:
            subprocess.run(["nice", "-n", "10", sys.executable, "-m", "gas_pult", "chats", "import", "--quiet"],
                           timeout=3600, check=False)
        except (OSError, subprocess.SubprocessError) as e:
            print("история чатов:", type(e).__name__, flush=True)
        time.sleep(every)


def homes(data: Path) -> list:
    """Папки Claude Code с журналами: владельца (None) и участников."""
    out: list = [None]
    with contextlib.suppress(OSError):
        out += sorted(x / "claude" for x in (Path(data) / "people").iterdir() if (x / "claude" / "projects").is_dir())
    return out
