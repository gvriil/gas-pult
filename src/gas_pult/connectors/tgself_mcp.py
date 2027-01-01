"""Telegram владельца (свой аккаунт, Telethon/MTProto) как коннектор пульта: чтение чатов и сообщений; отправка —
только черновиком и после «Да» человека в панели.

Зачем отдельно от `tgbiz_mcp.py`: тот — рабочий бот (Bot API), а это **аккаунт владельца** (`@gvrilius`), которым
уже пользуются скрипты `portfolio-hq/tools/telegram/`. Здесь тот же вход, но как MCP-инструмент для всех оболочек.

Вход и настройки — вне репозитория: `~/.config/gastech-telegram/` (`GAS_TG_CONFIG_DIR`):
- `config/config.yaml` — `telegram.api_id`, `telegram.api_hash` (ключи не копируются в конфиг оболочки);
- `data/telegram_session.session` — готовая сессия Telethon; заново логиниться не нужно (и не надо).
Клиент Telethon берётся из окружения: сервер запускают `python` из venv Telethon (см. `servers.json`).

Чтение отметку «прочитано» **не ставит**: `iter_dialogs` / `iter_messages` не отмечают сообщения прочитанными.
Запись: `tg_propose_send` — черновик в пульте, после «Да» человека его отправляет панель; `tg_apply` — то же из чата,
только после «Да» и при `GAS_TGSELF_WRITE=1`.
Удаление, пересылка, вступление в чаты, массовые рассылки — не реализованы.

Одна сессия на машине: Telethon не любит два процесса на одном файле сессии, поэтому каждый вызов берёт
блокировку `flock` на `data/telegram_session.session.lock`;
занята — вызов ждёт своей очереди (до 60 с), затем понятная ошибка «сессия занята», без порчи файла.
Отправку после «Да» выполняет панель (``apply_by_panel``). В её окружении Telethon нет, поэтому она запускает этот же
файл Python-ом входа: ``tgself_mcp.py --apply <id черновика>``.
Контракт — docs/CONNECTORS.md, описание — docs/connectors/telegram-owner.md.
"""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import quote

if __package__:
    from . import _core
else:                                                  # запуск файлом: python3 tgself_mcp.py
    import _core

SVC = "tgself"
TIMEOUT = 40
LOCK_WAIT = 60.0                                       # сколько ждать своей очереди к сессии, с (GAS_TG_LOCK_WAIT)
APPLY_WAIT = LOCK_WAIT + 3 * TIMEOUT                   # панель ждёт отправку: очередь + подключение + запрос, с
MAX_LIMIT = 100
MAX_TEXT = 4000                                        # длинный текст сообщения — режем, чтобы ответ не распухал
_CHAT = re.compile(r"^-?\d{1,20}$")


def base() -> Path:
    return Path(os.environ.get("GAS_TG_CONFIG_DIR") or Path.home() / ".config/gastech-telegram")


def config_file() -> Path:
    return base() / "config" / "config.yaml"


def session_file() -> Path:
    return Path(os.environ.get("GAS_TG_SESSION") or base() / "data" / "telegram_session")


def lock_file() -> Path:
    f = session_file()
    return f.parent / (f.name + ".session.lock")


def _api() -> dict:
    """`api_id` и `api_hash` из config.yaml. Ключи наружу не отдаются (только для подключения к Telegram)."""
    try:
        raw = config_file().read_text(encoding="utf-8")
    except OSError:
        raise _core.ToolError("нет файла настроек Telegram владельца (config.yaml) — вход не настроен") from None
    data: dict = {}                                    # без внешних пакетов: из блока telegram нужны два ключа
    for line in raw.splitlines():
        m = re.match(r"\s*(api_id|api_hash)\s*:\s*['\"]?([^'\"#\s]+)", line)
        if m:
            data[m.group(1)] = m.group(2)
    if not data.get("api_id") or not data.get("api_hash"):
        raise _core.ToolError("в config.yaml нет telegram.api_id и api_hash — вход Telegram владельца не настроен")
    return data


@contextmanager
def _session_lock(wait: float | None = None):
    """Одна сессия на машине: скрипты portfolio-hq и этот сервер ждут друг друга по одному файлу блокировки; не
    дождались — понятная ошибка, файл сессии не трогаем."""
    if wait is None:
        wait = float(os.environ.get("GAS_TG_LOCK_WAIT") or LOCK_WAIT)
    lock_file().parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_file(), os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.monotonic() + wait
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise _core.ToolError("сессия Telegram занята — повторите через пару секунд") from None
                time.sleep(0.2)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


@contextmanager
def _client_sync():
    """Создать клиента Telethon под блокировкой сессии (подключение — в ``_run``). Блокировка держится весь вызов."""
    _api()
    sess = session_file()
    if not sess.with_name(sess.name + ".session").exists():
        raise _core.ToolError("нет файла сессии Telegram владельца — вход не выполнен (нужен вход скриптом "
                              "portfolio-hq/tools/telegram)")
    with _session_lock():
        try:
            from telethon import TelegramClient
        except ImportError:
            raise _core.ToolError("Telethon не установлен: запускайте сервер python из venv Telethon "
                                  "(~/.config/gastech-telegram/venv)") from None
        api = _api()
        old = os.umask(0o077)                          # файл сессии — 0600 с рождения
        try:
            yield TelegramClient(str(sess), int(api["api_id"]), str(api["api_hash"]),
                                 device_model="gas-pult", app_version="gas-pult",
                                 timeout=TIMEOUT, connection_retries=2)
        finally:
            os.umask(old)


def _short(e) -> str:
    return " ".join(str(e).split())[:200]


def _run(coro_func, *args, **kw):
    """Выполнить асинхронную работу клиента: подключиться, сделать, отключиться — в одном цикле событий."""
    import asyncio

    async def go():
        with _client_sync() as client:
            await client.connect()
            try:
                if not await client.is_user_authorized():
                    raise _core.ToolError("сессия Telegram не авторизована — нужен вход "
                                          "(скрипт portfolio-hq/tools/telegram)")
                return await coro_func(client, *args, **kw)
            finally:
                try:
                    await client.disconnect()
                except Exception:
                    pass

    try:
        return asyncio.run(go())
    except _core.ToolError:
        raise
    except Exception as e:
        raise _core.ToolError(f"Telegram: {type(e).__name__}: {_short(e)}") from None


def _chat_ref(chat: str):
    return int(chat) if _CHAT.match(str(chat or "").strip()) else str(chat or "").strip()


def known_name(chat) -> str:
    """Имя чата по id или @имени — из кэша самой сессии Telethon (таблица ``entities``): без сети и без блокировки,
    файл только читаем. Имени там нет или файл занят — «»: человек увидит id, как раньше."""
    ref, f = _chat_ref(chat), session_file()
    by_id = isinstance(ref, int)
    try:
        with closing(sqlite3.connect(f"file:{quote(str(f))}.session?mode=ro", uri=True, timeout=1)) as db:
            row = db.execute(f"SELECT name FROM entities WHERE {'id' if by_id else 'username'} = ?",
                             (ref if by_id else ref.lstrip("@").lower(),)).fetchone()
    except sqlite3.Error:
        return ""
    return " ".join(str(row[0] or "").split())[:100] if row else ""


def _who(entity) -> str:
    name = " ".join(x for x in (getattr(entity, "first_name", "") or "", getattr(entity, "last_name", "") or "") if x)
    return name or getattr(entity, "title", "") or getattr(entity, "username", "") or ""


# ---------- чтение ----------
def _status() -> dict:
    """tg_status — авторизована ли сессия и под кем (номер маскируется). Для проверки здоровья шлюза."""
    async def work(client):
        me = await client.get_me()
        phone = getattr(me, "phone", "") or ""
        return {"authorized": True, "account": _who(me) or "аккаунт владельца",
                "phone": (("*" * max(0, len(phone) - 4)) + phone[-4:]) if phone else ""}
    try:
        return _run(work)
    except _core.ToolError as e:
        try:
            keys = [str(v) for v in _api().values()]
        except _core.ToolError:
            keys = []
        return {"authorized": False, "reason": _core.hide(str(e), *keys)}


def _list_dialogs(limit: int = 40, unread_only: bool = False) -> dict:
    """tg_list_dialogs — диалоги: имя, id, тип, непрочитанные, дата. Ничего не отмечает прочитанным."""
    n = max(1, min(int(limit or 40), MAX_LIMIT))

    async def work(client):
        out = []
        async for d in client.iter_dialogs(limit=None if unread_only else n):
            if unread_only and not d.unread_count:
                continue
            kind = "user" if d.is_user else "group" if d.is_group else "channel"
            ts = d.date.timestamp() if d.date else 0
            out.append({"id": str(d.id), "name": d.name or "", "kind": kind, "unread": int(d.unread_count or 0),
                        "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else ""})
            if unread_only and len(out) >= n:
                break
        return {"count": len(out), "dialogs": out}
    return _run(work)


def _get_messages(chat: str, limit: int = 30, before_id: int | None = None) -> dict:
    """tg_get_messages — последние сообщения чата: id, дата, кто, текст (обрезан). Прочитанным не отмечает."""
    n = max(1, min(int(limit or 30), MAX_LIMIT))
    ref = _chat_ref(chat)
    if ref == "":
        raise _core.ToolError("укажите чат: id (число) или имя пользователя (@username)")

    async def work(client):
        out = []
        async for m in client.iter_messages(ref, limit=n, max_id=int(before_id) if before_id else 0):
            s = getattr(m, "sender", None)
            out.append({"id": m.id, "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(m.date.timestamp()))
                        if m.date else "", "out": bool(m.out), "from": _who(s) if s else "",
                        "text": (m.text or "")[:MAX_TEXT], "file": bool(m.file)})
        out.reverse()
        return {"chat": str(chat), "count": len(out), "messages": out}
    return _run(work)


def _search(chat: str, query: str, limit: int = 20) -> dict:
    """tg_search — поиск сообщений в чате по подстроке (серверный поиск Telegram). Прочитанным не отмечает."""
    q = str(query or "").strip()
    if not q:
        raise _core.ToolError("пустой запрос поиска")
    n = max(1, min(int(limit or 20), MAX_LIMIT))

    async def work(client):
        out = []
        async for m in client.iter_messages(_chat_ref(chat), limit=n, search=q):
            out.append({"id": m.id, "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(m.date.timestamp()))
                        if m.date else "", "out": bool(m.out), "text": (m.text or "")[:MAX_TEXT]})
        return {"chat": str(chat), "query": q, "count": len(out), "messages": out}
    return _run(work)


def _download_file(chat: str, message_id: int) -> dict:
    """tg_download_file — скачать вложение сообщения в папку входящих пульта; путь возвращается.
    Ничего не отправляет."""
    dest = Path(os.environ.get("GAS_TG_DOWNLOAD_DIR") or (Path.home() / "drive" / "gas-pult" / "Входящие"))
    dest.mkdir(parents=True, exist_ok=True)

    async def work(client):
        msg = await client.get_messages(_chat_ref(chat), ids=int(message_id))
        if msg is None:
            raise _core.ToolError("сообщение не найдено")
        if not msg.file:
            raise _core.ToolError("в этом сообщении нет файла")
        path = await client.download_media(msg, file=str(dest) + os.sep)
        return {"saved": str(path), "name": Path(path).name, "size": msg.file.size if msg.file else 0}
    return _run(work)


# ---------- запись: черновик → «Да» человека → отправка ----------
def _propose_send(chat: str, text: str, reply_to: int | None = None) -> dict:
    """tg_propose_send — черновик сообщения. Само НЕ отправляет: после «Да» человека в пульте отправит панель."""
    body = str(text or "")
    if not body.strip():
        raise _core.ToolError("пустой текст сообщения")
    if len(body) > MAX_TEXT:
        raise _core.ToolError(f"текст длиннее {MAX_TEXT} знаков — сократите")
    ref = _chat_ref(chat)
    if ref == "":
        raise _core.ToolError("укажите чат: id (число) или имя пользователя (@username)")
    name = known_name(chat)                            # человек подтверждает, кому уйдёт, — имя, а не номер
    who = (name if isinstance(ref, int) else f"{name} ({ref})") if name else str(chat)
    summary = f"Telegram → {who}: {body.strip()[:80]}"
    return _core.propose(SVC, "send", {"chat": str(ref), "text": body,
                                       **({"reply_to": int(reply_to)} if reply_to else {})}, summary)


def _apply(pid: str, need_flag: bool = True) -> dict:
    """tg_apply — отправить подтверждённый черновик. Без «Да» человека и без GAS_TGSELF_WRITE=1 — ошибка;
    ``need_flag=False`` — исполняет сама панель после «Да» (inbox.run_own), флаг — выключатель для агента."""
    rec = _core.take_confirmed(SVC, pid, need_flag=need_flag)
    if rec.get("action") != "send":
        raise _core.ToolError("неизвестное действие черновика")
    p = rec["params"]
    from asyncio import CancelledError

    async def work(client):
        reply = int(p["reply_to"]) if p.get("reply_to") else None
        try:
            sent = await client.send_message(_chat_ref(p["chat"]), str(p["text"]), reply_to=reply)
        except (OSError, CancelledError) as e:       # связь оборвалась на самой отправке: ушло или нет — не знаем
            raise _core.ToolError(f"связь с Telegram оборвалась во время отправки ({type(e).__name__}), итог "
                                  "НЕИЗВЕСТНО — проверьте чат") from None
        mid = getattr(sent, "id", None)
        if not mid:                                  # без id сообщения «отправлено» не пишем
            raise _core.ToolError("Telegram не вернул id сообщения: итог НЕИЗВЕСТНО — проверьте чат")
        return {"done": rec["summary"], "status": "принято Telegram", "message_id": mid,
                "note": "сообщение отправлено от аккаунта владельца; доказательство — id сообщения в чате"}
    return _run(work)


def _telethon_here() -> bool:
    try:
        return importlib.util.find_spec("telethon") is not None
    except ValueError:                                 # модуль подставлен без spec (тесты)
        return True


def apply_by_panel(pid: str, spare: str = "") -> dict:
    """Отправить после «Да» — кодом панели (inbox.run_own). Панель живёт без внешних пакетов, Telethon у неё нет: тот же
    ``_apply`` исполняет Python входа агентов (``<папка входа>/venv``, нет его — ``spare``) отдельным процессом. «Да»
    он проверяет сам у панели (отпечаток, одноразово). В командной строке — только id, без текста и получателя."""
    if _telethon_here():
        return _apply(pid, need_flag=False)
    own = base() / "venv" / "bin" / "python"
    py = str(own) if own.is_file() else spare
    if not py:
        raise _core.ToolError("не отправлено: на сервере нет Python с Telethon (~/.config/gastech-telegram/venv)")
    try:
        p = subprocess.run([py, str(Path(__file__).resolve()), "--apply", str(pid)], stdin=subprocess.DEVNULL,
                           capture_output=True, encoding="utf-8", errors="replace", timeout=APPLY_WAIT)
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except (subprocess.TimeoutExpired, OSError, IndexError, ValueError):   # ответа нет: взят ли черновик в работу?
        taken = (_core._dir(SVC) / f"{pid}.run").exists()
        raise _core.ToolError("отправка прервалась, итог НЕИЗВЕСТНО — проверьте чат" if taken
                              else "не отправлено: программа отправки не запустилась") from None
    if "result" not in out:
        raise _core.ToolError(str(out.get("error") or "ошибка без текста"))
    return out["result"]


def _apply_cli(pid: str) -> int:
    """Дочерний процесс ``apply_by_panel``: итог — одной строкой JSON (ASCII — не зависит от языка системы)."""
    try:
        out = {"result": _apply(pid, need_flag=False)}
    except Exception as e:
        out = {"error": str(e) or type(e).__name__}
    print(json.dumps(out))
    return 0


# ---------- обёртки MCP: аргументы приходят одним словарём ----------
def status(a: dict) -> dict:
    return _status()


def list_dialogs(a: dict) -> dict:
    return _list_dialogs(int(a.get("limit") or 40), bool(a.get("unread_only")))


def get_messages(a: dict) -> dict:
    return _get_messages(str(a.get("chat") or ""), int(a.get("limit") or 30), a.get("before_id"))


def search(a: dict) -> dict:
    return _search(str(a.get("chat") or ""), str(a.get("query") or ""), int(a.get("limit") or 20))


def download_file(a: dict) -> dict:
    if not a.get("message_id"):
        raise _core.ToolError("укажите message_id")
    return _download_file(str(a.get("chat") or ""), int(a["message_id"]))


def propose_send(a: dict) -> dict:
    return _propose_send(str(a.get("chat") or ""), str(a.get("text") or ""), a.get("reply_to"))


def apply(a: dict) -> dict:
    pid = str(a.get("id") or "")
    if not pid:
        raise _core.ToolError("укажите id черновика")
    return _apply(pid)


# ---------- MCP ----------
_CHAT_ARG = {"chat": {"type": "string", "description": "id чата (число) или @username / имя пользователя"}}
SERVER = {
    "name": "gas-pult-tg-owner",
    "instructions": "Telegram владельца (свой аккаунт): список диалогов, сообщения, поиск, скачивание файлов — только "
                    "чтение, отметку «прочитано» не ставит. Отправка — только черновиком в пульте и после «Да» "
                    "человека. Удаление, пересылка, вступление в чаты и рассылки — не поддерживаются.",
    "keys": lambda: [str(v) for v in _api().values()],
    "tools": [
        {"name": "tg_status", "description": "Авторизована ли сессия Telegram владельца и под кем (номер маскируется). "
                                             "Ничего не меняет.",
         "inputSchema": {"type": "object", "properties": {}}, "fn": status},
        {"name": "tg_list_dialogs",
         "description": "Диалоги (чаты, группы, каналы): имя, id, тип, непрочитанные, дата. Ничего не отмечает "
                        "прочитанным. unread_only — только с непрочитанными.",
         "inputSchema": {"type": "object", "properties": {
             "limit": {"type": "integer", "default": 40, "maximum": MAX_LIMIT},
             "unread_only": {"type": "boolean", "default": False}}}, "fn": list_dialogs},
        {"name": "tg_get_messages",
         "description": "Последние сообщения чата: id, дата, кто, текст (обрезка), есть ли файл. Прочитанным не "
                        "отмечает. before_id — только сообщения старше этого id.",
         "inputSchema": {"type": "object", "properties": {
             **_CHAT_ARG, "limit": {"type": "integer", "default": 30, "maximum": MAX_LIMIT},
             "before_id": {"type": "integer"}}, "required": ["chat"]}, "fn": get_messages},
        {"name": "tg_search",
         "description": "Поиск сообщений в чате по подстроке (серверный поиск Telegram). Прочитанным не отмечает.",
         "inputSchema": {"type": "object", "properties": {
             **_CHAT_ARG, "query": {"type": "string"},
             "limit": {"type": "integer", "default": 20, "maximum": MAX_LIMIT}},
             "required": ["chat", "query"]}, "fn": search},
        {"name": "tg_download_file",
         "description": "Скачать вложение сообщения в папку входящих пульта и вернуть путь. Ничего не отправляет.",
         "inputSchema": {"type": "object", "properties": {
             **_CHAT_ARG, "message_id": {"type": "integer"}}, "required": ["chat", "message_id"]}, "fn": download_file},
        {"name": "tg_propose_send",
         "description": "Черновик сообщения в Telegram. Само НЕ отправляет: человек видит текст в пульте, после его "
                        "«Да» пульт отправит сам — в чате второй раз не спрашивать. reply_to — id сообщения, на "
                        "которое отвечаем.",
         "inputSchema": {"type": "object", "properties": {
             **_CHAT_ARG, "text": {"type": "string", "description": "текст сообщения"},
             "reply_to": {"type": "integer"}}, "required": ["chat", "text"]}, "fn": propose_send},
        {"name": "tg_apply",
         "description": "Отправить черновик, подтверждённый человеком. Без подтверждения и без GAS_TGSELF_WRITE=1 — "
                        "ошибка, ничего не уходит.",
         "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}, "fn": apply}],
}

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--apply":
        sys.exit(_apply_cli(sys.argv[2]))
    sys.exit(_core.main(SERVER, SVC))
