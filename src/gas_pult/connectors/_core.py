"""Общее ядро коннекторов пульта к сервисам бизнеса (контракт — docs/CONNECTORS.md).

Только стандартная библиотека, как ``base_mcp.py``: коннектор — один файл ``connectors/<svc>_mcp.py`` рядом с этим,
запускается ``python3 <svc>_mcp.py`` (тогда ``import _core``) или импортируется в тестах (``from . import _core``).

Что здесь:
- ``read_secret`` — ключ из файла ``~/.config/gastech-mcp/<svc>.token`` (0600) или из пути в ``GAS_<SVC>_KEY_FILE``;
- ``hide`` / ``secret_values`` — ключ (и все строковые значения JSON-файла ключа) не попадает в ответы и stderr;
- ``http`` — запрос к API: понятные ошибки 401/403/404/429, троттлинг под лимиты вендора, адрес подменяется
  ``GAS_<SVC>_BASE`` (песочница, тесты);
- ``propose`` / ``take_confirmed`` — запись только через черновик и «Да» человека в панели: «Да» хранит служба
  панели в памяти, коннектор спрашивает её перед выполнением (``approvals.py``); отметки на диске не в счёт;
- ``choose`` — новая версия черновика вместо прежней (``replaces``): человек подтверждает одну, а не каждую;
- ``settle`` — итог выполнения (пилот, Н2): ``<id>.run`` → ``.done`` после успешного вызова сервиса или ``.failed``
  с кратким текстом ошибки (без ключей). MCP-инструменты закрываются сами в ``handle``; мост и мессенджеры — вызовом;
- ``serve`` / ``main`` — MCP по stdio (JSON-RPC 2.0 построчно: initialize, tools/list, tools/call, ping).
"""

from __future__ import annotations

import contextvars
import gzip
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime
from pathlib import Path

VERSION = "1"
PROTOCOL = "2025-06-18"
HTTP_TIMEOUT = 25
SECRETS_DIR = Path.home() / ".config/gastech-mcp"
CONFIRM_DIR = Path.home() / ".local/state/gas-pult/confirm"
_ID = re.compile(r"^[0-9a-f]{12}$")
ERR_MAX = 300                   # текст ошибки в ``.failed`` — кратко: человеку в панели, не журнал
_taken = threading.local()      # какой черновик выдал take_confirmed в этом вызове инструмента (handle закроет итогом)
_version = threading.local()    # ``replaces`` этого вызова (handle); нет — черновик сделал сам человек или мост
SEPARATE = ("нет", "no")        # ``replaces`` отдельного сообщения тому же человеку
REPLACES = {"type": "string", "description": "id прежнего черновика, если это его новая версия: прежний снимется, "
                                             "человек подтвердит одну. «нет» — отдельное сообщение тому же человеку"}
_STATE = {".json": "wait", ".run": "run", ".done": "done", ".failed": "failed", ".rejected": "no", ".withdrawn": "no"}


class ToolError(Exception):
    """Понятная ошибка инструмента: уходит модели как текст с ``isError``."""


# ---------- почтовые серверы пространства: только интернет ----------
# Человек пространства вводит адрес почтового сервера сам. Соединяемся ровно с тем IP, который проверили: иначе имя
# могло бы при втором разрешении DNS указать во внутреннюю сеть сервера. Включает ``messengers.person`` (``s:<имя>``).
PUBLIC_ONLY: contextvars.ContextVar[bool] = contextvars.ContextVar("public_only", default=False)


def public_ips(host: str) -> list[str]:
    """IP сервера, если все они в интернете; иначе (внутренняя сеть, сам сервер, нет имени) — пусто."""
    try:
        got = list(dict.fromkeys(x[4][0] for x in socket.getaddrinfo(str(host), None, type=socket.SOCK_STREAM)))
        return got if all(ipaddress.ip_address(a.split("%")[0]).is_global for a in got) else []
    except (OSError, ValueError):
        return []


def _dial(host: str, port: int, timeout):
    err: OSError = OSError(f"сервер {host} не найден в интернете")
    for ip in public_ips(host):
        try:
            return socket.create_connection((ip, port), timeout)
        except OSError as e:
            err = e
    raise err


def guarded(cls):
    """Класс ``imaplib``/``smtplib``: в каналах пространства соединение — через ``_dial``; иначе сам класс."""
    if not PUBLIC_ONLY.get():
        return cls
    import imaplib
    import smtplib
    if issubclass(cls, imaplib.IMAP4):
        def _create_socket(self, timeout):
            s = _dial(self.host, self.port, timeout)
            ctx = getattr(self, "ssl_context", None)
            return ctx.wrap_socket(s, server_hostname=self.host) if ctx else s
        return type("Public" + cls.__name__, (cls,), {"_create_socket": _create_socket})

    def _get_socket(self, host, port, timeout):
        s = _dial(host, port, timeout)
        return self.context.wrap_socket(s, server_hostname=host) if isinstance(self, smtplib.SMTP_SSL) else s
    return type("Public" + cls.__name__, (cls,), {"_get_socket": _get_socket})


# ---------- секреты ----------
def read_secret(svc: str) -> str:
    """Содержимое файла ключа. Путь — ``GAS_<SVC>_KEY_FILE`` или ``~/.config/gastech-mcp/<svc>.token``."""
    p = Path(os.environ.get(f"GAS_{svc.upper()}_KEY_FILE") or SECRETS_DIR / f"{svc}.token").expanduser()
    try:
        raw = p.read_text(encoding="utf-8").strip()
    except OSError:
        raise ToolError(f"нет файла ключа {p.name} — положите его в {p.parent} (права 0600), "
                        f"см. docs/connectors/{svc}.md") from None
    if not raw:
        raise ToolError(f"файл ключа {p.name} пустой")
    return raw


def secret_values(raw: str) -> list[str]:
    """Что прятать: сам файл и, если это JSON, все его строковые значения (client_id, api_key, refresh_token…)."""
    out = [raw]
    try:
        data = json.loads(raw)
    except ValueError:
        return out
    if isinstance(data, dict):
        out += [str(v) for v in data.values() if isinstance(v, (str, int)) and len(str(v)) >= 6]
    return out


def hide(text: str, *keys: str) -> str:
    for k in sorted({k for k in keys if k and len(k) >= 4}, key=len, reverse=True):
        text = text.replace(k, "***")
    return text


# ---------- HTTP ----------
class Throttle:
    """Не больше ``n`` запросов за ``per`` секунд (скользящее окно): лимиты вендора, напр. МойСклад 45/3 с."""

    def __init__(self, n: int, per: float):
        self.n, self.per, self.t, self.lock = n, per, deque(), threading.Lock()

    def wait(self):
        with self.lock:
            now = time.monotonic()
            while self.t and now - self.t[0] >= self.per:
                self.t.popleft()
            if len(self.t) >= self.n:
                time.sleep(self.per - (now - self.t[0]))
                self.t.popleft()
            self.t.append(time.monotonic())


def base_url(svc: str, default: str) -> str:
    return (os.environ.get(f"GAS_{svc.upper()}_BASE") or default).rstrip("/")


def _unzip(raw: bytes, headers) -> bytes:
    """Ответ в gzip (МойСклад отдаёт только так и требует ``Accept-Encoding: gzip``) — распаковать."""
    if raw and (headers.get("Content-Encoding") or "").lower() == "gzip":
        try:
            return gzip.decompress(raw)
        except (OSError, EOFError):
            return b""
    return raw


def http(method: str, url: str, *, headers: dict | None = None, body=None, query: dict | None = None,
         keys: list[str] | tuple = (), throttle: Throttle | None = None, service: str = "сервис"):
    """Запрос с JSON. Возвращает разобранный JSON (или текст, если не JSON). Ошибки — ToolError без ключа."""
    if query:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method.upper(), headers={
        "Accept": "application/json", "User-Agent": "gas-pult-connector/1",
        **({"Content-Type": "application/json"} if data is not None else {}), **(headers or {})})
    if throttle:
        throttle.wait()
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
            raw = _unzip(r.read(), r.headers)
    except urllib.error.HTTPError as e:
        # сначала скрыть ключ, потом резать: иначе ключ на границе обреза утёк бы кусками
        detail = hide(_unzip(e.read(), e.headers).decode("utf-8", "replace"), *keys)[:300]
        hint = {401: " — ключ не подходит или истёк", 403: " — у ключа нет прав на это",
                404: " — не найдено", 429: " — лимит запросов, подождите"}.get(e.code, "")
        if e.code == 429 and e.headers.get("Retry-After"):
            hint += f" {e.headers['Retry-After']} с"
        raise ToolError(hide(f"{service} ответил {e.code}{hint}: {detail}", *keys)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ToolError(hide(f"{service} недоступен: {getattr(e, 'reason', e)}", *keys)) from None
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        return raw.decode("utf-8", "replace")


# ---------- запись: черновик → подтверждение человека → выполнение ----------
def _digest(action: str, params: dict) -> str:
    return hashlib.sha256(json.dumps([action, params], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _dir(svc: str) -> Path:
    d = Path(os.environ.get("GAS_CONFIRM_DIR") or CONFIRM_DIR).expanduser() / svc
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


WAITS = ("черновик: ждёт подтверждения человеком в пульте. В чате ещё раз не спрашивайте. После «Да» пульт "
         "выполнит сам или напишет сюда «Выполни его» — только тогда вызовите apply с этим id. Изменился текст — новый "
         "черновик с replaces=\"{id}\": прежний снимется")


def wanted() -> str | None:
    """Что агент сказал про прежний черновик: id, «нет» или пусто; ``None`` — черновик сделал не инструмент агента."""
    return getattr(_version, "v", None)


def recipient(params: dict) -> set[str]:
    """Кому: чат или адреса — без имён, регистра и порядка. У действия без получателя (CRM, Notion) — пусто."""
    v = params.get("chat") or params.get("chat_id") or params.get("to") or []
    got = [str(x).strip().lower() for x in (v if isinstance(v, (list, tuple)) else [v])]
    return {m[1] if (m := re.search(r"<([^<>\s]+@[^<>\s]+)>", x)) else x for x in got if x}


def body_of(params: dict) -> str:
    """Текст, который уйдёт, одной строкой; у действия без текста — пусто."""
    return " ".join(str(next((params[k] for k in ("text", "body", "message", "description") if params.get(k)), ""))
                    .split())


def when(t: float) -> str:
    """«17:05» сегодня, «31.12 17:05» в другой день."""
    at = time.localtime(t)
    return time.strftime("%H:%M" if at[:3] == time.localtime()[:3] else "%d.%m %H:%M", at)


def note(who: str = "") -> str:
    """Пометка человеку на карточке новой версии; ``who`` — прежний получатель, если он был другой."""
    return f"новая версия, прежняя{f' ({who[:80]})' if who else ''} снята"


def choose(rows: list[dict], want: str, dg: str, to: set[str]) -> tuple[dict | None, dict | None]:
    """Новый черновик агента среди прежних → (какой снять, точно такой же и уже ждёт). Решает агент: он знает, новая
    это версия или другое сообщение; не сказал — ошибка с id, началом прежнего текста и подсказкой. ``rows`` — свежие
    первыми: id, state (wait, run, done, failed, no), digest, to, text, at, near (тот же чат или неизвестно), agent
    (``False`` — написал человек), unknown.
    Одно правило для коннекторов (``propose``) и каналов пространства (``member_reply``)."""
    if want.lower() in SEPARATE:
        return None, None
    old = next((r for r in rows if r["id"] == want), None) if want else None
    if want and not old:
        raise ToolError("replaces: такого черновика здесь нет — нужен id прежнего черновика этого же сервиса; "
                        "отдельное сообщение — replaces=\"нет\"")
    if old and old["agent"] is False:
        raise ToolError("этот черновик написал сам человек — заменить его нельзя; отдельное — replaces=\"нет\"")
    if old and old["unknown"]:
        raise ToolError("неизвестно, ушла ли прежняя версия: сначала проверьте чат. Не ушла — replaces=\"нет\"")
    if old and old["state"] in ("run", "done"):
        raise ToolError(f"прежняя версия уже ушла или уходит ({old['at']}): снять её нельзя. Нужно ещё одно "
                        "сообщение — replaces=\"нет\"")
    if old and old["state"] == "no":                     # человек ответил «Нет» или её уже заменили
        old = None
    twins = [r for r in rows if r["digest"] == dg]
    if same := next((r for r in twins if r["state"] == "wait" and r["near"]), None):
        return (None if old is same else old), same
    if r := next((r for r in twins if r["state"] in ("run", "done") or r["unknown"]), None):
        how = "итог неизвестен — проверьте чат" if r["unknown"] else "уже выполнено — повторять не нужно"
        raise ToolError(f"ровно такое же действие от {r['at']}: {how}. Нужно ещё раз — replaces=\"нет\"")
    if not old and (r := next((r for r in rows if r["state"] == "wait" and r["agent"] and r["near"]
                               and r["to"] & to), None)):
        was = r["text"][:80] + ("…" if len(r["text"]) > 80 else "")
        raise ToolError(f"этому получателю уже ждёт «Да» черновик {r['id']} от {r['at']}: «{was}». Это его новая "
                        f"версия — повторите вызов с replaces=\"{r['id']}\": прежний снимется, человек подтвердит "
                        "один. Это другое сообщение — replaces=\"нет\"")
    return old, None


def _epoch(s) -> float:
    try:
        return datetime.strptime(str(s), "%Y-%m-%dT%H:%M:%S%z").timestamp()
    except ValueError:
        return 0.0


def _rows(svc: str, want: str) -> list[dict]:
    """Прежние черновики сервиса для ``choose``: ждущие и названный — любые, остальные — за сутки."""
    me, out = os.environ.get("TMUX_PANE", ""), []
    for f in _dir(svc).iterdir():
        st = _STATE.get(f.suffix)
        try:
            if not st or not _ID.match(f.stem) or f.is_symlink() or (
                    st != "wait" and f.stem != want and time.time() - f.stat().st_mtime > 86400):
                continue
        except OSError:                                  # только что решён или закрыт другим процессом
            continue
        r = load_json(f)
        if isinstance(prm := r.get("params"), dict):
            out.append({"id": f.stem, "state": st, "digest": _digest(r.get("action"), prm), "to": recipient(prm),
                        "text": body_of(prm),
                        "at": when(_epoch(r.get("finished") or r.get("created"))), "agent": r.get("agent"),
                        "near": not me or r.get("pane") in (None, "", me), "unknown": bool(r.get("unknown")),
                        "file": f, "rec": r})
    return sorted(out, key=lambda x: str(x["rec"].get("created")), reverse=True)


def _head(summary: str, params: dict) -> tuple[str, str]:
    """Подпись → («кому и что», « текст»). Где начинается текст — то же правило, что у карточки (``tail_at`` в
    drafts.py); текста в подписи нет — вся она и пусто."""
    s, b = " ".join(str(summary).split()), body_of(params)
    k = s.find(b[:40]) if b else -1
    while k >= 0 and not b.startswith(s[k:].rstrip(" …»\"")):
        k = s.find(b[:40], k + 1)
    head = s[:k].rstrip(" «\"") if k > 0 else str(summary)
    return head, s[len(head):] if k > 0 else ""


def _withdraw(f: Path) -> bool:
    """Снять прежнюю версию: файл остаётся (``.withdrawn``), в списке его нет, «Да» к нему уже не подходит."""
    try:
        f.rename(f.with_suffix(".withdrawn"))
        return True
    except OSError:
        return False


def propose(svc: str, action: str, params: dict, summary: str, pane: str | None = None) -> dict:
    """Черновик операции. Ничего не пишет в сервис: возвращает id, который человек подтверждает в пульте. Агент
    прислал новую версию — прежняя снимается (``choose``), человек видит пометку перед текстом. ``pane`` — чат
    черновика, если его знает вызывающий (мост работает внутри панели); не указан — из окружения агента."""
    pid, want, old = secrets.token_hex(6), wanted(), None
    dg = _digest(action, params)
    if want is not None:
        old, same = choose(_rows(svc, want), want, dg, recipient(params))
        if same:                                         # второй такой же не нужен: человек подтвердит один раз
            if old:
                _withdraw(old["file"])
            return {"id": same["id"], "action": action, "params": params, "summary": same["rec"].get("summary"),
                    "status": WAITS.format(id=same["id"]) + ". Такой же черновик уже ждал — второй не создан"}
    if old:
        was = "" if old["to"] == recipient(params) else _head(old["rec"].get("summary") or "", old["rec"]["params"])[0]
        head, text = _head(summary, params)
        summary = f"{head} [{note(was.split(' [новая версия')[0].rstrip(' :'))}]{text}"
    rec = {"id": pid, "svc": svc, "action": action, "params": params, "summary": summary,
           "digest": dg, "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           # из какого чата: панель покажет «Да» и вернёт туда (drafts.py)
           "pane": os.environ.get("TMUX_PANE", "") if pane is None else pane,
           "agent": want is not None, **({"replaces": old["id"]} if old else {})}
    f = _dir(svc) / f"{pid}.json"
    f.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    f.chmod(0o600)
    if old and not _withdraw(old["file"]):               # человек успел решить: вторую не подсовываем
        f.unlink(missing_ok=True)
        raise ToolError("прежнюю версию человек только что подтвердил или отклонил — новая не создана. Проверьте чат; "
                        "нужно ещё одно сообщение — replaces=\"нет\"")
    return {"id": pid, "action": action, "params": params, "summary": summary, "status": WAITS.format(id=pid)}


CONFIRM_ONLY_PANEL = "подтверждение — только кнопкой «Да» в панели Лагоды (черновик виден в «Ждут вашего «Да»»)"


def confirm(svc: str, pid: str) -> None:
    """Раньше — «Да» файлом ``.ok`` (команда или пульт). Убрано (штаб 22.11): агент от того же пользователя Linux
    мог вызвать это сам. «Да» — только в панели, сессией человека (``approvals.py``)."""
    raise ToolError(CONFIRM_ONLY_PANEL)


def _panel_ok(svc: str, pid: str, digest: str) -> bool:
    """Спросить службу панели: человек нажал «Да» ровно на этот черновик? Одноразово. Пространство — своим токеном
    моста (``GAS_PULT_BRIDGE_TOKEN_FILE``), владелец — ``bridge-local.token`` из папки данных пульта."""
    url = os.environ.get("GAS_PULT_PANEL_URL", "http://127.0.0.1:8765").rstrip("/") + "/api/drafts/check"
    space = os.environ.get("GAS_PULT_BRIDGE_TOKEN_FILE", "")
    own = os.environ.get("GAS_PULT_LOCAL_TOKEN_FILE") or str(
        Path(os.environ.get("GAS_PULT_DATA_DIR") or Path.home() / ".local/share/gas-pult") / "bridge-local.token")
    try:
        tok = Path(space or own).read_text(encoding="utf-8").strip()
    except OSError:
        return False
    head = {"Content-Type": "application/json", ("X-GP-Space-Token" if space else "X-GP-Local"): tok}
    req = urllib.request.Request(url, json.dumps({"svc": svc, "id": pid, "digest": digest}).encode(), head)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read() or b"{}").get("ok") is True
    except (OSError, ValueError):
        return False


def _load(svc: str, pid: str) -> dict:
    if not _ID.match(str(pid)):
        raise ToolError("неверный id черновика")
    f = _dir(svc) / f"{pid}.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ToolError(f"черновик не найден ({_gone(svc, pid)})") from None


def _gone(svc: str, pid: str) -> str:
    """Куда делся черновик: после «Да» панель выполняет сама, и агент не должен отправлять второй раз."""
    why = {".done": "уже выполнен — повторять не нужно", ".run": "уже выполняется — повторять не нужно",
           ".failed": "выполнить не удалось — «Повторить» нажимает человек", ".rejected": "человек ответил «Нет»",
           ".withdrawn": "его заменила новая версия"}
    return next((t for x, t in why.items() if (_dir(svc) / f"{pid}{x}").exists()), "или уже выполнен")


def take_confirmed(svc: str, pid: str, need_flag: bool = True, approve=None) -> dict:
    """Черновик к выполнению — только если запись включена (``GAS_<SVC>_WRITE=1``) и человек подтвердил ровно его.
    Одноразово: после выдачи черновик помечается выполненным. ``need_flag=False`` — без флага записи: мост на Маке
    (запись включает сам человек разрешением macOS, каждое действие — его «Да»). ``approve(svc, id, отпечаток)`` —
    проверка «Да» в том же процессе (мост в службе панели); без неё — запрос к службе панели."""
    if need_flag and os.environ.get(f"GAS_{svc.upper()}_WRITE", "0") != "1":
        raise ToolError(f"запись выключена (GAS_{svc.upper()}_WRITE=0): коннектор работает только на чтение")
    rec = _load(svc, pid)
    dg = _digest(rec["action"], rec["params"])
    if not (approve or _panel_ok)(svc, pid, dg):
        raise ToolError("нет подтверждения человека для этого черновика — покажите его человеку: «Да» — в панели "
                        "Лагоды («Ждут вашего «Да»»). Отметки на диске и команды подтверждения не действуют")
    d = _dir(svc)
    try:
        (d / f"{pid}.json").rename(d / f"{pid}.run")     # выполняется: второй раз не выдать; итог — settle (Н2)
    except OSError:                                      # пока спрашивали «Да», черновик сняли или отклонили
        raise ToolError(f"черновик не найден ({_gone(svc, pid)})") from None
    _taken.v = (svc, pid)
    return rec


def settle(svc: str, pid: str, error: str | None = None, result: str | None = None,
           unknown: bool = False) -> None:
    """Итог подтверждённого действия. Успех — ``.run`` → ``.done``; ошибка — ``.failed`` с кратким текстом (панель
    покажет «Не удалось» и «Повторить»). Раньше ``.done`` ставился до вызова сервиса — упавшая отправка терялась."""
    if not _ID.match(str(pid)):
        return
    d = _dir(svc)
    f = d / f"{pid}.run"
    try:
        rec = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    rec["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    unknown = unknown or bool(error and "НЕИЗВЕСТНО" in str(error))
    if unknown:                                          # итог неизвестен: «Повторить» закрыто
        rec["unknown"] = True
    rec.pop("raw", None)                                 # тело письма нужно лишь для восстановления
    if error is not None:
        rec["error"] = " ".join(str(error).split())[:ERR_MAX] or "ошибка без текста"
    elif result:
        rec["result"] = str(result)[:1200]               # ответ сервиса как есть: статус — из записи
    out = d / f"{pid}.{'failed' if error is not None else 'done'}"
    tmp = d / f".{pid}.tmp"
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.rename(out)
    f.unlink(missing_ok=True)


def stage(svc: str, pid: str, name: str, **kw) -> None:
    """Отметка шага в ``.run`` (до сети, после приёма сервером…): по ней восстановление после обрыва решает, можно ли
    безопасно продолжить и НЕЛЬЗЯ ли отправлять снова. Сбой записи отметки отправку не останавливает."""
    if not _ID.match(str(pid)):
        return
    f = _dir(svc) / f"{pid}.run"
    try:
        rec = json.loads(f.read_text(encoding="utf-8"))
        rec.update(stage=name, stage_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"), **kw)
        tmp = f.with_name(f".{pid}.stage")
        tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.rename(f)
    except (OSError, ValueError):
        pass


def orphans(older: float = 60.0) -> list[tuple[str, str, dict]]:
    """``.run`` старше ``older`` секунд: выполнение оборвано (перезапуск панели, падение) — нужно разобрать."""
    root = Path(os.environ.get("GAS_CONFIRM_DIR") or CONFIRM_DIR).expanduser()
    out = []
    for f in sorted(root.glob("*/*.run")):
        try:
            if f.is_symlink() or time.time() - f.stat().st_mtime < older or not _ID.match(f.stem):
                continue
            out.append((f.parent.name, f.stem, json.loads(f.read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            continue
    return out


def requeue(svc: str, pid: str) -> bool:
    """``.run`` → ``.json``: до сети дело не дошло, черновик снова ждёт «Да» (дубля нет)."""
    d = _dir(svc)
    try:
        (d / f"{pid}.run").rename(d / f"{pid}.json")
        return True
    except OSError:
        return False


def fail_pending(svc: str, pid: str, error: str) -> None:
    """Исполнитель не смог даже взять черновик (мост не запущен…): «Не удалось» и «Повторить» вместо тишины."""
    d = _dir(svc)
    try:
        (d / f"{pid}.json").rename(d / f"{pid}.run")
    except OSError:
        return
    settle(svc, pid, error=error)


# ---------- MCP по stdio ----------
def _text(v) -> str:
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, indent=1)


def _is_draft(name: str) -> bool:
    return "_propose_" in name or name.endswith("_draft")       # имена инструментов — docs/CONNECTORS.md


def _shown(t: dict) -> dict:
    """Инструмент для модели: без ``fn``; у черновиков — ещё необязательный ``replaces``."""
    out = {k: v for k, v in t.items() if k != "fn"}
    if _is_draft(t["name"]):
        sch = out.get("inputSchema") or {"type": "object"}
        out["inputSchema"] = {**sch, "properties": {**(sch.get("properties") or {}), "replaces": REPLACES}}
    return out


def handle(server: dict, msg: dict) -> dict | None:
    mid, method = msg.get("id"), msg.get("method", "")
    if mid is None:
        return None

    def ok(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    if method == "initialize":
        ver = str((msg.get("params") or {}).get("protocolVersion") or PROTOCOL)
        return ok({"protocolVersion": ver, "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": server["name"], "version": VERSION},
                   "instructions": server["instructions"]})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [_shown(t) for t in server["tools"]]})
    if method == "tools/call":
        p = msg.get("params") or {}
        tool = next((t for t in server["tools"] if t["name"] == p.get("name")), None)
        if not tool:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "нет такого инструмента"}}
        _taken.v = None
        try:
            args = dict(p.get("arguments") or {})
            if _is_draft(tool["name"]):
                _version.v = str(args.pop("replaces", "") or "").strip()
            text, err = _text(tool["fn"](args)), False
        except ToolError as e:
            text, err = str(e), True
        except (ValueError, TypeError, KeyError) as e:
            text, err = f"неверные параметры или неожиданный ответ сервиса: {e}", True
        except BaseException as e:                       # неожиданная ошибка: итог черновика — «не удалось»
            if (t := getattr(_taken, "v", None)) is not None:
                _taken.v = None
                settle(*t, error=f"{type(e).__name__}")
            raise
        finally:
            _version.v = None
        try:
            keys = server.get("keys", list)()
        except ToolError:
            keys = []
        if (t := getattr(_taken, "v", None)) is not None:   # подтверждённый черновик: .done или .failed (Н2)
            _taken.v = None
            settle(*t, error=hide(text, *keys) if err else None, result=None if err else hide(text, *keys))
        return ok({"content": [{"type": "text", "text": hide(text, *keys)}], "isError": err})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"метод не поддерживается: {method}"}}


def serve(server: dict, inp=None, out=None):
    inp, out = inp or sys.stdin, out or sys.stdout
    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "не JSON"}}
        else:
            resp = handle(server, msg) if isinstance(msg, dict) else None
        if resp is not None:
            out.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out.flush()


def main(server: dict, svc: str, argv: list[str] | None = None) -> int:
    """Без аргументов — MCP-сервер. ``confirm`` больше нет: «Да» — только в панели."""
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["confirm"]:                     # убрано (штаб 22.11): «Да» — только в панели
        print(CONFIRM_ONLY_PANEL, file=sys.stderr)
        return 2
    if argv:
        print(f"использование: {svc}_mcp.py (без аргументов — MCP-сервер)", file=sys.stderr)
        return 2
    serve(server)
    return 0


# ---------- данные Google в папках ключей ----------

def load_json(f) -> dict:
    try:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def gmail_box(box: dict) -> bool:
    """Ящик Google: сервер Gmail (в том числе свой домен в Google Workspace) или адрес @gmail.com."""
    host, user = str(box.get("host") or "").lower(), str(box.get("user") or "").lower()
    return host.endswith(("gmail.com", "googlemail.com")) or user.endswith(("@gmail.com", "@googlemail.com"))


def google_calendar(cal: dict) -> bool:
    host = (urllib.parse.urlsplit(str(cal.get("url") or "")).hostname or "").lower()
    return cal.get("google") is True or host == "google.com" or host.endswith((".google.com", ".googleapis.com"))


def _account_zdr(env) -> bool:
    """Свежая строка «ZDR аккаунта OpenRouter: ✓» в ``<данные пульта>/openrouter-zdr.md`` (как base_mcp.account_zdr)."""
    f = Path(env.get("GAS_PULT_DATA_DIR") or Path.home() / ".local/share/gas-pult") / "openrouter-zdr.md"
    try:
        if time.time() - f.stat().st_mtime > 8 * 86400:
            return False
        lines = [x for x in f.read_text(encoding="utf-8").splitlines() if "ZDR аккаунта OpenRouter" in x]
    except (OSError, ValueError):
        return False
    return bool(lines) and lines[-1].split("OpenRouter", 1)[1].lstrip(":* ").startswith("✓")


def window_learns(env=None) -> str | None:
    """Почему модели этого окна нельзя данные Google; None — можно. То же правило, что base_mcp.learns_on_data:
    коннектору ядро пульта импортировать нельзя (tests/test_module_boundaries.py), совпадение держит тест."""
    env = os.environ if env is None else env
    keys = ("GAS_PULT_MODEL", "OPENROUTER_MODEL", "ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL",
            "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_SMALL_FAST_MODEL",
            "CLAUDE_CODE_SUBAGENT_MODEL")
    models = [m for k in keys if (m := str(env.get(k) or "").strip().lower())]
    base = str(env.get("ANTHROPIC_BASE_URL") or env.get("OPENAI_BASE_URL") or "").lower()
    openrouter = "openrouter" in base or bool(env.get("OPENROUTER_MODEL"))
    ok = "1" in (env.get("GAS_GOOGLE_OK"), env.get("GAS_CAL_GOOGLE_OK")) or (openrouter and _account_zdr(env))
    if bad := next((m for m in models if ":free" in m), None):
        return f"бесплатная модель «{bad}» может учиться на данных"
    if "nvidia" in base:
        return "NVIDIA trial может учиться на данных"
    if "deepseek" in base or (not openrouter and any("deepseek" in m for m in models)):
        return "DeepSeek напрямую может учиться на данных"
    if openrouter and not ok:
        return "OpenRouter — только с data_collection=deny и zdr (пульт не подтвердил: GAS_GOOGLE_OK)"
    prof = str(env.get("GAS_PULT_PROFILE") or "").strip().lower()      # закрыто по умолчанию (как base_mcp)
    if prof and prof not in ("claude", "openrouter", "zai"):
        return f"профиль «{prof}» не в списке моделей, которые на данных не учатся"
    return None
