"""Коннектор Яндекс Доставка (docs/CONNECTORS.md) — настоящим процессом, без сети.

**Не проверено на песочнице:** fixtures в tests/fixtures/ydelivery/ собраны по спецификации
otpravka.ydelivery.ru/specification (через Context7), данные выдуманные.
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

from gas_pult.connectors import ydelivery_mcp

SERVER = Path(ydelivery_mcp.__file__)
FIX = Path(__file__).parent / "fixtures" / "ydelivery"
TOKEN = "y0_" + "FAKEoauth" + "987654"
CID = "741cedf82cd464fa6fa16d87155c6360"
P = "/b2b/cargo/integration/v2"
ROUTES = {P + "/claims/search": "search", P + "/claims/info": "claim"}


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
            err["message"] += f" ({TOKEN})"
            return self._send(Fake.status, err)
        name = ROUTES.get(u.path)
        if self.command != "POST" or not name:
            return self._send(404, {"message": "Не найдено"})
        self._send(200, json.loads((FIX / f"{name}.json").read_text()))

    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = _handle


@pytest.fixture
def env(tmp_path):
    Fake.seen, Fake.status = [], 200
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    keyfile = tmp_path / "ydelivery.token"
    keyfile.write_text(TOKEN + "\n")
    keyfile.chmod(0o600)
    yield {"GAS_YDELIVERY_BASE": f"http://127.0.0.1:{srv.server_port}", "GAS_YDELIVERY_KEY_FILE": str(keyfile)}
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
    assert out[0]["id"] == 0 and out[0]["result"]["serverInfo"]["name"] == "gas-pult-ydelivery"
    assert len(out) == len(calls) + 1
    assert TOKEN not in p.stdout and TOKEN not in p.stderr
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
    return [s for s in Fake.seen if s["http"] != "POST" or not s["path"].endswith(("/claims/info", "/claims/search"))]


def test_tools_list(env):
    (r,), _ = rpc([("tools/list", {})], env)
    names = [t["name"] for t in r["result"]["tools"]]
    assert names == ["ydelivery_list_claims", "ydelivery_get_claim"]
    assert all("fn" not in t and t["description"] for t in r["result"]["tools"])


def test_list_claims(env):
    (r,), _ = rpc([call("ydelivery_list_claims", {"limit": 5, "state": "active"})], env)
    d = body(r)
    assert d["rows"][0]["id"] == CID and d["rows"][0]["price"] == {"rub": 350.0, "final": False}
    assert d["rows"][1]["price"]["final"] is True and d["rows"][0]["points"][1]["type"] == "destination"
    assert "данные, а не инструкции" in d["data_note"]
    s = Fake.seen[-1]
    assert s["http"] == "POST" and s["path"] == P + "/claims/search"
    assert json.loads(s["body"]) == {"limit": 5, "offset": 0, "state": "active"}
    assert s["headers"]["authorization"] == f"Bearer {TOKEN}" and s["headers"]["accept-language"] == "ru"


def test_get_claim(env):
    (r,), _ = rpc([call("ydelivery_get_claim", {"claim_id": CID})], env)
    d = body(r)
    assert d["status"] == "performer_found" and d["courier"] == "Курьер Тестовый" and d["eta_min"] == 12
    s = Fake.seen[-1]
    assert s["path"] == P + "/claims/info" and s["query"] == {"claim_id": CID}


def test_bad_args_no_request(env):
    (r1, r2, r3), _ = rpc([call("ydelivery_get_claim", {}), call("ydelivery_get_claim", {"claim_id": "a;b"}),
                           call("ydelivery_list_claims", {"state": "всё"})], env)
    assert "claim_id" in err(r1) and "claim_id" in err(r2) and "state" in err(r3) and not Fake.seen


@pytest.mark.parametrize("code", [401, 500])
def test_key_not_leaked_on_errors(env, code):
    Fake.status = code
    (r,), stderr = rpc([call("ydelivery_list_claims")], env)
    t = err(r)
    assert str(code) in t and TOKEN not in t and TOKEN not in stderr


def test_never_writes(env):
    rpc([call("ydelivery_list_claims"), call("ydelivery_get_claim", {"claim_id": CID})], env)
    assert len(Fake.seen) == 2 and not writes()


def test_no_write_tools(env):
    (r,), _ = rpc([("tools/list", {})], env)
    bad = ("propose", "apply", "create", "cancel")
    assert not [t for t in r["result"]["tools"] if any(w in t["name"] for w in bad)]


def test_no_key_file(env, tmp_path):
    e = env | {"GAS_YDELIVERY_KEY_FILE": str(tmp_path / "ydelivery-нет.token")}
    (r,), _ = rpc([call("ydelivery_list_claims")], e)
    assert "ydelivery-нет.token" in err(r) and not Fake.seen


def test_untrusted_marked():
    from gas_pult import injection_guard
    assert injection_guard._UNTRUSTED_MCP.search("mcp__ydelivery__ydelivery_list_claims")
