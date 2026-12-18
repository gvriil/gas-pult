"""Владелец 18.12: в карточке человека в «Людях» — от какого пользователя Ubuntu пульт запускает его окна tmux.
Сначала на чтение; переназначение — следующим шагом."""
import os
from pathlib import Path

from gas_pult import tenants

JS = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/people.js").read_text(encoding="utf-8")


def test_with_space_is_space_user():
    assert tenants.linux_user("demo-space", "owner") == {
        "name": "pult_t_demo_space", "via": "space", "space": "demo-space"}


def test_without_space_is_panel_user():
    assert tenants.linux_user(None, "owner") == {"name": "owner", "via": "panel"}
    assert tenants.linux_user("", "owner") == {"name": "owner", "via": "panel"}


def test_broken_space_name_is_not_guessed():
    assert tenants.linux_user("Bad Name", "owner") == {"name": "", "via": "space", "space": "Bad Name"}


def test_panel_user_is_process_user():
    import pwd
    assert tenants.panel_user() == pwd.getpwuid(os.geteuid()).pw_name


def test_card_shows_it_to_owner_only():
    card = JS[JS.index("export function personSheet(p)"):]
    assert "...(owner || dev() ? [linuxRow(p)] : [])," in card
    row = JS[JS.index("const linuxRow"):JS.index("export function personSheet(p)")]
    assert '"Пользователь Ubuntu: "' in row and "info: true" in row and "run:" not in row      # только чтение
