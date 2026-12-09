"""Мост к браузеру пользователя (решение владельца 16.11): пара по коду, WebSocket, прокси MCP, «сохранить на
компьютер», запрет банков и госуслуг по умолчанию, отзыв устройства. Настоящий мост (Node 22+) + подделка MCP."""

import json
import os
import shutil
import subprocess
import sys
import textwrap
import time
import urllib.request
from pathlib import Path

import pytest
from test_project_chats import call
from test_project_chats import server as server

from gas_pult import bridge, webapp

BRIDGE = Path(__file__).resolve().parents[1] / "bridge" / "gas-pult-bridge.mjs"


def node_ok() -> bool:
    if not shutil.which("node"):
        return False
    v = subprocess.run(["node", "-p", "process.versions.node.split('.')[0]"], capture_output=True, text=True).stdout
    return v.strip().isdigit() and int(v) >= 22


def test_blocked_hosts_and_pair_codes(tmp_path):
    assert bridge.blocked_host("https://www.gosuslugi.ru/x") == "gosuslugi.ru"
    assert bridge.blocked_host("https://online.sberbank.ru") == "sberbank.ru"
    assert bridge.blocked_host("https://online.sberbank.ru", ["sberbank.ru"]) == ""
    assert bridge.blocked_host("https://example.com") == "" and bridge.blocked_host("javascript:x") == ""
    t = [1000.0]
    d = bridge.Devices(tmp_path / "dev.json", clock=lambda: t[0])
    code = d.pair_code()["code"]
    with pytest.raises(PermissionError):
        d.claim("WRONG123", "mac", "darwin")
    r = d.claim(code, "Мак владельца", "darwin")
    with pytest.raises(PermissionError):
        d.claim(code, "второй раз", "darwin")                                  # код одноразовый
    assert d.check(r["token"])["name"] == "Мак владельца" and d.check("чужой") is None
    assert r["token"] not in (tmp_path / "dev.json").read_text()                # в файле — только хэш
    old = d.pair_code()["code"]
    t[0] += bridge.PAIR_TTL + 1
    with pytest.raises(PermissionError):
        d.claim(old, "mac", "darwin")                                           # 10 минут прошли
    assert d.revoke(r["id"]) and d.check(r["token"]) is None


FAKE_MCP = textwrap.dedent("""
    import json, sys
    for line in sys.stdin:
        m = json.loads(line)
        if "id" not in m:
            continue
        if m.get("params", {}).get("name") == "big":
            print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": {"content": [{"type": "text",
                  "text": "x" * 2_000_000}]}}), flush=True)
            continue
        if m.get("params", {}).get("name") == "slow":       # браузер долго думает (подключение, тяжёлая страница)
            import time
            time.sleep(3)
        if m.get("method") == "tools/list":
            r = {"tools": [{"name": "browser_navigate"}, {"name": "browser_snapshot"}]}
        else:
            r = {"content": [{"type": "text", "text": "ok " + m.get("params", {}).get("name", m.get("method", ""))}]}
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
""")


def rpc(base, data, msg):
    req = urllib.request.Request(base + "/api/bridge/rpc", json.dumps({"msg": msg}).encode(),
                                 {"Content-Type": "application/json",
                                  "X-GP-Local": webapp.bridge_local_token(data)})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_bridge_end_to_end(server, tmp_path):
    p, base, *_ = server
    home = tmp_path / "user-home"
    home.mkdir()
    fake = tmp_path / "fake_mcp.py"
    fake.write_text(FAKE_MCP)
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home),
           "GAS_PULT_BRIDGE_MCP": f"{sys.executable} {fake}"}
    owner = p.auth.issue(1)
    code = call(base, "/api/bridge/pair", {}, owner)[1]["code"]
    pr = subprocess.Popen(["node", str(BRIDGE), "pair", base, code], env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True)            # run подменён сервером тестов — Popen
    _, err = pr.communicate(timeout=30)
    assert pr.returncode == 0, err
    conf = json.loads((home / ".gas-pult-bridge.json").read_text())
    assert conf["token"] and oct((home / ".gas-pult-bridge.json").stat().st_mode)[-3:] == "600"
    proc = subprocess.Popen(["node", str(BRIDGE)], env=env, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(100):
            if p.hub.online():
                break
            time.sleep(0.1)
        assert p.hub.online() == [conf["id"]], "мост не подключился"
        devs = call(base, "/api/bridge/devices", tok=owner)[1]["devices"]
        assert devs[0]["online"] and devs[0]["id"] == conf["id"]
        tools = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = ["browser_navigate", "browser_snapshot", "save_to_computer", "list_dir", "open_app", "screenshot",
                 "notes_list", "notes_get", "notes_create", "reminders_lists", "reminders_list", "reminders_create",
                 "mac_calendar_events", "run_allowed", "system_profile"]
        # новое устройство — «Личные данные не уходят модели» (владелец 21.11): снимка экрана в списке нет
        assert devs[0]["private"] is True
        assert tools["id"] == 1 and [t["name"] for t in tools["result"]["tools"]] == [n for n in names
                                                                                      if n != "screenshot"]
        denied = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {
            "name": "screenshot", "arguments": {}}})
        assert denied["error"]["code"] == -32015 and "Личные данные" in denied["error"]["message"]
        assert call(base, "/api/bridge/private", {"id": conf["id"], "on": False}, owner)[1] == {"ok": True}
        tools = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert [t["name"] for t in tools["result"]["tools"]] == names
        ok = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                    "params": {"name": "browser_snapshot", "arguments": {}}})
        assert ok["result"]["content"][0]["text"] == "ok browser_snapshot"
        bad = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "browser_navigate", "arguments": {"url": "https://www.gosuslugi.ru/"}}})
        assert bad["error"]["code"] == -32001 and "gosuslugi.ru" in bad["error"]["message"]
        sv = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
            "name": "save_to_computer", "arguments": {"name": "отчёт.txt", "content": "привет"}}})
        saved = home / "Downloads" / "отчёт.txt"
        assert "Сохранено" in sv["result"]["content"][0]["text"] and saved.read_text() == "привет"
        rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {
            "name": "save_to_computer", "arguments": {"name": "отчёт.txt", "content": "второй"}}})
        assert (home / "Downloads" / "отчёт-2.txt").read_text() == "второй"         # не перезаписывает
        # уровень 1 «руки на компьютере» (владелец 17.11): белый список, без свободной командной строки
        ls = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {
            "name": "list_dir", "arguments": {"path": "Downloads"}}})["result"]["content"][0]["text"]
        assert "отчёт.txt" in ls and "отчёт-2.txt" in ls
        esc = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {
            "name": "list_dir", "arguments": {"path": "../.."}}})
        assert esc["error"]["code"] == -32011 and "домашней" in esc["error"]["message"]
        app = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {
            "name": "open_app", "arguments": {"name": "Safari"}}})
        shot = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {
            "name": "screenshot", "arguments": {}}})
        if sys.platform != "darwin":                                            # на Linux CI — честный отказ
            assert "macOS" in app["error"]["message"] and "macOS" in shot["error"]["message"]
        big = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "big"}})
        assert len(big["result"]["content"][0]["text"]) == 2_000_000          # больше 1 МБ — связь не рвётся
        log = p.hub.history(conf["id"])
        assert {"list_dir", "open_app", "screenshot"} <= {r["tool"] for r in log}   # всё — в журнале устройства
        assert call(base, "/api/bridge/revoke", {"id": conf["id"]}, owner)[1] == {"ok": True}
        assert call(base, "/api/bridge/devices", tok=owner)[1]["devices"] == []
    finally:
        proc.terminate()
        proc.wait(5)


def test_rpc_needs_local_secret_and_owner_routes(server):
    p, base, *_ = server
    req = urllib.request.Request(base + "/api/bridge/rpc", b'{"msg": {}}', {"Content-Type": "application/json",
                                                                         "X-GP-Local": "wrong-secret"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    assert e.value.code == 403
    assert call(base, "/api/bridge/pair", {}, p.auth.issue(2))[0] == 403          # участнику — нет
    nobody = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 7, "method": "tools/list"})
    assert nobody["error"]["code"] == -32000 and "не подключён" in nobody["error"]["message"]


def test_bridge_code_endpoint(server):
    p, base, *_ = server
    hdr = {"Content-Type": "application/json", "X-GP-Local": webapp.bridge_local_token(p.cfg.data)}
    req = urllib.request.Request(base + "/api/bridge/code", b"{}", hdr)
    with urllib.request.urlopen(req, timeout=10) as r:
        code = json.loads(r.read())["code"]
    assert p.devices.claim(code, "mac", "darwin")["token"]


def test_bridge_ui_part():
    web = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
    core = (web / "index.html").read_text(encoding="utf-8") + (web / "js/settings.js").read_text(encoding="utf-8")
    assert 'part("bridge").then(() => bridgeSheet())' in core and 'part("email").then(() => emailSheet())' in core
    js = (web / "js" / "bridge.js").read_text(encoding="utf-8")
    assert "/api/bridge/devices" in js and "/api/bridge/pair" in js and "/api/bridge/revoke" in js
    assert "async function emailSheet" in (web / "js" / "email.js").read_text(encoding="utf-8")
    assert "async function emailSheet" not in core


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_screenshot_permission_hint():
    """Mac 17.11: без разрешения «Запись экрана» screencapture пишет «could not create image from display» — мост
    отвечает шагами, что включить, а не сырой ошибкой."""
    js = (f"import {{ screenshot }} from {json.dumps(str(BRIDGE))};" +
          "const run = async () => { throw new Error("
          "'Command failed: screencapture\\ncould not create image from display'); };"
          "screenshot('darwin', run).then(() => console.log('ok'), (e) => console.log(e.message));")
    out = subprocess.Popen(["node", "--input-type=module", "-e", js], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True).communicate(timeout=30)[0]
    assert "Запись экрана" in out and "Терминал" in out and "could not" not in out


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_screenshot_display_argument():
    """Выбор дисплея (владелец 17.11): основной — без -D (как проверено на Big Sur), 2…9 — -D <n>, вне — в пределы."""
    js = (f"import {{ screenshot }} from {json.dumps(str(BRIDGE))};" +
          "const got = []; const run = async (c, a) => {"
          " got.push([c, ...a.slice(0, -1)].join(' ')); throw new Error('stop'); };"
          "for (const d of [undefined, 2, 99, 'x']) await screenshot('darwin', run, d).catch(() => {});"
          "console.log(JSON.stringify(got));")
    out = subprocess.Popen(["node", "--input-type=module", "-e", js], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True).communicate(timeout=30)[0]
    got = json.loads(out)
    assert got == ["screencapture -x -t jpg", "screencapture -x -D 2 -t jpg", "screencapture -x -D 9 -t jpg",
                   "screencapture -x -t jpg"]


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_bridge_survives_long_call(server, tmp_path, monkeypatch):
    """30.11: мост молчит, пока браузер думает, — сервер не рвёт связь по простою: PING раз в BRIDGE_PING, PONG от
    моста сбрасывает таймер чтения. Раньше через 120 с без кадров связь рвалась, ответ пропадал («мост не ответил»)."""
    monkeypatch.setattr(webapp, "BRIDGE_IDLE", 1.5)
    monkeypatch.setattr(webapp, "BRIDGE_PING", 0.3)
    p, base, *_ = server
    home = tmp_path / "user-home"
    home.mkdir()
    fake = tmp_path / "fake_mcp.py"
    fake.write_text(FAKE_MCP)
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home),
           "GAS_PULT_BRIDGE_MCP": f"{sys.executable} {fake}"}
    code = call(base, "/api/bridge/pair", {}, p.auth.issue(1))[1]["code"]
    pr = subprocess.Popen(["node", str(BRIDGE), "pair", base, code], env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True)            # run подменён сервером тестов — Popen
    _, err = pr.communicate(timeout=30)
    assert pr.returncode == 0, err
    proc = subprocess.Popen(["node", str(BRIDGE)], env=env, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(100):
            if p.hub.online():
                break
            time.sleep(0.1)
        did = p.hub.online()[0]
        ws = p.hub.conns[did]["ws"]
        slow = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": "slow", "arguments": {}}})
        assert slow["result"]["content"][0]["text"] == "ok slow"           # ответ дошёл, хотя мост молчал 3 с
        assert p.hub.conns[did]["ws"] is ws                                 # и связь та же — без переподключения
    finally:
        proc.terminate()
        proc.wait(5)


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_module_path_windows():
    """30.11, живой тест на Windows: адрес модуля «file:///C:/Users/…» → «C:\\Users\\…» (раньше URL.pathname давал
    «/C:/…», realpathSync — «C:\\C:\\…», мост падал на запуске ENOENT)."""
    js = (f"import {{ modulePath, isMain }} from {json.dumps(BRIDGE.as_uri())};"
          "console.log(JSON.stringify([modulePath('file:///C:/Users/g/AppData/Local/gas-pult-bridge/gas-pult-bridge.mjs',"
          " 'win32'), isMain(" + json.dumps(str(BRIDGE)) + ", " + json.dumps(BRIDGE.as_uri()) + ", 'linux'),"
          " isMain('', 'file:///x.mjs'), isMain('C:\\\\a.mjs', 'file:///C:/a.mjs', 'win32')]))")
    out = subprocess.Popen(["node", "--input-type=module", "-e", js], stdout=subprocess.PIPE,
                           text=True).communicate(timeout=30)[0]
    assert json.loads(out) == ["C:\\Users\\g\\AppData\\Local\\gas-pult-bridge\\gas-pult-bridge.mjs", True, False, True]


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_pair_exit_codes(server, tmp_path):
    """Установщик различает причины: 4 — панель не приняла код, 5 — нет связи; текст — в обычном выводе."""
    _, base, *_ = server
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}

    def pair(url, code):
        pr = subprocess.Popen(["node", str(BRIDGE), "pair", url, code], env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True)        # run подменён сервером тестов — Popen
        out, _ = pr.communicate(timeout=30)
        return pr.returncode, out

    rc, out = pair(base, "НЕТ-ТАКОГО")
    assert rc == 4 and out.startswith("Не привязал:")
    rc, out = pair("http://127.0.0.1:9", "123456")                      # порт без сервера
    assert rc == 5 and "нет связи с панелью" in out


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_pick_browser_with_fake_extension():
    """Выбор браузера: расширение только в Edge — Edge (канал msedge); ручной выбор и свой путь — не трогаем."""
    js = (f"import {{ pickBrowser, extMissing, sameBrowser }} from {json.dumps(BRIDGE.as_uri())};"
          "const edgeOnly = (d) => /Edge/.test(d);"
          "console.log(JSON.stringify(["
          " pickBrowser({}, 'win32', {}, edgeOnly),"
          " pickBrowser({}, 'win32', {}, () => false),"
          " pickBrowser({ browser: 'chrome' }, 'win32', {}, edgeOnly),"
          " pickBrowser({}, 'win32', { PLAYWRIGHT_MCP_EXECUTABLE_PATH: 'C:/b.exe' }, edgeOnly),"
          " extMissing({ error: { message: 'Playwright Extension not found in C:/Users/x/Google/Chrome/User Data' } }),"
          " extMissing({ result: { content: [{ type: 'text', text: 'ok' }] } }),"
          " sameBrowser({ name: 'edge', exe: '' }, { name: 'edge', exe: '' })]))")
    out = subprocess.Popen(["node", "--input-type=module", "-e", js], stdout=subprocess.PIPE,
                           text=True).communicate(timeout=30)[0]
    assert json.loads(out) == [{"name": "edge", "exe": ""}, {"name": "chrome", "exe": ""},
                               {"name": "chrome", "exe": ""}, {"name": "свой путь", "exe": "C:/b.exe"},
                               True, False, True]


EXT_MCP = textwrap.dedent("""
    import json, os, sys
    br = os.environ.get("GAS_PULT_BRIDGE_BROWSER", "")
    for line in sys.stdin:
        m = json.loads(line)
        if "id" not in m:
            continue
        if m.get("method") == "tools/call" and br != "edge":
            print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32603,
                  "message": "Playwright Extension not found in /home/x/.config/google-chrome"}}), flush=True)
            continue
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": {"content": [{"type": "text",
              "text": br + " " + m.get("method", "")}]}}), flush=True)
""")


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
@pytest.mark.skipif(sys.platform != "linux", reason="папка профиля Edge задана для Linux (~/.config/microsoft-edge); "
                    "на macOS мост берёт Edge только если стоит /Applications/Microsoft Edge.app — на раннере его нет "
                    "(KeyError 'result' в CI 01.12). Выбор браузера на всех системах — test_pick_browser_by_platform")
def test_bridge_switches_browser_when_extension_appears(server, tmp_path):
    """30.11, клиент с Edge: расширение поставили после старта моста. Ответ «Extension not found» — мост заново выбирает
    браузер, перезапускает MCP (с тем же рукопожатием) и повторяет вызов; агент получает ответ, а не ошибку."""
    p, base, *_ = server
    home = tmp_path / "user-home"
    home.mkdir()
    fake = tmp_path / "ext_mcp.py"
    fake.write_text(EXT_MCP)
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home),
           "GAS_PULT_BRIDGE_MCP": f"{sys.executable} {fake}"}
    env.pop("PLAYWRIGHT_MCP_EXECUTABLE_PATH", None)
    code = call(base, "/api/bridge/pair", {}, p.auth.issue(1))[1]["code"]
    pr = subprocess.Popen(["node", str(BRIDGE), "pair", base, code], env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True)            # run подменён сервером тестов — Popen
    assert pr.communicate(timeout=30) and pr.returncode == 0
    proc = subprocess.Popen(["node", str(BRIDGE)], env=env, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(100):
            if p.hub.online():
                break
            time.sleep(0.1)
        init = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert init["result"]["content"][0]["text"] == "chrome initialize"   # расширения нигде нет — Chrome
        ext = home / ".config" / "microsoft-edge" / "Default" / "Extensions" / bridge_ext_id()
        ext.mkdir(parents=True)                                              # человек поставил расширение в Edge
        out = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                     "params": {"name": "browser_tabs", "arguments": {"action": "list"}}})
        assert out["result"]["content"][0]["text"] == "edge tools/call"     # повтор — уже в Edge
        again = rpc(base, p.cfg.data, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                       "params": {"name": "browser_tabs", "arguments": {"action": "list"}}})
        assert again["result"]["content"][0]["text"] == "edge tools/call"
    finally:
        proc.terminate()
        proc.wait(5)


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
@pytest.mark.parametrize("os_name,edge_dir", [("linux", "/h/.config/microsoft-edge"),
                                             ("win32", "/la/Microsoft/Edge/User Data")])
def test_pick_browser_by_platform(os_name, edge_dir):
    """Тот же выбор браузера, что в живом тесте выше, но без файлов и без установленного Edge: расширение «лежит»
    только в профиле Edge — мост выбирает Edge; нигде нет — Chrome. Не зависит от раннера (Linux, macOS, Windows)."""
    tail = edge_dir.split("/", 2)[-1]
    js = (f"import {{pickBrowser}} from {BRIDGE.as_uri()!r}; const out = [];"
          "const only = (d) => (dir) => dir.replace(/\\\\/g, '/').endsWith(d);"
          f"out.push(pickBrowser({{}}, {os_name!r}, {{}}, only({tail!r})).name);"
          f"out.push(pickBrowser({{}}, {os_name!r}, {{}}, () => false).name);"
          "console.log(JSON.stringify(out));")
    r = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "HOME": "/h", "LOCALAPPDATA": "/la"})
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == ["edge", "chrome"]


def bridge_ext_id() -> str:
    import re
    return re.search(r'PW_EXT_ID = "([a-z]+)"', BRIDGE.read_text(encoding="utf-8")).group(1)


def node_json(js: str, env: dict | None = None):
    r = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=30,
                       env={**os.environ, **(env or {})})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


SECRETS = {"GITHUB_TOKEN": "t1", "ANTHROPIC_API_KEY": "k1", "GAS_PULT_SECRET": "s1", "GAS_PULT_BRIDGE_MCP": "x",
           "AWS_SECRET_ACCESS_KEY": "a1", "NPM_TOKEN": "n1", "SSH_AUTH_SOCK": "/tmp/agent", "OPENAI_API_KEY": "o1",
           "npm_config__authToken": "zz", "DATABASE_URL": "postgres://u:p@h/db"}


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_child_env_is_allowlist_not_process_env():
    """T072 п.1: дочерним процессам моста (runAllowed, Playwright MCP) — только белый список окружения. Секреты
    человека (*_TOKEN, ключи API, GAS_PULT_*) не попадают; PATH и HOME — есть; значения с переводом строки — нет."""
    js = (f"import {{childEnv}} from {BRIDGE.as_uri()!r};"
          "console.log(JSON.stringify(childEnv({PATH: process.env.PATH + ':/extra'})));")
    env = node_json(js, {**SECRETS, "HOME": "/home/u", "LANG": "ru_RU.UTF-8", "EVIL": "a\nb", "NODE_EXTRA": "1"})
    assert env["PATH"].endswith(":/extra") and env["HOME"] == "/home/u" and env["LANG"] == "ru_RU.UTF-8"
    assert not set(SECRETS) & set(env), set(SECRETS) & set(env)
    assert "EVIL" not in env and "NODE_EXTRA" not in env                  # не из белого списка


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_child_env_drops_newlines_and_explicit_extra_wins():
    js = (f"import {{childEnv}} from {BRIDGE.as_uri()!r};"
          "console.log(JSON.stringify([childEnv({}, {PATH: '/bin', HOME: 'a\\nb', TERM: 'x\\0y', LANG: 'C'}),"
          "childEnv({GAS_PULT_BRIDGE_BROWSER: 'edge'}, {PATH: '/bin', GAS_PULT_X: '1'})]));")
    clean, extra = node_json(js)
    assert clean == {"PATH": "/bin", "LANG": "C"}                          # HOME и TERM с \n и \0 — отброшены
    assert extra == {"PATH": "/bin", "GAS_PULT_BRIDGE_BROWSER": "edge"}    # явная добавка — да, чужие GAS_PULT_* — нет


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_run_allowed_child_sees_no_secrets():
    """Сквозной: ping/uptime не печатают окружение, поэтому проверяем сборку env, с которой запускается команда."""
    js = (f"import {{runAllowed}} from {BRIDGE.as_uri()!r};"
          "let seen; const run = (c, a, o, cb) => { seen = o.env; cb(null, 'ok', ''); };"
          "await runAllowed({argv: ['uptime'], _confirmed: true}, run);"
          "console.log(JSON.stringify(seen));")
    env = node_json(js, SECRETS)
    assert "PATH" in env and not set(SECRETS) & set(env)

@pytest.fixture
def hm(tmp_path):
    """Домашняя папка пользователя и «чужая» папка снаружи — для проверок границ путей (T072 п.2)."""
    home, out = tmp_path / "home", tmp_path / "outside"
    (home / "Downloads").mkdir(parents=True)
    (home / "Documents").mkdir()
    out.mkdir()
    return home, out


def save_js(args: dict, root: str, home: str, call: str = "saveToComputer") -> str:
    return (f"import {{{call}}} from {BRIDGE.as_uri()!r};"
            f"try {{ console.log(JSON.stringify({{ok: {call}({json.dumps(args)}, {json.dumps(root)}, "
            f"{json.dumps(home)})}})); }}"
            "catch (e) { console.log(JSON.stringify({err: e.message})); }")


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_save_new_file_in_new_subfolder_ok(hm):
    home, _ = hm
    r = node_json(save_js({"name": "a.txt", "content": "x", "folder": "Отчёты"}, str(home / "Downloads"), str(home)))
    assert "ok" in r and (home / "Downloads" / "Отчёты" / "a.txt").read_text() == "x"


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_save_refuses_symlink_root_and_subfolder_outside(hm):
    home, out = hm
    (home / "Downloads" / "lnk").symlink_to(out)                          # подпапка-симлинк наружу
    r = node_json(save_js({"name": "a.txt", "content": "x", "folder": "lnk"}, str(home / "Downloads"), str(home)))
    assert "err" in r and not list(out.iterdir())
    (home / "Documents" / "d").symlink_to(out)                            # сам корень сохранения — симлинк наружу
    r = node_json(save_js({"name": "a.txt", "content": "x"}, str(home / "Documents" / "d"), str(home)))
    assert "err" in r and not list(out.iterdir())


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_save_refuses_outside_root_and_dot_git(hm):
    home, out = hm
    assert "err" in node_json(save_js({"name": "a.txt", "content": "x"}, str(out), str(home)))     # корень вне дома
    git = home / "Documents" / "proj" / ".git"
    git.mkdir(parents=True)
    r = node_json(save_js({"name": "hooks.txt", "content": "x"}, str(git), str(home)))             # запись в .git
    assert "err" in r and not list(git.iterdir())


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_save_does_not_follow_dangling_symlink(hm):
    home, out = hm
    (home / "Downloads" / "a.txt").symlink_to(out / "new.txt")            # висячая ссылка: existsSync её «не видит»
    r = node_json(save_js({"name": "a.txt", "content": "x"}, str(home / "Downloads"), str(home)))
    assert "ok" in r and not (out / "new.txt").exists()                   # наружу не записано; файл — под другим именем
    assert (home / "Downloads" / "a-2.txt").read_text() == "x"


@pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
def test_resolve_under_home_nearest_existing_parent(hm):
    home, out = hm
    (home / "Documents" / "lnk").symlink_to(out)
    js = (f"import {{resolveUnderHome}} from {BRIDGE.as_uri()!r}; const h = {json.dumps(str(home))}; const r = [];"
          "for (const p of ['Documents/new/sub/f.txt', 'Documents/lnk/new/f.txt', '../x', '/etc/passwd',"
          "                 'Documents/.git/x']) {"
          "  try { r.push(resolveUnderHome(p, h, {write: true})); } catch (e) { r.push('ERR'); } }"
          "console.log(JSON.stringify(r));")
    ok, link, up, absolute, git = node_json(js)
    assert ok.endswith("Documents/new/sub/f.txt") and (link, up, absolute, git) == ("ERR",) * 4
