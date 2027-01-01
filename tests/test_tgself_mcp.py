"""Коннектор «Telegram владельца» (docs/CONNECTORS.md) — без сети: Telethon подменён заглушкой на PYTHONPATH.

Проверяем: чтение (диалоги, сообщения, поиск) с числами и без полного номера телефона; запись — только черновиком и
после «Да» человека (``panel_stub``); сессия занята другим процессом — понятная ошибка; ключи не текут в вывод.
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import panel_stub  # «Да» человека без настоящей панели
import pytest

from gas_pult.connectors import tgself_mcp

SERVER = Path(tgself_mcp.__file__)
PHONE = "+7903" + "760" + "6969"
API_HASH = "test" + "-api-hash-" + "abcdef0123456789"     # заведомо не настоящий (склейкой — не для сканера)

# Подменный пакет ``telethon`` для подпроцесса: он должен лежать на PYTHONPATH и быть раньше настоящего.
STUB_SRC = '''
import json, os
from types import SimpleNamespace

PHONE = "__PHONE__"


class _Iter:
    def __init__(self, items):
        self._it = iter(items)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration from None


class _Msg:
    def __init__(self, i, text, out=False, who="Алексей", ts=None, file=None):
        self.id, self.text, self.out, self.file = i, text, out, file
        ts = 1760000000 + i * 60 if ts is None else ts
        self.date = SimpleNamespace(timestamp=lambda t=ts: t)
        self.sender = SimpleNamespace(first_name=who, last_name="", title="", username="")


class _Dlg:
    def __init__(self, i, name, unread=0, group=False, user=True):
        self.id, self.name, self.unread_count = i, name, unread
        self.is_user, self.is_group, self.is_channel = user, group, not user and not group
        self.date = SimpleNamespace(timestamp=lambda t=1760000000: t)
        self.entity = SimpleNamespace(id=i)


DIALOGS = [_Dlg(100, "Алексей", unread=2), _Dlg(-100200, "Группа", group=True, user=False), _Dlg(300, "Мария")]
MESSAGES = [_Msg(1, "привет"), _Msg(2, "ответ", out=True), _Msg(3, "с файлом", file=SimpleNamespace(size=42))]


class Stub:
    def __init__(self, session, api_id, api_hash, **kw):
        self.session, self.api_id, self.api_hash = session, api_id, api_hash

    def _log(self, s):
        p = os.environ.get("TG_STUB_SENT_LOG")
        if p:
            open(p, "a").write(s + "\\n")

    async def connect(self):
        self._log("connect")

    async def disconnect(self):
        pass

    async def is_user_authorized(self):
        return True

    async def get_me(self):
        return SimpleNamespace(phone=PHONE, first_name="Гавриил", last_name="", username="gvrilius", title="")

    def iter_dialogs(self, limit=None, **_):
        return _Iter(DIALOGS[: (limit or len(DIALOGS))])

    def iter_messages(self, ref, limit=None, max_id=0, search=None, **_):
        msgs = list(MESSAGES)
        if search:
            msgs = [m for m in msgs if search.lower() in (m.text or "").lower()]
        if max_id:
            msgs = [m for m in msgs if m.id < max_id]
        return _Iter(list(reversed(msgs))[: (limit or len(msgs))])

    async def get_messages(self, ref, ids=None, **_):
        return next((m for m in MESSAGES if m.id == ids), None)

    async def download_media(self, msg, file=""):
        path = file + "blank.txt"
        open(path, "w").write("t")
        return path

    async def send_message(self, ref, text, reply_to=None, **_):
        self._log(json.dumps({"chat": str(ref), "text": text}))
        if os.environ.get("TG_STUB_CUT"):
            raise ConnectionError("Connection to Telegram failed")
        return type("Sent", (), {"id": 4242})()
'''.replace("__PHONE__", PHONE)


def _stub_dir(tmp_path: Path) -> Path:
    pkg = tmp_path / "stub" / "telethon"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("from _tgstub import Stub as TelegramClient\n", encoding="utf-8")
    (tmp_path / "stub" / "_tgstub.py").write_text(STUB_SRC, encoding="utf-8")
    return tmp_path / "stub"


@pytest.fixture
def env(tmp_path):
    cfg = tmp_path / "cfg"
    (cfg / "config").mkdir(parents=True)
    (cfg / "config" / "config.yaml").write_text(f"telegram:\n  api_id: 1234567\n  api_hash: {API_HASH}\n",
                                                encoding="utf-8")
    (cfg / "data").mkdir()
    (cfg / "data" / "telegram_session.session").write_bytes(b"")     # сессия «есть»; настоящую не читаем
    return {"GAS_TG_CONFIG_DIR": str(cfg), "PYTHONPATH": str(_stub_dir(tmp_path)),
            "TG_STUB_SENT_LOG": str(tmp_path / "sent.log"), "GAS_TG_DOWNLOAD_DIR": str(tmp_path / "in"),
            **panel_stub.env(tmp_path)}


def run(env: dict, stdin: str = "") -> subprocess.CompletedProcess:
    full = {k: v for k, v in os.environ.items() if not k.startswith(("GAS_", "PYTHONPATH", "TG_"))} | env
    return subprocess.run([sys.executable, str(SERVER)], input=stdin, capture_output=True, text=True,
                          timeout=60, env=full)


def rpc(calls, env: dict) -> list[dict]:
    msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"}]
    msgs += [{"jsonrpc": "2.0", "id": i, "method": m, "params": p} for i, (m, p) in enumerate(calls, 1)]
    p = run(env, "".join(json.dumps(m) + "\n" for m in msgs))
    out = [json.loads(x) for x in p.stdout.splitlines()]
    assert out[0]["result"]["serverInfo"]["name"] == "gas-pult-tg-owner", p.stderr
    assert len(out) == len(calls) + 1, p.stderr
    return out[1:]


def call(name, args=None):
    return "tools/call", {"name": name, "arguments": args or {}}


def body(resp):
    assert not resp["result"]["isError"], resp["result"]["content"][0]["text"]
    return json.loads(resp["result"]["content"][0]["text"])


def err(resp):
    assert resp["result"]["isError"], resp["result"]["content"][0]["text"]
    return resp["result"]["content"][0]["text"]


def test_tools_list(env):
    (r,) = rpc([("tools/list", {})], env)
    assert [t["name"] for t in r["result"]["tools"]] == [
        "tg_status", "tg_list_dialogs", "tg_get_messages", "tg_search", "tg_download_file",
        "tg_propose_send", "tg_apply"]


def test_status_masks_phone(env):
    (r,) = rpc([call("tg_status")], env)
    d = body(r)
    assert d["authorized"] is True and d["account"] == "Гавриил"
    assert d["phone"].endswith("6969") and "903" not in d["phone"] and PHONE not in json.dumps(d)


def test_list_dialogs_and_get_messages(env):
    (r1, r2) = rpc([call("tg_list_dialogs", {"limit": 5}), call("tg_get_messages", {"chat": "100"})], env)
    d = body(r1)
    assert d["count"] == 3 and d["dialogs"][0]["name"] == "Алексей" and d["dialogs"][0]["unread"] == 2
    m = body(r2)
    assert [x["id"] for x in m["messages"]] == [1, 2, 3]                 # старые → новые
    assert m["messages"][1]["out"] is True and m["messages"][2]["file"] is True


def test_search_and_download(env):
    (r1, r2) = rpc([call("tg_search", {"chat": "100", "query": "ответ"}),
                    call("tg_download_file", {"chat": "100", "message_id": 3})], env)
    assert [x["id"] for x in body(r1)["messages"]] == [2]
    assert body(r2)["saved"].endswith("blank.txt")


def test_get_messages_needs_chat(env):
    (r,) = rpc([call("tg_get_messages", {})], env)
    assert "укажите чат" in err(r)


def test_propose_send_then_granted_apply(env):
    (r1,) = rpc([call("tg_propose_send", {"chat": "100", "text": "привет"})], env)
    d = body(r1)
    assert d["status"].startswith("черновик") and d["summary"].startswith("Telegram → 100")
    log = Path(env["TG_STUB_SENT_LOG"])
    log.unlink(missing_ok=True)
    (r2,) = rpc([call("tg_apply", {"id": d["id"]})], {**env, "GAS_TGSELF_WRITE": "1"})   # без «Да» — ошибка
    assert "нет подтверждения" in err(r2)
    assert not log.exists() or not [x for x in log.read_text().splitlines() if x.startswith("{")]
    panel_stub.grant("tgself", d["id"])                                  # «Да» в панели → отправка
    (r3,) = rpc([call("tg_apply", {"id": d["id"]})], {**env, "GAS_TGSELF_WRITE": "1"})
    assert body(r3)["done"].startswith("Telegram → 100")
    sent = [json.loads(x) for x in log.read_text().splitlines() if x.startswith("{")]
    assert sent[-1] == {"chat": "100", "text": "привет"}
    (r4,) = rpc([call("tg_apply", {"id": d["id"]})], {**env, "GAS_TGSELF_WRITE": "1"})   # одноразово
    assert "черновик не найден" in err(r4)


# ---------- «Да» исполняет сама панель (inbox.run_own): в её окружении Telethon нет (сбой 01.01) ----------
@pytest.fixture
def panel(env, monkeypatch, tmp_path):
    """Панель без Telethon. Программа входа агентов — ``<папка входа>/venv/bin/python``: пишет, с чем её позвали."""
    from gas_pult import inbox, messengers
    for k, v in {**env, "TG_ARGS_LOG": str(tmp_path / "args.log")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(tgself_mcp, "_telethon_here", lambda: False)
    monkeypatch.setattr(messengers, "telethon_python", lambda: "")
    py = Path(env["GAS_TG_CONFIG_DIR"]) / "venv" / "bin" / "python"

    def program(script: str = f'exec "{sys.executable}" "$@"'):
        py.parent.mkdir(parents=True, exist_ok=True)
        py.write_text(f'#!/bin/sh\necho "$@" > "$TG_ARGS_LOG"\n{script}\n', encoding="utf-8")
        py.chmod(0o700)

    def yes(text: str = "привет"):
        pid = tgself_mcp._propose_send("100", text)["id"]
        panel_stub.grant("tgself", pid)
        inbox.run_own("tgself", pid)
        (f,) = (Path(env["GAS_CONFIRM_DIR"]) / "tgself").glob(f"{pid}.*")
        return f.suffix, json.loads(f.read_text(encoding="utf-8"))
    yes.program, yes.args, yes.log = program, tmp_path / "args.log", Path(env["TG_STUB_SENT_LOG"])
    return yes


def test_panel_without_telethon_sends_after_yes(panel):
    panel.program()
    state, rec = panel("Добрый день, встреча завтра")
    assert state == ".done", rec.get("error")
    assert json.loads(rec["result"])["message_id"] == 4242
    sent = [json.loads(x) for x in panel.log.read_text().splitlines() if x.startswith("{")]
    assert sent == [{"chat": "100", "text": "Добрый день, встреча завтра"}]                 # ровно один раз
    args = panel.args.read_text()
    assert args.split()[1:] == ["--apply", rec["id"]] and "встреча" not in args      # текста в командной строке нет


def test_panel_uses_spare_python_when_the_login_has_none(panel, monkeypatch):
    from gas_pult import messengers
    monkeypatch.setattr(messengers, "telethon_python", lambda: sys.executable)
    assert panel()[0] == ".done"


def test_panel_without_any_telethon_says_not_sent(panel):
    state, rec = panel()
    assert state == ".failed" and rec["error"].startswith("не отправлено: на сервере нет Python с Telethon")
    assert not rec.get("unknown")                                                           # «Повторить» открыто


def test_panel_needs_yes_even_in_the_child(panel):
    from gas_pult import inbox
    panel.program()
    pid = tgself_mcp._propose_send("100", "привет")["id"]
    inbox.run_own("tgself", pid)                                                            # «Да» не было
    (f,) = (Path(os.environ["GAS_CONFIRM_DIR"]) / "tgself").glob(f"{pid}.*")
    assert f.suffix == ".failed" and "нет подтверждения" in json.loads(f.read_text())["error"]
    assert not panel.log.exists()


@pytest.mark.parametrize("script, unknown", [
    ("exit 1", False),                                                                      # не запустилась — не ушло
    ('mv "$GAS_CONFIRM_DIR/tgself/$3.json" "$GAS_CONFIRM_DIR/tgself/$3.run"', True)])       # пропала посреди работы
def test_panel_program_died(panel, script, unknown):
    panel.program(script)
    state, rec = panel()
    assert state == ".failed" and bool(rec.get("unknown")) is unknown
    assert ("НЕИЗВЕСТНО" in rec["error"]) is unknown


def test_connection_cut_while_sending_is_unknown_not_repeatable(panel, monkeypatch):
    """Связь пропала на самой отправке: сообщение могло уйти — «Повторить» дало бы второе."""
    monkeypatch.setenv("TG_STUB_CUT", "1")
    panel.program()
    state, rec = panel()
    assert state == ".failed" and rec["unknown"] is True and "проверьте чат" in rec["error"]


def test_apply_needs_write_flag(env):
    (r1,) = rpc([call("tg_propose_send", {"chat": "100", "text": "x"})], env)
    pid = body(r1)["id"]
    panel_stub.grant("tgself", pid)
    (r2,) = rpc([call("tg_apply", {"id": pid})], env)                    # без GAS_TGSELF_WRITE=1
    assert "запись выключена" in err(r2)


def test_propose_send_validation(env):
    (r,) = rpc([call("tg_propose_send", {"chat": "100", "text": "   "})], env)
    assert "пустой текст" in err(r)


def test_missing_session_is_clear(env):
    os.remove(Path(env["GAS_TG_CONFIG_DIR"]) / "data" / "telegram_session.session")
    (r,) = rpc([call("tg_status")], env)
    d = body(r)
    assert d["authorized"] is False and "сесси" in d["reason"]


def test_missing_config_is_clear(env):
    cfg = Path(env["GAS_TG_CONFIG_DIR"]) / "config" / "config.yaml"
    cfg.rename(cfg.with_suffix(".off"))
    (r,) = rpc([call("tg_status")], env)
    assert body(r)["authorized"] is False


def test_api_hash_not_leaked(env):
    p = run(env, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "tg_status", "arguments": {}}}) + "\n")
    assert API_HASH not in p.stdout and API_HASH not in p.stderr


def test_session_busy_clear_error(tmp_path, monkeypatch):
    """Сессия занята другим «процессом» — понятная ошибка (блокировка flock в том же процессе)."""
    monkeypatch.setenv("GAS_TG_CONFIG_DIR", str(tmp_path))
    (tmp_path / "data").mkdir()
    held = threading.Event()

    def holder():
        with tgself_mcp._session_lock():
            held.set()
            time.sleep(1.2)

    t = threading.Thread(target=holder)
    t.start()
    assert held.wait(2)
    with pytest.raises(tgself_mcp._core.ToolError) as e, tgself_mcp._session_lock(wait=0.2):
        pass
    assert "занята" in str(e.value)
    t.join()


def test_session_wait_takes_turn(tmp_path, monkeypatch):
    """Два одновременных чтения: второе ждёт своей очереди, а не падает."""
    monkeypatch.setenv("GAS_TG_CONFIG_DIR", str(tmp_path))
    (tmp_path / "data").mkdir()
    held = threading.Event()

    def holder():
        with tgself_mcp._session_lock():
            held.set()
            time.sleep(0.8)

    t = threading.Thread(target=holder)
    t.start()
    assert held.wait(2)
    t0 = time.monotonic()
    with tgself_mcp._session_lock(wait=5):
        assert time.monotonic() - t0 >= 0.4
    t.join()


def test_session_wait_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_TG_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("GAS_TG_LOCK_WAIT", "0.1")
    (tmp_path / "data").mkdir()
    held = threading.Event()

    def holder():
        with tgself_mcp._session_lock():
            held.set()
            time.sleep(0.8)

    t = threading.Thread(target=holder)
    t.start()
    assert held.wait(2)
    with pytest.raises(tgself_mcp._core.ToolError), tgself_mcp._session_lock():
        pass
    t.join()


def test_chat_ref_and_api(tmp_path, monkeypatch):
    assert tgself_mcp._chat_ref("-100200") == -100200 and tgself_mcp._chat_ref("@user") == "@user"
    monkeypatch.setenv("GAS_TG_CONFIG_DIR", str(tmp_path / "нет"))
    with pytest.raises(tgself_mcp._core.ToolError):
        tgself_mcp._api()
