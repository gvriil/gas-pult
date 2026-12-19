"""«Изменить порядок» пунктов меню: порядок хранится у каждого человека отдельно (/api/prefs, menu_order)."""

from gas_pult import people


def test_order_saved_per_person_and_resettable(tmp_path):
    pp = people.People(tmp_path / "people.json", owners=[1])
    assert pp.prefs(7)["menu_order"] == {}
    pp.set_prefs(7, menu_order={"Настройки": ["Язык", "Тема", "Язык"], "Чат": ["Новый", "Старый"]})
    assert pp.prefs(7)["menu_order"] == {"Настройки": ["Язык", "Тема"], "Чат": ["Новый", "Старый"]}
    assert pp.prefs(8)["menu_order"] == {}
    pp.set_prefs(7, menu_order={"Чат": None})
    assert pp.prefs(7)["menu_order"] == {"Настройки": ["Язык", "Тема"]}
    pp.set_prefs(7, lang="en")
    assert pp.prefs(7)["menu_order"] == {"Настройки": ["Язык", "Тема"]}


def test_owner_has_own_store_and_garbage_is_dropped(tmp_path):
    pp = people.People(tmp_path / "people.json", owners=[1])
    pp.set_prefs(1, menu_order={"Меню": ["А", 5, "", "Б" * 200, "В"], 3: ["x"], "Пусто": []})
    assert pp.prefs(1)["menu_order"] == {"Меню": ["А", "В"]}
    many = {f"м{i}": ["а"] for i in range(80)}
    pp.set_prefs(1, menu_order=many)
    assert len(pp.prefs(1)["menu_order"]) <= people.MENU_KEYS


def test_panel_wires_order_editor():
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
    core = (web / "index.html").read_text(encoding="utf-8")
    part = (web / "js" / "menuorder.js").read_text(encoding="utf-8")
    assert "items = skey ? menuSorted(skey, items) : items" in core
    assert "data-ord" in core and 'part("menuorder")' in core
    assert "draggable" in part and "data-up" in part and "data-down" in part and "data-reset" in part
    assert 'api("/api/prefs", { menu_order:' in part and "reset ? null : labels" in part
    assert 'querySelector(".t").textContent = clean(r.it.label)' in part and "${clean(" not in part


def test_pop_menus_and_counters_use_stable_key():
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
    core = (web / "index.html").read_text(encoding="utf-8")
    part = (web / "js" / "menuorder.js").read_text(encoding="utf-8")
    assert "const menuKey = (it) => String(it.id ??" in core and "menuKey(a[0])" in core
    assert "if (opt.key) items = menuSorted(opt.key, items)" in core and "button[data-ord]" in core
    assert core.count('key: "nav.row"') == 4 and 'key: "nav.more"' in core
    assert "key: menuFixed(it) ? null : menuKey(it)" in part and "opt.key || title" in part


def test_sheet_order_key_is_stable_id_not_title():
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
    core = (web / "index.html").read_text(encoding="utf-8")
    part = (web / "js" / "menuorder.js").read_text(encoding="utf-8")
    assert 'function sheet(title, items, closeLabel = "Закрыть", sid = "")' in core
    assert "const skey = sid || help;" in core
    assert "items = skey ? menuSorted(skey, items) : items;" in core and "skey && menuMovable(items)" in core
    assert "items = menuSorted(title, items)" not in core and "{ key: skey }" in core
    assert part.count("closeLabel, mkey") == 2
