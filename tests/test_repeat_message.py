"""Тот же текст второй раз (16.12): «да», «продолжай» — сообщение не пропадает и уходит на сервер."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from gas_pult import webapp

WEB = Path(webapp.__file__).resolve().parent / "web"
CORE = (WEB / "index.html").read_text(encoding="utf-8")


def left(pending, hist):
    """Что останется ожидающим — настоящая функция страницы, в node."""
    fn = re.search(r"^const lastNo = .*?^}\n", CORE, re.M | re.S).group(0)
    js = (fn + "const norm = (t) => t.replace(/\\s+/g, ' ').trim(), head = (t) => norm(t).slice(0, 60);"
          f"console.log(JSON.stringify(notSeen({json.dumps(pending)}, {json.dumps(hist)}, "
          "(a, b) => norm(a) === norm(b) || head(a) === head(b)).map((p) => p.id)))")
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def said(*texts, start=0):
    return [{"role": "user", "text": t, "i": i} for i, t in enumerate(texts, start)]


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_same_text_again_stays_until_it_really_arrives():
    hist = said("да", "что дальше?")
    p = {"id": "2", "text": "да", "after": 1}
    assert left([p], hist) == ["2"]                                        # раньше пропадало здесь
    assert left([p], hist + said("да", start=2)) == []                      # появилось новое — дошло


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_one_message_answers_for_one_pending():
    long = "Посмотри файл и расскажи подробно, что в нём написано про договор с "
    two = [{"id": "a", "text": long + "Ромашкой", "after": 0}, {"id": "b", "text": long + "Лютиком", "after": 0}]
    hist = said("начало") + said(long + "Ромашкой", start=1)
    assert left(two, hist) == ["b"]                                        # то же начало — другое сообщение
    assert left(two, hist + said(long + "Лютиком", start=2)) == []


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_saved_before_update_still_clears():
    """Сообщение из очереди прежней версии страницы (без ``after``) — как раньше: видно в переписке — дошло."""
    assert left([{"id": "x", "text": "привет"}], said("привет")) == []


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_waking_chat_has_not_sent_anything_yet():
    assert left([{"id": "w", "text": "да", "state": "waking"}], said("да")) == ["w"]


def test_every_pending_remembers_where_it_was_sent():
    made = re.findall(r"const p = \{[^}]*id: msgId\(\)[^}]*\}", CORE)
    assert len(made) == 3 and sum("after: lastNo(" in x for x in made) == 2
    assert 'p.after = lastNo(hist); p.state = "sending"' in CORE                    # завершённый чат: лента загружена
    assert '"after"' in (WEB / "js/outbox.js").read_text(encoding="utf-8")          # переживает перезагрузку
    assert CORE.count("notSeen(") == 3 and "pending.filter((p) => !hist.some(" not in CORE
