"""GAS-70, этап P1: профиль компьютера на Windows и вердикт «подходит ли для Windows 11» — по пунктам, с причиной
от Microsoft. Сценарий PowerShell зашит в мосте (без аргументов, только чтение); здесь — вердикт на подменённых
профилях."""

import json
import re
import subprocess

import pytest
from test_bridge import BRIDGE, node_ok

pytestmark = pytest.mark.skipif(not node_ok(), reason="нужен Node 22+")
JS = BRIDGE.read_text(encoding="utf-8")


def node(expr: str):
    js = f"import * as b from {json.dumps(BRIDGE.as_uri())}; console.log(JSON.stringify({expr}));"
    out = subprocess.Popen(["node", "--input-type=module", "-e", js], stdout=subprocess.PIPE,
                           text=True).communicate(timeout=30)[0]
    return json.loads(out)


BASE = {"os": {"caption": "Microsoft Windows 10 Pro", "display": "22H2", "build": "19045", "ubr": 5131,
               "edition": "Professional", "arch": "64-bit"},
        "ram_gb": 8, "cpu": {"name": "Intel(R) Core(TM) i5-10400 CPU @ 2.90GHz", "cores": 6, "mhz": 2904},
        "disk": {"size_gb": 237, "free_gb": 120.5}, "firmware": "UEFI", "secure_boot": True,
        "tpm": {"present": True, "version": "2.0"}, "reboot_pending": False, "activated": True, "ms": []}


def verdict(**over):
    return node(f"b.win11Verdict({json.dumps({**BASE, **over})})")


def test_fits():
    v = verdict()
    assert v["fits"] is True and all(x["ok"] is True for x in v["items"])


def test_old_cpu_and_microsoft_reason():
    v = verdict(cpu={"name": "Intel(R) Core(TM) i5-6500 CPU @ 3.20GHz", "cores": 4, "mhz": 3192},
                ms=[{"target": "NI22H2", "red": "CpuFms", "upgex": "Red"}])
    assert v["fits"] is False and v["ms"] == ["процессор не из списка поддерживаемых"]
    cpu = next(x for x in v["items"] if x["what"] == "Процессор")
    assert cpu["ok"] is False and "6-го поколения" in cpu["have"] and "нельзя" in cpu["fix"]


def test_bios_no_tpm_low_space():
    v = verdict(firmware="BIOS", secure_boot=None, tpm={"present": False}, disk={"size_gb": 120, "free_gb": 9})
    bad = {x["what"] for x in v["items"] if x["ok"] is False}
    assert v["fits"] is False and {"Загрузка", "Безопасная загрузка", "TPM", "Свободное место"} <= bad


def test_unknown_tpm_is_not_a_guess():
    v = verdict(tpm={"present": None, "source": "нет прав"})
    assert v["fits"] is None                                            # «не ясно», а не «подходит»
    assert next(x for x in v["items"] if x["what"] == "TPM")["ok"] is None


def test_cpu_generations():
    got = node("['Intel(R) Core(TM) i7-8550U', 'Intel(R) Core(TM) i7-7700', 'Intel(R) Core(TM) i5-12400', "
               "'AMD Ryzen 5 3600 6-Core Processor', 'AMD Ryzen 5 2500U', 'AMD Ryzen 7 1700', "
               "'Intel(R) Celeron(R) N4000'].map((n) => b.cpuGen(n).ok)")
    assert got == [True, None, True, True, None, False, None]


def test_notes_and_text():
    p = {**BASE, "reboot_pending": True, "bitlocker": "on", "activated": False,
         "ms": [{"red": "Tpm UefiSecureBoot", "upgex": "Red"}]}
    t = node(f"b.win11Text({json.dumps(p)})")
    assert t.splitlines()[1] == "Не подходит для Windows 11."
    assert "нет TPM 2.0; нет UEFI с безопасной загрузкой" in t
    assert "ждёт перезагрузки" in t and "BitLocker" in t and "не активирована" in t


def test_script_reads_no_personal_data():
    """В профиле нет имени пользователя, имени компьютера, серийных номеров и ключей."""
    ps = re.search(r"export const PROFILE_PS = String\.raw`(.*?)`;", JS, re.S).group(1)
    for bad in ("USERNAME", "COMPUTERNAME", "SerialNumber", "ProductId", "PartialProductKey", "UUID", "Get-Content",
                "Invoke-WebRequest", "Set-", "Remove-", "Start-Process"):
        assert bad not in ps, bad
    assert "ConvertTo-Json" in ps and "TargetVersionUpgradeExperienceIndicators" in ps


def test_profile_only_on_windows_and_parses_output():
    fake = json.dumps(BASE)
    got = node("await (async () => { const out = [];"
               " try { await b.systemProfile('linux'); } catch (e) { out.push(e.message); }"
               " out.push(await b.systemProfile('win32', async (cmd, args) => {"
               " out.push(cmd, args.includes('-EncodedCommand'));"
               f" return '\\uFEFF' + {json.dumps(fake)}; }}));"
               " return out; })()")
    assert got[0] == "профиль компьютера — пока только на Windows"
    assert got[1:3] == ["powershell.exe", True]
    assert got[3].splitlines()[1] == "Подходит для Windows 11."
