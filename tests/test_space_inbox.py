"""Входящие пространств (T072 п.7): у каждого пространства своя папка inbox/<чат>/; файл клиента A не виден B
и не лежит в общем <данные>/inbox."""

import io
import stat

import pytest

from gas_pult import spaceinbox, tenants


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_TENANTS_ROOT", str(tmp_path / "tenants"))
    for s in ("alpha", "beta"):
        tenants.paths(s)["inbox"].mkdir(parents=True)
    return tmp_path


def test_files_of_two_spaces_are_apart(root):
    a = spaceinbox.save(io.BytesIO(b"AAA"), "a.txt", slug="alpha", chat="w1")
    b = spaceinbox.save(io.BytesIO(b"BBB"), "b.txt", slug="beta", chat="w1")
    assert a.read_bytes() == b"AAA" and b.read_bytes() == b"BBB"
    assert tenants.paths("alpha")["inbox"] in a.parents and tenants.paths("beta")["inbox"] not in a.parents
    assert a.parent.name == "w1"
    assert not list((root / "data-inbox").glob("*")) if (root / "data-inbox").exists() else True


def test_mode_readable_by_agent_group(root):
    p = spaceinbox.save(io.BytesIO(b"x"), "f.bin", slug="alpha", chat="w1")
    assert stat.S_IMODE(p.stat().st_mode) == 0o660


def test_traversal_in_name_and_chat(root):
    p = spaceinbox.save(io.BytesIO(b"x"), "../../etc/passwd", slug="alpha", chat="../../beta/inbox")
    base = tenants.paths("alpha")["inbox"].resolve()
    assert base in p.resolve().parents


def test_place_moves_downloaded_file(root, tmp_path):
    src = tmp_path / "dl" / "photo.jpg"
    src.parent.mkdir()
    src.write_bytes(b"img")
    dst = spaceinbox.place(src, slug="beta", chat="-100")
    assert dst.read_bytes() == b"img" and not src.exists()
    assert tenants.paths("beta")["inbox"] in dst.parents


def test_no_space_inbox_returns_none(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_TENANTS_ROOT", str(tmp_path / "none"))
    assert spaceinbox.dest("alpha", "w1") is None
    assert spaceinbox.place(tmp_path / "x", slug="alpha", chat="w1") is None


def test_layout_inbox_group_writable():
    mode, group = tenants.LAYOUT["inbox"]
    assert mode == 0o2770 and group == tenants.GROUP_RO
