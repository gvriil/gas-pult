"""CI (задача 36): прерванные задания macOS не блокируют PR и main.

Причина (по `gh run view` и аннотациям): «The job was not acquired by Runner of type hosted even after multiple
attempts … capacity constraints macOS arm64» — задание 15 минут ждёт раннер и отменяется без шагов; плюс прогоны
`push main` отменяли друг друга (concurrency по ref с cancel-in-progress). Без PyYAML — разбор текста файлов."""

import re
import shutil
import subprocess
from pathlib import Path

WF = Path(__file__).resolve().parents[1] / ".github/workflows"
PR_OS = "${{ fromJSON((github.event_name == 'schedule' || github.event_name == 'workflow_dispatch') && " \
        "'[\"ubuntu-latest\", \"macos-latest\"]' || '[\"ubuntu-latest\"]') }}"


def jobs(text: str) -> dict[str, str]:
    """Задания: имя → текст его блока (два пробела отступа)."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([a-z][\w-]*):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def test_new_push_cancels_old_run_of_same_branch_but_not_nightly():
    """19.12: новый пуш в PR и в main отменяет прежний прогон ветки (раннеры не копят полные прогоны main);
    ночной и ручной прогон — своя группа и не отменяются."""
    ci = (WF / "ci.yml").read_text()
    cancel = "github.event_name != 'schedule' && github.event_name != 'workflow_dispatch'"
    assert f"  cancel-in-progress: ${{{{ {cancel} }}}}\n" in ci
    group = re.search(r"^  group: (.+)$", ci, re.M).group(1)
    assert "github.run_id" in group and "github.ref" in group
    assert "(github.event_name == 'schedule' || github.event_name == 'workflow_dispatch') && github.run_id" in group
    assert "cancel-in-progress: true" not in ci


def test_every_job_has_timeout():
    for name in ("ci.yml", "ci-retry.yml"):
        js = jobs((WF / name).read_text())
        assert js
        for job, block in js.items():
            m = re.search(r"^    timeout-minutes: (\d+)\s*(#.*)?$", block, re.M)
            assert m and 0 < int(m.group(1)) <= 40, (name, job)                # 20.11: браузерным — 40


def test_macos_only_in_nightly_and_manual_runs():
    ci = (WF / "ci.yml").read_text()
    head = ci.split("\njobs:\n", 1)[0]
    assert "  push:\n    branches: [main]\n  pull_request:\n" in head
    assert re.search(r"^  schedule:\n    - cron: \"[\d*/ ,-]+\"", head, re.M) and "  workflow_dispatch:" in head
    js = jobs(ci)
    for job in ("test", "passkeys"):
        assert f"        os: {PR_OS}\n" in js[job], job
    for job in ("lint", "build"):
        assert "    runs-on: ubuntu-latest\n" in js[job]
    assert "macos-latest" not in ci.replace(PR_OS, "")       # macOS — только в матрице ночного и ручного прогона
    assert "(github.event_name == 'schedule' || github.event_name == 'workflow_dispatch') && '[" in PR_OS      # не push


def test_retry_once_only_runner_not_acquired():
    r = (WF / "ci-retry.yml").read_text()
    assert "  workflow_run:\n    workflows: [CI]\n    types: [completed]\n" in r
    assert "  actions: write\n" in r
    assert "github.event.workflow_run.run_attempt == 1" in r                       # один раз
    only = "fromJSON('[\"schedule\", \"workflow_dispatch\"]'), github.event.workflow_run.event"
    assert only in r                                    # отмены новым пушем не повторяем
    script = r.split("        run: |\n", 1)[1]
    script = "\n".join(line[10:] for line in script.splitlines())
    assert '.conclusion == "cancelled" and (.steps | length) == 0' in script      # только «раннер не взял»
    assert 'gh run rerun --job "$j"' in script and "--failed" not in script       # настоящие падения — не повторяем
    assert '"$head" != "$SHA"' in script                                         # новый пуш — не повторяем
    if shutil.which("bash"):
        assert subprocess.run(["bash", "-n"], input=script, text=True).returncode == 0


def test_browser_tests_run_in_ci_without_skips():
    """13.11: 25 браузерных тестов в CI молча пропускались — playwright не ставился. Теперь — задание «browser»."""
    js = jobs((WF / "ci.yml").read_text())
    b = js["browser"]
    assert '.[dev,browser]' in b and "playwright install --with-deps $ENGINES" in b
    assert "'chromium webkit' || 'chromium firefox webkit'" in b      # в PR без firefox (19.12)
    assert '[ -z "$bad" ]' in b and "SKIPPED.*(playwright" in b and "--cov=gas_pult" in b
    # 08.12 (GAS-85): задание берёт файлы с playwright или помощником из tests/e2e — ни один браузерный не выпал
    assert """files=$(grep -l -E 'playwright|"e2e"' tests/test_*.py)""" in b and "$files | tee browser.log" in b
    tests_dir = WF.parents[1] / "tests"
    chosen = {f.name for f in tests_dir.glob("test_*.py") if re.search(r'playwright|"e2e"', f.read_text())}
    for f in tests_dir.glob("test_*.py"):
        if re.search(r"_onebrowser|sync_playwright|async_playwright|executors_live|helper_demo", f.read_text()):
            assert f.name in chosen, f.name
    assert "browser" in re.search(r"needs: \[(.+)\]", js["build"]).group(1)
    pp = (WF.parents[1] / "pyproject.toml").read_text()
    assert re.search(r'^browser = \[.*"playwright>=', pp, re.M)


def test_pull_requests_run_only_fast_checks_and_full_tests_by_label_or_on_main():
    """26.12 (T202, решение владельца 19.12): в PR — только lint, rules, openapi, security; test, browser, passkeys и
    build — на main, по расписанию, вручную и в PR с меткой full-tests; один итоговый статус gate."""
    ci = (WF / "ci.yml").read_text()
    js = jobs(ci)
    cond = ("if: ${{ github.event_name != 'pull_request' || "
            "contains(github.event.pull_request.labels.*.name, 'full-tests') }}")
    for job in ("test", "browser", "passkeys", "build"):
        assert cond in js[job], job
    for job in ("lint", "rules", "openapi", "security"):
        assert "github.event_name != 'pull_request'" not in js[job].split("steps:")[0], job
    assert """github.event_name == 'pull_request' && '["3.13"]'""" in js["test"]
    gate = js["gate"]
    assert "always()" in gate and "failure|cancelled" in gate
    for job in ("lint", "rules", "openapi", "security", "test", "passkeys", "browser"):
        assert job in re.search(r"needs: \[(.+)\]", gate).group(1), job
    assert 'pytest -q -n auto --dist loadfile -m "not quarantine"' in js["test"]
    assert "types: [opened, synchronize, reopened, labeled]" in ci


def test_quarantine_excluded_from_browser_and_run_with_playwright():
    ci = (WF / "ci.yml").read_text()
    assert ci.count('-m "not quarantine"') >= 3                                          # test и оба вызова browser
    q = jobs(ci)["quarantine"]
    assert "playwright install" in q and "dev,browser" in q


def test_green_main_closes_failed_tests_issues():
    """24.12: зелёный gate на main (push) и в ночном прогоне закрывает открытые issue «тесты-упали» того же события."""
    js = jobs((WF / "ci.yml").read_text())
    heal = js["heal"]
    assert "needs: [gate]" in heal and "needs.gate.result == 'success'" in heal
    assert "github.event_name != 'pull_request'" in heal
    assert "не исключает, что тест мигает" in heal and "quarantine" in heal
    assert "issues: write" in heal and 'gh issue close "$n"' in heal and "событие: $EVENT in:body" in heal


def test_pytest_summary_names_failed_tests_in_browser_and_passkeys():
    """25.12: «-rs» подменяет вывод по умолчанию (fE) — в логе не было строк FAILED, и issue без имён тестов."""
    ci = (WF / "ci.yml").read_text()
    assert "-rs " not in ci.replace("-rfEs ", "")                                          # нет голого -rs
    assert ci.count("-rfEs") >= 3                                                          # passkeys, 2 × browser


def test_browser_job_is_split_into_three_shards_that_cover_all_files():
    """26.12 (T181): задание browser — три части; файлы делятся по номеру строки, вместе — все, без пересечений."""
    b = jobs((WF / "ci.yml").read_text())["browser"]
    assert "shard: [0, 1, 2]" in b and "NR % n == i" in b and "matrix.shard" in b
    files = [f"t{i}" for i in range(1, 11)]
    parts = [[f for k, f in enumerate(files, 1) if k % 3 == i] for i in range(3)]
    assert sorted(x for p in parts for x in p) == sorted(files) and all(parts)


def test_playwright_step_kills_orphan_apt_and_switches_mirror_after_failed_attempt():
    """29.12 (прогон 52552800261): осиротевший apt-get держал замок 22 минуты, попытки 2 и 3 только ждали.
    После неудачной попытки — добить apt-get, дождаться выхода, dpkg --configure -a, зеркало archive.ubuntu.com."""
    ci = (WF / "ci.yml").read_text(encoding="utf-8")
    step = ci[ci.index("- name: браузеры Playwright"):ci.index("- name: браузерные тесты")]
    assert "timeout-minutes: 25" in step and "for i in 1 2 3" in step          # лимиты прежние
    rec = step[step.index("recover() {"):step.index("for i in 1 2 3")]
    assert "sudo pkill -x apt-get" in rec and "pgrep -x apt-get" in rec and "sudo dpkg --configure -a" in rec
    assert "azure\\.archive\\.ubuntu\\.com#archive.ubuntu.com" in rec
    loop = step[step.index("for i in 1 2 3"):]
    assert loop.index("recover") > loop.index("python -m playwright install") and "exit 1" in loop
