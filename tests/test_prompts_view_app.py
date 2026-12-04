"""The Prompts tab drawn headless (Streamlit AppTest) in every language.

It checks that no language makes the tab raise an exception, that the editor shows the prompt of
the language of the interface, that each language keeps its own text and its own unsaved edit,
and that the messages are drawn in the language of the moment. The folder of customized prompts
is a temporary one.
"""

import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
sys.path.insert(0, str(JOBAGENT / "ui"))

import prompt_store  # noqa: E402
import prompts_view  # noqa: E402
from i18n import LANGUAGES, load_messages, translate, translate_plural  # noqa: E402
from prompt_store import MAX_PROMPT_CHARS, PROMPTS  # noqa: E402

LANGUAGE_KEY = "language"  # i18n.LANGUAGE_STATE_KEY


def prompts_tab():
    """The script AppTest runs: the tab, as app.py draws it."""
    import prompts_view

    prompts_view.render()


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
def custom_dir(tmp_path, monkeypatch) -> Path:
    """The customized prompts go to a temporary folder, not to data/prompts/."""
    monkeypatch.setattr(prompt_store, "CUSTOM_PROMPTS_DIR", tmp_path)
    for info in PROMPTS.values():
        monkeypatch.delenv(info.env_var, raising=False)
    return tmp_path


def app_in(language: str) -> AppTest:
    at = AppTest.from_function(prompts_tab, default_timeout=20)
    at.session_state[LANGUAGE_KEY] = language
    return at


def texts(elements) -> list[str]:
    return [element.value for element in elements]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_prompts_tab_draws_in_every_language(custom_dir, language):
    at = app_in(language).run()
    assert not at.exception, describe(at)
    messages = load_messages(language)
    assert texts(at.subheader) == [messages["prompts.title"]]
    assert [tab.label for tab in at.tabs] == [
        messages[prompts_view.PROMPT_TEXT_KEYS[key][0]] for key in PROMPTS
    ]
    for key in PROMPTS:
        assert at.button(key=f"prompt_save_{key}").label == messages["prompts.save"]
        assert at.button(key=f"prompt_restore_{key}").label == messages["prompts.restore"]
        assert messages[prompts_view.PROMPT_TEXT_KEYS[key][1]] in texts(at.caption)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_editor_shows_the_prompt_of_the_language_of_the_interface(custom_dir, language):
    at = app_in(language).run()
    for key in PROMPTS:
        shown = at.text_area(key=prompts_view.text_key(key, language)).value
        assert shown == prompt_store.load_default(key, language)
        assert shown  # a real prompt, not an empty box


@pytest.mark.parametrize("language", LANGUAGES)
def test_saving_a_prompt_writes_what_was_typed_and_says_so_in_the_chosen_language(
    custom_dir, language
):
    typed = prompt_store.load_default("query", language) + "\nA line of mine."
    at = app_in(language).run()
    at.text_area(key=f"prompt_text_{language}_query").set_value(typed)
    at.button(key="prompt_save_query").click().run()
    assert not at.exception, describe(at)
    assert prompt_store.load_custom("query", language) == typed.strip()  # as typed, in its language
    assert translate(language, "prompts.saved") in texts(at.success), describe(at)


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_prompt_that_is_too_long_is_refused_in_the_chosen_language(custom_dir, language):
    at = app_in(language).run()
    at.text_area(key=f"prompt_text_{language}_query").set_value("x" * (MAX_PROMPT_CHARS + 1))
    at.button(key="prompt_save_query").click().run()
    assert not at.exception, describe(at)
    expected = translate_plural(
        language, "prompts.error.too_long", MAX_PROMPT_CHARS + 1, limit=MAX_PROMPT_CHARS
    )
    assert expected in texts(at.error), describe(at)
    assert prompt_store.load_custom("query", language) is None


def test_each_language_shows_its_own_prompt_and_keeps_its_own_unsaved_edit(custom_dir):
    typed = prompt_store.load_default("score", "en") + "\nA line I have not saved yet."
    at = app_in("en").run()
    at.text_area(key="prompt_text_en_score").set_value(typed).run()
    assert translate("en", "common.unsaved_changes") in texts(at.caption)

    for language in ("de", "ru", "es", "pt"):
        at.session_state[LANGUAGE_KEY] = language
        at.run()
        assert not at.exception, describe(at)
        # another language: its own prompt, untouched by what was typed in English
        shown = at.text_area(key=f"prompt_text_{language}_score").value
        assert shown == prompt_store.load_default("score", language) and shown != typed

    at.session_state[LANGUAGE_KEY] = "en"
    at.run()
    assert at.text_area(key="prompt_text_en_score").value == typed  # the English edit is still there
    assert prompt_store.load_custom("score", "en") is None  # and it was never saved by switching


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_prompt_set_by_an_environment_variable_is_read_only_and_explained(
    custom_dir, monkeypatch, tmp_path, language
):
    file = tmp_path / "my_query_prompt.txt"
    file.write_text("My own query prompt.", encoding="utf-8")
    info = PROMPTS["query"]
    monkeypatch.setenv(info.env_var, str(file))
    at = app_in(language).run()
    assert not at.exception, describe(at)
    expected = translate(language, "prompts.read_only", env_var=info.env_var, path=str(file))
    assert expected in texts(at.warning), describe(at)
