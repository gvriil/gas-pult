"""Экран «Штаб» (поручение владельца 29.11): доска штаба (md) + задачи + поручения → одна страница, только чтение."""

from pathlib import Path

from webtext import read_page

from gas_pult import access, board
from gas_pult.tasks import Tasks

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
DAY = 86400
NOW = 100 * DAY

MD = """# Доска

## 1. Три главных приоритета на эту неделю
| № | Приоритет | Почему сейчас | Ближайший шаг |
|---|---|---|---|
| П1 | **Открыть магазин** | аренда подписана | заказать витрины |
| П2 | Договор | цена выросла | встреча в четверг |
Остальное на паузе до пятницы: сайт.

## 2. Где результаты исследований
| Тема | Документ (Диск) | Главный вывод |
|---|---|---|
| Район | `Папка/док` — https://docs.example/d/1/edit | поток выше |
| Цены | `Исследования/цены` | дороже на 4 % |
| Тверь | 4 документа: https://a.example/1, https://a.example/2; https://a.example/3 | пилот |

## 3. Партнёры
| a | b |
|---|---|
| x | y |

## 6. Входящие
| № | Что вы сказали | Куда записано | Статус |
|---|---|---|---|
| В1 | Узнать про доставку | поручение | в работе |
"""


def test_from_file(tmp_path):
    f = tmp_path / "доска.md"
    f.write_text(MD, encoding="utf-8")
    b = board.from_file(str(f))
    assert b["src"] and b["name"] == "доска.md"
    assert b["priorities"][0] == {"n": "П1", "title": "Открыть магазин", "why": "аренда подписана",
                                  "next": "заказать витрины"}
    assert b["pause"].startswith("Остальное на паузе")
    assert b["research"][0]["url"] == "https://docs.example/d/1/edit" and b["research"][0]["doc"] == "Папка/док"
    assert b["research"][1] == {"topic": "Цены", "doc": "Исследования/цены", "url": "", "more": [],
                                "found": "дороже на 4 %"}
    assert b["research"][2]["url"] == "https://a.example/1"                       # несколько адресов в ячейке
    assert b["research"][2]["more"] == ["https://a.example/2", "https://a.example/3"]
    assert b["inbox"] == [{"n": "В1", "said": "Узнать про доставку", "where": "поручение", "state": "в работе"}]


def test_no_file():
    assert board.from_file("")["src"] is False
    assert board.from_file("/нет/такого.md")["src"] is False


def test_partners_of():
    assert board.partners_of("владелец + Наташа (Telegram)") == ["Наташа"]
    assert board.partners_of("окно gas-pult") == []
    assert board.partners_of("штаб (сам) → владелец (да на релей)") == []


def test_build():
    tasks = [
        {"id": "d1", "kind": "decision", "status": "waiting", "title": "Решение", "created": NOW - 10 * DAY},
        {"id": "a1", "kind": "other", "status": "todo", "title": "Старая", "created": NOW - 5 * DAY},
        {"id": "a2", "kind": "other", "status": "doing", "title": "Свежая правка", "created": NOW - 9 * DAY,
         "updated": NOW - DAY},
        {"id": "a3", "kind": "write", "status": "todo", "title": "Письмо клиенту", "with": "Клиент",
         "created": NOW, "updated": NOW},
        {"id": "a4", "kind": "other", "status": "done", "title": "Сделано", "created": NOW - 30 * DAY},
    ]
    tracks = [{"id": "T1", "what": "Счёт", "to": "Бухгалтер (Telegram)", "open": True, "state": "передана",
               "last": "", "stale": True, "age_h": 100},
              {"id": "T2", "what": "Внутреннее", "to": "окно gas-pult", "open": True, "state": "принята",
               "stale": False, "age_h": 1}]
    b = board.build("", tasks, tracks, now=NOW)
    assert b["src"] is False and b["decisions"]["n"] == 1
    assert {p["who"] for p in b["partners"]} == {"Клиент", "Бухгалтер"}
    st = {x["id"]: x for x in b["stale"]}
    assert st["a1"]["days"] == 5 and st["a1"]["by_created"]          # нет updated — честно «по дате создания»
    assert "a2" not in st                                              # правили вчера — не зависла
    assert st["a3"]["no_due"]                                          # обязательство человеку без даты
    assert st["T1"]["days"] == 4 and "d1" not in st and "a4" not in st


def test_tasks_updated(tmp_path):
    clock = iter([10.0, 20.0])
    t = Tasks(tmp_path / "tasks.json", clock=lambda: next(clock))
    a = t.add({"title": "x", "next": "сделать"})
    assert a["updated"] == a["created"]
    b = t.update(a["id"], {"next": "y"})
    assert (a["updated"], b["updated"]) == (10.0, 20.0)                # правка двигает отсчёт «без движения»


def test_owner_only_and_nav():
    assert "/api/board" in access.OWNER_ONLY
    html = read_page(WEB / "index.html")
    assert '$("navBoard").hidden = meta?.role !== "owner" || FOCUS' in html and 'part("board")' in html
    js = (WEB / "js" / "board.js").read_text(encoding="utf-8")
    assert "[правка с экрана «Штаб»]" in js                         # доску и поручения пульт не пишет — правка штабу


def test_decisions_order():
    """«Решить сегодня»: карточки 0012 по порядку (уточнение — ниже), старые решения без карточки — в конце."""
    def d(i, c, **kw):
        return {"id": i, "kind": "decision", "status": "waiting", "title": i, "next": "-", "created": c, **kw}
    tasks = [d("old1", 1), d("old2", 2), d("k1", 10, why="w"), d("k2", 11, if_yes="y"), d("k3", 12, clarify="?"),
             d("k4", 13, recommend="r"), d("k5", 14, risk="x"), d("k6", 15, undo="u"), d("hot", 3, urgent=True)]
    top = [t["id"] for t in board.build("", tasks, [], now=NOW)["decisions"]["top"]]
    assert top == ["k1", "k2", "k4", "k5", "k6"]                     # срочное старое решение — не выше карточек
