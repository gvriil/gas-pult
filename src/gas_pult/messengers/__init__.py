"""Мессенджеры «как пользователь» (решение владельца 22.11, вариант А — человек решает сам): Telegram, Signal, WhatsApp.

Устройство (docs/MESSENGERS.md):
- каждый мост — отдельный процесс ``python -m gas_pult.messengers.host <svc>`` с unix-сокетом ``host.sock`` в папке
  данных человека; запускается по первому запросу и сам выключается после ``IDLE`` секунд без запросов;
- внешние программы — Telethon (Python), signal-cli, Node + Baileys — ставит человек сам (команды — в ``need_install``);
- перед первым запуском — выбор человека (``consent``): Telegram — экран согласия по п. 1.5 условий Telegram API,
  Signal и WhatsApp — экран «Неофициальный способ… Решаете вы». Без записи выбора мост не стартует (``spawn``);
- читать — свободно; отправить людям — только черновиком (``connectors/_core.propose``) и после «Да» в панели:
  у моста нет операции «отправить текст», есть только ``apply <id черновика>`` (``_core.take_confirmed``);
- сессии, ключи и входящие — файлы 0600 в папке 0700 (``root``); в ответы API, журнал и git они не попадают.
MAX не подключается: вход пользователем запрещён соглашением (п. 4.3.7, 4.4) — в каталоге только строка.
Только стандартная библиотека.
"""

from __future__ import annotations

import contextlib
import contextvars
import fcntl
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from gas_pult import jsonl
from gas_pult.config import write_private

IDLE = 600                                   # 10 минут без запросов — мост выключается
INBOX_MAX = 2000                             # строк во входящих на диске (старое отрезается; история — до 30 на чат)
SRC = Path(__file__).resolve().parents[2]    # папка src: PYTHONPATH процесса моста
TELETHON = "telethon==1.45.0"
PYMAX = "maxapi-python==2.5.0"                       # неофициальный веб-клиент MAX (maxweb.py), закреплён
BAILEYS = "@whiskeysockets/baileys@7.2.4"            # 7.0.0-rc14 WhatsApp отклоняет (405), 20.12
WA_NODE = Path(__file__).with_name("wa_node")        # package.json и замок: Baileys и всё, что он тянет, — точно
SIGNAL_CLI = "0.14.11"

# Каталог: что показывает панель. ``risk`` — экран «Неофициальный способ», ``consent`` — экран согласия Telegram.
CATALOG = [
    {"id": "telegram", "title": "Telegram", "about": "Ваш аккаунт: читать чаты, отвечать — после вашего «Да»",
     "how": "Вход по номеру и коду из Telegram.", "kind": "consent"},
    # Решение 0014 (фаза теста): ограничения поставщиков сняты до отмашки владельца — Signal и личный WhatsApp
    # подключаются как связанные устройства (вход: код или переход в приложение на этом же телефоне, либо QR).
    {"id": "signal", "title": "Signal",
     "about": "Ваш аккаунт как связанное устройство: читать чаты, отвечать — после «Да»",
     "how": "Откройте ссылку на этом телефоне (Signal подтвердит привязку) или отсканируйте QR другим устройством.",
     "kind": "risk"},
    {"id": "whatsapp", "title": "WhatsApp (личный)",
     "about": "Ваш аккаунт как связанное устройство: читать чаты, отвечать — после «Да»",
     "how": "На этом телефоне — вход по коду из 8 знаков (номер → код → ввести в WhatsApp); с компьютера — QR.",
     "kind": "risk"},
    # VK и MAX — по официальным API с ключом (tokenbot.py). Личные аккаунты: VK не выдаёт новым приложениям право
    # «messages» для ключа пользователя, у MAX API личного аккаунта нет (ссылки — в tokenbot.py и docs/MESSENGERS.md).
    # Личный MAX — как устройство по QR (веб-клиент MAX, неофициально; решение владельца 20.12 и 0014).
    {"id": "maxweb", "title": "MAX (личный аккаунт)",
     "about": "Ваш аккаунт как веб-устройство: читать чаты, отвечать — после «Да»",
     "how": "QR на экране: MAX → Устройства → Привязать устройство; на одном телефоне — откройте ссылку в MAX.",
     "kind": "risk"},
    {"id": "vk", "title": "VK (сообщество)", "about": "Сообщения вашего сообщества: читать, отвечать — после «Да»",
     "how": "Ключ доступа сообщества с правом «Сообщения» — один раз вставить; дальше пульт слушает входящие сам.",
     "kind": "token"},
    {"id": "vk-personal", "title": "VK (личный аккаунт)", "about": "Недоступно: VK не даёт новым приложениям доступ",
     "how": "Право «messages» для ключа пользователя новым приложениям не выдаётся "
            "(dev.vk.com/ru/reference/access-rights). Используйте сообщество.", "kind": "off"},
    {"id": "max", "title": "MAX (бот)", "about": "Бот вашей организации: читать, отвечать — после «Да»",
     "how": "Токен бота из кабинета MAX для партнёров (ИП, самозанятый или организация РФ) — один раз вставить. "
            "API личного аккаунта у MAX нет.", "kind": "token"},
]
SERVICES = ("telegram", "signal", "whatsapp", "vk", "max", "maxweb")
OFF: tuple = ()                                       # каналы, закрытые для новой привязки (0014: таких нет)
TITLES = {c["id"]: c["title"] for c in CATALOG}

# Тексты экранов выбора: версия — в записи выбора (поменяли текст — человек решает заново).
CONSENT_TEXT = {
    "telegram": ("Модель будет читать переписку в чатах, которые вы откроете ей. По условиям Telegram для ИИ "
                 "(п. 1.5 Telegram API Terms) нужно явное согласие собеседников этого чата — спросите их. "
                 "Отправить сообщение модель может только черновиком и только после вашего «Да» в панели."),
    "signal": ("Пульт подключается к вашему Signal как ещё одно связанное устройство. Модель читает чаты, "
               "отправить может только после вашего «Да». «Отключить» стирает вход с сервера."),
    "maxweb": ("Пульт подключается к вашему MAX как ещё одно веб-устройство. Модель читает чаты, отправить может "
               "только после вашего «Да». «Отключить» стирает вход с сервера; переписка остаётся."),
    "vk": ("Пульт читает сообщения вашего сообщества VK и готовит ответы; отправить может только после вашего «Да». "
           "Ключ сообщества хранится на сервере в закрытом файле; «Отключить» его стирает."),
    "max": ("Пульт читает сообщения вашего бота MAX и готовит ответы; отправить может только после вашего «Да». "
            "Токен бота хранится на сервере в закрытом файле; «Отключить» его стирает."),
    "whatsapp": ("Пульт подключается к вашему WhatsApp как ещё одно связанное устройство. Модель читает чаты, "
                 "отправить может только после вашего «Да». «Отключить» стирает вход с сервера."),
}
CONSENT_VER = "2026-12-20"
# Telegram уже подключён для агентов (connectors/tgself_mcp.py): пульт показывает его через тот же вход (01.01).
SHARED_TEXT = ("Telegram уже подключён для ваших агентов. Пульт покажет чаты через тот же вход: номер и код не нужны. "
               "Отправить сообщение можно только после вашего «Да».")
SHARED_WHO = "тот же вход, что у агентов"
_CHAT = re.compile(r"^[\w@.:+-]{1,80}$")


class ConsentRequired(RuntimeError):
    """Человек не сделал выбор на экране предупреждения — мост не стартует."""


class NotInstalled(RuntimeError):
    """Нет внешней программы (Telethon, signal-cli, Node + Baileys) — панель показывает команду установки."""


class BridgeError(RuntimeError):
    """Мост не ответил или ответил ошибкой — понятный текст для человека."""


# ---------- папки и файлы ----------
# Данные (сессии, ключи, переписка) — у каждого человека свои: ``<данные пульта>/people/<uid>/messengers`` (участник и
# админ), у владельца — ``<данные пульта>/messengers``. Программы (Baileys, signal-cli, venv Telethon/PyMax) — общие,
# в папке владельца (``shared_root``): ставятся один раз на сервер. Человек выбирается ``person(...)`` на время запроса.
_PERSON: contextvars.ContextVar[Path | None] = contextvars.ContextVar("msg_person", default=None)


def _mk(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    d.chmod(0o700)
    return d


def shared_root() -> Path:
    """Общие программы мостов: ``GAS_MSG_PROGRAMS``, иначе ``GAS_MSG_DIR`` или ``<данные пульта>/messengers``."""
    env = os.environ.get("GAS_MSG_PROGRAMS") or os.environ.get("GAS_MSG_DIR")
    if env:
        return _mk(Path(env).expanduser())
    from gas_pult import config
    return _mk(config.data_dir() / "messengers")


def root() -> Path:
    """Папка данных мостов этого человека: ``people/<uid>/messengers`` (внутри ``person(...)``), иначе ``GAS_MSG_DIR``
    или ``<данные пульта>/messengers`` (0700)."""
    who = _PERSON.get()
    if who is not None:
        return _mk(who / "messengers")
    env = os.environ.get("GAS_MSG_DIR")
    if env:
        return _mk(Path(env).expanduser())
    return shared_root()


def person_dir(data: Path, uid) -> Path:
    """Папка человека ``<данные>/people/<uid>`` (uid — только цифры Telegram ID)."""
    if not re.fullmatch(r"\d{1,20}", str(uid)):
        raise ValueError("нет такого человека")
    return Path(data) / "people" / str(uid)


SPACES = "space-channels"                    # каналы пространств: ``<данные>/space-channels/<имя>`` (28.12)
SPACE_ID = "s:"                              # «кто» для ``person``: ``s:<имя пространства>``


def space_id(slug: str) -> str:
    return SPACE_ID + slug


def space_dir(data: Path, slug: str) -> Path:
    from gas_pult import tenants
    return Path(data) / SPACES / tenants.check_slug(slug)


def space_slug() -> str:
    """Имя пространства, если папки выбраны для него (``person(data, "s:<имя>")``), иначе пусто."""
    b = _PERSON.get()
    return b.name if b is not None and b.parent.name == SPACES else ""


@contextlib.contextmanager
def person(data: Path, uid):
    """На время запроса все папки мостов и почты — этого человека; ``uid`` ``None`` — владелец (как раньше);
    ``s:<имя>`` — каналы пространства: они общие для людей и агента этого пространства, другим не видны."""
    if isinstance(uid, str) and uid.startswith(SPACE_ID):
        base = space_dir(data, uid[len(SPACE_ID):])
    else:
        base = None if uid is None else person_dir(data, uid)
    from gas_pult.connectors import _core
    tok, net = _PERSON.set(base), _core.PUBLIC_ONLY.set(base is not None and base.parent.name == SPACES)
    try:
        yield
    finally:
        _core.PUBLIC_ONLY.reset(net)
        _PERSON.reset(tok)


def person_base() -> Path | None:
    """Папка человека внутри ``person(...)``; у владельца — ``None``."""
    return _PERSON.get()


def confirm_dir() -> Path:
    """Папка подтверждённых черновиков мостов пространства (рядом с его каналами, 0700)."""
    return _mk(_PERSON.get() / "confirm")


def svc_dir(svc: str) -> Path:
    if svc not in SERVICES:
        raise ValueError("нет такого мессенджера")
    d = root() / svc
    d.mkdir(exist_ok=True, mode=0o700)
    d.chmod(0o700)
    return d


def acquire_lock(d: Path):
    """Замок на папку входа моста: один процесс ``host`` на папку. Два моста на одном входе WhatsApp выбивают друг друга
    (25.12: 1 313 обрывов «440 conflict» за 90 минут), а второй ещё и стирал ``host.sock`` первого. Возвращает открытый
    файл замка (держать до выхода процесса) или ``None``, если мост этой папки уже работает."""
    f = os.fdopen(os.open(d / "host.lock", os.O_RDWR | os.O_CREAT, 0o600), "r+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    f.seek(0)
    f.truncate()
    f.write(str(os.getpid()))
    f.flush()
    return f


LINK_FILE = "link.json"
CONFLICT_COOLDOWN = 600                      # с: после «440» заново не подключаемся без команды человека


def link_state(d: Path) -> dict:
    """Состояние входа моста: ``{"state": "conflict"|"login"|"", "at": время, "code": "…"}`` (файл 0600)."""
    x = read_json(d / LINK_FILE, {})
    return x if isinstance(x, dict) else {}


def set_link_state(d: Path, state: str = "", **extra) -> None:
    """Записать состояние входа; пустое — убрать файл."""
    if not state:
        (d / LINK_FILE).unlink(missing_ok=True)
        return
    write_private(d / LINK_FILE, json.dumps({"state": state, "at": time.time(), **extra}, ensure_ascii=False))


def login_lost(svc: str) -> bool:
    """Сервис сам отозвал вход (MAX): данные входа на месте, но связи не будет, пока человек не войдёт заново. Мост
    записал это в ``link.json`` и ждёт: будить и переподключать его незачем. Вход Telegram, общий с агентами, сюда не
    входит: его состояние проверяет сам мост."""
    return link_state(svc_dir(svc)).get("state") == "login" and not agents_login(svc)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def mask(who: str) -> str:
    """Номер или имя для экрана: «+7 *** ***-45-67» — последние 4 знака, остальное скрыто."""
    s = re.sub(r"\s", "", str(who or ""))
    return ("*** " + s[-4:]) if len(s) > 4 else "***"


# ---------- выбор человека ----------
def consent(svc: str, by, accepted: bool) -> dict:
    """Записать выбор человека: время, кто, версия текста. «Отмена» — запись снимается, мост останавливается."""
    f = svc_dir(svc) / "consent.json"
    if not accepted:
        f.unlink(missing_ok=True)
        stop(svc)
        return {"ok": True, "consented": False}
    rec = {"svc": svc, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "by": str(by or ""), "ver": CONSENT_VER,
           "text": SHARED_TEXT if agents_login(svc) else CONSENT_TEXT[svc]}
    write_private(f, json.dumps(rec, ensure_ascii=False, indent=1))
    return {"ok": True, "consented": True, "at": rec["at"]}


def consented(svc: str) -> dict | None:
    rec = read_json(svc_dir(svc) / "consent.json")
    return rec if isinstance(rec, dict) and rec.get("ver") == CONSENT_VER else None


def agents_login(svc: str) -> bool:
    """Telegram владельца уже подключён для агентов (``connectors/tgself_mcp.py``): второй вход пульту не нужен, он
    ходит через тот же, по очереди (``tg.py``). Только у самого владельца: папка мостов — ровно его
    ``<данные>/messengers``; участник, пространство и процессы их мостов чужой вход не получают. Свой завершённый
    вход пульта важнее."""
    if svc != "telegram" or _PERSON.get() is not None:
        return False
    from gas_pult import config
    if root() != config.data_dir() / "messengers":
        return False
    own = read_json(svc_dir(svc) / "account.json")
    if isinstance(own, dict) and own.get("connected"):
        return False
    from gas_pult.connectors import tgself_mcp as T
    s = T.session_file()
    return s.with_name(s.name + ".session").is_file() and T.config_file().is_file()


# ---------- внешние программы ----------
def telethon_python() -> str:
    """Python с Telethon: ``GAS_MSG_TELETHON_PY``, свой venv в папке данных или этот же Python (если пакет есть)."""
    env = os.environ.get("GAS_MSG_TELETHON_PY")
    if env:
        return env
    if agents_login("telegram"):                 # файл входа общий с агентами — и Telethon тот же
        from gas_pult.connectors import tgself_mcp as T
        if (py := T.base() / "venv" / "bin" / "python").is_file():
            return str(py)
    own = shared_root() / "telegram" / "venv" / "bin" / "python"
    if own.is_file():
        return str(own)
    if importlib.util.find_spec("telethon"):
        return sys.executable
    return ""


def maxweb_python() -> str:
    """Python с PyMax (MAX web): ``GAS_MSG_MAXWEB_PY``, свой venv в папке данных или этот же Python."""
    env = os.environ.get("GAS_MSG_MAXWEB_PY")
    if env:
        return env
    own = shared_root() / "maxweb" / "venv" / "bin" / "python"
    if own.is_file():
        return str(own)
    try:
        return sys.executable if importlib.util.find_spec("pymax") else ""
    except ValueError:                                  # модуль подставлен без spec (тесты)
        return sys.executable


def signal_bin() -> str:
    env = os.environ.get("GAS_MSG_SIGNAL_CLI")
    if env:
        return env
    own = shared_root() / "signal" / "bin" / "signal-cli"
    return str(own) if own.is_file() else (shutil.which("signal-cli") or "")


def node() -> str:
    return os.environ.get("GAS_MSG_NODE") or shutil.which("node") or ""


def baileys_dir() -> Path:
    return shared_root() / "whatsapp" / "node"


def has_baileys(d: Path) -> bool:
    return (d / "node_modules" / "@whiskeysockets" / "baileys").is_dir()


def need_install(svc: str) -> dict | None:
    """Чего нет на сервере: {what, cmd}. Ставит пульт сам (``install.ensure``); ``cmd`` — для справки."""
    d = shared_root() / svc
    if svc == "telegram" and not telethon_python():
        return {"what": "Telethon (Python)", "cmd": f"python3 -m venv {d}/venv && {d}/venv/bin/pip install {TELETHON}"}
    if svc == "maxweb" and not maxweb_python():
        return {"what": "PyMax (MAX web)", "cmd": f"python3 -m venv {d}/venv && {d}/venv/bin/pip install {PYMAX}"}
    if svc == "signal" and not signal_bin():
        url = (f"https://github.com/AsamK/signal-cli/releases/download/v{SIGNAL_CLI}/"
               f"signal-cli-{SIGNAL_CLI}-Linux-native.tar.gz")
        return {"what": f"signal-cli {SIGNAL_CLI}",
                "cmd": f"mkdir -p {d}/bin && curl -fsSL {url} | tar xz -C {d}/bin"}
    if svc == "whatsapp":
        if not node():
            return {"what": "Node.js 20+", "cmd": "https://nodejs.org/en/download — затем снова откройте этот экран"}
        if not has_baileys(b := baileys_dir()):
            return {"what": f"Baileys {BAILEYS.rsplit('@', 1)[1]}",
                    "cmd": f"mkdir -p {b} && cp {WA_NODE}/* {b}/ && cd {b} && npm ci --omit=dev --ignore-scripts"}
    return None


# ---------- процесс моста ----------
def sock_path(svc: str) -> Path:
    return svc_dir(svc) / "host.sock"


def _talk(sock: Path, req: dict, timeout: float) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(sock))
        s.sendall((json.dumps(req, ensure_ascii=False) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    try:
        out = json.loads(buf or b"{}")
    except ValueError:
        raise BridgeError("мост ответил непонятно") from None
    if isinstance(out, dict) and out.get("error"):
        raise BridgeError(str(out["error"]))
    return out if isinstance(out, dict) else {}


def running(svc: str) -> bool:
    """Мост запущен? Без запуска: пробуем ``ping`` по сокету."""
    p = sock_path(svc)
    if not p.exists():
        return False
    try:
        _talk(p, {"op": "ping"}, 2)
        return True
    except (OSError, BridgeError):
        return False


def command(svc: str) -> list[str]:
    py = telethon_python() if svc == "telegram" else maxweb_python() if svc == "maxweb" else sys.executable
    return [py or sys.executable, "-m", "gas_pult.messengers.host", svc]


def spawn(svc: str, wait: float = 15.0) -> None:
    """Запустить мост. Без записанного выбора человека — ``ConsentRequired``; без программы — ``NotInstalled``."""
    if not consented(svc):
        raise ConsentRequired("сначала выбор на экране предупреждения: «Подключить» или «Отмена»")
    from gas_pult.messengers import install
    install.ensure(svc)                          # нет программы или версия старая — ставим сами
    miss = need_install(svc)
    if miss:
        raise NotInstalled(f"нужно установить {miss['what']}")
    d = svc_dir(svc)
    env = {**os.environ, "GAS_MSG_DIR": str(root()), "GAS_MSG_PROGRAMS": str(shared_root()),
           "PYTHONPATH": os.pathsep.join(x for x in (str(SRC), os.environ.get("PYTHONPATH", "")) if x)}
    if space_slug():                             # черновики пространства — в его папке, не среди черновиков владельца
        env["GAS_CONFIRM_DIR"] = str(confirm_dir())
    if agents_login(svc):                        # вход занят агентом — понятный отказ, а не минута ожидания
        env.setdefault("GAS_TG_LOCK_WAIT", "20")
    log = os.open(d / "host.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        subprocess.Popen(command(svc), cwd=d, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         start_new_session=True)
    finally:
        os.close(log)
    until = time.monotonic() + wait
    while time.monotonic() < until:
        if running(svc):
            return
        time.sleep(0.1)
    raise BridgeError("мост не запустился — подробности в host.log в папке данных моста")


def call(svc: str, op: str, timeout: float = 30.0, start: bool = True, **args) -> dict:
    """Запрос к мосту; моста нет — запустить (если ``start``). Ответ — dict; ошибка — ``BridgeError``."""
    p = sock_path(svc)
    try:
        return _talk(p, {"op": op, **args}, timeout)
    except (FileNotFoundError, ConnectionRefusedError):
        if not start:
            raise BridgeError("мост не запущен") from None
    spawn(svc)
    try:
        return _talk(p, {"op": op, **args}, timeout)
    except OSError as e:
        raise BridgeError(f"мост не отвечает: {e}") from None


def stop(svc: str) -> None:
    try:
        _talk(sock_path(svc), {"op": "stop"}, 3)
    except (OSError, BridgeError):
        pass


# ---------- состояние для панели: без секретов ----------
def account(svc: str) -> dict | None:
    """Вход канала: свой (``account.json``) или общий с агентами (``agents_login``) — после выбора человека."""
    rec = read_json(svc_dir(svc) / "account.json")
    if isinstance(rec, dict) and rec.get("connected"):
        return rec
    if agents_login(svc) and consented(svc):
        return {"connected": True, "who": SHARED_WHO, "shared": True}
    return None


LAMP_LABELS = {"online": "на связи", "reconnecting": "переподключается", "login": "нужен вход",
               "attention": "нужно внимание", "off": "не подключён"}
LIVE_ASK = ("whatsapp", "maxweb")     # этих спрашиваем у моста; остальных (Telegram — тяжёлый запрос) — по процессу


def last_message(d: Path) -> float:
    """Время последнего сообщения в ``inbox.jsonl`` моста (секунды) или 0 — для «огонька» и подписи «последнее: …»."""
    return max((float(x.get("ts") or 0) for x in inbox_read(d)), default=0.0)


def lamp(svc: str) -> dict:
    """Честный статус канала для «огонька» (T591, шаг 5): ``online`` на связи · ``reconnecting`` переподключается ·
    ``login`` нужен вход (не привязан, QR или вход слетел) · ``attention`` нужно внимание (вход занят другим, «440»)
    · ``off`` не подключён. ``why`` — одной фразой, ``last_message`` — время последнего сообщения. Без секретов; у
    WhatsApp и MAX состояние спрашиваем у работающего моста (2 с), у остальных — по процессу."""
    d = svc_dir(svc)
    out = {"state": "off", "label": LAMP_LABELS["off"], "why": "", "last_message": int(last_message(d))}

    def put(st: str, why: str = ""):
        out.update(state=st, label=LAMP_LABELS[st], why=why)
        return out
    if not consented(svc):
        return out
    acc = account(svc)
    if not acc:
        return put("login", "канал выбран, но вход не выполнен — привяжите устройство")
    if acc.get("shared"):                        # вход агентов: мост встаёт по запросу, отдельного процесса не ждём
        if link_state(d).get("state") == "login":
            return put("login", "вход Telegram сбросился — попросите агента его восстановить")
        return put("online")
    if login_lost(svc):
        return put("login", "вход слетел — войдите заново, переписка останется")
    if link_state(d).get("state") == "conflict":
        return put("attention", "этот вход открыт ещё где-то (второй пульт, браузер, компьютер) — закройте лишнее и "
                                "нажмите «Переподключить»")
    if not running(svc):
        return put("reconnecting", "мост запускается — пульт поднимет его в течение минуты")
    if svc not in LIVE_ASK:
        return put("online")
    try:
        st = _talk(sock_path(svc), {"op": "status"}, 2)
    except (OSError, BridgeError):
        return put("reconnecting", "мост не ответил за 2 с")
    if st.get("open") or st.get("ready"):
        return put("online")
    if st.get("qr") or not st.get("linked", True):
        return put("login", "вход слетел — привяжите устройство заново")
    return put("reconnecting", str(st.get("error") or "связь восстанавливается"))


def state(svc: str) -> dict:
    c, acc, shared = consented(svc), account(svc), agents_login(svc)
    last = (svc_dir(svc) / "inbox.jsonl")
    out = {"id": svc, "title": TITLES[svc], "consented": bool(c), "consent_at": (c or {}).get("at", ""),
           "last_sync": int(last.stat().st_mtime) if last.is_file() else 0, "messages": len(inbox_read(svc_dir(svc))),
           "connected": bool(acc), "who": (acc or {}).get("who", ""), "running": running(svc),
           "install": need_install(svc), "text": SHARED_TEXT if shared else CONSENT_TEXT[svc], "lamp": lamp(svc)}
    if svc == "telegram":
        out["api"] = shared or (svc_dir(svc) / "api.json").is_file() or bool(app_api())   # ключей не просим
        out["allowed"] = len(allowed(svc))
    if shared:
        out["shared"] = True                     # вход общий с агентами: номер и код не нужны
    return out


# Карточка подключения (js/connectcard.js): что делает человек, 1–2 фразы на шаг; POST — ``/api/messengers/…``.
CARDS = {
    "telegram": {"steps": ["Введите номер телефона.", "Введите код из Telegram (и облачный пароль, если он есть)."],
                 "inputs": ["phone", "code", "password"], "post": ["tg/login", "tg/code", "tg/password"],
                 "url": "", "same_phone": True},
    "whatsapp": {"steps": ["Откройте WhatsApp → Связанные устройства → Привязка устройства.",
                           "Наведите камеру на QR на экране (он обновляется сам)."],
                 "inputs": [], "post": ["link"], "url": "", "same_phone": False, "qr_ttl": 20, "poll": 5,
                 "pair_experimental": True},      # вход по коду (``pair``) — запасной, причина отказа не подтверждена
    "signal": {"steps": ["Нажмите «Открыть в Signal» на этом телефоне.", "Подтвердите привязку в Signal."],
               "inputs": [], "post": ["link"], "url": "", "same_phone": True},
    "maxweb": {"steps": ["MAX → Устройства → Привязать устройство.",
                         "Наведите камеру на QR на экране (он обновляется сам)."],
               "inputs": [], "post": ["link"], "url": "", "same_phone": False, "qr_ttl": 120, "poll": 5},
    "vk": {"steps": ["Откройте сообщество → Управление → Работа с API → Ключи доступа → создайте ключ с правом "
                     "«Сообщения сообщества» (и включите Long Poll).", "Вставьте ключ сюда."],
           "inputs": ["token"], "post": ["token"], "url": "https://dev.vk.com/ru/api/community-messages/getting-started",
           "same_phone": True},
    "max": {"steps": ["В кабинете MAX для партнёров создайте бота и скопируйте токен (Чат-боты → Интеграция).",
                      "Вставьте токен сюда."],
            "inputs": ["token"], "post": ["token"], "url": "https://dev.max.ru/docs/chatbots/bots-coding/prepare",
            "same_phone": True},
}


def card(svc: str) -> dict:
    """Карточка канала: id, название, что даёт, состояние, шаги, что вводит человек, адреса. Без секретов."""
    c = next((x for x in CATALOG if x["id"] == svc), {"id": svc, "title": svc, "about": "", "kind": "off"})
    extra = CARDS.get(svc, {})
    if svc not in SERVICES:                                       # MAX: строки без моста
        return {"id": svc, "title": c["title"], "about": c["about"], "state": "unavailable", **extra}
    s = state(svc)
    if s.get("shared"):                                           # вход уже есть у агентов: одна кнопка, без номера
        extra = {**extra, "steps": ["Нажмите «Показывать в пульте»."], "inputs": [], "post": ["consent"],
                 "shared": True}
    step = ("connected" if s["connected"] else "install" if s["install"] else "consent" if not s["consented"]
            else "ready")
    keys = svc == "telegram" and not s.get("api")                 # нет ключей приложения: их задаёт владелец
    return {"id": svc, "title": c["title"], "about": c["about"], "lamp": s["lamp"],
            "state": "needs_server_keys" if keys else step,
            "who": s["who"], "last_sync": s.get("last_sync", 0), "messages": s.get("messages", 0),
            "consent": {"text": s["text"], "at": s["consent_at"]}, "install": s["install"], **extra}


def states() -> dict:
    return {"catalog": CATALOG, "services": [state(s) for s in SERVICES], "cards": [card(c["id"]) for c in CATALOG],
            "idle": IDLE}


def app_api() -> dict | None:
    """Ключи приложения Telegram, заданные один раз для сервера (человек их не вводит): ``GAS_MSG_TG_API_ID`` и
    ``GAS_MSG_TG_API_HASH`` либо файл ``telegram-app.json`` (0600) в папке настроек пульта."""
    i, h = os.environ.get("GAS_MSG_TG_API_ID", ""), os.environ.get("GAS_MSG_TG_API_HASH", "")
    if not (i and h):
        from gas_pult import config
        rec = read_json(config.config_dir() / "telegram-app.json")
        i, h = (str(rec.get("api_id", "")), str(rec.get("api_hash", ""))) if isinstance(rec, dict) else ("", "")
    ok = re.fullmatch(r"\d{3,12}", str(i)) and re.fullmatch(r"[0-9a-f]{32}", str(h))
    return {"api_id": int(i), "api_hash": str(h)} if ok else None


def save_tg_api(api_id: str, api_hash: str) -> None:
    """api_id и api_hash человека (my.telegram.org) — в файл 0600; обратно не возвращаются."""
    api_id, api_hash = str(api_id or "").strip(), str(api_hash or "").strip()
    if not re.fullmatch(r"\d{3,12}", api_id):
        raise ValueError("api_id — число со страницы my.telegram.org → API development tools")
    if not re.fullmatch(r"[0-9a-f]{32}", api_hash):
        raise ValueError("api_hash — 32 знака (цифры и буквы a–f) с той же страницы")
    write_private(svc_dir("telegram") / "api.json", json.dumps({"api_id": int(api_id), "api_hash": api_hash}))


def disconnect(svc: str) -> dict:
    """«Отключить»: остановить мост и стереть сессию и ключи (выбор человека — тоже). Накопленная переписка
    (``inbox.jsonl``, ``names.json``) остаётся — «ничего не пропадает без разрешения»; стереть её можно только
    отдельным действием с подтверждением (``erase_history``). Вход, общий с агентами, остаётся: пульт только
    перестаёт показывать этот Telegram."""
    stop(svc)
    d = svc_dir(svc)
    if agents_login(svc):
        for name in ("consent.json", "allowed.json", LINK_FILE):
            (d / name).unlink(missing_ok=True)
        return {"ok": True, "shared": True}
    for name in ("account.json", "api.json", "consent.json", "token.json", "allowed.json", "tg.session",
                 "tg.session-journal", LINK_FILE):
        (d / name).unlink(missing_ok=True)
    for sub in ("auth", "data", "work"):              # WhatsApp — файлы входа Baileys, Signal — данные signal-cli
        if (d / sub).is_dir() and not (d / sub).is_symlink():
            shutil.rmtree(d / sub, ignore_errors=True)
    return {"ok": True}


def erase_history(svc: str) -> dict:
    """Стереть накопленную переписку и имена чатов этого мессенджера — отдельная кнопка, после подтверждения."""
    d = svc_dir(svc)
    n = len(inbox_read(d))
    for name in ("inbox.jsonl", "names.json"):
        (d / name).unlink(missing_ok=True)
    return {"ok": True, "erased": n}


# ---------- какие чаты открыты модели (Telegram, п. 1.5: согласие — по конкретному чату) ----------
def allowed(svc: str) -> list[str]:
    d = read_json(svc_dir(svc) / "allowed.json", [])
    return [str(x) for x in d if _CHAT.match(str(x))] if isinstance(d, list) else []


def set_allowed(svc: str, chats: list) -> list[str]:
    ids = [str(x) for x in chats or [] if _CHAT.match(str(x))][:200]
    write_private(svc_dir(svc) / "allowed.json", json.dumps(ids))
    return ids


# ---------- входящие: файл 0600 в папке моста ----------
_late: dict[str, list[dict]] = {}            # папка → сообщения, которые не записались: допишем со следующими


def inbox_append(d: Path, items: list[dict]) -> None:
    """Дописать входящие. Сообщение с ``id`` второй раз не пишется (повторная привязка, пересылка истории — без
    дублей); строки по времени, старое отрезается по ``INBOX_MAX``. Диск не дал прочитать или записать — прежний файл
    цел, а новые ждут в памяти следующего вызова: мост от этого не останавливается и сообщений не теряет."""
    items = _late.pop(str(d), []) + items
    if not items:
        return
    f = d / "inbox.jsonl"
    try:
        rows = jsonl.rows(f, strict=True)                # не прочитался — ошибка, а не «переписки нет»
        seen = {(x.get("chat"), x.get("id")) for x in rows if x.get("id")}
        for x in items:
            key = (x.get("chat"), x.get("id"))
            if x.get("id") and key in seen:
                continue
            seen.add(key)
            rows.append(x)
        rows.sort(key=lambda x: float(x.get("ts") or 0))
        jsonl.save(f, rows[-INBOX_MAX:])
    except OSError as e:
        _late[str(d)] = items[-INBOX_MAX:]
        print(f"{d.name}: входящие не записались ({e.strerror}) — повторю со следующими", file=sys.stderr, flush=True)


KIND_TITLES = {"image": "фото", "video": "видео", "video_note": "кружок", "gif": "гифка", "voice": "голосовое",
               "audio": "аудио", "file": "файл", "sticker": "стикер", "contact": "контакт", "location": "геопозиция",
               "poll": "опрос", "other": "вложение"}


def clock(sec) -> str:
    """Секунды → «0:12» / «1:05:03»."""
    n = int(float(sec or 0))
    return f"{n // 3600}:{n % 3600 // 60:02d}:{n % 60:02d}" if n >= 3600 else f"{n // 60}:{n % 60:02d}"


def placeholder(kind: str, file: dict | None = None) -> str:
    """Подпись для сообщения без текста: «[голосовое, 0:12]», «[файл: смета.pdf]»: ни агент, ни «Сегодня» не видят
    пустоту."""
    if kind in ("", "text") or kind not in KIND_TITLES:
        return ""
    f = file if isinstance(file, dict) else {}
    parts = [KIND_TITLES[kind]]
    if f.get("name") and kind in ("file", "contact"):
        parts[0] += f": {str(f['name'])[:60]}"
    if f.get("seconds") and kind in ("voice", "audio", "video", "video_note", "gif"):
        parts.append(clock(f["seconds"]))
    return "[" + ", ".join(parts) + "]"


MEDIA_MAX = 25 * 1024 * 1024                 # вложение по запросу — не больше (защита диска и памяти ВМ)


def too_big_text(size: int) -> str:
    return f"файл {size / 1048576:.0f} МБ больше лимита {MEDIA_MAX // 1048576} МБ — скачайте его в самом WhatsApp"


def media_path(d: Path, mid: str, file: dict) -> Path:
    """Куда лягло вложение: ``<мост>/media/<id>.<расширение>`` — имя из id сообщения, без путей и чужих символов."""
    safe = "".join(c for c in str(mid) if c.isalnum())[:64] or "x"
    ext = "".join(c for c in Path(str((file or {}).get("name") or "")).suffix.lower() if c.isalnum())[:8]
    return d / "media" / (safe + ("." + ext if ext else ""))


def public_row(x: dict) -> dict:
    """Строка входящих для ответа моста и панели: без ``media`` (там ключи расшифровки — только в файле 0600),
    вместо него ``has_media``."""
    out = {k: v for k, v in x.items() if k != "media"}
    if x.get("media"):
        out["has_media"] = True
    return out


def names_read(d: Path) -> dict:
    n = read_json(d / "names.json", {})
    return n if isinstance(n, dict) else {}


def names_add(d: Path, pairs) -> None:
    """Имена контактов и групп {jid: имя} — файл 0600 в папке моста."""
    cur = names_read(d)
    new = {str(j): str(n)[:80] for j, n in pairs if j and n}
    if new and any(cur.get(j) != n for j, n in new.items()):
        cur.update(new)
        write_private(d / "names.json", json.dumps(dict(list(cur.items())[-5000:]), ensure_ascii=False))


def phones_read(d: Path) -> dict:
    n = read_json(d / "phones.json", {})
    return n if isinstance(n, dict) else {}


def phones_add(d: Path, pairs) -> None:
    """Телефон за внутренним номером WhatsApp {jid: jid с телефоном} — файл 0600 в папке моста; нужен только для
    объединения контактов (hub/signals.py)."""
    cur = phones_read(d)
    new = {str(a): str(b) for a, b in pairs if a and b and re.search(r"\d", str(b)) and str(a) != str(b)}
    if new and any(cur.get(a) != b for a, b in new.items()):
        cur.update(new)
        write_private(d / "phones.json", json.dumps(dict(list(cur.items())[-8000:])))


def chat_label(jid: str, names: dict, said: str = "") -> str:
    """Название чата для экрана: имя из контактов/группы → имя из сообщений → «Группа»/номер (маской), не голый jid."""
    jid = str(jid)
    n = names.get(jid) or said
    if n:
        return n
    if jid.endswith("@g.us"):
        return "Группа без названия"
    return mask(re.sub(r"\D", "", jid.split("@")[0])) if re.search(r"\d", jid) else "Без имени"


def inbox_read(d: Path, since: float = 0, chat: str = "") -> list[dict]:
    return [x for x in jsonl.rows(d / "inbox.jsonl")
            if float(x.get("ts") or 0) >= since and (not chat or str(x.get("chat")) == chat)]


def recent(since: float, timeout: float = 12.0, only=None) -> tuple[list[dict], list[dict]]:
    """Для «Сегодня» (brief.py) и «Входящих»: входящие подключённых мостов с ``since`` и состояние каждого. Мосты
    опрашиваются одновременно (26.12: молчащий MAX держал ленту 12 с, пока остальные ждали очереди); порядок —
    как в ``SERVICES``. Модель не участвует."""
    from concurrent.futures import ThreadPoolExecutor
    live = []
    for svc in (only or SERVICES):
        try:
            if consented(svc) and account(svc):
                live.append(svc)
        except (BridgeError, ConsentRequired, NotInstalled, OSError, ValueError):
            continue

    def one(svc):
        if login_lost(svc):                      # моста не ждём: накопленное — на диске, новое — после входа
            return svc, [{**x, "svc": svc} for x in inbox_read(svc_dir(svc), since) if not x.get("me")], \
                {"id": "msg:" + svc, "label": TITLES[svc], "state": "error", "login": True,
                 "note": "вход слетел — войдите заново в «Подключениях»"}
        try:
            got = call(svc, "inbox", timeout=timeout, since=since).get("items") or []
            return svc, [{**x, "svc": svc} for x in got if isinstance(x, dict) and not x.get("me")], \
                {"id": "msg:" + svc, "label": TITLES[svc], "state": "ok"}
        except (BridgeError, ConsentRequired, NotInstalled, OSError, ValueError) as e:
            return svc, [], {"id": "msg:" + svc, "label": TITLES[svc], "state": "error", "note": str(e)[:200]}

    if not live:
        return [], []
    with ThreadPoolExecutor(max_workers=len(live)) as ex:
        runs = [ex.submit(contextvars.copy_context().run, one, svc) for svc in live]   # человек (``person``) — в потоки
        res = [r.result() for r in runs]
    items = [x for _, got, _ in res for x in got]
    return items, [st for _, _, st in res]


def bridge_owners(data: Path) -> list:
    """У кого есть мосты: ``None`` — владелец, люди с папкой ``people/<uid>/messengers``, пространства ``s:<имя>``."""
    out: list = [None]
    base = Path(data) / "people"
    try:
        for p in sorted(base.iterdir()):
            if p.name.isdigit() and (p / "messengers").is_dir():
                out.append(int(p.name))
    except OSError:
        pass
    try:
        out += [space_id(p.name) for p in sorted((Path(data) / SPACES).iterdir()) if (p / "messengers").is_dir()]
    except OSError:
        pass
    return out


def keepalive(data: Path, only=None) -> list[str]:
    """Поднять подключённые мосты, которые не работают (после перезагрузки сервера, падения, обновления пульта): они
    не спят (``Host.keep_awake``), но сами встать не могут — запускает бот раз в минуту. Мост в «440», со
    слетевшим входом и без выбора человека не трогаем. Возвращает, что запустили («svc» или «uid:svc»); сбой одного
    не мешает остальным."""
    started = []
    for uid in bridge_owners(data) if only is None else [only]:
        with person(data, uid):
            for svc in SERVICES:
                try:
                    acc = account(svc) if consented(svc) else None
                    if not acc or acc.get("shared") or link_state(svc_dir(svc)).get("state") in ("conflict", "login"):
                        continue                      # вход агентов: мост встаёт по запросу и засыпает
                    if running(svc):
                        continue
                    spawn(svc)
                    started.append(svc if uid is None else f"{uid}:{svc}")
                except (BridgeError, ConsentRequired, NotInstalled, OSError, ValueError) as e:
                    print(f"{time.strftime('%H:%M:%S')} мост {svc}: не поднялся: {str(e)[:120]}", file=sys.stderr,
                          flush=True)
    return started


def connected() -> list[str]:
    return [s for s in SERVICES if consented(s) and account(s)]
