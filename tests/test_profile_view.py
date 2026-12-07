"""The Profile tab: its tables, dropdowns and messages in each language, and what it saves.

The rule behind these tests: the language may change what is shown and nothing else. The tables
use the names of the profile fields, the dropdowns keep the values of the profile file, and the
Level cell of the languages table always comes back as a stored value, whichever language its
text was written in.
"""

import json
import sys
from pathlib import Path

import pytest

JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
# Streamlit puts the folder of app.py on the import path by itself; pytest does not.
sys.path.insert(0, str(JOBAGENT / "ui"))

import flash  # noqa: E402
import profile_view  # noqa: E402
from i18n import LANGUAGES, load_messages, translate, translate_value  # noqa: E402
from profile_view import (  # noqa: E402
    EXPERIENCE_COLUMN_KEYS,
    LANGUAGE_COLUMN_KEYS,
    LANGUAGE_LEVELS,
    SALARY_PERIODS,
    ProfileJsonError,
    bullets,
    df_experience,
    df_languages,
    language_level_names,
    language_rows,
    problem_text,
    profile_from_json,
    salary_problem,
)
from schemas.user_profile import ProfileDraft  # noqa: E402

EVERY_LANGUAGE = list(LANGUAGES)

VALID = {
    "profile": {
        "summary": "Backend developer",
        "years_experience": 5,
        "skills": ["Python"],
        "languages": [
            {"name": "English", "level": "advanced"}, {"name": "Portuguese", "level": "native"},
        ],
        "experience": [{"role": "Developer", "company": "Acme", "years": 3}],
    },
    "preferences": {"target_roles": ["Backend developer"], "work_models": ["remote"]},
    "dealbreakers": {"contract_types": ["internship"]},
}


class Session(dict):
    """What st.session_state is for these tests: a dict that also reads and writes attributes."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name, value):
        self[name] = value


class FakeStreamlit:
    def __init__(self):
        self.session_state = Session()
        self.shown = []

    def success(self, text):
        self.shown.append(("success", text))

    def error(self, text):
        self.shown.append(("error", text))


@pytest.fixture
def st(monkeypatch, tmp_path):
    """A fake `st`, and a profile file in a temporary folder."""
    fake = FakeStreamlit()
    fake.session_state.update(version=0, json_version=0, draft=ProfileDraft())
    monkeypatch.setattr(profile_view, "st", fake)
    monkeypatch.setattr(flash, "st", fake)
    monkeypatch.setattr(profile_view, "PROFILE_PATH", tmp_path / "profile.json")
    return fake


# ----------------------------- the tables ------------------------------
def test_the_headers_are_keyed_by_the_names_of_the_profile_fields():
    draft = ProfileDraft.model_validate(VALID)
    assert list(LANGUAGE_COLUMN_KEYS) == list(df_languages(draft, "en").columns) == ["name", "level"]
    assert list(EXPERIENCE_COLUMN_KEYS) == list(df_experience(draft).columns)
    assert list(EXPERIENCE_COLUMN_KEYS) == ["role", "company", "years", "description"]


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_languages_table_has_the_same_columns_in_every_language(language):
    table = df_languages(ProfileDraft.model_validate(VALID), language)
    assert list(table.columns) == ["name", "level"]
    assert list(table["name"]) == ["English", "Portuguese"]  # what you wrote is not translated
    assert list(table["level"]) == [
        translate_value(language, "language_level", "advanced"),
        translate_value(language, "language_level", "native"),
    ]


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_level_dropdown_offers_one_name_per_level_in_order(language):
    names = language_level_names(language)
    assert names == [translate_value(language, "language_level", v) for v in LANGUAGE_LEVELS]
    assert len(set(names)) == len(LANGUAGE_LEVELS)


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_languages_come_back_as_stored_values_in_every_language(language):
    draft = ProfileDraft.model_validate(VALID)
    rows = language_rows(df_languages(draft, language), language)
    assert rows == [
        {"name": "English", "level": "advanced"}, {"name": "Portuguese", "level": "native"},
    ]
    # and they make a valid profile, which is what is saved
    data = {**VALID, "profile": {**VALID["profile"], "languages": rows}}
    assert ProfileDraft.model_validate(data).to_user_profile().profile.languages[0].level == "advanced"


@pytest.mark.parametrize("built_in", EVERY_LANGUAGE)
@pytest.mark.parametrize("read_in", EVERY_LANGUAGE)
def test_a_table_edited_before_a_language_change_still_saves_the_right_value(built_in, read_in):
    # The cell keeps the text it had when it was typed, even if the language changed after.
    draft = ProfileDraft.model_validate(VALID)
    rows = language_rows(df_languages(draft, built_in), read_in)
    assert [row["level"] for row in rows] == ["advanced", "native"]


def test_the_stored_value_itself_is_accepted_and_an_unknown_name_is_left_for_validation():
    draft = ProfileDraft.model_validate(VALID)
    table = df_languages(draft, "es")
    table.loc[0, "level"] = "advanced"  # the value, not its name
    table.loc[1, "level"] = "wizard"  # not a level in any language
    rows = language_rows(table, "es")
    assert [row["level"] for row in rows] == ["advanced", "wizard"]


def test_blank_cells_and_rows_without_a_name_are_ignored():
    draft = ProfileDraft.model_validate(VALID)
    table = df_languages(draft, "de")
    table.loc[2] = [None, "Fließend"]  # a row with a level but no language
    table.loc[3] = ["Spanish", None]  # a language without a level
    assert language_rows(table, "de") == [
        {"name": "English", "level": "advanced"}, {"name": "Portuguese", "level": "native"},
        {"name": "Spanish"},
    ]


def test_the_salary_periods_have_a_display_name_each():
    names = {k.removeprefix("value.salary_period.") for k in load_messages("en")
             if k.startswith("value.salary_period.")}
    assert names == set(SALARY_PERIODS)


# ----------------------------- the problems of the JSON text -----------
def test_a_syntax_error_is_kept_with_its_values_not_as_text():
    with pytest.raises(ProfileJsonError) as error:
        profile_from_json('{"profile": {},\n "preferences": }')
    (key, values), = error.value.problems
    assert key == "profile.json.invalid"
    assert values["line"] == 2 and isinstance(values["column"], int) and values["reason"]
    assert "Not valid JSON" in error.value.messages[0]  # the English line for tests and logs


def test_the_top_level_problem_has_no_values():
    with pytest.raises(ProfileJsonError) as error:
        profile_from_json("[]")
    assert error.value.problems == [("profile.json.not_object", {})]
    assert "top level must be an object" in error.value.messages[0]


def test_a_validation_problem_is_kept_as_pydantic_s_error_not_as_text():
    data = json.loads(json.dumps(VALID))
    data["preferences"]["target_roles"] = []
    with pytest.raises(ProfileJsonError) as error:
        profile_from_json(json.dumps(data))
    (key, values), = error.value.problems
    assert key is None and values["error"]["type"] == "too_short"  # written when it is shown
    assert "preferences → target_roles" in error.value.messages[0]
    assert "target_roles" in problem_text("es", key, values)


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_a_syntax_error_is_shown_in_every_language_with_its_place(language):
    with pytest.raises(ProfileJsonError) as error:
        profile_from_json('{"a":\n}')
    key, values = error.value.problems[0]
    text = problem_text(language, key, values)
    assert f"{values['line']}" in text and f"{values['column']}" in text and values["reason"] in text
    assert "profile.json." not in text  # the text, not the key


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_top_level_problem_reads_as_a_sentence_with_braces_in_every_language(language):
    text = translate(language, "profile.json.not_object")
    assert "{ ... }" in text and "dealbreakers" in text


def test_the_problems_are_a_markdown_list():
    assert bullets(["a", "b"]) == "- a\n- b"


# ----------------------------- loading the saved profile ---------------
def test_no_saved_profile_gives_an_empty_draft_and_no_error(st):
    draft, error = profile_view.load_saved_draft()
    assert draft == ProfileDraft() and error is None


def test_an_unreadable_profile_gives_the_exception_not_a_sentence(st):
    profile_view.PROFILE_PATH.write_text("not json", encoding="utf-8")
    draft, reason = profile_view.load_saved_draft()
    assert draft == ProfileDraft()
    assert isinstance(reason, Exception)  # written in the language of the screen when shown


def test_the_session_keeps_the_reason_not_a_translated_sentence(st):
    profile_view.PROFILE_PATH.write_text("not json", encoding="utf-8")
    del st.session_state["draft"]
    profile_view.init_state()
    assert isinstance(st.session_state["load_error"], Exception)


# ----------------------------- the JSON buttons ------------------------
def test_saving_a_broken_text_keeps_the_problems_and_writes_nothing(st):
    st.session_state["profile_json_0"] = '{"profile": '
    profile_view.save_json_clicked()
    problems = st.session_state["json_problems"]
    assert problems[0][0] == "profile.json.invalid"
    assert not profile_view.PROFILE_PATH.exists()
    assert "json_flash" not in st.session_state


def test_saving_a_good_text_writes_the_file_and_keeps_a_message_by_key(st):
    st.session_state["profile_json_0"] = json.dumps(VALID)
    profile_view.save_json_clicked()
    assert json.loads(profile_view.PROFILE_PATH.read_text(encoding="utf-8"))["preferences"][
        "target_roles"] == ["Backend developer"]
    kind, key, count, params = st.session_state["json_flash"]
    assert (kind, key, count) == ("success", "profile.json.saved", None)
    assert params == {"path": str(profile_view.PROFILE_PATH)}
    assert st.session_state["version"] == 1 and st.session_state["json_version"] == 1


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_saved_message_is_drawn_in_the_language_of_the_moment(st, language):
    st.session_state["profile_json_0"] = json.dumps(VALID)
    profile_view.save_json_clicked()  # no language is involved in the click
    flash.show_flash("json_flash", language)
    assert st.shown == [
        ("success", translate(language, "profile.json.saved", path=str(profile_view.PROFILE_PATH)))
    ]


def test_discarding_the_edits_starts_a_new_text_box_and_keeps_a_message_by_key(st):
    st.session_state["profile_json_0"] = "typed"
    profile_view.discard_json_clicked()
    assert st.session_state["json_version"] == 1 and "profile_json_0" not in st.session_state
    assert st.session_state["json_flash"][:2] == ("success", "profile.json.discarded")


# ----------------------------- the salary has no default currency ------
@pytest.mark.parametrize("sal_min, sal_max, currency, problem", [
    (1000, None, "", "currency_missing"),
    (None, 2000, "  ", "currency_missing"),
    (1000, 2000, None, "currency_missing"),
    (1000, 2000, "USD", None),
    (None, None, "", None),  # no amount: nothing to complain about
    (None, None, "EUR", None),
])
def test_an_amount_without_a_currency_is_a_problem_with_a_code(sal_min, sal_max, currency, problem):
    assert salary_problem(sal_min, sal_max, currency) == problem


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_currency_hint_and_message_exist_in_every_language(language):
    hint = translate(language, "profile.form.currency_hint")
    assert len(hint) == 3 and hint.isupper()  # a code like USD, shown as a suggestion only
    text = translate(language, "profile.form.currency_missing", example=hint)
    assert hint in text and "{" not in text


def test_a_profile_json_with_a_salary_but_no_currency_is_refused():
    data = json.loads(json.dumps(VALID))
    data["preferences"]["salary"] = {"min": 1000, "max": 2000, "period": "month"}
    with pytest.raises(ProfileJsonError) as error:
        profile_from_json(json.dumps(data))
    assert any("currency" in message for message in error.value.messages)


def test_a_profile_json_with_a_currency_is_accepted():
    data = json.loads(json.dumps(VALID))
    data["preferences"]["salary"] = {"min": 1000, "max": 2000, "currency": "EUR", "period": "year"}
    assert profile_from_json(json.dumps(data)).preferences.salary.currency == "EUR"
