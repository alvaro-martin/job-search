"""Tests for prompt_store.py: the default prompts of each language, your customized copies, and
the AI steps reading them.

The fake folders have one folder per language, like the real ones:
  <defaults>/<language>/<file>   and   <data>/prompts/<language>/<file>
"""

from types import SimpleNamespace

import pytest

import extract_jobs
import generate_queries
import profile_parser
import prompt_store
import score_jobs
from i18n import LANGUAGES
from prompt_store import MAX_PROMPT_CHARS, PROMPTS, PromptError, PromptSource

REAL_DEFAULT_DIR = prompt_store.DEFAULT_PROMPTS_DIR


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """Fake default and customized folders, so a test never touches the real ones."""
    default_dir, custom_dir = tmp_path / "defaults", tmp_path / "data" / "prompts"
    (default_dir / "en").mkdir(parents=True)
    for info in PROMPTS.values():
        (default_dir / "en" / info.filename).write_text(f"default {info.key}\n", encoding="utf-8")
        # the message after the prompt: the real English one, so the placeholders are the real ones
        real = (REAL_DEFAULT_DIR / "en" / info.human_filename).read_text(encoding="utf-8")
        (default_dir / "en" / info.human_filename).write_text(real, encoding="utf-8")
    monkeypatch.setattr(prompt_store, "DEFAULT_PROMPTS_DIR", default_dir)
    monkeypatch.setattr(prompt_store, "CUSTOM_PROMPTS_DIR", custom_dir)
    for info in PROMPTS.values():
        monkeypatch.delenv(info.env_var, raising=False)
    return SimpleNamespace(default=default_dir, custom=custom_dir)


def ship(folders, language: str, key: str, text: str) -> None:
    """Add the default of one prompt in one language to the fake defaults."""
    folder = folders.default / language
    folder.mkdir(exist_ok=True)
    (folder / PROMPTS[key].filename).write_text(text + "\n", encoding="utf-8")


def custom_file(folders, key: str, language: str = "en"):
    return folders.custom / language / PROMPTS[key].filename


# ----------------------------- the store -------------------------------
def test_every_prompt_ships_with_a_default_file_in_every_language():
    for language in LANGUAGES:
        for info in PROMPTS.values():
            for filename in (info.filename, info.human_filename):
                text = (REAL_DEFAULT_DIR / language / filename).read_text(encoding="utf-8")
                assert text.strip(), f"{language}/{filename} is empty"


def test_the_default_is_used_when_nothing_was_saved(folders):
    assert prompt_store.load_prompt("query") == "default query"
    assert prompt_store.source("query") is PromptSource.DEFAULT
    assert not prompt_store.is_customized("query")


def test_a_saved_prompt_is_used_and_the_default_file_is_not_touched(folders):
    assert not folders.custom.exists()  # the data folder is created when needed
    prompt_store.save_prompt("query", "  my own queries prompt  \n")

    assert prompt_store.load_prompt("query") == "my own queries prompt"
    assert prompt_store.source("query") is PromptSource.CUSTOM
    assert custom_file(folders, "query").exists()
    default_file = folders.default / "en" / PROMPTS["query"].filename
    assert default_file.read_text(encoding="utf-8") == "default query\n"


def test_each_prompt_is_saved_on_its_own(folders):
    prompt_store.save_prompt("score", "my score prompt")
    assert prompt_store.load_prompt("score") == "my score prompt"
    for other in ("parse", "query", "extract"):
        assert prompt_store.load_prompt(other) == f"default {other}"


def test_restoring_the_default_removes_the_customized_copy(folders):
    prompt_store.save_prompt("extract", "my extract prompt")
    prompt_store.reset_prompt("extract")
    assert prompt_store.load_prompt("extract") == "default extract"
    assert not custom_file(folders, "extract").exists()
    prompt_store.reset_prompt("extract")  # nothing to remove is fine


def test_saving_the_default_text_does_not_keep_a_copy(folders):
    prompt_store.save_prompt("parse", "my parse prompt")
    prompt_store.save_prompt("parse", "default parse")  # the user typed the default back
    assert not prompt_store.is_customized("parse")
    assert not custom_file(folders, "parse").exists()


def test_an_empty_prompt_is_refused_and_the_saved_one_is_kept(folders):
    prompt_store.save_prompt("query", "my prompt")
    for blank in ("", "   \n\t "):
        with pytest.raises(PromptError):
            prompt_store.save_prompt("query", blank)
    assert prompt_store.load_prompt("query") == "my prompt"


def test_a_prompt_over_the_limit_is_refused(folders):
    prompt_store.save_prompt("query", "x" * MAX_PROMPT_CHARS)  # exactly the limit is fine
    with pytest.raises(PromptError):
        prompt_store.save_prompt("query", "x" * (MAX_PROMPT_CHARS + 1))


def test_an_unknown_prompt_is_refused(folders):
    for action in (prompt_store.load_prompt, prompt_store.reset_prompt):
        with pytest.raises(PromptError):
            action("../../etc/passwd")
    with pytest.raises(PromptError):
        prompt_store.save_prompt("nope", "text")


def test_line_endings_are_saved_as_plain_newlines(folders):
    prompt_store.save_prompt("query", "line one\r\nline two\r\n")
    raw = custom_file(folders, "query").read_bytes()
    assert raw == b"line one\nline two\n"


def test_no_temporary_file_is_left_behind(folders):
    prompt_store.save_prompt("query", "my prompt")
    prompt_store.save_prompt("query", "my prompt, second version")
    assert [p.name for p in (folders.custom / "en").iterdir()] == [PROMPTS["query"].filename]


def test_an_empty_customized_file_is_ignored(folders):
    custom_file(folders, "query").parent.mkdir(parents=True)
    custom_file(folders, "query").write_text(" \n", encoding="utf-8")
    assert prompt_store.load_prompt("query") == "default query"
    assert prompt_store.source("query") is PromptSource.DEFAULT


def test_a_customized_file_that_cannot_be_read_gives_a_clear_error(folders):
    custom_file(folders, "query").parent.mkdir(parents=True)
    custom_file(folders, "query").write_bytes(b"\xff\xfe\x00 not utf-8 \xff")
    with pytest.raises(PromptError):
        prompt_store.load_prompt("query")
    prompt_store.reset_prompt("query")  # and "Restore default" is the way out
    assert prompt_store.load_prompt("query") == "default query"


def test_the_environment_variable_still_wins(folders, tmp_path, monkeypatch):
    own_file = tmp_path / "elsewhere.txt"
    own_file.write_text("prompt from the environment\n", encoding="utf-8")
    prompt_store.save_prompt("score", "my score prompt")
    monkeypatch.setenv(PROMPTS["score"].env_var, str(own_file))

    assert prompt_store.load_prompt("score") == "prompt from the environment"
    assert prompt_store.source("score") is PromptSource.ENV
    assert prompt_store.env_override("score") == own_file
    assert prompt_store.env_override("query") is None  # only that prompt is affected


def test_an_environment_variable_pointing_nowhere_gives_a_clear_error(folders, tmp_path, monkeypatch):
    monkeypatch.setenv(PROMPTS["score"].env_var, str(tmp_path / "missing.txt"))
    with pytest.raises(PromptError):
        prompt_store.load_prompt("score")


# ----------------------------- languages -------------------------------
def test_each_language_has_its_own_default(folders):
    ship(folders, "es", "query", "predeterminado query")
    assert prompt_store.load_prompt("query", "es") == "predeterminado query"
    assert prompt_store.load_prompt("query", "en") == "default query"
    assert prompt_store.load_default("query", "es") == "predeterminado query"


def test_a_language_without_a_file_uses_the_english_one(folders):
    assert prompt_store.load_prompt("query", "ru") == "default query"
    assert prompt_store.load_default("score", "de") == "default score"


def test_an_unknown_language_is_english(folders):
    ship(folders, "es", "query", "predeterminado query")
    assert prompt_store.load_prompt("query", "xx") == "default query"
    assert prompt_store.load_prompt("query", "") == "default query"


def test_each_language_keeps_its_own_customized_copy(folders):
    ship(folders, "es", "query", "predeterminado query")
    ship(folders, "de", "query", "Standard query")
    prompt_store.save_prompt("query", "mi consulta", "es")
    prompt_store.save_prompt("query", "meine Anfrage", "de")

    assert prompt_store.load_prompt("query", "es") == "mi consulta"
    assert prompt_store.load_prompt("query", "de") == "meine Anfrage"
    assert prompt_store.load_prompt("query", "en") == "default query"  # English was not touched
    assert custom_file(folders, "query", "es").exists() and custom_file(folders, "query", "de").exists()
    assert not custom_file(folders, "query", "en").exists()


def test_restoring_one_language_does_not_touch_the_others(folders):
    ship(folders, "es", "query", "predeterminado query")
    prompt_store.save_prompt("query", "mi consulta", "es")
    prompt_store.save_prompt("query", "my query")
    prompt_store.reset_prompt("query", "es")
    assert prompt_store.load_prompt("query", "es") == "predeterminado query"
    assert prompt_store.load_prompt("query") == "my query"


def test_the_text_typed_back_is_compared_with_the_default_of_its_language(folders):
    ship(folders, "es", "query", "predeterminado query")
    prompt_store.save_prompt("query", "mi consulta", "es")
    prompt_store.save_prompt("query", "predeterminado query", "es")
    assert not prompt_store.is_customized("query", "es")
    # the English default is not the Spanish default: that text is a change in Spanish
    prompt_store.save_prompt("query", "default query", "es")
    assert prompt_store.is_customized("query", "es")


def test_the_environment_variable_is_used_for_every_language(folders, tmp_path, monkeypatch):
    own_file = tmp_path / "elsewhere.txt"
    own_file.write_text("prompt from the environment\n", encoding="utf-8")
    monkeypatch.setenv(PROMPTS["score"].env_var, str(own_file))
    for language in ("en", "es", "ru"):
        assert prompt_store.load_prompt("score", language) == "prompt from the environment"
        assert prompt_store.source("score", language) is PromptSource.ENV


def test_a_copy_saved_before_there_were_languages_is_the_english_copy(folders):
    folders.custom.mkdir(parents=True)
    old = folders.custom / PROMPTS["query"].filename  # data/prompts/<file>, the old place
    old.write_text("my old query prompt\n", encoding="utf-8")

    assert prompt_store.load_prompt("query") == "my old query prompt"
    assert prompt_store.is_customized("query") and prompt_store.source("query") is PromptSource.CUSTOM
    assert prompt_store.load_custom("query", "es") is None  # it is not a copy for other languages
    assert prompt_store.load_prompt("query", "es") == "default query"  # no Spanish file: English


def test_saving_the_english_copy_replaces_the_old_location(folders):
    folders.custom.mkdir(parents=True)
    old = folders.custom / PROMPTS["query"].filename
    old.write_text("my old query prompt\n", encoding="utf-8")
    prompt_store.save_prompt("query", "my new query prompt")

    assert prompt_store.load_prompt("query") == "my new query prompt"
    assert custom_file(folders, "query").exists() and not old.exists()


def test_restoring_english_removes_the_old_location_too(folders):
    folders.custom.mkdir(parents=True)
    old = folders.custom / PROMPTS["query"].filename
    old.write_text("my old query prompt\n", encoding="utf-8")
    prompt_store.reset_prompt("query")

    assert not old.exists()
    assert prompt_store.load_prompt("query") == "default query"


def test_the_message_after_the_prompt_is_read_in_the_language_and_falls_back_to_english(folders):
    english = prompt_store.load_human_template("query")
    (folders.default / "es").mkdir()
    (folders.default / "es" / PROMPTS["query"].human_filename).write_text(
        "Devuelve {max_queries}\n", encoding="utf-8"
    )
    assert prompt_store.load_human_template("query", "es") == "Devuelve {max_queries}"
    assert prompt_store.load_human_template("query", "ru") == english  # no Russian file here
    assert "{max_queries}" in english


# ----------------------------- the AI steps ----------------------------
# Each step builds its prompt when it starts, so a saved prompt reaches the AI with no restart.
STEPS = {
    "parse": (profile_parser, {"today": "2026-11-28", "cv_text": "cv", "notes": "notes"}),
    "query": (generate_queries, {"max_queries": 1, "preferences": "{}", "dealbreakers": "{}"}),
    "extract": (extract_jobs, {"today": "2026-11-28", "url": "https://x.com/1", "text": "page"}),
    "score": (score_jobs, {"profile": "p", "preferences": "p", "notes": "n", "job": "j"}),
}


def system_message(key: str, language: str = "en") -> str:
    module, inputs = STEPS[key]
    return module.build_prompt(language).format_messages(**inputs)[0].content


def test_every_prompt_belongs_to_a_step():
    assert set(STEPS) == set(PROMPTS)


def test_each_step_uses_the_default_prompt_until_one_is_saved(folders):
    for key in STEPS:
        assert system_message(key) == f"default {key}"


def test_each_step_uses_the_prompt_you_saved(folders):
    for key in STEPS:
        # curly braces must be safe: this text is not a template
        prompt_store.save_prompt(key, f"my {key} prompt with {{braces}}")
        assert system_message(key) == f"my {key} prompt with {{braces}}"


def test_a_prompt_saved_between_two_runs_is_picked_up_by_the_second(folders):
    assert system_message("score") == "default score"
    prompt_store.save_prompt("score", "changed while the app was running")
    assert system_message("score") == "changed while the app was running"
    prompt_store.reset_prompt("score")
    assert system_message("score") == "default score"


def test_each_step_builds_its_prompt_in_the_language_it_is_given(folders):
    for key in STEPS:
        ship(folders, "ru", key, f"русский {key}")
        assert system_message(key, "ru") == f"русский {key}"
        assert system_message(key, "en") == f"default {key}"


def test_the_message_after_the_prompt_is_in_the_same_language(folders):
    for key, (module, inputs) in STEPS.items():
        (folders.default / "es").mkdir(exist_ok=True)
        ship(folders, "es", key, f"español {key}")
        template = prompt_store.load_human_template(key, "en")
        spanish = template.replace("Today's date", "Fecha de hoy")  # a stand-in translation
        (folders.default / "es" / PROMPTS[key].human_filename).write_text(spanish, encoding="utf-8")
        messages = module.build_prompt("es").format_messages(**inputs)
        assert messages[0].content == f"español {key}"
        assert len(messages) == 2 and messages[1].content.strip()
