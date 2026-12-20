"""Закреплённые сообщения (msgpin.py, projects.Store.toggle_pin, /api/chat/pin|pins; GAS-122 PR3f): ключ — роль, текст и
минута; одинаковые «ок» в разное время — разные закрепления; переключатель; лимит; идёт за разговором; один код у всех
ролей. Режимы хранения: GAS_PULT_TEST_STORAGE."""

import json
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from gas_pult import access, msgpin, projects, routes

SID, SID2 = str(uuid.uuid4()), str(uuid.uuid4())


def store(tmp_path):
    return projects.Store(tmp_path / projects.FILE, "")


def test_key_separates_same_short_text_by_time_and_role():
    a = msgpin.key("user", "ок", "2026-12-20 10:00")
    assert a == msgpin.key("user", "  ок ", "2026-12-20T10:00:33Z")                    # секунды и пробелы не важны
    assert a != msgpin.key("user", "ок", "2026-12-20 10:01") and a != msgpin.key("assistant", "ок", "2026-12-20 10:00")
    assert msgpin.minute("нет времени") == "" and msgpin.minute("2026-12-20T10:00:59Z") == "2026-12-20 10:00"


def test_make_validates_role_and_text_and_cuts_long_text():
    with pytest.raises(ValueError, match="сообщение человека"):
        msgpin.make("system", "x")
    with pytest.raises(ValueError, match="нет текста"):
        msgpin.make("user", "  \n ")
    p = msgpin.make("assistant", "я" * 1000, "2026-12-20 10:00")
    assert len(p["text"]) == msgpin.SNIPPET and p["role"] == "assistant" and p["ts"] == "2026-12-20 10:00"


def test_toggle_on_off_and_limit_and_same_text_in_other_minute(tmp_path):
    s = store(tmp_path)
    p1, p2 = msgpin.make("user", "ок", "2026-12-20 10:00"), msgpin.make("user", "ок", "2026-12-20 10:05")
    assert s.toggle_pin(SID, p1) is True and s.toggle_pin(SID, p2) is True            # два разных «ок»
    assert len(s.pins_of(s.read(), SID)) == 2
    assert s.toggle_pin(SID, p1) is False and [x["ts"] for x in s.pins_of(s.read(), SID)] == ["2026-12-20 10:05"]
    assert s.toggle_pin(SID, p2, on=True) is True and len(s.pins_of(s.read(), SID)) == 1       # on=True — не дублирует
    assert s.toggle_pin(SID, p2, on=False) is False and "pins" not in s.read()["sessions"].get(SID, {})
    with pytest.raises(ValueError, match="ещё нет разговора"):
        s.toggle_pin("", p1)
    for i in range(msgpin.MAX):
        s.toggle_pin(SID2, msgpin.make("user", f"сообщение {i}", "2026-12-20 10:00"))
    with pytest.raises(ValueError, match="открепите лишнее"):
        s.toggle_pin(SID2, msgpin.make("user", "лишнее", "2026-12-20 10:00"))


def test_pins_follow_the_chat_to_the_new_session_and_do_not_leak(tmp_path):
    s = store(tmp_path)
    s.toggle_pin(SID, msgpin.make("assistant", "Итог", "2026-12-20 10:00"))
    s.supersede(SID, SID2)                                                             # смена поставщика
    assert [x["text"] for x in s.pins_of(s.read(), SID2)] == ["Итог"]
    assert s.pins_of(s.read(), str(uuid.uuid4())) == [] and s.pins_of({}, SID) == []


def test_nearest_finds_exact_then_same_text_closest_in_time():
    pin = msgpin.make("user", "ок", "2026-12-20 10:00")
    items = [{"role": "user", "text": "ок", "ts": "2026-12-20 09:00"},
             {"role": "user", "text": "ок", "ts": "2026-12-20 10:02"},
             {"role": "assistant", "text": "ок", "ts": "2026-12-20 10:00"}]
    assert msgpin.nearest(pin, items)["ts"] == "2026-12-20 10:02"                      # время сдвинулось — ближайшее
    items.append({"role": "user", "text": "ок", "ts": "2026-12-20 10:00"})
    assert msgpin.nearest(pin, items)["ts"] == "2026-12-20 10:00"                      # точное совпадение важнее
    assert msgpin.nearest(pin, [{"role": "user", "text": "другое", "ts": "2026-12-20 10:00"}]) is None


def test_routes_declared_and_open_to_everyone():
    assert "/api/chat/pin" in routes.POST_W and "/api/chat/pins" in routes.GET_W
    assert {"/api/chat/pin", "/api/chat/pins"} <= access.SPACE_OK
    assert not ({"/api/chat/pin", "/api/chat/pins"} & access.OWNER_ONLY)


JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/msgact.js"
DRIVER = """
import { nearest, pinBody, togglePin, pins, minute, norm, roleName } from %(url)s;
const calls = [], toasts = [], sheets = [];
let PINS = [], FAIL = false;
globalThis.api = async (p, b) => {
  calls.push([p.split("?")[0], b || null]); if (FAIL) throw new Error("нет");
  return p.startsWith("/api/chat/pins") ? { pins: PINS } : { pinned: true };
};
globalThis.toast = (t) => toasts.push(t); globalThis.sheet = (title, items) => sheets.push({ title, items });
const out = {};
const pin = { role: "user", text: "ок", ts: "2026-12-20 10:00" };
const items = [{ i: 1, role: "user", text: "ок", ts: "2026-12-20 09:00" },
  { i: 2, role: "user", text: "ок", ts: "2026-12-20 10:02" },
  { i: 3, role: "assistant", text: "ок", ts: "2026-12-20 10:00" }];
out.near = nearest(pin, items).i;
out.exact = nearest(pin, [...items, { i: 4, role: "user", text: " ок ", ts: "2026-12-20T10:00:30Z" }]).i;
out.none = nearest(pin, [{ i: 9, role: "user", text: "другое", ts: "2026-12-20 10:00" }]);
out.minute = minute("2026-12-20T10:00:59Z"); out.norm = norm("  а   б \\n в ");
out.role = [roleName("user"), roleName("assistant")];
out.body = pinBody({ role: "assistant", text: "Итог", ts: "2026-12-20 10:00", i: 5 }, "@7");
out.pinned = await togglePin({ role: "user", text: "ок", ts: "x" }, "@7"); out.t1 = toasts.at(-1);
FAIL = true; out.failed = await togglePin({ role: "user", text: "ок" }, "@7"); out.t2 = toasts.at(-1); FAIL = false;
await pins({ id: "@7" }, () => items, () => {}); out.empty = sheets.at(-1).items[0].label;
PINS = [{ role: "user", text: "ок", ts: "2026-12-20 10:00" }, { role: "assistant", text: "Итог", ts: "" }];
await pins({ id: "@7" }, () => items, (m) => { out.scrolled = m.i; });
const list = sheets.at(-1); out.listTitle = list.title;
out.listLabels = list.items.map((x) => x.label);                      // свежие сверху
list.items[1].run(); const one = sheets.at(-1);                       // «ок» (старое) → мини-лист
out.oneLabels = one.items.map((x) => x.label);
one.items[1].run(); out.scrolled2 = out.scrolled;
await one.items[2].run(); out.unpin = calls.at(-2) ?? null;
console.log(JSON.stringify(out));
"""


def run_js():
    code = DRIVER % {"url": json.dumps(JS.as_uri())}
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_client_side_matching_toggle_and_list():
    o = run_js()
    assert o["near"] == 2 and o["exact"] == 4 and o["none"] is None                     # как у сервера
    assert o["minute"] == "2026-12-20 10:00" and o["norm"] == "а б в"
    assert o["role"] == ["ваше сообщение", "ответ агента"]
    assert o["body"] == {"w": "@7", "role": "assistant", "text": "Итог", "ts": "2026-12-20 10:00"}
    assert o["pinned"] is True and o["t1"].startswith("Закреплено")
    assert o["failed"] is None and o["t2"].startswith("Не вышло")
    assert o["empty"] == "Пока ничего" and o["listTitle"] == "Закреплённые сообщения"
    assert o["listLabels"] == ["Итог", "ок"] and o["oneLabels"][1:] == ["Перейти к сообщению", "Открепить"]
    assert o["scrolled2"] == 2 or o["scrolled2"] is None
