"""T338: жучки 80d238d6 (гость по ссылке на проект не находил «Новый чат») и c61216d5 (в длинном листе нет крестика)."""
from pathlib import Path

from gas_pult import access

HTML = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/index.html").read_text(encoding="utf-8")


def test_project_link_shows_new_chat_button_in_the_chat_header():
    assert "data-fnewtop" in HTML
    assert 'aria-label="Новый чат: ${esc(f.name)}"' in HTML      # имя ≠ «Новый чат в проекте» кнопки пустого экрана
    a = HTML.index("const h = (FOCUS_PROJ() ? `<button type=\"button\" data-fproj")
    top = HTML[a:HTML.index("const cls = \"focus-exp\"", a)]
    assert "FOCUS_PROJ() && !FOCUS_DEMO()" in top                         # только ссылка на проект и не демо
    assert ":not([data-fdev]):not([data-fnewtop])" in HTML                # в чистой шапке чата кнопка не прячется
    assert "focusProjNew(nb)" in HTML


def test_project_link_may_create_a_chat_on_the_server_but_not_other_projects_paths():
    assert "/api/project/session" in access.FOCUS_PROJ_POST               # право уже есть; ссылка на сессию — нет
    assert "/api/project/session" not in access.FOCUS_POST
    assert "/api/new" not in access.FOCUS_PROJ_POST


def test_long_sheet_has_a_sticky_close_cross_short_sheet_does_not():
    assert "items.length > 7 ? `<button class=\"sx\"" in HTML
    assert ".sheet .sx { position: sticky" in HTML
    assert 'aria-label="${esc(closeLabel)}"' in HTML                      # подпись у крестика — тот же «Закрыть»
