"""Tests for the language setting: [ui] language in config.toml (settings.py and config_store.py)."""

import pytest
from pydantic import ValidationError

from config_store import (
    add_domain,
    editable_values,
    load_language,
    save_language,
    save_settings,
    with_values,
)
from i18n import LANGUAGES
from settings import ConfigError, Settings, default_domains, load_settings, with_language

# A config file as a person would have it: comments, a list, several tables.
SAMPLE = """\
# My settings
[search]
time_range = "month"   # how far back
domains = [
    "gupy.io",  # my favourite
    "vagas.com.br",
]

[score]
min_score = 70

[score.weights]
role = 30
stack = 30
experience = 20
logistics = 15
salary = 5
"""


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(SAMPLE, encoding="utf-8")
    return path


# ----------------------------- the setting -----------------------------
def test_english_is_the_default_language():
    assert Settings().ui.language == "en"


@pytest.mark.parametrize("code", LANGUAGES)
def test_every_language_is_accepted(code):
    assert Settings.model_validate({"ui": {"language": code}}).ui.language == code


def test_an_unknown_language_is_refused():
    with pytest.raises(ValidationError):
        Settings.model_validate({"ui": {"language": "xx"}})


def test_an_unknown_ui_setting_is_refused_like_any_other_typo():
    with pytest.raises(ValidationError):
        Settings.model_validate({"ui": {"lang": "es"}})


# ----------------------------- reading ---------------------------------
def test_no_file_means_english(tmp_path):
    assert load_language(tmp_path / "missing.toml") == "en"


def test_the_saved_language_is_read(config):
    config.write_text(SAMPLE + '\n[ui]\nlanguage = "ru"\n', encoding="utf-8")
    assert load_language(config) == "ru"


def test_a_broken_file_gives_english_instead_of_stopping_the_app(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("this is [not toml", encoding="utf-8")
    assert load_language(path) == "en"


def test_a_language_that_does_not_exist_gives_english(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[ui]\nlanguage = "klingon"\n', encoding="utf-8")
    assert load_language(path) == "en"


# ----------------------------- writing ---------------------------------
def test_the_language_is_saved_and_read_back(config):
    save_language("de", config)
    assert load_language(config) == "de"
    assert load_settings(config).ui.language == "de"


def test_saving_the_language_changes_nothing_else_in_the_file(config):
    before = config.read_text(encoding="utf-8")
    save_language("es", config)
    after = config.read_text(encoding="utf-8")
    assert after.startswith(before.rstrip("\n"))  # every line, comment and the domains list stay
    expected = Settings.model_validate(
        {**load_settings(_without_ui(config)).model_dump(), "ui": {"language": "es"}}
    )
    assert load_settings(config) == expected


def _without_ui(config):
    """A copy of the file as it was before the language was saved."""
    copy = config.with_name("before.toml")
    copy.write_text(SAMPLE, encoding="utf-8")
    return copy


def test_the_language_can_be_changed_again(config):
    save_language("pt", config)
    save_language("en", config)
    assert load_language(config) == "en"
    assert config.read_text(encoding="utf-8").count("[ui]") == 1  # the same table, not a new one


def test_choosing_english_on_a_fresh_install_creates_no_file(tmp_path):
    path = tmp_path / "config.toml"
    save_language("en", path)
    assert not path.exists()


def test_choosing_another_language_creates_the_file(tmp_path):
    path = tmp_path / "config.toml"
    save_language("es", path)
    assert load_language(path) == "es"
    assert load_settings(path) == Settings.model_validate({"ui": {"language": "es"}})


def test_saving_the_same_language_does_not_touch_the_file(config):
    save_language("es", config)
    saved = config.read_text(encoding="utf-8")
    mtime = config.stat().st_mtime_ns
    save_language("es", config)
    assert config.read_text(encoding="utf-8") == saved
    assert config.stat().st_mtime_ns == mtime


def test_an_unknown_language_is_not_saved(config):
    before = config.read_text(encoding="utf-8")
    with pytest.raises(ConfigError):
        save_language("xx", config)
    assert config.read_text(encoding="utf-8") == before


def test_a_broken_file_is_left_alone(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("this is [not toml", encoding="utf-8")
    with pytest.raises(ConfigError):
        save_language("es", path)
    assert path.read_text(encoding="utf-8") == "this is [not toml"


# ----------------------------- the other writers keep it ---------------
def test_saving_the_run_settings_keeps_the_language(config):
    save_language("ru", config)
    current = load_settings(config)
    new = with_values(current, {**editable_values(current), "max_pages": 22})
    save_settings(new, config)
    reloaded = load_settings(config)
    assert reloaded.fetch.max_pages == 22
    assert reloaded.ui.language == "ru"


def test_saving_the_language_keeps_the_run_settings(config):
    current = load_settings(config)
    save_settings(with_values(current, {**editable_values(current), "max_pages": 22}), config)
    save_language("de", config)
    reloaded = load_settings(config)
    assert reloaded.fetch.max_pages == 22 and reloaded.ui.language == "de"


def test_adding_a_job_board_keeps_the_language(config):
    save_language("pt", config)
    add_domain("example.com", config)
    reloaded = load_settings(config)
    assert "example.com" in reloaded.search.domains and reloaded.ui.language == "pt"


# ----------------------------- the language of a run -------------------
@pytest.mark.parametrize("code", LANGUAGES)
def test_a_run_follows_the_language_you_see(code):
    settings = Settings()
    changed = with_language(settings, code)
    assert changed.ui.language == code
    assert changed.models == settings.models and changed.fetch == settings.fetch
    # the job boards that were not chosen follow the language; nothing else of `search` changes
    assert changed.search.domains == default_domains(code)
    assert changed.search.time_range == settings.search.time_range


def test_the_same_language_gives_the_same_settings_object():
    settings = Settings()
    assert with_language(settings, "en") is settings


def test_the_language_of_a_run_does_not_touch_the_saved_file(config):
    saved = config.read_text(encoding="utf-8")
    with_language(load_settings(config), "ru")
    assert config.read_text(encoding="utf-8") == saved
