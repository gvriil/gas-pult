"""В JavaScript панели нет оборотов Python: «" ".join(…)» у строки — TypeError.

19.12, после #797: «Прослушать» молчал у всех."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
PY_JOIN = re.compile(r"""(["'])[^"'\n]{0,3}\1\.join\(""")       # " ".join( / "".join( / ', '.join(


def test_no_python_string_join_in_web_js():
    bad = []
    for f in [WEB / "index.html", *sorted((WEB / "js").glob("*.js"))]:
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if PY_JOIN.search(line):
                bad.append(f"{f.name}:{n}: {line.strip()[:100]}")
    assert not bad, "строка.join(…) — оборот Python, в JS его нет:\n" + "\n".join(bad)
