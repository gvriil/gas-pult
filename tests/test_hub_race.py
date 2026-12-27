"""«Мессенджер»: запоздавший ответ не пишется в карточку другого человека (слепое ревью #1245, находка 3).

Настоящий ``js/hub.js`` под node с игрушечным DOM: открыли Анну, не дождавшись ленты — открыли Бориса; лента Анны пришла
позже. Раньше её сообщения оказывались под именем Бориса (и ответ из карточки ушёл бы Борису)."""

# ruff: noqa: E501
import json
import shutil
import subprocess
from pathlib import Path

import pytest

HUB = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/hub.js"

HARNESS = r"""
const feeds = [], writes = [];
let feed = null, handler = null, n = 0;
const dummy = () => ({ set innerHTML(v) {}, get innerHTML() { return ""; }, classList: { add() {}, remove() {} }, dataset: {}, querySelector() { return dummy(); }, querySelectorAll() { return []; } });
const viewEl = { set innerHTML(h) { feed = { id: ++n, html: "", scrollTop: 0, set innerHTML(x) { this.html = x; writes.push([this.id, x]); }, get innerHTML() { return this.html; } }; feeds.push(feed); }, get innerHTML() { return ""; } };
const bgEl = { classList: { add() {}, remove() {} }, setAttribute() {}, set innerHTML(v) {}, remove() {}, addEventListener(t, f) { if (t === "click") handler = f; },
  querySelector(sel) { return sel === ".hub-view" ? viewEl : sel === "#hubFeed" ? feed : dummy(); }, querySelectorAll() { return []; } };
globalThis.document = { createElement(t) { return t === "style" ? {} : bgEl; }, head: { append() {} }, body: { append() {} }, addEventListener() {}, removeEventListener() {}, querySelector() { return null; }, getElementById() { return null; } };
globalThis.esc = (s) => String(s ?? ""); globalThis.ic = () = ""; globalThis.toast = () => {}; globalThis.LT = (k, d) => d; globalThis.meta = { role: "owner" }; globalThis.sessions = [];
const wait = {}; const later = (k) => new Promise((ok) => { wait[k] = ok; });
const person = (id, name) => ({ id, kind: "human", name, note: "", user: "", channels: [{ id: "c-" + id, svc: "whatsapp", value: "", chat: id + "@s.whatsapp.net" }], merged: [] });
globalThis.api = (path) => {
  if (path.startsWith("/api/hub?")) return Promise.resolve({ enabled: true });
  if (path === "/api/hub") return Promise.resolve({ enabled: true, lights: [], people: [person("e-1", "Анна"), person("e-2", "Борис")], agents: [], unlinked: [], suggest: [], merge_suggest: [] });
  const id = new URL(path, "http://x").searchParams.get("id");
  const msg = { messages: [{ from: id, ts: 1, text: "MSG-" + id, mine: false, svc: "whatsapp", channel: "WhatsApp" }], errors: [] };
  return id === "e-1" ? later("e-1").then(() => msg) : Promise.resolve(msg);
};
const click = (sel, id) => handler({ target: { closest: (s) => (s === sel ? { dataset: { sel: id, back: "" } } : null) } });
const m = await import(process.argv[1]);
await m.open();
const a = click("[data-sel]", "e-1");                      // Анна: лента ещё грузится
await new Promise((r) => setTimeout(r, 5));
await click("[data-sel]", "e-2");                          // Борис: лента пришла сразу
wait["e-1"]();                                             // лента Анны приходит позже
await a; await new Promise((r) => setTimeout(r, 5));
const boris = feeds.at(-1);
console.log(JSON.stringify({ feeds: feeds.length, borisHasAnna: boris.html.includes("MSG-e-1"), borisHasOwn: boris.html.includes("MSG-e-2"),
  annaFeedWrites: writes.filter(([i, h]) => i !== boris.id && h.includes("MSG-e-1")).length,
  anyAnnaTextInBoris: writes.filter(([i]) => i === boris.id).some(([, h]) => h.includes("MSG-e-1")) }));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_late_feed_of_the_previous_person_never_lands_in_the_current_card():
    src = HARNESS.replace('globalThis.ic = () = "";', 'globalThis.ic = () => "";')
    r = subprocess.run(["node", "--input-type=module", "-e", src, str(HUB)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-600:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["borisHasOwn"] and not out["borisHasAnna"] and not out["anyAnnaTextInBoris"], out


def test_every_await_in_the_card_loaders_is_guarded_by_the_card_number():
    js = HUB.read_text(encoding="utf-8")
    for fn in ("async function view(", "async function viewFree("):
        body = js.split(fn)[1].split("\nasync function ")[0]
        assert body.count("await api(") == 1 and "g !== gen" in body, fn
    assert js.count("gen++") >= 3                                               # другие экраны и «назад» тоже обнуляют
