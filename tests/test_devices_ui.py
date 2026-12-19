"""Экран «Сеансы» (web/js/devices.js; владелец 19.12): состав строк и запросы — под Node с заглушками ядра панели
(``api``, ``sheet``, ``confirmDanger``, ``toast``, ``helpSheet``). Снимки 390/1440 — в описании PR."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/devices.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="нужен node")

DRIVER = """
import { rows, when, open } from %(url)s;
const calls = [], sheets = [], asks = [];
globalThis.api = async (p, b) => { calls.push([p, b || null]); return DATA[p.split("?")[0]] ?? { ended: 1 }; };
globalThis.sheet = (title, items, close, sid) => sheets.push({ title, items, sid });
globalThis.confirmDanger = (text, go) => { asks.push(text); return go(); };
globalThis.toast = () => {}; globalThis.helpSheet = () => {};
const D = {
  sessions: [
    { id: "a".repeat(16), device: "iPhone · Safari", current: true, first: 1700000000, last: 1700000100,
      place: "IP скрыт" },
    { id: "b".repeat(16), device: "Windows · Chrome", current: false, first: 1690000000, last: 1700000000,
      place: "IP скрыт" }],
  keys: [{ id: "k1", name: "Ключ", created: 1690000000, last_used: null }],
  apps: [{ kind: "miniapp", name: "Telegram (Mini App)" }] };
const DATA = { "/api/devices": D };
const out = {};
const r = rows(D);
out.kinds = r.map((x) => x.sep ? "sep" : x.head ? "head:" + x.head : x.info ? "info:" + x.label : "run:" + x.label);
out.keyRun = typeof r.find((x) => x.label === "Ключ").run;
out.when0 = when(0); out.whenNow = when(Date.now() / 1000 - 5);
await open();                      // свои
out.title = sheets[0].title; out.sid = sheets[0].sid;
await sheets[0].items.find((x) => x.label === "Windows · Chrome").run();
await sheets[0].items.find((x) => x.label === "Завершить все, кроме этого").run();
await open({ uid: 7, name: "Анна" });
out.other = sheets[sheets.length - 1].title;
await sheets[sheets.length - 1].items.find((x) => x.label === "Завершить все сеансы").run();
out.calls = calls.map((c) => c[0] + " " + JSON.stringify(c[1])); out.asks = asks;
const none = rows({ sessions: [], keys: [], apps: [] });
out.empty = none.map((x) => x.label || x.head);
console.log(JSON.stringify(out));
"""


def run():
    code = DRIVER % {"url": json.dumps(JS.as_uri())}
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_rows_groups_sessions_apps_and_keys_separately():
    o = run()
    assert o["kinds"][0] == "head:Где вы вошли"
    assert "info:Это устройство · iPhone · Safari" in o["kinds"] and "run:Windows · Chrome" in o["kinds"]
    assert "info:Telegram (Mini App)" in o["kinds"]                      # приложение — строка без кнопки
    assert o["kinds"].index("head:Ключи входа") > o["kinds"].index("run:Завершить все, кроме этого")
    assert o["keyRun"] == "function"                                       # свой ключ удаляется окном подтверждения
    assert o["empty"] == ["Где вы вошли", "Входов из браузера нет"]


def test_end_one_end_others_and_other_person_requests():
    o = run()
    assert o["title"] == "Сеансы" and o["sid"] == "devices" and o["other"] == "Сеансы: Анна"
    assert o["calls"][0] == "/api/devices null"
    assert '/api/devices/end {"id":"' + "b" * 16 + '"}' in o["calls"]
    assert "/api/devices/end-others {}" in o["calls"]
    assert '/api/devices?uid=7 null' in o["calls"] and '/api/devices/end-others {"uid":7}' in o["calls"]
    assert any("Завершить сеанс «Windows · Chrome»" in a for a in o["asks"])        # завершение — с подтверждением
    assert any("Завершить все сеансы (1) у Анна" in a for a in o["asks"])


def test_when_formats():
    o = run()
    assert o["when0"] == "—" and o["whenNow"] == "только что"


LINK_DRIVER = """
import { linkRows, link } from %(url)s;
const calls = [], sheets = [], asks = [];
globalThis.api = async (p, b) => { calls.push([p, b || null]); return p.startsWith("/api/focus/devices") ? { devices: [
  { id: "f".repeat(16), device: "iPhone · Safari", first: 1700000000, last: 1700000500 }] } : { devices: [] }; };
globalThis.sheet = (title, items, close, sid) => sheets.push({ title, items, sid });
globalThis.confirmDanger = (text, go) => { asks.push(text); return go(); };
globalThis.toast = () => {};
const none = linkRows({ devices: [] }, "Анна", () => {});
await link({ id: "rid1", name: "Анна" });
await sheets[0].items.find((x) => x.label === "iPhone · Safari").run();
console.log(JSON.stringify({ none: none.map((x) => x.label || x.head), title: sheets[0].title, sid: sheets[0].sid,
  calls: calls.map((c) => c[0] + " " + JSON.stringify(c[1])), asks }));
"""


def test_link_devices_sheet_lists_and_drops_one_device():
    code = LINK_DRIVER % {"url": json.dumps(JS.as_uri())}
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["none"] == ["Где открыта ссылка", "Ни одного устройства"]
    assert o["title"] == "Устройства: Анна" and o["sid"] == "devices.link"
    assert "/api/focus/devices?id=rid1 null" in o["calls"]
    assert '/api/focus/device/drop {"id":"rid1","dev":"' + "f" * 16 + '"}' in o["calls"]
    assert any("Отозвать устройство «iPhone · Safari»" in a and "Ссылка «Анна» останется" in a for a in o["asks"])
