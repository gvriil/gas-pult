"""Здоровье подключений — проверка работой, запасной путь, повтор с паузой, обновление токена заранее (T072 п.8, 04.12;
владелец: «чтобы все подключения работали корректно… если что-то отключится, чтобы мы не теряли соединение»).

Прежняя дыра: ``connwatch`` верит ``claude mcp list`` («Connected» = рукопожатие), а не работе инструмента — состояние
держало gdrive «ok», когда 23 вызова из 23 падали. Здесь:

- ``check`` — пробный вызов только на чтение (``probe``: Диск — list_recent_files, GitHub — get_me); успех — ``ok``;
  401 — одно обновление токена (если есть ``refresher``), иначе ``needs_reauth`` и задача владельцу; 5xx, 429, обрыв
  — повтор 1-2-4-8 с (с разбросом), потом запасной путь (``fallback_probe``) — ``degraded``, «работает через запасной
  путь»; нет и его — ``failed``. После двух неудач подряд — одно сообщение владельцу (``connector_alert``), не цикл.
- ``refresh_due`` — токен гаснет через ≤ 15 мин: обновить заранее, новый refresh сохранить сразу (``save``); отозван
  (``Revoked``) — ``needs_reauth`` одной задачей, без повторов. Сами токены в состояние не пишутся.
- ``warn_expiry`` — refresh гаснет в ближайшие 24 ч: одно предупреждение на срок.
- ``reconnect`` — одно действие «войти» (подсказка из ``connwatch.hint``); ``listing`` / ``attention`` — для экрана.

Состояние — ``<данные>/connhealth.json``; события — ``chat-events.jsonl`` (``connector_down`` / ``_up`` / ``_degraded``
/ ``_alert`` / ``_expiring``), задачи — те же, что у ``connwatch`` (одна на подключение).
"""

from __future__ import annotations

import contextlib
import itertools
import random
import re
import time
from collections.abc import Iterator
from pathlib import Path

from gas_pult import connwatch, jsonl, store

STATUSES = ("ok", "degraded", "needs_reauth", "failed", "disabled")
DELAYS = (1, 2, 4, 8)                    # с: пауза перед повтором; всего до 5 попыток
WARN_BEFORE = 24 * 3600                  # предупредить за сутки до конца refresh
REFRESH_MARGIN = 15 * 60                 # обновить токен, если до конца ≤ 15 минут
ALERT_AFTER = 2                          # неудач подряд до сообщения владельцу
MODEL = ("id", "service", "harness", "account", "scopes", "auth_kind", "status", "expires_at", "refresh_expires_at",
         "last_check", "last_ok", "last_error", "fail_count", "fallback", "fallback_active", "owner_task_id")


class AuthFailed(Exception):
    """401: токен не принят."""


class Revoked(Exception):
    """Refresh отозван или просрочен (invalid_grant): обновлять нечем, нужен вход человека."""


class Transient(Exception):
    """5xx, 429, обрыв, таймаут — повторить имеет смысл."""


class NoEvidence(Exception):
    """Вызовов инструмента в журналах нет — работой проверить нечем: верим списку, статус не меняем."""


class Failed(Exception):
    """Сервис не работает и повтор не поможет (не запускается, нет прав)."""


def backoff(attempt: int, rng=random.random) -> float:
    """Пауза перед повтором ``attempt`` (с 0): 1, 2, 4, 8 с плюс разброс до 25 %."""
    base = DELAYS[min(attempt, len(DELAYS) - 1)]
    return base + base * 0.25 * rng()


class Health:
    def __init__(self, data: Path, clock=time.time, sleep=time.sleep, rng=random.random):
        self.data, self.clock, self.sleep, self.rng = Path(data), clock, sleep, rng
        self.path = self.data / "connhealth.json"

    # ---------- состояние ----------
    def state(self) -> dict:
        return store.load_json(self.path)

    def _save(self, st: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        store.save_json(self.path, st)

    @staticmethod
    def _id(harness: str, service: str) -> str:
        return f"{harness}:{service}"

    def register(self, service: str, harness: str = "claude", auth_kind: str = "oauth", account: str = "",
                 scopes=None, fallback: str = "") -> str:
        cid = self._id(harness, service)
        st = self.state()
        c = st.setdefault("conns", {}).setdefault(cid, {})
        c.update(id=cid, service=service, harness=harness, auth_kind=auth_kind, account=account,
                 scopes=list(scopes or []), fallback=fallback)
        for k, v in (("status", "ok"), ("expires_at", None), ("refresh_expires_at", None), ("last_check", None),
                     ("last_ok", None), ("last_error", ""), ("fail_count", 0), ("fallback_active", False),
                     ("owner_task_id", ""), ("alerted", False), ("warned_for", None)):
            c.setdefault(k, v)
        self._save(st)
        return cid

    def set_expiry(self, cid: str, expires_at=None, refresh_expires_at=None):
        st = self.state()
        c = st["conns"][cid]
        if expires_at is not None:
            c["expires_at"] = expires_at
        if refresh_expires_at is not None:
            c["refresh_expires_at"] = refresh_expires_at
        self._save(st)

    # ---------- события и задачи ----------
    def _watch(self) -> connwatch.Watch:
        return connwatch.Watch(self.data, clock=self.clock)

    @staticmethod
    def _cw(c: dict) -> dict:
        return {"harness": c["harness"], "name": c["service"], "state": "needs_auth", "detail": c.get("last_error", "")}

    def _down(self, c: dict, state: str, ev: str = "connector_down"):
        w = self._watch()
        w._events().event(ev, harness=c["harness"], name=c["service"][:80], state=state)
        if ev == "connector_down":
            c["owner_task_id"] = w._open_task(w._tasks(), self._cw(c), c.get("owner_task_id", ""),
                                              connwatch.hint({**self._cw(c), "state": "needs_auth" if state != "failed"
                                                              else "failed"}))

    def _up(self, c: dict):
        w = self._watch()
        w._events().event("connector_up", harness=c["harness"], name=c["service"][:80], state="ok")
        w._close_task(w._tasks(), c.get("owner_task_id", ""))
        c["owner_task_id"] = ""

    # ---------- проверка работой ----------
    def _try(self, probe, c: dict):
        """Пробный вызов с повтором на Transient: 1-2-4-8 с, до 5 попыток. Остальные ошибки — наружу сразу."""
        for attempt in range(len(DELAYS) + 1):
            try:
                return probe(c)
            except Transient:
                if attempt == len(DELAYS):
                    raise
                self.sleep(backoff(attempt, self.rng))
        return None

    def check(self, cid: str, probe, fallback_probe=None, refresher=None, listed_ok: bool = True) -> dict:
        """``listed_ok`` — что говорит список (``claude mcp list``); решает проба, список не учитывается."""
        st = self.state()
        c = st["conns"][cid]
        now, was_down = self.clock(), c["status"] in ("needs_reauth", "failed")
        c["last_check"] = now
        err, status = "", "ok"
        try:
            try:
                self._try(probe, c)
            except AuthFailed:
                if refresher is None:
                    raise
                refresher(c)                                    # одно обновление токена, затем проба снова
                probe(c)
        except (AuthFailed, Revoked) as e:
            status, err = "needs_reauth", str(e)
            if fallback_probe is not None:                        # вход нужен, но работа идёт запасным путём
                try:
                    fallback_probe(c)
                    c["_fb"] = True
                except Exception:
                    c["_fb"] = False
        except Transient as e:
            err = f"недоступен: {e}"
            if fallback_probe is not None:
                try:
                    fallback_probe(c)
                    status = "degraded"
                except Exception as fe:                           # запасной путь тоже не работает
                    status, err = "failed", f"{err}; запасной путь: {fe}"
            else:
                status = "failed"
        except Failed as e:
            status, err = "failed", str(e)
        c["last_error"] = connwatch._detail(err)
        if status in ("ok", "degraded"):
            c.update(last_ok=now, fail_count=0, alerted=False, fallback_active=status == "degraded")
            if status == "ok":
                c["last_error"] = ""
            if was_down:
                self._up(c)
            if status == "degraded" and c["status"] != "degraded":
                self._watch()._events().event("connector_degraded", harness=c["harness"], name=c["service"][:80],
                                              state="degraded", fallback=c.get("fallback", ""))
        else:
            c["fail_count"] = int(c.get("fail_count") or 0) + 1
            c["fallback_active"] = bool(c.pop("_fb", False))
            if c["status"] != status or not c.get("owner_task_id"):
                self._down(c, status)
            if c["fail_count"] >= ALERT_AFTER and not c.get("alerted"):
                c["alerted"] = True
                self._watch()._events().event("connector_alert", harness=c["harness"], name=c["service"][:80],
                                              state=status, fails=c["fail_count"])
        c["status"] = status
        self._save(st)
        return dict(c)

    # ---------- токены: заранее и предупреждение ----------
    def refresh_due(self, cid: str, refresher, margin: int = REFRESH_MARGIN, save=None) -> dict:
        st = self.state()
        c = st["conns"][cid]
        exp = c.get("expires_at")
        if exp is None or exp - self.clock() > margin:
            return dict(c)
        try:
            new = refresher(c) or {}
        except Revoked as e:
            c["last_error"] = connwatch._detail(str(e))
            c["fail_count"] = int(c.get("fail_count") or 0) + 1
            if c["status"] != "needs_reauth":
                c["status"] = "needs_reauth"
                self._down(c, "needs_reauth")                    # одна задача и одно событие
            self._save(st)
            return dict(c)
        if save:
            save(new)                                            # новый refresh — на диск сразу, до всего остального
        c.update(expires_at=new.get("expires_at", exp), refresh_expires_at=new.get("refresh_expires_at",
                                                                                    c.get("refresh_expires_at")))
        if c["status"] == "needs_reauth":
            self._up(c)
        c.update(status="ok", fail_count=0, last_error="", last_ok=self.clock())
        self._save(st)
        return dict(c)

    def warn_expiry(self, cid: str) -> bool:
        st = self.state()
        c = st["conns"][cid]
        rexp = c.get("refresh_expires_at")
        if rexp is None or rexp - self.clock() > WARN_BEFORE or c.get("warned_for") == rexp:
            return False
        c["warned_for"] = rexp
        self._watch()._events().event("connector_expiring", harness=c["harness"], name=c["service"][:80],
                                      left_h=max(0, int((rexp - self.clock()) // 3600)))
        self._save(st)
        return True

    # ---------- экран ----------
    def reconnect(self, cid: str) -> dict:
        """«Переподключить» — одна кнопка, сразу на вход: что именно сделать, строкой."""
        c = self.state()["conns"][cid]
        return {"id": cid, "action": "login", "hint": connwatch.hint({**self._cw(c), "state": "needs_auth"})}

    def listing(self) -> list[dict]:
        """Подключения для экрана: одно на службу (``claude:mail`` и ``gateway:mail`` — один сервер, не два); из
        нескольких — с самым плохим свежим статусом, при равенстве — шлюз (само подключение, а не вызовы harness)."""
        rows = [{k: c.get(k) for k in MODEL} for c in self.state().get("conns", {}).values()]
        now, by = self.clock(), {}
        rank = {"failed": 4, "needs_reauth": 3, "degraded": 2, "ok": 1, "disabled": 0}
        for r in rows:
            key = str(r["service"]).replace("claude.ai ", "").lower()
            fresh = (r["last_check"] is None or now - (r["last_check"] or 0) < SINCE) or r["harness"] == "gateway"
            score = (rank.get(r["status"], 1) if fresh else 0, r["harness"] == "gateway")
            if key not in by or score > by[key][0]:
                by[key] = (score, r)
        return [r for _, r in by.values()]

    def attention(self) -> int:
        """Плашка «Требуют внимания: N»: не ok и не отключены."""
        return sum(1 for c in self.listing() if c["status"] not in ("ok", "disabled"))


# ---------- проба по журналам Claude Code: что произошло с настоящими вызовами ----------
AUTH_TEXT = re.compile(r"sign in again|re-?authenticat|needs? authentication|unauthori[sz]ed|\b401\b|invalid_grant|"
                       r"token (?:has )?expired|login required", re.I)
# Не поломка подключения: вызов не разрешили (человек, автопроверка), модель ошиблась в аргументах, черновик ждёт «Да»
# (владелец 20.12, #987) или браузер ответил, что на странице нет такой кнопки. Замер 01.01: за 30 дней таких 64 из 112
# ошибок, а три подряд давали ложное «Не работает».
NOT_BROKEN = re.compile(
    r"doesn'?t want to proceed|user (?:rejected|denied|declined)|request interrupted|tool use was rejected|"
    r"permission (?:was )?denied by (?:the )?user|permission for this action was denied|haven'?t granted it|"
    r"<tool_use_error>|invalid (?:arguments|input)\b|нет подтверждения человека|"
    r"^### Error(?!.*(?:ECONNREFUSED|connectOverCDP|initializeServer|already in use|Extension not found|been closed))",
    re.I | re.S)
SINCE = 24 * 3600                        # смотрим вызовы за последние сутки
MIN_CALLS = 3                            # меньше — свидетельства мало: не судим
FILES_MAX = 60                           # свежих журналов за проход
LINES_MAX = 4000                         # последних строк одного журнала
TEXT_MAX = 2000                          # знаков ошибки: причина — в начале
SLACK = 3600                             # с: записи идут почти по времени — столько ждём, прежде чем остановиться
RESULT = re.compile(rb'"tool_use_id":\s*"([^"]+)"')
IS_ERROR = re.compile(rb'"is_error":\s*true')
STAMP = re.compile(rb'"timestamp":\s*"([^"]+)"')


def tool_prefix(service: str) -> str:
    """Начало имени инструмента в журнале. Claude Code меняет в имени подключения на «_» всё, кроме латиницы, цифр,
    «_» и «-»: «claude.ai Notion» → ``mcp__claude_ai_Notion__``."""
    return f"mcp__{re.sub(r'[^A-Za-z0-9_-]', '_', service)}__"


def _parts(e: dict | None) -> list[dict]:
    msg = (e or {}).get("message")
    parts = msg.get("content") if isinstance(msg, dict) else None
    return [p for p in parts if isinstance(p, dict)] if isinstance(parts, list) else []


def _text(content) -> str:
    if isinstance(content, list):
        content = " ".join(str(x.get("text", "")) for x in content if isinstance(x, dict))
    return content[:TEXT_MAX] if isinstance(content, str) else ""


def _calls(f: Path, start: float) -> Iterator[tuple[str, tuple[float, str, bool, str]]]:
    """Вызовы одного журнала не раньше ``start``, от новых к старым: номер, (когда, инструмент, ошибка?, её текст).

    Читаем с конца: журнал бывает 300 МБ, а нужны последние сутки. Ответ стоит в журнале после вызова, поэтому с конца
    он встречается первым — помним его, пока не найдём вызов. Удачный ответ не разбираем (это может быть снимок
    страницы на мегабайты): нужен только его номер."""
    got: dict[str, tuple[bool, str]] = {}
    old = start - SLACK
    for raw in itertools.islice(jsonl.lines_back(f), LINES_MAX):
        at = STAMP.search(raw)
        if not at:                                      # служебная копия (api-request-blob, data-flow-records)
            continue
        if jsonl.when({"timestamp": at[1].decode("utf-8", "replace")}) < old \
                and 0 < jsonl.when(jsonl.parse(raw) or {}) < old:                # не дата внутри ответа, а сама запись
            return
        if b'"tool_use_id"' in raw:
            if IS_ERROR.search(raw):
                got.update((p.get("tool_use_id", ""), (bool(p.get("is_error")), _text(p.get("content"))))
                           for p in _parts(jsonl.parse(raw)) if p.get("type") == "tool_result")
            else:
                got.update((i.decode(), (False, "")) for i in RESULT.findall(raw))
        if b'"mcp__' in raw:
            e = jsonl.parse(raw)
            for p in reversed(_parts(e)):
                if p.get("type") == "tool_use" and p.get("id") in got and (t := jsonl.when(e)) >= start:
                    yield p["id"], (t, str(p.get("name", "")), *got.pop(p["id"]))


def journal_calls(claude_dir: Path, now: float, since: float = SINCE) -> list[tuple[str, bool, str]]:
    """[(инструмент, ошибка?, её текст)] — вызовы ВСЕХ подключений за ``since`` секунд, от старых к новым. Журналы
    читаются один раз на все подключения; то, что поломкой не является (``NOT_BROKEN``), не считаем. Журнал бывает
    копией другого (ветка разговора, смена модели) — один вызов из двух файлов считаем один раз, по его номеру."""
    files = []
    for f in Path(claude_dir).glob("projects/*/*.jsonl"):
        with contextlib.suppress(OSError):
            files.append((f.stat().st_mtime, f))
    calls: dict[str, tuple[float, str, bool, str]] = {}
    for mtime, f in sorted(files, reverse=True)[:FILES_MAX]:
        if now - mtime <= since:
            with contextlib.suppress(OSError):
                calls.update(_calls(f, now - since))
    return [c[1:] for c in sorted(calls.values()) if not (c[2] and NOT_BROKEN.search(c[3]))]


def journal_probe(service: str, calls: list[tuple[str, bool, str]], min_calls: int = MIN_CALLS):
    """Проба «по работе»: последние вызовы подключения из ``journal_calls``. Хоть один успех среди последних — работает;
    все с ошибкой входа — ``AuthFailed``; все с другой ошибкой — ``Failed``; вызовов мало или нет — ``NoEvidence``."""
    def probe(_c):
        mine = [(err, text) for name, err, text in calls if name.startswith(tool_prefix(service))][-10:]
        if len(mine) < min_calls:
            raise NoEvidence(service)
        if any(not err for err, _ in mine[-3:]):
            return None
        if all(AUTH_TEXT.search(t) for _, t in mine[-min_calls:]):
            raise AuthFailed(f"{len(mine)} последних вызовов с ошибкой входа: {mine[-1][1][:100]}")
        raise Failed(f"последние вызовы не удались: {ru_error(mine[-1][1])}")
    return probe


def ru_error(text: str) -> str:
    """Текст ошибки для экрана: английское наружу не выводим — коротко по-русски, подробности в журнале Claude Code."""
    t = " ".join(str(text or "").split())
    letters = [ch for ch in t if ch.isalpha()]
    if letters and sum(ch.isascii() for ch in letters) / len(letters) > 0.6:
        if re.search(r"timeout|timed out", t, re.I):
            return "инструмент не ответил вовремя (таймаут)"
        return "инструмент вернул ошибку (подробности — в журнале Claude Code)"
    return t[:100]


def run_all(h: Health, items: list[dict], claude_dir: Path | None = None, fallbacks=None,
            since: float = SINCE) -> list[str]:
    """Проверка работой для подключений Claude Code из списка ``connwatch.collect``: регистрирует, смотрит журналы,
    меняет статус. Нет вызовов — верим списку (ничего не меняем). ``fallbacks`` — {служба: проба запасного пути}."""
    items = [it for it in items if it.get("harness") == "claude" and it.get("name") not in ("*", None)]
    calls = journal_calls(Path(claude_dir or Path.home() / ".claude"), h.clock(), since) if items else []
    out = []
    for it in items:
        svc = it["name"]
        cid = h.register(svc, "claude", fallback="rclone ~/drive" if svc == "gdrive" else "")
        try:
            c = h.check(cid, journal_probe(svc, calls), (fallbacks or {}).get(svc), listed_ok=it.get("state") == "ok")
        except NoEvidence:                                     # свежих вызовов нет — старый «сбой» не держим
            c0 = h.state()["conns"].get(cid, {})
            stale = h.clock() - (c0.get("last_check") or 0) > since
            if c0.get("status") == "failed" and it.get("state") == "ok" and stale:
                c0.update(status="ok", last_error="", fail_count=0, alerted=False)
                h._save(h.state() | {"conns": {**h.state()["conns"], cid: c0}})
            continue
        out.append(f"{cid}: {c['status']}" + (f" — {c['last_error']}" if c["last_error"] else ""))
    return out


def drive_fallback(root):
    """Запасной путь Диска: смонтированная папка (rclone ``~/drive``) читается — MCP не нужен для чтения."""
    def probe(_c):
        try:
            ok = root is not None and Path(root).is_dir() and any(True for _ in Path(root).iterdir())
        except OSError:
            ok = False
        if not ok:
            raise Failed("Диск не смонтирован: запасного пути нет")
    return probe
