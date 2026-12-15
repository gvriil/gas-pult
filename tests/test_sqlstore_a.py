"""T072 п.6 (04.12): база данных — вариант А (SQLite по правилам), первый шаг: тесты и замер на копии. Боевой режим
не переключается (storage = "json" остаётся). Проверяем: миграции пусто→последняя и «копия боевой» (прежняя схема +
JSON)→последняя; пространства не смешиваются в любом режиме; 4 процесса × 200 записей без потерь; откат в JSON ничего
не теряет; audit — только дописывается (UPDATE и DELETE запрещены на уровне базы)."""
import json
import multiprocessing as mp
import sqlite3
from pathlib import Path

import pytest

from gas_pult import sqlstore, testers
from gas_pult.people import People

N = 200
PROCS = 4


@pytest.fixture(autouse=True)
def own_mode(monkeypatch):
    monkeypatch.delenv(sqlstore.ENV, raising=False)


@pytest.fixture
def mode(monkeypatch):
    return lambda m: monkeypatch.setenv(sqlstore.ENV, m)


def tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_migrate_empty_to_latest(tmp_path):
    con = sqlstore.connect(tmp_path)
    assert con.execute("PRAGMA user_version").fetchone()[0] == len(sqlstore.SCHEMA)
    assert {"kv", "collections", "meta", "audit"} <= tables(con)


def test_migrate_prod_copy_old_schema_plus_json_to_latest(tmp_path, mode):
    """«Копия боевой»: база прежней схемы (шаг 1) с данными + JSON-файлы рядом → открытие доводит до последней,
    данные целы, сверка с JSON чистая."""
    mode("dual")
    p = People(tmp_path / "people.json", [1])
    p.add(2, "member", name="Иван", tenant="demo")
    p.add(3, "viewer", name="Мария")
    sqlstore.connect(tmp_path).close()
    db = sqlstore.db_path(tmp_path)
    con = sqlite3.connect(db)                                    # вернуть базу к схеме шага 1 (как до этого PR)
    con.execute("DROP TABLE IF EXISTS audit")
    con.execute("DROP TABLE IF EXISTS outbox_messages")
    con.execute("PRAGMA user_version = 1")
    con.commit()
    con.close()
    sqlstore._local.__dict__.clear()                             # забыть кэш соединений процесса
    con = sqlstore.connect(tmp_path)
    assert con.execute("PRAGMA user_version").fetchone()[0] == len(sqlstore.SCHEMA) and "audit" in tables(con)
    assert {x["id"] for x in People(tmp_path / "people.json", [1]).list()} >= {1, 2, 3}
    assert all(not v["missing"] and not v["extra"] and not v["differ"] for v in sqlstore.verify(tmp_path).values())


@pytest.mark.parametrize("m", ["json", "dual", "sqlite"])
def test_spaces_do_not_mix_in_any_mode(tmp_path, mode, m):
    mode(m)
    p = People(tmp_path / "people.json", [1])
    p.add(10, "member", name="А", tenant="alpha")
    p.add(11, "member", name="Б", tenant="beta")
    p.add(12, "viewer", name="В", tenant="alpha")
    by = testers.testers(p)
    assert {k: sorted(x["id"] for x in v) for k, v in by.items()} == {"alpha": [10, 12], "beta": [11]}
    assert p.tenant(10) == "alpha" and p.tenant(11) == "beta" and p.tenant(1) is None


def _writer(path: str, base: int):
    p = People(Path(path), [1])
    for i in range(N):
        p.add(base + i, "member", name=f"u{i}")


@pytest.mark.parametrize("m", ["dual", "sqlite"])
def test_four_processes_by_200_lose_nothing_and_rollback_keeps_all(tmp_path, mode, m):
    mode(m)
    f = tmp_path / "people.json"
    ctx = mp.get_context("spawn")
    ps = [ctx.Process(target=_writer, args=(str(f), 100_000 * (i + 1))) for i in range(PROCS)]
    for x in ps:
        x.start()
    for x in ps:
        x.join(180)
        assert x.exitcode == 0
    assert len([x for x in People(f, [1]).list() if x["role"] != "owner"]) == PROCS * N
    mode("json")                                                  # откат одним флагом
    back = [x for x in People(f, [1]).list() if x["role"] != "owner"]
    assert len(back) == PROCS * N and json.loads(f.read_text())      # и JSON-файл снова полный


def test_audit_append_only(tmp_path):
    sqlstore.audit_add(tmp_path, actor=1, action="role", target="2", detail="member→admin")
    sqlstore.audit_add(tmp_path, actor=1, action="debug_on", target="2", detail="lexx")
    rows = sqlstore.audit_list(tmp_path)
    assert [r["action"] for r in rows] == ["debug_on", "role"]      # новые сверху
    assert rows[0]["actor"] == "1" and rows[0]["at"] > 0
    con = sqlstore.connect(tmp_path)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        con.execute("UPDATE audit SET detail = 'x'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        con.execute("DELETE FROM audit")
    assert len(sqlstore.audit_list(tmp_path)) == 2


def test_trial_tool_on_copy_leaves_original_alone(tmp_path):
    from tools_sqlstore_trial import run  # tools/sqlstore_trial.py (подключается ниже через sys.path)
    src = tmp_path / "data"
    src.mkdir()
    p = People(src / "people.json", [1])
    for i in range(50):
        p.add(1000 + i, "member", name=f"u{i}")
    before = (src / "people.json").read_bytes()
    r = run(src, repeat=20)
    assert r["verify_clean"] is True and r["files"] >= 1 and r["json_read_ms"] >= 0 and r["sqlite_read_ms"] >= 0
    assert (src / "people.json").read_bytes() == before and not (src / sqlstore.DB_NAME).exists()   # оригинал не тронут
