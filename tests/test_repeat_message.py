"""Тот же текст второй раз (16.12): «да», «продолжай» — сообщение не пропадает и уходит на сервер."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from gas_pult import webapp

_SIMPLE = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/simple.js").read_text(encoding="utf-8")   # T752

WEB = Path(webapp.__file__).resolve().parent / "web"
CORE = ((WEB / "index.html").read_text(encoding="utf-8") + _SIMPLE
        + (WEB / "js/projviews.js").read_text(encoding="utf-8"))   # проекты вынесены из ядра
OUTBOX = (WEB / "js/outbox.js").read_text(encoding="utf-8")


def left(pending, hist):
    """Что останется ожидающим — настоящая функция страницы, в node."""
    fn = re.search(r"^export (function notSeen\(.*?^}\n)", OUTBOX, re.M | re.S).group(1)
    pre = OUTBOX[OUTBOX.index("const FILES"):OUTBOX.index("export function notSeen")]    # сверка по пути файла (20.12)
    js = (pre + fn + "const norm = (t) => t.replace(/\\s+/g, ' ').trim(), head = (t) => norm(t).slice(0, 60);"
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
def test_sent_before_the_feed_was_loaded():
    """Открыл чат и сразу написал «да»: номера ленты ещё нет — прежнее «да» узнаём по времени."""
    born = 1_797_000_000_000                                                         # 2026-12-11 14:40 UTC
    p = {"id": "n", "text": "да", "born": born}
    before = [{"role": "user", "text": "да", "i": 4, "ts": "2026-12-11 13:10"}]
    assert left([p], before) == ["n"]
    assert left([p], [*before, {"role": "user", "text": "да", "i": 6, "ts": "2026-12-11 14:40"}]) == []


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_new_journal_starts_numbers_again():
    """Сменился аккаунт — в копии журнала меньше сообщений: дошедшее не висит «не дошло»."""
    assert left([{"id": "c", "text": "дальше", "after": 1383}], said("x", "дальше", start=113)) == []


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_old_yes_in_a_shorter_feed_does_not_confirm_a_new_one():
    """Лента стала короче (журнал сменился), в ней старое «да»: новое, ещё не дошедшее, пропадало из очереди."""
    now = 1797473244000                                                                # 2026-12-17 02:07 UTC
    hist = [{"role": "user", "text": "да", "i": 3, "ts": "2026-12-16 10:00"}]          # за сутки до отправки
    p = {"id": "9", "text": "да", "after": 150, "born": now}
    assert left([p], hist) == ["9"]
    assert left([p], [*hist, {"role": "user", "text": "да", "i": 4, "ts": "2026-12-16 23:00"}]) == ["9"]
    assert left([p], [*hist, {"role": "user", "text": "да", "i": 4, "ts": "2026-12-19 00:00"}]) == []


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_waking_chat_has_not_sent_anything_yet():
    assert left([{"id": "w", "text": "да", "state": "waking"}], said("да")) == ["w"]


def test_every_pending_remembers_where_it_was_sent():
    made = re.findall(r"const p = \{[^}]*id: msgId\(\)[^}]*\}", CORE)
    assert len(made) == 4 and sum("after: lastNo(" in x for x in made) == 3         # и кнопка «Продолжить»
    assert 'p.after = lastNo(hist, histRev); p.state = "sending"' in CORE           # завершённый чат: лента загружена
    assert '"after"' in OUTBOX                                                       # переживает перезагрузку
    assert CORE.count("OB?.notSeen(") == 2 and "pending.filter((p) => !hist.some(" not in CORE
