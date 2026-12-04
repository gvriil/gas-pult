"""Обмен файлами по ссылке (T072 п.5, 04.12; идея papasan).

Загрузка — токеном API (``Authorization: Bearer``, группа «files», запись): ``POST /api/v1/files?name=…&project=…``,
тело — сам файл. Скачивание — ``GET /f/<id>`` без входа: id — 192 случайных бита (``secrets.token_urlsafe(24)``),
срок 7 дней по умолчанию, отзыв, ``Content-Disposition: attachment`` и ``nosniff``, лимит ``MAX_FILE``.

Файл остаётся в ``<Диск>/<проект>/Входящие`` (как у ``drive_inbox``); в реестре ``files.json`` (0600) — относительный
путь, поэтому реестр с папкой Диска переносится из бэкапа как есть. Журнал ``files-log.jsonl`` (0600, дописывается):
кто, когда, файл, sha256, проект, срок. Запись на Диск — через временный файл и ``os.replace``: оборвалась — ссылки нет,
временный файл убран. Просроченное и отозванное — 410; файл и строки журнала остаются.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path

from gas_pult import drive_inbox
from gas_pult import store as jstore

STORE = "files.json"
LOG = "files-log.jsonl"
MAX_FILE = 50 << 20                        # как MAX_BODY запроса
DEFAULT_DAYS = 7
MAX_DAYS = 30
ID_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")  # token_urlsafe(24) — ровно 32 знака
_NAME_BAD = re.compile(r"[\x00-\x1f/\\]")


def clean_name(name: str) -> str:
    n = _NAME_BAD.sub("_", str(name or "")).strip().lstrip(".")[:120]
    if not n:
        raise ValueError("укажите имя файла: ?name=…")
    return n


class Files:
    def __init__(self, store: Path, log: Path, root: Path | None, clock=time.time):
        self.store, self.log, self.root, self.clock = Path(store), Path(log), root, clock

    # ---------- запись ----------
    def put(self, by, token_id: str, project: str, name: str, data: bytes, days: int = DEFAULT_DAYS) -> dict:
        if not data:
            raise ValueError("файл пустой")
        if len(data) > MAX_FILE:
            raise ValueError(f"файл больше {MAX_FILE >> 20} МБ")
        name = clean_name(name)
        days = int(days or DEFAULT_DAYS)
        if not 1 <= days <= MAX_DAYS:
            raise ValueError(f"срок ссылки — от 1 до {MAX_DAYS} дней")
        base = drive_inbox.project_dir(self.root, project)
        if base is None:
            raise ValueError("папки проекта на Диске нет — файл не принят")
        inbox = base / drive_inbox.INBOX_DIR
        sha = hashlib.sha256(data).hexdigest()
        now = int(self.clock())
        tmp = None
        try:
            inbox.mkdir(exist_ok=True)
            tmp = inbox / f".tmp-{secrets.token_hex(8)}"
            tmp.write_bytes(data)
            final = inbox / f"{time.strftime('%Y-%m-%d', time.localtime(now))}-{name}"
            for k in range(2, 1000):                          # без перезаписи: -2, -3 …
                if not final.exists() and not final.is_symlink():
                    break
                final = inbox / f"{time.strftime('%Y-%m-%d', time.localtime(now))}-{k}-{name}"
            os.replace(tmp, final)
            tmp = None
        except OSError as e:
            raise OSError(f"не записал на Диск: {e}") from e
        finally:
            if tmp is not None:
                with contextlib.suppress(OSError):
                    tmp.unlink()
        fid = secrets.token_urlsafe(24)
        rec = {"rel": final.relative_to(self.root).as_posix(), "name": name, "sha256": sha, "size": len(data),
               "project": project, "by": by, "token": token_id, "created": now, "exp": now + days * 86400,
               "revoked": None}
        with jstore.locked(self.store):
            d = jstore.load(self.store)
            d[fid] = rec
            jstore.save(self.store, d, ensure_ascii=False)
        os.chmod(self.store, 0o600)
        self._log("put", fid, rec)
        return {"id": fid, "url": f"/f/{fid}", "exp": rec["exp"], "sha256": sha, "size": rec["size"], "name": name}

    def revoke(self, by, fid: str) -> bool:
        with jstore.locked(self.store):
            d = jstore.load(self.store)
            rec = d.get(fid)
            if not rec or rec.get("by") != by:
                return False
            rec["revoked"] = int(self.clock())
            jstore.save(self.store, d, ensure_ascii=False)
        self._log("revoke", fid, rec)
        return True

    def listing(self, by) -> list[dict]:
        now = self.clock()
        return [{"id": k, "name": v["name"], "size": v["size"], "sha256": v["sha256"], "project": v["project"],
                 "exp": v["exp"], "state": self._state(v, now)}
                for k, v in jstore.load(self.store).items() if v.get("by") == by]

    # ---------- чтение ----------
    @staticmethod
    def _state(rec: dict, now: float) -> str:
        if rec.get("revoked"):
            return "revoked"
        return "expired" if now >= rec["exp"] else "ok"

    def lookup(self, fid: str) -> tuple[str, dict | None]:
        """("ok" | "gone" | "missing", запись): gone — просрочена или отозвана (410); missing — id неизвестен (404)."""
        if not ID_RE.match(str(fid or "")):
            return "missing", None
        rec = jstore.load(self.store).get(fid)
        if not rec:
            return "missing", None
        return ("ok" if self._state(rec, self.clock()) == "ok" else "gone"), rec

    def path_of(self, rec: dict) -> Path:
        """Путь к файлу; только внутри корня Диска (реестр мог быть подменён)."""
        p = (self.root / rec["rel"]).resolve()
        if not p.is_relative_to(self.root.resolve()):
            raise ValueError("путь вне Диска")
        return p

    def _log(self, event: str, fid: str, rec: dict):
        line = {"at": int(self.clock()), "event": event, "id": fid, "by": rec.get("by"), "token": rec.get("token"),
                "file": rec.get("name"), "sha256": rec.get("sha256"), "project": rec.get("project"),
                "exp": rec.get("exp")}
        fd = os.open(self.log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
