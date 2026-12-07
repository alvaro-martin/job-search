"""The Profile tab drawn headless (Streamlit AppTest) in every language.

It checks that no language makes the tab raise an exception, that the texts and the options of
the dropdowns are the ones of the chosen language, that what you typed outside the form is kept
when the language changes, and that the messages of the JSON editor are drawn in the language of
the moment. The profile file is a temporary one.
"""

import json
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
sys.path.insert(0, str(JOBAGENT / "ui"))

import profile_view  # noqa: E402
from i18n import LANGUAGES, load_messages, translate, translate_value  # noqa: E402
from user_errors import error_text  # noqa: E402
from schemas.user_profile import UserProfile  # noqa: E402

LANGUAGE_KEY = "language"  # i18n.LANGUAGE_STATE_KEY

VALID = {
    "profile": {
        "summary": "Backend developer",
        "years_experience": 5,
        "skills": ["Python"],
        "languages": [{"name": "English", "level": "advanced"}],
        "experience": [{"role": "Developer", "company": "Acme", "years": 3}],
    },
    "preferences": {
        "target_roles": ["Backend developer"], "seniority": ["senior"], "work_models": ["remote"],
    },
    "dealbreakers": {"contract_types": ["internship"]},
}


def profile_tab():
    """The script AppTest runs: the tab, as app.py draws it."""
    import profile_view

    profile_view.render()


def describe(at: AppTest) -> str:
    """What is on the page, for the message of a failed assertion."""
    lines = []
    for kind in ("exception", "error", "warning", "success", "caption"):
        try:
            lines.append(f"{kind}: {[element.value for element in getattr(at, kind)]}")
        except Exception as e:  # noqa: BLE001 - this is only a diagnostic
            lines.append(f"{kind}: unavailable ({e!r})")
    return "\n".join(lines)


@pytest.fixture
def saved(tmp_path, monkeypatch) -> Path:
    """A saved profile in a temporary folder, and the tab pointed at it."""
    path = tmp_path / "profile.json"
    UserProfile.model_validate(VALID).save(path)
    monkeypatch.setattr(profile_view, "PROFILE_PATH", path)
    return path


def app_in(language: str) -> AppTest:
    at = AppTest.from_function(profile_tab, default_timeout=20)
    at.session_state[LANGUAGE_KEY] = language
    return at


def texts(elements) -> list[str]:
    return [element.value for element in elements]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_profile_tab_draws_in_every_language(saved, language):
    at = app_in(language).run()
    assert not at.exception, describe(at)
    messages = load_messages(language)
    assert texts(at.subheader) == [messages["profile.step1.title"], messages["profile.step2.title"]]
    assert [tab.label for tab in at.tabs] == [messages["profile.tab.form"], messages["profile.tab.json"]]
    assert at.button(key="profile_analyze").label == messages["profile.analyze"]
    assert at.text_area(key="profile_notes").label == messages["profile.notes.label"]
    assert at.text_area(key="summary_0").label == messages["profile.form.summary"]
    assert at.button(key="profile_json_save").label == messages["profile.save"]
    assert at.expander[0].label == messages["profile.saved_title"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_dropdowns_show_names_in_the_chosen_language(saved, language):
    at = app_in(language).run()
    for key, group, values in (
        ("seniority_0", "seniority", profile_view.SENIORITY),
        ("work_models_0", "work_model", profile_view.WORK_MODELS),
        ("contract_types_0", "contract_type", profile_view.CONTRACT_TYPES),
        ("d_work_models_0", "work_model", profile_view.WORK_MODELS),
        ("d_contracts_0", "contract_type", profile_view.CONTRACT_TYPES),
    ):
        names = [translate_value(language, group, value) for value in values]
        assert at.multiselect(key=key).options == names, key
    assert at.selectbox(key="period_0").options == [
        translate_value(language, "salary_period", p) for p in profile_view.SALARY_PERIODS
    ]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_currency_is_empty_with_a_hint_of_the_language(saved, language):
    at = app_in(language).run()
    box = at.text_input(key="currency_0")
    assert box.value == ""  # no default currency: the user writes it
    assert box.placeholder == translate(language, "profile.form.currency_hint")


# ----------------------------- changing the language -------------------
def test_changing_the_language_keeps_what_you_typed_outside_the_form(saved):
    at = app_in("en").run()
    at.text_area(key="profile_notes").set_value("Remote only, no PHP.").run()
    for language in ("de", "ru", "es", "pt", "en"):
        at.session_state[LANGUAGE_KEY] = language
        at.run()
        assert not at.exception, describe(at)
        assert at.text_area(key="profile_notes").value == "Remote only, no PHP."
        label = translate(language, "profile.notes.label")
        assert at.text_area(key="profile_notes").label == label  # and the language did change


# ----------------------------- the JSON editor -------------------------
@pytest.mark.parametrize("language", LANGUAGES)
def test_a_broken_json_is_explained_in_the_chosen_language_and_nothing_is_written(saved, language):
    before = saved.read_text(encoding="utf-8")
    at = app_in(language).run()
    at.text_area(key="profile_json_0").set_value("{bad")
    at.button(key="profile_json_save").click().run()
    assert not at.exception, describe(at)

    try:
        json.loads("{bad")
    except json.JSONDecodeError as e:
        line = translate(
            language, "profile.json.invalid", reason=e.msg, line=e.lineno, column=e.colno
        )
    expected = translate(language, "profile.json.not_saved", problems=f"- {line}")
    assert texts(at.error) == [expected], describe(at)
    assert saved.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_good_json_is_saved_and_the_message_is_in_the_chosen_language(saved, language):
    data = json.loads(json.dumps(VALID))
    data["preferences"]["target_roles"] = ["ML engineer"]
    at = app_in(language).run()
    at.text_area(key="profile_json_0").set_value(json.dumps(data))
    at.button(key="profile_json_save").click().run()
    assert not at.exception, describe(at)
    assert json.loads(saved.read_text(encoding="utf-8"))["preferences"]["target_roles"] == [
        "ML engineer"
    ]
    assert translate(language, "profile.json.saved", path=str(saved)) in texts(at.success)


@pytest.mark.parametrize("language", LANGUAGES)
def test_an_unreadable_saved_profile_is_explained_in_the_chosen_language(tmp_path, monkeypatch, language):
    path = tmp_path / "profile.json"
    path.write_text("not json", encoding="utf-8")
    monkeypatch.setattr(profile_view, "PROFILE_PATH", path)
    _, reason = profile_view.load_saved_draft()
    at = app_in(language).run()
    assert not at.exception, describe(at)
    expected = translate(language, "profile.load_error", reason=error_text(reason, language))
    assert expected in texts(at.warning)
