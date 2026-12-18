"""Сменили модель — набранное и неотправленное остаются у чата (P0 17.12). Чат страница узнаёт по постоянному номеру
(``chat``): окно и id сессии поставщика после смены другие. Настоящий js/outbox.js — в node; в браузере с настоящей
сменой модели проверено на стенде."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from gas_pult import webapp

OUTBOX = (Path(webapp.__file__).resolve().parent / "web/js/outbox.js").read_text(encoding="utf-8")
PAGE = """
const kept = new Map(), els = { input: { value: "" }, sInput: { value: "" } }, SIM = { w: null }, DEMO = false;
globalThis.localStorage = { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v),
                            removeItem: (k) => kept.delete(k) };
let DRAFT = null, pending = [], sessions = [], MOVING = [], current = "", now = 1e12, refresh = async () => {};
const NAV = { gone: new Set() }; Date.now = () => now;
const $ = (id) => els[id], grow = () => {}, sGrow = () => {}, cur = () => sessions.find((s) => s.id === current);
const open_ = (id) => { draftSave(); current = id; draftLoad(); };                 // как openSession страницы
const A = { id: "@1", sid: "old", chat: "c1" }, B = { id: "@2", sid: "new", chat: "c1" };
const X = { id: "@3", sid: "x", chat: "x" };
"""
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="нужен node")


def page(steps: str):
    js = f"""{PAGE}{OUTBOX.replace("export ", "")}
        (async () => {{ ready = true; const out = []; {steps} console.log(JSON.stringify(out)); }})();"""
    p = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=False)
    assert p.returncode == 0, p.stderr[-800:]
    return json.loads(p.stdout)


def test_typed_text_stays_after_the_switch():
    """Печатал, переключил модель: текст в поле. Другой чат его не видит."""
    assert page("""
        sessions = [A, X]; open_("@1"); els.input.value = "закажи 42 коробки"; tick();
        sessions = [X]; tick(); tick();                       // прежнее окно закрыто, новое ещё не открылось
        sessions = [B, X]; open_("@2"); out.push(els.input.value); tick();
        open_("@3"); out.push(els.input.value);
        open_("@2"); out.push(els.input.value);
        sessions = [X]; tick(); sessions = [{ id: "@9", sid: "third", chat: "c1" }, X]; open_("@9");   // и второй раз
        out.push(els.input.value);""") == ["закажи 42 коробки", "", "закажи 42 коробки", "закажи 42 коробки"]


def test_text_typed_before_the_update_is_found():
    """До обновления черновик лежал под id сессии; у чата, где модель уже меняли, номер другой."""
    assert page("""
        kept.set("draft:new", ""); kept.set("draft:" + B.sid, "набрано вчера"); sessions = [B]; open_("@2");
        out.push(els.input.value, kept.has("draft:" + B.sid), kept.get("draft:c1"));""") == [
        "набрано вчера", False, "набрано вчера"]


def test_two_different_drafts_are_both_kept():
    """Рецензия 17.12: под старым ключом один текст, под номером чата другой — раньше старый стирался."""
    assert page("""
        kept.set("draft:" + B.sid, "набрано вчера"); kept.set("draft:c1", "набрано сегодня"); sessions = [B];
        open_("@2"); out.push(els.input.value, kept.has("draft:" + B.sid));
        open_("@2"); out.push(els.input.value);""") == [
        "набрано сегодня\n\nнабрано вчера", False, "набрано сегодня\n\nнабрано вчера"]


def test_terminal_draft_is_added_not_replaced():
    """Набранное в терминале возвращается в поле, даже если там уже есть свой текст (раньше терялось молча)."""
    assert page("""
        sessions = [B]; open_("@2"); take({ draft: "из терминала" }); out.push(els.input.value);
        els.input.value = "своё"; take({ draft: "из терминала" }); out.push(els.input.value, kept.get("draft:c1"));
        take({ draft: "из терминала" }); take({}); take(null); out.push(els.input.value);""") == [
        "из терминала", "своё\n\nиз терминала", "своё\n\nиз терминала", "своё\n\nиз терминала"]


def test_open_page_follows_the_chat():
    """Модель сменили на другом устройстве: раньше страница писала «Чат завершён» и уходила на главную (стенд 17.12)."""
    assert page("""
        sessions = [A, X]; open_("@1"); els.input.value = "печатаю"; tick();
        sessions = [X]; MOVING = ["@1"]; out.push(follow()); now += 4e4; tick(); out.push(follow());   // переезжает
        sessions = [B, X]; MOVING = []; out.push(follow()); open_("@2"); out.push(els.input.value);
        sessions = [X]; out.push(follow()); now += 1500; out.push(follow());    // метки нет: переспросили — закрыт
        NAV.gone.add("@2"); now += 6e4; out.push(follow());                     // удалили здесь: ждать нечего
        """) == ["wait", "wait", "@2", "печатаю", "wait", "", ""]


def test_page_asks_again_soon_while_the_chat_moves():
    """В покое опрос раз в 10 с: о новом окне и о закрытом чате второе устройство узнавало бы через полминуты."""
    assert page("""
        const asked = []; globalThis.setTimeout = (f, ms) => asked.push(ms); globalThis.clearTimeout = () => {};
        sessions = [A, X]; open_("@1"); tick(); sessions = [X]; MOVING = ["@1"]; follow(); follow(); out.push(...asked);
        MOVING = []; now += 1500; out.push(follow(), asked.length);""") == [1500, 1500, "", 2]


def test_simple_mode_does_not_jump_to_another_chat():
    assert page("""
        sessions = [A, X]; SIM.w = "@1"; tick(); sessions = [X]; tick(); out.push(follow(1));
        sessions = [B, X]; out.push(follow(1)); SIM.w = "@2"; tick(); sessions = [X]; out.push(follow(1));""") == [
        "wait", "@2", "wait"]


def test_message_sent_during_the_switch_goes_to_the_new_window():
    assert page("""
        globalThis.setTimeout = (f) => f(); let n = 0;
        refresh = async () => { n++; MOVING = n < 9 ? ["@1"] : []; sessions = n < 9 ? [X] : [B, X]; };
        const p = { id: "p1", w: "@1", sid: "c1" }; out.push(await moved(p), p.w, n); n = 20;
        const gone_ = { id: "p2", w: "@7", sid: "c7" }; out.push(await moved(gone_), gone_.w, n);    // закрыт — сразу
        refresh = async () => { sessions = [A, X]; };
        const here = { id: "p3", w: "@1", sid: "c1" }; out.push(await moved(here), here.w);""") == [
        True, "@2", 9, False, "@7", 23, False, "@1"]


def test_unsent_message_moves_with_the_chat():
    assert page("""
        sessions = [A, X]; current = "@1"; pending = [{ id: "p1", text: "не ушло", w: "@1", state: "fail" }];
        persist(); out.push(pending[0].sid);
        sessions = [B, X]; current = "@3"; out.push(mine(pending[0]));
        current = "@2"; out.push(mine(pending[0]), pending[0].w);""") == ["c1", False, True, "@2"]


def test_simple_mode_keeps_the_text_too():
    assert page("""
        sessions = [A]; SIM.w = "@1"; els.sInput.value = ""; tick(); els.sInput.value = "продли договор"; tick();
        sessions = []; tick(); sessions = [B]; SIM.w = "@2"; tick(); out.push(els.sInput.value);
        sessions = [B, X]; SIM.w = "@3"; tick(); out.push(els.sInput.value);""") == ["продли договор", ""]


def test_window_numbers_start_over_after_a_server_restart():
    """Сервер перезагрузили: под «@1» теперь другой чат. Открытый чат, набранное и «потерянное» сообщение находят своё
    окно по номеру чата; досылать в чужой чат нечего."""
    assert page("""
        sessions = [{ ...A, tm: "100" }, { ...X, tm: "100" }]; open_("@1"); els.input.value = "печатаю"; tick();
        reseat(); const p = { id: "p1", text: "не ушло", w: "@1", state: "lost" }, q = { ...p, id: "p2", w: "@3" };
        pending = [p, q]; persist(); out.push(p.tm, q.tm);
        sessions = [{ ...X, id: "@1", tm: "200" }, { ...B, id: "@7", tm: "200" }]; reseat();
        out.push(current, p.w, p.tm, await moved(q), q.w, q.tm); tick(); out.push(els.input.value, kept.has("draft:x"));
        sessions = [{ ...X, id: "@1", tm: "300" }, { id: "@7", sid: "z", chat: "z", tm: "300" }]; reseat();
        out.push(current, p.w);                                                           // своего чата нет нигде
        """) == ["100", "100", "@7", "@7", "200", True, "@1", "200", "печатаю", False, "@-", "@-"]


def test_clear_in_the_same_window_keeps_the_draft():
    """/clear — новый разговор в том же окне того же tmux: набранное остаётся под рукой."""
    assert page("""
        sessions = [{ ...A, tm: "100" }]; open_("@1"); els.input.value = "печатаю"; tick(); reseat();
        sessions = [{ id: "@1", sid: "fresh", chat: "fresh", tm: "100" }]; reseat(); tick();
        out.push(current, els.input.value);""") == ["@1", "печатаю"]


def test_simple_mode_finds_its_chat_after_a_server_restart():
    assert page("""
        sessions = [{ ...A, tm: "100" }]; SIM.w = "@1"; tick(); reseat();
        sessions = [{ ...X, id: "@1", tm: "200" }, { ...B, id: "@4", tm: "200" }]; reseat();
        out.push(SIM.w);""") == ["@4"]


def test_message_not_written_to_disk_is_written_again():
    """Телефон не дал места: сообщение считалось сохранённым и после обновления страницы пропадало."""
    assert page("""
        let fails = 1, puts = 0; const store_ = { put: () => puts++, delete: () => {} };
        tx = async (mode, fn) => { if (fails-- > 0) throw new Error("нет места"); fn(store_); };
        sessions = [A]; pending = [{ id: "p1", text: "важное", w: "@1", state: "sending" }];
        persist(); await new Promise((r) => setTimeout(r)); persist(); await new Promise((r) => setTimeout(r));
        out.push(puts); persist(); out.push(puts);""") == [1, 1]
