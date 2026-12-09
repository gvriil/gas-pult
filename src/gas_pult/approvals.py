"""«Да» человека на черновик действия — только в памяти службы панели (штаб 22.11: обход «Да» агентом).

Раньше «Да» было файлом ``<id>.ok`` рядом с черновиком (``connectors/_core.confirm``, ``gas-pult bridge-confirm``).
Агент работает от того же пользователя Linux, что и пульт: он мог сам создать этот файл или вызвать команду —
и выполнить действие без человека. Теперь отметки на диске ничего не значат. «Да» живёт только здесь, в памяти
процесса панели (``webapp``): его кладёт кнопка «Да» в панели — запрос с сессией человека (cookie ``SameSite=Strict``
и проверка ``Origin``), для пространства — только его человек. Коннектор перед выполнением спрашивает панель
(``POST /api/drafts/check``) и получает «да» один раз. Память чужого процесса агенту не прочитать
(``kernel.yama.ptrace_scope=1``: отлаживать можно только своих потомков).

Что остаётся открытым без отдельного пользователя Linux — docs/BRIDGE.md, «Граница «Да»».

Ключ — (пространство или "" для владельца, сервис, id черновика); значение — отпечаток черновика (``_core._digest``)
и срок. Отпечаток сверяется: подменили параметры после «Да» — не выполнится. Одноразово, срок ``TTL``.

След «Да было» (пилот, Н4): ``seen`` — файл в папке данных панели, только чтобы объяснить человеку, почему черновик
снова ждёт «Да» («Подтверждение истекло — нажмите «Да» ещё раз»: прошёл срок или панель перезапускалась). Права он
не даёт: ``take`` смотрит только память.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

TTL = 30 * 60                     # «Да» действует 30 минут: агент выполняет сразу, долгий запас не нужен
SEEN_KEEP = 7 * 86400             # след «Да было» — неделю: дольше черновик всё равно никто не ждёт
SEEN_MAX = 500


class Approvals:
    def __init__(self, ttl: int = TTL, now=time.monotonic, seen: Path | str | None = None, wall=time.time):
        self.ttl, self.now, self.wall = ttl, now, wall
        self.seen = Path(seen) if seen else None
        self._d: dict[tuple[str, str, str], tuple[str, float]] = {}
        self._lock = threading.Lock()

    # ---- след «Да было» (только пояснение человеку, не право) ----
    @staticmethod
    def _k(scope: str, svc: str, pid: str) -> str:
        return f"{scope or ''}|{svc}|{pid}"

    def _seen_load(self) -> dict:
        if not self.seen:
            return {}
        try:
            d = json.loads(self.seen.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in d.items() if isinstance(v, (int, float))} if isinstance(d, dict) else {}

    def _seen_save(self, d: dict) -> None:
        if not self.seen:
            return
        t = self.wall()
        d = dict(sorted(((k, v) for k, v in d.items() if t - v < SEEN_KEEP), key=lambda x: x[1])[-SEEN_MAX:])
        try:
            self.seen.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.seen.with_name(self.seen.name + ".tmp")
            tmp.write_text(json.dumps(d), encoding="utf-8")
            os.chmod(tmp, 0o600)
            tmp.replace(self.seen)
        except OSError:
            pass

    def _seen_set(self, key: str, on: bool) -> None:
        d = self._seen_load()
        if on:
            d[key] = self.wall()
        elif key not in d:
            return
        else:
            del d[key]
        self._seen_save(d)

    def forget(self, scope: str, svc: str, pid: str) -> None:
        """Черновик снова ждёт «Да» с чистого листа («Повторить», «Нет»): ни «Да», ни следа."""
        with self._lock:
            self._d.pop((scope or "", svc, pid), None)
            self._seen_set(self._k(scope, svc, pid), False)

    def expired(self, scope: str, svc: str, pid: str) -> bool:
        """«Да» было нажато, но его больше нет (срок прошёл или панель перезапускалась), а черновик не выполнен."""
        with self._lock:
            self._gc()
            if (scope or "", svc, pid) in self._d:
                return False
            return self._k(scope, svc, pid) in self._seen_load()

    def _gc(self) -> None:
        t = self.now()
        for k in [k for k, (_, exp) in self._d.items() if exp <= t]:
            del self._d[k]

    def grant(self, scope: str, svc: str, pid: str, digest: str) -> None:
        """Человек нажал «Да» в панели. Вызывает только обработчик запроса с сессией человека."""
        with self._lock:
            self._gc()
            self._d[(scope or "", svc, pid)] = (str(digest), self.now() + self.ttl)
            self._seen_set(self._k(scope, svc, pid), True)

    def pending(self, scope: str, svc: str, pid: str) -> bool:
        """«Да» уже есть, ещё не выполнено (панель не показывает такой черновик снова)."""
        with self._lock:
            self._gc()
            return (scope or "", svc, pid) in self._d

    def take(self, scope: str, svc: str, pid: str, digest: str) -> bool:
        """Коннектор спрашивает перед выполнением: «Да» есть и отпечаток тот же — да, один раз."""
        with self._lock:
            self._gc()
            v = self._d.get((scope or "", svc, pid))
            if not v or v[0] != str(digest):
                return False
            del self._d[(scope or "", svc, pid)]
            self._seen_set(self._k(scope, svc, pid), False)
            return True
