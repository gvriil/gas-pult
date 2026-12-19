"""Режимы чата и память (GAS-122, §10; владелец 18.12): обычный, временный, «только контекст проекта», изолированный.

Режим — свойство **чата** (запись в ``projects.json``: поле ``mode`` у ``sessions[sid]``; переходит на новую сессию при
смене поставщика вместе с ``lead``). Исполняет его запуск окна Claude Code — не подсказка модели. Рычаги проверены
19.12 на Claude Code (документы code.claude.com/docs/en/env-vars, прогоны ``claude -p``):

- ``CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`` — автопамять не читается и не пишется; ``CLAUDE.md`` проекта остаются;
- ``CLAUDE_CODE_DISABLE_CLAUDE_MDS=1`` — никакие ``CLAUDE.md`` (пользователя и проекта) в контекст не попадают;
- ``--strict-mcp-config`` с пустым набором (``chatmcp.NONE``) — ни одной интеграции.

Режимы: ``normal`` — как всегда; ``temporary`` — память не читается и не пишется; ``project_only`` — ещё и без
интеграций: только файлы и инструкции проекта; ``isolated`` — ещё и без ``CLAUDE.md``: только файлы папки и то, что
написано в самом чате. «Выключить память» ничего не стирает — перестаёт читать и писать. Только Claude Code; у Pi,
OpenCode, Hermes пульт не отдаёт автопамять (``agent_memory``), остальное — свои настройки агента. Только стандартная
библиотека."""

from __future__ import annotations

NORMAL, TEMPORARY, PROJECT_ONLY, ISOLATED = "normal", "temporary", "project_only", "isolated"
TEXT_ONLY = "text_only"        # «Только текст» (GAS-122 PR3d): инструменты выключены — жёсткий повтор без действий
MODES = (NORMAL, TEMPORARY, PROJECT_ONLY, ISOLATED, TEXT_ONLY)
LABEL = {NORMAL: "Обычный", TEMPORARY: "Временный", PROJECT_ONLY: "Только контекст проекта",
         ISOLATED: "Изолированный", TEXT_ONLY: "Только текст"}
ABOUT = {
    NORMAL: "Чат помнит и использует память и подключения, как обычно.",
    TEMPORARY: "Память не читается и не пишется: чат ничего не запомнит и не возьмёт из прежнего. Подключения — те же.",
    PROJECT_ONLY: "Только файлы и инструкции проекта: без памяти и без подключений (почта, календарь, поиск).",
    ISOLATED: "Только файлы папки и этот разговор: без памяти, без инструкций и без подключений.",
    TEXT_ONLY: "Агент отвечает только текстом: читает и ищет, но не запускает команды, не правит файлы и ничего не "
               "отправляет; подключений нет. Память — как обычно.",
}
# Инструменты, которых в режиме «Только текст» у агента нет (``--disallowedTools``): всё, что меняет файлы или мир.
# Чтение (Read, Grep, Glob, WebSearch, WebFetch) остаётся; подключения выключены целиком (пустой набор MCP).
DENY = ("Bash", "PowerShell", "Write", "Edit", "MultiEdit", "NotebookEdit", "Task")
MEMORY_OFF = "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1"
MDS_OFF = "CLAUDE_CODE_DISABLE_CLAUDE_MDS=1"


# Агенты, у которых пульт режим исполнить не может. Antigravity (agy): у него есть память и ``GEMINI.md``/``AGENTS.md``,
# но выключателя в документации и в ``agy --help`` нет (проверено 19.12), а «ввести режим словами» — подделка. Поэтому
# говорим прямо и ничего не включаем молча. Когда рычаг появится — снять имя отсюда и добавить тесты.
NO_MODES = frozenset({"pi", "opencode", "hermes", "codex", "antigravity"})
UNSUPPORTED = "этот агент не поддерживает режим чата — выберите Claude"


def supported(profile) -> bool:
    """Исполняет ли пульт режимы у этого поставщика/агента (всё, что идёт через Claude Code — да)."""
    return str(profile or "").strip().lower() not in NO_MODES


def require(profile, mode) -> str:
    """Режим для запуска у ``profile``: не «обычный» у агента без режимов — отказ (не молчаливое игнорирование)."""
    m = clean(mode)
    if m != NORMAL and not supported(profile):
        raise ValueError(UNSUPPORTED)
    return m


def options(profile="") -> dict:
    """Для выбора в интерфейсе: режимы, подписи и поддерживает ли их этот агент."""
    return {"modes": [{"id": m, "label": LABEL[m], "about": ABOUT[m]} for m in MODES],
            "supported": supported(profile), "note": "" if supported(profile) else UNSUPPORTED}


def clean(mode) -> str:
    """Известный режим или ``normal``; пустое — как «не задан»."""
    m = str(mode or "").strip().lower()
    return m if m in MODES else NORMAL


def check(mode) -> str:
    """Режим из запроса: неизвестный — ошибка (400), а не молчаливый «обычный»."""
    m = str(mode or "").strip().lower()
    if m not in MODES:
        raise ValueError("такого режима чата нет: " + ", ".join(MODES))
    return m


def env(mode) -> str:
    """Переменные окружения для запуска окна — строкой перед командой («A=1 B=1 »); обычный режим — пусто."""
    m = clean(mode)
    if m in (NORMAL, TEXT_ONLY):                 # «Только текст» — про инструменты, память как обычно
        return ""
    return MEMORY_OFF + " " + (MDS_OFF + " " if m == ISOLATED else "")


def no_integrations(mode) -> bool:
    """Режим без подключений: ``chatmcp.NONE`` (``--strict-mcp-config`` с пустым набором)."""
    return clean(mode) in (PROJECT_ONLY, ISOLATED, TEXT_ONLY)


def denied_tools(mode) -> tuple[str, ...]:
    """Инструменты, выключенные режимом (``--disallowedTools``); обычно — никаких."""
    return DENY if clean(mode) == TEXT_ONLY else ()


def memory_off(mode) -> bool:
    """Память (автопамять и добавка ``agent_memory``) не читается и не пишется."""
    return clean(mode) not in (NORMAL, TEXT_ONLY)


def of_data(sid: str) -> str:
    """Режим чата ``sid`` из ``projects.json`` данных пульта — для запуска окон пространств (``tenants``): у них нет
    ``Panel`` под рукой, а режим один на все пути (0015)."""
    if not sid:
        return NORMAL
    try:
        from gas_pult import config, projects
        return of(projects.Store(config.data_dir() / projects.FILE, "").read(), sid)
    except (OSError, ValueError, KeyError):
        return NORMAL


def space_flags(mode) -> str:
    """Добавка к команде окна пространства: режим без подключений — пустой набор MCP одним флагом (файл не нужен);
    выключенные инструменты — одним ``--disallowedTools``."""
    out = " --strict-mcp-config --mcp-config '{\"mcpServers\":{}}'" if no_integrations(mode) else ""
    return out + (f" --disallowedTools '{' '.join(d)}'" if (d := denied_tools(mode)) else "")


def of(chats: dict, sid: str) -> str:
    """Режим чата по ``projects.json`` (``{"sessions": {sid: {mode}}}``); нет записи — обычный."""
    rec = ((chats or {}).get("sessions") or {}).get(str(sid or "")) or {}
    return clean(rec.get("mode"))
