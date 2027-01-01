"""Общее для всех тестов: tmux — только свой, по короткому сокету; боевой сервер владельца тесты не видят."""

import os
import shutil
import sys
import tempfile
from pathlib import Path

import heavy_lock

# тесты грузят сценарии tests/e2e/*.py как модули — им нужен tests/e2e/_onebrowser.py
sys.path.insert(0, str(Path(__file__).resolve().parent / "e2e"))
import pytest


def pytest_configure(config):
    """С ``-n`` замок берёт управляющий процесс (он знает, что прогон тяжёлый); рабочие наследуют «замок наш».
    Раньше его брал каждый рабочий — они ждали друг друга по одному, и прогон выглядел зависшим (29.12)."""
    if hasattr(config, "workerinput") or not getattr(config.option, "numprocesses", None):
        return
    if not heavy_lock.xdist_heavy(config.args, config.option.collectonly):   # точечный прогон — без очереди
        return
    heavy_lock.hold("pytest", f"xdist -n {config.option.numprocesses}, {os.getcwd()}")


def pytest_collection_finish(session):
    """Полный прогон — один на сервер (tests/heavy_lock.py): второй ждёт первого, точечные идут без очереди."""
    if hasattr(session.config, "workerinput"):      # рабочий xdist: замок решает управляющий процесс
        return
    if len(session.items) >= heavy_lock.BIG and not session.config.option.collectonly:
        heavy_lock.hold("pytest", f"{len(session.items)} тестов, {os.getcwd()}")


_LOOPBACK = {"", "localhost", "127.0.0.1", "::1", "0.0.0.0", "::"}


class ExternalNetworkBlocked(RuntimeError):
    """Тест полез в настоящую сеть. Не OSError: код, который ловит сетевые ошибки, не должен молча «пройти» (T688)."""


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    """T688: тестам запрещены запросы наружу (разрешены 127.0.0.1, localhost и unix-сокеты). Живой запрос к
    api.telegram.org в тесте /api/focus/ask давал «Connection reset» на раннере и краснил main. Нужна сеть — подменяйте
    ``urlopen``/``Api``, а не ходите в интернет; осознанное исключение — ``GAS_PULT_TEST_NET=1``. В ошибке — только узел
    и порт, без пути и токена."""
    if os.environ.get("GAS_PULT_TEST_NET") == "1":
        return
    import socket
    real_getaddrinfo, real_connect = socket.getaddrinfo, socket.socket.connect

    def local(host) -> bool:
        h = host.decode() if isinstance(host, bytes) else str(host or "")
        return h in _LOOPBACK or h.startswith("127.")

    def literal(host) -> bool:          # числовой адрес разбирается без сети; наружу его не пустит connect()
        import ipaddress
        try:
            ipaddress.ip_address(host.decode() if isinstance(host, bytes) else str(host))
            return True
        except ValueError:
            return False

    def getaddrinfo(host, *a, **k):
        if not local(host) and not literal(host):
            raise ExternalNetworkBlocked(f"тест обратился в сеть: {host} (разрешены только 127.0.0.1 и localhost)")
        return real_getaddrinfo(host, *a, **k)

    def connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and not local(address[0]):
            raise ExternalNetworkBlocked(f"тест обратился в сеть: {address[0]}:{address[1]}")
        return real_connect(self, address)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", connect)


@pytest.fixture(autouse=True)
def tmux_absent_is_no_server(monkeypatch):
    """Нет программы tmux (macOS в CI) — вызов отвечает как Linux без запущенного сервера: пустым выводом. Тесты с
    настоящим tmux по-прежнему пропускаются по ``shutil.which("tmux")``. PR проверяется только на Ubuntu, поэтому
    без этого новый тест, дошедший до списка окон, краснит main уже после слияния (13.12, 17.12)."""
    if shutil.which("tmux"):
        return
    from gas_pult.tmux import Tmux
    real = Tmux.run

    def run(self, *args, **kw):
        try:
            return real(self, *args, **kw)
        except FileNotFoundError as e:
            if e.filename != "tmux":
                raise
            return ""

    monkeypatch.setattr(Tmux, "run", run)


@pytest.fixture(autouse=True)
def no_background_trust_watcher(monkeypatch, request):
    """``Tmux.watch_trust`` запускает поток, который до 30 с опрашивает окно через ``subprocess.run``. Тест, подменивший
    ``subprocess.run`` (он общий на весь процесс), ловил вызовы этого потока от соседнего теста: списки вызовов
    расходились, и test_api_v1, test_pult_ro_group, test_chat_lineage, test_routes краснели через раз (19.12). В тестах
    поток не нужен: ``accept_trust`` проверяют прямым вызовом."""
    if request.node.get_closest_marker("trust_watcher"):      # тест самого потока — настоящий
        return
    from gas_pult.tmux import Tmux
    monkeypatch.setattr(Tmux, "watch_trust", lambda self, wid: None)


@pytest.fixture(autouse=True)
def no_default_tmux(monkeypatch):
    """Любой вызов tmux из кода пульта уходит на пустой сокет в /tmp (сервера там нет), а не в боевой `main`."""
    d = tempfile.mkdtemp(prefix="gp-", dir="/tmp")
    monkeypatch.setenv("GAS_PULT_TMUX_SOCKET", os.path.join(d, "none"))
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.delenv("GAS_PULT_STORAGE", raising=False)   # режим хранения — как в config.toml теста (json)
    # прогон всех тестов в другом режиме хранения (docs/STORAGE.md): GAS_PULT_TEST_STORAGE=dual|sqlite pytest …
    if (m := os.environ.get("GAS_PULT_TEST_STORAGE")):
        monkeypatch.setenv("GAS_PULT_STORAGE", m)
    # данные и настройки пульта — всегда во временной папке: тест не может задеть боевые people.json, ui.json,
    # prefs.json владельца (свой фикстур файла может поставить другую временную папку — он важнее)
    monkeypatch.setenv("GAS_PULT_DATA_DIR", os.path.join(d, "data"))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", os.path.join(d, "cfg"))
    monkeypatch.setenv("GAS_PULT_CTX_DIR", os.path.join(d, "ctx"))   # снимки строки статуса — не боевые
    monkeypatch.setenv("GAS_PULT_STATUS_FILE", os.path.join(d, "status.json"))   # «Обзор»: файл сборщика — не боевой
    monkeypatch.setenv("GAS_PULT_DRIVE_ROOT", os.path.join(d, "drive"))   # Google Диск — не боевой ~/drive
    monkeypatch.setenv("GAS_PULT_PANEL_URL", "http://127.0.0.1:9")   # «Да» (approvals.py) — не у боевой панели
    monkeypatch.setenv("GAS_PULT_CDP", "http://127.0.0.1:9")   # автовход коннекторов — не боевой Chrome агента
    monkeypatch.setenv("GAS_GUARD_LOG", os.path.join(d, "guard.jsonl"))   # журнал охранника Диска — не боевой
    monkeypatch.setenv("GAS_PULT_CLAUDE_JSON", os.path.join(d, "claude.json"))   # MCP — не боевой ~/.claude.json
    monkeypatch.setenv("GAS_PULT_AGY_HOOKS", os.path.join(d, "agy-hooks.json"))   # хук — не боевой ~/.gemini/config
    monkeypatch.setenv("GAS_TG_CONFIG_DIR", os.path.join(d, "tg-agents"))   # вход агентов в Telegram — не боевой
    monkeypatch.setenv("GAS_CONFIRM_DIR", os.path.join(d, "confirm"))   # черновики — не в боевой список «Да»
    monkeypatch.delenv("GAS_TG_SESSION", raising=False)
    os.makedirs(os.path.join(d, "data"), exist_ok=True)   # поток прежнего теста мог создать её раньше
    from gas_pult import alerts  # CI main (брифинг, бот) — без настоящего gh: тест подставит свой
    monkeypatch.setattr(alerts, "RUN", None)
    alerts._ci_cache.clear()
    yield
    shutil.rmtree(d, ignore_errors=True)


class Stored:
    """Данные служебного файла в любом режиме хранения (GAS_PULT_TEST_STORAGE): в sqlite JSON-файл не пишется, поэтому
    тесты смотрят то, что реально хранится, а не сам файл."""

    @staticmethod
    def load(path):
        from gas_pult import sqlstore, store
        return store.load(path, sqlstore.shape(Path(path).name))

    def text(self, path) -> str:
        import json
        return json.dumps(self.load(path), ensure_ascii=False)

    @staticmethod
    def save(path, d):
        from gas_pult import store
        with store.locked(path):
            store.save(path, d)

    @staticmethod
    def mode(path) -> int:
        """Права того, где лежат данные: JSON-файл или база SQLite."""
        from gas_pult import sqlstore
        path = Path(path)
        f = sqlstore.db_path(path.parent) if sqlstore.mode_for(path) == "sqlite" else path
        return f.stat().st_mode & 0o777


@pytest.fixture
def stored():
    return Stored()


@pytest.fixture(autouse=True)
def no_actor_leak():
    """«Кто действует» (``Pult.actor``) — общий для потока: тест бота, оставивший Telegram ID, ломал проверку страны
    в следующих тестах (порядок файлов менял итог). Сбрасываем до и после каждого теста."""
    from gas_pult.bot import Pult
    Pult.actor.uid = None
    yield
    Pult.actor.uid = None


@pytest.fixture(autouse=True)
def _no_profile_probe(request, monkeypatch):
    """Проверка файла профиля пространства идёт командой в его tmux; в тестах её нет — запуск «как раньше»
    (``None``). Сами проверки — tests/test_profile_fallback.py."""
    if request.module.__name__.endswith("test_profile_fallback"):
        return
    from gas_pult import tenants
    monkeypatch.setattr(tenants, "have_profiles", lambda slug: None)


def _static_files() -> set[str]:
    f = os.path.join(os.path.dirname(__file__), "static_files.txt")
    try:
        return {x.strip() for x in open(f, encoding="utf-8") if x.strip() and not x.startswith("#")}
    except OSError:
        return set()


def pytest_collection_modifyitems(config, items):
    """Метка ``static`` — тестам файлов из tests/static_files.txt (быстрый набор: pytest -m static)."""
    names = _static_files()
    for item in items:
        if os.path.basename(str(item.fspath)) in names:
            item.add_marker(pytest.mark.static)
