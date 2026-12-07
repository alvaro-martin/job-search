"""The Prompts tab: its messages and buttons in each language, and what it saves.

The prompt in the editor is the one of the language of the interface, and what is saved and
restored is exactly the text of the editor, in that language. Each language has its own editor
(its own session key) and its own saved copy.
"""

import sys
from pathlib import Path

import pytest

JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
# Streamlit puts the folder of app.py on the import path by itself; pytest does not.
sys.path.insert(0, str(JOBAGENT / "ui"))

import flash  # noqa: E402
import prompt_store  # noqa: E402
import prompts_view  # noqa: E402
from i18n import LANGUAGES, load_messages, translate, translate_plural  # noqa: E402
from prompt_store import MAX_PROMPT_CHARS, PROMPTS  # noqa: E402
from prompts_view import (  # noqa: E402
    PROMPT_TEXT_KEYS,
    flash_key,
    has_unsaved_changes,
    prompt_problem,
    restore_clicked,
    save_clicked,
    text_key,
)

EVERY_LANGUAGE = list(LANGUAGES)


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
    """A fake `st`, and a folder for the customized prompts that is not the real one."""
    fake = FakeStreamlit()
    monkeypatch.setattr(prompts_view, "st", fake)
    monkeypatch.setattr(flash, "st", fake)
    monkeypatch.setattr(prompt_store, "CUSTOM_PROMPTS_DIR", tmp_path)
    return fake


# ----------------------------- the prompts of the tab ------------------
def test_every_prompt_has_its_texts():
    assert set(PROMPT_TEXT_KEYS) == set(PROMPTS)
    for title_key, used_for_key in PROMPT_TEXT_KEYS.values():
        for language in EVERY_LANGUAGE:
            assert translate(language, title_key) != title_key
            assert translate(language, used_for_key) != used_for_key


def test_the_english_texts_say_what_the_prompts_always_said():
    for key, info in PROMPTS.items():
        title_key, used_for_key = PROMPT_TEXT_KEYS[key]
        assert translate("en", title_key) == info.title
        assert translate("en", used_for_key) == info.used_for


# ----------------------------- what can be saved -----------------------
def test_an_empty_prompt_is_a_problem_with_a_code_not_a_text():
    assert prompt_problem("") == "empty"
    assert prompt_problem("  \r\n \n") == "empty"


def test_a_prompt_that_is_too_long_is_a_problem_with_a_code():
    assert prompt_problem("x" * MAX_PROMPT_CHARS) is None
    assert prompt_problem("x" * (MAX_PROMPT_CHARS + 1)) == "too_long"
    assert prompt_problem(" " + "x" * MAX_PROMPT_CHARS + "\r\n") is None  # spaces do not count


def test_the_rules_are_the_ones_of_prompt_store(st):
    # The UI checks first, the store stays the last defence: they must agree.
    for text in ("", "x" * (MAX_PROMPT_CHARS + 1)):
        with pytest.raises(prompt_store.PromptError):
            prompt_store.save_prompt("query", text)
        assert prompt_problem(text) is not None


def test_unsaved_changes_ignore_line_endings_and_edge_spaces():
    assert not has_unsaved_changes("a\r\nb \n", "a\nb")
    assert has_unsaved_changes("a\nb!", "a\nb")


# ----------------------------- the buttons -----------------------------
def test_saving_an_empty_prompt_keeps_a_message_by_key_and_saves_nothing(st):
    st.session_state[text_key("query", "en")] = "   "
    save_clicked("query", "en")
    assert st.session_state[flash_key("query")] == ("error", "prompts.error.empty", None, {})
    assert prompt_store.load_custom("query") is None


def test_saving_a_prompt_that_is_too_long_keeps_the_count_for_the_plural(st):
    st.session_state[text_key("query", "en")] = "x" * (MAX_PROMPT_CHARS + 5)
    save_clicked("query", "en")
    kind, key, count, params = st.session_state[flash_key("query")]
    assert (kind, key, count) == ("error", "prompts.error.too_long", MAX_PROMPT_CHARS + 5)
    assert params == {"limit": MAX_PROMPT_CHARS}
    assert prompt_store.load_custom("query") is None


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_too_long_message_keeps_the_thousands_separator_in_every_language(st, language):
    st.session_state[text_key("query", "en")] = "x" * 20_001
    save_clicked("query", "en")
    flash.show_flash(flash_key("query"), language)
    kind, text = st.shown[0]
    assert kind == "error" and "20,001" in text and "20,000" in text


def test_saving_a_changed_prompt_writes_exactly_what_was_typed(st):
    typed = prompt_store.load_default("query") + "\nAlways answer in English."
    st.session_state[text_key("query", "en")] = typed
    save_clicked("query", "en")
    assert prompt_store.load_custom("query") == typed.strip()  # not translated, not changed
    assert st.session_state[flash_key("query")][:2] == ("success", "prompts.saved")


def test_saving_the_default_text_keeps_no_copy(st):
    st.session_state[text_key("query", "en")] = prompt_store.load_default("query")
    save_clicked("query", "en")
    assert prompt_store.load_custom("query") is None
    assert st.session_state[flash_key("query")][:2] == ("success", "prompts.saved_same")


def test_restoring_brings_back_the_default_text_and_a_message_by_key(st):
    prompt_store.save_prompt("query", prompt_store.load_default("query") + "\nExtra.")
    restore_clicked("query", "en")
    assert prompt_store.load_custom("query") is None
    assert st.session_state[text_key("query", "en")] == prompt_store.load_default("query")
    assert st.session_state[flash_key("query")][:2] == ("success", "prompts.restored")


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_a_kept_message_is_drawn_in_the_language_of_the_moment(st, language):
    st.session_state[text_key("score", "en")] = prompt_store.load_default("score") + "\nExtra."
    save_clicked("score", "en")  # no language is involved in the click
    flash.show_flash(flash_key("score"), language)
    assert st.shown == [("success", translate(language, "prompts.saved"))]


def test_the_russian_too_long_message_declines_the_noun(st):
    cases = {1: "символ,", 2: "символа,", 5: "символов,", 21: "символ,", 22: "символа,", 25: "символов,"}
    for count, noun in cases.items():
        text = translate_plural("ru", "prompts.error.too_long", count, limit=20_000)
        assert f"{count:,} {noun}" in text


def test_every_language_keeps_the_prompt_words_that_must_not_be_translated():
    # The caption names fields of the program, in backticks: they are code, not words.
    for language in EVERY_LANGUAGE:
        caption = load_messages(language)["prompts.caption"]
        assert "`is_job_posting`" in caption and "`work_model`" in caption


# ----------------------------- one editor and one copy per language ----
def test_the_editor_of_each_language_has_its_own_key():
    keys = {text_key("query", language) for language in EVERY_LANGUAGE}
    assert len(keys) == len(EVERY_LANGUAGE)  # a language never shows another one's text
    assert text_key("query", "es") == "prompt_text_es_query"


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_saving_in_a_language_writes_the_copy_of_that_language_only(st, language):
    typed = prompt_store.load_default("query", language) + "\nA line of mine."
    st.session_state[text_key("query", language)] = typed
    save_clicked("query", language)
    assert prompt_store.load_custom("query", language) == typed.strip()
    for other in EVERY_LANGUAGE:
        if other != language:
            assert prompt_store.load_custom("query", other) is None
    assert (prompt_store.CUSTOM_PROMPTS_DIR / language / PROMPTS["query"].filename).exists()


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_restoring_brings_back_the_default_of_that_language(st, language):
    prompt_store.save_prompt("score", prompt_store.load_default("score", language) + "\nExtra.", language)
    restore_clicked("score", language)
    assert prompt_store.load_custom("score", language) is None
    assert st.session_state[text_key("score", language)] == prompt_store.load_default("score", language)


def test_the_defaults_of_two_languages_are_different_texts():
    assert prompt_store.load_default("score", "es") != prompt_store.load_default("score", "en")
    assert prompt_store.load_default("score", "ru") != prompt_store.load_default("score", "de")
