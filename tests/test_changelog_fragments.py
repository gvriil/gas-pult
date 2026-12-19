"""Фрагменты записей об изменениях (19.12): PR пишет свой файл, выпуск собирает их в CHANGELOG.md и whatsnew.json."""

import importlib.util
import json
from pathlib import Path

import pytest

from gas_pult import whatsnew

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("changelog_build", ROOT / "tools/changelog_build.py")
cb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cb)

CL = """# Изменения

## [Не выпущено]

### Добавлено
- старое добавлено

### Исправлено
- старое исправлено 1
  продолжение

## [0.2.0] — 2026-10-30

### Исправлено
- в релизе
"""


def test_repo_fragments_are_valid():
    cb.fragments(), cb.whatsnew_fragments()           # то же, что `changelog_build.py --check`
    assert cb.main(["--check"]) == 0


def test_merge_appends_to_end_of_each_kind_and_creates_missing(tmp_path):
    d = tmp_path / "changelog.d"
    d.mkdir()
    (d / "a.исправлено.md").write_text("- [инструмент] новое исправление\n  вторая строка\n", encoding="utf-8")
    (d / "b.изменено.md").write_text("[общее] новое изменение", encoding="utf-8")
    out = cb.merge_changelog(CL, cb.fragments(d))
    new = out.split("## [0.2.0]")[0]
    assert new.index("- старое исправлено 1") < new.index("- [инструмент] новое исправление")
    assert "  вторая строка" in new and "### Изменено\n- [общее] новое изменение" in new
    assert out.endswith("- в релизе\n") and out.count("### Исправлено") == 2        # релиз не тронут


@pytest.mark.parametrize("name", ["x.md", "x.неизвестно.md"])
def test_bad_fragment_name_is_rejected(tmp_path, name):
    (tmp_path / name).write_text("текст", encoding="utf-8")
    with pytest.raises(ValueError, match="имя должно быть"):
        cb.fragments(tmp_path)


def test_whatsnew_fragment_must_match_id(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps({"id": "b", "title": "t", "items": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="совпадать с id"):
        cb.whatsnew_fragments(tmp_path)


def test_panel_reads_whatsnew_fragments_first(tmp_path, monkeypatch):
    base = whatsnew.load()
    assert base and all(e.get("id") for e in base)
    frag_dir = Path(whatsnew.__file__).parent / "web" / "whatsnew.d"
    frag_dir.mkdir(exist_ok=True)
    f = frag_dir / "9999-12-31тест-фрагмента.json"
    f.write_text(json.dumps({"id": f.stem, "title": "т", "items": ["п"]}, ensure_ascii=False), encoding="utf-8")
    try:
        got = whatsnew.load()
        assert got[0]["id"] == f.stem and got[1:] == base
    finally:
        f.unlink()
