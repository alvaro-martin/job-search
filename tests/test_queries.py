"""Tests for the search queries: typed by hand, kept by the node, or asked from the model.

The model is replaced by a fake, so these tests need no network and no API keys.
"""

import pytest

import generate_queries
from generate_queries import generate_queries as generate_queries_node
from generate_queries import parse_queries, request_queries
from schemas.schemas import Dealbreakers, Preferences
from settings import SearchSettings, Settings, UiSettings


class FakeChain:
    """Always answers with the same messy list. Counts how often it is asked."""

    def __init__(self):
        self.calls: list[dict] = []

    def invoke(self, inputs):
        self.calls.append(inputs)
        queries = ["  python developer ", "Python Developer", "", "desenvolvedor python", "backend"]
        return generate_queries.SearchQueries(queries=queries)


@pytest.fixture
def chain(monkeypatch):
    fake = FakeChain()
    monkeypatch.setattr(generate_queries, "build_chain", lambda model, language="en": fake)
    return fake


@pytest.fixture
def no_model(monkeypatch):
    """For tests where the model must not be touched at all."""

    def forbidden(model, language="en"):
        raise AssertionError("the model must not be asked")

    monkeypatch.setattr(generate_queries, "build_chain", forbidden)


def make_state(queries=None, max_queries: int = 2) -> dict:
    state = {
        "settings": Settings(search=SearchSettings(max_queries=max_queries)),
        "preferences": Preferences(target_roles=["python developer"]),
        "dealbreakers": Dealbreakers(),
    }
    if queries is not None:
        state["queries"] = queries
    return state


# ----------------------------- typing them -----------------------------
def test_queries_typed_one_per_line_are_cleaned():
    assert parse_queries("  a \n\nA\nb\n   \nc\n") == ["a", "b", "c"]


def test_nothing_typed_gives_no_queries():
    assert parse_queries("") == []
    assert parse_queries("\n   \n") == []


def test_typed_queries_are_not_cut_at_a_limit():
    # the Run tab compares the count with Max queries and tells the user, so nothing is dropped here
    assert len(parse_queries("\n".join(f"query {i}" for i in range(30)))) == 30


# ----------------------------- asking the model ------------------------
@pytest.mark.parametrize("language", ["en", "es", "pt", "de", "ru"])
def test_the_queries_are_asked_with_the_prompt_of_the_settings_language(monkeypatch, language):
    asked = []

    def build_chain(model, language="en"):
        asked.append((model, language))
        return FakeChain()

    monkeypatch.setattr(generate_queries, "build_chain", build_chain)
    settings = Settings(ui=UiSettings(language=language))
    request_queries(settings, Preferences(target_roles=["python developer"]), Dealbreakers())
    assert asked == [(settings.models.query, language)]


def test_the_model_is_asked_once_and_its_queries_are_cleaned_and_capped(chain):
    state = make_state(max_queries=2)
    queries = request_queries(state["settings"], state["preferences"], state["dealbreakers"])
    assert queries == ["python developer", "desenvolvedor python"]
    assert len(chain.calls) == 1
    assert chain.calls[0]["max_queries"] == 2


# ----------------------------- the node --------------------------------
@pytest.mark.parametrize("given", [None, [], ["  ", ""]])
def test_without_queries_in_the_state_the_node_asks_the_model(chain, given):
    result = generate_queries_node(make_state(queries=given))
    assert result == {"queries": ["python developer", "desenvolvedor python"]}
    assert len(chain.calls) == 1


def test_queries_in_the_state_are_kept_and_the_model_is_not_asked(no_model):
    result = generate_queries_node(make_state(queries=["my own query", "another one"]))
    assert result == {"queries": ["my own query", "another one"]}


def test_given_queries_are_cleaned_and_capped_like_generated_ones(no_model):
    result = generate_queries_node(make_state(queries=[" mine ", "MINE", "other", "third"]))
    assert result == {"queries": ["mine", "other"]}
