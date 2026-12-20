"""«Папка с документами»: человеку — только внутри его папки people/<id>/; владельцу — как раньше."""
import json
import subprocess
from pathlib import Path

import pytest

from gas_pult import mcp


class Claude:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, home=None, env=None):
        self.calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")


@pytest.fixture
def claude(monkeypatch, tmp_path):
    c = Claude()
    monkeypatch.setattr(mcp, "_claude", c)
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("HOME", str(tmp_path / "ownerhome"))
    (tmp_path / "ownerhome").mkdir()
    return c


def person(tmp_path, uid=1001):
    h = tmp_path / "data" / "people" / str(uid) / "claude"
    h.mkdir(parents=True)
    return h


def added(claude):
    return json.loads(next(c for c in claude.calls if c[0] == "add-json")[2])


def test_default_and_inside_ok(claude, tmp_path):
    h = person(tmp_path)
    mcp.Mcp().add("docs", "docs", {}, home=h)
    got = Path(added(claude)["env"]["GAS_DOCS_DIRS"])
    assert got == (h.parent / "documents").resolve() and got.is_dir()
    mcp.Mcp().add("docs", "docs2", {"folder": "прайсы/2026"}, home=h)
    assert (h.parent / "прайсы/2026").is_dir()


@pytest.mark.parametrize("bad", ["~/drive", "~/Документы", "~", "/etc", "../2002/documents", "a/../../2002",
                                 "documents:/etc", "/home"])
def test_outside_refused_and_nothing_started(claude, tmp_path, bad):
    h = person(tmp_path)
    with pytest.raises(ValueError):
        mcp.Mcp().add("docs", "docs", {"folder": bad}, home=h)
    assert not [c for c in claude.calls if c[0] == "add-json"]


def test_owner_folder_and_other_person_refused(claude, tmp_path):
    h, other = person(tmp_path, 1001), person(tmp_path, 1002)
    with pytest.raises(ValueError):
        mcp.Mcp().add("docs", "docs", {"folder": str(other.parent / "documents")}, home=h)


def test_symlink_escape_refused(claude, tmp_path):
    h = person(tmp_path)
    secret = tmp_path / "ownerhome" / "drive"
    secret.mkdir()
    (h.parent / "link").symlink_to(secret)
    with pytest.raises(ValueError):
        mcp.Mcp().add("docs", "docs", {"folder": "link"}, home=h)
    with pytest.raises(ValueError):
        mcp.Mcp().add("docs", "docs", {"folder": str(h.parent / "link" / "x")}, home=h)


def test_owner_unchanged(claude, tmp_path):
    mcp.Mcp().add("docs", "docs", {"folder": "~/drive"}, home=None)
    assert added(claude)["env"]["GAS_DOCS_DIRS"] == "~/drive"
