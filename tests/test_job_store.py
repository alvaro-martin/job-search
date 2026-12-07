"""Tests for job_store.py: first_seen and last_seen carry the date AND the time, and every job
has an application status (pending by default) that only you change."""

import re
import sqlite3

import pytest

import job_store
from job_store import ApplicationStatus, JobRecord, JobStatus, JobStore
from schemas.search_hit import SearchHit

TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "jobs.db"


@pytest.fixture
def clock(monkeypatch):
    """Control the time the store sees: `clock.now = "..."` changes it."""

    class Clock:
        now = "2026-11-28 10:15:30"

    clock = Clock()
    monkeypatch.setattr(job_store, "now_text", lambda: clock.now)
    return clock


def record(url: str, score: int | None = 50) -> JobRecord:
    hit = SearchHit(url=url, title="Python developer", query="q")
    return JobRecord(hit=hit, status=JobStatus.NEW, score=score)


def test_a_new_job_is_saved_with_date_and_time(db_path, clock):
    with JobStore(db_path) as store:
        store.save_records([record("https://example.com/jobs/1")])
        (job,) = store.all_jobs()
    assert job.first_seen == "2026-11-28 10:15:30"
    assert job.last_seen == "2026-11-28 10:15:30"


def test_the_saved_time_has_the_real_format_without_a_fake_clock(db_path):
    with JobStore(db_path) as store:
        store.save_records([record("https://example.com/jobs/1")])
        (job,) = store.all_jobs()
    assert TIMESTAMP.match(job.first_seen)
    assert TIMESTAMP.match(job.last_seen)


def test_saving_a_known_job_again_only_moves_last_seen(db_path, clock):
    with JobStore(db_path) as store:
        store.save_records([record("https://example.com/jobs/1")])
        clock.now = "2026-11-28 16:40:05"  # a second run, later the same day
        new_count = store.save_records([record("https://example.com/jobs/1")])
        (job,) = store.all_jobs()
    assert new_count == 0
    assert job.first_seen == "2026-11-28 10:15:30"
    assert job.last_seen == "2026-11-28 16:40:05"


def test_the_latest_run_comes_first_when_the_score_is_the_same(db_path, clock):
    with JobStore(db_path) as store:
        store.save_records([record("https://example.com/jobs/morning")])
        clock.now = "2026-11-28 16:40:05"
        store.save_records([record("https://example.com/jobs/afternoon")])
        urls = [job.url for job in store.all_jobs()]
    assert urls == ["https://example.com/jobs/afternoon", "https://example.com/jobs/morning"]


def test_rows_saved_with_only_a_date_by_older_versions_still_work(db_path, clock):
    with JobStore(db_path):  # creates the table
        pass
    conn = sqlite3.connect(db_path)
    with conn:  # commits (sqlite3's "with" does not close the connection)
        conn.execute(
            "INSERT INTO jobs (id, url, title, first_seen, last_seen, status, score) "
            "VALUES ('old', 'https://example.com/jobs/old', 'Old job', "
            "'2026-11-28', '2026-11-28', 'new', 50)"
        )
    conn.close()

    with JobStore(db_path) as store:
        store.save_records([record("https://example.com/jobs/today")])
        jobs = store.all_jobs()

    # same score and same day: the one with a time comes before the one with only a date
    assert [job.url for job in jobs] == [
        "https://example.com/jobs/today",
        "https://example.com/jobs/old",
    ]
    old = next(job for job in jobs if job.id == "old")
    assert old.first_seen == "2026-11-28"  # the old value is kept as it was


# ----------------------------- application status ----------------------
def test_a_new_job_starts_as_pending(db_path):
    with JobStore(db_path) as store:
        store.save_records([record("https://example.com/jobs/1")])
        (job,) = store.all_jobs()
    assert job.application_status == ApplicationStatus.PENDING


def test_the_application_status_can_be_changed_and_is_remembered(db_path):
    with JobStore(db_path) as store:
        store.save_records([record("https://example.com/jobs/1"), record("https://example.com/jobs/2")])
        first, second = store.all_jobs()
        store.set_application_status(first.id, ApplicationStatus.APPLIED)
        store.set_application_status(second.id, ApplicationStatus.NOT_A_MATCH)

    with JobStore(db_path) as store:  # a fresh connection: it was really saved
        statuses = {job.id: job.application_status for job in store.all_jobs()}
    assert statuses == {
        first.id: ApplicationStatus.APPLIED,
        second.id: ApplicationStatus.NOT_A_MATCH,
    }


def test_the_application_status_survives_a_later_run_that_finds_the_job_again(db_path):
    with JobStore(db_path) as store:
        store.save_records([record("https://example.com/jobs/1")])
        (job,) = store.all_jobs()
        store.set_application_status(job.id, ApplicationStatus.APPLIED)
        store.save_records([record("https://example.com/jobs/1")])
        (job,) = store.all_jobs()
    assert job.application_status == ApplicationStatus.APPLIED


def test_a_database_without_the_column_gets_it_and_old_jobs_are_pending(db_path):
    conn = sqlite3.connect(db_path)
    with conn:  # the table as an older version created it
        conn.execute(
            "CREATE TABLE jobs (id TEXT PRIMARY KEY, url TEXT NOT NULL, title TEXT NOT NULL, "
            "first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, status TEXT NOT NULL, "
            "score INTEGER, reason TEXT, job_json TEXT, details_json TEXT)"
        )
        conn.execute(
            "INSERT INTO jobs (id, url, title, first_seen, last_seen, status, score) "
            "VALUES ('old', 'https://example.com/jobs/old', 'Old job', "
            "'2026-11-28', '2026-11-28', 'new', 50)"
        )
    conn.close()

    with JobStore(db_path) as store:
        (job,) = store.all_jobs()
        store.set_application_status(job.id, ApplicationStatus.APPLIED)
        (job,) = store.all_jobs()
    assert job.application_status == ApplicationStatus.APPLIED


def test_an_unknown_saved_application_status_is_read_as_pending(db_path):
    with JobStore(db_path) as store:
        store.save_records([record("https://example.com/jobs/1")])
    conn = sqlite3.connect(db_path)
    with conn:
        conn.execute("UPDATE jobs SET application_status = 'something-else'")
    conn.close()

    with JobStore(db_path) as store:
        (job,) = store.all_jobs()
    assert job.application_status == ApplicationStatus.PENDING
