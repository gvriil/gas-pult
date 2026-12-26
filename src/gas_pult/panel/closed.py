"""Завершённые чаты проекта: список, переписка, «Продолжить», название, «Удалить» и корзина (часть ``Panel``).

Чат — это его номер, а не файл журнала поставщика (``chatlist.py``): он в списке, какая бы модель его ни вела и цел ли
журнал. «Продолжить» поднимает ту же модель, что вела чат (``Continuation.leader``)."""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from gas_pult import (
    adminlog,
    chat_move,
    chat_trash,
    chatlist,
    conversation,
    doctext,
    fallback,
    gate,
    harness,
    humanize,
    modules,
    projects,
    providers,
    transcripts,
)
from gas_pult.chatlist import Chat
from gas_pult.session_ops import NeedForce
from gas_pult.talks import KEEP_DAYS


class ClosedPart:
    """Завершённые чаты (примесь к ``Panel``)."""

    CHATS_PAGE = 20
    SEARCH_FILES, SEARCH_SECS = 300, 2.0                 # поиск по тексту — не дольше и не больше этого

    # ---------- чаты проекта ----------
    def chats_of(self, p: dict, person: int | None = None, member_only: bool = False) -> list[Chat]:
        """Все чаты проекта: открытые, завершённые и скрытые."""
        homes = [self.my_claude(person)] if member_only and person is not None else self.claude_homes()
        return chatlist.collect(self.project_data(), p["id"], self.project_files(p, person, member_only),
                                self.projects.folders_of(p), homes, self.talks.store)

    def closed_chat(self, p: dict, sid: str, person: int | None = None, member_only: bool = False) -> Chat:
        """Чат проекта по id любой его сессии — только среди чатов этого проекта. При ``member_only=True`` — только из
        папки Claude самого участника."""
        sid = projects.canonical_sid(self.project_data(), str(sid or ""))
        c = next((c for c in self.chats_of(p, person, member_only) if sid and c.sid == sid), None)
        if not c:
            raise LookupError("чата нет — обновите список")
        return c

    def window_chat(self, d: dict, w: dict) -> Chat | None:
        """Чат окна — со всеми журналами его сессий на диске. Старое окно без метки — журнал его папки."""
        sid = str(w.get("sid") or w.get("prev") or "")
        if not sid:
            f = self.window_journal(w)
            return Chat(f.stem, [f.stem], [f], chatlist.home_of(f)) if f else None
        sids = projects.chain(d, sid)
        files = [f for s in sids if (f := next((f for home in self.claude_homes() if (
            f := transcripts.current("", home, s))), None))]
        return Chat(projects.canonical_sid(d, sid), sids, files, harness=harness.of(w).name)

    def project_chats(self, pid: str, q: str = "", before: float | None = None, person: int | None = None,
                      only: set[str] | list[str] | None = None, member_only: bool = False) -> dict:
        """Завершённые чаты проекта (без окна): название, когда, сколько сообщений; новые сверху, страницами. ``q`` — по
        названию, затем по тексту (с лимитом числа и времени). Закрепления — свои у ``person`` (None — владельца).
        ``only`` — только эти чаты (фокус-ссылка: начатые по ней). ``member_only`` — только чаты из папки Claude самого
        участника."""
        p = self.project(pid)
        who = "owner" if person is None else str(person)
        pd = self.project_data()
        meta, pins = pd.get("sessions") or {}, projects.pins_of(pd, who)[1]
        by_sid, legacy = self.open_sids(p)
        mine = self.my_claude(person)
        q = " ".join(str(q or "").lower().split())
        rows = [(c.last, chatlist.mtime(c), c) for c in self.chats_of(p, person, member_only)
                if (only is None or c.has(only)) and not (meta.get(c.sid) or {}).get("hidden")
                and not (c.has(by_sid) or any(str(f) in legacy for f in c.files))]
        rows.sort(key=lambda x: (-x[0], -x[1]))          # по последнему сообщению: служебные записи — не «только что»

        def item(at: int, mt: int, c: Chat, title: str, pin: int) -> dict:
            return {"sid": c.sid, "chat_id": projects.chat_id_of(pd, c.sid), "title": title, "mtime": mt or at,
                    "msgs": c.msgs, "mine": (c.home or transcripts.CLAUDE_PROJECTS.parent) == mine, "pinned": pin,
                    "last": at or mt}
        top = []                                          # закреплённые — сверху первой страницы, не по времени
        for at, mt, c in rows if before is None else []:
            if (pin := int(pins.get("sid:" + c.sid) or 0)) and (title := c.title(pd)) and (not q or q in title.lower()):
                top.append(item(at, mt, c, title, pin))
        out, scanned, t0, cut = [], 0, time.time(), False
        for at, mt, c in rows:
            if pins.get("sid:" + c.sid) or (before is not None and (at or mt) >= before):
                continue
            if not (title := c.title(pd)):
                continue                                  # ни одного сообщения человека — не чат
            if q and q not in title.lower():
                if scanned >= self.SEARCH_FILES or time.time() - t0 > self.SEARCH_SECS:
                    cut = True
                    continue
                scanned += 1
                if not chatlist.contains(c, q, self.talks.store):
                    continue
            out.append(item(at, mt, c, title, 0))
            if len(out) >= self.CHATS_PAGE:
                break
        more = bool(out) and len(out) >= self.CHATS_PAGE
        top.sort(key=lambda x: -x["pinned"])
        return {"chats": top + out, "more": more, "before": out[-1]["last"] if more else None, "cut": cut,
                # история своя — срок хранения журналов поставщика списка не касается
                "keep_days": KEEP_DAYS if conversation.enabled() else self.keep_days(),
                "active": len(by_sid) + len(legacy)}

    def closed_history(self, c: Chat, limit: int = 30, before: int | None = None) -> tuple[list[dict], bool]:
        """Страница ленты завершённого чата — по всем его сессиям; база недоступна — по последнему журналу."""
        w = {"sid": c.sid, "path": "", "harness": c.harness}
        got = self.talks.history(self.project_data(), w, c.home, limit, before)
        if got is None:
            got = transcripts.history("", limit, before, file=c.files[-1]) if c.files else ([], False)
        return got

    def project_history(self, pid: str, sid: str, before: int | None = None, person: int | None = None,
                        member_only: bool = False) -> dict:
        """Переписка завершённого чата без окна — окно открывается только по «Продолжить»."""
        c, pd = self.closed_chat(self.project(pid), sid, person, member_only), self.project_data()
        items, more = self.closed_history(c, 30, before)
        humanize.mark_errors(items, raw=person is None and not member_only)   # ошибка — простыми словами (17.12)
        return {"items": items, "more": more, "title": c.title(pd), "sid": c.sid,
                "chat_id": projects.chat_id_of(pd, c.sid)}

    def project_resume(self, pid: str, sid: str, person: int | None = None, uid=None,
                       guest: bool | dict = False, focus_rec: dict | None = None) -> dict:
        """«Продолжить»: новое окно в папке чата; чат уже открыт — его окно. Продолжить можно только свой чат (он вёлся
        в своей папке Claude Code): чужая учётка — не наша. ``guest`` — продолжает человек по ссылке (запись): Codex и
        Antigravity получают гостевые подключения, как в новом чате (``guest_agents``). Тестовому профилю модель этого
        чата закрыли — открываем чат без неё: переписка видна, продолжит та, которую выберут."""
        p = self.project(pid)
        c = self.closed_chat(p, sid)
        by_sid, _ = self.open_sids(p)
        w = next((by_sid[s] for s in c.sids if s in by_sid), None) or self.sid_owner(c.sid, running=True)
        if w:                                            # чат уже идёт — его окно; активное окно бота не меняем (#179)
            return {"id": w["id"], "existing": True, "sid": c.sid}
        mine = self.my_claude(person)
        if (c.home or transcripts.CLAUDE_PROJECTS.parent) != mine:
            raise ValueError("этот чат вёлся на другой учётке Claude — продолжить его может только её хозяин")
        names = {f.parent.name for f in c.files}
        folder = next((x for x in self.projects.folders_of(p)
                       if transcripts.project_dir(x, None if person is None else mine).name in names), "")
        if not folder:
            folder = c.path if os.path.isdir(c.path) else projects.untilde(p["path"], self.pult.home)
        agent = harness.HARNESSES.get(c.harness)
        lab = isinstance(guest, dict) and guest.get("only") is not None
        if lab and c.harness in harness.JOURNAL_ONLY and gate.why(c.harness, rec=guest):
            return {**self._open_idle(folder, os.path.basename(folder), c.harness, None, uid, c.sid),
                    "project": p["id"]}
        if c.harness in harness.JOURNAL_ONLY and not (getattr(agent, "OWNER_ONLY", False) and person is not None):
            if uid is not None:
                self.check(c.harness, uid)
            return {**self.open_in(folder, c.harness, person, uid, resume=c.sid, guest=guest,
                                    focus_rec=focus_rec), "project": p["id"]}
        profile, model, effort = self.who_goes_on(p, c, uid, person is None and not guest and self.is_owner(uid))
        if lab and gate.why(profile or "claude", rec=guest):
            return {**self._open_idle(folder, os.path.basename(folder), profile or "claude", None, uid, c.sid),
                    "project": p["id"]}
        if uid is not None:
            self.check(profile, uid)
        if ((self.project_data().get("sessions") or {}).get(c.sid) or {}).get("hidden"):
            self.projects.set_chat(c.sid, p["id"], hidden=False)    # продолжают удалённый — он нужен, корзина не сотрёт
            self._proj = (0.0, {})
        sid = c.sid
        if c.files and c.files[-1].stem != sid and not conversation.enabled():
            sid = c.files[-1].stem                       # своя история выключена — продолжаем последний журнал
        return {**self.open_in(folder, profile, person, uid, resume=sid, model=model, effort=effort, guest=guest,
                               focus_rec=focus_rec),
                "project": p["id"]}

    def who_goes_on(self, p: dict, c: Chat, uid=None, mine: bool = False) -> tuple[str, str, str]:
        """Кто продолжит завершённый чат: тот, кто его вёл, с той же моделью. Его больше нельзя (убрали ключ, другая
        страна) — как у нового чата проекта. О смене скажет строка ленты. ``mine`` — чат самого владельца."""
        st, own = self.lab.mine(self.pult.state(), mine), p.get("profile") or ""
        last = next((m for f in reversed(c.files) if (m := transcripts.last_model("", home=c.home, sid=f.stem))), "")
        profile, model, effort = self.carry.leader(self.project_data(), c.sid, st, project=own,
                                                   last=c.said.get("model") or last)
        cs = self.countries(uid) if uid is not None else self.cfg.region
        if profile != "claude" and fallback.reason(profile, cs, providers.load_keys(), st):
            return own, p.get("model") or "", ""
        if profile == own and not model and not projects.lead_of(self.project_data(), c.sid):
            model = p.get("model") or ""
        return profile, model, effort

    def project_chat(self, pid: str, sid: str, title=None, hidden=None, person: int | None = None,
                     member_only: bool = False) -> dict:
        """Переименовать или скрыть чат проекта — только в ``projects.json``; журнал Claude Code не меняется."""
        p = self.project(pid)
        c = self.closed_chat(p, sid, person, member_only)
        if title is not None:
            title = " ".join(str(title).split())[:projects.TITLE_MAX]
        rec = self.projects.set_chat(c.sid, p["id"], title=title, hidden=None if hidden is None else bool(hidden))
        self._proj = (0.0, {})
        return rec

    # ---------- «Удалить» сессию или чат: окно закрыто, журналы — в корзину пульта (chat_trash.py) ----------
    def chat_delete(self, wid: str = "", pid: str = "", sid: str = "", force: bool = False, batch: str = "",
                    person: int | None = None) -> dict:
        """«Удалить»: окно сессии (``wid``) или завершённый чат проекта (``pid`` + ``sid``). Окно закрывается (Claude
        выходит штатно; не вышел за 20 с — окно закрываем, разговор уже в журнале), журналы всех сессий чата — в корзину
        пульта, чат помечается скрытым в ``projects.json``: после обновления и перезапуска не возвращается. Журналов на
        диске нет — в корзине запись о чате, история — в своей базе. «Вернуть» — ``chat_restore``. Фоновые задачи в
        окне — не удаляем: решить в самом окне."""
        d = self.project_data(fresh=True)
        c: Chat | None = None
        w = self.session_window(wid) if wid else None
        if person is not None and w is not None and str(w.get("by") or "") != str(person):
            raise LookupError("чата нет — обновите список")      # не владелец: только своё окно
        if w is None:
            p = self.project(pid)
            c, open_ = self.closed_chat(p, sid, person, person is not None), self.open_sids(p)[0]
            w = next((open_[s] for s in c.sids if s in open_), None)     # чат ещё открыт в окне — закрыть и его
        draft = ""
        if w:
            if harness.is_agent(w):
                r = self.pult.quit_ex(w)
                draft = r["draft"]
                if r["result"] == "background" and not force:
                    raise NeedForce("не удалил: у сессии есть фоновые задачи — «Удалить принудительно» остановит их")
                if r["result"] in ("busy", "background") and self.tmux.window(w["id"]):
                    self.tmux.kill(w["id"])
            else:
                self.tmux.kill(w["id"])
            self.focus.end_window(w["id"])                  # фокус-ссылки этой сессии гаснут
            if (sch := self.schedule_of(w["path"])) and sch.get("state") == "on":
                modules.set_schedule(Path(w["path"]), "paused")   # иначе расписание снова откроет удалённую сессию
            c = c or self.window_chat(d, w)
        out = {"result": "удалено", "closed": bool(w), "draft": draft, "trash": None,
               **({"schedule": "paused"} if w and (self.schedule_of(w["path"]) or {}).get("state") == "paused" else {})}
        if not c:
            return out
        if o := next((o for s in c.sids if (o := self.sid_owner(s, (w or {}).get("id", "")))), None):
            out["kept"] = o["name"]                          # чат открыт в другом окне — его разговор не уносим
            return out
        pid = (w and self.project_of(d, w)) or pid
        files = [f for f in c.files if f.is_file()]
        named = next((s for s in (c.sid, *c.sids) if transcripts.valid_sid(s)), "")
        if files or (named and self.talks.known(c.sids)):    # пустое окно без разговора в корзину не кладём
            title = Chat(c.sid, c.sids, files).title(d) or (w or {}).get("name", "")
            out["trash"] = chat_trash.put(self.cfg.data, files[-1] if files else None, title, pid, files[:-1],
                                          sid=c.sid if transcripts.valid_sid(c.sid) else named, batch=batch)
            self.projects.set_chat(c.sid, pid, hidden=True)
            self._proj = (0.0, {})
        return out

    # ---------- «Удалить проект»: выбор из вариантов, счётчики, корзина, восстановление (пакет В, §6) ----------
    def _mine(self, c: Chat) -> bool:
        """Чат из папки Claude самого владельца: чужие (участников) при удалении проекта остаются на месте."""
        return (c.home or transcripts.CLAUDE_PROJECTS.parent) == self.my_claude(None)

    def move_target(self, pid: str, target: str) -> dict:
        """Проект, куда переносим чаты: другой, живой (не в архиве и не в корзине), с папкой на диске."""
        t = self.project(target)
        if t["id"] == str(pid):
            raise ValueError("выберите другой проект")
        if t.get("deleted_at") or t.get("archived") or t.get("space"):
            raise ValueError("в архив, корзину и пространства чаты не переносим — выберите рабочий проект")
        if not t.get("path") or not os.path.isdir(projects.untilde(t["path"], self.pult.home)):
            raise ValueError("у проекта-получателя нет папки на диске — привяжите её или выберите другой проект")
        return t

    def project_delete_preview(self, pid: str, target: str = "") -> dict:
        """Что затронет удаление проекта — ничего не меняет: чатов, файлов, открытых окон и окон с идущим ходом.
        ``target`` — проект для варианта «перенести чаты»: проверяется и показывается, куда и сколько."""
        p = self.project(pid)
        d = self.project_data()
        sess = d.get("sessions") or {}
        chats = [c for c in self.chats_of(p) if not (sess.get(c.sid) or {}).get("hidden")]
        wins = list(self.open_sids(p)[0].values())
        own = [c for c in chats if self._mine(c)]
        open_ = self.open_sids(p)[0]
        stay = [c for c in own if any(s in open_ for s in c.sids)]
        finished = [c for c in own if c not in stay and c.files and c.title(d)]
        out = {"id": p["id"], "name": p["name"], "chats": len(own), "others": len(chats) - len(own),
               "files": len(self.project_info(pid)["files"]),
               "windows": len({w["id"] for w in wins}), "busy": len({w["id"] for w in wins if self.turn_busy(w)}),
               "in_trash": len(chat_trash.batch_ids(self.cfg.data, p["id"])),
               "folder_kept": True, "movable": len(finished)}
        if target:
            t = self.move_target(pid, target)
            out["move"] = {"target": t["id"], "target_name": t["name"], "chats": len(finished),
                           "open_stay": len(stay)}
        return out

    def move_finished_chats(self, p: dict, t: dict) -> tuple[int, int]:
        """Завершённые чаты владельца из проекта ``p`` — в проект ``t``: журналы копируются в папку журналов его
        папки, прежние — в корзину чатов (вернуть можно), чат закрепляется за ``t``. Открытые окна и чужие чаты на
        месте. Сбой на чате — остановка с понятной причиной (уже перенесённые остаются перенесёнными, повтор
        безопасен: журнал, уже лежащий в цели с тем же размером, считается скопированным). Возвращает (перенесено,
        осталось открытых)."""
        sess = self.project_data().get("sessions") or {}
        open_ = self.open_sids(p)[0]
        tfolder = os.path.realpath(projects.untilde(t["path"], self.pult.home))
        moved = stay = 0
        for c in self.chats_of(p):
            if (sess.get(c.sid) or {}).get("hidden") or not self._mine(c):
                continue
            if any(s in open_ for s in c.sids):
                stay += 1
                continue
            files = [f for f in c.files if f.is_file()]
            if not files or not c.title(self.project_data()):
                continue                                         # журнала нет или ни одного сообщения человека — не чат
            dst_dir = transcripts.project_dir(tfolder, c.home or transcripts.CLAUDE_PROJECTS.parent)
            made: list[Path] = []
            try:
                for f in files:
                    dst = dst_dir / f.name
                    if dst.is_file() and dst.stat().st_size == f.stat().st_size:
                        continue                                 # уже скопирован прошлым запуском
                    made.append(chat_move.copy_journal(f, dst_dir))
            except (ValueError, LookupError, OSError) as e:
                for x in made:                                   # этот чат не перенесён — наши копии убираем
                    x.unlink(missing_ok=True)
                    if (side := x.with_suffix("")).is_dir():
                        shutil.rmtree(side, ignore_errors=True)
                raise ValueError(f"не перенёс чат «{Chat(c.sid, c.sids, files).title(self.project_data())}»: {e}. "
                                 f"Уже перенесено: {moved}; проект не удалён — повторите.") from e
            title = Chat(c.sid, c.sids, files).title(self.project_data())
            chat_trash.put(self.cfg.data, files[-1], f"{title} (до переноса в «{t['name']}»)", p["id"], files[:-1],
                           sid=c.sid if transcripts.valid_sid(c.sid) else "")
            self.projects.set_chat(c.sid, t["id"])
            moved += 1
        self._proj = (0.0, {})
        return moved, stay

    def project_delete(self, pid: str, mode: str, force: bool = False, target: str = "") -> dict:
        """``keep`` — проект в корзину проектов, чаты остаются как есть (журналы не трогаем); ``all`` — проект и все его
        чаты в корзину (чаты — в корзину чатов с меткой проекта). Папка на диске и файлы проекта НЕ стираются ни в
        одном варианте. Открытые окна при ``all`` закрываются: без ``force`` — отказ (409, «force»)."""
        p = self.project(pid)
        if mode not in ("keep", "all", "move"):
            raise ValueError("неизвестный вариант удаления")
        moved = 0
        if mode == "move":
            t = self.move_target(p["id"], target)
            moved, stay = self.move_finished_chats(p, t)
            self.project_update(p["id"], deleted=True, kept=False)
            self.events.event("project_delete", project=p["id"], mode="move", to=t["id"], moved=moved)
            return {"result": "удалено", "mode": mode, "chats_moved": moved, "open_stay": stay, "to": t["id"],
                    "to_name": t["name"], "folder_kept": True}
        if mode == "all":
            sess = self.project_data().get("sessions") or {}
            chats = [c for c in self.chats_of(p) if not (sess.get(c.sid) or {}).get("hidden") and self._mine(c)]
            if self.open_sids(p)[0] and not force:
                raise NeedForce("у проекта есть открытые чаты — они закроются, переписка уйдёт в корзину")
            for c in chats:
                r = self.chat_delete(pid=p["id"], sid=c.sid, force=force, batch=p["id"])
                moved += bool(r.get("trash"))
        self.project_update(p["id"], deleted=True, kept=(mode == "keep"))
        return {"result": "удалено", "mode": mode, "chats_to_trash": moved, "folder_kept": True}

    def orphan_projects(self, ss: list[dict], who: str | None = "owner") -> list[dict]:
        """Проекты, убранные вариантом «чаты оставить»: сами скрыты, а их завершённые чаты видны владельцу в списке
        «Чаты без проекта» (открываются и продолжаются как прежде). Нет таких — пусто, журналы не читаем."""
        if not any(p.get("kept_chats") and p.get("deleted_at") for p in self.project_data()["projects"].values()):
            return []
        out = []
        for x in self.projects_list(ss, "", True, who):
            if x["deleted"] and x["kept_chats"] and (n := len(self.project_chats(x["id"])["chats"])):
                out.append({**x, "chats": n})            # только завершённые: открытые — в списке «Чаты»
        return out

    def project_restore_chats(self, pid: str) -> int:
        """Проект вернули из корзины — чаты, ушедшие вместе с ним, тоже. Занятое место не затираем (restore откажет)."""
        n = 0
        for tid in chat_trash.batch_ids(self.cfg.data, pid):
            try:
                self.chat_restore(tid)
                n += 1
            except (LookupError, ValueError) as e:
                print("вернуть чат проекта:", tid, e, flush=True)
        return n

    def project_purge(self, pid: str, confirm: str) -> dict:
        """«Стереть переписку навсегда» у проекта в корзине — второе подтверждение: название проекта. Стираются только
        чаты, ушедшие вместе с ним; запись проекта и папка остаются (иначе проект снова появится из папки)."""
        p = self.project(pid)
        if not p.get("deleted_at"):
            raise ValueError("проект не в корзине — сначала уберите его туда")
        if " ".join(str(confirm or "").split()) != p["name"]:
            raise ValueError("название не совпало — ничего не стёрто")
        gone = chat_trash.purge_batch(self.cfg.data, p["id"])
        self.forget_purged(gone)
        return {"result": "стёрто", "chats": len(gone)}

    def chat_trash_list(self, person: int | None = None) -> dict:
        """Корзина чатов и скрытые чаты (их история на месте) — для «Корзина» в панели. ``person`` — не владелец:
        только его чаты (журнал в его папке Claude Code), чужих — ни в списке, ни в счётчиках."""
        self.purge_trash()                              # старше 30 дней — в списке не показываем, стираем сразу
        d = self.project_data()
        home = None if person is None else self.my_claude(person)
        items = chat_trash.listing(self.cfg.data, home=home)
        gone, meta = {x["sid"] for x in items}, d.get("sessions") or {}
        want: dict[str, set[str]] = {}
        for sid, rec in meta.items():
            if rec.get("hidden") and not rec.get("replaced_by") and sid not in gone and rec.get("project") in \
                    d["projects"]:
                want.setdefault(rec["project"], set()).add(sid)
        hidden = [{"sid": c.sid, "project": pid, "project_name": d["projects"][pid]["name"], "title": c.title(d)}
                  for pid, sids in want.items() for c in self.chats_of(d["projects"][pid]) if c.sid in sids
                  and (home is None or c.home == home)]
        names = {pid: p["name"] for pid, p in d["projects"].items()}
        return {"trash": [{**x, "project_name": names.get(x["project"], "")} for x in items], "hidden": hidden,
                "keep_days": chat_trash.KEEP_DAYS, "warn_days": chat_trash.WARN_DAYS}   # добавлено

    TRASH_EVERY = 3600                                  # с: как часто фоновый цикл чистит корзину чатов

    def trash_tick(self, now: float | None = None) -> list[str]:
        """Из фонового цикла панели (раз в минуту): не чаще раза в час — окончательно удалить из корзины чатов
        записи старше ``chat_trash.KEEP_DAYS``. Первый вызов после запуска — сразу."""
        now = time.time() if now is None else now
        if now - self._trash_at < self.TRASH_EVERY:
            return []
        self._trash_at = now
        for x in self.people.renew_due(now):             # автопродление доступа (владелец включил сам, 26.12)
            adminlog.log(x["id"], "access_renewed", by="авто", days=x["days"], until=x["until"])
        gone = self.purge_trash(now)
        if gone:
            print(f"корзина чатов: удалено окончательно {len(gone)} (старше {chat_trash.KEEP_DAYS} дн.)", flush=True)
        return gone

    def purge_trash(self, now: float | None = None) -> list[str]:
        gone = chat_trash.purge(self.cfg.data, now)
        self.forget_purged(gone)
        return gone

    def forget_purged(self, gone: list[str]):
        """Корзина стёрла чат окончательно — стираем его и у себя. Стираем только то, что человек удалил: чат скрыт, и
        нигде нет его журналов. Вернули, перенесли в другой проект или продолжили другой моделью, а стёрли прежнюю
        сессию — чат жив, не трогаем."""
        for sid in filter(None, (transcripts.valid_sid(tid.split("__", 1)[-1][:36]) for tid in gone)):
            try:
                with self.pult.switching({"sid": sid}, wait=0) as open_:      # под замком: чат как раз могут открывать
                    if not open_:
                        self._forget(sid)
            except ValueError:                           # его сейчас открывают или переключают — значит, он жив
                continue

    def _forget(self, sid: str):
        d = self.project_data(fresh=True)
        now = projects.canonical_sid(d, sid)
        if not ((d.get("sessions") or {}).get(now) or {}).get("hidden") or (now != sid and transcripts.valid_sid(now)):
            return
        if not any(transcripts.current("", home, s) for s in projects.chain(d, sid) for home in self.claude_homes()):
            chat = self.talks.store.conversation_of(harness.DEFAULT, sid) or projects.chat_id_of(d, sid)
            self.talks.store.forget(chat)
            doctext.forget(self.cfg.data, chat)          # и присланные этому чату файлы

    def chat_restore(self, tid: str, person: int | None = None) -> dict:
        """«Вернуть» из корзины: журналы — на место, чат снова в «Завершённых» своего проекта. ``person`` — не владелец:
        только свой чат; чужого для него в корзине нет."""
        rec = chat_trash.restore(self.cfg.data, tid, None if person is None else self.my_claude(person))
        self.projects.set_chat(rec["sid"], rec["project"], hidden=False)
        back = ""                       # проект чата удалён (в корзине) — возвращается вместе с чатом, одним действием
        p = self.project_data(fresh=True)["projects"].get(rec["project"] or "")
        if p and p.get("deleted_at"):
            self.projects.set_project(p["id"], deleted=False)
            back = p.get("name") or ""
        self._proj = (0.0, {})
        return {**rec, "project_restored": back} if back else rec
