"""Локальное уточнение явных пробелов: без модели и без блокировки короткого продолжения."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

INDEX = Path(__file__).resolve().parents[1] / "src/gas_pult/web/index.html"
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="Для проверки JavaScript нужен Node")
def test_prompt_review_does_not_guess_at_context():
    src = INDEX.read_text(encoding="utf-8").split("// prompt-review:begin\n")[1].split("// prompt-review:end")[0]
    cases = [
        ["Проверь, пожалуйста!", True, False, "goal"],
        ["Сделай это", True, False, "goal"],
        ["Продолжай", False, False, ""],
        ["Проверь", True, True, ""],
        ["/continue", True, False, ""],
        ["Проверь прикреплённый файл.", False, False, "attachment"],
        ["Проверь файл во вложении.", False, True, ""],
        ["Сравни две суммы: 100 и 120.", True, False, ""],
        ["Сверь файл из предыдущего сообщения.", False, False, ""],
        ["Read the attached file.", False, False, "attachment"],
        ["Please fix this", True, False, "goal"],
    ]
    script = src + "\nfor (const [t,f,a,want] of " + json.dumps(cases) + ") {\n"
    script += "const got=promptGap(t,f,a); if (got!==want) throw Error(t+': '+got+' != '+want); }"
    result = subprocess.run([NODE], input=script, text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
