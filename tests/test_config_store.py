"""Tests for config_store.py: saving the Run tab's settings without damaging the config file."""

from pathlib import Path

import pytest

from config_store import (
    FIELDS,
    WEIGHT_NAMES,
    add_domain,
    clean_domain,
    editable_values,
    remove_domain,
    save_domains,
    save_settings,
    update_text,
    with_domains,
    with_values,
)
from settings import ConfigError, Settings, default_domains, load_settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = PROJECT_ROOT / "src" / "jobagent" / "data" / "config.example.toml"


def edited(**changes) -> dict:
    """The default values with some changed."""
    values = editable_values(Settings())
    values.update(changes)
    return values


def settings_with(**changes) -> Settings:
    return with_values(Settings(), edited(**changes))


def settings_from(path: Path, **changes) -> Settings:
    """What the Run tab does: the settings the file gives now, with the edited values on top."""
    current = load_settings(path)
    return with_values(current, {**editable_values(current), **changes})


@pytest.fixture
def config(tmp_path) -> Path:
    """A copy of the example config, which has comments, the domains list and [models]."""
    path = tmp_path / "config.toml"
    path.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    return path


# ----------------------------- the values ------------------------------
def test_editable_values_cover_every_field():
    assert set(editable_values(Settings())) == set(FIELDS)


def test_values_round_trip_through_settings():
    s = settings_with(max_pages=25, role=40, stack=20)
    assert editable_values(s)["max_pages"] == 25
    assert s.score.weights.role == 40 and s.score.weights.stack == 20


@pytest.mark.parametrize("total_change", [{"role": 31}, {"salary": 0}, {"role": 0, "stack": 0}])
def test_weights_that_do_not_add_up_to_100_are_refused(total_change):
    with pytest.raises(ConfigError, match="add up to 100"):
        settings_with(**total_change)


def test_weights_can_be_any_split_that_adds_up_to_100():
    s = settings_with(role=100, stack=0, experience=0, logistics=0, salary=0)
    assert s.score.weights.role == 100


@pytest.mark.parametrize(
    "change",
    [
        {"results_per_query": 21},
        {"results_per_query": 0},
        {"max_queries": 21},
        {"max_age_days": 0},
        {"max_pages": 0},
        {"min_score": 101},
        {"time_range": "decade"},
    ],
)
def test_values_outside_the_allowed_range_are_refused(change):
    with pytest.raises(ConfigError, match="can't be used"):
        settings_with(**change)


# ----------------------------- editing the text ------------------------
def test_a_value_is_replaced_in_place_and_keeps_its_comment():
    text = '[search]\nmax_age_days = 7      # reject older jobs\n'
    new = update_text(text, edited(max_age_days=30))
    assert "max_age_days = 30      # reject older jobs" in new


def test_only_the_edited_lines_of_the_example_change(config):
    before = config.read_text(encoding="utf-8").splitlines()
    save_settings(settings_from(config, max_pages=25, min_score=70), config)
    after = config.read_text(encoding="utf-8").splitlines()
    assert len(after) == len(before)  # nothing added or removed: every key was already there
    changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    assert len(changed) == 2
    assert changed[0][1].startswith("max_pages = 25") and "# pages downloaded" in changed[0][1]
    assert changed[1][1].startswith("min_score = 70") and "# jobs scoring below" in changed[1][1]


def test_comments_domains_and_models_survive_a_save(config):
    original = load_settings(config)
    save_settings(settings_from(config, max_queries=5, time_range="month"), config)
    text = config.read_text(encoding="utf-8")
    assert "# Models, one per step" in text  # comments stay
    assert "# How much each aspect counts" in text
    saved = load_settings(config)
    assert saved.models == original.models
    assert saved.search.domains == original.search.domains
    assert saved.fetch.extract_depth == original.fetch.extract_depth
    assert saved.search.max_queries == 5 and saved.search.time_range == "month"


def test_what_was_saved_is_what_loads_back(config):
    new = settings_from(
        config, time_range="day", results_per_query=6, max_queries=5, max_age_days=2,
        max_pages=25, min_score=55, role=25, stack=25, experience=25, logistics=15, salary=10,
    )
    save_settings(new, config)
    assert load_settings(config) == new


def test_missing_keys_are_added_to_their_table(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[search]\ntime_range = "day"\n\n[models]\nquery = "openai:a"\n', encoding="utf-8")
    new = with_values(load_settings(path), edited(time_range="day", max_queries=4, max_pages=20))
    save_settings(new, path)
    loaded = load_settings(path)
    assert loaded.search.max_queries == 4 and loaded.fetch.max_pages == 20
    assert loaded.models.query == "openai:a"  # the table that was already there is intact


def test_keys_are_not_added_inside_a_multi_line_list(tmp_path):
    # domains is the last thing in [search], and its list spans several lines.
    path = tmp_path / "config.toml"
    path.write_text('[search]\ndomains = [\n    "gupy.io",\n    "trampos.co",\n]\n', encoding="utf-8")
    save_settings(with_values(load_settings(path), edited(max_queries=3)), path)
    loaded = load_settings(path)
    assert loaded.search.domains == ["gupy.io", "trampos.co"]
    assert loaded.search.max_queries == 3


def test_a_missing_file_is_created_with_only_the_edited_settings(tmp_path):
    path = tmp_path / "data" / "config.toml"  # the folder does not exist either
    new = settings_with(max_pages=25)
    save_settings(new, path)
    assert load_settings(path) == new
    text = path.read_text(encoding="utf-8")
    assert "[models]" not in text  # models stay on the defaults of settings.py
    assert "domains" not in text


def test_a_file_with_only_a_comment_is_filled_in(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("# my notes\n", encoding="utf-8")
    new = settings_with(min_score=80)
    save_settings(new, path)
    assert load_settings(path) == new
    assert path.read_text(encoding="utf-8").startswith("# my notes")


def test_a_file_saved_with_a_bom_is_handled(tmp_path):
    path = tmp_path / "config.toml"
    path.write_bytes(b"\xef\xbb\xbf[fetch]\nmax_pages = 3\n")
    new = with_values(load_settings(path), edited(max_pages=9))
    save_settings(new, path)
    assert load_settings(path).fetch.max_pages == 9


def test_saving_twice_gives_the_same_file(config):
    new = settings_from(config, max_pages=25)
    save_settings(new, config)
    once = config.read_text(encoding="utf-8")
    save_settings(new, config)
    assert config.read_text(encoding="utf-8") == once


# ----------------------------- safety ----------------------------------
def test_an_unusual_layout_is_refused_and_the_file_is_left_alone(tmp_path):
    # Dotted keys at the top: valid TOML, but not something this screen can edit in place.
    path = tmp_path / "config.toml"
    original = 'search.time_range = "week"\nsearch.max_queries = 2\n'
    path.write_text(original, encoding="utf-8")
    with pytest.raises(ConfigError, match="can't update safely"):
        save_settings(settings_with(max_queries=9), path)
    assert path.read_text(encoding="utf-8") == original


def test_no_temporary_file_is_left_behind(config):
    save_settings(settings_from(config, max_pages=25), config)
    assert [p.name for p in config.parent.iterdir()] == ["config.toml"]


def test_an_unwritable_place_is_reported_not_raised_as_oserror(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a folder", encoding="utf-8")
    with pytest.raises(ConfigError, match="Could not"):
        save_settings(settings_with(max_pages=25), blocker / "config.toml")


def test_weight_names_match_the_settings():
    assert set(WEIGHT_NAMES) == set(Settings().score.weights.model_dump())


# ----------------------------- the job board domains -------------------
@pytest.mark.parametrize(
    "typed, expected",
    [
        ("gupy.io", "gupy.io"),
        ("  Gupy.IO  ", "gupy.io"),
        ("https://www.Gupy.io/vagas?x=1", "www.gupy.io"),
        ("http://trampos.co", "trampos.co"),
        ("br.indeed.com/jobs#top", "br.indeed.com"),
    ],
)
def test_a_typed_domain_is_cleaned(typed, expected):
    assert clean_domain(typed) == expected


@pytest.mark.parametrize("typed", ["", "   ", "gupy", "two words.com", "a..b", "https://", "site.com:8080"])
def test_something_that_is_not_a_domain_is_refused(typed):
    with pytest.raises(ConfigError):
        clean_domain(typed)


def test_with_domains_changes_only_the_domains_and_not_the_file(config):
    before = config.read_text(encoding="utf-8")
    current = load_settings(config)
    run = with_domains(current, ["gupy.io", "trampos.co"])
    assert run.search.domains == ["gupy.io", "trampos.co"]
    assert run.fetch == current.fetch and run.models == current.models
    assert run.search.max_queries == current.search.max_queries
    assert config.read_text(encoding="utf-8") == before  # a ticked list is for one run only


def test_with_domains_refuses_an_empty_list_and_bad_names():
    with pytest.raises(ConfigError, match="at least one"):
        with_domains(Settings(), [])
    with pytest.raises(ConfigError, match="can't be used"):
        with_domains(Settings(), ["https://gupy.io/vagas"])


def test_adding_a_domain_changes_one_line_of_the_example(config):
    before = config.read_text(encoding="utf-8").splitlines()
    assert add_domain("https://Catho.com.br/vagas", config) == "catho.com.br"
    after = config.read_text(encoding="utf-8").splitlines()
    closing = before.index("]")  # the end of the domains list
    assert after == [*before[:closing], '    "catho.com.br",', *before[closing:]]


def test_added_domain_is_loaded_and_the_rest_is_untouched(config):
    original = load_settings(config)
    add_domain("catho.com.br", config)
    saved = load_settings(config)
    assert saved.search.domains == [*original.search.domains, "catho.com.br"]
    assert with_domains(original, saved.search.domains) == saved  # nothing else changed
    assert "# Models, one per step" in config.read_text(encoding="utf-8")


def test_a_domain_that_is_already_there_is_refused(config):
    with pytest.raises(ConfigError, match="already in the list"):
        add_domain("GUPY.io", config)


def test_removing_a_domain(config):
    original = load_settings(config)
    remove_domain("trampos.co", config)
    saved = load_settings(config)
    assert saved.search.domains == [d for d in original.search.domains if d != "trampos.co"]
    assert with_domains(original, saved.search.domains) == saved
    assert "# Models, one per step" in config.read_text(encoding="utf-8")


def test_removing_a_domain_that_is_not_there_is_refused(config):
    with pytest.raises(ConfigError, match="not in the list"):
        remove_domain("nope.com", config)


def test_the_last_domain_cannot_be_removed(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[search]\ndomains = ["only.com"]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="last job board"):
        remove_domain("only.com", path)
    assert load_settings(path).search.domains == ["only.com"]


def test_save_domains_removes_repeats_and_refuses_an_empty_list(config):
    assert save_domains(["a.com", "A.com", "b.com"], config) == ["a.com", "b.com"]
    assert load_settings(config).search.domains == ["a.com", "b.com"]
    with pytest.raises(ConfigError, match="at least one"):
        save_domains([], config)


def test_comments_next_to_the_domains_survive(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        '[search]\ndomains = [\n    "gupy.io",  # my favourite [best]\n    "trampos.co",\n]  # my boards\n'
        "max_queries = 3\n",
        encoding="utf-8",
    )
    remove_domain("trampos.co", path)
    add_domain("a.com", path)
    text = path.read_text(encoding="utf-8")
    assert '"gupy.io",  # my favourite [best]' in text
    assert "]  # my boards" in text
    loaded = load_settings(path)
    assert loaded.search.domains == ["gupy.io", "a.com"] and loaded.search.max_queries == 3


def test_a_domains_list_on_one_line_is_handled(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[search]\ndomains = ["a.com", "b.com"]\nmax_queries = 3\n', encoding="utf-8")
    add_domain("c.com", path)
    loaded = load_settings(path)
    assert loaded.search.domains == ["a.com", "b.com", "c.com"] and loaded.search.max_queries == 3


def test_a_missing_domains_list_is_added_with_the_defaults_and_the_new_domain(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[search]\ntime_range = "day"\n\n[models]\nquery = "openai:a"\n', encoding="utf-8")
    add_domain("x.com", path)
    loaded = load_settings(path)
    assert loaded.search.domains == [*default_domains("en"), "x.com"]
    assert loaded.search.time_range == "day" and loaded.models.query == "openai:a"


def test_a_missing_file_is_created_when_a_domain_is_added(tmp_path):
    path = tmp_path / "data" / "config.toml"
    add_domain("x.com", path)
    assert load_settings(path).search.domains == [*default_domains("en"), "x.com"]


def test_saving_the_same_domains_twice_gives_the_same_file(config):
    domains = load_settings(config).search.domains
    save_domains(domains, config)
    once = config.read_text(encoding="utf-8")
    save_domains(domains, config)
    assert config.read_text(encoding="utf-8") == once


def test_domains_in_an_unusual_layout_are_refused_and_the_file_is_left_alone(tmp_path):
    path = tmp_path / "config.toml"
    original = 'search.domains = ["a.com"]\n'  # dotted key: valid TOML, but not editable in place
    path.write_text(original, encoding="utf-8")
    with pytest.raises(ConfigError, match="can't update safely"):
        add_domain("b.com", path)
    assert path.read_text(encoding="utf-8") == original


def test_no_temporary_file_is_left_behind_by_a_domain_change(config):
    add_domain("catho.com.br", config)
    assert [p.name for p in config.parent.iterdir()] == ["config.toml"]


def test_saving_the_run_settings_keeps_the_domains_that_were_just_added(config):
    add_domain("catho.com.br", config)
    save_settings(settings_from(config, max_pages=25), config)
    assert "catho.com.br" in load_settings(config).search.domains
