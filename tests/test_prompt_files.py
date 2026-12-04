"""Tests for the shipped prompts in src/jobagent/prompts/<language>/.

The prompts are written in every language so that the user edits, and the AI follows, the one of
their own language. What the program reads back from the AI does not change: the names of the
fields and the values of the options stay in English in every translation, and these tests fail
if a translation drops one. They also check that the four prompts have the same structure in
every language, that the message sent after each prompt keeps its {placeholders}, that each
prompt tells the AI to write in its own language, and that nothing about one country is left.
"""

import re

import pytest

from i18n import LANGUAGES, placeholders
from prompt_store import DEFAULT_PROMPTS_DIR, MAX_PROMPT_CHARS, PROMPTS
from schemas.schemas import ContractType, LanguageLevel, Seniority, WorkModel

EVERY_LANGUAGE = list(LANGUAGES)
OTHER_LANGUAGES = [code for code in LANGUAGES if code != "en"]


def system_prompt(key: str, language: str) -> str:
    return (DEFAULT_PROMPTS_DIR / language / PROMPTS[key].filename).read_text(encoding="utf-8")


def human_template(key: str, language: str) -> str:
    return (DEFAULT_PROMPTS_DIR / language / PROMPTS[key].human_filename).read_text(encoding="utf-8")


# The words of the prompts that the program depends on: the names of the fields the AI fills
# and the values of the options. They are code, so they are the same in every language.
FIELDS = {
    "extract": [
        "is_job_posting", "work_model", "contract_types", "seniority", "required_stack",
        "nice_to_have_stack", "min_years_experience", "salary_text", "posting_language",
        "posted_date", "summary", "YYYY-MM-DD",
    ],
    "parse": [
        "summary", "years_experience", "skills", "languages", "experience", "target_roles",
        "title_keywords", "work_models", "min", "max", "currency", "period",
    ],
    "score": [
        "role", "stack", "experience", "logistics", "salary", "violates_notes", "notes_reason",
        "summary", "true", "false",
    ],
    "query": [],
}
OPTION_VALUES = {
    "extract": [m.value for m in WorkModel] + [c.value for c in ContractType]
    + [s.value for s in Seniority],
    "parse": [level.value for level in LanguageLevel] + [m.value for m in WorkModel],
    "score": [],
    "query": [],
}
# Each prompt names its language, so the AI answers in it (the prompt of "parse" does not: its
# summary follows the language of the CV).
OWN_LANGUAGE_NAME = {"en": "English", "es": "español", "pt": "português", "de": "Deutsch", "ru": "русск"}
ANSWERS_IN_ITS_LANGUAGE = ["query", "extract", "score"]


def test_the_tokens_cover_every_prompt():
    assert set(FIELDS) == set(OPTION_VALUES) == set(PROMPTS)


def test_there_is_a_folder_with_all_eight_files_for_every_language():
    folders = {p.name for p in DEFAULT_PROMPTS_DIR.iterdir() if p.is_dir()}
    assert folders == set(LANGUAGES)
    expected = {i.filename for i in PROMPTS.values()} | {i.human_filename for i in PROMPTS.values()}
    for language in EVERY_LANGUAGE:
        assert {p.name for p in (DEFAULT_PROMPTS_DIR / language).iterdir()} == expected


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_prompts_are_not_empty_and_fit_the_limit(language):
    for key in PROMPTS:
        text = system_prompt(key, language).strip()
        assert 200 < len(text) <= MAX_PROMPT_CHARS, f"{language} {key}"


# ----------------------------- what the program depends on -------------
@pytest.mark.parametrize("language", EVERY_LANGUAGE)
@pytest.mark.parametrize("key", list(PROMPTS))
def test_the_field_names_and_option_values_are_kept_in_english(key, language):
    text = system_prompt(key, language)
    for token in FIELDS[key] + OPTION_VALUES[key]:
        found = re.search(rf"(?<![\w]){re.escape(token)}(?![\w])", text)
        assert found, f"{language}/{PROMPTS[key].filename} lost the word {token!r}"


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_null_is_kept_in_the_prompts_that_use_it(language):
    for key in ("extract", "score"):
        assert re.search(r"(?<![\w])null(?![\w])", system_prompt(key, language), re.I), (language, key)


@pytest.mark.parametrize("language", OTHER_LANGUAGES)
@pytest.mark.parametrize("key", list(PROMPTS))
def test_a_translation_has_the_structure_of_the_english_prompt(key, language):
    def shape(text: str) -> tuple:
        return (
            len(re.findall(r"^\s*- ", text, re.M)),  # rules and bullets
            len(re.findall(r"^\*\*\d", text, re.M)),  # numbered sections
            len(re.findall(r"^###", text, re.M)),  # headings
            text.count("\n\n"),  # paragraphs
        )

    assert shape(system_prompt(key, language)) == shape(system_prompt(key, "en"))


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
@pytest.mark.parametrize("key", ANSWERS_IN_ITS_LANGUAGE)
def test_the_prompt_tells_the_ai_to_write_in_its_own_language(key, language):
    assert OWN_LANGUAGE_NAME[language].lower() in system_prompt(key, language).lower()


# ----------------------------- the message after the prompt ------------
@pytest.mark.parametrize("language", EVERY_LANGUAGE)
@pytest.mark.parametrize("key", list(PROMPTS))
def test_the_message_after_the_prompt_has_the_placeholders_of_the_english_one(key, language):
    wanted = placeholders(human_template(key, "en"))
    assert wanted, key
    assert placeholders(human_template(key, language)) == wanted, f"{language} {key}"


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
@pytest.mark.parametrize("key", list(PROMPTS))
def test_the_message_after_the_prompt_formats_without_error(key, language):
    template = human_template(key, language)
    template.format(**{name: "x" for name in placeholders(template)})  # no stray braces


# ----------------------------- nothing about one country ---------------
COUNTRY_WORDS = re.compile(
    r"(?<![\w])(CLT|PJ|Brazil|Brazilian|Brasil|brasileir\w*|Brasilien|Бразили\w*)(?![\w])", re.I
)


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_no_prompt_is_tied_to_one_country(language):
    for key in PROMPTS:
        for text in (system_prompt(key, language), human_template(key, language)):
            found = COUNTRY_WORDS.search(text)
            assert not found, f"{language} {key}: {found.group()!r}"
