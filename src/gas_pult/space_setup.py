"""Мастер пространства (владелец 26.12: «создаю пространство, выбираю шаблон, инструменты и подписки, получаю ссылку;
не открываю терминал и не обращаюсь к штабу»): шаблоны, предпросмотр, создание по шагам с повтором, готовность.

- **Права.** Своего пути к root здесь нет. Серверную часть делает та же корневая копия ``pult-tenant``, что и у
  владельца в терминале, по правилу sudo без пароля на один этот файл. Отсюда — только команды из ``COMMANDS``; каждое
  значение проверено (``clean``), строки оболочки не собираются.
- **Шаги** (``STEPS``) идут по порядку, каждый можно повторить: ``pult-tenant`` идемпотентен, карточка человека
  запоминается (``uid``) и второй раз не заводится. Итог шага — факт (код команды, ответ программы), а не намерение.
  Не проверяли — ``unknown``.
- **Деньги.** Платный API по умолчанию выключен: ключа в пространстве нет, «оплаченные модели» человеку закрыты.
- **Подписки.** Claude — вход владельца только в фазе теста (``cfg.test_phase``, decisions/0014) и только если владелец
  выбрал это сам; иначе, а также Gemini и Codex всегда — отдельный вход в пространстве (состояние ``login``).
- Ключи и токены в состояние мастера, журнал и ответы API не попадают.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import threading
import time
from pathlib import Path

from gas_pult import country, invites, models, personas, space_agy, space_codex, space_sessions, tenants
from gas_pult.config import write_private

BIN = "/usr/local/lib/pult-tenant/bin/pult-tenant"
COMMANDS = frozenset({"create", "claude", "bridge", "docs", "key", "check", "backup", "destroy", "restore"})
FILE = "space_setup.json"
TIMEOUT = 240                                   # с: самый долгий шаг — установка Claude Code
STALE = 600                                     # с: «идёт» дольше — панель перезапустили посреди шага
PROBE = "Ответь одним словом: работает"

TOOLS = {
    "claude": ("Помощник Claude Code", "чаты, файлы и терминал в пространстве"),
    "bridge": ("Браузер человека", "помощник работает в его браузере, когда он подключит компьютер"),
    "docs": ("Поиск по документам", "папка «Документы» в пространстве"),
}
OFF, OWNER, LOGIN = "off", "owner", "login"
# поставщик → (название, чья это плата, какие источники возможны)
SOURCES = {
    "openrouter": ("OpenRouter", "api", (OFF, OWNER)),
    "claude": ("Claude", "subscription", (OFF, OWNER, LOGIN)),
    "antigravity": ("Gemini", "subscription", (OFF, LOGIN)),
    "codex": ("Codex", "subscription", (OFF, LOGIN)),
}
GATE = {"openrouter": "openrouter", "claude": "claude", "antigravity": "gemini"}   # «Поставщики» человека (people.py)
STEPS = (("env", "Окружение и диск"), ("isolation", "Изоляция от других"), ("tools", "Инструменты"),
         ("models", "Подписки и модели"), ("person", "Человек и права"), ("verify", "Проверка ответа"))
LEVELS = ("tester", "ambassador")

_ALL = ["claude", "bridge", "docs"]
BUILTIN = [
    {"id": "free", "title": "Без расходов", "sub": "платные API выключены, модель человек подключает сам",
     "persona": "business_owner", "level": "ambassador", "tools": _ALL, "providers": {}, "budget": 3, "size": 2},
    {"id": "boss", "title": "Руководитель", "sub": "сводка, документы, решения кнопкой «Да»",
     "persona": "business_owner", "level": "ambassador", "tools": _ALL, "providers": {"openrouter": OWNER},
     "budget": 3, "size": 2},
    {"id": "assistant", "title": "Бизнес-ассистент", "sub": "поручения, сроки и документы",
     "persona": "project_manager", "level": "ambassador", "tools": _ALL, "providers": {"openrouter": OWNER},
     "budget": 2, "size": 2},
    {"id": "developer", "title": "Разработчик", "sub": "терминал, модели и подключения",
     "persona": "developer", "level": "ambassador", "tools": _ALL, "providers": {"openrouter": OWNER},
     "budget": 5, "size": 4},
    {"id": "staff", "title": "Сотрудник", "sub": "заявки и документы, модель задаёте вы",
     "persona": "point_admin", "level": "tester", "tools": ["claude", "docs"], "providers": {"openrouter": OWNER},
     "budget": 1, "size": 2},
    {"id": "test", "title": "Тестовый пользователь", "sub": "доступ на 30 дней, расход до $1 в день",
     "persona": "business_owner", "level": "ambassador", "tools": _ALL, "providers": {"openrouter": OWNER},
     "budget": 1, "size": 2, "access": 30},
]
# что хранит шаблон
KEEP = ("persona", "level", "tools", "providers", "budget", "size", "access", "renew", "jurisdiction")

TRANSLIT = dict(zip("абвгдезийклмнопрстуфыэ", "abvgdeziyklmnoprstufye", strict=True)) | {
    "ё": "e", "ж": "zh", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ь": "", "ю": "yu", "я": "ya"}


class StepError(RuntimeError):
    """Шаг не вышел: текст — причина словами, ``fix`` — что сделать человеку."""

    def __init__(self, text: str, fix: str = ""):
        super().__init__(text)
        self.fix = fix


def slug_of(title: str, taken=()) -> str:
    """Имя пространства из названия: «Константин Пивоваров» → ``konstantin-pivovarov``; занято — с номером."""
    s = "".join(TRANSLIT.get(c, c) for c in str(title or "").lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    s = re.sub(r"^[0-9-]+", "", s)[:20].strip("-")
    base = s if len(s) >= 2 else "space"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    return tenants.check_slug(out)


def _num(v, lo: float, hi: float, what: str) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what}: нужно число") from None
    if isinstance(v, bool) or not lo <= x <= hi:
        raise ValueError(f"{what}: от {lo:g} до {hi:g}")
    return x


def clean(b: dict, taken=(), test_phase: bool = False) -> dict:
    """Настройки из запроса → проверенные. Лишнего не берём, неверное — ошибка словами."""
    title = " ".join(str(b.get("title") or "").split())[:60]
    if not title:
        raise ValueError("назовите пространство")
    if any(ord(c) < 32 for c in title) or title.startswith("-"):
        raise ValueError("в названии — буквы, цифры и пробелы")
    slug = tenants.check_slug(b["slug"]) if b.get("slug") else slug_of(title, taken)
    tools = [x for x in TOOLS if x in (b.get("tools") or [])]
    provs = {}
    for pid, src in (b.get("providers") or {}).items():
        if pid not in SOURCES or src not in SOURCES[pid][2]:
            raise ValueError("поставщик или способ подключения не из списка")
        if src != OFF:
            provs[pid] = src
    if provs.get("claude") == OWNER and not test_phase:
        raise ValueError("Claude на вашей подписке — только в фазе теста; выберите отдельный вход")
    if provs and "claude" not in tools and set(provs) & {"openrouter", "claude"}:
        raise ValueError("для этих моделей нужен инструмент «Помощник Claude Code»")
    level = str(b.get("level") or "ambassador")
    if level not in LEVELS:
        raise ValueError("уровень: тестировщик или амбассадор")
    access = int(_num(b.get("access") or 0, 0, 3650, "срок доступа"))
    if access not in invites.ACCESS:
        raise ValueError("срок доступа: " + ", ".join(str(x) for x in invites.ACCESS) + " дней (0 — бессрочно)")
    return {"slug": slug, "title": title,
            "person": " ".join(str(b.get("person") or "").split())[:60] or title,
            "persona": tenants.check_persona(str(b.get("persona") or tenants.DEFAULT_PERSONA)),
            "jurisdiction": tenants.check_jurisdiction(b.get("jurisdiction") or country.DEFAULT_NEW),
            "level": level, "tools": tools, "providers": provs, "access": access,
            "renew": bool(access) and b.get("renew") is True,
            "budget": _num(b.get("budget", 3), 0, 50, "лимит расхода в день, $"),
            "size": int(_num(b.get("size", 2), 1, 20, "диск, ГБ")),
            "template": str(b.get("template") or "")[:40]}


def tenant_cmd(args: list[str], stdin: str | None = None, runner=None, timeout: int = TIMEOUT) -> str:
    """Одна команда ``pult-tenant`` из белого списка, без оболочки. Ошибка — ``StepError`` с последней строкой."""
    if not args or args[0] not in COMMANDS:
        raise ValueError("эта команда пульту не разрешена")
    try:
        r = (runner or subprocess.run)(["sudo", "-n", BIN, *args], capture_output=True, text=True, input=stdin or "",
                                       timeout=timeout)
    except subprocess.TimeoutExpired:
        raise StepError("сервер не ответил вовремя", "Повторите шаг: сделанное не пропадёт.") from None
    except OSError as e:
        raise StepError(f"команда не запустилась: {e.strerror}", "Проверьте установку: docs/TENANTS.md.") from None
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        low = out.lower()
        if "password" in low or "a password is required" in low or "парол" in low:
            raise StepError("серверу нужно право sudo на pult-tenant",
                            "Один раз выполните на сервере: sudo bin/pult-tenant-root-install.")
        if "invalid choice" in low:
            raise StepError("серверная часть пространств устарела: этой операции в ней ещё нет",
                            "Один раз выполните на сервере: sudo bin/pult-tenant-root-install.")
        lines = [x.strip() for x in out.splitlines() if x.strip()]
        raise StepError((lines[-1] if lines else f"код {r.returncode}")[:240], "Повторите шаг.")
    return out


class Setup:
    """Состояние мастера и сам ход. ``people``, ``welcome`` и ``key_of`` даёт панель: модуль о ней не знает."""

    def __init__(self, data: Path, people, key_of, welcome=None, test_phase=lambda: False,
                 token: Path | None = None, cmd=tenant_cmd, sh=space_sessions.sh, clock=time.time):
        self.file, self.people, self.key_of, self.welcome = data / FILE, people, key_of, welcome
        self.test_phase, self.token, self.cmd, self.sh, self.clock = test_phase, token, cmd, sh, clock
        self.lock, self.one = threading.RLock(), threading.Lock()   # запись состояния; один ход на сервер
        self.live: set[str] = set()

    # ---------- состояние ----------
    def _load(self) -> dict:
        try:
            d = json.loads(self.file.read_text())
        except (OSError, ValueError):
            d = {}
        return {k: d.get(k) or {} for k in ("jobs", "templates", "paused", "archived")}

    def _change(self, fn):
        with self.lock:
            d = self._load()
            out = fn(d)
            write_private(self.file, json.dumps(d, ensure_ascii=False))
            return out

    def _step(self, slug: str, sid: str, state: str, text: str = "", fix: str = ""):
        def go(d):
            if j := d["jobs"].get(slug):
                j["steps"][sid] = {"state": state, "text": text, "fix": fix, "at": int(self.clock())}
        self._change(go)

    def job(self, slug: str) -> dict | None:
        """Ход создания для панели: шаги по порядку. «Идёт», а потока уже нет — «прервано», можно повторить."""
        j = self._load()["jobs"].get(slug)
        if not j:
            return None
        steps = []
        for sid, title in STEPS:
            s = dict(j["steps"].get(sid) or {"state": "wait", "text": "", "fix": "", "at": 0})
            if s["state"] == "run" and slug not in self.live:
                s |= {"state": "bad", "text": "прервано: пульт перезапустили", "fix": "Нажмите «Повторить»."}
            steps.append({"id": sid, "title": title, **s})
        states = [s["state"] for s in steps]
        done = all(x in ("ok", "skip", "login") for x in states)
        return {"slug": slug, "title": j["opts"]["title"], "opts": j["opts"], "steps": steps, "uid": j.get("uid"),
                "running": slug in self.live, "ready": done, "need_login": "login" in states,
                "failed": "bad" in states and slug not in self.live, "at": j.get("at", 0)}

    def jobs(self) -> list[dict]:
        return sorted((self.job(s) for s in self._load()["jobs"]), key=lambda j: -j["at"])

    # ---------- шаблоны ----------
    def templates(self) -> list[dict]:
        own = self._load()["templates"]
        return [{**t, "own": False} for t in BUILTIN] + [{**t, "id": i, "own": True} for i, t in own.items()]

    def save_template(self, title: str, b: dict) -> dict:
        """Свой шаблон: только настройки (``KEEP``). Имени человека, переписки, ключей и входов в нём нет."""
        title = " ".join(str(title or "").split())[:40]
        if not title:
            raise ValueError("назовите шаблон")
        o = clean({**b, "title": title, "slug": ""}, test_phase=self.test_phase())
        rec = {"title": title, "sub": "свой шаблон", **{k: o[k] for k in KEEP}}
        tid = "own-" + slug_of(title)

        def go(d):
            if tid not in d["templates"] and len(d["templates"]) >= 30:
                raise ValueError("шаблонов уже 30 — удалите лишний")
            d["templates"][tid] = rec
        self._change(go)
        return {**rec, "id": tid, "own": True}

    def drop_template(self, tid: str):
        def go(d):
            if d["templates"].pop(tid, None) is None:
                raise LookupError("такого шаблона нет")
        self._change(go)

    def like(self, slug: str) -> dict:
        """Настройки «как у этого пространства» — без его людей, переписки, файлов, ключей и входов."""
        t = tenants.load(tenants.check_slug(slug))
        if not t:
            raise LookupError("нет такого пространства")
        person = next(iter(self.persons(slug)), {})
        provs = {}
        if "openrouter" in self.keys(slug):
            provs["openrouter"] = OWNER
        if self.claude_file(slug):
            provs["claude"] = OWNER
        for pid in ("claude", "antigravity", "codex"):
            if pid not in provs and self.logged_in(slug, pid):
                provs[pid] = LOGIN
        base = tenants.paths(slug)["base"]
        has = {"claude": True, "bridge": (base / "bridge.sha256").exists(), "docs": bool(t.get("docs"))}
        tools = [x for x in TOOLS if has[x]]
        opts = (self._load()["jobs"].get(slug) or {}).get("opts") or {}
        return {"persona": t.get("persona") or tenants.DEFAULT_PERSONA, "level": person.get("level") or "tester",
                "tools": tools, "providers": provs, "budget": (t.get("budget") or {}).get("daily", 3),
                "size": opts.get("size", 2), "access": opts.get("access", 0), "renew": bool(person.get("renew_days")),
                "jurisdiction": t.get("jurisdiction", "")}

    def persons(self, slug: str) -> list[dict]:
        """Живые люди пространства (без проверочных участников)."""
        return [p for p in self.people.list() if p.get("tenant") == slug and not p.get("synthetic")]

    @staticmethod
    def keys(slug: str) -> set[str]:
        from gas_pult import space_models
        return space_models.keys(slug)

    @staticmethod
    def claude_file(slug: str) -> bool:
        try:
            return (tenants.paths(slug)["claude"] / tenants.OAUTH_FILE).exists()
        except OSError:
            return False

    # ---------- предпросмотр ----------
    def plan(self, b: dict) -> dict:
        """Что будет сделано: проверенные настройки и строки словами. Ничего не меняет."""
        o = clean(b, taken=set(tenants.slugs()), test_phase=self.test_phase())
        old = tenants.load(o["slug"])
        rows = [("Пространство", o["title"]), ("Кому", o["person"]),
                ("Вид", personas.PERSONAS[o["persona"]]["ru"]), ("Диск", f"{o['size']} ГБ"),
                ("Уровень", "сам выбирает модель" if o["level"] == "ambassador" else "модель задаёте вы"),
                ("Доступ", f"{o['access']} дней" if o["access"] else "бессрочный"),
                ("Инструменты", ", ".join(TOOLS[x][0] for x in o["tools"]) or "нет")]
        say = {OWNER: "на вашем подключении", LOGIN: "нужен отдельный вход"}
        for pid, src in o["providers"].items():
            rows.append((SOURCES[pid][0], say[src]))
        paid = o["providers"].get("openrouter") == OWNER
        rows.append(("Платный API", f"до ${o['budget']:g} в день" if paid else "выключен, расходов нет"))
        return {"opts": o, "exists": bool(old), "paid": paid, "rows": [{"k": k, "v": v} for k, v in rows]}

    @staticmethod
    def words(o: dict) -> dict:
        """Настройки словами — для сравнения «было → станет»."""
        say = {OFF: "выключен", OWNER: "на вашем подключении", LOGIN: "отдельный вход"}
        return {"Вид": personas.PERSONAS[o["persona"]]["ru"],
                "Уровень": "сам выбирает модель" if o["level"] == "ambassador" else "модель задаёте вы",
                "Инструменты": ", ".join(TOOLS[x][0] for x in TOOLS if x in o["tools"]) or "нет",
                "Лимит в день": f"${o['budget']:g}",
                **{SOURCES[p][0]: say[o["providers"].get(p, OFF)] for p in SOURCES}}

    def plan_apply(self, slug: str, b: dict) -> dict:
        """Что изменится у готового пространства. Название, люди, срок доступа, диск, чаты и файлы не меняются.
        Уже поставленные инструменты остаются: лишний не мешает, а убрать его — значит сломать открытые чаты."""
        t = tenants.load(tenants.check_slug(slug))
        if not t:
            raise LookupError("нет такого пространства")
        now = self.like(slug)
        o = clean({**b, "slug": slug, "title": t.get("title") or slug, "size": now["size"], "access": now["access"],
                   "jurisdiction": now["jurisdiction"], "tools": [*now["tools"], *(b.get("tools") or [])]},
                  test_phase=self.test_phase() or now["providers"].get("claude") == OWNER)
        o["person"] = next(iter(self.persons(slug)), {}).get("name") or o["title"]
        a, z = self.words(now), self.words(o)
        return {"opts": o, "people": len(self.persons(slug)),
                "changes": [{"k": k, "was": a[k], "will": z[k]} for k in a if a[k] != z[k]]}

    def apply(self, slug: str, b: dict) -> dict:
        p = self.plan_apply(slug, b)
        if not p["changes"]:
            raise ValueError("менять нечего: всё уже так")
        if self.paused(slug):
            raise ValueError("пространство на паузе — сначала возобновите работу")

        def go(d):
            uid = (d["jobs"].get(slug) or {}).get("uid") or next((x["id"] for x in self.persons(slug)), None)
            d["jobs"][slug] = {"opts": p["opts"], "steps": {}, "at": int(self.clock()), "applied": True, "uid": uid}
        self._change(go)
        return self._run(slug, "env")

    # ---------- ход ----------
    def start(self, b: dict) -> dict:
        p = self.plan(b)
        o = p["opts"]
        if p["exists"]:
            raise ValueError("пространство с таким именем уже есть — выберите другое название")
        if not tenants.enabled():
            raise ValueError("пространства на этом сервере выключены — нужна настройка (docs/TENANTS.md, шаг 1)")

        def go(d):
            d["jobs"][o["slug"]] = {"opts": o, "steps": {}, "at": int(self.clock())}
        self._change(go)
        return self._run(o["slug"], "env")

    def retry(self, slug: str, sid: str = "") -> dict:
        """Повторить: названный шаг и всё, что после него не готово; без имени — с первого незавершённого."""
        j = self.job(tenants.check_slug(slug))
        if not j:
            raise LookupError("мастер это пространство не создавал")
        ids = [s for s, _ in STEPS]
        if sid and sid not in ids:
            raise ValueError("нет такого шага")
        first = sid or next((s["id"] for s in j["steps"] if s["state"] not in ("ok", "skip")), "verify")
        return self._run(slug, first)

    def _run(self, slug: str, first: str) -> dict:
        with self.lock:
            if slug in self.live:
                raise ValueError("уже идёт — подождите")
            self.live.add(slug)
        threading.Thread(target=self._work, args=(slug, first), daemon=True, name=f"space-setup-{slug}").start()
        return self.job(slug)

    def _work(self, slug: str, first: str):
        try:
            with self.one:
                ids = [s for s, _ in STEPS]
                done = {s["id"]: s["state"] for s in self.job(slug)["steps"]}
                for sid in ids[ids.index(first):]:
                    if sid != first and done[sid] in ("ok", "skip") and sid != "verify":
                        continue
                    self._step(slug, sid, "run")
                    try:
                        state, text = getattr(self, "do_" + sid)(self._load()["jobs"][slug]["opts"])
                    except StepError as e:
                        self._step(slug, sid, "bad", str(e), e.fix)
                        return
                    except Exception as e:                      # любая ошибка — видна человеку, а не «крутится вечно»
                        self._step(slug, sid, "bad", (str(e) or type(e).__name__)[:240], "Повторите шаг.")
                        return
                    self._step(slug, sid, state, text)
        finally:
            with self.lock:
                self.live.discard(slug)

    def do_env(self, o: dict):
        self.cmd(["create", o["slug"], "--title", o["title"], "--jurisdiction", o["jurisdiction"], "--persona",
                  o["persona"], "--budget", f"{o['budget']:g}", "--size", f"{o['size']}G"])
        if not tenants.load(o["slug"]):
            raise StepError("пространство не появилось на сервере", "Повторите шаг.")
        return "ok", f"создано, диск {o['size']} ГБ"

    def do_isolation(self, o: dict):
        other = next((s for s in tenants.slugs() if s != o["slug"] and tenants.ready(s)), "")
        if not other:
            return "skip", "сравнить не с чем: это первое пространство"
        out = self.cmd(["check", o["slug"], other])
        n = re.search(r"Итого: (\d+)", out)
        return "ok", f"чужое закрыто: {n[1]} попыток, все отклонены" if n else "чужое закрыто"

    def do_tools(self, o: dict):
        for t in o["tools"]:
            self.cmd([t, o["slug"]])
        return ("ok", ", ".join(TOOLS[t][0] for t in o["tools"])) if o["tools"] else ("skip", "не выбраны")

    def do_models(self, o: dict):
        need, slug = [], o["slug"]
        self.drop_unused(o)
        for pid, src in o["providers"].items():
            if pid == "openrouter":
                if not (key := self.key_of("openrouter")):
                    raise StepError("в пульте нет ключа OpenRouter", "«Настройки» → «Поставщики» → OpenRouter.")
                self.cmd(["key", slug, "openrouter", "--default"], stdin=key + "\n")
            elif pid == "claude" and src == OWNER:
                self.put_claude(slug)
            elif not self.logged_in(slug, pid):
                need.append(SOURCES[pid][0])
        if need:
            return "login", "нужен вход: " + ", ".join(need)
        return ("ok", ", ".join(SOURCES[p][0] for p in o["providers"])) if o["providers"] else \
            ("skip", "не выбраны: человек подключит своё")

    def drop_unused(self, o: dict):
        """Шаблон применили к готовому пространству и подключение владельца выключили — убрать его ключ и вход из
        пространства, а не только спрятать. Отдельные входы людей не трогаем."""
        slug = o["slug"]
        if not self._load()["jobs"][slug].get("applied"):
            return
        p, q = tenants.paths(slug), shlex.quote
        if o["providers"].get("claude") != OWNER and self.claude_file(slug):
            self.sh(slug, f"rm -f {q(str(p['claude'] / tenants.OAUTH_FILE))}")
        if o["providers"].get("openrouter") != OWNER and "openrouter" in self.keys(slug):
            name = models.BY_ID["openrouter"]["key"]
            code = ("import json,os,sys; f=sys.argv[1]; d=json.load(open(f)); d.pop(sys.argv[2],None); "
                    "h=open(f,'w'); json.dump(d,h); h.close()")
            self.sh(slug, f"rm -f {q(str(p['config_profiles'] / 'openrouter.json'))}; "
                          f"/usr/bin/python3 -c {q(code)} {q(str(p['secrets']))} {q(name)}")

    def put_claude(self, slug: str):
        """Долгий вход Claude владельца (фаза теста): через буфер tmux пространства — не в строке команды."""
        try:
            value = self.token.read_text().strip() if self.token and self.test_phase() else ""
        except OSError:
            value = ""
        if not value:
            raise StepError("долгого входа Claude на сервере нет", "Выберите отдельный вход или OpenRouter.")
        dst = tenants.paths(slug)["claude"] / tenants.OAUTH_FILE
        q = shlex.quote(str(dst))
        self.sh(slug, f"umask 077; : > {q} && chmod 600 {q}")
        tm = tenants.tmux_of(slug)
        tm.run("load-buffer", "-b", "gp-in", "-", input=value)
        try:
            tm.run("save-buffer", "-b", "gp-in", str(dst))
        finally:
            tm.run("delete-buffer", "-b", "gp-in")
        if self.sh(slug, f"test -s {q} && echo ok; true").strip() != "ok":
            raise StepError("вход Claude не записался", "Повторите шаг.")

    @staticmethod
    def logged_in(slug: str, pid: str) -> bool:
        if pid == "antigravity":
            return space_agy.ready(slug)
        if pid == "codex":
            return space_codex.ready(slug)
        return tenants.claude_ready(tenants.load(slug) or {"slug": slug})

    def do_person(self, o: dict):
        slug = o["slug"]
        job = self._load()["jobs"][slug]
        uids = [p["id"] for p in self.persons(slug)] if job.get("applied") else []
        if not job.get("applied"):
            uid = job.get("uid")
            if not uid or not self.people.role(uid):
                until = int(self.clock() + o["access"] * 86400) if o["access"] else None
                uid = self.people.add_guest(o["person"], "member", slug, until=until, terms_by_use=True)

                def go(d):
                    d["jobs"][slug]["uid"] = uid
                self._change(go)
                if o.get("renew"):
                    self.people.set_renew(uid, o["access"])
            uids = [uid]
        paid = o["providers"].get("openrouter") == OWNER
        for uid in uids:
            self.people.set_level(uid, o["level"])
            self.people.set_paid_models(uid, paid, daily_usd=o["budget"] if paid else None)
            self.people.set_providers(uid, [GATE[p] for p in o["providers"] if p in GATE])
        if not uids:
            return "skip", "людей в пространстве пока нет"
        if self.welcome and "claude" in o["tools"] and not job.get("applied"):
            self.welcome(uids[0], slug)
        how = "сам выбирает модель" if o["level"] == "ambassador" else "модель задаёте вы"
        return "ok", f"{o['person']}: {how}" if len(uids) == 1 else f"людей: {len(uids)}; {how}"

    def do_verify(self, o: dict):
        """Живой ответ каждой модели, у которой есть вход. Нет ни одной — честно говорим, что проверять нечего."""
        good, wait = [], []
        for pid in o["providers"]:
            if not (o["providers"][pid] == OWNER or self.logged_in(o["slug"], pid)):
                wait.append(SOURCES[pid][0])
                continue
            if "работает" not in self.ask(o["slug"], pid).lower():
                raise StepError(f"{SOURCES[pid][0]} не ответил", "Повторите проверку; не поможет — проверьте вход.")
            good.append(SOURCES[pid][0])
        text = "ответили: " + ", ".join(good) if good else "живого ответа не проверяли"
        if wait:
            return "login", text + "; ждут входа: " + ", ".join(wait)
        return ("ok" if good else "skip"), text

    def ask(self, slug: str, pid: str) -> str:
        p, q = tenants.paths(slug), shlex.quote
        path = f"export PATH={q(tenants.path_env(slug))}; cd {q(str(p['home']))}; "
        if pid == "antigravity":
            run = f"HOME={q(str(space_agy.home(slug)))} timeout 60 {q(space_agy.binary())} -p {q(PROBE)}"
        elif pid == "codex":
            run = (f"CODEX_HOME={q(str(space_codex.home(slug)))} timeout 60 {q(space_codex.binary())} exec "
                   f"--skip-git-repo-check {q(PROBE)}")
        else:
            t = {**(tenants.load(slug) or {}), "slug": slug}
            line = tenants.command(t, "claude", profile=pid)
            run = f"{line.partition('; ')[2]} -p {q(PROBE)}"
        return self.sh(slug, path + run + " < /dev/null | tail -c 2000", timeout=75)

    # ---------- приглашение ----------
    def invite(self, slug: str, ttl: str = "7d", uses: int = 3, by=None) -> dict:
        """Ссылка именно этому человеку: карточка и права уже готовы, второй карточки вход не заводит."""
        j = self.job(tenants.check_slug(slug))
        if not j or not j["uid"] or not self.people.role(j["uid"]):
            raise ValueError("сначала завершите создание пространства")
        if not j["ready"]:
            raise ValueError("пространство ещё не готово — завершите шаги с ошибкой")
        if ttl not in invites.TTLS:
            raise ValueError("срок ссылки: " + ", ".join(invites.TTLS))
        inv = invites.new(slug, "member", ttl=invites.TTLS[ttl], by=by, uid=j["uid"], uses=int(uses), person=True)
        return {"path": f"/invite/{inv['code']}", "code": inv["short"], "hint": inv["hint"],
                "ttl": invites.TTLS[ttl], "uses": int(uses), "access": 0}

    # ---------- готовность ----------
    def health(self, slug: str) -> dict:
        """Что на самом деле есть в пространстве: каждая строка — проверка, а не настройка. Денег не тратит."""
        t = tenants.load(tenants.check_slug(slug))
        if not t:
            raise LookupError("нет такого пространства")
        now, rows = int(self.clock()), []

        def row(rid, title, state, text, fix=""):
            rows.append({"id": rid, "title": title, "state": state, "text": text, "fix": fix, "at": now})
        if not tenants.ready(slug):
            row("env", "Окружение", "bad", "пульт не попадает в пространство", "docs/TENANTS.md, «Если окна…»")
            return {"space": slug, "title": t.get("title") or slug, "rows": rows}
        p, q = tenants.paths(slug), shlex.quote
        script = (f"export PATH={q(tenants.path_env(slug))}; echo ver=$(claude --version 2>/dev/null | head -1); "
                  f"echo disk=$(df -P {q(str(p['home']))} | awk 'NR==2{{print $5}}'); "
                  f"test -s {q(str(p['base'] / 'config/mcp/bridge.token'))} && echo bridge=1; "
                  f"test -x {q(str(p['home'] / '.local/bin/napomni'))} && echo napomni=1; "
                  f"echo skills=$(ls {q(str(p['claude'] / 'skills'))} 2>/dev/null | wc -l); "
                  f"echo free=$(test -w {q(str(p['home']))} && echo 1); true")
        try:
            got = dict(x.split("=", 1) for x in self.sh(slug, script).splitlines() if "=" in x)
        except RuntimeError as e:
            row("env", "Окружение", "unknown", str(e), "Проверьте ещё раз через минуту.")
            return {"space": slug, "title": t.get("title") or slug, "rows": rows}
        full = int((got.get("disk") or "0%").rstrip("%") or 0)
        row("env", "Окружение", "bad" if full >= 95 else "ok", f"работает, диск занят на {full}%",
            "Освободите место в пространстве." if full >= 95 else "")
        ver = got.get("ver", "")
        row("agent", TOOLS["claude"][0],            # «claude» — это модель: у программы своё имя строки
             "ok" if ver else "off", ver or "не установлен")
        row("bridge", TOOLS["bridge"][0], "ok" if got.get("bridge") else "off",
            "готов: человек подключает свой компьютер" if got.get("bridge") else "не установлен")
        row("docs", TOOLS["docs"][0], "ok" if t.get("docs") else "off", "включён" if t.get("docs") else "выключен")
        row("files", "Файлы и терминал", "ok" if got.get("free") else "bad",
            "работают" if got.get("free") else "папка не открывается на запись",
            "" if got.get("free") else "Проверьте место на диске пространства.")
        row("remind", "Напоминания", "ok" if got.get("napomni") else "off",
            "включены" if got.get("napomni") else "появятся, когда в пространстве будет человек")
        n = got.get("skills", "0").strip() or "0"
        row("skills", "Навыки", "ok" if n != "0" else "off", f"установлено: {n}" if n != "0" else "свои не добавлены")
        try:
            from gas_pult import space_mcp
            names = [x.get("name", "") for x in space_mcp.listing(slug)]
            row("mcp", "Подключения", "ok" if names else "off", ", ".join(names)[:120] or "ничего не подключено")
        except Exception as e:
            row("mcp", "Подключения", "unknown", str(e)[:120] or "не ответили", "Проверьте ещё раз.")
        have = self.keys(slug)
        for pid, (title, _kind, _src) in SOURCES.items():
            if pid == "openrouter":
                on, need = pid in have, "ключа нет"
            else:
                on, need = self.logged_in(slug, pid), "входа нет"
            yes = "ключ есть" if pid == "openrouter" else "вход есть"
            row(pid, title, "ok" if on else "off", yes if on else need)
        return {"space": slug, "title": t.get("title") or slug, "rows": rows, "paused": self.paused(slug)}

    # ---------- жизненный цикл ----------
    def paused(self, slug: str) -> bool:
        return slug in self._load()["paused"]

    def pause(self, slug: str, on: bool) -> dict:
        """Пауза: людям закрыт вход, новые по ссылке не входят. Данные, права и сроки остаются; начатый ответ агента
        доработает. Возобновить — тот же вызов с ``on=False``."""
        slug = tenants.check_slug(slug)
        if not tenants.load(slug):
            raise LookupError("нет такого пространства")
        # включаем: сначала отметка (новые не войдут), потом люди; выключаем — наоборот
        if on:
            self._change(lambda d: d["paused"].__setitem__(slug, int(self.clock())))
        n = self.people.set_paused(slug, on)
        if not on:
            self._change(lambda d: d["paused"].pop(slug, None))
        return {"paused": on, "people": n}

    def backup(self, slug: str) -> dict:
        slug = tenants.check_slug(slug)
        if not tenants.load(slug):
            raise LookupError("нет такого пространства")
        self.cmd(["backup", slug])
        return {"ok": True, "at": int(self.clock())}

    def archive(self, slug: str, confirm: str) -> dict:
        """Копия и перенос в корзину сервера (``destroy``): ничего не удаляется. Подтверждение — имя пространства."""
        slug = tenants.check_slug(slug)
        if not tenants.load(slug):
            raise LookupError("нет такого пространства")
        if confirm != slug:
            raise ValueError(f"для подтверждения введите имя пространства: {slug}")
        if slug in self.live:
            raise ValueError("пространство ещё создаётся — подождите")
        t = tenants.load(slug)
        self.pause(slug, True)                          # вход закрыт до переноса
        try:
            self.cmd(["destroy", slug, "--yes", slug])
        except StepError:
            self.pause(slug, False)
            raise

        def go(d):
            d["archived"][slug] = {"title": t.get("title") or slug, "at": int(self.clock()),
                                   "job": d["jobs"].pop(slug, None)}
        self._change(go)
        return {"ok": True}

    def archived(self) -> list[dict]:
        a = self._load()["archived"]
        return sorted(({"slug": s, "title": x["title"], "at": x["at"]} for s, x in a.items()), key=lambda x: -x["at"])

    def restore(self, slug: str) -> dict:
        """Вернуть из архива с людьми, чатами и правами. На сервере — ``pult-tenant restore``."""
        slug = tenants.check_slug(slug)
        rec = self._load()["archived"].get(slug)
        if not rec:
            raise LookupError("в архиве нет такого пространства")
        self.cmd(["restore", slug])
        if not tenants.load(slug):
            raise StepError("пространство не вернулось", "Повторите.")

        def go(d):
            d["archived"].pop(slug, None)
            if rec.get("job"):
                d["jobs"][slug] = rec["job"]
        self._change(go)
        self.pause(slug, False)
        return {"ok": True, "title": rec["title"]}

    def catalog(self) -> dict:
        """Списки для мастера: инструменты и поставщики с тем, что возможно сейчас, и кто платит."""
        token = bool(self.token and self.token.is_file() and self.test_phase())
        provs = []
        for pid, (title, kind, src) in SOURCES.items():
            can = [s for s in src if not (s == OWNER and pid == "claude" and not token)
                   and not (s == OWNER and pid == "openrouter" and not self.key_of("openrouter"))
                   and not (s == LOGIN and pid == "claude")      # войти в Claude из панели пока негде — не обещаем
                   and not (s == LOGIN and pid == "antigravity" and not space_agy.binary())
                   and not (s == LOGIN and pid == "codex" and not space_codex.binary())]
            provs.append({"id": pid, "title": title, "kind": kind, "sources": can})
        return {"tools": [{"id": i, "title": a, "sub": b} for i, (a, b) in TOOLS.items()], "providers": provs,
                "personas": [{"id": i, "title": p["ru"]} for i, p in personas.PERSONAS.items()],
                "access": list(invites.ACCESS)}
