"""Замер SQLite против JSON на КОПИИ боевых данных (T072 п.6, 04.12). Оригинал не трогается: файлы коллекций копируются
во временную папку, там — перенос в SQLite, сверка, замер чтения и записи. Боевой режим хранения не меняется.

    python tools/sqlstore_trial.py [папка данных]   # по умолчанию — ~/.local/share/gas-pult (только чтение копий)
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gas_pult import sqlstore  # noqa: E402
from gas_pult.people import People  # noqa: E402


@contextlib.contextmanager
def _mode(m: str):
    old = os.environ.get(sqlstore.ENV)
    os.environ[sqlstore.ENV] = m
    try:
        yield
    finally:
        if old is None:
            os.environ.pop(sqlstore.ENV, None)
        else:
            os.environ[sqlstore.ENV] = old


def _ms(fn, repeat: int) -> float:
    t0 = time.perf_counter()
    for _ in range(repeat):
        fn()
    return round((time.perf_counter() - t0) * 1000 / repeat, 3)


def run(src, repeat: int = 200) -> dict:
    src = Path(src)
    with tempfile.TemporaryDirectory(prefix="sqlstore-trial-") as tmp:
        work = Path(tmp)
        copied = 0
        for n in sqlstore.COLLECTIONS:
            if (src / n).is_file():
                shutil.copy2(src / n, work / n)
                copied += 1
        out = {"files": copied, "repeat": repeat}
        owners = [1]
        with _mode("json"):
            p = People(work / "people.json", owners)
            out["json_read_ms"] = _ms(lambda: p.list(), repeat)
            out["json_write_ms"] = _ms(lambda: p.seen(owners[0], "trial"), min(repeat, 50))
        with _mode("dual"):
            for f in sqlstore.files(work):
                if f.exists():
                    sqlstore.import_json(f)
            out["verify_clean"] = all(not v["missing"] and not v["extra"] and not v["differ"]      # сразу после переноса
                                      for v in sqlstore.verify(work).values())
        with _mode("sqlite"):
            p = People(work / "people.json", owners)
            out["sqlite_read_ms"] = _ms(lambda: p.list(), repeat)
            out["sqlite_role_ms"] = _ms(lambda: p.role(owners[0]), repeat)
            out["sqlite_write_ms"] = _ms(lambda: p.seen(owners[0], "trial"), min(repeat, 50))
        out["db_bytes"] = sqlstore.db_path(work).stat().st_size if sqlstore.db_path(work).exists() else 0
        sqlstore._local.__dict__.clear()                    # временная папка исчезнет — соединения не держим
    return out


def main(argv: list[str]) -> int:
    from gas_pult.config import data_dir
    src = Path(argv[1]) if len(argv) > 1 else data_dir()
    r = run(src)
    print(f"копия: {r['files']} файлов; сверка: {'чистая' if r['verify_clean'] else 'РАСХОЖДЕНИЯ'}; база {r['db_bytes']} Б")
    print(f"чтение списка людей: JSON {r['json_read_ms']} мс, SQLite {r['sqlite_read_ms']} мс; одна роль — "
          f"{r['sqlite_role_ms']} мс")
    print(f"запись: JSON {r['json_write_ms']} мс, SQLite {r['sqlite_write_ms']} мс ({r['repeat']} повторов)")
    return 0 if r["verify_clean"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
