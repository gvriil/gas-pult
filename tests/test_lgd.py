"""Версии LGD (владелец 20.12): номер ставится сам при выкладке — semver по типам изменений, тег на коммите,
состав выпуска в сообщении тега, панель знает версию и привязывает к ней записи «Что нового»."""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from gas_pult import lgd

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="нет git")


def g(repo, *a):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "-c",
                           "core.quotepath=false", *a], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    g(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "changelog.d").mkdir()
    (tmp_path / "src/gas_pult/web/whatsnew.d").mkdir(parents=True)
    commit(tmp_path, "start", {"a.txt": "1"})
    return tmp_path


def commit(repo, msg, files):
    for name, body in files.items():
        f = repo / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding="utf-8")
    g(repo, "add", "-A")
    g(repo, "commit", "-q", "-m", msg)
    return g(repo, "rev-parse", "HEAD")


def frag(kind, text="[общее] Сделали.", name="x"):
    return {f"changelog.d/{name}.{kind}.md": text}


def whats(id_, title="Новое"):
    return {f"src/gas_pult/web/whatsnew.d/{id_}.json": json.dumps({"id": id_, "title": title, "items": ["строка"]},
                                                                 ensure_ascii=False)}


def test_first_release_is_1_0_0_then_fix_is_patch_feature_is_minor_major_by_hand(repo):
    c1 = commit(repo, "первый", frag("добавлено", name="a"))
    assert lgd.release(repo, c1)["tag"] == "lgd-1.0.0"
    c2 = commit(repo, "правка", frag("исправлено", name="b"))
    assert lgd.release(repo, c2)["tag"] == "lgd-1.0.1"                 # только исправления — патч
    c3 = commit(repo, "ничего", {"z.txt": "z"})
    assert lgd.release(repo, c3)["tag"] == "lgd-1.0.2"                 # фрагментов нет — тоже патч
    c4 = commit(repo, "новое", {**frag("исправлено", name="c"), **frag("изменено", name="d")})
    assert lgd.release(repo, c4)["tag"] == "lgd-1.1.0"                 # есть «изменено» — минор, патч сброшен
    c5 = commit(repo, "ещё", frag("безопасность", name="e"))
    assert lgd.release(repo, c5, major=2)["tag"] == "lgd-2.0.0"        # мажор — только руками
    assert lgd.tags(repo) == ["lgd-1.0.0", "lgd-1.0.1", "lgd-1.0.2", "lgd-1.1.0", "lgd-2.0.0"]


def test_release_is_idempotent_and_untag_rolls_back(repo):
    c = commit(repo, "первый", frag("добавлено"))
    a = lgd.release(repo, c)
    assert a["created"] and lgd.exact(repo, c) == "lgd-1.0.0"
    b = lgd.release(repo, c)
    assert not b["created"] and b["tag"] == "lgd-1.0.0"               # повторная выкладка того же коммита — тот же тег
    lgd.untag(repo, "lgd-1.0.0")                                       # проверка не прошла — выкладку откатили
    assert lgd.tags(repo) == [] and lgd.exact(repo, c) == ""


def test_tag_message_holds_whats_new_ids_kinds_and_short_lines(repo):
    text = "[инструмент] Версии LGD (владелец 20.12): номер виден. Подробности ниже."
    c = commit(repo, "выпуск", {**frag("добавлено", text, name="v"), **whats("2026-12-20lgd", "Версии LGD"),
                                 **whats("2026-12-19old")})
    out = lgd.release(repo, c)
    assert out["ids"] == ["2026-12-20lgd", "2026-12-19old"] and out["kinds"] == ["добавлено"]
    assert out["lines"] == ["Версии LGD (владелец 20.12): номер виден"]    # метка трека и хвост после точки убраны
    assert lgd.info(repo, "lgd-1.0.0")["ids"] == ["2026-12-20lgd", "2026-12-19old"]


def test_second_release_gets_only_what_is_new_since_previous(repo):
    c1 = commit(repo, "один", {**frag("добавлено", name="a"), **whats("2026-12-19a")})
    lgd.release(repo, c1)
    c2 = commit(repo, "два", {**frag("добавлено", name="b"), **whats("2026-12-20b")})
    out = lgd.release(repo, c2)
    assert out["tag"] == "lgd-1.1.0" and out["ids"] == ["2026-12-20b"] and out["prev"] == "lgd-1.0.0"


def test_current_version_and_commits_after_tag(repo):
    assert lgd.current(repo)["tag"] == ""                              # тегов нет — номер не показываем
    c = commit(repo, "один", frag("добавлено"))
    lgd.release(repo, c)
    assert lgd.current(repo) == {"tag": "lgd-1.0.0", "label": "LGD 1.0.0", "exact": True, "ahead": 0}
    commit(repo, "после", {"q.txt": "q"})
    cur = lgd.current(repo)
    assert cur["label"] == "LGD 1.0.0+1" and not cur["exact"]          # работаем не с выложенного коммита — это видно


def test_panel_info_binds_entries_to_versions(repo):
    c = commit(repo, "один", {**frag("добавлено"), **whats("2026-12-20a", "Первое"), **whats("2026-12-20b", "Второе")})
    lgd.release(repo, c)
    news = [{"id": "2026-12-20b", "title": "Второе", "items": ["х"]},
            {"id": "2026-12-20a", "title": "Первое", "items": []},
            {"id": "2026-11-01old", "title": "Старое", "items": []}]
    info = lgd.panel_info(news, repo)
    assert info["meta"]["label"] == "LGD 1.0.0"
    assert [r["id"] for r in info["meta"]["rows"]] == ["2026-12-20b", "2026-12-20a"]
    assert info["by_id"] == {"2026-12-20a": "LGD 1.0.0", "2026-12-20b": "LGD 1.0.0"}
    assert lgd.panel_info(news, repo / "нет такой папки")["meta"] == {}   # нет git — панель живёт как раньше


def test_release_without_whats_new_falls_back_to_short_lines(repo):
    text = "[общее] Кнопка «Обновить» в строке хода. Остальное — подробности."
    c = commit(repo, "один", frag("изменено", text, name="k"))
    lgd.release(repo, c)
    meta = lgd.panel_info([], repo)["meta"]
    assert meta["rows"] == [] and meta["lines"] == ["Кнопка «Обновить» в строке хода"]


def test_routes_show_version_in_meta_and_on_entries():
    from gas_pult.routes import people
    me = SimpleNamespace(whatsnew=[{"id": "2026-12-20a", "title": "Т", "items": ["х"]},
                                   {"id": "2026-01-01b", "title": "Старое", "items": []}],
                         lgd={"by_id": {"2026-12-20a": "LGD 1.0.0"},
                              "meta": {"tag": "lgd-1.0.0", "label": "LGD 1.0.0"}})
    out = people.whatsnew_get(me, {})
    assert out["items"][0]["version"] == "LGD 1.0.0" and "version" not in out["items"][1]


def test_deploy_script_tags_every_release_and_rolls_back():
    """Скрипт выкладки (вне репозитория) зовёт ``gas_pult.lgd``; здесь — что модуль даёт ему нужные команды."""
    r = subprocess.run(["python3", "-m", "gas_pult.lgd", "--help"], capture_output=True, text=True,
                       env={"PYTHONPATH": str(Path(lgd.__file__).parents[1]), "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0 and all(x in r.stdout for x in ("release", "untag", "show"))


def test_panel_shows_version_once_per_release_in_both_modes():
    html = (Path(lgd.__file__).parent / "web/index.html").read_text(encoding="utf-8")
    assert "function lgdNews()" in html and 'store("lgdSeen")' in html
    assert "if (meta.lgd?.tag) lgdNews();" in html and "setTimeout(lgdNews, 1500)" in html      # полный и простой режим
    settings = (Path(lgd.__file__).parent / "web/js/settings.js").read_text(encoding="utf-8")
    assert "meta.lgd.label" in settings                               # номер версии виден в настройках


def test_panel_starts_even_if_git_misbehaves(monkeypatch):
    """Версия — украшение: сломанный git (или подмена ``subprocess.run`` в чужих тестах) панель не роняет."""
    monkeypatch.setattr(lgd.subprocess, "run", lambda *a, **k: object())
    assert lgd.panel_info([{"id": "x"}]) == {"meta": {}, "by_id": {}}
