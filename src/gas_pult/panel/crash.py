"""Панель: программа агента упала посреди ответа — чат поднимается и заканчивает его сам (владелец 17.12).

Воспроизведено 17.12 на своём сервере tmux (``kill -9`` между командами агента): в окне остаётся оболочка и строка
«… 774342 Killed …», в журнале ответ навсегда «идёт», а пульт молчал, пока человек не напишет. Окна Codex сторожит бот
(``agent_watch.py``), здесь — Claude Code и Antigravity; остальные — когда их сбои воспроизведём так же.

- Поднимаем только чат, который отвечал. Спокойный чат «спит» и проснётся от сообщения: память он зря не займёт.
- Штатный выход, «Завершить» и остановка сигналом TERM — решение человека, а не сбой.
- Действие не повторяем: разговор тот же, а записка агенту просит сначала проверить, что уже сделано. В ленте её нет.
- Не больше ``TRIES`` раз за ``SPAN`` с, паузы растут. Не помогло — одно сообщение владельцу, дальше ждём человека.
"""

from __future__ import annotations

import re
import time

from gas_pult import agent_watch, gate, harness, humanize, transcripts

TRIES, SPAN = 3, 1800.0              # раз поднимаем один чат, за с
PAUSE = 5.0                          # с до первого запуска, дальше втрое дольше: система убирает за убитым процессом
FRESH = 600.0                        # с: пульт сам только запустился — поднимаем, если журнал писали недавно
OPEN = ("started", "working", "thinking", "waiting")                    # ответ шёл или ждал человека
# что печатает оболочка об упавшей программе; «Terminated» — попросили выйти, это не сбой
KILLED = re.compile(r"(?:^|\s)\d+\s+(?:Killed|Segmentation fault|Aborted|Bus error|Illegal instruction|"
                    r"Trace/breakpoint trap)\b")
NUDGE = transcripts.note(
    "Программа аварийно завершилась посреди твоего ответа, пульт запустил её заново, разговор тот же. Проверь, что из "
    "последней просьбы уже сделано, и закончи ответ — сделанное не повторяй. Последнее действие ушло наружу (отправка, "
    "оплата, запрос в сервис), а проверить его нельзя — не повторяй, спроси человека. О сбое и об этой записке не "
    "пиши.")


def agent_of(w: dict) -> str:
    """Чей чат в остановленном окне: агент по метке окна, поставщики моделей — это Claude Code."""
    return w["mark"] if w.get("mark") in harness.JOURNAL_ONLY else harness.DEFAULT


class CrashPart:
    CRASH_EVERY = 5.0                                    # с между обходами (``webapp.serve``)
    CARED = (harness.DEFAULT, "antigravity")

    def crash_tick(self, now: float | None = None) -> list[tuple[str, str]]:
        """Обход окон. Ответ — что сделано: [(окно, "wait" | "revived" | "failed" | "off")]."""
        now, mem, done = time.time() if now is None else now, self.__dict__.setdefault("_crash", {}), []
        wins = self.tmux.windows()
        for wid in mem.keys() - {w["id"] for w in wins}:
            del mem[wid]
        for w in wins:
            if w.get("space") or w.get("sleep"):
                continue
            e = mem.setdefault(w["id"], {"alive": False, "looked": False, "next": 0.0, "fails": [], "errs": 0})
            if not w.get("stopped"):
                e.update(alive=harness.is_agent(w), looked=False, next=0.0, errs=0)
            elif e["next"]:
                if now >= e["next"]:
                    done.append((w["id"], self._crash_revive(w, e, now)))
            elif not e["looked"]:                        # окно остановилось — разбираемся один раз
                e["looked"] = True
                if self._cut_off(w, e, now):
                    done.append((w["id"], self._crash_plan(w, e, now)))
        return done

    def _cut_off(self, w: dict, e: dict, now: float) -> bool:
        """Программа упала, и ответ остался недописанным."""
        name = agent_of(w)
        if name not in self.CARED or not KILLED.search("\n".join(self.tmux.screen(w["id"], 4))):
            return False
        if gate.shut(w, self.focus, self.cfg):
            return False
        try:
            st = self.pult.acts.status(w["path"], self.pult.home_of(w), str(w.get("sid") or ""),
                                       harness.HARNESSES[name])
        except (OSError, ValueError, LookupError):       # журнал сейчас не прочитать — посмотрим ещё раз
            e["errs"] += 1
            e["looked"] = e["errs"] > TRIES
            return False
        return st.get("phase") in OPEN and (e["alive"] or now - (st.get("last") or 0) < FRESH)

    def _turn_open(self, w: dict) -> bool:
        """Ход в журнале ещё открыт. Журнал не прочитать — считаем открытым (лучше напомнить, чем потерять)."""
        try:
            st = self.pult.acts.status(w["path"], self.pult.home_of(w), str(w.get("sid") or ""),
                                       harness.HARNESSES[agent_of(w)])
        except (OSError, ValueError, LookupError, KeyError):
            return True
        return st.get("phase") in OPEN

    def _crash_plan(self, w: dict, e: dict, now: float) -> str:
        e["fails"] = [t for t in e["fails"] if now - t < SPAN]
        title = harness.HARNESSES[agent_of(w)].title
        if len(e["fails"]) >= TRIES:
            self._crash_say(w, f"⛔ {title} падает снова и снова: {TRIES} раза за {int(SPAN // 60)} минут. Сам больше "
                               "не поднимаю. Чаще всего это нехватка памяти: закройте лишние чаты и напишите в этот.")
            return "off"
        e["next"] = now + agent_watch.backoff(len(e["fails"]), PAUSE)
        if not e["fails"]:                               # о повторах — молча: одно сообщение на случай
            self._crash_say(w, f"⚠️ {title} упал посреди ответа — похоже, системе не хватило памяти. Поднимаю тот же "
                               "чат, ответ он закончит сам.")
        return "wait"

    def _crash_revive(self, w: dict, e: dict, now: float) -> str:
        e["fails"].append(now)
        e["next"] = 0.0
        if gate.shut(w, self.focus, self.cfg):           # закрыли, пока ждали паузу
            return "off"
        try:
            # человек успел поднять сам — его сообщение важнее; ход за паузу уже закончен — записку не шлём (T338)
            if not self.revive(w["id"]).get("existing") and self._turn_open(w):
                self._deliver_handoff(w["id"], NUDGE, "watch")
        except (OSError, RuntimeError, ValueError, LookupError) as ex:
            print(f"сторож чатов {w['id']}: {ex}", flush=True)
            if len(e["fails"]) < TRIES:                  # сбой запуска бывает минутным — ещё раз, паузы растут
                e["next"] = now + agent_watch.backoff(len(e["fails"]), PAUSE)
                return "wait"
            self._crash_say(w, f"⛔ Чат упал посреди ответа, поднять его не вышло: {ex}")
            return "failed"
        self.events.event("crash_revived", w=w["id"], tries=len(e["fails"]))
        return "revived"

    def _crash_say(self, w: dict, line: str):
        """Владельцу — причина, в Telegram; в чат по ссылке — то же простыми словами."""
        try:
            chat = {**w, "harness": agent_of(w), "stopped": False}       # окно без программы звалось бы «Терминал»
            self.pult.broadcast(f"[{self.pult.label(chat)}] {line}", kind="error")
            if said := humanize.agent_says(line) if w.get("focus") else line.lstrip("⚠️⛔ "):
                self.team_msgs.say({"w": w["id"], "sid": str(w.get("sid") or "")}, said)
        except Exception as ex:                          # Telegram не ответил — чат всё равно поднимаем
            print(f"сторож чатов {w['id']}: {type(ex).__name__}", flush=True)
