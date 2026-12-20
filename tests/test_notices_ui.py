"""Сообщения панели (web/js/notices.js): напоминание показывается плашкой и тостом, один раз; не дошло во внешний
канал — вторая строка и «Подключить связь»; «Понятно» отмечает прочитанным. Под Node с заглушкой документа."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/notices.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="нужен node")

DRIVER = """
import { lines, poll, openLink, bare } from %(url)s;
class El {
  constructor(tag) { this.tag = tag; this.children = []; this.className = ""; this.textContent = ""; this.attrs = {}; }
  setAttribute(k, v) { this.attrs[k] = v; }
  append(...n) { this.children.push(...n); }
  remove() { this.removed = true; }
  get text() { return this.textContent + this.children.map((c) => c.text ?? c.data ?? "").join(""); }
}
const scrolled = [];
let GROUP_AFTER = 2;                                                // «Связь» рисуется не сразу: после двух проверок
globalThis.document = { hidden: false, createElement: (t) => new El(t), createTextNode: (d) => ({ data: d }),
  addEventListener() {},
  querySelector: (q) => (q === '.cn-cat[data-cat="link"]' && GROUP_AFTER-- <= 0
    ? { scrollIntoView: (o) => scrolled.push(o) } : null) };
const calls = [], notes = [], toasts = [], homes = [];
let ITEMS = [];
globalThis.api = async (p, b) => {
  calls.push([p, b || null]); return p.startsWith("/api/notices?") ? { items: ITEMS } : { seen: 1 };
};
globalThis.notice = (el) => { notes.push(el); return el; };
globalThis.toast = (t) => toasts.push(t);
globalThis.setHome = (v) => homes.push(v);
const shows = []; globalThis.show = (v) => shows.push(v + ":" + homes.length);   // сколько setHome было до show
const out = {};
out.bare = [bare("Напоминание: смета"), bare("напоминание : смета"), bare("Напоминание смета"), bare("Позвонить"),
  bare(null)];
out.ok = lines({ text: "смета", external: true });
out.bad = lines({ text: "смета", external: false });
ITEMS = [{ id: "n1", text: "Напоминание: Позвонить поставщику", external: false },
  { id: "n2", text: "Оплатить счёт", external: true }];
await poll(); await poll();                                     // второй опрос — ничего нового
out.cards = notes.length; out.toasts = toasts.length;
out.t0 = notes[0].text; out.t1 = notes[1].text;
const btn = (el, label) => {
  const all = []; (function w(n) { (n.children || []).forEach((c) => { all.push(c); w(c); }); })(el);
  return all.find((c) => c.textContent === label);
};
out.hasConnect0 = !!btn(notes[0], "Подключить связь");
out.hasConnect1 = !!btn(notes[1], "Подключить связь");
await btn(notes[0], "Подключить связь").onclick();
out.homes = homes; out.shows = [...shows]; out.removed0 = notes[0].removed === true;
await new Promise((r) => setTimeout(r, 600)); out.scrolled = [...scrolled];  // дождались группы и прокрутили к ней
GROUP_AFTER = 99; homes.length = 0; scrolled.length = 0; openLink(2);
await new Promise((r) => setTimeout(r, 600)); out.noGroup = { homes: [...homes], scrolled: scrolled.length };
await btn(notes[1], "Понятно").onclick();
out.seen = calls.filter((c) => c[0] === "/api/notices/seen").map((c) => c[1].id);
console.log(JSON.stringify(out));
"""


def run():
    code = DRIVER % {"url": json.dumps(JS.as_uri())}
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_card_texts_and_warning_only_when_external_failed():
    o = run()
    assert o["ok"]["warn"] == "" and "не дошло" not in o["ok"]["warn"].lower()
    assert "Telegram" in o["bad"]["warn"] and "подключите канал" in o["bad"]["warn"]


def test_prefix_is_not_doubled_and_card_has_no_competing_toast():
    o = run()
    assert o["bare"] == ["смета", "смета", "Напоминание смета", "Позвонить", ""]
    assert o["toasts"] == 0                                    # плашка одна: тост бы её стёр (старый toast удалял всё)
    assert o["t0"].count("Напоминание") == 1 and o["t1"].count("Напоминание") == 1   # не «Напоминание: Напоминание:»


def test_each_notice_shows_once_and_connect_button_only_for_the_lost_one():
    o = run()
    assert o["cards"] == 2
    assert "Позвонить поставщику" in o["t0"] and "не дошло в Telegram" in o["t0"]
    assert "не дошло" not in o["t1"] and o["hasConnect0"] is True and o["hasConnect1"] is False


def test_connect_opens_connections_and_ok_marks_seen():
    o = run()
    assert o["homes"] == ["integrations"] and o["removed0"] is True
    assert o["shows"][0] == "home:0"                                    # сначала на «главную» (из чата), потом setHome
    assert "n1" in o["seen"] and "n2" in o["seen"]


def test_connect_scrolls_to_the_link_group_when_it_appears_and_gives_up_quietly_otherwise():
    o = run()
    assert o["scrolled"] == [{"block": "start", "behavior": "smooth"}]
    assert o["noGroup"] == {"homes": ["integrations"], "scrolled": 0}        # группы нет — экран всё равно открыт
