"""Tests for the language files in src/jobagent/locales/.

English is the source of truth. These tests fail if a language misses a key English has, has a
key English does not have, changes the {placeholders} of a text, or has the wrong plural forms.
They also check that every key the UI uses exists, that no key is left unused, and that every
value stored in the database has a display name.
"""

import ast
import re
from pathlib import Path

import pytest

import i18n
from config_store import WEIGHT_NAMES
from filter_jobs import UNVERIFIED_CODES
from i18n import DEFAULT_LANGUAGE, LANGUAGES, LOCALES_DIR, load_messages, placeholders
from job_store import ApplicationStatus, JobStatus
from run_history import RunStatus, RunTrigger
from schemas.schemas import ContractType, LanguageLevel, Seniority, WorkModel

OTHER_LANGUAGES = [code for code in LANGUAGES if code != DEFAULT_LANGUAGE]
JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
KEY = re.compile(r"[a-z][a-z0-9_]*(\.[a-z0-9_]+)+")

# value.<group>.<value>: every value of these must have a display name (and nothing else).
VALUE_GROUPS = {
    "job_status": [s.value for s in JobStatus],
    "application_status": [s.value for s in ApplicationStatus],
    "run_status": [s.value for s in RunStatus],
    "run_trigger": [s.value for s in RunTrigger],
    "work_model": [s.value for s in WorkModel],
    "contract_type": [s.value for s in ContractType],
    "seniority": [s.value for s in Seniority],
    "aspect": list(WEIGHT_NAMES),
    "key_status": ["found", "missing", "unknown"],  # the Setup check of the Run tab
    "time_range": ["day", "week", "month", "year"],  # tests/test_run_view.py checks it is complete
    "language_level": [level.value for level in LanguageLevel],  # the Profile tab
    "salary_period": ["month", "year"],  # tests/test_profile_view.py checks it is complete
    "unverified": UNVERIFIED_CODES,  # what a posting did not say (filter_jobs.py)
}

# The groups whose names are shown in a table cell and read back from it: a name must belong to
# one value only, in every language, because a cell can hold a name from before a language change.
EDITED_IN_A_TABLE = ["language_level", "application_status"]

# (a text, the labels it names). A text that tells you to press a button, change a column or
# open a tab must use exactly the words that the same language shows there.
NAMES_THE_LABELS = [
    ("jobs.empty", ["app.tab.run"]),
    ("jobs.history.empty", ["app.tab.run"]),
    ("jobs.count", ["jobs.column.application"]),
    ("jobs.application.help", [
        "value.application_status.pending", "value.application_status.applied",
        "value.application_status.not_a_match",
    ]),
    ("run.settings.ceiling", ["run.settings.max_queries", "run.settings.results_per_query"]),
    ("run.queries.problem_too_many", ["run.settings.max_queries"]),
    ("run.queries.count_over", ["run.settings.max_queries"]),
    ("run.queries.basis_changed", ["run.queries.again"]),
    ("run.estimate_caption", ["app.tab.jobs", "jobs.tab.history"]),
    ("run.execute.failed", ["app.tab.jobs", "jobs.tab.history"]),
    ("run.profile_missing", ["app.tab.profile"]),
    ("profile.step2.caption", ["profile.analyze", "profile.save"]),
    ("profile.json.caption", ["profile.tab.form"]),
    ("profile.json.not_saved", ["profile.save"]),
    ("prompts.caption", ["prompts.save"]),
    ("prompts.read_error", ["prompts.restore"]),
    ("prompts.parse.used_for", ["app.tab.profile", "profile.analyze"]),
    ("prompts.query.used_for", ["run.step.generate_queries"]),
    ("prompts.extract.used_for", ["run.step.extract_jobs"]),
    ("prompts.score.used_for", ["run.step.score_jobs"]),
]


def english() -> dict:
    return load_messages(DEFAULT_LANGUAGE)


def forms_of(message) -> list[str]:
    """The texts of a message: itself, or one per plural form."""
    return list(message.values()) if isinstance(message, dict) else [message]


# ----------------------------- the files themselves --------------------
def test_there_is_one_file_per_language_and_nothing_else():
    assert {p.stem for p in LOCALES_DIR.glob("*.toml")} == set(LANGUAGES)


def test_each_language_is_named_in_itself():
    assert LANGUAGES == {
        "en": "English", "es": "Español", "pt": "Português", "de": "Deutsch", "ru": "Русский",
    }
    assert DEFAULT_LANGUAGE == "en"


@pytest.mark.parametrize("language", LANGUAGES)
def test_each_file_starts_with_a_glossary(language):
    header = (LOCALES_DIR / f"{language}.toml").read_text(encoding="utf-8").split('"app.')[0]
    words = ("job =", "score =", "application =", "pending =", "applied =", "run =", "profile =", "report =")
    for word in words:
        found = re.search(rf"^#.*\b{re.escape(word)}", header, re.M)
        assert found, f"{language}: no '{word}' in the glossary"


@pytest.mark.parametrize("language", LANGUAGES)
def test_keys_have_the_hierarchical_form(language):
    bad = [key for key in load_messages(language) if not KEY.fullmatch(key)]
    assert not bad, f"{language}: keys that are not like 'jobs.filter.status': {bad}"


@pytest.mark.parametrize("language", LANGUAGES)
def test_no_text_is_empty_or_padded(language):
    for key, message in load_messages(language).items():
        for text in forms_of(message):
            assert text.strip() == text and text, f"{language}: {key!r} is empty or has spaces at the ends"


# ----------------------------- same keys, same placeholders ------------
@pytest.mark.parametrize("language", OTHER_LANGUAGES)
def test_no_language_misses_or_adds_a_key(language):
    keys, source = set(load_messages(language)), set(english())
    assert not source - keys, f"{language} is missing keys that English has: {sorted(source - keys)}"
    assert not keys - source, f"{language} has keys that English does not: {sorted(keys - source)}"


@pytest.mark.parametrize("language", OTHER_LANGUAGES)
def test_a_text_stays_a_text_and_a_plural_stays_a_plural(language):
    messages = load_messages(language)
    for key, message in english().items():
        assert isinstance(messages[key], dict) == isinstance(message, dict), (
            f"{language}: {key!r} is a plural in one language and a plain text in the other"
        )


@pytest.mark.parametrize("language", LANGUAGES)
def test_placeholders_are_the_same_as_in_english(language):
    messages = load_messages(language)
    for key, message in english().items():
        # Every form of every language uses exactly the placeholders of the English text
        # (for a plural: of its "other" form, which English always has).
        wanted = placeholders(message["other"] if isinstance(message, dict) else message)
        for text in forms_of(messages[key]):
            assert placeholders(text) == wanted, (
                f"{language}: {key!r} has placeholders {sorted(placeholders(text))}, "
                f"English has {sorted(wanted)}"
            )


@pytest.mark.parametrize("language", LANGUAGES)
def test_plurals_have_exactly_the_forms_of_the_language(language):
    for key, message in load_messages(language).items():
        if isinstance(message, dict):
            assert set(message) == set(i18n.PLURAL_FORMS[language]), (
                f"{language}: {key!r} has the forms {sorted(message)}, "
                f"it needs {sorted(i18n.PLURAL_FORMS[language])}"
            )


def test_a_plural_text_receives_the_number_it_depends_on():
    # a plural without {count} or {total} would read the same for every number
    for key, message in english().items():
        if isinstance(message, dict):
            assert placeholders(message["other"]) & {"count", "total"}, key


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_text_names_the_labels_it_refers_to_in_its_own_language(language):
    messages = load_messages(language)
    for key, label_keys in NAMES_THE_LABELS:
        for text in forms_of(messages[key]):
            for label_key in label_keys:
                assert messages[label_key] in text, (
                    f"{language}: {key!r} should contain {messages[label_key]!r} "
                    f"(the text of {label_key!r})"
                )


# ----------------------------- stored values ---------------------------
def test_every_stored_value_has_a_display_name_and_every_name_has_a_value():
    for group, values in VALUE_GROUPS.items():
        names = {k.removeprefix(f"value.{group}.") for k in english() if k.startswith(f"value.{group}.")}
        assert names == set(values), f"value.{group}: labels {sorted(names)} but values {sorted(values)}"
    groups = {k.split(".")[1] for k in english() if k.startswith("value.")}
    assert groups == set(VALUE_GROUPS), f"groups without a test: {sorted(groups - set(VALUE_GROUPS))}"


@pytest.mark.parametrize("language", LANGUAGES)
def test_display_names_in_a_group_are_different(language):
    # The Application cell is turned back into a status by its label: two equal labels
    # would make that ambiguous.
    messages = load_messages(language)
    for group in VALUE_GROUPS:
        labels = [m for k, m in messages.items() if k.startswith(f"value.{group}.")]
        assert len(labels) == len(set(labels)), f"{language}: repeated names in value.{group}"


def test_a_display_name_never_belongs_to_two_values_in_any_language():
    for group in EDITED_IN_A_TABLE:
        owners: dict[str, set[str]] = {}
        for language in LANGUAGES:
            for key, text in load_messages(language).items():
                if key.startswith(f"value.{group}."):
                    owners.setdefault(text, set()).add(key.removeprefix(f"value.{group}."))
        clashes = {text: values for text, values in owners.items() if len(values) > 1}
        assert not clashes, f"value.{group}: a name that means two values: {clashes}"


# Examples in the texts belong to the country of their language (the default job boards): the
# Brazilian ones only in Portuguese.
BRAZILIAN_EXAMPLES = re.compile(r"gupy|vagas\.com|\bCLT\b|estagio|Brasil|Brazil|\bBRL\b", re.I)


@pytest.mark.parametrize("language", [code for code in LANGUAGES if code != "pt"])
def test_no_example_outside_portuguese_is_brazilian(language):
    for key, message in load_messages(language).items():
        for text in forms_of(message):
            assert not BRAZILIAN_EXAMPLES.search(text), f"{language}: {key!r} has a Brazilian example"


# ----------------------------- keys in the code ------------------------
# Modules outside ui/ that write texts the user reads: the reasons of a rejection, the report,
# and the errors of the settings, of the CV reader and of validation.
NON_UI_SOURCES = [
    "reasons.py", "write_report.py", "user_errors.py", "settings.py", "config_store.py",
    "profile_parser.py", "schemas/schemas.py", "prompt_store.py",
]


def ui_sources() -> list[Path]:
    """The files whose keys are checked: the screens, plus the user-facing non-UI modules."""
    return sorted((JOBAGENT / "ui").glob("*.py")) + [JOBAGENT / name for name in NON_UI_SOURCES]


def keys_in_the_code() -> set[str]:
    """Every string in the UI code that looks like a key and starts like one of ours."""
    tops = {key.split(".")[0] for key in english()}
    found = set()
    for path in ui_sources():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if KEY.fullmatch(node.value) and node.value.split(".")[0] in tops:
                    found.add(node.value)
    return found


def test_every_key_the_ui_uses_exists_in_english():
    missing = keys_in_the_code() - set(english())
    assert not missing, f"keys used in the UI but not in en.toml (a typo?): {sorted(missing)}"


def test_every_english_key_is_used_by_the_ui():
    # value.* keys are built from a group and a value, so the test above covers them
    unused = {k for k in english() if not k.startswith("value.")} - keys_in_the_code()
    assert not unused, f"keys in en.toml that no screen uses (remove them?): {sorted(unused)}"
