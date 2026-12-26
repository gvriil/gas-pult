"""Статусы задач — одни слова везде (T578): новая · в работе · ждёт вас · готово."""
from pathlib import Path

from gas_pult import taskcore, tasks

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js").joinpath


def test_one_vocabulary():
    assert tasks.STATUS_TITLES == {"todo": "новая", "doing": "в работе", "waiting": "ждёт вас", "done": "готово"}
    for k, v in (("new", "новая"), ("doing", "в работе"), ("waiting", "ждёт вас"), ("done", "готово")):
        assert taskcore.STATUS_TITLES[k] == v
    assert 'todo: tr("новая"' in JS("tasks.js").read_text(encoding="utf-8")
    waiting = 'waiting: tr("ждёт вас", "waiting for you"), done: tr("готово", "done")'
    assert waiting in JS("decision.js").read_text(encoding="utf-8")
