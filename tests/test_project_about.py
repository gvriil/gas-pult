"""«О проекте и инструкции» (пакет В): правка описания и CLAUDE.md после создания. Прежний файл — в бэкап на сервере;
чужим ролям и слишком длинному тексту — отказ. Данные — синтетические (фикстура test_project_chats)."""

import os

from test_project_chats import call
from test_project_chats import server as server


def test_about_and_instructions_roundtrip_with_backup(server):
    p, base, _, pid, shop = server
    tok = p.auth.issue(1)
    (shop / "CLAUDE.md").write_text("Старые правила\n", encoding="utf-8")
    code, d = call(base, f"/api/project?id={pid}", tok=tok)
    assert code == 200 and d["instructions"].startswith("Старые") and d["about"] == ""
    body = {"id": pid, "about": " Сеть кофеен ", "instructions": "Новые правила"}
    code, r = call(base, "/api/project/about", body, tok)
    assert code == 200 and r["saved"]
    assert (shop / "CLAUDE.md").read_text(encoding="utf-8") == "Новые правила\n"
    d = call(base, f"/api/project?id={pid}", tok=tok)[1]
    assert d["about"] == "Сеть кофеен" and d["instructions"].startswith("Новые")
    baks = list((p.cfg.data / "backups" / "project-instructions" / pid).glob("*.md"))
    assert len(baks) == 1 and baks[0].read_text(encoding="utf-8") == "Старые правила\n"        # откат — вернуть файл
    assert oct(os.stat(baks[0]).st_mode & 0o777) == "0o600"
    # то же самое второй раз — ничего не меняется и нового бэкапа нет
    call(base, "/api/project/about", {"id": pid, "instructions": "Новые правила"}, tok)
    assert len(list((p.cfg.data / "backups" / "project-instructions" / pid).glob("*.md"))) == 1
    # только описание — файл не трогаем
    call(base, "/api/project/about", {"id": pid, "about": ""}, tok)
    assert (shop / "CLAUDE.md").read_text(encoding="utf-8") == "Новые правила\n"
    assert call(base, f"/api/project?id={pid}", tok=tok)[1]["about"] == ""


def test_about_limits_and_roles(server):
    p, base, _, pid, shop = server
    tok = p.auth.issue(1)
    assert call(base, "/api/project/about", {"id": pid, "about": "x" * 2001}, tok)[0] == 400
    assert call(base, "/api/project/about", {"id": pid, "instructions": "x" * 20001}, tok)[0] == 400
    assert not (shop / "CLAUDE.md").exists()                                            # отказ — файл не создан
    assert call(base, "/api/project/about", {"id": "pnone", "about": "a"}, tok)[0] == 404
    # проект владельца: участнику — «проекта нет» (свои правит сам, test_own_project_edit.py), наблюдателю — 403
    assert call(base, "/api/project/about", {"id": pid, "about": "a"}, p.auth.issue(2))[0] == 404
    assert call(base, "/api/project/about", {"id": pid, "about": "a"}, p.auth.issue(3))[0] == 403
    assert not (shop / "CLAUDE.md").exists()
