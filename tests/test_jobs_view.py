"""The Application column of the Jobs tab: what it shows, how it is filtered and which edits it saves."""

import sys
from pathlib import Path

JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
# Streamlit puts the folder of app.py on the import path by itself; pytest does not.
sys.path.insert(0, str(JOBAGENT / "ui"))

from jobs_view import (  # noqa: E402
    APPLICATION_LABELS,
    changed_applications,
    job_matches,
    to_dataframe,
)
from job_store import ApplicationStatus, StoredJob  # noqa: E402


def stored(job_id: str, application_status=ApplicationStatus.PENDING, score: int = 80) -> StoredJob:
    return StoredJob(
        id=job_id, url=f"https://example.com/{job_id}", title=f"Job {job_id}",
        first_seen="2026-11-30 10:00:00", last_seen="2026-11-30 10:00:00", status="new",
        score=score, reason="fits", job=None, details=None, application_status=application_status,
    )


def test_every_application_status_has_a_label():
    assert set(APPLICATION_LABELS) == set(ApplicationStatus)


def test_the_table_shows_the_application_and_pending_is_the_default():
    jobs = [stored("a"), stored("b", ApplicationStatus.APPLIED), stored("c", ApplicationStatus.NOT_A_MATCH)]
    table = to_dataframe(jobs)
    assert list(table["Application"]) == ["Pending", "Applied", "Not a good match"]


def test_jobs_can_be_filtered_by_application():
    pending, applied = stored("a"), stored("b", ApplicationStatus.APPLIED)
    only_pending = [ApplicationStatus.PENDING]
    assert job_matches(pending, ["new"], 0, "", only_pending)
    assert not job_matches(applied, ["new"], 0, "", only_pending)


def test_without_an_application_filter_nothing_is_hidden():
    assert job_matches(stored("a", ApplicationStatus.APPLIED), ["new"], 0, "")


def test_only_the_rows_you_changed_are_saved():
    jobs = [stored("a"), stored("b"), stored("c", ApplicationStatus.APPLIED)]
    edited = to_dataframe(jobs)
    edited.loc[1, "Application"] = "Applied"
    edited.loc[2, "Application"] = "Pending"
    assert changed_applications(jobs, edited) == {
        "b": ApplicationStatus.APPLIED,
        "c": ApplicationStatus.PENDING,
    }


def test_nothing_is_saved_when_nothing_changed():
    jobs = [stored("a"), stored("b", ApplicationStatus.NOT_A_MATCH)]
    assert changed_applications(jobs, to_dataframe(jobs)) == {}


def test_a_sorted_table_still_saves_the_right_job():
    jobs = [stored("a"), stored("b")]
    edited = to_dataframe(jobs).iloc[::-1]  # same rows, other order, same row numbers
    edited.loc[0, "Application"] = "Applied"
    assert changed_applications(jobs, edited) == {"a": ApplicationStatus.APPLIED}


def test_a_value_that_is_not_a_label_is_ignored():
    jobs = [stored("a")]
    edited = to_dataframe(jobs)
    edited.loc[0, "Application"] = None
    assert changed_applications(jobs, edited) == {}
