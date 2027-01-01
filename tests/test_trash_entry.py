"""«Корзина чатов» — в «⋯» чата и в палитре; ключевые слова; подсказка ведёт на существующий пункт."""
from pathlib import Path

from webtext import read_page

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_trash_entry():
    core = read_page(WEB / "index.html")
    assert 'label: "Корзина чатов", icon: "trash", kw: "корзина удалённые' in core
    assert 'label: "Корзина чатов", icon: "trash", sub: "удалённые чаты' in (WEB / "js" / "sheets.js").read_text()
    assert "«Настройки» → «Корзина чатов»" in (WEB / "js" / "chatdel.js").read_text()


def test_trash_in_space_too():
    """Решение 0015: вид один — пункт есть и в пространстве; нет у наблюдателя и по фокус-ссылке."""
    sh = (WEB / "js" / "sheets.js").read_text()
    line = next(x for x in sh.splitlines() if 'label: "Корзина чатов"' in x)
    assert 'meta?.role !== "viewer" && !FOCUS ?' in line and "s.space" not in line
    pal = next(x for x in read_page(WEB / "index.html").splitlines() if 'id: "trash"' in x)
    assert "(own || rw && !FOCUS)" in pal and "space" not in pal
