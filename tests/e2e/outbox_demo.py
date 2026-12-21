"""Отправленное и набранное не пропадают (P0 14.12; Playwright — pytest запускает, только если есть браузер).

    python tests/e2e/outbox_demo.py http://127.0.0.1:8797/?demo&dev [папка-для-снимков]

Демо ``act=lost``: агент «проглотил» вставку — сообщения в переписке нет и не будет. Черновик переживает перезагрузку
и свой у каждого чата; пузырёк не исчезает (раньше стирался через 120 с), показывает «Не дошло до агента» с «Отправить
ещё раз», «В поле ввода», «Скопировать»; переживает перезагрузку; «В поле ввода» возвращает текст. Телефон 390 и
компьютер 1366, светлая и тёмная тема, консоль без ошибок.
"""

import sys

import _onebrowser  # noqa: F401  — e2e с браузером по одному на сервер (tests/heavy_lock.py)

SEED = """() => { try { localStorage.setItem('gp:tourDone', '1'); } catch (e) {} }"""
TEXT = "Пришлите, пожалуйста, список комнат для следующей проверки"
READY = "() => typeof openSession === 'function' && sessions.length && OB"
BUBBLE = "#content .msg.me[data-key^='p:']"


def run(base: str, shots: str = ""):
    from playwright.sync_api import sync_playwright

    sep = "&" if "?" in base else "?"
    errs: list[str] = []
    with sync_playwright() as p:
        br = p.chromium.launch()
        for w, h, th in ((390, 844, "light"), (1366, 860, "dark"), (390, 844, "dark"), (1366, 860, "light")):
            where = f"{w} {th}"
            ctx = br.new_context(viewport={"width": w, "height": h}, color_scheme=th)
            pg = ctx.new_page()
            pg.on("console", lambda m: m.type == "error" and "404" not in m.text and errs.append(m.text))
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.add_init_script(f"({SEED})()")
            url = f"{base}{sep}theme={th}&act=lost"
            pg.goto(url)
            pg.wait_for_function(READY)
            pg.evaluate("() => openSession('@1')")
            pg.wait_for_selector('#content .msg[data-i="10"]')
            # черновик: свой у чата и переживает перезагрузку
            pg.fill("#input", "черновик первого чата")
            pg.evaluate("() => openSession('@3')")
            pg.wait_for_function("() => current === '@3'")
            pg.wait_for_timeout(900)
            assert pg.input_value("#input") == "", f"{where}: черновик переехал в другой чат"
            pg.evaluate("() => openSession('@1')")
            pg.wait_for_function("() => document.getElementById('input').value === 'черновик первого чата'")
            pg.reload()
            pg.wait_for_function(READY)
            pg.evaluate("() => openSession('@1')")
            pg.wait_for_function("() => document.getElementById('input').value === 'черновик первого чата'")
            # отправка: агент не принял — пузырёк остаётся и говорит об этом
            # ход не идёт: во время хода реплика ждёт его конца в карточке (T346), а тут проверяем сбой отправки
            pg.evaluate("() => { actShow = { key: 'd', at: Date.now(), st: { phase: 'done' }, w: current }; paintStopTurn(); }")
            pg.fill("#input", TEXT)
            pg.evaluate("() => sendText()")
            pg.wait_for_selector(BUBBLE)
            pg.wait_for_selector(f"{BUBBLE} .state.bad", timeout=20000)
            state = pg.inner_text(f"{BUBBLE} .state")
            for label in ("Не дошло до агента", "Отправить ещё раз", "В поле ввода", "Скопировать"):
                assert label in state, f"{where}: нет «{label}» — {state!r}"
            pg.evaluate("() => { for (const p of pending) p.at = Date.now() - 3600000; renderChat(false); }")
            assert pg.locator(BUBBLE).count() == 1, f"{where}: пузырёк стёрт по таймеру"
            assert pg.input_value("#input") == "", f"{where}: черновик не очищен после отправки"
            if shots:
                pg.locator(BUBBLE).scroll_into_view_if_needed()
                pg.screenshot(path=f"{shots}/outbox-{w}-{th}.png")
            pg.wait_for_timeout(900)
            pg.reload()
            pg.wait_for_function(READY)
            pg.evaluate("() => openSession('@1')")
            pg.wait_for_selector(f"{BUBBLE} [data-toinput]")
            assert TEXT in pg.inner_text(BUBBLE), f"{where}: после перезагрузки текста нет"
            pg.click(f"{BUBBLE} [data-toinput]")
            assert pg.input_value("#input") == TEXT and pg.locator(BUBBLE).count() == 0, f"{where}: «В поле ввода»"
            ctx.close()
        br.close()
    assert not errs, errs


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8797/?demo&dev",
        sys.argv[2] if len(sys.argv) > 2 else "")
    print("ok")
