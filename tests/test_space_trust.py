"""«Доверять этой папке?» в пространстве (ночная проверка e2e-smoke 19.12, P0): у нового пространства нет
``.claude.json``, первое сообщение нажимало Enter на «No, exit» — Claude выходил. Как у владельца (25.11): папка
доверена до запуска окна, только внутри пространства и от имени его пользователя."""

import json
import os
import subprocess
import sys

from gas_pult import claude_trust, tenant_admin, tenants

ROOT = "/srv/pult/tenants/demo/home/projects"


def run_script(f, *paths):
    argv = [sys.executable, "-c", claude_trust.SPACE_SCRIPT, str(f), *paths]
    r = subprocess.run(argv, capture_output=True, text=True)
    assert r.returncode == 0 and "GPTRUST:ok" in r.stdout, r.stderr
    return json.loads(f.read_text())


def test_script_creates_minimal_file_with_0600(tmp_path):
    f = tmp_path / "config/claude/.claude.json"
    d = run_script(f, ROOT, ROOT + "/Меню")
    assert d == {"projects": {ROOT: {"hasTrustDialogAccepted": True}, ROOT + "/Меню": {"hasTrustDialogAccepted": True}}}
    assert os.stat(f).st_mode & 0o777 == 0o600


def test_script_keeps_other_keys_and_is_idempotent(tmp_path):
    f = tmp_path / ".claude.json"
    f.write_text(json.dumps({"numStartups": 7,
                             "projects": {ROOT: {"allowedTools": ["x"], "hasTrustDialogAccepted": False}}}))
    d = run_script(f, ROOT)
    assert d["numStartups"] == 7 and d["projects"][ROOT] == {"allowedTools": ["x"], "hasTrustDialogAccepted": True}
    before = f.read_text()
    run_script(f, ROOT)
    assert f.read_text() == before


def test_script_survives_broken_file(tmp_path):
    f = tmp_path / ".claude.json"
    f.write_text("{нет")
    assert run_script(f, ROOT)["projects"][ROOT]["hasTrustDialogAccepted"] is True


def test_merge_and_script_agree(tmp_path):
    f = tmp_path / ".claude.json"
    start = {"a": 1, "projects": {"/x": {"k": 1}}}
    f.write_text(json.dumps(start))
    merged, changed = claude_trust.merge(json.loads(json.dumps(start)), [ROOT, "/x"])
    assert changed and merged == run_script(f, ROOT, "/x")
    assert claude_trust.merge(merged, [ROOT, "/x"])[1] is False


def test_space_paths_trust_projects_root_and_window_folder_inside_home(tmp_path):
    base = tmp_path / "tenants"
    home = tenants.paths("demo", base)["home"]
    assert claude_trust.space_paths("demo", home / "projects" / "Меню", base) == [str(home / "projects"),
                                                                                  str(home / "projects" / "Меню")]
    assert claude_trust.space_paths("demo", "/etc", base) == [str(home / "projects")]       # чужая папка — не доверяем


def test_ensure_space_runs_inside_space_once_and_never_raises(tmp_path):
    base, calls = tmp_path / "tenants", []

    def run(slug, script):
        calls.append(script)
        return "GPTRUST:ok"
    home = tenants.paths("demo", base)["home"]
    assert claude_trust.ensure_space("demo", home / "projects" / "A", run, base_root=base)
    assert claude_trust.ensure_space("demo", home / "projects" / "A", run, base_root=base)    # второй раз — из памяти
    assert len(calls) == 1 and ".claude.json" in calls[0] and str(home / "projects") in calls[0]

    def broken(slug, script):
        raise RuntimeError("tmux")
    assert not claude_trust.ensure_space("other", home / "projects" / "A", broken, base_root=base)   # сбой — False


def test_new_window_marks_folder_trusted_before_opening(tmp_path, monkeypatch):
    """Через общий вход ``tenants.new_window``: окно любого пути (новый чат, «Продолжить», перенос, смена модели)."""
    order = []
    monkeypatch.setattr(claude_trust, "ensure_space",
                        lambda slug, path, **k: order.append(("trust", slug, str(path))) or True)
    from gas_pult import tmux
    monkeypatch.setattr(tmux.Tmux, "new_window", lambda self, *a, **k: order.append(("open",)) or "@3")
    monkeypatch.setattr(tenants, "enabled", lambda base_root=None: True)
    monkeypatch.setattr(tenants, "ready", lambda slug, base_root=None: True)
    meta = {"slug": "demo", "profile": "openrouter", "jurisdiction": "NL", "persona": "business_owner"}
    monkeypatch.setattr(tenants, "load", lambda slug, base_root=None: meta)
    monkeypatch.setattr(tenants, "have_profiles", lambda slug: None)
    assert tenants.new_window("demo", "w", "/x/home/projects/A", base_root=tmp_path) == "@3"
    assert order == [("trust", "demo", "/x/home/projects/A"), ("open",)]


def test_create_trusts_projects_root_without_touching_existing_keys(tmp_path, monkeypatch):
    lay = tenant_admin.Layout(tmp_path / "srv", tmp_path / "etc")
    base = lay.tenants / "demo"
    (base / "config/claude").mkdir(parents=True)
    monkeypatch.setattr(tenant_admin, "_uid", lambda u: None)
    monkeypatch.setattr(tenant_admin, "_gid", lambda g: None)
    monkeypatch.setattr(tenant_admin.shutil, "chown", lambda *a, **k: None)
    s = tenant_admin.Sys(out=lambda *_: None)
    f = base / "config/claude/.claude.json"
    tenant_admin.install_trust(lay, s, "demo")
    root = str(tenants.paths("demo", lay.tenants)["home"] / "projects")
    assert json.loads(f.read_text()) == {"projects": {root: {"hasTrustDialogAccepted": True}}}
    assert os.stat(f).st_mode & 0o777 == 0o600
    f.write_text(json.dumps({"numStartups": 3, "projects": {}}))
    tenant_admin.install_trust(lay, s, "demo")
    assert json.loads(f.read_text())["numStartups"] == 3 and json.loads(f.read_text())["projects"][root]
    before = f.read_text()
    tenant_admin.install_trust(lay, s, "demo")
    assert f.read_text() == before                                 # повтор — без изменений
    dry = tenant_admin.Sys(dry=True, out=lambda *_: None)
    f.unlink()
    tenant_admin.install_trust(lay, dry, "demo")
    assert not f.exists()                                          # --dry-run ничего не пишет


def test_owner_and_space_set_the_same_flag_and_keep_foreign_keys(tmp_path, monkeypatch):
    """Два режима одного правила: у владельца — ``ensure`` (папка внутри корня проектов), у пространства —
    ``SPACE_SCRIPT``; оба ставят ``hasTrustDialogAccepted`` и не трогают чужие ключи."""
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    home, root = tmp_path / "claude", tmp_path / "projects"
    home.mkdir()
    (root / "A").mkdir(parents=True)
    (home / ".claude.json").write_text(json.dumps({"x": 1, "projects": {}}))
    assert claude_trust.ensure(root / "A", [root], home) is True                      # владелец
    owner = json.loads((home / ".claude.json").read_text())
    f = tmp_path / "space.json"
    f.write_text(json.dumps({"x": 1}))
    space = run_script(f, str(root / "A"))                                           # пространство
    assert owner["x"] == space["x"] == 1
    assert owner["projects"][str(root / "A")] == space["projects"][str(root / "A")] == {"hasTrustDialogAccepted": True}
