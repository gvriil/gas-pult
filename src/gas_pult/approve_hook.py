"""Хук Antigravity ``PreToolUse``: безопасное — без вопроса, остальное — обычная проверка программы.

``agy`` зовёт хук перед каждым действием — и своим, и субагентов: на входе JSON с точной командой, на выходе решение
(antigravity.google/docs/hooks). ``auto_approve`` — «разрешить там, где иначе был бы вопрос»; явные правила человека
(``/permissions``) важнее. Пустой ответ — проверка как без хука: программа спросит, пульт покажет карточку. Хук упал,
завис или не разобрал вход — тоже пустой ответ: лишнего он не откроет.

Зачем, если у ``agy`` есть свой режим ``auto``: ему нужна песочница, а Ubuntu её запрещает, пока владелец не разрешит
(``agy_journal.auto_mode``). Без неё программа спрашивает о каждой команде, даже ``git log``. Хук закрывает чтение,
поиск, статусы и проверки (``safecmd``) и справочные инструменты подключений; в режиме ``auto`` он остаётся ради
подключений — о них программа спрашивает и там.

Действует только в окнах, которыми управляет владелец: пульт запускает их с ``GAS_PULT_AUTO=<папка данных>``. В других
(гость по ссылке, участник, ``agy`` из терминала) переменной нет, и хук молчит. Что разрешено — строкой в
``<папка данных>/approvals.jsonl``.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

from gas_pult import safecmd

ENV, ROOTS, ONLY = "GAS_PULT_AUTO", "GAS_PULT_ROOTS", "GAS_PULT_ONLY"
LOG, LOG_MAX = "approvals.jsonl", 2_000_000
NAME = "gas-pult"                       # имя записи в hooks.json: свою узнаём по нему, чужие не трогаем
# Подключения, где «прочитать» ничего не раскрывает: справочники, поиск, свой GitHub и Linear.
MCP_READ = {
    "context7": r".+",
    "searxng": r"web_search",
    "rag-memory": r"rag_(?:search|stats)",
    "github": r"(?:get|list|search)_\w+|\w+_read",
    "linear": r"(?:get|list|search)_\w+",
    "cdek": r"cdek_(?:calc|get_order|list_\w+)",
}

# Личные подключения владельца — тоже без вопроса (владелец 24.12: «простые вопросы, такие как подключиться к почте, он
# не должен задавать… под капотом, автоматически»). Только его окна, не окно тестового профиля (``only``). Отправку это
# не открывает: ``*_propose_*`` и ``*_draft`` — черновик, а ``*_apply`` сам сервер выполнит лишь после «Да» человека в
# пульте (``connectors/_core.take_confirmed``). Вопрос остаётся: удаление, слияние, доступы, нажатия в браузере, запись
# в GitHub и Notion; Диск и события календаря — данные Google (решает человек).
MCP_OWNER = {
    "mail": r"mail_(?:list_\w+|get_\w+|propose_\w+|apply)",
    "tg-owner": r"tg_(?:status|list_\w+|get_\w+|search|download_file|propose_send|apply)",
    "tgbiz": r"tgbiz_(?:list_\w+|get_\w+|propose_\w+|apply)",
    "msg-telegram": r"telegram_(?:chats|read|draft|apply)",
    "msg-whatsapp": r"whatsapp_(?:chats|read|draft|apply)",
    "msg-signal": r"signal_(?:chats|read|draft|apply)",
    "msg-maxweb": r"maxweb_(?:chats|read|draft|apply)",
    "calendar": r"calendar_(?:list_calendars|propose_event|apply)",
    "linear": r"save_(?:issue|comment)",
    "notion-api": r"API-(?:get|retrieve|query|list)-[\w-]+|API-post-search",
    "playwright": r"browser_(?:navigate|navigate_back|snapshot|take_screenshot|tabs|find|wait_for|hover|resize)",
}


def launch_env(data: Path, roots=(), only: bool = False) -> str:
    """Переменные перед командой окна владельца: хук работает и знает, где журнал и проекты. ``only`` — окно тестового
    профиля: без вопроса — только внутри его папки."""
    env = f"{ENV}={shlex.quote(str(data))}" + (f" {ONLY}=1" if only else "")
    return env + (f" {ROOTS}={shlex.quote(os.pathsep.join(map(str, roots)))}" if roots else "")


def mcp_read(server: str, tool: str, only: bool = False) -> bool:
    """Инструмент подключения — без вопроса? ``only`` — окно тестового профиля: личных подключений владельца нет."""
    rules = [MCP_READ] if only else [MCP_READ, MCP_OWNER]
    return any(re.fullmatch(r[server.strip()], tool.strip()) for r in rules if server.strip() in r)


def decide(call: dict, folder: str, roots=(), only: bool = False) -> str:
    """Что разрешить без вопроса — словами для журнала; «» — решает программа."""
    name, args = str(call.get("name") or ""), call.get("args") if isinstance(call.get("args"), dict) else {}
    if name == "run_command":
        cmd = str(args.get("CommandLine") or "").strip()
        return safecmd.public_text(cmd)[:300] if folder and safecmd.safe(cmd, folder, roots, only) else ""
    if name == "call_mcp_tool":
        server, tool = str(args.get("ServerName") or ""), str(args.get("ToolName") or "")
        return f"{server}/{tool}" if mcp_read(server, tool, only) else ""
    for server in {**MCP_READ, **MCP_OWNER}:                    # загруженное сразу: mcp_<сервер>_<инструмент>
        head = f"mcp_{server}_"
        if name.startswith(head) and mcp_read(server, name[len(head):], only):
            return f"{server}/{name[len(head):]}"
    return ""


def note(data: Path, d: dict, what: str):
    """Строка журнала: когда, в каком разговоре, что. Файл — только владельцу; вырос — начинаем новый, прежний рядом."""
    f = data / LOG
    try:
        if f.exists() and f.stat().st_size > LOG_MAX:
            os.replace(f, f.with_suffix(".old.jsonl"))
        conv, root = str(d.get("conversationId") or ""), str(d.get("rootConversationId") or "")
        row = {"ts": round(time.time(), 1), "agent": "antigravity", "conv": root or conv,
               "sub": bool(root and root != conv), "tool": str((d.get("toolCall") or {}).get("name") or ""),
               "what": what}
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass                                                    # журнал не мешает работе агента


def answer(raw: str, env=None) -> dict:
    env = os.environ if env is None else env
    data = env.get(ENV) or ""
    if not data:
        return {}
    try:
        d = json.loads(raw)
        folder = str(d.get("cwd") or next(iter(d.get("workspacePaths") or []), ""))
        what = decide(d.get("toolCall") or {}, folder, [r for r in (env.get(ROOTS) or "").split(os.pathsep) if r],
                      bool(env.get(ONLY)))
    except (ValueError, TypeError, AttributeError):
        return {}
    if not what:
        return {}
    note(Path(data), d, what)
    return {"decision": "auto_approve", "reason": "Пульт: безопасное действие"}


def entry(python: str = "", src: str = "") -> dict:
    """Запись для ``hooks.json``. Окну без ``GAS_PULT_AUTO`` отвечает сама оболочка, Python не запускается."""
    src = src or str(Path(__file__).resolve().parents[1])
    run = f"exec env PYTHONPATH={shlex.quote(src)} {shlex.quote(python or sys.executable)} -m gas_pult.approve_hook"
    return {"PreToolUse": [{"matcher": "run_command|call_mcp_tool|mcp_.*", "hooks": [
        {"type": "command", "command": f'[ -n "${ENV}" ] || {{ echo "{{}}"; exit 0; }}; {run}', "timeout": 10}]}]}


def main() -> int:
    print(json.dumps(answer(sys.stdin.read()), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
