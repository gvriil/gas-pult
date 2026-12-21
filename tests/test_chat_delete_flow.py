"""Удаление чата (пакет В, §6): чат уходит в корзину и НЕ появляется снова после обновления списка проектов
(синхронизации); «Вернуть» возвращает тот же чат. Подтверждение — в интерфейсе (js/chatdel.js), новая форма
«Новый проект» — только название обязательно. Синтетические данные."""

from pathlib import Path

from test_project_chats import NEW, OLD, call
from test_project_chats import server as server

from gas_pult import chat_trash

_JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js"
MOVED = "".join((_JS / f"{n}.js").read_text(encoding="utf-8")   # вынесено из ядра
                for n in ("spaceviews", "tourrun", "focusviews", "connviews", "voicecards", "accountviews",
                          "setupviews"))

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def sids(base, tok, pid):
    return {c["sid"] for c in call(base, f"/api/project/sessions?id={pid}", tok=tok)[1]["chats"]}


def test_deleted_chat_does_not_come_back_after_sync_and_restores(server):
    p, base, _, pid, shop = server
    tok = p.auth.issue(1)
    assert OLD in sids(base, tok, pid)
    code, d = call(base, "/api/chat/delete", {"id": pid, "sid": OLD}, tok)
    assert code == 200 and d["trash"]
    assert OLD not in sids(base, tok, pid) and NEW in sids(base, tok, pid)          # только он
    for _ in range(3):                                                              # синхронизация
        call(base, "/api/projects", tok=tok)
        p.projects.sync([str(shop)], [], None)
        assert OLD not in sids(base, tok, pid)
    assert [x["sid"] for x in chat_trash.listing(p.cfg.data)] == [OLD]
    code, _ = call(base, "/api/chat/restore", {"id": d["trash"]["id"]}, tok)
    assert code == 200 and OLD in sids(base, tok, pid) and chat_trash.listing(p.cfg.data) == []


def test_delete_chat_owner_only(server):
    """Чужой чат — только владельцу (с 19.12 участник удаляет свои: tests/test_own_chat_trash.py); наблюдателю — нет."""
    p, base, _, pid, _ = server
    assert call(base, "/api/chat/delete", {"id": pid, "sid": OLD}, p.auth.issue(2))[0] == 404      # чужой — «чата нет»
    assert call(base, "/api/chat/delete", {"id": pid, "sid": OLD}, p.auth.issue(3))[0] == 403
    assert OLD in sids(base, p.auth.issue(1), pid)


def test_ui_confirms_before_delete_and_new_project_form_is_name_first():
    index = (WEB / "index.html").read_text(encoding="utf-8") + MOVED
    ask = (WEB / "js" / "chatdel.js").read_text(encoding="utf-8")
    assert 'if (!body.confirmed) return part("chatdel")' in index                    # без «да» запрос не уходит
    assert "confirmed: true" in ask and "chatDelete(" in ask and "30 дней" in ask
    form = (WEB / "js" / "newproject.js").read_text(encoding="utf-8")
    head, more = form.split('<details class="np-more">')
    assert 'id="npName"' in head and 'id="npFolder"' not in head and 'id="npInstr"' not in head   # сверху — название
    assert 'id="npFolder"' in more and 'id="npInstr"' in more                        # остальное — «Дополнительно»
