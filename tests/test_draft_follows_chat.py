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
let DRAFT = null, pending = [], sessions = [], current = "";
const $ = (id) => els[id], grow = () => {}, sGrow = () => {}, cur = () => sessions.find((s) => s.id === current);
const open_ = (id) => { draftSave(); current = id; draftLoad(); };                 // как openSession страницы
const A = { id: "@1", sid: "old", chat: "c1" }, B = { id: "@2", sid: "new", chat: "c1" };
const X = { id: "@3", sid: "x", chat: "x" };
"""
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="нужен node")


def page(steps: str):
    js = f"""{PAGE}{OUTBOX.replace("export ", "")}
        ready = true; const out = []; {steps} console.log(JSON.stringify(out));"""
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
