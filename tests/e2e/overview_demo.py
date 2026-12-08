"""«Обзор» (GAS-79) в демо (Playwright): пункт меню первым и красная точка, сводка, «Требует внимания», решения,
окна агентов, расход и лимиты, разделы с подробностями, историей и зависимыми окнами; 390 и 1440 px, светлая и тёмная
тема; ?ov=stale и ?ov=missing; консоль без ошибок, ключей словаря на экране нет, на телефоне нет горизонтальной
прокрутки и выноса в окно.

    python tests/e2e/overview_demo.py "http://127.0.0.1:8797/?demo&dev" [папка-для-снимков]
"""

import re
import sys

import _onebrowser  # noqa: F401  — e2e с браузером по одному на сервер (tests/heavy_lock.py)

READY = "typeof meta !== 'undefined' && meta && typeof sessions !== 'undefined' && sessions.length"
TEXT = "document.querySelector('.ov').innerText"


def run(base: str, shots: str = ""):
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
            return ctx, pg

        for w, theme in ((390, "light"), (390, "dark"), (1440, "light"), (1440, "dark")):
            tag = f"{w} {theme}"
            ctx, pg = page(w, theme)
            # пункт меню — первым, перед «Сегодня»; в демо есть «не работает» — красная точка
            pg.wait_for_function("document.getElementById('navOv')?.innerText.trim() && "
                                 "document.documentElement.dataset.ov === 'bad'", timeout=10000)
            assert pg.evaluate("document.getElementById('navOv').nextElementSibling.id") == "navToday", tag
            assert "Обзор" in pg.evaluate("document.getElementById('navOv').getAttribute('aria-label')"), tag
            if w < 600:
                pg.evaluate("navOpen(true)")
                pg.wait_for_timeout(400)
            pg.click("#navOv")
            pg.wait_for_selector("#ovSum button", timeout=10000)
            pg.wait_for_timeout(300)
            n = pg.evaluate("[...document.querySelectorAll('#ovSum b')].map((b) => +b.textContent)")
            assert len(n) == 4 and n[1] > 0 and sum(n) > 10, f"{tag}: сводка {n}"
            dots = pg.evaluate("[...document.querySelectorAll('#ovAtt .ov-ir .ov-dot')]"
                               ".map((d) => d.getAttribute('aria-label'))")
            assert dots and dots[0] == "Не работает", f"{tag}: «Требует внимания» — сначала «не работает»: {dots}"
            txt = pg.evaluate(TEXT)
            for s in ("Нужно ваше решение", "Выбрать цену пилота", "Сейчас выполняется", "Остановилось",
                      "Иконки для витрины", "Расход и лимиты", "Ближайшие лимиты", "Восстановлено само", "Разделы",
                      "Мешает результату", "Второй склад", "События за неделю", "Сборщик: status.json",
                      "Поставщики и окна"):
                assert s in txt, f"{tag}: нет «{s}»"
            assert not re.search(r"\bov\.[a-z]", txt), f"{tag}: ключ словаря на экране"
            assert pg.evaluate("document.querySelectorAll('#ovSpend .ov-cols button').length") == 7, tag
            assert pg.evaluate("document.querySelectorAll('#ovSpend .ov-me').length") >= 3, tag
            # раздел и пункт: подробности, источник, история (линия по настоящим точкам), зависимые окна
            pg.click("[data-a=sec][data-s=infra]")
            pg.click('[data-k="infra/srv.mem"]')
            pg.wait_for_selector('[id="ovd-infra/srv.mem"] .ov-sp', timeout=5000)
            det = pg.evaluate("document.getElementById('ovd-infra/srv.mem').innerText")
            assert "Проверено" in det and "/proc/meminfo" in det and "Значения (48)" in det, f"{tag}: {det}"
            pg.click("[data-a=sec][data-s=models]")
            pg.click('[data-k="models/model.deepseek"]')
            det = pg.evaluate("document.getElementById('ovd-models/model.deepseek').innerText")
            assert "Дайджест" in det, f"{tag}: у поставщика не видно зависимых окон: {det}"
            assert pg.evaluate("!!document.querySelector('[data-a=pop]')") == (w >= 1024), f"{tag}: «В окно»"
            over = pg.evaluate("(({ scrollWidth: s, clientWidth: c }) => s - c)(document.querySelector('.ov-bg'))")
            assert over <= 0, f"{tag}: горизонтальная прокрутка {over} px"
            if shots:
                pg.screenshot(path=f"{shots}/overview-{w}-{theme}.png")
            if w >= 1024:
                pg.keyboard.press("Escape")
                assert not pg.evaluate("!!document.querySelector('.ov-bg')"), f"{tag}: Esc не закрыл"
            ctx.close()
        # файл сборщика устарел — его пункты «Не проверено», «не работает» из него не красные; сборщика нет — блока нет
        ctx, pg = page(1440, "light", "&ov=stale")
        pg.wait_for_selector("#ovSum button", timeout=10000)
        pg.wait_for_timeout(300)
        pg.click("[data-a=f][data-f=unknown]")                  # плитка «Не проверено» — список этих пунктов
        pg.wait_for_timeout(300)
        txt = pg.evaluate(TEXT)
        assert "данные сборщика устарели (42 мин)" in txt and "Не проверено (данные устарели, 42 мин)" in txt, txt[:400]
        ctx.close()
        ctx, pg = page(390, "light", "&ov=missing")
        pg.wait_for_selector("#ovSum button", timeout=10000)
        pg.wait_for_timeout(300)
        assert pg.evaluate("document.getElementById('ovBlk').hidden"), "сборщика нет — «Мешает результату» не показан"
        assert "Файла сборщика нет" in pg.evaluate(TEXT)
        ctx.close()
        br.close()
    assert not errs, f"ошибки в консоли: {errs[:5]}"
    print("overview_demo: ок")


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "")
