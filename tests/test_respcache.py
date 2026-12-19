"""T165: общий кэш списков — один расчёт на все вкладки, действие стирает, ошибка в фоне ничего не ломает."""

import threading
import time

from gas_pult import respcache


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_fresh_stale_and_expired():
    clk, calls = Clock(), []
    c = respcache.Cache(fresh=1, stale=8, clock=clk)

    def comp():
        calls.append(clk.t)
        return {"n": len(calls)}
    assert c.get("k", comp) == {"n": 1}
    clk.t = 0.5
    assert c.get("k", comp) == {"n": 1} and len(calls) == 1                  # свежий
    clk.t = 3
    assert c.get("k", comp) == {"n": 1}                          # устарел — отдан готовый, считается в фоне
    for _ in range(200):
        if c._v["k"][1] == {"n": 2}:                             # фон закончил и положил результат
            break
        time.sleep(0.01)
    assert len(calls) == 2 and c.get("k", comp) == {"n": 2}
    clk.t = 20
    assert c.get("k", comp) == {"n": 3}                                       # слишком старый — считаем сразу


def test_one_calculation_for_simultaneous_requests():
    c, calls, gate = respcache.Cache(), [], threading.Event()

    def comp():
        calls.append(1)
        gate.wait(2)
        return "v"
    out = []
    ts = [threading.Thread(target=lambda: out.append(c.get("k", comp))) for _ in range(6)]
    [t.start() for t in ts]
    time.sleep(0.2)
    gate.set()
    [t.join() for t in ts]
    assert out == ["v"] * 6 and len(calls) == 1


def test_clear_drops_values_and_in_flight_result():
    c = respcache.Cache()
    assert c.get("k", lambda: 1) == 1
    c.clear()
    assert c.get("k", lambda: 2) == 2
    gate, done = threading.Event(), []

    def slow():
        gate.wait(2)
        return "старое"
    t = threading.Thread(target=lambda: done.append(c.get("z", slow)))
    t.start()
    time.sleep(0.1)
    c.clear()                                                                 # действие человека, пока считали
    gate.set()
    t.join()
    assert done == ["старое"] and c.get("z", lambda: "новое") == "новое"     # устаревший расчёт в кэш не лёг


def test_background_error_keeps_old_value():
    clk = Clock()
    c = respcache.Cache(fresh=1, stale=8, clock=clk)
    c.get("k", lambda: "ok")
    clk.t = 3

    def boom():
        raise RuntimeError("сбой")
    assert c.get("k", boom) == "ok"
    time.sleep(0.1)
    assert c.get("k", boom) == "ok"                                           # старый ответ жив


def test_changed_signature_recalculates_at_once():
    """Состав (окна, файлы данных) изменился — готовый ответ не годится, даже свежий."""
    clk, calls = Clock(), []
    c = respcache.Cache(fresh=1, stale=8, clock=clk)

    def comp():
        calls.append(1)
        return {"n": len(calls)}
    assert c.get("k", comp, sig=("@1",)) == {"n": 1}
    assert c.get("k", comp, sig=("@1",)) == {"n": 1} and len(calls) == 1      # тот же состав — из кэша
    assert c.get("k", comp, sig=("@1", "@7")) == {"n": 2}                     # новое окно — сразу заново
    assert c.get("k", comp, sig=("@1", "@7")) == {"n": 2} and len(calls) == 2
    clk.t = 0.5
    assert c.get("k", comp, sig=("@1",)) == {"n": 3}                          # окно закрыли — сразу заново
