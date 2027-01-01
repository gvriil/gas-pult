"""uv.lock совпадает с pyproject.toml, а torch в нём — сборка для процессора (T754, 01.01).

По замку собирается окружение сервера (CONTRIBUTING.md, «Окружение сервера»). Зависимость поменяли, а замок забыли —
сервер молча остался бы на прежнем наборе. Без своего индекса torch тянет 19 пакетов для видеокарт: 3,4 ГБ вместо 0,6.
"""
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
LOCK = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))


def _asked(extra, line):
    name, spec = re.fullmatch(r"([\w.-]+)\s*(.*)", line).groups()
    return extra, re.sub(r"[-_.]+", "-", name).lower(), spec


def test_lock_matches_pyproject():
    asked = {_asked("", r) for r in PROJECT["dependencies"]}
    asked |= {_asked(e, r) for e, lines in PROJECT["optional-dependencies"].items() for r in lines}
    locked = set()
    for r in next(p for p in LOCK["package"] if p["name"] == PROJECT["name"])["metadata"]["requires-dist"]:
        extra = re.search(r"extra == '(.+?)'", r.get("marker", ""))
        locked.add((extra[1] if extra else "", r["name"], r.get("specifier", "")))
    assert locked == asked, "зависимости изменились — выполните `uv lock` и положите uv.lock в тот же PR"
    assert LOCK["requires-python"] == PROJECT["requires-python"]


def test_torch_is_for_cpu():
    gpu = [p["name"] for p in LOCK["package"] if re.match(r"nvidia-|cuda-|triton$", p["name"])]
    assert gpu == [], "в замок вернулись пакеты для видеокарт — проверьте [tool.uv.sources] в pyproject.toml"
    builds = [p["version"] for p in LOCK["package"]
              if p["name"] == "torch" and p["source"]["registry"].startswith("https://download.pytorch.org/")]
    assert len(builds) == 1 and builds[0].endswith("+cpu"), builds
