"""Сквозная проверка пространства (tests/e2e/space_smoke/run.py): шаги и отчёт — на поддельной панели, без сети и без
настоящих моделей (владелец 19.12). Настоящий прогон — по таймеру и после выкладки на тестовом пространстве."""

import importlib.util
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

spec = importlib.util.spec_from_file_location("space_smoke", Path(__file__).parent / "e2e/space_smoke/run.py")
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


class Fake(BaseHTTPRequestHandler):
    state: ClassVar[dict] = {}

    def log_message(self, *a):
        pass

    def reply(self, code, obj=None, raw=None, ctype="application/json"):
        data = raw if raw is not None else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(n) if n else b""

    def do_GET(self):
        st, p = self.state, self.path.split("?")[0]
        if self.headers.get("Cookie") != "sid=ok":
            return self.reply(401, {"error": "нужен вход"})
        if p == "/api/meta":
            return self.reply(200, {"space": {"slug": "e2e-smoke", "level": "tester"}})
        if p == "/api/history":
            w = self.path.split("w=")[1].split("&")[0]
            # настоящий вид /api/history: ts — строка «ГГГГ-ММ-ДД ЧЧ:ММ» (UTC), у элемента — номер ``i``
            me = {"role": "user", "text": "Проверка пульта", "ts": st.get("ts_user", "2099-01-01 00:00"), "i": 1}
            said = {"role": "assistant", "text": "Готово. Напоминание поставлено.", "i": 2,
                    "ts": st.get("ts", "2099-01-01 00:01")}
            items = [me, said] if w in st["chats"] and not st.get("mute") else []
            return self.reply(200, {"items": items, "more": False})
        if p == "/api/sessions":
            return self.reply(200, {"sessions": [{"id": w, "effort": "low"} for w in st["chats"]]})
        if p == "/api/space/sessions":
            return self.reply(200, {"closed": [], "trash": [], "chat_trash": st["trash"]})
        if p == "/api/tts":
            return self.reply(200, raw=b"\0" * 4000, ctype="audio/mpeg")
        if p == "/api/space/models":
            ids = ["claude"] + ([] if st.get("no_gemini") else ["antigravity"])
            return self.reply(200, {"profiles": [{"id": i, "title": i, "models": []} for i in ids], "profile": ""})
        if p == "/api/space/files":
            return self.reply(200, {"files": [{"name": "smoke.txt"}] if st["file"] else []})
        self.reply(404, {"error": "нет такого"})

    def do_POST(self):
        st, p, raw = self.state, self.path.split("?")[0], self.body()
        if self.headers.get("Cookie") != "sid=ok":
            return self.reply(401, {"error": "нужен вход"})
        b = json.loads(raw or b"{}") if self.headers.get("Content-Type") == "application/json" else {}
        if p == "/api/new":
            w = f"@{len(st['chats']) + 1}"
            st["chats"].append(w)
            return self.reply(200, {"id": w, "name": f"smoke-{w}", "folder": f"smoke-{w[1:]}"})      # как у сервера
        if p == "/api/project/delete":
            st.setdefault("projects_deleted", []).append(b)
            return self.reply(200, {"ok": True})
        if p in ("/api/send", "/api/effort"):
            return self.reply(200, {"ok": True})
        if p == "/api/chat/delete":
            st["trash"].append({"id": f"id-{b['w']}"})
            return self.reply(200, {"ok": True})
        if p == "/api/chat/restore":
            st["trash"][:] = [x for x in st["trash"] if x["id"] != b["id"]]
            return self.reply(200, {"ok": True})
        if p == "/api/space/upload":
            st["file"] = bool(st.get("upload_ok", True))
            return self.reply(200, {"path": "x"})
        self.reply(404, {"error": "нет такого"})


@pytest.fixture
def panel():
    Fake.state = {"chats": [], "trash": [], "file": False}
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_all_steps_green_on_healthy_panel(panel):
    rep = smoke.run(smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=3, poll=0.05))
    assert rep["ok"], rep
    assert [s["state"] for s in rep["steps"]] == ["ok"] * len(smoke.STEPS)


def test_red_step_has_number_and_name_and_later_steps_do_not_run(panel):
    Fake.state["mute"] = True                                  # модель не отвечает
    rep = smoke.run(smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=0.3, poll=0.05))
    assert not rep["ok"] and rep["failed"]["n"] == 3 and rep["failed"]["name"] == "ответ Claude виден в панели"
    assert "ответа со словом" in rep["failed"]["why"]
    assert [s["state"] for s in rep["steps"][3:]] == ["не запускался"] * (len(smoke.STEPS) - 3)


def test_file_step_detects_missing_file(panel):
    Fake.state["upload_ok"] = False
    rep = smoke.run(smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=3, poll=0.05))
    assert rep["failed"]["n"] == len(smoke.STEPS) and "нет в списке" in rep["failed"]["why"]


def test_history_ts_formats_are_understood():
    t = smoke.ts_epoch
    assert t("2026-12-19 21:30") == t("2026-12-19T21:30:00Z") == t("2026-12-19T21:30:00") > 1.7e9
    assert t(1234567890) == 1234567890.0 and t(12.5) == 12.5
    assert t("21:30") is None and t("") is None and t(None) is None and t(True) is None


@pytest.mark.parametrize("ts", ["2099-01-01 00:01", "2099-01-01T00:01:00Z", "21:30", "", None])
def test_reply_found_with_any_ts_format(panel, ts):
    """Живой /api/history отдаёт ts строкой; число, ISO, «ЧЧ:ММ» и пусто — не «TypeError», а ответ найден (по
    времени или по порядку: после нашего вопроса)."""
    Fake.state["ts"] = ts
    Fake.state["chats"].append("@1")
    sm = smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=1, poll=0.05)
    assert sm.wait_reply("@1", "готово", after=int(time.time()))["role"] == "assistant"


def test_old_reply_before_our_question_is_not_taken(panel):
    Fake.state["ts"] = "2020-01-01 00:00"
    Fake.state["chats"].append("@1")
    sm = smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=0.3, poll=0.05)
    with pytest.raises(smoke.Fail, match="ответа со словом"):
        sm.wait_reply("@1", "готово", after=int(time.time()))


def test_cleanup_removes_only_own_projects_through_the_human_address(panel):
    rep = smoke.run(smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=3, poll=0.05))
    assert rep["ok"], rep
    gone = Fake.state["projects_deleted"]
    assert gone and all(x["mode"] == "all" and x["id"].startswith("s:e2e-smoke:smoke-") for x in gone)
    assert len(gone) == len(Fake.state["chats"])                  # каждый созданный чат — его проект убран


def test_wrong_cookie_fails_login_and_wrong_space_is_rejected(panel):
    assert smoke.run(smoke.Smoke(panel, "sid=bad", "e2e-smoke"))["failed"]["n"] == 1
    rep = smoke.run(smoke.Smoke(panel, "sid=ok", "другое-пространство"))
    assert rep["failed"]["n"] == 1 and "не в тестовое" in rep["failed"]["why"]


def test_issue_title_names_the_step_and_repeat_comments(monkeypatch):
    calls = []

    class R:
        stdout, stderr = "", ""

    def fake_run(cmd, **kw):
        calls.append(cmd)
        r = R()
        if cmd[:3] == ["gh", "issue", "list"]:
            r.stdout = "42\n" if len([c for c in calls if c[:3] == ["gh", "issue", "list"]]) > 1 else ""
        return r

    monkeypatch.setattr(smoke.subprocess, "run", fake_run)
    rep = {"ok": False, "failed": {"n": 4, "name": "возврат чата", "why": "x"},
           "steps": [{"n": 4, "name": "возврат чата", "state": "красный", "why": "x"}]}
    smoke.issue(rep)
    create = next(c for c in calls if c[:3] == ["gh", "issue", "create"])
    assert "Пространство сломано: шаг 4 — возврат чата" in create
    calls.clear()
    calls.append(["gh", "issue", "list"])               # второй вызов — issue уже есть
    assert "комментарий в #42" in smoke.issue(rep)
    assert any(c[:3] == ["gh", "issue", "comment"] for c in calls)


# ---------- обёртка и таймеры (tools/space_smoke.sh, tools/systemd/) ----------
ROOT = Path(__file__).resolve().parents[1]


def _sh(tmp_path, *args, env=None):
    import os
    import subprocess
    e = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path),
         "XDG_STATE_HOME": str(tmp_path / "state"), **(env or {})}
    return subprocess.run(["bash", str(ROOT / "tools/space_smoke.sh"), *args], capture_output=True, text=True,
                          env=e, timeout=60)


def test_wrapper_is_silent_when_not_configured(tmp_path):
    r = _sh(tmp_path)
    assert r.returncode == 0 and "не настроено" in r.stdout


def test_wrapper_skips_after_rolled_back_deploy(tmp_path):
    cfg = tmp_path / "e.env"
    cfg.write_text("GAS_SMOKE_BASE=http://127.0.0.1:9\nGAS_SMOKE_COOKIE_FILE=/nonexistent\n")
    log = tmp_path / "deploy.log"
    log.write_text("2026-12-19\tx\tabc12345\tоткат: страница не открылась\n")
    env = {"GAS_SMOKE_ENV": str(cfg), "GAS_DEPLOY_LOG": str(log), "GAS_SMOKE_DELAY": "0"}
    r = _sh(tmp_path, "--after-deploy", env=env)
    assert r.returncode == 0 and "откатилась" in r.stdout
    assert not (tmp_path / "state/gas-pult-space-smoke/last.json").exists()      # проверка не запускалась


@pytest.mark.skipif(sys.platform == "darwin", reason="сокет tmux в длинном tmp_path macOS (AF_UNIX ≤ 104)")
def test_wrapper_runs_smoke_and_never_fails_the_service(tmp_path):
    cfg = tmp_path / "e.env"
    ck = tmp_path / "cookie"
    ck.write_text("sid=ok")
    ck.chmod(0o600)
    cfg.write_text(f"GAS_SMOKE_BASE=http://127.0.0.1:9\nGAS_SMOKE_COOKIE_FILE={ck}\n")   # панели нет — красный шаг 1
    r = _sh(tmp_path, env={"GAS_SMOKE_ENV": str(cfg)})
    assert r.returncode == 0
    out = json.loads((tmp_path / "state/gas-pult-space-smoke/last.json").read_text())
    assert out["ok"] is False and out["failed"]["n"] == 1


def test_systemd_units_point_to_the_wrapper_and_watch_deploy_log():
    d = ROOT / "tools/systemd"
    names = {p.name for p in d.iterdir()}
    assert names == {"gas-pult-space-smoke.service", "gas-pult-space-smoke.timer",
                     "gas-pult-space-smoke-after-deploy.service", "gas-pult-space-smoke-after-deploy.path"}
    assert "space_smoke.sh --after-deploy" in (d / "gas-pult-space-smoke-after-deploy.service").read_text()
    path = (d / "gas-pult-space-smoke-after-deploy.path").read_text()
    assert "PathChanged=%h/.local/state/gas-pult-deploy/log" in path
    assert "OnCalendar=*-*-* 03:40" in (d / "gas-pult-space-smoke.timer").read_text()


def test_shot_is_optional_and_named_by_step(monkeypatch, tmp_path):
    """Нет Playwright или панели — снимка нет, прогон не падает; issue упоминает файл, если снимок сделан."""
    assert smoke.shot("http://127.0.0.1:9", "sid=ok", tmp_path / "s", "x.png") == ""
    calls = []

    class R:
        stdout, stderr = "", ""

    monkeypatch.setattr(smoke.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or R())
    smoke.issue({"ok": False, "failed": {"n": 2, "name": "n", "why": "w"}, "shot": "step2-1.png",
                 "steps": [{"n": 2, "name": "n", "state": "красный", "why": "w"}]})
    create = next(c for c in calls if c[:3] == ["gh", "issue", "create"])
    assert "step2-1.png" in create[create.index("--body") + 1]


def test_gemini_not_set_up_is_skipped_not_red(panel, monkeypatch):
    """Входа Gemini в пространстве нет: шаг «не настроено», прогон зелёный, удаление идёт запасным чатом."""
    orig = Fake.do_POST

    def post(self):
        if self.path.split("?")[0] == "/api/new" and b"antigravity" in self.rfile.peek(200):
            return self.reply(400, {"error": "Antigravity: вход Google в этом пространстве не сделан"})
        return orig(self)
    monkeypatch.setattr(Fake, "do_POST", post)
    rep = smoke.run(smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=3, poll=0.05))
    assert rep["ok"], rep
    states = {s["name"]: s["state"] for s in rep["steps"]}
    assert states["новый чат Gemini и ответ"] == "не настроено: вход Gemini"
    assert states["удаление чата"] == "ok" and states["возврат чата"] == "ok"


def test_gemini_missing_from_models_list_is_skipped_without_trying(panel):
    """Gemini нет в /api/space/models — шаг «не настроено», чат Gemini не создаётся, остальное идёт на Claude."""
    Fake.state["no_gemini"] = True
    rep = smoke.run(smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=3, poll=0.05))
    assert rep["ok"], rep
    states = {s["name"]: s["state"] for s in rep["steps"]}
    assert states["новый чат Gemini и ответ"] == "не настроено: Gemini в пространстве не подключён"
    assert all(v == "ok" for k, v in states.items() if k != "новый чат Gemini и ответ")
    assert len(Fake.state["chats"]) == 2          # Claude и запасной для удаления; Gemini не создавали


def test_models_list_unavailable_falls_back_to_trying_the_chat(panel, monkeypatch):
    orig = Fake.do_GET

    def get(self):
        if self.path.split("?")[0] == "/api/space/models":
            return self.reply(500, {"error": "сбой"})
        return orig(self)
    monkeypatch.setattr(Fake, "do_GET", get)
    rep = smoke.run(smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=3, poll=0.05))
    assert rep["ok"], rep
    assert {s["name"]: s["state"] for s in rep["steps"]}["новый чат Gemini и ответ"] == "ok"


def test_other_new_chat_errors_stay_red(panel, monkeypatch):
    orig = Fake.do_POST

    def post(self):
        if self.path.split("?")[0] == "/api/new" and b"antigravity" in self.rfile.peek(200):
            return self.reply(500, {"error": "сбой сервера"})
        return orig(self)
    monkeypatch.setattr(Fake, "do_POST", post)
    rep = smoke.run(smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=3, poll=0.05))
    assert not rep["ok"] and rep["failed"]["name"] == "новый чат Gemini и ответ"


def test_models_list_forbidden_for_the_participant_is_a_real_red_failure(panel, monkeypatch):
    """403 на /api/space/models у участника — поломка прав, а не «Gemini не настроен»: шаг красный."""
    orig = Fake.do_GET

    def get(self):
        if self.path.split("?")[0] == "/api/space/models":
            return self.reply(403, {"error": "Это действие доступно только владельцу пульта", "code": "space"})
        return orig(self)
    monkeypatch.setattr(Fake, "do_GET", get)
    rep = smoke.run(smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=3, poll=0.05))
    assert not rep["ok"] and rep["failed"]["name"] == "новый чат Gemini и ответ" and "403" in rep["failed"]["why"]


def test_models_list_down_and_server_says_no_such_provider_is_skipped(panel, monkeypatch):
    """Список не получили, а запуск ответил «этого поставщика в пространстве нет» — тоже «не настроено»."""
    orig_get, orig_post = Fake.do_GET, Fake.do_POST

    def get(self):
        if self.path.split("?")[0] == "/api/space/models":
            return self.reply(500, {"error": "сбой"})
        return orig_get(self)

    def post(self):
        if self.path.split("?")[0] == "/api/new" and b"antigravity" in self.rfile.peek(200):
            return self.reply(400, {"error": "этого поставщика в пространстве нет — выберите из списка"})
        return orig_post(self)
    monkeypatch.setattr(Fake, "do_GET", get)
    monkeypatch.setattr(Fake, "do_POST", post)
    rep = smoke.run(smoke.Smoke(panel, "sid=ok", "e2e-smoke", wait=3, poll=0.05))
    assert rep["ok"], rep
    assert {s["name"]: s["state"] for s in rep["steps"]}["новый чат Gemini и ответ"] == "не настроено: вход Gemini"
