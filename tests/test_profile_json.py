"""The JSON editor of the Profile tab: turning its text into a valid profile, or saying why not."""

import json
import sys
from pathlib import Path

import pytest

JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
# Streamlit puts the folder of app.py on the import path by itself; pytest does not.
sys.path.insert(0, str(JOBAGENT / "ui"))

from profile_view import ProfileJsonError, draft_to_json, profile_from_json  # noqa: E402
from schemas.user_profile import ProfileDraft, UserProfile  # noqa: E402

EXAMPLE = JOBAGENT / "data" / "example.profile.json"


def example() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def messages_for(text: str) -> str:
    with pytest.raises(ProfileJsonError) as error:
        profile_from_json(text)
    return "\n".join(error.value.messages)


# ----------------------------- valid text ------------------------------
def test_the_example_profile_is_accepted():
    user = profile_from_json(EXAMPLE.read_text(encoding="utf-8"))
    assert user.preferences.target_roles == ["AI engineer", "desenvolvedor Python"]


def test_an_edit_to_one_field_is_kept():
    data = example()
    data["preferences"]["target_roles"] = ["ML engineer"]
    user = profile_from_json(json.dumps(data))
    assert user.preferences.target_roles == ["ML engineer"]
    assert user.profile.skills == ["Python", "FastAPI", "LangChain"]  # the rest is untouched


def test_the_editor_text_round_trips_without_changes():
    draft = ProfileDraft.model_validate(example())
    user = profile_from_json(draft_to_json(draft))
    assert user == draft.to_user_profile()


def test_accents_stay_readable_in_the_editor_text():
    data = example()
    data["profile"]["summary"] = "Desenvolvedora backend, São Paulo"
    text = draft_to_json(ProfileDraft.model_validate(data))
    assert "São Paulo" in text  # not "S\u00e3o Paulo"


def test_a_saved_profile_can_be_loaded_again(tmp_path):
    user = profile_from_json(EXAMPLE.read_text(encoding="utf-8"))
    path = tmp_path / "profile.json"
    user.save(path)
    assert UserProfile.load(path) == user


# ----------------------------- invalid text ----------------------------
def test_broken_json_says_where():
    text = '{"profile": {},\n "preferences": }'
    message = messages_for(text)
    assert "Not valid JSON" in message
    assert "line 2" in message


def test_empty_text_is_rejected():
    assert "Not valid JSON" in messages_for("")


@pytest.mark.parametrize("text", ["[]", '"hello"', "42", "null"])
def test_the_top_level_must_be_an_object(text):
    assert "top level must be an object" in messages_for(text)


def test_a_missing_target_role_is_rejected():
    data = example()
    data["preferences"]["target_roles"] = []
    assert "target_roles" in messages_for(json.dumps(data))


def test_a_missing_preferences_section_is_rejected():
    data = example()
    del data["preferences"]
    assert "preferences" in messages_for(json.dumps(data))


def test_a_typo_in_a_field_name_is_rejected_not_ignored():
    data = example()
    data["preferences"]["target_role"] = ["AI engineer"]  # missing the final "s"
    assert "target_role" in messages_for(json.dumps(data))


def test_an_unknown_option_is_rejected():
    data = example()
    data["preferences"]["work_models"] = ["remote", "on-site"]
    assert "work_models" in messages_for(json.dumps(data))


def test_a_salary_with_min_above_max_is_rejected():
    data = example()
    data["preferences"]["salary"] = {"min": 9000, "max": 5000, "currency": "BRL", "period": "month"}
    assert "min cannot be greater than max" in messages_for(json.dumps(data))


def test_every_problem_is_listed_not_just_the_first():
    data = example()
    data["preferences"]["target_roles"] = []
    data["dealbreakers"]["work_models"] = ["moon"]
    error = None
    try:
        profile_from_json(json.dumps(data))
    except ProfileJsonError as e:
        error = e
    assert error is not None and len(error.messages) == 2
