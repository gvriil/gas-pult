"""T165: первый экран панели не ждёт медленную проверку «Claude готов?» (``/api/setup/status``)."""

import re
from pathlib import Path

CORE = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text(encoding="utf-8")


def start_body() -> str:
    m = re.search(r"^async function start\(\) \{\n(.*?)^\}\n", CORE, re.S | re.M)
    assert m, "start() не найдена"
    return m.group(1)


def test_first_screen_does_not_wait_for_setup_status():
    body = start_body()
    assert "loadSetup()" in body                              # проверка запускается
    assert not re.search(r"await\s+loadSetup\(", body)       # и не держит show("home")
    assert body.index("loadSetup()") < body.index('show("home")')


def test_only_meta_is_awaited_before_the_home_screen():
    body = start_body()
    before = body[: body.index('show("home")')]
    assert re.findall(r"await\s+(\w+(?:\.\w+)?)", before) == ["api"]    # единственное ожидание — /api/meta
