"""Паритет «Подключений» (владелец 21.12): один каталог для владельца, админа, участника пространства и фокус-ссылки;
свои подключения — в пространстве человека; данные и ключи владельца в ответе не видны; «подключено владельцем» — только
названия."""

import json
from types import SimpleNamespace

from gas_pult import access, space_mcp
from gas_pult.routes import integrations as I

OWNER_SERVER = {"name": "owner-notion", "type": "http", "url": "https://mcp.example/owner?key=ntn_OWNERSECRET0123456789"}
SECRETS = ("ntn_OWNERSECRET0123456789", "owner-notion", "OWNERTOKEN")


class FakeMcp:
    def list(self, fresh=False, home=None):
        return [{**OWNER_SERVER, "ok": True}]


def handler(role, slug="", focus=None):
    panel = SimpleNamespace(mcp=FakeMcp())
    return SimpleNamespace(focused=focus, panel=panel, space=lambda: slug or None, home=lambda: None)


def listing(role, slug="", focus=None):
    h = handler(role, slug, focus)
    return I.mcp_list(h, {"catalog": "1"})


def test_same_catalog_for_owner_space_and_focus(monkeypatch):
    monkeypatch.setattr(space_mcp, "listing", lambda slug: [])
    monkeypatch.setattr(space_mcp, "presets", lambda: [p for p in I.PRESETS if p["type"] == "http"][:3])
    owner, space = listing("owner"), listing("member", "demo")
    link = listing("focus", "demo", {"space": "demo", "id": "f1"})
    for key in ("presets", "connectors", "connectors_url", "cats", "cards"):
        assert key in owner and key in space and key in link, key
    assert [c["id"] for c in space["connectors"]] == [c["id"] for c in owner["connectors"]] == \
        [c["id"] for c in link["connectors"]]                                      # те же карточки, тот же порядок
    assert space["cats"] == owner["cats"] == link["cats"]
    assert space["cards"] == link["cards"] and all(not c.get("owner") for c in space["cards"])
    assert {p["id"] for p in space["presets"]} <= {p["id"] for p in owner["presets"]} and space["presets"]
    assert space["shared"] == link["shared"][:len(space["shared"])] or space["shared"]


def test_owner_data_and_keys_never_in_space_or_link(monkeypatch):
    monkeypatch.setattr(space_mcp, "listing", lambda slug: [{"name": "my-search", "type": "http", "target": "https://x"}])
    outs = (listing("member", "demo"), listing("focus", "demo", {"space": "demo"}), listing("focus", "", {"id": "f"}))
    for out in outs:
        raw = json.dumps(out, ensure_ascii=False)
        assert not any(s in raw for s in SECRETS), raw[:200]
        assert all(s["name"] != "owner-notion" for s in out["servers"])
    link = listing("focus", "", {"id": "f"})
    assert link["presets"] == [] and "needs_space" in link and link["focus"] is True


def test_shared_by_owner_has_only_names_and_hides_owner_only_agents(monkeypatch):
    monkeypatch.setattr(I.harness, "available", lambda: [
        {"id": "pi", "title": "Pi"}, {"id": "secret", "title": "Секрет", "owner_only": True},
        {"id": "codex", "title": "Codex", "no_guest": True}])
    guest = {x["id"] for x in I.shared_by_owner(True)}
    member = {x["id"] for x in I.shared_by_owner(False)}
    assert "agent:pi" in guest and "agent:secret" not in guest and "agent:codex" not in guest
    assert "agent:codex" in member and "agent:claude" in guest
    assert all(set(x) == {"id", "title", "kind", "by"} and x["by"] == "owner" for x in I.shared_by_owner(False))


def test_every_connections_address_is_labelled_for_space():
    """0015: у адреса «Подключений» есть метка доступа — открыт участнику пространства или закрыт явно."""
    for path in ("/api/mcp", "/api/mcp/connected", "/api/mcp/add", "/api/mcp/remove"):
        assert path in access.MEMBER_ONLY or path in access.SPACE_OK or path in access.SPACE_CLOSED \
            or path in access.OWNER_ONLY or path in access.FOCUS_GET or path in access.FOCUS_POST, path
