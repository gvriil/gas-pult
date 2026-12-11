"""Тесты PR 4 («Лагода» v2): новые и приватные окна браузера пульта (CDP), десктоп-heartbeat и фильтр инкогнито."""

import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

from gas_pult import desktabs


class FakeBrowserConn:
    def __init__(self, cdp):
        self.cdp = cdp

    def call(self, method, **params):
        self.cdp.calls.append((method, params))
        if method == "Target.getBrowserContexts":
            return {"browserContextIds": sorted(self.cdp.custom_ctxs), "defaultBrowserContextId": "DEF"}
        if method == "Target.getTargets":
            return {
                "targetInfos": [
                    {"targetId": t["id"], "type": "page", "url": t["url"],
                     "browserContextId": t.get("ctx", "DEF")}
                    for t in self.cdp.tabs
                ],
            }
        if method == "Target.createBrowserContext":
            cid = f"INC{len(self.cdp.custom_ctxs) + 1}"
            self.cdp.custom_ctxs.add(cid)
            return {"browserContextId": cid}
        if method == "Target.createTarget":
            tid = f"T{len(self.cdp.tabs) + 1}"
            self.cdp.tabs.insert(0, {
                "id": tid, "type": "page", "url": params.get("url", "about:blank"),
                "title": "", "ctx": params.get("browserContextId", "DEF"),
            })
            return {"targetId": tid}
        if method == "Target.activateTarget":
            return {}
        if method == "Target.disposeBrowserContext":
            cid = params["browserContextId"]
            self.cdp.custom_ctxs.discard(cid)
            self.cdp.tabs = [t for t in self.cdp.tabs if t.get("ctx") != cid]
            return {}
        return {}

    def close(self):
        pass


class FakeCdp:
    def __init__(self):
        self.tabs = [
            {"id": "A1", "type": "page", "url": "https://a.example/", "title": "A", "ctx": "DEF"},
            {"id": "B2", "type": "page", "url": "https://b.example/", "title": "B", "ctx": "DEF"},
        ]
        self.custom_ctxs: set[str] = set()
        self.calls: list[tuple[str, dict]] = []

    def http(self, path, method="GET"):
        if path == "/json/version":
            return {"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/fake"}
        if path == "/json":
            return list(self.tabs)
        if path.startswith("/json/close/"):
            tid = path.removeprefix("/json/close/")
            self.tabs = [t for t in self.tabs if t["id"] != tid]
            return "Target is closing"
        return {}


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeMobile:
    def __init__(self, on=False):
        self.on = on

    def alive(self):
        return self.on


def _make(cdp, mobile_on=False):
    clk = Clock()
    t = desktabs.Tabs(connect=lambda ws: FakeBrowserConn(cdp), mobile=FakeMobile(mobile_on), clock=clk)
    t.http = cdp.http
    return t, clk


def test_desktop_heartbeat_enables_new_window_and_private_window_and_dispose():
    cdp = FakeCdp()
    t, clk = _make(cdp, mobile_on=False)

    # Без мобильного и без десктопного heartbeat — всё ещё заблокировано
    with pytest.raises(ValueError, match="только пока"):
        t.act("new_private")

    # Десктопный просмотр (desktop=True) включает heartbeat
    t.list(desktop=True)
    r = t.act("new_private", url="https://example.com")
    assert r["ok"] is True and r["incognito"] is True and r["context"] == "INC1"

    # В списке вкладок приватная помечена incognito=True, обычные — без него
    lst = t.list(desktop=True)["tabs"]
    assert lst[0]["incognito"] is True and lst[0]["context"] == "INC1"
    assert "incognito" not in lst[1]

    # Закрытие последней вкладки приватного окна автоматически вызывает disposeBrowserContext
    t.act("close", r["id"])
    assert any(m == "Target.disposeBrowserContext" and p["browserContextId"] == "INC1" for m, p in cdp.calls)
    assert not cdp.custom_ctxs

    # Новое обычное окно
    r2 = t.act("new_window", url="https://example.org")
    assert r2["ok"] is True and "incognito" not in r2

    # После истечения DESK_TTL снова заблокировано
    clk.t += desktabs.DESK_TTL + 5
    with pytest.raises(ValueError, match="только пока"):
        t.act("new_window")


def test_private_window_respects_max_tabs_limit():
    cdp = FakeCdp()
    cdp.tabs = [{"id": f"A{i}", "type": "page", "url": f"https://s{i}.example/", "ctx": "DEF"}
                for i in range(desktabs.MAX_TABS)]
    t, _ = _make(cdp, mobile_on=True)
    with pytest.raises(ValueError, match="лимит 16"):
        t.act("new_private")


def test_agent_browser_tabs_excludes_incognito_targets(tmp_path, monkeypatch):
    script = Path.home() / ".local/bin/agent-browser-tabs"
    if not script.is_file():
        pytest.skip("agent-browser-tabs не установлен на этом хосте")
    loader = importlib.machinery.SourceFileLoader("abt_mod", str(script))
    spec = importlib.util.spec_from_loader("abt_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    state = tmp_path / "tabs.json"
    monkeypatch.setattr(mod, "STATE", str(state))
    monkeypatch.setattr(mod, "pages", lambda: [
        {"id": "PUB1", "type": "page", "url": "https://public.example/"},
        {"id": "PRIV1", "type": "page", "url": "https://secret-incognito.example/"},
    ])
    monkeypatch.setattr(mod, "private_target_ids", lambda: {"PRIV1"})
    mod.save()
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["urls"] == ["https://public.example/"]
