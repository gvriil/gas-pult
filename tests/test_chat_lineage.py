"""Независимый ID чата, цепочка копий при переключении поставщика, отсутствие дублей и выбор рабочего поставщика.

Все тесты работают во временной папке без сети, tmux и живого Claude."""

from __future__ import annotations

import json
import os
import time
import uuid

from test_project_chats import NEW, OLD, ai, call, put, user
from test_project_chats import server as server

from gas_pult import chatmcp, cli, fallback, focus, projects, providers, transcripts


def _ts_entry(kind: str, text: str, ts: str, sid: str, msg_uuid: str = "") -> dict:
    if kind == "user":
        return {"type": "user", "sessionId": sid, "timestamp": ts, **({"uuid": msg_uuid} if msg_uuid else {}),
                "message": {"role": "user", "content": text}}
    return {"type": "assistant", "sessionId": sid, "timestamp": ts,
            "message": {"role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}}


def test_gateway_copy_skips_when_already_clean(tmp_path, monkeypatch):
    """Если в журнале нет служебных блоков Claude Code — копия не нужна, файл не плодится."""
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path)
    sid = str(uuid.uuid4())
    d = transcripts.project_dir("/p/clean")
    d.mkdir(parents=True)
    rows = [_ts_entry("user", "привет", "2026-12-10T10:00:00Z", sid),
            _ts_entry("assistant", "ответ", "2026-12-10T10:00:05Z", sid)]
    (d / f"{sid}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    assert transcripts.gateway_copy("/p/clean", sid) == ""
    assert [p.name for p in d.glob("*.jsonl")] == [f"{sid}.jsonl"]


def test_store_supersede_preserves_chat_id_title_pins_and_order(tmp_path):
    """Замена журнала копией: стабильный chat_id, перенос названия, закреплений и порядка; старая копия скрыта."""
    st = projects.Store(tmp_path / "projects.json", str(tmp_path))
    proj_dir = tmp_path / "shop"
    proj_dir.mkdir()
    pid = st.create(str(proj_dir), "Магазин")
    s1, s2, s3 = (str(uuid.UUID(int=i)) for i in (101, 102, 103))

    st.set_chat(s1, pid, title="Цены и скидки")
    pin_ts = st.set_pin("owner", True, key=f"sid:{s1}")
    st.set_pin("2", True, key=f"sid:{s1}")
    st.set_order("owner", f"p:{pid}", [f"sid:{s1}", "other"])

    st.supersede(s1, s2, pid)
    d = st.read()
    assert d["sessions"][s1]["replaced_by"] == s2 and d["sessions"][s1]["hidden"] is True
    assert d["sessions"][s1]["chat_id"] == s1
    assert d["sessions"][s2]["chat_id"] == s1 and d["sessions"][s2]["replaced_from"] == s1
    assert d["sessions"][s2]["title"] == "Цены и скидки" and not d["sessions"][s2].get("hidden")
    assert projects.pins_of(d, "owner")[1] == {f"sid:{s2}": pin_ts}
    assert f"sid:{s2}" in projects.pins_of(d, "2")[1] and f"sid:{s1}" not in projects.pins_of(d, "2")[1]
    assert projects.order_of(d, "owner")[f"p:{pid}"] == [f"sid:{s2}", "other"]

    # Цепочка из 3 шагов: s1 -> s2 -> s3, chat_id остаётся s1
    st.supersede(s2, s3, pid)
    d2 = st.read()
    assert projects.canonical_sid(d2, s1) == s3
    assert projects.canonical_sid(d2, s2) == s3
    assert projects.chat_id_of(d2, s3) == s1
    assert d2["sessions"][s3]["title"] == "Цены и скидки"


def test_focus_adopt_copy_replaces_old_sid_everywhere_no_resurrection(tmp_path):
    """Замена sid в фокус-ссылках и focus_people.json: старый дубль не воскрешается при sync_people и новой ссылке."""
    f = focus.Focus(tmp_path / "focus.json")
    r1 = f.new({"id": "", "path": str(tmp_path), "name": "Client"}, by=1, proj="p1")
    r2 = f.new({"id": "", "path": str(tmp_path), "name": "Client"}, by=1, proj="p1")
    r_exp = f.new({"id": "", "path": str(tmp_path), "name": "Client"}, by=1, proj="p1", ttl=3600)
    f.add_chat(r1["id"], "sid-old")
    # Имитируем истёкшую ссылку, в которой тоже лежит sid-old
    raw = f._load()
    raw[r_exp["id"]]["exp"] = int(time.time()) - 100
    f._save(raw)

    assert f.adopt_copy("sid-old", "sid-new") >= 1
    d = f._load()
    assert d[r1["id"]]["sids"] == ["sid-new"]
    assert d[r2["id"]]["sids"] == ["sid-new"]
    assert d[r_exp["id"]]["sids"] == ["sid-new"]
    people_reg = json.loads((tmp_path / "focus_people.json").read_text())
    assert people_reg["p1|client"] == ["sid-new"]

    # Повторный sync_people и выпуск третьей ссылки не воскрешают sid-old
    f.sync_people()
    r3 = f.new({"id": "", "path": str(tmp_path), "name": "Client"}, by=1, proj="p1")
    assert f._load()[r3["id"]]["sids"] == ["sid-new"]


def test_panel_chats_history_resume_trash_follow_lineage(server):
    """После supersede: старый дубль скрыт, история и «Продолжить» по старому sid идут в новый."""
    p, base, wins, pid, shop = server
    tok = p.auth.issue(1)
    d_dir = transcripts.project_dir(str(shop))
    copy_sid = str(uuid.UUID(int=99))
    put(d_dir, copy_sid, [user("Цены конкурентов"), ai("продолжено на OpenRouter")], 100)

    p.projects.set_chat(OLD, pid, title="Важный расчёт")
    p.projects.set_pin("owner", True, key=f"sid:{OLD}")
    p.projects.supersede(OLD, copy_sid, pid)
    p._proj = (0.0, {})

    # Список чатов: только copy_sid (с перенесённым названием, закреплением и стабильным chat_id), OLD нет
    code, lst = call(base, f"/api/project/sessions?id={pid}", tok=tok)
    assert code == 200
    sids = [c["sid"] for c in lst["chats"]]
    assert copy_sid in sids and OLD not in sids
    item = next(c for c in lst["chats"] if c["sid"] == copy_sid)
    assert item["title"] == "Важный расчёт" and item["pinned"] > 0 and item["chat_id"] == OLD

    # Старая ссылка на историю по OLD ведёт в copy_sid
    code, hist = call(base, f"/api/project/history?id={pid}&sid={OLD}", tok=tok)
    assert code == 200 and hist["sid"] == copy_sid and "продолжено на OpenRouter" in hist["items"][-1]["text"]

    # «Продолжить» по OLD открывает copy_sid
    code, res = call(base, "/api/project/resume", {"id": pid, "sid": OLD}, tok)
    assert code == 200 and res["sid"] == copy_sid and wins.opened[-1]["sid"] == copy_sid

    # Корзина чатов не засорена скрытой копией с replaced_by
    code, trash = call(base, "/api/chat/trash", tok=tok)
    assert code == 200 and OLD not in [x["sid"] for x in trash["hidden"]]


def test_default_profile_respects_fallback_chain(tmp_path, monkeypatch):
    """Если в fallback_chain первый рабочий поставщик — не Claude, пустой профиль («Авто») выбирает его."""
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    providers.save_key("openrouter", "sk-or-test-key-123456")
    providers.save_key("zai", "sk-zai-test-key-123456")

    # По умолчанию (цепочка не задана) — поведение как раньше (пусто → Claude)
    assert fallback.default_profile({}, "NL") == ""
    # Цепочка без Claude: OpenRouter первый и готов → выбирается он
    assert fallback.default_profile({"fallback_chain": ["openrouter", "zai"]}, "NL") == "openrouter"
    # Если страна RU: OpenRouter запрещён, Z.ai запрещён → пусто
    assert fallback.default_profile({"fallback_chain": ["openrouter", "zai"]}, "RU") == ""
    # Если первого ключа нет, берётся следующий рабочий
    assert fallback.default_profile({"fallback_chain": ["deepseek", "zai"]}, "NL") == "zai"
    # Если Claude первый в цепочке — остаётся "" (Claude)
    assert fallback.default_profile({"fallback_chain": ["claude", "openrouter"]}, "NL") == ""


def test_open_in_uses_default_profile_and_clean_handoff_on_resume(server, monkeypatch):
    """Открытие и «Продолжить» с пустым профилем берут рабочий из fallback_chain; грязный журнал чистится без дубля."""
    p, base, wins, pid, shop = server
    tok = p.auth.issue(1)
    providers.save_key("openrouter", "sk-or-test-key-987654")
    p.pult.set_state(fallback_chain=["openrouter", "zai"])
    d_dir = transcripts.project_dir(str(shop))

    # Записываем в OLD блок tool_addition, чтобы потребовалась чистая копия для OpenRouter
    dirty = [
        {"type": "user", "sessionId": OLD, "timestamp": "2026-12-01T10:00:00Z",
         "message": {"role": "user", "content": "Старый чат с Claude"}},
        {"type": "system", "sessionId": OLD, "timestamp": "2026-12-01T10:00:01Z",
         "message": {"role": "system", "content": [
             {"type": "tool_addition", "tool": {"type": "tool_definition", "definition": {"name": "t"}}}]}},
        {"type": "assistant", "sessionId": OLD, "timestamp": "2026-12-01T10:00:02Z",
         "message": {"role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": "ок"}]}},
    ]
    (d_dir / f"{OLD}.jsonl").write_text("\n".join(json.dumps(r) for r in dirty) + "\n")
    p.projects.set_chat(OLD, pid, title="Старый рабочий чат")
    chatmcp.put(p.CHAT_MCP, OLD, ["gmail"])

    # Новый чат в проекте с пустым профилем выбирает openrouter
    code, _res_new = call(base, "/api/project/session", {"id": pid}, tok)
    assert code == 200 and wins.wins[-1]["mark"] == "openrouter"

    # «Продолжить» грязный OLD с пустым профилем → openrouter + чистая копия + supersede без дубля
    code, res_old = call(base, "/api/project/resume", {"id": pid, "sid": OLD}, tok)
    assert code == 200
    new_sid = res_old["sid"]
    assert new_sid != OLD and wins.wins[-1]["mark"] == "openrouter"
    pd = p.projects.read()
    assert pd["sessions"][OLD]["replaced_by"] == new_sid and pd["sessions"][OLD]["hidden"] is True
    assert pd["sessions"][new_sid]["title"] == "Старый рабочий чат"
    assert chatmcp.get(p.CHAT_MCP, new_sid) == ["gmail"]

    # «Продолжить» чистый NEW → НЕ создаёт лишней копии, использует тот же NEW
    code, res_clean = call(base, "/api/project/resume", {"id": pid, "sid": NEW}, tok)
    assert code == 200 and res_clean["sid"] == NEW and wins.wins[-1]["mark"] == "openrouter"


def test_bot_fallback_on_sid_change_updates_projects_focus_and_chatmcp(tmp_path, monkeypatch):
    """Переключение в bot.Pult: supersede в projects.json, замена в focus.json и перенос chat-mcp.json."""
    from gas_pult import bot
    from gas_pult.config import Config
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    home = tmp_path / "home"
    proj = home / "projects" / "alpha"
    proj.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", home / ".claude" / "projects")
    providers.save_key("openrouter", "sk-or-test-key-bot-123")

    p = bot.Pult(Config(token="1:T", owners=[1], region="NL"))
    p.people.set_country(1, chosen="NL")
    p.set_state(fallback_chain=["openrouter"])

    st = projects.Store(p.cfg.data / projects.FILE, p.home)
    pid = st.create(str(proj), "Alpha")
    old_sid = str(uuid.UUID(int=501))
    st.set_chat(old_sid, pid, title="Важная ветка")
    st.set_pin("owner", True, key=f"sid:{old_sid}")
    chatmcp.put(p.cfg.data / "chat-mcp.json", old_sid, ["notion"])

    foc = focus.Focus(p.cfg.data / "focus.json")
    lnk = foc.new({"id": "", "path": str(proj), "name": "Alpha"}, by=1, proj=pid)
    foc.add_chat(lnk["id"], old_sid)

    d_dir = transcripts.project_dir(str(proj))
    d_dir.mkdir(parents=True)
    dirty = [
        {"type": "user", "sessionId": old_sid, "timestamp": "2026-12-10T10:00:00Z",
         "message": {"role": "user", "content": "делаем"}},
        {"type": "system", "sessionId": old_sid, "timestamp": "2026-12-10T10:00:01Z",
         "message": {"role": "system", "content": [
             {"type": "tool_addition", "tool": {"type": "tool_definition", "definition": {"name": "x"}}}]}},
    ]
    (d_dir / f"{old_sid}.jsonl").write_text("\n".join(json.dumps(r) for r in dirty) + "\n")

    respawned = []
    monkeypatch.setattr(p, "send", lambda chat, text, **kw: {})
    monkeypatch.setattr(p.tmux, "respawn", lambda wid, path, cmd, mark="claude", sid=None:
                        respawned.append((wid, mark, sid)))

    from test_fallback import entry
    p.fallback.seen("@1", entry("API Error: 401 authentication_error", 401, "authentication_error"))
    w = {"id": "@1", "name": "alpha-1", "path": str(proj), "profile": "claude", "sid": old_sid, "focus": lnk["id"]}
    monkeypatch.setattr(p.tmux, "windows", lambda: [w])
    p.fallback.step(w, idle=True)

    assert len(respawned) == 1
    new_sid = respawned[0][2]
    assert new_sid and new_sid != old_sid
    pd = st.read()
    assert pd["sessions"][old_sid]["replaced_by"] == new_sid and pd["sessions"][old_sid]["hidden"] is True
    assert pd["sessions"][new_sid]["title"] == "Важная ветка"
    assert f"sid:{new_sid}" in projects.pins_of(pd, "owner")[1]
    assert foc._load()[lnk["id"]]["sids"] == [new_sid]
    assert chatmcp.get(p.cfg.data / "chat-mcp.json", new_sid) == ["notion"]


def test_dedup_scan_and_apply_is_lossless_and_idempotent(tmp_path, monkeypatch):
    """Сканер дублей находит точные копии, сохраняет файлы на диске, переносит название/фокус и идемпотентен."""
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "claude" / "projects")
    proj = tmp_path / "proj"
    proj.mkdir()
    data = tmp_path / "data"
    data.mkdir()

    st = projects.Store(data / projects.FILE, str(tmp_path))
    pid = st.create(str(proj), "Проект")
    foc = focus.Focus(data / "focus.json")
    lnk = foc.new({"id": "", "path": str(proj), "name": "Проект"}, by=1, proj=pid)

    d_dir = transcripts.project_dir(str(proj))
    d_dir.mkdir(parents=True)
    s_old, s_mid, s_new, s_other = (str(uuid.UUID(int=i)) for i in (701, 702, 703, 704))
    t0 = "2026-12-01T10:00:00Z"
    (d_dir / f"{s_old}.jsonl").write_text("\n".join(json.dumps(r) for r in [
        _ts_entry("user", "Одна и та же задача", t0, s_old),
        _ts_entry("assistant", "шаг 1", "2026-12-01T10:01:00Z", s_old),
    ]) + "\n")
    (d_dir / f"{s_mid}.jsonl").write_text("\n".join(json.dumps(r) for r in [
        _ts_entry("user", "Одна и та же задача", t0, s_mid),
        _ts_entry("assistant", "шаг 1", "2026-12-01T10:01:00Z", s_mid),
        _ts_entry("user", "дальше", "2026-12-02T10:00:00Z", s_mid),
    ]) + "\n")
    (d_dir / f"{s_new}.jsonl").write_text("\n".join(json.dumps(r) for r in [
        _ts_entry("user", "Одна и та же задача", t0, s_new),
        _ts_entry("assistant", "шаг 1", "2026-12-01T10:01:00Z", s_new),
        _ts_entry("user", "дальше", "2026-12-02T10:00:00Z", s_new),
        _ts_entry("assistant", "готово", "2026-12-03T10:00:00Z", s_new),
    ]) + "\n")
    (d_dir / f"{s_other}.jsonl").write_text("\n".join(json.dumps(r) for r in [
        _ts_entry("user", "Совсем другой чат", "2026-12-05T10:00:00Z", s_other),
    ]) + "\n")

    st.set_chat(s_old, pid, title="Главная задача")
    st.set_chat(s_mid, pid, title="Архив - Главная задача - Дубль 1")
    foc.add_chat(lnk["id"], s_old)
    foc.add_chat(lnk["id"], s_mid)

    plan = projects.dedup_scan(st, [None])
    assert len(plan) == 1
    chain = plan[0]
    assert chain["keep"] == s_new and set(chain["supersede"]) == {s_old, s_mid}
    assert chain["title"] == "Главная задача"

    res = projects.apply_dedup(data, st, foc, plan)
    assert res["chains"] == 1 and res["hidden"] == 2 and os.path.isdir(res["backup"])
    # Ни один файл .jsonl не удалён
    for sid in (s_old, s_mid, s_new, s_other):
        assert (d_dir / f"{sid}.jsonl").is_file()
    pd = st.read()
    assert pd["sessions"][s_old]["replaced_by"] == s_new and pd["sessions"][s_old]["hidden"] is True
    assert pd["sessions"][s_mid]["replaced_by"] == s_new and pd["sessions"][s_mid]["hidden"] is True
    assert pd["sessions"][s_new]["title"] == "Главная задача" and not pd["sessions"][s_new].get("hidden")
    # Фокус-ссылка получила s_new, старые дубли убраны
    assert foc._load()[lnk["id"]]["sids"] == [s_new]
    # Повторный скан — 0 дублей
    assert projects.dedup_scan(st, [None]) == []

    # Два независимых параллельных запуска в ту же секунду с разными uuid НЕ склеиваются
    p1, p2 = str(uuid.UUID(int=711)), str(uuid.UUID(int=712))
    (d_dir / f"{p1}.jsonl").write_text(json.dumps(_ts_entry("user", "Одинаковый промпт", t0, p1, "u-aaa")) + "\n")
    (d_dir / f"{p2}.jsonl").write_text(json.dumps(_ts_entry("user", "Одинаковый промпт", t0, p2, "u-bbb")) + "\n")
    assert projects.dedup_scan(st, [None]) == []

    # Шумовое название «Удалить - ... - Дубль 1» со старой копии не переносится на чистую новую копию
    n1, n2 = str(uuid.UUID(int=713)), str(uuid.UUID(int=714))
    t1 = "2026-12-08T10:00:00Z"
    (d_dir / f"{n1}.jsonl").write_text(json.dumps(_ts_entry("user", "Живой чат", t1, n1, "u-same")) + "\n")
    (d_dir / f"{n2}.jsonl").write_text("\n".join(json.dumps(r) for r in [
        _ts_entry("user", "Живой чат", t1, n2, "u-same"),
        _ts_entry("assistant", "ответ", "2026-12-08T10:05:00Z", n2),
    ]) + "\n")
    st.set_chat(n1, pid, title="Удалить - Живой чат - Дубль 1")
    plan2 = projects.dedup_scan(st, [None])
    assert len(plan2) == 1 and plan2[0]["keep"] == n2 and plan2[0]["title"] == ""


def test_cli_dedup_dry_run_and_apply(tmp_path, monkeypatch, capsys):
    """CLI ``gas-pult dedup`` по умолчанию только печатает предпросмотр, с ``--apply`` делает бэкап и скрывает дубли."""
    home = tmp_path / "home"
    proj = home / "projects" / "demo"
    proj.mkdir(parents=True)
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(data))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", home / ".claude" / "projects")

    st = projects.Store(data / projects.FILE, str(home))
    pid = st.create(str(proj), "Demo")
    d_dir = transcripts.project_dir(str(proj))
    d_dir.mkdir(parents=True)
    s1, s2 = str(uuid.UUID(int=801)), str(uuid.UUID(int=802))
    t0 = "2026-12-09T10:00:00Z"
    (d_dir / f"{s1}.jsonl").write_text(json.dumps(_ts_entry("user", "Тестовый дубль", t0, s1)) + "\n")
    (d_dir / f"{s2}.jsonl").write_text("\n".join(json.dumps(r) for r in [
        _ts_entry("user", "Тестовый дубль", t0, s2),
        _ts_entry("assistant", "ответ", "2026-12-09T10:05:00Z", s2),
    ]) + "\n")
    st.set_chat(s1, pid, title="Демо чат")

    cli.main(["dedup"])
    out_dry = capsys.readouterr().out
    assert "Предпросмотр" in out_dry and s2[:8] in out_dry and s1[:8] in out_dry
    assert not st.read()["sessions"][s1].get("hidden")

    cli.main(["dedup", "--apply"])
    out_apply = capsys.readouterr().out
    assert "Готово" in out_apply and "Откат:" in out_apply
    assert st.read()["sessions"][s1]["replaced_by"] == s2
    assert (d_dir / f"{s1}.jsonl").is_file() and (d_dir / f"{s2}.jsonl").is_file()


def test_module_tick_uses_fallback_chain_provider(tmp_path, monkeypatch):
    """Расписание модулей (module_tick) запускает рабочий поставщик из fallback_chain вместо жёсткого Claude."""
    from datetime import datetime

    from gas_pult import bot, modules
    from gas_pult.config import Config
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "projects"
    root.mkdir()
    providers.save_key("openrouter", "sk-or-test-key-sched-123")

    p = bot.Pult(Config(token="1:T", owners=[1], region="NL", project_roots=[str(root)]))
    p.people.set_country(1, chosen="NL")
    p.set_state(fallback_chain=["openrouter"])

    folder = root / "mod-a"
    folder.mkdir()
    monkeypatch.setattr(modules, "mark_of", lambda path: {"id": "m1", "by": None})
    monkeypatch.setattr(p.schedule, "due", lambda roots, now: [
        (folder, {"id": "m1", "title": "Модуль"}, {"at": "09:00", "title": "Сводка", "prompt": "отчёт"})])
    monkeypatch.setattr(p, "project_window", lambda path: None)
    monkeypatch.setattr(p, "folder_window", lambda path: None)
    monkeypatch.setattr(bot.setup, "installed", lambda *a, **k: True)
    opened = []
    monkeypatch.setattr(p.tmux, "new_window", lambda name, path, cmd, mark="claude", by="", sid="":
                        opened.append((name, cmd, mark)) or "@77")
    monkeypatch.setattr(p.tmux, "run", lambda *a, **k: "")
    monkeypatch.setattr(p, "send_later", lambda wid, text: None)
    monkeypatch.setattr(p, "broadcast", lambda text, **kw: None)

    p.module_tick(datetime(2026, 12, 11, 9, 0))
    assert len(opened) == 1
    assert opened[0][2] == "openrouter" and "openrouter.json" in opened[0][1]
