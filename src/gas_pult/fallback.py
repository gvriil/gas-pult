"""Запасные: поставщик или интеграция не отвечает — пульт сам переходит на запасной и говорит об этом одной строкой.

Общее правило (голос — с #53, модели — здесь):
- цепочка — упорядоченный список замен (``Chain``); ``next_ok`` берёт первую подходящую, кроме уже упавших;
- подходящая — разрешена для стран человека, чьё это окно (``@gas_pult_by``, иначе владельца; ``country.py``), и есть
  чем запустить (ключ); запрещённая для этих стран — не берётся никогда, даже если других нет: тогда не
  переключаемся, а сообщаем;
- о переключении — одна строка: в Telegram владельцам и в панель (``fallback_log`` в state.json).

Модели. Цепочка поставщиков — ``fallback_chain`` в ``state.json`` пульта (меняется в панели: «Подключения» →
«Модели» → «Запасные»); не задана — ``["claude"]``, базовый Claude последним запасным. Пустой список — не
переключать. Отказ виден в транскрипте Claude Code: запись ``isApiErrorMessage`` (Claude Code пишет её, когда сам
перестал повторять запрос) — ``classify_entry``. Монитор бота (``Switcher``) ждёт, пока сессия остановится на ошибке
(не идёт ответ, нет вопроса, человек ничего не набирает), и перезапускает это же окно у следующего поставщика с
``--continue`` — разговор продолжается с того же места.

Защита от петли: окно переключается не чаще раза в ``COOLDOWN`` (5 минут); упавшие поставщики окна помнятся ``FORGET`` и
обратно не выбираются; список исчерпан — одна строка «запасных нет» (и снова не раньше ``COOLDOWN``).

Голос (#53): ElevenLabs → локальные Piper / whisper — цепочка ``VOICE`` для показа в панели; само переключение — в
``webapp.Panel.stt/tts`` как было.

Замены нет: MCP-серверы и коннекторы claude.ai (у каждого своя работа), Telegram-бот, GitHub в утренней сводке.
"""

from __future__ import annotations

import re
import shlex
import time
from datetime import datetime

from gas_pult import datapolicy, models, people, providers, repos, transcripts

DEFAULT_CHAIN = ["claude"]
SUBSCRIPTIONS = ("codex", "antigravity", "claude")           # подписки владельца — в этом порядке их берёт «Авто»
# После переключения разговор продолжается сам (GAS-79, 08.12): раньше окно вставало на ошибке и ждало человека.
# Текст нейтральный — модель сверяется с историей и не повторяет сделанное (защита от дубля). Передаётся аргументом
# запуска, как у claude-sleep (``claude --resume <id> "<текст>"``): без гонки с готовностью экрана.
CONTINUE = ("Продолжай с того места, где остановился: прошлый ответ оборвала ошибка поставщика модели, "
            "теперь работает {to}. Сверься с историей и не повторяй уже сделанное; если последнее действие "
            "(команда, запрос во внешний сервис) могло выполниться без записи результата — сначала проверь его. "
            "Человеку о сбое не пиши — просто продолжай.")
# Поставщик не принял саму переписку (400): номера действий другой модели (Kimi пишет «functions.Read:0», а Anthropic
# ждёт ^[a-zA-Z0-9_-]+$ — GemoGuide 17.12), действие без итога, чужая или изменённая подпись рассуждений. Только эти —
# прочие 400 (вложение, параметры модели) новая сессия не лечит (рецензия 17.12).
# Тот же журнал даст ту же ошибку на каждое сообщение — помогает новая сессия с историей чата у того же поставщика
# (continuation), а не другой поставщик. «Слишком длинный разговор» сюда не входит: его сокращает сам Claude Code.
JOURNAL = re.compile(r"tool_use\.id\W+String should match pattern|tool_use\W{0,2} ids? (?:were|was) found without|"
                     r"unexpected \W?tool_use_id\W? found|signature\W? in \W?thinking|"
                     r"thinking\W?.{0,60}cannot be modified", re.I)
# Первое сообщение новой сессии после такой ошибки. Записка пульта (``transcripts.note``): в ленте её нет — человек
# видит только ответ (владелец 17.12: «люди не должны разбираться в технике, им нужен результат — всё под капотом»).
HEAL = ("Пульт начал новую сессию этого чата: прежнюю переписку поставщик модели не принял, история чата — в системной "
        "подсказке. Последние сообщения человека остались без ответа — ответь на них сейчас по порядку, как будто "
        "сбоя не было. Если последнее действие (команда, запрос во внешний сервис) могло выполниться без записи "
        "результата — сначала проверь его, вслепую не повторяй. Не упоминай сбой, модели и сессии. Если пишет человек "
        "по ссылке — ресурсы владельца пульта не предлагай.")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
KINDS = {"auth": "нет доступа", "rate": "лимит", "server": "сбой сервера", "timeout": "нет связи",
         "journal": "не принял переписку"}
VOICE = {"tts": ["ElevenLabs", "На сервере · Piper"], "stt": ["ElevenLabs Scribe", "На сервере · whisper"]}

# Код ответа — только рядом со словами «API Error», «status», «HTTP», «code»: голое «401» в тексте — не ошибка.
STATUS = re.compile(r"(?:API Error|status(?:\s*code)?|HTTP(?:/[\d.]+)?|code)\W{0,3}([1-5]\d\d)\b", re.I)
PATTERNS = [
    ("auth", re.compile(r"authentication_error|permission_error|invalid[ _-]?(?:x-)?api[ _-]?key|"
                        r"OAuth token (?:has )?expired|token (?:has )?expired|Please run /login|"
                        r"credit balance is too low|insufficient[ _](?:credits|quota|balance)|"
                        r"account[ _](?:is[ _])?on[ _]hold|"
                        r"billing_error|unauthori[sz]ed", re.I)),
    ("rate", re.compile(r"rate[ _-]?limit|too many requests|usage limit|hit your limit|quota exceeded", re.I)),
    ("server", re.compile(r"overloaded|internal server error|service unavailable|bad gateway|\bapi_error\b|"
                          r"server_error", re.I)),
    ("timeout", re.compile(r"timed? ?out|ETIMEDOUT|ECONNREFUSED|ECONNRESET|ENOTFOUND|EAI_AGAIN|connection error|"
                           r"fetch failed|socket hang up|unable to connect|network error", re.I)),
]
# Поле ``error`` записи транскрипта (Claude Code) → вид отказа. ``invalid_request`` (нет модели, плохой запрос) —
# ошибка настройки, а не отказ поставщика: не переключаем.
ERROR_FIELD = {"authentication_failed": "auth", "authentication_error": "auth", "permission_error": "auth",
               "billing_error": "auth", "account_on_hold": "auth", "oauth_org_not_allowed": "auth",
               "rate_limit": "rate", "rate_limit_error": "rate",
               "overloaded": "server", "overloaded_error": "server", "server_error": "server", "api_error": "server",
               "timeout": "timeout", "connection_error": "timeout"}


def kind_of_status(code: int | None) -> str | None:
    if code in (401, 402, 403):
        return "auth"
    if code == 429:
        return "rate"
    if code in (408, 504):
        return "timeout"
    if code and 500 <= code <= 599:
        return "server"
    return None


def status_of(text: str) -> int | None:
    m = STATUS.search(text or "")
    return int(m.group(1)) if m else None


def classify_error(text: str) -> str | None:
    """Текст ошибки API → ``auth`` (ключ, оплата, доступ) | ``rate`` (лимит) | ``server`` (5xx, перегрузка) |
    ``timeout`` (нет ответа, нет связи) | ``None`` (не отказ поставщика)."""
    if kind := kind_of_status(status_of(text)):
        return kind
    for kind, rx in PATTERNS:
        if rx.search(text or ""):
            return kind
    return None


def classify_entry(e: dict) -> tuple[str, int | None] | None:
    """Запись транскрипта Claude Code → (вид отказа, код) или ``None``. Только записи-ошибки API основной сессии
    (``isApiErrorMessage``); текст разговора, где упоминается «API Error: 401», — не отказ."""
    if not e.get("isApiErrorMessage") or e.get("isSidechain"):
        return None
    code = e.get("apiErrorStatus") if isinstance(e.get("apiErrorStatus"), int) else None
    text = transcripts.text_of((e.get("message") or {}).get("content"))
    code = code or status_of(text)
    if code in (400, 422) and JOURNAL.search(text):      # не принята сама переписка — новая сессия (``Switcher``)
        return "journal", code
    if code in (400, 404, 413, 422):                     # плохой запрос, нет модели — настройка, не отказ
        return None
    kind = kind_of_status(code) or ERROR_FIELD.get(str(e.get("error") or "")) or classify_error(text)
    return (kind, code) if kind else None


def why(kind: str, code: int | None) -> str:
    return str(code) if code else KINDS.get(kind, kind)


def go_note(to: str) -> str:
    """«Продолжай» после переключения — запиской пульта: в ленте её нет, человек видит только продолжение."""
    return transcripts.note(CONTINUE.format(to=to))


def name(profile: str) -> str:
    return models.BY_ID.get(profile, {}).get("title", profile)


# ---------- цепочка ----------
class Chain(list):
    """Упорядоченный список замен без повторов и неизвестных."""

    def __init__(self, items=(), known=None):
        known = models.BY_ID if known is None else known
        out: list[str] = []
        for x in items or ():
            if x in known and x not in out:
                out.append(x)
        super().__init__(out)

    def after(self, failed: str) -> list[str]:
        """Кандидаты по порядку: за упавшим — следующие, потом с начала; сам упавший — никогда."""
        if failed in self:
            i = self.index(failed)
            return [*self[i + 1:], *self[:i]]
        return list(self)


def chain_of(state: dict) -> Chain:
    raw = state.get("fallback_chain")
    return Chain(DEFAULT_CHAIN if raw is None else raw)


def subs_first(state: dict) -> dict:
    """Те же настройки для чата владельца (чей это чат, решает ``lab.Lab.mine``): впереди списка запасных — подписки,
    модели по ключу — после них; пометка ``subs_first`` — для ``executors.auto``."""
    raw = state.get("fallback_chain")
    return {**state, "subs_first": True, **({} if raw is None else {
        "fallback_chain": [*SUBSCRIPTIONS, *(x for x in raw if x not in SUBSCRIPTIONS)]})}


def default_profile(state: dict, countries=None, keys: dict | None = None) -> str:
    """Поставщик по умолчанию для пустого профиля («Авто»): если владелец явно настроил ``fallback_chain`` и Claude
    там не первый, выбирается первый годный поставщик цепочки (независимость от одного поставщика). Иначе ``""``."""
    raw = state.get("fallback_chain")
    if raw is None:
        return ""
    chain = Chain(raw)
    if not chain or chain[0] == "claude":
        return ""
    keys = providers.load_keys() if keys is None else keys
    for p in chain:
        if countries is not None:
            if reason(p, countries, keys, state):
                continue
        elif datapolicy.blocked(p) or not models.has_key(p, keys) or not models.has_gateway(p, state):
            continue
        return "" if p == "claude" else p
    return ""


PINNED_MAX = 1000


def pinned(state: dict, sid) -> bool:
    """Человек сам перевёл этот разговор на подписку Claude."""
    return bool(sid) and sid in (state.get("claude_pinned") or [])


def pin(state: dict, sid) -> list[str]:
    """Новое значение ``claude_pinned``: ``sid`` добавлен последним, старые сверх ``PINNED_MAX`` выпадают."""
    old = [x for x in state.get("claude_pinned") or [] if x != sid]
    return ([*old, sid] if sid else old)[-PINNED_MAX:]


def moves_claude(state: dict, sid) -> bool:
    """Окно с пометкой «claude» при пробуждении уводить по цепочке? Только если Claude из цепочки убран и сам этот
    разговор человек на подписку не переводил."""
    return state.get("fallback_chain") is not None and "claude" not in chain_of(state) and not pinned(state, sid)


def resume_profile(state: dict, sid, mark: str, project: str = "") -> str:
    """Какой поставщик продолжает чат после сна и перезагрузки сервера (``continuation.script_command``).

    Главный — выбор этого чата (метка окна): молча его не меняем. Метки нет — профиль проекта, затем цепочка запасных.
    «claude» уводим по цепочке, только если Claude из неё убран и человек этот чат на подписку не переводил."""
    mark = mark if mark in models.BY_ID else ""
    if mark in ("", "claude") and pinned(state, sid):
        return "claude"
    if mark and (mark != "claude" or project == "claude" or not moves_claude(state, sid)):
        return mark
    return project or default_profile(state) or mark or "claude"


def next_ok(chain, failed: str, allowed=lambda p: True, tried=()) -> str | None:
    """Следующий запасной после ``failed``: подходит (``allowed``) и ещё не падал (``tried``); нет — ``None``."""
    return next((p for p in Chain(chain).after(failed) if p not in tried and allowed(p)), None)


def where(countries) -> str:
    cs = sorted(models.countries_of(countries))
    return ", ".join(cs) if cs else "—"


def reason(profile: str, countries, keys: dict, state: dict | None = None) -> str:
    """Почему профиль не годится в запасные: «» — годится. ``countries`` — страна или набор стран; ``state`` — для
    адреса шлюза (GigaChat, YandexGPT): без адреса не годится."""
    if not models.allowed(profile, countries):
        return f"не для страны {where(countries)}"
    if why := datapolicy.blocked(profile):          # файл политики данных штаба (datapolicy.py) — не выбираем
        return why
    if not models.has_key(profile, keys):
        return "нет ключа"
    if state is not None and not models.has_gateway(profile, state):
        return "нет адреса шлюза"
    return ""


def validate(items, countries) -> list[str]:
    """Цепочка из панели: только известные профили, без повторов; запрещённый для стран — ошибка."""
    if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
        raise ValueError("цепочка — список поставщиков")
    bad = [x for x in items if x not in models.BY_ID]
    if bad:
        raise ValueError(f"нет такого поставщика: {bad[0][:30]}")
    for x in items:
        if not models.allowed(x, countries):
            raise ValueError(f"{name(x)}: {models.DENY} ({where(countries)})")
    return list(Chain(items))


def recent(state: dict, secs: int = 900, now: float | None = None) -> list[dict]:
    """Переключения за последние ``secs`` секунд — панель показывает каждое один раз строкой."""
    now = time.time() if now is None else now
    return [x for x in state.get("fallback_log") or [] if now - float(x.get("ts") or 0) < secs]


def public(state: dict, region: str, keys: dict | None = None, countries=None) -> dict:
    """Для панели: цепочка, все поставщики с пометкой «годится / почему нет», последние переключения. ``countries`` —
    страны, по которым проверяем (нет — страна сервера ``region``)."""
    keys = providers.load_keys() if keys is None else keys
    cs = region if countries is None else countries
    return {"chain": list(chain_of(state)), "region": (region or "").upper(),
            "countries": sorted(models.countries_of(cs)),
            "options": [{"id": p["id"], "title": p["title"], "why": reason(p["id"], cs, keys, state),
                         "denied": not models.allowed(p["id"], cs)} for p in models.PROFILES],
            "log": list(state.get("fallback_log") or [])[-10:], "voice": VOICE}


# ---------- монитор: отказ в окне → запасной ----------
def ts_of(e: dict) -> float:
    try:
        return datetime.fromisoformat(str(e.get("timestamp", "")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


PROMPT_LINE = re.compile(r"^[\s│|]*[❯>][\s ]?(.*?)[\s│|]*$")


def typing(lines: list[str], hint: str = "") -> bool:
    """Человек что-то набирает в строке ввода Claude Code (не пусто и не бледная подсказка) — не мешаем."""
    for line in reversed(lines[-15:]):
        if m := PROMPT_LINE.match(line):
            text = " ".join(m.group(1).split())
            return bool(text) and text != " ".join((hint or "").split()) and not re.match(r"\d\.\s", text)
    return False


class Switcher:
    """Отказ поставщика в окне → то же окно у следующего запасного с ``--continue`` и одна строка человеку."""

    COOLDOWN = 300          # не чаще раза на окно за 5 минут
    FORGET = 3600           # упавшие поставщики окна помнятся час
    STALE = 300             # ошибка старше 5 минут (старый журнал, повтор истории после --continue) — не повод

    def __init__(self, tmux, state, base: str, region: str = "", say=print, log=None, keys=None, clock=time.time,
                 countries=None, on_rate=None, on_sid_change=None, go_on=None, switching=None, may=None,
                 cross=None, on_tell=None):
        self.tmux, self.state, self.base, self.region = tmux, state, base, (region or "").upper()
        # страны человека, чьё окно (``countries(w) -> set``); не задано — только страна сервера
        self.countries = countries
        self.say, self.log = say, log or (lambda entry: None)
        self.on_tell = on_tell                  # (окно, строка): то же — хозяину окна, если он не владелец
        self.keys = keys or providers.load_keys
        self.clock = clock
        self.on_rate = on_rate                  # лимит, запасных нет — (окно, текст ошибки): отложенный повтор
        self.on_sid_change = on_sid_change      # чистая копия журнала с новым sid — добавить в фокус-ссылки
        self.go_on = go_on                      # (окно, папка Claude, поставщик) → continuation.GoOn; None — --resume
        self.switching = switching              # замок чата (``Pult.switching``): человек мог сменить модель сам
        self.may = may or (lambda w, to: True)  # чат тестового профиля: на неоткрытую ему модель не переводим (lab.py)
        # чат профиля с «Авто» или самого владельца (lab.py): сначала другая подписка — её имя; пусто — по списку
        self.cross = cross or (lambda w, failed, tried: "")
        self.pending: dict[str, dict] = {}      # окно → последняя ошибка, ждём, пока сессия остановится
        self.windows: dict[str, dict] = {}      # окно → {"t": когда действовали, "tried": {профиль: когда упал}}

    def seen(self, wid: str, e: dict):
        """Каждая новая запись транскрипта окна: ошибка API — запомнить; нормальный ход или новый запрос — забыть."""
        if e.get("isSidechain"):
            return
        if hit := classify_entry(e):
            now, t = self.clock(), ts_of(e)
            last = self.windows.get(wid, {}).get("t", 0)
            if (t and now - t > self.STALE) or (t and t <= last):
                return
            self.pending[wid] = {"kind": hit[0], "code": hit[1], "t": now,
                                 "text": transcripts.text_of((e.get("message") or {}).get("content"))[:300]}
        elif e.get("type") == "assistant" or (e.get("type") == "user" and transcripts.is_real_prompt(e)):
            self.pending.pop(wid, None)

    def step(self, w: dict, idle: bool) -> str | None:
        """Обход монитора: есть ошибка и сессия стоит на ней (``idle``) — действуем. Возвращает отправленную строку."""
        p = self.pending.get(w["id"])
        if not p or not idle:
            return None
        if self.clock() - self.windows.get(w["id"], {}).get("t", 0) < self.COOLDOWN:
            return None                          # только что переключали — подождём; ошибка не забыта
        del self.pending[w["id"]]
        return self.act(w, p["kind"], p["code"], text=p.get("text", ""))

    def act(self, w: dict, kind: str, code: int | None, region=None, text: str = "") -> str | None:
        """Переключить окно на запасного. Человек в это время сам меняет модель или уже сменил — не вмешиваемся."""
        if not self.switching:
            return self._act(w, kind, code, region, text)
        try:
            with self.switching(w, wait=0) as cur:
                if not cur or any((cur.get(k) or "") != (w.get(k) or "") for k in ("id", "profile", "sid")):
                    return None
                return self._act(w, kind, code, region, text)
        except ValueError:                               # замок занят — чат переключают; передумают — вернёмся к ошибке
            self.pending.setdefault(w["id"], {"kind": kind, "code": code, "t": self.clock(), "text": text})
            return None

    def _act(self, w: dict, kind: str, code: int | None, region, text: str) -> str | None:
        now, wid = self.clock(), w["id"]
        if region is None:
            region = self.countries(w) if self.countries else self.region
        mem = self.windows.setdefault(wid, {"t": 0, "tried": {}})
        failed = w.get("profile") or "claude"
        if kind == "journal" and now - mem.get("healed", 0) >= self.FORGET:
            return self._heal(w, failed, code, mem, now)    # тот же поставщик, новая сессия; не помогло — запасной
        mem["tried"] = {p: t for p, t in mem["tried"].items() if now - t < self.FORGET}
        mem["tried"][failed] = now
        mem["t"] = now
        st, keys = self.state(), self.keys()
        chain = chain_of(st)
        head = f"Поставщик {name(failed)} не отвечает ({why(kind, code)})"
        if to := self.cross(w, failed, set(mem["tried"])):
            return self.tell(w, f"{head} — чат «{w['name']}» продолжает {to}", failed, to, kind, code)
        nxt = next_ok(chain, failed, lambda p: not reason(p, region, keys, st) and self.may(w, p), mem["tried"])
        if not nxt:
            skipped = [f"{name(p)} — {r}" for p in chain.after(failed) if p not in mem["tried"]
                       and (r := reason(p, region, keys, st))]
            line = f"{head} — запасных нет" + (f" ({'; '.join(skipped)})" if skipped else "") + \
                   f", сессия «{w['name']}» ждёт"
            out = self.tell(w, line, failed, "", kind, code)
            if kind == "rate" and self.on_rate:          # лимит подписки — один повтор на время сброса (#189 п. 6)
                self.on_rate(w, text)
            return out
        try:
            if self.go_on and w.get("sid"):             # та же сессия или новая с контекстом чата — решает одно место
                home = people.home_of(w)
                go = self.go_on(w, home, nxt)
                cmd = models.command(self.base, nxt, st, home=home, path=w["path"]) + repos.flags(st, w["path"])
                go.carry(interrupted=True)
                self.tmux.respawn(wid, w["path"], models.join(getattr(go, "env", ""), cmd, go.tail)
                                  + " " + shlex.quote(go_note(name(nxt))),
                                  mark=nxt, sid=go.sid)
                go.join()
                return self.tell(w, f"{head} — сессия «{w['name']}» переключена на {name(nxt)}", failed, nxt, kind,
                                 code)
            sid = w.get("sid")
            if sid:                                   # журнал — в формат нового поставщика (07.12, 14.12)
                sid = transcripts.handoff_copy(w["path"], sid, people.home_of(w), nxt) or sid
            cmd = (models.command(self.base, nxt, st, home=people.home_of(w), path=w["path"])
                   + repos.flags(st, w["path"])
                   + transcripts.subscription_flag(nxt, w["path"], sid, people.home_of(w))
                   + transcripts.resume_args(sid)    # тот же разговор и те же репозитории
                   + " " + shlex.quote(go_note(name(nxt))))   # и сразу продолжает
            if sid != w.get("sid"):
                self.tmux.respawn(wid, w["path"], cmd, mark=nxt, sid=sid)   # метка окна — на новый журнал
                if self.on_sid_change:
                    try:
                        self.on_sid_change(w, w.get("sid") or "", sid or "")
                    except Exception:
                        pass
            else:
                self.tmux.respawn(wid, w["path"], cmd, mark=nxt)
        except (ValueError, RuntimeError) as e:
            return self.tell(w, f"{head} — переключить сессию «{w['name']}» на {name(nxt)} не вышло: {e}",
                             failed, "", kind, code)
        return self.tell(w, f"{head} — сессия «{w['name']}» переключена на {name(nxt)}", failed, nxt, kind, code)

    def _heal(self, w: dict, profile: str, code: int | None, mem: dict, now: float) -> str | None:
        """Поставщик не принял переписку: тот же поставщик и та же модель, но новая сессия с историей чата — и модель
        сразу отвечает на то, что осталось без ответа. Человек ничего не делает и техники не видит; владельцам — одна
        строка. Не помогло (та же ошибка раньше ``FORGET`` после запуска) — дальше как при отказе: запасной поставщик.
        Начать нельзя (нет сессии, история с неодобренного входа, контекст не собрался) — попытка не тратится, владельцу
        одна строка за ``FORGET``, к запасному поставщику не уходим."""
        mem["t"] = now
        head = f"{name(profile)} не принял переписку чата «{w['name']}» ({why('journal', code)})"

        def stuck(reason: str) -> str | None:
            if now - mem.get("stuck", 0) < self.FORGET:
                return None                             # уже сказали — не повторяем на каждое сообщение
            mem["stuck"] = now
            return self.tell(w, f"{head} — {reason}, чат ждёт", profile, "", "journal", code)
        if not (self.go_on and w.get("sid")):
            return stuck("новую сессию начать нечем")
        st = self.state()
        model = str((st.get("window_models") or {}).get(w["id"]) or w.get("asked") or "")
        effort = str((st.get("window_efforts") or {}).get(w["id"]) or "")
        try:
            home = people.home_of(w)
            go = self.go_on(w, home, profile, model, fresh=True)
            if not go.plan.fresh:                   # часть чата — с прежнего аккаунта, вход не одобрен: решает владелец
                return stuck("новую сессию с историей откроет ваше одобрение входа Claude")
            cmd = (models.command(self.base, profile, st, home=home, path=w["path"], model=model)
                   + repos.flags(st, w["path"]) + (f" --model {shlex.quote(model)}" if model else "")
                   + (f" --effort {effort}" if effort in EFFORTS else ""))
            rep = go.carry(interrupted=True)
            if rep.get("error") or not rep.get("messages"):     # без истории модель не знает, на что отвечать
                return stuck("историю чата собрать не вышло")
            self.tmux.respawn(w["id"], w["path"], models.join(getattr(go, "env", ""), cmd, go.tail)
                              + " " + shlex.quote(transcripts.note(HEAL)),
                              mark=profile, sid=go.sid)
        except (ValueError, RuntimeError, OSError) as e:
            return stuck(f"новую сессию начать не вышло: {e}")
        mem["healed"] = now
        try:
            go.join(effort or None)
        except (ValueError, RuntimeError, OSError) as e:      # сессия уже идёт; чат к ней не привязан — скажем прямо
            return self.tell(w, f"{head} — новая сессия идёт, но к чату не привязалась: {e}", profile, profile,
                             "journal", code)
        return self.tell(w, f"{head} — начата новая сессия с историей чата, модель отвечает на оставшееся без ответа",
                         profile, profile, "journal", code)

    def tell(self, w: dict, line: str, failed: str, to: str, kind: str, code) -> str:
        self.log({"ts": self.clock(), "t": time.strftime("%Y-%m-%d %H:%M", time.localtime(self.clock())), "w": w["id"],
                  "name": w["name"], "from": failed, "to": to, "kind": kind, "code": code, "text": line})
        self.say(line)
        if self.on_tell:
            self.on_tell(w, line)
        return line
