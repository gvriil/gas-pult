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


def test_marker_is_applied(request):
    marked = [i for i in request.session.items if i.get_closest_marker("static")]
    assert any(i.fspath.basename == "test_tasks_ux_static.py" for i in marked) or request.config.option.keyword
