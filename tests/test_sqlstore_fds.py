"""Соединения SQLite не должны переживать поток: сервер панели делает поток на запрос (утечка дескрипторов, 07.12:
1024 из 1024, 500 на /api/sessions). Сборщик мусора в тесте выключен — иначе он маскирует утечку."""
import gc
import os
import threading

from gas_pult import sqlstore


def _db_fds():
    n = 0
    for f in os.listdir("/proc/self/fd"):
        try:
            if "sqlite3" in os.path.realpath(f"/proc/self/fd/{f}"):
                n += 1
        except OSError:
            pass
    return n


def test_threads_do_not_leak_connections(tmp_path):
    if not os.path.isdir("/proc/self/fd"):
        return
    gc.collect()
    gc.disable()
    try:
        base = _db_fds()

        def work():
            sqlstore.connect(tmp_path).execute("select 1").fetchone()

        for _ in range(80):                       # как 80 запросов к панели, каждый в своём потоке
            t = threading.Thread(target=work)
            t.start()
            t.join()
        assert _db_fds() - base <= 4, _db_fds() - base
    finally:
        gc.enable()
