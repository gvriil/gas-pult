"""T418: красный счётчик «Задач» в шапке = «Срочно» + красные «Поручения» (то, что красное в окне)."""
import json
from pathlib import Path

from gas_pult import tracks

HTML = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text(encoding="utf-8")


def test_red_count_matches_sheet_rule(tmp_path):
    f = tmp_path / "t.json"
    now = "2026-12-26 10:00:00"
    old = "2026-12-20 10:00:00"
    mk = lambda i, state, upd: {"id": i, "what": i, "to": "x", "state": state, "created": upd, "updated": upd}  # noqa: E731
    rows = [mk("a", "нужно_решение", now), mk("b", "провал", now), mk("c", "в_работе", old),
            mk("d", "в_работе", now), mk("e", "готово", old)]
    f.write_text(json.dumps({"tasks": rows}), encoding="utf-8")
    # решение, провал, без движения; свежая в работе и готовая — нет
    assert tracks.red_count(f, tracks._ts(now) + 3600) == 3


def test_header_counter_adds_red_tracks():
    assert "(t.trk_red || 0)" in HTML
