"""Автопамять проекта в окнах Pi, OpenCode, Hermes (владелец 17.11, приоритет №1): пульт собирает MEMORY.md и файлы
по ссылкам из папки памяти проекта в файл 0600 и отдаёт агенту его способом."""

import json
import shlex
import tomllib
from pathlib import Path

from gas_pult import agent_memory, harness


def mem_home(tmp_path, path="/srv/shop"):
    home = tmp_path / "claude"
    d = home / "projects" / agent_memory.claude_key(path) / "memory"
    d.mkdir(parents=True)
    (d / "MEMORY.md").write_text("- [Ссылки](links.md) — только Google Диск\n- [Чужое](../../secret.md)\n")
    (d / "links.md").write_text("Ссылки владельцу — Google Диск.")
    (home / "projects" / "secret.md").write_text("не из папки памяти")
    return home


def test_collect_only_own_folder_and_limit(tmp_path):
    home = mem_home(tmp_path)
    t = agent_memory.collect("/srv/shop", home)
    assert "### links.md" in t and "Google Диск" in t and "не из папки памяти" not in t
    assert agent_memory.collect("/srv/other", home) == ""
    assert agent_memory.collect("/srv/shop", home, limit=20).endswith("(память обрезана: больше лимита)")
    assert agent_memory.claude_key("/home/u/projects/gas-pult") == "-home-u-projects-gas-pult"


def test_launch_gives_memory_to_each_agent(tmp_path, monkeypatch):
    home = mem_home(tmp_path)
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(cfg))
    monkeypatch.setattr(agent_memory, "memory_dir", lambda path, h=None: (home / "projects"
                                                                          / agent_memory.claude_key(path) / "memory"))
    oc, hm, pi = harness.OpenCode(tmp_path / "no.db"), harness.Hermes(tmp_path / "no.db"), harness.Pi()
    oc.binary = lambda: "/usr/bin/opencode"
    hm.binary = lambda: "/usr/bin/hermes"
    monkeypatch.setattr(pi, "binary", lambda: "/usr/bin/pi")
    c = shlex.split(oc.launch("", path="/srv/shop"))
    assert c[0] == "env" and c[1].startswith("OPENCODE_CONFIG_CONTENT=") and c[2] == "/usr/bin/opencode"
    f = json.loads(c[1].split("=", 1)[1])["instructions"][0]
    assert "Google Диск" in Path(f).read_text(encoding="utf-8")
    assert oct((cfg / "agents").stat().st_mode)[-3:] == "700" and oct(Path(f).stat().st_mode)[-3:] == "600"
    h = shlex.split(hm.launch("", resume=True, path="/srv/shop"))
    assert h[1] == f"GAS_PULT_MEMORY_FILE={f}" and h[-1] == "/usr/bin/hermes"   # без id — новый разговор
    p = pi.launch("11111111-1111-4111-8111-111111111111", path="/srv/shop")
    assert f"--append-system-prompt {f}" in p                              # правила + память — одним файлом
    prof = tmp_path / "core.md"
    prof.write_text("свод", encoding="utf-8")
    monkeypatch.setattr(harness.OpenCode, "PROFILE", prof)                 # оверлей модели — в instructions
    ins = json.loads(shlex.split(oc.launch("", path="/srv/shop"))[1].split("=", 1)[1])["instructions"]
    assert ins == [f, str(prof)]
    assert oc.launch("", path="/srv/nomemory") == "/usr/bin/opencode"      # памяти нет — как раньше


def test_codex_reads_project_rules_and_memory(tmp_path, monkeypatch):
    """17.12: правила проектов лежат в CLAUDE.md, Codex читал только AGENTS.md; памяти проекта не видел вовсе. В
    команде — путь к памяти, а не текст: команду видно в списке процессов."""
    home = mem_home(tmp_path)
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setattr(agent_memory, "memory_dir", lambda path, h=None: (home / "projects"
                                                                          / agent_memory.claude_key(path) / "memory"))
    cx = harness.Codex()
    monkeypatch.setattr(cx, "binary", lambda: "/usr/bin/codex")

    def keys(**kw):
        argv = shlex.split(cx.launch("", path=kw.pop("path", "/srv/shop"), **kw))
        return dict(argv[i + 1].split("=", 1) for i, a in enumerate(argv) if a == "-c")
    got = keys()
    assert json.loads(got["project_doc_fallback_filenames"]) == ["CLAUDE.md"]
    text = tomllib.loads("x = " + got["developer_instructions"])["x"]              # строка TOML
    f = next((tmp_path / "cfg" / "agents").glob("memory-*.md"))
    assert str(f) in text and "Google Диск" in f.read_text(encoding="utf-8") and "Google Диск" not in text
    assert "developer_instructions" not in keys(path="/srv/nomemory")               # памяти нет — нечего и называть
    guest = keys(guest_home=tmp_path / "guest")
    assert "developer_instructions" not in guest and "project_doc_fallback_filenames" in guest     # гостю — правила
    (tmp_path / "guest").mkdir()                        # настройки — той папки, с которой Codex запустится
    (tmp_path / "guest" / "config.toml").write_text('project_doc_fallback_filenames = ["GUEST.md"]\n')
    assert "project_doc_fallback_filenames" not in keys(guest_home=tmp_path / "guest")
    assert "project_doc_fallback_filenames" in keys()
    (tmp_path / "codex").mkdir()                                                    # своё в config.toml — важнее
    (tmp_path / "codex" / "config.toml").write_text(
        'developer_instructions = "моё"\nproject_doc_fallback_filenames = ["RULES.md"]\n')
    assert not {"developer_instructions", "project_doc_fallback_filenames"} & set(keys())
