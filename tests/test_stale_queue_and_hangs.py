"""20.12: плашка «в очереди — … прочитает по ходу работы» висела под давно прочитанным сообщением, а строка
«выполняет команду» и опрос застывали на телефоне. Причины: хвост переписки обновляет только последние 30 сообщений —
у старого состояние «в очереди» не менялось никогда; запрос без срока мог зависнуть и держать опрос навсегда; статус
хода не считался устаревшим."""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from gas_pult.panel.talks import TalksPart

INDEX = (Path(__file__).parent.parent / "src/gas_pult/web/index.html").read_text(encoding="utf-8")


def test_server_returns_current_queue_state_for_old_messages():
    items = [{"i": 3, "role": "user", "text": "снимок", "queued": "read"},
             {"i": 5, "role": "user", "text": "ещё в пути", "queued": "wait"},
             {"i": 6, "role": "assistant", "text": "ответ"}]
    me = SimpleNamespace(chat_history=lambda w, limit, before: (items, False))
    got = TalksPart.queued_states(me, {"id": "@1"}, [3, 5, 6, 99])
    assert got == {"3": "read", "5": "wait", "6": "", "99": ""}     # нет в очереди / нет такого — пусто: плашку снять


def test_history_route_answers_even_when_journal_is_unchanged():
    """Журнал не менялся (rev тот же), но у панели «в очереди» за пределами хвоста — состояние всё равно приходит."""
    from gas_pult.routes import sessions
    items = [{"i": 0, "role": "user", "text": "снимок", "queued": "read"}]
    panel = SimpleNamespace(
        chat_rev=lambda w, home: "abc-1-2", team_for=lambda w: [], pult=SimpleNamespace(home_of=lambda w: None),
        queued_states=lambda w, ids: {str(i): "read" for i in ids},
        chat_history=lambda w, limit, before: (items, False))
    me = SimpleNamespace(panel=panel, win=lambda x, stopped=False: {"id": "@1"}, focused=None, space=lambda: None,
                         who=lambda: ("tg", "owner", 1), product_seen=lambda items: None)
    out = sessions.history(me, {"w": "@1", "rev": "abc-1-2", "wait": "0,7"})
    assert out["same"] and out["queued"] == {"0": "read", "7": "read"}
    assert "queued" not in sessions.history(me, {"w": "@1", "rev": "abc-1-2"})     # без wait — как раньше


def test_panel_asks_for_old_waits_and_never_waits_forever():
    assert '"&wait=" + stale.join(",")' in INDEX and "applyQueued(h.queued)" in INDEX
    assert INDEX.count("AbortSignal.timeout(") >= 3          # загрузка, опрос хода, живая лента
    assert "ACT_STALE" in INDEX and "Date.now() - liveAct.at < ACT_STALE" in INDEX
    assert 'data-actx="reload"' in INDEX and 'x.dataset.actx === "reload"' in INDEX     # кнопка «Обновить»


@pytest.mark.skipif(not shutil.which("node"), reason="нет node")
def test_apply_queued_clears_the_plate_in_the_screen_list():
    start = INDEX.index("function applyQueued(map)")
    src = INDEX[start:INDEX.index("\n}\n", start) + 3]
    js = ("let hist = [{i: 3, role: 'user', queued: 'wait'}, {i: 5, role: 'user', queued: 'wait'},"
          " {i: 9, role: 'assistant'}];\n"
          + src + "\nconst a = applyQueued({3: 'read', 5: 'wait', 7: ''}), b = applyQueued({3: 'read'}), "
          "c = applyQueued({5: ''}), d = applyQueued(null);\n"
          "console.log(JSON.stringify({a, b, c, d, hist}));")
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["a"] is True and out["b"] is False and out["c"] is True and out["d"] is False
    assert out["hist"][0]["queued"] == "read" and "queued" not in out["hist"][1]   # прочитано; нет — без плашки
