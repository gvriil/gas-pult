"""Бот в общей группе: включение владельцем и ответы на вопросы (``groupchat.py`` — правила и агент).

Часть класса ``bot.Pult``. Из группы сюда попадает всё (``Pult.handle``), дальше этих методов — ничего.
"""

from __future__ import annotations

import tarfile
import threading
from functools import cached_property

from gas_pult import __version__, groupagents, groupchat, secrets_guard, tenants
from gas_pult.telegram import TelegramError, kb


class GroupPart:
    """Группы Telegram (примесь к ``Pult``)."""

    @cached_property
    def groups(self) -> groupchat.Groups:
        return groupchat.Groups(self.cfg.data / groupchat.FILE)

    @cached_property
    def _group_locks(self) -> dict:
        return {}

    def me(self) -> dict:
        if not getattr(self, "_me", None):
            self._me = self.api("getMe")
        return self._me

    def on_group(self, u: dict):
        """Любое обновление из группы. Кнопки и правки — мимо."""
        if c := u.get("my_chat_member"):
            return self.group_joined(c)
        if m := u.get("message"):
            return self.group_message(m)

    def group_joined(self, c: dict):
        """Бота добавили или убрали: владельцам — вопрос в личный чат, в группе — тишина до «Включить»."""
        chat, st = c["chat"], (c.get("new_chat_member") or {}).get("status")
        if st not in ("member", "administrator"):
            self.groups.put(chat["id"], on=False)
            return
        if self.groups.get(chat["id"]).get("on"):
            return
        self.groups.put(chat["id"], title=str(chat.get("title") or "")[:100], on=False)
        slugs = [s for s in tenants.slugs() if tenants.ready(s)] if tenants.enabled() else []
        text = (f"👥 Бота добавили в группу «{chat.get('title') or chat['id']}» ({groupchat.who(c)}).\n\n"
                "Пока он там молчит. Включить ответы? Вопросы увидят и смогут задавать все участники. Отвечает "
                "отдельный агент в пространстве: только читает свою папку, ваших чатов и подключений не видит.")
        rows = [[(f"✅ Включить · {s}", f"gr:on:{chat['id']}:{s}")] for s in slugs[:8]]
        rows.append([("🚪 Выйти из группы", f"gr:off:{chat['id']}")])
        for uid in self.cfg.owners:
            self.send(uid, text if slugs else text + "\n\nПространства ещё нет — создайте его (docs/GROUPS.md).",
                      reply_markup=kb(rows))

    def group_button(self, chat: int, arg: str):
        """Кнопка владельца в личном чате: ``on:<группа>:<пространство>`` или ``off:<группа>``."""
        verdict, _, rest = arg.partition(":")
        gid, _, slug = rest.partition(":")
        gid = int(gid)
        if verdict == "eng":                               # чем отвечать на вопросы владельца
            self.groups.put(gid, engine=slug)
            return self.send(chat, f"На ваши вопросы в группе отвечает {self.engine_title(slug)}.")
        title = self.groups.get(gid).get("title") or gid
        if verdict == "off":
            self.groups.put(gid, on=False)
            self.api("leaveChat", chat_id=gid)
            return self.send(chat, f"Вышел из группы «{title}».")
        if slug not in tenants.slugs():
            return self.send(chat, "Такого пространства нет.")
        self.groups.put(gid, on=True, space=slug, sid="")
        self.send(chat, f"✅ Отвечаю в группе «{title}» из пространства «{slug}». Выключить — удалите бота из группы.")
        self.group_engine(chat, gid)
        self.send(gid, f"Я на связи. Спросите: @{self.me()['username']} как устроена изоляция? Уточнить — ответьте на "
                       "моё сообщение. Я только читаю документы и код, менять ничего не могу.")

    @staticmethod
    def engine_title(kind: str) -> str:
        t = groupagents.TITLES.get(kind)
        return f"{t} по вашей подписке" if t else "общая модель, как партнёрам"

    def group_engine(self, chat: int, gid: int):
        """Владельцу лично: на какой подписке отвечать на его вопросы в группе."""
        rec = self.groups.get(gid)
        now = rec.get("engine") or "claude"
        rows = [[(("● " if k == now else "") + t, f"gr:eng:{gid}:{k}") for k, t in groupagents.TITLES.items()],
                [(("● " if now == "common" else "") + "Общая модель", f"gr:eng:{gid}:common")]]
        self.send(chat, f"Группа «{rec.get('title') or gid}». Чем отвечать на ВАШИ вопросы? Партнёрам всегда "
                  "отвечает общая модель: личную подписку на чужие вопросы поставщики не разрешают. Другой ваш "
                  "аккаунт — «Настройки» → «Тестовые профили» → «Аккаунты Telegram».\n\n"
                  "Разово — имя перед вопросом: «gpt: …», «gemini: …», «claude: …».", reply_markup=kb(rows))

    def show_groups(self, chat: int):
        """/group в личном чате владельца: включённые группы и выбор модели."""
        on = [int(g) for g, r in self.groups.all().items() if r.get("on")]
        for gid in on:
            self.group_engine(chat, gid)
        if not on:
            self.send(chat, "Бот пока не включён ни в одной группе. Добавьте его в группу — спрошу, включать ли.")

    def group_asker(self, uid) -> tuple[list[str], str]:
        """Пишет сам владелец — со своего аккаунта или с аккаунта тестового профиля (``lab.py``, 17.12): (на каких его
        подписках отвечать, роль профиля). Партнёр — пусто."""
        if uid in self.cfg.owners:
            return list(groupagents.TITLES), ""
        p = self.lab.by_account(uid)
        return [k for k, sub in groupagents.SUBS.items() if sub in p["open"]] if p else [], (p or {}).get("role") or ""

    def group_answer(self, gid: int, m: dict, q: str, quoted: str) -> str:
        """Ответ с подписью, кто отвечал. Вопрос владельца — на его подписке; не вышло — другой его подпиской, затем
        общей моделью. Модель назвали в вопросе («gpt: …») — другую подписку вместо неё не берём."""
        rec, name, slug = self.groups.get(gid), groupchat.who(m), self.groups.get(gid).get("space", "")
        facts, log = groupchat.facts(__version__), groupchat.recent(rec.get("log"))
        mine, role = self.group_asker(m["from"]["id"])
        named, q = groupagents.pick(q, "")
        first = named or rec.get("engine") or "claude"
        kinds = [] if not mine or first == "common" else [first] if named else sorted(mine, key=lambda k: k != first)
        asker, note, text, by = f"{name} ({role})" if role else name, "", "", ""
        for kind in kinds:
            try:
                if kind not in mine:
                    raise RuntimeError("профилю не открыт")
                root = groupagents.knowledge(slug, self.cfg.data)
                text = groupagents.ask(kind, groupchat.prompt(q, asker, quoted, facts, log), root, self.cfg.data,
                                       self.cfg.claude)
                by = groupagents.TITLES[kind] + note
                break
            except (RuntimeError, OSError, ValueError, tarfile.TarError) as e:
                print("group:", kind, type(e).__name__, str(e)[:120], flush=True)
                note = note or f" ({groupagents.TITLES[kind]} сейчас недоступен)"
        if not text:
            if mine and (why := self.groups.spend(gid)):           # расход общей модели считаем и здесь
                return why
            text, sid = groupchat.ask(slug, groupchat.prompt(q, name, quoted, facts, log), rec.get("sid", ""))
            self.groups.put(gid, sid=sid)
            by = "общая модель" + note
        text = secrets_guard.redact(text)[0]
        self.groups.put(gid, log=groupchat.remember(rec.get("log"), name, q, text))
        return f"{text[:7900]}\n\n— {by}"

    def group_message(self, m: dict):
        gid = m["chat"]["id"]
        if m.get("migrate_to_chat_id"):                    # группа стала супергруппой — номер другой
            self.groups.put(m["migrate_to_chat_id"], **self.groups.get(gid))
            return self.groups.put(gid, on=False)
        rec = self.groups.get(gid)
        if not rec.get("on") or (m.get("from") or {}).get("is_bot"):
            return None
        me = self.me()
        q = groupchat.question(m, me.get("username", ""), me.get("id"))
        if q is None:
            return None
        back = {"reply_parameters": {"message_id": m["message_id"], "allow_sending_without_reply": True}}
        if m.get("message_thread_id") and m.get("is_topic_message"):
            back["message_thread_id"] = m["message_thread_id"]
        if not q:
            return self.send(gid, "Напишите вопрос в том же сообщении.", **back)
        if not self.group_asker(m["from"]["id"])[0] and (why := self.groups.spend(gid)):    # лимит — общей модели
            return self.send(gid, why, **back)
        self.react(m, "👀")
        quoted = (m.get("reply_to_message") or {}).get("text") or ""
        with self._group_locks.setdefault(gid, threading.Lock()):       # разговор один: вопросы — по очереди
            done = threading.Event()
            threading.Thread(target=self.group_typing, args=(gid, done), daemon=True).start()
            try:
                text = self.group_answer(gid, m, q, quoted)
            except RuntimeError as e:
                print("group:", e, flush=True)
                return self.send(gid, "Не получилось ответить — попробуйте ещё раз через минуту.", **back)
            finally:
                done.set()
        try:
            return self.send(gid, text, **back)
        except TelegramError as e:
            print("group:", self.api.redact(e), flush=True)

    def group_typing(self, gid: int, done: threading.Event):
        """«печатает…», пока агент читает файлы (до нескольких минут): Telegram гасит отметку через 5 с."""
        while not done.is_set():
            try:
                self.api("sendChatAction", chat_id=gid, action="typing")
            except (TelegramError, OSError):
                return
            done.wait(4.5)
