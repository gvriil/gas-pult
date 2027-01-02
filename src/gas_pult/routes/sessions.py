"""Маршруты области «Сессии и чат» (MONOLITH-PLAN §3.2, шаг 7): список сессий (опрос панели), бейджики первого
разговора и «Примерить на себя», фото в ленте, модель по умолчанию, строка статуса, экран окна и вопрос Claude
(``ask`` — карточка с вариантами, #464), подсказка, команды из ответа, «Шаги», переписка (``rev`` — журнал не менялся,
``team`` — сообщения команды), загрузка файла, новая сессия и папка, порядок и «Закрепить», оживить, закрыть,
«Сообщить по готовности», отправка (повтор, пустое, «Claude ждёт выбора» — 400 ``code=question``), «Отправить» ещё
раз, имя и название чата, активная в боте, уровень уведомлений, команда, модель и усилие, клавиша и пункт меню,
перезапуск.

Ветки перенесены из ``webapp.H.get``/``H.post`` как есть: ``self`` — обработчик запроса (``webapp.H``), ``panel`` —
его ``Panel``, ``build`` — версия страницы (``H.build``). Две ветки одного пути (``/api/new`` — в пространстве и нет,
``/api/active``, ``/api/model`` с ``keep``) — одна функция (``if path == P and X`` → ``if X``). Ветки после общего
``w = self.win(…)`` — ``GET_W``/``POST_W``: окно ищут ``H.get``/``H.post`` до вызова (нет — 404 «окна уже нет»,
остановлено — 404 со словами, как раньше). Общая часть ``post`` после ``self.win`` — своей долей в каждой функции,
как шла: «владелец пишет — тестировщик увидит» (``owner_seen``) — у ``/api/send``, ``/api/select``, ``/api/key``,
проверка страны поставщика (``panel.check``) — у них и у ``/api/command``, ``/api/model``. Загрузка — ``POST_RAW``
(тело читает сама, поток в файл). Права проверены до вызова — ``H.permit`` (``SPACE_OK``, ``OWNER_ONLY``,
``SLINK_NO``…), фокус- и демо-ссылка — ``H.focus_call`` (``FOCUS_*``, ``DEMO_*``, окно ссылки; демо-ответ
``Panel.demo_answer``, ``/api/sessions``, ``/api/media``, ``/api/close`` по ссылке — свои ветки ``H.focus_do``),
токен — ``H.v1_call``. Таблицы и подписи — ``routes/__init__.py``.
"""

import contextlib
import shutil
import time
import urllib.parse

from gas_pult import (
    askfull,
    chatlog,
    chatmode,
    ctxsnap,
    external,
    fallback,
    harness,
    humanize,
    notifylevel,
    outbox,
    scenarios,
    starters,
    steps,
    transcripts,
    webauth,
)
from gas_pult.access import NOTIFY_DONE
from gas_pult.botparts.base import StartScreen
from gas_pult.commands import in_space
from gas_pult.panel.sessions import find_auth
from gas_pult.routes.projects import list_sig, tasks_info
from gas_pult.uploads import MAX_FILE, mark_bare, upload_log


def sessions_list(self, q: dict):
    """GET /api/sessions"""
    panel = self.panel
    build = self.build
    pool = self.pool()
    if self.space():                          # тестировщик: без имени сервера и событий владельца
        sp = panel.space_info(self.terms_uid()) or {}
        return {"sessions": panel.sessions(pool, self.pinner()), "host": sp.get("title", ""),
                "build": build,
                "now": time.time(), "cost": panel.cost_summary(pool), "fallback": [], "space": sp}
    pinner, role = self.pinner(), self.who()[1]

    def build_list() -> dict:
        moving = [w["id"] for w in panel.pult.moving()]       # раньше списка окон: чат уже переезжает, окна ещё нет
        with panel.tmux.all_spaces() if role in ("owner", "admin") else contextlib.nullcontext():
            ss = panel.sessions(pool, pinner)  # владелец: и окна пространств (группа «Пространства»)
        return {"sessions": ss, "moving": moving, "host": panel.cfg.host, "build": build,
                "now": time.time(),                               # часы сервера: «N назад» без сдвига
                "cost": panel.cost_summary(pool),
                # лимиты подписки (5 часов, неделя) и время сброса — учётка владельца, видит только он
                "limits": ctxsnap.limits() if role == "owner" else None,
                "tasks": tasks_info(self, panel, role),   # #203; T418: + красные поручения
                "fallback": [{k: x.get(k) for k in ("ts", "w", "text")}
                             for x in fallback.recent(panel.pult.state())]}
    if self.focused is not None:
        return build_list()
    # общий кэш списка (respcache.py); состав изменился — считаем сразу
    out = panel.resp.get(("sessions", pool, pinner, role), build_list, list_sig(self, role))
    return {**out, "now": time.time()}


def starters_get(self, q: dict):
    """GET /api/starters — первый разговор: бейджики-сценарии (GAS-37)"""
    panel = self.panel
    args = (self.who()[1], bool(self.space()) or self.focused is not None, self.space() or "", str(q.get("occ") or ""))
    return panel.starters_for(*args, **starter_lang(q.get("lang")))


def starter_lang(lang) -> dict:
    """Язык бейджиков и инструкции — язык интерфейса (``lang`` от панели); русский — по умолчанию, без аргумента."""
    return {"lang": lang} if lang in starters.LANGS and lang != "ru" else {}


def scenarios_get(self, q: dict):
    """GET /api/scenarios — «Примерить на себя»: роли, день с агентом, польза"""
    errors: list[str] = []
    d = scenarios.api_data(errors)
    return {**d, "errors": errors if self.who()[1] == "owner" else []}


def media(self, q: dict):
    """GET /api/media — фото в ленте (16.11): картинки из inbox и с Диска"""
    panel = self.panel
    return panel.media(str(q.get("p") or ""))


def project_file(self, q: dict):
    """GET /api/project/file — документ из папки проекта/сессии (владелец и фокус-ссылка)"""
    panel = self.panel
    roots = panel.focus_roots(self.focused) if self.focused else None
    return panel.project_file(str(q.get("p") or ""), w=str(q.get("w") or ""), roots=roots,
                              check=q.get("check") == "1")


def default_model_get(self, q: dict):
    """GET /api/model/default — владелец: модель Claude по умолчанию для новых сессий"""
    panel = self.panel
    return panel.default_model()


def activity(self, q: dict):
    """GET /api/activity — строка статуса чата: что агент делает сейчас. ``ids`` (через запятую) — состояния своих
    отправленных сообщений (``outbox``): «не дошло» видно и после перезапуска окна."""
    panel = self.panel
    out = panel.activity(str(q.get("w") or ""))
    if ids := [x for x in str(q.get("ids") or "").split(",") if x]:
        out = {**out, "outbox": outbox.states(panel.cfg.data, ids)}
    if q.get("lost") == "1" and self.focused is None:   # не дошедшие сообщения окна — с любого устройства (28.12, P0)
        mine = None if self.who()[1] == "owner" else self.terms_uid()      # владелец видит все, остальные — свои
        out = {**out, "lost": outbox.lost(panel.cfg.data, str(q.get("w") or ""), mine)}
    return out


def outbox_get(self, q: dict):
    """GET /api/outbox — последние отправленные сообщения с текстом: восстановление владельцем"""
    panel = self.panel
    status = tuple(x for x in str(q.get("status") or "").split(",") if x in outbox.STATUSES)
    limit = int(q["limit"]) if str(q.get("limit") or "").isdigit() else 50
    return {"messages": outbox.recent(panel.cfg.data, limit, str(q.get("w") or ""), status)}


def last(self, q: dict, w: dict):
    """GET_W /api/last"""
    panel = self.panel
    return {"text": harness.of(w).last_answer(w["path"], panel.pult.home_of(w), w.get("sid") or "")}


def screen(self, q: dict, w: dict):
    """GET_W /api/screen"""
    panel = self.panel
    lines = panel.tmux.screen(w["id"], 60)
    return {"lines": lines[-40:], "auth": find_auth(lines), "login": self.login_of(w, lines),
            "ask": ask_part(panel.pult.ask_full(w["id"], lines))}      # карточка просьбы (#258): что именно, целиком


ASK_PART = 6000             # знаков просьбы в опросе экрана; длиннее — ``more``, остальное карточка берёт из /api/ask


def ask_part(ask: dict | None) -> dict | None:
    return askfull.short(ask, ASK_PART) if ask else None


def ask(self, q: dict, w: dict):
    """GET_W /api/ask — вопрос агента простыми словами, с текстом просьбы; ``full=1`` — весь текст («Прочитать
    полностью»)"""
    got = self.panel.pult.ask_full(w["id"])
    return {"ask": got if str(q.get("full") or "") == "1" else ask_part(got)}


def hint(self, q: dict, w: dict):
    """GET_W /api/hint"""
    panel = self.panel
    return {"hint": panel.next_hint(w)}


def cmds(self, q: dict, w: dict):
    """GET_W /api/cmds"""
    panel = self.panel
    return {"cmds": panel.commands(w), "host": panel.cfg.host}


def steps_get(self, q: dict, w: dict):
    """GET_W /api/steps — «Шаги» (GAS-16, слой 7): сообщение → инструменты → ответ"""
    panel = self.panel
    if harness.of(w).name != "claude":
        return {"turns": [], "note": "шаги видны только у Claude Code"}
    f = transcripts.current(w["path"], panel.pult.home_of(w), w.get("sid") or "")
    return {"turns": steps.turns(f, q.get("q", ""))}


def retry_check(self, q: dict, w: dict):
    """GET_W /api/retry/check — что агент сделал вовне и какие файлы правил в последнем ходе (для «Ответить ещё раз»)"""
    panel = self.panel
    if harness.of(w).name != "claude":
        return {"supported": False, "external": [], "files": [], "prompt": ""}
    f = transcripts.current(w["path"], panel.pult.home_of(w), w.get("sid") or "")
    return {"supported": True, **external.last_turn(f, w["path"])}


def history(self, q: dict):
    """GET /api/history — окно может быть и остановленным: переписка своя, программа агента для неё не нужна"""
    panel, w = self.panel, self.win(q.get("w"), stopped=True)
    before = int(q["before"]) if q.get("before", "").isdigit() else None
    rev = panel.chat_rev(w, panel.pult.home_of(w))
    team = panel.team_for(w) if before is None else []   # сообщения команды (teammsg.py) — добавлено
    # ``wait`` — номера сообщений, которые у панели всё ещё «в очереди», хотя уже далеко от конца ленты: свежий хвост
    # (последние 30) их не обновляет, и плашка «в очереди» висела бы вечно (владелец 20.12): отвечаем состоянием.
    wait = [int(x) for x in str(q.get("wait") or "").split(",") if x.strip().isdigit()][:30]
    queued = panel.queued_states(w, wait) if wait and before is None else {}
    if before is None and q.get("rev") and q["rev"] == rev:
        return {"same": True, "rev": rev, "team": team, **({"queued": queued} if queued else {})}   # журнал не менялся
    items, more = panel.chat_history(w, 30, before)   # весь чат: и то, что было до смены модели или аккаунта
    owner = self.focused is None and not self.space() and self.who()[1] == "owner"
    humanize.mark_errors(items, raw=owner)     # ошибка — простыми словами; исходный текст — только владельцу
    self.product_seen(items)
    return {"items": items, "more": more, "rev": rev, **({"team": team} if before is None else {}),
            **({"queued": queued} if queued else {})}


def upload(self):
    """POST /api/upload — поток в файл, не в память; ``w`` — проект на Диске"""
    panel = self.panel
    w = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query)).get("w", "")
    if w and self.focused and not panel.focus_owns(self.focused, w):
        w = ""                               # фокус-ссылка — только её сессия; чужая — в inbox
    space = self.space() or ""               # человек пространства: файл — в inbox его пространства, один обработчик
    if self.raw is not None:
        return {"path": panel.upload(self.headers.get("X-File-Name", "file"), self.raw, w=w, who=self.rec_owner(),
                                     **({"space": space} if space else {}))}
    n = int(self.headers.get("Content-Length", 0))
    if n <= 0:
        raise ValueError("файл пустой: перетащите запись сначала на рабочий стол, потом сюда")
    if n > MAX_FILE:
        raise ValueError("файл больше 2 ГБ")
    if n > 50 << 20 and n > shutil.disk_usage(panel.cfg.data).free - (1 << 30):
        raise ValueError("на сервере не хватает места для такого файла")
    t0 = time.monotonic()
    out = {"path": panel.upload(self.headers.get("X-File-Name", "file"), self.rfile, size=n, w=w, who=self.rec_owner(),
                                **({"space": space} if space else {}))}
    upload_log(n, time.monotonic() - t0, "focus" if self.focused else self.via())
    return out


def starter(self, b: dict):
    """POST /api/starter — нажали бейджик: текст агенту + замер (без текста)"""
    panel = self.panel
    sid = str(b.get("id", ""))[:40]
    panel.events.event("starter", "", starter=sid, w=str(b.get("w") or "")[:40])
    wid = str(b.get("w") or "")             # «добавь задачу» — только в чатах владельца (задачи — его)
    try:                                    # без tmux (macOS в CI, сбой) — бейджик всё равно работает
        win = next((x for x in panel.tmux.windows() if x["id"] == wid), None) if wid else None
    except OSError:
        win = None
    mine = self.who()[1] == "owner" and self.focused is None             # задачи — владельца, а не гостя по ссылке
    return {"prompt": starters.prompt(sid, tasks=mine and not (win and in_space(win)), **starter_lang(b.get("lang")))}


def new(self, b: dict):
    """POST /api/new"""
    panel = self.panel
    if (slug := self.space()):
        return panel.new_in_space(slug, str(b.get("name", "")), str(b.get("effort") or ""),
                                  uid=self.terms_uid(), focus_rec=self.active_focus(),
                                  profile=str(b.get("profile") or ""), model=str(b.get("model") or ""),
                                  mode=chatmode.check(b["mode"]) if b.get("mode") else "")
    return panel.new(int(b.get("i", -1)), str(b.get("profile", "")), self.person(), self.terms_uid(),
                     focus_rec=self.active_focus(), mode=chatmode.check(b["mode"]) if b.get("mode") else "",
                     model=str(b.get("model") or ""), effort=str(b.get("effort") or ""),
                     mcp_off=b.get("mcp_off") if isinstance(b.get("mcp_off"), list) else None)


def default_model_set(self, b: dict):
    """POST /api/model/default — только явной настройкой — не из чата"""
    panel = self.panel
    return panel.default_model(str(b.get("model") or ""))


def route(self, b: dict):
    """POST /api/route — подсказка модели по первому сообщению (router.py)"""
    panel = self.panel
    return panel.route(str(b.get("text", ""))[:2000], self.terms_uid())


def place(self, b: dict):
    """POST /api/place — «одно окно»: до трёх мест для поручения и подсказка исполнителя; ничего не отправляет"""
    panel = self.panel
    return panel.place(str(b.get("text", "")), panel.sessions(None, self.pinner()), self.terms_uid())


def voice_card(self, b: dict):
    """POST /api/voice/card — «одна кнопка»: сказанное → карточка на подтверждение; ничего не создаёт и не отправляет"""
    return self.panel.voice_card(str(b.get("text", "")), str(b.get("tz") or ""))


def order(self, b: dict):
    """POST /api/order — свой порядок: закреплённые, проекты, чаты (20.11)"""
    panel = self.panel
    ids = panel.projects.set_order(self.pinner(), str(b.get("grp") or ""), b.get("ids") or [])
    panel._proj = (0.0, {})
    return {"ok": True, "ids": ids}


def pin(self, b: dict):
    """POST /api/pin — «Закрепить» / «Открепить»: проект, сессия или чат"""
    panel = self.panel
    if self.space() and (b.get("project") or b.get("id")):
        # человеку пространства — только открытый чат своего пространства (окно ``w``): проект и завершённый чат
        # по id — не его (проект владельца и чужого пространства не подтверждаем и не сохраняем: «нет»)
        raise LookupError("проекта нет — обновите список")
    return panel.pin(self.pinner(), b.get("on", True) is not False, str(b.get("project") or ""),
                     str(b.get("w") or ""), str(b.get("id") or ""), str(b.get("sid") or ""))


def stopped_clear(self, b: dict):
    """POST /api/stopped/clear — «Убрать все остановленные» — окна, журналы остаются"""
    panel = self.panel
    return panel.clear_stopped()


def folder(self, b: dict):
    """POST /api/folder — «Новая папка» → сессия в ней (как 📁 в боте)"""
    panel = self.panel
    return panel.new_folder(str(b.get("name", "")), str(b.get("profile", "")), self.person(),
                            self.terms_uid(), focus_rec=self.active_focus())


def revive(self, b: dict):
    """POST /api/revive — разбудить спящий / поднять остановленный чат. Участник — только своё окно (как «Закрыть» и
    «Удалить» своих, GAS-126); участник пространства — окно своего пространства; владелец и админ — любое"""
    panel = self.panel
    _, role, uid = self.who()
    if self.space():
        self.space_win(b)                      # чужое окно и окно другого пространства — «окна уже нет» (404)
    elif role not in ("owner", "admin") and getattr(self, "focused", None) is None:
        w = panel.tmux.window(str(b.get("w", "")))
        if not w or str(w.get("by") or "") != str(uid):
            raise LookupError("окна уже нет")  # чужое окно не будим и не поднимаем
    return panel.revive(str(b.get("w", "")), self.terms_uid(), focus_rec=self.active_focus())


def close(self, b: dict):
    """POST /api/close — и остановленную: окно с оболочкой просто закрыть"""
    panel = self.panel
    w = panel.session_window(b.get("w"))
    if b.get("schedule"):                      # сессия модуля: оставить / приостановить / выключить
        panel.set_schedule(w["path"], str(b["schedule"]), self.terms_uid())
    r = panel.close_ex(w, force=True) if b.get("force") is True else panel.close_ex(w)   # + черновик
    if r["result"] == "закрыто":
        panel.focus.end_window(w["id"])        # фокус-ссылки этой сессии гаснут сразу
    return r


def notify_done(self, b: dict, w: dict):
    """POST_W NOTIFY_DONE — одно сообщение в бот, когда ход закончится (бот следит)"""
    panel = self.panel
    return {"result": panel.pult.ask_notify_done(w["id"], self.terms_uid())}


def send(self, b: dict, w: dict):
    """POST_W /api/send"""
    panel = self.panel
    if b.get("tm") and w.get("tm") and str(b["tm"]) != w["tm"]:
        raise LookupError("окна уже нет")      # сервер перезагрузили: под этим номером другой чат, страница найдёт свой
    w = panel.pult.settled(w)                  # чат прямо сейчас меняет модель — дождёмся его нового окна
    helper = self.who()[1] in ("owner", "admin")
    if w.get("space") and helper:
        panel.owner_seen[w["id"]] = time.time()      # владелец пишет или отвечает — тестировщик увидит
    panel.check(w.get("profile") or "claude", self.terms_uid())   # сессия этого поставщика — для страны?
    text = mark_bare(str(b.get("text", "")).strip())   # файл без подписи — пометка агенту (uploads.py)
    text = panel.pult.with_files(w, text, self.rec_owner())   # где текст документа: PDF откроет не всякая модель
    if not text:
        raise ValueError("пустое сообщение")
    mid = str(b.get("id", ""))[:64]           # повтор после обрыва связи — не «тот же вопрос»
    src = "focus" if self.focused is not None else "panel"
    panel.events.event("recv", mid, w=w["id"], src=src,
                       len=len(text), sha=chatlog.sha(text), dev=webauth.device(self.client()[1]),
                       via=self.via() + ("·pwa" if self.headers.get("X-Pult-Pwa") == "1" else ""))
    # текст — на диск до любой вставки (outbox.py): не дошло, упала служба — он цел
    rec = panel.outbox_accept(w, mid, text, self.terms_uid(), src)
    mid = rec["mid"]
    if rec["known"]:                                   # уже в окне — и после перезапуска службы не вставляем дважды
        panel.events.event("dup", mid, w=w["id"])
        return {"ok": True, "dup": True, "id": mid, "state": rec["status"]}
    if (ago := panel.repeat.check(w["id"], text, mid=mid)) is not None:
        panel.events.event("repeat_stop", mid, w=w["id"], ago=ago)
        why = (f"Этот вопрос уже отправлен {max(1, ago // 60)} мин назад — ответ появится выше. "
               "Нужно ещё раз — отправьте снова в течение 2 минут.")
        panel.outbox_mark(mid, "failed", why)
        raise ValueError(why)
    baseline = panel.delivery_count(w, text)
    payload = text if self.focused is None else panel.focus.mark_guest(w["id"], self.focused, text)
    try:
        with panel.pult.via(src):
            dup = panel.send(w, payload, mid)
    except StartScreen as e:                           # 28.12, P0: окно на стартовом экране — не вставляем, а ждём
        panel.events.event("queued", mid, w=w["id"], why=str(e)[:80])
        panel.outbox_mark(mid, "queued", str(e))
        panel.defer_send(w, payload, text, mid, baseline, src)
        return {"ok": True, "dup": False, "id": mid, "state": "queued", "queued": True}
    except Exception as e:
        panel.events.event("send_error", mid, w=w["id"], err=f"{type(e).__name__}: {e}")
        panel.outbox_mark(mid, "failed", str(e))
        raise
    panel.events.event("dup" if dup else "inserted", mid, w=w["id"])
    if not dup:
        self.product("send", via=src)
        panel.confirm_delivery(w, mid, text, baseline)
    panel.repeat.done(w["id"], text, mid=mid)
    return {"ok": True, "dup": dup, "id": mid, "state": "pasted"}


def resend(self, b: dict, w: dict):
    """POST_W /api/resend — «Отправить» у строки «Не отправлено» — Enter после проверки"""
    panel = self.panel
    return {"result": panel.pult.push_enter(w["id"], str(b.get("sha", ""))[:12])}


def rename(self, b: dict, w: dict):
    """POST_W /api/rename"""
    panel = self.panel
    return {"name": panel.tmux.rename(w["id"], str(b.get("name", "")))}


def title(self, b: dict, w: dict):
    """POST_W /api/title — название чата (вторая часть), не имя окна; "" — авто"""
    panel = self.panel
    return panel.set_title(w, b.get("title"))


def active(self, b: dict, w: dict):
    """POST_W /api/active"""
    panel = self.panel
    if w.get("space"):
        raise ValueError("сессия демо-пространства не бывает активной в чате бота — откройте её в панели")
    panel.pult.set_state(active=w["id"])
    return {"ok": True}


def notify_level(self, b: dict, w: dict):
    """POST_W /api/notify/level — уровень уведомлений этой сессии (notifylevel.py)"""
    panel = self.panel
    lv = str(b.get("level") or "")
    if (person := self.person()) is not None:       # человек: своя настройка своего окна (people.json); бот — нет
        if str(w.get("by") or "") != str(person):
            raise LookupError("окна уже нет")
        return {"notify": panel.people.set_notify_level(person, notifylevel.key_of(w), lv), "own": lv != "inherit"}
    panel.pult.edit_state(lambda st: {"notify_levels": notifylevel.updated(st, w["id"], lv)})
    return {"notify": notifylevel.level(panel.pult.state(), w["id"])}


def command(self, b: dict, w: dict):
    """POST_W /api/command"""
    panel = self.panel
    panel.check(w.get("profile") or "claude", self.terms_uid())   # сессия этого поставщика — для страны?
    return panel.command(w, int(b.get("i", -1)))


def model(self, b: dict, w: dict):
    """POST_W /api/model — только запомнить модель для перезапуска (``keep``) или модель — только этого чата
    (перезапуск с --model)"""
    panel = self.panel
    panel.check(w.get("profile") or "claude", self.terms_uid())   # сессия этого поставщика — для страны?
    if b.get("keep"):   # только запомнить модель для перезапуска — без перезапуска
        return panel.keep_model(w, str(b.get("name", "")))
    return panel.model(w, str(b.get("name", "")), self.terms_uid(),
                       effort=str(b["effort"]) if b.get("effort") is not None else None,
                       **({"force": True} if b.get("force") is True else {}),
                       focus_rec=self.active_focus())


def effort(self, b: dict, w: dict):
    """POST_W /api/effort"""
    panel = self.panel
    return {"lines": panel.effort(w, str(b.get("level", "")))}


def owner_decides(self, w: dict, **pick):
    """Пункт меняет права всех сессий Claude Code (``humanize.OWNER_ONLY``) — нажать может только владелец в своём
    входе: не участник, не админ и не гость по ссылке."""
    if self.who()[1] == "owner" and self.focused is None:
        return
    if humanize.picked(humanize.parse(self.panel.tmux.screen(w["id"], 60)), **pick) in humanize.OWNER_ONLY:
        raise PermissionError("Это решает владелец пульта: правило изменится для всех чатов")


def asked(b: dict) -> dict:
    """Отпечаток просьбы, которую человек прочитал: сменилась — нажатия не будет."""
    return {"sig": str(b["sig"])[:40]} if b.get("sig") else {}


def key(self, b: dict, w: dict):
    """POST_W /api/key"""
    panel = self.panel
    owner_decides(self, w, key=str(b.get("key", "")))
    helper = self.who()[1] in ("owner", "admin")
    if w.get("space") and helper:
        panel.owner_seen[w["id"]] = time.time()      # владелец пишет или отвечает — тестировщик увидит
    panel.check(w.get("profile") or "claude", self.terms_uid())   # сессия этого поставщика — для страны?
    done = self.product_pick(w, key=str(b.get("key", "")))
    lines = panel.key(w, str(b.get("key", "")), **asked(b))
    done()                                          # ответ — в журнал, только если нажатие прошло (Н9)
    return {"lines": lines}


def select(self, b: dict, w: dict):
    """POST_W /api/select"""
    panel = self.panel
    helper = self.who()[1] in ("owner", "admin")
    if w.get("space") and helper:
        panel.owner_seen[w["id"]] = time.time()      # владелец пишет или отвечает — тестировщик увидит
    panel.check(w.get("profile") or "claude", self.terms_uid())   # сессия этого поставщика — для страны?
    owner_decides(self, w, n=str(b.get("n", "")), text=str(b.get("text", "")))
    go = b.get("go", True) is not False            # go: false — только выделить пункт
    done = self.product_pick(w, n=str(b.get("n", "")), text=str(b.get("text", ""))) if go else None
    lines = panel.select(w, str(b.get("text", "")), str(b.get("n", "")), go, **asked(b))
    if done:
        done()                                      # ответ — в журнал, только если выбор прошёл (Н9)
    return {"lines": lines}


def restart(self, b: dict):
    """POST /api/restart — смена поставщика/модели и перезапуск, включая остановленные сессии."""
    panel = self.panel
    wid = str(b.get("w") or "")
    w = panel.window(wid) or panel.session_window(wid)
    role = self.who()[1]
    mine = getattr(self, "focused", None) is not None or str(w.get("by") or "") == str(self.terms_uid())
    change = str(b.get("profile", "")) not in ("", w.get("profile") or w.get("mark") or "")
    if role == "member" and not mine:
        raise PermissionError("участник перезапускает только свои чаты")   # чужое окно — владельца или другого человека
    if role == "admin" and change and not mine:   # владелец 19.12: админ меняет поставщика у своих чатов, как участник
        raise PermissionError("админ меняет поставщика только у своих чатов")
    kw: dict = {}
    if b.get("model") is not None:                  # пустая строка — «Авто»: вернуть модель по умолчанию (T784)
        kw["model"] = str(b["model"])
    if b.get("effort") is not None:                 # усилие — у Codex и Antigravity применяется перезапуском окна
        kw["effort"] = str(b["effort"])
    if b.get("handoff"):
        kw["handoff"] = True
    if b.get("force") is True:                      # человек согласился остановить фоновые задачи сессии
        kw["force"] = True
    return panel.restart(w, str(b.get("profile", "")), b.get("keep", True) is not False, self.terms_uid(),
                         focus_rec=self.active_focus(), **kw)


GET = {"/api/sessions": sessions_list, "/api/starters": starters_get, "/api/scenarios": scenarios_get,
       "/api/media": media, "/api/project/file": project_file, "/api/model/default": default_model_get,
       "/api/activity": activity, "/api/outbox": outbox_get, "/api/history": history}
GET_W = {"/api/last": last, "/api/screen": screen, "/api/ask": ask, "/api/hint": hint, "/api/cmds": cmds,
         "/api/steps": steps_get, "/api/retry/check": retry_check}
POST_RAW = {"/api/upload": upload}
POST = {"/api/starter": starter, "/api/new": new, "/api/model/default": default_model_set, "/api/route": route,
        "/api/place": place, "/api/voice/card": voice_card,
        "/api/order": order, "/api/pin": pin, "/api/stopped/clear": stopped_clear, "/api/folder": folder,
        "/api/revive": revive, "/api/close": close, "/api/restart": restart}
POST_W = {NOTIFY_DONE: notify_done, "/api/send": send, "/api/resend": resend, "/api/rename": rename,
          "/api/title": title, "/api/active": active, "/api/notify/level": notify_level, "/api/command": command,
          "/api/model": model, "/api/effort": effort, "/api/key": key, "/api/select": select}
