"""Голос пространств по умолчанию — Ксения (Silero xenia) в фазе теста; людям вне пространств — как было."""
from types import SimpleNamespace

from gas_pult.panel.voice import VoicePart
from gas_pult.voice import catalog

ALL = ["irina", "dmitri", "xenia", "baya"]


def panel(state_voice=None):
    p = VoicePart.__new__(VoicePart)
    p.pult = SimpleNamespace(state=lambda: {"voice": state_voice} if state_voice else {})
    return p


def test_space_gets_xenia_by_default():
    assert catalog.SPACE_VOICE == "xenia"
    assert VoicePart.voice(panel(), ALL, personal=True, space=True) == "xenia"
    # выбор голоса владельцем пространству не навязывается: у пространства — Ксения
    assert VoicePart.voice(panel("baya"), ALL, personal=True, space=True) == "xenia"


def test_without_silero_space_falls_back_to_piper():
    assert VoicePart.voice(panel(), ["irina", "dmitri"], space=True) == "irina"


def test_owner_choice_unchanged():
    assert VoicePart.voice(panel("baya"), ALL, personal=True) == "baya"
    assert VoicePart.voice(panel(), ALL, personal=True) == "irina"


def test_route_personal_only_owner_or_space_in_test_phase():
    from gas_pult.routes import voice as rv

    def req(role, space, test_phase=True, personal_voices=True):
        cfg = SimpleNamespace(personal_voices=personal_voices, test_phase=test_phase)
        return SimpleNamespace(panel=SimpleNamespace(cfg=cfg), who=lambda: ("tg", role, None), space=lambda: space)

    assert rv.personal(req("owner", ""))
    assert rv.personal(req("member", "alexey-354"))
    assert not rv.personal(req("member", ""))                             # человек вне пространств — как было
    assert not rv.personal(req("member", "alexey-354", test_phase=False))  # фаза теста окончена — запрет вернулся
    assert not rv.personal(req("owner", "", personal_voices=False))
