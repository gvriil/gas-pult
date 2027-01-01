"""Один тяжёлый прогон на сервер (tests/heavy_lock.py): второй ждёт первого, по таймауту — ошибка, в CI замка нет."""

import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODE = ("import sys, time, heavy_lock; heavy_lock.hold('pytest', 'проба'); print('got', flush=True); "
        "time.sleep(float(sys.argv[1]))")


def _env(tmp_path, **kw):
    drop = ("CI", "GAS_PULT_TEST_LOCK", "GAS_PULT_HEAVY_LOCK_HELD", "PYTEST_XDIST_TESTRUNUID")
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env.update(XDG_RUNTIME_DIR=str(tmp_path), PYTHONPATH=str(HERE), **kw)
    return env


def _run(tmp_path, hold_s, **kw):
    return subprocess.Popen([sys.executable, "-c", CODE, str(hold_s)], env=_env(tmp_path, **kw),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def test_second_waits_then_times_out(tmp_path):
    a = _run(tmp_path, 3)
    assert a.stdout.readline().strip() == "got"
    b = _run(tmp_path, 0, GAS_PULT_TEST_LOCK_WAIT="0.5")
    out, err = b.communicate(timeout=20)
    assert b.returncode != 0 and "got" not in out
    assert "жду: идёт другой тяжёлый прогон" in err and "проба" in err and "TimeoutError" in err
    a.kill()
    a.wait()
    # ядро сняло flock вместе с процессом — следующий проходит сразу
    c = _run(tmp_path, 0)
    out, _ = c.communicate(timeout=20)
    assert c.returncode == 0 and "got" in out


def test_off_in_ci(tmp_path):
    a = _run(tmp_path, 3)
    assert a.stdout.readline().strip() == "got"
    t = time.monotonic()
    b = _run(tmp_path, 0, CI="true", GAS_PULT_TEST_LOCK_WAIT="0.5")
    out, _ = b.communicate(timeout=20)
    a.kill()
    a.wait()
    assert b.returncode == 0 and "got" in out and time.monotonic() - t < 5


def test_child_does_not_wait_for_parent(tmp_path):
    """e2e держит замок и запускает дочерний процесс (панель), который тоже берёт замок — без взаимной блокировки."""
    child = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {CODE!r}, '0'], check=True)"
    code = f"import heavy_lock; heavy_lock.hold('pytest'); {child}"
    r = subprocess.run([sys.executable, "-c", code], env=_env(tmp_path, GAS_PULT_TEST_LOCK_WAIT="1"),
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0 and "got" in r.stdout, r.stderr


def test_workers_of_one_run_do_not_wait_for_each_other(tmp_path):
    """Замок «браузер» рабочий держит до конца прогона: сосед ждал его час, и прогон ``-n`` запирал сам себя (01.01)."""
    a = _run(tmp_path, 30, PYTEST_XDIST_TESTRUNUID="run-1")
    assert a.stdout.readline().strip() == "got"
    same = _run(tmp_path, 0, PYTEST_XDIST_TESTRUNUID="run-1", GAS_PULT_TEST_LOCK_WAIT="5")
    assert "got" in same.communicate(timeout=20)[0]
    other = _run(tmp_path, 0, PYTEST_XDIST_TESTRUNUID="run-2", GAS_PULT_TEST_LOCK_WAIT="0.5")
    assert "got" not in other.communicate(timeout=20)[0]                 # чужой прогон ждёт, как и раньше
    a.kill()
    a.wait()


def test_xdist_heavy_by_arguments(tmp_path):
    import heavy_lock as hl
    files = [str(tmp_path / f"test_{i}.py") for i in range(11)]
    assert hl.xdist_heavy([]) and hl.xdist_heavy([str(tmp_path)])      # без аргументов и каталог — весь прогон
    assert not hl.xdist_heavy(files[:2])                                 # два файла — точечный
    assert not hl.xdist_heavy(files[:10]) and hl.xdist_heavy(files)      # 11 файлов — тяжёлый
    assert not hl.xdist_heavy([files[0] + "::test_a"])                   # один тест
    assert not hl.xdist_heavy([], collectonly=True) and not hl.xdist_heavy(files, collectonly=True)
