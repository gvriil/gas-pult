"""T790: сбой загрузки «Задач» — окно всё равно открывается, причина и «Повторить» остаются на экране."""

from test_simple_part_late import page, web  # noqa: F401

FAIL = """() => { const f = window.demoApi; window.__down = true;
  window.demoApi = (p, b) => (p === "/api/tasks" && __down ? Promise.reject(new Error("нет связи")) : f(p, b)); }"""


def test_e2e_tasks_open_with_error_and_retry(web, page):  # noqa: F811
    _how, url = web
    page.goto(f"{url}&open=@3")
    page.wait_for_selector("#content .msg", timeout=10000)
    page.wait_for_function("() => !!window.demoApi")
    page.evaluate(FAIL)
    page.evaluate("() => part('tasks').then(() => tasksOpen())")
    page.wait_for_selector("[data-tasks-fail] #tskRetry", timeout=8000)
    assert page.is_visible("[data-tasks-fail] .result.bad")
    page.wait_for_timeout(8000)                                          # раньше плашка исчезала через 7 с
    assert page.is_visible("[data-tasks-fail] #tskRetry")
    page.evaluate("() => { __down = false; }")
    page.click("#tskRetry")
    page.wait_for_selector(".sheet.tsk[data-tasks]", timeout=8000)
    assert not page.query_selector("[data-tasks-fail]")


def test_e2e_tasks_find_has_focus_on_desktop_only(web, page):  # noqa: F811
    _how, url = web
    page.goto(f"{url}&open=@3")
    page.wait_for_selector("#content .msg", timeout=10000)
    page.wait_for_function("() => !!window.demoApi")
    page.evaluate("() => part('tasks').then(() => tasksOpen())")
    page.wait_for_selector(".sheet.tsk[data-tasks]", timeout=8000)
    fine = page.evaluate("() => matchMedia('(hover: hover) and (pointer: fine)').matches")
    shown = page.evaluate("() => !document.getElementById('tskFind').hidden")
    want = "tskFind" if fine and shown else "H3"
    cur = "document.activeElement.id || document.activeElement.tagName"
    page.wait_for_function(f"() => ({cur}) === '{want}'", timeout=3000)
