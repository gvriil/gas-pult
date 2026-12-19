"""«Инструкции» пространства и его проектов доходят до файлов агента внутри пространства (реальный tmux)."""

import base64
import urllib.parse

from test_tenant_testers import MEMBER, OWNER, TESTER, call, world  # noqa: F401

from gas_pult import instructions as ins


def _new(w, name):
    code, d = call(w, "/api/new", {"i": 0, "name": name})
    assert code == 200, d
    return w["root"] / "demo" / "home" / "projects" / name


def _file(w, level, key, name, text, who=TESTER):
    return call(w, "/api/instr/file", {"level": level, "id": key, "name": name,
                                       "data": base64.b64encode(text.encode()).decode()}, who)


def test_space_and_project_levels_reach_agent_files(world):  # noqa: F811
    w, root = world, world["root"]
    path = _new(w, "Кафе")
    home = root / "demo" / "home"
    pid = "s:demo:Кафе"
    (path / "CLAUDE.md").write_text("Мы печём булочки.\n")                 # описание проекта — рукой человека
    # пространство: описание и файл
    code, d = call(w, "/api/instr/text", {"level": "space", "id": "demo", "text": "Отвечай на «вы»."})
    assert code == 200 and d["text"] == "Отвечай на «вы»."
    assert _file(w, "space", "demo", "tone.md", "Без жаргона.")[0] == 200
    # проект пространства: файл
    code, d = _file(w, "project", pid, "menu.md", "Круассан — 180 ₽")
    assert code == 200 and "Кафе" in d["applied"], d
    top = (home / "CLAUDE.md").read_text()
    assert "Отвечай на «вы»." in top and "Без жаргона." in top and ins.BEGIN in top
    own = (path / "CLAUDE.md").read_text()
    assert "Мы печём булочки." in own and "Круассан — 180 ₽" in own
    assert "Отвечай на «вы»." not in own                                    # пространство — в home
    gem = (path / "GEMINI.md").read_text()                                  # Antigravity: всё сразу
    for s in ("Отвечай на «вы».", "Без жаргона.", "Круассан — 180 ₽", "Мы печём булочки."):
        assert s in gem
    # изменение описания человека не теряется при повторной доставке, блок не копится
    assert call(w, "/api/instr/text", {"level": "space", "id": "demo", "text": "Коротко."})[0] == 200
    assert (home / "CLAUDE.md").read_text().count(ins.BEGIN) == 1
    assert "Отвечай на «вы»." not in (path / "GEMINI.md").read_text()
    assert "Мы печём булочки." in (path / "CLAUDE.md").read_text()
    # убрали всё — блоки исчезают, рукописное остаётся; пустому GEMINI.md не место
    for lv, key in (("space", "demo"), ("project", pid)):
        for f in call(w, f"/api/instr?level={lv}&id={urllib.parse.quote(key, safe='')}")[1]["files"]:
            assert call(w, "/api/instr/file/remove", {"level": lv, "id": key, "file": f["id"]})[0] == 200
    assert call(w, "/api/instr/text", {"level": "space", "id": "demo", "text": ""})[0] == 200
    assert ins.BEGIN not in (path / "CLAUDE.md").read_text()
    assert (path / "CLAUDE.md").read_text().strip() == "Мы печём булочки."
    gem = (path / "GEMINI.md").read_text()                                  # Antigravity видит описание
    assert "Мы печём булочки." in gem and "Без жаргона." not in gem and "Круассан" not in gem
    (path / "CLAUDE.md").write_text("")                                     # нечего показывать — GEMINI.md уходит
    assert call(w, "/api/instr/text", {"level": "space", "id": "demo", "text": ""})[0] == 200
    assert not (path / "GEMINI.md").exists()


def test_space_instructions_are_isolated(world):  # noqa: F811
    w = world
    _new(w, "Кафе")
    # чужое пространство — «проекта нет», участник без пространства — тоже, владелец — любое
    assert call(w, "/api/instr/text", {"level": "space", "id": "other", "text": "x"})[0] in (403, 404)
    assert not (w["root"] / "other" / "home" / "CLAUDE.md").exists()
    assert call(w, "/api/instr", None, MEMBER)[0] in (400, 403, 404)
    code, _ = call(w, "/api/instr/text", {"level": "space", "id": "demo", "text": "От владельца"}, OWNER)
    assert code == 200 and "От владельца" in (w["root"] / "demo" / "home" / "CLAUDE.md").read_text()
