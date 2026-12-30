"""Окна сессий: список, открыть, перезапустить, оживить, закрыть; модель и усилие; пропуск по памяти; интеграции чата;
вход в MCP-сервисы; файлы из панели.

Часть класса ``webapp.Panel`` (модульный монолит, docs/MONOLITH-PLAN.md п.3.1): методы перенесены как есть, ``self`` —
тот же ``Panel``. ``effort_ok``, ``CONTEXT``, ``MODEL_LINE``, ``AUTH_WITH``, ``URL_TAIL``, ``find_auth`` переехали
сюда же — ``webapp`` их реэкспортирует; ``BUSY`` — из ``bot.py`` в ``humanize.py`` (``bot.BUSY`` жив).
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import BinaryIO, ClassVar

from gas_pult import (
    ago,
    agy_journal,
    balance,
    chatmcp,
    chatmode,
    claude_trust,
    codex_journal,
    ctxsnap,
    drive_inbox,
    fallback,
    gate,
    guest_agents,
    harness,
    humanize,
    logins,
    models,
    notifylevel,
    outbox,
    paid_access,
    pi_journal,
    projects,
    provider_accounts,
    providers,
    repos,
    router,
    safecmd,
    session_ops,
    setup,
    space_agy,
    space_budget,
    space_sessions,
    spaceinbox,
    spaces,
    tenants,
    termwin,
    tmux,
    transcripts,
)
from gas_pult import handoff as chat_handoff
from gas_pult.botparts.base import StartScreen
from gas_pult.config import write_private
from gas_pult.continuation import WARN, Continuation, GoOn
from gas_pult.humanize import BUSY, DIALOG
from gas_pult.panel.projects import EFFORTS, effort_flag
from gas_pult.people import has_telegram
from gas_pult.session_ops import NeedForce
from gas_pult.space_alt import ALT_AGENTS
from gas_pult.telegram import TelegramError
from gas_pult.tmux import trust_keys


def effort_ok(profile: str | None, model: str | None = "") -> bool:
    """Усилие — только у Claude Code со своей подпиской или ключом Anthropic, в том числе у Haiku (20.11: проверено —
    ``claude -p --model haiku --effort low`` отвечает без ошибки, строка статуса Haiku показывает уровень);
    другим программам (Pi, OpenCode) и поставщикам с чужим ключом флаг не передаём. ``model`` — для совместимости."""
    del model
    return (profile or "claude") == "claude"


CONTEXT = re.compile(r"left [\d.]+k? \((\d+)%\)")
MODEL_LINE = re.compile(r"🤖 ([^·│\n]{2,40}?)\s*·")     # строка статуса: «🤖 Opus 5.5 · effort …»


AUTH_WITH = re.compile(r"Authenticating with (.+?)[….]*\s*$")
URL_TAIL = re.compile(r"^\s+([A-Za-z0-9%&=_.~:/?#+\-]+)\s*$")


def find_auth(lines: list[str]) -> dict | None:
    """Вход в MCP-сервис на экране Claude Code: название и полная ссылка (продолжение ссылки — следующими строками)."""
    service = next((m.group(1).strip() for line in lines if (m := AUTH_WITH.search(line))), None)
    for i, line in enumerate(lines):
        if m := re.search(r"https://\S*(authorize|oauth)\S*", line):
            url = m.group(0)
            for nxt in lines[i + 1:]:
                if not (t := URL_TAIL.match(nxt)):
                    break
                url += t.group(1)
            return {"service": service or "сервис", "url": url,
                    "paste": any("paste the URL" in x or "URL >" in x for x in lines)}
    return None


class SessionsPart:
    """Окна сессий: открыть, перезапустить, оживить, закрыть; модель и усилие; пропуск по памяти (примесь к Panel)."""

    BRANCH_TTL = 10                                     # с: ветка git окна — не на каждый опрос списка

    def branch_of(self, path: str) -> str:
        """Ветка git папки окна; запоминается на 10 с (список сессий опрашивается раз в 3 с на каждое окно)."""
        now, cache = time.monotonic(), self.__dict__.setdefault("_branches", {})
        if (hit := cache.get(path)) and now - hit[0] < self.BRANCH_TTL:
            return hit[1]
        b = subprocess.run(["git", "-C", path, "rev-parse", "--abbrev-ref", "HEAD"],
                           capture_output=True, text=True).stdout.strip()
        cache[path] = (now, b)
        return b

    def sessions(self, pool: str | None = "owner", who: str | None = "owner") -> list[dict]:
        """``pool`` — чей расход показывать на карточках (``cost``): «owner» или ID участника; None — ничей.
        ``who`` — чьи закрепления (``pinned``): «owner» или Telegram ID человека (``H.pinner``)."""
        self.balance_watch()
        st = self.pult.state()
        act, out, paused = st.get("active"), [], st.get("cost_paused") or {}
        wins = self.tmux.windows()
        pd = self.project_data(wins)
        by_of = {w["id"]: str(w.get("by") or "") for w in wins}
        mine = (self.people.notify_levels(int(who))                  # свои уровни уведомлений человека
                if str(who or "").lstrip("-").isdigit() else None)
        for w in wins:
            def branch(path=w["path"]) -> str:
                return self.branch_of(path)
            if w.get("stopped"):                     # Claude завершился, в окне оболочка — «остановлена»
                h = harness.of(w)
                ttl = self.chat_title(pd, w["path"], self.pult.home_of(w), w.get("sid") or "", h)
                out.append({"id": w["id"], "name": w["name"], "path": w["path"], "branch": branch(),
                            "title": ttl, "title_status": projects.is_status(ttl),
                            # чей это чат: без этого «Сменить модель» у остановленного Codex запускало его же
                            "harness": h.name if h.name != harness.DEFAULT else "",
                            "status": "stopped", "context": None, "model": "", "active": w["id"] == act,
                            "channel": False, "profile": w["mark"] if w["mark"] in models.BY_ID else "claude",
                            "rev": "", "preview": "", "cost_paused": False, "cost": None,
                            "project": self.project_of(pd, w), "tm": w.get("tm") or "",
                            "sid": w.get("sid") or "",
                            "chat": projects.chat_id_of(pd, w.get("sid") or w.get("prev") or ""),
                            "pinned": self.pinned_of(pd, w, w.get("sid") or "", who),   # закреплена: время (добавлено)
                            "repos": repos.public(repos.of(st, w["path"])),
                            **ago.stamps(self.pult.acts.status(w["path"], self.pult.home_of(w), w.get("sid") or "",
                                                               h))})
                continue
            if not harness.is_agent(w):
                continue
            # окно без метки открыл не пульт (вручную в tmux): не метим — иначе после выхода Claude оно навсегда
            # оставалось «остановленной» сессией (#179 P1.6); такое окно просто пропадает из списка, как терминал
            lines = self.tmux.screen(w["id"], 40)
            scr = "\n".join(lines)
            home = self.pult.home_of(w)                       # папка Claude того, кто открыл окно
            sid = self.follow_sid(w, wins, home)              # свой журнал окна (--session-id); "" — старое окно
            # когда менялась (ago.py): последний ход в журнале или смена экрана; ответ агента, ваше сообщение
            when = ago.stamps(self.pult.acts.status(w["path"], home, sid, harness.of(w)),
                              self.pult.changes.look(w["id"], lines))
            ctx, mdl = CONTEXT.search(scr), MODEL_LINE.search(scr)
            snap = ctxsnap.read(sid)                          # строка статуса Claude Code: модель, усилие, контекст
            rev = self.chat_rev({**w, "sid": sid}, home)
            pi = self.pi_row(w, sid) if harness.of(w).name in harness.JOURNAL_ONLY else None   # Pi, OpenCode, Hermes
            out.append({"id": w["id"], "name": w["name"], "path": w["path"], "branch": branch(),
                        "status": "sleep" if w.get("sleep") else
                        # «ждёт ответа» — у любого агента: раньше Codex и Antigravity оставались «работает» (17.12)
                        "dialog" if harness.is_agent(w) and harness.of(w).waiting(scr) else
                        pi["status"] if pi else "busy" if BUSY.search(scr) else "idle",
                        "sleep": bool(w.get("sleep")),                   # 💤 claude-sleep: первое сообщение разбудит
                        # свободно % контекста: снимок строки статуса, иначе — текст экрана (старый способ)
                        "context": pi["context"] if pi else 100 - snap["used"] if snap and snap["used"] is not None
                        else int(ctx.group(1)) if ctx else None,
                        # на чём работает сессия: снимок строки статуса, «🤖 …» на экране, иначе — модель из журнала
                        "model": self.human_model(w, pi["model"] or w.get("asked") or "") if pi else self.shown_model(
                            w, st, snap, mdl.group(1).strip() if mdl else "", rev, home, sid,
                            float(when.get("said") or 0)),
                        "harness": harness.of(w).name if harness.is_agent(w) else "",     # какой агент (добавлено)
                        "usage": pi["usage"] if pi else None,     # окно Pi: ↑↓ токены, $, контекст (добавлено)
                        # уровень усилий: выбранный в пульте (и «авто») важнее того, что Claude Code показал в строке
                        "effort": (own := self.own_choice({**w, "sid": sid}, st))[1] or (snap or {}).get("effort", "")
                        or w.get("asked_effort") or "",           # до первого сообщения — с чем запущено окно
                        "effort_guess": bool((snap or {}).get("effort_guess")),
                        "ctx_at": (snap or {}).get("at"),                # когда строка статуса обновлялась
                        "active": w["id"] == act, "channel": w["channel"], "profile": w.get("profile") or "claude",
                        "rev": rev,                                       # изменился журнал → «новый ответ»
                        "preview": self.preview(w["path"], rev, home, sid, harness.of(w)),
                        "sid": sid,                                       # id сессии Claude Code окна (добавлено)
                        "born": int(w.get("born") or 0),                  # запущен агент (эпоха)
                        # номер чата — тот же и после смены модели; tm — когда запущен tmux: номера окон — до его конца
                        "chat": projects.chat_id_of(pd, sid or w.get("prev") or ""), "tm": w.get("tm") or "",
                        "twin": ((o := self.sid_owner(sid, w["id"], wins, running=True)) and o["name"]) or "",
                        "notify": notifylevel.level(st, w["id"]) if mine is None else notifylevel.person_level(mine, w),
                        # один повтор после лимита подписки — когда (limitretry.py); нет — None
                        "retry_at": ((st.get("limit_retries") or {}).get(w["id"]) or {}).get("at"),
                        "notify_own": bool(notifylevel.own(st, w["id"])) if mine is None
                        else notifylevel.key_of(w) in mine,
                        "title": (ttl := self.chat_title(pd, w["path"], home, sid, harness.of(w))),   # название чата
                        "title_status": projects.is_status(ttl),          # название-статус, смысла ещё нет
                        "mcp_off": chatmcp.shown(chatmcp.get(self.CHAT_MCP, sid)),   # интеграции, выключенные в чате
                        "mode": chatmode.of(pd, sid),                    # режим чата: память, инструкции, подключения
                        "title_own": bool(sid and ((pd.get("sessions") or {}).get(sid) or {}).get("title")),
                        "cost_paused": w["id"] in paused,                 # на паузе по расходу — видно всем
                        "cost": self.cost_of(w, pool, st),                # расход — только хозяину учётки
                        "agent": self.agent_of(w["path"]),                # простой режим: имя агента модуля
                        "sections": self.sections_of(w["path"]),          # разделы чата бизнес-ролей; [] — во всех
                        "schedule": self.schedule_of(w["path"]),          # расписание модуля: on/paused/off, следующий
                        **self.space_fields(w),                           # окно демо-пространства (spaces.py)
                        **self.money_of(w, lines),                        # у поставщика нет денег (balance.py)
                        "model_own": own[0],                              # модель — только этого чата
                        "project": self.project_of(pd, w),                # проект окна (projects.py); "" — нет
                        "repos": repos.public(repos.of(st, w["path"])),     # подключённые репозитории (задача 43)
                        "pinned": self.pinned_of(pd, w, sid, who),             # закреплена: время закрепления, 0 — нет
                        **when})                                          # когда менялась (ago.py)
        for item in out:                                 # «моё»: владельцу — всё; человеку — окна с его ``by``
            item["own"] = who == "owner" or (bool(who) and by_of.get(item["id"]) == str(who))
        return out

    def label_sid(self, w: dict, sid: str):
        """Метка окна ``@gas_pult_sid``: окно владельца — в tmux пульта, окно пространства — в tmux пространства (он
        свой, номера окон ``t:<slug>:@N``). Метка переживает перезапуск пульта и закрытие окна; без неё разговор окна
        каждый раз приходилось бы угадывать."""
        slug, raw = spaces.split(w["id"]) if w.get("space") else (None, w["id"])
        with contextlib.suppress(OSError, LookupError, AttributeError, RuntimeError, ValueError):
            (tenants.tmux_of(slug) if slug else self.tmux).set_sid(raw, sid)

    def follow_sid(self, w: dict, wins: list[dict], home) -> str:
        """Метка окна ``@gas_pult_sid`` с поправкой на ``/clear`` (новый журнал — новый id): окно — единственное в
        папке, появился более новый ничей журнал — метка переезжает на него (``transcripts.follow``). Для других
        исполнителей (Antigravity, Codex, Pi, OpenCode, Hermes) — id самого процесса или метка окна; без них —
        ``harness.bind`` (чужой разговор папки не берём: дубли чатов, жучок 2026-12-14-211623-c1343c)."""
        h = harness.of(w)
        if h.name in harness.JOURNAL_ONLY:
            sid = str(w.get("sid") or "").strip()
            if sid:                                         # метка — вслед за процессом (и лечит чужую метку)
                stale = w.get("live") and w.get("tag") != sid
            else:
                deliv = getattr(self.pult, "deliv", None)
                sid = harness.bind(w, wins, deliv.recent if deliv else None)
                stale = bool(sid)
            if stale:
                self.label_sid(w, sid)                       # метка — у владельца и в пространстве, одним кодом
                w["tag"] = sid
            w["sid"] = sid
            if sid and w.get("prev") and not w.get("space"):
                self.join_prev(w, sid)
            return sid
        sid = transcripts.valid_sid(w.get("sid"))
        if not sid:
            return ""
        if w.get("live"):                               # id взят у самого процесса Claude — догадки не нужны
            if w.get("tag") != sid and not w.get("space"):
                self.adopt_copy(w, str(w.get("tag") or ""), sid, home)
                self.tmux.set_sid(w["id"], sid)         # метка — вслед за процессом: переживёт его завершение
            return sid
        if w.get("sleep"):                              # спит: id назвала сама заглушка, /clear в ней не бывает
            if w.get("tag") not in (None, sid):         # чужая метка — вернуть свою
                self.label_sid(w, sid)
                w["tag"] = sid
            return sid
        real = os.path.realpath(w["path"])
        mates = [x for x in wins if x["id"] != w["id"] and harness.is_agent(x) and not x.get("space")
                 and os.path.realpath(x.get("path", "")) == real and self.pult.home_of(x) == home]
        if any(not transcripts.valid_sid(x.get("sid")) for x in mates):
            return sid                                  # рядом старое окно без метки — его журнал не забираем
        taken = {x.get("sid") for x in wins if x["id"] != w["id"] and transcripts.valid_sid(x.get("sid"))}
        # и сессия, о которой список чатов уже знает (сменили поставщика, модель), — часть другого чата, а не /clear:
        # иначе соседнее окно папки показывало тот же чат вторым (владелец 24.12)
        taken |= {s for s, r in (self.project_data().get("sessions") or {}).items()
                  if isinstance(r, dict) and any(r.get(k) for k in ("chat_id", "replaced_by", "lead"))}
        if nxt := transcripts.follow(w["path"], home, sid, taken):   # журнал любого другого окна — не наш
            self.adopt_copy(w, sid, nxt, home)
            self.tmux.set_sid(w["id"], nxt)
            w["sid"] = sid = nxt
        return sid

    def chat_moved(self, path: str, old: str, new: str, rids=()):
        """Чат продолжился в другом журнале (``old`` → ``new``): номер чата, название, закрепления, выключенные
        интеграции и фокус-ссылки — те же. Прежний журнал остаётся на диске."""
        self.projects.supersede(old, new, self.projects.of_path(self.project_data(), path) or "")
        self._proj = (0.0, {})
        if (off := chatmcp.get(self.CHAT_MCP, old)) and not chatmcp.get(self.CHAT_MCP, new):
            chatmcp.put(self.CHAT_MCP, new, off)
        self.focus.adopt_copy(old, new, rids)

    def adopt_copy(self, w: dict, old: str, new: str, home=None) -> bool:
        """Claude Code сам сделал копию разговора для другого аккаунта («Copy to … and continue») — это тот же чат.
        Раньше он терял номер, название и ссылку: человек видел старый чат и снова получал вопрос про аккаунт (16.12).
        Ветка (``/branch``) и новый разговор (``/clear``) — другие чаты, их не связываем."""
        try:
            if not transcripts.valid_sid(old) or not transcripts.account_copy(w["path"], old, new, home):
                return False
            self.chat_moved(w["path"], old, new, str(w.get("focus") or "").split())
        except (OSError, ValueError, LookupError, sqlite3.Error) as e:
            print("копия разговора:", e, file=sys.stderr, flush=True)
            return False
        return True

    def join_prev(self, w: dict, sid: str):
        """У нового агента окна появилась своя сессия — это продолжение прежнего чата (``set_prev``)."""
        old = str(w.get("prev") or "")
        try:
            if old != sid:
                self.chat_moved(w["path"], old, sid, str(w.get("focus") or "").split())
            self.tmux.set_prev(w["id"], "")
        except (OSError, ValueError, LookupError, RuntimeError, sqlite3.Error) as e:
            print("чат и новый агент:", e, file=sys.stderr, flush=True)

    @cached_property
    def carry(self) -> Continuation:
        """Одно решение «та же сессия поставщика или новая с контекстом чата» (continuation.py)."""
        return Continuation(self.cfg.data, self.talks)

    def go_on(self, w: dict, home, profile: str, model: str = "", fresh: bool = False) -> GoOn:
        """Как продолжить чат окна у поставщика ``profile``: id сессии, хвост команды и два шага вокруг запуска."""
        self.lab.seal(self.lab.of_window(self.focus, w), str(w.get("sid") or ""))
        return GoOn(self.carry, w, home, profile, model, self.pult.state(), chats=self.project_data,
                    moved=self.chat_moved, gateway=self._handoff_gateway, fresh=fresh)

    def plain_context(self, w: dict, home, src_title: str, rep: dict, google_ok: bool, file: Path) -> Path | None:
        """Запасной путь для окна без своей истории (старое окно без метки разговора): последние сообщения журнала —
        файлом ``file``. Что из них — данные Google, тут не понять, поэтому модели, которая может на них учиться, не
        отдаём ничего и говорим об этом (рецензия 17.12)."""
        items: list = []
        if not rep.get("of"):
            with contextlib.suppress(OSError, ValueError, RuntimeError):
                items, _ = harness.of(w).history(w["path"], limit=20, home=home, sid=w.get("sid") or "")
        if items and not google_ok:
            rep["error"] = "google"
        if not items or not google_ok:
            return None
        write_private(file, chat_handoff.format_context(items, from_title=src_title))
        return file

    def agent_sees_google(self, name: str, kw: dict, w: dict) -> bool:
        """Можно ли передать этому агенту ходы с данными Google. Решение владельца 12.12: своим Codex и Antigravity —
        да (Antigravity — с «полным доступом»); окнам участников и гостей — нет. Pi, OpenCode, Hermes — по их модели
        правила нет, поэтому нет."""
        own = self.window_is_owner(w) and not w.get("focus")
        full = kw.get("full")
        return own and (name == "codex" or (name == "antigravity" and bool(full() if callable(full) else full)))

    def human_model(self, w: dict, raw: str) -> str:
        """Имя модели для человека — ОДНО на чип у поля, «Сейчас:» и список чатов. В журнале Gemini id
        («google/gemini-4-neon-medium»), человеку — «Gemini Neon (Medium)»; у остальных агентов — как есть."""
        if harness.of(w).name != "antigravity" or not raw:
            return raw
        have = space_agy.models(w["space"]) if w.get("space") else agy_journal.models_cached().get("models") or []
        return agy_journal.title_of(raw, have)

    def shown_model(self, w: dict, st: dict, snap: dict | None, on_screen: str, rev: str, home, sid: str,
                    answered: float = float("inf")) -> str:
        """Модель окна для человека. Строка статуса и журнал помнят и прежнего поставщика этого разговора: окно стояло
        на подписке Claude, а подпись была «Kimi» (16.12). Чужую для нынешнего поставщика модель не показываем —
        вместо неё та, с которой окно запущено; неизвестна — пусто (панель покажет имя поставщика)."""
        h, profile, snap = harness.of(w), w.get("profile") or "claude", snap or {}
        born, asked = float(w.get("born") or 0), str(w.get("asked") or "")
        # Модель сменили (окно перезапущено), а ответа на новой ещё не было: журнал и снимок строки статуса помнят
        # прежнюю — человек видел «переключено» и старое имя (28.12). До первого ответа — та, с которой запущено окно
        fresh = max(float(snap.get("at") or 0), answered) < born and not on_screen
        if fresh and h.name == harness.DEFAULT and asked not in ("", "default"):
            return asked.capitalize() if asked.isalpha() else transcripts.model_title(asked)
        seen = snap.get("model") or on_screen or self.model_of(w["path"], rev, home, sid, h)
        name = (snap.get("model_id") or seen) if snap.get("model") else seen
        if h.name == "antigravity":
            return self.human_model(w, seen)
        if h.name != harness.DEFAULT or w.get("sleep") or models.fits(profile, name):
            return seen
        return transcripts.model_title(str(w.get("asked") or models.main_model(profile, st)))

    def model_of(self, path: str, rev: str, home=None, sid: str = "", h: harness.Harness | None = None) -> str:
        """Модель последнего ответа из журнала — когда строка статуса её не показывает; кэш по ревизии журнала.
        Журнал — у адаптера агента окна (R13); красивое имя (``model_title``) — у моделей Claude Code."""
        h = h or harness.of(None)
        key = (path, str(home or ""), sid, h.name)
        if self.model_cache.get(key, (None,))[0] != rev:      # (None,) — у нового окна журнала ещё нет (rev "")
            m = h.last_model(path, home=home, sid=sid)
            self.model_cache[key] = (rev, transcripts.model_title(m) if h.name == harness.DEFAULT else m)
        return self.model_cache[key][1]

    def preview(self, path: str, rev: str, home=None, sid: str = "", h: harness.Harness | None = None) -> str:
        """Строка о последнем шаге сессии; пересчитывается, только когда журнал изменился. Журнал — у агента окна."""
        h = h or harness.of(None)
        key = (f"{home}|{path}" if home else path) + (f"|{sid}" if sid else "")
        key += f"|{h.name}" if h.name != harness.DEFAULT else ""
        if self.previews.get(key, (None,))[0] != rev:
            self.previews[key] = (rev, h.preview(path, home=home, sid=sid))
        return self.previews[key][1]

    # ---------- действия ----------
    # ---------- «чёрный ящик» сообщений (outbox.py): на диск до вставки, подтверждение — по разговору агента ----------
    def outbox_accept(self, w: dict, mid: str, text: str, uid, src: str) -> dict:
        """Записать входящее до вставки. Диск не пишется — не блокируем отправку (копия есть в браузере)."""
        sid = str(w.get("sid") or "")
        try:
            outbox.prune(self.cfg.data, self.cfg.outbox_days)
            chat = projects.chat_id_of(self.project_data(), sid) if sid else ""
            rec = outbox.accept(self.cfg.data, mid, text, wid=w["id"], sid=sid, chat_id=chat, uid=uid or 0, src=src)
        except (OSError, sqlite3.Error) as e:
            print("outbox:", e, flush=True)
            return {"mid": mid, "known": False, "status": "accepted"}
        if not rec["known"] and rec.get("retry"):
            with self.pult.lock:
                self.sent.pop(rec["mid"], None)             # «Отправить ещё раз» — вставляем снова
        return rec

    def outbox_mark(self, mid: str, status: str, error: str = "", sid: str = ""):
        try:
            outbox.mark(self.cfg.data, mid, status, error, sid)
        except (OSError, sqlite3.Error) as e:
            print("outbox:", e, flush=True)

    def delivery_items(self, w: dict) -> tuple[list[dict], str]:
        """Последние сообщения разговора окна и его sid — для подтверждения доставки."""
        h, home, sid = harness.of(w), self.pult.home_of(w), str(w.get("sid") or "")
        if h.name in harness.JOURNAL_ONLY:
            sid = self.follow_sid(dict(w), self.tmux.windows(), home)
        return h.history(w["path"], 60, home=home, sid=sid)[0], sid

    def delivery_count(self, w: dict, text: str) -> int:
        """Сколько таких сообщений уже в разговоре — до вставки (тот же текст мог уходить раньше)."""
        try:
            return outbox.count(self.delivery_items(w)[0], text)
        except Exception as e:                    # только точка отсчёта: не прочитали журнал — отправку не держим
            print("outbox baseline:", e, flush=True)
            return 0

    def agent_busy(self, w: dict) -> bool:
        """Ход идёт или открыт вопрос — отправленное ждёт в очереди агента."""
        if w.get("sleep"):
            return True
        h, scr = harness.of(w), "\n".join(self.tmux.screen(w["id"], 15))
        if BUSY.search(scr) or DIALOG.search(scr):
            return True
        home, sid = self.pult.home_of(w), str(w.get("sid") or "")
        return self.pult.acts.status(w["path"], home, sid, h).get("phase") in ("started", "thinking", "working")

    QUEUE_WAIT = 900.0          # с: столько сообщение ждёт готовности окна (стартовый экран), потом — «не дошло»
    QUEUE_STEP = 2.0

    def defer_send(self, w: dict, payload: str, text: str, mid: str, baseline: int, src: str, sleep=time.sleep):
        """Окно на стартовом экране или без поля ввода (28.12, P0): текст уже на диске (``outbox``, ``queued``) — ждём
        поле ввода агента и вставляем сами, один раз. Не дождались или окна нет — ``unconfirmed`` с причиной: человеку
        «Не дошло» и «Отправить ещё раз» (``unconfirmed`` — виден с любого устройства). Повтор с тем же ``mid`` сюда
        не попадает: ``queued`` — уже в очереди."""
        wid = w["id"]

        def run():
            waited = 0.0
            while waited < self.QUEUE_WAIT:
                sleep(self.QUEUE_STEP)
                waited += self.QUEUE_STEP
                cur = self.tmux.window(wid)
                if not cur:
                    return self.outbox_mark(mid, "unconfirmed", "окна уже нет — отправьте ещё раз")
                if not self.pult.start_ready(wid):
                    continue
                try:
                    with self.pult.via(src):
                        dup = self.send({**w, **cur}, payload, mid)
                except StartScreen:
                    continue
                except Exception as e:
                    self.events.event("send_error", mid, w=wid, err=f"{type(e).__name__}: {e}")
                    return self.outbox_mark(mid, "unconfirmed", str(e))
                self.events.event("dup" if dup else "inserted", mid, w=wid, queued=1)
                if not dup:
                    self.confirm_delivery({**w, **cur}, mid, text, baseline)
                return None
            self.outbox_mark(mid, "unconfirmed", "окно так и не стало готово к вводу — отправьте ещё раз")
            return None
        threading.Thread(target=run, daemon=True, name="outbox-queue").start()

    CONFIRM = True              # в тестах без журналов — выключают
    PUSHES = 3                  # раз нажимаем Enter, пока наш текст лежит в поле: холодный Codex теряет и второй

    def confirm_delivery(self, w: dict, mid: str, text: str, baseline: int):
        """Следить в фоне, появилось ли сообщение в разговоре (не «поле опустело»). Нет за 30 с простоя —
        ``unconfirmed``: панель покажет «Не дошло» с повтором. Команды «/…» агент в ленту не пишет."""
        if not outbox.watchable(text):
            return self.outbox_mark(mid, "confirmed")
        self.outbox_mark(mid, "pasted")
        if not self.CONFIRM:
            return
        wid, seen_sid, looks, pushed = w["id"], str(w.get("sid") or ""), 0, 0

        def look():
            nonlocal seen_sid, looks, pushed
            cur = self.tmux.window(wid)
            if not cur and seen_sid:                    # окно перезапустили (смена модели) — тот же разговор
                cur = next((x for x in self.tmux.windows() if x.get("sid") == seen_sid), None)
            if not cur:                                 # чат ведёт другая сессия, окно закрыли: где отправляли?
                n = outbox.count(self.delivery_items({**w, "sid": seen_sid})[0], text) if seen_sid else 0
                return (n, False, seen_sid) if n > baseline else None
            items, sid = self.delivery_items(cur)
            seen_sid = sid or seen_sid
            n, busy, looks = outbox.count(items, text), self.agent_busy(cur), looks + 1
            h = harness.of(cur)                         # у Claude Code это делает recheck (botparts/windows.py)
            if n <= baseline and not busy and pushed < self.PUSHES and looks >= 2 and h.name in harness.JOURNAL_ONLY:
                with self.pult.hold(cur["id"]):          # смотрим и жмём под одним замком: пока ждали, поле сменилось
                    if outbox.in_box(h.input_box(self.tmux.screen(cur["id"], 40)), text):
                        pushed += 1                     # длинная вставка или запуск программы «съели» Enter
                        self.tmux.keys(cur["id"], "Enter")
            return n, busy, sid

        def run():
            try:
                state = outbox.watch(self.cfg.data, mid, text, look, baseline)
                self.events.event(state, mid, w=wid)
                if state == "unconfirmed" and (sends := getattr(self.pult, "sends", None)):
                    sends.failed(wid)                   # строка статуса не должна говорить «Доставлено»
            except Exception as e:                      # фоновая проверка не должна ронять панель
                print("outbox watch:", e, flush=True)
        threading.Thread(target=run, daemon=True).start()

    def send(self, w: dict, text: str, mid: str = "") -> bool:
        """mid — id сообщения от браузера. Связь телефона рвётся, пока текст вставляется, и браузер повторяет запрос:
        с тем же id второй раз не вставляем (ответ True — «уже было»). Повтор, пришедший во время первой вставки, ждёт
        её исхода; не удалась — пробует сам."""
        if mid:
            with self.pult.lock:
                now = time.time()
                for k in [k for k, (_, t) in self.sent.items() if now - t > 900]:
                    del self.sent[k]
                ev, first = self.sent.get(mid, (None, 0))[0], mid not in self.sent
                if first:
                    ev = threading.Event()
                    self.sent[mid] = (ev, now)
            if not first:
                ev.wait(120)
                return True if mid in self.sent else self.send(w, text, mid)
        try:
            self.pult.to_claude(w, text)               # под замком окна — общим с ботом (flock)
        except Exception:
            with self.pult.lock:
                self.sent.pop(mid, None)
            raise
        finally:
            if mid:
                ev.set()
        return False

    def activity(self, wid: str) -> dict:
        """Живая строка статуса окна (activity.py): опрос раз в 1,5 с из открытого чата — поэтому список окон
        кэшируется на 3 с (в нём ``ps`` по каждому окну), экран читается не чаще раза в 2 с, журнал — с хвоста."""
        self.tmux.target(wid)                        # окно не своего пространства — «окна нет» (кэш общий)
        now = time.time()
        if wid not in self.wins[1] or now - self.wins[0] > 3:
            self.wins = (now, {w["id"]: w for w in self.tmux.windows() if harness.is_agent(w)})
        if not (w := self.wins[1].get(wid)):
            raise LookupError("окна уже нет")
        scr = self.screens.get(wid)
        if not scr or now - scr[0] >= 2:
            scr = self.screens[wid] = (now, self.pult.screen_state(wid, w))
        home = self.pult.home_of(w)
        return {**self.pult.activity(w, scr[1]), "rev": self.chat_rev(w, home)}

    def slash(self, w: dict, cmd: str) -> list[str]:
        return self.pult.run_slash(w["id"], cmd)

    def effort(self, w: dict, level: str) -> list[str]:
        if level not in EFFORTS:
            raise ValueError("такого уровня усилий нет")
        # запомнить у чата, и «авто» тоже: перезапуск и «Продолжить» — с ним же, панель покажет выбор человека
        self.pult.edit_state(lambda st: {"window_efforts": {**(st.get("window_efforts") or {}), w["id"]: level}})
        own = self.own_choice(w, self.pult.state())[0]
        self.carry.lead(str(w.get("sid") or ""), w.get("profile") or "claude", own, level)
        return self.slash(w, f"/effort {level}")

    def keep_model(self, w: dict, name: str) -> dict:
        """Окно выбора: реальная модель чата (строка статуса) расходится с сохранённой — «Оставить» запоминает
        реальную для следующего перезапуска (``window_models``), окно не перезапускается (вариант A, владелец 20.11)."""
        profile = w.get("profile") or w.get("mark") or "claude"
        if name:
            models.check_model(profile, name)
            if profile != "openrouter" and name not in self.cfg.models:
                raise ValueError("такой модели нет в настройках (models)")
        self.pult.edit_state(lambda st: {"window_models": {**(st.get("window_models") or {}), w["id"]: name}})
        self.carry.lead(str(w.get("sid") or ""), profile, name)
        return {"ok": True, "model_own": name}

    def own_choice(self, w: dict, st: dict) -> tuple[str, str]:
        """Модель и усилие, выбранные для этого чата. Главное — записанное у чата: id окон после перезагрузки сервера
        начинаются заново, и по ним выбор терялся. Нет записи (чат открыт до неё) — по окну."""
        lead = projects.lead_of(self.project_data(), str(w.get("sid") or ""))
        if lead and lead.get("profile") == (w.get("profile") or w.get("mark") or "claude"):
            return lead.get("model", ""), lead.get("effort", "")
        return tuple((st.get(k) or {}).get(w["id"], "") for k in ("window_models", "window_efforts"))

    def model(self, w: dict, name: str, uid=None, effort: str | None = None, force: bool = False,
              focus_rec: dict | None = None) -> dict:
        """Модель — только для этого чата (задача 37): окно перезапускается с ``--model`` у того же поставщика, разговор
        продолжается. ``/model`` Claude Code не шлём: он сохраняет выбор в общие настройки (``~/.claude/settings.json``)
        — модель менялась во всех сессиях. Модель по умолчанию для новых — отдельно: ``default_model``."""
        profile = w.get("profile") or w.get("mark") or "claude"
        if name:
            models.check_model(profile, name)
            if profile != "openrouter" and name not in self.cfg.models:
                raise ValueError("такой модели нет в настройках (models)")
        if w.get("space"):
            raise ValueError("в сессии пространства модель задаёт его профиль")
        if effort is not None and effort not in EFFORTS:
            raise ValueError("такого уровня усилий нет")
        return self.restart(w, w.get("profile") or (w.get("mark") if w.get("mark") in models.BY_ID else "claude"),
                            keep=True, uid=uid, model=name, effort=effort, force=force, focus_rec=focus_rec)

    def money_of(self, w: dict, lines: list[str]) -> dict:
        """Поставщик окна ответил «нет денег» (Z.ai 1113, DeepSeek 402) — в карточку и отметку на час (balance.py)."""
        prof = w.get("profile") or "claude"
        if prof == "claude" or not balance.seen("\n".join(lines[-15:])):
            return {}
        if (new := balance.mark(self.pult.state(), prof)) is not None:
            self.pult.set_state(no_balance=new)
        return {"no_balance": True}

    def balance_watch(self):
        """Раз в час — баланс поставщиков, у которых есть бесплатная проверка (DeepSeek): нет денег — отметка, есть —
        снять. В фоне: список сессий не ждёт сеть."""
        if time.time() - self.balance_at < balance.TTL:
            return
        self.balance_at = time.time()

        def run():
            keys = providers.load_keys()
            for prov in balance.BALANCE_URL:
                ok = balance.check(prov, keys.get(prov, ""))
                st = self.pult.state()
                if ok is False and (new := balance.mark(st, prov)) is not None:
                    self.pult.set_state(no_balance=new)
                elif ok is True and prov in balance.marked(st):
                    self.pult.set_state(no_balance=balance.clear(st, prov))
        threading.Thread(target=run, daemon=True).start()

    def default_model(self, name: str | None = None) -> dict:
        """Модель Claude по умолчанию для новых сессий (``model`` в ``~/.claude/settings.json`` владельца) — только
        явной настройкой владельца. ``name``: None — прочитать, «» — убрать (как решит Claude Code)."""
        f = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            d = {}
        if name is not None:
            if name and name not in self.cfg.models:
                raise ValueError("такой модели нет в настройках (models)")
            if name:
                d["model"] = name
            else:
                d.pop("model", None)
            tmp = f.with_name(f".{f.name}.gas-pult")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n")
            os.replace(tmp, f)
        return {"model": d.get("model") or "", "models": list(self.cfg.models)}

    def tty_window(self, wid: str, owner: bool, write: bool, space: str | None = None) -> dict:
        """Окно для живого терминала (задача 50). Владельцу — любое окно его tmux, окно gp-term и окна пространств
        (через их tmux). Тестировщику пространства — только окна своего пространства: командная строка там —
        песочница пространства (свой пользователь Linux, GAS-38). Участнику — только окна сессий пульта; писать —
        только пока в окне работает Claude (остановленная сессия — командная строка сервера, она только владельцу)."""
        w = self.tmux.window(str(wid or ""))
        if not w:
            raise LookupError("окна уже нет")
        if space:
            if w.get("space") != space:
                raise LookupError("окна уже нет")         # чужое окно — как несуществующее
            return w
        if owner:
            return w
        if w.get("space") or w.get("name") == termwin.WINDOW:
            raise ValueError("это окно — только владельцу пульта")
        if not (harness.is_agent(w) or w.get("mark")):
            raise ValueError("это не окно сессии пульта")
        if write and (not harness.is_agent(w) or w.get("stopped")):
            raise ValueError("Claude в этой сессии остановлен — в командную строку сервера вводит только владелец")
        return w

    @staticmethod
    def tty_kind(w: dict) -> str:
        """Что за окно — для подписи в панели: сессия, окно терминала gp-term, остановленная сессия, своё окно."""
        if w.get("name") == termwin.WINDOW:
            return "term"
        if w.get("stopped"):
            return "stopped"
        return "session" if harness.is_agent(w) or w.get("mark") else "shell"

    def login_window(self, home=None) -> dict:
        """Окно для входа в MCP: активная сессия, если свободна, иначе любая свободная — только того же человека
        (``home`` — его папка Claude Code; вход сохранится у него, а не у хозяина чужого окна)."""
        mine = {w["id"] for w in self.tmux.windows() if self.pult.home_of(w) == home}
        sess = [s for s in self.sessions() if s["status"] == "idle" and s["id"] in mine]
        pick = next((s for s in sess if s["active"]), None) or (sess[0] if sess else None)
        if not pick:
            raise ValueError("нет свободной сессии Claude — откройте новую («Сессии» → ＋) и повторите"
                             if not home else "нет вашей свободной сессии Claude — откройте свою («Сессии» → ＋) "
                             "и повторите: вход сохранится в ваших интеграциях")
        return self.window(pick["id"])

    def mcp_login(self, name: str, home=None) -> dict:
        """Запуск входа в MCP-сервис из панели: /mcp → сервер → Authenticate → ссылка входа с экрана."""
        w = self.login_window(home)
        self.slash(w, "/mcp")
        self.select(w, name)
        self.select(w, "Authenticate")
        for _ in range(15):
            lines = self.tmux.screen(w["id"], 60)
            if auth := find_auth(lines):
                return {"w": w["id"], "session": w["name"], **auth}
            time.sleep(1)
        self.tmux.keys(w["id"], "Escape")
        raise ValueError("Claude Code не показал ссылку входа — откройте сессию и проверьте «Экран»")

    def login_check(self, w: dict, kind: str, home=None) -> dict:
        """«Готово — проверить» в шторке «Нужен вход»: claude — ``claude auth status``, gh — ``gh auth status``,
        mcp — ``claude mcp list`` (сервис с ✔); всё — и экран окна: запрос входа с него ушёл."""
        login = logins.detect(self.tmux.screen(w["id"], 60))
        if kind == "claude":
            au = setup.auth(setup.installed(self.cfg.claude) or setup.executable(self.cfg.claude))
            ok = au["logged_in"] is True
            text = "вход в Claude выполнен" if ok else "вход в Claude ещё не выполнен"
        elif kind == "gh":
            exe = shutil.which("gh")
            if not exe:
                return {"ok": False, "text": "GitHub CLI (gh) на сервере не найден", "login": login}
            try:
                r = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, timeout=15)
                ok = r.returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                ok = False
            text = "вход в GitHub выполнен" if ok else "gh auth status: вход не выполнен"
        elif kind == "mcp":
            svc = (login or {}).get("service", "")
            bad = [x for x in self.mcp.list(fresh=True, home=home) if not x["ok"]]
            ok = not login and not any(svc and x["name"] == svc for x in bad)
            text = "вход в сервис выполнен" if ok else "сервис ещё ждёт входа — откройте ссылку и завершите вход"
        else:
            ok = not login
            text = "запроса входа на экране больше нет" if ok else "окно всё ещё просит войти"
        return {"ok": ok, "text": text, "login": None if ok else login}

    def mcp_finish(self, w: dict, url: str, name: str, home=None) -> str:
        """Адрес страницы после входа (http://localhost…/callback?code=…) → в поле «URL >» Claude Code."""
        if self.pult.home_of(w) != home:
            raise ValueError("это сессия другого человека — вход начните заново из своих «Подключений»")
        u = urllib.parse.urlparse(url.strip())
        if u.scheme != "http" or u.hostname not in ("localhost", "127.0.0.1") or "code=" not in u.query:
            raise ValueError("нужен адрес страницы после входа: начинается с http://localhost и содержит code=")
        self.send(w, url.strip())
        time.sleep(4)
        self.tmux.keys(w["id"], "Escape")              # закрыть меню /mcp, вернуться к вводу
        time.sleep(1)
        self.tmux.keys(w["id"], "Escape")
        status = next((s for s in self.mcp.list(fresh=True, home=home) if s["name"] == name), None)
        if status and status["ok"]:
            return f"✔ {name} подключён"
        return f"вход не подтвердился: {status['state'] if status else 'сервер не найден'} — попробуйте ещё раз"

    def select(self, w: dict, target: str, n: str = "", go: bool = True, sig: str = "") -> list[str]:
        """Пункт меню: двигаем ❯ стрелками до строки с этим текстом (или номером n) и жмём Enter; go=False — только
        выделить. Цифрой не выбираем — не всякое меню Claude её принимает. Выше меню бывают прошлые сообщения с «❯»
        и «1. …» — номер ищем снизу (меню внизу экрана), а выделение — ближайшее к пункту. ``sig`` — на какую просьбу
        субагента отвечают: сменилась, пока человек нажимал, — не нажимаем."""
        target = target.strip()[:200]
        if harness.of(w).name == "antigravity" and humanize.subagent(self.tmux.screen(w["id"], 60)):
            if go:                                      # просьба субагента — не меню: у неё свои клавиши
                self.pult.agy_answer(w["id"], n, sig)
                time.sleep(1.5)
            return self.tmux.screen(w["id"], 40)
        mark = "[❯>]" if harness.of(w).name == "antigravity" else "❯"     # выбранный пункт: у Antigravity «> 1. …»
        with self.pult.hold(w["id"]):
            for _ in range(30):
                lines = self.tmux.screen(w["id"], 60)
                if n.isdigit():
                    num = re.compile(rf"^\s*({mark}\s*)?{int(n)}\.\s")
                    tgt = next((i for i in reversed(range(len(lines))) if num.match(lines[i])), None)
                    row = re.compile(rf"^\s*{mark}\s*(\d+\.\s|({'|'.join(humanize.GO)})\s*$)")   # «❯ Next» — тоже пункт
                    sel = next((i for i in reversed(range(len(lines))) if row.match(lines[i])), None)
                else:
                    # точный текст пункта — снизу: меню внизу экрана, а слово («Continue») бывает и в переписке выше
                    tgt = next((i for i in reversed(range(len(lines)))
                                if target and lines[i].replace("❯", "").strip() == target), None)
                    if tgt is None:
                        tgt = next((i for i, x in enumerate(lines) if target and target in x), None)
                    if tgt is None and target:                # узкое окно перенесло пункт на две строки
                        tgt = next((i for i, x in enumerate(lines) if len(c := x.replace("❯", "").strip()) >= 6
                                    and target.startswith(c)), None)
                    marks = [i for i, x in enumerate(lines) if "❯" in x]
                    sel = min(marks, key=lambda i: abs(i - tgt)) if marks and tgt is not None else None
                if (sel is None or tgt is None) and re.match(r"Yes, I trust", target, re.I) and \
                        (keys := trust_keys("\n".join(lines))):   # «Да, доверяю» — как автоответ (25.11)
                    for k in keys:
                        self.tmux.keys(w["id"], k)
                        time.sleep(0.1)
                    time.sleep(1.5)
                    return self.tmux.screen(w["id"], 40)
                if sel is None or tgt is None:
                    raise ValueError("пункт не найден на экране — обновите экран")
                if sel == tgt:
                    if not go:
                        return lines[-40:]
                    self.tmux.keys(w["id"], "Enter")
                    time.sleep(1.5)
                    return self.tmux.screen(w["id"], 40)
                self.tmux.keys(w["id"], "Down" if tgt > sel else "Up")
                time.sleep(0.25)
        raise ValueError("не получилось выбрать этот пункт — выберите стрелками ↑ ↓ и ⏎")

    @staticmethod
    def _space_profile(slug: str) -> str:
        t = tenants.load(slug) or {}
        return str(t.get("profile") or tenants.default_profile(t.get("jurisdiction", "")))

    def _space_today_usd(self, slug: str) -> float:
        """Фактический расход пространства за сегодня (USD) из журналов и хранилища бюджета."""
        today = date.today().isoformat()
        spent = 0.0
        with contextlib.suppress(OSError, ValueError, RuntimeError, AttributeError):
            home = tenants.paths(slug)["claude"]
            if home.is_dir():
                accs = self.pult.meter.days(home, today, detail=True)
                spent = max(spent, float((accs.get(today) or {}).get("usd") or 0.0))
        with contextlib.suppress(OSError, ValueError, RuntimeError):
            stored = (space_budget.load_store(slug).get("days") or {}).get(today)
            if stored is not None:
                spent = max(spent, float(stored))
        return round(spent, 4)

    def _verify_paid_launch(
        self,
        profile: str,
        uid=None,
        *,
        focus_rec: dict | None = None,
        window_profile: str = "",
        tenant_slug: str | None = None,
        own_home: bool = False,
    ) -> None:
        """Fail-closed серверная проверка доступа к оплаченной модели до любого запуска/оживления."""
        spent = self._space_today_usd(tenant_slug) if tenant_slug else 0.0
        paid_access.verify_launch(
            getattr(self, "people", None),
            uid,
            getattr(getattr(self, "cfg", None), "owners", ()),
            profile,
            focus_rec=focus_rec,
            window_profile=window_profile,
            tenant_slug=tenant_slug,
            spent_usd=spent,
            require_os_isolation=True,
            own_home=own_home,
            test_phase=bool(getattr(getattr(self, "cfg", None), "test_phase", False)),
        )

    def new(self, i: int, profile: str = "", person: int | None = None, uid=None,
            focus_rec: dict | None = None, mode: str = "", model: str = "", mcp_off: list | None = None,
            effort: str = "") -> dict:
        """``person`` — Telegram ID участника: окно с его папкой Claude Code (вход, MCP); None — владелец.
        ``uid`` — кто нажал: по его странам проверяется поставщик и ставится метка окна для запасных.
        ``model``, ``mcp_off``, ``effort`` — выбор с чипов «Нового чата»: те же проверки, что у «Новой сессии в проекте»
        (имя модели, страна и поставщик, список интеграций) — чип не обманывает человека. ``i`` < 0 — «Без проекта»:
        личное окно в домашней папке, только владельцу."""
        if slug := self.tmux.scoped:                     # тестировщик: окно — только в его пространстве
            return self.new_in_space(slug, uid=uid, focus_rec=focus_rec, mode=mode)
        if uid is not None:
            self.check(profile, uid)                     # поставщик не для страны — отказ сразу
        pick = {"model": router.valid_model(model), "mcp_off": chatmcp.norm(mcp_off) if mcp_off else None,
                "effort": effort if effort in EFFORTS else ""}
        if i < 0 and person is None:                     # «Без проекта»: домашняя папка владельца, всегда новое окно
            opened = self.open_in(self.pult.home, profile, person, uid, focus_rec=focus_rec, mode=mode, **pick)
            return {"id": opened["id"]}
        dirs = self.pult.projects()
        if not 0 <= i < len(dirs):
            raise ValueError("список папок изменился — обновите панель")
        path = dirs[i]
        if w := self.pult.project_window(path):             # одно окно на проект: открываем уже работающее
            return {"id": w["id"], "existing": w["name"]}   # активное окно бота — только явным выбором (#179)
        return {"id": self.open_in(path, profile, person, uid, focus_rec=focus_rec, mode=mode, **pick)["id"]}

    # ---------- пропуск новой сессии по памяти (GAS-25 п.1; зависание сервера 18.11, GAS-22) ----------
    # Свободной памяти меньше ``tmux.LOW_MB`` и после усыпления простаивающих (``tmux.make_room``) — новое окно не
    # открываем: запрос встаёт в очередь, человеку — понятный ответ; освободится память — окно откроется само и
    # придёт сообщение в Telegram. Ждём не дольше ``MEM_WAIT`` с, потом — «не дождался».
    MEM_WAIT = 30 * 60

    def mem_gate(self, start, label: str, uid=None):
        free = tmux.free_mb()
        if free is None or free >= tmux.LOW_MB:
            return start()
        tmux.make_room()
        time.sleep(3)                                     # усыпление освобождает память за секунды
        free = tmux.free_mb()
        if free is None or free >= tmux.LOW_MB:
            return start()
        with self.lock_q:
            self.start_q.append({"start": start, "label": label, "uid": uid, "at": time.time()})
            pos = len(self.start_q)
            if not self.q_thread or not self.q_thread.is_alive():
                self.q_thread = threading.Thread(target=self._start_queue, daemon=True, name="mem-queue")
                self.q_thread.start()
        print(f"память: свободно {free} МБ < {tmux.LOW_MB} — «{label}» в очереди ({pos})", file=sys.stderr, flush=True)
        raise ValueError(f"На сервере мало памяти (свободно {free / 1024:.1f} ГБ). Сессия «{label}» в очереди"
                         f"{f' — {pos}-я' if pos > 1 else ''}: откроется сама, когда память освободится, и придёт "
                         "сообщение. Освободить сейчас — закройте или усыпите ненужные сессии.")

    def _start_queue(self):
        while True:
            time.sleep(20)
            with self.lock_q:
                if not self.start_q:
                    return
                job = self.start_q[0]
                if time.time() - job["at"] > self.MEM_WAIT:
                    self.start_q.pop(0)
                    self._q_tell(job, f"⏳ Сессия «{job['label']}» не открылась: памяти на сервере так и не хватило "
                                      f"за {self.MEM_WAIT // 60} минут. Закройте ненужные сессии и откройте снова.")
                    continue
                free = tmux.free_mb()
                if free is not None and free < tmux.LOW_MB:
                    continue
                self.start_q.pop(0)
            try:
                job["start"]()
                self._q_tell(job, f"✅ Память освободилась — сессия «{job['label']}» открыта. Она в списке сессий.")
            except Exception as e:
                self._q_tell(job, f"Сессия «{job['label']}» не открылась: {e}")

    def _q_tell(self, job: dict, text: str):
        chats = [job["uid"]] if has_telegram(job.get("uid")) else list(self.cfg.owners)
        for chat in chats:
            try:
                self.pult.api("sendMessage", chat_id=chat, text=text)
            except (TelegramError, OSError) as e:
                print(f"память: сообщение {chat}: {e}", file=sys.stderr, flush=True)

    def open_in(self, path: str, profile: str = "", person: int | None = None, uid=None, resume: str = "",
                model: str = "", name: str = "", mcp_off: list | None = None, effort: str = "",
                guest: bool | dict = False, focus_rec: dict | None = None, mode: str = "") -> dict:
        chatmode.require(profile, mode)                  # агент без режимов — отказ, не молчание
        label = name or (os.path.basename(path) if path != self.pult.home else "home")
        return self.mem_gate(
            lambda: self._open_in(path, profile, person, uid, resume, model, name, mcp_off, effort,
                                  guest=guest, focus_rec=focus_rec, mode=mode),
            label, uid)

    def _verify_account(self, profile: str, st: dict, *, path: str, sid: str, home, uid, w: dict | None = None) -> None:
        """Запуск только под тем аккаунтом поставщика, что выбран в пространстве (``provider_accounts``): старый чат
        или чужой вход не подхватываются молча — остановка с указанием слоя и что переподключить."""
        provider_accounts.verify_launch(profile or "claude", st, path=path, sid=sid or "", home=home, w=w, uid=uid,
                                        owners=getattr(self.cfg, "owners", ()),
                                        is_client_space=bool(w and w.get("space")))

    def _default_profile(self, uid=None, own: bool = False) -> str:
        """Поставщик по умолчанию для пустого профиля («Авто») по цепочке ``fallback_chain`` владельца; ``own`` — чат
        самого владельца (``lab.Lab.mine``: сначала подписки)."""
        cs = self.countries(uid) if uid is not None else self.cfg.region
        return fallback.default_profile(self.lab.mine(self.pult.state(), own), cs)

    def _handoff_gateway(self, path: str, sid: str, home, profile: str, focus_rids=()) -> str:
        """Передача журнала на шлюз не Anthropic без 422 и без дублей: копия создаётся только если в журнале есть
        служебные блоки Claude Code; если создана — старый sid помечается ``replaced_by``, название/закрепления/MCP/
        фокус переносятся на новый."""
        if not sid:
            return sid
        new_sid = transcripts.handoff_copy(path, sid, home, profile or "claude")   # формат нового поставщика
        if not new_sid or new_sid == sid:
            return sid
        self.chat_moved(path, sid, new_sid, focus_rids)
        return new_sid

    def _open_in(self, path: str, profile: str = "", person: int | None = None, uid=None, resume: str = "",
                 model: str = "", name: str = "", mcp_off: list | None = None, effort: str = "",
                 guest: bool | dict = False, focus_rec: dict | None = None, mode: str = "") -> dict:
        """Новое окно с Claude в папке — без правила «одно окно на папку»: у окна свой журнал (``--session-id`` и
        метка ``@gas_pult_sid``) или продолжение выбранного (``resume`` — ``--resume <id>``). ``model`` — модель только
        этого чата (``window_models``), как у «Модель» в меню."""
        if resume:                                       # два «Продолжить» сразу — одно окно, а не два на один чат
            with self.pult.switching({"sid": resume}) as cur:
                if cur and harness.is_agent(cur):
                    return {"id": cur["id"], "sid": resume, "existing": True}
                return self._launch_in(path, profile, person, uid, resume, model, name, mcp_off, effort, guest,
                                       focus_rec, mode)
        return self._launch_in(path, profile, person, uid, "", model, name, mcp_off, effort, guest, focus_rec, mode)

    def _launch_in(self, path, profile, person, uid, resume, model, name, mcp_off, effort, guest,
                   focus_rec=None, mode: str = "") -> dict:
        base = name or (os.path.basename(path) if path != self.pult.home else "home")
        if profile in harness.JOURNAL_ONLY:              # Pi, OpenCode, Hermes, Codex, Antigravity: своя команда
            h = harness.HARNESSES[profile]
            if person is not None and (no := gate.why(profile, person=person, state=self.pult.state())):
                raise ValueError(no)
            own_home = (person is not None and uid is not None and str(person) == str(uid)
                        and getattr(h, "PER_USER", False))
            self._verify_paid_launch(profile, uid, focus_rec=focus_rec, own_home=own_home)
            sid = (pi_journal.valid_sid(resume) or str(uuid.uuid4())) if profile == "pi" else resume   # у OC/Hermes id
            kw = self.agent_kw(h, person, guest=guest)          # Antigravity: свой вход, модель, усилие (agy_journal)
            mine = not (resume and getattr(h, "PER_USER", False)) or agy_journal.belongs(path, kw.get("home"), resume)
            if resume and not (mine and h.binary()) and (mine or (person is None and self.talks.known([resume]))):
                # нет программы или её журнала — чат открываем без неё; чужого участнику не открываем
                return self._open_idle(path, base, profile, person if kw.get("home") else None, uid, resume)
            if not mine:
                raise ValueError(f"разговор {h.title} не найден в этой папке — продолжить можно только его чаты")
            cmd = h.launch(sid, resume=bool(resume), path=path, **kw)       # + автопамять проекта папки
            wid = self.tmux.new_window(self.free_wname(base), path, cmd,
                                       mark=profile, by=str(person) if kw.get("home") else "", sid=sid)
            if not kw.get("home"):
                self.mark_by(wid, uid)
            return {"id": wid, "sid": sid}
        if resume and self.no_claude():
            return self._open_idle(path, base, profile or "claude", person, uid, resume)
        self.need_claude()
        chosen, asked = profile == "claude", bool(profile)      # сам выбрал подписку — запомним у разговора
        if not profile:
            kept = resume and fallback.pinned(self.pult.state(), resume)
            profile = "claude" if kept else self._default_profile(uid, person is None and not guest
                                                                  and self.is_owner(uid))
        own_home = person is not None and uid is not None and str(person) == str(uid)
        self._verify_paid_launch(profile, uid, focus_rec=focus_rec, own_home=own_home)
        home = self.pult.claude_dir(person) if person is not None else None
        st = self.pult.state()
        models.check_model(profile, model)
        self._verify_account(profile, st, path=path, sid=resume, home=home, uid=uid)
        cmd = models.command(self.cfg.claude, profile, st, home=home, path=path, model=model)
        if model:
            cmd += f" --model {shlex.quote(model)}"
        if not effort_ok(profile, model):
            effort = ""
        cmd += effort_flag(effort)                                   # усилие нового чата — сразу при запуске
        cmd += repos.flags(st, path)                                 # подключённые к папке репозитории (задача 43)
        sid = transcripts.valid_sid(resume) or str(uuid.uuid4())     # свой журнал окна: --session-id или --resume
        if mode:                                                     # режим чата — до сборки команды (env — по sid)
            self.projects.set_mode(sid, mode)
        if not resume:                                               # чей чат — по нему берутся личные сведения (PR2b)
            self.projects.set_owner(sid, uid)
        if mcp_off is not None:                                      # интеграции, выключенные для этого чата
            chatmcp.put(self.CHAT_MCP, sid, mcp_off)
        if isinstance(guest, dict) and guest.get("only") is not None:
            self.lab.seal(guest, sid)                                # тестовый профиль: без подключений владельца
            asked = not guest.get("picked")                          # «Авто» — не выбор человека
            chosen = profile == "claude"                             # после сна — тоже подписка, а не платная модель
        w = {"sid": sid, "path": path, "harness": harness.DEFAULT}
        if resume:
            go = self.go_on(w, home, profile, model)
            sid, cmd = go.sid, models.join(go.env, cmd, go.tail)
            go.carry()                                               # новая сессия — её контекст до запуска
        else:
            cmd = models.join(self.carry.env(sid), cmd, f"{self.carry.rights(sid, chat=sid)} --session-id {sid}")
        claude_trust.ensure(path, self.cfg.roots(), home)            # папка пульта — без вопроса «доверять?» (25.11)
        wid = self.tmux.new_window(self.free_wname(base), path, cmd,
                                   mark=profile or "claude", by=str(person) if home else "", sid=sid)
        if resume:
            go.join(effort if effort_flag(effort) else "")
        else:                                        # кто ведёт чат — записано у чата: окно закроют, выбор останется
            self.carry.lead(sid, profile, model, effort if effort_flag(effort) else "", own=asked)
        if chosen:
            self.pult.edit_state(lambda now: {"claude_pinned": fallback.pin(now, sid)})
        if not home:
            self.mark_by(wid, uid)
        # активное окно бота не трогаем — только явным выбором (#179)
        session_ops.keep_choice(self.pult, "", wid, model, effort if effort_flag(effort) else "")
        self.focus_adopt_new(path, wid, sid)        # проект клиента: новое окно — сразу и его ссылкам (владелец 25.11)
        return {"id": wid, "sid": sid}

    def _open_idle(self, path: str, base: str, mark: str, person: int | None, uid, sid: str) -> dict:
        """Окно чата без программы агента: её на сервере больше нет (удалили, поставщик исчез). Чат всё равно открываем
        — «остановленным»: переписка своя и видна целиком, а продолжит её тот, кого выберут в «Сменить модель»."""
        wid = self.tmux.new_window(self.free_wname(base), path, "true", mark=mark,
                                   by=str(person) if person is not None else "", sid=sid)
        if person is None:
            self.mark_by(wid, uid)
        self.focus_adopt_new(path, wid, sid)
        return {"id": wid, "sid": sid, "idle": True}

    def window_person(self, w: dict):
        """Чьё окно: Telegram ID участника (своя папка входа) или None — владелец. По отметке окна, а не по папке:
        папка пропала — окно всё равно его, вход Antigravity владельца ему не подставляем."""
        by = str(w.get("by") or "")
        owners = {int(x) for x in getattr(getattr(self, "cfg", None), "owners", None) or []}
        return int(by) if by.isdigit() and int(by) not in owners and int(by) > 0 else None

    def window_is_owner(self, w: dict) -> bool:
        """Окно именно владельца: без отметки или с ID владельца. Непонятная отметка (не число, отрицательный ID) — не
        владельца: ``window_person`` для неё тоже даёт None, но «полный доступ» такому окну не положен."""
        by = str(w.get("by") or "")
        owners = {int(x) for x in getattr(getattr(self, "cfg", None), "owners", None) or []}
        return not by or (by.isdigit() and int(by) in owners)

    def agent_kw(self, h, person=None, w: dict | None = None, guest: bool | dict = False) -> dict:
        """Параметры запуска агента со своим входом у каждого человека (``PER_USER``: Antigravity) — папка входа,
        модель, усилие и перенос MCP из настроек человека (``agy_journal.prefs``); ``full`` — «полный доступ»
        (``agy_full``): только у владельца и только у окна владельца — функция «включён ли сейчас» (``sync_mcp``
        спросит её под замком), у остальных False. ``w`` — окно: чьё оно. У остальных агентов — пусто."""
        if not getattr(h, "PER_USER", False):                # Codex: окну гостя — свой CODEX_HOME (guest_agents.py)
            out = guest_agents.kw(h.name, getattr(self, "focus", None), w, guest, getattr(self, "cfg", None))
            if h.name == "codex":                            # модель и усилие — явно: выбор чата → настройки → каталог
                lead = self.chat_choice(h, w)
                p = codex_journal.prefs(self.pult.state())
                out = {**out, "model": lead.get("model") or p["model"], "effort": lead.get("effort") or p["effort"]}
            return out
        if w is not None:
            person = self.window_person(w)
        if person is not None and (no := gate.why(h.name, person=person, state=self.pult.state())):
            raise ValueError(no)
        p = agy_journal.prefs(self.pult.state(), person)
        lead = self.chat_choice(h, w)                        # выбор этого чата важнее настроек человека
        p = {**p, "model": lead.get("model") or p["model"], "effort": lead.get("effort") or p["effort"]}
        home = self.pult.claude_dir(person) if person is not None else None
        p = agy_journal.explicit(p, agy_journal.models_cached(home).get("models") or [])
        own = person is None and not guest and not (w and w.get("focus")) and (w is None or self.window_is_owner(w))
        out = {"home": self.pult.claude_dir(person) if person is not None else None, "model": p["model"],
               "effort": p["effort"], "mcp": p["mcp"],
               "full": (lambda: agy_journal.full_allowed(self.pult.state())) if own else False}
        if person is None:                                   # участнику — его HOME; гостю по ссылке — гостевая
            out.update(guest_agents.kw(h.name, getattr(self, "focus", None), w, guest, getattr(self, "cfg", None)))
        return out

    def remember_agent_choice(self, name: str, chat: dict, model, effort, uid=None):
        """Выбор модели и (или) усилия открытого чата Codex / Antigravity — записать у чата (``lead``).

        Запуск возьмёт их явно (``agent_kw``): ``-m`` и ``model_reasoning_effort``, ``--model`` и ``--effort``.
        Меняются они только перезапуском с тем же разговором: в самой программе пульту их не сменить."""
        sid = str(chat.get("sid") or "")
        if name not in ("codex", "antigravity") or not sid or not (model or effort):
            return
        was = self.chat_choice(harness.HARNESSES[name], {"sid": sid})
        self.carry.lead(sid, name, str(model or was.get("model") or ""), None if effort is None else str(effort),
                        own=uid is not None)

    def chat_choice(self, h, w: dict | None) -> dict:
        """Модель и усилие, выбранные человеком для ЭТОГО чата у этого агента (``lead`` чата), иначе пусто."""
        sid = str((w or {}).get("sid") or "")
        lead = projects.lead_of(self.project_data(), sid) if sid and getattr(self, "projects", None) is not None else {}
        return lead if lead.get("profile") == h.name else {}

    CLAUDE_MISSING = ("В пространстве ещё не установлен Claude Code — сессия не запустится. Владелец пульта уже "
                      "знает; попробуйте через несколько минут.")

    def new_in_space(self, slug: str, name: str = "", effort: str = "", uid=None,
                     focus_rec: dict | None = None, profile: str = "", model: str = "", mode: str = "") -> dict:
        """Новая сессия в демо-пространстве: своя папка ``home/projects/<имя>`` (``space_sessions.create``) и окно
        ``tenants.new_window`` в ней — от пользователя пространства, с его CLAUDE_CONFIG_DIR и моделью (поставщик —
        открытый человеку ``uid``, ``space_profile``; отказ — до создания папки). Функция выключена (нет настройки) —
        понятный отказ."""
        if not tenants.enabled():
            raise ValueError("демо-пространство ещё не готово — владелец пульта включит его")
        pick, model = self.space_pick(slug, uid, profile, model)  # из профилей пространства
        prof = pick or (self.space_profile(slug, uid) if uid is not None else "")
        chatmode.require("antigravity" if prof == space_agy.MARK else prof, mode)
        self._verify_paid_launch(prof or self._space_profile(slug), uid, focus_rec=focus_rec, tenant_slug=slug)
        name = space_sessions.folder_name(name) if str(name or "").strip() else f"Сессия {time.strftime('%d.%m %H-%M')}"
        path = space_sessions.create(slug, name)
        if prof in ALT_AGENTS:                           # человеку открыт только Gemini (Antigravity) или Codex
            raw = ALT_AGENTS[prof].new_window(slug, path.name, str(path), model=model, effort=effort)
        else:
            flags = (effort_flag(effort).strip(), f"--model {shlex.quote(model)}" if model else "")
            args = " ".join(x for x in flags if x)
            sid = str(uuid.uuid4())                      # свой журнал и метка — как у владельца (open_session)
            if mode:                                     # режим чата — до запуска: tenants.command читает его по sid
                self.projects.set_mode(sid, mode)
            self.projects.set_owner(sid, uid)            # чей чат — по нему берутся личные сведения (PR2b)
            args = f"{args} --session-id {sid}".strip()
            raw = tenants.new_window(slug, path.name, str(path), args=args, sid=sid,
                                     **({"profile": prof} if prof else {}))
        self.space_claude_check(slug, raw)
        return {"id": spaces.wid_of(slug, raw), "name": path.name, "folder": path.name}

    def space_claude_check(self, slug: str, raw: str, wait: float = 2.0):
        """Claude Code в пространстве не установлен — окно с «command not found»: закрыть и сказать понятно
        (диагноз lexx 19.11: сессии «создавались», а в окне была пустая оболочка)."""
        time.sleep(wait)
        try:
            tm = tenants.tmux_of(slug)
            text = "\n".join(tm.screen(raw, 10))
        except (RuntimeError, OSError):
            return
        if "claude: command not found" in text or "claude: not found" in text:
            try:
                tm.run("kill-window", "-t", raw)
            except (RuntimeError, OSError):
                pass
            print(f"пространство {slug}: claude не установлен (docs/TENANTS.md, шаг 4)", file=sys.stderr, flush=True)
            raise ValueError(self.CLAUDE_MISSING)

    # ---------- окна сессий: новая папка, оживить, интеграции чата, перезапуск, закрыть, файлы ----------
    def new_folder(self, name: str, profile: str = "", person: int | None = None, uid=None,
                   focus_rec: dict | None = None) -> dict:
        """«Новая папка» в панели — как 📁 в боте: папка в первом корне проектов, ``git init``, сессия в ней.
        Проверки страны/поставщика и Claude — до создания папки, чтобы не оставлять пустых."""
        eff = profile or self._default_profile(uid)
        own_home = person is not None and uid is not None and str(person) == str(uid)
        self._verify_paid_launch(eff, uid, focus_rec=focus_rec, own_home=own_home)
        if uid is not None:
            self.check(profile, uid)
        self.need_claude()
        try:
            path = self.pult.make_folder(name.strip().lower())
        except FileExistsError:                         # занято — не ошибка: предложим открыть существующую
            p = str(self.pult.module_root() / name.strip().lower())
            dirs, w = self.pult.projects(), self.pult.project_window(p)
            return {"exists": True, "folder": name.strip().lower(), "path": self.pult.short(p),
                    "i": dirs.index(p) if p in dirs else None, "open": w["id"] if w else None}
        out = self.new(self.pult.projects().index(str(path)), profile, person, uid, focus_rec=focus_rec)
        return {**out, "path": self.pult.short(str(path)), "folder": path.name}

    def _project_profile(self, path: str) -> str:
        """Поставщик по умолчанию из настроек проекта (``projects.json``), если задан и известен; иначе «»."""
        if not hasattr(self, "project_data") or not hasattr(self, "projects"):
            return ""
        pd = self.project_data()
        pid = self.projects.of_path(pd, path) or ""
        prof = str((pd.get("projects") or {}).get(pid, {}).get("profile") or "")
        return prof if prof in models.BY_ID else ""

    def revive(self, wid: str, uid=None, focus_rec: dict | None = None) -> dict:
        """Остановленная сессия: Claude заново в том же окне, у того же поставщика (или по профилю проекта), с
        продолжением разговора. Спящая (claude-sleep) — просто будим: человек её открыл (владелец 18.11)."""
        w = self.tmux.window(wid)
        if w and w.get("sleep"):
            self.tmux.wake_open(wid)
            return {"id": wid, "woke": True}
        if not w or not w.get("stopped"):
            raise ValueError("сессия не остановлена — перезапускать нечего")
        with self.pult.switching(w) as cur:
            if cur and not cur.get("stopped"):           # пока ждали, чат уже подняли
                return {"id": cur["id"], "existing": True}
            if not cur:
                raise LookupError("окна уже нет — обновите список")
            return self._revive(cur, uid, focus_rec)

    def _revive(self, w: dict, uid=None, focus_rec: dict | None = None) -> dict:
        wid = w["id"]
        if w.get("space"):                              # окно пространства — его команда: свой PATH, профиль, ключ
            t = tenants.load(w["space"])
            if not t:
                raise ValueError("пространства уже нет")
            profile, notice = w["mark"] or "claude", ""
            if profile in ALT_AGENTS and self.space_profile(w["space"], uid, want=profile) == profile:
                # окно Gemini (Antigravity) или Codex — тот же разговор, если поставщик ещё есть и открыт
                self.tmux.respawn(wid, w["path"], ALT_AGENTS[profile].command(w["space"], w["path"],
                                                                              sid=w.get("sid") or ""), mark=profile)
                return {"id": wid}
            have, kw = tenants.have_profiles(w["space"]), {}
            if self.person_closed(uid) if uid is not None else False:   # «Поставщики» человека — только открытое
                prof = self.space_profile(w["space"], uid, want=profile if profile in models.BY_ID else "")
                profile, kw = prof or t.get("profile") or profile, ({"profile": prof} if prof else {})
            elif have is not None:                       # файла профиля нет — запасной профиль или понятная ошибка
                want = profile if profile in models.BY_ID or (profile == "claude" and tenants.claude_ready(t)) else ""
                profile, notice = tenants.usable_profile(t, want, have)
                kw = {"profile": profile}
            self._verify_paid_launch(profile, uid, focus_rec=focus_rec, window_profile=w.get("mark") or "",
                                     tenant_slug=w["space"])
            cmd = (tenants.with_mode(tenants.with_notice(tenants.command(t, **kw), notice),
                                     transcripts.valid_sid(w.get("sid")))
                   + repos.flags(self.pult.state(), w["path"]))
            sid, again = transcripts.valid_sid(w.get("sid")), cmd + " --continue"
            if sid and any(x["id"] != wid and x.get("path") == w["path"] for x in self.tmux.windows()):
                # в папке есть другой чат — «последний разговор папки» мог быть его; своего ещё нет — начинаем его же
                again = f"{cmd} --resume {sid} || {{ {cmd} --session-id {sid}; }}"
            self.tmux.respawn(wid, w["path"], again, mark=profile)
            return {"id": wid}
        if w.get("mark") in harness.JOURNAL_ONLY:        # окно Pi/OpenCode/Hermes/Codex/Antigravity — тот же разговор
            self._verify_paid_launch(w["mark"], uid, focus_rec=focus_rec, window_profile=w["mark"])
            if uid is not None:
                self.check(w["mark"], uid)
            h = harness.HARNESSES[w["mark"]]
            self.busy_sid(w.get("sid"), wid)                 # тот же разговор уже идёт рядом
            cmd = h.launch(w.get("sid") or "", resume=True, path=w["path"], **self.agent_kw(h, w=w))
            self.tmux.respawn(wid, w["path"], cmd, mark=w["mark"])
            return {"id": wid}
        st = self.pult.state()
        lead = projects.lead_of(self.project_data(), str(w.get("sid") or ""))
        mine = lead["profile"] if lead.get("own") and lead.get("profile") in models.BY_ID else ""
        # поставщик: кого человек выбрал в этом чате → проект (решение 14.12) → метка окна
        proj_profile = mine or self._project_profile(w["path"])
        profile = proj_profile or (w["mark"] if w["mark"] in models.BY_ID else "claude")
        if not proj_profile and profile == "claude":
            his = self.lab.own(w, self.cfg.owners, self.focus)               # чат владельца — сначала подписки
            if fallback.moves_claude(self.lab.mine(st, his), w.get("sid")):
                profile = self._default_profile(uid, his) or profile
        if uid is not None:
            self.check(profile, uid)
        if gone := self.no_claude():                     # нет программы — сперва выход («Сменить модель»)
            raise ValueError(gone)
        self._verify_paid_launch(profile, uid, focus_rec=focus_rec, own_home=self.pult.home_of(w) is not None,
                                 window_profile=w.get("profile") or w.get("mark") or "")
        home = self.pult.home_of(w)
        self._verify_account(profile, st, path=w["path"], sid=str(w.get("sid") or ""), home=home, uid=uid, w=w)
        own, level = self.own_choice({**w, "profile": profile}, st)
        own = models.safe_model(profile, own)
        cmd = models.command(self.cfg.claude, profile, st, home=home, path=w["path"], model=own)  # нет ключа
        cmd += repos.flags(st, w["path"])                                    # подключённые репозитории (задача 43)
        cmd += f" --model {shlex.quote(own)}" if own else ""
        if effort_ok(profile, own):
            cmd += effort_flag(level)                    # и усилие
        self.busy_sid(w.get("sid"), wid)                                     # тот же разговор уже идёт рядом
        # @gas_pult_by и @gas_pult_sid окна остаются: свой журнал — тот же разговор (--resume), иначе --continue
        go = self.go_on(w, home, profile, own)
        go.carry(uid=uid)
        if go.sid and go.sid != w.get("sid"):
            self.tmux.respawn(wid, w["path"], models.join(go.env, cmd, go.tail), mark=profile, sid=go.sid)
        else:
            self.tmux.respawn(wid, w["path"], models.join(go.env, cmd, go.tail), mark=profile)
        go.join()
        return {"id": wid}

    @property
    def CHAT_MCP(self) -> Path:
        return self.cfg.data / "chat-mcp.json"

    def chat_mcp(self, w: dict, off, uid=None) -> dict:
        """Сменить набор интеграций посреди чата: только Claude Code; разговор продолжается (--resume)."""
        if harness.of(w).name != "claude":
            raise ValueError("интеграции на чат — только у Claude Code; у этого агента — в его настройках")
        if not transcripts.valid_sid(w.get("sid")):
            raise ValueError("у чата ещё нет разговора — напишите первое сообщение")
        chatmcp.put(self.CHAT_MCP, w["sid"], off)
        return {**self.restart(w, w.get("profile") or w.get("mark") or "claude", True, uid), "off": chatmcp.get(
            self.CHAT_MCP, w["sid"])}

    def chat_mode(self, w: dict, mode, uid=None) -> dict:
        """Режим чата (``chatmode``): память, инструкции, подключения. Запоминается у чата и вступает в силу при
        перезапуске окна — разговор продолжается (``--resume``). Только Claude Code; ничего не стирается."""
        mode = chatmode.check(mode)
        if harness.of(w).name != "claude":
            raise ValueError(chatmode.UNSUPPORTED)
        sid = transcripts.valid_sid(w.get("sid"))
        if not sid:
            raise ValueError("у чата ещё нет разговора — напишите первое сообщение")
        self.projects.set_mode(sid, mode)
        return {**self.restart(w, w.get("profile") or w.get("mark") or "claude", True, uid), "mode": mode,
                "label": chatmode.LABEL[mode], "about": chatmode.ABOUT[mode]}

    def free_wname(self, base: str) -> str:
        """Имя нового окна ``<папка>-ЧЧММ``; занято (два окна за минуту) — ``-2``, ``-3``…: штаб и люди зовут окна
        по имени (``tmux send-keys -t main:<имя>``), два одинаковых имени — письмо уходит не туда (22.11)."""
        name = f"{base}-{time.strftime('%H%M')}"
        try:
            taken = {w.get("name") for w in self.tmux.windows()}
        except (OSError, AttributeError):                  # нет tmux; у подделок в тестах нет windows()
            return name
        n, out = 2, name
        while out in taken:
            out, n = f"{name}-{n}", n + 1
        return out

    def _deliver_handoff(self, wid: str, text: str, src: str = "handoff"):
        """Текст в только что открытое окно (``Pult.say_when_ready``) — в фоне; не вышло — в журнал."""
        def run():
            if err := self.pult.say_when_ready(wid, text, src):
                self.events.event("send_error", "", w=wid, err=f"{src}: {err}")
        threading.Thread(target=run, daemon=True).start()

    # ---------- перезапуск окна не обрывает разговор молча (жучок 2026-12-14-115920-e040c8) ----------
    CONTINUE_TURN = session_ops.CONTINUE_TURN

    def _handoff_cross(self, w: dict, profile: str, *, keep: bool = True, uid=None, model: str | None = None,
                       effort: str | None = None, path: str = "", wname: str = "", closed=None,
                       force: bool = False, focus_rec: dict | None = None) -> dict:
        """Смена исполнителя в активном чате (Claude ↔ Codex ↔ Antigravity ↔ Pi/OpenCode/Hermes).

        Исходный журнал старого исполнителя сохраняется в истории проекта. Если ``keep=True``, последняя переписка
        очищается от секретов и кладётся в приватный файл ``handoff/*.md`` для нового исполнителя."""
        chat = self.pult.as_chat(w)                      # чей разговор продолжаем: агент окна мог не успеть начать свой
        src_h = harness.of(chat)
        dst_is_agent = profile in harness.JOURNAL_ONLY
        self._verify_paid_launch(profile or "claude", uid, focus_rec=focus_rec,
                                 own_home=self.pult.home_of(w) is not None,
                                 window_profile=w.get("profile") or w.get("mark") or "")
        if uid is not None:
            self.check(profile or "claude", uid)
        target_path = path or w["path"]
        home = self.pult.home_of(w)
        st = self.pult.state()
        old_sid = str(chat.get("sid") or "")
        src_title, hprompt, plan, h_dst = src_h.title or src_h.name, "", None, harness.HARNESSES.get(profile)
        if dst_is_agent:
            new_sid = str(uuid.uuid4()) if profile == "pi" else ""
            kw = self.agent_kw(h_dst, w=w)
            effort_used = ""
            if profile == "antigravity" and effort and effort != "auto":
                kw["effort"] = effort
                effort_used = effort
            cmd = h_dst.launch(new_sid, resume=False, path=target_path, **kw)
            dst_mark = profile
            model_used = ""
        else:
            models.check_model(profile, model or "")
            model_used = model or ""
            effort_used = effort or ""
            cmd = models.command(self.cfg.claude, profile, st, home=home, path=target_path, model=model_used)
            if gone := self.no_claude():                 # до закрытия окна: чат остаётся, как был
                raise ValueError(gone)
            cmd += repos.flags(st, target_path)
            cmd += f" --model {shlex.quote(model_used)}" if model_used else ""
            if not effort_ok(profile, model_used):
                effort_used = ""
            cmd += effort_flag(effort_used)
            if keep:                                     # контекст чата — добавкой к системной инструкции, без хода
                plan = self.carry.from_agent(old_sid, home, profile, st)
            new_sid = plan.sid if plan else str(uuid.uuid4())
            self.lab.seal(self.lab.of_window(self.focus, w), new_sid)
            chat_id = projects.chat_id_of(self.project_data(), old_sid) if plan else ""
            tail = self.carry.rights(old_sid, new_sid, chat_id)
            cmd = models.join("", cmd, tail + (plan.flags() if plan else f" --session-id {new_sid}"))
            dst_mark = profile or "claude"

        interrupted, draft = self.pult.left_open(w, keep)
        self.leave(w, force)
        d, hfile, rep = self.project_data(), None, {}    # прежнее окно закрыто: журнал дописан
        if plan:
            rep = self.carry.write(plan, d, chat, home, profile=profile or "claude", model=model_used, state=st,
                                   interrupted=interrupted, by=str(uid or ""))
            hfile = plan.file if rep.get("messages") else self.plain_context(
                chat, home, src_title, rep, not models.google_blocked(profile or "claude", st), plan.file)
        elif keep:
            google = self.agent_sees_google(profile, kw, w)
            hfile, rep = self.carry.for_agent(d, chat, home, profile, state=st, interrupted=interrupted,
                                              by=str(uid or ""), google_ok=google)
            hfile = hfile or self.plain_context(chat, home, src_title, rep, google,
                                                self.carry.file(f"agent-{uuid.uuid4()}"))
            hprompt = chat_handoff.prompt(hfile, from_title=src_title, answer=interrupted) if hfile else ""
        failed = ""
        if closed:
            try:
                closed()
            except (OSError, ValueError, LookupError) as e:
                failed, target_path, wname = str(e) or "не вышло", w["path"], ""

        by_val = w.get("by", "") if (home or dst_is_agent) else ""
        wid = self.pult.open_next(draft, wname or w["name"], target_path, cmd, mark=dst_mark, by=str(by_val or ""),
                                  sid=new_sid)
        if keep and old_sid and new_sid:                 # тот же чат: номер, название, закрепления, ссылка
            self.chat_moved(target_path, old_sid, new_sid, str(w.get("focus") or "").split())
        elif keep and old_sid:                           # id сессии агент назовёт сам — свяжем, когда появится
            self.tmux.set_prev(wid, old_sid)
        if not by_val:
            self.mark_by(wid, w.get("by") or uid)
        if w.get("focus"):
            with contextlib.suppress(OSError, LookupError):
                self.tmux.set_focus(wid, str(w["focus"]))
        self.focus.move(w["id"], wid)
        getattr(self.pult, "note_moved", lambda *a: None)(w["id"], wid)
        if routes := getattr(self.pult, "routes", None):
            routes.moved(w["id"], wid)
        session_ops.keep_choice(self.pult, w["id"], wid, model_used, effort_used if effort_flag(effort_used) else "")
        self.carry.lead(new_sid or (old_sid if keep else ""), dst_mark, model_used, effort_used, own=uid is not None)
        if not dst_is_agent and interrupted and not rep.get("error"):     # ответ прервали сменой — закончит сама
            hprompt = self.CONTINUE_TURN
        if hprompt:
            self._deliver_handoff(wid, hprompt, "handoff" if dst_is_agent else "switch")
        warn = WARN if rep.get("error") and not hfile else \
            self.carry.off_warning(old_sid, h_dst.title) if dst_is_agent else ""
        return {"id": wid, **({"continued": True} if interrupted and hprompt else {}),
                **({"model": model_used} if model_used else {}),
                **({"handoff": True} if hfile else {}), **({"failed": failed} if failed else {}),
                **({"draft": draft} if draft else {}), **({"warn": warn} if warn else {})}

    def restart(self, w: dict, profile: str, keep: bool = True, uid=None, model: str | None = None,
                closed=None, **kw) -> dict:
        """Сменить модель, поставщика или агента (``_restart``) — под замком чата (``Pult.switching``). Чат за это время
        переключили в другом месте — продолжаем с его нынешнего окна; там уже то, что просили, — просто отдаём его.
        Чат закрыли — открываем заново с выбранной моделью."""
        with self.pult.switching(w) as now:
            if now and now["id"] != w["id"]:
                if closed:                               # перенос в другой проект готовили для прежнего окна
                    raise ValueError("этот чат только что продолжили в другом окне — повторите перенос")
                if keep and self.runs_already(now, profile, model):
                    return {"id": now["id"], "existing": True}
            return self._restart(now or w, profile, keep, uid, model, closed=closed, **kw)

    def runs_already(self, w: dict, profile: str, model: str | None) -> bool:
        """Окно уже ведёт тот, кого выбрал человек (два касания подряд, два устройства)."""
        own = (self.pult.state().get("window_models") or {}).get(w["id"], "")
        return profile in (w.get("profile") or "", w.get("mark") or "") and (model or "") == own

    def _restart(self, w: dict, profile: str, keep: bool = True, uid=None, model: str | None = None,
                 effort: str | None = None, path: str = "", wname: str = "", closed=None,
                 handoff: bool = False, force: bool = False, focus_rec: dict | None = None) -> dict:
        """Сменить поставщика: штатно закрыть окно и открыть в той же папке с другим профилем.

        ``keep`` — продолжить тот же разговор (``claude --continue`` или перенос контекста между исполнителями через
        ``handoff.py``); иначе — чистый лист. Одно окно на проект, поэтому «последний разговор папки» — именно этот.
        ``path`` и ``wname`` — открыть в другой папке под другим именем окна («Перенести в проект…», chat_move.py);
        ``closed()`` — вызывается после закрытия окна и до запуска нового (перенос журнала: Claude уже вышел).
        ``handoff=True`` разрешает сменить исполнителя из окна ``JOURNAL_ONLY`` (Pi/Codex/Antigravity/OpenCode/Hermes).
        """
        running = w.get("mark") if w.get("mark") in harness.JOURNAL_ONLY else harness.of(w).name
        chat = self.pult.as_chat(w) if keep else w       # агент окна ещё ничего не начал — продолжаем прежний разговор
        name = running if chat is w else harness.of(chat).name
        if name in harness.JOURNAL_ONLY:               # Pi/OpenCode/Hermes/Codex/Antigravity
            if (handoff or chat is not w) and profile and profile != name:
                return self._handoff_cross(w, profile, keep=keep, uid=uid, model=model, effort=effort,
                                           path=path, wname=wname, closed=closed, force=force, focus_rec=focus_rec)
            h = harness.HARNESSES[name]
            if profile not in ("", name, "claude") and profile != (w.get("profile") or ""):
                raise ValueError(f"в окне {h.title} модель меняется в самой программе: /model")
            self._verify_paid_launch(name, uid, focus_rec=focus_rec, window_profile=name)
            if uid is not None:
                self.check(name, uid)
            sid = (chat.get("sid") or "") if keep else (str(uuid.uuid4()) if name == "pi" else "")
            self.remember_agent_choice(name, chat, model, effort, uid)   # модель и усилие этого чата — до запуска
            kw = self.agent_kw(h, w={**w, "sid": sid} if sid else w)
            cmd = h.launch(sid, resume=keep, path=w["path"], **kw)
            interrupted, draft = self.pult.left_open(w, keep)
            self.leave(w, force)
            wid = self.pult.open_next(draft, w["name"], w["path"], cmd, mark=name, by=str(w.get("by") or ""), sid=sid)
            if not w.get("by"):
                self.mark_by(wid, uid)
            if w.get("focus"):
                with contextlib.suppress(OSError, LookupError):
                    self.tmux.set_focus(wid, str(w["focus"]))
            self.focus.move(w["id"], wid)
            getattr(self.pult, "note_moved", lambda *a: None)(w["id"], wid)
            if routes := getattr(self.pult, "routes", None):
                routes.moved(w["id"], wid)
            if interrupted:
                self._deliver_handoff(wid, self.CONTINUE_TURN, "switch")
            return {"id": wid, **({"continued": True} if interrupted else {}), **({"draft": draft} if draft else {})}
        if profile in harness.JOURNAL_ONLY:            # Claude Code → Codex / Antigravity / Pi / OpenCode / Hermes
            return self._handoff_cross(w, profile, keep=keep, uid=uid, model=model, effort=effort,
                                       path=path, wname=wname, closed=closed, force=force, focus_rec=focus_rec)
        self._verify_paid_launch(profile or "claude", uid, focus_rec=focus_rec,
                                 own_home=self.pult.home_of(w) is not None,
                                 window_profile=w.get("profile") or w.get("mark") or "")
        if uid is not None:
            self.check(profile, uid)                                          # не для страны — до закрытия
        path = path or w["path"]
        home = self.pult.home_of(w)                    # папка того, кто открыл окно, а не того, кто нажал
        st = self.pult.state()
        models.check_model(profile, model or "")
        own, level = self.own_choice(chat, st)
        same = profile == (chat.get("profile") or chat.get("mark") or "claude")
        picked = True if uid is not None and (model is not None or not same) else None    # выбрал человек сам
        if effort is None:                              # усилие этого чата — прежнее (у того же поставщика)
            effort = level if same else ""
        if model is None:                               # смена поставщика: модель этого чата — его по умолчанию;
            model = models.safe_model(profile, own) if same else ""
        # другой аккаунт, чем выбран в пространстве, и нет ключа — ошибка здесь, до закрытия окна
        self._verify_account(profile, st, path=path, sid=str(chat.get("sid") or "") if keep else "", home=home,
                             uid=uid, w=w)
        try:
            if profile not in ("", "claude") and profile in balance.marked(st):
                raise ValueError(f"у поставщика {models.BY_ID[profile]['title']} закончился баланс")
            cmd = models.command(self.cfg.claude, profile, st, home=home, path=path, model=model)
        except ValueError as e:                          # причина и что доступно вместо, без тихой подмены на Claude
            alts = models.available_alternatives(st, countries=self.countries(uid) if uid is not None else None,
                                                 exclude=profile)
            raise ValueError(f"{e}. {models.format_alternatives(alts)}") from None
        if gone := self.no_claude():                     # и нет программы — тоже до закрытия: чат остаётся, как был
            raise ValueError(gone)
        cmd += repos.flags(st, path)                     # подключённые репозитории — снова в сессии (задача 43)
        cmd += f" --model {shlex.quote(model)}" if model else ""
        if not effort_ok(profile, model):               # Haiku и чужие поставщики — без усилия, и не запоминаем
            effort = ""
        cmd += effort_flag(effort)
        sid = transcripts.valid_sid(chat.get("sid"))
        go = None
        if keep:                                        # свой журнал окна — тот же разговор (--resume), иначе последний
            self.busy_sid(chat.get("sid"), w["id"])     # метка окна могла указывать на чужой живой разговор
            go = self.go_on(chat, home, profile, model)    # другой поставщик или аккаунт — новая сессия того же чата
            sid = go.sid
            cmd = models.join(go.env, cmd, go.tail)
        else:                                           # чистый лист — новый журнал со своей меткой
            sid = str(uuid.uuid4())
            cmd = models.join("", cmd, f"{self.carry.rights(str(w.get('sid') or ''), sid)} --session-id {sid}")
        interrupted, draft = self.pult.left_open(w, keep)
        self.leave(w, force)
        failed = ""
        if closed:
            try:
                closed()
            except (OSError, ValueError, LookupError) as e:   # перенос не удался — чат снова там, где был
                if fl := repos.flags(st, path):
                    cmd = cmd.replace(fl, repos.flags(st, w["path"]))
                failed, path, wname = str(e) or "не вышло", w["path"], ""
        rep = go.carry(uid=uid, interrupted=interrupted) if go else {}   # прежнее окно закрыто — журнал дописан
        interrupted = interrupted and not rep.get("error")     # прежней части нет — «закончи ответ» просить не о чем
        wid = self.pult.open_next(draft, wname or w["name"], path, cmd, mark=profile or "claude",
                                  by=w.get("by", "") if home else "", sid=sid)
        if go:
            go.join(effort if effort_flag(effort) else "", picked)
        else:
            self.carry.lead(sid, profile, model, effort if effort_flag(effort) else "", picked)
        if not home:                                    # окно владельца: метка прежняя, иначе — кто нажал
            self.mark_by(wid, w.get("by") or uid)
        if w.get("focus"):
            with contextlib.suppress(OSError, LookupError):
                self.tmux.set_focus(wid, str(w["focus"]))
        self.focus.move(w["id"], wid)                   # фокус-ссылка — за той же сессией в новом окне
        if profile == "claude":                         # выбор человека: после сна и перезагрузки — тоже подписка
            self.pult.edit_state(lambda now: {"claude_pinned": fallback.pin(now, sid)})
        getattr(self.pult, "note_moved", lambda *a: None)(w["id"], wid)
        if routes := getattr(self.pult, "routes", None):    # ответы в Telegram на старые сообщения — в новое окно
            routes.moved(w["id"], wid)
        # выбор — только этого чата: «Продолжить» и перезапуск — с ним
        session_ops.keep_choice(self.pult, w["id"], wid, model, effort if effort_flag(effort) else "")
        if interrupted:
            self._deliver_handoff(wid, self.CONTINUE_TURN, "switch")
        return {"id": wid, **({"model": model} if model else {}), **({"failed": failed} if failed else {}),
                **({"continued": True} if interrupted else {}), **({"draft": draft} if draft else {}),
                **({"warn": WARN} if rep.get("error") else {})}

    def leave(self, w: dict, force: bool = False):
        """Закрыть окно перед сменой модели (``Pult.leave``). Фоновые задачи останавливает только человек: без ``force``
        — ``NeedForce``, панель спросит и повторит."""
        if w.get("stopped") or w.get("sleep"):
            if (r := self.close(w)) != "закрыто":
                raise ValueError(r)
            return
        if self.pult.leave(w, force) == "background":
            raise NeedForce(session_ops.BACKGROUND)
        self.forget_window(w["id"])

    def close(self, w: dict) -> str:
        return self.close_ex(w)["result"]

    def close_ex(self, w: dict, force: bool = False) -> dict:
        """Завершить сессию: текст итога и неотправленный черновик из поля ввода (если был) — панель его покажет.
        ``code`` — «background» (фоновые задачи) или «busy» (Claude не вышел): панель предложит «Закрыть
        принудительно» (``force``) — окно закрывается, фоновые задачи останавливаются, переписка остаётся в журнале."""
        if w.get("stopped"):                            # остановленная: Claude уже вышел — окно с оболочкой закрыть
            self.tmux.kill(w["id"])
            self.forget_window(w["id"])
            return {"result": "закрыто", "draft": ""}
        r = self.pult.quit_ex(w)
        if r["result"] in ("background", "busy") and force:
            if self.tmux.window(w["id"]):
                self.tmux.kill(w["id"])
            self.forget_window(w["id"])
            return {"result": "закрыто", "draft": r["draft"], "forced": True}
        if r["result"] not in ("background", "busy"):
            self.forget_window(w["id"])
        text = {"background": "не закрыл: у сессии есть фоновые задачи — их можно остановить, закрыв принудительно",
                "busy": "Claude не вышел за 20 с (возможно, занят) — можно закрыть принудительно"}.get(r["result"],
                                                                                                    "закрыто")
        return {"result": text, "draft": r["draft"], **({"code": r["result"]} if text != "закрыто" else {})}

    def forget_window(self, wid: str):
        """Окно закрыто — его модель и усилие из состояния прочь: id окон tmux после перезапуска сервера начинаются
        заново, и новое окно не должно подхватить чужой выбор (слепая проверка #323)."""
        self.pult.edit_state(lambda st: {k: {i: v for i, v in (st.get(k) or {}).items() if i != wid}
                                         for k in ("window_models", "window_efforts") if wid in (st.get(k) or {})})

    def clear_stopped(self) -> dict:
        """«Убрать все остановленные»: закрыть окна сессий пульта, где Claude уже вышел (осталась оболочка).
        Журналы не трогаем — разговоры остаются в «Завершённых» проекта. Окна пространств — не наши."""
        gone = []
        for w in self.tmux.windows():
            if w.get("stopped") and not w.get("space"):
                self.tmux.kill(w["id"])
                self.focus.end_window(w["id"])
                self.forget_window(w["id"])
                gone.append(w["name"])
        return {"closed": len(gone), "names": gone}

    MEDIA: ClassVar[dict] = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
                             ".gif": "image/gif", ".heic": "image/heic"}

    MEDIA_MAX = 25 * 1024 * 1024

    DOCS: ClassVar[dict] = {
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".doc": "application/msword",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xls": "application/vnd.ms-excel",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".ppt": "application/vnd.ms-powerpoint",
        ".csv": "text/csv; charset=utf-8",
        ".txt": "text/plain; charset=utf-8",
        ".md": "text/markdown; charset=utf-8",
        ".rtf": "application/rtf",
        ".zip": "application/zip",
        ".html": "text/html; charset=utf-8",
    }
    DOC_MAX = 50 * 1024 * 1024
    DOC_SKIP: ClassVar[frozenset] = frozenset({".git", "node_modules", ".venv", "venv", "__pycache__", ".cache"})

    @classmethod
    def _doc_secret(cls, rel: Path) -> bool:
        if any(part.startswith(".") for part in rel.parts):
            return True
        return bool(safecmd.SECRET_PATH.search(rel.as_posix()))

    def _find_doc(self, raw: str, roots: list[str]) -> tuple[str, str]:
        """Возвращает ``(realpath, matched_root)`` внутри ``roots`` без выхода по ``..`` и симлинкам."""
        p = str(raw or "").strip()
        if not p or "\x00" in p or not roots:
            raise LookupError("файл не найден")
        norm_roots = [os.path.realpath(r) for r in dict.fromkeys(roots) if r and os.path.isdir(r)]
        if not norm_roots:
            raise LookupError("файл не найден")

        def inside(cand: str) -> tuple[str, str] | None:
            real = os.path.realpath(cand)
            for r in norm_roots:
                if real.startswith(r + os.sep) and os.path.isfile(real):
                    return real, r
            return None

        if p.startswith(("/", "~")):
            hit = inside(os.path.expanduser(p))
            if hit:
                return hit
            raise LookupError("файл не найден")
        if "/" in p or "\\" in p:
            rel_clean = p.replace("\\", "/").lstrip("/")
            for r in norm_roots:
                if hit := inside(os.path.join(r, rel_clean)):
                    return hit
            raise LookupError("файл не найден")
        # Только имя файла (напр. «2026-12-08-Лента_презентация_новый_порядок.pdf»): ищем в папке проекта до глубины 3.
        matches: list[tuple[float, str, str]] = []
        for r in norm_roots:
            direct = os.path.join(r, p)
            if hit := inside(direct):
                with contextlib.suppress(OSError):
                    matches.append((os.path.getmtime(hit[0]), hit[0], hit[1]))
            base_depth = r.rstrip(os.sep).count(os.sep)
            for cur_dir, dirs, files in os.walk(r, followlinks=False):
                depth = cur_dir.rstrip(os.sep).count(os.sep) - base_depth
                if depth >= 3:
                    dirs[:] = []
                else:
                    dirs[:] = [d for d in dirs if not d.startswith(".") and d not in self.DOC_SKIP]
                if p in files and (hit := inside(os.path.join(cur_dir, p))):
                    with contextlib.suppress(OSError):
                        matches.append((os.path.getmtime(hit[0]), hit[0], hit[1]))
        if not matches:
            raise LookupError("файл не найден")
        matches.sort(key=lambda x: x[0], reverse=True)
        return matches[0][1], matches[0][2]

    def project_file(self, path: str, w: str = "", roots: list[str] | None = None, check: bool = False):
        """Безопасное скачивание документа из папки проекта/сессии (PDF, Office, архивы, текст).

        По фокус-ссылке ``roots`` — только ``focus_roots(rec)``. Скрытые файлы/папки, секреты и пути вне корней
        запрещены (``realpath``). Всегда ``Content-Disposition: attachment`` + ``nosniff`` + ``sandbox``."""
        if roots is None:
            roots = []
            if w and (win := self.tmux.window(w)) and win.get("path"):
                roots.append(os.path.realpath(os.path.expanduser(win["path"])))
                if (d := self.cfg.drive_folder(win["path"])) is not None:
                    roots.append(os.path.realpath(d))
            roots.append(os.path.realpath(self.cfg.data / "inbox"))
            if (d := drive_inbox.drive_root(self.cfg.drive_root)) is not None:
                roots.append(os.path.realpath(d))
        real, root = self._find_doc(path, roots)
        rel = Path(real).relative_to(Path(root))
        if self._doc_secret(rel):
            raise LookupError("файл не найден")
        ctype = self.DOCS.get(os.path.splitext(real)[1].lower())
        if not ctype:
            raise ValueError("этот тип файла недоступен для скачивания")
        try:
            st = os.stat(real)
            if st.st_size > self.DOC_MAX:
                raise ValueError("файл больше 50 МБ")
            name = os.path.basename(real)
            if check:
                return {"ok": True, "name": name, "size": st.st_size}
            data = Path(real).read_bytes()
        except OSError:
            raise LookupError("файл не найден") from None
        ascii_name = re.sub(r"[^A-Za-z0-9._\- ]+", "_", name).strip() or "file"
        quoted = urllib.parse.quote(name, safe="")
        hdrs = {
            "Content-Disposition": f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quoted}',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, max-age=300",
        }
        return (ctype, data, hdrs)

    def focus_roots(self, rec: dict) -> list[str]:
        """Откуда фокус-ссылке можно брать картинки ленты: папка её чата или проекта и папка этого проекта на Google
        Диске целиком (``~/drive/<проект>``, #217; не только «Входящие»). inbox пульта и остальной Диск — нет: там
        файлы других чатов владельца."""
        roots = []
        paths = [rec.get("path") or ""]
        if kids := self.focus_spawned(rec):              # окна, открытые агентом из чата ссылки, — и их папки
            paths += [w.get("path") or "" for w in self.tmux.windows() if w["id"] in kids]
        for p in dict.fromkeys(x for x in paths if x):
            roots.append(os.path.realpath(os.path.expanduser(p)))
            if (d := self.cfg.drive_folder(p)) is not None:
                roots.append(os.path.realpath(d))
        return roots

    def media(self, path: str, roots: list[str] | None = None) -> tuple:
        """Картинка для ленты: только из inbox пульта и папок Google Диска (``drive_root``) — туда кладутся файлы
        владельца (#217); ничего другого с сервера не отдаём (путь проверяем после realpath — без «..» и ссылок)."""
        if roots is None:
            roots = [os.path.realpath(self.cfg.data / "inbox")]
            if (d := drive_inbox.drive_root(self.cfg.drive_root)) is not None:
                roots.append(os.path.realpath(d))
        real = os.path.realpath(os.path.expanduser(path or ""))
        if not path or not any(real == r or real.startswith(r + os.sep) for r in roots):
            raise LookupError("файл не найден")
        ctype = self.MEDIA.get(os.path.splitext(real)[1].lower())
        if not ctype:
            raise ValueError("это не картинка")
        try:
            st = os.stat(real)
            if st.st_size > self.MEDIA_MAX:
                raise ValueError("картинка больше 25 МБ")
            data = Path(real).read_bytes()
        except OSError:
            raise LookupError("файл не найден") from None
        return (ctype, data, {"Cache-Control": "private, max-age=3600"})

    def upload(self, name: str, data: bytes | BinaryIO, size: int | None = None, w: str = "", who: str = "",
               space: str = "") -> str:
        """Файл из панели → папка проекта сессии ``w`` на Google Диске (``<проект>/Входящие``, #217); нет Диска или
        папки проекта — inbox пульта, как раньше. Claude получает путь (как файлы из чата бота). Поток — кусками.
        ``space`` — человек пространства (0015, один обработчик на всех): файл — только в inbox его пространства
        (``spaceinbox``), чужое окно — «окна уже нет»; у пространства нет inbox — отказ, к владельцу не уходит."""
        safe = re.sub(r"[^\w.\-]+", "_", os.path.basename(urllib.parse.unquote(name)))[-80:].lstrip(".") or "file"
        win = self.tmux.window(w) if w else None
        src = io.BytesIO(data) if isinstance(data, bytes | bytearray) else data
        if space:
            if w and (not win or win.get("space") != space):
                raise LookupError("окна уже нет")
            if own := spaceinbox.save(src, safe, slug=space, chat=w or "new", size=size):
                return str(own)
            raise ValueError("у пространства нет папки для файлов — напишите владельцу")
        if win and win.get("space") and (own := spaceinbox.save(src, safe, slug=win["space"], chat=w, size=size)):
            return str(own)                    # пространство клиента: своя папка входящих (T072 п.7)
        local = drive_inbox.save(src, safe, folder=None, inbox=self.cfg.data / "inbox", size=size,
                                 inbox_name=f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}-{safe}")
        if win is None:                                  # чата ещё нет — запомнить, чей файл (``Pult.with_files``)
            self.pult.loose[str(local)] = who
        return str(self.pult.settle_file(local, None if win and win.get("space") else win))
