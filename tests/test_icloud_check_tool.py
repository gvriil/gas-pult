# ruff: noqa: E501, E702
"""tools/icloud-check.py — проверка входа в iCloud (CalDAV и CardDAV) на поддельном сервере; настоящий Apple не трогаем."""
import base64
import importlib.util
import io
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("icloud_check", Path(__file__).resolve().parent.parent / "tools/icloud-check.py")
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)

USER, PW = "me@icloud.com", "abcd" + "efgh" + "ijkl" + "mnop"      # ненастоящие
GOOD = "Basic " + base64.b64encode(f"{USER}:{PW}".encode()).decode()


def multistatus(inner: str) -> bytes:
    return ('<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav" '
            f'xmlns:cr="urn:ietf:params:xml:ns:carddav">{inner}</d:multistatus>').encode()


def make(kind: str, deny: bool):
    home_tag, res = ("c:calendar-home-set", "<c:calendar/>") if kind == "caldav" else ("cr:addressbook-home-set", "<cr:addressbook/>")
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_PROPFIND(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n).decode()
            seen.append(self.headers.get("Authorization"))
            if deny or self.headers.get("Authorization") != GOOD:
                self.send_response(401); self.end_headers(); self.wfile.write(b"no"); return
            if "current-user-principal" in body:
                inner = "<d:response><d:propstat><d:prop><d:current-user-principal><d:href>/p/</d:href></d:current-user-principal></d:prop></d:propstat></d:response>"
            elif "home-set" in body:
                inner = f"<d:response><d:propstat><d:prop><{home_tag}><d:href>/home/</d:href></{home_tag}></d:prop></d:propstat></d:response>"
            else:
                inner = (f"<d:response><d:propstat><d:prop><d:resourcetype><d:collection/>{res}</d:resourcetype></d:prop></d:propstat></d:response>"
                         f"<d:response><d:propstat><d:prop><d:resourcetype><d:collection/>{res}</d:resourcetype></d:prop></d:propstat></d:response>")
            out = multistatus(inner)
            self.send_response(207); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


def run(monkeypatch, capsys, *, card_deny=False, pw=PW):
    cal, card = make("caldav", False), make("carddav", card_deny)
    monkeypatch.setattr("sys.stdin", io.StringIO(pw + "\n"))
    code = tool.main(["--user", USER, "--caldav", f"http://127.0.0.1:{cal[0].server_port}/",
                      "--carddav", f"http://127.0.0.1:{card[0].server_port}/"])
    for srv, _ in (cal, card):
        srv.shutdown()
    return code, capsys.readouterr(), cal[1], card[1]


def test_both_ok(monkeypatch, capsys):
    code, cap, cal_seen, card_seen = run(monkeypatch, capsys)
    assert code == 0 and "Календарь (CalDAV, контроль): ОК — найдено: 2" in cap.out and "Контакты (CardDAV): ОК — найдено: 2" in cap.out
    assert set(cal_seen + card_seen) == {GOOD}


def test_contacts_denied_while_calendar_ok_says_it_is_carddav_not_password(monkeypatch, capsys):
    code, cap, *_ = run(monkeypatch, capsys, card_deny=True)
    assert code == 1 and "Календарь (CalDAV, контроль): ОК" in cap.out and "Контакты (CardDAV): НЕТ — сервер ответил 401" in cap.out
    assert "дело в CardDAV iCloud" in cap.out


def test_password_never_printed(monkeypatch, capsys):
    for deny in (False, True):
        _, cap, *_ = run(monkeypatch, capsys, card_deny=deny)
        assert PW not in cap.out + cap.err and base64.b64encode(f"{USER}:{PW}".encode()).decode() not in cap.out + cap.err


@pytest.mark.parametrize("pw", ["обычный-пароль", "short", ""])
def test_bad_password_format_refused_before_network(monkeypatch, capsys, pw):
    monkeypatch.setattr("sys.stdin", io.StringIO(pw + "\n"))
    assert tool.main(["--user", USER]) == 2
    assert "16 латинских" in capsys.readouterr().err
