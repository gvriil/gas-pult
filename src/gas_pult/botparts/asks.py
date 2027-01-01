"""Просьбы агентов: прочитать целиком, показать в Telegram словами и ответить именно на неё (владелец 30.12: «если
предлагается что-то подтвердить, нужно иметь возможность его полностью прочитать»).

Часть класса ``bot.Pult`` (модульный монолит, docs/MONOLITH-PLAN.md п.3.3), ``self`` — тот же ``Pult``. Чтение
(``ask_full``, ``same_ask``) — общее у бота и панели, карточка (``show_ask``) и её кнопки (``answer_ask``) — для бота.
Вид карточки — ``askcard``. Просьба не поместилась на экран: у Claude Code её читает ``askfull``, у Antigravity и Codex
полный текст — в журнале разговора, ``askagents``.
"""

from __future__ import annotations

import time
import urllib.parse
from functools import cached_property

from gas_pult import askagents, askcard, askfull, harness, humanize
from gas_pult.telegram import TelegramError, kb


class AsksPart:
    """Просьбы агентов (примесь к ``Pult``)."""

    CHANGED = "Этот запрос уже изменился — обновите экран"
    UNREAD = "Не получилось перечитать запрос целиком — нажмите ещё раз"
    OTHER = "Запрос изменился — ответ не отправлен"
    GONE = 2.0                                          # с: столько ждём, пока отвеченная просьба уйдёт с экрана
    LATE = 0.3                                          # с: журнал агента отстаёт от его экрана

    # ---------- прочитать ----------
    @cached_property
    def asks(self) -> askfull.Reader:
        return askfull.Reader(self.locks)

    def ask_full(self, wid: str, lines: list[str] | None = None, fresh: bool = False) -> dict | None:
        """Вопрос агента на экране (``humanize.parse``) с полным текстом того, на что отвечают «Да»: команда, письмо,
        правка, план — даже если в окно поместилась только часть (``askfull``, ``askagents``). Секреты в тексте скрыты.
        ``lines`` — экран, который уже прочитан; ``fresh`` — перечитать заново, прямо перед нажатием."""
        lines = self.tmux.screen(wid, 60) if lines is None else lines
        ask = humanize.parse(lines, target=True)
        if askfull.split(lines):                        # Claude Code 2.1.358: просьба могла не поместиться на экран
            ask = self.asks.ask(self.tmux, wid, fresh) or ask
        elif name := askagents.whose(lines):
            ask = self.agent_ask(name, wid, lines) or ask
        return askfull.public(askfull.stamp(ask)) if ask else None

    def agent_ask(self, name: str, wid: str, lines: list[str]) -> dict | None:
        """Просьба Antigravity или Codex с полным текстом из журнала разговора; None — в окне другой агент или вид
        незнакомый."""
        w = self.tmux.window(wid)
        if not w or (h := harness.of(w)).name != name:
            return None
        log = h.journal(w.get("path") or "", self.home_of(w), w.get("sid") or "")
        ask, late = askagents.read(name, lines, log), self.__dict__.setdefault("_ask_late", {})
        if ask and ask.get("cut") and late.get(wid) != (sig := askfull.stamp(ask)["sig"]):
            late[wid] = sig                             # журнал мог не успеть — одну просьбу перечитываем один раз
            time.sleep(self.LATE)
            ask = askagents.read(name, lines, log) or ask
        return ask

    def same_ask(self, wid: str, sig: str) -> dict:
        """Прямо перед нажатием: на экране всё ещё та просьба, которую человек прочитал. Другая — ``ValueError``."""
        ask = self.ask_full(wid, fresh=True)
        if not ask or ask["sig"] != sig:
            raise ValueError(self.UNREAD if ask and (ask.get("cut") or {}).get("key") == "window" else self.CHANGED)
        return ask

    # ---------- показать в Telegram ----------
    def card_ask(self, w: dict) -> dict | None:
        """Просьба Claude Code, Antigravity или Codex, которую можно показать словами; None — меню или незнакомый экран
        (снимком, как раньше)."""
        ask = self.ask_full(w["id"]) if harness.of(w).name in (harness.DEFAULT, "antigravity", "codex") else None
        return ask if askcard.good(ask) else None

    def show_ask(self, w: dict, ask: dict, shown: dict) -> None:
        """Одна просьба — одно сообщение. Сменились отметки «✔» — меняем только кнопки. Просьба другая — новое
        сообщение: правка старого не звенит, и о второй просьбе подряд человек не узнал бы."""
        if ask.get("typing"):                           # человек уже пишет свой ответ в поле агента
            return
        wid, rev = w["id"], ask.get("rev") or ""
        ep, marks = shown.get(wid) or {}, self.__dict__.setdefault("_ask_marks", {})   # отметки под карточкой сейчас
        if self.__dict__.setdefault("_answered", {}).pop(wid, 0) > ep.get("t", 0):
            ep = {}                                     # на прошлую ответили отсюда: такая же на экране — уже новая
        if ep.get("sig") == ask["sig"]:
            if marks.get(wid) != rev:
                marks[wid] = rev
                for chat, mid in ep["msgs"].items():
                    self.ask_buttons(chat, mid, askcard.buttons(ask, wid, ep["url"]))
            return
        url, title, msgs = self.chat_url(w), self.label(w), {}
        for chat in self.cfg.owners:
            ch = self.channels(chat, "dialog")
            if "push" in ch:                            # новая просьба — и на телефон
                self.push_one(chat, f"«{title}» ждёт вашего выбора", wid, title=title)
            if "telegram" in ch:
                try:
                    msgs[chat] = self.send_ask(chat, wid, ask, title, url)
                except TelegramError as e:
                    print("send:", e, flush=True)
        marks[wid] = rev
        shown[wid] = {"msgs": msgs, "hash": ask["sig"], "sig": ask["sig"], "url": url, "t": time.time()}

    def send_ask(self, chat: int, wid: str, ask: dict, title: str, url: str) -> int | None:
        """Карточка просьбы; длинный текст — файлом перед ней. Файл не ушёл — весь текст сообщениями."""
        text, kw, doc = askcard.card(ask, title, wid, url)
        if doc:
            try:
                self.bind(chat, self.api("sendDocument", chat_id=chat, caption=askcard.CAPTION,
                                         files={"document": doc}), wid)
            except TelegramError as e:
                print("ask file:", e, flush=True)
                text = askcard.card(ask, title, wid, url, room=0)[0]
        return self.send(chat, text, wid=wid, **kw).get("message_id")

    def chat_url(self, w: dict) -> str:
        """Адрес чата в панели для кнопки «Открыть чат»; панели нет — пусто."""
        url = self.panel_url()
        return f"{url}{'&' if '?' in url else '?'}win={urllib.parse.quote(w['name'])}" if url and w.get("name") else ""

    def ask_buttons(self, chat: int, mid: int | None, markup: dict) -> bool:
        """Сменить кнопки под карточкой; True — на экране человека теперь они."""
        try:
            if mid:
                self.api("editMessageReplyMarkup", chat_id=chat, message_id=mid, reply_markup=markup)
            return bool(mid)
        except TelegramError as e:
            return "not modified" in e.description

    # ---------- ответить ----------
    def answer_ask(self, q: dict, chat: int, wid: str, i: int, sig: str) -> None:
        """Кнопка карточки: нажать пункт ``i`` просьбы ``sig``, только пока на экране именно она. Второе нажатие, пока
        идёт первое, — молча мимо."""
        busy = self.__dict__.setdefault("_ask_busy", set())
        if (wid, sig) in busy:
            return
        busy.add((wid, sig))
        try:
            self._answer_ask(q, chat, wid, i, sig)
        except ValueError as e:                         # пункта нет, окно не дало перечитать — можно нажать ещё раз
            if str(e) != self.CHANGED:
                self.send(chat, f"{e}.")
            else:                                       # новую просьбу монитор пришлёт следующим сообщением
                self.ask_over(chat, (q.get("message") or {}).get("message_id"), self.OTHER)
        finally:
            busy.discard((wid, sig))

    def _answer_ask(self, q: dict, chat: int, wid: str, i: int, sig: str) -> None:
        mid = (q.get("message") or {}).get("message_id")
        if not (w := self.tmux.window(wid)):
            return self.ask_over(chat, mid, "Этого окна уже нет")
        ask = self.ask_full(wid)
        opt = askcard.option(ask, i) if ask and ask["sig"] == sig else None
        if not opt:
            return self.ask_over(chat, mid, "Уже не ждёт ответа")
        how, answered = opt["send"], "on" not in opt
        self.product_pick(q["from"]["id"], wid, n=how.get("n", ""), key=how.get("key", ""))
        if how.get("n") and ask.get("by") == "antigravity":
            self.agy_answer(wid, how["n"], sig)         # сама держит окно и сверяет просьбу
        else:
            with self.hold(wid):
                if how.get("key"):
                    self.same_ask(wid, sig)
                    self.tmux.keys(wid, how["key"])
                else:
                    askfull.choose(self.tmux, wid, how.get("text", ""), how.get("n", ""),
                                   mark="❯" if harness.of(w).name == harness.DEFAULT else "[❯›>]", wait=0,
                                   same=lambda: self.same_ask(wid, sig))
        now = self._ask_after(wid, ask)
        if not answered and now and now["sig"] == sig:  # отметка «✔» — просьба та же, кнопки новые
            self.ask_buttons(chat, mid, askcard.buttons(now, wid, self.chat_url(w)))
            self.__dict__.setdefault("_ask_marks", {}).pop(wid, None)      # у других владельцев сменит монитор
            return None
        self.asks.forget(wid)
        self.__dict__.setdefault("_answered", {})[wid] = time.time()
        self.ask_buttons(chat, mid, kb([[(askcard.done(opt), "noop:")]]))
        if how.get("compose"):                          # «Свой вариант», «Поправить план»: ответ — следующим сообщением
            self.send(chat, askcard.compose(opt, self.label(w)), wid=wid, reply_markup={"force_reply": True})
        return None

    def _ask_after(self, wid: str, was: dict) -> dict | None:
        """Просьба на экране после нажатия: ждём, пока прежняя уйдёт или сменятся отметки."""
        until = time.monotonic() + self.GONE
        while True:
            time.sleep(0.15)
            now = self.ask_full(wid)
            if not now or now["sig"] != was["sig"] or now.get("rev") != was.get("rev") or time.monotonic() > until:
                return now

    def ask_over(self, chat: int, mid: int | None, why: str) -> None:
        """Старая карточка: вместо кнопок — почему она больше не ждёт."""
        if not self.ask_buttons(chat, mid, kb([[(why, "noop:")]])):
            self.send(chat, f"{why}.")
