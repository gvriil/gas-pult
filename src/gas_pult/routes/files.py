"""Маршруты «Обмен файлами» (T072 п.5, ``fileshare.py``): загрузка файла по токену API, список и отзыв ссылок.

Вызываются только через ``/api/v1/files*`` (``H.v1_call``: токен, группа «files», запись) и обычной панелью владельца.
Скачивание — ``GET /f/<id>`` без входа: в ``webapp`` (``H.files_download``), не здесь. Права — ``access.py`` (``V1_*``).
"""

import urllib.parse

from gas_pult import drive_inbox, fileshare


def _files(self):
    panel = self.panel
    return fileshare.Files(panel.cfg.data / fileshare.STORE, panel.cfg.data / fileshare.LOG,
                           drive_inbox.drive_root(panel.cfg.drive_root))


def files_upload(self):
    """POST /api/files?name=…&project=…&ttl_days=7 — тело запроса — сам файл; в ответе ссылка ``/f/<id>``"""
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
    f = _files(self)
    if f.root is None:
        raise ValueError("Диск не подключён — обмен файлами выключен")
    data = self.body(fileshare.MAX_FILE + 1)
    token = (getattr(self, "apitok", None) or {}).get("id", "")
    return f.put(self.who()[2], token, str(q.get("project") or ""), str(q.get("name") or ""), data,
                 int(q.get("ttl_days") or fileshare.DEFAULT_DAYS))


def files_list(self, q: dict):
    """GET /api/files — свои ссылки: имя, размер, sha256, срок, состояние"""
    return {"files": _files(self).listing(self.who()[2])}


def files_revoke(self, b: dict):
    """POST /api/files/revoke — отозвать свою ссылку (файл на Диске остаётся)"""
    return {"ok": _files(self).revoke(self.who()[2], str(b.get("id") or ""))}


GET = {"/api/files": files_list}
POST = {"/api/files/revoke": files_revoke}
POST_RAW = {"/api/files": files_upload}
