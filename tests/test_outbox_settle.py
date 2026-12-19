"""Служба перезапустилась (выкладка раз в 2 минуты), пока следила за доставкой: сообщение уже в разговоре агента, а в
очереди оно оставалось «в очереди…» навсегда (стенд 19.12, окно Gemini). Лента сама закрывает такие записи."""
import time
from types import SimpleNamespace

from gas_pult import outbox
from gas_pult.panel.sessions import SessionsPart
from gas_pult.panel.talks import TalksPart


class P(TalksPart, SessionsPart):
    pass


def part(tmp_path):
    p = P.__new__(P)
    p.cfg = SimpleNamespace(data=tmp_path)
    return p


def test_message_found_in_the_conversation_is_confirmed(tmp_path):
    p = part(tmp_path)
    t0 = time.time() - 60
    outbox.accept(tmp_path, "m1", "Ответь одним словом: два.", wid="@1", clock=lambda: t0)
    items = [{"role": "user", "text": "Ответь одним словом: два.", "i": 0},
             {"role": "assistant", "text": "два", "i": 1}]
    assert p.on_the_way({"id": "@1", "sid": ""}, items) == []                  # в разговоре есть — «в очереди» нет
    assert outbox.get(tmp_path, "m1")["status"] == "confirmed"


def test_fresh_message_is_left_to_the_delivery_watcher(tmp_path):
    p = part(tmp_path)
    outbox.accept(tmp_path, "m2", "привет всем", wid="@1")
    items = [{"role": "user", "text": "привет всем", "i": 0}]
    p.on_the_way({"id": "@1", "sid": ""}, items)
    assert outbox.get(tmp_path, "m2")["status"] == "accepted"                   # проверка доставки ещё идёт сама
    p2 = part(tmp_path)
    outbox.accept(tmp_path, "m3", "ещё не пришло", wid="@2", clock=lambda: time.time() - 60)
    assert p2.on_the_way({"id": "@2", "sid": ""}, [])[0]["queued"] == "wait"    # в разговоре нет — по-прежнему ждёт
    assert outbox.get(tmp_path, "m3")["status"] == "accepted"
