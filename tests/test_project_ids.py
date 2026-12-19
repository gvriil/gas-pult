"""Предпросмотр отвязки ID проекта от папки (project_ids.py, пакет В §2): только чтение, считает проекты, ссылки на
старый id (в том числе в составных ключах «id|метка»), пробная замена id в памяти — «пропаданий 0» и полный возврат
через псевдонимы. Данные синтетические."""

import hashlib
import json
import sqlite3

import pytest

from gas_pult import project_ids, projects


def make(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "projects" / "shop").mkdir(parents=True)
    (home / "projects" / "shop2").mkdir()
    real = {n: str(home / "projects" / n) for n in ("shop", "shop2", "gone")}
    pid = {n: projects.pid_of(r) for n, r in real.items()}
    data = tmp_path / "copy"
    (data / "trash" / "chats" / "20261201-100000__11111111-1111-4111-8111-111111111111").mkdir(parents=True)

    def rec(n, name):
        return {"id": pid[n], "name": name, "path": "~/projects/" + n, "paths": [], "archived": False}

    (data / "projects.json").write_text(json.dumps({
        "v": 1, "projects": {pid["shop"]: rec("shop", "Магазин"), pid["shop2"]: rec("shop2", "магазин"),
                             pid["gone"]: rec("gone", "Старый")},          # папки «gone» нет; два «Магазина»
        "sessions": {"s1": {"project": pid["shop"]}}, "order": {"owner": {"proj": ["P" + pid["shop"]]}},
        "pins": {"owner": {"projects": {pid["shop"]: 1}}}}), encoding="utf-8")
    (data / "trash" / "chats" / "20261201-100000__11111111-1111-4111-8111-111111111111" / "meta.json").write_text(
        json.dumps({"sid": "x", "project": pid["gone"]}), encoding="utf-8")
    (data / "focus_people.json").write_text(json.dumps({pid["shop"] + "|anna": ["s1"]}), encoding="utf-8")
    db = sqlite3.connect(data / "pult.sqlite3")
    db.execute("create table kv (collection text, key text, json text, updated real)")
    link = json.dumps({"proj": pid["shop"], "by": 2})
    db.execute("insert into kv values ('focus.json', 'abc123abc123', ?, 0)", (link,))
    db.execute("insert into kv values ('people.json', '2', ?, 0)", (json.dumps({"role": "member", "name": "A"}),))
    db.execute("insert into kv values ('tasks.json', 't1', ?, 0)", (json.dumps({"proj": pid["shop2"]}),))
    db.commit()
    db.close()
    cdb = sqlite3.connect(data / "conversations.sqlite3")
    cdb.execute("create table conversation (id text, scope text, project text, title text)")
    cdb.execute("insert into conversation values ('c1', 'owner', ?, 't')", (pid["shop"],))
    cdb.commit()
    cdb.close()
    return data, str(home), pid


def sums(data):
    files = [p for p in sorted(data.rglob("*")) if p.is_file()]
    return {str(p.relative_to(data)): hashlib.sha1(p.read_bytes()).hexdigest() for p in files}


def test_report_counts_references_and_zero_loss(tmp_path, monkeypatch):
    data, home, pid = make(tmp_path, monkeypatch)
    before = sums(data)
    rep = project_ids.report(project_ids.Snapshot(data, home))
    assert sums(data) == before                                                  # ничего не записано
    f = rep["facts"]
    assert f["total"] == 3 and f["no_folder"] == 1 and f["key_not_hash"] == 0
    assert f["missing_folders"] == [pid["gone"]]
    assert list(f["same_name"].values()) == [[pid["shop"], pid["shop2"]]]        # «Магазин» и «магазин»
    by = {(r["store"], r["where"]): r["n"] for r in rep["references"]}
    assert by[("focus_people.json (чаты людей по ссылкам)", ".{pid|…} (ключ)")] == 1   # id в составном ключе
    assert any(s.startswith("conversations.sqlite3") for s, _ in by)
    assert any(s.startswith("корзина") for s, _ in by)
    assert rep["dangling_total"] == 0 and rep["references_total"] == 8
    b = rep["variant_b"]
    assert b["old_left"] == 0 and b["roundtrip_identical"]
    assert b["lost_total"] == 0 and b["appeared_total"] == 0
    assert by[("projects.json (порядок, закрепления, чаты)", ".order.owner.proj[] (значение)")] == 1  # «P<id>»
    assert rep["variant_a"]["references_rewritten"] == 0
    assert "по ссылке: anna" in rep["people"]


def test_dangling_reference_is_reported(tmp_path, monkeypatch):
    data, home, _ = make(tmp_path, monkeypatch)
    d = json.loads((data / "projects.json").read_text(encoding="utf-8"))
    d["sessions"]["s2"] = {"project": "p0000000000"}
    (data / "projects.json").write_text(json.dumps(d), encoding="utf-8")
    assert project_ids.report(project_ids.Snapshot(data, home))["dangling_total"] == 1


def test_cli_refuses_live_dir_and_prints_report(tmp_path, monkeypatch, capsys):
    data, home, _ = make(tmp_path, monkeypatch)
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(data))
    assert project_ids.main(["--data", str(data), "--home", home]) == 3          # «живая» папка — отказ
    assert "копию" in capsys.readouterr().err
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "other"))
    assert project_ids.main(["--data", str(data), "--home", home]) == 0
    assert "ВАРИАНТ А" in capsys.readouterr().out
    assert project_ids.main(["--data", str(tmp_path / "нет")]) == 2


def test_new_ids_are_unique_and_not_hashes():
    ids = {project_ids.new_id(f"p{i:010x}") for i in range(500)}
    assert len(ids) == 500 and all(i.startswith("pr") and len(i) == 14 for i in ids)
    with pytest.raises(AssertionError):
        assert project_ids.PID.fullmatch(next(iter(ids)))                  # не путается со старым видом
