"""T716: ошибки отправки — через errText, а не сырой e.message."""
import pathlib
import re

JS = pathlib.Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js"


def test_no_raw_message_in_toasts():
    for name in ("hub.js", "decision.js", "inbox.js"):
        s = (JS / name).read_text(encoding="utf-8")
        assert not re.search(r"toast\((e|err)\.message", s), name
        assert not re.search(r'"(Not sent|Не отправл\w*): "\)? ?\+ ?\(?(e|err)\.message', s), name


def test_send_errors_keep_lead_and_e2e():
    import functools
    import http.server
    import threading

    import pytest

    for name in ("decision.js", "inbox.js", "hub.js"):
        assert "sendErr(" in (JS / name).read_text(encoding="utf-8"), name
    pw = pytest.importorskip("playwright.sync_api")
    web = JS.parent
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(web))
    h.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pw.sync_playwright() as p:
            try:
                br = p.chromium.launch()
            except Exception:
                pytest.skip("нет браузера")
            pg = br.new_page()
            pg.goto(f"http://127.0.0.1:{srv.server_port}/index.html?demo&dev")
            pg.wait_for_function("typeof sendErr === 'function'", timeout=20000)
            got = pg.evaluate(
                "[sendErr(new Error('окно занято'), 'Не отправлено'),"
                " sendErr(Object.assign(new Error('x'), {net: true}), 'Не отправлено'),"
                " sendErr(new Error('HTTP 500 Traceback'), 'Не отправлено')]")
            assert got[0] == "Не отправлено: окно занято."
            assert got[1].startswith("Не отправлено: Нет связи")
            assert got[2].startswith("Не отправлено.") and "Traceback" not in got[2]
            br.close()
    finally:
        srv.shutdown()
