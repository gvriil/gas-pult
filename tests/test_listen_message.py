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
    assert 'Array.from(' in html                                    # ключ режется по знакам, не по половинкам эмодзи
    assert '"&t=" + encodeURIComponent(shown.trim()' in html        # нет в журнале — читаем текст с экрана
    assert 'class="btn quiet sm" data-say="${m.i}"' in html  # роль «тихая малая» (#780)
    assert ".chat .acts { display: flex; gap: 4px; align-items: center; margin: 4px 0 0; flex-wrap: nowrap;" in html


# ---------- 20.12: «это сообщение изменилось или его уже нет» у каждого шестого ответа ----------
REAL = "Окно ответило не письмом штабу, а работой. Оно слило три PR и выложило исправление в бой."


def test_key_that_ends_on_a_space_still_finds_the_message(monkeypatch):
    """Реальный случай с боя: 60-й знак начала — пробел. Панель шлёт ключ без хвостового пробела (59 знаков), а пульт
    считал отпечаток текста с ним (60) — ответ не находился."""
    assert REAL[:60].endswith(" ") and len(REAL[:60]) == 60
    items = [item(0, "user", "дай"), item(1, "assistant", REAL)]
    for key in (REAL[:60], REAL[:60].strip(), REAL[:30]):
        assert message(monkeypatch, items, 1, key) == REAL, key
    assert pv.lead(REAL) == REAL[:60].strip()
    assert pv.pick_message(items, 1, REAL[:60].strip())["i"] == 1


def test_key_cut_by_javascript_units_still_matches():
    """JavaScript режет по 16-битным единицам (эмодзи — две), Python — по знакам: ключ короче, начало то же."""
    text = "🔍 " + "Проверяю " * 10
    key = "".join(text[:60].encode("utf-16-le").decode("utf-16-le"))      # как в Python: 60 знаков
    short = text[:57]                                                      # как в JS: эмодзи занял два места
    items = [item(3, "assistant", text)]
    assert pv.pick_message(items, 3, key)["i"] == 3 and pv.pick_message(items, 3, short)["i"] == 3


def test_turn_with_several_text_blocks_is_one_message_with_all_of_it(tmp_path):
    """Ход Claude Code — несколько текстовых блоков между вызовами инструментов — это одно сообщение: и промежуточная
    фраза, и итог лежат в нём. Озвучка по началу первого блока читает весь ход, итог не теряется."""
    import json

    from gas_pult import transcripts

    def line(**e):
        return json.dumps(e, ensure_ascii=False)
    f = tmp_path / "s.jsonl"
    f.write_text("\n".join([
        line(type="user", uuid="u1", timestamp="2026-12-20T10:00:00Z",
             message={"role": "user", "content": "почему не идёт код?"}),
        line(type="assistant", uuid="a1", timestamp="2026-12-20T10:00:01Z", message={"role": "assistant", "content": [
            {"type": "text", "text": "Ищу, почему WhatsApp не выдаёт код: смотрю журнал."},
            {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}]}),
        line(type="user", uuid="u2", timestamp="2026-12-20T10:00:02Z", message={"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}),
        line(type="assistant", uuid="a2", timestamp="2026-12-20T10:00:03Z", message={"role": "assistant", "content": [
            {"type": "text", "text": "Нашёл, почему WhatsApp не выдаёт код: старая копия моста."}]}),
    ]) + "\n", encoding="utf-8")
    items, _ = transcripts.history("", limit=100, file=f)
    ai = [x for x in items if x["role"] == "assistant"]
    assert len(ai) == 1 and "Ищу, почему" in ai[0]["text"] and "Нашёл, почему" in ai[0]["text"]
    hit = pv.pick_message(items, ai[0]["i"], "Ищу, почему WhatsApp не выдаёт код: смотрю журнал.")
    assert hit and "Нашёл, почему WhatsApp" in hit["text"]


def test_not_found_message_reads_the_text_the_person_sees(monkeypatch):
    """Не нашлось в журнале — озвучиваем текст с экрана (панель шлёт его вторым запросом), а не отвечаем ошибкой."""
    monkeypatch.setattr(harness, "of", lambda w: Hist(JOURNAL))
    spoken = []
    me = SimpleNamespace(pult=SimpleNamespace(home_of=lambda w: None),
                         tts_text=lambda text, personal, cloud, **kw: spoken.append(text) or b"mp3")
    me.message = lambda *a: pv.VoicePart.message(me, *a)
    w = {"path": "/p", "sid": ""}
    with pytest.raises(ValueError, match="изменилось"):
        pv.VoicePart.tts(me, w, True, 3, key="такого начала нет")
    assert pv.VoicePart.tts(me, w, True, 3, key="такого начала нет", given="Текст, который виден на экране.") == b"mp3"
    assert spoken == ["Текст, который виден на экране."]
