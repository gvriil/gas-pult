"""Сторож окон Codex (GAS-79, 08.12): процесс упал — поднять тот же разговор; окно стоит на входе, лимите, сети —
сказать владельцу причину и что сделать. Вопросы Codex «разрешить команду?» показывает монитор (``show_dialog``).

Воспроизведено 08.12 на своём сервере tmux (окно — как его открывает пульт):

- ``kill -9`` процесса Codex: в окне оболочка («остановлена»), ход оборван, в журнале он навсегда «работает»;
  «Продолжить» поднимал разговор, но задачу никто не продолжал;
- нет сети при запуске: «account/read failed during TUI bootstrap» — Codex сразу выходит;
- сеть пропала у работающего Codex: «Reconnecting… waiting for network»; вернулась — Codex продолжает сам.

Что делает сторож (раз в ``EVERY`` с, из монитора бота):

1. Метка разговора окна (``@gas_pult_sid``) — по самому процессу (``codex_journal.live_sid``): перезапуск и
   «Продолжить» открывают именно этот разговор, а не «последний в папке».
2. Процесс убит (kill, OOM, падение), не поднялся без сети или вышел ради обновления — перезапуск в том же окне с
   тем же разговором (``codex resume <id>``): не больше ``TRIES`` попыток за ``SPAN`` с, паузы растут
   (``backoff``: 15 · 45 · 135 с). Не вышло — предохранитель: сам больше не перезапускает, одно сообщение владельцу
   с причиной и действием. Окно снова живо (перезапустил человек) — предохранитель снят; ``STABLE`` с без сбоев —
   счёт попыток с нуля. Штатный выход (``/exit``, «To continue this session…») и непонятный экран — не сбой.
3. Ход оборвался посередине — после перезапуска одна просьба продолжить с места обрыва (``NUDGE``). Это не повтор
   последнего сообщения, и на один ход — не больше одной просьбы (``nudged``): без дублей задачи.
4. Нужен вход ChatGPT, исчерпан лимит подписки, Codex ждёт сеть дольше ``NET_TELL`` с — одно сообщение на случай.
   Лимит в чате тестового профиля с «Авто» — чат продолжает другая его подписка (``Pult.lab_next``).
   «Связь вернулась» — когда «Reconnecting» не видно ``NET_OK`` с подряд: между попытками Codex на 2–3 с пишет
   «Working», и без этой выдержки владельцу приходило ложное «вернулась» (приёмка 08.12).
   Вход пульт не выполняет (условия поставщика): только говорит, что сделать.

Сообщения — владельцу (``broadcast``, вид error) и строкой «Команда» в чате окна в панели (``teammsg``). Состояние —
``<данные>/agent-watch.json`` (0600): переживает перезапуск службы; запись окна — по id окна tmux и загрузке системы.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from gas_pult import codex_journal, gate, guest_agents, harness, humanize, teammsg, transcripts
from gas_pult import store as jstore
from gas_pult.humanize import BUSY

FILE = "agent-watch.json"
WATCHED = ("codex",)            # Pi, OpenCode, Hermes — когда их сбои будут воспроизведены так же
EVERY = 5.0                     # с между обходами
TRIES, SPAN = 3, 1800.0         # попыток перезапуска за окно, с
STABLE = 600.0                  # с живым и без сбоев — счёт попыток с нуля
NET_TELL = 60.0                 # с ожидания сети, после которых говорим владельцу
NET_OK = 30.0                   # с подряд без «Reconnecting» — связь правда вернулась: между попытками Codex
                                # на 2–3 с пишет «Working» (записано 08.12), и пульт слал ложное «вернулась»
SETTLE = 8.0                    # с после перезапуска, прежде чем просить продолжить
NUDGE_TRIES = 5                 # попыток отправить просьбу продолжить (окно занято вопросом и т. п.)
NUDGE = transcripts.note(       # записка агенту: в ленте её нет, человек этого не писал
    "Процесс Codex аварийно завершился посреди хода, пульт запустил его заново, разговор тот же. Проверь, что из "
    "последней задачи уже сделано, и продолжи с места обрыва — без повтора сделанного. Последнее действие ушло наружу, "
    "а проверить его нельзя — не повторяй, спроси человека. Если задача уже выполнена — коротко ответь «готово» и "
    "ничего не делай.")
REASON = {
    "killed": "процесс Codex завершился аварийно (убит системой или упал)",
    "boot": "Codex не запустился: нет связи с сервером OpenAI",
    "update": "Codex вышел, чтобы обновиться",
}
ACTION = {
    "killed": "откройте «Экран» окна; если на сервере мало памяти — закройте лишние сессии, затем «Продолжить»",
    "boot": "проверьте сеть сервера; когда связь есть — «Продолжить» в панели",
    "update": "обновите Codex в терминале сервера (npm install -g @openai/codex), затем «Продолжить»",
}
LOGIN = ("нужен повторный вход в ChatGPT. Пульт вход не выполняет. Что сделать: в терминале сервера — codex login, "
         "затем «Перезапустить» сессию в панели")


def backoff(n: int, base: float = 15.0, factor: float = 3.0, cap: float = 600.0) -> float:
    """Пауза перед ``n``-й (с нуля) попыткой перезапуска: 15 · 45 · 135 с …, не больше ``cap``."""
    return min(cap, base * factor ** max(0, n))


def boot_id(path: str = "/proc/sys/kernel/random/boot_id") -> str:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def watched(w: dict) -> str:
    """Какого агента сторожим в окне: живой процесс — ``harness``; остановленное окно — метка ``@gas_pult``."""
    if w.get("space"):
        return ""
    if w.get("harness") in WATCHED:
        return w["harness"]
    return w["mark"] if w.get("stopped") and w.get("mark") in WATCHED else ""


def entry(w: dict, h: str, boot: str) -> dict:
    return {"name": w.get("name", ""), "path": w.get("path", ""), "h": h, "boot": boot, "sid": "", "label": "",
            "fails": [], "next": 0.0, "why": "", "last": "", "open": False, "told": "", "turn": "", "nudged": [],
            "net": 0.0, "netok": 0.0, "nett": False, "up": 0.0, "alive": False, "tsid": ""}


def hhmm(ts: float, now: float) -> str:
    d = datetime.fromtimestamp(ts)
    return d.strftime("%H:%M") if d.date() == datetime.fromtimestamp(now).date() else d.strftime("%d.%m %H:%M")


def decide(e: dict, w: dict, screen: str, journal, now: float) -> list[tuple]:
    """Что сделать с окном ``w`` (меняет запись ``e``): [("pin", id) · ("restart", id) · ("nudge", текст) ·
    ("limit", текст) · ("tell", текст) · ("note", текст)]. ``journal()`` — журнал разговора окна (или None), читается
    по требованию."""
    acts: list[tuple] = []
    if e.get("told") == "network":          # запись до 08.12: «о сети сказали» жило в told — теперь свой признак
        e["told"], e["nett"] = "", True
    if not w.get("stopped"):                                        # процесс жив
        sid = codex_journal.valid_sid(w.get("sid")) if w.get("live") else ""
        if sid:
            if sid != (w.get("tag") or ""):
                acts.append(("pin", sid))                           # метка — вслед за процессом
            e["sid"] = sid
        e["next"], e["alive"] = 0.0, True
        ready = codex_journal.READY.search(screen) and not BUSY.search(screen)     # поле ввода свободно
        if (e["open"] or e["why"]) and codex_journal.READY.search(screen):   # был сбой — Codex снова на ногах
            e["open"], e["why"] = False, ""
            acts.append(("note", "Codex снова работает: разговор тот же."))
        kind = codex_journal.screen_kind(screen)
        if kind == "network":
            e["net"], e["netok"] = e["net"] or now, 0.0
            if now - e["net"] >= NET_TELL and not e.get("nett"):   # свой признак: вход и лимит пишут в told
                e["nett"] = True
                acts.append(("tell", f"📡 нет связи с OpenAI {int((now - e['net']) // 60) or 1} мин — Codex ждёт сеть "
                                     "и продолжит сам. Если долго — проверьте сеть сервера."))
        elif e["net"] and kind:                 # вход, лимит, вопрос: Codex стоит — это ещё не «продолжает»
            e["netok"] = 0.0
        elif e["net"]:                          # «Reconnecting» пропал: связь вернулась, только если NET_OK с подряд
            e["netok"] = e.get("netok") or now      # (между попытками на экране на миг «Working» — это не возврат)
            if now - e["netok"] >= NET_OK:
                if e.get("nett"):
                    acts.append(("tell", "📡 связь вернулась — Codex продолжает."))
                e["net"], e["netok"], e["nett"] = 0.0, 0.0, False
        if kind == "login" and e["told"] != "login":
            e["told"] = "login"
            acts.append(("tell", "🔑 " + LOGIN + "."))
        rl = codex_journal.limits(journal()) if kind in ("", "limit") else {}
        at = codex_journal.limit_hit(rl) if rl else -1.0
        if 0 < at <= now:                                           # снимок старый: лимит уже сбросился
            at = -1.0
        if (at >= 0 or kind == "limit") and e["told"] != f"limit:{int(at)}":
            e["told"] = f"limit:{int(at)}"
            when = f" до {hhmm(at, now)}" if at > 0 else ""
            acts.append(("limit", f"⏳ лимит подписки ChatGPT исчерпан{when}. Codex продолжит после сброса — напишите "
                                  "в чат, когда он сбросится."))
        if not kind and at < 0 and (e["told"] == "login" or e["told"].startswith("limit:")):
            e["told"] = ""                                          # беда ушла — о новой скажем снова
        if e["turn"] and now - e["up"] >= SETTLE and not kind and ready:
            # только тот же разговор и тот же оборванный ход: человек написал сам или разговор сменился — не просим
            same = sid in ("", e.get("tsid", "")) and codex_journal.open_turn(journal()) == e["turn"]
            if e["turn"] not in e["nudged"] and same:
                e["nudged"] = [*e["nudged"], e["turn"]][-20:]
                acts.append(("nudge", NUDGE))
            e["turn"] = ""
        if e["fails"] and now - e["up"] >= STABLE:                # живёт без сбоев с перезапуска — счёт с нуля
            e["fails"] = []
        return acts
    # процесс вышел — в окне оболочка
    e["netok"] = 0.0                    # отсчёт «связь вернулась» — заново на живом окне, время простоя не в счёт
    kind = codex_journal.exit_kind(screen)
    if kind in ("", "normal"):                                      # штатный выход или не понять — не трогаем
        e["next"], e["alive"] = 0.0, False
        if kind == "normal":                                        # человек вышел сам — эпизод без сети закрыт
            e["net"], e["nett"] = 0.0, False
        return acts
    if not (e["alive"] or e["next"] or e["fails"]):                 # вышел не при нас (старое окно) — не наш случай
        return acts
    if kind == "login":
        if e["told"] != "login":
            e["told"] = "login"
            acts.append(("tell", "🔑 " + LOGIN + "."))
        return acts
    if e["open"]:
        return acts                                                 # предохранитель: ждём человека
    if not e["sid"]:                                                # разговор окна неизвестен — не угадываем
        e["alive"] = False
        acts.append(("tell", f"⚠️ {REASON[kind]}. Какой разговор шёл в окне, пульт не знает — сам не перезапускаю. "
                             "Что сделать: «Продолжить» в панели."))
        return acts
    if not e["next"]:
        e["fails"] = [t for t in e["fails"] if now - t < SPAN]
        if len(e["fails"]) >= TRIES:
            e["open"] = True
            acts.append(("tell", f"⛔ {REASON[kind]} — {TRIES} перезапуска не помогли, сам больше не пробую. "
                                 f"Что сделать: {ACTION[kind]}."))
            return acts
        delay = backoff(len(e["fails"]))
        e["next"], e["why"] = now + delay, kind
        f = journal()                                               # ход оборвался? (журнал — по id разговора)
        turn = codex_journal.open_turn(f)
        if turn and turn not in e["nudged"]:
            e["turn"], e["tsid"] = turn, e["sid"]                  # ход и его разговор
        if not e["fails"] or e.get("last") != kind:               # о сбое — одно сообщение; повтор той же беды — тихо
            e["last"] = kind
            asked = " ".join(codex_journal.last_user(f).split())[:80] if turn else ""
            acts.append(("tell", f"⚠️ {REASON[kind]}. Перезапускаю тот же разговор через {int(delay)} с "
                                 f"(попытка {len(e['fails']) + 1} из {TRIES})." +
                                 (f" Прерван ход «{asked}» — после перезапуска попрошу продолжить с места обрыва."
                                  if asked else "")))
        return acts
    if now >= e["next"]:
        acts.append(("restart", e["sid"]))
        e["fails"] = [*e["fails"], now]
        e["next"], e["up"] = 0.0, now
    return acts


def tick(p, now: float | None = None) -> list[tuple]:
    """Обход окон (монитор бота, раз в 3 с; работает раз в ``EVERY`` с). Возвращает выполненные действия."""
    now = time.time() if now is None else now
    if now - getattr(p, "_aw_at", 0.0) < EVERY:
        return []
    p._aw_at = now
    path = Path(p.cfg.data) / FILE
    st = jstore.load(path, dict)
    before = json.dumps(st, sort_keys=True)
    boot, seen, done = boot_id(), set(), []
    for w in p.tmux.windows():
        h = watched(w)
        if not h or (w.get("stopped") and gate.shut(w, getattr(p, "focus", None), p.cfg)):
            continue
        seen.add(w["id"])
        e = st.get(w["id"])
        if not isinstance(e, dict) or (e.get("boot"), e.get("name"), e.get("path"), e.get("h")) != (
                boot, w.get("name", ""), w.get("path", ""), h):
            e = st[w["id"]] = entry(w, h, boot)       # новое окно (или id окна достался другому)
        e["sid"] = e["sid"] or codex_journal.valid_sid(w.get("sid"))   # метка окна — у остановленного тоже
        hz = harness.HARNESSES[h]
        if not w.get("stopped") and not e["label"]:
            e["label"] = title(p, w, e, hz)
        screen = "\n".join(p.tmux.screen(w["id"], 40))
        acts = decide(e, w, screen, lambda e=e, w=w, hz=hz: hz.journal(w["path"], sid=e["sid"]) if e["sid"] else None,
                      now)
        if acts:                                                    # намерение — на диск до действия (сбой службы)
            save(path, st)
        for a in acts:
            ok = run(p, w, e, hz, a)
            if a[0] == "nudge":                             # не дошло (окно занято) — ещё раз на следующем обходе
                e["nt"] = 0 if ok else e.get("nt", 0) + 1
                if not ok:
                    turn, e["nudged"] = e["nudged"][-1], e["nudged"][:-1]
                    if e["nt"] < NUDGE_TRIES:
                        e["turn"] = turn
                    else:
                        e["nt"] = 0
                        run(p, w, e, hz, ("tell", "не смог попросить Codex продолжить прерванный ход — напишите в "
                                                  "чат сами."))
            done.append((w["id"], a[0]))
    for wid in [k for k in st if k not in seen]:            # окна нет (закрыли) — запись прочь
        del st[wid]
    if json.dumps(st, sort_keys=True) != before:            # без изменений — файл не трогаем
        save(path, st)
    return done


def save(path: Path, st: dict):
    jstore.update(path, lambda d: (d.clear(), d.update(st)), dict, ensure_ascii=False)


def title(p, w: dict, e: dict, hz) -> str:
    """Как назвать окно в сообщении: своё название чата → первое сообщение человека в разговоре → имя окна."""
    try:
        t = p.label(w)
    except Exception:
        t = ""
    if t and t not in ("Новый чат", "Терминал"):
        return t
    try:
        f = hz.journal(w["path"], sid=e["sid"]) if e["sid"] else None
        first = next((x["text"] for x in codex_journal.parse(f)[0] if x["role"] == "user"), "") if f else ""
    except (OSError, ValueError):
        first = ""
    first = " ".join(transcripts.shown(first).split())
    return (first[:40] + "…" if len(first) > 40 else first) or w.get("name") or w["id"]


def move_on(p, w: dict) -> str:
    """Лимит Codex в чате тестового профиля с «Авто»: кто продолжает (``Pult.lab_next``); пусто — никто."""
    if not w.get("focus") or not hasattr(p, "lab_next"):
        return ""
    with p.switching(w, wait=0) as cur:                         # пока ждали замок, человек мог сменить модель сам
        same = cur and all((cur.get(k) or "") == (w.get(k) or "") for k in ("id", "sid", "harness"))
        return p.lab_next(cur, w["harness"]) if same else ""


def run(p, w: dict, e: dict, hz, a: tuple) -> bool:
    """Выполнить действие сторожа. False — не вышло (окно занято, tmux, Telegram), записано в журнал бота."""
    what, arg = a
    label = e.get("label") or w.get("name") or w["id"]
    try:
        if what == "pin":
            p.tmux.set_sid(w["id"], arg)
        elif what == "restart":
            cur = p.tmux.window(w["id"])                    # человек мог уже нажать «Продолжить» — не перебиваем
            if not cur or not cur.get("stopped"):
                return True
            kw = guest_agents.kw(hz.name, getattr(p, "focus", None), w, cfg=p.cfg)
            cmd = hz.launch(arg, resume=True, path=w["path"], **kw)
            p.tmux.respawn(w["id"], w["path"], cmd, mark=hz.name, sid=arg)
        elif what == "nudge":
            with p.via("watch"):
                p.to_claude(w, arg)
        elif what == "limit" and (to := move_on(p, w)):
            p.broadcast(f"⏳ [{label}] лимит подписки ChatGPT исчерпан — чат продолжает {to}", kind="error")
        elif what in ("tell", "note", "limit"):
            if what != "note":
                p.broadcast(f"[{label}] {arg}", kind="error")
            said = humanize.agent_says(arg) if w.get("focus") else arg.lstrip("⚠️⛔📡🔑⏳ ").strip()
            if said:                                    # чат по ссылке — простыми словами, причина — владельцу
                teammsg.TeamMsgs(Path(p.cfg.data) / teammsg.FILE).say({"w": w["id"], "sid": e.get("sid") or ""}, said)
    except Exception as ex:                                 # окно занято, tmux или Telegram — не роняем обход
        print(f"agent watch {what} {w['id']}:", ex, flush=True)
        return False
    try:                                                    # журнал событий не решает, дошло ли действие
        if ev := getattr(p, "ev", None):
            ev("agent_watch", w=w["id"], act=what, why=e.get("why") or "", tries=len(e.get("fails") or []))
    except Exception as ex:
        print("agent watch ev:", ex, flush=True)
    return True
