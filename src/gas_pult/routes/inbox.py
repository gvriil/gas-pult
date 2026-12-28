"""Маршруты «Входящие» с колокольчиком (``inbox.py``): лента новых сообщений всех каналов, «прочитано» в пульте,
ответ черновиком. Пока — владелец (мосты и почта лежат у пользователя сервера)."""

from gas_pult import inbox, member_reply, mytasks
from gas_pult import messengers as M
from gas_pult.routes.messengers import scope


def marks(self):
    """Где лежат отметки «прочитано»: у пространства — в папке его каналов, у остальных — как раньше."""
    return M.person_base() if M.space_slug() else self.panel.cfg.data


def inbox_get(self, q: dict):
    """GET /api/inbox — «Входящие»: новые сообщения почты и мессенджеров одной лентой (channel=, limit=, tab=pult)"""
    with scope(self):
        panel = self.panel
        if q.get("tab") == "pult":
            return {"items": inbox.pult_tab(panel.push, self.push_uid())}
        return inbox.feed(marks(self), q.get("channel", ""), int(q.get("limit") or 50))


def inbox_read(self, b: dict):
    """POST /api/inbox/read — «прочитано» только в пульте (ids, svc или all); в сервисе отметку не ставим"""
    with scope(self):
        return inbox.mark_read(marks(self), b.get("ids"), str(b.get("svc") or ""), b.get("all") is True)


def inbox_reply(self, b: dict):
    """POST /api/inbox/reply — ответ на сообщение черновиком: уйдёт только после «Да» в панели (id, text)"""
    with scope(self):
        rows = inbox.cached()[0]                        # из кэша ленты: ответ на то, что человек только что видел
        row = next((r for r in rows if r["id"] == str(b.get("id") or "")), None)
        if row is None:
            raise LookupError("сообщения уже нет в ленте — обновите список")
        if M.person_base() is not None:                 # участник, админ: черновик и «Да» — его (member_reply.py)
            return member_reply.create(row, str(b.get("text") or ""))
        r = inbox.reply(row, str(b.get("text") or ""))
        if r.get("id"):
            inbox.mark_own(self.panel.cfg.data, row["svc"], r["id"])
        return r


def inbox_replies(self, q: dict):
    """GET /api/inbox/replies — свои черновики ответов на письма (участник и администратор): ждут «Да», не ушли, ушли"""
    with scope(self):
        return {"items": member_reply.listing()}


def inbox_reply_answer(self, path: str, b: dict):
    """POST_P /api/inbox/reply/yes|no — «Да» (письмо уходит с вашего ящика) или «Нет» своему черновику ответа (id)"""
    self.same_origin()
    with scope(self):
        i = str(b.get("id") or "")
        if path.endswith("/yes"):
            r = member_reply.yes(i, self.panel.approvals)
            self.audit("inbox_reply_yes", i, res=r.get("state", ""))
            return r
        r = member_reply.no(i)
        self.audit("inbox_reply_no", i, res="rejected")
        return r


def inbox_chat(self, q: dict):
    """GET /api/inbox/chat — переписка по нажатию на строку ленты (svc, chat, limit); для почты chat = «ящик:uid»"""
    with scope(self):
        return inbox.thread(q.get("svc", ""), q.get("chat", ""), int(q.get("limit") or 30))


def inbox_task(self, b: dict):
    """POST /api/inbox/task — «Сделать задачей» из строки ленты: одна задача ядра задач с ``src`` (id строки)"""
    with scope(self):
        row = next((r for r in inbox.cached()[0] if r["id"] == str(b.get("id") or "")), None)
    if row is None:
        raise LookupError("сообщения уже нет в ленте — обновите список")
    if self.who()[1] == "owner":
        return inbox.make_task(row, self.panel.tasks)
    book = mytasks.book(self.panel.cfg.data, self.terms_uid())                  # личный список (T550)
    return inbox.make_task(row, book, by="member")


GET = {"/api/inbox": inbox_get, "/api/inbox/chat": inbox_chat, "/api/inbox/replies": inbox_replies}
POST = {"/api/inbox/read": inbox_read, "/api/inbox/reply": inbox_reply, "/api/inbox/task": inbox_task}
POST_P = {("/api/inbox/reply/yes", "/api/inbox/reply/no"): inbox_reply_answer}
