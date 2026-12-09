"""Самообновление моста (GAS-70, владелец 30.11: «да»): мост сверяет себя с панелью (SHA256 и версия), скачивает новый
файл, проверяет сумму и пробный запуск, сохраняет прежний и заменяется; не подключился — откат, плохая версия больше не
ставится. Здесь — каждый шаг на подмене и сквозной сценарий: настоящий мост обновляется с тестового сервера."""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

import pytest
from test_bridge import BRIDGE, FAKE_MCP, node_ok
from test_project_chats import call
from test_project_chats import server as server

pytestmark = pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
SRC = BRIDGE.read_text(encoding="utf-8")
VER = re.search(r'export const BRIDGE_VERSION = "([\d.]+)"', SRC).group(1)


def node(body: str):
    js = (f"import * as b from {json.dumps(BRIDGE.as_uri())};"
          "import { writeFileSync, readFileSync, existsSync } from 'node:fs';"
          "import { createHash } from 'node:crypto';"
          "const sha = (x) => createHash('sha256').update(x).digest('hex');"
          "const serve = (text, over = {}) => async () => ({ ok: over.ok ?? true, status: over.status ?? 200,"
          " arrayBuffer: async () => Buffer.from(text),"
          " headers: { get: (k) => ({ 'x-bridge-sha256': over.sha ?? sha(text),"
          " 'x-bridge-version': over.ver ?? '' })[k] ?? null } });"
          f"console.log(JSON.stringify(await (async () => {{ {body} }})()));")
    p = subprocess.Popen(["node", "--input-type=module", "-e", js], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True)
    out, err = p.communicate(timeout=60)
    assert p.returncode == 0, err
    return json.loads(out)


def setup(tmp_path, own="старый файл"):
    f = tmp_path / "gas-pult-bridge.mjs"
    f.write_text(own, encoding="utf-8")
    return json.dumps(str(f))


def test_newer_and_supervised():
    assert node("return [b.newer('2026.11.30.2', '2026.11.30.1'), b.newer('2026.11.30.1', '2026.11.30.1'),"
                " b.newer('2026.12.1', '2026.11.30.9'), b.newer('2026.11.29', '2026.11.30'),"
                " b.supervised({ XPC_SERVICE_NAME: 'com.gas-pult.bridge' }), b.supervised({ INVOCATION_ID: 'x' }),"
                " b.supervised({})];") == [True, False, True, False, True, True, False]


def test_update_steps(tmp_path):
    f = setup(tmp_path)
    new = 'export const BRIDGE_VERSION = "2999.1.1";\n// новый'
    old = 'export const BRIDGE_VERSION = "2000.1.1";\n// старый'
    got = node(f"""const f = {f}, u = 'http://p', ok = () => '2999.1.1', out = {{}};
      const NEW = {json.dumps(new)}, OLD = {json.dumps(old)}, go = (o) => b.checkUpdate({{ url: u, file: f, ...o }});
      out.off = await go({{ conf: {{ auto_update: false }}, fetchFn: serve(NEW) }});
      out.same = await go({{ fetchFn: serve('старый файл') }});
      out.older = await go({{ fetchFn: serve(OLD) }});
      out.badsum = await go({{ fetchFn: serve(NEW, {{ sha: 'ff' }}), test: ok }});
      out.http = await go({{ fetchFn: serve('', {{ ok: false, status: 502 }}) }});
      out.net = await go({{ fetchFn: async () => {{ throw new Error('обрыв'); }} }});
      out.trial = await go({{ fetchFn: serve(NEW), test: () => '' }});
      out.bad = await go({{ conf: {{ bad_sha: sha(NEW) }}, fetchFn: serve(NEW) }});
      out.untouched = readFileSync(f, 'utf8') === 'старый файл' && !existsSync(f.replace(/[.]mjs$/, '.new.mjs'));
      out.upd = await go({{ fetchFn: serve(NEW), test: ok }});
      out.after = [readFileSync(f, 'utf8') === NEW, readFileSync(f + '.prev', 'utf8'),
                   JSON.parse(readFileSync(b.marker(f), 'utf8')).to];
      out.rb = b.rollback(f, {{ browser: 'edge' }});
      out.back = [readFileSync(f, 'utf8'), existsSync(b.marker(f))];
      return out;""")
    assert got["off"]["action"] == "off" and got["same"]["action"] == "none"
    assert got["older"]["action"] == "older"                              # старее своей — не ставим
    assert got["badsum"] == {"action": "error", "why": "сумма не совпала — файл не взят"}
    assert got["http"]["action"] == "error" and got["net"]["action"] == "error" and "обрыв" in got["net"]["why"]
    assert got["trial"] == {"action": "error", "why": "пробный запуск не прошёл"}
    assert got["bad"]["action"] == "bad" and got["untouched"] is True    # ни один отказ не тронул рабочий файл
    assert got["upd"]["action"] == "updated" and got["after"] == [True, "старый файл", "2999.1.1"]
    assert got["rb"]["browser"] == "edge" and got["rb"]["bad_sha"] == hashlib.sha256(
        ('export const BRIDGE_VERSION = "2999.1.1";\n// новый').encode()).hexdigest()
    assert got["back"] == ["старый файл", False]                          # откат: прежний файл, отметки нет


def test_panel_serves_sum_and_version(server):
    _, base, *_ = server
    with urllib.request.urlopen(base + "/api/bridge/bridge.mjs", timeout=10) as r:
        body, sha, ver = r.read(), r.headers["X-Bridge-Sha256"], r.headers["X-Bridge-Version"]
    assert sha == hashlib.sha256(body).hexdigest() and ver == VER


def test_real_bridge_updates_itself(server, tmp_path):
    """Настоящий мост старой версии подключается к пульту, видит новую, обновляется и выходит (под systemd — код 75);
    следующий запуск — уже новая версия, отметка «ждёт подтверждения» снимается после подключения."""
    p, base, *_ = server
    home = tmp_path / "user-home"
    home.mkdir()
    d = tmp_path / "bridge"
    d.mkdir()
    mine = d / "gas-pult-bridge.mjs"
    mine.write_text(SRC.replace(f'BRIDGE_VERSION = "{VER}"', 'BRIDGE_VERSION = "2000.1.1"'), encoding="utf-8")
    fake = tmp_path / "fake_mcp.py"
    fake.write_text(FAKE_MCP)
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "INVOCATION_ID": "test",
           "GAS_PULT_BRIDGE_MCP": f"{sys.executable} {fake}"}
    code = call(base, "/api/bridge/pair", {}, p.auth.issue(1))[1]["code"]
    pr = subprocess.Popen(["node", str(mine), "pair", base, code], env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True)            # run подменён сервером тестов — Popen
    assert pr.communicate(timeout=30) and pr.returncode == 0
    first = subprocess.Popen(["node", str(mine)], env=env, stderr=subprocess.PIPE, text=True)
    try:
        _, err = first.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        first.kill()
        _, err = first.communicate()
    assert first.returncode == 75, err                                  # обновился и вышел — перезапустит система
    assert mine.read_text(encoding="utf-8") == SRC and "2000.1.1" in (d / "gas-pult-bridge.mjs.prev").read_text()
    assert (d / "gas-pult-bridge.mjs.update.json").exists()
    second = subprocess.Popen(["node", str(mine)], env=env, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(100):
            if p.hub.online() and not (d / "gas-pult-bridge.mjs.update.json").exists():
                break
            time.sleep(0.1)
        assert p.hub.online() and not (d / "gas-pult-bridge.mjs.update.json").exists()   # подтвердилась
    finally:
        second.terminate()
        second.wait(5)
