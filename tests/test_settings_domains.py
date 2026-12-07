"""The default job boards follow the language of the interface, and the salary has no default
currency. Job boards you wrote down always win over the defaults."""

import pytest
from pydantic import ValidationError

from config_store import add_domain, load_language, save_language
from i18n import DEFAULT_LANGUAGE, LANGUAGES
from schemas.schemas import SalaryRange
from settings import (
    DOMAINS_BY_LANGUAGE,
    SearchSettings,
    Settings,
    default_domains,
    load_settings,
    with_language,
)

BRAZIL = [
    "gupy.io", "programathor.com.br", "vagas.com.br", "remotar.com.br", "trampos.co",
    "revelo.com.br", "infojobs.com.br",
]


@pytest.fixture
def config(tmp_path):
    return tmp_path / "config.toml"


def write(path, text: str):
    path.write_text(text, encoding="utf-8")
    return path


# ----------------------------- the lists -------------------------------
def test_every_language_has_a_list_and_nothing_else_does():
    assert set(DOMAINS_BY_LANGUAGE) == set(LANGUAGES)


@pytest.mark.parametrize("language", LANGUAGES)
def test_each_list_is_valid_without_repeats(language):
    boards = default_domains(language)
    assert len(boards) >= 5
    assert len(set(boards)) == len(boards)
    # the settings accept it unchanged: bare, lowercase domains
    assert SearchSettings(domains=boards).domains == boards


def test_no_two_languages_share_the_same_list():
    lists = [tuple(default_domains(language)) for language in LANGUAGES]
    assert len(set(lists)) == len(lists)


def test_portuguese_keeps_the_boards_the_project_always_had():
    assert default_domains("pt") == BRAZIL


def test_changing_the_returned_list_does_not_change_the_defaults():
    default_domains("en").append("x.com")
    assert "x.com" not in default_domains("en")


def test_a_language_without_a_list_uses_the_english_one():
    assert default_domains("xx") == default_domains(DEFAULT_LANGUAGE)


# ----------------------------- the settings follow the language --------
def test_the_defaults_are_the_english_boards():
    assert Settings().search.domains == default_domains("en")
    assert SearchSettings().domains == default_domains("en")


@pytest.mark.parametrize("language", LANGUAGES)
def test_unset_boards_follow_the_language(language):
    assert Settings.model_validate({"ui": {"language": language}}).search.domains == (
        default_domains(language)
    )


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_search_section_without_boards_follows_the_language_too(language):
    settings = Settings.model_validate({"search": {"time_range": "day"}, "ui": {"language": language}})
    assert settings.search.domains == default_domains(language)
    assert settings.search.time_range == "day"


def test_boards_you_wrote_down_win_over_the_language():
    settings = Settings.model_validate(
        {"search": {"domains": ["mine.com"]}, "ui": {"language": "ru"}}
    )
    assert settings.search.domains == ["mine.com"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_config_file_without_boards_follows_its_language(config, language):
    write(config, f'[ui]\nlanguage = "{language}"\n')
    assert load_settings(config).search.domains == default_domains(language)


def test_the_config_file_with_boards_keeps_them(config):
    write(config, '[search]\ndomains = ["a.com", "b.com"]\n[ui]\nlanguage = "de"\n')
    assert load_settings(config).search.domains == ["a.com", "b.com"]


def test_a_run_follows_the_language_and_its_default_boards():
    changed = with_language(Settings(), "ru")
    assert changed.ui.language == "ru"
    assert changed.search.domains == default_domains("ru")


def test_a_run_keeps_boards_you_chose():
    mine = Settings.model_validate({"search": {"domains": ["mine.com"]}})
    assert with_language(mine, "ru").search.domains == ["mine.com"]


# ----------------------------- saving the language ---------------------
# save_language reads the new file back and refuses to write unless it gives exactly the old
# settings with only the language changed. Default boards change with the language, so that
# check must expect it, and must not expect it when the boards are written in the file.
def test_the_language_can_be_saved_when_the_boards_are_not_written(config):
    save_language("es", config)
    assert load_language(config) == "es"
    assert load_settings(config).search.domains == default_domains("es")


def test_the_language_can_be_saved_when_the_boards_are_written(config):
    write(config, '[search]\ndomains = ["a.com", "b.com"]\n')
    save_language("ru", config)
    assert load_language(config) == "ru"
    assert load_settings(config).search.domains == ["a.com", "b.com"]  # yours, not the defaults


def test_the_language_can_be_saved_with_other_search_settings_in_the_file(config):
    write(config, '[search]\ntime_range = "day"\n')
    save_language("ru", config)
    settings = load_settings(config)
    assert settings.search.time_range == "day"
    assert settings.search.domains == default_domains("ru")


def test_the_language_can_be_changed_many_times(config):
    for language in ("es", "pt", "de", "ru", "en", "ru"):
        save_language(language, config)
        assert load_language(config) == language
        assert load_settings(config).search.domains == default_domains(language)


def test_adding_a_board_pins_the_list_and_a_language_change_keeps_it(config):
    save_language("ru", config)
    add_domain("example.com", config)  # writes the whole list: it is now yours
    pinned = load_settings(config).search.domains
    assert pinned == [*default_domains("ru"), "example.com"]
    save_language("en", config)
    assert load_settings(config).search.domains == pinned


# ----------------------------- the salary has no default currency ------
def test_a_salary_without_a_currency_is_refused():
    with pytest.raises(ValidationError):
        SalaryRange(min=1000, max=2000)


@pytest.mark.parametrize("currency", ["USD", "EUR", "PEN", "BRL", "RUB"])
def test_a_salary_with_a_currency_is_accepted(currency):
    salary = SalaryRange(min=1000, max=2000, currency=currency)
    assert salary.currency == currency and salary.period == "month"
