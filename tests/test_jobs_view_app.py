"""The Jobs tab drawn headless (Streamlit AppTest) in every language.

Two things are checked: no language makes the tab raise an exception, and changing the
language does not reset the widgets (filters, selected job). The database and the reports
folder are temporary ones.
"""

import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
sys.path.insert(0, str(JOBAGENT / "ui"))

import jobs_view  # noqa: E402
import write_report  # noqa: E402
from i18n import LANGUAGES, load_messages  # noqa: E402
from job_store import JobRecord, JobStatus, JobStore  # noqa: E402
from run_history import RunHistory, RunStatus, RunTrigger  # noqa: E402
from schemas.job import JobPosting  # noqa: E402
from schemas.schemas import ContractType, Seniority, WorkModel  # noqa: E402
from schemas.score import Aspect, JobScore  # noqa: E402
from schemas.search_hit import SearchHit  # noqa: E402

LANGUAGE_KEY = "language"  # i18n.LANGUAGE_STATE_KEY


def jobs_tab():
    """The script AppTest runs: the tab, as app.py draws it."""
    import jobs_view

    jobs_view.render()


@pytest.fixture
def database(tmp_path, monkeypatch):
    """A database with two jobs (one with all its details) and two runs, used by the tab."""
    db = tmp_path / "jobs.db"
    aspect = Aspect(score=80, reason="fits")
    details = JobScore(
        role=aspect, stack=aspect, experience=aspect, logistics=Aspect(score=None, reason="?"),
        salary=aspect, summary="A good fit.",
    )
    posting = JobPosting(
        is_job_posting=True, url="https://example.com/jobs/1", title="Backend developer",
        company="Acme", location="Lima", work_model=WorkModel.REMOTE,
        contract_types=[ContractType.EMPLOYEE], seniority=Seniority.SENIOR,
        required_stack=["Python"], summary="Build APIs.", unverified=["salary"],
    )
    first = SearchHit(url="https://example.com/jobs/1", title="Backend developer", query="q")
    second = SearchHit(url="https://example.com/jobs/2", title="PHP developer", query="q")
    with JobStore(db) as store:
        store.save_records([
            JobRecord(hit=first, status=JobStatus.NEW, score=85, reason="fits", job=posting, details=details),
            JobRecord(hit=second, status=JobStatus.REJECTED, reason="PHP is a dealbreaker"),
        ])
    with RunHistory(db) as history:
        history.finish_run(history.start_run(RunTrigger.UI), RunStatus.FAILED, error="boom")
        history.start_run(RunTrigger.CRON)

    monkeypatch.setattr(jobs_view, "JobStore", lambda: JobStore(db))
    monkeypatch.setattr(jobs_view, "RunHistory", lambda: RunHistory(db))
    monkeypatch.setattr(write_report, "REPORTS_DIR", tmp_path / "reports")
    return db


def app_in(language: str) -> AppTest:
    at = AppTest.from_function(jobs_tab, default_timeout=20)
    at.session_state[LANGUAGE_KEY] = language
    return at


def describe(at: AppTest) -> str:
    """What is on the page, for the message of a failed assertion."""
    lines = []
    try:
        lines.append(f"language in session_state: {at.session_state[LANGUAGE_KEY]!r}")
    except Exception as e:  # noqa: BLE001 - this is only a diagnostic
        lines.append(f"language in session_state: unavailable ({e!r})")
    for kind in ("exception", "error", "warning", "info", "caption"):
        try:
            lines.append(f"{kind}: {[element.value for element in getattr(at, kind)]}")
        except Exception as e:  # noqa: BLE001
            lines.append(f"{kind}: unavailable ({e!r})")
    for kind in ("multiselect", "selectbox", "slider", "text_input"):
        try:
            for widget in getattr(at, kind):
                lines.append(f"{kind} key={widget.key!r} label={widget.label!r} value={widget.value!r}")
        except Exception as e:  # noqa: BLE001
            lines.append(f"{kind}: unavailable ({e!r})")
    return "\n".join(lines)


def details_box(at: AppTest):
    """The selectbox of the job details. If it is not drawn, the failure shows the page."""
    boxes = [box for box in at.selectbox if box.key == "jobs_details"]
    assert boxes, "the 'jobs_details' selectbox is not on the page. The page has:\n" + describe(at)
    return boxes[0]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_jobs_tab_draws_in_every_language(database, language):
    at = app_in(language).run()
    assert not at.exception
    messages = load_messages(language)
    assert [tab.label for tab in at.tabs] == [
        messages["jobs.tab.jobs"], messages["jobs.tab.reports"], messages["jobs.tab.history"],
    ]
    assert at.slider(key="jobs_min_score").label == messages["jobs.filter.min_score"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_details_of_a_job_draw_in_every_language(database, language):
    at = app_in(language).run()
    details_box(at).select_index(0).run()
    assert not at.exception, describe(at)
    assert details_box(at).value is not None


def test_changing_the_language_keeps_the_filters_and_the_chosen_job(database):
    at = app_in("en").run()
    at.slider(key="jobs_min_score").set_value(50).run()
    at.text_input(key="jobs_query").set_value("acme").run()
    details_box(at).select_index(0).run()
    chosen = details_box(at).value
    assert chosen is not None

    for language in ("de", "ru", "es", "pt", "en"):
        at.session_state[LANGUAGE_KEY] = language
        at.run()
        assert not at.exception, describe(at)
        assert at.slider(key="jobs_min_score").value == 50
        assert at.text_input(key="jobs_query").value == "acme"
        assert details_box(at).value == chosen, describe(at)
        # and the language really changed: the label comes from the chosen language's file
        assert at.slider(key="jobs_min_score").label == load_messages(language)["jobs.filter.min_score"]
