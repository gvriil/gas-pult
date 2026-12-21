"""Фокус на проект вживую: настоящий сервер панели, свой tmux, подставной Claude, браузер — устройство по ссылке.

    python tests/e2e/focus_project_live.py [папка-для-снимков]

Нужны Playwright и Chrome. Ничего боевого не трогает: панель — отдельный процесс (``focus_live.start``: временные
HOME, GAS_PULT_DATA_DIR, GAS_PULT_CONFIG_DIR, свой сервер tmux по короткому сокету, подставной ``claude``;
окна «shop» и «other» — в папках двух проектов).

Сценарий:
  (а) владелец: панель чатов → «⋯» проекта «shop» → «Создать фокус-ссылку на проект» — ссылка ``…/#focus=<токен>``;
  (б) телефон (390, светлая) по ссылке: окно владельца «shop» НЕ видно (штаб 25.11: по ссылке — только начатое по
      ней), под шапкой — проект и «Вход действует до ДД.ММ (через 30 дн.)»; окно владельца, API проекта «other», его
      окна, список проектов, люди — 403;
  (в) «Новый чат в проекте» — новое окно в папке «shop», сообщение уходит и приходит ответ; видно только оно;
  (г) «Завершить» эту сессию — ссылка живёт, экран «Открытых сессий нет»;
  (д) до конца срока меньше двух дней — «Перезайти через 2 дня» (заметно); компьютер (1366, тёмная) по второй
      ссылке — то же, без ошибок консоли;
  (е) старая ссылка на одну сессию — как раньше: только её окно, проект закрыт (403).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import _onebrowser  # noqa: F401  — e2e с браузером по одному на сервер (tests/heavy_lock.py)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from focus_live import FETCH, agree, free_port, no_run, start


def run(shots: str = ""):
    from playwright.sync_api import sync_playwright

    root = Path(tempfile.mkdtemp(prefix="gp-", dir="/tmp"))
    assert len(str(root / "s")) < 100
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    proc, ready = start(root, port)
    shop, other = ready["wins"]["shop"], ready["wins"]["other"]
    errs: list[str] = []
    done: list[str] = []

    def log(step):
        done.append(step)
        print("ok:", step, flush=True)

    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch(channel="chrome", headless=True)

            def device(mobile: bool, dark=False):
                kw = {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True} if mobile \
                    else {"viewport": {"width": 1366, "height": 860}}
                return br.new_context(color_scheme="dark" if dark else "light", **kw)

            def page(ctx, url):
                pg = ctx.new_page()
                pg.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text
                      and errs.append(m.text))      # 403 — ожидаемые ответы сервера
                pg.on("pageerror", lambda e: errs.append(str(e)))
                pg.on("dialog", lambda d: d.accept())
                pg.goto(url, timeout=60_000)   # CI под нагрузкой: 30 с не хватало (26.11, прогон 45746751579)
                agree(pg, url)
                return pg

            # ---------- (а) владелец: «⋯» проекта → «Фокус-ссылка на проект» ----------
            owner = device(False)
            owner.add_cookies([{**ready["cookie"], "url": base}])
            po = page(owner, base + "/")
            po.wait_for_function("projData?.projects?.length >= 2", timeout=20000)
            po.wait_for_function("DRAFT !== null", timeout=10000)   # 19.11: вход — сразу пустой чат
            pid = po.evaluate("projData.projects.find((p) => p.folder === 'shop').id")
            oid = po.evaluate("projData.projects.find((p) => p.folder === 'other').id")
            po.wait_for_selector(f'#navList [data-np="{pid}"]', timeout=10000)
            row = po.locator(f'#navList [data-np="{pid}"]')
            row.hover()
            row.locator("[data-nmore]").click()
            po.locator(".pop button", has_text="Создать фокус-ссылку на проект").click()
            po.wait_for_selector("#focusUrl")
            h3 = po.locator(".sheet h3")
            assert h3.filter(has_text="Фокус-ссылка на проект").count() == 1, h3.all_inner_texts()
            url = po.inner_text("#focusUrl")
            assert url.startswith(base + "/#focus="), url
            log("(а) «⋯» проекта → «Фокус-ссылка на проект»: ссылка выпущена")

            def proj_link() -> str:
                code, d = po.evaluate("""async (pid) => { const r = await fetch("/api/focus/new", { method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ proj: pid, base: location.origin }) });
                  return [r.status, await r.json()]; }""", pid)
                assert code == 200 and d["proj"] == pid, (code, d)
                return d["url"]

            # ---------- (б) телефон по ссылке: только проект «shop» ----------
            a = device(True)
            pa = page(a, url)
            pa.wait_for_selector("#session:not([hidden])", timeout=15000)
            pa.wait_for_selector("#focusExp:not([hidden])", state="attached", timeout=10000)
            # 21.11: сверху у человека — только название и ⋯; срок входа и «Чаты проекта» — в ⋯
            assert pa.evaluate("document.body.classList.contains('clean-top')")
            # 22.11: из полосы видна только «На другом устройстве»; срок и «Чаты проекта» — в ⋯
            assert not pa.is_visible("#focusExp > span") and not pa.is_visible("#focusExp [data-fproj]")
            assert pa.is_visible("#focusExp [data-fdev]") and pa.is_visible("#chatMoreBtn")
            assert pa.evaluate("document.body.classList.contains('focus-proj')")
            assert pa.evaluate("sessions.map((s) => s.id)") == []      # окно владельца в папке проекта — не видно
            exp = pa.text_content("#focusExp")
            till = time.strftime("%d.%m", time.localtime(time.time() + 30 * 86400 - 60))
            assert "shop" in exp and f"Вход действует до {till} (через 30 дн.)" in exp, exp
            for path, body in ((f"/api/project?id={oid}", None), (f"/api/project/sessions?id={oid}", None),
                               ("/api/project/session", {"id": oid}), (f"/api/history?w={other}", None),
                               (f"/api/history?w={shop}", None), ("/api/send", {"w": shop, "text": "чужое"}),
                               ("/api/send", {"w": other, "text": "чужое"}), ("/api/projects", None),
                               ("/api/people", None), ("/api/new", {"i": 0}), ("/api/focus/list", None),
                               ("/api/focus/new", {"proj": pid, "base": base}),
                               ("/api/run", {"w": shop, "i": 0, "sha": "x"}),
                               ("/api/run/term", {"w": shop, "i": 0, "sha": "x"})):
                code, d = pa.evaluate(FETCH, [path, body])
                assert code == 403 and d.get("code") == "focus_scope", (path, code, d)
            assert pa.evaluate(FETCH, [f"/api/project?id={pid}", None])[0] == 200
            if shots:
                pa.screenshot(path=f"{shots}/focus-proj-390.png")
            log(f"(б) телефон: окна владельца не видно, срок «{exp.splitlines()[-1]}»; чужое — 403")

            # ---------- (в) «Новый чат в проекте» ----------
            pa.wait_for_selector(".focus-proj-empty [data-fnew]", timeout=15000)
            if shots:
                pa.screenshot(path=f"{shots}/focus-proj-empty-390.png")
            pa.click(".focus-proj-empty [data-fnew]")
            pa.wait_for_function("current", timeout=30000)
            fresh = pa.evaluate("current")
            assert fresh != shop
            pa.wait_for_function(f"sessions.length === 1 && sessions[0].id === {json.dumps(fresh)}", timeout=20000)
            for _ in range(60):                       # подставной Claude готов принять ввод
                if pa.evaluate(FETCH, ["/api/screen?w=" + fresh, None])[1].get("lines", [""])[-1:] != [""]:
                    break
                time.sleep(0.3)
            pa.fill("#input", "привет в новой сессии")
            pa.click("#send")
            pa.wait_for_selector("text=Ответ (default): привет в новой сессии", timeout=30000)
            no_run(pa)                                # в фокусе на проект — тоже без «Выполнить»
            code, d = pa.evaluate(FETCH, ["/api/sessions", None])
            assert [x["id"] for x in d["sessions"]] == [fresh] and d["sessions"][0]["project"] == pid, d
            log(f"(в) «Новый чат в проекте» → окно {fresh} в папке проекта, ответ пришёл")

            # ---------- (г) «Завершить» одну сессию — ссылка живёт ----------
            code, d = pa.evaluate(FETCH, ["/api/close", {"w": fresh}])
            assert code == 200 and d["result"] == "закрыто", d
            pa.wait_for_selector(".focus-proj-empty", timeout=20000)
            assert not pa.locator("#focusEnd").count()
            assert pa.evaluate(FETCH, ["/api/sessions", None])[0] == 200
            log("(г) «Завершить» сессию: ссылка на проект жива — «Открытых сессий нет»")

            # ---------- (д) меньше двух дней — заметно; компьютер, тёмная тема ----------
            url2 = proj_link()
            f = root / "data" / "focus.json"
            data = json.loads(f.read_text())
            for rec in data.values():
                if rec.get("proj") == pid:
                    rec["exp"] = int(time.time() + 1.5 * 86400)
            f.write_text(json.dumps(data))
            pa.reload()
            # срок обычной ссылки скользит (30 дней от последнего обращения, T359): «скоро конец» не бывает
            pa.wait_for_selector("#focusExp", timeout=15000)
            assert not pa.evaluate("document.getElementById('focusExp').classList.contains('soon')")
            if shots:
                pa.screenshot(path=f"{shots}/focus-proj-soon-390.png")
            c = device(False, dark=True)
            pc = page(c, url2.replace("/#focus=", "/?theme=dark#focus="))
            pc.wait_for_selector(".focus-proj-empty", timeout=15000)
            assert pc.evaluate("document.documentElement.dataset.theme") == "dark"
            assert pc.evaluate("sessions.map((s) => s.id)") == []
            if shots:
                pc.screenshot(path=f"{shots}/focus-proj-1366-dark.png")
            log("(д) срок скользит — без «скоро конец»; компьютер 1366, тёмная тема")

            # ---------- (е) старая ссылка на одну сессию — как раньше ----------
            code, d = po.evaluate("""async (w) => { const r = await fetch("/api/focus/new", { method: "POST",
              headers: { "Content-Type": "application/json" }, body: JSON.stringify({ w, base: location.origin }) });
              return [r.status, await r.json()]; }""", other)
            assert code == 200 and not d.get("proj"), d
            e = device(True)
            pe = page(e, d["url"])
            pe.wait_for_selector("#session:not([hidden])", timeout=15000)
            assert pe.evaluate("sessions.map((s) => s.id)") == [other]
            assert not pe.evaluate("document.body.classList.contains('focus-proj')")
            assert "Вход действует до" in pe.text_content("#focusExp")
            for path, body in ((f"/api/project?id={oid}", None), ("/api/project/session", {"id": oid})):
                code, r = pe.evaluate(FETCH, [path, body])
                assert code == 403 and r.get("code") == "focus_scope", (path, code, r)
            log("(е) ссылка на одну сессию — как раньше: только её окно, проект — 403")
            br.close()
    finally:
        proc.terminate()
        proc.wait(5)
        subprocess.run(["tmux", "-S", str(root / "s"), "kill-server"], capture_output=True)
        if os.environ.get("GP_KEEP"):
            print("папка проверки:", root)
        else:
            shutil.rmtree(root, ignore_errors=True)
    assert not errs, f"ошибки консоли: {errs}"
    return done


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else "")
    print("focus_project_live ok")
