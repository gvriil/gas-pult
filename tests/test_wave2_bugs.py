"""Тесты Волны 2 исправлений из жучков (#30, #19/#20/#24, #21, #13/#23, #25/#22)."""

from __future__ import annotations

import contextlib
import json
import os
import re
import stat
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from test_project_chats import server as server

from gas_pult import access, executors, focus, handoff, harness, humanize, webapp, webauth

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
AGY_SCREENS = Path(__file__).parent / "fixtures" / "agy_screens"


# ---------- #30: запросы разрешений Antigravity ----------
def test_antigravity_approval_screens_parsed_with_target():
    cmd = humanize.parse((AGY_SCREENS / "command.txt").read_text(encoding="utf-8"), target=True)
    assert cmd and cmd["kind"] == "bash" and cmd["known"] is True
    assert "python3 -m unittest -q" in cmd["target"]
    opts = {o["key"]: (o["send"], o["level"]) for o in cmd["options"]}
    assert opts["yes"] == ({"n": "1"}, 1)
    assert opts["yes-session"] == ({"n": "2"}, 2)
    assert opts["yes-always"] == ({"n": "3"}, 2)
    assert opts["no"] == ({"n": "4"}, 1)

    ed = humanize.parse((AGY_SCREENS / "edit.txt").read_text(encoding="utf-8"), target=True)
    assert ed and ed["kind"] == "edit" and ed["known"] is True
    assert "/work/proj/calc.py" in ed["target"]

    cr = humanize.parse((AGY_SCREENS / "create.txt").read_text(encoding="utf-8"), target=True)
    assert cr and cr["kind"] == "create" and cr["known"] is True
    assert "/work/proj/notes.tx" in cr["target"]


def test_antigravity_generic_tool_permission_parsed():
    scr = "\n".join([
        "Requesting permission for:",
        "   github.create_issue(title='bug')",
        "",
        "Allow this tool?",
        "> 1. Yes, allow once",
        "  2. No, deny",
        "",
        "  ↑/↓ Navigate",
        "esc to cancel",
    ])
    d = humanize.parse(scr, target=True)
    assert d and d["kind"] == "mcp" and d["known"] is True
    assert "github.create_issue" in d["target"]
    sends = {o["key"]: o["send"] for o in d["options"]}
    assert sends["yes"] == {"n": "1"} and sends["no"] == {"n": "2"}


def test_antigravity_mcp_question_is_a_card_with_all_options():
    """Снимок владельца 24.12: длинные пункты перенесены на вторую строку, видно было только 4–6 и без вопроса."""
    d = humanize.parse((AGY_SCREENS / "mcp.txt").read_text(encoding="utf-8"), target=True)
    assert d and d["kind"] == "mcp" and d["known"] is True and d["target"] == "mail/mail_propose_send"
    got = {o["key"]: (o["send"].get("n"), o["level"]) for o in d["options"] if o["key"] != "details"}
    assert got == {"yes": ("1", 1), "yes-session": ("2", 2), "yes-always": ("3", 2),
                   "no": ("4", 1), "no-session": ("5", 2), "no-always": ("6", 2)}


def test_antigravity_url_question_is_a_card():
    scr = "\n".join(["Browser action", "─" * 60, "", "gitlab.com", "", "Allow access to this URL?",
                     "> 1. Yes, allow access", "  2. Yes, and always allow access to 'gitlab.com' in this conversation",
                     "  3. Yes, and always allow access to 'gitlab.com' (Persist to settings.json)",
                     "  4. No, deny access", "  5. No, and always deny access to 'gitlab.com' in this conversation",
                     "  6. No, and always deny access to 'gitlab.com' (Persist to settings.json)", "",
                     "  ↑/↓ Navigate · tab Amend", "esc to cancel"])
    d = humanize.parse(scr, target=True)
    assert d["kind"] == "fetch" and d["known"] and d["target"] == "gitlab.com"
    assert [o["key"] for o in d["options"]][:6] == ["yes", "yes-session", "yes-always", "no", "no-session", "no-always"]


def test_waiting_poll_and_toolcard_sync_in_ui():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'd.phase === "waiting" && !askWaits()' in html
    assert "↑\\/↓ (?:to )?navigate" in html
    tc = (WEB / "js" / "toolcard.js").read_text(encoding="utf-8")
    assert "tcWho()" in tc and "Claude просит:" not in tc


# ---------- #19, #20, #24: подсказка (#hintBtn) и отправка ----------
def test_hint_button_visible_with_attached_files_and_enter_uses_hint():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert '$("hintBtn").hidden = !hint || typed || !!DRAFT;' in html   # лампочка вернулась (владелец 24.12)
    assert 'const typed = $("input").value.trim();' in html and "пустое поле + Enter — не отправка" in html   # T315


# ---------- #21: скачивание документов проекта владельцем и по фокус-ссылке ----------
def _http_get(base: str, path: str, cookie: str, extra: dict | None = None):
    hdrs = {"Cookie": cookie, **(extra or {})}
    req = urllib.request.Request(base + path, headers=hdrs)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, dict(r.headers.items()), r.read()
    except urllib.error.HTTPError as e:
        return e.code, {}, e.read()


def test_project_file_security_and_focus_isolation(server, tmp_path):
    p, base, *_ = server
    proj_a = tmp_path / "GemoGuide"
    sub_a = proj_a / "reports" / "dec"
    sub_a.mkdir(parents=True)
    pdf_name = "2026-12-08-Лента_презентация_новый_порядок.pdf"
    pdf_file = sub_a / pdf_name
    pdf_file.write_bytes(b"%PDF-1.4 demo")

    proj_b = tmp_path / "OtherProject"
    proj_b.mkdir()
    other_pdf = proj_b / "secret-other.pdf"
    other_pdf.write_bytes(b"%PDF-1.4 other")

    # Запрещённые файлы внутри проекта A
    (proj_a / ".env").write_text("KEY=123", encoding="utf-8")
    hidden_dir = proj_a / ".hidden"
    hidden_dir.mkdir()
    (hidden_dir / "leak.pdf").write_bytes(b"%PDF-1.4 hidden")
    (proj_a / "api_key.txt").write_text("secret", encoding="utf-8")
    (proj_a / "script.py").write_text("print(1)", encoding="utf-8")
    (proj_a / "escape.pdf").symlink_to(other_pdf)

    # Файл в inbox владельца — не должен утекать в фокус-ссылку
    inbox = p.cfg.data / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "owner-inbox.pdf").write_bytes(b"%PDF-1.4 inbox")

    win_a = {"id": "@34", "path": str(proj_a), "name": "GemoGuide"}
    p.tmux.window = lambda wid: win_a if wid == "@34" else None
    p.tmux.windows = lambda: [win_a]

    owner_c = f"{webauth.COOKIE}={p.auth.issue(1)}"
    member_c = f"{webauth.COOKIE}={p.auth.issue(2)}"
    issued = p.focus.new(win_a, by=1)
    dev_cookie, _rec = p.focus.open(issued["token"], "", "Chrome")
    focus_c = f"{focus.COOKIE}={dev_cookie}"
    fx = {focus.HEADER: "1"}

    # 1. Проверка ?check=1 по одному имени файла в подпапке проекта (как в #21)
    q_check = "/api/project/file?check=1&p=" + urllib.parse.quote(pdf_name)
    code, _, body = _http_get(base, q_check, focus_c, fx)
    assert code == 200
    info = json.loads(body)
    assert info == {"ok": True, "name": pdf_name, "size": len(b"%PDF-1.4 demo")}

    # 2. Скачивание PDF по фокус-ссылке с безопасными заголовками
    q_dl = "/api/project/file?p=" + urllib.parse.quote(pdf_name)
    code, hdrs, data = _http_get(base, q_dl, focus_c, fx)
    assert code == 200 and data == b"%PDF-1.4 demo"
    low = {k.lower(): v for k, v in hdrs.items()}
    assert low["content-type"] == "application/pdf"
    assert "attachment" in low["content-disposition"]
    assert low["x-content-type-options"] == "nosniff"
    assert "sandbox" in low["content-security-policy"]

    # 3. Владелец тоже скачивает по окну w=@34
    code, _, data = _http_get(base, q_dl + "&w=@34", owner_c)
    assert code == 200 and data == b"%PDF-1.4 demo"

    # 4. Участнику (member) доступ запрещён (403)
    assert _http_get(base, q_dl + "&w=@34", member_c)[0] == 403

    # 5. Фокус-ссылка не видит чужой проект, inbox владельца, traversal, симлинки, скрытые, секреты и код
    for bad in (
        str(other_pdf),
        "../OtherProject/secret-other.pdf",
        "escape.pdf",
        "owner-inbox.pdf",
        ".env",
        ".hidden/leak.pdf",
        "leak.pdf",
        "api_key.txt",
        "script.py",
    ):
        status = _http_get(base, "/api/project/file?p=" + urllib.parse.quote(bad), focus_c, fx)[0]
        assert status in (400, 404), f"{bad} -> {status}"

    assert "/api/project/file" in access.FOCUS_GET and "/api/project/file" in access.FOCUS_NO_W
    media_js = (WEB / "js" / "media.js").read_text(encoding="utf-8")
    assert '"X-Gp-Focus": "1"' in media_js and "/api/project/file" in media_js


# ---------- #13 и #23: диаграмма записи в жучке/отзыве и автооживление при «окна уже нет» ----------
def test_bugreport_and_feedback_have_live_waveform_and_safe_mic_park():
    br = (WEB / "js" / "bugreport.js").read_text(encoding="utf-8")
    fb = (WEB / "js" / "feedback.js").read_text(encoding="utf-8")
    assert "export function attachMic" in br
    assert "createAnalyser" in br and "<canvas" in br and "micPark()" in br
    assert "stream.getTracks().forEach((t) => t.stop())" not in br
    assert "fbMic" in fb and "attachMic" in fb
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "окна уже нет" in html and "p._revived" in html


# ---------- #25 и #22: перенос контекста между исполнителями и приоритет подписок ----------
def test_handoff_redacts_secrets_writes_private_file_and_prunes(tmp_path):
    items = [
        {"role": "user", "text": "Используй ключ sk-ant-api03-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"},
        {"role": "assistant", "text": "Понял, продолжаю настройку отчёта."},
    ]
    old = tmp_path / "handoff" / "old.md"
    old.parent.mkdir()
    old.write_text("stale", encoding="utf-8")
    old_t = time.time() - 10 * 86400
    os.utime(old, (old_t, old_t))

    f = handoff.write(tmp_path, items, from_title="Claude Code")
    assert f and f.is_file()
    assert not old.exists()
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    body = f.read_text(encoding="utf-8")
    assert "sk-ant-api03-" not in body
    assert "настройку отчёта" in body
    assert str(f) in handoff.prompt(f, "Claude Code")


def test_cross_harness_restart_claude_to_codex_and_back(tmp_path, monkeypatch):
    monkeypatch.setattr(harness.Codex, "binary", lambda self: "/usr/bin/codex")
    monkeypatch.setattr(harness.Codex, "launch", lambda self, sid="", resume=False, path="": "/usr/bin/codex")
    monkeypatch.setattr(harness.ClaudeCode, "history", lambda self, *a, **k: (
        [{"role": "user", "text": "Сделай сводку"}, {"role": "assistant", "text": "Сводка готова"}], False))
    monkeypatch.setattr(harness.Antigravity, "history", lambda self, *a, **k: (
        [{"role": "user", "text": "Проверь отчёт"}, {"role": "assistant", "text": "Проверил"}], False))

    made = []
    delivered = []
    p = webapp.Panel.__new__(webapp.Panel)
    p.need_claude = lambda: None                                        # в CI программы Claude Code нет
    p.cfg = type("C", (), {"data": tmp_path, "claude": "claude", "owners": [1]})()
    p.pult = type("P", (), {
        "home": str(tmp_path),
        "home_of": lambda self, w: None,
        "state": lambda self: {},
        "edit_state": lambda self, change: None,
        "routes": None,
        "switching": lambda self, w: contextlib.nullcontext(w),
        "as_chat": lambda self, w: w,
        "left_open": lambda self, w, keep=True: (False, "набрано в терминале"),
        "open_next": lambda self, draft, *a, **kw: p.tmux.new_window(*a, **kw),
    })()
    p.tmux = type("T", (), {
        "new_window": lambda self, name, path, cmd, **kw: made.append((name, path, cmd, kw)) or "@77",
        "set_focus": lambda self, wid, fid: None,
    })()
    p.focus = type("F", (), {"move": lambda self, a, b: None})()
    p.close = p.leave = lambda w, *a: "закрыто"
    p.check = lambda prof, uid: None
    p.mark_by = lambda wid, uid: None
    p.agent_kw = lambda h, w=None: {}
    p._deliver_handoff = lambda wid, text, src="": delivered.append((wid, text))
    p.project_data = dict

    # 1. Claude → Codex (с сохранением контекста)
    w_claude = {"id": "@10", "name": "tgi", "path": str(tmp_path), "profile": "claude", "sid": ""}
    r1 = webapp.Panel.restart(p, w_claude, "codex", keep=True, uid=1)
    assert r1["id"] == "@77" and r1["handoff"] is True and r1["draft"] == "набрано в терминале"
    assert made[-1][3]["mark"] == "codex"
    assert delivered and delivered[-1][0] == "@77"
    ctx = re.search(r"в файле (\S+)", delivered[-1][1]).group(1)
    assert "Сделай сводку" in Path(ctx).read_text(encoding="utf-8")

    # 2. Antigravity → Claude Code у другого поставщика с handoff=True
    monkeypatch.setattr(webapp.models, "command", lambda *a, **k: "claude-zai")
    monkeypatch.setattr(webapp.models, "check_model", lambda *a, **k: None)
    monkeypatch.setattr(webapp.repos, "flags", lambda *a, **k: "")
    w_agy = {"id": "@20", "name": "tgi", "path": str(tmp_path), "mark": "antigravity", "harness": "antigravity"}
    r2 = webapp.Panel.restart(p, w_agy, "zai", keep=True, uid=1, handoff=True)
    assert r2["id"] == "@77" and r2["handoff"] is True
    assert made[-1][3]["mark"] == "zai"
    ctx = re.search(r"--append-system-prompt-file (\S+)", made[-1][2]).group(1)     # без лишнего хода агента
    assert "Проверь отчёт" in Path(ctx).read_text(encoding="utf-8") and "Продолжаем" not in made[-1][2]

    # 3. У окна нет своей истории, а новая модель может учиться на данных Google: не передаём и говорим об этом
    r3 = webapp.Panel.restart(p, w_agy, "deepseek", keep=True, uid=1, handoff=True)
    ctx = re.search(r"--append-system-prompt-file (\S+)", made[-1][2]).group(1)
    assert "Проверь отчёт" not in Path(ctx).read_text(encoding="utf-8") and "не получила" in r3["warn"]
    assert "handoff" not in r3


def test_executors_auto_prefers_subscriptions_before_api():
    provs = [
        {"id": "claude", "title": "Claude (подписка)", "status": "limit_exhausted", "usable": False,
         "why": "limit", "connectable": True},
        {"id": "openrouter", "title": "OpenRouter", "status": "available", "usable": True,
         "why": "selftest_ok", "connectable": True},
    ]
    execs = [
        {"id": "claude", "title": "Claude Code", "status": "available", "usable": True, "why": "providers"},
        {"id": "codex", "title": "Codex", "status": "available", "usable": True, "why": "logged_in"},
        {"id": "antigravity", "title": "Google Antigravity", "status": "available", "usable": True, "why": "logged_in"},
    ]
    # 1. По умолчанию (без fallback_chain): Codex (подписка GPT) выбирается раньше OpenRouter (API)
    a1 = executors.auto(provs, {}, execs)
    assert a1["provider"] == "codex" and a1["executor"] == "codex" and a1["source"] == "subscriptions_first"

    # 2. Codex исчерпан → выбирается следующая подписка Antigravity
    execs[1] = {**execs[1], "status": "limit_exhausted", "usable": False, "why": "quota"}
    a2 = executors.auto(provs, {}, execs)
    assert a2["provider"] == "antigravity" and a2["executor"] == "antigravity"

    # 3. Все подписки недоступны → падает на API-поставщика OpenRouter
    execs[2] = {**execs[2], "status": "limit_exhausted", "usable": False, "why": "quota"}
    a3 = executors.auto(provs, {}, execs)
    assert a3["provider"] == "openrouter" and a3["executor"] == "claude"
    assert [x["id"] for x in a3["skipped"]] == ["codex", "antigravity", "claude"]

    # 4. Явная fallback_chain владельца всегда имеет приоритет
    a4 = executors.auto(provs, {"fallback_chain": ["openrouter"]}, execs)
    assert a4["provider"] == "openrouter" and a4["source"] == "fallback_chain"


def test_executors_js_allows_in_chat_handoff_and_model_column():
    js = (WEB / "js" / "executors.js").read_text(encoding="utf-8")
    assert "с сохранением контекста" in js
    assert "const cross = () =>" in js
    assert "if (sw || (full && opt?.all))" in js
    assert "function newWith" not in js


def test_login_screens_offer_pult_browser_copy_and_share():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    links = (WEB / "js" / "links.js").read_text(encoding="utf-8")
    html += "".join((WEB / "js" / f"{n}.js").read_text(encoding="utf-8") for n in ("connviews", "setupviews"))
    assert "const alr =" in html and html.count("alr(") >= 3
    assert "export function authBtns()" in links
    assert "В браузере пульта" in links and "Скопировать" in links and "Поделиться" in links


def test_fresh_credentials_clears_stale_claude_access_error(tmp_path):
    from gas_pult import subscriptions

    proj = tmp_path / "projects" / "demo"
    proj.mkdir(parents=True)
    log = proj / "a.jsonl"
    now = time.time()
    err_ts = now - 3600
    log.write_text(json.dumps({
        "type": "assistant",
        "isApiErrorMessage": True,
        "error": "oauth_org_not_allowed",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(err_ts)),
        "message": {"content": "payment is past due"},
    }) + "\n", encoding="utf-8")
    subscriptions._seen.clear()
    assert subscriptions.claude_access(tmp_path / "projects", now=now)["state"] == "closed"

    cred = tmp_path / ".credentials.json"
    cred.write_text("{}", encoding="utf-8")
    os.utime(cred, (now - 10, now - 10))
    res = subscriptions.claude_access(tmp_path / "projects", now=now)
    assert res["state"] == "unknown"


def test_screenshot_ui_regressions_fixed():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert ":where(.sheet button:not(.btn):not(.setx))" in html
    assert "m.text.search(FILE_RE) >= 0" in html
    assert "|остановлен/i" in html


