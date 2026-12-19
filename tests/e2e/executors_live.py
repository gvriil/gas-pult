"""«Чем работать» вживую (GAS-79, шаг 7): настоящий сервер панели, единый реестр /api/executors, браузер.

    python tests/e2e/executors_live.py [папка-для-снимков] [all]

Владелец 08.12: «на компьютере в Telegram видны только китайские поставщики; не вижу Antigravity, Codex и других
исполнителей». Панель — отдельный процесс с временными HOME, данными и настройками, как в бою: страна владельца и
сервера NL, подставные ключи OpenRouter, Z.ai, DeepSeek, суточная проверка вчера без ошибок, агенты pi, opencode,
hermes, codex («вошли»), agy (Antigravity — программа есть, адаптер #610 видит «нужен вход»). Сценарий Б —
недельный лимит подписки Claude исчерпан. Ширины: 390 (телефон), 420 (окно Telegram Desktop, подставной
Telegram.WebApp) и 1440 (веб); светлая и тёмная тема (``all`` — все шесть, без него — три); окно Telegram для macOS —
420 px в WebKit.

Проверки:
  (а) новый чат → «Другой поставщик или агент…» — окно «Чем работать»: «Авто», «Исполнитель задачи» (все шесть),
      «Поставщик модели» (все восемь, NVIDIA тоже), «Модель»;
  (б) недоступное не спрятано: Antigravity — серым, нажатие раскрывает «как включить»;
  (в) Codex выбирается — строка над полем ввода показывает Codex;
  (г) смена поставщика у открытого чата — те же исполнители (было: только GLM, DeepSeek, OpenRouter, FCC);
  (д) «Подключения» → «ИИ-модели и агенты» — плитки Codex, Antigravity, NVIDIA со статусом;
  (е) сценарий Б — подписка Claude недоступна, «Авто» выбрано сразу и ведёт к OpenRouter;
  (ж) простой режим — без колонки «Модель» и без подробностей у доступного;
  без горизонтальной прокрутки, консоль без ошибок.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import _onebrowser  # noqa: F401  — e2e с браузером по одному на сервер (tests/heavy_lock.py)

ROOT = Path(__file__).resolve().parents[2]
A = "aaaaaaaa-0000-4000-8000-00000000000a"
EXECS = ("Claude Code", "Codex", "Google Antigravity", "Pi", "OpenCode", "Hermes")
PROVS = ("Claude (подписка)", "OpenRouter", "GLM (Z.ai)", "DeepSeek", "Бесплатно (FCC)", "GigaChat (через шлюз)",
         "YandexGPT (через шлюз)", "NVIDIA")
# Окно Telegram Desktop: Mini App с Telegram.WebApp (initData пустая — вход по cookie, как у панели в браузере)
STUB = """
(() => {
  const noop = function () {};
  const deep = new Proxy(noop, { get: (t, k) => (k === "then" ? undefined
    : k === Symbol.toPrimitive ? () => "" : deep), apply: () => undefined });
  const base = { platform: "tdesktop", initData: "", initDataUnsafe: {}, colorScheme: "%s", themeParams: {},
    version: "8.0", viewportHeight: 760, viewportStableHeight: 760, isExpanded: true, isFullscreen: false,
    isVersionAtLeast: () => true, BackButton: { show: noop, hide: noop, onClick: noop, offClick: noop },
    HapticFeedback: { impactOccurred: noop, notificationOccurred: noop, selectionChanged: noop },
    onEvent: noop, offEvent: noop, ready: noop, expand: noop, close: noop, openLink: noop,
    openTelegramLink: noop, requestFullscreen: noop, setHeaderColor: noop, setBackgroundColor: noop,
    setBottomBarColor: noop, disableVerticalSwipes: noop, contentSafeAreaInset: {}, safeAreaInset: {} };
  window.Telegram = { WebApp: new Proxy(base, { get: (t, k) => (k in t ? t[k] : deep) }) };
})();
"""


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


class Wins:
    """Подмена tmux: одно окно Claude «shtab» в папке проекта."""
    session = "main"
    scoped = None
    socket = ""

    def __init__(self, wins):
        self.wins = wins

    def windows(self):
        return [dict(w) for w in self.wins]

    def window(self, wid):
        return next((dict(w) for w in self.wins if w["id"] == wid), None)

    def screen(self, wid, n=25):
        return ["❯ "]

    def run(self, *a, **k):
        return ""

    def all_spaces(self):
        return contextlib.nullcontext()

    @contextlib.contextmanager
    def scope(self, slug):
        yield

    def __getattr__(self, name):                         # прочее (ввод, клавиши) — ничего не делает
        return lambda *a, **k: ""


def fake_bins(home: Path):
    """Программы агентов — заглушки: пульт видит, что они установлены; codex login status — «вошли»."""
    b = home / ".local" / "bin"
    b.mkdir(parents=True, exist_ok=True)
    progs = {"claude": 'case "$1" in auth) echo \'{"loggedIn": true, "authMethod": "claude.ai"}\';; '
                       '--version) echo "2.9.0 (Claude Code)";; esac',
             "codex": 'case "$1 $2" in "login status") echo "Logged in using ChatGPT";; esac',
             "pi": "exit 0", "opencode": "exit 0", "hermes": "exit 0",
             "agy": 'case "$1" in --version) echo "1.5.26";; '
                    'usage) echo "Error: Please sign in to view account usage." >&2; exit 1;; esac'}
    for n, body in progs.items():
        f = b / n
        f.write_text("#!/bin/sh\n" + body + "\n")
        f.chmod(0o755)


def serve(root: Path, port: int, limit: bool):
    from http.server import ThreadingHTTPServer

    from gas_pult import models, transcripts, webapp, webauth
    from gas_pult.config import Config

    home = Path(os.environ["HOME"])
    shtab = home / "projects" / "shtab"
    shtab.mkdir(parents=True, exist_ok=True)
    d = transcripts.project_dir(str(shtab))
    d.mkdir(parents=True, exist_ok=True)
    now = time.time()
    ai = {"role": "assistant", "stop_reason": "end_turn", "model": "claude-opus-5-5",
          "content": [{"type": "text", "text": "Готово."}]}
    rows = [{"type": "user", "message": {"role": "user", "content": "Проверь поставщиков"}},
            {"type": "assistant", "message": ai}]
    stamp = {"timestamp": iso(now - 120), "sessionId": A, "entrypoint": "cli"}
    (d / f"{A}.jsonl").write_text("\n".join(json.dumps({**r, **stamp}, ensure_ascii=False) for r in rows) + "\n",
                                  encoding="utf-8")
    cfgd, data = Path(os.environ["GAS_PULT_CONFIG_DIR"]), Path(os.environ["GAS_PULT_DATA_DIR"])
    cfgd.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    (cfgd / "secrets.json").write_text(json.dumps({"openrouter": "sk-or-e2e", "zai": "zai-e2e", "deepseek": "sk-e2e"}))
    os.chmod(cfgd / "secrets.json", 0o600)
    t = int(now) - 23 * 3600                            # суточная проверка вчера: три поставщика без ошибок
    os.utime(cfgd / "secrets.json", (t - 3600, t - 3600))   # ключи — старше проверки, как в бою (иначе «не проверено»)
    ok = dict.fromkeys(("memory", "tools", "tool", "webfetch"), True)
    (data / "selftest.json").write_text(json.dumps({"t": t, "results": {
        k: {"t": t, "checks": ok, "error": "", "cost": 0.05} for k in ("openrouter", "zai", "deepseek")}}))
    tok = Path(os.path.expanduser(models.BY_ID["fcc"]["local_token"]))
    tok.parent.mkdir(parents=True, exist_ok=True)
    tok.write_text("e2e-fcc\n")
    if limit:                                           # сценарий Б: недельный лимит подписки Claude исчерпан
        ctx = Path(os.environ["GAS_PULT_CTX_DIR"])
        ctx.mkdir(parents=True, exist_ok=True)
        (ctx / f"{A}.json").write_text(json.dumps({"rate_limits": {
            "seven_day": {"used_percentage": 100, "resets_at": now + 2 * 86400}}}))
    cfg = Config(token="1:" + "e2e", owners=[1], session="main", host="e2e", project_roots=[str(home / "projects")],
                 region="NL")
    p = webapp.Panel(cfg)
    p.balance_at = now                                  # без запроса баланса DeepSeek с подставным ключом
    p.people.accept(1)
    p.people.set_country(1, chosen="NL")
    if not limit:
        p.pult.set_state(fallback_chain=["claude", "openrouter", "zai", "deepseek"])
    else:
        p.pult.set_state(fallback_chain=["claude", "openrouter", "zai"])
    wins = Wins([{"id": "@1", "name": "shtab", "cmd": "claude", "mark": "claude", "path": str(shtab), "by": "",
                  "sid": A, "channel": False, "profile": "claude", "harness": "claude"}])
    p.tmux = wins
    p.pult.tmux = wins
    p.need_claude = lambda: None
    from gas_pult import agy_journal
    agy_journal.executor_status(wait=True)              # кэш Antigravity (#610) прогрет: запрос панели agy не ждёт
    srv = ThreadingHTTPServer(("127.0.0.1", port), webapp.handler(p))
    (root / "ready.json").write_text(json.dumps({"cookie": {"name": webauth.COOKIE, "value": p.auth.issue(1)}}))
    srv.serve_forever()


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(root: Path, port: int, limit: bool) -> tuple[subprocess.Popen, dict]:
    home = root / "home"
    home.mkdir()
    fake_bins(home)
    env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE", "GAS_PULT_TOKEN")}
    env.update(HOME=str(home), PYTHONPATH=str(ROOT / "src"), GAS_PULT_DATA_DIR=str(root / "data"),
               GAS_PULT_CONFIG_DIR=str(root / "cfg"), GAS_PULT_TMUX_SOCKET=str(root / "s"),
               GAS_PULT_CTX_DIR=str(root / "ctx"), TZ="Europe/Amsterdam",
               PATH=f"{home / '.local' / 'bin'}:/usr/bin:/bin")
    proc = subprocess.Popen([sys.executable, __file__, "--serve", str(root), str(port), "1" if limit else ""],
                            env=env, cwd=str(root))
    for _ in range(200):
        if (root / "ready.json").exists():
            return proc, json.loads((root / "ready.json").read_text())
        if proc.poll() is not None:
            raise RuntimeError("панель не запустилась")
        time.sleep(0.1)
    proc.kill()
    raise RuntimeError("панель не ответила за 20 с")


MAC_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)"
READY = "typeof meta !== 'undefined' && meta && typeof view !== 'undefined'"
TEXT = "() => [...document.querySelectorAll('.sheet')].map((s) => s.innerText).join('\\n')"
WIDE = "document.documentElement.scrollWidth - innerWidth"
CASES_ALL = [(w, h, kind, theme) for w, h, kind in ((390, 844, "phone"), (420, 760, "tgdesk"), (1440, 900, "web"))
             for theme in ("light", "dark")]
CASES = [(390, 844, "phone", "light"), (420, 760, "tgdesk", "dark"), (1440, 900, "web", "light")]


def page(br, base, ready, w, h, kind, theme, errs):
    kw = {"viewport": {"width": w, "height": h}, "device_scale_factor": 2}
    if kind == "phone":
        kw |= {"is_mobile": True, "has_touch": True}
    if kind == "tgmac":                                 # Telegram для macOS — WKWebView (агент — как в журнале 07.12)
        kw |= {"user_agent": MAC_UA}
    ctx = br.new_context(**kw)
    if kind in ("tgdesk", "tgmac"):
        ctx.add_init_script((STUB % theme).replace('"tdesktop"', '"macos"' if kind == "tgmac" else '"tdesktop"'))
    ctx.add_cookies([{**ready["cookie"], "url": base}])
    pg = ctx.new_page()
    noise = ("Failed to load resource", "interactive-widget")   # WebKit: interactive-widget у viewport — не наше
    pg.on("console", lambda m: m.type == "error" and not any(n in m.text for n in noise) and errs.append(m.text))
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(f"{base}/?theme={theme}")
    pg.wait_for_function(READY, timeout=20000)
    pg.wait_for_timeout(900)
    return ctx, pg


def chooser(pg):
    """Новый чат → модель → «Другой поставщик или агент…» → окно «Чем работать»."""
    pg.evaluate("newChat()")
    pg.wait_for_selector("#draftBar [data-dmodel]", timeout=8000)
    pg.click("#draftBar [data-dmodel]")
    pg.wait_for_selector("#mpOther", timeout=8000)
    pg.click("#mpOther")
    pg.wait_for_selector(".xpick .xp-it", timeout=10000)
    pg.wait_for_timeout(400)


def main_case(br, base, ready, case, shots, errs):
    w, h, kind, theme = case
    tag = f"{w}{'-mac' if kind == 'tgmac' else ''}-{theme}"
    ctx, pg = page(br, base, ready, w, h, kind, theme, errs)

    def shot(name):
        if shots:
            pg.wait_for_timeout(350)
            pg.screenshot(path=f"{shots}/after-{name}-{tag}.png")

    chooser(pg)
    txt = pg.evaluate(TEXT)
    for t in ("Авто (по политике)", "Исполнитель задачи", "Поставщик модели", "Модель", *EXECS, *PROVS):
        assert t.upper() in txt.upper(), f"(а) {tag}: нет «{t}» в окне выбора"
    assert pg.evaluate(WIDE) <= 1, f"{tag}: горизонтальная прокрутка"
    shot("1-chooser")
    agy = pg.locator(".xpick [data-k='executor:antigravity']")
    assert "off" in agy.get_attribute("class") and agy.get_attribute("aria-expanded") == "false", "(б) Antigravity"
    agy.click()
    pg.wait_for_selector(".xpick .xp-how", timeout=3000)
    assert "ссылку для входа" in pg.inner_text(".xpick .xp-how"), "(б) нет «как включить» от адаптера Antigravity"
    shot("2-how")
    pg.click(".xpick [data-k='executor:codex']")
    assert pg.inner_text(".xpick [data-ok]").strip() == "Выбрать: Codex", "(в) кнопка выбора"
    shot("3-codex")
    pg.click(".xpick [data-ok]")
    pg.wait_for_timeout(500)
    assert "Codex" in pg.inner_text("#draftBar"), "(в) Codex не встал в новый чат"
    shot("4-draft")
    pg.evaluate("openSession('@1')")
    pg.wait_for_timeout(1200)
    pg.evaluate("switchProfile(sessions.find((x) => x.id === '@1'))")
    pg.wait_for_selector(".xpick .xp-it", timeout=10000)
    pg.wait_for_timeout(400)
    txt = pg.evaluate(TEXT)
    for t in ("Сменить поставщика", "Codex", "Pi", "Google Antigravity",
              "с сохранением контекста", "сейчас в этом чате", *PROVS):
        assert t.upper() in txt.upper(), f"(г) {tag}: нет «{t}» при смене поставщика"
    assert pg.evaluate(WIDE) <= 1, f"{tag}: горизонтальная прокрутка (смена)"
    shot("5-switch")
    assert pg.locator(".xpick [data-ok]").is_disabled(), "(г) текущий поставщик — «Выбрать» неактивна"
    pg.click(".xpick [data-k='provider:openrouter']")                   # другой поставщик → прежнее «Перезапустить…»
    pg.click(".xpick [data-ok]")
    pg.wait_for_selector(".sheet h3:has-text('Перезапустить')", timeout=5000)
    assert "OPENROUTER" in pg.inner_text(".sheet h3").upper(), "(г) перезапуск не с тем поставщиком"   # h3 — заглавными
    pg.evaluate("document.querySelectorAll('.sheet-bg').forEach((x) => x.remove())")
    pg.evaluate("switchProfile(sessions.find((x) => x.id === '@1'))")
    pg.wait_for_selector(".xpick .xp-it", timeout=10000)
    pg.click(".xpick [data-k='executor:codex']")                        # другой исполнитель — в этом чате с контекстом
    assert pg.inner_text(".xpick [data-ok]").strip() == "Выбрать: Codex", "(г) другой исполнитель"
    pg.click(".xpick [data-ok]")
    pg.wait_for_selector(".sheet h3:has-text('Перезапустить')", timeout=5000)
    assert "CODEX" in pg.inner_text(".sheet h3").upper(), "(г) перезапуск не с Codex"
    pg.evaluate("document.querySelectorAll('.sheet-bg').forEach((x) => x.remove()); back(); setHome('integrations')")
    pg.wait_for_selector("#modelsBox [data-ex='executor:codex']", timeout=15000)
    box = pg.inner_text("#modelsBox")
    for t in ("Codex", "Google Antigravity", "NVIDIA", "Доступен", "Не подключён"):
        assert t in box, f"(д) {tag}: нет «{t}» в «Подключениях»"
    pg.locator("#modelsBox").scroll_into_view_if_needed()
    pg.evaluate("document.querySelectorAll('.toast').forEach((x) => x.remove())")   # снимок — без плашки прошлого шага
    shot("6-connections")
    pg.click("#modelsBox [data-ex='executor:antigravity']")
    pg.wait_for_selector(".sheet .xp-how1", timeout=5000)
    shot("7-connections-how")
    assert pg.evaluate(WIDE) <= 1, f"{tag}: горизонтальная прокрутка (подключения)"
    ctx.close()
    print(f"ok: {tag} ({kind})", flush=True)


def simple_case(br, base, ready, case, shots, errs):
    """(ж) простой режим (не разработчик): без колонки «Модель», без источников и причин у доступного."""
    w, h, kind, theme = case
    tag = f"{w}{'-mac' if kind == 'tgmac' else ''}-{theme}"
    ctx, pg = page(br, base, ready, w, h, kind, theme, errs)
    # вид «не разработчик» (personas.py): без «Экрана терминала» — как у делового вида; applyCaps — как при входе
    pg.evaluate("UI.caps = UI.caps.filter((c) => c !== 'cap.dev_terminal'); applyCaps()")
    assert pg.evaluate("!dev()"), "(ж) вид не переключился"
    pg.evaluate("newChat()")
    pg.wait_for_selector("#draftBar [data-dmodel]", timeout=8000)
    pg.click("#draftBar [data-dmodel]")
    pg.click(".sheet button:has-text('Точнее…')")                       # три режима → «Точнее…» → «Другой…»
    pg.wait_for_selector("#mpOther", timeout=8000)
    pg.click("#mpOther")
    pg.wait_for_selector(".xpick .xp-it", timeout=10000)
    heads = pg.eval_on_selector_all(".xpick .xp-h", "els => els.map((e) => e.textContent.trim())")
    assert heads == ["Исполнитель задачи", "Подписки", "Другие агенты", "Поставщик модели", "Подписки",
                     "OpenRouter и другие ключи"], f"(ж) {tag}: {heads}"          # группы: сначала подписки (19.12)
    small = pg.inner_text(".xpick [data-k='provider:openrouter'] small").strip()
    assert small == "Доступен", f"(ж) лишние подробности: {small!r}"
    assert "Откуда:" not in pg.evaluate(TEXT) and pg.evaluate(WIDE) <= 1
    if shots:
        pg.wait_for_timeout(350)
        pg.screenshot(path=f"{shots}/after-9-simple-{tag}.png")
    ctx.close()
    print(f"ok: простой режим {tag}", flush=True)


def limit_case(br, base, ready, case, shots, errs):
    w, h, kind, theme = case
    tag = f"{w}{'-mac' if kind == 'tgmac' else ''}-{theme}"
    ctx, pg = page(br, base, ready, w, h, kind, theme, errs)
    chooser(pg)
    auto = pg.locator(".xpick .xp-auto")
    assert "on" in auto.get_attribute("class") and "OpenRouter" in auto.inner_text(), "(е) «Авто» не выбрано сразу"
    assert "Исчерпан лимит" in pg.inner_text(".xpick [data-k='provider:claude']"), "(е) статус подписки Claude"
    assert pg.inner_text(".xpick [data-ok]").strip() == "Выбрать: Авто · OpenRouter", "(е) кнопка выбора"
    if shots:
        pg.wait_for_timeout(350)
        pg.screenshot(path=f"{shots}/after-8-limit-auto-{tag}.png")
    ctx.close()
    print(f"ok: лимит {tag}", flush=True)


def run(shots: str = "", every: bool = False):
    from playwright.sync_api import sync_playwright

    errs: list[str] = []
    for limit in (False, True):
        root = Path(tempfile.mkdtemp(prefix="gp-ex-", dir="/tmp"))
        port = free_port()
        base = f"http://127.0.0.1:{port}"
        proc, ready = start(root, port, limit)
        try:
            with sync_playwright() as pw:
                br = pw.chromium.launch(channel="chrome", headless=True)
                cases = CASES_ALL if every else CASES
                for case in (cases if not limit else cases[:1] + cases[-1:]):
                    (limit_case if limit else main_case)(br, base, ready, case, shots, errs)
                if not limit:
                    for case in (CASES_ALL[:2] if every else CASES[:1]):
                        simple_case(br, base, ready, case, shots, errs)
                br.close()
                if not limit and Path(pw.webkit.executable_path).exists():   # Telegram для macOS — WKWebView
                    wk = pw.webkit.launch(headless=True)
                    for theme in (("light", "dark") if every else ("light",)):
                        main_case(wk, base, ready, (420, 760, "tgmac", theme), shots, errs)
                    wk.close()
                elif not limit:
                    print("WebKit не установлен (playwright install webkit) — окно Telegram для macOS не проверено")
        finally:
            proc.kill()
            shutil.rmtree(root, ignore_errors=True)
    assert not errs, errs
    print("«Чем работать» вживую: ок — все исполнители и поставщики видны, недоступное с причиной")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        serve(Path(sys.argv[2]), int(sys.argv[3]), bool(sys.argv[4]) if len(sys.argv) > 4 else False)
    else:
        run(sys.argv[1] if len(sys.argv) > 1 else "", "all" in sys.argv[2:])
