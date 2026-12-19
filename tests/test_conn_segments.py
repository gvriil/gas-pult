"""«Подключения» по сегментам (владелец 19.12): Модели и подписки / Связь / Данные / Компьютеры / Для бизнеса.
Один код для владельца, участника и пространства — разница только в правах: входы «Компьютеры» и «Токены 1С и CRM»
показываются при тех же условиях, что были у пунктов настроек. Проверяем в node на каталоге пульта (mcp.CATS,
PRESETS, CONNECTORS)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from gas_pult import mcp

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="нужен node")


def node(tmp_path, body: str):
    (tmp_path / "c.mjs").write_text((WEB / "js/connections.js").read_text(encoding="utf-8"), encoding="utf-8")
    code = ("globalThis.esc = (x) => String(x); globalThis.mono = (t, id) => `<i>${id}</i>`;\n"
            f"const C = await import('{tmp_path / 'c.mjs'}');\n" + body)
    r = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_every_catalog_section_lands_in_a_segment(tmp_path):
    cats = sorted({c["id"] for c in mcp.CATS} | {p["cat"] for p in mcp.PRESETS} | {c["cat"] for c in mcp.CONNECTORS})
    got = node(tmp_path, f"const L = {json.dumps(cats)};\n"
                         "console.log(JSON.stringify(Object.fromEntries(L.map((c) => [c, C.segOf(c)]))));")
    assert got["ai"] == "models" and got["messengers"] == "link" and got["mail"] == "link"
    assert got["docs"] == "data" and got["research"] == "data" and got["other"] == "data"
    assert set(got.values()) <= {"models", "link", "data", "pc", "biz"}
    segs = node(tmp_path, "console.log(JSON.stringify(C.SEGS.map((s) => s[1])));")
    assert segs == ["Модели и подписки", "Связь", "Данные", "Компьютеры", "Для бизнеса"]
    unknown = node(tmp_path, "console.log(JSON.stringify(C.segOf('новый-раздел-сервера')));")
    assert unknown == "data"                                                                   # неизвестный — «Данные»


@pytest.mark.parametrize("role,space,focus,pc,biz", [
    ("owner", False, False, True, True),
    ("owner", True, False, True, False),           # владелец внутри пространства — токены только в своём
    ("admin", False, False, False, False),
    ("member", False, False, False, False),
    ("member", True, False, False, True),          # человек пространства — свои токены
    ("viewer", True, False, False, False),
    ("owner", False, True, False, False),          # по фокус-ссылке входов нет
])
def test_entry_tiles_follow_the_old_settings_rules(tmp_path, role, space, focus, pc, biz):
    body = (f"globalThis.meta = {{ role: '{role}', space: {str(space).lower()} }};\n"
            f"const d = {{ focus: {str(focus).lower()} }};\n"
            "console.log(JSON.stringify({ pc: C.goTiles('pc', d).includes('data-go=\"bridge\"'),"
            " biz: C.goTiles('biz', d).includes('data-go=\"apitokens\"'), other: C.goTiles('data', d) }));")
    got = node(tmp_path, body)
    assert got == {"pc": pc, "biz": biz, "other": ""}, (role, space, focus, got)
