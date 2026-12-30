"""Notion по ключу интеграции (#1007): поиск, чтение, запись только после «Да»; ключ не в ответах; пресет «ключ»."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import panel_stub  # «Да» человека без настоящей панели
import pytest

from gas_pult import mcp
from gas_pult.connectors import _core, notion_mcp

KEY = "ntn_" + "k" * 30
PAGE = "11111111-2222-3333-4444-555555555555"
SEEN = []
PROPS = {"Name": {"type": "title", "title": [{"plain_text": "План"}]}}


class Fake(BaseHTTPRequestHandler):
    fail_at = 0                                              # какая по счёту дозапись упадёт

    def log_message(self, *a):
        pass

    def send(self, obj, code=200):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def handle_any(self, method):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        SEEN.append((method, self.path, body, self.headers.get("Authorization"), self.headers.get("Notion-Version")))
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self.send({"object": "error", "message": f"bad token {KEY}"}, 401)
        p = self.path.split("?")[0]
        if p == "/users/me":
            return self.send({"name": "GASTECH test"})
        if p == "/search":
            return self.send({"results": [{"object": "page", "id": PAGE, "url": "https://notion.so/x",
                                           "last_edited_time": "2026-12-20T10:00:00Z", "properties": PROPS}]})
        if p == f"/pages/{PAGE}" and method == "GET":
            return self.send({"object": "page", "id": PAGE, "url": "https://notion.so/x", "properties": PROPS})
        if p == f"/blocks/{PAGE}/children" and method == "GET":
            return self.send({"results": [
                {"type": "heading_1", "heading_1": {"rich_text": [{"plain_text": "Цели"}]}},
                {"type": "to_do", "to_do": {"checked": True, "rich_text": [{"plain_text": "меню"}]}}],
                "has_more": False})
        if p == "/comments" and method == "POST":
            return self.send({"object": "comment", "id": "c1"})
        if p == f"/blocks/{PAGE}/children" and method == "PATCH":
            if len([x for x in SEEN if x[0] == "PATCH"]) == Fake.fail_at:
                return self.send({"object": "error", "message": "перегрузка"}, 500)
            return self.send({"results": []})
        if p == "/pages" and method == "POST":
            return self.send({"object": "page", "id": PAGE, "url": "https://notion.so/new"})
        self.send({"object": "error", "message": "нет"}, 404)

    def do_GET(self):
        self.handle_any("GET")

    def do_POST(self):
        self.handle_any("POST")

    def do_PATCH(self):
        self.handle_any("PATCH")


@pytest.fixture
def notion(tmp_path, monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("GAS_NOTION_BASE", f"http://127.0.0.1:{srv.server_address[1]}")
    f = tmp_path / "notion.token"
    f.write_text(KEY + "\n")
    monkeypatch.setenv("GAS_NOTION_KEY_FILE", str(f))
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path / "confirm"))     # черновики теста — не в очередь «Да» владельца
    SEEN.clear()
    yield
    srv.shutdown()


def test_search_and_read_page(notion):
    rows = notion_mcp.search({"query": "план"})
    assert rows[0]["title"] == "План" and rows[0]["id"] == PAGE
    page = notion_mcp.get_page({"page_id": PAGE})
    assert page["title"] == "План" and "# Цели" in page["text"] and "[x] меню" in page["text"]
    assert all(s[3] == f"Bearer {KEY}" and s[4] == "2022-06-28" for s in SEEN)


def test_write_only_after_human_yes_and_key_not_in_errors(notion):
    prop = notion_mcp.propose_append({"page_id": PAGE, "text": "Добавить пункт про зиму"})
    assert not any(s[0] == "PATCH" for s in SEEN)                       # черновик ничего не пишет
    with pytest.raises(_core.ToolError):                                 # без «Да» человека — отказ
        notion_mcp.apply({"id": prop["id"]})
    assert not any(s[0] == "PATCH" for s in SEEN)
    with pytest.raises(_core.ToolError) as e:
        notion_mcp._id("не id")
    assert KEY not in str(e.value)


def test_bad_key_message_hides_key(notion, monkeypatch, tmp_path):
    other = "ntn_" + "z" * 30
    with pytest.raises(_core.ToolError) as e:
        notion_mcp.check(other)
    assert other not in str(e.value) and "ключ не подходит" in str(e.value)
    with pytest.raises(_core.ToolError, match="начинается с ntn_"):
        notion_mcp.check("короткий")


def test_preset_adds_notion_key_file_and_alt(notion, monkeypatch):
    calls = []

    def fake_claude(*args, **k):
        calls.append(args)
        import subprocess
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(mcp, "_claude", fake_claude)
    assert next(c for c in mcp.CONNECTORS if c["id"] == "notion")["alt"] == "notion-key"
    mcp.Mcp().add("notion-key", "notion-own", {"token": KEY})
    cfg = json.loads(calls[0][2])
    assert KEY not in " ".join(calls[0]) and cfg["args"] == [str(mcp.NOTION_SERVER)]
    f = Path(cfg["env"]["GAS_NOTION_KEY_FILE"])
    assert f.read_text().strip() == KEY and f.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError, match="ключ не подходит"):
        mcp.Mcp().add("notion-key", "n2", {"token": "ntn_" + "q" * 30})
    mcp.Mcp().remove("notion-own")
    assert not f.exists()


def test_comment_is_a_draft_until_human_yes(notion):
    prop = notion_mcp.propose_comment({"page_id": PAGE, "text": "Проверка комментария"})
    assert "КОММЕНТАРИЙ" in prop["summary"] and not any(s[1] == "/comments" for s in SEEN)
    with pytest.raises(_core.ToolError):
        notion_mcp.apply({"id": prop["id"]})
    assert not any(s[1] == "/comments" for s in SEEN)


@pytest.fixture
def yes(notion, tmp_path, monkeypatch):
    """Человек нажал «Да» в панели на черновик — и он выполняется."""
    monkeypatch.setenv("GAS_NOTION_WRITE", "1")
    for k, v in panel_stub.env(tmp_path).items():
        monkeypatch.setenv(k, v)

    def do(draft):
        panel_stub.grant("notion", draft["id"])
        return notion_mcp.apply({"id": draft["id"]})
    return do


def written(method, path):
    """Абзацы, которые ушли в Notion: [текст абзаца]; заодно — пределы Notion на кусок и на запрос."""
    out = []
    for m, p, body, *_ in SEEN:
        if (m, p) == (method, path):
            assert len(body["children"]) <= 100
            for block in body["children"]:
                rich = block["paragraph"]["rich_text"]
                assert all(len(r["text"]["content"].encode("utf-16-le")) <= 4000 for r in rich) and len(rich) <= 100
                out.append("".join(r["text"]["content"] for r in rich))
    return out


def test_everything_the_person_approved_is_written(yes):
    """Подтвердили целиком — записали целиком (30.12): раньше абзац обрывался на 1900 знаках, текст — на 100 абзацах."""
    lines = [f"Абзац {i}." + " Текст 🙂" * (380 if i == 3 else 0) for i in range(230)]
    assert len(lines[3]) > 3000 and len("\n".join(lines)) < notion_mcp.APPEND_MAX
    yes(notion_mcp.propose_append({"page_id": PAGE, "text": "\n".join(lines)}))
    assert written("PATCH", f"/blocks/{PAGE}/children") == lines
    SEEN.clear()
    r = yes(notion_mcp.propose_page({"parent_id": PAGE, "title": "Отчёт", "text": "\n".join(lines)}))
    assert written("POST", "/pages") + written("PATCH", f"/blocks/{PAGE}/children") == lines
    assert r["url"] == "https://notion.so/new"
    SEEN.clear()
    note = "Замечание. " * 500 + "Итог."
    yes(notion_mcp.propose_comment({"page_id": PAGE, "text": note}))
    body = next(x[2] for x in SEEN if x[1] == "/comments")
    assert "".join(r["text"]["content"] for r in body["rich_text"]).strip() == note


def test_break_in_the_middle_says_how_much_is_written(yes, monkeypatch):
    monkeypatch.setattr(Fake, "fail_at", 2)
    with pytest.raises(_core.ToolError, match="записано 100 абзацев из 150"):
        yes(notion_mcp.propose_append({"page_id": PAGE, "text": "\n".join(f"строка {i}" for i in range(150))}))
