"""Демо-пространства: приглашения и вход по приглашению, тестировщики («Позвать на помощь», бюджет, задача от
владельца), пространство в панели, первый вход и сессии пространства (закрыть, продолжить, удалить, вернуть).

Часть класса ``webapp.Panel`` (модульный монолит, docs/MONOLITH-PLAN.md п.3.1): методы перенесены как есть, ``self`` —
тот же ``Panel``.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import date, timedelta
from typing import ClassVar

from gas_pult import (
    agy_journal,
    chat_trash,
    country,
    emailcode,
    focus,
    handoff,
    harness,
    invites,
    projects,
    qr,
    repos,
    space_agy,
    space_budget,
    space_login,
    space_models,
    space_projects,
    space_sessions,
    spaces,
    tenants,
    testers,
    transcripts,
    usage,
    webauth,
)
from gas_pult.humanize import BUSY
from gas_pult.panel.projects import effort_flag
from gas_pult.people import CLOSED_PROVIDER, TITLES
from gas_pult.space_alt import ALT_AGENTS
from gas_pult.telegram import TelegramError

# Программы пространства, кроме Claude Code: метка окна → модуль (Gemini, Codex; у каждого — свой вход в пространстве)


def _was(was) -> str:
    """Метка прежней программы окна; старый вызов с флагом (True — Gemini) остаётся рабочим."""
    return space_agy.MARK if was is True else "" if not was else str(was)


class SpacesPart:
    """Пространства, тестировщики, приглашения, вход по приглашению, сессии пространства (примесь к ``Panel``)."""

    OWNER_HERE = 15 * 60                                 # с: «Владелец подключился» видно тестировщику 15 минут

    def space_fields(self, w: dict) -> dict:
        """Окно пространства: имя и название пространства, был ли владелец (``owner_here`` — когда, иначе None)."""
        slug = w.get("space")
        if not slug:
            return {}
        t = tenants.load(slug) or {}
        seen = self.owner_seen.get(w["id"])
        return {"space": slug, "space_title": t.get("title") or slug,
                "owner_here": seen if seen and time.time() - seen < self.OWNER_HERE else None}

    def invite_info(self, code: str, short: bool = False) -> dict:
        """Экран входа по приглашению: действует ли и в какое пространство (название — без путей и ролей).
        ``guest`` — можно войти без Telegram (только именем); ``kind=device`` — ссылка для входа на другое устройство
        уже существующего человека (имя не спрашиваем)."""
        rec = invites.check(code, short)            # короткий код — только из invite_check (с лимитом попыток)
        if not rec or self.space_setup.paused(rec["tenant"]):
            return {"ok": False}
        t = tenants.load(rec["tenant"]) if tenants.enabled() else None
        out = {"ok": True, "title": (t or {}).get("title") or rec["tenant"], "guest": tenants.enabled(),
               "kind": "device" if "uid" in rec and not rec.get("person") else "invite"}
        if out["kind"] == "invite":                    # новый гость: имя не спрашиваем (владелец 18.12)
            out["welcome"], out["named"] = True, bool(rec.get("name"))
            out["name"] = rec.get("name") or invites.default_name(rec["tenant"])
        elif rec.get("person"):                        # та же ссылка на другом устройстве: «Здравствуйте, <имя>!»
            p = next((x for x in self.people.list() if x["id"] == rec.get("uid")), {}) if "uid" in rec else {}
            out["welcome"], out["name"] = True, p.get("name") or rec.get("name") or "Гость"
        elif "uid" in rec:
            p = next((x for x in self.people.list() if x["id"] == rec["uid"]), {})
            out["name"] = p.get("name") or ""
        return out

    def invite_check(self, code: str, ip: str) -> dict:
        """Короткий код с экрана входа («Есть код приглашения?»): не больше 5 промахов с IP за 10 минут."""
        self.invite_guard(ip)
        info = self.invite_info(code, short=True)
        if not info["ok"] or not info["guest"]:
            self.invite_miss(code, ip)
        return info

    def invite_guard(self, ip: str):
        if not tenants.enabled():
            raise ValueError("вход по приглашению на этом пульте выключен")
        if wait := self.invite_misses.blocked(ip):
            raise emailcode.LimitError(f"слишком много неверных кодов — попробуйте через {max(1, wait // 60)} мин.",
                                       wait)

    def invite_miss(self, code: str, ip: str):
        self.invite_misses.miss(ip)
        emailcode.log("invite_failed", ip=ip, hint=invites.norm_short(code)[:3] + "…" if code else "")
        raise ValueError("Код не подошёл: проверьте буквы и цифры. Код ограничен по сроку и числу входов — если он уже "
                         "использован, попросите новый.")

    def invite_enter(self, code: str, name: str, ip: str, ua: str) -> int:
        """Вход по ссылке или короткому коду без Telegram. Приглашение — новый гость (имя → сразу панель);
        ссылка для входа на другое устройство — сессия того, кому её выпустили. Код сгорает."""
        self.invite_guard(ip)
        rec = invites.check(code)
        if not rec:
            self.invite_miss(code, ip)
        if self.space_setup.paused(rec["tenant"]):           # пауза: новый человек её не обойдёт, ссылка цела
            raise ValueError("Пространство на паузе. Ссылка сохранится — попросите владельца возобновить работу.")
        dev = webauth.device(ua)
        if "uid" in rec:                                      # другое устройство: тот же человек
            uid = int(rec["uid"])
            if not self.people.role(uid) or not invites.redeem(code, uid):
                self.invite_miss(code, ip)
            how = "с нового устройства по ссылке-приглашению" if rec.get("person") else \
                "по ссылке для входа на другое устройство"
        else:
            if invites.looks_like_robot(ua):                  # превью и сканеры ссылку не тратят
                raise ValueError("Откройте ссылку в обычном браузере телефона или компьютера.")
            name = rec.get("name") or name                    # имя дал владелец; нет — «Гость <слово пространства>»
            name = " ".join(str(name or "").split())[:60] or invites.default_name(rec["tenant"])
            uid = self.people.add_guest(name, rec["role"], rec["tenant"], until=invites.until_of(rec),
                                        plan=rec.get("plan", ""), terms_by_use=True)
            if not invites.redeem(code, uid, bind="uses" in rec):   # v2: ссылка привязывается к человеку
                self.people.remove(uid)
                self.invite_miss(code, ip)
            how = "по приглашению, без Telegram"
            self.space_welcome(uid, rec["tenant"], accept=False)      # условия — строкой, не экраном
        self.people.seen(uid, dev)
        p = next((x for x in self.people.list() if x["id"] == uid), {})
        emailcode.log("invite_ok", uid=uid, ip=ip, hint=rec.get("hint", ""), kind="device" if "uid" in rec else "guest")
        t = tenants.load(rec["tenant"]) or {}
        text = (f"🎟 {p.get('name') or 'Гость'} вошёл {how} — пространство «{t.get('title') or rec['tenant']}», "
                f"{TITLES.get(p.get('role'), '')}.\nУстройство: {dev} · {time.strftime('%d.%m %H:%M')}.\n"
                "Убрать — «Настройки» → «Люди» → «Отключить»: все его входы гаснут сразу.")
        for chat in self.cfg.owners:
            try:
                self.pult.api("sendMessage", chat_id=chat, text=text)
            except (TelegramError, OSError) as e:
                print("invite:", e, file=sys.stderr, flush=True)
        return uid

    def device_link(self, uid: int, by) -> dict:
        """Ссылка для входа на другое устройство: одноразовая, 24 часа; выпускает сам человек или владелец."""
        role = self.people.role(uid)
        if not role or role == "owner":
            raise ValueError("ссылку для входа можно выпустить только человеку из «Людей»")
        slug = self.people.tenant(uid)
        if not slug or not tenants.enabled():
            raise ValueError("ссылка для входа — для тестировщиков демо-пространства")
        inv = invites.new(slug, role, ttl=invites.DEVICE_TTL, by=by, uid=int(uid))
        return {"path": f"/invite/{inv['code']}", "code": inv["short"], "ttl": invites.DEVICE_TTL}

    def invite_qr(self, url: str, owner: bool, uid) -> bytes:
        """PNG с QR ссылки ``…/invite/<код>``: только для действующего приглашения; не владельцу — только своей ссылки
        для входа на другое устройство."""
        m = re.match(r"^https?://[A-Za-z0-9.:\[\]-]{1,200}/invite/([A-Za-z0-9_-]{16,64})$", url)
        rec = invites.check(m.group(1), short=False) if m else None
        if not rec or (not owner and rec.get("uid") != uid):
            raise LookupError("приглашения нет: истёк срок, оно использовано или отозвано")
        return qr.png_of(url)

    def call_help(self, uid, w: dict) -> dict:
        """«Позвать на помощь» из сессии пространства: владельцам — кто, сессия, последний вопрос агента и кнопка
        «Открыть сессию». Из одной сессии — не чаще раза в 5 минут."""
        slug = self.people.tenant(uid)
        if not slug or w.get("space") != slug:
            raise ValueError("позвать на помощь можно из сессии своего демо-пространства")
        if time.time() - self.help_calls.get(w["id"], 0) < testers.HELP_EVERY:
            raise ValueError("владелец уже получил сообщение — подождите несколько минут")
        self.help_calls[w["id"]] = time.time()
        person = next((p for p in self.people.list() if p["id"] == int(uid)), {"id": uid})
        if rid := focus.rid_of(uid):                       # по ссылке на пространство — её название (GAS-38)
            person = {"id": uid, "name": f"Гость по ссылке «{(self.focus._load().get(rid) or {}).get('name', '')}»"}
        text, kb = testers.help_message(person, slug, w, self.pult.panel_url())
        for chat in self.cfg.owners:
            try:
                self.pult.api("sendMessage", chat_id=chat, text=text, **({"reply_markup": kb} if kb else {}))
            except (TelegramError, OSError) as e:
                print("help:", e, file=sys.stderr, flush=True)
        return {"ok": True}

    def space_budget(self, slug: str, fresh: bool = False) -> dict | None:
        """Запас пространства на период (space_budget.py): норма × дни + пополнения, расход по дням (журналы, цены
        API; на подписке — оценка). Бюджета нет — None. Кэш 10 с: список сессий спрашивает часто."""
        hit = self.budget_cache.get(slug)
        if hit and not fresh and time.time() - hit[0] < 10:
            return hit[1]
        t = tenants.load(slug) or {}
        cfg = t.get("budget")
        if not cfg:
            return None
        today = date.today()
        first, _ = space_budget.period(cfg, today)
        home = tenants.paths(slug)["claude"]
        accs = self.pult.meter.days(home, first.isoformat(), detail=True) if home.is_dir() else {}
        seen = {d: round(x["usd"], 4) for d, x in accs.items()}
        spent = space_budget.remember(slug, seen, first)     # максимум записанного: прошлые дни не уменьшаются
        b = space_budget.state(cfg, spent, today, space_budget.extra(slug, first),
                               estimate=(t.get("profile") or "") == "claude",
                               source=usage.source(usage.merge(*accs.values())))
        b["text"] = space_budget.text(b)
        self.budget_cache[slug] = (time.time(), b)
        return b

    def budget_watch(self, slug: str, b: dict):
        """Владельцу — на 80% и 100% запаса (раз за период; после пополнения — заново) и при потолке дня (раз в день);
        с кнопкой «+ добавить»."""
        t = tenants.load(slug) or {}
        title = t.get("title") or slug
        end = date.fromisoformat(b["end"]).strftime("%d.%m")
        msgs = []
        if (x := space_budget.warn_due(slug, b)) is not None:
            if x >= 1:
                msgs.append(f"💸 Запас пространства «{title}» исчерпан: ${b['spent']:.2f} из ${b['reserve']:.2f} "
                            f"(период до {end}). Тестировщик не может писать агенту до нового периода или пополнения.")
            else:
                msgs.append(f"⚠️ Пространство «{title}» потратило {round(b['pct'] * 100)}% запаса: ${b['spent']:.2f} "
                            f"из ${b['reserve']:.2f} (период до {end}). {b['text'][0].upper() + b['text'][1:]}.")
        today = time.strftime("%Y-%m-%d")
        if b["reason"] == "day" and self.budget_told.get(slug) != today:
            self.budget_told[slug] = today
            msgs.append(f"⏸ Пространство «{title}» дошло до потолка дня: ${b['today']:.2f} из ${b['day_cap']:.2f}. "
                        "Тестировщик продолжит завтра — или пополните запас.")
        kb = {"inline_keyboard": [[{"text": "➕ Добавить", "callback_data": f"bt:{slug}"}]]}
        for text in msgs:
            for chat in self.cfg.owners:
                try:
                    self.pult.api("sendMessage", chat_id=chat, text=text, reply_markup=kb)
                except (TelegramError, OSError) as e:
                    print("budget:", e, file=sys.stderr, flush=True)

    def check_budget(self, slug: str):
        """Тестировщик пишет, отвечает или открывает сессию: запас периода исчерпан (или потолок дня) — отказ
        (ValueError) с понятным текстом; владельцу — сообщения (budget_watch)."""
        b = self.space_budget(slug, fresh=True)
        if not b:
            return
        self.budget_watch(slug, b)
        if not b["over"]:
            return
        if b["reason"] == "day":
            raise ValueError(f"На сегодня потрачен потолок дня (${b['today']:.2f} из ${b['day_cap']:.2f}). Завтра "
                             "можно продолжить — владелец получил сообщение.")
        nxt = (date.fromisoformat(b["end"]) + timedelta(days=1)).strftime("%d.%m")
        raise ValueError(f"Запас пространства на период исчерпан (${b['spent']:.2f} из ${b['reserve']:.2f}). Владелец "
                         f"получил сообщение и может пополнить запас; новый период — с {nxt}.")

    def budget_add(self, slug: str, usd: float, by: int | None = None) -> dict:
        """«+ добавить» из панели владельца: пополнить запас текущего периода."""
        t = tenants.load(slug) or {}
        if not t.get("budget"):
            raise ValueError("у пространства нет бюджета — sudo bin/pult-tenant create <slug> --budget <USD>")
        first, _ = space_budget.period(t["budget"], date.today())
        space_budget.top_up(slug, usd, first, by)
        return self.space_budget(slug, fresh=True)

    def owner_join(self, w: dict) -> dict:
        """Владелец подключился к окну пространства (сам — «Подключиться» — или написал, ответил на вопрос)."""
        if not w.get("space"):
            raise ValueError("это не сессия демо-пространства")
        self.owner_seen[w["id"]] = time.time()
        return {"ok": True, "space": w["space"]}

    def space_task(self, slug: str, name: str, task: str, uid=None) -> dict:
        """«Поставить задачу» владельцем: новая сессия в пространстве с понятным именем; первое сообщение —
        задание (уходит, когда Claude в окне готов принять текст). Тестировщик видит её у себя этой сессией."""
        slug, name, task = tenants.check_slug(slug), name.strip()[:60], task.strip()
        if not tenants.enabled() or not tenants.load(slug):
            raise ValueError("нет такого пространства")
        if not name:
            raise ValueError("назовите сессию — так её увидит тестировщик")
        wid = self.new_in_space(slug, name, uid=uid)["id"]       # своя папка, как у сессий тестировщика
        self.owner_seen[wid] = time.time()
        if task:
            threading.Thread(target=self.first_message, args=(wid, task), daemon=True).start()
        return {"id": wid, "name": name}

    def first_message(self, wid: str, text: str, timeout: float = 90):
        """Дождаться Claude в новом окне и отправить первое сообщение (то же, что «Отправить» в панели)."""
        end, why = time.time() + timeout, "Claude не запустился"
        while time.time() < end:
            if w := self.window(wid):
                try:
                    with self.pult.via("panel"):
                        self.pult.to_claude(w, text)
                    return True
                except Exception as e:                    # не готов ещё — пробуем, пока не выйдет время
                    why = str(e)
            time.sleep(2)
        print(f"задание в {wid} не отправлено: {why}", flush=True)
        return False

    # терминал и расход пространству — открыты (владелец 20.11: «весь функционал, чтобы не было вырезано»; GAS-38):
    # терминал — за «режимом разработчика» и только своё пространство, расход — бюджет пространства, не владельца
    SPACE_HIDE = frozenset({"cap.audit_journal"})

    def space_info(self, uid) -> dict | None:
        """Пространство тестировщика для панели: имя, название, вид. Не тестировщик — None."""
        slug = self.people.tenant(uid)
        if not slug:
            return None
        t = tenants.load(slug) if tenants.enabled() else None
        return {"slug": slug, "title": (t or {}).get("title") or slug, "ready": t is not None,
                "persona": (t or {}).get("persona") or tenants.DEFAULT_PERSONA,
                "level": self.people.level(uid) or "tester"}

    FIRST_PROJECT = "Мой проект"

    def space_welcome(self, uid: int, slug: str, accept: bool = True, focus_rec: dict | None = None):
        """Вход по приглашению в пространство — сразу внутри (владелец 19.11: «онбординг простой — не спрашивать ни про
        страну, ни про что: если человек по ссылке попал — он уже проверен; он должен сразу начинать пользоваться»):
        страна — юрисдикция пространства, нет — ``country.DEFAULT_NEW`` (NL; 18.12), первая сессия «Мой проект» —
        если в пространстве ещё нет ни одной. Условия: ``accept`` — отмечены приглашением (так было с 19.11); без
        него (вход по ссылке, 18.12) — видимая строка в панели, согласие — первое действие (``people.terms_by_use``).
        Сбой сессии не мешает входу."""
        t = tenants.load(slug) or {}
        if accept:
            self.people.accept(uid)
        self.people.set_country(uid, chosen=country.for_new(t.get("jurisdiction")))   # выбор страны не показываем
        try:
            with self.tmux.all_spaces():
                if not self.space_windows(slug) and not space_sessions.listing(slug):
                    self.new_in_space(slug, self.FIRST_PROJECT, uid=uid, focus_rec=focus_rec)
        except Exception as e:                          # sudo, tmux, диск — вход всё равно состоялся
            print(f"пространство {slug}: первая сессия не открылась: {e}", file=sys.stderr, flush=True)

    # ---------- сессии пространства: закрыть, продолжить, удалить в корзину (space_sessions.py) ----------
    def space_windows(self, slug: str) -> list[dict]:
        return [w for w in self.tmux.windows() if w.get("space") == slug]

    def space_list(self, slug: str) -> dict:
        """Закрытые сессии (папки без окна) и корзина — для «Закрытые» в панели тестировщика."""
        open_paths = {w.get("path", "") for w in self.space_windows(slug)} | space_sessions.open_paths(slug)
        drafts = self.space_drafts().get(slug, {})
        closed = [{**x, "draft": bool(drafts.get(x["folder"]))} for x in space_sessions.closed(slug, open_paths)]
        return {"closed": [{k: v for k, v in x.items() if k != "path"} for x in closed],
                "trash": space_sessions.trash_list(slug), "chat_trash": space_sessions.chat_trash_list(slug),
                "keep_days": space_sessions.KEEP_DAYS}

    def space_drafts(self) -> dict:
        try:
            return json.loads((self.cfg.data / "space-drafts.json").read_text())
        except (OSError, ValueError):
            return {}

    def space_draft_set(self, slug: str, folder: str, text: str):
        d = self.space_drafts()
        if text:
            d.setdefault(slug, {})[folder] = text[:20000]
        else:
            d.get(slug, {}).pop(folder, None)
        webauth.write_private(self.cfg.data / "space-drafts.json", json.dumps(d, ensure_ascii=False))

    def space_close(self, slug: str, wid: str, force: bool = False) -> dict:
        """«Закрыть»: агент выходит штатно, окно закрывается; папка, файлы и разговор остаются. Агент работает —
        без ``force`` не закрываем (``busy``: панель спросит «прервать работу?»). Черновик из поля — сохраняем."""
        w = self.tmux.window(wid)
        if not w or w.get("space") != slug:
            raise LookupError("окна уже нет")
        folder = os.path.basename(w.get("path", ""))
        if not harness.is_agent(w):                          # Claude уже вышел — окно с оболочкой просто закрыть
            self.tmux.kill(wid)
            return {"result": "closed", "folder": folder, "draft": ""}
        if not force and BUSY.search("\n".join(self.tmux.screen(wid, 40))):
            return {"result": "busy", "folder": folder}
        r = self.pult.quit_ex(w)
        if r["result"] == "busy" and force:               # не вышел за 20 с — закрываем окно (разговор в журнале)
            self.tmux.kill(wid)
            r["result"] = "closed"
        if r.get("draft"):
            self.space_draft_set(slug, folder, r["draft"])
        return {"result": r["result"], "folder": folder, "draft": r.get("draft", "")}

    def space_resume(self, slug: str, folder: str, uid=None, focus_rec: dict | None = None) -> dict:
        """«Продолжить»: окно в папке сессии — ``claude --continue`` (тот же разговор); черновик — обратно в поле."""
        self._verify_paid_launch(self._space_profile(slug), uid, focus_rec=focus_rec, tenant_slug=slug)
        path = space_sessions.check_folder(slug, folder)
        if any(w.get("path") == str(path) for w in self.space_windows(slug)) or space_sessions.is_open(slug, path):
            raise ValueError("эта сессия уже открыта")
        if folder not in {x["folder"] for x in space_sessions.listing(slug)}:
            raise LookupError("нет такой сессии")
        args = "--continue" if space_sessions.has_history(slug, path) else ""
        args = (repos.flags(self.pult.state(), str(path)) + " " + args).strip()   # подключённые репозитории
        prof = self.space_profile(slug, uid)
        if prof in ALT_AGENTS:                           # открыт только Gemini / Codex: новый разговор в той же папке
            raw, args = ALT_AGENTS[prof].new_window(slug, folder, str(path)), ""
        else:
            raw = tenants.new_window(slug, folder, str(path), args=args, **({"profile": prof} if prof else {}))
        draft = self.space_drafts().get(slug, {}).get(folder, "")
        if draft:
            self.space_draft_set(slug, folder, "")
        return {"id": spaces.wid_of(slug, raw), "draft": draft, "continued": bool(args)}

    def space_profile(self, slug: str, uid=None, want: str = "") -> str:
        """Поставщик окна пространства для человека ``uid`` («Люди» → «Поставщики», владелец 18.12): ``want`` (метка
        окна), если он есть в пространстве и открыт человеку, иначе профиль пространства, иначе первый открытый из тех,
        что есть в пространстве. "" — профиль пространства (как было). Открытого нет — отказ."""
        t = tenants.load(slug) or {}
        try:
            own = t.get("profile") or tenants.default_profile(t.get("jurisdiction", ""))
        except ValueError:
            own = ""
        shut = self.person_closed(uid) if uid is not None else set()
        found = None
        # чат на своём поставщике, а человеку что-то закрыто: этот поставщик ещё есть в пространстве и открыт ему?
        # Без ограничений — как было: окно поднимается с профилем пространства (без проверки ключей от его имени)
        if want and want != own and (shut or want in ALT_AGENTS):   # Gemini, Codex — другие программы: проверить всегда
            found = space_models.choices(slug, self.cfg.models, closed=shut)
            if any(p["id"] == want for p in found):
                return want
        if own not in shut:
            return ""
        found = space_models.choices(slug, self.cfg.models, closed=shut) if found is None else found
        if not found:
            raise ValueError(CLOSED_PROVIDER)
        return "" if found[0]["id"] == own else found[0]["id"]

    def space_choices(self, slug: str, uid=None) -> list[dict]:
        """Поставщики и модели пространства, открытые человеку ``uid`` («Люди» → «Поставщики»)."""
        shut = self.person_closed(uid) if uid is not None else set()
        return space_models.choices(slug, self.cfg.models, closed=shut)

    def space_launchable(self, slug: str, uid=None) -> list[dict]:
        """То же, но только то, что человеку разрешено ЗАПУСТИТЬ (``paid_access``: личный Claude Max не передаётся,
        платные модели — по галочке владельца): в окне выбора нет пунктов, которые потом откажут."""
        out = []
        for p in self.space_choices(slug, uid):
            try:
                self._verify_paid_launch(p["id"], uid, tenant_slug=slug)
            except ValueError:
                continue
            out.append(p)
        return out

    def space_pick(self, slug: str, uid=None, profile: str = "", model: str = "") -> tuple[str, str]:
        """Выбор поставщика и модели НОВОГО чата (окно «Чем работать»): только из ``space_choices`` — чужого и закрытого
        человеку нет. Пусто — как было (профиль пространства). Модель пуста — по умолчанию поставщика."""
        if not profile:
            return "", ""
        found = self.space_launchable(slug, uid)
        if not any(p["id"] == profile for p in found):
            raise ValueError("этого поставщика в пространстве нет — выберите из списка")
        if model:
            space_models.check(found, profile, model)
        return profile, ("" if profile == space_agy.MARK else model)

    # ---------- модель чата пространства — амбассадору (владелец 18.12, space_models.py) ----------
    def space_models(self, slug: str, w: dict | None, uid=None) -> dict:
        """Из чего выбрать модель чата ``w`` и что сейчас: поставщик и модель, с которыми запущено окно; закрытого
        человеку («Поставщики») в списке нет. ``w`` нет — выбор для НОВОГО чата: только то, что человеку можно запустить
        (``space_launchable``), «сейчас» пусто."""
        if w is None:
            return {"profiles": self.space_launchable(slug, uid), "profile": "", "model": "", "effort": "",
                    "connect": self.space_connectable(slug, uid)}
        shut = self.person_closed(uid) if uid is not None else set()
        return {"profiles": space_models.choices(slug, self.cfg.models, closed=shut),
                "connect": space_models.connectable(slug, closed=shut),
                "profile": w.get("profile") or w.get("mark") or "claude", "effort": w.get("asked_effort") or "",
                "model": "" if w.get("asked") == "default" else w.get("asked") or ""}   # «default» — окна #714

    def space_connectable(self, slug: str, uid=None) -> list[dict]:
        return space_models.connectable(slug, closed=self.person_closed(uid) if uid is not None else set())

    SWITCHING: ClassVar[set] = set()                    # окна пространств, которым сейчас меняют модель
    SWITCH_LOCK: ClassVar[threading.Lock] = threading.Lock()

    def space_model(self, slug: str, w: dict, profile: str, model: str, keep: bool = True,
                    force: bool = False, uid=None, effort: str = "") -> dict:
        """Сменить модель чата пространства: тот же разговор (``--resume`` его журнала; чат ещё пуст — та же метка;
        метки нет — ``--continue`` папки) с выбранным поставщиком и моделью. Прежний Claude выходит штатно
        (``leave``: фоновые задачи — только с ``force``), новое окно — в той же папке под тем же именем; набранное в
        поле — обратно человеку. Два выбора сразу (второй телефон, двойное касание) — второй получает отказ, а не
        второе окно того же чата."""
        with self.SWITCH_LOCK:
            if w["id"] in self.SWITCHING:
                raise ValueError("этот чат уже переключают — подождите минуту и попробуйте ещё раз")
            self.SWITCHING.add(w["id"])
        try:
            return self._space_model(slug, w, profile, model, keep, force, uid, effort)
        finally:
            with self.SWITCH_LOCK:
                self.SWITCHING.discard(w["id"])

    def _space_model(self, slug: str, w: dict, profile: str, model: str, keep: bool, force: bool, uid=None,
                     effort: str = "") -> dict:
        shut = self.person_closed(uid) if uid is not None else set()
        found = space_models.choices(slug, self.cfg.models, closed=shut)
        space_models.check(found, profile, model)
        space_models.check_effort(found, profile, effort)
        effort = "" if effort == "auto" else effort
        was = next((m for m in ALT_AGENTS if m in (w.get("mark"), w.get("harness"))), "")
        if profile in ALT_AGENTS or was:
            return self._space_switch_agent(slug, w, profile, model, keep, force, was, effort)
        home = tenants.paths(slug)["claude"]
        sid = transcripts.valid_sid(w.get("sid")) if keep else ""
        said = bool(sid) and (transcripts.project_dir(w["path"], home) / f"{sid}.jsonl").exists()
        if said:                                        # журнал — в формат нового поставщика (без 400/422)
            sid = self._space_handoff(slug, w, sid, home, profile)
        # своя метка — свой разговор: есть журнал — продолжаем его; журнала нет (чат ещё пуст) — та же метка, а не
        # «последний разговор папки» (там может быть чужой чат того же проекта); метки нет (старое окно) — папка
        tail = (f"--resume {sid}" if said else f"--session-id {sid}" if sid else
                "--continue" if keep and space_sessions.has_history(slug, w["path"]) else "")
        # продолженный разговор остаётся на своей модели (code.claude.com/docs/en/model-config: «keeps the model it was
        # saved on»): у Claude модель всегда явная (``choices`` — без «Авто»); у профиля с ключом «Авто» задаёт его файл
        # настроек (ANTHROPIC_MODEL) — флаг не нужен
        args = " ".join(x for x in (repos.flags(self.pult.state(), w["path"]).strip(),
                                    f"--model {shlex.quote(model)}" if model else "", effort_flag(effort).strip(), tail)
                        if x)
        draft = "" if w.get("stopped") else self.pult.unsent_draft(w)
        self.leave(w, force)
        try:
            raw = tenants.new_window(slug, w["name"], w["path"], args=args, profile=profile, sid=sid)
        except (OSError, RuntimeError) as e:            # прежнее окно уже закрыто — сказать, где чат
            raise ValueError(f"новое окно не открылось: {e}. Переписка цела — чат в «Закрытых», нажмите "
                             "«Продолжить»" + (f". В поле было набрано: {draft}" if draft else "")) from e
        self.space_claude_check(slug, raw)
        return {"id": spaces.wid_of(slug, raw), "profile": profile, "model": model,
                "continued": said or tail == "--continue",
                **({"draft": draft} if draft else {})}

    def _space_handoff(self, slug: str, w: dict, sid: str, home, profile: str) -> str:
        """Журнал разговора окна — в формате поставщика ``profile`` (``transcripts.handoff_build``, правило всех смен
        поставщика). Писать в папку журналов пространства может только его пользователь — запись через
        ``space_login.write_journal``. Менять нечего или не вышло — прежний ``sid`` (разговор продолжается как был)."""
        try:
            built = transcripts.handoff_build(w["path"], sid, home, profile)
            if not built:
                return sid
            space_login.write_journal(slug, tenants.tmux_of(slug), built[2], built[1])
            return built[0]
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
            print(f"журнал для смены модели в {slug}:", e, flush=True)
            return sid

    def _space_switch_agent(self, slug: str, w: dict, profile: str, model: str, keep: bool, force: bool,
                            was: str, effort: str = "") -> dict:
        """Смена с участием Gemini (Antigravity) или Codex. ``was`` — метка прежней программы окна или "".
        Та же программа — тот же разговор (``--conversation`` / ``codex resume``); Claude ↔ Gemini/Codex и Gemini ↔
        Codex — переноса разговора пока нет: новая программа начинает новый в той же папке, Claude продолжает свой
        прежний разговор папки (``--continue``), если он был."""
        was = _was(was)
        draft = "" if w.get("stopped") else self.pult.unsent_draft(w)
        old_sid = self.space_window_sid(w)              # до закрытия окна: связь нового чата с прежним
        sid = transcripts.valid_sid(w.get("sid")) if keep and was else ""
        # Gemini → Gemini продолжает свой разговор (--conversation); иначе новый агент прежнего разговора не видит —
        # передаём его сами (``space_context``): последние сообщения в первый ход нового агента
        same = bool(was) and was == profile and bool(sid)
        carry = self.space_context(slug, w, old_sid) if keep and not same else ""
        self.leave(w, force)
        try:
            if profile in ALT_AGENTS:
                raw = ALT_AGENTS[profile].new_window(slug, w["name"], w["path"], sid=sid if same else "", model=model,
                                                     effort=effort)
                continued = same
            else:                                       # Gemini/Codex → Claude: прежний разговор Claude этой папки
                continued = keep and space_sessions.has_history(slug, w["path"])
                args = " ".join(x for x in (repos.flags(self.pult.state(), w["path"]).strip(),
                                            f"--model {shlex.quote(model)}" if model else "",
                                            effort_flag(effort).strip(), "--continue" if continued else "") if x)
                raw = tenants.new_window(slug, w["name"], w["path"], args=args, profile=profile)
        except (OSError, RuntimeError) as e:
            raise ValueError(f"новое окно не открылось: {e}. Переписка цела — чат в «Закрытых», нажмите "
                             "«Продолжить»" + (f". В поле было набрано: {draft}" if draft else "")) from e
        prev = self._switch_prev({**w, "sid": w.get("sid") or old_sid}, profile, was)
        self.space_chain_move(w, spaces.wid_of(slug, raw), prev)
        if prev:                                        # новый агент продолжает чат: лента покажет обе части
            with contextlib.suppress(OSError, RuntimeError, ValueError):
                tenants.tmux_of(slug).set_prev(raw, prev)
        if profile not in ALT_AGENTS:
            self.space_claude_check(slug, raw)
        if carry:
            self._deliver_handoff(spaces.wid_of(slug, raw), carry, "handoff")
        return {"id": spaces.wid_of(slug, raw), "profile": profile, "model": model, "continued": continued,
                **({"draft": draft} if draft else {})}

    def space_context(self, slug: str, w: dict, old_sid: str) -> str:
        """Первый ход нового агента в пространстве: переписка до смены модели — последние сообщения, без секретов
        (``handoff.format_context``), с пометкой, что это разговор до смены. Данные пространства не покидают его
        сервера: берутся из журналов окна на месте и уходят только его же новому агенту. Пусто — переписки нет."""
        home = tenants.paths(slug)["claude"]
        wc = {**w, "sid": old_sid}
        try:
            if wc.get("prev") and wc["prev"] != old_sid:
                items = self.space_feed(wc, home, 10**6, None)[0]     # у окна уже была смена — вся цепочка по времени
            else:
                items = harness.of(wc).history(w["path"], 10**6, home=home, sid=old_sid)[0] if old_sid else []
        except (OSError, ValueError, LookupError, sqlite3.Error):
            return ""
        body = handoff.format_context(items, from_title=harness.of(w).title, max_chars=self.CARRY_CHARS)
        if not body:
            return ""
        was = harness.of(w).title
        return (f"{handoff.MARK} Это разговор до смены модели (переключили с {was}): вы продолжаете его "
                f"с того места, где он остановился. Прочитайте переписку ниже — это контекст, помните из неё всё. "
                f"Ответьте одной короткой фразой, что готовы продолжать. {handoff.QUIET}\n\n{body}")

    CARRY_CHARS = 7000                                  # знаков переписки в первом ходе нового агента

    CHAINS = "space-chains.json"

    def _chains(self) -> dict:
        with contextlib.suppress(OSError, ValueError):
            d = json.loads((self.cfg.data / self.CHAINS).read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        return {}

    def space_chain(self, w: dict) -> list[str]:
        """Сессии прежних агентов окна по порядку (последняя — ``prev`` окна). Записи нет или она устарела — только
        ``prev``: номер окна мог достаться другому чату после перезапуска tmux."""
        prev = str(w.get("prev") or "")
        got = [str(x) for x in self._chains().get(str(w.get("id")), []) if isinstance(x, str)]
        return got if got and got[-1] == prev else ([prev] if prev else [])

    def space_chain_move(self, old: dict, new_id: str, prev: str):
        """Окно сменило агента: цепочка прежнего окна плюс его сессия — записью нового окна."""
        with self.SWITCH_LOCK:
            d = self._chains()
            chain = [x for x in self.space_chain(old) if x != prev]
            if prev:
                chain.append(prev)
            d.pop(str(old.get("id")), None)
            if chain:
                d[new_id] = chain[-40:]
            with contextlib.suppress(OSError):
                webauth.write_private(self.cfg.data / self.CHAINS, json.dumps(d, ensure_ascii=False))

    def warm_agy_models(self):
        """Список ``agy models`` — заранее: у владельца и у каждого пространства с готовым Gemini, у кого его ещё нет
        (штаб 19.12: первые минуты чата в листе были только «Авто»). Пока кэш свежий, не трогаем; обновляет сам кэш."""
        with contextlib.suppress(OSError, ValueError, RuntimeError):
            agy_journal.levels()                                  # уровни усилия — у самой программы
        if agy_journal.warm_due(("owner",), agy_journal._bg.peek(agy_journal.models_key()) is not None):
            with contextlib.suppress(OSError, ValueError, RuntimeError):
                agy_journal.models_cached()                       # у владельца — кэш на час
        for slug in spaces.Routed.ready_slugs():
            if space_agy.ready(slug) and agy_journal.warm_due(
                    ("space", slug), agy_journal._bg.peek(("space-models", slug)) is not None):
                space_agy.models(slug)                            # нет входа или сети — пауза 1, 5, 15, 30 минут

    def space_window_sid(self, w: dict) -> str:
        """Разговор окна пространства. Метки сессии у окна нет (пространство метку не ставит), а ``/proc`` процесса
        другого пользователя пульту закрыт (стенд 19.12: лента Gemini после смены была пустой): Claude — свежий
        журнал папки, не занятый другим окном; другой агент — привязка ``harness.bind`` по времени запуска, иначе —
        новейший разговор папки, не занятый другим окном. Чужой разговор не берём. Только чтение."""
        if sid := transcripts.valid_sid(w.get("sid")):
            return sid
        slug, h = str(w.get("space") or ""), harness.of(w)
        if not slug or not w.get("path"):
            return ""
        if h.name == "claude":
            jdir = transcripts.project_dir(str(w["path"]), tenants.paths(slug)["claude"])
            return self.window_journal_sid(slug, w, jdir)
        if h.name not in harness.JOURNAL_ONLY:
            return ""
        wins = self.space_windows(slug)
        deliv = getattr(self.pult, "deliv", None)
        if w.get("born") and (sid := harness.bind(w, wins, deliv.recent if deliv else None)):
            return sid
        taken = {str(x.get("sid") or "") for x in wins if x["id"] != w["id"]}
        rivals = [x for x in wins if x["id"] != w["id"] and x.get("path") == w["path"] and not x.get("sid")
                  and harness.of(x).name == h.name]
        found = [c for c in h.started(str(w["path"]), 0, tenants.paths(slug)["claude"]) if c[0] not in taken]
        return max(found, key=lambda c: c[1])[0] if found and not rivals else ""

    @staticmethod
    def _switch_prev(w: dict, profile: str, was: str) -> str:
        """Чей разговор продолжает новое окно: при смене агента — прежняя сессия окна; Gemini → Gemini (Codex → Codex)
        — та, что была прежней у окна (общей ленте нужна вся цепочка, а не только нынешняя сессия)."""
        was = _was(was)
        if profile in ALT_AGENTS and was == profile:
            return str(w.get("prev") or "")
        return str(w.get("sid") or w.get("prev") or "")

    def space_delete(self, slug: str, folder: str, confirm: str) -> dict:
        """«Удалить»: только закрытую сессию и только с именем во втором подтверждении — в корзину на KEEP_DAYS."""
        path = space_sessions.check_folder(slug, folder)
        if confirm != folder:
            raise ValueError("для удаления введите имя сессии точно")
        if any(w.get("path") == str(path) for w in self.space_windows(slug)) or space_sessions.is_open(slug, path):
            raise ValueError("сессия открыта — сначала закройте её")
        out = space_sessions.trash(slug, folder)
        self.space_draft_set(slug, folder, "")
        return {**out, "keep_days": space_sessions.KEEP_DAYS}

    def space_changed(self, slug: str) -> None:
        """Состав проектов или чатов пространства изменился (удаление, возврат, перенос): список папок
        (``space_projects.listing``, кэш ``LIST_TTL`` = 20 с) и готовый ответ «Проекты» — заново, сразу."""
        space_projects.forget(slug)
        self._proj = (0.0, {})
        resp = getattr(self, "resp", None)
        if resp is not None:
            resp.clear()

    def space_trash(self, slug: str, kind: str, folder: str = "", wid: str = "", sid: str = "") -> dict:
        """«Удалить» в пространстве одним действием (T188): ``chat`` — журнал одного чата (окно ``wid`` или завершённый
        чат ``folder`` + ``sid``) в корзину чатов, проект и файлы остаются; ``project`` — папка проекта со всеми чатами
        в корзину проектов. Открытые окна закрываются (работа прерывается), черновик из поля сохраняется. Навсегда
        ничего не стирается: корзина ``KEEP_DAYS`` дней, «Вернуть» — ``space_restore`` / ``space_chat_restore``."""
        if kind == "project":
            path = space_sessions.check_folder(slug, folder)
            closed = 0
            for w in self.space_windows(slug):
                if w.get("path") == str(path) or str(w.get("path", "")).startswith(str(path) + "/"):
                    self.space_close(slug, w["id"], True)
                    closed += 1
            if space_sessions.is_open(slug, path):
                raise ValueError("в проекте ещё работает окно — закройте его и повторите")
            out = space_sessions.trash(slug, folder)
            self.space_draft_set(slug, folder, "")
            return {**out, "kind": "project", "keep_days": space_sessions.KEEP_DAYS, "closed": closed}
        if kind != "chat":
            raise ValueError("неизвестное действие")
        if wid:
            w = self.tmux.window(wid)
            if not w or w.get("space") != slug:
                raise LookupError("окна уже нет")
            folder = os.path.basename(w.get("path", ""))
            path = space_sessions.check_folder(slug, folder)
            if space_agy.MARK in (w.get("mark"), w.get("harness")):      # чат Gemini: метка в корзине
                cid = agy_journal.valid_sid(w.get("sid") or w.get("tag") or w.get("prev"))
                self.space_close(slug, wid, True)
                if not cid:
                    return {"id": None, "until": None, "kind": "chat", "empty": True, "title": "",
                            "keep_days": space_sessions.KEEP_DAYS}
                out = space_sessions.trash_agy_chat(slug, folder, cid, w.get("name", ""), chain=self.space_chain(w))
                return {**out, "kind": "chat", "keep_days": space_sessions.KEEP_DAYS, "title": w.get("name", ""),
                        "agy": True}
            jdir = transcripts.project_dir(str(path), tenants.paths(slug)["claude"])
            sid = transcripts.valid_sid(w.get("sid") or w.get("prev")) or self.window_journal_sid(slug, w, jdir)
            have = bool(sid) and (jdir / f"{sid}.jsonl").is_file()
            self.space_close(slug, wid, True)        # окно закрываем после того, как журнал найден (агент допишет его)
            if not have:                             # разговора ещё нет — удалять нечего: чат просто закрыт
                return {"id": None, "until": None, "kind": "chat", "empty": True, "title": "",
                        "keep_days": space_sessions.KEEP_DAYS}
        path = space_sessions.check_folder(slug, folder)
        if not transcripts.valid_sid(sid):
            raise LookupError("у чата нет журнала — удалять нечего")
        title = ""
        with contextlib.suppress(OSError):
            jdir = transcripts.project_dir(str(path), tenants.paths(slug)["claude"])
            title = projects.title_of(jdir / f"{sid}.jsonl")
        out = space_sessions.trash_chat(slug, folder, sid, title)
        return {**out, "kind": "chat", "keep_days": space_sessions.KEEP_DAYS, "title": title}

    def space_chat_move(self, slug: str, wid: str, pid: str, uid=None) -> dict:
        """«Перенести в проект…» чата пространства: тот же разговор продолжается в папке другого проекта своего
        пространства (0015: как у владельца). Порядок безопасный: окно закрывается штатно → копия журнала от имени
        пользователя пространства, сверка → окно открывается в новой папке с ``--resume`` → только после этого старый
        журнал уходит в корзину чатов (30 дней). Ошибка на любом шаге — прежнее окно открывается обратно, ничего не
        потеряно. Идёт ход — отказ «чат отвечает» (отложенного переноса, как у владельца, в пространстве пока нет)."""
        w = self.tmux.window(wid)
        if not w or w.get("space") != slug:
            raise LookupError("окна уже нет")
        if not harness.is_agent(w) or harness.of(w).name != harness.DEFAULT:
            raise ValueError("переносить можно только чаты Claude Code")
        _, dst_folder, dst = space_projects.parse(pid, slug)
        src_folder = os.path.basename(w.get("path", ""))
        if dst_folder == src_folder:
            raise ValueError("чат уже в этом проекте")
        claude = tenants.paths(slug)["claude"]
        jdir = transcripts.project_dir(str(space_sessions.check_folder(slug, src_folder)), claude)
        # id разговора: метка окна, id живого процесса, прежний; сразу после переноса у нового окна «живой» id ещё не
        # тот, что в журнале — берём первый, чей журнал есть в папке («Отменить» должно работать с первой секунды)
        def has(s: str) -> bool:                    # файл виден пульту — или есть по проверке от имени пространства
            return (jdir / f"{s}.jsonl").is_file() or space_sessions.has_journal(slug, src_folder, s)
        sid = next((s for c in (w.get("sid"), w.get("tag"), w.get("prev"))
                    if (s := transcripts.valid_sid(c)) and has(s)), "") or self.window_journal_sid(slug, w, jdir)
        if not sid or not has(sid):
            raise ValueError("у чата ещё нет разговора — напишите первое сообщение, потом переносите")
        if any(x["id"] != w["id"] and transcripts.valid_sid(x.get("sid") or x.get("prev")) == sid
               for x in self.space_windows(slug)):
            raise ValueError("этот разговор открыт ещё и в другом окне — закройте его, потом переносите")
        if self.turn_busy(w):
            raise ValueError("чат сейчас отвечает — подождите, пока закончит, и перенесите")
        if not space_sessions.exists(slug, dst):                     # до закрытия окна: что можно проверить — проверяем
            raise LookupError(space_projects.NOT_FOUND)
        # «Корзина А» и «Корзина Б» — один каталог журналов (Claude Code заменяет всё, кроме латиницы и цифр, на «-»):
        # журнал уже там, переносить файл не нужно — чат просто открывается в другой папке с тем же ``--resume``
        same = transcripts.project_dir(str(dst), claude) == jdir
        if not same and (transcripts.project_dir(str(dst), claude) / f"{sid}.jsonl").exists():
            raise ValueError("в новой папке уже есть журнал этого разговора — перенос остановлен, ничего не изменено")
        title = ""
        with contextlib.suppress(OSError):
            title = projects.title_of(jdir / f"{sid}.jsonl")
        prof = w.get("profile") or w.get("mark") or ""

        def open_at(path, extra: str):
            flags = repos.flags(self.pult.state(), str(path)).strip()
            args = " ".join(x for x in (flags, f"--resume {sid}", extra) if x)
            return tenants.new_window(slug, w["name"], str(path), args=args, profile=prof, sid=sid)

        r = self.space_close(slug, wid, False)
        if r.get("result") == "busy":
            raise ValueError("чат сейчас отвечает — подождите, пока закончит, и перенесите")
        try:
            if not same:
                space_sessions.move_journal(slug, src_folder, dst_folder, sid)
        except (RuntimeError, ValueError, OSError) as e:
            raw = open_at(w.get("path", ""), "")                     # ничего не изменено — чат на прежнем месте
            raise ValueError(f"не перенёс: {e}. Чат остался на месте ({spaces.wid_of(slug, raw)})") from e
        try:
            raw = open_at(dst, "")
        except (RuntimeError, ValueError, OSError) as e:
            with contextlib.suppress(RuntimeError, ValueError, OSError):
                if not same:
                    space_sessions.drop_journal(slug, dst_folder, sid)   # копию убираем, оригинал на месте
            raw = open_at(w.get("path", ""), "")
            raise ValueError(f"не перенёс: {e}. Чат остался на месте ({spaces.wid_of(slug, raw)})") from e
        warn = ""
        try:
            if not same:   # старый журнал — страховочная копия на 30 дней: в списке корзины её нет (чат перенесён)
                space_sessions.trash_chat(slug, src_folder, sid, title, hidden=True)
        except (RuntimeError, ValueError, LookupError, OSError) as e:
            warn = f"старая копия журнала осталась в прежнем проекте: {e}"
        with contextlib.suppress(RuntimeError, OSError, ValueError):
            tenants.tmux_of(slug).set_sid(raw, sid)                  # метка разговора сразу: лента и «Отменить»
        if r.get("draft"):
            self.space_draft_set(slug, dst_folder, r["draft"])
        return {"id": spaces.wid_of(slug, raw), "project": pid, "project_name": dst_folder,
                "from": space_projects.pid_of(slug, src_folder), "from_name": src_folder,
                **({"warn": warn} if warn else {})}

    def window_journal_sid(self, slug: str, w: dict, jdir) -> str:
        """Окно пространства без метки сессии (создано через /api/new): его журнал — самый новый в папке окна из
        незанятых другими окнами (не запуск ``claude -p``). Нет — ""."""
        taken = {transcripts.valid_sid(x.get("sid") or x.get("prev")) for x in self.space_windows(slug)
                 if x["id"] != w["id"]}
        files = [f for f in transcripts.transcripts(str(w.get("path", "")), tenants.paths(slug)["claude"])
                 if transcripts.valid_sid(f.stem) and f.stem not in taken
                 and transcripts.readable(f) and not transcripts.is_batch(f)]
        return max(files, key=lambda f: f.stat().st_mtime).stem if files else ""

    def space_chat_trash(self, slug: str) -> dict:
        """Корзина чатов пространства в том же виде, что у владельца (``chat_trash_list``): один адрес
        ``/api/chat/trash`` (0015). Проект — ``s:<имя>:<папка>``, «осталось дней» и «скоро удалится» — те же правила."""
        now = time.time()
        items = [{**chat_trash.public(x["id"], {"sid": x["sid"], "title": x["title"] or x["folder"], "at": x["deleted"],
                                                 "project": space_projects.pid_of(slug, x["folder"])}, now),
                  "project_name": x["folder"], **({"agy": True} if x.get("agy") else {})}
                 for x in space_sessions.chat_trash_list(slug)]
        return {"trash": items, "hidden": [], "keep_days": chat_trash.KEEP_DAYS, "warn_days": chat_trash.WARN_DAYS}

    def space_chat_restore(self, slug: str, tid: str) -> dict:
        out = space_sessions.chat_restore(slug, tid)
        if out.get("agy"):                              # чат Gemini: открываем окно agy с тем же разговором
            raw = space_agy.new_window(slug, out["title"] or out["folder"],
                                       str(space_sessions.check_folder(slug, out["folder"])), sid=out["sid"])
            new_id = spaces.wid_of(slug, raw)
            chain = [x for x in out.get("chain") or [] if transcripts.valid_sid(x)]
            if chain:                                   # лента — как была: сессии прежних агентов чата и «чей разговор»
                with self.SWITCH_LOCK:
                    d = self._chains()
                    d[new_id] = chain[-40:]
                    with contextlib.suppress(OSError):
                        webauth.write_private(self.cfg.data / self.CHAINS, json.dumps(d, ensure_ascii=False))
                with contextlib.suppress(OSError, RuntimeError, ValueError):
                    tenants.tmux_of(slug).set_prev(raw, chain[-1])
            out = {**out, "id": new_id}
        return out

    def space_restore(self, slug: str, tid: str) -> dict:
        return {"folder": space_sessions.restore(slug, tid)}
