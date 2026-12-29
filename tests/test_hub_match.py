"""Сопоставление контактов (hub/match.py, T609 PR 2): «Точно» / «Вероятно» / «возможно, тёзки» с причиной; ложных в
«Точно» нет; «Разные люди» запоминается; общие ящики, имена без фамилии, группы — не предлагаем. Данные выдуманные."""

from gas_pult.hub import match, signals, store


def S(svc, chat, kind, value, source="x"):
    return signals.row(svc, chat, kind, value, source)


def run(tmp_path, rows, people=()):
    hub = store.Hub(tmp_path / "hub.sqlite3")
    for name, chats in people:
        e = hub.add_entity("human", name)
        for svc, chat in chats:
            hub.add_channel(e["id"], svc, chat=chat, confirmed=True)
    return hub, match.find(hub, rows)


def names(res, level):
    return {frozenset((p["a"]["name"], p["b"]["name"])) for p in res[level]}


def test_same_phone_in_any_form_and_lid_is_exact(tmp_path):
    rows = [S("whatsapp", "111@lid", "phone", "79120000001", "lid-mapping"),
            S("whatsapp", "111@lid", "name", "Анна К."),
            S("max", "42", "phone", "79120000001", "profile"), S("max", "42", "name", "Аня Королёва"),
            S("telegram", "7", "phone", "79120000001", "profile")]
    _, res = run(tmp_path, rows)
    assert res["counts"]["exact"] == 3 and not res["probable"] and not res["namesake"]
    assert all(p["why"] == "тот же телефон" for p in res["exact"])


def test_same_phone_with_totally_different_names_is_not_exact(tmp_path):
    """Общий номер (офис, семья): не «Точно», а «Вероятно» с оговоркой."""
    rows = [S("max", "1", "phone", "79120000001"), S("max", "1", "name", "Борис Орлов"),
            S("telegram", "2", "phone", "79120000001"), S("telegram", "2", "name", "Вера Лисина")]
    _, res = run(tmp_path, rows)
    assert not res["exact"] and len(res["probable"]) == 1 and "имена разные" in res["probable"][0]["why"]


def test_same_email_exact_but_shared_mailbox_never(tmp_path):
    rows = [S("mail", "anna@firma.ru", "email", "anna@firma.ru"), S("mail", "anna@firma.ru", "name", "Анна К."),
            S("max", "42", "name", "Анна К."), S("max", "42", "phone", "79120000001")]
    people = [("Анна Королёва", [("max", "42")])]
    hub, res = run(tmp_path, rows, people)
    assert not res["exact"]                                           # почта и MAX ничем не связаны: только имя
    hub.add_channel(hub.listing()[0]["id"], "mail", value="anna@firma.ru")
    assert match.find(hub, rows)["counts"]["exact"] == 1              # адрес человека совпал с почтой отправителя
    shared = [S("mail", "info@firma.ru", "email", "info@firma.ru", "shared"),
              S("mail", "office@firma.ru", "email", "office@firma.ru", "shared")]
    other = match.find(store.Hub(tmp_path / "other.sqlite3"), shared)
    assert other["counts"] == {"exact": 0, "probable": 0, "namesake": 0}


def test_namesakes_with_different_phones_are_never_exact_or_probable(tmp_path):
    """Одно ФИО и разные телефоны — «возможно, тёзки», в «Точно» нельзя."""
    rows = [S("max", "1", "name", "Иван Петров"), S("max", "1", "phone", "79120000001"),
            S("telegram", "2", "name", "Петров Иван"), S("telegram", "2", "phone", "79120000002")]
    _, res = run(tmp_path, rows)
    assert not res["exact"] and not res["probable"] and res["counts"]["namesake"] == 1


def test_same_fio_without_phones_or_with_one_phone_is_probable(tmp_path):
    rows = [S("max", "1", "name", "Иван Петров"), S("telegram", "2", "name", "Петров Иван"),
            S("max", "3", "name", "Вера Лисина"), S("whatsapp", "4@lid", "name", "Вера Лисина"),
            S("whatsapp", "4@lid", "phone", "79120000009")]
    _, res = run(tmp_path, rows)
    assert not res["exact"] and res["counts"]["probable"] == 2
    assert {p["why"] for p in res["probable"]} == {"то же ФИО в другом порядке", "то же ФИО"}


def test_short_names_and_translit_are_probable_only(tmp_path):
    rows = [S("max", "1", "name", "Костя Иванов"), S("telegram", "2", "name", "Константин Иванов"),
            S("max", "3", "name", "Elena Smirnova"), S("telegram", "4", "name", "Елена Смирнова"),
            S("max", "5", "name", "Юрий Козлов"), S("telegram", "6", "name", "Yuriy Kozlov")]
    _, res = run(tmp_path, rows)
    assert not res["exact"] and res["counts"]["probable"] == 3
    why = {p["why"] for p in res["probable"]}
    assert "то же ФИО, имя в краткой форме" in why and "то же ФИО латиницей и кириллицей" in why


def test_name_without_surname_and_groups_are_not_suggested(tmp_path):
    rows = [S("max", "1", "name", "Анна"), S("telegram", "2", "name", "Анна"),
            S("whatsapp", "9@g.us", "name", "Иван Петров"), S("max", "3", "name", "Иван Петров"),
            S("telegram", "4", "name", "Костя"), S("max", "5", "name", "Константин")]
    _, res = run(tmp_path, rows)
    assert res["counts"] == {"exact": 0, "probable": 0, "namesake": 0}


def test_same_nick_and_signature_phone_are_probable(tmp_path):
    rows = [S("telegram", "1", "nick", "vera_k"), S("max", "2", "nick", "https://vk.com/vera_k"),
            S("mail", "a@f.ru", "email", "a@f.ru", "header"), S("mail", "a@f.ru", "phone", "79120000003", "signature"),
            S("max", "3", "phone", "79120000003", "profile")]
    _, res = run(tmp_path, rows)
    assert {p["reason"] for p in res["probable"]} == {"nick", "signature"} and not res["exact"]


def test_different_people_is_remembered_and_works_both_ways(tmp_path):
    rows = [S("max", "1", "phone", "79120000001"), S("telegram", "2", "phone", "79120000001")]
    hub, res = run(tmp_path, rows)
    assert res["counts"]["exact"] == 1
    p = res["exact"][0]
    assert hub.distinct_add([p["b"]["key"]], [p["a"]["key"]]) == 1
    assert hub.distinct_add([p["a"]["key"]], [p["b"]["key"]]) == 0          # повтор — не дубль
    assert match.find(hub, rows)["counts"]["exact"] == 0
    assert len(hub.distinct_set()) == 1


def test_whatsapp_pair_of_same_person_is_folded_on_import_not_suggested(tmp_path):
    rows = [S("whatsapp", "111@lid", "phone", "79120000001"), S("whatsapp", "79120000001@s.whatsapp.net", "phone",
                                                                "79120000001")]
    _, res = run(tmp_path, rows)
    assert res["counts"]["exact"] == 0


def test_existing_people_and_merged_ones_are_handled(tmp_path):
    rows = [S("max", "1", "phone", "79120000001"), S("telegram", "2", "phone", "79120000001")]
    hub, res = run(tmp_path, rows, [("Анна К.", [("max", "1")]), ("Аня К.", [("telegram", "2")])])
    assert res["counts"]["exact"] == 1 and res["exact"][0]["a"]["entity"] and res["exact"][0]["b"]["entity"]
    a, b = hub.listing()
    hub.merge(a["id"], b["id"], confirmed=True)
    assert match.find(hub, rows)["counts"]["exact"] == 0                    # уже объединены — не предлагаем


def test_shared_number_of_many_is_not_suggested(tmp_path):
    rows = [S("max", str(i), "phone", "74950000000") for i in range(15)]
    _, res = run(tmp_path, rows)
    assert res["counts"]["exact"] == 0 and res["counts"]["probable"] == 0


def test_loose_keys_and_given_names():
    assert match.loose("Константин") == match.loose("Konstantin")
    assert match.loose("Королёва") == match.loose("Koroleva")
    assert match.given("костя") == "константин" and match.given("вера") == "вера"


# ---------- действия: предпросмотр, объединение, отмена, «Разные люди» ----------
def pair(res, level="exact"):
    p = res[level][0]
    return [p["a"]["key"], p["b"]["key"]]


def test_two_unlinked_chats_become_one_new_person_and_undo_archives_it(tmp_path):
    rows = [S("max", "1", "phone", "79120000001"), S("max", "1", "name", "Анна К."),
            S("telegram", "2", "phone", "79120000001"), S("telegram", "2", "name", "Аня Королёва")]
    hub, res = run(tmp_path, rows)
    pv = match.preview(hub, [pair(res)], rows)
    assert pv[0]["act"] == "new" and pv[0]["moves"] == 2 and not hub.listing()      # предпросмотр ничего не меняет
    with __import__("pytest").raises(PermissionError):
        match.merge_pairs(hub, [pair(res)], rows=rows)
    out = match.merge_pairs(hub, [pair(res)], confirmed=True, rows=rows)
    assert len(out["done"]) == 1 and not out["skipped"]
    (ent,) = hub.listing()
    assert sorted((c["svc"], c["chat"]) for c in ent["channels"]) == [("max", "1"), ("telegram", "2")]
    assert match.find(hub, rows)["counts"]["exact"] == 0                             # уже вместе
    assert match.undo(hub, out["undo"]) == {"undone": 3}
    assert not hub.listing() and len(hub.listing(archived=True)) == 1                # человек в архиве, данные целы
    assert match.find(hub, rows)["counts"]["exact"] == 1                             # снова предлагается


def test_person_plus_chat_is_linked_and_two_people_are_merged_with_undo(tmp_path):
    rows = [S("max", "1", "phone", "79120000001"), S("telegram", "2", "phone", "79120000001"),
            S("whatsapp", "3@lid", "phone", "79120000002"), S("whatsapp", "3@lid", "name", "Вера К."),
            S("mail", "v@f.ru", "email", "v@f.ru"), S("mail", "v@f.ru", "name", "Вера К.")]
    hub, res = run(tmp_path, rows, [("Анна", [("max", "1")]), ("Вера К.", [("whatsapp", "3@lid")])])
    out = match.merge_pairs(hub, [pair(res)], confirmed=True, rows=rows)
    assert out["done"][0]["act"] == "link" and out["undo"][0]["op"] == "unlink"
    ent = {e["name"]: e for e in hub.listing()}["Анна"]
    assert {c["svc"] for c in ent["channels"]} == {"max", "telegram"}
    match.undo(hub, out["undo"])
    assert {c["svc"] for c in {e["name"]: e for e in hub.listing()}["Анна"]["channels"]} == {"max"}


def test_two_people_are_merged_by_flag_and_undo_removes_the_flag(tmp_path):
    rows = [S("max", "1", "phone", "79120000001"), S("telegram", "2", "phone", "79120000001")]
    hub, res = run(tmp_path, rows, [("Анна К.", [("max", "1")]), ("Аня К.", [("telegram", "2")])])
    out = match.merge_pairs(hub, [pair(res)], confirmed=True, rows=rows)
    assert out["done"][0]["act"] == "merge" and out["undo"][0]["op"] == "unmerge"
    (main,) = hub.listing()
    assert len(main["channels"]) == 2 and len(main["merged"]) == 1
    match.undo(hub, out["undo"])
    assert len(hub.listing()) == 2


def test_different_people_through_the_api_functions_and_unknown_pair_is_skipped(tmp_path):
    rows = [S("max", "1", "phone", "79120000001"), S("telegram", "2", "phone", "79120000001")]
    hub, res = run(tmp_path, rows)
    assert match.different(hub, [pair(res)], rows) == {"marked": 1}
    assert match.find(hub, rows)["counts"]["exact"] == 0
    out = match.merge_pairs(hub, [["max|9", "telegram|9"]], confirmed=True, rows=rows)
    assert not out["done"] and "уже нет" in out["skipped"][0]["why"]


def test_routes_are_member_only_scoped_and_never_send():
    from gas_pult import access, api_spec
    new = {"/api/hub/matches", "/api/hub/signals", "/api/hub/match"}
    assert new <= set(access.HUB) <= access.SPACE_CLOSED and new <= access.MEMBER_ONLY
    assert all(p in api_spec.scan() for p in new)
