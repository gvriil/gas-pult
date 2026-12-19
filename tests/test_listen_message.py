"""«Прослушать» играет то сообщение, у которого нажата (владелец 19.12, Г2): раньше номер из панели брался в журнале
как есть — а номера сдвигаются (надиктованное, пока Claude работал, встаёт в очередь), и озвучивалось чужое или
отвечало «сообщение не найдено». Теперь вместе с номером идёт начало текста: ответ — только ассистента и только свой."""

from types import SimpleNamespace

import pytest

from gas_pult import harness
from gas_pult.panel import voice as pv


def item(i, role, text):
    return {"i": i, "role": role, "text": text, "ts": 0}


JOURNAL = [item(0, "user", "сделай отчёт"), item(1, "assistant", "Первый ответ: отчёт готов, цифры такие-то"),
           item(2, "user", "а теперь пришли счёт, продиктовал голосом"),
           item(3, "assistant", "Второй ответ: счёт выставлен на 12 000"), item(4, "user", "спасибо, надиктовано")]


class Hist:
    def __init__(self, items):
        self.items = items

    def history(self, path, limit=30, before=None, home=None, sid=""):
        end = len(self.items) if before is None else min(before, len(self.items))
        start = max(0, end - limit)
        return self.items[start:end], start > 0

    def last_answer(self, path, home=None, sid=""):
        return "последний"


def message(monkeypatch, items, i, key=""):
    monkeypatch.setattr(harness, "of", lambda w: Hist(items))
    me = SimpleNamespace(pult=SimpleNamespace(home_of=lambda w: None))
    return pv.VoicePart.message(me, {"path": "/p", "sid": ""}, i, key)


def test_each_message_gets_its_own_voice(monkeypatch):
    assert message(monkeypatch, JOURNAL, 1, pv.lead(JOURNAL[1]["text"])).startswith("Первый ответ")
    assert message(monkeypatch, JOURNAL, 3, pv.lead(JOURNAL[3]["text"])).startswith("Второй ответ")


def test_shifted_numbers_still_find_the_right_message(monkeypatch):
    """Панель помнит «3», а в журнале ответ уже под номером 5 (в очередь встали два сообщения): играет свой ответ,
    а не то, что оказалось под номером 3, и не надиктованное."""
    shifted = [JOURNAL[0], JOURNAL[1], item(2, "user", "ещё одно надиктованное"), item(3, "user", "и ещё"),
               item(4, "user", "а теперь пришли счёт, продиктовал голосом"), item(5, "assistant", JOURNAL[3]["text"])]
    assert message(monkeypatch, shifted, 3, pv.lead(JOURNAL[3]["text"])) == JOURNAL[3]["text"]


def test_user_message_is_never_voiced_by_mistake(monkeypatch):
    with pytest.raises(ValueError, match="изменилось"):
        message(monkeypatch, JOURNAL, 3, pv.lead("а теперь пришли счёт, продиктовал голосом"))   # реплика человека


def test_missing_message_is_clear_error(monkeypatch):
    with pytest.raises(ValueError, match="обновите переписку"):
        message(monkeypatch, JOURNAL, 1, pv.lead("такого ответа нет"))


def test_old_panel_without_key_works_as_before(monkeypatch):
    assert message(monkeypatch, JOURNAL, 3).startswith("Второй ответ")
    with pytest.raises(ValueError, match="не найдено"):
        message(monkeypatch, JOURNAL, 99)
    assert message(monkeypatch, JOURNAL, None) == "последний"


def test_two_equal_starts_take_nearest():
    items = [item(1, "assistant", "Готово."), item(5, "assistant", "Готово.")]
    assert pv.pick_message(items, 4, "Готово.")["i"] == 5
    assert pv.pick_message(items, 2, "Готово.")["i"] == 1
    assert pv.lead("  много   пробелов\n и строк ") == "много пробелов и строк"


def test_panel_sends_fingerprint_and_row_is_compact():
    from pathlib import Path
    html = (Path(__file__).parent.parent / "src/gas_pult/web/index.html").read_text(encoding="utf-8")
    assert '"&k=" + encodeURIComponent(lead)' in html  # у каждого сообщения своя озвучка
    assert 'class="btn quiet sm" data-say="${m.i}"' in html  # роль «тихая малая» (#780)
    assert ".chat .acts { display: flex; gap: 4px; align-items: center; margin: 4px 0 0; flex-wrap: nowrap;" in html
