"""Мастер пространства в демо (Playwright): python tests/e2e/spacewizard_demo.py http://127.0.0.1:8797/?demo [снимки]

390 и 1440 px: «Создать» → шаблон, лимит, предпросмотр → ход с ошибкой и «Повторить» → ссылка; затем «Состояние».
Страница не шире экрана, кнопки не ниже 44 px, консоль без ошибок."""

import sys

import _onebrowser  # noqa: F401  — e2e с браузером по одному на сервер (tests/heavy_lock.py)


def shot(pg, shots, name):
    if shots:
        pg.wait_for_timeout(250)
        pg.screenshot(path=f"{shots}/wizard-{name}.png")


def one(br, base, w, mob, th, shots, errs):
    tag = f"{w}-{th}"
    ctx = br.new_context(viewport={"width": w, "height": 860}, is_mobile=mob, has_touch=mob)
    pg = ctx.new_page()
    pg.on("console", lambda m: m.type == "error" and "404" not in m.text and errs.append(f"{tag}: {m.text}"))
    pg.on("pageerror", lambda e: errs.append(f"{tag}: {e}"))
    pg.goto(f"{base}&home&dev&spaces&swfail&theme={th}&noscroll")
    pg.evaluate("() => { try { localStorage.setItem('gp:tourDone', '1'); } catch (e) {} }")
    pg.locator("[data-sw-new]").first.wait_for(state="attached", timeout=15000)
    pg.locator("[data-sw-new]").first.evaluate("(b) => b.click()")
    pg.wait_for_selector("#swTitle")
    assert "расходов на них не будет" in pg.inner_text(".s-body"), f"{tag}: платное включено по умолчанию"
    shot(pg, shots, f"1-form-{tag}")
    pg.fill("#swTitle", "Кафе Ромашка")
    pg.fill("#swWho", "Анна")
    pg.click("[data-wk='template'][data-wv='boss']")
    assert pg.input_value("#swTitle") == "Кафе Ромашка", f"{tag}: шаблон стёр название"
    pg.click("[data-wk='budget'][data-wv='2']")
    low = pg.evaluate("() => [...document.querySelectorAll('.s-body button')].filter((b) => b.offsetHeight && "
                      "b.offsetHeight < 44).map((b) => b.innerText)")
    assert not low, f"{tag}: низкие кнопки {low}"
    assert pg.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), f"{tag}: шире экрана"
    pg.click("[data-wgo='plan']")
    pg.wait_for_selector(".sw-kv")
    assert "до $2 в день" in pg.inner_text(".sw-kv")
    shot(pg, shots, f"2-plan-{tag}")
    pg.click("[data-wgo='start']")
    pg.wait_for_selector("[data-wretry]", timeout=15000)
    shot(pg, shots, f"3-error-{tag}")
    pg.click("[data-wretry]")
    pg.wait_for_selector("[data-winv]", timeout=20000)
    shot(pg, shots, f"4-ready-{tag}")
    pg.click("[data-winv]")
    pg.wait_for_selector(".inv-url")
    shot(pg, shots, f"5-link-{tag}")
    pg.click("[data-close]")
    pg.locator("[data-sw-state]").first.evaluate("(b) => b.click()")
    pg.wait_for_selector("[data-warch]")
    shot(pg, shots, f"6-state-{tag}")
    pg.click("[data-wpause]")
    pg.wait_for_selector("text=На паузе")
    shot(pg, shots, f"7-pause-{tag}")
    pg.click("[data-wpause]")
    pg.wait_for_selector("text=На паузе", state="detached")
    pg.click("[data-wapply]")
    pg.wait_for_selector("[data-wk='template'][data-wv='free']")
    assert not pg.locator("#swTitle").count(), f"{tag}: у готового пространства просят название"
    pg.click("[data-wk='template'][data-wv='free']")
    pg.click("[data-wgo='plan']")
    pg.wait_for_selector("[data-wgo='apply']")
    shot(pg, shots, f"8-changes-{tag}")
    pg.click("[data-close]")
    pg.evaluate("() => part('personcard').then((m) => m.open({ id: 7, name: 'Анна' }))")
    pg.wait_for_selector(".pc-row")
    shot(pg, shots, f"9-person-{tag}")
    pg.locator(".pc-row").last.scroll_into_view_if_needed()
    shot(pg, shots, f"9b-person-{tag}")
    assert pg.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), f"{tag}: карточка шире экрана"
    ctx.close()


def main():
    base, shots = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""
    from playwright.sync_api import sync_playwright
    errs: list = []
    with sync_playwright() as p:
        br = p.chromium.launch()
        for w, mob, th in ((390, True, "light"), (1440, False, "light"), (390, True, "dark")):
            one(br, base, w, mob, th, shots, errs)
        br.close()
    assert not errs, errs
    print("ok")


if __name__ == "__main__":
    main()
