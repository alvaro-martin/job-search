"""The markdown report: its fixed texts follow the language of the run (settings.ui.language)."""

from datetime import date, datetime

import pytest

from i18n import LANGUAGES, translate
from schemas.job import JobPosting
from schemas.schemas import ContractType, Seniority, WorkModel
from schemas.score import Aspect, JobScore, ScoredJob
from schemas.search_hit import SearchHit
from settings import ScoreSettings, Settings, UiSettings
from write_report import render_report

WHEN = datetime(2026, 12, 7, 9, 30)


def scored_job() -> ScoredJob:
    posting = JobPosting(
        url="https://example.com/job/1", is_job_posting=True, title="Python Developer",
        company="Acme", location="Lima", work_model=WorkModel.REMOTE,
        contract_types=[ContractType.EMPLOYEE, ContractType.CONTRACTOR], seniority=Seniority.MID,
        required_stack=["Python", "SQL"], nice_to_have_stack=["Docker"], salary_text="S/ 8000",
        posted_date=date(2026, 12, 1), unverified=["contract_type", "an old english flag"],
    )
    a = lambda n: Aspect(score=n, reason="r")  # noqa: E731
    details = JobScore(role=a(90), stack=a(80), experience=a(70), logistics=a(None), salary=a(60),
                       summary="Strong Python fit.")
    return ScoredJob(job=posting, total_score=82, details=details)


def state(language: str, scored: list, hits: int = 10, new: int = 4, rejected: int = 1) -> dict:
    hit = SearchHit(url="https://x", query="q")
    return {
        "settings": Settings(ui=UiSettings(language=language), score=ScoreSettings(min_score=60)),
        "hits": [hit] * hits, "unique_hits": [hit] * new, "rejected": [None] * rejected,
        "scored_jobs": scored,
    }


ENGLISH = """# Job report - 2026-12-07

Search results: 10 · new jobs: 4 · rejected: 1 · matches (score >= 60): 1 · to retry next run: 2

## 1. [82] Python Developer - Acme

[Open the posting](https://example.com/job/1)

- Remote · Employee, Contractor · Mid-level · Lima
- Salary: S/ 8000
- Required stack: Python, SQL
- Nice to have: Docker
- Why: Strong Python fit.
- Scores: Role 90 · Stack 80 · Experience 70 · Logistics - · Salary 60
- Unverified: contract type not stated, an old english flag
"""


def test_the_english_report():
    assert render_report(state("en", [scored_job()]), WHEN) == ENGLISH


def test_an_english_report_without_matches_and_nothing_to_retry():
    text = render_report(state("en", [], new=1, rejected=1), WHEN)
    assert text == (
        "# Job report - 2026-12-07\n\n"
        "Search results: 10 · new jobs: 1 · rejected: 1 · matches (score >= 60): 0\n\n"
        "No new matching jobs this time.\n"
    )


def test_the_spanish_report():
    text = render_report(state("es", [scored_job()]), WHEN)
    assert text.startswith("# Informe de ofertas - 2026-12-07\n")
    assert "[Abrir la oferta](https://example.com/job/1)" in text
    assert "- Remoto · " in text and "Salario: S/ 8000" in text
    assert "Motivo: Strong Python fit." in text  # the AI's words are kept
    assert "tipo de contrato no indicado, an old english flag" in text  # old flag shown as is


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_fixed_text_of_the_report_is_in_the_language(language):
    text = render_report(state(language, [scored_job()]), WHEN)
    for key in ("report.open_posting",):
        assert translate(language, key) in text
    assert "2026-12-07" in text  # the date keeps its format
    assert "{" not in text and "report." not in text


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_report_without_matches_says_so_in_the_language(language):
    text = render_report(state(language, []), WHEN)
    assert translate(language, "report.no_matches") in text
