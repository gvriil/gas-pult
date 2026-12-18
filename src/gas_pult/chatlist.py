"""Чаты проекта: чат — это его постоянный номер, а не файл журнала поставщика.

Раньше списком «Завершённых» были файлы Claude Code. Сменили модель и закрыли чат, ничего не написав, — у новой сессии
журнала ещё нет, а прежняя помечена заменённой: чат исчезал из списка. То же, если журнал стёр сам Claude Code или
последним чат вёл Codex (стенд 17.12). Теперь чат собирается по своей нынешней сессии (``projects.canonical_sid``):
журналы на диске — от всех его сессий, а если их нет — своя история (``conversation.Store``).
"""

from __future__ import annotations

import os
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

from gas_pult import projects, transcripts
from gas_pult.conversation import CLAUDE


@dataclass
class Chat:
    """Чат проекта. Журналов на диске может не быть вовсе — тогда о нём говорит своя история (``said``)."""
    sid: str                                            # нынешняя сессия: «Продолжить», название, закрепление — по ней
    sids: list[str]                                     # все сессии чата, от старой к новой
    files: list[Path] = field(default_factory=list)     # журналы Claude Code на диске, от старого к новому
    home: Path | None = None                            # чья папка Claude Code; None — владельца
    path: str = ""                                      # где шёл разговор, если помним
    harness: str = CLAUDE                               # агент нынешней сессии
    said: dict = field(default_factory=dict)            # Store.about: нынешняя сессия — без журнала на диске
    first: str = ""                                     # с чего начали — если журнала первой сессии нет
    ids: list[int] = field(default_factory=list)        # сессии в своей истории

    @property
    def last(self) -> int:
        """Когда было последнее настоящее сообщение (секунды)."""
        return max([projects.last_said(f) for f in self.files] + [projects.epoch(self.said.get("last"))], default=0)

    @property
    def msgs(self) -> int:
        return max([projects.prompts(f) for f in self.files] + [self.said.get("msgs") or 0], default=0)

    def title(self, d: dict) -> str:
        """Своё название → из журналов → с чего начали разговор."""
        own = ((d.get("sessions") or {}).get(self.sid) or {}).get("title")
        return str(own or "") or title_over(self.files, self.first)

    def has(self, sids) -> bool:
        """Эта сессия — одна из сессий чата? (окно, фокус-ссылка помнят и прежние)."""
        return any(s in sids for s in self.sids)


def title_over(files: list[Path], first: str = "") -> str:
    """Название чата по всем его журналам: последнее от Claude Code, иначе — как чат начинался. По одному нынешнему
    журналу нельзя: после смены модели он начинается с «Продолжай». ``first`` — первое сообщение из своей истории, если
    журнала первой сессии уже нет."""
    named = [f for f in reversed(files) if (ai := projects.tail_info(f)["ai"]) and not projects.is_status(ai)]
    first = " ".join(str(first or "").split())
    return next((t for f in named if (t := projects.title_of(f))), "") or projects.first_words(first) or \
        first[:projects.TITLE_MAX] or next((t for f in files if (t := projects.title_of(f))), "")


def age(f: Path) -> float:
    try:
        return f.stat().st_mtime
    except OSError:
        return 0.0


def mtime(c: Chat) -> int:
    """Когда менялся последний журнал чата; журналов нет — 0."""
    return max([int(age(f)) for f in c.files], default=0)


def contains(c: Chat, q: str, store) -> bool:
    """Есть ли слова ``q`` в разговоре: в журналах, а чего в них нет — в своей истории."""
    if any(projects.contains(f, q) for f in c.files):
        return True
    try:
        return bool(c.said and c.ids and store.find(c.ids, q, 1))
    except (OSError, sqlite3.Error):
        return False


def home_of(f: Path) -> Path | None:
    home = f.parent.parent.parent
    return None if home == transcripts.CLAUDE_PROJECTS.parent else home


def index(d: dict, store) -> dict[str, list[dict]]:
    """Своя история: нынешняя сессия чата → все его сессии. База недоступна — пусто: список будет по журналам."""
    out: dict[str, list[dict]] = {}
    try:
        for r in store.index():
            out.setdefault(projects.canonical_sid(d, r["sid"]), []).append(r)
    except (OSError, sqlite3.Error) as e:
        print("список чатов:", type(e).__name__, e, file=sys.stderr, flush=True)
    return out


def by_chat(d: dict, files: list[Path]) -> dict[str, list[Path]]:
    """Журналы → чаты: нынешняя сессия чата → его журналы."""
    out: dict[str, list[Path]] = {}
    for f in files:
        out.setdefault(projects.canonical_sid(d, f.stem) or f.stem, []).append(f)
    return out


def collect(d: dict, pid: str, files: list[Path], folders: list[str], homes: list, store) -> list[Chat]:
    """Все чаты проекта — и открытые, и скрытые (решает тот, кто спрашивает). ``files`` — журналы проекта на диске,
    ``homes`` — чьи папки Claude Code смотрим."""
    known, by, meta = index(d, store), by_chat(d, files), d.get("sessions") or {}
    out = []
    for sid, fs in by.items():
        moved = str((meta.get(sid) or {}).get("project") or "")
        # чат перенесли в другой проект: здесь остались только журналы его прежних сессий
        if any(f.stem == sid for f in fs) or moved in ("", pid) or moved not in d["projects"]:
            out.append(_chat(d, sid, fs, known.get(sid) or [], store))
    real, mine = {os.path.realpath(x) for x in folders}, {str(h or "") for h in homes}
    names = {transcripts.project_dir(x, h).name for x in folders for h in homes}

    def here(r: dict) -> bool:
        return os.path.realpath(r["path"]) in real if r["path"] else Path(r["file"]).parent.name in names
    for sid, rows in known.items():
        if sid in by or not any(r["count"] for r in rows) or rows[-1]["home"] not in mine:
            continue
        own = str((meta.get(sid) or {}).get("project") or rows[-1]["project"] or "")
        # журнал на диске есть, а среди файлов проекта его нет — не показывают по другой причине (запуск ``claude -p``).
        # Смотрим нынешнюю сессию: журналы прежних остаются в проекте, откуда чат перенесли
        now = next((r for r in rows if r["sid"] == sid), rows[-1])
        if (own == pid if own else any(here(r) for r in rows)) and not _journal(now):
            out.append(_chat(d, sid, [], rows, store))
    return out


def _journal(r: dict) -> bool:
    if r["harness"] != CLAUDE:
        return False
    if r["file"]:
        return Path(r["file"]).exists()
    return transcripts.current(r["path"], Path(r["home"]) if r["home"] else None, r["sid"]) is not None


def _chat(d: dict, sid: str, files: list[Path], rows: list[dict], store) -> Chat:
    sids = projects.chain(d, sid)
    n = {s: i for i, s in enumerate(sids)}
    files = sorted(files, key=lambda f: (n.get(f.stem, -1), age(f)))
    now = next((r for r in rows if r["sid"] == sid), None)
    at = now or (None if files else rows[-1])            # чья папка — по нынешней сессии, а не по последнему журналу
    home = home_of(files[-1]) if not at else Path(at["home"]) if at["home"] else None
    c = Chat(sid, sids + [r["sid"] for r in rows if r["sid"] not in n], files, home,
             next((r["path"] for r in reversed(rows) if r["path"]), ""), now["harness"] if now else CLAUDE,
             ids=[r["id"] for r in rows])
    if rows and len(c.sids) > len(files):
        try:
            c.first = store.first(c.sids) if not files or files[0].stem != c.sids[0] else ""
            c.said = store.about(c.ids) if not files or files[-1].stem != sid else {}
        except (OSError, sqlite3.Error) as e:
            print("список чатов:", type(e).__name__, e, file=sys.stderr, flush=True)
    return c
