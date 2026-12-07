"""Errors the user reads (user_errors.py): kept as a key and values, written in any language.

The pydantic errors are built by hand here, in the shape pydantic gives them (type, loc, msg,
ctx, input), so these tests do not depend on how a version of the library words its messages.
"""

import pytest

from config_store import add_domain, clean_domain
from i18n import LANGUAGES, translate
from profile_parser import ProfileInputError, parse_profile
from settings import ConfigError, load_settings
from user_errors import (
    CodedValueError, UserError, error_text, validation_line, validation_lines,
)

EVERY_LANGUAGE = list(LANGUAGES)


def err(kind: str, loc=("preferences", "target_roles"), msg="pydantic's own words", **extra):
    return {"type": kind, "loc": loc, "msg": msg, **extra}


# ----------------------------- one pydantic error ----------------------
@pytest.mark.parametrize("error, english", [
    (err("missing"), "preferences → target_roles: Field required"),
    (err("extra_forbidden", loc=("search", "time_rnage")),
     "search → time_rnage: unknown field (check the spelling)"),
    (err("too_short", ctx={"min_length": 1}),
     "preferences → target_roles: should have at least 1 item"),
    (err("string_too_short", loc=("currency",), ctx={"min_length": 3}),
     "currency: should have at least 3 characters"),
    (err("string_too_long", loc=("currency",), ctx={"max_length": 3}),
     "currency: should have at most 3 characters"),
    (err("enum", loc=("work_models", 0), ctx={"expected": "'remote', 'hybrid' or 'onsite'"}),
     "work_models → 0: should be one of: 'remote', 'hybrid', 'onsite'"),
    (err("literal_error", loc=("time_range",), ctx={"expected": "'day' or 'week'"}),
     "time_range: should be one of: 'day', 'week'"),
    (err("greater_than_equal", loc=("years",), ctx={"ge": 0}), "years: should be 0 or more"),
    (err("less_than_equal", loc=("min_score",), ctx={"le": 100}),
     "min_score: should be 100 or less"),
    (err("int_parsing", loc=("max_queries",)), "max_queries: should be a whole number"),
    (err("float_parsing", loc=("years",)), "years: should be a number"),
    (err("missing", loc=()), "(top level): Field required"),
])
def test_the_common_error_types_have_an_english_text(error, english):
    assert validation_line(error, "en") == english


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_common_error_types_are_written_in_every_language(language):
    kinds = [
        err("missing"), err("extra_forbidden"), err("too_short", ctx={"min_length": 2}),
        err("string_too_short", ctx={"min_length": 3}), err("enum", ctx={"expected": "'a' or 'b'"}),
        err("literal_error", ctx={"expected": "'a'"}), err("greater_than_equal", ctx={"ge": 1}),
        err("less_than_equal", ctx={"le": 9}), err("int_parsing"), err("float_parsing"),
    ]
    for error in kinds:
        line = validation_line(error, language)
        assert line.startswith("preferences → target_roles: ")  # field names are never translated
        assert "pydantic's own words" not in line and "validation." not in line and "{" not in line


def test_the_place_is_kept_as_written_in_the_file():
    line = validation_line(err("missing", loc=("profile", "languages", 0, "level")), "ru")
    assert line.startswith("profile → languages → 0 → level: ")


def test_an_unknown_type_shows_pydantic_s_message():
    error = err("url_parsing", msg="Input should be a valid URL")
    assert validation_line(error, "es") == "preferences → target_roles: Input should be a valid URL"


def test_a_type_without_the_context_it_needs_shows_pydantic_s_message():
    assert validation_line(err("too_short"), "de").endswith("pydantic's own words")


def test_a_value_error_of_our_own_validators_is_translated():
    error = err("value_error", loc=("salary",), msg="Value error, min cannot be greater than max",
                ctx={"error": CodedValueError("validation.salary_min_above_max")})
    assert validation_line(error, "en") == "salary: min cannot be greater than max"
    assert validation_line(error, "es") == (
        "salary: " + translate("es", "validation.salary_min_above_max")
    )


def test_a_value_error_of_somebody_else_is_shown_as_pydantic_wrote_it():
    error = err("value_error", msg="Value error, something", ctx={"error": ValueError("something")})
    assert validation_line(error, "es").endswith("Value error, something")


def test_the_given_value_is_added_only_when_asked_and_only_if_simple():
    error = err("less_than_equal", loc=("min_score",), ctx={"le": 100}, input=150)
    assert validation_line(error, "en") == "min_score: should be 100 or less"
    assert validation_line(error, "en", show_input=True) == (
        "min_score: should be 100 or less (got 150)"
    )
    listed = err("too_short", ctx={"min_length": 1}, input=[])
    assert "(got" not in validation_line(listed, "en", show_input=True)
    unknown = err("extra_forbidden", input="day")  # the value of a misspelled name says nothing
    assert "(got" not in validation_line(unknown, "en", show_input=True)


def test_russian_counts_take_their_plural_form():
    lines = {n: validation_line(err("string_too_short", ctx={"min_length": n}), "ru")
             for n in (1, 3, 5)}
    assert "символ" in lines[1] and "символа" in lines[3] and "символов" in lines[5]


def test_many_errors_give_one_line_each():
    assert len(validation_lines([err("missing"), err("int_parsing")], "pt")) == 2


# ----------------------------- the exceptions --------------------------
def test_a_user_error_reads_in_english_and_keeps_its_key():
    e = ConfigError("error.config.board_exists", domain="example.com")
    assert str(e) == "example.com is already in the list."  # what logs and the CLI show
    assert e.key == "error.config.board_exists" and e.values == {"domain": "example.com"}
    assert error_text(e, "es") == translate("es", "error.config.board_exists", domain="example.com")


def test_the_problems_of_a_user_error_are_listed_under_its_sentence():
    e = ConfigError("error.config.invalid_values", problems=[err("missing", loc=("score",))])
    assert str(e) == "These settings can't be used:\n  - score: Field required"
    assert "  - score: " in error_text(e, "de")


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_other_errors_are_shown_as_they_were_raised(language):
    assert error_text(OSError("disk full"), language) == "disk full"


def test_the_errors_of_the_app_are_user_errors():
    assert issubclass(ConfigError, UserError)
    assert issubclass(ProfileInputError, UserError) and issubclass(ProfileInputError, ValueError)


# ----------------------------- from the real code ----------------------
def test_a_bad_domain_is_explained_in_the_language():
    with pytest.raises(ConfigError) as error:
        clean_domain("not a domain")
    english = "'not a domain' is not a domain name. Use a bare domain, like example.com."
    assert str(error.value) == english
    assert "'not a domain'" in error_text(error.value, "pt")
    assert error_text(error.value, "pt") != str(error.value)


def test_a_broken_config_file_is_explained_in_the_language(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[search]\ndomains = ["https://gupy.io"]\n[score]\nmin_score = 150\n')
    with pytest.raises(ConfigError) as error:
        load_settings(path)
    english = str(error.value)
    assert english.startswith(f"Invalid settings in {path}:")
    assert "search → domains: 'https://gupy.io' should be a bare domain name" in english
    assert "score → min_score: should be 100 or less (got 150)" in english
    spanish = error_text(error.value, "es")
    assert "search → domains: 'https://gupy.io' debe ser solo un nombre de dominio" in spanish
    assert "score → min_score: debe ser 100 o menos (se recibió 150)" in spanish


def test_a_duplicate_board_is_explained_in_the_language(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[search]\ndomains = ["example.com"]\n')
    with pytest.raises(ConfigError) as error:
        add_domain("example.com", path)
    assert error_text(error.value, "ru") == "example.com уже есть в списке."


def test_an_empty_profile_input_is_explained_in_the_language():
    with pytest.raises(ProfileInputError) as error:
        parse_profile("", "  ", model="fake:model")
    assert str(error.value) == "Upload a CV or write something about yourself first."
    assert error_text(error.value, "es") == translate("es", "error.profile.no_input")


def test_a_prompt_error_is_explained_in_the_language(tmp_path, monkeypatch):
    import prompt_store
    from prompt_store import PromptError

    with pytest.raises(PromptError) as error:
        prompt_store.save_prompt("parse", "   ", "es")
    assert str(error.value) == "The prompt is empty. Write the instructions, or restore the default."
    assert error_text(error.value, "es") == translate("es", "error.prompt.empty")
    with pytest.raises(PromptError) as error:
        prompt_store.save_prompt("parse", "x" * (prompt_store.MAX_PROMPT_CHARS + 1), "de")
    assert "Länge:" in error_text(error.value, "de") and "Length:" in str(error.value)
