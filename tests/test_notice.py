"""Чужой код назван в NOTICE.md, а тексты лицензий лежат рядом (T754, 01.01).

NOTICE.md говорил «чужого кода в репозитории нет», а в нём лежали два шрифта и переработанный декодер. Глазами такое
не видно, поэтому опись сверяется с кодом: новый пакет или вшитый шрифт без строки в NOTICE.md — красный тест.
"""
import ast
import json
import re
import sys
import tomllib
from pathlib import Path

from gas_pult import messengers

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src/gas_pult"
NOTICE = (ROOT / "NOTICE.md").read_text(encoding="utf-8")
PACKAGE = {"piper": "piper-tts", "pokka": "pokka-tts", "pymax": "maxapi-python"}    # в коде — одно имя, в pip — другое


def _pip(line):
    return re.sub(r"[-_.]+", "-", re.match(r"[\w.-]+", line)[0]).lower()


def _unnamed(packages):
    return sorted(p for p in packages if f"`{p}`" not in NOTICE)


def test_imports_are_named():
    files = list(SRC.rglob("*.py"))
    known, seen = sys.stdlib_module_names | {"gas_pult"} | {f.stem for f in files}, set()
    for f in files:
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = ([a.name for a in n.names] if isinstance(n, ast.Import) else
                     [n.module] if isinstance(n, ast.ImportFrom) and not n.level else [])
            seen |= {PACKAGE.get(top, _pip(top)) for top in {m.split(".")[0] for m in names} - known}
    assert "torch" in seen and "webauthn" in seen                       # скан не ослеп
    assert _unnamed(seen) == [], "код подключает чужой пакет — назовите его и лицензию в NOTICE.md"


def test_declared_packages_are_named():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    asked = {_pip(r) for lines in project["optional-dependencies"].values() for r in lines}
    asked |= {_pip(r) for f in (SRC / "asr").glob("requirements*.txt")
              for r in f.read_text(encoding="utf-8").splitlines() if r and not r.startswith("#")}
    asked |= {_pip(messengers.TELETHON), _pip(messengers.PYMAX), "signal-cli"}
    asked |= json.loads((messengers.WA_NODE / "package.json").read_text(encoding="utf-8"))["dependencies"].keys()
    npx = set(re.findall(r'"(@[\w/-]+)@\d', (ROOT / "bridge/gas-pult-bridge.mjs").read_text(encoding="utf-8")))
    assert npx                                                          # мост к компьютеру ставит свой пакет сам
    assert _unnamed(asked | npx) == [], "пакет ставится, но не назван в NOTICE.md"


def test_fonts_inside_are_named():
    fonts = [f.relative_to(ROOT).as_posix() for f in (SRC / "web").rglob("*")
             if f.suffix in (".js", ".css", ".html", ".woff2", ".woff", ".ttf", ".otf")
             and (b"d09GMg" in (raw := f.read_bytes()) or raw[:4] in (b"wOF2", b"wOFF", b"OTTO", b"\0\1\0\0"))]
    assert len(fonts) >= 2
    assert _unnamed(fonts) == [], "шрифт вшит в репозиторий — впишите его в «Лежит в репозитории» и положите лицензию"


def test_license_texts_are_here():
    linked = set(re.findall(r"\]\((LICENSES/[^)]+)\)", NOTICE))
    assert linked == {f.relative_to(ROOT).as_posix() for f in (ROOT / "LICENSES").iterdir()}
    for name in linked:
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "opyright" in text and len(text) > 900, name
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "LICENSES/*" in project["project"]["license-files"]          # тексты едут и в собранный пакет
    assert "LICENSES" in project["tool"]["hatch"]["build"]["targets"]["sdist"]["include"]
