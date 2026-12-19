"""«В задачу» и «В напоминание» у сообщения (web/js/msgact.js; GAS-122 PR3a): тело запроса и меню — под Node с
заглушками ядра панели (``api``, ``popMenu``, ``toast``). Запрос идёт в ``/api/tasks/add`` (только владелец)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/msgact.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="нужен node")

DRIVER = """
import { titleOf, taskBody, remindBody, menu } from %(url)s;
const calls = [], menus = [], toasts = [];
globalThis.api = async (p, b) => {
  calls.push([p, b]); if (globalThis.FAIL) throw new Error("нет"); return { id: "t1" };
};
globalThis.popMenu = (a, items) => menus.push(items);
globalThis.toast = (t) => toasts.push(t);
const s = { id: "@7", sid: "11111111-1111-4111-8111-111111111111", title: "Магазин" };
const long = "## Итог\\n\\n**Нужно** позвонить `поставщику` и " + "очень ".repeat(40) + "срочно";
const out = {};
out.title = titleOf(long); out.empty = titleOf("  \\n  "); out.short = titleOf("Привет _мир_");
out.body = taskBody(long, s);
out.remind = remindBody("Позвонить", s, "2026-12-21T10:00", true, "Europe/Moscow");
out.remindWork = remindBody("Позвонить", s, "2026-12-21T10:00", false, "");
menu({}, "  ", s); out.emptyToast = toasts.at(-1); out.menusAfterEmpty = menus.length;
menu({}, "Позвонить в 10", s);
out.labels = menus[0].map((x) => x.label);
await menus[0][0].run();
out.call = calls[0]; out.done = toasts.at(-1);
globalThis.FAIL = true; await menus[0][0].run(); out.fail = toasts.at(-1);
console.log(JSON.stringify(out));
"""


def run():
    code = DRIVER % {"url": json.dumps(JS.as_uri())}
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_title_is_first_line_without_markup_and_cut():
    o = run()
    assert o["title"].startswith("Итог") and len(o["title"]) <= 120 and "#" not in o["title"] and "*" not in o["title"]
    assert o["empty"] == "" and o["short"] == "Привет мир"


def test_task_body_remembers_chat_and_conversation():
    b = run()["body"]
    assert b["chat"] == "@7" and b["sid"].startswith("1111") and b["chat_title"] == "Магазин" and b["by"] == "owner"
    assert b["next"] and len(b["text"]) <= 2000 and "позвонить" in b["text"] and b["title"]


def test_remind_body_has_time_scope_and_zone():
    o = run()
    assert o["remind"]["remind_at"] == "2026-12-21T10:00" and o["remind"]["scope"] == "personal"
    assert o["remind"]["tz"] == "Europe/Moscow" and o["remind"]["next"] == "напомнить"
    assert o["remindWork"]["scope"] == "work" and "tz" not in o["remindWork"]


def test_menu_adds_task_and_reports_errors():
    o = run()
    assert o["emptyToast"] == "В сообщении нет текста" and o["menusAfterEmpty"] == 0     # пустое — меню не открываем
    assert o["labels"] == ["В задачу", "В напоминание…"]
    assert o["call"][0] == "/api/tasks/add" and o["call"][1]["title"] == "Позвонить в 10"
    assert o["done"].startswith("Задача добавлена") and o["fail"].startswith("Не вышло: нет")
