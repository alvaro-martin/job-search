"""First node of the graph: turn the user's preferences into search queries for Tavily.

If the state already has queries (the Run tab lets you generate them, look at them and edit
them before the run), the node keeps them and does not ask the model. A run started from the
command line has none, so it generates them as always.

Run from anywhere, for example from the project root:
    python src/jobagent/generate_queries.py
"""

import json
from pathlib import Path
from typing import TypedDict

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.messages import SystemMessage
from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from logs import get_logger
from i18n import DEFAULT_LANGUAGE
from prompt_store import load_human_template, load_prompt
from schemas.schemas import Dealbreakers, Preferences, Profile
from settings import Settings, load_settings

load_dotenv()  # reads API keys from a .env file
log = get_logger(__name__)

# The model and the number of queries are in the settings (see settings.py).
# The system prompt comes from prompt_store.py, in the language of the settings (ui.language):
# you can edit it in the Prompts tab of the UI.
# Path relative to THIS file, so it works no matter where you run the command from
PROFILE_PATH = Path(__file__).parent / "data" / "profile.json"


# ----------------------------- state -----------------------------------
class State(TypedDict):
    """The data that travels through the graph. Each node reads and updates it."""

    settings: Settings
    profile: Profile
    preferences: Preferences
    dealbreakers: Dealbreakers
    queries: list[str]  # filled by this node, unless it already has some (then they are kept)


# ----------------------------- LLM output ------------------------------
class SearchQueries(BaseModel):
    """What we ask the LLM to return."""

    queries: list[str] = Field(description="Web search queries to find job postings")


def load_system_prompt(language: str = DEFAULT_LANGUAGE) -> str:
    return load_prompt("query", language)


def build_prompt(language: str = DEFAULT_LANGUAGE) -> ChatPromptTemplate:
    # SystemMessage is NOT treated as a template, so the prompt file can contain
    # any characters (including curly braces) without escaping.
    # What the LLM receives as the user message (load_human_template) always has the max number
    # of queries, the preferences and the dealbreakers (JSON): your system prompt can rely on it.
    return ChatPromptTemplate.from_messages(
        [
            SystemMessage(content=load_system_prompt(language)),
            ("human", load_human_template("query", language)),
        ]
    )


def build_chain(model: str, language: str = DEFAULT_LANGUAGE):
    """Prompt -> LLM -> validated SearchQueries object."""
    llm = init_chat_model(model, temperature=0.3)
    return build_prompt(language) | llm.with_structured_output(SearchQueries)


def clean_queries(queries: list[str], limit: int) -> list[str]:
    """Strip, drop empty and duplicate queries (ignoring case), and cap the count."""
    seen: set[str] = set()
    result: list[str] = []
    for q in queries:
        q = q.strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            result.append(q)
    return result[:limit]


def parse_queries(text: str) -> list[str]:
    """Queries typed one per line: stripped, without empty lines or repeats (ignoring case).

    Unlike clean_queries there is no cap, so the caller can tell the user there are too many.
    """
    lines = text.splitlines()
    return clean_queries(lines, len(lines))


# ----------------------------- the node --------------------------------
def request_queries(
    settings: Settings, preferences: Preferences, dealbreakers: Dealbreakers
) -> list[str]:
    """Ask the model for the queries (one LLM call). Cleaned, at most max_queries.

    The node below uses it, and so does the Run tab when you press "Generate queries".
    """
    max_queries = settings.search.max_queries
    result = build_chain(settings.models.query, settings.ui.language).invoke(
        {
            "max_queries": max_queries,
            "preferences": preferences.model_dump_json(indent=2, exclude_none=True),
            "dealbreakers": dealbreakers.model_dump_json(indent=2, exclude_none=True),
        }
    )
    queries = clean_queries(result.queries, max_queries)
    log.info("%d search queries generated", len(queries))
    for query in queries:
        log.debug("query: %s", query)
    return queries


def generate_queries(state: State) -> dict:
    """Keep the queries already in the state, or else ask the model for new ones."""
    settings = state["settings"]
    given = clean_queries(state.get("queries") or [], settings.search.max_queries)
    if given:
        log.info("%d search queries were given, the model was not asked", len(given))
        for query in given:
            log.debug("query: %s", query)
        return {"queries": given}
    return {
        "queries": request_queries(settings, state["preferences"], state["dealbreakers"])
    }


# ----------------------------- the graph -------------------------------
def build_graph():
    builder = StateGraph(State)
    builder.add_node("generate_queries", generate_queries)
    builder.add_edge(START, "generate_queries")
    builder.add_edge("generate_queries", END)
    return builder.compile()


if __name__ == "__main__":
    data = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    initial_state = {
        "settings": load_settings(),
        "profile": Profile.model_validate(data["profile"]),
        "preferences": Preferences.model_validate(data["preferences"]),
        "dealbreakers": Dealbreakers.model_validate(data["dealbreakers"]),
        "queries": [],
    }
    final_state = build_graph().invoke(initial_state)
    for q in final_state["queries"]:
        print("-", q)
