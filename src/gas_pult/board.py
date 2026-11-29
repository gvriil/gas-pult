"""Экран «Штаб» (поручение владельца 29.11; основа — obeya и недельный обзор): одна страница руководителя.

Новых хранилищ нет — только чтение существующих источников:

- доска штаба (``config.board`` — markdown-файл, который ведёт штаб): раздел 1 — три приоритета недели, раздел 2 —
  карта исследований (тема, документ, главный вывод), раздел 6 — «Входящие»; таблицы разбираются как есть;
- задачи пульта (``tasks.json``): решения (kind=decision), партнёры и сделки — по полю ``with`` («с кем»),
  «что зависло» — без движения больше 3 дней (поле ``updated``; у старых задач его нет — тогда по дате создания,
  с пометкой) и обязательства человеку без срока;
- поручения штаба (``tracks.json``, только чтение): партнёры — по «кому» (без внутренних адресатов), зависшие.

Пульт сюда ничего не пишет. Только стандартная библиотека.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from gas_pult.deadlines import _cells, _plain

STALE_DAYS = 3
URL = re.compile(r"https?://[^\s|)>\],;]+(?<![.:])")             # без запятой и точки в конце
# адресаты поручений, которые не партнёры: сам владелец, штаб, окна и ночные циклы пульта
INSIDE = re.compile(r"владел|штаб|окно|ночн|gas-pult|агент|harness|\bсам\b", re.I)
OPEN_TASK = ("todo", "doing", "waiting")
CARD = ("why", "if_yes", "if_no", "if_later", "recommend", "risk", "undo", "evidence", "wait", "clarify")
TOP = 5                                          # решений на экране — сразу видно блок быстрых


def decision_order(t: dict) -> tuple:
    """Сначала полные карточки решения (0012: зачем, что при «Да», рекомендация…) по порядку заведения, карточки «нужно
    уточнение» — после них, старые решения без карточки — в конце; внутри группы «срочно» — выше, затем по дате."""
    card = any(t.get(k) for k in CARD)
    return (not card, bool(t.get("clarify")), t.get("urgent") is not True, t.get("created") or 0)


def sections(text: str) -> dict[int, dict]:
    """``## N. Заголовок`` → {N: {"title", "rows": [{колонка: ячейка}], "text": [строки вне таблиц]}}."""
    out: dict[int, dict] = {}
    cur, head = None, None
    for line in text.splitlines():
        m = re.match(r"^##\s+(\d+)\.\s*(.+)$", line)
        if m:
            cur = out.setdefault(int(m.group(1)), {"title": _plain(m.group(2)), "rows": [], "text": []})
            head = None
            continue
        if cur is None:
            continue
        if not line.strip().startswith("|"):
            head = None
            if line.strip():
                cur["text"].append(line.strip())
            continue
        cells = _cells(line)
        if head is None:
            head = cells
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        cur["rows"].append(dict(zip(head, cells, strict=False)))
    return out


def _col(row: dict, *names: str) -> str:
    """Ячейка по первому подходящему началу названия колонки («Ближайший шаг» → «Ближайший»)."""
    for n in names:
        for k, v in row.items():
            if k.lower().startswith(n.lower()):
                return v
    return ""


def _doc(cell: str) -> dict:
    """«`Папка/документ` — https://…» → подпись, первый адрес и остальные (``more``); адреса нет — только путь."""
    urls = URL.findall(cell)                          # в одной ячейке может быть несколько документов
    label = _plain(URL.sub("", cell)).strip(" —–-,;")
    return {"doc": label, "url": urls[0] if urls else "", "more": urls[1:]}


def from_file(path: str) -> dict:
    """Доска штаба: приоритеты, исследования, входящие. Файла нет — ``src: False`` (экран так и скажет)."""
    if not path:
        return {"src": False, "why": "доска не настроена (board в настройках)"}
    f = Path(path).expanduser()
    try:
        text, at = f.read_text(encoding="utf-8"), f.stat().st_mtime
    except OSError:
        return {"src": False, "why": "файл доски не найден"}
    s = sections(text)
    one, two, six = s.get(1, {}), s.get(2, {}), s.get(6, {})
    return {
        "src": True, "at": at, "name": f.name,
        "priorities": [{"n": _plain(_col(r, "№")), "title": _plain(_col(r, "Приоритет")),
                        "why": _plain(_col(r, "Почему")), "next": _plain(_col(r, "Ближайший", "Шаг"))}
                       for r in one.get("rows", [])],
        "pause": next((_plain(x) for x in one.get("text", []) if x.lower().startswith("остальное")), ""),
        "research": [{"topic": _plain(_col(r, "Тема")), **_doc(_col(r, "Документ")),
                      "found": _plain(_col(r, "Главный", "Вывод"))} for r in two.get("rows", [])],
        "inbox": [{"n": _plain(_col(r, "№")), "said": _plain(_col(r, "Что")), "where": _plain(_col(r, "Куда")),
                   "state": _plain(_col(r, "Статус"))} for r in six.get("rows", [])],
    }


def partners_of(to: str) -> list[str]:
    """«владелец + Наташа (Telegram)» → ["Наташа"]: внешние люди из «кому» поручения."""
    out = []
    for part in re.split(r"[+;,→]", to or ""):
        name = re.sub(r"\(.*?\)", "", part).strip()
        if name and not INSIDE.search(part):
            out.append(name)
    return out


def _date(ts: float) -> str:
    return time.strftime("%d.%m", time.localtime(ts)) if ts else ""


def build(cfg_board: str, tasks: list[dict], tracks: list[dict], now: float | None = None) -> dict:
    now = time.time() if now is None else now
    live = [t for t in tasks if t.get("status") in OPEN_TASK]
    dec = [t for t in live if t.get("kind") == "decision"]
    partners, stale = [], []
    for t in live:
        if t.get("with"):
            partners.append({"who": t["with"], "what": t.get("title", ""), "next": t.get("next", ""),
                             "due": t.get("due", ""), "src": "task", "id": t["id"], "chat": t.get("chat_now", "")})
        upd = t.get("updated") or t.get("created") or 0
        if t.get("kind") != "decision" and upd and now - upd > STALE_DAYS * 86400:
            stale.append({"what": t.get("title", ""), "src": "task", "id": t["id"], "chat": t.get("chat_now", ""),
                          "days": int((now - upd) // 86400), "by_created": not t.get("updated")})
        elif (t.get("with") or t.get("to")) and not t.get("due"):
            stale.append({"what": t.get("title", ""), "src": "task", "id": t["id"], "chat": t.get("chat_now", ""),
                          "days": 0, "no_due": True})
    for r in tracks:
        if not r.get("open"):
            continue
        for who in partners_of(r.get("to", "")):
            partners.append({"who": who, "what": r.get("what", ""), "next": r.get("last") or r.get("state", ""),
                             "due": "", "src": "track", "id": r["id"], "state": r.get("state", "")})
        if r.get("stale") and r.get("age_h", 0) > STALE_DAYS * 24:
            stale.append({"what": r.get("what", ""), "src": "track", "id": r["id"],
                          "days": int(r["age_h"] // 24), "state": r.get("state", "")})
    partners.sort(key=lambda p: (p["who"].lower(), not p["due"], p["due"]))
    stale.sort(key=lambda x: -x["days"])
    return {**from_file(cfg_board),
            "decisions": {"n": len(dec), "top": [{"id": t["id"], "title": t.get("title", "")}
                                                 for t in sorted(dec, key=decision_order)[:TOP]]},
            "partners": partners, "stale": stale[:20], "stale_n": len(stale),
            "updated_since": _date(min((t["updated"] for t in tasks if t.get("updated")), default=0))}
