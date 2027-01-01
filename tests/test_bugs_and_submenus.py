"""Тесты исправлений из жучков (bugs/) и UX-аудита подменю веб-панели."""

from __future__ import annotations

import json
import re
from pathlib import Path

from test_project_chats import call
from test_project_chats import server as server
from webtext import read_page

from gas_pult import agy_journal

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_rename_antigravity_chat_without_tmux_sid_tag(server, monkeypatch, tmp_path):
    """Баги #31/#32: переименование чата Antigravity работает, даже если у окна ещё нет @gas_pult_sid."""
    p, base, wins, _pid, shop = server
    tok = p.auth.issue(1)
    conv_id = "11223344-5566-7788-99aa-bbccddeeff00"
    tr = tmp_path / "brain" / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    tr.parent.mkdir(parents=True)
    tr.write_text(json.dumps({"role": "user", "text": "привет agy"}) + "\n", encoding="utf-8")

    wins.wins.append({"id": "@82", "name": "agy-chat", "cmd": "agy", "mark": "antigravity", "harness": "antigravity",
                      "path": str(shop), "by": "", "sid": conv_id, "tag": "", "live": True,   # разговор называет
                      "channel": False, "profile": "antigravity"})                            # сам процесс agy
    saved_sids = []
    monkeypatch.setattr(wins, "set_sid", lambda wid, sid: saved_sids.append((wid, sid)), raising=False)
    monkeypatch.setattr(agy_journal, "current", lambda path, home=None, sid="": tr)

    code, d = call(base, "/api/title", {"w": "@82", "title": "Мой чат Antigravity"}, tok)
    assert code == 200 and d["title"] == "Мой чат Antigravity" and d["own"] is True
    assert saved_sids == [("@82", conv_id)]

    # В списке сессий новое название сразу отображается
    ss = {x["id"]: x for x in call(base, "/api/sessions", tok=tok)[1]["sessions"]}
    assert ss["@82"]["title"] == "Мой чат Antigravity" and ss["@82"]["title_own"] is True


def test_p0_submenu_and_bug_fixes_in_web_sources():
    """Статическая проверка исправлений P0/P1 багов в web/index.html и web/js/*.js."""
    idx = read_page(WEB / "index.html")
    # Размер ядра строго в лимите test_ui_parts
    assert len(idx.encode("utf-8")) < 770_000

    # P0-1: .sheet-bg выше мобильного .nav (z-index: 30)
    m = re.search(r"\.sheet-bg\s*\{[^}]*z-index:\s*(\d+)", idx)
    assert m and int(m.group(1)) > 30

    # P0-2: #chatMoreBtn скрыт на экране «Новый чат» (body.drafting)
    assert "body.drafting #chatMoreBtn" in idx

    # P0-3: palette.js открывает проект через navProject (переключая экран из чата)
    pal = (WEB / "js/palette.js").read_text(encoding="utf-8")
    assert "navProject(p.id)" in pal and "openProject(p.id)" not in pal

    # P0-4: share.js проверяет [data-close], а не falsy dataset.close
    shr = (WEB / "js/share.js").read_text(encoding="utf-8")
    assert 'closest("[data-close]")' in shr and "b?.dataset.close" not in shr

    # P0-5: brief.js использует шаблонную строку, а не сырой ${...} в одинарных кавычках
    brf = (WEB / "js/brief.js").read_text(encoding="utf-8")
    assert "'<div class=\"empty\">Календарь не подключён" not in brf

    # P0-6 & Баг #26: rename.js всегда показывает «Отмена» и проверяет pointerdown === bg
    ren = (WEB / "js/rename.js").read_text(encoding="utf-8")
    assert "data-close>Отмена</button>" in ren and "downBg" in ren

    # Баг #14: textarea в .field не растягивается вбок
    assert "resize: vertical" in idx

    # Баг #28: в FOCUS скрыты «Поднять выше» / «Опустить ниже»
    assert '|| FOCUS' in idx and 'moveItems = (row) =>' in idx

    # Баг #33: нет жёсткого «Claude занят» в статусе очереди/доставки
    assert "Claude занят и прочитает" not in idx

    # P1: в popMenu добавлена прокрутка, поддержка x.sub и [data-dmcp] в pointerdown
    assert "overflow-y: auto" in idx and "[data-dmcp]" in idx

    # P1: в settings.js есть подтверждение на выход и .setx закреплена не внутри скролла
    stg = (WEB / "js/settings.js").read_text(encoding="utf-8")
    assert "confirmDanger" in stg

    # P1: в people.js строка «Вы» (owner) помечена info: true
    ppl = (WEB / "js/people.js").read_text(encoding="utf-8")
    assert 'info: p.role === "owner"' in ppl

    # P1: в #menu фокуса скрыта дублирующая кнопка chatmcp
    assert "body.focus #menu [data-act=chatmcp]" in idx
