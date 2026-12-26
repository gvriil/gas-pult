"""Каталог голосов и их установка: ``<data>/voices`` (Piper), ``<data>/silero`` (Silero), ``<data>/pokka`` (Pokka)."""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from gas_pult.config import data_dir

PIPER_HF = "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU"
PIPER = {"irina": "Ирина", "dmitri": "Дмитрий", "denis": "Денис", "ruslan": "Руслан"}
SILERO_URL = "https://models.silero.ai/models/tts/ru/v5_ru.pt"
SILERO = {"xenia": "Ксения", "baya": "Бая", "kseniya": "Ксения-2", "aidar": "Айдар", "eugene": "Евгений"}
# Pokka 1.0 Q8 (GAS-133): один тембр на русский и английский, на сервере, без ключей. Код и веса — Apache-2.0, запись
# голоса Kyutai 3973 — CC0-1.0, поэтому пометки «демо» и ограничений Silero нет. Версии закреплены: пакет — номером,
# веса — коммитом Hugging Face и суммами SHA-256.
POKKA = {"pokka-3973": "Kyutai 3973"}
POKKA_PRESET = {"pokka-3973": "en-us-f"}                  # пресет в наборе Pokka — один на оба языка
POKKA_PIP = "pokka-tts==1.0.5"
POKKA_REV = "b446ce463298e0b45565b8885c6ab5d74b5e141e"
POKKA_URL = f"https://huggingface.co/bgub/pokka/resolve/{POKKA_REV}/pokka-q8"
POKKA_SUMS = """
ab8ede4792d1efb9ac0d91825737ed9ae44c7ffdb93ef98463a57afc1f11b514  model.safetensors
fdae4ba6ff648fcf19ab3fa12643a368f14ce7aa0cdfb2a7eecb14850301c23f  config.json
a3079a793bba5eaf3c02d3e2b0283503d0d7a0dc83861bd37286e7e7d1cd40b1  frontend-pin.json
631b948cc618319785a833f1d210b2d4c4278e7a2690cc0d559578e771036b46  tokenizer-v5.json
615dabde306764eafbd84afba8a6a74f51e4f7ad661e0b83fb7453d7155beb7d  voices/voices.json
be449ded6dae9556589dde9accdc56328596982e68df619246ee73a526fd2989  voices/presets/en-us-f.safetensors
d428710d59953a0025471750112ba8c60f2e9c355d6127cc3341d49097242a55  assets/en_gb.json.gz
27a7d8252ec54e0d1606bc749c2bb6ca30bd135a6b5ca90b1f0f3fdc8dd636e0  assets/en_pos.bin.gz
321b89f9cb51f374bee52c06d29a12af8bace6319266568d37c61185163f99b0  assets/en_us.json.gz
48d90776a0cbcf27e947a4a48f24c73117ae3a2aba37d53ea1568740a9e3dae9  assets/fr_ipa.json.gz
c90d5eb5144d828b1ba92b423ead39d18c765eef3060e3345f5afb5688539901  assets/ru_stress.json.gz
b96fcd897a3e9c58260b51afbac017f6c9994fb1e1851205fc45f6a199a97837  assets/zh_phrases.json.gz
2aced9f3ec5c13760b577ca004a8031d8acff3d08f4fc4f380eebbae7539962a  assets/LICENSES.md
8b7ba498bd23943bc21c371ff73086cb40c43b8261a3012d3488975e7a368b53  assets/READINGS-LICENSES.txt
"""                                                       # как у sha256sum: сумма и файл
POKKA_FILES = {name: digest for digest, name in (row.split() for row in POKKA_SUMS.split("\n") if row)}


# Карточки на экране «Голос» и в боте (/voice) — Silero и Pokka. У Silero пометка «демо»: лицензия
# некоммерческая, видит лишь владелец при ``personal_voices``. Piper в выборе нет: это тихий запасной синтез — им
# читается ответ, когда ни Silero, ни ElevenLabs недоступны, и им продолжает читать голос, выбранный раньше.
# Голос пространств по умолчанию в фазе теста (владелец 19.12: «у всех пространств поставь базово голос Ксения»).
# Silero — CC BY-NC-SA: перед платными тарифами вернуть запрет (decisions/0014, «Как отменить»).
SPACE_VOICE = "xenia"
SILERO_ORDER = ["xenia", "baya", "aidar", "eugene", "kseniya"]
ORDER = [*SILERO_ORDER, *POKKA]
FALLBACK = tuple(PIPER)                                   # запасной синтез, не выбирается
# Подпись карточки одним словом — пол голоса.
KIND = {"xenia": "женский", "baya": "женский", "aidar": "мужской", "eugene": "мужской", "kseniya": "женский",
        "irina": "женский", "dmitri": "мужской", "denis": "мужской", "ruslan": "мужской",
        "pokka-3973": "Женский · RU / EN · Локально"}
PREVIEW = "Привет! Так я буду читать ответы Claude."      # фраза «Послушать»
PREVIEW_TWO = "Привет! Так я буду читать ответы. Hello! And this is how I sound in English."   # двуязычный голос


def label(name: str) -> str:
    return PIPER.get(name) or SILERO.get(name) or POKKA.get(name) or name


def bilingual(name: str | None) -> bool:
    """Голос сам читает и русский, и английский: латиницу для него русскими буквами не переписываем."""
    return name in POKKA


def preview(name: str) -> str:
    return PREVIEW_TWO if bilingual(name) else PREVIEW


def piper_model(name: str) -> Path:
    return data_dir() / "voices" / f"ru_RU-{name}-medium.onnx"


def silero_model() -> Path:
    return data_dir() / "silero" / "v5_ru.pt"


def pokka_dir() -> Path:
    return data_dir() / "pokka" / "q8"


def pokka_ready() -> bool:
    """Веса скачаны целиком и той версии, что закреплена (метка ставится последней), пакет на месте."""
    try:
        return (pokka_dir() / ".ready").read_text(encoding="utf-8").strip() == POKKA_REV and has("pokka")
    except OSError:
        return False


def has(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


# Лицензия только для некоммерческого использования (Silero — CC BY-NC-SA): владельцу лично, если разрешено в
# config.toml (``personal_voices``); остальным людям и в установках для клиентов — скрыты.
NONCOMMERCIAL = frozenset(SILERO)


def installed(personal: bool = False) -> list[str]:
    """Установленные голоса. ``personal`` — показать и некоммерческие (Silero): только владельцу при
    ``personal_voices = true``; по умолчанию — нет."""
    out = [n for n in PIPER if piper_model(n).exists() and has("piper")]
    if personal and silero_model().exists() and has("torch"):
        out += list(SILERO)
    if pokka_ready():                                     # последним: сам по себе голос по умолчанию не меняет
        out += list(POKKA)
    return out


def broken(name: str | None, voices: list[str]) -> str:
    """Выбран голос Pokka, а он недоступен — причина для человека: другим голосом молча не подменяем (GAS-133)."""
    if name not in POKKA or name in voices:
        return ""
    return (f"голос «{label(name)}» не установлен на сервере (gas-pult voices install {name}) — "
            "установите его или выберите другой голос")


def _fetch(url: str, dst: Path, log=print):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    log(f"  ↓ {url}")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    tmp.replace(dst)


def _install_pokka(log=print):
    if not has("pokka"):
        log(f"  ↓ {POKKA_PIP}")
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--only-binary=:all:", POKKA_PIP],
                           capture_output=True, text=True, timeout=900)
        importlib.invalidate_caches()
        if r.returncode != 0 or not has("pokka"):
            raise RuntimeError(f"не поставить {POKKA_PIP}: " + " ".join((r.stderr or "").split())[-300:])
    if pokka_ready():
        return
    d = pokka_dir()
    for rel, want in POKKA_FILES.items():
        f = d / rel
        if f.exists() and _sha256(f) == want:
            continue
        _fetch(f"{POKKA_URL}/{rel}", f, log)
        if _sha256(f) != want:
            f.unlink()
            raise RuntimeError(f"{rel}: контрольная сумма не совпала — файл удалён, повторите установку")
    (d / ".ready").write_text(POKKA_REV + "\n", encoding="utf-8")


def _sha256(p: Path) -> str:
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def install(name: str, log=print):
    if name in PIPER:
        if not has("piper"):
            raise RuntimeError('Нет Piper: pip install "gas-pult[voice]"')
        m = piper_model(name)
        for p in (m, m.with_name(m.name + ".json")):
            if not p.exists():
                _fetch(f"{PIPER_HF}/{name}/medium/{p.name}", p, log)
    elif name in SILERO or name == "silero":
        if not has("torch"):
            raise RuntimeError('Нет torch: pip install "gas-pult[silero]" (см. README — колёса для CPU)')
        if not silero_model().exists():
            _fetch(SILERO_URL, silero_model(), log)
    elif name in POKKA or name == "pokka":
        _install_pokka(log)
    else:
        raise RuntimeError(f"Неизвестный голос «{name}». Есть: {', '.join([*PIPER, *SILERO, *POKKA])}")


def selectable(personal: bool = False) -> list[str]:
    """Голоса, которые можно выбрать (карточкой, /voice, настройками): установленные из ``ORDER``."""
    have = set(installed(personal))
    return [n for n in ORDER if n in have]


def cards(personal: bool = False, owner: bool = False) -> list[dict]:
    """Карточки локальных голосов в порядке ``ORDER`` (Piper — нет). Silero — только при ``personal`` (иначе их нет
    вовсе), с пометкой ``demo``; не установленные — только владельцу, с командой установки."""
    have = set(installed(personal))
    out = []
    for n in ORDER:
        if n in NONCOMMERCIAL and not personal:
            continue
        ok = n in have
        if ok or owner:
            out.append({"id": n, "name": label(n), "kind": KIND.get(n, ""), "ok": ok, "demo": n in NONCOMMERCIAL,
                        "why": "" if ok else "не установлен", "install": "" if ok else f"gas-pult voices install {n}"})
    return out
