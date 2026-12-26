"""Список быстрого набора ``static`` не врёт: файлы есть, тесты помечаются, серверных и браузерных среди них нет."""
from pathlib import Path

TESTS = Path(__file__).parent


def _names():
    return [x.strip() for x in (TESTS / "static_files.txt").read_text(encoding="utf-8").splitlines()
            if x.strip() and not x.startswith("#")]


def test_listed_files_exist_and_are_static():
    names = _names()
    assert len(names) > 100
    for n in names:
        src = (TESTS / n).read_text(encoding="utf-8")
        assert "playwright" not in src and "ThreadingHTTPServer" not in src, n
    assert [n for n in names if not (TESTS / n).is_file()] == []


def test_marker_hook_marks_listed_files_only():
    import conftest

    class Item:
        def __init__(self, f):
            self.fspath, self.marks = f, []

        def add_marker(self, m):
            self.marks.append(m)

    a, b = Item(str(TESTS / "test_tasks_ux_static.py")), Item(str(TESTS / "test_routes.py"))
    conftest.pytest_collection_modifyitems(None, [a, b])
    assert len(a.marks) == 1 and a.marks[0].name == "static" and b.marks == []
