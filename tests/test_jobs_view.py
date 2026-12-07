"""The Jobs tab: what its tables show, how they are filtered, and which edits they save.

The tables use internal column names and show translated labels. These tests check that the
language can change what is shown, and nothing that is saved: every test of the Application
column runs in every language.
"""

import inspect
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
# Streamlit puts the folder of app.py on the import path by itself; pytest does not.
sys.path.insert(0, str(JOBAGENT / "ui"))

import jobs_view  # noqa: E402
from i18n import LANGUAGES, load_messages  # noqa: E402
from job_store import ApplicationStatus, JobRecord, JobStatus, JobStore, StoredJob  # noqa: E402
from jobs_view import (  # noqa: E402
    COL_APPLICATION,
    HISTORY_COLUMN_KEYS,
    JOB_COLUMN_KEYS,
    application_labels,
    aspects_table,
    changed_applications,
    history_dataframe,
    job_matches,
    table_key,
    to_dataframe,
)
from run_history import RunRecord  # noqa: E402
from schemas.search_hit import SearchHit  # noqa: E402

EVERY_LANGUAGE = list(LANGUAGES)


def stored(job_id: str, application_status=ApplicationStatus.PENDING, score: int = 80) -> StoredJob:
    return StoredJob(
        id=job_id, url=f"https://example.com/{job_id}", title=f"Job {job_id}",
        first_seen="2026-11-30 10:00:00", last_seen="2026-11-30 10:00:00", status="new",
        score=score, reason="fits", job=None, details=None, application_status=application_status,
    )


def label(language: str, status: ApplicationStatus) -> str:
    return application_labels(language)[status]


# ----------------------------- the labels ------------------------------
def test_every_application_status_has_a_label_in_every_language():
    for language in EVERY_LANGUAGE:
        assert set(application_labels(language)) == set(ApplicationStatus)


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_labels_of_a_language_are_all_different(language):
    labels = list(application_labels(language).values())
    assert len(set(labels)) == len(labels)  # otherwise a cell could not be turned into a status


def test_the_english_labels_are_the_ones_the_table_always_had():
    assert list(application_labels("en").values()) == ["Pending", "Applied", "Not a good match"]


# ----------------------------- the table -------------------------------
@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_table_has_the_same_internal_columns_in_every_language(language):
    table = to_dataframe([stored("a")], language)
    assert list(table.columns) == [c for c in JOB_COLUMN_KEYS if c != "aspect"]


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_table_shows_the_application_and_pending_is_the_default(language):
    jobs = [stored("a"), stored("b", ApplicationStatus.APPLIED), stored("c", ApplicationStatus.NOT_A_MATCH)]
    table = to_dataframe(jobs, language)
    assert list(table[COL_APPLICATION]) == [
        label(language, ApplicationStatus.PENDING),
        label(language, ApplicationStatus.APPLIED),
        label(language, ApplicationStatus.NOT_A_MATCH),
    ]


def test_the_english_table_shows_pending_applied_and_not_a_good_match():
    jobs = [stored("a"), stored("b", ApplicationStatus.APPLIED), stored("c", ApplicationStatus.NOT_A_MATCH)]
    assert list(to_dataframe(jobs, "en")[COL_APPLICATION]) == ["Pending", "Applied", "Not a good match"]


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_job_status_is_shown_with_its_name_but_the_job_keeps_its_value(language):
    job = stored("a")
    table = to_dataframe([job], language)
    assert table["status"][0] == load_messages(language)["value.job_status.new"]
    assert job.status == "new"  # the object the table was built from is untouched


# ----------------------------- the filters -----------------------------
def test_jobs_can_be_filtered_by_application():
    pending, applied = stored("a"), stored("b", ApplicationStatus.APPLIED)
    only_pending = [ApplicationStatus.PENDING]
    assert job_matches(pending, ["new"], 0, "", only_pending)
    assert not job_matches(applied, ["new"], 0, "", only_pending)


def test_without_an_application_filter_nothing_is_hidden():
    assert job_matches(stored("a", ApplicationStatus.APPLIED), ["new"], 0, "")


def test_the_filters_compare_internal_values_not_labels():
    job = stored("a")
    for language in EVERY_LANGUAGE:
        shown_status = load_messages(language)["value.job_status.new"]
        if shown_status != "new":
            assert not job_matches(job, [shown_status], 0, "")  # a label is not a status
    assert job_matches(job, [JobStatus.NEW], 0, "")


# ----------------------------- the table key ---------------------------
def test_the_table_key_does_not_depend_on_the_language():
    # It takes no language and no label: only filters, enums, ids and what is saved.
    assert "language" not in inspect.signature(table_key).parameters
    jobs = [stored("a"), stored("b", ApplicationStatus.APPLIED)]
    keys = {
        table_key(["new"], list(ApplicationStatus), 0, "", jobs)
        for _ in EVERY_LANGUAGE  # the same call in every language gives the same key
    }
    assert len(keys) == 1


def test_the_table_key_changes_when_an_application_is_saved():
    before = table_key(["new"], list(ApplicationStatus), 0, "", [stored("a")])
    after = table_key(["new"], list(ApplicationStatus), 0, "", [stored("a", ApplicationStatus.APPLIED)])
    assert before != after  # so the edits the table remembers never point at the wrong row


def test_the_table_key_changes_with_the_filters():
    jobs = [stored("a")]
    base = table_key(["new"], list(ApplicationStatus), 0, "", jobs)
    assert base != table_key(["new"], [ApplicationStatus.APPLIED], 0, "", jobs)
    assert base != table_key(["new"], list(ApplicationStatus), 50, "", jobs)
    assert base != table_key(["new"], list(ApplicationStatus), 0, "python", jobs)


# ----------------------------- saving the Application column -----------
@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_only_the_rows_you_changed_are_saved(language):
    jobs = [stored("a"), stored("b"), stored("c", ApplicationStatus.APPLIED)]
    edited = to_dataframe(jobs, language)
    edited.loc[1, COL_APPLICATION] = label(language, ApplicationStatus.APPLIED)
    edited.loc[2, COL_APPLICATION] = label(language, ApplicationStatus.PENDING)
    assert changed_applications(jobs, edited, language) == {
        "b": ApplicationStatus.APPLIED,
        "c": ApplicationStatus.PENDING,
    }


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_nothing_is_saved_when_nothing_changed(language):
    jobs = [stored("a"), stored("b", ApplicationStatus.NOT_A_MATCH)]
    assert changed_applications(jobs, to_dataframe(jobs, language), language) == {}


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_a_sorted_table_still_saves_the_right_job(language):
    jobs = [stored("a"), stored("b")]
    edited = to_dataframe(jobs, language).iloc[::-1]  # same rows, other order, same row numbers
    edited.loc[0, COL_APPLICATION] = label(language, ApplicationStatus.APPLIED)
    assert changed_applications(jobs, edited, language) == {"a": ApplicationStatus.APPLIED}


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_a_value_that_is_not_a_label_is_ignored(language):
    jobs = [stored("a")]
    edited = to_dataframe(jobs, language)
    edited.loc[0, COL_APPLICATION] = None
    assert changed_applications(jobs, edited, language) == {}
    edited.loc[0, COL_APPLICATION] = "applied"  # the stored value is not what the table shows
    assert changed_applications(jobs, edited, language) == {}


def test_a_label_of_another_language_is_not_taken_for_a_status():
    jobs = [stored("a")]
    edited = to_dataframe(jobs, "es")
    edited.loc[0, COL_APPLICATION] = "Applied"  # English text in a Spanish table
    assert changed_applications(jobs, edited, "es") == {}


def test_the_column_names_in_the_code_are_not_the_headers_on_screen():
    # What the code looks up and what the user reads are different things in every language.
    for language in EVERY_LANGUAGE:
        for name, key in JOB_COLUMN_KEYS.items():
            assert name != key
            assert key in load_messages(language)


# ----------------------------- what is saved in the database -----------
def raw_application_status(db_path, job_id: str) -> str:
    with sqlite3.connect(db_path) as conn:
        return conn.execute("SELECT application_status FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_database_gets_the_status_not_the_label_in_every_language(tmp_path, language):
    db = tmp_path / "jobs.db"
    hit = SearchHit(url="https://example.com/jobs/1", title="Python developer", query="q")
    with JobStore(db) as store:
        store.save_records([JobRecord(hit=hit, status=JobStatus.NEW, score=80, reason="fits")])
        jobs = store.all_jobs()

    for wanted in ApplicationStatus:
        edited = to_dataframe(jobs, language)
        edited.loc[0, COL_APPLICATION] = label(language, wanted)  # what the dropdown puts in the cell
        changes = changed_applications(jobs, edited, language)
        with JobStore(db) as store:
            for stored_id, status in changes.items():
                store.set_application_status(stored_id, status)
            jobs = store.all_jobs()
        assert raw_application_status(db, jobs[0].id) == wanted.value
        assert raw_application_status(db, jobs[0].id) in {s.value for s in ApplicationStatus}


def test_the_job_status_in_the_database_is_never_a_label(tmp_path):
    db = tmp_path / "jobs.db"
    hit = SearchHit(url="https://example.com/jobs/1", title="Python developer", query="q")
    with JobStore(db) as store:
        store.save_records([JobRecord(hit=hit, status=JobStatus.REJECTED, score=None, reason="no")])
    for language in EVERY_LANGUAGE:
        with JobStore(db) as store:
            (job,) = store.all_jobs()
        to_dataframe([job], language)  # showing it in any language...
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT status FROM jobs").fetchone()[0] == "rejected"  # ...changes nothing


# ----------------------------- the history and the aspects tables ------
def run(status="success", trigger="ui") -> RunRecord:
    return RunRecord(
        id=1, started_at="2026-11-30 10:00:00", finished_at="2026-11-30 10:01:05", status=status,
        triggered_by=trigger, search_results=10, new_jobs=5, rejected=2, matches=1, to_retry=2,
        report_path=None, error=None,
    )


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_history_table_has_the_same_internal_columns_in_every_language(language):
    table = history_dataframe([run()], language)
    assert list(table.columns) == list(HISTORY_COLUMN_KEYS)
    assert table["duration"][0] == "1m 05s"  # times and numbers keep their format
    assert table["results"][0] == 10


def test_the_history_shows_names_for_the_status_and_the_trigger():
    table = history_dataframe([run("failed", "cron"), run("success", "ui")], "es")
    assert list(table["status"]) == ["Fallida", "Exitosa"]
    assert list(table["trigger"]) == ["Programada", "Botón Ejecutar"]


def test_a_status_without_a_name_is_shown_as_it_is():
    table = history_dataframe([run("paused", "robot")], "es")
    assert table["status"][0] == "paused" and table["trigger"][0] == "robot"


def test_the_aspects_table_keeps_its_scores_in_every_language():
    aspect = lambda n: SimpleNamespace(score=n, reason=f"reason {n}")  # noqa: E731
    details = SimpleNamespace(
        role=aspect(90), stack=aspect(80), experience=aspect(70), logistics=aspect(None), salary=aspect(50)
    )
    for language in EVERY_LANGUAGE:
        table = aspects_table(details, language)
        assert list(table.columns) == ["aspect", "score", "why"]
        assert list(table["score"].fillna(-1)) == [90, 80, 70, -1, 50]
        assert list(table["why"]) == [f"reason {n}" for n in (90, 80, 70, "None", 50)]
    assert list(aspects_table(details, "de")["aspect"])[:2] == ["Rolle", "Stack"]


def test_nothing_in_the_view_uses_a_label_as_a_dictionary_key():
    # A cheap guard: the old module-level maps from label to status must not come back.
    assert not hasattr(jobs_view, "LABEL_TO_APPLICATION")
    assert not hasattr(jobs_view, "APPLICATION_LABELS")
