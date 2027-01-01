"""Панель чатов — часть js/nav.js (T755): опоздала или не пришла — чат, ответ агента и листы всё равно на месте."""

from test_simple_part_late import ANSWER, page, web  # noqa: F401


def test_e2e_chat_works_without_the_nav_part(web, page):  # noqa: F811
    how, url = web
    how["nav"] = None
    page.goto(f"{url}&open=@3")
    page.wait_for_selector("#content .msg", timeout=10000)
    page.wait_for_function("() => !!window.demoApi")
    page.evaluate(ANSWER)
    assert "НОВЫЙ ОТВЕТ АГЕНТА" in page.inner_text("#content")
    page.evaluate("() => { sSheet('settings', 'Лист', '<p>тело листа</p>'); }")
    assert "тело листа" in page.inner_text(".s-sheet")


def test_e2e_nav_opens_after_a_late_part(web, page):  # noqa: F811
    how, url = web
    how["nav"] = 1.5
    page.goto(f"{url}&open=@3")
    page.wait_for_selector("#content .msg", timeout=10000)
    page.evaluate("() => navOpen(true)")                      # заглушка ядра ждёт часть и открывает панель
    page.wait_for_function("() => NAV.open === true", timeout=10000)
    page.wait_for_selector("#navList .nrow", timeout=10000)
