"""Защищённая фокус-ссылка (GAS-90): открывается только получателю — код с его почты и его ключ входа (passkey).
Доказательство строит сервер; без него ссылка отвечает 410 identity, устройство не привязывается."""

import json
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from gas_pult import focus, webapp
from gas_pult.config import Config

SMTP = {"host": "smtp.example.test", "user": "u@example.test", "password": "x", "from": "u@example.test"}
FX = {focus.HEADER: "1"}
MAIL = "anna@example.test"


@pytest.fixture
def s(tmp_path, monkeypatch):
    p = webapp.Panel(Config(token="1:T", owners=[1], email=dict(SMTP)))
    for uid in (1, 2):
        p.people.accept(uid)
    p.people.add(2, "member", "Анна")
    p.people.set_email(2, address=MAIL, at=1)
    p.email.background = False
    outbox = []
    p.email.sender = lambda smtp, msg: outbox.append(msg)
    # ключ входа: «устройство» Анны (uid 2) — подпись проверяет py_webauthn, здесь подменяем только её
    monkeypatch.setattr(p.keys, "login_verify", lambda cid, cred, ip="": {"anna": 2, "owner": 1}[cred["who"]])
    f = p.focus.new({"id": "", "path": "", "name": "Клиент", "space": "x"}, 1, mode=focus.SPACE, limit=3,
                    recipient=MAIL)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.handler(p))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield {"p": p, "base": f"http://127.0.0.1:{srv.server_address[1]}", "tok": f["token"], "rid": f["id"],
           "outbox": outbox}
    srv.shutdown()


def call(s, path, body):
    req = urllib.request.Request(s["base"] + path, json.dumps(body).encode(),
                                 {"Content-Type": "application/json", **FX})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def code_of(msg) -> str:
    return re.search(r"\b(\d{6})\b", msg.get_content()).group(1)


def open_body(s, code, who="anna"):
    return {"token": s["tok"], "privacy": True, "email": MAIL, "code": code,
            "pk": {"id": "c", "credential": {"who": who}}}


def test_without_proof_link_is_gone_identity(s):
    st, d = call(s, "/api/focus/open", {"token": s["tok"], "privacy": True})
    assert st == 410 and d["why"] == "identity"
    assert not s["p"].focus.record(s["rid"]).get("devs")


def test_forged_proof_fields_do_nothing(s):
    st, d = call(s, "/api/focus/open", {"token": s["tok"], "privacy": True, "verified_email": MAIL,
                                        "second_factor": "webauthn", "proof": {"verified_email": MAIL}})
    assert st == 410 and d["why"] == "identity"


def test_email_code_and_own_key_open_the_link(s):
    st, d = call(s, "/api/focus/guard/email", {"token": s["tok"], "email": MAIL})
    assert st == 200 and len(s["outbox"]) == 1
    st, d = call(s, "/api/focus/open", open_body(s, code_of(s["outbox"][0])))
    assert st == 200 and d["ok"], d
    assert len(s["p"].focus.record(s["rid"])["devs"]) == 1


def test_someone_elses_key_is_refused(s):
    call(s, "/api/focus/guard/email", {"token": s["tok"], "email": MAIL})
    st, _ = call(s, "/api/focus/open", open_body(s, code_of(s["outbox"][0]), who="owner"))
    assert st == 400 and not s["p"].focus.record(s["rid"]).get("devs")


def test_wrong_address_gets_same_answer_and_no_mail(s):
    st, d = call(s, "/api/focus/guard/email", {"token": s["tok"], "email": "other@example.test"})
    st2, d2 = call(s, "/api/focus/guard/email", {"token": s["tok"], "email": MAIL})
    assert st == st2 == 200 and d == d2 and len(s["outbox"]) == 1


def test_proof_is_checked_once_and_code_is_single_use(s):
    call(s, "/api/focus/guard/email", {"token": s["tok"], "email": MAIL})
    code = code_of(s["outbox"][0])
    assert call(s, "/api/focus/open", open_body(s, code))[0] == 200
    assert call(s, "/api/focus/open", open_body(s, code))[0] in (400, 410)

