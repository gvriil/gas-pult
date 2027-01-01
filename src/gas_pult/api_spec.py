"""Опись API панели: каждый путь ``/api/…`` — метод, кто может, что делает, основные поля входа и выхода.

Пути и поля собираются из кода ``webapp.py`` разбором ``ast`` (без запуска): ветки ``if path == …``,
``if path in (…)``, ``path.startswith(…)`` и регулярки маршрутов; и из таблиц маршрутов ``routes/<область>.py``
(словари ``GET``, ``GET_W``, ``GET_P``, ``POST_RAW``, ``POST``, ``POST_P``, ``POST_W``: путь или кортеж путей →
функция, поля — из её тела).
Права — из таблиц ``access.py`` по той же формуле,
что ``Handler.permit``. Описание пути — первая строка docstring обработчика маршрута: «GET /api/x — что делает»
(``DESCR`` — только переопределение и поля, которых разбор не видит; новые — частями ``api_spec.d/<тема>.json``,
без правки общего словаря); новый путь — правка одного файла области.

Обновить документы после правки маршрутов или описаний::

    python -m gas_pult.api_spec          # пишет docs/API.md и docs/openapi.json
    python -m gas_pult.api_spec --check  # только сверка (как в CI), код 1 при расхождении

Тест ``tests/test_api_spec.py``: у каждого пути из кода есть описание (docstring или ``DESCR``), документы совпадают с
генератором. Порядок блоков в обоих документах — по хэшу пути (``_spread``), блок на путь, пустая строка между блоками:
PR, добавляющие пути, не конфликтуют; читаемый список — ``--list``.
Только стандартная библиотека; OpenAPI 3.1 — собран словарём.
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import json
import re
import sys
from pathlib import Path

from gas_pult import access, personas

SRC = Path(__file__).with_name("webapp.py")
ROUTES = Path(__file__).with_name("routes")  # таблицы маршрутов по областям (MONOLITH-PLAN §3.2, routes/__init__.py)
FOCUS_PART = Path(__file__).parent / "panel" / "focus.py"   # Panel.focus_bridge: пути /api/focus/bridge/* (шаг 7)
ROUTE_KINDS = {"GET": "GET", "GET_W": "GET", "GET_P": "GET", "POST_RAW": "POST", "POST": "POST",
               "POST_P": "POST", "POST_W": "POST"}   # таблица → метод
DOCS = Path(__file__).resolve().parents[2] / "docs"

GET_FN = {"do_GET", "get"}                   # ветки GET; do_GET — до проверки входа (свои правила)
POST_FN = {"do_POST", "post", "focus_bridge"}  # ветки POST; do_POST — до проверки входа
OPEN_FN = {"do_GET", "do_POST"}              # путь здесь — обработка до ``permit`` (вход, коды, токены)
# Фокус-ссылки: функция → (пути GET, пути POST) — метод по таблицам access.py. focus_do — ссылка на сессию, проект и
# демо; meeting_public — ссылка на протокол встречи (focus.MEETING, ветка в focus_call)
FOCUS_TABLES = {"focus_do": (access.FOCUS_GET | access.DEMO_GET, access.FOCUS_POST | access.DEMO_POST),
                "meeting_public": (access.MEETING_GET, access.MEETING_POST)}
FOCUS_FN = set(FOCUS_TABLES)
FOCUS_ONLY_FN = FOCUS_FN | {"focus_bridge"}   # путь только здесь — его нет вне фокус-ссылки
PATH_VARS = {"path", "url.path"}
# Пути по префиксу (``path.startswith``) — разбор внутри обработчика: префикс → (путь, метод)
PREFIX_ROUTES = {
    "/api/q/": (("/api/q/{code}", "GET"), ("/api/q/{code}/save", "POST"), ("/api/q/{code}/submit", "POST"),
                ("/api/q/{code}/stt", "POST"), ("/api/q/{code}/open", "POST")),
    "/api/offer/": (("/api/offer/{code}", "GET"), ("/api/offer/{code}/{act}", "POST")),
}
# Регулярки маршрутов (``X.match(url.path)``) — путь с параметрами
REGEX_ROUTES = {"OIDC_PATH": (("/api/login/oidc/{provider}/{step}", "GET"),),
                "Q_LIVE": (("/api/q/{code}/live", "GET"),)}


# ---------------------------------------------------------------------------------------------------- разбор кода
def _env(tree: ast.Module) -> dict[str, list[str]]:
    """Имена путей: таблицы ``access.py`` (как есть, с ``|=``) и простые константы ``webapp.py``."""
    env: dict[str, list[str]] = {}
    for k, v in vars(access).items():
        if isinstance(v, str):
            env[k] = [v]
        elif isinstance(v, (tuple, set, frozenset)) and all(isinstance(x, str) for x in v):
            env[k] = sorted(v)
    for node in tree.body:                        # «from gas_pult.billing import api as billing_api» → billing_api.GET
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("gas_pult"):
            for al in node.names:
                if al.asname and importlib.util.find_spec(f"{node.module}.{al.name}"):
                    mod = importlib.import_module(f"{node.module}.{al.name}")
                    for k, v in vars(mod).items():
                        if isinstance(v, (tuple, set, frozenset)) and v and all(isinstance(x, str) for x in v):
                            env[f"{al.asname}.{k}"] = sorted(v)
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            got = _lit(node.value, env)
            if got is not None:
                env[node.targets[0].id] = got
    return env


def _lit(n: ast.AST, env: dict[str, list[str]]) -> list[str] | None:
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return [n.value]
    if isinstance(n, (ast.Name, ast.Attribute)):
        return env.get(ast.unparse(n))
    if isinstance(n, (ast.Tuple, ast.Set, ast.List)):
        out: list[str] = []
        for e in n.elts:
            got = _lit(e.value if isinstance(e, ast.Starred) else e, env)
            if got is None:
                return None
            out += got
        return out
    return None


def _regexes(tree: ast.Module) -> dict[str, str]:
    """Регулярки маршрутов: ``ИМЯ = re.compile("…")`` в ``access.py`` и ``webapp.py`` → шаблон."""
    out = {k: v.pattern for k, v in vars(access).items() if isinstance(v, re.Pattern)}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and \
                isinstance(node.value, ast.Call) and ast.unparse(node.value.func) == "re.compile" and \
                isinstance(node.value.args[0], ast.Constant):
            out[node.targets[0].id] = node.value.args[0].value
    return out


class _Walk(ast.NodeVisitor):
    def __init__(self, env: dict[str, list[str]]):
        self.env = env
        self.fn: list[str] = []
        self.found: list[tuple[str, str, str, ast.AST | None]] = []   # (функция, вид, путь, ветка If)
        self.branch: list[ast.If] = []
        self.with_w: set[int] = set()            # ветки после ``w = self.win(…)``: окно сессии — поле ``w``

    def visit_FunctionDef(self, n):
        seen = False
        for st in n.body:                         # get/post: общее «w = self.win(q/b.get("w"))» перед ветками
            if isinstance(st, ast.Assign) and ast.unparse(st.targets[0]) == "w" and \
                    ast.unparse(st.value).startswith("self.win("):
                seen = True
            elif seen and isinstance(st, ast.If):
                self.with_w.update(id(x) for x in ast.walk(st) if isinstance(x, ast.If))
        self.fn.append(n.name)
        self.generic_visit(n)
        self.fn.pop()

    def visit_If(self, n: ast.If):
        self.branch.append(n)
        self.visit(n.test)
        self.branch.pop()
        for x in n.body + n.orelse:
            self.visit(x)

    def _add(self, kind: str, path: str):
        if self.fn:
            self.found.append((self.fn[-1], kind, path, self.branch[-1] if self.branch else None))

    def visit_BoolOp(self, n: ast.BoolOp):
        """``path.startswith(P) and path in ТАБЛИЦА`` — маршруты: пути таблицы под префиксом P (не вся таблица)."""
        pre = [x for x in n.values if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and
               x.func.attr == "startswith" and ast.unparse(x.func.value) in PATH_VARS and x.args]
        tab = [x for x in n.values if isinstance(x, ast.Compare) and ast.unparse(x.left) in PATH_VARS and
               len(x.ops) == 1 and isinstance(x.ops[0], ast.In)]
        if isinstance(n.op, ast.And) and pre and tab:
            ps = _lit(pre[0].args[0], self.env) or []
            for p in _lit(tab[0].comparators[0], self.env) or ():
                if any(p.startswith(x) for x in ps):
                    self._add("eq", p)
            for x in n.values:
                if x is not pre[0] and x is not tab[0]:
                    self.visit(x)
            return
        self.generic_visit(n)

    def visit_Compare(self, n: ast.Compare):
        if ast.unparse(n.left) in PATH_VARS:
            for op, c in zip(n.ops, n.comparators, strict=True):
                if isinstance(op, (ast.Eq, ast.In)):
                    for p in _lit(c, self.env) or ():
                        if p.startswith("/api/"):
                            self._add("eq", p)
        self.generic_visit(n)

    def visit_Call(self, n: ast.Call):
        f = n.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.attr in ("match", "fullmatch") and \
                n.args and ast.unparse(n.args[0]) in PATH_VARS:
            self._add("re", f.value.id)
        if isinstance(f, ast.Attribute) and f.attr == "startswith" and ast.unparse(f.value) in PATH_VARS and n.args:
            for p in _lit(n.args[0], self.env) or ():
                if p.startswith("/api/") and p != "/api/":
                    self._add("prefix", p)
        self.generic_visit(n)


def _fields(branch: ast.AST | None, with_w: set[int]) -> tuple[list[str], list[str], list[str]]:
    """Ветка ``if`` → (поля входа ``q``/``b``, ключи словаря ответа, вызванные методы ``panel.*``)."""
    if branch is None:
        return [], [], []
    ins: list[str] = ["w"] if id(branch) in with_w else []
    outs: list[str] = []
    calls: list[str] = []
    for st in branch.body:
        for n in ast.walk(st):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and \
                    isinstance(n.func.value, ast.Name) and n.func.value.id in ("q", "b") and n.args and \
                    isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                ins.append(n.args[0].value)
            elif isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id in ("q", "b") and \
                    isinstance(n.slice, ast.Constant) and isinstance(n.slice.value, str):
                ins.append(n.slice.value)
            elif isinstance(n, ast.Return) and isinstance(n.value, ast.Dict):
                outs += [k.value for k in n.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and \
                    isinstance(n.func.value, ast.Name) and n.func.value.id == "panel":
                calls.append(f"Panel.{n.func.attr}")
    uniq = lambda xs: list(dict.fromkeys(xs))      # noqa: E731 — порядок появления, без повторов
    return uniq(ins), uniq(outs), uniq(calls)


def _free(tree: ast.Module, env: dict[str, list[str]]) -> set[str]:
    """Локальный кортеж ``free`` из ``permit``: POST без роли «участник» (и наблюдателю)."""
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and fn.name == "permit":
            for n in ast.walk(fn):
                if isinstance(n, ast.Assign) and [ast.unparse(t) for t in n.targets] == ["free"]:
                    return set(_lit(n.value, env) or ())
    raise LookupError("permit: нет free — разбор устарел, поправьте api_spec._free")


def _route_tables(files, env: dict[str, list[str]], with_w: set[int]) -> list[tuple[str, str, ast.AST]]:
    """Таблицы ``routes/*.py``: ``GET = {"/api/…": fn, …}`` → (путь, метод, тело ``fn``) — как ветка цепочки.
    ``GET_W``/``POST_W`` — окно сессии ``w`` на входе (как ветки после ``w = self.win(…)``). Ключ ``GET_P``/``POST_P`` —
    кортеж путей: имя таблицы (``billing_api.GET``) или константа модуля области (``POST_PATHS``)."""
    out = []
    for f in files:
        tree = ast.parse(Path(f).read_text(encoding="utf-8"))
        fenv = {**env, **_env(tree)}                      # импорты области: «… import api as billing_api» → таблицы
        if Path(f).parent == ROUTES:                      # константы-кортежи модуля области (как у импортов в _env)
            mod = importlib.import_module(f"gas_pult.routes.{Path(f).stem}")
            fenv |= {k: sorted(v) for k, v in vars(mod).items()
                     if isinstance(v, tuple) and v and all(isinstance(x, str) for x in v)}
        fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
        for node in tree.body:
            if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and
                    isinstance(node.targets[0], ast.Name) and node.targets[0].id in ROUTE_KINDS):
                continue
            kind = node.targets[0].id
            if not isinstance(node.value, ast.Dict):
                raise LookupError(f"{f}: {kind} — не словарь «путь → функция», поправьте api_spec._route_tables")
            for k, v in zip(node.value.keys, node.value.values, strict=True):
                paths, fn = _lit(k, fenv) if k is not None else None, fns.get(ast.unparse(v))
                if not paths or fn is None:
                    raise LookupError(f"{f}: {kind} — ключ {ast.unparse(k) if k else '**'} или функция "
                                      f"{ast.unparse(v)} не разобраны")
                if kind in ("GET_W", "POST_W"):
                    with_w.add(id(fn))
                out += [(p, ROUTE_KINDS[kind], fn) for p in paths]
    return out


def _doc_summary(fn: ast.FunctionDef) -> str:
    """Описание пути из docstring обработчика: «GET /api/x — что делает» → «что делает». Нет «—» — пусто."""
    doc = ast.get_docstring(fn) or ""
    first = doc.split("\n\n")[0].replace("\n", " ").strip()
    kind = first.split(" ", 1)[0]
    return first.split(" — ", 1)[1].strip() if " — " in first and kind.startswith(("GET", "POST")) else ""


def scan(src: str | None = None, routes=None) -> dict[str, dict]:
    """Маршруты из кода: путь → {methods, open, focus_only, in, out, calls}. ``routes`` — файлы таблиц маршрутов;
    по умолчанию ``routes/*.py`` и ``Panel.focus_bridge`` (``panel/focus.py``), если ``src`` не задан (с ``src`` —
    только он)."""
    whole = src is None
    if routes is None:
        routes = sorted(p for p in ROUTES.glob("*.py") if p.name != "__init__.py") if whole else ()
    src = SRC.read_text(encoding="utf-8") if src is None else src
    tree = ast.parse(src)
    env = _env(tree)
    regexes = _regexes(tree)
    w = _Walk(env)
    w.visit(tree)
    if whole:                                    # свой компьютер по фокус-ссылке: ветки путей в Panel.focus_bridge
        w.visit(next(n for n in ast.walk(ast.parse(FOCUS_PART.read_text(encoding="utf-8")))
                     if isinstance(n, ast.FunctionDef) and n.name == "focus_bridge"))
    out: dict[str, dict] = {}
    v1 = False

    def put(path: str, method: str, fn: str, branch: ast.AST | None):
        r = out.setdefault(path, {"methods": set(), "open": set(), "src": set(), "in": [], "out": [], "calls": []})
        if isinstance(branch, ast.FunctionDef) and (doc := _doc_summary(branch)):
            r.setdefault("doc", doc)                     # описание из docstring обработчика: «GET /api/x — что делает»
        r["methods"].add(method)
        r["src"].add(fn)
        if fn in OPEN_FN:
            r["open"].add(method)
        ins, outs, calls = _fields(branch, w.with_w)
        for k, v in (("in", ins), ("out", outs), ("calls", calls)):
            r[k] = list(dict.fromkeys(r[k] + v))

    for fn, kind, p, br in w.found:
        if kind == "re":
            if p not in REGEX_ROUTES and "/api/" in regexes.get(p, ""):   # новый путь-регулярка API — в опись
                raise LookupError(f"маршрут-регулярка {p} ({regexes[p]}) — добавьте в REGEX_ROUTES")
            for path, m in REGEX_ROUTES.get(p, ()):
                put(path, m, fn, None)
        elif kind == "prefix":
            if fn in FOCUS_FN:                            # /api/focus/bridge — сам путь, подпути — в focus_bridge
                for m in ("GET", "POST"):
                    if p in (access.FOCUS_GET if m == "GET" else access.FOCUS_POST):
                        put(p, m, fn, br)
            elif p == access.V1_PREFIX:                  # /api/v1/<путь> — разворачиваем по белому списку ниже
                v1 = True
            elif p.endswith("/"):
                if p not in PREFIX_ROUTES:
                    raise LookupError(f"маршрут-префикс {p} — добавьте в PREFIX_ROUTES")
                for path, m in PREFIX_ROUTES[p]:
                    put(path, m, fn, None)
        elif fn in GET_FN:
            put(p, "GET", fn, br)
        elif fn in POST_FN:
            put(p, "POST", fn, br)
        elif fn in FOCUS_FN:
            for m, ok in zip(("GET", "POST"), FOCUS_TABLES[fn], strict=True):
                if p in ok:
                    put(p, m, fn, br)
    for p, m, fn in _route_tables(routes, env, w.with_w):   # таблицы routes/: как ветка get/post (после permit)
        put(p, m, "get" if m == "GET" else "post", fn)
    if v1:                                               # 1С и CRM: псевдоним /api/X по токену (access.V1_*)
        for m, table in (("GET", access.V1_GET), ("POST", access.V1_POST)):
            for group, paths in table.items():
                for base in paths:
                    r = out.setdefault(access.V1_PREFIX + base.removeprefix("/api/"),
                                       {"methods": set(), "open": set(), "src": set(), "in": [], "out": [],
                                        "calls": [], "v1": base, "groups": []})
                    r["methods"].add(m)
                    r["src"].add("v1_call")
                    r["groups"].append(group)
                    b = out.get(base) or {}
                    for k in ("in", "out", "calls"):
                        r[k] = list(dict.fromkeys(r[k] + b.get(k, [])))
    for r in out.values():
        r["methods"] = sorted(r["methods"])
        r["open"] = sorted(r["open"])
        r["focus_only"] = r.pop("src") <= FOCUS_ONLY_FN      # обычной панели такого пути нет (404)
    return dict(sorted(out.items()))


# -------------------------------------------------------------------------------------------------------- права
ROLE_RU = {"owner": "владелец", "admin": "владелец и админ", "member": "участник и выше", "viewer": "любой вошедший",
           "open": "без входа", "focus": "только по фокус-ссылке", "token": "по токену"}


def who(path: str, method: str, r: dict, free: set[str]) -> dict:
    """Кто может: та же формула, что ``Handler.permit`` (роль) + особые таблицы (метки)."""
    a = access
    if r.get("v1"):                                         # Bearer-токен 1С и CRM, права выпустившего
        return {"role": "token", "tags": ["V1", *(f"v1:{g}" for g in r["groups"])]}
    if method in r["open"] and path not in a.HELP_OPEN:   # до permit: вход, коды, токены устройства
        role = "open"
    elif r["focus_only"]:                                   # только cookie фокус-ссылки (focus_call)
        role = "focus"
    elif path in a.OWNER_ONLY:
        role = "admin" if path in a.ADMIN_OK else "owner"
    elif (method == "POST" and path not in free) or path in a.MEMBER_ONLY:
        role = "member"
    else:
        role = "viewer"
    tags = []
    if path in a.HELP_OPEN:
        tags.append("и до входа")
    if method == "POST" and path in a.CONFIRM:
        tags.append("CONFIRM")
    if path in a.TTY:
        tags.append("TTY")
    if path in a.TERMS_FREE:
        tags.append("TERMS_FREE")
    if path in a.SPACE_OK:
        tags.append("SPACE_OK")
    if method == "POST" and path in a.BUDGET_PATHS:
        tags.append("BUDGET")
    if path in a.SLINK_NO:
        tags.append("SLINK_NO")
    if path in (a.FOCUS_GET if method == "GET" else a.FOCUS_POST):
        tags.append("FOCUS")
    if path in (a.FOCUS_PROJ_GET if method == "GET" else a.FOCUS_PROJ_POST):
        tags.append("FOCUS_PROJ")
    if path in (a.DEMO_GET if method == "GET" else a.DEMO_POST):
        tags.append("DEMO")
    if path in (a.MEETING_GET if method == "GET" else a.MEETING_POST):
        tags.append("MEETING")
    if cap := personas.PATH_CAP.get(path):
        tags.append(f"cap:{cap}")
    return {"role": role, "tags": tags}


TAGS_RU = {
    "и до входа": "на экране входа — и без входа (свой лимит по IP)",
    "CONFIRM": "новая сессия браузера (моложе суток) — после кода подтверждения (403 code=confirm)",
    "TTY": "только в режиме разработчика (живой терминал)",
    "TERMS_FREE": "доступно до принятия условий использования",
    "SPACE_OK": "доступно тестировщику демо-пространства (только своё пространство)",
    "BUDGET": "тестировщику — пока не исчерпан дневной бюджет пространства",
    "SLINK_NO": "не по ссылке на пространство",
    "FOCUS": "по фокус-ссылке (только её сессия)",
    "FOCUS_PROJ": "по фокус-ссылке на проект (только её проект)",
    "DEMO": "по демо-ссылке (просмотр и выбор вариантов)",
    "MEETING": "по ссылке на протокол встречи (только её протокол)",
    "cap:": "потолок возможностей человека (personas.PATH_CAP)",
    "V1": "псевдоним `/api/<путь>` для 1С и CRM: `Authorization: Bearer`, права выпустившего; запись — у токена "
          "с «запись» (docs/API-V1.md)",
    "v1:": "группа прав токена (`access.V1_GET` / `access.V1_POST`)",
}


# ----------------------------------------------------------------------------------------------- описания вручную
# Путь → «что делает» или («что делает», «вход: поля», «выход: поля») — поля сверх тех, что видит разбор.
# Новый путь в webapp.py без строки здесь — тест упадёт; строка без пути — тоже.
DESCR: dict[str, str | tuple[str, str, str]] = {
    # --- сессии и чат
    "/api/sessions": "Список сессий (окна tmux) для главной: статус, расход, лимиты (владельцу), задачи",
    "/api/activity": "Строка статуса чата: что агент делает сейчас",
    "/api/ask": ("Вопрос или просьба агента простыми словами: что он хочет сделать, текст, варианты; `more` — показано "
                 "начало, весь текст — с `full=1`", "full", "ask"),
    "/api/hint": "Подсказка ввода из строки окна (что предлагает Claude Code)",
    "/api/history": ("Переписка сессии страницами (новые сверху, `before` — раньше); `team` — сообщения команды",
                     "", "team"),
    "/api/screen": "Последние строки экрана окна; вход в сервис и просьба агента (`ask`, как в `/api/ask`), если они "
                   "на экране",
    "/api/last": "Последний ответ агента текстом (для «Скопировать» и озвучки)",
    "/api/cmds": "Команды из ответов агента, которые можно выполнить кнопкой",
    "/api/send": ("Отправить текст в сессию; повтор того же текста — `dup`", "text", ""),
    "/api/outbox": "Последние отправленные сообщения с текстом и состоянием доставки (владельцу)",
    "/api/voice/recent": "Свои последние расшифровки голоса (вернуть потерянный текст)",
    "/api/resend": "«Отправить» у строки «Не отправлено» — Enter после проверки",
    "/api/key": ("Клавиша в окно (Enter, Esc, стрелки, Ctrl+C); по демо-ссылке — только выбор варианта; `sig` — "
                 "просьба, на которую отвечают: сменилась — нажатия не будет", "sig", ""),
    "/api/select": ("Выбрать вариант в вопросе Claude (номер или текст); `sig` — просьба, на которую отвечают: "
                    "сменилась — нажатия не будет", "sig", ""),
    "/api/command": "Выполнить команду из списка `/api/cmds` по номеру",
    "/api/active": "Сделать сессию активной в чате бота",
    "/api/new": "Новая сессия (окно) в папке; тестировщику — в его пространстве (поставщик и модель — из его профилей)",
    "/api/folder": "«Новая папка» и сессия в ней (как папка в боте)",
    "/api/rename": "Переименовать окно сессии",
    "/api/title": "Название чата (вторая часть), не имя окна; пусто — авто",
    "/api/close": "«Завершить» сессию; модулю — расписание (оставить, приостановить, выключить)",
    "/api/restart": "Перезапустить сессию с профилем модели; `keep` — продолжить разговор",
    "/api/revive": "Оживить сессию, окно которой пропало (продолжить по журналу)",
    "/api/model": "Сменить модель сессии; `keep` — только запомнить для перезапуска",
    "/api/effort": "Уровень усилий модели (/effort) в сессии",
    "/api/voice/card": "«Одна кнопка»: сказанное → карточка (поручение, напоминание, сообщение, вопрос)",
    "/api/place": "«Одно окно»: куда положить поручение — до трёх мест, отправляет человек (place.py)",
    "/api/route": "Подсказка модели по первому сообщению (router.py)",
    "/api/pin": "«Закрепить» / «Открепить» проект, сессию или чат",
    "/api/order": "Свой порядок закреплённых, проектов и чатов",
    "/api/upload": ("Файл в сессию (поток в файл); `w` — папка проекта, иначе inbox",
                    "тело — байты файла, X-File-Name; w (query)", "path"),
    "/api/media": "Картинка из ленты: inbox и Диск (по фокус-ссылке — только её папки)",
    "/api/project/file": "Документ из папки проекта (PDF, Office, архив): владелец и фокус — только папки проекта",
    "/api/steps": "«Шаги»: сообщение → инструменты → ответ (GAS-16)",
    "/api/starters": "Бейджики-сценарии первого разговора (GAS-37)",
    "/api/starter": "Нажали бейджик: текст для агента и замер (без текста)",
    "/api/scenarios": "«Примерить на себя»: роли, день с агентом, польза",
    "/api/stopped/clear": "«Убрать все остановленные» — окна закрыты, журналы остаются",
    "/api/notify-done": "«Сообщить по готовности»: одно сообщение в бот, когда ход закончится",
    "/api/notify/level": "Уровень уведомлений этой сессии (notifylevel.py)",
    # --- голос
    "/api/stt": ("Распознать голос; `?job=1` — фоново (GAS-34)", "тело — звук, Content-Type", ""),
    "/api/stt/job": "Фоновое распознавание: состояние и текст",
    "/api/stt/engines": "Чем можно распознавать диктовку этому человеку и что выбрано",
    "/api/stt/engine": "Свой выбор движка диктовки (у каждого человека свой, в пространстве тоже)",
    "/api/stt/retry": "Повторить нераспознанную запись (она хранится на сервере)",
    "/api/stt/stream": ("Голос потоком: WebSocket к службе T-one; вход — первым сообщением", "WebSocket", ""),
    "/api/tts": ("Озвучить ответ: звук (audio/mpeg)", "", "audio/mpeg"),
    "/api/tts/warm": "Прогреть синтез речи, когда открыли сессию (#190)",
    "/api/tts/about": "«Что здесь умеет» — голосом (текст из карты помощника)",
    "/api/voice/cards": "Карточки голосов для выбора",
    "/api/voice/choose": "Выбрать голос озвучки",
    "/api/voice/preview": ("Образец голоса (audio/mpeg)", "", "audio/mpeg"),
    "/api/providers": "Голосовые поставщики: настройки и голоса ElevenLabs; POST — сохранить",
    "/api/provider-accounts": "Выбранные аккаунты поставщиков рабочего пространства; POST — зафиксировать/снять",
    # --- проекты и чаты
    "/api/projects": "«Проекты» для главной: проекты, порядок, сессии, лимиты — одним запросом",
    "/api/project": "Карточка проекта: папка, сессии, инструкции",
    "/api/project/sessions": "Завершённые чаты проекта (журналы без окна), страницами",
    "/api/project/history": "Переписка завершённого чата — без окна",
    "/api/project/session": "«Новая сессия в проекте» — ещё одно окно со своим журналом",
    "/api/project/resume": "«Продолжить» завершённый чат проекта",
    "/api/project/new": "«Новый проект»: папка, инструкции, первая сессия",
    "/api/project/update": "Меню проекта: название и архив",
    "/api/instr": "«Инструкции» уровня (проект, пространство, проект пространства): описание и файлы-контекст",
    "/api/instr/file": "Загрузить файл-контекст уровня «Инструкции» (md, txt, pdf, docx; base64)",
    "/api/instr/file/remove": "Убрать файл-контекст уровня «Инструкции»",
    "/api/instr/text": "Описание уровня «пространство» в «Инструкциях»",
    "/api/project/about": "«О проекте и инструкции»: описание и CLAUDE.md проекта (прежний файл — в бэкап)",
    "/api/project/bind": "«Привязать к папке» / «Отвязать»: id проекта не меняется; без apply — предпросмотр",
    "/api/project/delete-preview": "Что затронет удаление проекта: чаты, файлы, окна; с target — и перенос чатов",
    "/api/project/delete": "Удалить проект: чаты остаются или уходят в корзину вместе с ним; папка цела",
    "/api/project/purge": "Стереть переписку удалённого проекта навсегда (подтверждение названием)",
    "/api/project/chat": "Переименовать или скрыть чат проекта",
    "/api/chat/delete": "«Удалить» сессию или чат: окно закрыто, журнал — в корзину",
    "/api/chat/restore": "«Вернуть» чат из корзины",
    "/api/chat/move": "«Перенести в проект…»: журнал и окно (--resume) — в папку проекта; идёт ход — после",
    "/api/chat/trash": "Корзина чатов и скрытые чаты",
    "/api/chat/mcp": "Интеграции посреди чата: запомнить и перезапустить с --resume",
    # --- команды на сервере и терминал
    "/api/run": "«Выполнить» команду из ответа на сервере пульта",
    "/api/run/term": "Команда из ответа в окне терминала (нужен ввод)",
    "/api/commands": "Журнал выполненных команд",
    "/api/commands/output": "Вывод команды из журнала",
    "/api/commands/run": "Выполнить команду из журнала ещё раз",
    "/api/commands/term": "Команда из журнала — в окне терминала",
    "/api/commands/mark": "Отметить команду сделанной",
    "/api/term": "Окно терминала панели: экран и живо ли",
    "/api/term/type": "Строка (в том числе пароль) в окно терминала; из Mini App — нет",
    "/api/term/key": "Клавиша в окно терминала (Ctrl+C, Ctrl+D, Enter)",
    "/api/term/close": "Закрыть окно терминала",
    "/api/tty": ("Живой терминал: история окна страницами (задача 50); версия ответа — ETag, тот же вывод — 304",
                 "", "w, name, kind, path, login"),
    "/api/tty/type": "Живой терминал: текст в окно",
    "/api/tty/key": "Живой терминал: клавиша",
    "/api/tty/size": "Живой терминал: размер окна",
    "/api/codex": "«Поставщики» → «OpenAI (Codex)»: установлен ли, вход по подписке, модели и убранные",
    "/api/executors": "Единый реестр (GAS-79): исполнители задачи и поставщики моделей со статусом (available, "
                      "not_connected, needs_auth, limit_exhausted, temporarily_unavailable, connection_error, "
                      "blocked_by_policy, unknown), причиной, действием для восстановления, источником и временем "
                      "проверки; «Авто» — первый доступный по «Запасным». Владельцу — всё, остальным — без входа, "
                      "ключей и Codex; ?fresh=1 — вход Claude Code проверить заново",
    "/api/codex/model": "Убрать или вернуть модель Codex — только флаг",
    "/api/codex/login": "Нативный вход в Codex (device-auth ссылка и код без терминала)",
    "/api/agy": "«Antigravity»: установлен ли, вход, квота, версия, модели и настройки вошедшего (из кэша); "
                "владельцу ещё переключатель «Полный доступ» и текст подтверждения",
    "/api/agy/prefs": "Antigravity: модель, усилие, перенос MCP без Google; владелец — открыть агента участникам и "
                      "включить «Полный доступ» (full + ack: все его MCP, включая Google, без секретов; по "
                      "умолчанию выключен, смена — в журнал; не участнику, не по ссылкам и токенам)",
    "/api/shell/open": "«Терминал» рядом с «Ubuntu»: окно ubuntu-shell",
    "/api/shell/list": "Вкладки терминала: окна ubuntu-shell*, занята ли, скрыта ли",
    "/api/shell/new": "Новая вкладка терминала — своё окно tmux",
    "/api/shell/hide": "Скрыть или вернуть вкладку терминала — только флаг, окно работает",
    "/api/shell/end": "Завершить вкладку терминала — закрыть её окно tmux",
    "/api/desktop/open": "Открыть «Рабочий стол» (noVNC): одноразовая ссылка",
    "/api/desktop/url": "Открыть ссылку вкладкой в Chrome рабочего стола",
    "/api/desktop/mobile": "Мобильный вид сайтов, пока стол смотрят с телефона",
    "/api/desktop/tabs": ("Вкладки Chrome рабочего стола (для телефона)", "idle", ""),
    "/api/desktop/tabs/shot": ("Снимок вкладки рабочего стола", "id", ""),
    "/api/desktop/tabs/act": ("Действие с вкладкой: open, new, close, go, back, forward", "op, id, url", ""),
    "/api/links/prefs": "Где открывать ссылки сайтов: на рабочем столе или здесь",
    "/api/gate/desktop": "Проверка входа для Caddy (forward_auth) рабочего стола: только владелец",
    # --- задачи и брифинг
    "/api/tasks": "Задачи владельца (#203); не менялись — 304 без тела",
    "/api/tracks": "«Поручения»: что отправлено, кому и в каком состоянии — файл команды track, только чтение",
    "/api/deadlines": "«Подписки и балансы»: сроки из реестров, неделя Claude, расход за сутки — только чтение",
    "/api/board": "Экран «Штаб»: доска штаба, решения, партнёры, что зависло — только чтение",
    "/api/tasks/add": "Добавить задачу руками",
    "/api/tasks/update": "Статус, «что дальше» и поля задачи",
    "/api/tasks/remove": "Удалить задачу",
    "/api/tasks/run": "«Выполнить» команду задачи",
    "/api/brief": "Брифинг первого лица (GAS-18): почта и календарь, собирает код",
    "/api/brief/prefs": "Настройки брифинга: источники, время, дни, пояс",
    "/api/brief/act": "Ответ на пункт брифинга: «Да / Нет / Позже»",
    # --- модели, ключи, расход
    "/api/keys": "Сохранить ключ поставщика модели",
    "/api/keys/remove": "Удалить ключ поставщика",
    "/api/models": "Профили моделей: адрес, основная и быстрая модель",
    "/api/model/default": "Модель Claude по умолчанию для новых сессий",
    "/api/openrouter/start": "Вход в OpenRouter: ссылка на авторизацию (PKCE)",
    "/api/openrouter/info": "OpenRouter: подключён ли, баланс",
    "/api/openrouter/models": "Список моделей OpenRouter",
    "/api/fallback": "Запасная цепочка поставщиков при лимите; POST — сохранить",
    "/api/balance/clear": "«Я пополнил» — снова предлагать поставщика",
    "/api/cost/limits": "Пороги расхода; POST — сохранить",
    "/api/cost/decide": "Пауза по расходу: продолжить или остановить",
    "/api/selftest": "Автотест поставщиков: итог; POST — «Проверить сейчас» в фоне",
    "/api/setup/status": "Мастер: вошёл ли Claude Code на сервере",
    "/api/setup/login": "Мастер: окно входа Claude Code и ссылка с экрана",
    "/api/setup/code": "Мастер: код входа — в окно",
    "/api/setup/cancel": "Мастер: отменить вход",
    "/api/setup/logout": "Мастер: выйти из всех подписочных окон Claude с бэкапом и сбросить вход",
    "/api/login/code": "Шторка «Нужен вход»: код или адрес — в окно сессии",
    "/api/login/check": "Шторка «Нужен вход»: проверить, вошла ли сессия",
    # --- интеграции (MCP), репозитории, модули
    "/api/mcp": ("Интеграции: подключённые, готовые наборы, коннекторы, разделы `cats` и карточки `cards`; "
                 "`catalog=1` — только каталог, без опроса серверов (`servers: null`)", "catalog, fresh", ""),
    "/api/consent": ("Согласие на подключение: GET — текст экрана, версия `v` и подтверждённое `given`; POST — "
                     "записать «аккаунт мой, ответственность моя» на подключение `what` (только добавлением). Без "
                     "согласия подключение отвечает 409 `code=consent`", "what, title, accepted", "v, given, consent"),
    "/api/mcp/add": "Подключить интеграцию из набора",
    "/api/mcp/remove": "Отключить интеграцию",
    "/api/mcp/login": "Вход в интеграцию (OAuth): ссылка",
    "/api/mcp/finish": "Завершить вход в интеграцию по адресу возврата",
    "/api/mcp/connected": "Подключилась ли интеграция после входа",
    "/api/repos": "Репозитории GitHub сессии: подключённые и доступные",
    "/api/repos/add": "Подключить репозиторий: клон и /add-dir",
    "/api/repos/remove": "Отключить репозиторий",
    "/api/modules": "Модули-агенты и их расписание",
    "/api/modules/create": "Создать модуль-агента",
    "/api/module/schedule": "Расписание модуля: оставить, приостановить, выключить",
    "/api/module/delete": "Удалить модуль",
    "/api/drafts": "Черновики действий коннекторов: «Ждут вашего Да»; recent — итоги после «Да» за сутки",
    "/api/drafts/yes": "«Да» черновику — выполнить ровно его",
    "/api/drafts/no": "«Нет» черновику",
    "/api/drafts/retry": "«Повторить» после «Не удалось»: черновик снова ждёт «Да» (сам не выполняется)",
    "/api/drafts/check": ("Коннектор перед выполнением: нажал ли человек «Да» ровно на этот черновик (одноразово); "
                          "секрет — заголовок X-GP-Local или X-GP-Space-Token", "svc, id, digest", ""),
    "/api/calendars/keys": "Подключённые календари — без значений секретов",
    "/api/calendars/key": "Секрет календаря: в файл 0600 и проверка",
    "/api/calendars/key/remove": "Удалить секрет календаря",
    # --- мост к браузеру пользователя
    "/api/bridge/devices": "Компьютеры с мостом к браузеру",
    "/api/bridge/pair": "Одноразовый код пары (10 мин) для моста",
    "/api/bridge/revoke": "Отключить компьютер",
    "/api/bridge/log": "Журнал действий моста по устройству",
    "/api/bridge/drafts": "Что ждёт «Да» человека на мосту",
    "/api/bridge/confirm": "«Да» действию моста",
    "/api/bridge/reject": "«Нет» действию моста",
    "/api/bridge/private": "«Личные данные не уходят модели» для устройства",
    "/api/bridge/claim": ("Мост: одноразовый код → токен устройства", "code, name, os, old", ""),
    "/api/bridge/rpc": "Агент (gas-pult bridge-mcp) → мост; секрет — файл 0600 на сервере",
    "/api/bridge/code": "Код пары из командной строки сервера (тот же секрет)",
    "/api/bridge/ws": ("Мост: WebSocket с компьютера; токен — в подпротоколе", "WebSocket", ""),
    "/api/bridge/install.sh": ("Установщик моста (macOS, Linux) одной командой — по коду пары `c`; `do=remove` — "
                               "удаление", "c, do", "text/plain"),
    "/api/bridge/install.ps1": ("Установщик моста (Windows) — по коду пары `c`; `do=remove` — удаление", "c, do",
                                "text/plain"),
    "/api/bridge/bridge.mjs": ("Файл моста для установщика", "", "text/javascript"),
    # --- фокус-ссылки
    "/api/focus/new": "Новая фокус-ссылка: сессия, проект или пространство; права и срок",
    "/api/focus/list": "Действующие фокус-ссылки — без токенов",
    "/api/focus/revoke": "Погасить фокус-ссылку",
    "/api/focus/extend": "Продлить фокус-ссылку: та же ссылка и история, срок +1, 7 или 30 дней",
    "/api/focus/send": "Отправить ссылку себе в Telegram",
    "/api/focus/qr": "QR ссылки (POST — адрес с токеном не попадает в журнал прокси)",
    "/api/focus/browser": "Разрешить фокус-ссылке подключить свой браузер",
    "/api/focus/auto": "Ссылка на проект: новые окна владельца в папке видны человеку (вкл/выкл)",
    "/api/focus/open": ("Первое открытие фокус-ссылки: привязать устройство (cookie). Без согласия с политикой ПДн "
                        "и условиями — 409 code=privacy, docs; повтор с privacy: true — согласие в журнал",
                        "token, privacy", "ok, name, id, mode; cookie"),
    "/api/focus/ask": ("«Попросить доступ»: ссылка не открылась — запрос владельцам (до входа, 3 за 10 минут с адреса)",
                       "token, id, why, note", "ok"),
    "/api/focus/asks": ("Запрос доступа по фокус-ссылке и его ссылка — для владельца", "id",
                        "id, rid, name, why, note, device, at, link"),
    "/api/focus/device": ("«Открыть на другом устройстве»: одноразовая ссылка той же записи на 15 минут и QR; "
                          "с фокус-ссылки — своя запись, у владельца — id", "id, base", "url, exp, used, max, qr"),
    "/api/focus/auth": ("«Сохранить вход» по фокус-ссылке: какие способы есть и что уже сохранено", "",
                        "email, tg, saved"),
    "/api/focus/auth/email": ("«Сохранить вход» по почте: отправить код", "email", "sent, resend_in, ttl"),
    "/api/focus/auth/email/verify": ("«Сохранить вход» по почте: проверить код и записать адрес в ссылку",
                                     "email, code", "email, tg, saved"),
    "/api/focus/auth/key": ("«Сохранить вход» по Face ID / ключу: вызов для устройства (ключ привязан к ссылке)", "",
                            "id, options"),
    "/api/focus/auth/key/verify": ("«Сохранить вход» по Face ID / ключу: проверить ответ устройства и записать ключ",
                                   "id, credential", "email, tg, key, saved"),
    "/api/focus/back/key": ("Вернуться в свой чат по Face ID / ключу: вызов для устройства (до входа)", "",
                            "id, options"),
    "/api/focus/back/key/verify": ("Вернуться в свой чат по Face ID / ключу: проверить ответ устройства",
                                   "id, credential", "state; cookie"),
    "/api/focus/auth/tg": ("«Сохранить вход» через Telegram: POST — начать (ссылка на бота), GET — ждать подтверждения",
                           "id", "id, link, app, qr, ttl; state, info"),
    "/api/focus/ask/state": ("«Попросить доступ»: просивший опрашивает, нажал ли владелец «Пустить»; нажал — cookie",
                             "id, secret", "state; cookie"),
    "/api/focus/back": ("Вернуться в свой чат без ссылки: какие способы есть (до входа)", "", "email, tg, key"),
    "/api/focus/back/email": ("Вернуться в свой чат по почте: отправить код; ответ одинаков для любого адреса",
                              "email", "sent, resend_in, ttl, message"),
    "/api/focus/back/email/verify": ("Вернуться в свой чат по почте: проверить код", "email, code", "state; cookie"),
    "/api/focus/back/tg": ("Вернуться в свой чат через Telegram: POST — начать, GET — ждать подтверждения", "id",
                           "id, link, app, qr, ttl; state; cookie"),
    "/api/focus/guard/email": ("Защищённая ссылка: отправить код получателю на почту; ответ одинаков для любого адреса",
                               "token, email", "sent, resend_in, ttl, message"),
    "/api/focus/guard/options": ("Защищённая ссылка: запрос ключа входа (passkey) получателя", "", "id, options"),
    "/api/focus/bridge": "Фокус-ссылка: свой компьютер с мостом",
    "/api/focus/bridge/pair": "Фокус-ссылка: код пары своего компьютера",
    "/api/focus/bridge/revoke": "Фокус-ссылка: отключить свой компьютер",
    "/api/focus/bridge/private": "Фокус-ссылка: «Личные данные не уходят модели»",
    # --- люди, вход, приглашения
    "/api/meta": "Кто я и что видно: роль, сборка, новое, настройки",
    "/api/whatsnew": ("«Что нового»: все обновления постранично, новее — выше; публично, всем ролям и гостю",
                      "offset, limit", "items (id, title, date, items), total, next"),
    "/api/prefs": "Свои настройки: простой режим, язык, скорость речи, часовой пояс, порядок пунктов меню (menu_order)",
    "/api/persona": "Вид панели и тумблеры возможностей — свои; потолок задаёт владелец",
    "/api/tour": "Отметки короткого тура: пройден, «Не сейчас»",
    "/api/uses": "Какие экраны открыты (только id, для замера)",
    "/api/clientlog": "Ошибка JS в браузере: тип, экран, место",
    "/api/feedback": "«Отзыв»",
    "/api/bug": ("«Сообщить об ошибке» из чата: задача владельцу и штабу, уведомление, в чат — «Приняли»",
                 "w, text, ctx, shot", "ok, task, ack"),
    "/api/team/say": ("Сообщение команды в чат окна или проекта (карточка «Команда»; в Claude не уходит)",
                      "w, proj, text, kind", "ok, msg"),
    "/api/terms": "Условия использования: версия и пункты",
    "/api/demo/info": "Демо без входа: есть ли ролик «Смотреть, 1 мин» (/media/demo.mp4)",
    "/api/terms/accept": "Принять условия использования",
    "/api/country": "Страна человека; POST — выбрать",
    "/api/logout": "Выйти на этом устройстве",
    "/api/people": "Люди и роли",
    "/api/people/role": "Назначить роль",
    "/api/people/level": "Уровень человека в пространстве: тестировщик или амбассадор (владелец)",
    "/api/people/providers": "Поставщики человека: OpenRouter, Claude, Gemini — что ему открыто (владелец)",
    "/api/people/remove": "Убрать человека",
    "/api/focus/forever": "Ссылка на проект или чат — без срока (вкл/выкл; владелец)",
    "/api/lab": "Тестовые профили владельца: включён ли режим, профили, что открыто, ссылки; POST — вкл/выкл (код)",
    "/api/lab/profile": "Тестовый профиль: создать или изменить — имя, роль, что открыто, Telegram, срок (код)",
    "/api/lab/link": "Ссылка тестового профиля на проект; проекта нет — свой новый (код)",
    "/api/connhealth": "Состояние подключений: проверка работой, запасной путь, «Требуют внимания» (владелец)",
    "/api/connhealth/check": "«Проверить» подключение или «Проверить все»: список и журналы вызовов (владелец)",
    "/api/connhealth/reconnect": "«Переподключить»: одно действие — войти, подсказка куда нажать (владелец)",
    "/api/people/access": "Продлить доступ на N дней (0 — бессрочно)",
    "/api/people/linux": "Пользователь Ubuntu человека: кто сейчас, из кого выбрать, перевести (владелец)",
    "/api/people/name": "Изменить имя человека (владелец — любого, админ — участника и наблюдателя)",
    "/api/people/paid-models": ("Разрешить или запретить пользователю использовать оплаченные API-модели владельца "
                                "(OpenRouter, Z.ai; личный Claude Max не передаётся; владелец)",
                                "id, allow, daily_usd", "people"),
    "/api/people/debug": "Выдать или снять «отладчика» админу: терминал в песочнице на 1/7/30 дней (владелец, код)",
    "/api/people/debug/log": "Журнал действий админов-отладчиков (владелец)",
    "/api/debug/shells": "Вкладки терминала отладчика в его песочнице (админ с выдачей)",
    "/api/debug/shell/new": "Новая вкладка терминала отладчика: оболочка пользователя песочницы",
    "/api/debug/shell/end": "Закрыть вкладку терминала отладчика",
    "/api/team": "Возможности людей (потолок разделов); POST — сохранить",
    "/api/invite": ("Экран входа: «приглашение в …» — только для действующего кода", "code (query)", ""),
    "/api/invite/new": "Приглашение: ссылка, короткий код и QR",
    "/api/invite/check": ("Лёгкий вход: проверить код приглашения", "code", ""),
    "/api/invite/enter": ("Лёгкий вход: войти по коду приглашения", "code, name", "state; cookie"),
    "/api/invite/device": "Ссылка для входа на другое устройство",
    "/api/invite/qr": ("QR ссылки приглашения (картинка)", "", "image/svg+xml"),
    "/api/link/tg": "«Привязать Telegram»: ссылка на бота",
    "/api/login/methods": "Экран входа: какие способы входа включены",
    "/api/login/start": ("Вход кодом из бота: начать", "", "id"),
    "/api/login/verify": ("Вход кодом из бота: проверить код", "id, code", "ok; cookie"),
    "/api/login/tg": ("Вход через Telegram: POST — начать (ссылка на бота), GET — ждать подтверждения",
                     "POST: invite; GET: id (query)", "POST: id, link, app, qr, ttl; GET: state (+cookie)"),
    "/api/login/email/start": ("Вход по почте: отправить код", "email", ""),
    "/api/login/email/verify": ("Вход по почте: проверить код", "email, code", "state; cookie"),
    "/api/login/2fa": ("Второй фактор: код с почты", "id, code", "state; cookie"),
    "/api/login/passkey/options": "Вход по ключу (passkey): параметры WebAuthn",
    "/api/login/passkey/verify": ("Вход по ключу: проверить подпись", "id, credential", "state; cookie"),
    "/api/login/oidc/{provider}/{step}": ("Вход через Google или Яндекс ID: start — переход, back — возврат",
                                          "provider: google|yandex, step: start|back; code, state", "302"),
    "/api/email": "Своя почта для входа и оповещений",
    "/api/email/bind": "Привязать почту: отправить код",
    "/api/email/confirm": "Подтвердить почту кодом",
    "/api/email/remove": "Отвязать почту",
    "/api/email/options": "Почта: второй фактор и оповещения",
    "/api/devices": "Активные сеансы человека: входы, ключи входа, приложения (чужие — владелец и админ)",
    "/api/devices/counts": "Сколько сеансов у каждого человека (столбец «Сеансы» в «Пользователях»)",
    "/api/devices/end": "Завершить один сеанс",
    "/api/devices/end-others": "Завершить все сеансы, кроме этого",
    "/api/passkeys": "Свои ключи входа",
    "/api/passkeys/options": "Новый ключ входа: параметры WebAuthn",
    "/api/passkeys/add": "Сохранить новый ключ входа",
    "/api/passkeys/remove": "Удалить ключ входа",
    "/api/oidc": "Привязки Google и Яндекс ID",
    "/api/oidc/link": "Ссылка на привязку Google или Яндекс ID",
    "/api/oidc/unlink": "Отвязать Google или Яндекс ID",
    "/api/confirm/start": "Код подтверждения новой сессии браузера: отправить",
    "/api/confirm/verify": "Код подтверждения: проверить",
    "/api/confirm/check": "Подтвердили ли вход кнопкой в боте",
    "/api/help/ask": ("Помощник «? Подсказать»: ответ по карте помощи", "q, chip, ctx", ""),
    "/api/help/feedback": ("Помощник: полезен ли ответ", "id, useful, action", ""),
    "/api/help/call": "Тестировщик: «Позвать на помощь» — владельцу в бот",
    # --- запись голоса по кускам (recparts)
    "/api/rec/chunk": ("Кусок записи (~10 с) на сервер: не теряется при блокировке телефона",
                       "id, seg, seq (query); тело — звук", ""),
    "/api/rec/status": "Какие куски записи уже на сервере (после обрыва)",
    "/api/rec/finish": "«Стоп»: куски с сервера — в распознавание",
    "/api/rec/drop": "«Отменить запись»: куски удалить",
    # --- расход, воронка, платежи
    "/api/spend": "Расход по ценам API за период (spend.py)",
    "/api/overview": "Обзор: что работает и что нет, расход и лимиты, события, решения — сборщик и пульт (overview.py)",
    "/api/subscriptions": "Подписки и лимиты: доступ Claude Code, неделя подписки, сроки из реестра (subscriptions.py)",
    "/api/funnel": "Воронка продукта: вход → первый ответ → «Да» (funnel.py); арендатору — нет",
    "/api/billing/plans": "Платежи: тарифы",
    "/api/billing/invoices": "Платежи: счета",
    "/api/billing/invoice": ("Платежи: один счёт с суммами строкой", "id", ""),
    "/api/billing/plan": ("Платежи: новый тариф; `key` — повтор не дублирует",
                          "key, code, title, price, amount, currency, period", ""),
    "/api/billing/invoice/new": ("Платежи: новый счёт", "key, client, currency, lines, space, due_days", ""),
    "/api/billing/invoice/issue": ("Платежи: выставить счёт", "key, id", ""),
    "/api/billing/invoice/pay": ("Платежи: отметить оплату", "key, id, reason, ref", ""),
    "/api/billing/invoice/void": ("Платежи: аннулировать счёт", "key, id, reason", ""),
    # --- мессенджеры «как пользователь» (messengers/panel.py)
    "/api/messengers": "Мессенджеры: состояние подключений без секретов",
    "/api/messengers/consent": ("Мессенджеры: согласие «Понимаю, подключить» или отмена", "svc, accepted", ""),
    "/api/messengers/off": ("Мессенджеры: отключить", "svc", ""),
    "/api/messengers/tg/login": ("Telegram: api_id/api_hash в файл 0600, номер → код в Telegram",
                                 "svc, api_id, api_hash, phone", ""),
    "/api/messengers/tg/code": ("Telegram: код входа", "svc, code", ""),
    "/api/messengers/tg/password": ("Telegram: пароль двухэтапной проверки", "svc, password", ""),
    "/api/messengers/link": ("Signal / WhatsApp: привязка QR; у Signal и ссылка", "svc", "linked, qr, open"),
    "/api/messengers/pair": ("WhatsApp: вход по коду на этом же телефоне", "svc, phone", "code"),
    "/api/messengers/history-erase": ("Мессенджеры: стереть переписку (только с confirm)", "svc, confirm", "erased"),
    "/api/messengers/reconnect": ("WhatsApp: «Переподключить» после «440» (вход был открыт ещё где-то)", "svc",
                                 "open"),
    "/api/messengers/token": ("VK и MAX: ключ сообщества / токен бота (проверка, хранится 0600)", "svc, token", "who"),
    "/api/messengers/chats": ("Мессенджеры: чаты для «Чаты для модели»", "svc", "chats"),
    "/api/messengers/allow": ("Мессенджеры: какие чаты видит модель", "svc, chats", "allowed"),
    # --- токены для 1С и CRM (apitokens.py; пути /api/v1/… — псевдонимы, описание берётся у исходного пути)
    "/api/apitokens": "Свои токены для 1С и CRM (без значений), условия и группы прав",
    "/api/apitokens/new": ("Новый токен: показывается один раз; группы прав, «запись», срок",
                           "name, write, days, groups", ""),
    "/api/apitokens/revoke": "Отозвать свой токен",
    # --- протоколы встреч (meetings.py)
    "/api/meetings": "Протоколы встреч: список",
    "/api/meeting": "Протокол встречи: оглавление, «Что сделать», текст, ссылки на него",
    "/api/meeting/audio": ("Запись встречи (звук)", "id", "аудио"),
    "/api/meeting/card": ("Карточка-превью протокола (SVG 1200×630)", "id", "image/svg+xml"),
    "/api/meeting/share": "«Ссылка на протокол»: фокус-ссылка на один протокол, 30 дней, до 50 устройств",
    "/api/mt": "По ссылке на протокол: протокол без черновика и ссылок (id — из записи ссылки)",
    "/api/mt/audio": ("По ссылке на протокол: запись встречи", "", "аудио"),
    "/api/mt/card": ("По ссылке на протокол: карточка-превью", "", "image/svg+xml"),
    # --- уведомления
    "/api/push/key": "Уведомления на телефон: ключ VAPID",
    "/api/push/devices": "Уведомления: свои устройства",
    "/api/push/last": "Уведомления: последнее (текст по сигналу без содержимого)",
    "/api/push/subscribe": "Уведомления: подписать устройство",
    "/api/push/unsubscribe": "Уведомления: отписать устройство",
    "/api/push/test": "Уведомления: пробное",
    "/api/notify/prefs": "Куда и о чём сообщать (notifyroute.py); менять — владелец",
    # --- «Поделиться»
    "/api/files": "Обмен файлами: загрузить файл (тело) — ссылка /f/<id>, срок 7 дней; свои ссылки (токен «files»)",
    "/api/files/revoke": "Отозвать свою ссылку обмена файлами (файл на Диске остаётся)",
    "/api/share": ("«Поделиться» с iPhone: токен устройства, не кука", "Authorization, Content-Type; тело", ""),
    "/api/share/list": "«Поделились» — свои неразобранные записи",
    "/api/share/file": "Миниатюра картинки своей записи",
    "/api/share/done": "Запись разобрана: сохранили во «Входящие» или отправили",
    "/api/share/devices": "Устройства «Поделиться» (iPhone)",
    "/api/share/devices/new": "Токен «Быстрой команды» — показывается один раз",
    "/api/share/devices/revoke": "Отозвать токен устройства",
    # --- пространства (демо для тестировщиков)
    "/api/spaces": "Пространства и их бюджет",
    "/api/space/task": "Поставить задачу в пространство",
    "/api/space/connect": "Владелец подключается к окну пространства",
    "/api/space/budget/add": "«+ добавить» к бюджету пространства",
    "/api/space/sessions": "Закрытые сессии пространства и корзина",
    "/api/space/close": "Завершить сессию пространства",
    "/api/space/resume": "Продолжить закрытую сессию пространства",
    "/api/space/models": "Поставщики и модели пространства для чата: что выбрано и из чего выбрать (амбассадор)",
    "/api/space/model": "Сменить модель чата пространства: перезапуск с тем же разговором (амбассадор, владелец)",
    "/api/space/agy/login": "Окно «Вход Gemini» в пространстве: agy login от его пользователя (владелец)",
    "/api/space/codex/login": "Окно «Вход Codex» в пространстве: codex login --device-auth в его CODEX_HOME (владелец)",
    "/api/spaces/setup": "Мастер пространства: шаблоны, инструменты, поставщики и ход создания (владелец)",
    "/api/spaces/health": "Готовность пространства: что установлено, настроено и требует входа (владелец)",
    "/api/spaces/setup/plan": "Предпросмотр: что будет создано, без изменений; like — по образцу (владелец)",
    "/api/spaces/setup/start": "Создать пространство по настройкам мастера (владелец)",
    "/api/spaces/setup/retry": "Повторить шаг создания без создания заново (владелец)",
    "/api/spaces/setup/invite": "Приглашение человеку, чья карточка создана мастером (владелец)",
    "/api/spaces/setup/template": "Сохранить или удалить свой шаблон пространства (владелец)",
    "/api/spaces/backup": "Резервная копия пространства на сервере (владелец)",
    "/api/spaces/archive": "Пространство в архив: копия и корзина сервера (владелец)",
    "/api/spaces/setup/apply": "Шаблон к готовому пространству: было → станет, затем ход (владелец)",
    "/api/spaces/pause": "Пауза пространства и возобновление: доступ людей (владелец)",
    "/api/spaces/restore": "Вернуть пространство из архива (владелец)",
    "/api/people/card": "Карточка человека: доступ, модели, инструменты и что работает (владелец)",
    "/api/people/renew": "Автопродление доступа человека (владелец)",
    "/api/space/delete": "Удалить сессию пространства (в корзину)",
    "/api/space/restore": "Вернуть сессию пространства из корзины",
    "/api/space/files": "Файлы папки сессии пространства",
    "/api/space/download": ("Скачать файл из папки сессии пространства", "", "файл"),
    "/api/space/upload": ("Файл в папку сессии пространства", "тело — байты файла, X-File-Name; w (query)", "name"),
    "/api/space/mcp": "Свои интеграции пространства — без ключей",
    "/api/space/mcp/add": "Подключить интеграцию в своём пространстве",
    "/api/space/mcp/remove": "Отключить интеграцию в своём пространстве",
    # --- анкеты и предложения клиентам (0010)
    "/api/q/new": "Новая личная ссылка на анкету клиента",
    "/api/q/list": "«Анкеты клиентов»: ссылки без кодов и формы",
    "/api/q/answers": "Ответы клиента на анкету",
    "/api/q/{code}": ("Анкета по личному коду: форма (с glossary — пояснениями терминов, если есть) и черновик", "",
                      "form, draft, sent"),
    "/api/q/{code}/save": ("Анкета: сохранить черновик", "answers", "ok"),
    "/api/q/{code}/open": ("Анкета с multi: true (одна ссылка на многих): своя анкета открывшему, код — его браузеру",
                           "", "code"),
    "/api/q/{code}/stt": ("Анкета с голосом: запись ответа → текст; запись сразу удаляется", "", "text"),
    "/api/q/{code}/live": ("Анкета с голосом: WebSocket — звук PCM 16 бит 16 кГц → текст во время речи", "",
                           "ready, partial, final, error, code"),
    "/api/q/{code}/submit": ("Анкета: отправить; без privacy: true (галочка согласия с политикой ПДн) — 409 "
                             "code=privacy, docs", "answers, privacy", ""),
    "/api/offer/{code}": ("Предложение клиенту по коду: страница данных и демо-сессия", "", "session, bot"),
    "/api/offer/{code}/{act}": ("Действие на странице предложения: upload, forget, wizard, login, help, helpfb, "
                                "telegram", "act", ""),
}


PARTS = Path(__file__).with_name("api_spec.d")


def _load_parts() -> dict[str, str | tuple[str, str, str]]:
    """Описания по частям (T250): ``api_spec.d/<тема>.json`` — ``{"/api/путь": "что делает"}`` или
    ``["что делает", "вход: поля", "выход: поля"]``. Новый путь без своей docstring — отдельный файл на PR, а не
    строка в общем ``DESCR``: параллельные PR не правят одно место (как ``changelog.d``). Путь и в ``DESCR``, и в
    части — ошибка."""
    out: dict[str, str | tuple[str, str, str]] = {}
    for f in sorted(PARTS.glob("*.json")) if PARTS.is_dir() else []:
        for path, v in json.loads(f.read_text(encoding="utf-8")).items():
            if path in DESCR or path in out:
                raise ValueError(f"{f.name}: описание {path} уже есть в DESCR или другой части")
            out[path] = v if isinstance(v, str) else tuple(v)
    return out


DESCR.update(_load_parts())

# ------------------------------------------------------------------------------------------------------ сборка
GROUPS = (   # раздел документа → первые части пути (по порядку: первое совпадение)
    ("Сессии и чат", ("sessions", "activity", "ask", "hint", "history", "screen", "last", "cmds", "send", "resend",
                      "key", "select", "command", "active", "new", "folder", "rename", "title", "close", "restart",
                      "revive", "model", "effort", "route", "pin", "order", "upload", "media", "steps", "starters",
                      "starter", "scenarios", "stopped", "notify-done", "notify/level")),
    ("Голос", ("stt", "tts", "voice", "providers", "rec")),
    ("Проекты и чаты", ("projects", "project", "chat")),
    ("Команды на сервере и терминал", ("run", "commands", "term", "tty", "shell", "desktop", "links", "gate")),
    ("Задачи и брифинг", ("tasks", "brief")),
    ("Модели, ключи, расход", ("keys", "models", "model/default", "openrouter", "fallback", "balance", "cost",
                               "selftest", "setup", "login/code", "login/check", "spend", "funnel")),
    ("Платежи", ("billing",)),
    ("Интеграции, репозитории, модули", ("mcp", "repos", "modules", "module", "drafts", "calendars", "consent")),
    ("Мост к браузеру", ("bridge",)),
    ("Мессенджеры", ("messengers",)),
    ("Фокус-ссылки", ("focus",)),
    ("Люди, вход, приглашения", ("meta", "prefs", "persona", "tour", "uses", "clientlog", "feedback", "terms",
                                 "country", "logout", "people", "team", "invite", "link", "login", "email",
                                 "passkeys", "oidc", "confirm", "help")),
    ("Уведомления", ("push", "notify")),
    ("«Поделиться»", ("share",)),
    ("Пространства", ("spaces", "space")),
    ("Протоколы встреч", ("meetings", "meeting", "mt")),
    ("Анкеты и предложения клиентам", ("q", "offer")),
    ("API v1 для 1С и CRM", ("v1", "apitokens")),
)


def group(path: str) -> str:
    rest = path.removeprefix("/api/")
    for name, keys in GROUPS:
        if any(rest == k or rest.startswith(k + "/") for k in keys):
            return name
    return "Прочее"


def _split(text: str) -> list[str]:
    """«a, b» → [a, b]; фраза («тело — байты файла; w (query)») остаётся одним полем."""
    parts = [x.strip() for x in text.split(",") if x.strip()]
    return parts if all(re.fullmatch(r"[\w-]+", x) for x in parts) else [text] if text else []


def entries() -> list[dict]:
    """Опись: по строке на путь и метод — всё, из чего собираются оба документа."""
    src = SRC.read_text(encoding="utf-8")
    tree = ast.parse(src)
    free = _free(tree, _env(tree))
    out = []
    spec = scan()
    for path, r in spec.items():
        base = r.get("v1") or path
        d = DESCR.get(base) or spec.get(base, {}).get("doc", "")    # DESCR — переопределение; иначе docstring
        text, more_in, more_out = (d, "", "") if isinstance(d, str) else d
        if r.get("v1"):                                  # псевдоним: описание исходного пути + откуда права
            text = f"По токену: `{r['v1']}` — {text} (белый список `access.V1_*`, docs/API-V1.md)"
        for m in r["methods"]:
            ins, outs = _split(more_in), _split(more_out)
            ins += [x for x in r["in"] if x not in ins]
            outs += [x for x in r["out"] if x not in outs]
            out.append({"path": path, "method": m, "group": group(path), "summary": text, "in": ins, "out": outs,
                        "calls": r["calls"], **who(path, m, r, free)})
    return out


def _spread(key: str) -> str:
    """Порядок блоков описи: по хэшу ключа, а не по алфавиту — новые пути ложатся в случайные места файла, и два PR,
    добавивших пути рядом по имени, не правят одно и то же место (владелец 19.12: ноль ручных конфликтов в описи)."""
    return hashlib.sha1(key.encode()).hexdigest()


def _cell(xs: list[str]) -> str:
    return ", ".join(f"`{x}`" for x in xs).replace("|", "\\|") or "—"


def markdown() -> str:
    es = entries()
    lines = [
        "# API панели — опись путей",
        "",
        "<!-- Файл собран генератором: python -m gas_pult.api_spec. Руками не править — правьте "
        "src/gas_pult/api_spec.py (описания) или webapp.py (маршруты) и перезапустите генератор. -->",
        "",
        "Машиночитаемо — [`openapi.json`](openapi.json) (OpenAPI 3.1). Порядок блоков внутри раздела — по хэшу пути "
        "(19.12): два PR, что добавляют пути, не конфликтуют; поиск — по тексту, список по порядку и счётчики — "
        "`python -m gas_pult.api_spec --list`.",
        "",
        "Все пути — под адресом панели, ответы — JSON (кроме отмеченных). Ошибка — `{\"error\": \"…\", \"code\": …}` "
        "с кодом HTTP: 401 — нужен вход, 403 — не хватает прав (`code`: `terms`, `space`, `focus_scope`, `confirm`, "
        "`cap`, `dev`, `budget`), 404 — нет метода, 409/410 — конфликт или ссылка погасла, 429 — лимит.",
        "",
        "## Кто может",
        "",
        "Роль — по формуле `Handler.permit` и таблицам `src/gas_pult/access.py`:",
        "",
        "| Роль | Значит |",
        "|---|---|",
        "| владелец | `OWNER_ONLY` |",
        "| владелец и админ | `OWNER_ONLY` и `ADMIN_OK` |",
        "| участник и выше | POST (кроме личных настроек) и `MEMBER_ONLY`; наблюдателю — нет |",
        "| любой вошедший | чтение и личные настройки — и наблюдателю |",
        "| без входа | обрабатывается до проверки входа: свой код, токен или подпись "
        "(вход, приглашение, мост, анкета) |",
        "| только по фокус-ссылке | путь есть только в режиме фокуса (`focus_do`); обычной панели — 404 |",
        "| по токену | `/api/v1/…`: Bearer-токен из «Токены для 1С и CRM», путь — из белого списка `access.V1_*` |",
        "",
        "Метки:",
        "",
        "| Метка | Значит |",
        "|---|---|",
        *(f"| `{k}…` | {v} |" if k.endswith(":") else f"| `{k}` | {v} |" for k, v in TAGS_RU.items()),
        "",
    ]
    for name in [g for g, _ in GROUPS] + ["Прочее"]:
        rows = sorted((e for e in es if e["group"] == name), key=lambda e: _spread(e["path"] + " " + e["method"]))
        if not rows:
            continue
        lines += [f"## {name}", ""]
        for e in rows:                                  # блок на путь и метод, пустая строка между — git сливает сам
            lines += [f"### `{e['method']} {e['path']}`", "",
                      f"- Кто: {ROLE_RU[e['role']]}" + (f" · метки: {_cell(e['tags'])}" if e["tags"] else ""),
                      f"- Что делает: {e['summary'].replace('|', '/')}",
                      f"- Вход: {_cell(e['in'])} · выход: {_cell(e['out'])}", ""]
    return "\n".join(lines)


def openapi() -> dict:
    paths: dict[str, dict] = {}
    for e in entries():
        op: dict = {"summary": e["summary"], "tags": [e["group"]],
                    "operationId": (e["method"].lower() + "_" + re.sub(r"[^a-z0-9]+", "_", e["path"][5:])).strip("_"),
                    "x-access": {"role": e["role"], "tags": e["tags"]}}
        if e["role"] != "open":                    # фокус-ссылка — своя cookie, тоже сессия устройства
            op["security"] = [{"bearer": []}] if e["role"] == "token" else [{"session": []}]
        params = [{"name": x, "in": "path", "required": True, "schema": {"type": "string"}}
                  for x in re.findall(r"{(\w+)}", e["path"])]
        names = [x for x in e["in"] if re.fullmatch(r"[a-z_]+", x)]
        if e["method"] == "GET":
            params += [{"name": x, "in": "query", "schema": {"type": "string"}} for x in names]
        elif names:
            op["requestBody"] = {"content": {"application/json": {"schema": {
                "type": "object", "properties": {x: {} for x in names}}}}}
        if params:
            op["parameters"] = params
        outs = [x for x in e["out"] if re.fullmatch(r"[a-z_]+", x)]
        schema: dict = {"type": "object"}
        if outs:
            schema["properties"] = {x: {} for x in outs}
        op["responses"] = {"200": {"description": "успех", "content": {"application/json": {"schema": schema}}},
                           "default": {"$ref": "#/components/responses/Error"}}
        paths.setdefault(e["path"], {})[e["method"].lower()] = op
    return {
        "openapi": "3.1.0",
        "info": {"title": "gas-pult — API панели", "version": "1",
                 "description": "Собрано генератором python -m gas_pult.api_spec из webapp.py и access.py. "
                                "Права — x-access (роль и метки, см. docs/API.md)."},
        "components": {
            "securitySchemes": {"session": {"type": "apiKey", "in": "cookie", "name": "gp_session",
                                            "description": "Сессия браузера; в Mini App — подпись Telegram"},
                                "bearer": {"type": "http", "scheme": "bearer",
                                           "description": "Токен для 1С и CRM (/api/v1, docs/API-V1.md)"}},
            "responses": {"Error": {"description": "ошибка", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"error": {"type": "string"}, "code": {"type": "string"}}}}}}},
        },
        "paths": paths,
    }


ANCHOR = "/api/meta"            # последний блок: у остальных запятая всегда стоит, у нового последнего — не меняется


def openapi_text(spec: dict) -> str:
    """JSON описи: шапка, затем ``paths`` — блок на путь в порядке хэша, между блоками пустая строка (``_spread``);
    последним — ``ANCHOR``. Разбирается обычным ``json.loads``; git сливает добавления соседних PR без конфликтов."""
    paths = spec["paths"]
    head = json.dumps({k: v for k, v in spec.items() if k != "paths"}, ensure_ascii=False, indent=1)[:-2]
    order = sorted((p for p in paths if p != ANCHOR), key=_spread) + ([ANCHOR] if ANCHOR in paths else [])
    blocks = []
    for p in order:
        body = json.dumps(paths[p], ensure_ascii=False, indent=1).replace("\n", "\n  ")
        blocks.append(f"  {json.dumps(p, ensure_ascii=False)}: {body}")
    return head + ',\n "paths": {\n\n' + ",\n\n".join(blocks) + "\n\n }\n}\n"


def openapi_json() -> str:
    return openapi_text(openapi())


def outputs() -> dict[Path, str]:
    return {DOCS / "API.md": markdown(), DOCS / "openapi.json": openapi_json()}


def unlabeled(spec: dict | None = None) -> list[str]:
    """Адреса без метки для пространства (``access``: SPACE_OK / SPACE_EMPTY / OWNER_ONLY / SPACE_CLOSED) и адреса с
    двумя противоречащими метками. Пусто — всё размечено."""
    from gas_pult import access
    spec = spec if spec is not None else scan()
    member = set(access.SPACE_OK) | set(access.SPACE_EMPTY)
    closed = (set(access.OWNER_ONLY) - set(access.SPACE_SHARED)) | set(access.SPACE_CLOSED)
    bad = [f"{p}: нет метки для пространства (access.SPACE_OK / SPACE_EMPTY / SPACE_CLOSED)"
           for p in sorted(spec) if p not in member | closed]
    return bad + [f"{p}: и открыт участнику, и закрыт" for p in sorted(member & closed)]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--space-labels" in args:                 # проверка rules: у каждого адреса — метка для пространства
        bad = unlabeled()
        print("\n".join(bad))
        return 1 if bad else 0
    if "--list" in args:                         # читаемый список: по разделам и алфавиту, со счётчиками
        es = entries()
        print(f"Путей: {len({e['path'] for e in es})}, пар «путь + метод»: {len(es)}")
        for e in sorted(es, key=lambda e: (e["group"], e["path"], e["method"])):
            print(f"{e['group']:<28} {e['method']:<5} {e['path']:<45} {e['summary'][:70]}")
        return 0
    check = "--check" in args
    stale = []
    for path, text in outputs().items():
        if path.exists() and path.read_text(encoding="utf-8") == text:
            continue
        stale.append(path.name)
        if not check:
            path.write_text(text, encoding="utf-8")
    if stale:
        print(("устарели: " if check else "обновлены: ") + ", ".join(stale))
    return 1 if check and stale else 0


if __name__ == "__main__":                       # python -m gas_pult.api_spec — обновить docs/API.md и openapi.json
    raise SystemExit(main())
