"""«Мессенджер» (28.12): «Избранное», свои папки и фильтры — по разделу и по тому, куда пришло сообщение."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from gas_pult import access, mailsetup
from gas_pult.hub import feed, store

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"


@pytest.fixture
def hub(tmp_path):
    return store.Hub(tmp_path / "hub.sqlite3")


def test_favorite_survives_linking_the_chat_to_a_person(hub):
    hub.mark("u:max:42", store.FAV, True)
    e = hub.add_entity("human", "Анна")
    hub.add_channel(e["id"], "max", chat="42", confirmed=True)
    assert hub.marks()["favs"] == ["u:max:42"]                       # ключ чата входит в ключи человека
    assert hub.mark(e["id"], store.FAV, False)["favs"] == []         # и снимается с карточки человека
    assert hub.mark(e["id"], store.FAV, True)["favs"] == [e["id"]]


def test_folder_remove_keeps_chats_and_restores_with_content(hub):
    f = hub.folder("create", name="  Клиенты  ")
    hub.mark("u:whatsapp:77@g.us", f["id"], True)
    assert hub.folder("remove", f["id"])["folders"] == []
    with pytest.raises(LookupError, match="папки нет"):
        hub.mark("u:max:1", f["id"], True)
    back = hub.folder("restore", f["id"])["folders"]
    assert back == [{"id": f["id"], "name": "Клиенты", "keys": ["u:whatsapp:77@g.us"]}]


def test_bad_folder_and_key_are_refused_with_a_human_text(hub):
    f = hub.folder("create", name="Клиенты")
    with pytest.raises(ValueError, match="уже есть"):
        hub.folder("create", name="клиенты")
    assert hub.folder("rename", f["id"], "КЛИЕНТЫ")["folders"][0]["name"] == "КЛИЕНТЫ"     # своё имя — можно
    with pytest.raises(ValueError, match="название"):
        hub.folder("create", name=" ")
    with pytest.raises(LookupError):
        hub.folder("rename", "f-нет", "Новая")
    for key in ("u:icq:1", "u:max:", "u:max:" + "9" * 300):
        with pytest.raises(ValueError, match="чата нет"):
            hub.mark(key, store.FAV, True)
    with pytest.raises(LookupError):
        hub.mark("e-нет", store.FAV, True)


def test_box_logo_comes_from_the_mail_server(monkeypatch):
    rows = [{"box": "a", "who": "a***@x.com", "host": "imap.gmail.com"},
            {"box": "b", "who": "b***@firma.ru", "host": "imap.yandex.ru"},
            {"box": "c", "who": "c***@bk.ru", "host": "imap.mail.ru"},
            {"box": "d", "who": "", "host": None}]
    monkeypatch.setattr(mailsetup, "boxes", lambda: rows)
    got = feed.mail_boxes()
    assert [x["logo"] for x in got] == ["gmail", "yandex", "mailru", "mail"] and got[3]["who"] == "d"


def test_space_person_may_use_folders():
    assert {"/api/hub/mark", "/api/hub/folder"} <= access.SPACE_CHANNELS


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_filters_split_chats_and_all_shows_everything():
    script = f"""
import {{ buildChats, annotate, passes }} from {json.dumps((WEB / "js/hub.js").as_uri())};
const S = {{
  favs: ["u:max:42"], folders: [{{ id: "f-1", name: "К", keys: ["u:whatsapp:7@g.us"] }}],
  people: [{{ id: "e-1", name: "Анна", channels: [{{ id: "c", svc: "max", chat: "42" }},
                                                {{ id: "d", svc: "mail", chat: "work:1" }}] }}],
  unlinked: [{{ svc: "whatsapp", chat: "7@g.us", kind: "group", title: "Смена" }},
             {{ svc: "telegram", chat: "9", kind: "channel", title: "Новости" }},
             {{ svc: "telegram", chat: "5", kind: "user", title: "Борис" }},
             {{ svc: "mail", chat: "b:7", kind: "user", title: "Магазин" }}] }};
const inbox = [{{ svc: "telegram", chat: "5", ts: 5, line: "x", unread: true }}];
const rows = annotate(buildChats(S, inbox), S);
const by = (seg, src = "", keep = "") => rows.filter((r) => passes(r, seg, src, keep)).map((r) => r.name).sort();
console.log(JSON.stringify({{ all: by("all"), unread: by("unread"), fav: by("fav"),
  people: by("people"), groups: by("groups"),
  channels: by("channels"), mail: by("mail"), folder: by("f-1"),
  box: by("all", "mail:b"), work: by("all", "mail:work"),
  both: by("people", "telegram"), keep: by("groups", "", "e-1") }}));
"""
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {
        "all": ["Анна", "Борис", "Магазин", "Новости", "Смена"], "unread": ["Борис"], "fav": ["Анна"],
        "people": ["Анна", "Борис"], "groups": ["Смена"], "channels": ["Новости"], "mail": ["Анна", "Магазин"],
        "folder": ["Смена"], "box": ["Магазин"], "work": ["Анна"], "both": ["Борис"], "keep": ["Анна", "Смена"]}


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_only_messages_really_shown_become_read():
    """Канал не ответил или сообщение старше загруженного куска — остаётся непрочитанным."""
    script = f"""
import {{ seenRows }} from {json.dumps((WEB / "js/hub.js").as_uri())};
const row = (id, svc, chat, ts, unread = true) => ({{ id, svc, chat, ts, unread }});
const rows = [row("new", "max", "42", 100), row("old", "max", "42", 10), row("late", "max", "42", 200),
  row("silent", "whatsapp", "1", 100), row("other", "max", "43", 100), row("letter", "mail", "b:7", 5),
  row("read", "max", "42", 100, false)];
const shown = [{{ svc: "max", chat: "42", ts: 90 }}, {{ svc: "max", chat: "42", ts: 101 }},
  {{ svc: "mail", chat: "b:7", ts: 0 }}];
console.log(JSON.stringify(seenRows(rows, shown).map((r) => r.id)));
"""
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == ["new", "letter"]
