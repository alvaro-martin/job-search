"""Tests for i18n.py: lookup, fallbacks, placeholders, plurals and reading the files.

Run from the project root:  pytest tests/test_i18n.py
"""

import pytest

import i18n
from i18n import (
    LANGUAGES,
    load_messages,
    placeholders,
    plural_form,
    translate,
    translate_plural,
    translate_value,
)


@pytest.fixture
def fake_catalog(monkeypatch):
    """Replace the files with a tiny catalog, so the tests don't depend on real translations."""
    catalog = {
        "en": {
            "greeting": "Hello {name}",
            "only_english": "Only in English",
            "plain": "Plain text",
            "braces": "Use {{curly}} braces, {name}",
            "items": {"one": "{count} item", "other": "{count} items"},
            "value.status.new": "New",
        },
        "es": {
            "greeting": "Hola {name}",
            "items": {"one": "{count} elemento", "other": "{count} elementos"},
            "value.status.new": "Nuevo",
        },
        "ru": {
            # no "few" form: the lookup must still find a text
            "items": {"one": "{count} штука", "many": "{count} штук"},
        },
    }
    monkeypatch.setattr(i18n, "load_messages", lambda language: catalog[language])
    monkeypatch.setitem(i18n.LANGUAGES, "ru", "Русский")
    return catalog


# ----------------------------- plural forms ----------------------------
@pytest.mark.parametrize("language", ["en", "es", "pt", "de"])
@pytest.mark.parametrize("count, form", [
    (1, "one"), (0, "other"), (2, "other"), (5, "other"), (11, "other"), (21, "other"),
    (100, "other"), (101, "other"),
])
def test_languages_with_two_forms(language, count, form):
    assert plural_form(language, count) == form


@pytest.mark.parametrize("count, form", [
    (1, "one"), (2, "few"), (5, "many"), (11, "many"), (21, "one"), (22, "few"),
    (25, "many"), (100, "many"), (101, "one"),
    # the teens are always "many", even though they end in 1, 2, 3 or 4
    (0, "many"), (12, "many"), (13, "many"), (14, "many"), (111, "many"), (112, "many"),
    (121, "one"), (124, "few"),
])
def test_russian_has_three_forms(count, form):
    assert plural_form("ru", count) == form


def test_an_unknown_language_uses_the_english_rule():
    assert plural_form("xx", 1) == "one"
    assert plural_form("xx", 5) == "other"


def test_every_language_has_a_plural_rule_and_its_forms():
    assert set(i18n.PLURAL_RULES) == set(LANGUAGES)
    assert set(i18n.PLURAL_FORMS) == set(LANGUAGES)
    for language, forms in i18n.PLURAL_FORMS.items():
        # the rule can only return forms the language declares
        assert {plural_form(language, n) for n in range(0, 200)} <= set(forms)


# ----------------------------- translating -----------------------------
def test_the_chosen_language_is_used(fake_catalog):
    assert translate("es", "greeting", name="Ana") == "Hola Ana"


def test_a_missing_key_falls_back_to_english(fake_catalog):
    assert translate("es", "only_english") == "Only in English"


def test_a_key_missing_everywhere_is_shown_as_the_key(fake_catalog):
    assert translate("es", "no.such.key") == "no.such.key"
    assert translate("en", "no.such.key") == "no.such.key"


def test_an_unknown_language_falls_back_to_english(fake_catalog):
    assert translate("xx", "greeting", name="Ana") == "Hello Ana"


def test_placeholders_can_be_reordered_by_each_language(fake_catalog):
    fake_catalog["es"]["greeting"] = "{name}, hola"
    assert translate("es", "greeting", name="Ana") == "Ana, hola"


def test_doubled_braces_are_literal(fake_catalog):
    assert translate("en", "braces", name="Ana") == "Use {curly} braces, Ana"


def test_a_missing_parameter_does_not_crash(fake_catalog):
    # the mistake stays visible (the text as written) instead of raising KeyError
    assert translate("en", "greeting") == "Hello {name}"


def test_a_value_with_braces_is_not_formatted_again(fake_catalog):
    assert translate("en", "greeting", name="{evil}") == "Hello {evil}"


def test_a_plural_used_without_a_count_shows_the_key(fake_catalog):
    assert translate("en", "items") == "items"


def test_a_plain_text_used_with_a_count_still_works(fake_catalog):
    assert translate_plural("en", "plain", 3) == "Plain text"


def test_plural_chooses_the_form_and_fills_count(fake_catalog):
    assert translate_plural("en", "items", 1) == "1 item"
    assert translate_plural("en", "items", 3) == "3 items"
    assert translate_plural("es", "items", 1) == "1 elemento"


def test_plural_falls_back_to_english_when_the_language_lacks_the_key(fake_catalog):
    del fake_catalog["es"]["items"]
    assert translate_plural("es", "items", 2) == "2 items"


def test_a_missing_plural_form_uses_another_one_of_the_same_text(fake_catalog):
    # Russian "few" is missing in the fake: "many" is used instead of crashing
    assert translate_plural("ru", "items", 3) == "3 штук"
    assert translate_plural("ru", "items", 21) == "21 штука"


# ----------------------------- the display name of a stored value ------
def test_a_value_is_shown_with_its_label(fake_catalog):
    assert translate_value("es", "status", "new") == "Nuevo"
    assert translate_value("en", "status", "new") == "New"


def test_a_value_without_a_label_is_shown_as_it_is(fake_catalog):
    # data, not interface text: an unknown status is shown, not turned into a key
    assert translate_value("es", "status", "archived") == "archived"


def test_a_value_without_a_translation_uses_the_english_label(fake_catalog):
    assert translate_value("ru", "status", "new") == "New"


# ----------------------------- placeholders() --------------------------
def test_placeholders_are_found_by_name():
    assert placeholders("{shown} of {total} jobs") == {"shown", "total"}
    assert placeholders("No placeholders") == set()
    assert placeholders("{a} {a}") == {"a"}


def test_doubled_braces_are_not_placeholders():
    assert placeholders("{{not}} a {real} one") == {"real"}


# ----------------------------- reading the files -----------------------
@pytest.fixture
def locales_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "LOCALES_DIR", tmp_path)
    load_messages.cache_clear()
    yield tmp_path
    load_messages.cache_clear()  # don't leave the temporary files in the cache


def test_plural_forms_are_grouped_under_their_key(locales_dir):
    (locales_dir / "en.toml").write_text(
        '"a" = "Text"\n"n#one" = "{count} job"\n"n#other" = "{count} jobs"\n', encoding="utf-8"
    )
    assert load_messages("en") == {"a": "Text", "n": {"one": "{count} job", "other": "{count} jobs"}}


def test_a_key_cannot_be_a_text_and_a_plural(locales_dir):
    (locales_dir / "en.toml").write_text('"n" = "Text"\n"n#one" = "One"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        load_messages("en")


def test_a_value_that_is_not_a_text_is_refused(locales_dir):
    (locales_dir / "en.toml").write_text('"n" = 3\n', encoding="utf-8")
    with pytest.raises(ValueError):
        load_messages("en")


def test_the_real_english_file_loads_and_has_the_app_title():
    load_messages.cache_clear()
    assert translate("en", "app.title") == "Job Agent"


# ----------------------------- the real Russian files ------------------
@pytest.mark.parametrize("count, noun", [
    (1, "запуск,"), (2, "запуска,"), (5, "запусков,"), (11, "запусков,"), (21, "запуск,"),
    (22, "запуска,"), (25, "запусков,"), (100, "запусков,"), (101, "запуск,"),
])
def test_the_russian_history_text_declines_the_noun(count, noun):
    text = translate_plural("ru", "jobs.history.count", count)
    assert f" {count} {noun}" in text


@pytest.mark.parametrize("total, noun", [
    (1, "вакансии."), (2, "вакансий."), (5, "вакансий."), (11, "вакансий."), (21, "вакансии."),
    (22, "вакансий."), (25, "вакансий."), (100, "вакансий."), (101, "вакансии."),
])
def test_the_russian_jobs_count_declines_the_noun(total, noun):
    text = translate_plural("ru", "jobs.count", total, shown=1, total=total)
    assert text.startswith(f"1 из {total} {noun}")


def test_the_english_count_is_singular_only_for_one():
    assert translate_plural("en", "jobs.count", 1, shown=1, total=1).startswith("1 of 1 job.")
    assert translate_plural("en", "jobs.count", 0, shown=0, total=0).startswith("0 of 0 jobs.")
