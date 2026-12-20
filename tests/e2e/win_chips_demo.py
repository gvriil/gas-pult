"""Окна из ответов — чипы и «Назад» (Playwright — pytest запускает, только если есть браузер).

    python tests/e2e/win_chips_demo.py "http://127.0.0.1:8797/?demo&dev" [папка-для-скриншотов]

Телефон 390×844 и компьютер 1440×900, демо в полном режиме (``dev``), чат открыт (``open=@1``). В ответ ассистента
вставлены ссылка пульта ``?win=<имя окна>`` и имя окна словом (в обратных кавычках): оба — кнопки-чипы. Нажатие на чип
открывает окно, внизу появляется «Назад к «<чат>»»; нажатие на неё возвращает в исходный чат, кнопка пропадает.
Окна нет в списке — «Окно не найдено». Консоль чистая."""

import sys

import _onebrowser  # noqa: F401  — e2e с браузером по одному на сервер (tests/heavy_lock.py)

LINK = "https://pult.example:8443/?win=icon-1146"      # окна демо: tgi-0904, icon-1146, gas-pult, shop-bot
ANSWER = f"Передал окну `shop-bot`, вот ссылка: {LINK}"


def run(base: str, shots: str = ""):
    from playwright.sync_api import sync_playwright

    errs: list[str] = []
    sep = "&" if "?" in base else "?"
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)
        for w, h, tag in ((390, 844, "390"), (1440, 900, "1440")):
            pg = br.new_page(viewport={"width": w, "height": h})
            pg.on("console", lambda m: m.type == "error" and "404" not in m.text and errs.append(m.text))
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"{base}{sep}open=@1")
            pg.wait_for_selector(".msg.ai", timeout=8000)
            first = pg.evaluate("current")
            pg.evaluate("""(text) => {
              hist.push({ i: hist.at(-1).i + 1, role: "assistant", text, ts: "2026-12-20 23:00" }); renderChat(true);
            }""", ANSWER)
            pg.wait_for_selector(".winchip", timeout=5000)
            chips = pg.locator(".bubble .winchip")
            pg.wait_for_function("document.querySelectorAll('.bubble .winchip').length >= 2", timeout=5000)
            names = [c.get_attribute("data-win") for c in chips.all()]
            assert "shop-bot" in names and "icon-1146" in names, names
            assert pg.locator(".bubble a[href*='?win=']").count() == 0, "ссылка ?win= осталась голой"
            chips.first.scroll_into_view_if_needed()
            if shots:
                pg.screenshot(path=f"{shots}/win-chips-{tag}.png")

            pg.evaluate("SC.scrollTop = 30")
            pg.locator(".bubble .winchip[data-win='icon-1146']").click()
            pg.wait_for_function("current === '@2'", timeout=8000)
            pg.wait_for_selector("#winBack:not([hidden])", timeout=3000)
            assert "Назад к" in pg.locator("#winBack").inner_text()
            b = pg.locator("#winBack").bounding_box()
            assert b and b["height"] >= 44, f"кнопка «Назад к…» мала: {b}"
            if shots:
                pg.screenshot(path=f"{shots}/win-back-{tag}.png")
            pg.locator("#winBack").click()
            pg.wait_for_function(f"current === {first!r}", timeout=8000)
            assert pg.locator("#winBack").is_hidden(), "кнопка «Назад к…» не пропала"

            pg.wait_for_selector(".msg.ai", timeout=5000)
            pg.evaluate("""() => { hist.push({ i: hist.at(-1).i + 1, role: 'assistant', ts: '2026-12-20 23:01',
              text: 'Откройте https://pult.example/?win=net-takogo-okna' }); renderChat(true); }""")
            pg.locator(".bubble .winchip[data-win='net-takogo-okna']").click()
            pg.wait_for_selector("text=Окно не найдено", timeout=5000)
            pg.close()
        br.close()
    assert not errs, errs


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "")
    print("ok")
