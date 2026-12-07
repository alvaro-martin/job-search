"""The Run tab drawn headless (Streamlit AppTest) in every language.

It checks that no language makes the tab raise an exception, that the texts on the page are
the ones of the chosen language (with the right numbers), that the widgets keep their values
when the language changes, and that the messages and the result of the last run, which are
kept in the session, are drawn in the language of the moment. The settings, the setup check and
the profile are replaced by fixed ones, and nothing is written to the real config file.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
sys.path.insert(0, str(JOBAGENT / "ui"))

import run_view  # noqa: E402
from i18n import LANGUAGES, load_messages, translate, translate_plural, translate_value  # noqa: E402
from settings import Settings, default_domains  # noqa: E402

LANGUAGE_KEY = "language"  # i18n.LANGUAGE_STATE_KEY
SETTINGS = Settings()
# Boards the user chose: they are the same in every language, unlike the default boards, which
# follow the language of the interface (and so differ from one language to the next).
OWN_BOARDS = ["alpha.example.com", "beta.example.com", "gamma.example.com"]
OWN_SETTINGS = Settings.model_validate({"search": {"domains": OWN_BOARDS}})

CHECKS = [
    {"name": "TAVILY_API_KEY", "needed_by": "search and page download", "purpose": "search",
     "model": None, "status": "found"},
    {"name": "OPENAI_API_KEY", "needed_by": "model openai:gpt", "purpose": "model",
     "model": "openai:gpt", "status": "missing"},
    {"name": "key for acme:one", "needed_by": "model acme:one", "purpose": "model",
     "model": "acme:one", "status": "unknown"},
]


def run_tab():
    """The script AppTest runs: the tab, as app.py draws it."""
    import run_view

    run_view.render()


def describe(at: AppTest) -> str:
    """What is on the page, for the message of a failed assertion."""
    lines = []
    for kind in ("exception", "error", "warning", "info", "caption", "success"):
        try:
            lines.append(f"{kind}: {[element.value for element in getattr(at, kind)]}")
        except Exception as e:  # noqa: BLE001 - this is only a diagnostic
            lines.append(f"{kind}: unavailable ({e!r})")
    return "\n".join(lines)


@pytest.fixture
def tab(monkeypatch):
    """The Run tab with fixed settings and setup check, and no saved profile."""
    monkeypatch.setattr(run_view, "load_settings", lambda: SETTINGS)
    monkeypatch.setattr(run_view, "check_keys", lambda settings: CHECKS)

    def no_profile(settings):
        raise FileNotFoundError

    monkeypatch.setattr(run_view, "load_initial_state", no_profile)


@pytest.fixture
def tab_with_own_boards(tab, monkeypatch):
    """The same tab, with job boards written in the settings (so they do not follow the language)."""
    monkeypatch.setattr(run_view, "load_settings", lambda: OWN_SETTINGS)


@pytest.fixture
def tab_with_profile(tab, monkeypatch):
    """The same, with a saved profile."""
    profile = SimpleNamespace(
        target_roles=["Backend developer"], model_dump_json=lambda **kwargs: "{}"
    )
    state = {"preferences": profile, "dealbreakers": profile}
    monkeypatch.setattr(run_view, "load_initial_state", lambda settings: state)


def app_in(language: str) -> AppTest:
    at = AppTest.from_function(run_tab, default_timeout=20)
    at.session_state[LANGUAGE_KEY] = language
    return at


def texts(elements) -> list[str]:
    return [element.value for element in elements]


# ----------------------------- drawing ---------------------------------
@pytest.mark.parametrize("language", LANGUAGES)
def test_the_run_tab_draws_in_every_language(tab, language):
    at = app_in(language).run()
    assert not at.exception, describe(at)
    messages = load_messages(language)
    assert texts(at.subheader) == [messages["run.title"]]
    assert at.button(key="cfg_save").label == messages["run.settings.save"]
    assert at.button(key="cfg_discard").label == messages["run.settings.discard"]
    assert messages["run.button"] in [button.label for button in at.button]
    assert [e.label for e in at.expander] == [
        messages["run.setup.title"], messages["run.settings.title"],
        messages["run.boards.title"], messages["run.queries.title"],
    ]
    assert translate(language, "run.profile_missing") in texts(at.warning)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_setup_check_says_what_each_key_is_for(tab, language):
    at = app_in(language).run()
    lines = texts(at.markdown)
    wanted = translate(
        language, "run.setup.line", mark="✗", name="OPENAI_API_KEY",
        needed=translate(language, "run.setup.needed_model", model="openai:gpt"),
        status=translate_value(language, "key_status", "missing"),
    )
    assert wanted in lines, "\n".join(lines)
    search = translate(
        language, "run.setup.line", mark="✓", name="TAVILY_API_KEY",
        needed=translate(language, "run.setup.needed_search"),
        status=translate_value(language, "key_status", "found"),
    )
    assert search in lines


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_time_range_is_shown_by_name_and_kept_by_value(tab, language):
    at = app_in(language).run()
    box = at.selectbox(key="cfg_time_range_0")
    assert box.label == translate(language, "run.settings.time_range")
    assert box.options == [translate_value(language, "time_range", v) for v in run_view.TIME_RANGES]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_numbers_of_the_estimate_and_of_the_boards_are_right(tab_with_profile, language):
    at = app_in(language).run()
    assert not at.exception, describe(at)
    estimate = translate(
        language, "run.estimate.generate", searches=SETTINGS.search.max_queries,
        boards=len(default_domains(language)), pages=SETTINGS.fetch.max_pages,
        ai_calls=2 * SETTINGS.fetch.max_pages + 1,
    )
    assert estimate in texts(at.info), describe(at)
    count = len(default_domains(language))  # the default boards of this language
    boards = translate_plural(language, "run.boards.count", count, selected=count, total=count)
    assert boards in texts(at.markdown), "\n".join(texts(at.markdown))


@pytest.mark.parametrize("language", LANGUAGES)
def test_saved_queries_are_counted_with_the_right_plural(tab_with_profile, language):
    at = app_in(language)
    at.session_state["run_queries"] = ["python developer", "backend engineer"]  # 2 > Max queries
    at.run()
    assert not at.exception, describe(at)
    limit = SETTINGS.search.max_queries
    over = translate_plural(language, "run.queries.count_over", 2, limit=limit)
    assert over in texts(at.markdown), "\n".join(texts(at.markdown))
    assert translate(language, "run.queries.basis_changed") in texts(at.caption)
    estimate = translate(
        language, "run.estimate.saved", searches=min(2, limit), boards=len(default_domains(language)),
        pages=SETTINGS.fetch.max_pages, ai_calls=2 * SETTINGS.fetch.max_pages,
    )
    assert estimate in texts(at.info), describe(at)


# ----------------------------- changing the language -------------------
def test_changing_the_language_keeps_what_you_typed_and_ticked(tab_with_own_boards):
    at = app_in("en").run()
    at.number_input(key="cfg_results_per_query_0").set_value(7).run()
    at.checkbox(key=run_view.use_key(OWN_BOARDS[0])).uncheck().run()

    for language in ("de", "ru", "es", "pt", "en"):
        at.session_state[LANGUAGE_KEY] = language
        at.run()
        assert not at.exception, describe(at)
        assert at.number_input(key="cfg_results_per_query_0").value == 7
        assert at.checkbox(key=run_view.use_key(OWN_BOARDS[0])).value is False
        # and the language really changed
        label = translate(language, "run.settings.results_per_query")
        assert at.number_input(key="cfg_results_per_query_0").label == label


# ----------------------------- what the session keeps ------------------
@pytest.mark.parametrize("language", LANGUAGES)
def test_a_kept_message_is_drawn_in_the_language_of_the_moment(tab, language):
    at = app_in(language)
    # What a button leaves behind: a key and values, not a text.
    at.session_state["cfg_flash"] = ("success", "run.settings.saved", None, {"path": "/x/config.toml"})
    at.run()
    expected = translate(language, "run.settings.saved", path="/x/config.toml")
    assert texts(at.success) == [expected], describe(at)
    at.run()
    assert texts(at.success) == []  # it is shown once


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_last_run_is_drawn_in_the_language_of_the_moment(tab, tmp_path, language):
    report = tmp_path / "report_2026-11-30.md"
    report.write_text("# Report\n", encoding="utf-8")
    counters = {"search_results": 12, "new_jobs": 7, "rejected": 3, "matches": 4, "to_retry": 0}
    at = app_in("en")
    at.session_state["last_run"] = {
        "counters": counters, "report_path": str(report), "finished_at": "2026-11-30 10:00",
    }
    at.run()
    at.session_state[LANGUAGE_KEY] = language
    at.run()
    assert not at.exception, describe(at)
    assert translate(language, "run.last.title", finished_at="2026-11-30 10:00") in texts(at.subheader)
    assert [m.label for m in at.metric] == [
        translate(language, key) for key in run_view.COUNTER_KEYS.values()
    ]
    assert [m.value for m in at.metric] == ["12", "7", "3", "4", "0"]  # the numbers never change


def test_a_last_run_kept_by_an_older_version_does_not_break_the_tab(tab, tmp_path):
    at = app_in("es")
    at.session_state["last_run"] = {
        "summary": {"Search results": 1}, "report_path": str(tmp_path / "x.md"),
        "finished_at": "2026-11-30 10:00",
    }
    at.run()
    assert not at.exception, describe(at)


# ----------------------------- the default boards follow the language ---
@pytest.mark.parametrize("language", LANGUAGES)
def test_the_boards_shown_are_the_default_ones_of_the_language(tab, language):
    at = app_in(language).run()
    shown = [box.label for box in at.checkbox]
    assert shown == default_domains(language)


def test_boards_you_chose_are_shown_in_every_language(tab_with_own_boards):
    for language in LANGUAGES:
        at = app_in(language).run()
        assert [box.label for box in at.checkbox] == OWN_BOARDS
