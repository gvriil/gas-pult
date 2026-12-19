"""Продолжить чат — одно решение для всех путей: панель, бот, запасной поставщик, «Продолжить», пробуждение.

Раньше команду «продолжить» строили восемь мест, и каждое отдавало чужой программе её старый журнал (``--resume``).
Claude Code с 2.1.341 продолжает только журнал своего аккаунта: смена входа или переход «подписка ↔ ключ» — вопрос на
экране, и чат стоит (16.12). Теперь правило одно (``decide``):

- **та же сессия** — тот же вход ведёт тот же журнал, и последняя модель — этого же поставщика;
- иначе — **новая сессия** того же чата: свой id (``--session-id``) и контекст из своей истории (``context.py``) файлом
  ``--append-system-prompt-file``. Журнал прежнего поставщика не трогаем и не копируем.

Почему добавка к системной инструкции, а не первое сообщение: ход не тратится, в ленте нет служебного текста, сжатие
разговора её не съедает. Файл — ``<данные>/contexts/<id сессии>.md`` (0600); ключ передаём при каждом запуске этой
сессии (``flags``).

**Кому уходит история.** Другой поставщик — его выбрал человек (или цепочка запасных, заданная владельцем). Другой
аккаунт Claude — только если владелец одобрил нынешний вход (``gas-pult chats account approve``); не одобрил — решает
человек в самом вопросе Claude Code, пульт за него не отвечает. Участник со своей папкой Claude решает сам: его вход
владелец не одобряет. Моделям, которым нельзя данные Google, ходы с ними не передаём (``context.hide_google``).
"""

from __future__ import annotations

import json
import shlex
import sqlite3
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from gas_pult import (
    chatmcp,
    chatmode,
    config,
    context,
    conversation,
    doctext,
    fallback,
    focus,
    google_guard,
    harness,
    lab,
    models,
    people,
    personal_memory,
    projects,
    repos,
    secrets_guard,
    store,
    transcripts,
)
from gas_pult.config import write_private
from gas_pult.conversation import CLAUDE, Ref, Row, owner_mark
from gas_pult.talks import Talks, scope_of

DIR = "contexts"
OK_ACCOUNTS = "claude_accounts_ok"          # state.json: отметки входов Claude, которым владелец отдаёт историю чатов
WHY = {"account": "сменился аккаунт Claude", "provider": "сменился поставщик модели", "agent": "сменился агент",
       "lost": "журнала прежней сессии больше нет", "broken": "поставщик не принял прежнюю переписку"}


EFFORTS = ("low", "medium", "high", "xhigh", "max")
NOTHING = "Прежняя часть этого чата недоступна. Если она нужна — так и скажи человеку.\n"
WARN = "Прежнюю часть чата новая модель не получила. В ленте она на месте — повторите главное одним сообщением."
FOREIGN = ("в Claude вошёл другой аккаунт, а часть этого чата — с прежнего. Отдать её новому решает владелец: команда "
           "«gas-pult chats account approve». Или выберите другую модель")
UNSURE = ("не удалось проверить, с какого аккаунта Claude этот чат: история сейчас не отвечает. Повторите через минуту "
          "или выберите другую модель")
KEYS = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY")                 # владелец сессии по ключу — имя переменной
BROKEN = (OSError, ValueError, LookupError, sqlite3.Error)


def _failed(e: Exception):
    print("контекст чата:", type(e).__name__, e, file=sys.stderr, flush=True)


@dataclass(frozen=True)
class Plan:
    """Как продолжить чат. ``why`` пусто — та же сессия ``sid``; иначе новая сессия ``sid`` вместо ``old``."""
    sid: str
    old: str = ""
    why: str = ""
    file: Path | None = None

    @property
    def fresh(self) -> bool:
        return bool(self.why)

    def flags(self) -> str:
        """Хвост команды Claude Code для новой сессии."""
        return f" --session-id {self.sid} --append-system-prompt-file {shlex.quote(str(self.file))}"


def login(home: Path | None = None) -> str:
    """Чей вход в Claude Code у этой папки: ``oauthAccount.accountUuid`` из его настроек; входа нет — ""."""
    try:
        d = json.loads(google_guard.claude_json(home).read_text(encoding="utf-8"))
        return str((d.get("oauthAccount") or {}).get("accountUuid") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def approved(state: dict, account: str) -> bool:
    return bool(account) and owner_mark(account) in (state.get(OK_ACCOUNTS) or [])


def approve(state: dict, account: str, on: bool = True) -> list[str]:
    """Новый список одобренных входов (в ``state.json``)."""
    mark, have = owner_mark(account), [x for x in state.get(OK_ACCOUNTS) or [] if isinstance(x, str)]
    return [x for x in have if x != mark] + ([mark] if on and mark else [])


class Continuation:
    def __init__(self, data: Path, talks: Talks | None = None):
        self.data, self.talks = Path(data), talks or Talks(data)

    # ---------- решение ----------
    def file(self, sid: str) -> Path:
        return self.data / DIR / f"{sid}.md"

    def flags(self, sid: str) -> str:
        """Контекст сессии, которую начинали с ним: ключ нужен при каждом запуске — после сжатия разговора Claude Code
        берёт инструкции из нынешнего запуска."""
        f = self.file(sid) if transcripts.valid_sid(sid) else None
        return f" --append-system-prompt-file {shlex.quote(str(f))}" if f and f.is_file() else ""

    def mode_of(self, *sids: str) -> str:
        """Режим чата (``chatmode``) по ``projects.json``: первый не «обычный» среди ``sids`` (новая сессия чата идёт за
        старой)."""
        chats = projects.Store(self.data / projects.FILE, "").read()
        return next((m for s in sids if s and (m := chatmode.of(chats, s)) != chatmode.NORMAL), chatmode.NORMAL)

    def env(self, *sids: str) -> str:
        """Переменные окружения запуска по режиму чата — строкой перед командой (``chatmode.env``)."""
        return chatmode.env(self.mode_of(*sids))

    def rights(self, sid: str, new: str = "", chat: str = "") -> str:
        """Права чата — ключами запуска, одно место на все пути: читать файлы, которые человек прислал этому чату
        (``doctext.open_flag``), и не видеть интеграции, которые он в нём выключил. Бот и запасной поставщик второе
        забывали, и выключенная почта снова была видна новой модели (стенд 17.12). ``new`` — чат начинают заново:
        выключенное остаётся и у новой сессии, файлы — её собственные."""
        f = self.data / "chat-mcp.json"
        off = chatmcp.get(f, sid)
        if new and off:
            chatmcp.put(f, new, off)
        off = chatmcp.get(f, new) or off                # у нового своя пометка профиля (``lab.seal``) важнее прежней
        if chatmode.no_integrations(self.mode_of(new, sid)):        # режим чата: без подключений (ничего не стираем)
            off = [chatmcp.NONE, *chatmcp.shown(off)]
        mode = self.mode_of(new, sid)
        mem = personal_memory.flag(self.data, personal_memory.owner_of(new, self.data)
                                   or personal_memory.owner_of(sid, self.data), mode)   # личные сведения владельца чата
        return doctext.open_flag(self.data, chat or new) + chatmcp.flags(off, chatmode.denied_tools(mode)) + mem

    def off_warning(self, sid: str, agent: str) -> str:
        """Другой агент (Codex, Pi…) о выключенном в чате не знает: у него свои подключения. Говорим человеку сразу."""
        off = chatmcp.shown(chatmcp.get(self.data / "chat-mcp.json", sid))
        return f"В чате выключено: {', '.join(off)}. У {agent} свои подключения — проверьте их." if off else ""

    def lead(self, sid: str, profile: str, model: str = "", effort: str | None = None, own: bool | None = None):
        """Записать, кто теперь ведёт чат (``projects.Store.set_lead``). Не записалось — смене это не мешает."""
        try:
            projects.Store(self.data / projects.FILE, str(Path.home())).set_lead(sid, profile, model, effort, own)
        except OSError as e:
            _failed(e)

    def leader(self, d: dict, sid: str, state: dict, *, mark: str = "", project: str = "", last: str = "") -> tuple[
            str, str, str]:
        """Кто продолжит чат, когда его окно закрыли, усыпили или подняли заново: поставщик, модель, усилие. Тот, кто
        вёл: молча не меняем. ``mark`` — метка окна, если оно есть; ``last`` — последняя ответившая модель (для чатов,
        где ведущий ещё не записан); остальные правила — ``fallback.resume_profile``."""
        was = projects.lead_of(d, sid)
        profile = fallback.resume_profile(state, sid, mark or was.get("profile") or models.provider_of(last), project)
        if was.get("profile") == profile:
            return profile, models.safe_model(profile, was.get("model", "")), was.get("effort", "")
        return profile, models.known(profile, last, state), ""

    def decide(self, path: str, sid: str, home: Path | None, profile: str, state: dict, broken: bool = False) -> Plan:
        """Можно ли отдать поставщику ``profile`` прежнюю сессию ``sid``. Только чтение: ничего не меняет.
        ``broken`` — поставщик уже не принял эту переписку (``fallback.JOURNAL``): та же сессия даст ту же ошибку."""
        sid, profile = transcripts.valid_sid(sid), profile or CLAUDE
        same = Plan(sid)
        if not sid or not conversation.enabled():
            return same
        f = transcripts.current(path, home, sid)
        if not f:
            try:
                known = self.talks.store.harness_of(sid)
            except sqlite3.Error as e:                   # базу не спросить, а без журнала ``--resume`` не откроется
                _failed(e)
                known = CLAUDE
            if known:
                self.refuse_foreign(sid, home, profile, state)
            return self._fresh(sid, "lost" if known == CLAUDE else "agent") if known else same
        if broken:
            return same if self.foreign(sid, home, profile, state) else self._fresh(sid, "broken")
        was, last = transcripts.owner(f), transcripts.last_model(path, home=home, sid=sid)
        by_key = bool(was) and not transcripts.valid_sid(was)            # у входа по ключу вместо id — имя переменной
        if (was and by_key == (profile == CLAUDE)) or not models.fits(profile, last):
            # чат уходил к другому поставщику и возвращается в Claude, а вошёл уже другой аккаунт: спросит Claude Code
            return same if self.foreign(sid, home, profile, state) else self._fresh(sid, "provider")
        if was and profile == CLAUDE and (mine := login(home)) and mine != was and not home and approved(state, mine):
            return self._fresh(sid, "account")
        return same

    def foreign(self, sid: str, home: Path | None, profile: str, state: dict) -> str:
        """Часть истории — с другого аккаунта Claude, а нынешний вход владелец не одобрил: молча её не отдаём, каким бы
        путём чат ни вернулся в Claude (рецензия 17.12). Ответ — почему нельзя; пусто — можно. Проверить не вышло —
        тоже нельзя: контекст соберётся и без базы, из журналов, и защиту это обошло бы. База испорчена и журналов
        нет — отдавать нечего, новая сессия начнётся без прежней части."""
        mine = login(home)
        if profile != CLAUDE or home or not mine or approved(state, mine):
            return ""
        try:
            st = self.talks.store
            owners = {s["owner"] for s in st.sessions(st.conversation_of(st.harness_of(sid), sid))}
        except sqlite3.Error as e:
            _failed(e)
            d = projects.Store(self.data / projects.FILE, str(Path.home())).read()
            left = any(transcripts.current("", home, s) for s in projects.chain(d, sid))
            return UNSURE if left or isinstance(e, sqlite3.OperationalError) else ""
        return FOREIGN if owners - {"", owner_mark(mine), *map(owner_mark, KEYS)} else ""

    def refuse_foreign(self, sid: str, home: Path | None, profile: str, state: dict):
        """Прежнюю сессию открыть нельзя, и Claude Code спросить человека не сможет — говорим сами."""
        if why := self.foreign(sid, home, profile, state):
            raise ValueError(why)

    def from_agent(self, sid: str, home: Path | None = None, profile: str = "", state: dict | None = None) -> Plan:
        """Чат вёл другой агент (Codex, Pi…) — Claude Code начинает новую сессию с контекстом чата."""
        self.refuse_foreign(sid, home, profile or CLAUDE, state or {})
        return self._fresh(sid, "agent")

    def _fresh(self, old: str, why: str) -> Plan:
        sid = str(uuid.uuid4())
        return Plan(sid, old, why, self.file(sid))

    # ---------- перенос ----------
    def write(self, plan: Plan, d: dict, w: dict, home: Path | None = None, *, profile: str = CLAUDE,
              model: str = "", state: dict | None = None, interrupted: bool = False, by: str = "") -> dict:
        """Собрать контекст для новой сессии и записать его файлом. Прежнее окно к этому времени закрыто: журнал
        дописан, а человек без окна — поэтому сбой не останавливает смену: файл есть всегда (новая сессия без него не
        запустится), в отчёте ``error``, если передать нечего. ``d`` — ``projects.json``, ``w`` — окно или
        ``{"path", "harness"}`` завершённого чата."""
        w = {**w, "sid": plan.old}
        text, conv, ids, report = self.gather(d, w, home, profile=profile, state=state or {}, interrupted=interrupted)
        write_private(plan.file, text or NOTHING)
        if conv:
            try:
                self.note(plan, conv, ids, w, home, profile, model, report, by)
            except BROKEN as e:
                _failed(e)
        return report

    def gather(self, d: dict, w: dict, home: Path | None, **kw) -> tuple[str, str, list[int], dict]:
        """``build`` с запасным путём: своя база занята или испорчена — контекст собираем прямо из журналов поставщиков
        через временную базу. Ответ: текст, номер чата и его сессии (пусто — записать смену некуда), отчёт."""
        why = ""
        try:
            built, conv, ids = self.build(d, w, home, **kw)
            return built.text, conv, ids, built.report
        except BROKEN as e:
            _failed(e)
            why = type(e).__name__
        try:
            with tempfile.TemporaryDirectory(prefix="lagoda-") as tmp:       # 0700, стирается сразу
                spare = Continuation(Path(tmp))
                try:
                    built, _, _ = spare.build(d, w, home, **kw)
                finally:
                    spare.talks.store.close()
            if built.text:
                return built.text, "", [], {**built.report, "rescued": why}
        except BROKEN as e:
            _failed(e)
        return "", "", [], {"error": why}

    def for_agent(self, d: dict, w: dict, home: Path | None, name: str, *, state: dict, google_ok: bool,
                  interrupted: bool = False, by: str = "") -> tuple[Path | None, dict]:
        """Контекст чата для другого агента (Codex, Pi, OpenCode, Hermes, Antigravity): файл и отчёт. Свою сессию такой
        агент заведёт сам — с чатом её свяжет метка окна (``SessionsPart.join_prev``). Истории нет — (None, отчёт)."""
        text, conv, _, report = self.gather(d, w, home, profile=name, state=state, interrupted=interrupted,
                                            google_ok=google_ok)
        if not text:
            return None, report
        f = self.data / DIR / f"agent-{uuid.uuid4()}.md"
        write_private(f, text)
        if conv:
            try:
                self.talks.store.switched(conv, str(w.get("sid") or ""), "", "agent", name, "", by, report)
            except BROKEN as e:
                _failed(e)
        return f, report

    def build(self, d: dict, w: dict, home: Path | None, *, profile: str, state: dict, interrupted: bool = False,
              google_ok: bool | None = None) -> tuple[context.Built, str, list[int]]:
        """Контекст чата окна для поставщика или агента ``profile``: (документ и отчёт, номер чата, его сессии)."""
        conv, _ = self.talks.refs(d, w, home)
        ids = self.talks.open(d, w, home)
        rows = self.talks.store.rows(ids, context.ROLES)
        rec = (d.get("sessions") or {}).get(str(w.get("sid") or "")) or {}
        if google_ok is None:
            google_ok = not models.google_blocked(profile, state)
        return (context.build(rows, conv, title=str(rec.get("title") or ""), source=self.source(rows, w),
                              budget=context.budget_for(profile), google_ok=google_ok,
                              roots=secrets_guard.drive_roots(), interrupted=interrupted,
                              twin=lambda p: doctext.twin(self.data, conv, p)), conv, ids)

    @staticmethod
    def source(rows: list[Row], w: dict) -> str:
        """Кто вёл чат: агент и последняя ответившая модель."""
        last = next((r.model for r in reversed(rows) if r.model and not r.model.startswith("<")), "")
        h = harness.HARNESSES.get(str(w.get("harness") or ""))
        agent = h.title if h and h.name != harness.DEFAULT else ""
        return " · ".join(x for x in (agent, transcripts.model_title(last)) if x)

    def note(self, plan: Plan, conv: str, ids: list[int], w: dict, home, profile: str, model: str, report: dict,
             by: str):
        """Смена — в истории чата: строка в ленте новой сессии и запись в журнале смен."""
        st = self.talks.store
        have = {s["id"]: Ref(s["sid"], s["harness"], s["path"], s["home"], s["file"]) for s in st.sessions(conv)}
        refs = [have[i] for i in ids if i in have]
        new = Ref(plan.sid, CLAUDE, str(w.get("path") or ""), str(home or ""))
        got = dict((r.sid, i) for r, i in st.link(conv, [*refs, new], scope_of(home)))
        if plan.sid in got:
            st.add_note(got[plan.sid], f"switch:{plan.sid}", told(plan.why, profile, model, report),
                        {"kind": "switch", "why": plan.why})
        st.switched(conv, plan.old, plan.sid, plan.why, profile, model, by, report)


class GoOn:
    """Продолжение чата окна ``w`` у поставщика ``profile``: решение и два шага вокруг запуска.

    ``sid`` и ``tail`` — с какой сессией и каким хвостом команды запускать Claude Code; ``carry()`` — перед запуском,
    когда прежнее окно уже закрыто: собрать контекст новой сессии; ``join()`` — после удачного запуска: новая сессия —
    тот же чат, и кто его ведёт — записано. ``chats()`` — ``projects.json``; ``moved(path, old, new, rids)`` —
    перенести номер, название, закрепления и ссылки; ``gateway(path, sid, home, profile, rids)`` — чистая копия журнала
    для той же сессии у шлюза не Anthropic. Панель и бот дают свои."""

    def __init__(self, carry: Continuation, w: dict, home: Path | None, profile: str, model: str, state: dict, *,
                 chats, moved, gateway, fresh: bool = False):
        self._carry, self.w, self.home, self.profile = carry, w, home, profile or CLAUDE
        self.model = self.asked = model
        self.state, self._chats, self._moved = state, chats, moved
        self.rids = str(w.get("focus") or "").split()
        old, path = transcripts.valid_sid(w.get("sid")), w["path"]
        self.plan = carry.decide(path, old, home, self.profile, state, broken=fresh) if old else Plan("")
        rights = carry.rights(old, chat=projects.chat_id_of(chats(), old) if old else "")
        if self.plan.fresh:
            self.sid, self.tail = self.plan.sid, rights + self.plan.flags()
            last = transcripts.last_model(path, home=home, sid=old) if not model and self.profile == CLAUDE else ""
            if last and transcripts.is_claude_model(last):       # сменился только аккаунт — модель чата прежняя
                self.model, self.tail = last, f" --model {shlex.quote(last)}{self.tail}"
            return
        self.sid = gateway(path, old, home, self.profile, self.rids) if old else ""
        self.tail = rights + ("" if model else transcripts.subscription_flag(self.profile, path, self.sid, home))
        self.tail += transcripts.resume_args(self.sid) + carry.flags(self.sid)

    @property
    def env(self) -> str:
        """Режим чата (``chatmode``) → переменные окружения перед командой: ``go.env + cmd + go.tail``."""
        return self._carry.env(self.sid, transcripts.valid_sid(self.w.get("sid")))

    def carry(self, uid=None, interrupted: bool = False) -> dict:
        if not self.plan.fresh:
            return {}
        return self._carry.write(self.plan, self._chats(), self.w, self.home, profile=self.profile, model=self.model,
                                 state=self.state, interrupted=bool(interrupted), by=str(uid or ""))

    def join(self, effort: str | None = None, own: bool | None = None):
        if self.plan.fresh:
            self._moved(self.w["path"], self.plan.old, self.plan.sid, self.rids)
        self._carry.lead(self.sid, self.profile, self.asked, effort, own)


def standalone(data: Path, w: dict, profile: str, state: dict, *, home: Path | None = None, model: str = "",
               user_home: str = "", fresh: bool = False) -> GoOn:
    """То же решение для скриптов без панели и бота: пробуждение спящего окна, восстановление после перезагрузки,
    ``gas-pult chats launch``. ``w`` — ``{"sid", "path", "focus"}``."""
    lst = projects.Store(Path(data) / projects.FILE, user_home or str(Path.home()))
    mcp = Path(data) / "chat-mcp.json"

    def moved(path, old, new, rids=()):
        lst.supersede(old, new, lst.of_path(lst.read(), path) or "")
        if (off := chatmcp.get(mcp, old)) and not chatmcp.get(mcp, new):
            chatmcp.put(mcp, new, off)
        focus.Focus(Path(data) / "focus.json").adopt_copy(old, new, rids)

    def gateway(path, sid, home, profile, rids):
        new = transcripts.handoff_copy(path, sid, home, profile or CLAUDE)   # в формат нового поставщика, в обе стороны
        if new and new != sid:
            moved(path, sid, new, rids)
        return new or sid
    return GoOn(Continuation(data), {"harness": CLAUDE, **w}, home, profile, model, state, chats=lst.read,
                moved=moved, gateway=gateway, fresh=fresh)


def script_command(data: Path, claude: str, w: dict, text: str = "") -> tuple[str, str, str]:
    """Готовая команда оболочки «продолжить чат» для скриптов без панели (пробуждение, подъём окон после перезагрузки):
    (команда, поставщик, id сессии). ``w`` — ``{"sid", "path", "profile", "focus", "by"}`` по меткам окна; ``text`` —
    первое сообщение человека. Контекст новой сессии записан, чат с ней связан: команду надо выполнить."""
    data, sid, path = Path(data), transcripts.valid_sid(w.get("sid")), w["path"]
    st, lst = store.load(data / "state.json"), projects.Store(data / projects.FILE, str(Path.home()))
    d, home = lst.read(), people.home_of(w, data)
    try:
        cfg = config.load()
        rules, owners = lab.Lab(data, cfg.owner_lab_mode), cfg.owners
    except config.ConfigError:
        rules, owners = lab.Lab(data), ()
    links = focus.Focus(data / "focus.json")
    st = rules.mine(st, not home and rules.own(w, owners, links))                  # чат владельца: сначала подписки
    own = str((d["projects"].get(lst.of_path(d, path) or "") or {}).get("profile") or "")
    profile, model, effort = Continuation(data).leader(d, sid, st, mark=str(w.get("profile") or ""), project=own,
                                                       last=transcripts.last_model(path, home=home, sid=sid))
    go = standalone(data, w, profile, st, home=home, model=model)
    cmd = models.command(claude, profile, st, home=home, path=path, model=go.model) + repos.flags(st, path)
    cmd += f" --model {shlex.quote(model)}" if model else ""
    cmd += f" --effort {effort}" if effort in EFFORTS and profile == CLAUDE else ""
    cmd = models.join(go.env, cmd, go.tail)
    go.carry(uid="script")
    go.join()
    return cmd + (f" {shlex.quote(text)}" if text else ""), profile, go.sid


def title(profile: str, model: str = "") -> str:
    p, h = models.BY_ID.get(profile), harness.HARNESSES.get(profile)
    name = p["title"] if p else h.title if h else profile
    return f"{transcripts.model_title(model)} ({name})" if model else name


def told(why: str, profile: str, model: str, report: dict) -> str:
    """Строка ленты о смене — что произошло и что новая модель знает."""
    who = "Чат продолжен под нынешним аккаунтом Claude." if why == "account" else \
        "Чат продолжен." if why == "broken" else f"Дальше чат ведёт {title(profile, model)}."
    if report.get("error") or not report.get("messages"):
        return who + " Прежнюю часть передать не удалось — она есть в ленте выше."
    if why == "broken":                             # та же модель продолжает сама — человеку подробности не нужны
        return who
    n, of, part = report["messages"], report["of"], report.get("short") or report.get("hidden_google")
    parts = [f"последние сообщения — {n} из {of}" if n < of else f"весь разговор — {of} сообщ." if not part else
             f"сообщений — {of}"]
    parts += ["длинные — с сокращениями"] if report.get("short") else []
    parts += ["сводка"] if report.get("summary") and n < of else []
    parts += ["список просьб"] if report.get("asks") else []
    return f"{who} Передано: {', '.join(parts)}." + (" Ответы по данным Google не переданы: эта модель может на них "
                                                     "учиться." if report.get("hidden_google") else "")
