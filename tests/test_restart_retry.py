"""Перезапуск службы при автовыкладке не виден человеку (штаб 19.12): сервер на SIGTERM отвечает API 503 «обновляюсь,
повторю» и выходит через ``webapp.DRAIN`` с; страница повторяет запрос сама (``js/retry.js``) и показывает строку
«Пульт обновляется…». Повтор — только на ответах, где действие не выполнялось: 502/503/504 и 404 «нет такого метода»."""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from gas_pult import webapp
from gas_pult.config import Config

RETRY = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/retry.js"


def get(base, path, data=None):
    req = urllib.request.Request(base + path, data)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


@pytest.fixture
def base(monkeypatch, tmp_path):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.handler(p))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    webapp.STOPPING.clear()
    srv.shutdown()


def test_api_answers_503_restarting_while_stopping_but_page_and_alive_stay(base):
    assert get(base, "/api/meta")[0] == 401                                  # обычный ответ без входа
    webapp.STOPPING.set()
    code, body = get(base, "/api/meta")
    assert code == 503 and json.loads(body) == {"error": "обновляюсь, повторю", "code": "restarting"}
    assert get(base, "/api/send", b"{}")[0] == 503                            # и POST: действие не выполнено
    assert get(base, "/api/alive")[0] != 503                                  # проверка жизни — как была
    assert get(base, "/")[0] == 200                                           # страница открывается


def test_sigterm_gives_503_then_clean_exit(tmp_path):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "config.toml").write_text("owners = [1]\n", encoding="utf-8")
    (tmp_path / "c" / "token").write_text("1:T", encoding="utf-8")
    (tmp_path / "c" / "token").chmod(0o600)
    env = {**os.environ, "GAS_PULT_DATA_DIR": str(tmp_path / "d"), "GAS_PULT_CONFIG_DIR": str(tmp_path / "c"),
           "PYTHONPATH": str(Path(webapp.__file__).parents[1])}
    proc = subprocess.Popen([sys.executable, "-m", "gas_pult", "webapp", "--port", str(port)], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        base = f"http://127.0.0.1:{port}"
        end = time.time() + 40
        while time.time() < end:
            try:
                get(base, "/api/alive")
                break
            except OSError:
                time.sleep(0.3)
        else:
            pytest.skip("панель не поднялась за 40 с")
        proc.send_signal(signal.SIGTERM)
        time.sleep(0.4)
        code, body = get(base, "/api/meta")
        assert code == 503 and json.loads(body)["code"] == "restarting"
        assert proc.wait(timeout=15) == 0                                      # вышла сама, не по SIGKILL
    finally:
        if proc.poll() is None:
            proc.kill()


NODE = r"""
import { again, WAITS } from %(url)s;
const bars = [];
const bar = { id: "", remove() { bars.push("off"); } };
globalThis.document = { getElementById: () => bars.at(-1) === "on" ? bar : null,
  createElement: () => ({ style: {}, setAttribute() {} }), body: { append() { bars.push("on"); } } };
const res = (status, body) => ({ status, clone() { return this; }, json: async () => body });
const sleeps = [], sleep = async (ms) => { sleeps.push(ms); };
const out = {};
const run = async (name, first, seq) => {
  const q = [...seq]; let calls = 0; bars.length = 0; sleeps.length = 0;
  const next = async () => { calls++; const x = q.shift(); if (x instanceof Error) throw x; return x; };
  const r = await again(next, first, sleep);
  out[name] = { status: r.status, calls, sleeps: [...sleeps], bar: bars.join(",") };
};
await run("recovers", res(503, {}), [res(503, {}), res(200, {})]);
await run("method404", res(404, { error: "нет такого метода" }), [res(200, {})]);
await run("real404", res(404, { error: "нет такого чата" }), [res(200, {})]);
await run("bad400", res(400, { error: "x" }), [res(200, {})]);
await run("never", res(502, {}), [res(502, {}), res(503, {}), res(503, {}), res(504, {})]);
await run("netdown", res(503, {}), [new Error("refused"), res(200, {})]);
out.waits = WAITS;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_client_retries_only_when_the_action_did_not_run():
    code = NODE % {"url": json.dumps(RETRY.as_uri())}
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["waits"] == [2500, 3000, 4000, 4500]
    assert o["recovers"] == {"status": 200, "calls": 2, "sleeps": [2500, 3000], "bar": "on,off"}
    assert o["method404"]["status"] == 200 and o["method404"]["calls"] == 1
    assert o["real404"] == {"status": 404, "calls": 0, "sleeps": [], "bar": ""}        # настоящая ошибка — без повтора
    assert o["bad400"]["status"] == 400 and o["bad400"]["calls"] == 0
    assert o["never"]["status"] == 504 and o["never"]["calls"] == 4 and o["never"]["sleeps"] == [2500, 3000, 4000, 4500]
    assert o["netdown"]["status"] == 200 and o["netdown"]["calls"] == 2        # сервер ещё не поднялся — ждём дальше
