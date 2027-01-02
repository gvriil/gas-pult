"""Маршруты области «Задачи и брифинг» (MONOLITH-PLAN §3.2, шаг 7): задачи владельца (#203) и брифинг (GAS-18).

Ветки перенесены из ``webapp.H.get``/``H.post`` как есть: ``self`` — обработчик запроса (``webapp.H``), ``panel`` —
его ``Panel``. Права (``access.py``: ``OWNER_ONLY``, ``BRIEF``; ``/api/tasks/run`` — ``CONFIRM``) проверены до
вызова — ``H.permit``; через ``/api/v1`` — ``H.v1_call`` (``V1_*``: ``/api/tasks``, ``/api/tasks/add``,
``/api/tasks/update``). Таблицы и подписи — ``routes/__init__.py``.
"""

import json

from gas_pult import attention, board, deadlines, mytasks, overview, tracks
from gas_pult.routes import SENT


def brief(self, q: dict):
    """GET /api/brief — брифинг (GAS-18): собирает код, без модели"""
    panel = self.panel
    return panel.brief_get(self.terms_uid(), q.get("fresh") == "1")


def book(self):
    """(список, личный ли): владелец — общий список (#203), участник и админ — свой файл по входу (T550, ``mytasks``).
    Кто это — по сессии (``who``/``terms_uid``), поле запроса ничего не решает."""
    if self.who()[1] == "owner":
        return self.panel.tasks, False
    if self.via() in ("slink", "focus"):       # у гостей ссылки общий виртуальный uid — своего списка нет
        raise PermissionError("личные задачи — только после входа")
    return mytasks.book(self.panel.cfg.data, self.terms_uid()), True


def need_rev(b: dict, mine: bool):
    """Личный список: менять и удалять — только по версии, которую человек видел (вкладки не затирают друг друга)."""
    if mine and b.get("rev") is None:
        raise ValueError("нужна версия задачи (rev) — обновите страницу")


def tasks(self, q: dict):
    """GET /api/tasks — задачи владельца (#203) или личный список участника/админа (T550): не менялись — 304"""
    panel = self.panel
    store, mine = book(self)
    etag = store.etag()
    body = json.dumps({"tasks": [{**t, "chat_now": "", "chat_name": ""} for t in store.list()] if mine
                       else panel.task_list()}, ensure_ascii=False).encode()
    self.reply(200, body, etag=etag)
    return SENT


def brief_prefs(self, b: dict):
    """POST /api/brief/prefs — брифинг: источники, время, дни, пояс — у каждого свои; offer (yes / no) и names — ответ
    на «Показывать события?» про новые календари"""
    panel = self.panel
    return panel.brief_set(self.terms_uid(), b)


def brief_act(self, b: dict):
    """POST /api/brief/act — «Да / Нет / Позже»; «Да» с действием — после confirm"""
    panel = self.panel
    out = panel.brief_act(self.terms_uid(), b)
    if b.get("act") in ("yes", "no") and "ask" not in out:    # «Да» с действием — после подтверждения
        self.product(str(b["act"]), via="brief")
    return out


def tasks_add(self, b: dict):
    """POST /api/tasks/add — задача владельца руками (#203); у участника и админа — в личный список (T550)"""
    store, mine = book(self)
    return store.add(mytasks.scrub(b), by="member") if mine else store.add(b, by="owner")


def tasks_update(self, b: dict):
    """POST /api/tasks/update — статус, «что дальше» и поля задачи"""
    store, mine = book(self)
    need_rev(b, mine)
    tid = str(b.get("id") or "")
    if mine and b.get("act"):
        raise PermissionError("исполнитель и запуск задач — у владельца")
    if what := str(b.get("act") or ""):     # исполнитель взял, отметил, закончил, оставил (taskruns.py); и через API v1
        return store.act(tid, what, {"who": str(b.get("who") or "человек"), "chat": ""},
                               text=str(b.get("text") or ""), proof=str(b.get("proof") or ""),
                               files=b.get("files") or (), force=b.get("force") is True)
    d = {k: v for k, v in b.items() if k != "id"}
    x = store.update(tid, mytasks.scrub(d) if mine else d)
    if "answer" in b:                       # ответ на решение — в журнал подтверждений (Н9): кто, где, итог
        self.audit("decision", tid, kind=str(x.get("kind") or ""), status=str(x.get("status") or ""),
                   res=str(x.get("answer") or "")[:60])
    return x


def tasks_remove(self, b: dict):
    """POST /api/tasks/remove"""
    store, mine = book(self)
    need_rev(b, mine)
    ok = store.remove(str(b.get("id") or ""), *([b["rev"]] if b.get("rev") is not None else []))
    if mine and not ok:
        raise LookupError("задачи уже нет")           # чужого номера в личном списке нет — 404
    return {"ok": ok}


def tasks_run(self, b: dict):
    """POST /api/tasks/run — «Выполнить» команду задачи — с подтверждением кодом"""
    panel = self.panel
    return panel.task_run(str(b.get("id") or ""), b.get("confirmed") is True)


def tracks_get(self, q: dict):
    """GET /api/tracks — «Поручения»: файл команды ``track`` только на чтение (tracks.py)"""
    return tracks.listing()



def tracks_act(self, b: dict):
    """POST /api/tracks/act — действие владельца над поручением: принять, вернуть, изменить (только команда track)"""
    panel = self.panel
    res = tracks.act(b.get("id"), str(b.get("act") or ""), b.get("text"), b.get("due"))
    say, win = res.pop("say"), res["task"].get("window")
    res["sent"] = False
    if say and win:                                   # исполнитель — окно: сообщение уходит в его чат
        w = next((x for x in panel.tmux.windows() if x.get("name") == win), None)
        if w is not None:
            res["sent"] = bool(panel.send(w, say))
    return res


def attention_get(self, q: dict):
    """GET /api/attention — «Требует действия»: отклонения, «Я обещал», «Мне обещали», «Жду ответа», неделя"""
    panel = self.panel
    rows = tracks.listing()["tasks"]
    try:
        raw = json.loads(tracks.path().read_text(encoding="utf-8")).get("tasks") or []
    except (OSError, ValueError, AttributeError):
        raw = []
    return attention.build(panel.task_list(), rows, known=attention.known_from(raw),
                           snooze_until=attention.snoozed(panel.cfg.data / "attention_snooze.json"))


def attention_snooze(self, b: dict):
    """POST /api/attention/snooze — «Перенести» у поручения команды: не показывать пункт до даты (key, until)"""
    path = self.panel.cfg.data / "attention_snooze.json"
    return attention.snooze(path, str(b.get("key") or ""), str(b.get("until") or ""))


def deadlines_get(self, q: dict):
    """GET /api/deadlines — «Подписки и балансы»: реестры сроков, неделя Claude, расход — только чтение"""
    cfg = self.panel.cfg
    return deadlines.listing(list(getattr(cfg, "deadlines", []) or []), getattr(cfg, "cost_cmd", "") or "")


def board_get(self, q: dict):
    """GET /api/board — экран «Штаб»: доска штаба, решения, партнёры, что зависло — только чтение (board.py)"""
    panel = self.panel
    return board.build(getattr(panel.cfg, "board", "") or "", panel.task_list(), tracks.listing()["tasks"])


def overview_get(self, q: dict):
    """GET /api/overview — экран «Обзор» (GAS-79): что работает, что нет, расход и лимиты, события, решения — только
    владельцу, только чтение, без сетевых запросов (overview.py). ``lang`` — язык текстов пульта (ru, en); ``brief=1``
    — только сводка (красная точка в меню)."""
    panel = self.panel
    out = overview.build(panel.cfg, panel.pult.state(), panel.tasks.list(), panel.cost_summary("owner"),
                         lang=str(q.get("lang") or "ru"))
    return overview.brief(out) if q.get("brief") == "1" else out


GET = {"/api/brief": brief, "/api/tasks": tasks, "/api/tracks": tracks_get, "/api/attention": attention_get,
       "/api/deadlines": deadlines_get,
       "/api/board": board_get, "/api/overview": overview_get}
POST = {"/api/attention/snooze": attention_snooze, "/api/tracks/act": tracks_act, "/api/brief/prefs": brief_prefs,
        "/api/brief/act": brief_act, "/api/tasks/add": tasks_add,
        "/api/tasks/update": tasks_update, "/api/tasks/remove": tasks_remove, "/api/tasks/run": tasks_run}
