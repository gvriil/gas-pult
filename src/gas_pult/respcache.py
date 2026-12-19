"""Общий кэш тяжёлых ответов списка (T165): «Проекты» и «Сессии» заново обходят все окна tmux и пространства на каждый
запрос (замер боя: `/api/projects` — 0,7 с медиана и 5,9 с p95, 21 запрос в минуту).

Правила (``Cache.get``):

- ответ моложе ``fresh`` секунд — отдаётся как есть;
- старше ``fresh``, но моложе ``stale`` — отдаётся готовый, а свежий считается в фоне, **один на всех** вкладок;
- старше ``stale`` или ответа нет — считаем сразу; одновременные запросы с тем же ключом ждут один расчёт;
- ``sig`` — дешёвый отпечаток состава (окна tmux, файлы данных): не совпал с отпечатком готового ответа — готовый не
  годится, считаем сразу. Так новое, закрытое, переименованное окно и запись в данные видны сразу, даже если сделаны
  не через панель (бот, tmux, скрипты); кэш копит только повторы при том же составе.

Любое изменение (запрос POST) стирает всё: после действия человек видит свежие данные. Бот и скрипты меняют данные в
других процессах — их изменения видны не позже ``stale`` секунд. Ошибка расчёта в фоне не стирает старый ответ.
Только стандартная библиотека.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Hashable


class Cache:
    def __init__(self, fresh: float = 1.0, stale: float = 45.0, clock: Callable[[], float] = time.monotonic):
        self.fresh, self.stale, self.clock = fresh, stale, clock
        self._v: dict[Hashable, tuple[float, object, Hashable]] = {}
        self._busy: set[Hashable] = set()
        self._gen = 0
        self._lock = threading.Lock()
        self._key_locks: dict[Hashable, threading.Lock] = {}
        self.stats = {"hit": 0, "stale": 0, "miss": 0, "wait": 0}

    def clear(self) -> None:
        with self._lock:
            self._v.clear()
            self._gen += 1

    def _store(self, key, gen: int, value, sig: Hashable = None) -> None:
        with self._lock:
            if gen == self._gen:                       # пока считали, что-то изменилось — старое не кладём
                self._v[key] = (self.clock(), value, sig)
                if len(self._v) > 256:
                    self._v.pop(next(iter(self._v)))

    def _refresh(self, key, gen: int, compute: Callable[[], object], sig: Hashable = None) -> None:
        try:
            self._store(key, gen, compute(), sig)
        except Exception:                              # старый ответ остаётся; следующий запрос попробует снова
            pass
        finally:
            with self._lock:
                self._busy.discard(key)

    def get(self, key: Hashable, compute: Callable[[], object], sig: Hashable = None):
        now = self.clock()
        with self._lock:
            hit, gen = self._v.get(key), self._gen
            if hit and hit[2] != sig:
                hit = None                             # состав изменился — готовый ответ не годится
            if hit and now - hit[0] < self.fresh:
                self.stats["hit"] += 1
                return hit[1]
            if hit and now - hit[0] < self.stale:
                self.stats["stale"] += 1
                if key not in self._busy:
                    self._busy.add(key)
                    threading.Thread(target=self._refresh, args=(key, gen, compute, sig), daemon=True,
                                     name="respcache").start()
                return hit[1]
            lock = self._key_locks.setdefault(key, threading.Lock())
        with lock:                                     # один расчёт на всех, кто пришёл одновременно
            with self._lock:
                hit, gen = self._v.get(key), self._gen
                if hit and hit[2] == sig and self.clock() - hit[0] < self.fresh:
                    self.stats["wait"] += 1
                    return hit[1]
                self.stats["miss"] += 1
            value = compute()
            self._store(key, gen, value, sig)
            return value
