"""«Ответить», полоса пространств, плашки обновления и связи — на ролях: 36 px, вес 500, без янтарной роли."""

import re
from pathlib import Path

INDEX = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text(encoding="utf-8")


def test_reply_is_plain_small_button():
    assert 'class="btn sm reply"' in INDEX and "btn approval" not in INDEX and ".btn.approval" not in INDEX


def test_bars_use_role_size_and_weight():
    spaces = re.search(r"\.spaces button \{ display: inline-flex[^}]*\}", INDEX, re.S).group(0)
    assert "min-height: 36px" in spaces and "font-weight: 500" in spaces
    upd = re.search(r"\.upd button \{[^}]*\}", INDEX).group(0)
    net = re.search(r"\.net button \{[^}]*\}", INDEX).group(0)
    assert "min-height: 36px" in upd and "font-weight: 500" in upd and "font-weight: 600" not in upd
    assert "min-height: 36px" in net and "font-weight: 500" in net
