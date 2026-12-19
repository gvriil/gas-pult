"""Карта навигации 19.11, шаг 2: настройки по группам, код — в части js/settings.js (ядро освобождено)."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
SET = (WEB / "js/settings.js").read_text(encoding="utf-8")


def test_settings_are_a_lazy_part():
    assert 'part("settings").then((m) => m.open())' in INDEX
    assert "const legend = () => part(\"settings\").then((m) => m.legend());" in INDEX
    assert 'sheet("Настройки", [' not in INDEX and "function legend()" not in INDEX


def test_groups_in_order_and_nothing_lost():
    titles = re.findall(r'\{ title: "([^"]+)"', SET)
    assert titles == ["Внешний вид и язык", "Аккаунт и вход", "Подключения и оплата", "Команда и клиенты",
                      "Система и справка"]                                 # владелец 20.11: 5 разделов по Gemini
    for label in ('label: "Тема", icon: "eye", seg:', "Размер текста", "Анкеты клиентов", "Ключи входа — Face ID",
                  "Способы входа",
                  "Ссылки: где открывать", "Компьютеры — ваш браузер", "Брифинг: источники и время",
                  "Почта для входа и оповещений", "Уведомления", "Проверка", 'T("st.title")', '"Команда и права"',
                  "Корзина чатов", "Фокус-ссылки", "Модель по умолчанию", "Расход и лимиты",
                  'T("caps.title")', '"Язык: "', "Обозначения", "Пройти тур", "Перезагрузить панель",
                  "Выйти на этом устройстве", 'go("go:integrations")'):
        assert label in SET, label
    assert ".filter((g) => g.items.some((x) => !x.head))" in SET           # пустая для роли группа не показывается


def test_role_conditions_kept():
    """Слепая проверка #341: условия показа — те же, что в прежнем плоском списке (перенос строк без правок)."""
    for cond, label in (('meta?.role === "owner" && !FOCUS', "Анкеты клиентов"),
                        ('meta?.space && meta?.role !== "owner"', 'T("dev.title")'),
                        ("deskLinks()", "Ссылки: где открывать"), ('meta?.role === "owner"', "Компьютеры"),
                        ('meta?.role === "owner"', "Брифинг"),
                        ('meta?.role === "owner"', '"Проверка"'),
                        ('meta?.role === "owner" && dev("dev_models_mcp")', 'T("st.title")'),
                        ("isBoss()", '"Команда и права"'),
                        # корзина своих чатов (GAS-126): не наблюдателю, не в пространстве и не по фокус-ссылке
                        ('meta?.role !== "viewer" && !meta?.space && !FOCUS', "Корзина чатов"),
                        ('meta?.role !== "viewer" && !meta?.space && !FOCUS', "Фокус-ссылки"),   # свои ссылки (GAS-126)
                        ('meta?.role === "owner"', "Модель по умолчанию"),
                        ('meta?.role !== "viewer"', "Расход и лимиты"),
                        ("UI", 'T("caps.title")'), ('meta?.via === "browser"', "Выйти на этом устройстве"),
                        ("tgBig()", "Во весь экран")):
        line = next(x for x in SET.splitlines() if label in x)
        assert f"...({cond} ? [" in line, (label, line[:100])


def test_one_connections_entry_for_everyone():
    """0015 + владелец 19.12: набор один для всех, разница — в правах. Один пункт «Подключения» — не наблюдателю, всем
    остальным (владелец, админ, участник, человек пространства); у пространства своего листа больше нет."""
    lines = [x for x in SET.splitlines() if 'label: "Подключения"' in x]
    assert len(lines) == 1 and 'go("go:integrations")' in lines[0] and "spacemcp" not in lines[0]
    assert '...(meta?.role !== "viewer" ? [{ label: "Подключения"' in lines[0]


def test_no_country_item():
    """Решение владельца 20.11: страну не спрашиваем — пункта «Страна» в настройках нет."""
    assert 'label: "Страна"' not in SET
