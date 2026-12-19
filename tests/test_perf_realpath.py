"""T165: ``of_path`` не обходит файловую систему заново на каждое окно; результат тот же."""

import os

from gas_pult import projects


def test_real_cached_remembers_and_expires(tmp_path, monkeypatch):
    calls = []
    real = os.path.realpath
    monkeypatch.setattr(projects.os.path, "realpath", lambda p: calls.append(p) or real(p))
    projects._REAL.clear()
    a = projects.real_cached(str(tmp_path), now=100.0)
    assert projects.real_cached(str(tmp_path), now=101.0) == a and len(calls) == 1
    assert projects.real_cached(str(tmp_path), now=100.0 + projects.REAL_TTL + 1) == a and len(calls) == 2


def test_link_change_is_seen_after_ttl(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    link = tmp_path / "x"
    link.symlink_to(tmp_path / "a")
    projects._REAL.clear()
    assert projects.real_cached(str(link), now=0.0) == str(tmp_path / "a")
    link.unlink()
    link.symlink_to(tmp_path / "b")
    assert projects.real_cached(str(link), now=1.0) == str(tmp_path / "a")                 # ещё помнится
    assert projects.real_cached(str(link), now=projects.REAL_TTL + 1) == str(tmp_path / "b")


def test_of_path_same_answers(tmp_path):
    home = tmp_path / "h"
    (home / "projects/a/sub").mkdir(parents=True)
    (home / "projects/b").mkdir(parents=True)
    st = projects.Store(tmp_path / "p.json", str(home))
    d = {"projects": {"pa": {"path": "~/projects/a"}, "pb": {"path": "~/projects/b", "paths": ["~/projects/a/sub"]}},
         "sessions": {}}
    projects._REAL.clear()
    got = [st.of_path(d, str(home / x)) for x in ("projects/a", "projects/a/sub/x", "projects/b", "projects", "")]
    assert got == ["pa", "pb", "pb", None, None]                      # самое длинное совпадение, как раньше
    assert [st.of_path(d, str(home / x)) for x in ("projects/a", "projects/b")] == ["pa", "pb"]     # из памяти — то же
