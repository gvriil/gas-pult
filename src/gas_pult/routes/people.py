"""Маршруты области «Люди и вход» (MONOLITH-PLAN §3.2, шаг 7): условия, вид и язык панели (``/api/prefs``,
«роль» ``/api/persona``, тур, страна), «О пульте» ``/api/meta`` (роль, вид, условия, страна, рабочий стол),
«Команда» и люди (роли, доступ, удаление), приглашения и вход на другое устройство, привязка Telegram, почты, ключей
входа (passkeys) и Google / Яндекс ID, код подтверждения нового входа, помощник и «Позвать на помощь», ошибки JS и
отметки функций, «Выйти».

Ветки перенесены из ``webapp.H.get``/``H.post`` как есть: ``self`` — обработчик запроса (``webapp.H``), ``panel`` —
его ``Panel``. Две ветки ``/api/logout`` — одна функция (``if path == P and X`` → ``if X``). Права проверены до
вызова — ``H.permit`` (вход, условия ``TERMS_FREE``, ``SLINK_NO``, ``SPACE_OK``, роль: ``OWNER_ONLY``/``ADMIN_OK`` и
список ``free`` — POST и наблюдателю, потолок ``PATH_CAP``), фокус-ссылка — ``H.focus_call`` (``/api/meta`` и
``/api/logout`` по ссылке — свои ветки ``H.focus_do``). Подтверждение кодом (``CONFIRM_API``) — ``POST_P``: только
вход из браузера — проверка внутри, как была; «Позвать на помощь» — ``POST_W`` (ветка шла после
``w = self.win(b.get("w"))``). Сам вход — до ``permit``, в ``do_GET``/``do_POST`` (не здесь): ``/api/login/*``
(Telegram, код, ключ, почта, OIDC), ``/api/invite`` и ``/api/invite/check|enter``, помощник без входа
(``HELP_OPEN``). ``/api/meta`` — ``whatsnew`` из ``H.whatsnew`` (замыкание ``handler``), ``desktop_up`` — из
``gas_pult/desktop.py`` при каждом вызове (тесты подменяют его там). Ответ с cookie — ``("cookie", Set-Cookie,
тело)``, как в цепочке (``H.dispatch``). Таблицы и подписи — ``routes/__init__.py``.
"""

import re

from gas_pult import (
    adminlog,
    agy_journal,
    desktop,
    focus,
    gate,
    invites,
    person_card,
    space_remind,
    tenants,
    terms,
    webauth,
)
from gas_pult.access import CONFIRM_API, FEEDBACK, PERSONA, SLINK, TOUR, USES
from gas_pult.people import is_guest


def terms_get(self, q: dict):
    """GET /api/terms"""
    return self.terms_info()


def prefs_get(self, q: dict):
    """GET /api/prefs"""
    panel = self.panel
    return panel.prefs(self.terms_uid(), self.who()[1])


def persona_get(self, q: dict):
    """GET /api/persona — вид панели: роль, разделы (PERSONA)"""
    panel = self.panel
    return panel.ui(self.terms_uid(), self.who()[1])


def team_get(self, q: dict):
    """GET /api/team"""
    panel = self.panel
    return panel.team_info()


def tour_get(self, q: dict):
    """GET /api/tour — тур: пройден / «Не сейчас» — у каждого свой"""
    panel = self.panel
    return panel.people.tour(self.terms_uid())


def country_get(self, q: dict):
    """GET /api/country"""
    panel = self.panel
    return panel.country_info(self.terms_uid())


def email_get(self, q: dict):
    """GET /api/email"""
    panel = self.panel
    return panel.email.info(self.terms_uid())


def passkeys_get(self, q: dict):
    """GET /api/passkeys"""
    panel = self.panel
    return panel.keys.info(self.terms_uid())


def oidc_get(self, q: dict):
    """GET /api/oidc"""
    panel = self.panel
    return panel.oidc.info(self.terms_uid())


def _list(self) -> list[dict]:
    """Люди для «Людей»: почта — только владельцу (личные данные — как ID и страна в карточке человека: владельцу или в
    режиме разработчика). Админ видит людей, но не их адреса."""
    ppl = self.panel.people_list()
    return ppl if self.who()[1] == "owner" else [{k: v for k, v in x.items() if k != "email"} for x in ppl]


def people_name(self, b: dict):
    """POST /api/people/name — изменить имя человека (владелец — любого, админ — участника и наблюдателя)"""
    panel = self.panel
    panel.rename_person(int(b.get("id", 0)), str(b.get("name") or ""), self.who()[1], by=self.who()[2])
    return {"people": _list(self), **panel.geo.info()}


def people_get(self, q: dict):
    """GET /api/people"""
    panel = self.panel
    return {"people": _list(self), **panel.geo.info()}


def invite_qr(self, q: dict):
    """GET /api/invite/qr — QR ссылки приглашения: владельцу — любой, человеку — своей"""
    panel = self.panel
    return ("image/png", panel.invite_qr(str(q.get("u") or ""), self.who()[1] in ("owner", "admin"),
                                         self.terms_uid()))


def clientlog(self, b: dict):
    """POST /api/clientlog — ошибка JS в браузере (GAS-31): тип, экран, место"""
    panel = self.panel
    panel.events.event("js_error", str(b.get("mid") or ""), kind=str(b.get("kind") or "")[:40],
                       msg=str(b.get("msg") or "")[:160], at=str(b.get("at") or "")[:120],
                       screen=str(b.get("screen") or "")[:40], dev=webauth.device(self.client()[1]))
    return {"ok": True}


def uses(self, b: dict):
    """POST /api/uses — открытые функции панели: id, не чаще раза в минуту"""
    panel = self.panel
    return {"n": panel.uses.record(b.get("ids") if isinstance(b.get("ids"), list) else [])}


def prefs_set(self, b: dict):
    """POST /api/prefs — простой режим и язык — у каждого свои"""
    panel = self.panel
    lang, uid, role = b.get("lang"), self.terms_uid(), self.who()[1]
    if b.get("simple") is True and panel.is_owner(uid):
        raise ValueError("ваше пространство — всегда полный пульт; простой режим — в «Демо и тестах»")
    # простой режим — личная настройка (ниже, set_prefs); роль он не меняет (19.12: роль — только подпись)
    rate = b.get("rate")
    if rate is not None and (isinstance(rate, bool) or not isinstance(rate, int | float)):
        raise ValueError("скорость — 1, 1.25, 1.5 или 2")
    tz = None if b.get("tz") is None else str(b.get("tz"))
    mo = b.get("menu_order")
    if mo is not None and not isinstance(mo, dict):
        raise ValueError("порядок меню — словарь «меню → пункты»")
    p = panel.people.set_prefs(uid, None if b.get("simple") is None else b.get("simple") is True,
                               None if lang is None else str(lang), None if rate is None else float(rate),
                               tz, menu_order=mo)
    if tz is not None and (slug := self.space()):           # пояс человека пространства — и в его «Напомни …»
        zone = tz or tenants.tz_of(tenants.load(slug) or {})   # «по умолчанию» — пояс пространства, расхождения нет
        try:
            if zone:
                space_remind.set_tz(slug, zone)
        except (RuntimeError, ValueError, OSError):
            pass                                            # пояс сохранён у человека; napomni — при следующем входе
    return {**p, "simple": panel.prefs(uid, role)["simple"]}


def persona_set(self, b: dict):
    """POST /api/persona (PERSONA)"""
    panel = self.panel
    return panel.set_ui(self.terms_uid(), self.who()[1], b if isinstance(b, dict) else {})


def team_set(self, b: dict):
    """POST /api/team"""
    panel = self.panel
    uid = b.get("id")
    caps, secs = b.get("caps"), b.get("sections")
    if uid is not None and int(uid) not in [p["id"] for p in panel.team_info()["people"]]:
        raise ValueError("это не сотрудник пульта")
    panel.team.set(caps if isinstance(caps, list) else None, secs if isinstance(secs, list) else None,
                   None if uid is None else int(uid), b.get("reset") is True)
    return panel.team_info()


def terms_accept(self, b: dict):
    """POST /api/terms/accept"""
    panel = self.panel
    if str(b.get("version", "")) != terms.VERSION:
        raise ValueError("условия обновились — прочитайте новую версию")
    panel.people.accept(self.terms_uid(), terms.VERSION)
    return self.terms_info()


def country_set(self, b: dict):
    """POST /api/country"""
    panel = self.panel
    return panel.set_country(self.terms_uid(), str(b.get("code", "")))


def feedback(self, b: dict):
    """POST /api/feedback — «Отзыв» (feedback.py): текст и снимок → задачи штаба"""
    panel = self.panel
    return panel.feedback_add(self.who(), b)


def tour_set(self, b: dict):
    """POST /api/tour (TOUR)"""
    panel = self.panel
    return panel.people.set_tour(self.terms_uid(), str(b.get("tour", "")), str(b.get("state", "")))


def passkeys_options(self, b: dict):
    """POST /api/passkeys/options"""
    panel = self.panel
    uid = self.terms_uid()
    return panel.keys.register_options(uid, panel.key_label(uid), self.client_ip())


def passkeys_add(self, b: dict):
    """POST /api/passkeys/add"""
    panel = self.panel
    return {"keys": panel.keys.register_verify(self.terms_uid(), str(b.get("id", "")), b.get("credential"),
                                               str(b.get("name", "")), self.client_ip())}


def passkeys_remove(self, b: dict):
    """POST /api/passkeys/remove"""
    panel = self.panel
    return {"keys": panel.keys.remove(self.terms_uid(), str(b.get("id", "")))}


def oidc_link(self, b: dict):
    """POST /api/oidc/link — ссылка на привязку — открыть в браузере (и из Telegram)"""
    panel = self.panel
    p = str(b.get("provider", ""))
    ticket = panel.oidc.ticket(self.terms_uid(), p, self.client_ip())
    return {"url": f"/api/login/oidc/{p}/start?link={ticket}"}


def oidc_unlink(self, b: dict):
    """POST /api/oidc/unlink"""
    panel = self.panel
    return panel.oidc.unlink(self.terms_uid(), str(b.get("provider", "")))


def email_bind(self, b: dict):
    """POST /api/email/bind"""
    panel = self.panel
    return panel.email.bind_start(self.terms_uid(), b.get("email"), self.client_ip())


def email_confirm(self, b: dict):
    """POST /api/email/confirm"""
    panel = self.panel
    return panel.email.bind_confirm(self.terms_uid(), b.get("email"), b.get("code"))


def email_remove(self, b: dict):
    """POST /api/email/remove"""
    panel = self.panel
    return panel.email.unbind(self.terms_uid())


def email_options(self, b: dict):
    """POST /api/email/options"""
    panel = self.panel
    return panel.email.options(self.terms_uid(), b.get("second_factor"), b.get("notify"))


def help_ask(self, b: dict):
    """POST /api/help/ask — роль — с сервера, не от клиента"""
    panel = self.panel
    return panel.help_ask(self.who()[1], self.terms_uid(), b if isinstance(b, dict) else {})


def help_feedback(self, b: dict):
    """POST /api/help/feedback"""
    panel = self.panel
    return panel.helper.feedback(str(b.get("id", "")), b.get("useful"), str(b.get("action", "")),
                                 "member" if self.who()[1] == "admin" else self.who()[1])


def confirm(self, path: str, b: dict):
    """POST_P /api/confirm/start|check|verify (CONFIRM_API) — подтверждение кодом — только сессии браузера"""
    panel = self.panel
    if self.via() != "browser":
        raise ValueError("подтверждение кодом — для входа из браузера")
    if path == "/api/confirm/start":
        return panel.confirm_start(self.session(), self.who()[2], *self.client())
    if path == "/api/confirm/check":          # нажали «✅ Подтвердить вход» в боте — экран закрывается сам
        return {"ok": not panel.auth.needs_confirm(self.session())}
    panel.auth.confirm_verify(self.session(), str(b.get("id", "")), str(b.get("code", "")))
    panel.confirm_done(str(b.get("id", "")))
    return {"ok": True}


def people_role(self, b: dict):
    """POST /api/people/role"""
    panel = self.panel
    panel.set_role(int(b.get("id", 0)), str(b.get("role", "")), by=self.who()[1])
    return {"people": _list(self), **panel.geo.info()}


def people_providers(self, b: dict):
    """POST /api/people/providers — поставщики человека: список из openrouter, claude, gemini (только владелец)"""
    panel = self.panel
    items = b.get("providers")
    panel.set_person_providers(int(b.get("id", 0)), items if isinstance(items, list) else None, by=self.who()[1])
    return {"people": _list(self), **panel.geo.info()}


def people_level(self, b: dict):
    """POST /api/people/level — уровень человека в пространстве: «tester» или «ambassador» (только владелец)"""
    panel = self.panel
    panel.set_level(int(b.get("id", 0)), str(b.get("level", "")), by=self.who()[1])
    return {"people": _list(self), **panel.geo.info()}


def people_debug(self, b: dict):
    """POST /api/people/debug — выдать («on», пространство ``slug``, ``days`` 1/7/30) или снять «отладчика»"""
    panel = self.panel
    uid = int(b.get("id", 0))
    if b.get("on") is False:
        panel.people.set_debug(uid, None)
        adminlog.log(uid, "debug_off", by=self.who()[2])
    else:
        slug = str(b.get("slug") or "")
        if not tenants.enabled() or slug not in tenants.slugs():
            raise ValueError("нет такого пространства — отладчик работает только в песочнице")
        r = panel.people.set_debug(uid, slug, int(b.get("days") or 30))
        adminlog.log(uid, "debug_on", by=self.who()[2], slug=slug, until=r["until"])
    return {"people": _list(self), **panel.geo.info()}


def debug_log(self, q: dict):
    """GET /api/people/debug/log — журнал действий админов-отладчиков (владельцу)"""
    return {"log": adminlog.tail(int(q.get("n") or 100), q.get("id") or None), "spaces": tenants.slugs()}


def people_remove(self, b: dict):
    """POST /api/people/remove"""
    panel = self.panel
    panel.admin_may(int(b.get("id", 0)), self.who()[1])
    panel.forget_person(int(b.get("id", 0)))
    return {"people": _list(self), **panel.geo.info()}


def people_access(self, b: dict):
    """POST /api/people/access — продлить доступ: дней (0 — бессрочно)"""
    panel = self.panel
    panel.set_access(int(b.get("id", 0)), int(b.get("days", 0)), by=self.who()[1])
    return {"people": _list(self), **panel.geo.info()}


def people_card(self, q: dict):
    """GET /api/people/card — карточка человека: доступ, модели, инструменты и что из этого работает (владелец)"""
    return person_card.card(self.panel, int(q.get("id") or 0))


def people_renew(self, b: dict):
    """POST /api/people/renew — продлевать доступ человека самому на ``days`` дней (0 — не продлевать)"""
    uid, days = int(b.get("id", 0)), int(b.get("days", 0))
    if days not in invites.ACCESS:
        raise ValueError("срок доступа: " + ", ".join(str(x) for x in invites.ACCESS) + " дней (0 — не продлевать)")
    self.panel.people.set_renew(uid, days)
    adminlog.log(uid, "renew", by=self.who()[2], days=days)
    return {"ok": True}


def people_linux_get(self, q: dict):
    """GET /api/people/linux — «Пользователь Ubuntu» человека: кто сейчас и из кого выбрать (владелец)"""
    return self.panel.linux_choices(int(q.get("id") or 0))


def people_linux(self, b: dict):
    """POST /api/people/linux — перевести человека к пользователю Ubuntu ``slug`` ("" — ваш); без ``apply`` —
    предпросмотр, с ``apply`` — смена, журнал админов и новый список людей"""
    panel = self.panel
    r = panel.linux_move(int(b.get("id", 0)), str(b.get("slug") or ""), b.get("apply") is True, by=self.who()[2])
    return {**r, "people": _list(self), **panel.geo.info()} if r.get("applied") else r


def people_paid_models(self, b: dict):
    """POST /api/people/paid-models — владелец: разрешить/запретить оплаченные API-модели пользователю"""
    panel = self.panel
    uid = int(b.get("id", 0))
    allow = b.get("allow") is True
    raw_lim = b.get("daily_usd")
    if isinstance(raw_lim, bool):
        raise ValueError("дневной лимит должен быть числом в USD")
    daily = None if raw_lim is None else float(raw_lim)
    r = panel.people.set_paid_models(uid, allow, daily_usd=daily)
    adminlog.log(uid, "paid_models_on" if r["paid_models"] else "paid_models_off",
                 by=self.who()[2], daily_usd=r["paid_daily_usd"])
    return {"people": panel.people_list(), **panel.geo.info()}


def logout(self, b: dict):
    """POST /api/logout — «Выйти»: вход стирается (cookie сессии); по ссылке на пространство — её cookie"""
    panel = self.panel
    if self.via() == SLINK:   # ссылка на пространство: cookie стираем, ссылка живёт
        gone = f"{focus.COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Strict"
        return ("cookie", gone, {"ok": True})
    panel.auth.logout(self.session())
    return ("cookie", webauth.set_cookie("", 0), {"ok": True})


def invite_new(self, b: dict):
    """POST /api/invite/new — владелец: ссылка, короткий код и QR — одно приглашение"""
    ttl = invites.TTLS.get(str(b.get("ttl") or "7d"))
    if not ttl:
        raise ValueError("срок ссылки: " + ", ".join(invites.TTLS))
    inv = invites.new(str(b.get("space", "")), str(b.get("role") or "member"), ttl=ttl, by=self.terms_uid(),
                      uses=int(b.get("uses", 1)), access=int(b.get("access", 0)),
                      plan=str(b.get("plan") or ""), name=str(b.get("name") or ""))
    return {"path": f"/invite/{inv['code']}", "code": inv["short"], "hint": inv["hint"], "ttl": ttl,
            "uses": int(b.get("uses", 1)), "access": int(b.get("access", 0))}


def invite_device(self, b: dict):
    """POST /api/invite/device — ссылка для входа на другое устройство: себе или владелец"""
    panel = self.panel
    role = self.who()[1]
    if role in ("owner", "admin") and b.get("id") is not None:   # админ — только участникам и наблюдателям
        target = panel.admin_may(int(b["id"]), role)["id"]
    else:
        target = self.terms_uid()
    return panel.device_link(target, self.terms_uid())


def link_tg(self, b: dict):
    """POST /api/link/tg — гость: «Привязать Telegram» — ссылка на бота"""
    panel = self.panel
    uid = self.terms_uid()
    if not is_guest(uid):
        raise ValueError("Telegram у вас уже привязан")
    rid, nonce = panel.logins.start(*self.client(), link=uid)
    return {"id": rid, "link": f"https://t.me/{panel.bot_username()}?start=login_{nonce}",
            "ttl": webauth.LOGIN_TTL}


def help_call(self, b: dict, w: dict):
    """POST_W /api/help/call — тестировщик: «Позвать на помощь» — владельцу в бот"""
    panel = self.panel
    return panel.call_help(self.terms_uid(), w)


def meta(self, q: dict):
    """GET /api/meta"""
    panel = self.panel
    build = self.build
    whatsnew = self.whatsnew
    desktop_up = desktop.desktop_up
    kind, role, uid = self.who()
    tu = self.terms_uid()
    cinfo = panel.country_info(tu)
    m = panel.meta(tu)
    if m.get("space") and self.channels_on():         # свои мессенджеры и почта открыты этому пространству
        m["space"]["channels"] = True
    if "agents" in m and (role != "owner" or kind == "focus"):   # Codex — подписка владельца (30.11): другим — нет
        who = {"rec": {}} if kind == "focus" else {"person": uid or 0, "state": panel.pult.state()}
        m = {**m, "agents": [a for a in m.get("agents") or [] if not gate.why(a["id"], **who)]}
    if "agents" in m and role == "owner" and kind not in ("focus", "apitoken") and agy_journal.full_allowed(
            panel.pult.state()):                  # Antigravity: владелец включил «полный доступ» — пометка в выборе
        m = {**m, "agents": [{**a, "note": agy_journal.FULL_NOTE_SHORT, "full": True} if a.get("id") == "antigravity"
                             else a for a in m.get("agents") or []]}
    return {**m, "via": kind, "role": role, "uid": uid, "build": build,
            "whatsnew": whatsnew[:1], "lgd": (getattr(self, "lgd", None) or {}).get("meta") or {},
            "prefs": panel.prefs(tu, role), "ui": panel.ui(tu, role),
            "terms": {"version": terms.VERSION, "accepted": (acc := panel.people.accepted(tu)),
                      "line": panel.people.terms_by_use(tu) and not acc},   # гость по приглашению: строкой
            "tty": bool(role) and self.dev_tty(),         # живой терминал (задача 50) — кнопка в панели
            "desktop": role == "owner" and kind != "focus" and desktop_up(),   # рабочий стол (#206)
            "projects_ui": True,      # «Проекты» (docs/PROJECTS.md): и в пространстве (GAS-38)
            "shares": panel.shares.pending(tu) if role and kind != "focus" else 0,   # «Поделились»
            "country": {k: cinfo[k] for k in ("chosen", "need", "mismatch", "phone", "ip_cc", "check")},
            **({"slink": {**{k: (self.slink()[0] or {}).get(k)
                             for k in ("name", "exp", "forever", "rights")},
                          "terms_line": (self.slink()[0] or {}).get("aud") != "self"
                          and not panel.people.accepted(tu)}}
               if kind == SLINK else {})}       # вход по ссылке на пространство: срок и права (GAS-38)


_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def whatsnew_get(self, q: dict):
    """GET /api/whatsnew — «Что нового»: все записи (whatsnew.json и фрагменты whatsnew.d/), новее — выше, постранично
    (``offset``, ``limit`` ≤ 50). Публичный текст о продукте, без данных людей: всем ролям, гостю по ссылке, демо.
    ``date`` — из префикса id ``ГГГГ-ММ-ДД``; нет даты — пусто."""
    try:
        off, lim = max(0, int(q.get("offset") or 0)), min(50, max(1, int(q.get("limit") or 20)))
    except ValueError:
        raise ValueError("offset и limit — числа") from None
    rows = self.whatsnew
    ver = (getattr(self, "lgd", None) or {}).get("by_id") or {}          # запись → «LGD x.y.z», в которой она вышла
    page = [{"id": str(e.get("id", "")), "title": str(e.get("title", "")), "date": (m.group(1) if (
                m := _DATE.match(str(e.get("id", "")))) else ""),
             "items": [str(t) for t in e.get("items") or []],
             **({"version": ver[e["id"]]} if e.get("id") in ver else {})} for e in rows[off:off + lim]]
    return {"items": page, "total": len(rows), "next": off + lim if off + lim < len(rows) else None}


GET = {"/api/meta": meta, "/api/whatsnew": whatsnew_get, "/api/terms": terms_get, "/api/prefs": prefs_get,
       PERSONA: persona_get,
       "/api/team": team_get, TOUR: tour_get,
       "/api/country": country_get, "/api/email": email_get, "/api/passkeys": passkeys_get, "/api/oidc": oidc_get,
       "/api/people": people_get, "/api/people/debug/log": debug_log, "/api/invite/qr": invite_qr,
       "/api/people/card": people_card, "/api/people/linux": people_linux_get}
POST = {"/api/clientlog": clientlog, USES: uses, "/api/prefs": prefs_set, PERSONA: persona_set, "/api/team": team_set,
        "/api/terms/accept": terms_accept, "/api/country": country_set, FEEDBACK: feedback, TOUR: tour_set,
        "/api/passkeys/options": passkeys_options, "/api/passkeys/add": passkeys_add,
        "/api/passkeys/remove": passkeys_remove, "/api/oidc/link": oidc_link, "/api/oidc/unlink": oidc_unlink,
        "/api/email/bind": email_bind, "/api/email/confirm": email_confirm, "/api/email/remove": email_remove,
        "/api/email/options": email_options, "/api/help/ask": help_ask, "/api/help/feedback": help_feedback,
        "/api/people/role": people_role, "/api/people/level": people_level, "/api/people/debug": people_debug,
        "/api/people/providers": people_providers,
        "/api/people/remove": people_remove, "/api/people/access": people_access,
        "/api/people/linux": people_linux,
        "/api/people/name": people_name,
        "/api/people/renew": people_renew,
        "/api/people/paid-models": people_paid_models,
        "/api/logout": logout, "/api/invite/new": invite_new, "/api/invite/device": invite_device,
        "/api/link/tg": link_tg}
POST_P = {CONFIRM_API: confirm}
POST_W = {"/api/help/call": help_call}
