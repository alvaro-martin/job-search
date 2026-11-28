"""Tests for prompt_store.py: the default prompts, your customized copies, and the AI steps
reading them."""

from types import SimpleNamespace

import pytest

import extract_jobs
import generate_queries
import profile_parser
import prompt_store
import score_jobs
from prompt_store import MAX_PROMPT_CHARS, PROMPTS, PromptError, PromptSource

REAL_DEFAULT_DIR = prompt_store.DEFAULT_PROMPTS_DIR


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """Fake default and customized folders, so a test never touches the real ones."""
    default_dir, custom_dir = tmp_path / "defaults", tmp_path / "data" / "prompts"
    default_dir.mkdir()
    for info in PROMPTS.values():
        (default_dir / info.filename).write_text(f"default {info.key}\n", encoding="utf-8")
    monkeypatch.setattr(prompt_store, "DEFAULT_PROMPTS_DIR", default_dir)
    monkeypatch.setattr(prompt_store, "CUSTOM_PROMPTS_DIR", custom_dir)
    for info in PROMPTS.values():
        monkeypatch.delenv(info.env_var, raising=False)
    return SimpleNamespace(default=default_dir, custom=custom_dir)


# ----------------------------- the store -------------------------------
def test_every_prompt_ships_with_a_default_file():
    for info in PROMPTS.values():
        text = (REAL_DEFAULT_DIR / info.filename).read_text(encoding="utf-8")
        assert text.strip(), f"{info.filename} is empty"


def test_the_default_is_used_when_nothing_was_saved(folders):
    assert prompt_store.load_prompt("query") == "default query"
    assert prompt_store.source("query") is PromptSource.DEFAULT
    assert not prompt_store.is_customized("query")


def test_a_saved_prompt_is_used_and_the_default_file_is_not_touched(folders):
    assert not folders.custom.exists()  # the data folder is created when needed
    prompt_store.save_prompt("query", "  my own queries prompt  \n")

    assert prompt_store.load_prompt("query") == "my own queries prompt"
    assert prompt_store.source("query") is PromptSource.CUSTOM
    assert (folders.custom / PROMPTS["query"].filename).exists()
    default_file = folders.default / PROMPTS["query"].filename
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
    assert not (folders.custom / PROMPTS["extract"].filename).exists()
    prompt_store.reset_prompt("extract")  # nothing to remove is fine


def test_saving_the_default_text_does_not_keep_a_copy(folders):
    prompt_store.save_prompt("parse", "my parse prompt")
    prompt_store.save_prompt("parse", "default parse")  # the user typed the default back
    assert not prompt_store.is_customized("parse")
    assert not (folders.custom / PROMPTS["parse"].filename).exists()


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
    raw = (folders.custom / PROMPTS["query"].filename).read_bytes()
    assert raw == b"line one\nline two\n"


def test_no_temporary_file_is_left_behind(folders):
    prompt_store.save_prompt("query", "my prompt")
    prompt_store.save_prompt("query", "my prompt, second version")
    assert [p.name for p in folders.custom.iterdir()] == [PROMPTS["query"].filename]


def test_an_empty_customized_file_is_ignored(folders):
    folders.custom.mkdir(parents=True)
    (folders.custom / PROMPTS["query"].filename).write_text(" \n", encoding="utf-8")
    assert prompt_store.load_prompt("query") == "default query"
    assert prompt_store.source("query") is PromptSource.DEFAULT


def test_a_customized_file_that_cannot_be_read_gives_a_clear_error(folders):
    folders.custom.mkdir(parents=True)
    (folders.custom / PROMPTS["query"].filename).write_bytes(b"\xff\xfe\x00 not utf-8 \xff")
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


# ----------------------------- the AI steps ----------------------------
# Each step builds its prompt when it starts, so a saved prompt reaches the AI with no restart.
STEPS = {
    "parse": (profile_parser, {"today": "2026-11-28", "cv_text": "cv", "notes": "notes"}),
    "query": (generate_queries, {"max_queries": 1, "preferences": "{}", "dealbreakers": "{}"}),
    "extract": (extract_jobs, {"today": "2026-11-28", "url": "https://x.com/1", "text": "page"}),
    "score": (score_jobs, {"profile": "p", "preferences": "p", "notes": "n", "job": "j"}),
}


def system_message(key: str) -> str:
    module, inputs = STEPS[key]
    return module.build_prompt().format_messages(**inputs)[0].content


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
