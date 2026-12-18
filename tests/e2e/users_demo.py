"""Страница «Люди» /users (владелец 18.12) в демо (Playwright): таблица, поиск, отбор по роли, сортировка, карточка
человека поверх таблицы и свежие данные после неё; 390 и 1440 px, светлая и тёмная тема; на телефоне — без
горизонтальной прокрутки; участнику — отказ без таблицы; консоль без ошибок.

    python tests/e2e/users_demo.py "http://127.0.0.1:8797/?demo&dev"
"""

import sys

import _onebrowser  # noqa: F401  — e2e с браузером по одному на сервер (tests/heavy_lock.py)

READY = "typeof meta !== 'undefined' && meta && typeof sessions !== 'undefined' && sessions.length"
ROWS = "document.querySelectorAll('.us-t tr[data-id]').length"


def run(base: str):
    from playwright.sync_api import sync_playwright

    errs: list[str] = []
    sep = "&" if "?" in base else "?"
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)

        def page(w: int, theme: str, q: str = ""):
            kw = {"viewport": {"width": w, "height": 900}, "color_scheme": theme}
            if w < 600:
                kw |= {"is_mobile": True, "has_touch": True}
            ctx = br.new_context(**kw)
            pg = ctx.new_page()
            pg.on("console", lambda m: m.type == "error" and "404" not in m.text and errs.append(m.text))
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"{base}{sep}theme={theme}{q}")
            pg.wait_for_function(READY, timeout=15000)
            pg.evaluate("part('users').then((m) => m.open())")
            return ctx, pg

        for w, theme in ((390, "light"), (390, "dark"), (1440, "light"), (1440, "dark")):
            tag = f"{w} {theme}"
            ctx, pg = page(w, theme)
            pg.wait_for_function(f"{ROWS} === 2", timeout=10000)          # Иван и Анна; владелец — без карточки
            text = pg.evaluate("document.querySelector('.us').innerText")
            assert "Вы" in text and "Иван" in text and "Анна" in text and "pult_t_cafe" in text, tag
            first = pg.evaluate("document.querySelector('.us-t tbody tr').innerText")
            assert first.startswith("Вы"), tag                             # владелец — первым
            if w < 600:                                   # телефон: строки — карточками, без прокрутки вбок
                assert pg.evaluate("(() => { const b = document.querySelector('.us-bg'); "
                                   "return b.scrollWidth <= b.clientWidth + 1; })()"), tag
            # поиск и отбор по роли
            pg.fill("#usQ", "анн")                                            # «Анна» — до и после переименования
            pg.wait_for_function(f"{ROWS} === 1", timeout=5000)
            pg.fill("#usQ", "")
            pg.click(".us-chips [data-f=viewer]")
            assert pg.evaluate(ROWS) == 1, tag
            assert "Анна" in pg.evaluate("document.querySelector('.us-t tbody').innerText"), tag
            pg.click(".us-chips [data-f=viewer]")                          # второе нажатие — снова все
            assert pg.evaluate(ROWS) == 2, tag
            if w >= 600:                                                   # почта — столбцом (владельцу)
                assert "ivan@example.com" in pg.evaluate("document.querySelector('.us-t').innerText"), tag
            # имя — карандашом в строке, без карточки; таблица — с новым именем
            pg.click(".us-t tr[data-id='3'] [data-a=name]")
            pg.wait_for_selector("#personName", timeout=5000)
            pg.fill("#personName", "Анна Петрова")
            pg.click("#personNameOk")
            pg.wait_for_function("!document.querySelector('#personName') && "
                                 "document.querySelector('.us-t').innerText.includes('Анна Петрова')", timeout=5000)
            assert pg.evaluate("document.querySelectorAll('.sheet-bg').length") == 0, tag
            if w >= 600:                                                   # сортировка по столбцу
                pg.click(".us-t th [data-k=name]")
                assert pg.evaluate("document.querySelector('.us-t th[aria-sort]').innerText").startswith("Человек"), tag
            # строка → карточка человека поверх таблицы; закрыли — таблица на месте
            pg.click(".us-t tr[data-id='2']")
            pg.wait_for_selector(".sheet-bg .sheet", timeout=5000)
            assert "Пользователь Linux" in pg.evaluate("document.querySelector('.sheet-bg').innerText"), tag
            assert pg.evaluate("+getComputedStyle(document.querySelector('.sheet-bg')).zIndex > "
                               "+getComputedStyle(document.querySelector('.us-bg')).zIndex"), tag
            pg.click(".sheet-bg [data-close]")
            pg.wait_for_function("!document.querySelector('.sheet-bg') && document.querySelector('.us-bg')",
                                 timeout=5000)
            pg.wait_for_function(f"{ROWS} === 2", timeout=5000)
            ctx.close()

        ctx, pg = page(1440, "light", "&role=member")                    # участнику — отказ, таблицы нет
        pg.wait_for_selector(".us-bg .empty", timeout=5000)
        assert "для владельца и админов" in pg.evaluate("document.querySelector('.us-bg').innerText")
        assert pg.evaluate(ROWS) == 0
        ctx.close()
        br.close()
    assert not errs, errs


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8797/?demo&dev")
