"""Маршруты «Мессенджера» (``hub/``): люди и агенты, их каналы, чаты без привязки, переписка человека одной лентой.

У владельца и у участника — своя база в своей папке (``messengers.person``): чужие каналы не видны. Отправки здесь нет.
Выключатель — ``hub = false`` в config.toml."""

import contextvars
import re
import threading
import urllib.parse
from pathlib import Path

from gas_pult import drafts, inbox
from gas_pult import messengers as M
from gas_pult.hub import feed, store
from gas_pult.routes.messengers import scope


def _hub() -> store.Hub:
    return store.Hub(M.root() / "hub.sqlite3")


def _on(self) -> bool:
    return bool(getattr(self.panel.cfg, "hub", True))


def _need(self):
    if not _on(self):
        raise ValueError("модуль «Мессенджер» выключен (hub = false в config.toml)")


def hub_get(self, q: dict):
    """GET /api/hub — «Мессенджер»: огоньки каналов, люди и агенты, чаты без привязки, подсказки (только чтение)"""
    if not _on(self):
        return {"enabled": False}
    if q.get("probe") == "1":                          # кнопка в шапке: только «включено ли», без мостов и почты
        return {"enabled": True}
    with scope(self):
        hub = _hub()
        ents = hub.listing()
        rows = inbox.gather()
        lights = feed.lights()
        free = feed.all_chats(feed.unlinked(rows, hub), hub, [x["svc"] for x in lights if x["state"] == "ok"])
        return {"enabled": True, "lights": lights, "people": [e for e in ents if e["kind"] == "human"],
                "agents": [e for e in ents if e["kind"] == "agent"], "unlinked": free[:300],
                "suggest": feed.suggest([c for c in free if c["kind"] == "user"], ents),
                "merge_suggest": hub.merge_suggest(), "boxes": feed.mail_boxes(), **hub.marks()}


def hub_feed(self, q: dict):
    """GET /api/hub/feed — переписка человека или агента по его каналам одной лентой (id, limit); только чтение"""
    _need(self)
    with scope(self):
        hub = _hub()
        ent = hub.get(str(q.get("id") or ""))
        return {"entity": ent, **feed.timeline(ent, max(1, min(int(q.get("limit") or 30), 100)))}


MEDIA_SVC = ("whatsapp",)                          # где уже умеем отдавать файл; MAX и Telegram — следующими PR
_MEDIA_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
                ".gif": "image/gif", ".mp4": "video/mp4", ".ogg": "audio/ogg", ".opus": "audio/ogg",
                ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".pdf": "application/pdf"}


def hub_media(self, q: dict):
    """GET /api/hub/media — файл из своего чата (svc, chat, id): до 25 МБ, безопасный тип; чужого не отдаёт"""
    _need(self)
    svc, chat, mid = str(q.get("svc") or ""), str(q.get("chat") or ""), str(q.get("id") or "")
    if svc not in MEDIA_SVC or not chat or not mid:
        raise ValueError("файлы из этого канала пока не отдаём")
    with scope(self):                                  # свои мосты: чужой человек или пространство — чужая папка, отказ
        if not any(str(r.get("id")) == mid for r in M.inbox_read(M.svc_dir(svc), chat=chat)):
            raise LookupError("файл не найден")        # сообщения нет в чате этого человека
        try:
            got = M.call(svc, "download", timeout=150, chat=chat, id=mid)
        except (M.BridgeError, M.ConsentRequired, M.NotInstalled) as e:
            raise ValueError(str(e)) from None
        root = (M.svc_dir(svc) / "media").resolve()
        path = Path(str(got.get("path") or "")).resolve()
        if not path.is_file() or root not in path.parents:
            raise LookupError("файл не найден")
        if path.stat().st_size > M.MEDIA_MAX:
            raise ValueError(M.too_big_text(path.stat().st_size))
        ctype = _MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
        name = re.sub(r"[^\w.\- ]+", "_", str(got.get("name") or path.name))[-80:].lstrip(".") or "file"
        ascii_name = re.sub(r"[^A-Za-z0-9._\- ]+", "_", name).strip() or "file"
        hdrs = {"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''"
                                       f"{urllib.parse.quote(name, safe='')}",
                "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox",
                "Cache-Control": "private, max-age=300"}
        return (ctype, path.read_bytes(), hdrs)


def hub_import_get(self, q: dict):
    """GET /api/hub/import — кого импортировать галочками: чаты без привязки и контакты WhatsApp (только чтение)"""
    _need(self)
    with scope(self):
        return {"items": feed.candidates(inbox.gather(), _hub())}


def hub_import(self, b: dict):
    """POST /api/hub/import — импорт отмеченных: каждому чату человек или привязка к ``entity``; confirmed обязателен"""
    _need(self)
    with scope(self):
        items = b.get("items")
        if not isinstance(items, list):
            raise ValueError("отметьте, кого импортировать")
        return _hub().import_items([x for x in items if isinstance(x, dict)], confirmed=b.get("confirmed") is True)


def hub_merge(self, b: dict):
    """POST /api/hub/merge — объединить двух людей с предпросмотром и отменой (act: preview, merge, undo; id, into)"""
    _need(self)
    with scope(self):
        hub, act = _hub(), str(b.get("act") or "preview")
        if act == "preview":
            return hub.merge_preview(str(b.get("into") or ""), str(b.get("id") or ""))
        if act == "merge":
            return hub.merge(str(b.get("into") or ""), str(b.get("id") or ""), confirmed=b.get("confirmed") is True)
        if act == "undo":
            return hub.unmerge(str(b.get("id") or ""))
        raise ValueError("действие: preview, merge, undo")


SEND_MAX = 4000
_OP = re.compile(r"[A-Za-z0-9_-]{16,64}")
UNKNOWN = ("Результат неизвестен: сообщение могло уйти. Проверьте переписку, прежде чем отправлять ещё раз")


def _strict_origin(self) -> None:
    """Запрос — со страницы этой панели: заголовок ``Origin`` обязателен (или ``Sec-Fetch-Site: same-origin``), адрес —
    точно наш или из ``origins`` настроек, схема — https (``http`` — только свой компьютер). Ослабленная ``same_origin``
    у «Да» пропускает запрос без ``Origin``; для отправки людям этого мало (слепое ревью #1245, находка 5)."""
    h = self.headers
    origin, site = h.get("Origin", ""), h.get("Sec-Fetch-Site", "")
    if site and site != "same-origin":
        raise ValueError("запрос не со страницы панели")
    if not origin:
        if site != "same-origin":
            raise ValueError("запрос не со страницы панели")
        return
    u = urllib.parse.urlparse(origin)
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    if origin in getattr(self.panel.cfg, "origins", ()):
        return
    if u.netloc != h.get("Host", "") or not (u.scheme == "https" or (u.scheme == "http" and local)):
        raise ValueError("запрос не со страницы панели")


AMBIGUOUS = ("TimeoutError", "CancelledError", "ConnectionError", "ConnectionResetError", "BrokenPipeError", "OSError",
             "IncompleteReadError", "ClientError", "ServerDisconnected", "мост не отвечает", "мост ответил непонятно")


def _run(svc: str, pid: str, hub: store.Hub, op: str) -> None:
    """Выполнить подтверждённый черновик и записать итог операции. ``sent`` — только если мост ответил непустым
    ответом без ошибки. Ошибка моста, где сообщение точно не отправлялось, — ``failed`` («Не удалось»). Таймаут, обрыв,
    пустой или непонятный ответ, исключение внутри моста вроде ``TimeoutError`` — ``unknown``: сообщение могло уйти,
    повтор без проверки переписки создал бы дубль (слепое ревью #1245)."""
    from gas_pult.connectors import _core

    def unknown(why: str) -> None:
        _core.settle(svc, pid, error=f"{UNKNOWN} ({why[:120]})")
        hub.send_set(op, "unknown")
    try:
        res = M.call(svc, "apply", timeout=90, id=pid)
    except M.BridgeError as e:
        if "НЕИЗВЕСТНО" in str(e) or any(str(e).startswith(m) or f"{m}:" in str(e) for m in AMBIGUOUS):
            return unknown(str(e))
        _core.settle(svc, pid, error=str(e) or "ошибка без текста")
        hub.send_set(op, "failed")
    except (OSError, ValueError, RuntimeError) as e:             # TimeoutError — это OSError
        unknown(type(e).__name__)
    except BaseException:
        hub.send_set(op, "unknown")
        raise
    else:
        if not isinstance(res, dict) or not res:                 # пустой ответ — не доказательство отправки
            return unknown("пустой ответ моста")
        hub.send_set(op, "sent")


_WHY: dict[str, str] = {}                               # почему не ушло (операция → причина): показать человеку


def _run_space(p: dict, hub: store.Hub, op: str, approvals) -> None:
    """Отправка из пространства: тот же исполнитель, что у «Да» на черновик канала (``member_reply``)."""
    from gas_pult import member_reply
    try:
        err = member_reply._send_message(p, approvals)
    except BaseException:
        hub.send_set(op, "unknown")
        raise
    if err and err != member_reply.UNKNOWN:
        if len(_WHY) > 200:
            _WHY.clear()
        _WHY[op] = err[:200]
    hub.send_set(op, "sent" if not err else "unknown" if err == member_reply.UNKNOWN else "failed")


def _where(hub: store.Hub, b: dict) -> tuple[dict, dict]:
    """Кому: канал человека (``id``, ``cid``) или сам чат — группа либо собеседник без карточки (``svc``, ``chat``
    без ``id``). Чат без карточки берём только из списка чатов мессенджера: адрес вручную не проходит."""
    if not b.get("id"):
        from gas_pult import member_reply
        svc, chat = str(b.get("svc") or ""), str(b.get("chat") or "")
        if svc not in M.SERVICES or not chat:
            raise ValueError("отсюда уходят только сообщения мессенджеров; письмо — через «Входящие»")
        name = member_reply.target(svc, chat)
        if not name:
            raise LookupError("этого чата нет в списке мессенджера — обновите список")
        if name.startswith("канал: "):
            raise ValueError("это канал — писать в него нельзя")
        return {"id": "", "name": name}, {"id": f"{svc}:{chat}", "svc": svc, "chat": chat}
    ent = hub.get(str(b["id"]))
    if ent.get("archived") or ent.get("merged_into"):
        raise ValueError("карточка в архиве или объединена с другой — откройте основную и отправьте оттуда")
    ch = next((c for c in ent["channels"] if c["id"] == str(b.get("cid") or "") and c["chat"]), None)
    if ch is None:
        raise LookupError("такого канала у этого человека нет, он разъединён или без чата — обновите карточку")
    if (str(b.get("svc") or ""), str(b.get("chat") or "")) != (ch["svc"], ch["chat"]):
        raise ValueError("привязка канала изменилась после вашего выбора — проверьте адрес и выберите снова")
    return ent, ch


def _journal(self, hub: store.Hub, ent: dict, ch: dict, pid: str, n: int) -> None:
    """След отправки без текста; его сбой отправку не повторяет."""
    try:
        hub.log_send(ent["id"], ch["id"], ch["svc"], n)
        self.audit("hub_send", pid, svc=ch["svc"][:24], n=n)
    except Exception as e:
        print("hub_send: журнал:", type(e).__name__, flush=True)


def hub_send(self, b: dict):
    """POST /api/hub/send — отправить текст человеку по выбранному каналу кнопкой в панели (нажатие и есть «Да»)"""
    _need(self)
    self.same_origin()
    _strict_origin(self)                    # только со страницы панели: чужой сайт с нашей cookie не пройдёт
    if self.via() != "browser":             # не токен, не фокус-ссылка, не мост: отправляет человек в панели
        raise PermissionError("отправляет только человек из панели")
    op = str(b.get("op") or "")
    if not _OP.fullmatch(op):
        raise ValueError("нет номера операции — обновите страницу")
    with scope(self):
        space = bool(M.space_slug())
        if M.person_base() is not None and not space:
            raise ValueError("отправка из «Мессенджера» у участника — следующим шагом; пока — «Входящие» и «Да»")
        hub = _hub()
        ent, ch = _where(hub, b)
        if ch["svc"] not in M.SERVICES:
            raise ValueError("отсюда пока уходят только сообщения мессенджеров; письмо — через «Входящие»")
        text = str(b.get("text") or "").strip()
        if not text:
            raise ValueError("пустое сообщение")
        if len(text) > SEND_MAX:
            raise ValueError(f"длиннее {SEND_MAX} знаков")
        svc = ch["svc"]
        r = hub.send_begin(op, ent["id"], ch["id"], svc, ch["chat"], text, force=b.get("force") is True)
        if not r["new"]:                                          # повтор: второй отправки нет
            if r.get("dup") and r["state"] == "unknown":
                raise ValueError(UNKNOWN + " — «Отправить всё равно», если вы проверили")
            return {"ok": True, "dup": True, "op": r["op"], "state": r["state"], "id": r.get("pid", ""), "svc": svc,
                    "to": ent["name"]}
        if space:                                                 # мост и черновик — в папке пространства
            if not hub.send_grant(op, op):
                return {"ok": True, "dup": True, "op": op, "state": "granted", "svc": svc, "to": ent["name"]}
            _journal(self, hub, ent, ch, op, len(text))
            ctx = contextvars.copy_context()
            threading.Thread(target=ctx.run, args=(_run_space, {"svc": svc, "chat": ch["chat"], "body": text}, hub, op,
                                                   self.panel.approvals), daemon=True).start()
            return {"ok": True, "op": op, "state": "granted", "svc": svc, "to": ent["name"]}
        try:
            d = inbox.reply({"svc": svc, "chat": ch["chat"], "from": ent["name"]}, text)   # тот же черновик, что у «Да»
            pid = str(d["id"])
            digest = drafts.peek(None, svc, pid)["digest"]
        except BaseException:
            hub.send_set(op, "failed")                            # до «Да» ничего не ушло — можно нажать ещё раз
            raise
        if not hub.send_grant(op, pid):
            return {"ok": True, "dup": True, "op": op, "state": "granted", "id": pid, "svc": svc, "to": ent["name"]}
        self.panel.approvals.grant("", svc, pid, digest)                                   # «Да» — этим нажатием
        inbox.mark_own(self.panel.cfg.data, svc, pid)
        _journal(self, hub, ent, ch, pid, len(text))
        threading.Thread(target=_run, args=(svc, pid, hub, op), daemon=True).start()
        return {"ok": True, "op": op, "state": "granted", "id": pid, "svc": svc, "to": ent["name"]}


def hub_send_state(self, q: dict):
    """GET /api/hub/send/state — итог отправки по номеру операции: granted, sent, failed, unknown (исход неизвестен)"""
    _need(self)
    if self.via() != "browser":
        raise PermissionError("только человек из панели")
    with scope(self):
        r = _hub().send_get(str(q.get("op") or ""))
        if r is None:
            raise LookupError("такой операции нет")
        return {"op": r["op"], "state": r["state"], "svc": r["svc"], "why": _WHY.get(r["op"], "")}


def hub_entity(self, b: dict):
    """POST /api/hub/entity — завести человека или агента, переименовать, в архив и обратно (act, id, kind, name)"""
    _need(self)
    with scope(self):
        hub, act = _hub(), str(b.get("act") or "create")
        if act == "create":
            return hub.add_entity(str(b.get("kind") or ""), str(b.get("name") or ""), str(b.get("note") or ""))
        eid = str(b.get("id") or "")
        if act == "edit":
            return hub.edit_entity(eid, b.get("name"), b.get("note"))
        if act in ("archive", "restore"):
            return hub.edit_entity(eid, archived=act == "archive")
        raise ValueError("действие: create, edit, archive, restore")


def hub_mark(self, b: dict):
    """POST /api/hub/mark — чат или человек (id) в «Избранное» или в папку (folder) и обратно (on: true | false)"""
    _need(self)
    if not isinstance(b.get("on"), bool):
        raise ValueError("on: true или false")
    with scope(self):
        return _hub().mark(str(b.get("id") or ""), str(b.get("folder") or store.FAV), b["on"])


def hub_folder(self, b: dict):
    """POST /api/hub/folder — папка мессенджера: act create | rename | remove | restore (id, name); чаты остаются"""
    _need(self)
    with scope(self):
        return _hub().folder(str(b.get("act") or ""), str(b.get("id") or ""), str(b.get("name") or ""))


def hub_channel(self, b: dict):
    """POST /api/hub/channel — добавить канал (адрес или чат из ленты, с confirmed) и разъединить (act, id, svc, ...)"""
    _need(self)
    with scope(self):
        hub, act = _hub(), str(b.get("act") or "add")
        if act == "add":
            return hub.add_channel(str(b.get("id") or ""), str(b.get("svc") or ""), value=str(b.get("value") or ""),
                                   chat=str(b.get("chat") or ""), label=str(b.get("label") or ""),
                                   confirmed=b.get("confirmed") is True)
        if act == "unlink":
            return hub.unlink(str(b.get("cid") or ""))
        raise ValueError("действие: add, unlink")


def hub_user(self, b: dict):
    """POST /api/hub/user — связать контакт с пользователем пульта отдельной записью или снять связь (act, id, uid)"""
    _need(self)
    with scope(self):
        hub, act = _hub(), str(b.get("act") or "link")
        if act == "link":
            return hub.link_user(str(b.get("id") or ""), str(b.get("uid") or ""))
        if act == "unlink":
            return hub.unlink_user(str(b.get("id") or ""))
        raise ValueError("действие: link, unlink")


def hub_matches(self, q: dict):
    """GET /api/hub/matches — «Возможные совпадения»: Точно, Вероятно, возможно тёзки (только чтение, из базы)"""
    _need(self)
    with scope(self):
        from gas_pult.hub import match
        return match.find(_hub())


def hub_signals(self, b: dict):
    """POST /api/hub/signals — собрать признаки контактов (телефон, почта, ник, имя); в ответе только числа"""
    _need(self)
    with scope(self):
        from gas_pult.hub import signals
        rows = inbox.gather()
        return signals.collect(_hub(), rows, bodies=signals.mail_bodies([r for r in rows if r.get("svc") == "mail"]))


def hub_match(self, b: dict):
    """POST /api/hub/match — act: preview | merge | undo | different; пары — [[ключ, ключ]]; merge только с confirmed"""
    _need(self)
    with scope(self):
        from gas_pult.hub import match
        act, hub = str(b.get("act") or ""), _hub()
        pairs = [p for p in (b.get("pairs") or []) if isinstance(p, (list, tuple)) and len(p) == 2]
        if act == "preview":
            return {"items": match.preview(hub, pairs)}
        if act == "merge":
            return match.merge_pairs(hub, pairs, confirmed=b.get("confirmed") is True)
        if act == "undo":
            return match.undo(hub, [o for o in (b.get("undo") or []) if isinstance(o, dict)])
        if act == "different":
            return match.different(hub, pairs)
        raise ValueError("act: preview, merge, undo или different")


GET = {"/api/hub": hub_get, "/api/hub/feed": hub_feed, "/api/hub/media": hub_media, "/api/hub/import": hub_import_get,
       "/api/hub/send/state": hub_send_state, "/api/hub/matches": hub_matches}
POST = {"/api/hub/entity": hub_entity, "/api/hub/channel": hub_channel, "/api/hub/user": hub_user,
        "/api/hub/import": hub_import, "/api/hub/merge": hub_merge, "/api/hub/send": hub_send,
        "/api/hub/signals": hub_signals, "/api/hub/match": hub_match, "/api/hub/mark": hub_mark,
        "/api/hub/folder": hub_folder}
