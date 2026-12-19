"""«Инструкции» (владелец 19.12): описание и файлы-контекст уровня; сборка по уровням; блок в CLAUDE.md и GEMINI.md
папки проекта, не трогающий написанное человеком; загрузка файла (md, txt, docx); ограничения; API владельца и
участника (только свой проект). Данные синтетические."""

import base64
import io
import zipfile

import pytest
from test_project_chats import call
from test_project_chats import server as server

from gas_pult import instructions as ins


def docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        body = f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"
        z.writestr("word/document.xml", f'<w:document xmlns:w="x"><w:body>{body}</w:body></w:document>')
    return buf.getvalue()


def test_store_text_files_limits_and_compose(tmp_path):
    ins.set_text(tmp_path, "project", "p1", "  Отвечай коротко.  ")
    f = ins.add_file(tmp_path, "project", "p1", "../Правила.md", "# Правила\nНе выдумывать цены.".encode())
    assert f["name"] == "Правила.md" and f["chars"] > 10                                # путь из имени — просто имя
    d = ins.add_file(tmp_path, "project", "p1", "Прайс.docx", docx("Цена чашки 200 руб."))
    assert d["chars"] > 5
    got = ins.get(tmp_path, "project", "p1")
    assert got["text"] == "Отвечай коротко." and [x["name"] for x in got["files"]] == ["Правила.md", "Прайс.docx"]
    assert set(got["files"][0]) == {"id", "name", "size", "chars", "at"}                  # текст файла в API не уходит
    out = ins.compose(tmp_path, [("space", "demo"), ("project", "p1"), ("chat", "")])
    assert "### Проект\nОтвечай коротко." in out and "файл «Правила.md»" in out and "Цена чашки 200 руб." in out
    assert "### Пространство" not in out                                                # пустой уровень не пишем
    with pytest.raises(ValueError):
        ins.add_file(tmp_path, "project", "p1", "x.exe", b"MZ")                        # тип не из списка
    with pytest.raises(ValueError):
        ins.add_file(tmp_path, "project", "p1", "пусто.txt", b"   ")                   # текста нет
    with pytest.raises(ValueError):
        ins.add_file(tmp_path, "project", "p1", "big.txt", b"x" * (ins.FILE_RAW + 1))
    with pytest.raises(ValueError):
        ins.set_text(tmp_path, "project", "p1", "я" * (ins.TEXT_MAX + 1))
    with pytest.raises(ValueError):
        ins.get(tmp_path, "planet", "p1")
    for i in range(ins.FILES_MAX - 2):
        ins.add_file(tmp_path, "project", "p1", f"f{i}.txt", "текст".encode())
    with pytest.raises(ValueError):
        ins.add_file(tmp_path, "project", "p1", "лишний.txt", "текст".encode())                # шесть — предел
    ins.remove_file(tmp_path, "project", "p1", f["id"])
    assert all(x["id"] != f["id"] for x in ins.get(tmp_path, "project", "p1")["files"])
    with pytest.raises(LookupError):
        ins.remove_file(tmp_path, "project", "p1", f["id"])


def test_block_keeps_human_text_and_is_removable(tmp_path):
    src = "# Мои правила\nНе ругаться.\n"
    new = ins.merge_block(src, "### Проект\nКоротко.")
    assert new.startswith(src.rstrip("\n")) and ins.BEGIN in new and "Коротко." in new
    again = ins.merge_block(new, "### Проект\nДлинно.")
    assert again.count(ins.BEGIN) == 1 and "Длинно." in again and "Коротко." not in again and "Не ругаться." in again
    assert ins.merge_block(again, "") == src                                          # блок убран, своё — на месте
    assert ins.merge_block("", "") == ""
    assert ins.split_own(again) == src.strip()
    ins.apply_folder(tmp_path, {"CLAUDE.md": "### Проект\nA", "GEMINI.md": "### Проект\nB"})
    assert "A" in (tmp_path / "CLAUDE.md").read_text() and "B" in (tmp_path / "GEMINI.md").read_text()
    ins.apply_folder(tmp_path, {"CLAUDE.md": "", "GEMINI.md": ""})
    assert not (tmp_path / "GEMINI.md").exists() and (tmp_path / "CLAUDE.md").read_text() == ""


def put(base, tok, pid, name, raw):
    return call(base, "/api/instr/file", {"level": "project", "id": pid, "name": name,
                                          "data": base64.b64encode(raw).decode()}, tok)


def test_api_files_reach_claude_and_gemini_blocks(server):
    p, base, _, pid, shop = server
    tok = p.auth.issue(1)
    (shop / "CLAUDE.md").write_text("Мои правила проекта.\n", encoding="utf-8")
    code, d = put(base, tok, pid, "Меню.md", "Суп дня — борщ.".encode())
    assert code == 200 and d["files"][0]["name"] == "Меню.md" and d["has_folder"]
    assert "CLAUDE.md" in d["applied"]
    claude, gemini = (shop / "CLAUDE.md").read_text(encoding="utf-8"), (shop / "GEMINI.md").read_text(encoding="utf-8")
    assert "Мои правила проекта." in claude and "Суп дня — борщ." in claude                  # файл дошёл до Claude
    assert "Мои правила проекта." in gemini and "Суп дня — борщ." in gemini  # и до Gemini (с описанием проекта)
    assert gemini.count("Мои правила проекта.") == 1 and claude.count("Мои правила проекта.") == 1   # без дублей
    # правка описания проекта (CLAUDE.md) — копия в GEMINI.md обновляется
    assert call(base, "/api/project/about", {"id": pid, "instructions": "Новые правила."}, tok)[0] == 200
    assert "Новые правила." in (shop / "GEMINI.md").read_text(encoding="utf-8")
    assert "Суп дня — борщ." in (shop / "CLAUDE.md").read_text(encoding="utf-8")            # блок файлов пережил правку
    fid = call(base, f"/api/instr?level=project&id={pid}", tok=tok)[1]["files"][0]["id"]
    code, d = call(base, "/api/instr/file/remove", {"level": "project", "id": pid, "file": fid}, tok)
    assert code == 200 and d["files"] == []
    assert "Суп дня" not in (shop / "CLAUDE.md").read_text(encoding="utf-8")
    assert not (shop / "GEMINI.md").exists() or "Суп дня" not in (shop / "GEMINI.md").read_text(encoding="utf-8")
    assert "Новые правила." in (shop / "CLAUDE.md").read_text(encoding="utf-8")            # своё осталось


def test_api_errors_roles_and_foreign_project(server):
    p, base, _, pid, shop = server
    tok = p.auth.issue(1)
    assert call(base, f"/api/instr?level=chat&id={pid}", tok=tok)[0] == 400               # пока только проект
    assert call(base, "/api/instr?level=project&id=pnone", tok=tok)[0] == 404
    assert put(base, tok, pid, "x.exe", b"MZ")[0] == 400
    assert call(base, "/api/instr/file", {"level": "project", "id": pid, "name": "a.txt", "data": "!!!"}, tok)[0] == 400
    member = p.auth.issue(2)  # чужой проект участнику — «проекта нет»
    assert call(base, f"/api/instr?level=project&id={pid}", tok=member)[0] == 404
    assert put(base, member, pid, "a.txt", b"x")[0] == 404
    assert not (shop / "GEMINI.md").exists()
