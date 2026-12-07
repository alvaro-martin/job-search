"""Fourth node: throw out jobs whose TITLE already breaks a dealbreaker.

Free and instant: it runs before we pay to fetch and read the full pages.
Only rules that can be judged from a title are applied here:
  - dealbreakers.title_keywords  (e.g. "intern", "trainee")
  - dealbreakers.stacks          (a title like "PHP Developer" means PHP is required)
The rest of the dealbreakers need the full page and are applied in a later node.
"""

from logs import get_logger, log_rejected
from reasons import make_reason
from schemas.search_hit import RejectedHit, SearchHit
from state import State
from text_match import contains_term

log = get_logger(__name__)


def rejection_reason(hit: SearchHit, blocked: list[tuple[str, str]]) -> str | None:
    """The reason to store (see reasons.py), or None. `blocked` holds (reason code, term)."""
    for code, term in blocked:
        if contains_term(hit.title, term):
            return make_reason(code, term=term)
    return None


def filter_by_title(state: State) -> dict:
    dealbreakers = state["dealbreakers"]
    blocked = [("title_keyword", t) for t in dealbreakers.title_keywords]
    blocked += [("title_stack", s) for s in dealbreakers.stacks]

    candidates: list[SearchHit] = []
    rejected: list[RejectedHit] = []
    for hit in state["unique_hits"]:
        reason = rejection_reason(hit, blocked)
        if reason:
            rejected.append(RejectedHit(hit=hit, reason=reason))
        else:
            candidates.append(hit)

    log.info("%d jobs -> %d kept, %d rejected by title",
             len(state["unique_hits"]), len(candidates), len(rejected))
    log_rejected(log, rejected)
    return {"candidates": candidates, "rejected": rejected}
