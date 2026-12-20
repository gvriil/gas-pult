"""Снимок в ленте: пузырь снимается по пути файла, а не по тексту; в ленте — строка, не миниатюра (20.12)."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_byfile_in_both_modes():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "const byFile" in html
    assert html.count("|| byFile(a, b)") == 2          # обычный и простой режим


def test_compact_line_not_thumbnail():
    js = (WEB / "js" / "media.js").read_text(encoding="utf-8")
    assert '"Снимок: "' in js and "att-img" in js and 'createElement("img")' not in js.split("function lightbox")[0]


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_pending_dropped_by_path():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    fr = re.search(r"const FILE_RE = [^\n]+", html).group(0).split(", PIC_RE")[0]
    bf = re.search(r"const byFile = [^\n]+", html).group(0)
    box = (WEB / "js" / "outbox.js").read_text(encoding="utf-8")
    ns = box[box.index("export function notSeen"):].split("\n}\n")[0].replace("export ", "") + "\n}"
    code = f"""{ns}
{fr}; {bf}
const f = '/d/Входящие/a.png';
const mine = [{{ id: 'x', text: 'Файл из панели: ' + f, after: 0, born: Date.now(), state: 'sent' }}];
const t = 'Человек прислал снимок без подписи. Файл из панели: ' + f;
const hist = [{{ i: 1, role: 'user', ts: '2099-01-01 00:00', text: t }}];
const same = (a, b) => a.replace(/\\s+/g, ' ') === b.replace(/\\s+/g, ' ') || byFile(a, b);
if (notSeen(mine, hist, same).length) throw new Error('висит');
const other = [{{ i: 1, role: 'user', ts: '2099-01-01 00:00', text: 'другое' }}];
if (!notSeen(mine, other, same).length) throw new Error('снят зря');
"""
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
