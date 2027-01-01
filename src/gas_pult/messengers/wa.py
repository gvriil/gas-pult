"""WhatsApp — связанное устройство через Baileys на Node (неофициальный способ: см. экран выбора).

Почему Baileys, а не whatsmeow: на сервере пульта есть Node, а Go нет; Baileys ставится одной командой npm в папку
данных (без сборки), версия зафиксирована (``messengers.BAILEYS``). Node-процесс ``wa_bridge.mjs`` живёт, пока живёт
мост (``host.py``), и выходит вместе с ним — по простою.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import shutil
import sys
import time
from pathlib import Path

from gas_pult import jsonl
from gas_pult import messengers as M

SCRIPT = Path(__file__).with_name("wa_bridge.mjs")
NODE_HEAP = "--max-old-space-size=160"          # мост не спит (всегда подключён): память Node ограничена, замер ≈ 69 МБ
LINE_MAX = 1 << 24                              # длиннее одно событие не бывает: история идёт по 100 сообщений
# Коды закрытия соединения WhatsApp → понятный текст (человеку — не «нет связи»).
CLOSE = {"405": "WhatsApp не принял версию клиента (405) — пульт обновит компонент; повторите через минуту",
         "401": "WhatsApp отвязал это устройство — привяжите заново", "403": "WhatsApp отказал в доступе (403)",
         "408": "WhatsApp не ответил вовремя — проверьте сеть сервера и повторите",
         "428": "соединение с WhatsApp закрылось — повторите",
         "440": "этот вход WhatsApp открыт ещё где-то (второй пульт, браузер или компьютер) — пульт остановил "
                "переподключение, чтобы не выбивать его; закройте лишнее и нажмите «Переподключить»",
         "500": "WhatsApp отклонил вход (500) — повторите позже",
         "503": "WhatsApp временно недоступен — повторите позже"}


def why_closed(reason: str) -> str:
    return CLOSE.get(str(reason), f"WhatsApp закрыл соединение (код {reason or 'неизвестен'})")


class WhatsApp:
    OPS = ("status", "link", "pair", "chats", "messages", "inbox", "reconnect", "download")

    def __init__(self, d: Path, node: str, mods: Path):
        self.d, self.node, self.mods = d, node, mods
        self.auth = d / "auth"
        self.proc, self.reader, self.qr, self.open = None, None, "", False
        self.started, self.waits, self.closed = 0.0, {}, ""
        self.scanned = False

    def _linked(self) -> bool:
        return bool(M.account("whatsapp")) and (self.auth / "creds.json").is_file()

    def _drop_failed_auth(self):
        """Неудачная привязка (номер в ``creds.json`` есть, ``account.json`` нет) мешает новой попытке: стираем вход
        и начинаем с чистого листа. Привязанный аккаунт (account.json) — не трогаем."""
        if not M.account("whatsapp") and (self.auth / "creds.json").is_file():
            shutil.rmtree(self.auth, ignore_errors=True)

    def _conflict_left(self) -> float:
        """Сколько секунд ещё не подключаемся после «440» (другой вход держит этот аккаунт); 0 — можно."""
        st = M.link_state(self.d)
        if st.get("state") != "conflict":
            return 0.0
        return max(0.0, float(st.get("at") or 0) + M.CONFLICT_COOLDOWN - time.time())

    async def _spawn(self, fresh: bool = False, force: bool = False):
        if self.proc and self.proc.returncode is None:
            return
        if not force and (left := self._conflict_left()):
            self.closed = "440"
            raise RuntimeError(why_closed("440") + f" (автоповтор через {int(left // 60) + 1} мин)")
        if force:
            M.set_link_state(self.d)
        if fresh:
            self._drop_failed_auth()
        self.auth.mkdir(exist_ok=True, mode=0o700)
        script = self.mods / SCRIPT.name                # рядом с node_modules: так Node найдёт Baileys
        if not script.is_file() or script.read_bytes() != SCRIPT.read_bytes():
            shutil.copyfile(SCRIPT, script)
        self.proc = await asyncio.create_subprocess_exec(
            self.node, NODE_HEAP, str(script), str(self.auth), cwd=str(self.mods), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=None, limit=LINE_MAX)     # stderr — в host.log рядом с мостом
        self.started, self.qr, self.open, self.closed = time.monotonic(), "", False, ""
        self.scanned = False
        self.reader = asyncio.ensure_future(self._read())

    ROW = ("id", "chat", "name", "from", "me", "ts", "text", "kind", "file", "sender", "media")

    @staticmethod
    def _row(ev: dict) -> dict:
        """Строка входящих из события моста: свои (``me``) и без текста (голосовое, фото, файл, кружок — с видом и
        подписью-заменой) тоже; ``media`` — для скачивания по запросу, наружу не отдаётся (``public_row``)."""
        row = {k: ev.get(k) for k in WhatsApp.ROW if ev.get(k) not in (None, "", {})}
        kind = str(row.get("kind") or "text")
        row["text"] = str(row.get("text") or "") or M.placeholder(kind, row.get("file"))
        if not row.get("me"):
            row.pop("me", None)
        return row

    async def _read(self):
        """События моста. Ни слишком длинная строка, ни сбой на одном событии чтение не останавливают: раньше после
        любой ошибки мост молча переставал слышать сообщения, а в пульте оставался «подключён»."""
        while True:
            try:
                line = await self.proc.stdout.readline()
            except ValueError:                          # длиннее LINE_MAX — пропускаем её, а не всё остальное
                continue
            if not line:
                break
            if (ev := jsonl.parse(line)) is None:
                continue
            try:
                self._event(ev)
            except Exception as e:                      # только вид события и ошибки: текстов в логе нет
                print(f"whatsapp: событие «{ev.get('ev')}» пропущено: {type(e).__name__}", file=sys.stderr, flush=True)

    def _event(self, ev: dict) -> None:
        kind = ev.get("ev")
        if kind == "qr":
            self.qr = str(ev.get("qr") or "")
        elif kind == "scanned":
            self.scanned, self.qr = True, ""
        elif kind == "open":
            self.open, self.qr, self.scanned = True, "", False
            M.write_private(self.d / "account.json",
                            json.dumps({"connected": True, "who": M.mask(str(ev.get("who") or ""))}))
        elif kind == "msg":
            M.inbox_append(self.d, [self._row(ev)])
        elif kind == "history":                         # недавняя история: до 30 сообщений на чат за 14 дней
            M.inbox_append(self.d, [self._row(x) for x in ev.get("items") or [] if isinstance(x, dict)])
        elif kind == "names":
            M.names_add(self.d, ev.get("list") or [])
        elif kind == "phones":
            M.phones_add(self.d, ev.get("list") or [])
        elif kind in ("sent", "pair", "downloaded") and (fut := self.waits.pop(str(ev.get("rid")), None)) \
                and not fut.done():
            fut.set_result(ev)
        elif kind == "close" and ev.get("reason") != "logged_out":
            self.closed = str(ev.get("reason") or "")
            self.open = False
            if self.closed == "440":                    # вход занят другим: стоп и честный статус, а не цикл раз в 3 с
                M.set_link_state(self.d, "conflict", code="440")
        elif kind == "close" and ev.get("reason") == "logged_out":       # телефон отвязал устройство
            (self.d / "account.json").unlink(missing_ok=True)
            shutil.rmtree(self.auth, ignore_errors=True)
            self.open = False

    async def start(self):
        if self._linked():                              # привязан — сразу на связь: входящие придут сами
            try:
                await self._spawn()
            except RuntimeError:                        # «440» недавно: ждём команды человека, мост при этом живёт
                pass

    async def stop(self):
        if self.proc and self.proc.returncode is None:
            self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(), 5)
            except TimeoutError:
                self.proc.kill()

    async def status(self) -> dict:
        return {"linked": self._linked(), "open": self.open, "qr": bool(self.qr)}

    async def reconnect(self) -> dict:
        """«Переподключить» после «440»: человек закрыл лишний вход — подключаемся снова, ограничение снимается."""
        if not self._linked():
            raise RuntimeError("WhatsApp не привязан — привяжите устройство")
        if self.proc and self.proc.returncode is None and self.open:
            return {"open": True}
        await self._spawn(force=True)
        until = time.monotonic() + 20
        while time.monotonic() < until and not self.open:
            if self.proc.returncode is not None:
                raise RuntimeError(self._why())
            await asyncio.sleep(0.2)
        return {"open": self.open}

    def _why(self) -> str:
        return why_closed(self.closed) if self.closed else "мост WhatsApp завершился — подробности в host.log"

    async def link(self) -> dict:
        """QR для привязки: строка Baileys (панель рисует картинку). Привязан — ``linked``."""
        if self._linked() and self.open:
            return {"linked": True}
        await self._spawn(fresh=True)
        until = time.monotonic() + 25
        while time.monotonic() < until:
            if self.open:
                return {"linked": True}
            if self.scanned:                            # отсканировали: ждём, пока WhatsApp завершит связывание
                return {"scanned": True}
            if self.qr:
                return {"uri": self.qr}
            if self.proc.returncode is not None or self.closed:
                raise RuntimeError(self._why())
            await asyncio.sleep(0.2)
        raise RuntimeError("WhatsApp не выдал QR за 25 секунд — попробуйте ещё раз")

    async def pair(self, phone: str = "") -> dict:
        """Вход по коду на этом же телефоне: номер → код из 8 знаков → ввести в WhatsApp («Связанные устройства» →
        «Привязать по номеру телефона»). Код не секрет входа: без подтверждения в приложении ничего не привязывается."""
        digits = "".join(c for c in str(phone) if c.isdigit())
        if not 8 <= len(digits) <= 15:
            raise ValueError("номер — с кодом страны, например +7 999 123-45-67")
        if self._linked() and self.open:
            return {"linked": True}
        await self._spawn(fresh=True)
        until = time.monotonic() + 15
        while time.monotonic() < until and not (self.qr or self.open):   # Baileys готов принять запрос кода
            if self.proc.returncode is not None or self.closed:
                raise RuntimeError(self._why())
            await asyncio.sleep(0.2)
        if not (self.qr or self.open):
            raise RuntimeError("WhatsApp не ответил за 15 секунд — повторите")
        rid = secrets.token_hex(4)
        fut = asyncio.get_running_loop().create_future()
        self.waits[rid] = fut
        self.proc.stdin.write((json.dumps({"op": "pair", "phone": digits, "rid": rid}) + "\n").encode())
        await self.proc.stdin.drain()
        ev = await asyncio.wait_for(fut, 30)
        if ev.get("error"):
            raise RuntimeError("WhatsApp не выдал код: " + str(ev["error"]))
        code = str(ev.get("code") or "")
        return {"code": f"{code[:4]}-{code[4:]}" if len(code) == 8 else code}

    async def _fresh(self, strict: bool = False):
        """Только что запустились — дать WhatsApp пару секунд дослать то, что пришло, пока мост спал. «440» недавно:
        чтение отдаёт сохранённое (без подключения), отправка (``strict``) — отказ с причиной."""
        try:
            await self._spawn()
        except RuntimeError:
            if strict or self.closed != "440":
                raise
            return
        wait = 4 - (time.monotonic() - self.started)
        if wait > 0:
            await asyncio.sleep(wait)

    async def inbox(self, since: float = 0) -> dict:
        if self._linked():
            await self._fresh()
        return {"items": [M.public_row(x) for x in M.inbox_read(self.d, float(since))]}

    async def chats(self, limit: int = 40) -> dict:
        await self.inbox()
        names, seen = M.names_read(self.d), {}
        for x in M.inbox_read(self.d):
            c = seen.setdefault(x["chat"], {"id": x["chat"], "name": "", "last": 0})
            c["last"] = max(c["last"] or 0, x.get("ts") or 0)
            c["said"] = c.get("said") or ("" if x.get("me") else x.get("name") or "")
        out = []
        for c in seen.values():
            kind = "group" if c["id"].endswith("@g.us") else "user"
            out.append({"id": c["id"], "name": M.chat_label(c["id"], names, c["said"] if kind == "user" else ""),
                        "kind": kind, "last": c["last"]})
        return {"chats": sorted(out, key=lambda c: -(c["last"] or 0))[:int(limit)]}

    async def messages(self, chat: str = "", limit: int = 30) -> dict:
        await self.inbox()
        names = M.names_read(self.d)
        out = [{**M.public_row(x), "chat_name": M.chat_label(x["chat"], names, x.get("name") or "")}
               for x in M.inbox_read(self.d, chat=str(chat))[-int(limit):]]
        return {"messages": out}

    async def download(self, chat: str, id: str) -> dict:
        """Вложение сообщения (фото, голосовое, файл, кружок) — на диск по запросу: ``media/`` моста, 0700/0600, не
        больше ``M.MEDIA_MAX``. Уже скачанное отдаём без повторной загрузки. Тексты и содержимое в лог не идут."""
        row = next((x for x in reversed(M.inbox_read(self.d, chat=str(chat))) if str(x.get("id")) == str(id)), None)
        if not row or not row.get("media"):
            raise RuntimeError("у сообщения нет вложения или оно не сохранено")
        file = row.get("file") or {}
        path = M.media_path(self.d, str(id), file)
        info = {"path": str(path), "name": file.get("name") or path.name, "mime": file.get("mime") or "",
                "kind": row.get("kind")}
        if path.exists():
            return {**info, "size": path.stat().st_size, "cached": True}
        if int(file.get("size") or 0) > M.MEDIA_MAX:
            raise RuntimeError(M.too_big_text(int(file["size"])))
        await self._fresh(strict=True)
        if not self.open:
            raise RuntimeError("WhatsApp не на связи — попробуйте через минуту")
        path.parent.mkdir(exist_ok=True, mode=0o700)
        rid = secrets.token_hex(4)
        fut = asyncio.get_running_loop().create_future()
        self.waits[rid] = fut
        key = {"remoteJid": str(chat), "id": str(id), "fromMe": bool(row.get("me"))}
        self.proc.stdin.write((json.dumps({"op": "download", "rid": rid, "media": row["media"], "key": key,
                                           "path": str(path), "max": M.MEDIA_MAX}) + "\n").encode())
        await self.proc.stdin.drain()
        ev = await asyncio.wait_for(fut, 120)
        if ev.get("error") == "too_big":
            raise RuntimeError(M.too_big_text(int(ev.get("size") or 0)))
        if ev.get("error"):
            path.unlink(missing_ok=True)
            raise RuntimeError("WhatsApp не отдал файл: " + str(ev["error"]))
        return {**info, "size": int(ev.get("size") or 0)}

    async def send(self, params: dict) -> dict:
        await self._fresh(strict=True)
        if not self.open:
            raise RuntimeError("WhatsApp не на связи — попробуйте через минуту")
        rid = secrets.token_hex(4)
        fut = asyncio.get_running_loop().create_future()
        self.waits[rid] = fut
        self.proc.stdin.write((json.dumps({"op": "send", "to": str(params["chat"]), "text": str(params["text"]),
                                           "rid": rid}, ensure_ascii=False) + "\n").encode())
        await self.proc.stdin.drain()
        ev = await asyncio.wait_for(fut, 30)
        if ev.get("error"):
            raise RuntimeError("WhatsApp: " + str(ev["error"]))
        return {"ok": True, "sent": True, "message_id": str(ev.get("id") or "")}
