"""Версия схемы базы «Мессенджера» (hub/store.py: PRAGMA user_version, только добавляющие миграции; 27.12)."""

import sqlite3

from gas_pult.hub import store

OLD_ENTITIES = """CREATE TABLE entities (id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('human', 'agent')),
    name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created REAL NOT NULL, archived REAL)"""   # без merged_into


def version(path) -> int:
    con = sqlite3.connect(path)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def test_fresh_base_gets_the_current_version(tmp_path):
    path = tmp_path / "hub.db"
    store.Hub(path).listing()
    assert version(path) == store.SCHEMA_VERSION == max(store.MIGRATIONS)
    assert sorted(store.MIGRATIONS) == list(range(1, store.SCHEMA_VERSION + 1))      # номера подряд, без дыр


def test_base_before_versions_is_migrated_and_keeps_its_data(tmp_path):
    """База 26.12 и раньше: таблицы есть, номера нет, столбца merged_into нет — данные целы, столбец добавлен."""
    path = tmp_path / "hub.db"
    con = sqlite3.connect(path)
    con.execute(OLD_ENTITIES)
    con.execute("INSERT INTO entities (id, kind, name, created) VALUES ('e1', 'human', 'Анна', 1.0)")
    con.commit()
    con.close()
    assert version(path) == 0
    hub = store.Hub(path)
    assert [x["name"] for x in hub.listing()] == ["Анна"]
    assert version(path) == store.SCHEMA_VERSION
    con = sqlite3.connect(path)
    cols = {r[1] for r in con.execute("PRAGMA table_info(entities)")}
    con.close()
    assert "merged_into" in cols


def test_second_open_changes_nothing(tmp_path):
    path = tmp_path / "hub.db"
    hub = store.Hub(path)
    hub.add_entity("human", "Борис")
    hub.listing()
    hub.listing()
    assert version(path) == store.SCHEMA_VERSION
    assert [x["name"] for x in store.Hub(path).listing()] == ["Борис"]


def test_newer_base_is_not_touched_and_version_is_not_lowered(tmp_path):
    """Откат выкладки на прежний код: база от будущей версии — не трогаем, номер не понижаем."""
    path = tmp_path / "hub.db"
    store.Hub(path).listing()
    con = sqlite3.connect(path)
    con.execute(f"PRAGMA user_version = {store.SCHEMA_VERSION + 5}")
    con.close()
    hub = store.Hub(path)
    hub.add_entity("agent", "Помощник")
    assert version(path) == store.SCHEMA_VERSION + 5
    assert [x["name"] for x in hub.listing()] == ["Помощник"]


def test_migrations_only_add(tmp_path, monkeypatch):
    """Новая миграция добавляет, а не удаляет: набор столбцов и таблиц после неё — надмножество прежнего."""
    path = tmp_path / "hub.db"
    store.Hub(path).listing()

    def snapshot():
        con = sqlite3.connect(path)
        try:
            return {(t, r[1]) for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
                    for r in con.execute(f"PRAGMA table_info({t})")}
        finally:
            con.close()
    before = snapshot()

    def add_flag(con):
        con.execute("ALTER TABLE entities ADD COLUMN flag INTEGER NOT NULL DEFAULT 0")
    monkeypatch.setitem(store.MIGRATIONS, store.SCHEMA_VERSION + 1, add_flag)
    store.Hub(path).listing()
    assert before <= snapshot() and version(path) == store.SCHEMA_VERSION + 1
