"""T072 п.5 (04.12): обмен файлами по ссылке. Загрузка — токеном API (Bearer, группа «files», запись), скачивание —
`GET /f/<id>` без входа: id ≥128 бит, срок 7 дней, отзыв, attachment + nosniff, лимит размера. Файл лежит в
`<Диск>/<проект>/Входящие`; журнал JSONL 0600 (кто, когда, файл, sha256, проект, срок)."""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

import pytest
from test_api_v1 import issue
from test_project_chats import server  # noqa: F401

from gas_pult import fileshare


@pytest.fixture
def drive(tmp_path, monkeypatch):
    root = tmp_path / "drive"
    (root / "proj").mkdir(parents=True)
    monkeypatch.setenv("GAS_PULT_DRIVE_ROOT", str(root))
    return root


def http(base, path, data=None, tok="", method=None, headers=None):
    h = dict(headers or {})
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    req = urllib.request.Request(base + path, data, h, method=method)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def token(p, base, **kw):
    return issue(base, p.auth.issue(1), write=True, groups=["files"], **kw)["token"]


def put(base, tok, name="отчёт.txt", body=b"hello", project="proj", extra=""):
    qs = f"name={urllib.request.quote(name)}&project={urllib.request.quote(project)}{extra}"
    code, raw, _ = http(base, f"/api/v1/files?{qs}", body, tok, "POST", {"Content-Type": "application/octet-stream"})
    return code, (json.loads(raw) if raw[:1] == b"{" else raw)


def test_upload_then_download_sha256_and_headers(server, drive):  # noqa: F811
    p, base, *_ = server
    tok = token(p, base)
    body = os.urandom(5000)
    code, d = put(base, tok, "a b.bin", body)
    assert code == 200 and len(d["id"]) >= 22 and d["sha256"] == hashlib.sha256(body).hexdigest()
    assert d["url"] == f"/f/{d['id']}" and 6.9 * 86400 < d["exp"] - time.time() <= 7 * 86400 + 5
    code, got, h = http(base, d["url"])                                  # без входа и без токена
    assert code == 200 and got == body and hashlib.sha256(got).hexdigest() == d["sha256"]
    assert h["Content-Disposition"].startswith("attachment") and h["X-Content-Type-Options"] == "nosniff"
    assert h["Content-Type"] == "application/octet-stream" and h["Referrer-Policy"] == "no-referrer"
    inbox = drive / "proj" / "Входящие"
    assert [f.read_bytes() for f in inbox.iterdir()] == [body]           # файл остался на Диске в папке проекта
    log = (p.cfg.data / fileshare.LOG).read_text().splitlines()
    rec = json.loads(log[0])
    assert rec["event"] == "put" and rec["sha256"] == d["sha256"] and rec["project"] == "proj"
    assert rec["exp"] == d["exp"]
    assert {"at", "by", "file", "id"} <= set(rec) and d["id"] not in json.dumps(rec.get("token", ""))
    for f in (fileshare.LOG, fileshare.STORE):
        assert os.stat(p.cfg.data / f).st_mode & 0o777 == 0o600


def test_auth_scopes(server, drive):  # noqa: F811
    p, base, *_ = server
    assert put(base, "", "x.txt")[0] == 401                               # без токена
    assert put(base, "gpa_wrongtoken", "x.txt")[0] == 401                  # чужой токен
    ro = issue(base, p.auth.issue(1), groups=["files"])["token"]          # только чтение
    assert put(base, ro, "x.txt")[0] == 403
    other = issue(base, p.auth.issue(1), write=True, groups=["tasks"])["token"]   # запись, но без группы «files»
    assert put(base, other, "x.txt")[0] == 403
    assert http(base, "/f/" + "A" * 32)[0] == 404                         # неизвестный id
    assert not any((drive / "proj" / "Входящие").glob("*")) if (drive / "proj" / "Входящие").exists() else True


def test_expired_and_revoked_410_file_and_log_stay(server, drive):  # noqa: F811
    p, base, *_ = server
    tok = token(p, base)
    code, d = put(base, tok, "a.txt", b"data", extra="&ttl_days=1")
    code, d2 = put(base, tok, "b.txt", b"data2")
    reg = p.cfg.data / fileshare.STORE
    data = json.loads(reg.read_text())
    data[d["id"]]["exp"] = int(time.time()) - 5                           # срок вышел
    reg.write_text(json.dumps(data))
    assert http(base, d["url"])[0] == 410
    code, _raw, _ = http(base, "/api/v1/files/revoke", json.dumps({"id": d2["id"]}).encode(), tok, "POST",
                        {"Content-Type": "application/json"})
    assert code == 200 and http(base, d2["url"])[0] == 410                # отозвана
    assert len(list((drive / "proj" / "Входящие").iterdir())) == 2        # файлы на Диске остались
    events = [json.loads(x)["event"] for x in (p.cfg.data / fileshare.LOG).read_text().splitlines()]
    assert events.count("put") == 2 and "revoke" in events               # журнал остался


def test_failed_write_gives_no_link(server, drive, monkeypatch):  # noqa: F811
    p, base, *_ = server
    tok = token(p, base)

    def boom(*a, **k):
        raise OSError("Диск недоступен")
    monkeypatch.setattr(fileshare.os, "replace", boom)
    code, d = put(base, tok, "a.txt", b"data")
    assert code >= 400 and "url" not in d
    assert not (p.cfg.data / fileshare.STORE).exists() or json.loads((p.cfg.data / fileshare.STORE).read_text()) == {}
    inbox = drive / "proj" / "Входящие"
    assert not inbox.exists() or not any(inbox.iterdir())                 # временный файл убран


def test_limits_and_bad_project(server, drive):  # noqa: F811
    p, base, *_ = server
    tok = token(p, base)
    assert put(base, tok, "a.txt", b"x", project="нет-такого")[0] == 400
    assert put(base, tok, "a.txt", b"x", project="../etc")[0] == 400
    assert put(base, tok, "", b"x")[0] == 400
    assert put(base, tok, "a.txt", b"", )[0] == 400                      # пустой файл
    assert put(base, tok, "a.txt", b"x" * (fileshare.MAX_FILE + 1))[0] in (400, 413)


def test_restore_from_backup(server, drive, tmp_path):  # noqa: F811
    p, base, *_ = server
    tok = token(p, base)
    _code, d = put(base, tok, "a.txt", b"backup-me")
    files = fileshare.Files(tmp_path / "restored" / fileshare.STORE, tmp_path / "restored" / fileshare.LOG, drive)
    (tmp_path / "restored").mkdir()
    (tmp_path / "restored" / fileshare.STORE).write_bytes((p.cfg.data / fileshare.STORE).read_bytes())   # из бэкапа
    state, rec = files.lookup(d["id"])
    assert state == "ok" and files.path_of(rec).read_bytes() == b"backup-me"
