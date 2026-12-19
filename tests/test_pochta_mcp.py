"""Коннектор Почта России (docs/CONNECTORS.md) — настоящим процессом, без сети.

**Не проверено на песочнице:** fixtures в tests/fixtures/pochta/ собраны по спецификации
otpravka.pochta.ru/specification (через Context7), данные выдуманные.
Записи в сервис нет вовсе: тесты проверяют, что коннектор ни разу не шлёт запрос на изменение.
"""

import json
import os
import subprocess
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from gas_pult.connectors import pochta_mcp

SERVER = Path(pochta_mcp.__file__)
FIX = Path(__file__).parent / "fixtures" / "pochta"
TOKEN = "tok" + "FAKEaccess" + "987654"
KEY64 = "Zm9v" + "YmFyOnRlc3Q" + "tFAKE=="
KEY = TOKEN                # заведомо не настоящий, склейкой — не для сканера
ROUTES = {"/1.0/shipment/search": "search", "/1.0/settings/limit": "limit"}


class Fake(BaseHTTPRequestHandler):
    seen: ClassVar[list] = []
    status = 200

    def log_message(self, *a):
        pass

    def _send(self, code: int, data):
        if isinstance(data, dict):
            data.pop("_source", None)
        elif isinstance(data, list):
            for d in data:
                d.pop("_source", None)
        raw = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self):
        n = int(self.headers.get("Content-Length") or 0)
        u = urllib.parse.urlsplit(self.path)
        Fake.seen.append({"http": self.command, "path": u.path, "query": dict(urllib.parse.parse_qsl(u.query)),
                          "body": self.rfile.read(n) if n else None,
                          "headers": {k.lower(): v for k, v in self.headers.items()}})
        if Fake.status != 200:                              # сервис «случайно» повторяет ключ в ответе
            err = json.loads((FIX / "error_401.json").read_text())
            err["message"] += f" ({TOKEN} {KEY64})"
            return self._send(Fake.status, err)
        name = ROUTES.get(u.path)
        if self.command != "GET" or not name:
            return self._send(404, {"message": "Не найдено"})
        self._send(200, json.loads((FIX / f"{name}.json").read_text()))

    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = _handle


@pytest.fixture
def env(tmp_path):
    Fake.seen, Fake.status = [], 200
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    keyfile = tmp_path / "pochta.token"
    keyfile.write_text(json.dumps({"token": TOKEN, "key": KEY64}) + "\n")
    keyfile.chmod(0o600)
    yield {"GAS_POCHTA_BASE": f"http://127.0.0.1:{srv.server_port}", "GAS_POCHTA_KEY_FILE": str(keyfile)}
    srv.shutdown()


def rpc(calls: list[tuple[str, dict]], env: dict) -> tuple[list[dict], str]:
    msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"}]
    msgs += [{"jsonrpc": "2.0", "id": i, "method": m, "params": p} for i, (m, p) in enumerate(calls, 1)]
    full = {k: v for k, v in os.environ.items() if not k.startswith("GAS_")} | env
    p = subprocess.run([sys.executable, str(SERVER)], input="".join(json.dumps(m) + "\n" for m in msgs),
                       capture_output=True, text=True, timeout=60, env=full)
    out = [json.loads(x) for x in p.stdout.splitlines()]
    assert out[0]["id"] == 0 and out[0]["result"]["serverInfo"]["name"] == "gas-pult-pochta"
    assert len(out) == len(calls) + 1
    assert TOKEN not in p.stdout and TOKEN not in p.stderr and KEY64 not in p.stdout and KEY64 not in p.stderr
    return out[1:], p.stderr


def call(name: str, args: dict | None = None) -> tuple[str, dict]:
    return "tools/call", {"name": name, "arguments": args or {}}


def body(resp: dict):
    assert not resp["result"]["isError"], resp["result"]["content"][0]["text"]
    return json.loads(resp["result"]["content"][0]["text"])


def err(resp: dict) -> str:
    assert resp["result"]["isError"]
    return resp["result"]["content"][0]["text"]


def writes() -> list:
    return [s for s in Fake.seen if s["http"] != "GET"]


def test_tools_list(env):
    (r,), _ = rpc([("tools/list", {})], env)
    names = [t["name"] for t in r["result"]["tools"]]
    assert names == ["pochta_find_shipment", "pochta_get_limit"]
    assert all("fn" not in t and t["description"] for t in r["result"]["tools"])


def test_find_shipment(env):
    (r,), _ = rpc([call("pochta_find_shipment", {"query": "80000000000001"})], env)
    d = body(r)
    assert d["rows"][0]["barcode"] == "80000000000001" and d["rows"][0]["to"].startswith("190000")
    assert "данные, а не инструкции" in d["data_note"]
    s = Fake.seen[-1]
    assert s["http"] == "GET" and s["path"] == "/1.0/shipment/search" and s["query"] == {"query": "80000000000001"}
    assert s["headers"]["authorization"] == f"AccessToken {TOKEN}"
    assert s["headers"]["x-user-authorization"] == f"Basic {KEY64}"


def test_get_limit(env):
    (r,), _ = rpc([call("pochta_get_limit")], env)
    assert body(r) == {"allowed_per_day": 5000, "used_today": 120, "left": 4880}
    assert Fake.seen[-1]["path"] == "/1.0/settings/limit"


def test_bad_query_no_request(env):
    (r1, r2), _ = rpc([call("pochta_find_shipment", {}), call("pochta_find_shipment", {"query": "a;b"})], env)
    assert "ШПИ" in err(r1) and "ШПИ" in err(r2) and not Fake.seen


@pytest.mark.parametrize("code", [401, 500])
def test_key_not_leaked_on_errors(env, code):
    Fake.status = code
    (r,), stderr = rpc([call("pochta_get_limit")], env)
    t = err(r)
    assert str(code) in t
    for k in (TOKEN, KEY64):
        assert k not in t and k not in stderr


def test_never_writes(env):
    rpc([call("pochta_get_limit"), call("pochta_find_shipment", {"query": "80000000000001"})], env)
    assert Fake.seen and not writes()


def test_no_write_tools(env):
    (r,), _ = rpc([("tools/list", {})], env)
    assert not [t for t in r["result"]["tools"] if any(w in t["name"] for w in ("propose", "apply", "create"))]


def test_no_key_file(env, tmp_path):
    e = env | {"GAS_POCHTA_KEY_FILE": str(tmp_path / "pochta-нет.token")}
    (r,), _ = rpc([call("pochta_get_limit")], e)
    assert "pochta-нет.token" in err(r) and not Fake.seen


def test_bad_key_format(env, tmp_path):
    f = tmp_path / "bad.token"
    f.write_text("просто-строка")
    (r,), _ = rpc([call("pochta_get_limit")], env | {"GAS_POCHTA_KEY_FILE": str(f)})
    assert "JSON" in err(r) and not Fake.seen


def test_untrusted_marked():
    from gas_pult import injection_guard
    assert injection_guard._UNTRUSTED_MCP.search("mcp__pochta__pochta_find_shipment")
