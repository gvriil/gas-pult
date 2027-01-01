"""Фокус-ссылки: ссылка на сессию, на проект, демо-ссылка (ответ гостя на вопрос Claude), «Ссылка на пространство»,
проверка ссылки и её окна, «Отправить себе в Telegram»; мост компьютера для фокус-пользователя и мост пространства
(``bridge_*``, ``bridge_space*``) — чьи устройства видит агент окна.

Часть класса ``webapp.Panel`` (модульный монолит, docs/MONOLITH-PLAN.md п.3.1): методы перенесены как есть, ``self`` —
тот же ``Panel``.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import re
import secrets
import threading
import time
from typing import ClassVar

from gas_pult import (
    access,
    brand,
    emailcode,
    executors,
    focus,
    gate,
    harness,
    lab,
    projects,
    qr,
    tenants,
    transcripts,
    webauth,
)
from gas_pult.humanize import DIALOG


class FocusPart:
    """Фокус-ссылки, демо-ссылка, ссылка на пространство и мост (примесь к ``Panel``)."""

    FOCUS_BASE = re.compile(r"^https?://[A-Za-z0-9.:\[\]-]{1,200}$")

    def focus_new(self, wid: str, by, base: str, proj: str = "", mode: str = "", person: int | None = None) -> dict:
        """«Фокус-ссылка» из меню сессии (владелец): ссылка ``…/#focus=<токен>`` — токен показывается один раз.
        ``proj`` — «Фокус-ссылка на проект» из меню проекта: все его сессии, окна у ссылки нет.
        ``mode="demo"`` — «Демо-ссылка»: несколько устройств, только просмотр и выбор вариантов (focus.py)."""
        if mode not in ("", focus.DEMO):
            raise ValueError("неизвестный вид ссылки")
        if proj:
            p = self.own_project(proj, person)               # не владелец — только свой проект
            w = {"id": "", "path": p["path"], "name": p["name"]}
        else:
            with self.tmux.all_spaces() if person is None else contextlib.nullcontext():
                w = self.tmux.window(str(wid or ""))
            if not w or (person is not None and str(w.get("by") or "") != str(person)):   # не владелец — своё окно
                raise LookupError("окна уже нет")
            if gate.hidden(harness.of(w).name, {}):                  # Antigravity: у гостя нет своего входа Google
                raise ValueError("Antigravity по ссылке недоступен: окно работает под вашим аккаунтом Google")
        base = (self.public_url or base or "").rstrip("/")
        if not self.FOCUS_BASE.match(base):
            raise ValueError("не знаю адрес панели снаружи — откройте панель по её адресу и повторите")
        f = self.focus.new(w, by, proj=proj or None, mode=mode)
        return {"url": f"{base}/#focus={f['token']}", "id": f["id"], "exp": f["exp"], "name": w["name"],
                "proj": proj or None, **({"mode": focus.DEMO, "max": focus.DEMO_MAX} if mode else {})}

    def focus_space(self, slug: str, by, base: str, ttl: str = "7d", limit: int = 3, rights: str = "full",
                    name: str = "", audience: str = "client", recipient: str = "") -> dict:
        """«Ссылка на пространство» (владелец, GAS-38): полная панель пространства ``slug`` — как у его тестировщика.
        Срок ``ttl`` (``focus.SPACE_TTLS``), устройств ``limit`` (1, 3, 0 — без ограничения), права «full» / «read»."""
        slug = tenants.check_slug(slug)
        t = tenants.load(slug) if tenants.enabled() else None
        if t is None:
            raise LookupError("пространства нет")
        if ttl not in focus.SPACE_TTLS:
            raise ValueError("срок: 1h, 1d, 7d, 30d или none")
        if limit not in focus.SPACE_MAX:
            raise ValueError("устройств: 1, 3 или 0 — без ограничения")
        if rights not in ("full", "read"):
            raise ValueError("права: full или read")
        if audience not in ("client", "self"):
            raise ValueError("для кого: client или self")
        base = (self.public_url or base or "").rstrip("/")
        if not self.FOCUS_BASE.match(base):
            raise ValueError("не знаю адрес панели снаружи — откройте панель по её адресу и повторите")
        title = str(name or "").strip()[:60] or t.get("title") or slug
        if recipient:                      # защищённая ссылка (GAS-90): только человеку пульта с почтой и ключом входа
            addr = emailcode.normalize(recipient)
            uid = self.people.by_email(addr) if addr else None
            if uid is None or not self.keys.list(uid):
                raise ValueError("Защищённая ссылка — для человека пульта с почтой и ключом входа (passkey).")
        f = self.focus.new({"id": "", "path": "", "name": title, "space": slug}, by, ttl=focus.SPACE_TTLS[ttl],
                           mode=focus.SPACE, limit=limit, rights=rights, audience=audience, recipient=recipient)
        return {"url": f"{base}/#focus={f['token']}", "id": f["id"], "exp": f["exp"], "name": title, "space": slug,
                "space_title": t.get("title") or slug, "mode": focus.SPACE, "max": limit, "rights": rights,
                "forever": ttl == "none", "audience": audience, **({"protected": True} if recipient else {})}

    def focus_guard_start(self, token: str, email, ip: str) -> dict:
        """Защищённая ссылка: код на почту получателя. Ответ один для любого адреса и любого токена."""
        rec = self.focus.check_token(token) or {}
        known = bool(rec.get("recipient") and focus.recipient_is(rec["id"], rec["recipient"], email)
                     and self.people.by_email(emailcode.normalize(email)) is not None)
        return {**self.email.scoped_start(f"focus-open:{rec.get('id', '-')}", email,
                                          "для открытия защищённой ссылки в " + brand.NAME_RU, ip, known=known),
                "message": "Если это адрес получателя, мы отправили на него код. Он действует 10 минут."}

    def focus_guard_proof(self, rid: str, b: dict, ip: str) -> focus.RecipientProof:
        """Доказательство получателя из тела запроса: код с почты и ключ входа (passkey) того же человека пульта.
        Строит только сервер — из проверенных кода и ключа, не из полей запроса."""
        pk = b.get("pk") if isinstance(b.get("pk"), dict) else {}
        try:
            addr = self.email.scoped_verify(f"focus-open:{rid}", b.get("email"), b.get("code"))
            uid = self.keys.login_verify(str(pk.get("id") or ""), pk.get("credential"), ip)
        except ValueError:
            raise ValueError("Не удалось подтвердить: проверьте код из письма и ключ входа.") from None
        if self.people.by_email(addr) != uid:
            raise ValueError("Не удалось подтвердить: проверьте код из письма и ключ входа.")
        return focus.RecipientProof(rid, addr, "webauthn", time.time())

    def focus_device(self, rid: str, base: str) -> dict:
        """«Открыть на другом устройстве» (владелец 22.11): одноразовая ссылка той же записи на 15 минут и её QR —
        для устройства, открытого по ссылке (своя запись), и для владельца (по запросу доступа). Мест нет — 409."""
        base = (self.public_url or base or "").rstrip("/")
        if not self.FOCUS_BASE.match(base):
            raise ValueError("не знаю адрес панели снаружи — откройте панель по её адресу и повторите")
        f = self.focus.add_device(rid)
        url = f"{base}/#focus={f['token']}"
        png = base64.b64encode(qr.png_of(url, 6)).decode()
        return {"url": url, "exp": f["exp"], "used": f["used"], "max": f["max"], "qr": "data:image/png;base64," + png}

    ASK_WHY: ClassVar[dict] = {
        "nodevice": "открыли адрес без ключа (без полной ссылки)", "limit": "все места для устройств заняты",
        "expired": "срок ссылки вышел", "revoked": "ссылку отозвали", "bad": "ссылка не найдена",
        "closed": "чат завершён"}

    def focus_ask(self, token: str, rid: str, why: str, note: str, device: str) -> dict:
        """«Попросить доступ» со страницы без действующей ссылки (до входа): запрос — владельцам (``broadcast``) с
        кнопкой в панель. Запись ссылки — по токену (если он ещё в странице) или по id, который эта страница запомнила
        раньше; без них — только текст человека и вид устройства. Ответ всегда один и тот же: по нему нельзя
        проверить, есть ли ссылка с таким id."""
        hint = str(rid or "")
        rid = self.focus.rid_by_token(token) if token else ""
        if not rid and re.fullmatch(r"[0-9a-f]{12}", hint):
            rid = hint
        if not rid and not str(note or "").strip():
            raise ValueError("напишите, кто вы или о какой ссылке речь — владельцу нужно понять, кому ответить")
        a = self.focus.ask(rid, why, note, device)
        base = (self.public_url or self.pult.panel_url() or "").split("?")[0].rstrip("/")
        lines = ["🔑 Просят доступ по фокус-ссылке" + (f" «{a['name']}»" if a["name"] else "") + ".",
                 f"Почему: {self.ASK_WHY.get(a['why'], 'ссылка не открылась')}.",
                 *([f"Пишет: «{a['note']}»"] if a["note"] else []),
                 *([f"Устройство: {a['device']}"] if a["device"] else []),
                 "Ссылка не определена — выберите её в «Настройки» → «Фокус-ссылки» или создайте новую."
                 if not a["rid"] else "Добавьте устройство — панель покажет ссылку и QR; перешлите их человеку."]
        kb = None
        if base and self.FOCUS_BASE.match(base):
            url = f"{base}/?focusask={a['id']}"
            kb = {"inline_keyboard": [[{"text": "Пустить", "web_app": {"url": url + "&do=let"}}],
                                      [{"text": "Добавить устройство", "web_app": {"url": url + "&do=add"}},
                                       {"text": "Новая ссылка", "web_app": {"url": url + "&do=new"}}]]}
        with contextlib.suppress(Exception):
            self.pult.broadcast("\n".join(lines), kind="people", **({"reply_markup": kb} if kb else {}))
        return {"ok": True, "ask": a["id"], "secret": a["secret"]}      # id и секрет — только просящему (для «Пустить»)

    def focus_ask_allow(self, aid: str) -> dict:
        """«Пустить» (владелец, одно нажатие): запрос разрешён, срок продлён; устройство заберёт доступ само."""
        return self.focus.allow_ask(aid)

    def focus_ask_claim(self, aid: str, secret: str, device: str) -> str | tuple[str, dict]:
        """Опрос с устройства, просившего доступ: «wait» или (cookie, запись), когда владелец нажал «Пустить»."""
        got = self.focus.claim_ask(aid, secret, device)
        return got if got else "wait"

    # ---------- «Сохранить вход» по фокус-ссылке и вход обратно (владелец 12.12) ----------
    def focus_auth_methods(self) -> dict:
        """Какими способами можно сохранить вход: почта — когда настроена отправка писем ([email])."""
        return {"email": self.email.enabled, "tg": bool(self.cfg.token), "key": self.fkeys.enabled}

    def focus_auth_info(self, rec: dict) -> dict:
        """Что можно и что уже сохранено — устройству по ссылке. Адрес — скрытый: ссылку могли переслать."""
        saved = focus.Focus.saved(rec)
        if "email" in saved:
            saved["email"] = emailcode.mask(saved["email"])
        if "email_pending" in saved:
            saved["email_pending"] = emailcode.mask(saved["email_pending"])
        may = self.focus_auth_methods() if focus.Focus.may_auth(rec) else {"email": False, "tg": False, "key": False}
        if self.fkeys.enabled and (n := len(self.fkeys.list(focus.vuid(rec["id"])))):
            saved["key"] = f"Face ID / ключ: {n}"
        return {**may, "saved": saved}

    def focus_email_bind(self, rec: dict, email, ip: str) -> dict:
        """Адрес — любой, какой человек считает нужным: сразу записывается у ссылки как «не подтверждён», работа не ждёт
        код. Код — по желанию (письмо уходит, если почта работает; не дошло — ничего не блокируется)."""
        if not focus.Focus.may_auth(rec):
            raise focus.Denied("по этой ссылке вход не сохраняется")
        addr = emailcode.normalize(email)
        if not addr:
            raise ValueError("Проверьте адрес почты — он записан не так.")
        self.focus.bind_pending(rec["id"], addr)
        what = "вашу панель" if rec.get("mode") == focus.SPACE else "ваш чат"
        sent = {}
        with contextlib.suppress(Exception):
            why = f"для сохранения входа в {what} в " + brand.NAME_RU
            sent = self.email.scoped_start(f"focus:{rec['id']}", email, why, ip)
        return {**self.focus_auth_info(self.focus.record(rec["id"]) or rec), "pending": True, "code_sent": bool(sent),
                "message": "Адрес сохранён у этой ссылки, он пока не подтверждён — работать можно уже сейчас. "
                           + ("Мы отправили код — введите его, чтобы подтвердить и входить с другого устройства."
                              if sent else "Подтвердить можно позже, когда письма начнут доходить.")}

    def focus_email_confirm(self, rec: dict, email, code) -> dict:
        try:
            addr = self.email.scoped_verify(f"focus:{rec['id']}", email, code)
        except RuntimeError:
            raise ValueError(self.NO_CODE) from None
        if self.focus.bind_auth(rec["id"], "email", addr, addr):
            with contextlib.suppress(Exception):
                self.pult.broadcast(f"🔗 По фокус-ссылке «{rec.get('name') or 'без названия'}» сохранили вход: почта "
                                    f"{addr}. Убрать — «Настройки» → «Фокус-ссылки» → «Отозвать».", kind="people")
        return self.focus_auth_info(self.focus.record(rec["id"]) or rec)

    def focus_key_options(self, rec: dict, ip: str) -> dict:
        """Начало «Сохранить вход» по Face ID / ключу: ключ привязан к записи ссылки, не к аккаунту."""
        if not focus.Focus.may_auth(rec):
            raise focus.Denied("по этой ссылке вход не сохраняется")
        return self.fkeys.register_options(focus.vuid(rec["id"]), label=str(rec.get("name") or "")[:40], ip=ip)

    def focus_key_confirm(self, rec: dict, cid: str, credential, ip: str) -> dict:
        if not focus.Focus.may_auth(rec):
            raise focus.Denied("по этой ссылке вход не сохраняется")
        self.fkeys.register_verify(focus.vuid(rec["id"]), cid, credential, name="Ключ ссылки", ip=ip)
        with contextlib.suppress(Exception):
            self.pult.broadcast(f"🔗 По фокус-ссылке «{rec.get('name') or 'без названия'}» сохранили вход по Face ID. "
                                "Убрать — «Настройки» → «Фокус-ссылки» → «Отозвать».", kind="people")
        return self.focus_auth_info(self.focus.record(rec["id"]) or rec)

    def focus_back_key_options(self, ip: str) -> dict:
        return self.fkeys.login_options(ip)

    def focus_back_key_verify(self, cid: str, credential, device: str, ip: str) -> tuple[str, dict]:
        """«Войти по Face ID» с нового устройства: ключ → его ссылка → новое устройство той же записи (права те же)."""
        uid = self.fkeys.login_verify(cid, credential, ip)
        rid = focus.rid_of(uid)
        if not rid:
            raise ValueError("Не удалось войти по ключу.")
        return self.focus.grant(rid, device)

    def focus_tg_start(self, ip: str, ua: str, focus_id: str = "", back: bool = False) -> dict:
        """Ссылка на бота: «Сохранить вход» (``focus_id``) или вход обратно (``back``). Входа в пульт не даёт."""
        rid, nonce = self.logins.start(ip, ua, focus=focus_id, back=back)
        bot = self.bot_username()
        link = f"https://t.me/{bot}?start=login_{nonce}"
        return {"id": rid, "link": link, "app": f"tg://resolve?domain={bot}&start=login_{nonce}",
                "ttl": webauth.LOGIN_TTL,
                "qr": "data:image/png;base64," + base64.b64encode(qr.png_of(link, 6)).decode()}

    def focus_tg_poll(self, rec: dict, login_id: str) -> dict:
        state, _ = self.logins.poll(login_id, "focus")
        return {"state": state, **({"info": self.focus_auth_info(self.focus.record(rec["id"]) or rec)}
                                   if state == "ok" else {})}

    def focus_auto_extended(self, rec: dict) -> None:
        """Срок ссылки вышел, а человек пришёл с того же устройства: ссылка продлена сама (T359). Владельцу — строка."""
        with contextlib.suppress(Exception):
            name = rec.get("name") or "без названия"
            self.pult.broadcast(f"🔗 Фокус-ссылка «{name}»: срок вышел, а человек открыл её с того же устройства — "
                                "продлено автоматически на 30 дней. Не нужно — «Настройки» → «Фокус-ссылки» → "
                                "«Отозвать».",
                                kind="people")

    NO_CODE = "Код не пришёл? Нажмите «Попросить доступ» — владелец откроет вам одним нажатием."

    def focus_back_email_start(self, email, ip: str) -> dict:
        """«Войти по почте» с нового устройства. Ответ одинаков для сохранённого и чужого адреса."""
        addr = emailcode.normalize(email)
        known = bool(addr and self.focus.by_auth("email", addr))
        if not self.email.enabled:
            raise ValueError(self.NO_CODE)
        return {**self.email.scoped_start("focus-back", email, "для входа в ваш чат в " + brand.NAME_RU, ip,
                                          known=known),
                "message": "Если с этим адресом сохранён вход, мы отправили на него код. Он действует 10 минут."}

    def focus_back_email_verify(self, email, code, device: str) -> tuple[str, dict]:
        try:
            addr = self.email.scoped_verify("focus-back", email, code)
        except RuntimeError:                        # почта не настроена или не работает — не молчаливый 503
            raise ValueError(self.NO_CODE) from None
        if not (rid := self.focus.by_auth("email", addr)):
            raise ValueError("Код устарел — запросите новый.")
        return self.focus.grant(rid, device)

    def focus_back_tg(self, login_id: str, device: str) -> str | tuple[str, dict]:
        """Опрос после «Войти через Telegram»: состояние или (cookie, запись)."""
        state, uid = self.logins.poll(login_id, "back")
        if state != "ok":
            return state
        rid = self.focus.by_auth("tg", uid)
        return self.focus.grant(rid, device) if rid else "no"

    def focus_sessions(self, rec: dict) -> list[dict]:
        """Сессии, видимые по ссылке: одна её сессия или окна её проекта, открытые по этой ссылке (``focus_wins``), —
        и окна, которые агент открыл из них (``focus_spawned``). Окна владельца в той же папке не видны (штаб 25.11)."""
        kids = self.focus_spawned(rec)
        # строки собираем только для окон ссылки: гость опрашивает список раз в 3 с, а окон у владельца десятки (T754)
        near = kids | (self.focus_wins(rec) if rec.get("proj") else {rec["w"]})
        shown = [s for s in self.sessions(None, only=near) if not gate.hidden(s.get("harness") or "", rec)]
        if rec.get("proj"):
            mine = self.focus_wins(rec)             # ещё раз: пока собирали, разговор окна мог смениться (/clear)
            out = [s for s in shown if not s.get("space")
                   and ((s.get("project") == rec["proj"] and s["id"] in mine) or s["id"] in kids)]
        else:
            out = [s for s in shown if s["id"] == rec["w"] or s["id"] in kids]
        self.focus_keep(rec, out)
        return out

    def focus_keep(self, rec: dict, shown: list[dict]):
        """Разговор окна, которое ссылка уже видит, — в её список чатов. Иначе чат живёт в ссылке только вместе с
        окном: копия журнала при смене поставщика или аккаунта Claude, окно Codex или Antigravity — закрыли окно, и
        чат у человека пропал (papasan 14.12). Видимость не расширяем: только окна из ``shown``."""
        rid, have = str(rec.get("id") or ""), focus.Focus.chats(rec)
        if not rid or focus.Focus.is_demo(rec) or focus.Focus.whole_project(rec):
            return
        for s in shown:
            sid = str(s.get("sid") or "")
            if sid and sid not in have:
                with contextlib.suppress(OSError, ValueError, LookupError):
                    self.focus.add_chat(rid, sid)

    def focus_moving(self, rec: dict) -> list[str]:
        """Окна этой ссылки, чей чат сейчас меняет модель (``Pult.moving``); о чужих чатах человеку не говорим."""
        moving = self.pult.moving()
        return sorted(self.focus_wins(rec, moving) if rec.get("proj") else {rec["w"]} & {w["id"] for w in moving})

    def focus_wins(self, rec: dict, wins: list[dict] | None = None) -> set[str]:
        """Окна, открытые по ссылке на проект: метка окна ``@gas_pult_focus`` = id ссылки (ставит новый чат и
        «Продолжить» по ссылке). Метка живёт с окном: окно с тем же номером после перезапуска tmux — без неё.
        Демо-ссылка — показ клиенту чатов владельца: все окна проекта, как раньше."""
        rid = str(rec.get("id") or "")
        try:
            wins = self.tmux.windows() if wins is None else wins
        except (OSError, LookupError):
            return set()
        wins = [w for w in wins if not gate.hidden(harness.of(w).name, rec)]
        if focus.Focus.whole_project(rec):               # демо и личная ссылка владельца — весь проект
            pd = self.project_data()
            return {w["id"] for w in wins if not w.get("space") and self.project_of(pd, w) == rec["proj"]}
        mine = {w["id"] for w in wins if rid and not w.get("space") and focus.Focus.owns_window(rec, w)}
        # Окно видно по метке, а его разговора в ссылке нет: окно перешло на новую сессию (ветка, /clear, смена модели)
        # уже после того, как его открыли по ссылке. Записываем разговор в ссылку и через неё — всем ссылкам человека
        # (``add_chat``). Иначе с концом ссылки из метки чат пропадёт, а новая ссылка его не унаследует (GemoGuide
        # 17.12: пропал чат с расчётом к встрече). Видимость не расширяем — чат и так виден этой ссылке.
        have = focus.Focus.chats(rec)
        for w in wins:
            if w["id"] in mine and (sid := transcripts.valid_sid(w.get("sid"))) and sid not in have:
                with contextlib.suppress(OSError, LookupError, ValueError):
                    self.focus.add_chat(rid, sid)
        return mine

    def focus_adopt_new(self, path: str, wid: str, sid: str) -> list[str]:
        """Окно, открытое в папке проекта, у которого есть живые ссылки людей, — сразу видно этим ссылкам (владелец
        25.11: «новые окна, которые владелец открывает в проекте клиента, не терялись для его ссылки»). Разговор окна —
        в ``sids`` каждой ссылки (виден и после закрытия, «Продолжить»), метка окна — их id. Только окна Claude с id
        разговора (не оболочка); ссылки владельца (owner_link), демо и пространства — не трогаем. Сбой — молча."""
        sid = str(sid or "")
        if not sid or not path:
            return []
        try:
            pid = self.projects.of_path(self.project_data(), path)
            if not pid:
                return []
            rids = [k for k, v in self.focus._load().items() if v.get("proj") == pid and focus.Focus.live(v)
                    and not focus.Focus.whole_project(v) and not v.get("space") and focus.Focus.auto_adopt(v)]
            for rid in rids:
                self.focus.add_chat(rid, sid)
            if rids:
                self.tmux.set_focus(wid, " ".join(rids))
            return rids
        except (OSError, LookupError, ValueError):
            return []

    def focus_follow(self, w: dict, wid: str, sid: str, pid: str) -> list[str]:
        """Чат тестового профиля перенесли в проект ``pid`` — ссылки этого же профиля на новый проект показывают его
        дальше. Обычным ссылкам — нет: одинаковое имя в двух проектах ещё не один человек."""
        try:
            recs, marks = self.focus._load(), str(w.get("focus") or "").split()
            who = {recs[m]["profile"] for m in marks if (recs.get(m) or {}).get("profile")}
            rids = [k for k, v in recs.items() if v.get("profile") in who and v.get("proj") == pid
                    and focus.Focus.live(v)] if who else []
            for rid in rids:
                self.focus.add_chat(rid, sid)
            if rids:
                self.tmux.set_focus(wid, " ".join(dict.fromkeys([*marks, *rids])))
            return rids
        except (OSError, LookupError, ValueError):
            return []

    SPAWN_DEPTH = 4                         # окно из окна из окна…: дальше — не ищем (и цикл опций не крутим вечно)

    def focus_spawned(self, rec: dict) -> set[str]:
        """Окна, открытые из окон ссылки (владелец 23.11): агент её чата вынес задачу в новое окно — в любой папке, —
        и оно видно по той же ссылке. Родитель окна — опция ``@gas_pult_from`` (``spawned.py``, ставит хук tmux).
        Только окна владельца: окна пространств — свой сервер tmux, по ссылке владельца не видны никогда. Ссылки на
        пространство и на протокол — без них. Права не шире: только окна-потомки окон самой ссылки."""
        if rec.get("space") or rec.get("mode") in (focus.SPACE, focus.MEETING):
            return set()
        try:
            wins = [w for w in self.tmux.windows() if not w.get("space")]
        except (OSError, LookupError):
            return set()
        kids: dict[str, list[str]] = {}
        for w in wins:
            if (p := w.get("from")) and p != w["id"]:
                kids.setdefault(p, []).append(w["id"])
        if not kids:
            return set()
        base = self.focus_wins(rec, wins) if rec.get("proj") else ({rec["w"]} if rec.get("w") else set())
        seen, edge = set(base), set(base)
        for _ in range(self.SPAWN_DEPTH):
            edge = {k for p in edge for k in kids.get(p, ()) if k not in seen}
            if not edge:
                break
            seen |= edge
        return seen - base

    def bridge_dev_ok(self, dev: dict | None) -> bool:
        """Устройство моста работает: владельца — всегда; фокус-пользователя — пока жива его ссылка с «Браузер»."""
        return bool(dev) and (not dev.get("focus") or self.focus.browser_ok(dev["focus"]))

    def bridge_allowed(self, window: str) -> set[str]:
        """Устройства для агента окна ``window``: окно фокус-ссылки с «Браузер» — только устройства этой ссылки;
        любое другое окно (и без окна) — только устройства владельца. Чужое устройство агенту не видно."""
        devs = self.devices.listing()
        links = [r for r in ({**v, "id": k} for k, v in self.focus._load().items())
                 if r.get("browser") and focus.Focus.live(r) and not r.get("space")] if window else []
        # окна пространств — свой сервер tmux, их номера (@3) совпадают с окнами владельца: такие ссылки — только
        # через мост пространства (bridge_space)
        mine = {r["id"] for r in links if self.focus_owns(r, window)}
        if mine:
            return {d["id"] for d in devs if d.get("focus") in mine}
        return {d["id"] for d in devs if not d.get("focus")}

    def bridge_space(self, token: str) -> str:
        """Пространство по токену его моста (``pult-tenant bridge``): хэш в ``<папка>/bridge.sha256``; нет — ""."""
        if not token or not tenants.enabled():
            return ""
        h = hashlib.sha256(token.encode()).hexdigest()
        for slug in tenants.slugs():
            try:
                want = (tenants.paths(slug)["base"] / "bridge.sha256").read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if want and secrets.compare_digest(want, h):
                return slug
        return ""

    def bridge_space_allowed(self, slug: str) -> set[str]:
        """Устройства для агента пространства: только фокус-ссылок этого пространства с «Браузер»."""
        rids = {k for k, v in self.focus._load().items()
                if v.get("space") == slug and v.get("browser") and focus.Focus.live(v)}
        return {d["id"] for d in self.devices.listing() if d.get("focus") in rids}

    def focus_bridge(self, rec: dict, path: str, b: dict) -> dict:
        """Фокус-пользователь и его компьютер: список своих устройств, код пары, отзыв. Только если владелец разрешил
        «Браузер» для этой ссылки; чужие устройства (владельца, других ссылок) не видны и не отзываются."""
        if not rec.get("browser"):
            raise focus.Denied("владелец не разрешил подключать браузер по этой ссылке")
        mine = [d for d in self.devices.listing() if d.get("focus") == rec["id"]]
        if path == "/api/focus/bridge/pair":
            return self.devices.pair_code(focus=rec["id"])
        if path == "/api/focus/bridge/revoke":
            did = str(b.get("id") or "")
            if did not in {d["id"] for d in mine}:
                raise focus.Denied("это устройство не из вашей ссылки")
            return {"ok": self.devices.revoke(did)}
        if path == "/api/focus/bridge/private":          # свой компьютер: «Личные данные не уходят модели»
            did = str(b.get("id") or "")
            if did not in {d["id"] for d in mine}:
                raise focus.Denied("это устройство не из вашей ссылки")
            return {"ok": self.devices.set_private(did, b.get("on") is not False)}
        on = set(self.hub.online())
        return {"devices": [{**d, "online": d["id"] in on} for d in mine]}

    def focus_owns(self, rec: dict, wid: str) -> bool:
        """Окно ``wid`` — из этой ссылки: её сессия; у ссылки на проект — окно проекта, открытое по ней (метка
        ``@gas_pult_focus``); и окна, открытые из них агентом (``focus_spawned``)."""
        if not wid:
            return False
        with self.tmux.all_spaces():
            w = self.tmux.window(wid)
        if w and gate.hidden(harness.of(w).name, rec):
            return False
        if not rec.get("proj"):
            return wid == rec["w"] or wid in self.focus_spawned(rec)
        if not w or w.get("space"):
            return False
        mine = focus.Focus.whole_project(rec) or focus.Focus.owns_window(rec, w)   # демо, владелец — весь проект
        return (mine and self.project_of(self.project_data(), w) == rec["proj"]) or wid in self.focus_spawned(rec)

    def focus_token(self, url: str) -> dict:
        """Действующая ссылка по адресу ``…/#focus=<токен>`` (для QR и «Отправить себе»)."""
        m = re.match(r"^https?://[A-Za-z0-9.:\[\]-]{1,200}/#focus=([A-Za-z0-9_-]{24,64})$", str(url or ""))
        rec = self.focus.check_token(m.group(1)) if m else None
        if not rec:
            raise LookupError("фокус-ссылка не действует: сессия завершена, ссылку отозвали или вышел срок")
        return rec

    def focus_send(self, url: str, chat) -> dict:
        """«Отправить себе в Telegram»: ссылка — сообщением в чат владельца с ботом (как в «Избранное»)."""
        rec = self.focus_token(url)
        if not chat or int(chat) < 0:
            raise ValueError("не знаю ваш чат с ботом — войдите в панель через Telegram")
        till = time.strftime("%d.%m %H:%M", time.localtime(rec["exp"]))
        if focus.Focus.is_demo(rec):
            text = (f"🎬 Демо-ссылка на «{rec['name']}»\n\nДля показа: открывается на нескольких устройствах (до "
                    f"{focus.DEMO_MAX}), только просмотр и выбор вариантов в вопросах Claude — писать, загружать файлы "
                    f"и менять настройки по ней нельзя. Действует до {till}. Отозвать — «Настройки» → «Фокус-ссылки»."
                    f"\n\n{url}")
        elif rec.get("proj"):
            text = (f"🎯 Фокус-ссылка на проект «{rec['name']}»\n\nОткройте на нужном устройстве — там будут все "
                    f"сессии этого проекта и новая сессия в нём, без остального пульта. Первое открытие привязывает "
                    f"устройство. Ссылка действует до {till}. Отозвать — «Настройки» → «Фокус-ссылки».\n\n{url}")
        else:
            text = (f"🎯 Фокус-ссылка на сессию «{rec['name']}»\n\nОткройте на нужном устройстве — там будет только "
                    f"чат этой сессии, без остального пульта. Первое открытие привязывает устройство. Ссылка гаснет, "
                    f"когда сессию завершат, и не позже {till}. Отозвать — «Настройки» → «Фокус-ссылки».\n\n{url}")
        self.pult.api("sendMessage", chat_id=int(chat), text=text, link_preview_options={"is_disabled": True},
                      reply_markup={"inline_keyboard": [[{"text": "Открыть в браузере", "url": url}],
                                                        [{"text": "Открыть в Telegram", "web_app": {"url": url}}]]})
        return {"ok": True}

    @property
    def lab(self) -> lab.Lab:
        return lab.of(self.cfg)

    def closed_for(self, rec: dict, path: str, b: dict) -> str:
        """Почему запрос по ссылке не выполняем: агент или модель, которых он запустит, ей не открыты; пусто — можно.
        Обычной ссылке — только новый чат и смена агента (тот же агент чата — не смена). Тестовому профилю — всё, что
        тратит модель чата (``access.LAB_USES``): закрыли — действует сразу, остановить идущий ответ можно."""
        w, mine = self.tmux.window(str(b.get("w") or "")) or {}, rec.get("only") is not None
        if path in ("/api/project/session", "/api/project/resume", "/api/restart"):
            to = str(b.get("profile") or "") or (gate.runs(w) if mine and w else "")
            return gate.why(to, rec=rec) if mine or to != w.get("mark") else ""
        stop = path == "/api/key" and b.get("key") in ("Escape", "C-c")
        return gate.why(gate.runs(w), rec=rec) if mine and w and path in access.LAB_USES and not stop else ""

    def lab_registry(self, rec: dict) -> dict:
        """«Чем работать» для ссылки тестового профиля: открытое ему, с настоящим состоянием подписок владельца."""
        st = {**self.setup_status(), "at": self._setup[0]}
        reg = executors.registry(state=self.pult.state(), countries=self.countries(rec.get("by")), owner=True,
                                 setup_st=st, data=self.cfg.data, names=list(self.cfg.models))
        reg = executors.narrow(reg, lambda x: not gate.why(x, rec=rec), lab.SUBS)
        return reg if "auto" in rec["only"] else {**reg, "auto": None}

    def lab_pick(self, rec: dict) -> str:
        """Новый чат профиля без выбора модели: доступная сейчас подписка из открытых ему. Платную модель за человека не
        выбираем — только он сам."""
        subs = sorted({*rec["only"]} & set(lab.SUBS))
        if not subs:
            raise ValueError("Выберите модель для нового чата." if "more" in rec["only"] else gate.NOTHING)
        reg = self.lab_registry({**rec, "only": [*subs, "auto"]})
        if not (reg["auto"] or {}).get("usable"):
            why = {x["id"]: x["reason"] for x in (*reg["executors"], *reg["providers"]) if x["id"] in subs}
            raise ValueError("Сейчас недоступно всё, что вам открыто. " + "; ".join(
                f"{lab.WHAT[k]}: {v[:1].lower()}{v[1:]}" for k, v in why.items()))
        return reg["auto"]["provider"]

    def focus_rec(self, cookie: str) -> dict:
        """Запрос из фокуса: действующая ссылка этого устройства и живое окно её сессии; иначе ``focus.Gone``.
        Окна нет (сессию завершили из панели или бота) — ссылка гаснет сразу. У ссылки тестового профиля — его права на
        сейчас (``lab.rights``)."""
        rec = self.lab.rights(self.focus.by_cookie(cookie))
        if focus.Focus.is_meeting(rec):                     # ссылка на протокол: окна нет, живёт до срока и отзыва
            return rec
        if rec.get("mode") == focus.SPACE:                   # ссылка на пространство — полная панель, не режим фокуса
            raise focus.Gone("Это ссылка на пространство — откройте её ещё раз.")
        if rec.get("proj"):                                  # ссылка на проект: живёт, пока есть проект и срок
            if rec["proj"] not in self.project_data()["projects"]:
                self.focus.end(rec["id"])
                raise focus.Gone("Проект удалён.")
            return rec
        with self.tmux.scope(rec.get("space")):
            w = self.focus_window(rec)
        if not w:
            # перезапуск (модель, поставщик — из фокуса, из панели или из бота) закрывает окно раньше, чем открывает
            # новое: между ними окна нет. Гасим ссылку, только если окна нет дольше ``focus.GRACE``; «Завершить»
            # гасит её сразу (``end_window``)
            first = self.focus_gap.setdefault(rec["id"], time.time())
            if time.time() - first < focus.GRACE or self.focus_moving(rec):
                raise focus.Wait("сессия перезапускается — подождите несколько секунд")
            self.focus_gap.pop(rec["id"], None)
            self.focus.end(rec["id"])
            raise focus.Gone("Чат завершён.")
        self.focus_gap.pop(rec["id"], None)
        return {**rec, "w": w["id"]}

    def focus_window(self, rec: dict) -> dict | None:
        """Окно чата, на который дана ссылка: то же окно, а если его нет или tmux запускали заново (номера окон теперь у
        других чатов) — окно с тем же номером чата. Раньше брали любое окно той же папки («одно на проект»): пока чат
        менял модель, гость попадал в другой чат владельца — видел его и мог туда писать (опыт 17.12).
        У ссылки, выданной до этой правки, метки tmux нет: номеру окна верим, только если tmux старше ссылки."""
        w, path = self.tmux.window(rec["w"]), rec.get("path")
        tm = str((w or {}).get("tm") or "")
        again = tm and (rec["tm"] != tm if rec.get("tm") else tm.isdigit() and int(tm) > rec.get("created", 0))
        if not w or w.get("path") != path or again:
            d = self.projects.read()
            chat = projects.chat_id_of(d, rec.get("sid") or "")
            wins = [x for x in self.tmux.windows() if harness.is_agent(x) or x.get("stopped")]
            w = next((x for x in wins if chat and x.get("path") == path
                      and projects.chat_id_of(d, x.get("prev") or x.get("sid") or "") == chat), None)
        if w:
            now = {"w": w["id"], "sid": w.get("sid") or rec.get("sid") or "", "tm": w.get("tm") or ""}
            if any(rec.get(k, "") != v for k, v in now.items()):     # в том же окне начали новый разговор (/clear)
                self.focus.know(rec["id"], now)
        return w

    DEMO_KEYS = frozenset({"Up", "Down", "Enter"})   # демо-ссылка: клавиши — только чтобы выбрать пункт меню
    DEMO_GAP = 3                            # с: после ответа гостя остальные нажатия — «уже ответили»
    DEMO_ANSWERED = 30                      # с: вопроса уже нет, но ответили недавно — «уже ответили», не «нельзя»

    def demo_answer(self, wid: str, go: bool, fn):
        """Ответ гостя демо-ссылки на вопрос Claude: только когда на экране окна вопрос или меню (``DIALOG``); гости
        жмут одновременно — первый ответ проходит, остальным «уже ответили» (409). Нет вопроса — 403."""
        lock = self.demo_locks.setdefault(wid, threading.Lock())
        with lock:
            last = self.demo_done.get(wid, 0.0)
            if go and time.time() - last < self.DEMO_GAP:
                raise focus.Denied("Уже ответили — вариант выбрали на другом устройстве.", "answered", 409)
            if not DIALOG.search("\n".join(self.tmux.screen(wid, 60))):
                if time.time() - last < self.DEMO_ANSWERED:
                    raise focus.Denied("Уже ответили — вариант выбрали на другом устройстве.", "answered", 409)
                raise focus.Denied("по демо-ссылке можно только выбрать вариант, когда Claude задаёт вопрос")
            out = fn()
            if go:
                self.demo_done[wid] = time.time()
            return out
