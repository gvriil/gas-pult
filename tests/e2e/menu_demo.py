"""Новое меню (T133): нажать каждый пункт и открыть каждый раздел; телефон 390 и компьютер 1440, светлая и тёмная тема.

    python tests/e2e/menu_demo.py http://127.0.0.1:8797/?demo&dev [папка-для-снимков]

Проверяется не «страница ответила 200», а то, что человек видит: пункт нажимается за указанное в таблице число нажатий,
раздел открылся (его признак на экране), нижняя панель и шторки ничего не перекрывают (``elementFromPoint`` в центре
кнопок и поля ввода), «Прежнее меню» возвращает всё как было, микрофон записывает (байты и время записи),
участнику и гостю меню не меняется. Ошибок JavaScript — 0.
"""

import sys

import _onebrowser  # noqa: F401  — e2e с браузером по одному на сервер (tests/heavy_lock.py)

SEED = "() => { try { localStorage.setItem('gp:tourDone', '1'); } catch (e) {} }"
READY = "() => typeof openSession === 'function' && sessions.length && document.getElementById('menu2')"
OVERLAYS = ".sheet-bg, .ov-bg, .brief-bg, .bd-bg, .sys-bg, .desk, .ttypanel"
HOME = (
    f"() => {{ document.querySelectorAll('{OVERLAYS}').forEach((x) => x.remove());"
    " show('home'); setHome('sessions'); }"
)
# признак того, что раздел открылся: селектор на экране
EXPECT = {
    "today": ".brief-bg",
    "orders": ".sheet-bg",
    "pic": "#projectsView:not([hidden])",
    "assistant": "#sessionsView:not([hidden])",
    "new-chat": "#session:not([hidden])",
    "overview": ".ov-bg",
    "board": ".bd-bg",
    "meetings": ".sheet-bg, .mt-bg, .bd-bg",
    "system": ".sys-bg",
    "spend": ".sheet-bg, .sp-bg, .ov-bg",
    "integrations": "#integrationsView:not([hidden])",
    "people": ".sheet-bg",
    "terminal": ".sheet-bg, .ttybg",
    "browser": ".desk, .sheet-bg",
    "commands": "#commandsView:not([hidden])",
    "settings": ".sheet-bg",
}


def tap(pg, step, titles):
    if step == "profile":
        pg.click("#m2Prof")
    elif step.startswith("tab:"):
        pg.locator(f'[data-m2="{step[4:]}"]:visible').first.click()
    elif step == "new":  # телефон — ✎ в шапке, компьютер — «Новый чат» в панели
        (
            pg.locator("#composeBtn:visible")
            if pg.locator("#composeBtn:visible").count()
            else pg.locator("#nav:not([inert]) #navNew:visible")
        ).first.click()
    elif step.startswith("item:"):
        pg.locator(".sheet-bg button", has_text=titles[step[5:]]).first.click()


def hit(pg, selector):
    """Что лежит в центре элемента: сам элемент (или его потомок) — не перекрыт другим."""
    return pg.evaluate(
        """(sel) => { const el = document.querySelector(sel); if (!el) return 'нет элемента';
        const r = el.getBoundingClientRect(), e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return e && (el === e || el.contains(e)) ? 'ok'
            : 'перекрыт: ' + (e ? e.tagName + '.' + e.className : 'ничем'); }""",
        selector,
    )


def pages(pg, where, shots, th, w):
    """Телефон: «Сегодня» и «Поручения» — разделы с нижней панелью; ☰ нет; в чате есть «Назад» к «Помощнику»."""
    assert not pg.locator("#navBtn").is_visible(), f"{where}: в новом меню есть ☰"
    assert pg.locator("#composeBtn").is_visible() and pg.locator("#m2Prof").is_visible(), f"{where}: шапка"
    for tab, screen in (("today", ".brief-bg"), ("orders", ".sheet-bg [data-tasks]")):
        pg.locator(f'[data-m2="{tab}"]:visible').first.click()
        pg.wait_for_selector(screen)
        pg.wait_for_timeout(900)
        assert pg.locator("#menu2").is_visible(), f"{where}: «{tab}» закрыл нижнюю панель"
        for other in ("today", "orders", "pic", "assistant"):
            sel = f'#menu2 [data-m2="{other}"]'
            assert hit(pg, sel) == "ok", f"{where}: на «{tab}» кнопка {other} {hit(pg, sel)}"
        assert pg.locator(f'#menu2 [data-m2="{tab}"]').get_attribute("aria-current") == "page", f"{where}: {tab}"
        if tab == "orders":
            n = pg.evaluate("() => taskNums().urgent")
            head = pg.locator("[data-tasks] > h3").text_content()
            assert head == f"Поручения · срочно {n}", f"{where}: заголовок {head!r}, на пункте {n}"
        if shots:
            pg.screenshot(path=f"{shots}/page-{tab}-{w}-{th}.png")
    pg.locator('#menu2 [data-m2="assistant"]').click()
    pg.wait_for_timeout(500)
    pg.evaluate("() => openSession(sessions[0].id)")
    pg.wait_for_selector("#dock:not([hidden])")
    pg.wait_for_timeout(500)
    pg.click("#backBtn")
    pg.wait_for_selector("#sessionsView:not([hidden])")
    pg.evaluate(HOME)


def extra(pg, where, phone, shots, th, w):
    # число на «Поручениях» — то же, что на значке «Задачи» в шапке: счётчики не менялись
    n = pg.evaluate("() => taskNums().urgent || 0")
    shown = pg.locator('[data-m2="orders"] .m2n:visible').first.inner_text() if n else ""
    assert str(n) == shown or not n, f"{where}: число на «Поручениях» {shown!r} вместо {n}"
    # открыли чат: нижней панели нет, поле ввода и кнопки не перекрыты (уроки PR #632)
    pg.evaluate("() => openSession(sessions[0].id)")
    pg.wait_for_selector("#dock:not([hidden])")
    pg.wait_for_timeout(600)
    if phone:
        assert not pg.locator("#menu2").is_visible(), f"{where}: нижняя панель в чате"
    assert hit(pg, "#input") == "ok", f"{where}: поле ввода {hit(pg, '#input')}"
    bad = pg.evaluate("""() => [...document.querySelectorAll('#dock button')]
        .filter((b) => b.offsetParent && b.offsetWidth).filter((b) => {
        const r = b.getBoundingClientRect(), e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return !(e && (b === e || b.contains(e))); }).map((b) => b.id || b.className)""")
    assert not bad, f"{where}: кнопки под полем ввода перекрыты: {bad}"
    pg.evaluate(HOME)
    pg.wait_for_timeout(300)
    # шторка: её нижние кнопки доступны, панель их не закрывает
    if phone:
        pg.click("#m2Prof")
        pg.wait_for_selector(".sheet-bg .sheet")
        pg.evaluate("() => document.querySelector('.sheet-bg .sheet button.cancel').scrollIntoView()")
        assert hit(pg, ".sheet-bg .sheet button.cancel") == "ok", (
            f"{where}: «Закрыть» шторки {hit(pg, '.sheet-bg .sheet button.cancel')}"
        )
        pg.evaluate(HOME)
    # микрофон действительно записывает: запись идёт, байты и время записаны, текст распознан, поручение сохранено
    pg.locator('[data-m2="mic"]:visible').first.click()
    pg.wait_for_selector('.sheet-bg[data-m2sheet="mic"] [data-ok]')
    pg.wait_for_timeout(1500)
    pg.click('.sheet-bg[data-m2sheet="mic"] [data-ok]')
    pg.wait_for_selector(".m2rec textarea", timeout=20000)
    edge = pg.evaluate("""() => { const s = document.querySelector('.m2rec').getBoundingClientRect();
        return [...document.querySelectorAll('.m2rec textarea, .m2rec [data-who], .m2rec [data-due], .m2rec .m2row')]
            .map((e) => e.getBoundingClientRect()).map((r) => Math.min(r.left - s.left, s.right - r.right)); }""")
    assert min(edge) >= 15, f"{where}: поля «Проверьте поручение» без отступов 16 px: {edge}"
    pg.fill(".m2rec [data-who]", "Бухгалтер")
    pg.fill(".m2rec [data-due]", "2027-01-20")
    if shots:
        pg.screenshot(path=f"{shots}/check-{w}-{th}.png")
    rec = pg.evaluate(
        "async () => { const m = await part('menu');"
        " return { bytes: m.last.bytes, ms: m.last.ms, text: m.last.text }; }"
    )
    assert rec["bytes"] > 0 and rec["ms"] >= 1000 and rec["text"], f"{where}: микрофон не записал: {rec}"
    pg.click(".m2rec [data-save]")
    pg.wait_for_selector(".sheet-bg:not([data-m2sheet])", timeout=8000)  # после сохранения открылись «Поручения»
    n_tasks = pg.evaluate(
        "async () => (await api('/api/tasks')).tasks.filter((t) => t.next === 'Разобрать голосовое поручение').length"
    )
    assert n_tasks == 1, f"{where}: поручение голосом не сохранилось ({n_tasks})"
    got = pg.evaluate(
        "async () => (await api('/api/tasks')).tasks.filter((t) => t.next === 'Разобрать голосовое поручение')[0]"
    )
    assert (got.get("with"), got.get("due")) == ("Бухгалтер", "2027-01-20"), f"{where}: «кому» и «срок»: {got}"
    pg.evaluate(HOME)
    # «Прежнее меню» — одним нажатием в профиле; всё как было; вернуть — Настройки → Меню
    if phone:
        pg.click("#m2Prof")
        pg.locator(".sheet-bg button", has_text="Прежнее меню").click()
        pg.wait_for_timeout(500)
        assert not pg.evaluate("() => document.body.classList.contains('m2')"), f"{where}: «Прежнее меню» не включилось"
        assert not pg.locator("#menu2").is_visible() and pg.locator("#tasksTop").is_visible(), (
            f"{where}: прежнего вида нет"
        )
        pg.click("#settingsBtn")
        pg.locator(".sheet-bg button", has_text="Внешний вид").first.click()
        pg.locator(".sheet-bg .sseg button", has_text="Новое").first.click()
        pg.wait_for_timeout(600)
        assert pg.evaluate("() => document.body.classList.contains('m2')"), f"{where}: новое меню не вернулось"
        pg.evaluate(HOME)
    else:
        pg.click("#m2Prof")
        pg.locator(".sheet-bg button", has_text="Прежнее меню").click()
        pg.wait_for_timeout(500)
        assert (
            not pg.locator("#m2side").is_visible()
            and pg.locator("#navOv").is_visible()
            and pg.locator("#tasksTop").is_visible()
        ), f"{where}: прежнего вида нет"
        pg.click("#settingsBtn")
        pg.wait_for_selector(".sheet-bg")
        pg.locator(".sheet-bg .sseg button", has_text="Новое").first.click()
        pg.wait_for_timeout(600)
        assert pg.locator("#m2side").is_visible(), f"{where}: новое меню не вернулось"
        pg.evaluate(HOME)


def preview(br, base, sep, shots, errs):
    """Участнику и гостю меню не меняется (``allowed()`` — только владелец); предпросмотр ``menu=2`` — в демо."""
    for w, h in ((390, 844), (1440, 860)):
        ctx = br.new_context(viewport={"width": w, "height": h})
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.add_init_script(f"({SEED})()")
        pg.goto(f"{base}{sep}role=owner")
        pg.wait_for_function(
            "() => typeof openSession === 'function' && sessions.length && document.getElementById('menu2')"
        )
        roles = pg.evaluate(
            """async () => { const m = await part('menu'), out = {};
            for (const r of ['owner', 'member', 'admin', 'viewer']) { meta.role = r; out[r] = m.allowed(); }
            meta.role = 'owner'; return out; }"""
        )
        assert roles == {"owner": True, "member": False, "admin": False, "viewer": False}, f"правило боя: {roles}"
        ctx.close()
        for role in ("member", "viewer"):
            ctx = br.new_context(viewport={"width": w, "height": h})
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.add_init_script(f"({SEED})()")
            pg.goto(f"{base.replace('&menu=2', '')}{sep}role={role}")  # демо без menu=2: меню не включено
            pg.wait_for_function("() => typeof openSession === 'function' && sessions.length")
            pg.wait_for_timeout(800)
            assert not pg.evaluate("() => document.body.classList.contains('m2')"), f"{role} {w}: меню включилось"
            assert not pg.locator("#menu2, #m2side, #m2Prof").count(), f"{role} {w}: в странице появились элементы меню"
            pg.goto(f"{base}{sep}role={role}")
            pg.wait_for_function("() => document.body.classList.contains('m2')")
            pg.evaluate(HOME)
            pg.wait_for_timeout(600)
            if shots:
                pg.screenshot(path=f"{shots}/preview-{role}-{w}.png")
            ctx.close()


def run(base: str, shots: str = ""):
    from playwright.sync_api import sync_playwright

    base = base if "menu=2" in base else base + ("&" if "?" in base else "?") + "menu=2"
    sep = "&" if "?" in base else "?"
    errs: list[str] = []
    with sync_playwright() as p:
        br = p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        for w, h, th in ((390, 844, "light"), (390, 844, "dark"), (1440, 860, "light"), (1440, 860, "dark")):
            where = f"{w} {th}"
            ctx = br.new_context(viewport={"width": w, "height": h}, permissions=["microphone"], color_scheme=th)
            pg = ctx.new_page()
            pg.on("console", lambda m: m.type == "error" and "404" not in m.text and errs.append(m.text))
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.add_init_script(f"({SEED})()")
            pg.goto(f"{base}{sep}theme={th}")
            pg.wait_for_function(READY)
            pg.evaluate(HOME)
            pg.wait_for_function("() => document.body.classList.contains('m2')")
            pg.wait_for_timeout(500)
            phone = w < 700
            sections = pg.evaluate("""async () => { const m = await part('menu');
                return m.SECTIONS.map((s) => ({ id: s.id, title: s.title,
                path: s.path, on: !s.where || !!s.where() })); }""")
            titles = {s["id"]: s["title"] for s in sections}
            # нижняя панель (телефон) / блок слева (компьютер): видно и ничего не перекрывает кнопки
            if phone:
                assert pg.locator("#menu2").is_visible(), f"{where}: нет нижней панели"
                assert not pg.locator("#m2side").is_visible(), f"{where}: на телефоне блок слева не нужен"
            else:
                assert pg.locator("#m2side").is_visible(), f"{where}: нет меню слева"
                assert not pg.locator("#menu2").is_visible(), f"{where}: на компьютере нижней панели нет"
            root = "#menu2" if phone else "#m2side"
            for b in pg.locator(f"{root} [data-m2]").all():
                box = b.bounding_box()
                top = pg.evaluate(
                    "([x, y]) => { const e = document.elementFromPoint(x, y);"
                    " return e && e.closest('[data-m2]')?.dataset.m2 || ''; }",
                    [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2],
                )
                assert top == b.get_attribute("data-m2"), (
                    f"{where}: кнопка «{b.get_attribute('data-m2')}» перекрыта ({top!r})"
                )
            # последняя карточка списка прокручивается выше панели
            if phone:
                pg.evaluate("() => { const s = document.getElementById('scroller'); s.scrollTop = s.scrollHeight; }")
                pg.wait_for_timeout(200)
                last = pg.evaluate("""() => { const c = [...document.querySelectorAll('#sessionsView > *')]
                        .filter((e) => e.offsetParent).pop();
                    const bar = document.getElementById('menu2').getBoundingClientRect();
                    return c ? c.getBoundingClientRect().bottom <= bar.top + 1 : true; }""")
                assert last, f"{where}: нижняя панель закрывает последнюю карточку"
            # каждый раздел: путь из таблицы, не больше двух нажатий, раздел открылся
            opened = []
            for s in sections:
                if not s["on"]:
                    continue
                opened.append(s["id"])
                pg.evaluate(HOME)
                pg.wait_for_timeout(250)
                assert len(s["path"]) <= 2, f"{where}: «{s['title']}» — {len(s['path'])} нажатия"
                for step in s["path"]:
                    tap(pg, step, titles)
                    pg.wait_for_timeout(250)
                ok = pg.locator(EXPECT[s["id"]]).first
                try:
                    ok.wait_for(state="attached", timeout=6000)
                except Exception:
                    raise AssertionError(f"{where}: раздел «{s['title']}» не открылся ({EXPECT[s['id']]})") from None
                if s["id"] == "orders":
                    assert pg.locator(".sheet-bg").first.is_visible()
                if shots and s["id"] in ("today", "orders", "pic", "overview", "system") and w == 390 and th == "light":
                    pg.screenshot(path=f"{shots}/menu-{s['id']}-{w}-{th}.png")
            assert len(opened) == len(sections) == 16, f"{where}: в демо открыты не все разделы: {opened}"
            pg.evaluate(HOME)
            if shots:
                pg.wait_for_timeout(300)
                pg.screenshot(path=f"{shots}/menu-home-{w}-{th}.png")
            if phone:
                pages(pg, where, shots, th, w)
            extra(pg, where, phone, shots, th, w)
            ctx.close()
        preview(br, base, sep, shots, errs)
        br.close()
    assert not errs, errs


if __name__ == "__main__":
    run(
        sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8797/?demo&dev",
        sys.argv[2] if len(sys.argv) > 2 else "",
    )
    print("ok")
