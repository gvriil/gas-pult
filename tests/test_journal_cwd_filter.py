"""Б2 (финальный прогон alexey-354): Claude Code называет каталог журналов, заменяя всё, кроме латиницы и цифр, на «-».
«Корзина А» и «Корзина Б» — один каталог; журналы смешивались: чужая переписка в ленте, перенос между такими
папками был невозможен. Теперь каждый журнал относится к папке по ``cwd`` своих записей (только чтение и фильтр)."""

import json

from test_one_chat_delete import SID, chat  # noqa: F401
from test_tenant_testers import call, wait, world  # noqa: F401

from gas_pult import spaces, tenants, transcripts

A, B = "/srv/p/Корзина А", "/srv/p/Корзина Б"
SID_A, SID_B = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def write(home, name, cwds, extra=None):
    d = transcripts.project_dir(A, home)
    d.mkdir(parents=True, exist_ok=True)
    rows = [{"type": "user", "cwd": c, "sessionId": name, "message": {"role": "user", "content": f"из {c}"}}
            for c in cwds]
    f = d / f"{name}.jsonl"
    f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows) if cwds else
                 json.dumps({"type": "user", "message": {"role": "user", "content": "без cwd"}}) + "\n")
    return f


def test_two_folders_share_one_dir_but_not_journals(tmp_path):
    assert transcripts.project_dir(A, tmp_path) == transcripts.project_dir(B, tmp_path)
    fa, fb = write(tmp_path, SID_A, [A, A]), write(tmp_path, SID_B, [B, B])
    assert transcripts.transcripts(A, tmp_path) == [fa]
    assert transcripts.transcripts(B, tmp_path) == [fb]
    assert transcripts.current(A, tmp_path) == fa      # без id — свой журнал, не соседний
    assert transcripts.current(B, tmp_path) == fb


def test_legacy_journal_without_cwd_stays_visible_and_cd_inside_is_fine(tmp_path):
    old = write(tmp_path, "cccccccc-cccc-4ccc-8ccc-cccccccccccc", [])
    sub = write(tmp_path, "dddddddd-dddd-4ddd-8ddd-dddddddddddd", [A, A + "/sub"])
    outside = write(tmp_path, "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee", [A, "/tmp/elsewhere"])    # cd за пределы
    assert {old, sub, outside} <= set(transcripts.transcripts(A, tmp_path))


def test_moved_chat_belongs_to_new_sibling_only(tmp_path):
    f = write(tmp_path, SID_A, [A, A, B, B])                       # начат в А, перенесён и продолжен в Б
    assert transcripts.transcripts(B, tmp_path) == [f] and transcripts.transcripts(A, tmp_path) == []


def test_big_journal_reads_only_head_and_tail(tmp_path):
    f = write(tmp_path, SID_A, [A])
    with open(f, "a") as fh:
        for _ in range(3000):
            row = {"type": "assistant", "cwd": B, "message": {"role": "assistant", "content": "x" * 60}}
            fh.write(json.dumps(row) + "\n")
    assert transcripts.cwds_of(f) == (A, B) and transcripts.owns(f, B) and not transcripts.owns(f, A)


def test_space_move_between_folders_with_one_journal_dir(chat):  # noqa: F811
    """Две папки пространства с общим каталогом журналов: перенос — без копии и без корзины, чат продолжается."""
    w = chat["w"]
    code, d = call(w, "/api/project/new", {"name": "Меню А"})
    assert code == 200, d
    code, d = call(w, "/api/project/new", {"name": "Меню Б"})
    assert code == 200, d
    root = w["root"] / "demo"
    pa, pb = root / "home/projects/Меню А", root / "home/projects/Меню Б"
    claude = root / "config/claude"
    assert transcripts.project_dir(str(pa), claude) == transcripts.project_dir(str(pb), claude)    # коллизия
    j = transcripts.project_dir(str(pa), claude)
    j.mkdir(parents=True, exist_ok=True)
    sid = "ffffffff-ffff-4fff-8fff-ffffffffffff"
    row = {"type": "user", "cwd": str(pa), "message": {"content": "привет"}}
    (j / f"{sid}.jsonl").write_text(json.dumps(row) + "\n")
    code, new = call(w, "/api/project/session", {"id": "s:demo:Меню А"})
    assert code == 200, new
    tm = tenants.tmux_of("demo")
    raw = spaces.split(new["id"])[1]
    assert wait(lambda: tm.window(raw) is not None)
    tm.set_sid(raw, sid)
    code, r = call(w, "/api/chat/move", {"w": new["id"], "project": "s:demo:Меню Б"})
    assert code == 200 and r["project_name"] == "Меню Б", r
    assert (j / f"{sid}.jsonl").is_file()                                               # тот же файл, не копия
    assert call(w, "/api/space/sessions")[1]["chat_trash"] == []                         # в корзину ничего не ушло
