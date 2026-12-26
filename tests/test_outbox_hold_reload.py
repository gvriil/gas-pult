"""Очередь «ждёт конца хода» переживает обновление страницы (T424): после перезагрузки снова ждёт, а не уходит сразу."""
from pathlib import Path

JS = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/outbox.js").read_text(encoding="utf-8")


def test_held_message_is_resumed_not_lost():
    assert 'const held = old.filter((p) => p.state === "hold" && p.w)' in JS
    assert '["sending", "waking", "unsure"].includes(p.state)' in JS          # hold больше не превращается в «lost»
    assert "held.forEach((p) =>" in JS and "holdSend(p, () => false)" in JS
