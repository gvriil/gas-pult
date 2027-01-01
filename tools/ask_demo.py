"""Длинные просьбы агента для демо и тестов: письмо, команда, план, правка, вопросы.

    PYTHONPATH=src python tools/ask_demo.py      — обновить строку ``const ASK_DEMO`` в src/gas_pult/web/js/demo.js

Экраны нарисованы так, как рисует Claude Code 2.1.358 в высоком окне (400 колонок), и разобраны тем же кодом, что на
сервере (``askfull.read``): вид ответа ``/api/ask`` и вид демо не расходятся (tests/test_ask_card.py). Данные выдуманы.
В демо: ``?demo&dev&open=@2&tool=mail`` — режим кода, ``?demo&simple=1&ask=mail`` — простой режим.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from gas_pult import askfull

WIDTH = 400
LINE, DASH, ROOF, EDGE = "─" * WIDTH, "╌" * WIDTH, "▔" * WIDTH, "  " + "╌" * (WIDTH - 2)
FOOT = ["", " tab to amend · ctrl+x r to report unwanted prompt · esc to cancel"]
PICK = ["", "  ↑/↓ to navigate · enter to select · esc to cancel"]

LETTER = """Добрый день, Анна!

Мы посмотрели Ваш сайт и собрали предложение по переезду на новый сервер. Ниже — что сделаем, \
в какие сроки и сколько это стоит.

1. Копия сайта и базы. Делаем полную копию и проверяем, что она открывается. Срок — 1 рабочий день.
2. Настройка нового сервера. Ставим то же окружение, сертификат и ежедневные копии. Срок — 2 рабочих дня.
3. Пробный запуск. Сайт открывается по временному адресу. Вы проверяете каталог, корзину и оплату. \
Срок — 2 дня на Вашу проверку.
4. Переключение адреса. Делаем ночью, перерыв — не больше 15 минут.
5. Наблюдение. Две недели смотрим за ошибками и скоростью, старый сервер держим включённым.

Стоимость — 48 000 ₽. Предоплата 50 %, остаток — после двух недель наблюдения. \
Сервер оплачиваете Вы напрямую, около 2 300 ₽ в месяц.

Что нужно от Вас: доступ к текущему хостингу, доступ к домену и человек, который проверит оплату на пробном сайте.

Если всё подходит, ответьте на это письмо — пришлём договор и счёт. Предложение действует до 20 января.

С уважением,
Мария, студия «Причал»"""

COMMAND = """cd ~/projects/shop
git fetch origin && git merge --ff-only origin/main
npm ci --no-audit
npm run build
rsync -a --delete dist/ deploy@shop.example.com:/var/www/shop/new/
ssh deploy@shop.example.com 'set -e
  cp -a /var/www/shop/current /var/www/shop/backup-$(date +%F)
  mv /var/www/shop/current /var/www/shop/old
  mv /var/www/shop/new /var/www/shop/current
  sudo systemctl reload nginx
  curl -fsS https://shop.example.com/health'
rm -rf dist node_modules/.cache"""

PLAN = """Переезд магазина на новый сервер

Цель: сайт открывается быстрее, перерыв в работе — не больше 15 минут.

1. Снять копию сайта и базы, проверить, что она открывается.
2. Настроить новый сервер: окружение, сертификат, ежедневные копии.
3. Перенести копию и открыть её по временному адресу.
4. Проверить каталог, корзину, оплату и письма покупателям.
5. Ночью переключить адрес и смотреть за ошибками две недели.

┌───────────────┬───────────┬──────────────────────────┐
│ Шаг           │ Срок      │ Что может пойти не так   │
├───────────────┼───────────┼──────────────────────────┤
│ Копия         │ 1 день    │ не хватит места          │
│ Новый сервер  │ 2 дня     │ старая версия библиотеки │
│ Переключение  │ 15 минут  │ адрес обновится не сразу │
└───────────────┴───────────┴──────────────────────────┘

Откат: вернуть прежний адрес — старый сервер работает ещё две недели."""

EDIT = [" 11  ## Условия", " 12 -Срок работ — 10 рабочих дней.", " 12 +Срок работ — 5 рабочих дней.", " 13  ",
        " 14 -Стоимость — 62 000 ₽, предоплата 100 %.", " 14 +Стоимость — 48 000 ₽, предоплата 50 %.",
        " 15 +Остаток — после двух недель наблюдения.", " 16  ", " 17  ## Что нужно от заказчика",
        " 18  - доступ к хостингу", " 19 +- доступ к домену", " 20 +- человек, который проверит оплату"]

REPORT = ("Утренний отчёт задаёт порядок дня: его читают первым, часто с телефона и на ходу. Сейчас он занимает четыре "
          "экрана, и важное теряется среди мелочей.", "Можно оставить только то, что ждёт Вашего решения, или показать "
          "весь день целиком. От выбора зависит, что придёт завтра в 9:00: короткое сообщение, сводка на один экран "
          "или полный документ по ссылке. Поменять решение можно в любой день.", "Какой отчёт присылать утром?")

YES_TOOL = [" Do you want to proceed?", " ❯ 1. Yes", "   2. Yes, and don't ask again for {} in /home/u/projects/shop",
            "   3. No"]


def screens() -> dict[str, list[str]]:
    """Имя образца → ряды экрана."""
    quote = [("   │ " + x).rstrip() for x in LETTER.split("\n")]
    mail = [LINE, " Tool use", " mail — Mail Propose Send Tool: (MCP)", DASH, ' to: ["anna@example.com"]',
            ' subject: "Переезд сайта на новый сервер: сроки и стоимость"', " body:", *quote, DASH,
            " About the mail — Mail Propose Send Tool:", " │ Черновик письма: уйдёт после «Да» человека", "",
            *(x.format("mail — Mail Propose Send commands") for x in YES_TOOL), *FOOT]
    command = [LINE, " Bash command", " Собрать магазин и выложить на сервер", DASH,
               *(" │ " + x for x in COMMAND.split("\n")), DASH, " Do you want to proceed?", " ❯ 1. Yes",
               "   2. Yes, and don’t ask again for: git fetch *",
               "   3. Yes, and switch to auto mode · auto mode handles these prompts for you", "   4. No", *FOOT]
    plan = [ROOF, "   Ready to code?", "   Here is Claude's plan:", "", EDGE, *("   " + x for x in PLAN.split("\n")),
            EDGE, "", "   Would you like to proceed?", "", "   ❯ 1. Yes, and use auto mode",
            "     2. Yes, manually approve edits", "     3. Tell Claude what to change",
            "        shift+tab to approve with this feedback", "",
            "   ctrl+g to edit in VS Code · ~/.claude/plans/pereezd.md · esc to cancel"]
    edit = [LINE, " Edit file", " predlozhenie.md", DASH, *EDIT, DASH,
            " Do you want to make this edit to predlozhenie.md?", " ❯ 1. Yes",
            "   2. Yes, and switch to accept edits (auto-approve file edits and common file commands) for this session "
            "(shift+tab)", "   3. No", *FOOT]
    note = "       "
    ask = [LINE, "  Ask · Отчёт", "", *("  │ " + x for x in REPORT), "  ❯ 1. Только решения",
           note + "Три-пять строк: что ждёт ответа и до какого часа. Остальное — по ссылке.", "    2. Краткая сводка",
           note + "Один экран телефона: решения, готовое и застрявшее по одной строке.", "    3. Полный отчёт",
           note + "Все действия за сутки по проектам, у каждого результата — доказательство.",
           "    4. Type something else", *PICK]
    many = [LINE, "  Ask · Разделы", "", "  Какие разделы нужны в отчёте?", "  ❯ 1. [✔] Деньги",
            "           Расходы и доходы за неделю, что оплачено и что ждёт оплаты.", "    2. [ ] Задачи",
            "           Открытые задачи со сроком и ответственным.", "    3. [✔] Люди",
            "           Кому ответить сегодня и кто ждёт дольше двух дней.", "    4. [ ] Type something else",
            "       Submit", "", "  ↑/↓ to navigate · space to toggle · esc to cancel"]
    return {"mail": mail, "command": command, "plan": plan, "edit": edit, "ask": ask, "many": many}


def asks() -> dict[str, dict]:
    return {k: askfull.public(askfull.read(rows)) for k, rows in screens().items()}


def line() -> str:
    return "const ASK_DEMO = " + json.dumps(asks(), ensure_ascii=False, separators=(",", ":")) + ";"


if __name__ == "__main__":
    page = Path(__file__).parents[1] / "src/gas_pult/web/js/demo.js"
    src = page.read_text(encoding="utf-8")
    new, n = re.subn(r"^const ASK_DEMO = .*;$", lambda _: line(), src, flags=re.M)
    if n != 1:
        raise SystemExit("в demo.js нет строки const ASK_DEMO = …;")
    page.write_text(new, encoding="utf-8")
    print("образцы просьб обновлены:", ", ".join(asks()))
