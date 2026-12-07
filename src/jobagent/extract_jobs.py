"""Sixth node: an LLM reads each page and fills in a structured job posting.

It only extracts facts. Deciding whether a job passes your dealbreakers is the job of the
next nodes. The system prompt comes from prompt_store.py, in the language of the settings
(ui.language): you can edit it in the Prompts tab
of the UI.
"""

from datetime import date

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.messages import SystemMessage
from langchain_core.prompts import ChatPromptTemplate

from logs import get_logger
from i18n import DEFAULT_LANGUAGE
from reasons import make_reason, reason_text
from prompt_store import load_human_template, load_prompt
from schemas.job import JobExtraction, JobPosting
from schemas.search_hit import RejectedHit
from state import State

load_dotenv()
log = get_logger(__name__)

# The model is in the settings (see settings.py).
MAX_CONCURRENCY = 5  # how many pages are read by the LLM at the same time

def build_prompt(language: str = DEFAULT_LANGUAGE) -> ChatPromptTemplate:
    # SystemMessage is not treated as a template, so the prompt file can contain any characters.
    system = SystemMessage(content=load_prompt("extract", language))
    human = load_human_template("extract", language)
    return ChatPromptTemplate.from_messages([system, ("human", human)])


def build_chain(model: str, language: str = DEFAULT_LANGUAGE):
    """Prompt -> LLM -> validated JobExtraction object."""
    llm = init_chat_model(model, temperature=0)
    return build_prompt(language) | llm.with_structured_output(JobExtraction)


def extract_jobs(state: State) -> dict:
    candidates = state["candidates"]
    if not candidates:
        return {"jobs": []}

    today = date.today().isoformat()
    inputs = [{"today": today, "url": h.url, "text": state["pages"][h.url]} for h in candidates]
    # return_exceptions=True: one failing page must not stop the others
    settings = state["settings"]
    results = build_chain(settings.models.extract, settings.ui.language).batch(
        inputs, config={"max_concurrency": MAX_CONCURRENCY}, return_exceptions=True
    )

    jobs: list[JobPosting] = []
    kept = []
    rejected = list(state["rejected"])
    failed = 0
    for hit, result in zip(candidates, results, strict=True):
        if isinstance(result, Exception) or result is None:
            # Not saved, so it will be tried again in a later run.
            log.warning("extraction failed for %s: %s", hit.url, result)
            failed += 1
        elif not result.is_job_posting:
            reason = make_reason("not_a_posting")
            rejected.append(RejectedHit(hit=hit, reason=reason))
            log.debug("rejected: %s (%s)", hit.title, reason_text(reason))  # logs: English
        else:
            jobs.append(JobPosting(url=hit.url, **result.model_dump()))
            kept.append(hit)

    log.info(
        "%d pages -> %d job postings, %d not postings, %d failed",
        len(candidates), len(jobs), len(candidates) - len(jobs) - failed, failed,
    )
    return {"candidates": kept, "jobs": jobs, "rejected": rejected}
