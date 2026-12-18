"""T165: терминал отвечает 304 без тела, пока вывод не менялся (опрос раз в 1,5 с)."""

import json
import urllib.error
import urllib.request

from test_focus import server as server  # noqa: F401 — фикстура стенда
from test_focus import owner


def get(s, headers=None):
    req = urllib.request.Request(s["base"] + "/api/tty?w=%401", headers={"Cookie": owner(s), **(headers or {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read(), r.headers.get("ETag", "")
    except urllib.error.HTTPError as e:
        return e.code, b"", e.headers.get("ETag", "")


def test_same_output_gives_304_and_change_gives_new_version(server, monkeypatch):  # noqa: F811
    from gas_pult import termwin
    lines = ["строка 1"]
    monkeypatch.setattr(termwin, "history", lambda *a, **k: {"lines": list(lines), "start": 0, "total": len(lines)})
    code, body, tag = get(server)
    assert code == 200 and tag and json.loads(body)["lines"] == ["строка 1"]
    assert get(server, {"If-None-Match": tag})[0] == 304                      # не менялось — тела нет
    lines.append("строка 2")
    code, body, tag2 = get(server, {"If-None-Match": tag})
    assert code == 200 and tag2 != tag and json.loads(body)["lines"] == ["строка 1", "строка 2"]
