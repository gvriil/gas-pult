"""Кто делает задачу и что уже сделано: исполнитель, попытки, контрольная точка, критерии, доказательство (P0 16.12).

Задача одна для веба, Mini App, бота, ``gas-pult task`` и ``/api/v1``: хранилище и замок общие (``tasks.py``). Поэтому
её можно передать — от Claude к Codex, от одной модели другой, от агента человеку — и не делать сделанное снова:

- взял (``take``) — задача закреплена за чатом; второй исполнитель получает отказ с именем первого, а не вторую копию
  работы. Чат сменил модель — исполнитель тот же: закрепление за номером чата, а не за окном или поставщиком;
- отметил (``point``) — контрольная точка: что сделано, что дальше, какие файлы. Её получает следующий;
- закончил (``finish``) — есть критерии приёмки, значит, нужно доказательство; слова «готово» мало;
- оставил (``drop``) или замолчал на ``STALE`` — задачу может взять другой; попытка остаётся в истории.

Поля задачи: ``accept`` — «готово, когда…»; ``point`` — ``{text, who, at}``; ``files`` — артефакты (пути, ссылки);
``proof`` — чем подтверждён результат; ``tries`` — попытки ``{who, chat, at, seen, end, end_at, note}``.
"""

from __future__ import annotations

import time

STALE = 6 * 3600                # с: исполнитель молчит — задачу можно взять без спроса
MAX_TRIES, MAX_FILES = 20, 20
ENDS = {"done": "выполнил", "handed": "передал", "dropped": "оставил"}
ACTS = ("take", "point", "finish", "drop")


def _line(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


def hhmm(ts: float) -> str:
    return time.strftime("%d.%m %H:%M", time.localtime(ts)) if ts else "—"


def doing(t: dict) -> dict | None:
    """Кто делает задачу сейчас — открытая попытка."""
    last = (t.get("tries") or [None])[-1]
    return last if last and not last.get("end") else None


def same(run: dict, me: dict) -> bool:
    """Тот же исполнитель: тот же чат (какая бы модель его ни вела); без чата — то же имя."""
    return run["chat"] == me["chat"] if run.get("chat") or me.get("chat") else run.get("who") == me.get("who")


def _close(run: dict, end: str, now: float, note: str = ""):
    run.update(end=end, end_at=now, **({"note": _line(note, 300)} if note else {}))


def _mine(t: dict, me: dict, now: float, force: bool) -> dict:
    """Открытая попытка исполнителя ``me``; нет — начинаем. Делает другой — отказ с его именем."""
    run = doing(t)
    if run and same(run, me):
        if run["who"] != me["who"]:                      # в чате сменилась модель — видно, кто был
            run["was"], run["who"] = [*run.get("was", []), run["who"]][-5:], me["who"]
        run["seen"] = now
        return run
    if t.get("status") == "done":
        raise ValueError("задача уже выполнена" + (f": {t['proof']}" if t.get("proof") else "")
                         + ". Вернуть в работу — gas-pult task undo")
    if not force and (t.get("status") == "waiting" or t.get("kind") == "decision"):
        raise ValueError("задача ждёт решения человека — агент её не берёт")
    if run and not force and now - run["seen"] < STALE:
        raise ValueError(f"эту задачу уже делает {run['who']}: взял {hhmm(run['at'])}, последняя отметка "
                         f"{hhmm(run['seen'])}. Сначала прочитайте, что сделано (gas-pult task show), и договоритесь; "
                         "забрать — ключ --force")
    if run:
        _close(run, "handed", now, f"забрал {me['who']}")
    run = {"who": _line(me["who"], 80) or "агент", "chat": str(me.get("chat") or "")[:64], "at": now, "seen": now}
    t["tries"], t["status"] = [*(t.get("tries") or []), run][-MAX_TRIES:], "doing"
    return run


def act(t: dict, what: str, me: dict, now: float, *, text: str = "", proof: str = "", files=(), force=False) -> dict:
    """Действие исполнителя над задачей (под замком ``Tasks``): меняет и возвращает её."""
    if what not in ACTS:
        raise ValueError("действие: " + ", ".join(ACTS))
    if what == "finish" and t.get("accept") and not (proof or t.get("proof")):
        raise ValueError(f"чем подтверждён результат? Укажите --proof. Готово, когда: {t['accept']}")
    if what == "point" and not str(text or "").strip():
        raise ValueError("что сделано и что дальше — одной-двумя фразами")
    run = _mine(t, me, now, force)
    if files:
        have = [*(t.get("files") or []), *(_line(x, 500) for x in files if str(x or "").strip())]
        t["files"] = list(dict.fromkeys(have))[-MAX_FILES:]
    if what == "point":
        t["point"] = {"text": str(text).strip()[:1000], "who": run["who"], "at": now}
    elif what == "finish":
        _close(run, "done", now, text)
        t.update(status="done", done_at=now, **({"proof": str(proof).strip()[:1000]} if proof else {}))
    elif what == "drop":
        _close(run, "dropped", now, text)
        t["status"] = "todo"
    return t


def settle(t: dict, was: str, now: float):
    """Статус сменил человек (панель, бот): выполнил или вернул в работу — попытки и доказательство под стать."""
    if t["status"] == "done" and was != "done" and (run := doing(t)):
        _close(run, "done", now, "отметил человек")
    elif was == "done" and t["status"] != "done" and t.get("proof"):
        t["point"] = {"text": f"Вернули в работу. Прежний результат: {t.pop('proof')}"[:1000], "who": "человек",
                      "at": now}


def brief(t: dict) -> str:
    """Задача для исполнителя: всё, чтобы продолжить, а не начать заново."""
    out = [f"Задача {t['id']}: {t['title']}"]
    out += [f"{k}: {t[f]}" for k, f in (("Дальше", "next"), ("Готово, когда", "accept"), ("Срок", "due"),
                                        ("Источник", "link")) if t.get(f)]
    if p := t.get("point"):
        out.append(f"Уже сделано ({hhmm(p['at'])}, {p['who']}): {p['text']}")
    if t.get("files"):
        out.append("Файлы и ссылки:\n" + "\n".join(f"- {x}" for x in t["files"]))
    if runs := t.get("tries"):
        out.append("Попытки:\n" + "\n".join(_run(r) for r in runs))
    if t.get("proof"):
        out.append(f"Подтверждено: {t['proof']}")
    if t.get("status") != "done":
        i = t["id"]
        out.append("Сделанное не повторяй. Итог внешнего действия (письмо, платёж, выкладка) неизвестен — сначала "
                   f'проверь.\nОтмечай по ходу: gas-pult task point {i} "что сделано и что дальше" [--file путь]. '
                   f'Закончил: gas-pult task done {i} --proof "чем подтверждено". Не получилось: gas-pult task drop '
                   f'{i} "почему".')
    return "\n".join(out)


def _run(r: dict) -> str:
    end = f"{ENDS[r['end']]} {hhmm(r['end_at'])}" if r.get("end") else "делает сейчас"
    return f"- {r['who']}, {hhmm(r['at'])} — {end}" + (f" ({r['note']})" if r.get("note") else "")
