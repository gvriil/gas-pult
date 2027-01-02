"""Перетаскивание и вставка файлов в панель (владелец 17.11, Мак): картинка, брошенная на поле ввода или ленту, и
скриншот из буфера загружаются как через скрепку (upload ядра); только путь к файлу — подсказка, текст в поле не идёт.
Демо панели в Chromium (Playwright): загрузка в демо — window.__demoUploads (js/upload.js)."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"

BIG = """([name, size, real]) => {
  const f = new File([new Uint8Array(real)], name, {type: 'audio/x-m4a'});
  if (size !== null) Object.defineProperty(f, 'size', {value: size});
  const dt = new DataTransfer(); dt.items.add(f);
  document.querySelector('#input').dispatchEvent(
    new DragEvent('drop', {dataTransfer: dt, bubbles: true, cancelable: true}));
}"""

DROP = """([sel, withFile, text]) => {
  const dt = new DataTransfer();
  if (withFile) {
    const c = document.createElement('canvas'); c.width = 40; c.height = 30;
    const b = atob(c.toDataURL('image/png').split(',')[1]);
    dt.items.add(new File([Uint8Array.from(b, (x) => x.charCodeAt(0))], 'IMAGE 2026-11-17.png', {type: 'image/png'}));
  }
  if (text) dt.setData('text/plain', text);
  const el = document.querySelector(sel);
  for (const k of ['dragenter', 'dragover', 'drop'])
    el.dispatchEvent(new DragEvent(k, {dataTransfer: dt, bubbles: true, cancelable: true}));
  return document.querySelector('#input').value;
}"""

PASTE = """() => {
  const dt = new DataTransfer();
  dt.items.add(new File([new Uint8Array([137, 80, 78, 71])], 'image.png', {type: 'image/png'}));
  const ev = new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true});
  document.querySelector('#input').dispatchEvent(ev);
  return ev.defaultPrevented;
}"""


def test_core_loads_part_and_part_uses_upload():
    core = (WEB / "index.html").read_text(encoding="utf-8")
    js = (WEB / "js" / "dropfiles.js").read_text(encoding="utf-8")
    assert 'part("dropfiles")' in core and "async function upload(" in core
    assert "upload(named(f)" in js and "getAsFile()" in js and 'addEventListener("paste"' in js


def test_e2e_drop_and_paste():
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": 1366, "height": 860})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&open=@1&noscroll")
            pg.wait_for_selector("#content .msg")
            pg.wait_for_function("!!window.dropFilesOf", timeout=8000)
            # картинка на поле ввода — загрузка, текст пути в поле не вставлен
            assert pg.evaluate(DROP, ["#input", True, "/var/folders/37/T/IMAGE 2026-11-17.png"]) == ""
            pg.wait_for_function("(window.__demoUploads || []).length === 1", timeout=10000)
            # на ленту — тоже
            pg.evaluate(DROP, ["#content", True, ""])
            pg.wait_for_function("(window.__demoUploads || []).length === 2", timeout=10000)
            # только путь, без файла — подсказка, загрузки нет, в поле пусто
            assert pg.evaluate(DROP, ["#input", False, "file:///var/folders/37/T/IMAGE.jpg"]) == ""
            pg.wait_for_function("document.body.innerText.includes('только путь к файлу')", timeout=3000)
            # скриншот из буфера — загрузка с именем «снимок-…»
            assert pg.evaluate(PASTE) is True
            pg.wait_for_function("(window.__demoUploads || []).length === 3", timeout=10000)
            assert pg.evaluate("document.querySelector('#attach').innerText").count("снимок-") == 1
            # T800: пустая запись и файл больше 2 ГБ — отказ виден и не затёрт «Загружаю…»; загрузки нет
            n0 = pg.evaluate("(window.__demoUploads || []).length")
            pg.evaluate(BIG, ["Новая запись.m4a", None, 0])
            pg.wait_for_function("document.body.innerText.includes('пустой')", timeout=3000)
            pg.wait_for_timeout(700)
            txt = "document.body.innerText"
            assert pg.evaluate(f"{txt}.includes('пустой') && !{txt}.includes('Загружаю')")
            pg.evaluate(BIG, ["Встреча.m4a", 3_000_000_000, 10])
            pg.wait_for_function("document.body.innerText.includes('больше 2 ГБ')", timeout=3000)
            pg.wait_for_timeout(700)
            assert pg.evaluate(f"{txt}.includes('больше 2 ГБ') && !{txt}.includes('Загружаю')")
            assert pg.evaluate("(window.__demoUploads || []).length") == n0
            # запись на 300 МБ принимается (раньше отказ «больше 50 МБ»), в ленте вложений — процент и размер
            pg.evaluate(BIG, ["Встреча 2 ч.m4a", 300_000_000, 10])
            pg.wait_for_function(f"(window.__demoUploads || []).length === {n0 + 1}", timeout=10000)
            # подсветка снята после броска
            assert not pg.evaluate("document.body.classList.contains('drop-on')")
            assert not errs, errs
            br.close()
    finally:
        srv.shutdown()


def test_server_accepts_big_file_stream():
    """/api/upload принимает файл до 2 ГБ потоком (запись встречи), отказ — понятным текстом."""
    from gas_pult.uploads import MAX_BODY, MAX_FILE

    assert MAX_FILE == 2 << 30 and MAX_FILE > MAX_BODY
    src = (Path(__file__).resolve().parents[1] / "src/gas_pult/routes/sessions.py").read_text(encoding="utf-8")
    assert "n > MAX_FILE" in src and "файл больше 2 ГБ" in src and "не хватает места" in src
    assert "if n <= 0" in src and "сначала на рабочий стол" in src
