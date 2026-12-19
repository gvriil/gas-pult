"""Роль — подпись («Владелец бизнеса»), вид — полный.

19.12, alexey-354: «Роль: Разработчик или инженер»; владелец: «интерфейс у всех как у хозяина»."""
from gas_pult import personas


def test_role_does_not_cut_caps_in_both_modes():
    full = personas.effective(personas.DEFAULT, [], [], personas.ALL)
    for p in personas.PERSONAS:
        caps = personas.effective(p, [], [], personas.ALL)
        assert full <= caps, p                                   # роль ничего не убирает
        assert not personas.simple(caps), p                      # и простой режим сама не включает
    # простой режим — только если владелец закрыл инженерное (нет сессий в потолке) или человек сам скрыл
    assert personas.simple(personas.effective("business_owner", [], ["cap.dev_sessions"], personas.ALL))
    assert personas.simple(personas.effective("developer", [], [], personas.ALL - {"cap.dev_sessions"}))
