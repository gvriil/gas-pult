"""Аудит Antigravity, раздел 5 «Переписка»: кнопки на ролях (36/32 px, вес 500, радиус 8, нейтральный цвет)."""

import re
from pathlib import Path

_SIMPLE = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/simple.js").read_text(encoding="utf-8")   # T752

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8") + _SIMPLE


def block(sel: str) -> str:
    return re.search(r"(?m)^\s*" + re.escape(sel) + r" \{([^}]*)\}", INDEX, re.S).group(1)


def test_older_is_quiet_small_centered():
    assert 'class="btn quiet sm" id="older"' in INDEX and 'class="btn quiet sm" type="button" data-solder' in INDEX
    assert "#older, [data-solder] { display: flex; margin: 8px auto; }" in INDEX


def test_status_row_buttons_neutral_and_sized():
    actx, act = block(".actx button"), block(".act button")
    assert "var(--accent-primary)" not in actx and "font-weight: 500" in actx and "min-height: 44px" in actx
    assert "var(--accent-primary)" not in act and "font-weight: 500" in act
    assert "color: var(--status-danger)" in block(".actx button.stop")      # «Остановить» — по решению штаба


def test_message_actions_and_state_links():
    acts = block(".chat .acts button")
    assert "var(--radius-pill)" not in acts and "min-height: 32px" in acts and "font-weight: 500" in acts
    assert "font-weight: 600" not in block(".chat .state button.link, .edit-bar .link")


def test_commands_not_red_and_not_stretched():
    assert 'class="btn sm ${c.danger ? "danger"' not in INDEX
    assert 'b.hasAttribute("data-danger") ? ask() : go(false);' in INDEX
    money = INDEX.split(".money-act .btn {", 1)[1].split("}", 1)[0]
    assert "flex: 1 1 160px" not in money
    assert "flex: 1 1 auto" not in INDEX.split(".cmd .acts .btn {", 1)[1].split("}", 1)[0]
    cmds = (WEB / "js" / "commands.js").read_text(encoding="utf-8")
    assert 'class="btn sm ${c.danger' not in cmds


def test_chips_menu_record_corners_and_sizes():
    assert "min-height: 44px" in block(".dchip") and "radius-md" not in block(".menu button")
    assert "font-weight: 600" not in block(".recbar button") and "radius-pill" not in block(".recbar button")
    nq = (WEB / "js" / "nextq.js").read_text(encoding="utf-8").split(".nextq .nq {", 1)[1].split("}", 1)[0]
    media = (WEB / "js" / "media.js").read_text(encoding="utf-8")
    assert "radius-md" not in nq and 'class="lb-x"' in media and "✕" not in media
