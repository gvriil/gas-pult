"""«Мессенджер»: файлы из чата (T621, шаг 2). Данные выдуманные; содержимое файлов — условные байты."""

import json
import types

import pytest

from gas_pult import access, inbox
from gas_pult import messengers as M
from gas_pult.routes import hub as routes

CHAT = "1@s.whatsapp.net"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("GAS_MSG_DIR", raising=False)
    (tmp_path / "msg").mkdir()
    monkeypatch.setattr(M, "shared_root", lambda: tmp_path / "msg", raising=False)
    d = M.svc_dir("whatsapp")
    rows = [{"id": "A1", "chat": CHAT, "from": "Анна", "ts": 1.0, "text": "", "kind": "file",
             "file": {"name": "смета.pdf", "mime": "application/pdf", "size": 5}, "media": {"k": "v"}},
            {"id": "A2", "chat": "2@s.whatsapp.net", "from": "Борис", "ts": 2.0, "text": "", "kind": "image",
             "media": {"k": "v"}}]
    (d / "inbox.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    s = types.SimpleNamespace(panel=types.SimpleNamespace(cfg=types.SimpleNamespace(data=tmp_path, hub=True)),
                              person=lambda: None, space=lambda: None)
    calls = []
    reply = {}

    def call(svc, op, timeout=30, **kw):
        calls.append((svc, op, kw))
        return reply

    monkeypatch.setattr(M, "call", call)
    return types.SimpleNamespace(d=d, s=s, calls=calls, reply=reply)


def put(env, name="x.pdf", data=b"%PDF-1"):
    (env.d / "media").mkdir(exist_ok=True)
    p = env.d / "media" / name
    p.write_bytes(data)
    env.reply.update({"path": str(p), "name": "смета.pdf"})
    return p


def test_own_file_is_served_as_attachment(env):
    put(env)
    ctype, data, h = routes.hub_media(env.s, {"svc": "whatsapp", "chat": CHAT, "id": "A1"})
    assert ctype == "application/pdf" and data == b"%PDF-1"
    assert h["Content-Disposition"].startswith("attachment") and h["X-Content-Type-Options"] == "nosniff"
    assert env.calls == [("whatsapp", "download", {"chat": CHAT, "id": "A1"})]


def test_message_of_another_chat_is_refused_without_calling_the_bridge(env):
    put(env)
    with pytest.raises(LookupError):
        routes.hub_media(env.s, {"svc": "whatsapp", "chat": CHAT, "id": "A2"})      # id чужого чата
    with pytest.raises(LookupError):
        routes.hub_media(env.s, {"svc": "whatsapp", "chat": "9@s.whatsapp.net", "id": "A1"})
    assert env.calls == []


def test_path_outside_media_folder_is_refused(env, tmp_path):
    other = tmp_path / "secret.txt"
    other.write_text("x")
    env.reply.update({"path": str(other), "name": "a.txt"})
    with pytest.raises(LookupError):
        routes.hub_media(env.s, {"svc": "whatsapp", "chat": CHAT, "id": "A1"})


def test_unknown_type_is_never_rendered_in_page(env):
    put(env, "x.html", b"<script>1</script>")
    ctype, _, h = routes.hub_media(env.s, {"svc": "whatsapp", "chat": CHAT, "id": "A1"})
    assert ctype == "application/octet-stream" and "sandbox" in h["Content-Security-Policy"]


def test_too_big_and_other_channels_are_refused(env, monkeypatch):
    put(env)
    monkeypatch.setattr(M, "MEDIA_MAX", 3)
    with pytest.raises(ValueError, match="лимита"):
        routes.hub_media(env.s, {"svc": "whatsapp", "chat": CHAT, "id": "A1"})
    with pytest.raises(ValueError, match="пока не отдаём"):
        routes.hub_media(env.s, {"svc": "max", "chat": CHAT, "id": "A1"})


def test_thread_keeps_attachment_fields(monkeypatch):
    monkeypatch.setattr(M, "call", lambda *a, **k: {"messages": [
        {"id": "A1", "from": "Анна", "ts": 1, "text": "", "kind": "file", "has_media": True,
         "file": {"name": "a.pdf", "size": 5, "junk": 1}}]})
    m = inbox.thread("whatsapp", CHAT)["messages"][0]
    assert m["id"] == "A1" and m["kind"] == "file" and m["has_media"] is True
    assert m["file"] == {"name": "a.pdf", "size": 5}


def test_route_is_in_hub_access_group():
    assert "/api/hub/media" in access.HUB
