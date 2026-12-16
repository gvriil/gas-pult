"""Новое меню (T133): таблица «раздел → где теперь» сходится с кодом; раздел — не больше двух нажатий."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "gas_pult" / "web"
MENU = (WEB / "js" / "menu.js").read_text(encoding="utf-8")
CORE = (WEB / "index.html").read_text(encoding="utf-8")
DOC = (ROOT / "docs" / "NEW_MENU.md").read_text(encoding="utf-8")

SECTION = re.compile(r'\{ id: "([\w-]+)", title: "([^"]+)", was: "([^"]+)", path: \[([^\]]*)\]')
SECTIONS = {m[0]: {"title": m[1], "was": m[2], "path": re.findall(r'"([^"]+)"', m[3])} for m in SECTION.findall(MENU)}

# Прежние входы в разделы (из кода ядра) → раздел нового меню. Появился новый вход — сюда и в таблицу docs/NEW_MENU.md.
OLD = {
    'id="navNew"': "new-chat",
    'id="navToday"': "today",
    'id="navTasks"': "orders",
    'id="navBoard"': "board",
    'id="navMeet"': "meetings",
    'id="navSys"': "system",
    'id="navSpend"': "spend",
    'id="navSet"': "settings",
    'id="navHome"': "assistant",
    'id="tasksTop"': "orders",
    'id="settingsBtn"': "settings",
    'data-space="term"': "terminal",
    'data-space="desk"': "browser",
    'data-space="brief"': "today",
    'id="projSegBtn"': "pic",
    'data-v="commands"': "commands",
    'data-v="integrations"': "integrations",
}
NOT_SECTIONS = {
    "nav",
    "navBg",
    "navBtn",
    "navCloseBtn",
    "navFoldBtn",
    "navList",
    "navMoreBtn",
    "navQ",
    "navQBox",
    "navSearchBtn",
}


def test_table_is_complete_and_short():
    assert len(SECTIONS) == 16, sorted(SECTIONS)
    for sid, s in SECTIONS.items():
        assert 1 <= len(s["path"]) <= 2, f"«{s['title']}» — {len(s['path'])} нажатия: больше двух нельзя"
        assert s["path"][0] in ("profile",) or s["path"][0].startswith("tab:"), sid
        if s["path"][0] == "profile":
            assert s["path"][1] == f"item:{sid}"


def test_every_old_entry_point_is_mapped():
    for token, sid in OLD.items():
        assert token in CORE, f"{token} исчез из ядра — уберите строку из OLD и таблицы"
        assert sid in SECTIONS, f"{token} → «{sid}»: раздела нет в таблице"
    assert 'b.id = "navOv"' in (WEB / "js" / "overview.js").read_text(
        encoding="utf-8"
    )  # «Обзор» заводит js/overview.js
    assert "overview" in SECTIONS
    # новый пункт в левой панели без записи в таблице — отказ: меню не должно терять разделы молча
    ids = set(re.findall(r'id="(nav[A-Za-z]*)"', CORE))
    known = {re.sub(r'^id="|"$', "", k) for k in OLD if k.startswith("id=")}
    stray = ids - known - NOT_SECTIONS
    assert not stray, f"в левой панели новые пункты {sorted(stray)}: внесите в таблицу docs/NEW_MENU.md и в OLD"


def test_go_map_sections_are_reachable():
    """Экраны карты ``go:`` ядра, бывшие верхним уровнем, открываются из нового меню или остаются в «Настройках»."""
    top = {
        "go:sessions": "assistant",
        "go:commands": "commands",
        "go:integrations": "integrations",
        "go:settings": "settings",
        "go:settings.people": "people",
        "go:settings.cost": "spend",
    }
    for key, sid in top.items():
        assert f'"{key}"' in CORE, key
        assert sid in SECTIONS, (key, sid)


def test_doc_table_matches_code():
    rows = {m[0]: m[1] for m in re.findall(r"^\| `([\w-]+)` \| ([^|]+) \|", DOC, flags=re.M)}
    assert set(rows) == set(SECTIONS), sorted(set(rows) ^ set(SECTIONS))
    for sid, s in SECTIONS.items():
        assert rows[sid].strip() == s["title"], (sid, rows[sid])
    for sid in SECTIONS:
        taps = len(SECTIONS[sid]["path"])
        assert re.search(rf"^\| `{re.escape(sid)}` .*\| {taps} \|$", DOC, flags=re.M), (
            f"{sid}: число нажатий в таблице не {taps}"
        )


def test_menu_is_owner_only_and_core_stays_small():
    assert (
        'owner() && st(KEY) !== "old"' in MENU and "!FOCUS && !SLINK" in MENU
    )  # участникам, гостям и пространствам — без изменений
    assert 'DEMO ? params.get("menu") === "2"' in MENU  # в демо меню прежнее, пока не попросили menu=2
    assert "export const allowed = () => owner()" in MENU  # правило боя — только владелец
    assert len(CORE.encode()) < 770000
    assert 'part("menu")' in CORE and not re.search(
        r"position:\s*fixed\s*;", MENU
    )  # fixed — в ядре, в реестре FIXED_OK
    assert ".menu2 {" in CORE and '".menu2"' in CORE


def test_old_counters_and_words_are_not_touched():
    """D10–D13 не утверждены: число на «Поручениях» — как на значке «Задачи» (taskNums().urgent), подписи прежние."""
    assert "taskNums().urgent" in MENU
    for word in ("Ждут вас", "Примите результат", "Ждём ответа", "Есть вопрос"):
        assert word not in MENU, f"«{word}» — слова D12; в меню их нет"
