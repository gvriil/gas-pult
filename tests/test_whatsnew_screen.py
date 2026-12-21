"""Экран «Обновления» (владелец 19.12: «все обновления доступны для просмотра — что обновлено, когда»).
GET /api/whatsnew — все записи «Что нового» (whatsnew.json и фрагменты whatsnew.d/), новее выше, постранично; публичный
текст — всем ролям и гостю по фокус-ссылке; без входа — 401. День группы и отметка «новое» — js/whatsnew.js (проверяем
в node, если он есть)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from test_focus import FX, call, open_link, owner, server  # noqa: F401

from gas_pult import webauth

JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/whatsnew.js"


def get(s, tok="", path="/api/whatsnew", headers=None):
    return call(s["base"], path, None, tok, headers)


def test_every_role_and_guest_read_it_anonymous_cannot(server):  # noqa: F811
    s = server
    for uid, role in ((7, "member"), (8, "viewer"), (9, "admin")):
        s["p"].people.add(uid, role, f"u{uid}")
    for tok in (owner(s), *(f"{webauth.COOKIE}={s['p'].auth.issue(u)}" for u in (7, 8, 9))):
        code, d, _ = get(s, tok)
        assert code == 200 and d["items"] and d["total"] >= len(d["items"]), d
    _, _, fcookie = open_link(s)
    code, d, _ = get(s, fcookie, headers=FX)                                  # гость по фокус-ссылке
    assert code == 200 and d["items"], d
    assert get(s)[0] == 401                                                   # без входа — нет


def test_paging_order_dates_and_no_extra_fields(server):  # noqa: F811
    s = server
    code, first, _ = get(s, owner(s), "/api/whatsnew?offset=0&limit=3")
    assert code == 200 and len(first["items"]) == 3 and first["next"] == 3
    code, second, _ = get(s, owner(s), "/api/whatsnew?offset=3&limit=3")
    assert second["items"][0]["id"] != first["items"][0]["id"] and second["total"] == first["total"]
    ids = [x["id"] for x in first["items"]]
    meta_first = call(s["base"], "/api/meta", None, owner(s))[1]["whatsnew"][0]["id"]
    assert ids[0] == meta_first                                               # первая запись — та же, что в /api/meta
    for x in first["items"]:
        # только публичный текст (version — подпись версии, не данные людей)
        assert {"id", "title", "date", "items"} <= set(x) <= {"id", "title", "date", "items", "version"}
        assert x["date"] == "" or (len(x["date"]) == 10 and x["id"].startswith(x["date"]))
    n = 0
    while True:                                                               # дошли до конца страницами по 50
        _, d, _ = get(s, owner(s), f"/api/whatsnew?offset={n}&limit=50")
        n += len(d["items"])
        if d["next"] is None:
            break
    assert n == first["total"]
    assert get(s, owner(s), "/api/whatsnew?offset=abc")[0] == 400
    code, big, _ = get(s, owner(s), "/api/whatsnew?limit=9999")
    assert code == 200 and len(big["items"]) <= 50                            # потолок страницы


NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="нужен node")
def test_day_labels_and_new_marks_in_js():
    code = f"""
globalThis.document = {{ head: {{ insertAdjacentHTML() {{}} }} }};
const m = await import({json.dumps(JS.as_uri())});
const now = new Date(2026, 11, 19, 12);
const out = {{
  today: m.dayLabel("2026-12-19", now), yesterday: m.dayLabel("2026-12-18", now),
  same_year: m.dayLabel("2026-12-17", now),
  other_year: m.dayLabel("2025-11-14", now), none: m.dayLabel("", now),
  groups: m.group([{{id: "a", date: "2026-12-19"}}, {{id: "b", date: "2026-12-19"}}, {{id: "c", date: "2026-12-18"}},
                  {{id: "d", date: ""}}], "c", now)
    .map((g) => [g.label, g.rows.map((r) => r.id + (r.isNew ? "*" : ""))]),
  first_visit: m.group([{{id: "a", date: "2026-12-19"}}], "", now)[0].rows[0].isNew,
  unknown_prev: m.group([{{id: "a", date: "2026-12-19"}}], "zzz", now)[0].rows[0].isNew,
}};
console.log(JSON.stringify(out));
"""
    r = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert (out["today"], out["yesterday"], out["same_year"], out["other_year"], out["none"]) == (
        "Сегодня", "Вчера", "17 декабря", "14 ноября 2025", "")
    assert out["groups"] == [["Сегодня", ["a*", "b*"]], ["Вчера", ["c"]], ["", ["d"]]]    # «новое» — выше виденной
    assert out["first_visit"] is False and out["unknown_prev"] is False                  # первый заход — не всё «новое»
