"""Google Antigravity CLI (``agy``) в пульте: журнал, вход, модели, квота, признаки сбоев, интеграции.

Antigravity — исполнитель задач, а не поставщик API моделей: ``agy`` — программа-агент (как Codex или Pi) в окне tmux.
Условия Google для личных аккаунтов (https://antigravity.google/terms, §5): запросы и ответы идут на улучшение моделей,
их могут читать сотрудники. Поэтому по правилу владельца («Данные Google — только моделям, которые на них не учатся»)
агенту — **только открытые данные (PUBLIC)**: MCP Диска, почты и календаря в ``agy`` не переносятся никогда
(``mcp_plan``), панель показывает пометку (``DATA_NOTE``). Единственное исключение — переключатель владельца «полный
доступ» (решение владельца 08.12, ``agy_full``): по умолчанию выключен, включает только владелец и только после
подтверждения (``FULL_CONFIRM``); тогда его окнам переносятся все серверы MCP, включая Google, но не секреты и не
серверы, которым нужен вход через браузер (``mcp_plan(full=True)``), а пометка меняется на ``FULL_LABEL``.

У каждого пользователя пульта — свой вход и своя папка:
- владелец (``home=None``): штатная ``~/.gemini/antigravity-cli`` и ``~/.gemini/config/mcp_config.json``;
- участник (``<data>/people/<uid>/claude``): рядом ``<data>/people/<uid>/agy`` (``HOME=<папка>``, права 0700).

Формат на диске (проверен 08.12 на agy 1.5.26):
- индекс сессий ``conversation_summaries.db`` (SQLite, читаем только на чтение ``mode=ro``): ``conversation_id``,
  ``workspace_uris`` (JSON-список ``file://…``), ``status`` (``CASCADE_RUN_STATUS_RUNNING`` / ``IDLE``),
  ``parent_conversation_id`` (субагентов пропускаем);
- журнал диалога ``brain/<id>/.system_generated/logs/transcript.jsonl`` (и ``transcript_full.jsonl`` для длинных
  ответов): ``USER_INPUT`` (текст в ``<USER_REQUEST>…``), ``PLANNER_RESPONSE`` (``content``, ``model``, ``tool_calls``),
  ``GENERIC`` (ответ инструмента; ``status: ERROR`` + ``error`` — отказ или сбой).

Файл OAuth-токена пульт не открывает: вход и квота — только через ``agy usage --json``, список моделей — через
``agy models``. Запросы к ``agy`` (сеть, ~1–2 с) идут только в фоне (``_Bg``): HTTP-запрос панели читает кэш.
Только стандартная библиотека Python.
"""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import ipaddress
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

from gas_pult import store
from gas_pult.config import write_private
from gas_pult.focus import guest_unmark

_lock = threading.Lock()
_cache: dict[str, tuple] = {}

SID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,119}$")
USER_REQ = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.S)
EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")   # запасной; настоящий — у самой программы (``levels``)

BIN = "agy"
TITLE = "Google Antigravity"
DATA_CLASS = "PUBLIC"
FULL_CLASS = "INTERNAL"          # полный доступ: свои данные — да; клиентов и чужие ПДн — лучше нет (FULL_CONFIRM)
DATA_NOTE = ("Только открытые данные (PUBLIC): Google читает запросы и ответы и использует их для улучшения моделей. "
             "Диск, почту, календарь Google, секреты и данные клиентов этому агенту не давайте.")
# Полный доступ (решение владельца 08.12: «Antigravity — разрешаю полный доступ со всеми данными»): переключатель, а не
# тихое снятие защиты. Текст подтверждения — слово в слово из решения; показывается перед включением и проверяется на
# сервере (``ack``).
FULL_LABEL = "Полный доступ (решение владельца)"
FULL_NOTE = (FULL_LABEL + ": Google получит всё, что вы дадите агенту, включая Диск, почту и календарь. "
             "Данные клиентов и чужие ПДн лучше не давать; секреты не передаются.")
FULL_NOTE_SHORT = "полный доступ (решение владельца) · свой вход Google"      # в выборе агента для нового окна
FULL_CONFIRM = ("Google получит всё, что вы дадите агенту, включая Диск, почту и календарь Google, и по своим условиям "
                "может использовать это для улучшения моделей; данные клиентов и чужие персональные данные лучше не "
                "давать. Секреты (ключи, пароли) не передаются никогда.")
STATUS_TTL = 600.0       # с: статус входа и квоты — не чаще раза в 10 минут на учётку
RETRY_TTL = 60.0         # с: пока не «готов» (нужен вход, ошибка) — чаще: человек как раз входит в аккаунт
MODELS_TTL = 3600.0      # с: список моделей меняется редко
MIN_GAP = 30.0           # с: после попытки (даже неудачной) новую не начинаем

# MCP: только проверенные серверы без Google (08.12: context7 и GitHub вызваны из agy, ответ получен). Остальное —
# не переносим: Linear/Notion идут через OAuth (в headless не войдут), Google — запрещён правилом владельца.
ALLOWED_MCP = ("context7", "github")
# Имя — не доказательство: сервер «github» с адресом шлюза или чужой командой не переносим. У каждого проверенного
# сервера — свои настоящие адреса (домен) и признаки команды (stdio).
SAFE_SHAPE = {"context7": {"hosts": ("context7.com",), "programs": ("context7-mcp",),
                           "packages": ("@upstash/context7-mcp",)},
              "github": {"hosts": ("githubcopilot.com", "github.com"), "programs": ("github-mcp-server",),
                         "packages": ("@modelcontextprotocol/server-github",)}}
RUNNERS = ("npx", "bunx", "pnpm", "yarn", "uvx")     # запускают пакет по имени: сам пакет — в аргументах
# Слова в имени сервера, которые никогда не переносим (сверх ``google_guard.google_reason``): Диск, почта, календарь…
GOOGLE_WORDS = frozenset({"google", "gdrive", "drive", "gmail", "mail", "email", "calendar", "gcal", "cal", "caldav",
                          "docs", "gdocs", "sheets", "gsheets", "slides", "gslides", "youtube", "rclone",
                          "notebooklm", "workspace", "gworkspace"})


def valid_sid(sid) -> str:
    sid = str(sid or "").strip().lower()
    return sid if SID.match(sid) else ""


def valid_model(model) -> str:
    m = str(model or "").strip()
    return m if MODEL_ID.match(m) else ""


def valid_effort(effort) -> str:
    e = str(effort or "").strip().lower()
    return e if e in cached_levels() else ""


_levels: dict[tuple, tuple[str, ...]] = {}


def levels(binary: str | None = None, run=None) -> tuple[str, ...]:
    """Уровни ``--effort`` — у самой программы: из ``agy --help`` («Reasoning effort … (none|low|…|max)»), без зашитого
    списка; кэш по размеру и времени файла (``agy`` обновляет себя сам). Не прочитали — запасной ``EFFORTS``."""
    b = find_binary() if binary is None else binary
    if not b:
        return EFFORTS
    try:
        st = os.stat(b)
    except OSError:
        return EFFORTS
    key = (b, st.st_size, st.st_mtime_ns)
    if key not in _levels:
        out = EFFORTS
        try:
            r = _run(b, ["--help"], None, run, timeout=10)
            m = re.search(r"--effort\b[^\n]*\(([a-z|]+)\)", (r.stdout or "") + (r.stderr or ""))
            if m and (got := tuple(x for x in m.group(1).split("|") if x)):
                out = got
        except (OSError, subprocess.SubprocessError):
            pass
        _levels[key] = out
    return _levels[key]


def cached_levels() -> tuple[str, ...]:
    """Уровни из кэша, программу не запускает (горячие пути: проверка выбора, список окон). Кэш наполняет прогрев
    (``warm_agy_models`` → ``levels``); пока пуст — запасной ``EFFORTS``."""
    b = find_binary()
    try:
        st = os.stat(b) if b else None
    except OSError:
        st = None
    return _levels.get((b, st.st_size, st.st_mtime_ns), EFFORTS) if st else EFFORTS


def find_binary() -> str:
    """Путь к ``agy``: ``GAS_PULT_AGY``, PATH, ``~/.local/bin/agy``; нет — пусто."""
    for p in (os.environ.get("GAS_PULT_AGY", ""), shutil.which(BIN) or "", str(Path.home() / ".local/bin" / BIN)):
        if p and os.access(p, os.X_OK):
            return p
    return ""


def agy_home(home: Path | None = None, create: bool = False) -> Path | None:
    """Домашняя папка запуска ``agy`` для человека: у владельца — ``None`` (штатный ``$HOME``), у участника —
    ``<data>/people/<uid>/agy`` рядом с его папкой ``claude`` (права 0700)."""
    if not home:
        return None
    p = Path(home)
    out = p.parent / "agy" if p.name == "claude" else p
    if create:
        out.mkdir(parents=True, exist_ok=True, mode=0o700)
        with contextlib.suppress(OSError):
            out.chmod(0o700)
    return out


def data_dir(home: Path | None = None) -> Path:
    """Папка данных Antigravity CLI (``conversation_summaries.db`` и ``brain/``)."""
    if home:
        p = Path(home)
        if (p / "conversation_summaries.db").exists() or (p / "brain").is_dir():
            return p                                              # прямой корень (удобно в тестах)
        ah = agy_home(p)
        return (ah or p) / ".gemini" / "antigravity-cli"
    if env := os.environ.get("ANTIGRAVITY_CLI_DATA_DIR"):
        return Path(env)
    return Path.home() / ".gemini" / "antigravity-cli"


def config_dir(home: Path | None = None) -> Path:
    """Папка ``.gemini/config`` для ``mcp_config.json``."""
    if home:
        ah = agy_home(home)
        if ah and (ah / "conversation_summaries.db").exists():
            return ah / "config"
        return (ah or Path(home)) / ".gemini" / "config"
    return Path.home() / ".gemini" / "config"


# ---------- признаки: нужен вход, нужно разрешение, квота, регион, время ----------
# Тексты и коды — из запусков 08.12 (отчёт portfolio-hq/harness/reports/2026-12-08-antigravity-cli.md) и из строк
# бинарника agy 1.5.26. Живую ошибку исчерпания квоты не воспроизводили — шаблон по строкам «individual quota reached»,
# ``RESOURCE_EXHAUSTED`` (не проверено на живой ошибке).
_RX = {
    "login": re.compile(r"Authentication required|authentication failed|Please sign in|sign in again|not signed in|"
                        r"UNAUTHENTICATED|Waiting for authentication", re.I),
    "region": re.compile(r"not available in your location|not eligible|unsupported (?:country|region)", re.I),
    "quota": re.compile(r"individual quota|quota (?:reached|exceeded|exhausted)|out of quota|RESOURCE_EXHAUSTED", re.I),
    "capacity": re.compile(r"MODEL_CAPACITY_EXHAUSTED", re.I),
    "permission": re.compile(r"permission check failed|user denied permission|auto-denied|"
                             r"requires? the \"?\w+\"? permission", re.I),
    "timeout": re.compile(r"print_timeout|print timeout|DEADLINE_EXCEEDED", re.I),
}
# Порядок важен: вход и регион — раньше квоты (в тексте «quota» бывает рядом с «project»).
ORDER = ("login", "region", "quota", "capacity", "permission", "timeout")
# Экран окна — обычная речь агента и человека («quota exceeded» в ответе — не сбой): только дословные служебные строки.
_SCREEN = {"login": re.compile(r"Authentication required\. Please visit|Waiting for authentication"),
           "region": re.compile(r"not available in your location"),
           "quota": re.compile(r"individual quota reached|\bRESOURCE_EXHAUSTED\b"),
           "capacity": re.compile(r"\bMODEL_CAPACITY_EXHAUSTED\b")}

# Что показать человеку: (строка по-русски, что делать). Без «ошибки движка» — человеческим языком.
ISSUES = {
    "login": ("Нужен вход в аккаунт Google",
              "Откройте окно Antigravity: оно покажет ссылку для входа. Войдите своим аккаунтом Google."),
    "permission": ("Нужно разрешение: Antigravity не выполнил действие без вашего «да»",
                   "Разрешите действие в окне Antigravity (кнопка «Разрешить») и повторите задачу."),
    "quota": ("Квота Antigravity кончилась",
              "Подождите сброса квоты (время — в карточке «Antigravity») или выберите другую модель."),
    "capacity": ("Модель Google сейчас перегружена",
                 "Повторите через несколько минут или выберите другую модель."),
    "region": ("Google не даёт Antigravity для этого аккаунта или в этой стране",
               "Нужен другой аккаунт Google. Это решает владелец пульта."),
    "timeout": ("Antigravity не уложился во время",
                "Разбейте задачу на части и повторите."),
    "error": ("Antigravity вернул ошибку", "Откройте окно и посмотрите экран."),
}
ACTION_RU = {"write_file": "правка файла", "command": "запуск команды", "read_file": "чтение файла",
             "mcp": "вызов инструмента MCP", "browser": "работа в браузере", "web": "доступ в интернет"}


def classify(text: str) -> str:
    """Тип проблемы по тексту ошибки или экрана: login / region / quota / capacity / permission / timeout; иначе ''."""
    s = str(text or "")
    return next((k for k in ORDER if _RX[k].search(s)), "")


def issue(kind: str, detail: str = "") -> dict:
    """{kind, line, action}: строка владельцу и что делать. ``detail`` — что именно (например, отклонённое)."""
    line, action = ISSUES.get(kind) or ISSUES["error"]
    return {"kind": kind, "line": line + (f": {detail}" if detail else ""), "action": action}


def parse_result(text: str) -> dict:
    """Итог запуска ``agy -p``: ``--output-format json`` (один объект), ``stream-json`` (строка ``event: result``);
    не разобрали — ``{}``."""
    s = str(text or "").strip()
    if not s:
        return {}
    last: dict = {}
    for line in s.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        if e.get("event") == "result" and isinstance(e.get("result"), dict):
            last = e["result"]
        elif "status" in e and "conversation_id" in e:          # формат json
            last = e
    if not last:
        with contextlib.suppress(ValueError):
            d = json.loads(s)
            last = d if isinstance(d, dict) and "status" in d else {}
    return last


def interpret_run(code: int, stdout: str = "", stderr: str = "") -> dict:
    """Итог запуска ``agy -p …`` → ``{"ok", "kind", "line", "action", "response", "conversation_id", "denied"}``.

    ``kind``: ``ok`` · ``permission`` · ``login`` · ``quota`` · ``capacity`` · ``region`` · ``timeout`` · ``error``.
    Главное: **код 0 и status SUCCESS при непустом ``denied_actions`` — не «готово»**: Antigravity без разрешения молча
    отклоняет правки и команды (``-p`` не может спросить) — пульт показывает «нужно разрешение»."""
    r = parse_result(stdout)
    raw = r.get("denied_actions") if isinstance(r.get("denied_actions"), list) else []
    denied = [ACTION_RU.get(str(d.get("action")), str(d.get("display_name") or d.get("action") or "действие"))
              if isinstance(d, dict) else "действие" for d in raw]
    base = {"response": str(r.get("response") or ""), "conversation_id": str(r.get("conversation_id") or ""),
            "denied": denied, "structured": r.get("structured_output")}
    blob = "\n".join(str(x) for x in (r.get("error"), r.get("finished_reason"), stderr) if x)
    if code == 3 or r.get("finished_reason") == "print_timeout":
        kind = "timeout"
    else:
        kind = next((k for k in ("login", "region", "quota", "capacity") if _RX[k].search(blob)), "")
    if not kind and (code != 0 or str(r.get("status") or "") in ("ERROR", "INVALID", "CANCELED", "INTERRUPTED")):
        kind = "error"
    if not kind and base["denied"]:
        kind = "permission"
    if not kind and not r:
        kind = "error"                                          # итога нет — разбирать нечего
    if not kind:
        return {**base, "ok": True, "kind": "ok", "line": "Готово", "action": ""}
    detail = ", ".join(base["denied"]) if kind == "permission" else ""
    if kind == "error":
        detail = next((x.strip() for x in blob.splitlines() if x.strip()), "")[:160]
    return {**base, "ok": False, **issue(kind, detail)}


def screen_hint(text: str) -> dict:
    """Экран окна ``agy`` (TUI) → проблема вроде «нужен вход» или «квота» (``issue``), иначе ``{}``. Диалог разрешения
    («Requesting permission for:») здесь не ловим: его показывает общий диалог панели (``humanize.DIALOG``)."""
    tail = "\n".join(str(text or "").splitlines()[-25:])
    kind = next((k for k, rx in _SCREEN.items() if rx.search(tail)), "")
    return issue(kind) if kind else {}


# ---------- журнал ----------
def _transcript(root: Path, cid: str) -> Path:
    return root / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"


def _uri_path(uri: str) -> str:
    s = str(uri or "").strip()
    if s.startswith("file://"):
        try:
            s = urllib.parse.unquote(urllib.parse.urlsplit(s).path)
        except ValueError:                                      # кривой адрес в индексе — пропускаем только его
            return ""
    return os.path.realpath(s) if s else ""


def _open_ro(db: Path) -> sqlite3.Connection | None:
    """Индекс разговоров на чтение. База пространства (папка ``config/agy`` чужого пользователя, группа пульта — только
    чтение) в режиме WAL на месте не открывается даже на чтение: SQLite хочет создать рядом ``-shm`` («attempt to write
    a readonly database», 19.12) — тогда читаем её копию с журналом WAL во временной папке, в памяти."""
    if not db.is_file():
        return None
    con = None
    try:
        uri = f"file:{urllib.parse.quote(str(db))}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=0.5)
        con.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()      # открытие ленивое: ошибка — здесь
        return con
    except sqlite3.Error:
        if con is not None:
            with contextlib.suppress(sqlite3.Error):
                con.close()
    return _open_copy(db)


def _open_copy(db: Path) -> sqlite3.Connection | None:
    try:
        with tempfile.TemporaryDirectory(prefix="agy-db-") as tmp:
            dst = Path(tmp) / db.name
            shutil.copyfile(db, dst)
            wal = db.with_name(db.name + "-wal")
            with contextlib.suppress(OSError):
                if wal.is_file():
                    shutil.copyfile(wal, dst.with_name(dst.name + "-wal"))
            src, mem = sqlite3.connect(str(dst)), sqlite3.connect(":memory:", check_same_thread=False)
            try:
                src.backup(mem)
            finally:
                src.close()
            return mem
    except (OSError, sqlite3.Error):
        return None


def current(path: str, home: Path | None = None, sid: str = "") -> Path | None:
    """Журнал окна: сессия ``sid``; без неё — самая свежая не-субагентская сессия папки ``path``."""
    root = data_dir(home)
    if sid := valid_sid(sid):
        f = _transcript(root, sid)
        return f if f.is_file() else None
    want = os.path.realpath(path) if path else ""
    if not want:
        return None
    con = _open_ro(root / "conversation_summaries.db")
    if con is None:
        return None
    try:
        rows = con.execute(
            "SELECT conversation_id, workspace_uris FROM conversation_summaries "
            "WHERE coalesce(parent_conversation_id, '') = '' AND coalesce(killed, 0) = 0 "
            "ORDER BY last_modified_time DESC LIMIT 200"
        ).fetchall()
    except sqlite3.Error:
        return None
    finally:
        con.close()
    for cid, uris_raw in rows:
        try:
            uris = json.loads(uris_raw or "[]")
        except ValueError:
            continue
        if not isinstance(uris, list):
            continue
        if any(_uri_path(u) == want for u in uris):
            f = _transcript(root, str(cid))
            if f.is_file():
                return f
    return None


_PRESENCE = re.compile(r"^(.*)/presence/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.lock$")


def _subagents(root: Path, ids: list[str]) -> set[str]:
    """Какие из разговоров ``ids`` — помощники (есть родитель): это не разговор окна."""
    con = _open_ro(root / "conversation_summaries.db")
    if con is None:
        return set()
    try:
        marks = ",".join("?" * len(ids))
        rows = con.execute(f"SELECT conversation_id FROM conversation_summaries WHERE conversation_id IN ({marks}) "
                           "AND coalesce(parent_conversation_id, '') <> ''", ids).fetchall()
    except sqlite3.Error:
        return set()
    finally:
        con.close()
    return {str(r[0]) for r in rows}


def live_sid(pid, proc: str = "/proc") -> str:
    """Разговор работающего ``agy`` — по замку ``presence/<id>.lock``, который процесс держит открытым (проверено
    14.12 на живых окнах): разговор заводится уже при запуске, до первого сообщения, и меняется вместе с ``/resume``.
    Замка нет — из аргументов ``--conversation <id>``; нет и их — "" (чужой разговор папки не угадываем)."""
    base = Path(proc) / str(pid)
    found: dict[str, tuple[float, Path]] = {}
    try:
        for fd in (base / "fd").iterdir():
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            if m := _PRESENCE.match(target):
                try:
                    at = os.stat(target).st_mtime
                except OSError:
                    at = 0.0
                found[m.group(2)] = (at, Path(m.group(1)))
    except (OSError, ValueError):
        pass
    if len(found) > 1:
        root = next(iter(found.values()))[1]
        for sid in _subagents(root, list(found)):
            found.pop(sid, None)
    if found:
        return max(found, key=lambda s: found[s][0])
    try:
        argv = (base / "cmdline").read_bytes().decode(errors="replace").split("\0")
    except (OSError, ValueError):
        return ""
    for i, a in enumerate(argv):
        if a in ("--conversation", "--resume", "-r") and i + 1 < len(argv):
            return valid_sid(argv[i + 1])
        for pref in ("--conversation=", "--resume="):
            if a.startswith(pref):
                return valid_sid(a.split("=", 1)[1])
    return ""


_FRAC = re.compile(r"(\.\d{6})\d+")


def _stamp(text) -> float:
    """Время из индекса ``agy`` («2026-12-19 10:41:20.295790897+00:00», доли до наносекунд) → секунды эпохи; пусто и
    «0001-01-01» — 0."""
    try:
        t = datetime.datetime.fromisoformat(_FRAC.sub(r"\1", str(text or "").strip()))
    except ValueError:
        return 0.0
    return t.timestamp() if t.year > 1971 else 0.0


def started(path: str, since: float, home: Path | None = None) -> list[tuple[str, float]]:
    """Разговоры папки ``path`` (не субагенты и не закрытые), где человек писал не раньше ``since``: [(id, когда)].
    Для ``harness.bind``: окно пространства работает от другого пользователя Linux, ``/proc`` его процесса пульту закрыт
    (``live_sid`` пуст) — разговор берём по индексу ``agy`` и времени запуска окна. Чужой разговор папки не берём."""
    want = os.path.realpath(path) if path else ""
    con = _open_ro(data_dir(home) / "conversation_summaries.db") if want else None
    if con is None:
        return []
    where = ("FROM conversation_summaries WHERE coalesce(parent_conversation_id, '') = '' "
             "AND coalesce(killed, 0) = 0 ORDER BY last_modified_time DESC LIMIT 200")
    try:
        try:
            rows = con.execute("SELECT conversation_id, workspace_uris, last_user_input_time, last_modified_time "
                               + where).fetchall()
        except sqlite3.OperationalError:                       # в индексе нет времени ввода — берём время изменения
            rows = con.execute("SELECT conversation_id, workspace_uris, '', last_modified_time " + where).fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()
    out = []
    for cid, uris_raw, asked, changed in rows:
        at = _stamp(asked) or _stamp(changed)
        if not valid_sid(cid) or at < since:
            continue
        try:
            uris = json.loads(uris_raw or "[]")
        except ValueError:
            continue
        if isinstance(uris, list) and any(_uri_path(u) == want for u in uris):
            out.append((str(cid), at))
    return out


def belongs(path: str, home: Path | None, sid: str) -> bool:
    """Разговор ``sid`` — из папки ``path`` у этого человека (по ``workspace_uris`` в индексе ``agy``)."""
    sid, want = valid_sid(sid), (os.path.realpath(path) if path else "")
    con = _open_ro(data_dir(home) / "conversation_summaries.db") if sid and want else None
    if con is None:
        return False
    try:
        row = con.execute("SELECT workspace_uris FROM conversation_summaries WHERE conversation_id = ?",
                          (sid,)).fetchone()
    except sqlite3.Error:
        return False
    finally:
        con.close()
    try:
        uris = json.loads(row[0] or "[]") if row else []
    except ValueError:
        return False
    return isinstance(uris, list) and any(_uri_path(u) == want for u in uris)


def conversation_id(f: Path | None) -> str:
    """id разговора по пути журнала ``…/brain/<id>/.system_generated/logs/transcript.jsonl``; нет — пусто."""
    try:
        return valid_sid(f.parents[2].name) if f else ""
    except IndexError:
        return ""


def _db_status(f: Path) -> str:
    """Статус разговора в ``conversation_summaries.db`` (``CASCADE_RUN_STATUS_*``), если база рядом."""
    cid = conversation_id(f)
    try:
        root = f.parents[4]
    except IndexError:
        return ""
    if not cid:
        return ""
    con = _open_ro(root / "conversation_summaries.db")
    if con is None:
        return ""
    try:
        row = con.execute("SELECT status FROM conversation_summaries WHERE conversation_id = ?", (cid,)).fetchone()
        return str(row[0] or "") if row else ""
    except sqlite3.Error:
        return ""
    finally:
        con.close()


def _rows(f: Path):
    try:
        with f.open(encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict):
                    yield idx, e
    except OSError:
        return


def _full_content(f: Path, line_idx: int, step_index) -> str:
    """Полный текст шага из ``transcript_full.jsonl``, если в ``transcript.jsonl`` поле ``content`` обрезано."""
    full = f.with_name("transcript_full.jsonl")
    if not full.is_file():
        return ""
    try:
        with full.open(encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh):
                if idx != line_idx and step_index is None:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(e, dict):
                    continue
                if idx == line_idx or (step_index is not None and e.get("step_index") == step_index):
                    return str(e.get("content") or "")
    except OSError:
        return ""
    return ""


def _clean_user(raw: str) -> str:
    s = str(raw or "")
    if m := USER_REQ.search(s):
        s = m.group(1)
    return guest_unmark(s.strip())


def _text(e: dict, f: Path, idx: int) -> str:
    raw = str(e.get("content") or "")
    if "content" in (e.get("truncated_fields") or ()):
        raw = _full_content(f, idx, e.get("step_index")) or raw
    return raw


def parse(f: Path) -> tuple[list[dict], str]:
    """(лента [{role, text, ts}], последняя модель). Кэш по (inode, размер, mtime)."""
    st = f.stat()
    key = (st.st_ino, st.st_size, st.st_mtime_ns)
    with _lock:
        c = _cache.get(str(f))
        if c and c[0] == key:
            return c[1], c[2]
    items: list[dict] = []
    model = ""
    for idx, e in _rows(f):
        t, ts = e.get("type"), str(e.get("created_at", ""))[:16].replace("T", " ")
        if t == "USER_INPUT" and e.get("source") == "USER_EXPLICIT":
            text = _clean_user(_text(e, f, idx))
            if text:
                items.append({"role": "user", "text": text, "ts": ts})
        elif t == "PLANNER_RESPONSE":
            model = str(e.get("model") or model)
            text = _text(e, f, idx).strip()
            if not text:
                continue
            if items and items[-1]["role"] == "assistant":
                items[-1]["text"] += "\n\n" + text
            else:
                items.append({"role": "assistant", "text": text, "ts": ts})
    with _lock:
        _cache[str(f)] = (key, items, model)
        if len(_cache) > 32:
            _cache.pop(next(iter(_cache)))
    return items, model


def history(f: Path | None, limit: int = 30, before: int | None = None) -> tuple[list[dict], bool]:
    if not f:
        return [], False
    items, _ = parse(f)
    end = len(items) if before is None else max(0, min(before, len(items)))
    start = max(0, end - limit)
    return [{**it, "i": n} for n, it in enumerate(items[start:end], start)], start > 0


# Имя инструмента Antigravity → (имя для ``activity.describe``, ключи аргумента по порядку, поле для describe).
# Встречены в журналах 08.12: read_file, edit_file, run_command, write_file, call_mcp_tool, update_steps, finish; список
# инструментов ``init`` шире (view_file, replace_file_content, write_to_file, list_dir, …).
_TOOL_MAP = {
    "read_file": ("Read", ("Path", "AbsolutePath"), "file_path"),
    "view_file": ("Read", ("AbsolutePath", "Path"), "file_path"),
    "list_dir": ("Glob", ("DirectoryPath", "Path"), "pattern"),
    "edit_file": ("Edit", ("Path", "TargetFile", "AbsolutePath"), "file_path"),
    "replace_file_content": ("Edit", ("TargetFile", "Path", "AbsolutePath"), "file_path"),
    "multi_replace_file_content": ("Edit", ("TargetFile", "Path", "AbsolutePath"), "file_path"),
    "sed_file": ("Edit", ("Path", "TargetFile", "AbsolutePath"), "file_path"),
    "write_file": ("Write", ("Path", "TargetFile", "AbsolutePath"), "file_path"),
    "write_to_file": ("Write", ("TargetFile", "Path", "AbsolutePath"), "file_path"),
    "run_command": ("Bash", ("CommandLine", "Command"), "command"),
    "search_web": ("WebSearch", ("query", "Query"), "query"),
    "read_url_content": ("WebFetch", ("Url", "url"), "url"),
    "grep_search": ("Grep", ("Query", "Pattern"), "pattern"),
    "find_by_name": ("Glob", ("Pattern", "Query"), "pattern"),
    "invoke_subagent": ("Agent", ("Role", "Task"), "description"),
    "update_steps": ("TodoWrite", (), ""),
    "manage_task": ("TodoWrite", (), ""),
}


def _arg(args: dict, keys) -> str:
    """Аргумент вызова: значения в журнале — JSON-строки (``"\\"путь\\""``) — снимаем кавычки."""
    for k in keys:
        v = args.get(k)
        if v in (None, ""):
            continue
        if isinstance(v, str) and v[:1] == '"':
            with contextlib.suppress(ValueError):
                v = json.loads(v)
        return str(v)
    return ""


def _describe_tool(call: dict) -> tuple[str, str]:
    from gas_pult import activity
    name = str(call.get("name") or "")
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    if name == "call_mcp_tool":
        server, tool = _arg(args, ("ServerName",)), _arg(args, ("ToolName",))
        return name, activity.describe(f"mcp__{server or 'сервис'}__{tool}", {})
    if name == "finish":
        return name, activity.TEXTS["thinking"]
    if name in _TOOL_MAP:
        mapped, keys, dst = _TOOL_MAP[name]
        return name, activity.describe(mapped, {dst: _arg(args, keys)} if dst else {})
    return name, activity.describe(name, args)


def status(f: Path | None) -> dict:
    """Статус хода в форме ``activity.parse``: ``USER_INPUT`` — ход начат, ``tool_calls`` без ответа — работает,
    ``PLANNER_RESPONSE`` с текстом без ``tool_calls`` (или ``CASCADE_RUN_STATUS_IDLE``) — готово.
    Дополнительно: ``denied`` — действия, которые в этом ходе не разрешили (шаг со ``status: ERROR`` и текстом
    «permission check failed … user denied permission»), и ``issue`` — тип последней ошибки хода (квота, вход…)."""
    from gas_pult import activity
    turn = last = said = 0.0
    done, state, pending_calls, last_call = True, "idle", 0, None
    denied: list[str] = []
    err = ""
    for _, e in _rows(f) if f else ():
        t, ts = e.get("type"), activity.stamp(e.get("created_at", ""))
        last = ts or last
        if t == "USER_INPUT" and e.get("source") == "USER_EXPLICIT":
            turn, done, state, pending_calls, last_call = ts, False, "started", 0, None
            denied, err = [], ""
        elif t == "PLANNER_RESPONSE":
            calls = e.get("tool_calls") if isinstance(e.get("tool_calls"), list) else []
            text = str(e.get("content") or "").strip()
            if calls:
                pending_calls = len(calls)
                last_call = (calls[-1] if isinstance(calls[-1], dict) else {}, ts)
                done, state = False, "tool"
            elif text and e.get("status") == "DONE":
                done, state, pending_calls, last_call, said = True, "done", 0, None, ts or said
            else:
                done, state = False, "thinking"
        elif t == "GENERIC" or e.get("status") == "ERROR":
            if e.get("status") == "ERROR":
                msg = str(e.get("error") or e.get("content") or "")
                if (kind := classify(msg)) == "permission":
                    m = re.search(r"for (\w+)\b", msg)
                    denied.append(ACTION_RU.get(m.group(1), m.group(1)) if m else "действие")
                elif kind:
                    err = kind
            if t == "GENERIC":
                if pending_calls > 0:
                    pending_calls -= 1
                if pending_calls == 0:
                    last_call = None
                    state = "thinking"
    if f and not done and _db_status(f) == "CASCADE_RUN_STATUS_IDLE":
        done, state, last_call = True, "done", None
    out = {"turn": turn, "last": last, "said": said, "prompt": "", "queued": 0, "enq": 0.0, "picked": 0.0, "tool": "",
           "denied": list(dict.fromkeys(denied)), "issue": err}
    T = activity.TEXTS
    if not turn and not last:
        return {**out, "phase": "idle", "text": "", "since": 0.0}
    if done:
        return {**out, "phase": "done", "text": T["done"], "since": last}
    if last_call:
        name, text = _describe_tool(last_call[0])
        return {**out, "phase": "working", "text": text, "tool": name, "since": last_call[1] or last}
    if state == "started":
        return {**out, "phase": "started", "text": T["started"], "since": turn}
    return {**out, "phase": "thinking", "text": T["thinking"], "since": last}


def answers_at(f: Path | None) -> list[tuple[float, str]]:
    """Законченные ответы ассистента с временем (для пересылки в Telegram — ``botparts/monitor.py``)."""
    from gas_pult import activity
    out: list[tuple[float, str]] = []
    for idx, e in _rows(f) if f else ():
        if e.get("type") != "PLANNER_RESPONSE" or e.get("status") != "DONE" or e.get("tool_calls"):
            continue
        text = _text(e, f, idx).strip()
        if text:
            out.append((activity.stamp(e.get("created_at", "")), text))
    return out


# ---------- запросы к agy: только в фоне ----------
def _env(home: Path | None) -> dict[str, str] | None:
    ah = agy_home(home)
    if not ah:
        return None
    return {**os.environ, "HOME": str(ah)}


def _run(binary: str, args: list[str], home: Path | None, run=None, timeout: int = 20):
    return (run or subprocess.run)([binary, *args], capture_output=True, text=True, timeout=timeout, env=_env(home),
                                   stdin=subprocess.DEVNULL)


class _Bg:
    """Кэш с собственным фоновым обновлением. ``get`` не ждёт и не ходит в сеть: отдаёт последнее значение и, если оно
    старше ``ttl``, запускает проверку в потоке (одну на ключ, не чаще раза в ``MIN_GAP`` с). Для HTTP-запросов."""

    def __init__(self):
        self.lock = threading.Lock()
        self.val: dict = {}
        self.tried: dict = {}
        self.busy: set = set()
        self.gen = 0                     # растёт при forget(): ответ потока прошлого поколения не записываем

    def get(self, key, ttl: float, load, now: float | None = None, wait: bool = False):
        """(значение или None, момент проверки или 0.0, идёт ли проверка). ``wait`` — дождаться (тесты, CLI)."""
        now = time.time() if now is None else now
        with self.lock:
            gen = self.gen
            hit = self.val.get(key)
            stale = not hit or now - hit[0] >= ttl
            go = stale and key not in self.busy and (wait or now - self.tried.get(key, 0.0) >= MIN_GAP)
            if go:
                self.busy.add(key)
                self.tried[key] = now
        if go:
            if wait:
                self._load(key, load, now, gen)
            else:
                try:
                    threading.Thread(target=self._load, args=(key, load, now, gen), daemon=True,
                                     name="agy-check").start()
                except RuntimeError:                      # поток не запустился — не оставляем ключ «занятым»
                    with self.lock:
                        if gen == self.gen:
                            self.busy.discard(key)
        with self.lock:
            hit = self.val.get(key)
            return (hit[1] if hit else None), (hit[0] if hit else 0.0), key in self.busy

    def _load(self, key, load, now: float, gen: int = 0):
        try:
            value = load()
        except Exception:                      # проверка не удалась — оставляем прежнее значение, попробуем позже
            value = None
        with self.lock:
            if gen != self.gen:                      # после сброса кэша: ответ старой проверки и её «занято» — не наши
                return
            self.busy.discard(key)
            if value is not None:
                self.val[key] = (now, value)

    def peek(self, key):
        """Последнее значение без проверки (или None)."""
        with self.lock:
            hit = self.val.get(key)
            return hit[1] if hit else None

    def forget(self):
        with self.lock:
            self.gen += 1
            self.val.clear()
            self.tried.clear()
            self.busy.clear()


_bg = _Bg()
_versions: dict[tuple, str] = {}


def version(binary: str, run=None) -> str:
    """Версия ``agy`` (``agy --version``); кэш по размеру и времени файла: ``agy`` обновляет себя сам — при смене
    файла версию спрашиваем заново."""
    if not binary:
        return ""
    try:
        st = os.stat(binary)
    except OSError:
        return ""
    key = (binary, st.st_size, st.st_mtime_ns)
    if key in _versions:
        return _versions[key]
    try:
        r = _run(binary, ["--version"], None, run, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"\d+\.\d+\.\d+\S*", r.stdout or r.stderr or "") if r.returncode == 0 else None
    out = m.group(0) if m else ""
    if out:
        _versions[key] = out
    return out


def parse_models_output(text: str) -> list[dict]:
    """Разбор вывода ``agy models``: ``slug<TAB>название`` по одной модели в строке → ``[{"id", "title", "group",
    "effort"}]``. Строка без табуляции (заголовок «Fetching available models…») пропускается. Делить нужно по ``\\t``:
    пробелов между слугом и названием нет (черновик с ``\\s{2,}`` не находил ни одной модели из 20)."""
    out: list[dict] = []
    seen: set[str] = set()
    for raw in str(text or "").splitlines():
        line = raw.rsplit("\r", 1)[-1]
        slug, tab, title = line.partition("\t")
        slug, title = slug.strip(), title.strip()
        if not tab or not title or not valid_model(slug) or slug in seen:
            continue
        seen.add(slug)
        tail = slug.rsplit("-", 1)[-1]
        out.append({"id": slug, "title": title, "group": "claude" if slug.startswith("claude-") else "gemini",
                    "effort": tail if tail in cached_levels() else ""})
    return out


def models(binary: str, home: Path | None = None, run=None) -> list[dict]:
    """Модели из ``agy models`` (сеть ~1 с — только в фоне или с ``run``); пусто — нет CLI или не вошли."""
    if not binary:
        return []
    try:
        r = _run(binary, ["models"], home, run)
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_models_output(r.stdout or "") if r.returncode == 0 else []


def parse_usage(text: str) -> list[dict]:
    """Квоты из ``agy usage --json`` → группы ``[{"name", "buckets": [{"window", "pct", "reset", "granted"}]}]``.

    ``reset_time`` = ``1970-01-01…`` — квота группе не выдана («Claude and GPT» у части аккаунтов): это не «100 %», а
    «квоты нет» (``granted: False``, ``pct: None``)."""
    try:
        d = json.loads(text or "{}")
    except ValueError:
        return []
    groups = (((d.get("command") or {}).get("data") or {}).get("groups") or []) if isinstance(d, dict) else []
    out = []
    for g in groups:
        if not isinstance(g, dict):
            continue
        buckets = []
        for b in g.get("buckets") or []:
            if not isinstance(b, dict):
                continue
            reset = str(b.get("reset_time") or "")
            frac = b.get("remaining_fraction")
            granted = bool(reset) and not reset.startswith(("1970", "0001"))
            pct = round(float(frac) * 100) if granted and isinstance(frac, (int, float)) else None
            buckets.append({"window": str(b.get("window") or ""), "pct": pct, "reset": reset, "granted": granted})
        out.append({"name": str(g.get("name") or "").strip(), "buckets": buckets})
    return out


WINDOW_RU = {"weekly": "неделя", "5h": "5 ч"}


def _when(iso: str) -> str:
    """ISO-время сброса → «14.12 22:24» по часам сервера; не разобрали — как есть."""
    try:
        t = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return iso
    return time.strftime("%d.%m %H:%M", time.localtime(t))


def _short(name: str) -> str:
    return name.replace(" Models", "").replace(" models", "").replace("Claude and GPT", "Claude и GPT")


def group_name(model: str) -> str:
    """Короткое имя группы квоты для модели: ``claude-*`` — «Claude и GPT», остальное (и пусто) — «Gemini»."""
    return "Claude и GPT" if str(model or "").startswith(("claude-", "gpt-")) else "Gemini"


def quota_summary(groups: list[dict]) -> dict:
    """{"summary", "exhausted": [{name, until}], "usable": [name]}: строка квоты для человека и какие группы кончились.
    Группа без выданной квоты (``granted: False``) — «квоты нет», не «100 %»."""
    parts, exhausted, usable = [], [], []
    for g in groups:
        real = [b for b in g["buckets"] if b["granted"]]
        short = _short(g["name"])
        if not real:
            parts.append(f"{short}: квоты нет")
            continue
        out = [b for b in real if b["pct"] is not None and b["pct"] <= 0]
        bits = [f"{WINDOW_RU.get(b['window'], b['window'])} {b['pct']}%" for b in real if b["pct"] is not None]
        parts.append(f"{short}: {', '.join(bits)}")
        if out:
            exhausted.append({"name": short, "until": _when(max(b["reset"] for b in out))})
        else:
            usable.append(short)
    return {"summary": " · ".join(parts), "exhausted": exhausted, "usable": usable}


def login_state(binary: str, home: Path | None = None, run=None) -> dict:
    """Вход и квота — ``agy usage --json`` (~2 с, сеть): ``{"state": ok|login|region|unknown, "groups", "error"}``.
    Код 1 и «Please sign in» — нужен вход. Файл OAuth-токена пульт не открывает."""
    res = {"state": "unknown", "groups": [], "error": ""}
    if not binary:
        return res
    try:
        r = _run(binary, ["usage", "--json"], home, run)
    except subprocess.TimeoutExpired:
        return {**res, "error": "agy usage не ответил за 20 с"}
    except (OSError, subprocess.SubprocessError) as e:
        return {**res, "error": str(e)[:120]}
    blob = f"{r.stdout or ''}\n{r.stderr or ''}"
    if r.returncode == 0:
        try:
            ok = json.loads(r.stdout or "{}").get("status") == "SUCCESS"
        except (ValueError, AttributeError):
            ok = False
        if ok:
            return {**res, "state": "ok", "groups": parse_usage(r.stdout)}
    kind = classify(blob)
    if kind in ("login", "region"):
        return {**res, "state": kind}
    return {**res, "error": next((x.strip() for x in blob.splitlines() if x.strip()), "")[:160]}


def _load_status(binary: str, home: Path | None, run=None) -> dict:
    ah = agy_home(home)
    if ah is not None and not ah.is_dir():                 # участник ещё не запускал agy: проверять нечего — нужен вход
        return {"state": "login", "groups": [], "error": "", "version": version(binary, run)}
    return {**login_state(binary, home, run), "version": version(binary, run)}


def foreign_google(home: Path | None = None) -> list[str]:
    """Серверы Google, которые человек сам подключил к ``agy`` (``mcp_config.json``): пульт их не трогает, но
    предупреждает — по условиям Google данные из них попадут Google как запросы агента."""
    f = config_dir(home) / "mcp_config.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    srv = d.get("mcpServers") if isinstance(d, dict) else None
    if not isinstance(srv, dict):
        return []
    why = {str(n): google_why(str(n), c if isinstance(c, dict) else {}) for n, c in srv.items()}
    return sorted(n for n, w in why.items() if w not in (None, BAD_URL))


def _pair(kind: str) -> dict:
    line, action = ISSUES[kind]
    return {"line": line, "action": action}


def executor_status(home: Path | None = None, binary: str | None = None, model: str = "", now: float | None = None,
                    run=None, wait: bool = False, full: bool = False) -> dict:
    """Состояние исполнителя Antigravity для реестра исполнителей и карточки «Antigravity» — **из кэша**, без ожидания.

    Не ходит в сеть внутри HTTP-запроса: первый вызов (и вызов после ``STATUS_TTL`` = 10 мин; пока не «готов» —
    ``RETRY_TTL`` = 1 мин) запускает проверку в потоке и сразу отдаёт последнее известное (``checking: True``,
    ``checked_at: 0`` — ещё не проверяли). Установлен ли ``agy`` — по файлу, без запуска. ``wait=True`` — дождаться
    проверки (тесты); ``run`` — подмена ``subprocess.run``. ``full=True`` — владелец включил «полный доступ»: пометка
    ``FULL_LABEL`` (класс данных INTERNAL: свои данные — да, данные клиентов — лучше нет) вместо «только открытые
    данные», предупреждения о серверах Google не показываем (они подключены по решению владельца). Участнику — всегда
    False.

    Поля: ``installed``, ``version``, ``state`` (``ready`` · ``login`` — нужен вход · ``quota`` — кончилась ·
    ``region`` · ``not_installed`` · ``unknown`` — ещё не проверено), ``login`` (True/False/None), ``line`` и
    ``action`` — по-русски, ``quota`` (``summary``, ``groups``, ``exhausted``), ``data_class`` (PUBLIC), ``data_note``,
    ``warnings``,
    ``checked_at`` (Unix-время или 0), ``checking``. ``model`` — слаг модели: квота считается по её группе.
    Соответствие статусам реестра: ready → available, login → needs_auth, quota → limit_exhausted, region →
    blocked_by_policy, not_installed → not_connected, unknown → unknown."""
    now = time.time() if now is None else now
    b = find_binary() if binary is None else binary
    base = {"id": "antigravity", "title": TITLE, "installed": bool(b), "version": "", "login": None,
            "data_class": FULL_CLASS if full else DATA_CLASS, "data_note": FULL_NOTE if full else DATA_NOTE,
            "full": bool(full), "checked_at": 0.0, "checking": False,
            "quota": {"summary": "", "groups": [], "exhausted": []}, "warnings": []}
    if not b:
        return {**base, "state": "not_installed", "line": "Antigravity не установлен на сервере",
                "action": "Попросите владельца пульта установить agy (antigravity.google/cli)."}
    key = ("status", b, str(agy_home(home) or ""))
    last = _bg.peek(key)
    ttl = STATUS_TTL if last and last.get("state") == "ok" else RETRY_TTL
    val, at, busy = _bg.get(key, ttl, lambda: _load_status(b, home, run), now, wait)
    warn = [] if full else [f"В Antigravity подключён Google-сервер «{n}»: его данные уйдут Google. Отключите: agy mcp "
                            f"disable {n}" for n in foreign_google(home)]
    if val is None:
        return {**base, "state": "unknown", "checking": busy, "warnings": warn,
                "line": "Проверяю Antigravity…" if busy else "Состояние Antigravity не проверено",
                "action": "Откройте карточку ещё раз через несколько секунд."}
    base.update(version=val.get("version", ""), checked_at=at, checking=busy, warnings=warn)
    st = val.get("state")
    if st in ("login", "region"):
        return {**base, "state": st, "login": st == "region", **_pair(st)}
    if st != "ok":
        err = val.get("error") or "проверка не удалась"
        return {**base, "state": "unknown", "line": f"Состояние Antigravity не проверено: {err}",
                "action": "Повторится само через 10 минут."}
    q = quota_summary(val.get("groups") or [])
    quota = {"summary": q["summary"], "groups": val.get("groups") or [], "exhausted": q["exhausted"]}
    mine = next((x for x in q["exhausted"] if x["name"] == group_name(model)), None)
    if mine or (q["exhausted"] and not q["usable"]):
        gone = mine or q["exhausted"][0]
        return {**base, "state": "quota", "login": True, "quota": quota, "action": ISSUES["quota"][1],
                "line": f"{ISSUES['quota'][0]}: {gone['name']}, сброс {gone['until']}"}
    return {**base, "state": "ready", "login": True, "quota": quota, "action": "",
            "line": "Готов" + (f" · {q['summary']}" if q["summary"] else "")}


def forget_status():
    """Сбросить кэш статуса и моделей (после входа человека — проверить заново)."""
    _bg.forget()


def models_key(home: Path | None = None, binary: str | None = None) -> tuple:
    return ("models", find_binary() if binary is None else binary, str(agy_home(home) or ""))


def models_cached(home: Path | None = None, binary: str | None = None, now: float | None = None, run=None,
                  wait: bool = False) -> dict:
    """{"models": [...], "checking": bool} — список моделей из кэша (``MODELS_TTL``); обновление — в фоне."""
    b = find_binary() if binary is None else binary
    ah = agy_home(home)
    if not b or (ah is not None and not ah.is_dir()):
        return {"models": [], "checking": False}
    val, _, busy = _bg.get(("models", b, str(ah or "")), MODELS_TTL, lambda: models(b, home, run) or None, now, wait)
    return {"models": val or [], "checking": busy}


# Прогрев списка моделей: не получилось (нет входа, сеть) — пауза растёт 1, 5, 15, затем 30 минут, а не запрос раз в
# минуту вечно («новое не должно грузить сервер»). Сброс — открыли лист выбора (``warm_reset``) или список пришёл.
WARM_PAUSES = (60.0, 300.0, 900.0, 1800.0)
_warm: dict[tuple, tuple[int, float]] = {}                 # ключ → (неудач подряд, когда можно снова)


def warm_due(key: tuple, have: bool, now: float | None = None) -> bool:
    """Пора ли греть список ``key``. Список есть — нет (и счёт неудач сброшен). Прошлая попытка кончилась ничем — это
    неудача: следующая попытка позже. Потоки прогрева вызывают раз в минуту."""
    now = time.time() if now is None else now
    if have:
        _warm.pop(key, None)
        return False
    fails, at = _warm.get(key, (-1, 0.0))                  # -1: ещё ни разу не пробовали
    if now < at:
        return False
    fails += 1
    _warm[key] = (fails, now + WARM_PAUSES[min(fails, len(WARM_PAUSES) - 1)])
    return True


def warm_reset(key: tuple):
    _warm.pop(key, None)


# ---------- настройки человека: модель, усилие, MCP ----------
def prefs_key(person) -> str:
    """Чьи настройки: ``owner`` или Telegram ID участника."""
    return str(person) if person not in (None, "", "owner") else "owner"


def prefs(state: dict | None, person=None) -> dict:
    """{"model", "effort", "mcp"} человека из состояния пульта (``agy_prefs``); по умолчанию — модель программы, MCP
    выключен (пульт не меняет ``mcp_config.json`` без явного «да»)."""
    raw = ((state or {}).get("agy_prefs") or {}).get(prefs_key(person)) or {}
    return {"model": valid_model(raw.get("model")), "effort": valid_effort(raw.get("effort")),
            "mcp": raw.get("mcp") is True}


LEVEL_ORDER = ("none", "low", "medium", "high", "xhigh", "max")        # как показывать уровни: от меньшего к большему
_LEVEL = re.compile(r"\s*\((?:low|medium|high|xhigh|max)\)\s*$", re.I)


def families(models: list[dict]) -> list[dict]:
    """Модели ``agy models`` по семействам: Neon, Carbon, Helium… — одна строка на модель, Low/Medium/High — усилие.

    Раньше уровень был зашит в название: 17 строк вместо пяти. ``[{id, name, efforts, effort, variants}]``: ``id`` —
    вариант по умолчанию (первый в списке), ``variants`` — уровень → id модели. Без уровня в конце — своя строка."""
    out: dict[str, dict] = {}
    for m in models or ():
        slug, level = str(m.get("id") or ""), str(m.get("effort") or "")
        if not slug:
            continue
        base = slug[:-len(level) - 1] if level and slug.endswith("-" + level) else slug
        name = _LEVEL.sub("", str(m.get("title") or slug)).strip() if level else str(m.get("title") or slug)
        fam = out.setdefault(base, {"id": slug, "name": name, "efforts": [], "effort": level, "variants": {}})
        if level and level not in fam["variants"]:
            fam["variants"][level] = slug
            fam["efforts"].append(level)
    for fam in out.values():
        fam["efforts"].sort(key=lambda e: LEVEL_ORDER.index(e) if e in LEVEL_ORDER else 99)
    return list(out.values())


def title_of(model_id: str, models: list[dict]) -> str:
    """Имя модели из журнала для человека («google/gemini-4-neon-medium» → «Gemini Neon (Medium)»); иначе как есть."""
    slug = str(model_id or "").rsplit("/", 1)[-1]
    return next((str(m.get("title") or slug) for m in models or ()
                 if str(m.get("id") or "").rsplit("/", 1)[-1] == slug), str(model_id or ""))


def explicit(p: dict, models: list[dict]) -> dict:
    """Явные модель и усилие для запуска (без молчаливого «Авто» программы): выбор человека; нет — первая модель из
    ``agy models`` и её уровень (он в конце названия: ``…-high``), иначе ``high``. Списка нет — как выбрано."""
    model, effort = p.get("model") or "", p.get("effort") or ""
    if not model and models:
        model = models[0]["id"]
        effort = effort or models[0].get("effort") or ""
    if model and not effort:
        effort = next((m.get("effort") for m in models if m["id"] == model), "") or "high"
    return {**p, "model": model, "effort": effort}


def set_prefs(state: dict | None, person, model=None, effort=None, mcp=None) -> dict:
    """Новое значение ``agy_prefs`` для ``set_state``: меняются только переданные поля."""
    allp = dict((state or {}).get("agy_prefs") or {})
    cur = prefs(state, person)
    if model is not None:
        cur["model"] = valid_model(model)
    if effort is not None:
        cur["effort"] = valid_effort(effort)
    if mcp is not None:
        cur["mcp"] = bool(mcp)
    allp[prefs_key(person)] = cur
    return allp


def members_allowed(state: dict | None) -> bool:
    """Открыл ли владелец Antigravity участникам. По умолчанию нет: ``agy`` работает под пользователем сервера и видит
    его файлы (изоляции нет — ``--sandbox`` её не даёт, проверено 08.12). Включать, когда участникам можно доверять."""
    return (state or {}).get("agy_members") is True


def full_allowed(state: dict | None) -> bool:
    """Включил ли владелец «полный доступ» Antigravity (``agy_full``). По умолчанию нет. Относится только к окнам
    владельца: у участников агент закрыт или работает как раньше (без Google), что бы ни стояло в состоянии."""
    return (state or {}).get("agy_full") is True


# ---------- интеграции MCP: только без Google ----------
BAD_URL = "адрес сервера не разобрать"


def google_why(name: str, cfg: dict, roots=()) -> str | None:
    """Почему сервер нельзя отдавать Antigravity (Google): правила ``google_guard`` плюс слова «drive», «mail»,
    «calendar», «docs», «sheets»… в имени. Нет причины — None."""
    from gas_pult import google_guard
    cfg = cfg if isinstance(cfg, dict) else {}
    if cfg.get("serverUrl") and not cfg.get("url"):             # в формате agy адрес — serverUrl: смотрим и его
        cfg = {**cfg, "url": cfg["serverUrl"]}
    try:
        if why := google_guard.google_reason(name, cfg, roots):
            return why
    except (ValueError, TypeError):                             # адрес не разобрать — такой сервер не отдаём
        return BAD_URL
    words = set(re.split(r"[^a-z0-9]+", str(name or "").lower()))
    if hit := sorted(words & GOOGLE_WORDS):
        return f"в имени «{hit[0]}»: Диск, почта и календарь Google Antigravity не отдаём"
    return None


def _to_agy_mcp(cfg: dict) -> dict | None:
    """Запись MCP-сервера Claude Code → формат ``~/.gemini/config/mcp_config.json``. SSE и OAuth не поддерживаются."""
    if not isinstance(cfg, dict):
        return None
    kind = str(cfg.get("type") or "").lower()
    if kind == "sse":
        return None                                               # Antigravity CLI не поддерживает legacy SSE
    if cmd := cfg.get("command"):
        out: dict = {"command": str(cmd)}
        if isinstance(cfg.get("args"), list):
            out["args"] = [str(a) for a in cfg["args"]]
        if isinstance(cfg.get("env"), dict) and cfg["env"]:
            out["env"] = {str(k): str(v) for k, v in cfg["env"].items()}
        return out
    if url := (cfg.get("serverUrl") or cfg.get("url")):
        out = {"serverUrl": str(url)}
        if isinstance(cfg.get("headers"), dict) and cfg["headers"]:
            out["headers"] = {str(k): str(v) for k, v in cfg["headers"].items()}
        return out
    return None


def _shape_ok(name: str, cfg: dict) -> bool:
    """Сервер тот, за кого себя выдаёт — по готовому конфигу agy (его и запустят): адрес — на домене проверенного
    сервера, либо команда — его программа или пакет, который запускает npx и подобные. Подстроки в аргументах мало."""
    want = SAFE_SHAPE.get(name)
    if not want or not isinstance(cfg, dict):
        return False
    if url := cfg.get("serverUrl"):
        try:
            u = urllib.parse.urlsplit(str(url))
            host, _port = (u.hostname or "").lower(), u.port          # неверный порт — ValueError здесь, не при запуске
        except ValueError:
            return False
        return u.scheme == "https" and any(host == h or host.endswith("." + h) for h in want["hosts"])
    prog = os.path.basename(str(cfg.get("command") or ""))
    if prog in want["programs"]:
        return True
    args = [str(a) for a in cfg.get("args") or []]
    return prog in RUNNERS and any(a == pk or a.startswith(pk + "@") for a in args for pk in want["packages"])


# Секреты не переносим никогда — и при полном доступе: серверы с базой паролей, файлами ключей, файлами .env. Слова в
# имени сервера (хранилища паролей и ключей) и признаки в команде, аргументах и значениях env: база паролей
# коннекторов и .env — правила ``secrets_guard``; файлы ключей — по имени и расширению.
SECRET_WORDS = frozenset({"keepass", "keepassxc", "kdbx", "vault", "secret", "secrets", "password", "passwords",
                          "passwd", "pass", "gpg", "pgp", "keyring", "keychain", "bitwarden", "1password", "lastpass",
                          "credential", "credentials", "connwatch", "ssh"})
SECRET_FILE = re.compile(
    r"\.(?:kdbx|kdb|keyx|key|pem|p12|pfx|ppk|gpg|pgp)(?![A-Za-z0-9_])"                     # хранилища и файлы ключей
    r"|(?<![A-Za-z0-9])id_(?:rsa|dsa|ecdsa|ed25519)(?![A-Za-z0-9])"                         # ключи ssh
    r"|(?:^|[/\s=:\"'])\.(?:ssh|gnupg|aws|netrc|pgpass|password-store)(?![A-Za-z0-9_])"     # папки и файлы секретов
    r"|keepassxc-cli", re.I)
SECRET_JSON = re.compile(r"(?:service[-_]?account|client[-_]?secret|credentials?|private[-_]?key|secrets?)[^/\s]*\.json"
                         r"(?![A-Za-z0-9_])", re.I)            # ключ сервисного аккаунта Google и подобные файлы
SECRET_ENV = re.compile(r"^GOOGLE_APPLICATION_CREDENTIALS$|key_?file$|key_?path$|"
                        r"(?:credentials?|secrets?|tokens?|passwords?|private_?key|service_?account)_?(?:file|path)$",
                        re.I)                    # переменная указывает на файл с ключом: путь любого вида — секрет
AUTHISH = re.compile(r"auth|token|key|secret|bearer|credential|passw|^k$|^sig", re.I)   # имя заголовка или параметра
OPEN_HOSTS = ("context7.com",)         # удалённые серверы, которым вход не нужен (проверено 08.12: ответ без ключа)


def _cfg_words(cfg: dict) -> list[str]:
    """Что запустится на сервере: команда, аргументы, значения env (имена переменных — не в счёт). Адрес удалённого
    сервера сюда не входит: через него локальные файлы не прочитать."""
    env = cfg.get("env") if isinstance(cfg.get("env"), dict) else {}
    args = cfg.get("args") if isinstance(cfg.get("args"), list) else []
    return [str(cfg.get("command") or ""), *[str(a) for a in args], *[str(v) for v in env.values()]]


def secret_why(name: str, cfg: dict) -> str | None:
    """Почему сервер нельзя отдавать Antigravity даже при полном доступе: он работает с хранилищем паролей, файлами
    ключей или ``.env`` (правила ``secrets_guard``). Нет причины — None. Токен, который сервер сам несёт в заголовке
    или env для входа в свой сервис (GitHub), сюда не относится: это настройка сервера, а не его доступ к секретам."""
    from gas_pult import secrets_guard
    cfg = cfg if isinstance(cfg, dict) else {}
    if hit := sorted(set(re.split(r"[^a-z0-9]+", str(name or "").lower())) & SECRET_WORDS):
        return f"в имени «{hit[0]}»: хранилища паролей и ключей Antigravity не отдаём"
    env = cfg.get("env") if isinstance(cfg.get("env"), dict) else {}
    if bad := next((k for k, v in env.items() if SECRET_ENV.search(str(k)) and str(v).strip()), ""):
        return f"переменная {bad} указывает на файл ключей"
    probe = "x " + " ".join(_cfg_words(cfg))            # «x »: чтобы разбор не принял команду за безобидный «ls»
    if secrets_guard.vault_target("Bash", {"command": probe}):
        return "база паролей коннекторов"
    if secrets_guard.env_in_command(probe):
        return "файл .env"
    if m := SECRET_FILE.search(probe) or SECRET_JSON.search(probe):
        return "файл ключей или хранилище паролей (" + m.group(0).strip(" /=:\"'") + ")"
    return None


def _loopback(host: str) -> bool:
    """Сервер на этом же компьютере (127.0.0.1, localhost, ::1): входа через браузер у него нет."""
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def login_why(conv: dict, cfg: dict) -> str | None:
    """Нужен ли серверу вход через браузер (OAuth), которого в ``agy`` без экрана нет. Удалённый сервер без ключа в
    заголовках и адресе — как Notion или Linear: вход идёт через браузер Claude Code, в ``agy`` он не перенесётся.
    stdio запускается локально — вход не нужен; сервер на этом же компьютере (loopback) и проверенные открытые серверы
    (``OPEN_HOSTS``) — без ключа можно."""
    url = conv.get("serverUrl")
    if not url:
        return None
    if cfg.get("oauth") or cfg.get("headersHelper"):
        return "вход OAuth"
    try:
        u = urllib.parse.urlsplit(str(url))
        host, _port = (u.hostname or "").lower(), u.port
    except ValueError:
        return BAD_URL
    headers = conv.get("headers") if isinstance(conv.get("headers"), dict) else {}
    query = urllib.parse.parse_qsl(u.query, keep_blank_values=False)
    if u.username or u.password or any(AUTHISH.search(str(k)) and str(v).strip() for k, v in headers.items()) \
            or any(AUTHISH.search(k) for k, _ in query):
        return None                                                  # ключ уже в настройках сервера
    if any(host == h or host.endswith("." + h) for h in OPEN_HOSTS) or _loopback(host):
        return None
    return "удалённый сервер без ключа: вход идёт через браузер, а в agy без экрана его нет"


def _encodable(conv: dict, name: str = "") -> bool:
    """Конфиг записывается как UTF-8: строка с одиночным суррогатом (``"\\ud800"`` в .claude.json) сломала бы запись и
    отпечаток — такой сервер не переносим, а окно запускается."""
    try:
        json.dumps([name, conv], ensure_ascii=False).encode("utf-8")
    except (UnicodeEncodeError, ValueError, TypeError):
        return False
    return True


def _full_plan(servers: dict) -> tuple[dict, dict]:
    """Полный доступ владельца: все его серверы MCP, кроме секретов (``secret_why``), форматов, которых agy не
    поддерживает (SSE), и серверов со входом через браузер (``login_why``). Google (Диск, почта, календарь) — да."""
    keep: dict = {}
    skip: dict = {}
    for name, cfg in servers.items():
        if why := secret_why(name, cfg):
            skip[name] = "секреты: " + why
        elif (conv := _to_agy_mcp(cfg)) is None:
            skip[name] = "формат не поддерживается (SSE или вход через браузер)"
        elif why := secret_why(name, conv):                        # готовый конфиг agy — ещё раз
            skip[name] = "секреты: " + why
        elif why := login_why(conv, cfg):
            skip[name] = "нужен вход: " + why
        elif not _encodable(conv, name):
            skip[name] = "настройки сервера не читаются (недопустимые знаки)"
        else:
            keep[name] = conv
    return keep, skip


def mcp_plan(claude_home: Path | None, path: str = "", allow=ALLOWED_MCP, full: bool = False) -> tuple[dict, dict]:
    """(что переносим в agy ``{имя: конфиг}``, что пропускаем ``{имя: причина}``). Переносим только серверы из списка
    ``allow`` и только если они не Google (``google_why``): Диск, почта и календарь — никогда. ``full=True`` — владелец
    включил «полный доступ» (``agy_full``): переносим все серверы, включая Google, но не секреты (``secret_why``) и не
    серверы со входом через браузер (``login_why``). Только для папки владельца (``claude_home=None``): у участника
    ``full`` игнорируется — его Google закрыт всегда."""
    from gas_pult import google_guard, secrets_guard
    full = full and claude_home is None
    roots = secrets_guard.drive_roots()
    keep: dict = {}
    skip: dict = {}
    try:
        servers = google_guard.servers(claude_home, path)
    except (ValueError, TypeError, AttributeError):                # в .claude.json поле mcpServers неверного вида
        return keep, skip
    if full:
        return _full_plan(servers)
    for name, cfg in servers.items():
        if why := google_why(name, cfg, roots):
            skip[name] = "Google: " + why
        elif name not in allow:
            skip[name] = "не в списке проверенных серверов для Antigravity"
        elif (conv := _to_agy_mcp(cfg)) is None:
            skip[name] = "формат не поддерживается (SSE или вход через браузер)"
        elif why := google_why(name, conv, roots):                # готовый конфиг agy — ещё раз, по тем же правилам
            skip[name] = "Google: " + why
        elif not _shape_ok(name, conv):                           # проверяем именно то, что запустится
            skip[name] = "адрес или команда не похожи на настоящий сервер с таким именем"
        elif not _encodable(conv, name):
            skip[name] = "настройки сервера не читаются (недопустимые знаки)"
        else:
            keep[name] = conv
    return keep, skip


def _fp(cfg) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def sync_mcp(claude_home: Path | None, home: Path | None = None, path: str = "", enabled: bool = True,
             full=False) -> int:
    """Перенести проверенные MCP-серверы пользователя без Google (``mcp_plan``) в ``mcp_config.json`` Antigravity.
    ``full=True`` — полный доступ владельца: переносим все его серверы, включая Google, кроме секретов (``mcp_plan``);
    перенос идёт, даже если «проверенные интеграции» не включены. ``full`` может быть и функцией без аргументов
    («включён ли полный доступ сейчас»): её спрашивают ещё раз под замком — так запуск окна, начатый до выключения, не
    запишет Google после того, как выключение уже убрало его.

    Свои записи пульт помнит в ``.gas_pult_mcp_synced.json`` (имя → отпечаток). Записи, добавленные человеком в ``agy``
    руками, не трогаем: с тем же именем — не перезаписываем; запись пульта, которую человек потом правил, не
    удаляем. Выключили перенос или сервер стал Google — убираем только то, что записал пульт и что не менялось.
    ``enabled=False`` — ничего не писать, кроме такого снятия. Возвращает число перенесённых."""
    still = full if callable(full) else None
    full = bool(still() if still else full) and claude_home is None     # у участника «полного доступа» нет (mcp_plan)

    def plan(on_full: bool) -> dict:
        if on_full:
            return mcp_plan(claude_home, path, full=True)[0]
        return mcp_plan(claude_home, path)[0] if enabled else {}

    keep = plan(full)
    cfg_file = config_dir(home) / "mcp_config.json"
    marker = cfg_file.with_name(".gas_pult_mcp_synced.json")
    lock = cfg_file.with_name(".gas_pult_mcp.lock")
    if not keep and not marker.is_file() and not lock.with_name(f".{lock.name}.lock").exists():
        return 0       # нечего переносить и снимать, и замок ещё не создавали (никто не пишет) — ничего не создаём
    with store.locked(lock):                                      # бот и панель — два процесса
        if full and still is not None and not still():            # выключили, пока ждали замок
            full, keep = False, plan(False)
        try:
            raw = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else {}
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            prev: dict = {str(k): str(v) for k, v in raw.items()}
        elif isinstance(raw, list):                   # метка черновика без отпечатков: чьи записи — не известно
            prev = {n: "" for n in raw if isinstance(n, str)}
        else:
            prev = {}                                 # повреждена — как будто её нет
        if not keep and not prev:
            return 0
        try:
            cur = json.loads(cfg_file.read_text(encoding="utf-8")) if cfg_file.is_file() else {}
        except (OSError, ValueError):
            cur = {}
        cur = cur if isinstance(cur, dict) else {}
        existing = dict(cur["mcpServers"]) if isinstance(cur.get("mcpServers"), dict) else {}
        mine: dict = {}
        for gone in set(prev) - set(keep):
            if gone not in existing:
                continue
            if prev[gone]:
                if _fp(existing[gone]) in prev[gone].split(","):          # наша запись, и её не правили
                    existing.pop(gone)
            elif google_why(gone, existing[gone] if isinstance(existing[gone], dict) else {}) not in (None, BAD_URL):
                existing.pop(gone)                                      # старая метка: убираем только то, что Google
        for name, conv in keep.items():
            if name in existing and name not in prev:             # такое имя человек завёл сам — не затираем
                continue
            if name in existing and _fp(existing[name]) not in prev.get(name, "").split(","):
                continue                                          # запись пульта правили руками — оставляем как есть
            existing[name] = conv
            mine[name] = _fp(conv)
        cur["mcpServers"] = existing
        # метка — сначала с запасом (старые и новые записи), потом конфиг, потом точная метка: сбой записи на любом шаге
        # не оставит запись пульта без метки (иначе при выключении Google остался бы «ручной» записью)
        both = {n: ",".join([*([prev[n]] if prev.get(n) else []), fp]) if prev.get(n) not in (None, fp) else fp
                for n, fp in mine.items()}                         # обновляемая запись — старый и новый отпечаток
        write_private(marker, json.dumps({**prev, **both}, ensure_ascii=False, sort_keys=True))
        write_private(cfg_file, json.dumps(cur, ensure_ascii=False, indent=2) + "\n")
        write_private(marker, json.dumps(mine, ensure_ascii=False, sort_keys=True))
        return len(mine)


# ---------- вопросы о безопасном: хук пульта и свой режим ``auto`` ----------
def sync_hook(home: Path | None = None) -> bool:
    """Записать хук пульта (``approve_hook``) в ``hooks.json``. Чужие хуки в файле остаются; нечитаемый файл не трогаем:
    тогда программа просто спрашивает, как раньше. True — хук на месте."""
    from gas_pult import approve_hook
    f = Path(os.environ.get("GAS_PULT_AGY_HOOKS") or config_dir(home) / "hooks.json")      # переменная — для тестов
    mine = approve_hook.entry()
    with store.locked(f.with_name(".gas_pult_mcp.lock")):
        try:
            cur = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
        except (OSError, ValueError):
            return False
        if not isinstance(cur, dict):
            return False
        if cur.get(approve_hook.NAME) != mine:
            write_private(f, json.dumps({**cur, approve_hook.NAME: mine}, ensure_ascii=False, indent=2) + "\n")
    return True


USERNS = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
APPARMOR = Path("/etc/apparmor.d")


def auto_mode(binary: str = "") -> dict:
    """Доступен ли ``agy`` его режим ``auto`` (сам решает о безопасном): {ok, why}. Режиму нужна песочница ядра. Ubuntu
    с 23.10 запрещает её программам без профиля AppArmor. Общее «разрешить всем» (``sysctl … = 0``) обновление системы
    возвращает назад: так 15.12 все новые окна снова начали спрашивать о каждой команде. Держится только профиль на
    саму программу — ``tools/apparmor/agy``."""
    try:
        closed = USERNS.read_text().strip() == "1"
    except OSError:
        return {"ok": True, "why": ""}                          # такого запрета в этой системе нет
    if not closed:
        return {"ok": True, "why": ""}
    b = binary or find_binary()
    names = {b, os.path.realpath(b)} if b else set()
    for f in APPARMOR.glob("*") if APPARMOR.is_dir() else ():
        with contextlib.suppress(OSError, UnicodeDecodeError):
            if f.is_file() and "userns" in (t := f.read_text(encoding="utf-8")) and (
                    any(n in t for n in names) or re.search(r"^profile\s+\S+\s+\S*/bin/agy\b", t, re.M)):
                return {"ok": True, "why": ""}
    return {"ok": False, "why": "userns"}


def auto_fix() -> str:
    """Команда владельцу (нужен sudo): поставить профиль песочницы. Выполняет только он, в терминале."""
    f = Path(__file__).resolve().parents[2] / "tools" / "apparmor" / "agy"
    return f"sudo install -m 644 {f} /etc/apparmor.d/agy && sudo apparmor_parser -r /etc/apparmor.d/agy"


def trust_settings(path: str) -> str:
    """JSON для ``agy --settings``: папка окна доверенная — вопрос «доверять папке?» не появится. Только на этот запуск:
    ``settings.json`` человека пульт не меняет (проверено 08.12: ``agy --settings '{"trustedWorkspaces":[…]}'``)."""
    real = os.path.realpath(path) if path else ""
    return json.dumps({"trustedWorkspaces": [real]} if real else {}, ensure_ascii=False, separators=(",", ":"))
