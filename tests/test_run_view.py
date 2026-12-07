"""The Run tab: what its helpers show in each language, and what it keeps in the session.

The rule behind these tests: the language may change what is shown and nothing else. Messages
are kept as a key and values and translated when drawn, steps and counters are internal names,
and every step, counter and time range has a text.
"""

import sys
from dataclasses import asdict, fields
from pathlib import Path
from types import SimpleNamespace

import pytest

JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
# Streamlit puts the folder of app.py on the import path by itself; pytest does not.
sys.path.insert(0, str(JOBAGENT / "ui"))

import flash  # noqa: E402
import run_view  # noqa: E402
from config_store import WEIGHTS_TOTAL  # noqa: E402
from graph import NODES  # noqa: E402
from i18n import LANGUAGES, load_messages, translate, translate_plural  # noqa: E402
from run_history import Counters  # noqa: E402
from runner import SETUP_STEP  # noqa: E402
from settings import Settings  # noqa: E402
from setup_check import check_keys  # noqa: E402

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
    """Just the part of `st` the messages use: the session and the two kinds of message."""

    def __init__(self):
        self.session_state = Session()
        self.shown = []

    def success(self, text):
        self.shown.append(("success", text))

    def error(self, text):
        self.shown.append(("error", text))


@pytest.fixture
def st(monkeypatch):
    fake = FakeStreamlit()
    monkeypatch.setattr(run_view, "st", fake)
    monkeypatch.setattr(flash, "st", fake)  # set_flash and show_flash live in flash.py
    return fake


# ----------------------------- every step, counter and range has a text ----
def test_every_step_of_the_pipeline_has_a_text():
    assert set(run_view.STEP_KEYS) == {*NODES, SETUP_STEP}
    for language in EVERY_LANGUAGE:
        for node in run_view.STEP_KEYS:
            assert run_view.step_label(language, node) != run_view.STEP_KEYS[node]  # a real text


def test_a_step_without_a_text_is_shown_by_its_own_name():
    assert run_view.step_label("es", "a_new_step") == "a_new_step"


def test_every_counter_of_a_run_has_a_text():
    assert set(run_view.COUNTER_KEYS) == {f.name for f in fields(Counters)}
    for language in EVERY_LANGUAGE:
        for key in run_view.COUNTER_KEYS.values():
            assert translate(language, key) != key


def test_every_time_range_has_a_display_name():
    english = load_messages("en")
    prefix = "value.time_range."
    names = {k.removeprefix(prefix) for k in english if k.startswith(prefix)}
    assert names == set(run_view.RANGE_DAYS)


def test_no_text_is_kept_in_a_module_constant():
    # The old constants held English texts and were looked up by name: they must not come back.
    for name in ("NODE_LABELS", "COUNTER_LABELS", "WEIGHT_LABELS"):
        assert not hasattr(run_view, name)


# ----------------------------- the setup check -------------------------
def test_the_setup_check_says_what_each_key_is_for_without_text():
    checks = check_keys(Settings())
    assert checks[0]["purpose"] == "search" and checks[0]["model"] is None
    for check in checks[1:]:
        assert check["purpose"] == "model" and check["model"]
    # the text of the command line is unchanged
    assert checks[0]["needed_by"] == "search and page download"
    assert {c["status"] for c in checks} <= {"found", "missing", "unknown"}


# ----------------------------- the weights -----------------------------
@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_weights_line_in_every_language(language):
    valid, line = run_view.weights_status(WEIGHTS_TOTAL, language)
    assert valid and str(WEIGHTS_TOTAL) in line
    low_valid, low = run_view.weights_status(WEIGHTS_TOTAL - 7, language)
    high_valid, high = run_view.weights_status(WEIGHTS_TOTAL + 7, language)
    assert not low_valid and not high_valid
    assert "7" in low and "7" in high and low != high
    assert str(WEIGHTS_TOTAL - 7) in low and str(WEIGHTS_TOTAL + 7) in high


# ----------------------------- the queries -----------------------------
def test_the_queries_problem_is_a_code_not_a_text():
    assert run_view.queries_problem(0, 5) == "empty"
    assert run_view.queries_problem(6, 5) == "too_many"
    assert run_view.queries_problem(5, 5) is None
    assert run_view.queries_problem(1, 5) is None


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_queries_problems_are_shown_in_every_language(language):
    empty = run_view.queries_problem_text(language, "empty", 0, 5)
    too_many = run_view.queries_problem_text(language, "too_many", 8, 5)
    assert empty and empty != too_many
    assert "8" in too_many and "5" in too_many and "3" in too_many  # count, limit, how many to remove


@pytest.mark.parametrize("count, noun", [
    (6, "запросов,"), (7, "запросов,"), (22, "запроса,"), (21, "запрос,"), (25, "запросов,"),
])
def test_the_russian_queries_problem_declines_the_noun(count, noun):
    text = run_view.queries_problem_text("ru", "too_many", count, 5)
    assert f"{count} {noun}" in text


# ----------------------------- messages after a button -----------------
def test_a_message_is_kept_as_a_key_and_values_not_as_text(st):
    run_view.set_flash("cfg_flash", "success", "run.settings.saved", path="/x/config.toml")
    assert st.session_state["cfg_flash"] == (
        "success", "run.settings.saved", None, {"path": "/x/config.toml"}
    )


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_a_kept_message_is_translated_when_it_is_drawn(st, language):
    # It was kept without any language, so it can be drawn in whichever one is chosen then.
    run_view.set_flash(
        "domain_flash", "success", "run.boards.added", domain="gupy.io", file="config.toml"
    )
    run_view.show_flash("domain_flash", language)
    expected = translate(language, "run.boards.added", domain="gupy.io", file="config.toml")
    assert st.shown == [("success", expected)]
    assert "gupy.io" in expected


def test_a_message_is_shown_once(st):
    run_view.set_flash("queries_flash", "success", "run.queries.saved")
    run_view.show_flash("queries_flash", "en")
    run_view.show_flash("queries_flash", "en")
    assert len(st.shown) == 1


def test_nothing_is_shown_when_there_is_no_message(st):
    run_view.show_flash("queries_flash", "de")
    assert st.shown == []


def test_a_message_with_a_count_uses_the_plural_of_its_language(st):
    run_view.set_flash("queries_flash", "success", "run.queries.generated", count=22)
    run_view.show_flash("queries_flash", "ru")
    run_view.set_flash("queries_flash", "success", "run.queries.generated", count=1)
    run_view.show_flash("queries_flash", "en")
    assert st.shown == [
        ("success", translate_plural("ru", "run.queries.generated", 22)),
        ("success", "1 query generated. Edit it if you want, then run."),
    ]
    assert "22 запроса" in st.shown[0][1]


def test_an_error_is_shown_as_an_error(st):
    run_view.set_flash("cfg_flash", "error", "run.settings.not_saved", reason="it broke")
    run_view.show_flash("cfg_flash", "es")
    assert st.shown == [("error", "No se guardó. it broke")]  # the reason is shown as it came


def test_saving_the_settings_without_every_field_keeps_a_message_not_text(st):
    run_view.save_settings_clicked()  # nothing typed: the fields are empty
    assert st.session_state["cfg_flash"] == ("error", "run.settings.fill_all", None, {})


def test_saving_empty_queries_says_which_problem_by_key(st):
    st.session_state["queries_text"] = "  \n\n"
    run_view.save_queries_clicked(5)
    kind, key, count, _ = st.session_state["queries_flash"]
    assert (kind, key, count) == ("error", "run.queries.problem_empty", None)


def test_saving_too_many_queries_keeps_the_count_for_the_plural(st):
    st.session_state["queries_text"] = "a\nb\nc\nd"
    run_view.save_queries_clicked(2)
    kind, key, count, params = st.session_state["queries_flash"]
    assert (kind, key, count) == ("error", "run.queries.problem_too_many", 4)
    assert params == {"limit": 2, "excess": 2}
    assert "run_queries" not in st.session_state  # nothing was saved


def test_saving_good_queries_keeps_them_and_a_message(st):
    st.session_state["queries_text"] = "python developer\nbackend engineer\npython developer"
    run_view.save_queries_clicked(5)
    assert st.session_state["run_queries"] == ["python developer", "backend engineer"]
    assert st.session_state["queries_editing"] is False
    assert st.session_state["queries_flash"][:2] == ("success", "run.queries.saved")


def test_discarding_the_edits_starts_new_widgets_with_the_same_keys_in_every_language(st):
    st.session_state["cfg_version"] = 0
    st.session_state[run_view.cfg_key("max_pages")] = 99
    run_view.discard_settings_clicked()
    assert st.session_state["cfg_version"] == 1
    assert run_view.cfg_key("max_pages") == "cfg_max_pages_1"  # no text in a widget key
    assert run_view.cfg_key("max_pages") not in st.session_state


# ----------------------------- one line per step -----------------------
def state(rejected=0, **fields):
    base = {
        "rejected": [None] * rejected, "queries": [], "hits": [], "unique_hits": [],
        "candidates": [], "pages": [], "jobs": [], "scored_jobs": [],
        "settings": SimpleNamespace(score=SimpleNamespace(min_score=70)),
    }
    return {**base, **fields}


def lines(node, language, before=None, **after):
    return run_view.describe(node, before or state(), state(**after), language)


def test_the_english_lines_are_what_the_run_always_said():
    assert lines("generate_queries", "en", queries=["a", "b", "c"]) == "3 queries"
    assert lines("generate_queries", "en", queries=["a"]) == "1 query"
    assert lines("search_jobs", "en", hits=[1, 2]) == "2 results"
    assert lines("filter_by_title", "en", candidates=[1, 2, 3], rejected=2) == "3 kept, 2 rejected"
    assert lines("write_report", "en") == "done"
    assert lines("unknown_step", "en") == ""


def test_the_saved_queries_say_the_model_was_not_asked():
    kept = lines("generate_queries", "en", before=state(queries=["a"]), queries=["a", "b"])
    assert "2 queries" in kept and "model was not asked" in kept


def test_the_numbers_of_a_step_are_all_in_the_line():
    text = lines("score_jobs", "en", scored_jobs=[1, 2, 3], rejected=4)
    assert text == "3 matches (score >= 70), 4 rejected"
    text = lines("fetch_pages", "en", before=state(candidates=list(range(9))), pages=list(range(7)))
    assert text == "7 of 9 pages downloaded"
    text = lines("deduplicate", "en", hits=list(range(8)), unique_hits=list(range(5)))
    assert text == "8 results, 5 of them new"


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
@pytest.mark.parametrize("node", [
    "generate_queries", "search_jobs", "deduplicate", "filter_by_title", "fetch_pages",
    "extract_jobs", "filter_jobs", "score_jobs", "write_report",
])
def test_every_step_has_a_line_in_every_language(node, language):
    before = state(candidates=list(range(4)))
    after = dict(
        queries=list("abc"), hits=list(range(6)), unique_hits=list(range(4)),
        candidates=list(range(4)), pages=list(range(3)), jobs=list(range(2)),
        scored_jobs=list(range(2)), rejected=1,
    )
    text = run_view.describe(node, before, state(**after), language)
    assert text and "{" not in text and "run." not in text  # filled in, and not a missing key


@pytest.mark.parametrize("count, words", [
    (1, "1 подходящая вакансия"), (2, "2 подходящие вакансии"), (5, "5 подходящих вакансий"),
    (11, "11 подходящих вакансий"), (21, "21 подходящая вакансия"), (22, "22 подходящие вакансии"),
    (25, "25 подходящих вакансий"),
])
def test_the_russian_matches_decline_with_the_number(count, words):
    assert words in lines("score_jobs", "ru", scored_jobs=list(range(count)))


def test_a_line_does_not_depend_on_the_language_for_its_numbers():
    for language in EVERY_LANGUAGE:
        before = state(candidates=list(range(12)))
        text = lines("fetch_pages", language, before=before, pages=list(range(7)))
        assert "7" in text and "12" in text
