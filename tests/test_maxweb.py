"""#1007: личный MAX как веб-устройство по QR (maxweb.py) — на имитации PyMax (QR проверен с сервера вручную)."""

import asyncio
import sys
import types
from pathlib import Path

import pytest

from gas_pult import messengers as M
from gas_pult.messengers import maxweb, panel


class Name:
    def __init__(self, name):
        self.name = name


class User:
    def __init__(self, uid, name):
        self.id, self.names = uid, [Name(name)]


class Chat:
    def __init__(self, cid, title=None, participants=None):
        self.id, self.title, self.participants, self.last_event_time = cid, title, participants or {}, 1_800_000_000_000


class Msg:
    def __init__(self, mid, chat, sender, text, time):
        self.id, self.chat_id, self.sender, self.text, self.time = mid, chat, sender, text, time


class ChatsAPI:
    """Список чатов постранично: вход отдаёт первую порцию, остальные — fetch_chats(marker)."""

    def __init__(self):
        self.rest = [[Chat(8, None, {1: 0, 11: 0}), Chat(9, "Поставщики")], [Chat(10, None, {1: 0, 12: 0})], []]
        self.markers = []

    async def fetch_chats(self, marker=None):
        self.markers.append(marker)
        return self.rest.pop(0) if self.rest else []


class UsersAPI:
    async def get_users(self, ids):
        return [User(i, {11: "Григорий Ч.", 12: "Мария С."}[i]) for i in ids if i in (11, 12)]


class API:
    def __init__(self):
        self.sent = []

    async def fetch_history(self, chat_id, backward=40):
        return [Msg(2, chat_id, 1, "ок", 1_800_000_020_000), Msg(1, chat_id, 7, "привет", 1_800_000_010_000)]

    async def send_message(self, chat_id, text):
        self.sent.append((chat_id, text))


class FakeWebClient:
    scan_after = 0.3                                      # «человек отсканировал QR» через столько секунд
    last = None

    def __init__(self, session_name="", work_dir="", qr_provider=None, extra_config=None):
        self.qr_provider, self.handlers, self.work_dir = qr_provider, {}, work_dir
        self.me = types.SimpleNamespace(contact=User(1, "Борис Л"))          # как Profile: id внутри contact
        self.contacts = [User(7, "Анна К.")]
        self.chats = [Chat(5, None, {1: 0, 7: 0}), Chat(6, "Кафе-чат")]
        self._app = types.SimpleNamespace(api=types.SimpleNamespace(messages=API(), chats=ChatsAPI(), users=UsersAPI()))
        FakeWebClient.last = self

    def on_start(self):
        return lambda f: self.handlers.setdefault("start", f) or f

    def on_message(self):
        return lambda f: self.handlers.setdefault("message", f) or f

    async def start(self):
        db = Path(self.work_dir) / "session.db"
        if not db.is_file():                              # как PyMax: вход действует — QR не просит
            await self.qr_provider.show_qr("https://max.ru/:auth/track-1")
            await asyncio.sleep(self.scan_after)
            db.write_text("сессия")                       # как PyMax после входа
        await self.handlers["start"](self)
        await self.handlers["message"](Msg(9, 5, 7, "можно столик?", 1_800_000_030_000), self)
        await asyncio.sleep(3600)

    async def close(self):
        pass


@pytest.fixture
def fake_pymax(monkeypatch):
    mod = types.ModuleType("pymax")
    mod.WebClient, mod.ExtraConfig = FakeWebClient, lambda **k: None
    monkeypatch.setitem(sys.modules, "pymax", mod)


def test_qr_then_linked_read_history_inbox_and_send(fake_pymax):
    d = M.svc_dir("maxweb")

    async def go():
        b = maxweb.MaxWeb(d)
        first = await b.link()
        await asyncio.sleep(0.6)
        second = await b.link()
        await b.stop()                                     # мост уснул по простою…
        b2 = maxweb.MaxWeb(d)
        await b2.start()                                   # …и проснулся по запросу: chats ждёт «на связи»
        b = b2
        chats, hist = await b.chats(), await b.messages("5")
        await b.send({"chat": "5", "text": "Да, на 19:00"})
        sent = FakeWebClient.last._app.api.messages.sent
        await b.stop()
        return first, second, chats, hist, sent
    first, second, chats, hist, sent = asyncio.run(go())
    assert first == {"uri": "https://max.ru/:auth/track-1"} and second == {"linked": True}
    names = {c["id"]: c["name"] for c in chats["chats"]}
    assert names == {"5": "Анна К.", "6": "Кафе-чат", "8": "Григорий Ч.", "9": "Поставщики", "10": "Мария С."}
    assert all(m is not None for m in FakeWebClient.last._app.api.chats.markers[:1])      # листаем страницами
    assert [m["from"] for m in hist["messages"]] == ["Анна К.", "Вы"] and hist["messages"][0]["text"] == "привет"
    assert sent == [(5, "Да, на 19:00")]
    assert any(x["text"] == "можно столик?" and x["from"] == "Анна К." for x in M.inbox_read(d))
    assert M.account("maxweb")["connected"]


def test_catalog_card_and_disconnect_keeps_history(fake_pymax):
    ids = {c["id"]: c for c in M.CATALOG}
    assert ids["maxweb"]["kind"] == "risk" and "maxweb" in M.SERVICES
    card = M.card("maxweb")
    assert card["post"] == ["link"] and card["poll"] == 5
    d = M.svc_dir("maxweb")
    (d / "work").mkdir()
    (d / "work" / "session.db").write_text("x")
    M.write_private(d / "account.json", "{}")
    M.inbox_append(d, [{"id": "1", "chat": "5", "ts": 1, "text": "x"}])
    M.disconnect("maxweb")
    assert not (d / "work").exists() and not (d / "account.json").exists()          # вход стёрт
    assert (d / "inbox.jsonl").is_file()                                           # переписка осталась


def test_link_endpoint_gives_qr_and_open_link(monkeypatch):
    M.consent("maxweb", 1, True)
    monkeypatch.setattr(M, "call", lambda svc, op, **k: {"uri": "https://max.ru/:auth/abc"})
    r = panel.post("/api/messengers/link", {"svc": "maxweb"}, 1)
    assert r["qr"].startswith("data:image/png") and r["open"] == "https://max.ru/:auth/abc"


def test_inbox_catches_up_while_bridge_slept(fake_pymax):
    """Мост спал и живых сообщений не слышал: inbox докачивает свежее по чатам с событием после since, без дублей."""
    d = M.svc_dir("maxweb")

    async def go():
        b = maxweb.MaxWeb(d)
        await b.link()
        await asyncio.sleep(0.6)
        first = await b.inbox(since=1_700_000_000)
        second = await b.inbox(since=1_700_000_000)
        await b.stop()
        return first, second
    first, second = asyncio.run(go())
    texts = [x["text"] for x in first["items"]]
    assert "привет" in texts and "ок" in texts                          # свои («ок» от me.id=1) теперь сохраняются…
    mine = next(x for x in first["items"] if x["text"] == "ок")
    assert mine["me"] is True and mine["from"] == "Вы"                  # …с пометкой «своё» (в «Сегодня» их нет)
    assert len(second["items"]) == len(first["items"])                  # повторный запрос — без дублей


class Att:
    def __init__(self, kind, **kw):
        self.type = types.SimpleNamespace(value=kind)
        self.__dict__.update(kw)


def test_row_keeps_own_and_attachment_messages_with_kind_and_placeholder(fake_pymax):
    d = M.svc_dir("maxweb")
    b = maxweb.MaxWeb(d)
    b.client = FakeWebClient()                                          # свой id = 1
    m = Msg(20, 5, 7, "", 1_800_000_040_000)
    m.attaches = [Att("CONTROL"), Att("AUDIO", duration=12000)]         # служебное пропускаем; голосовое в мс
    r = b._row(m)
    assert r["kind"] == "voice" and r["text"] == "[голосовое, 0:12]" and r["file"] == {"seconds": 12}
    assert "me" not in r
    f = Msg(21, 5, 1, "", 1_800_000_041_000)
    f.attaches = [Att("FILE", name="смета.pdf", size=2048)]
    r = b._row(f)
    assert r["kind"] == "file" and r["text"] == "[файл: смета.pdf]" and r["me"] is True and r["from"] == "Вы"
    p = Msg(22, 5, 7, "Смотри", 1_800_000_042_000)
    p.attaches = [Att("PHOTO")]
    assert b._row(p)["text"] == "Смотри" and b._row(p)["kind"] == "image"          # подпись сохранена
    assert b._row(Msg(23, 5, 7, "", 1_800_000_043_000)) is None                      # пустое служебное — нет строки
    assert maxweb.attach_info(types.SimpleNamespace(attaches=[Att("CONTROL")])) == ("text", {})


def test_linked_session_reconnects_with_growing_pause_after_a_drop(fake_pymax, monkeypatch):
    """Мост не спит, значит и обрыв сети надо пережить самому: привязанный вход подключается заново, а в процессе QR
    (не привязан) повторов нет."""
    d = M.svc_dir("maxweb")
    M.write_private(d / "account.json", '{"connected": true, "who": "***"}')
    (d / "work").mkdir(exist_ok=True)
    (d / "work" / "session.db").write_text("сессия")
    starts = []

    class Flaky(FakeWebClient):
        async def start(self):
            starts.append(1)
            if len(starts) == 1:
                raise RuntimeError("сеть пропала")
            await self.handlers["start"](self)
            await asyncio.sleep(3600)
    sys.modules["pymax"].WebClient = Flaky
    monkeypatch.setattr(maxweb.MaxWeb, "RETRY", (0.05, 0.1))

    async def go():
        b = maxweb.MaxWeb(d)
        await b.start()
        for _ in range(60):
            if b.ready:
                break
            await asyncio.sleep(0.05)
        ok = b.ready
        await b.stop()
        return ok
    assert asyncio.run(go()) is True and len(starts) == 2                # упал один раз, подключился заново


# ---------- MAX сам отозвал вход ----------
# Было (журнал моста, декабрь 2026): мост сам просил у MAX новый код раз за разом, хотя их никто не видел, а карточке
# до пяти минут отдавал уже просроченный. Теперь: один раз понял, записал «нужен вход» и ждёт человека.

class RevokedClient(FakeWebClient):
    """MAX отозвал вход: файл сессии на месте, но библиотека просит новый QR. Код никто не сканирует — он истекает."""
    asked, lives = 0, 0.2

    async def start(self):
        RevokedClient.asked += 1
        await self.qr_provider.show_qr(f"https://max.ru/:auth/again-{RevokedClient.asked}")
        await asyncio.sleep(self.lives)
        raise RuntimeError("QR authentication expired")


@pytest.fixture
def revoked(fake_pymax, monkeypatch):
    M.consent("maxweb", 1, True)
    d = M.svc_dir("maxweb")
    M.write_private(d / "account.json", '{"connected": true, "who": "***"}')
    (d / "work").mkdir(exist_ok=True)
    (d / "work" / "session.db").write_text("сессия")
    M.inbox_append(d, [{"id": "1", "chat": "5", "ts": 1_800_000_000, "from": "Анна К.", "text": "накопленное"}])
    monkeypatch.setattr(sys.modules["pymax"], "WebClient", RevokedClient)
    monkeypatch.setattr(maxweb.MaxWeb, "RETRY", (0.05, 0.05))
    monkeypatch.setattr(RevokedClient, "asked", 0)
    return d


def test_revoked_login_is_noticed_once_and_bridge_stops_asking_for_codes(revoked, capfd):
    async def go():
        b = maxweb.MaxWeb(revoked)
        await b.start()
        await asyncio.sleep(0.8)                          # код истёк давно: раньше к этому времени было бы 3–4 запроса
        asked, st = RevokedClient.asked, await b.status()
        t0 = asyncio.get_running_loop().time()
        with pytest.raises(RuntimeError, match="вход в MAX слетел"):
            await b.chats()                               # чаты не ждут 30 секунд — ответ сразу и по делу
        quick = asyncio.get_running_loop().time() - t0
        kept = [x["text"] for x in (await b.inbox(0))["items"]]
        again = maxweb.MaxWeb(revoked)                    # сервер перезапустился: кодов по-прежнему не просим
        await again.start()
        await asyncio.sleep(0.2)
        await b.stop()
        return asked, st, quick, kept, again.task
    asked, st, quick, kept, task = asyncio.run(go())
    assert asked == 1 and RevokedClient.asked == 1 and task is None
    assert st["linked"] is False and st["ready"] is False and st["qr"] is False
    assert M.link_state(revoked)["state"] == "login" and quick < 0.5
    assert kept == ["накопленное"] and M.account("maxweb")["connected"]          # переписка и запись входа на месте
    log = capfd.readouterr().err
    assert log.count("MAX отозвал вход") == 1 and "maxweb inbox" not in log      # в журнале — одна строка


def test_login_again_gives_a_live_code_each_time_and_clears_the_mark(revoked):
    async def go():
        b = maxweb.MaxWeb(revoked)
        await b.start()
        await asyncio.sleep(0.5)                          # «вход слетел», код истёк
        first = await b.link()                            # человек нажал «Войти заново»
        same = await b.link()                             # опрос карточки, пока код живой: тот же
        await asyncio.sleep(0.4)
        second = await b.link()                           # код истёк — сразу новый, а не просроченный
        await asyncio.sleep(0.4)
        sys.modules["pymax"].WebClient = FakeWebClient    # теперь код отсканируют
        third = await b.link()
        await asyncio.sleep(0.6)
        done = await b.link()
        st = await b.status()
        names = [c["name"] for c in (await b.chats())["chats"]]
        await b.stop()
        return first, same, second, third, done, st, names
    first, same, second, third, done, st, names = asyncio.run(go())
    assert first == same == {"uri": "https://max.ru/:auth/again-2"}
    assert second == {"uri": "https://max.ru/:auth/again-3"}
    assert third == {"uri": "https://max.ru/:auth/track-1"} and done == {"linked": True}
    assert st["linked"] and st["ready"] and "Анна К." in names
    assert M.link_state(revoked) == {}                    # «нужен вход» снят
