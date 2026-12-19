"""Меню чата: разработческие пункты — в подменю «Для разработчика», по-русски."""
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "sheets.js").read_text()


def test_dev_submenu():
    assert 'label: "Для разработчика"' in JS and "const devItems = [" in JS
    olds = ('label: "Команды Claude"', 'label: "В отдельное окно"', 'label: "Шаги"', 'label: "Подключить репозитории"')
    for old in olds:
        assert old not in JS
    for new in ("Команды агента", "Открыть в отдельном окне", "Шаги агента", "Репозитории GitHub"):
        assert f'label: "{new}"' in JS
