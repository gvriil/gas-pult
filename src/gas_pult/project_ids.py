"""Предпросмотр отвязки ID проекта от папки (пакет В, §2; решение владельца 18.12: «делай после предпросмотра»).

Сегодня id проекта — хэш ``realpath`` его папки (``projects.pid_of``): проект без папки невозможен, а переезд папки
делает «новый проект». Этот модуль ТОЛЬКО ЧИТАЕТ копию данных пульта и отвечает на вопросы до любой миграции:

1. сколько проектов, у скольких нет папки на диске / есть дополнительные папки / ключ уже не равен хэшу папки,
   какие названия повторяются, какие папки у двух записей;
2. что ссылается на старый id: ``projects.json`` (ключи, порядок, закрепления, чаты), фокус-ссылки, задачи, чаты в
   ``conversations.sqlite3``, корзина чатов, очередь переносов; есть ли ссылки «в никуда»;
3. что изменится у каждого человека при двух вариантах — (А) ключи остаются, меняются только правила: новый проект
   получает случайный id и может быть без папки, у существующих перепривязка папки — отдельная операция; (Б) все
   id заменяются новыми, старые остаются псевдонимами. Для Б в памяти делается пробная замена всех ссылок и
   проверяется, что после обратного разрешения псевдонимов у каждого то же самое, что и до: «пропаданий 0».

Ничего не пишет: sqlite открывается ``mode=ro``, файлы — только на чтение. На живых данных отказывается работать, пока
не передан ``--allow-live`` (правило владельца: сначала копия). Запуск:

    python -m gas_pult.project_ids --data <копия папки данных> [--home <домашняя папка>] [--json] [--names]
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

from gas_pult import config, projects

# слева — граница или «P» (так в порядке чатов: «P<id>»)
LEAD = r"(?:(?<![0-9A-Za-z])|(?<=(?<![0-9A-Za-z])P))"
PID = re.compile(LEAD + r"(p[0-9a-f]{10})(?![0-9A-Za-z])")
NEW_PREFIX = "pr"


def live_dir() -> Path:
    return config.data_dir()


# ---------- чтение копии ----------
def _json(path: Path, default):
    with contextlib.suppress(OSError, ValueError):
        return json.loads(path.read_text(encoding="utf-8"))
    return default


class Snapshot:
    """Всё, что может ссылаться на id проекта, — как есть в копии (без записи)."""

    def __init__(self, data: Path, home: str):
        self.data, self.home = data, home
        self.projects = _json(data / "projects.json", {"projects": {}, "sessions": {}})
        self.docs: dict[str, dict] = {}                         # «хранилище» → документ (id записи → запись)
        db = data / "pult.sqlite3"
        if db.is_file():
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                for coll, key, js in con.execute("select collection, key, json from kv"):
                    with contextlib.suppress(ValueError):
                        self.docs.setdefault(coll, {})[key] = json.loads(js)
            finally:
                con.close()
        for name in ("focus.json", "focus_people.json", "focus_asks.json", "tasks.json", "people.json", "invites.json",
                     "prefs.json", "ui.json"):
            if name not in self.docs and (doc := _json(data / name, None)) is not None:
                self.docs[name] = doc if isinstance(doc, dict) else {str(i): x for i, x in enumerate(doc)}
        self.conv: list[tuple[str, str]] = []                   # (id чата, проект)
        cdb = data / "conversations.sqlite3"
        if cdb.is_file():
            con = sqlite3.connect(f"file:{cdb}?mode=ro", uri=True)
            try:
                self.conv = [(str(a), str(b)) for a, b in con.execute(
                    "select id, project from conversation where project is not null and project != ''")]
            finally:
                con.close()
        self.trash: dict[str, dict] = {}
        for m in sorted((data / "trash" / "chats").glob("*/meta.json")):
            if isinstance(rec := _json(m, None), dict):
                self.trash[m.parent.name] = rec
        self.moves = _json(data / "chat-moves.json", {})

    def ids(self) -> set[str]:
        return set(self.projects.get("projects") or {})

    def stores(self) -> dict[str, object]:
        """Все хранилища, где ищем ссылки (кроме самих записей проектов — они разбираются отдельно)."""
        out: dict[str, object] = {"projects.json (порядок, закрепления, чаты)": {
            k: v for k, v in self.projects.items() if k != "projects"}}
        for name in ("focus.json", "focus_people.json", "focus_asks.json", "tasks.json", "people.json", "invites.json",
                     "prefs.json", "ui.json"):
            if name in self.docs:
                note = {"focus.json": " (фокус-ссылки)", "focus_people.json": " (чаты людей по ссылкам)"}.get(name, "")
                out[name + note] = self.docs[name]
        out["корзина чатов (meta.json)"] = self.trash
        out["очередь переносов (chat-moves.json)"] = self.moves
        out["conversations.sqlite3 (чаты)"] = {c: {"project": p} for c, p in self.conv}
        return out


# ---------- обход ----------
# id чатов, ссылок, людей, времени — в шаблоне пути одним знаком
SKIP_KEY = re.compile(r"[0-9a-f]{8,}|[0-9a-f-]{8,64}|-?\d{4,}|[^\w.]\S*")


def walk(obj, path: str = ""):
    """Все id проектов в документе: (``key``/``value``, шаблон пути, id). Индексы и id чатов — ``[]`` и ``{id}``."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            hit = list(PID.finditer(ks))                          # и составные ключи вида «<id проекта>|<метка>»
            for m in hit:
                yield ("key", path + (".{pid}" if PID.fullmatch(ks) else ".{pid|…}"), m.group(1))
            sub = path + (".{pid}" if PID.fullmatch(ks) else ".{pid|…}" if hit else
                          ".{id}" if SKIP_KEY.fullmatch(ks) or re.search(r"\d", ks) else "." + ks)
            yield from walk(v, sub)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v, path + "[]")
    elif isinstance(obj, str):
        for m in PID.finditer(obj):
            yield ("value", path, m.group(1))


def refs(snap: Snapshot) -> list[dict]:
    ids = snap.ids()
    rows: dict[tuple[str, str], dict] = {}
    for store, doc in snap.stores().items():
        for kind, path, pid in walk(doc):
            r = rows.setdefault((store, f"{path} ({'ключ' if kind == 'key' else 'значение'})"),
                                {"store": store, "where": f"{path} ({'ключ' if kind == 'key' else 'значение'})",
                                 "n": 0, "projects": set(), "dangling": 0})
            r["n"] += 1
            r["projects"].add(pid)
            r["dangling"] += pid not in ids
    ordered = sorted(rows.values(), key=lambda r: (r["store"], r["where"]))
    return [{**r, "projects": len(r["projects"])} for r in ordered]


# ---------- проекты ----------
def project_facts(snap: Snapshot) -> dict:
    ps = snap.projects.get("projects") or {}
    real_of: dict[str, list[str]] = {}
    st = {"total": len(ps), "active": 0, "archived": 0, "deleted": 0, "kept_chats": 0, "no_folder": 0,
          "extra_folders": 0, "key_not_hash": 0, "folder_ok": 0}
    names: dict[str, list[str]] = {}
    for pid, p in ps.items():
        st["deleted"] += bool(p.get("deleted_at"))
        st["archived"] += bool(p.get("archived")) and not p.get("deleted_at")
        st["active"] += not p.get("archived") and not p.get("deleted_at")
        st["kept_chats"] += bool(p.get("kept_chats"))
        main = projects.untilde(p.get("path", ""), snap.home) if p.get("path") else ""
        ok = bool(main) and os.path.isdir(main)
        st["folder_ok"] += ok
        st["no_folder"] += not ok
        st["extra_folders"] += bool(p.get("paths"))
        real = os.path.realpath(main) if main else ""
        if projects.pid_of(real) != pid:
            st["key_not_hash"] += 1
        real_of.setdefault(real, []).append(pid)
        names.setdefault(" ".join(str(p.get("name", "")).lower().split()), []).append(pid)
    return {**st, "same_name": {n: v for n, v in names.items() if len(v) > 1},
            "same_folder": {r: v for r, v in real_of.items() if len(v) > 1 and r},
            "missing_folders": [pid for pid, p in ps.items() if not (p.get("path") and os.path.isdir(
                projects.untilde(p["path"], snap.home)))]}


# ---------- кто что видит ----------
def per_person(snap: Snapshot, alias: dict[str, str] | None = None) -> dict[str, dict]:
    """Проекты, до которых человек доходит по своим данным: владелец — все; люди из ``people`` — по созданным для них
    фокус-ссылкам (``by``); «по ссылке: метка» — чаты людей, зашедших по фокус-ссылке (``focus_people``: «<id>|метка»).
    ``alias`` — псевдонимы «новый id → старый»: после замены id наборы сравниваются в старых id."""
    def back(x):
        return (alias or {}).get(x, x)

    people = {str(k): v for k, v in (snap.docs.get("people.json") or {}).items() if isinstance(v, dict)}
    out = {"owner": {"role": "owner", "projects": {back(x) for x in snap.ids()}}}
    out.update({uid: {"role": rec.get("role", "?"), "projects": set()} for uid, rec in people.items()})
    for rec in (snap.docs.get("focus.json") or {}).values():
        if isinstance(rec, dict) and rec.get("proj") and str(rec.get("by")) in people:
            out[str(rec["by"])]["projects"].add(back(rec["proj"]))
    for key in snap.docs.get("focus_people.json") or {}:
        pid, _, label = str(key).partition("|")
        if PID.fullmatch(pid) or re.fullmatch(NEW_PREFIX + r"[0-9a-f]{12}", pid):
            out.setdefault("по ссылке: " + label, {"role": "focus", "projects": set()})["projects"].add(back(pid))
    return out


# ---------- пробная замена (вариант Б), только в памяти ----------
def new_id(old: str) -> str:
    return NEW_PREFIX + hashlib.sha1(("project-uid:" + old).encode()).hexdigest()[:12]      # в бою — случайный


def rewrite(obj, mapping: dict[str, str]):
    """Заменить id проектов (значения, ключи и составные ключи «<id>|метка») по ``mapping`` — копия, не на месте."""
    if not mapping:
        return copy.deepcopy(obj)
    rx = re.compile(LEAD + "(" + "|".join(sorted(map(re.escape, mapping), key=len, reverse=True)) + r")(?![0-9A-Za-z])")
    def sub(t):
        return rx.sub(lambda m: mapping[m.group(1)], t)

    def go(o):
        if isinstance(o, dict):
            return {(sub(k) if isinstance(k, str) else k): go(v) for k, v in o.items()}
        if isinstance(o, list):
            return [go(v) for v in o]
        return sub(o) if isinstance(o, str) else o
    return go(obj)


def simulate(snap: Snapshot) -> dict:
    ids = sorted(snap.ids())
    mapping = {old: new_id(old) for old in ids}
    alias = {v: k for k, v in mapping.items()}
    if len(alias) != len(mapping):
        return {"error": "коллизия новых id"}
    stores = snap.stores()
    after = {k: rewrite(v, mapping) for k, v in stores.items()}
    left = sum(1 for v in after.values() for _, _, pid in walk(v) if pid in mapping)     # старый id остался
    n_old = sum(1 for v in stores.values() for _ in walk(v))
    n_new = sum(1 for v in after.values() for _ in walk(v))
    # те же документы после обратного разрешения псевдонимов — побайтно равны исходным
    restored = {k: rewrite(v, alias) for k, v in after.items()}
    def dump(x):
        return json.dumps(x, sort_keys=True, default=str)
    same = all(dump(restored[k]) == dump(stores[k]) for k in stores)
    # у каждого человека набор проектов до и после (с разрешением псевдонимов) — одинаковый
    fake = Snapshot.__new__(Snapshot)
    fake.__dict__.update(snap.__dict__)
    before = per_person(snap)
    fake.docs = {**snap.docs}
    for n in ("focus.json", "focus_people.json"):
        fake.docs[n] = rewrite(snap.docs.get(n) or {}, mapping)
    renamed = {mapping[k]: v for k, v in (snap.projects.get("projects") or {}).items()}
    fake.projects = {**snap.projects, "projects": renamed}
    after_p = per_person(fake, alias)
    diff = {uid: {"lost": sorted(before[uid]["projects"] - after_p.get(uid, {"projects": set()})["projects"]),
                  "new": sorted(after_p.get(uid, {"projects": set()})["projects"] - before[uid]["projects"])}
            for uid in before}
    return {"mapping_size": len(mapping), "refs_before": n_old, "refs_after": n_new, "old_left": left,
            "roundtrip_identical": same, "lost_total": sum(len(d["lost"]) for d in diff.values()),
            "appeared_total": sum(len(d["new"]) for d in diff.values()), "per_person": diff}


def report(snap: Snapshot) -> dict:
    facts, rr = project_facts(snap), refs(snap)
    total = sum(r["n"] for r in rr)
    sim = simulate(snap)
    pp = per_person(snap)
    return {"data": str(snap.data), "facts": facts, "references": rr, "references_total": total,
            "dangling_total": sum(r["dangling"] for r in rr),
            "variant_a": {"keys_rewritten": 0, "references_rewritten": 0, "lost_per_person": 0},
            "variant_b": sim,
            "people": {uid: {"role": v["role"], "projects": len(v["projects"])} for uid, v in pp.items()}}


def render(rep: dict, names: bool = False) -> str:
    f, L = rep["facts"], []
    L.append(f"Предпросмотр отвязки ID проекта от папки — копия: {rep['data']}")
    L.append("")
    L.append(f"ПРОЕКТЫ: всего {f['total']} (активных {f['active']}, в архиве {f['archived']}, "
             f"в корзине {f['deleted']}; «чаты оставить» — {f['kept_chats']})")
    L.append(f"  папка на диске есть: {f['folder_ok']}; нет папки: {f['no_folder']}; с дополнительными папками: "
             f"{f['extra_folders']}; ключ ≠ хэш папки: {f['key_not_hash']}")
    n_same = sum(len(v) for v in f["same_name"].values())
    L.append(f"  одинаковые названия: {len(f['same_name'])} групп, проектов в них {n_same}; "
             f"одна папка у двух записей: {len(f['same_folder'])} групп")
    if names:
        for n, v in f["same_name"].items():
            L.append(f"    «{n}»: {len(v)}")
    L.append("")
    L.append("ЧТО ССЫЛАЕТСЯ НА СТАРЫЙ ID (хранилище · где · ссылок · разных проектов · ссылок в никуда):")
    for r in rep["references"]:
        L.append(f"  {r['store']} · {r['where']} · {r['n']} · {r['projects']} · {r['dangling']}")
    L.append(f"  Итого ссылок: {rep['references_total']}; в никуда (id нет в projects.json): {rep['dangling_total']}")
    L.append("")
    L.append("ВАРИАНТ А (рекомендуемый): ключи не меняются. Старые id остаются id навсегда; новый проект получает "
             "случайный id и может быть без папки; «Привязать к другой папке» — отдельная операция.")
    L.append("  Перезаписано ключей: 0, ссылок: 0. У каждого человека изменений: 0.")
    b = rep["variant_b"]
    L.append("")
    L.append("ВАРИАНТ Б: все id заменяются новыми, старые — псевдонимы (пробная замена в памяти):")
    L.append(f"  проектов к замене {b['mapping_size']}, ссылок до {b['refs_before']} / после {b['refs_after']}, "
             f"старых id осталось в ссылках: {b['old_left']}")
    L.append(f"  после обратной замены псевдонимов все документы побайтно равны исходным: "
             f"{'да' if b['roundtrip_identical'] else 'НЕТ'}")
    L.append(f"  у людей пропало: {b['lost_total']}, появилось лишнего: {b['appeared_total']}")
    L.append("")
    L.append("ЛЮДИ (роль · проектов с их ссылками; у владельца — все):")
    for uid, v in rep["people"].items():
        who = uid if uid == "owner" or not uid.lstrip("-").isdigit() else uid[:4] + "…"
        L.append(f"  {who} · {v['role']} · {v['projects']}")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Предпросмотр отвязки ID проекта от папки (только чтение, копия данных)")
    ap.add_argument("--data", required=True, help="копия папки данных пульта")
    ap.add_argument("--home", default=str(Path.home()), help="домашняя папка, с которой раскрывается «~» в путях")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--names", action="store_true", help="показать повторяющиеся названия")
    ap.add_argument("--allow-live", action="store_true", help="читать живую папку данных (по умолчанию — отказ)")
    a = ap.parse_args(argv)
    data = Path(a.data).resolve()
    if not data.is_dir():
        print("нет такой папки:", data, file=sys.stderr)
        return 2
    if data == live_dir().resolve() and not a.allow_live:
        print("это живая папка данных пульта. Сделайте копию и запускайте на ней (или --allow-live: только чтение).",
              file=sys.stderr)
        return 3
    rep = report(Snapshot(data, a.home))
    print(json.dumps(rep, ensure_ascii=False, indent=1, default=lambda x: sorted(x) if isinstance(x, set) else str(x))
          if a.json else render(rep, a.names))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
