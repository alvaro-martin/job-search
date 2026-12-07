"""Local SQLite database with every job we have processed, so later runs can skip them.

One row per job, identified by job_id(url). The file is data/jobs.db (never commit it).
The history of the runs is in the same file (see run_history.py).

first_seen and last_seen are the machine's local time, written as YYYY-MM-DD HH:MM:SS (the same
format as the run history), so that several runs on the same day can be told apart.
Rows saved by older versions only have the date (YYYY-MM-DD): they are still read and sorted
correctly, they just do not know the time.
"""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from paths import DB_PATH
from run_history import now_text
from schemas.job import JobPosting
from schemas.score import JobScore
from schemas.search_hit import SearchHit
from urls import job_id

DEFAULT_DB_PATH = DB_PATH


class JobStatus(StrEnum):
    NEW = "new"  # scored and kept, nothing decided yet
    REJECTED = "rejected"  # thrown out by a filter or the score
    SENT = "sent"  # included in a result sent to you
    GOOD = "good"  # you marked it as a good match
    BAD = "bad"  # you marked it as a bad match


class ApplicationStatus(StrEnum):
    """Where YOU are with a job. It is separate from JobStatus, which says what the agent did."""

    PENDING = "pending"  # not looked at yet (the default for every job)
    APPLIED = "applied"  # you already applied
    NOT_A_MATCH = "not_a_match"  # you looked at it and it is not a good match


CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS jobs (
    id           TEXT PRIMARY KEY,   -- hash of the normalized URL
    url          TEXT NOT NULL,
    title        TEXT NOT NULL,
    first_seen   TEXT NOT NULL,      -- YYYY-MM-DD HH:MM:SS (older rows: YYYY-MM-DD)
    last_seen    TEXT NOT NULL,      -- YYYY-MM-DD HH:MM:SS (older rows: YYYY-MM-DD)
    status       TEXT NOT NULL,
    score        INTEGER,            -- 0-100, empty if the job was rejected before scoring
    reason       TEXT,               -- why it was rejected, or the one-sentence fit summary
    job_json     TEXT,               -- the extracted job (JobPosting), if we got that far
    details_json TEXT,               -- the score per aspect (JobScore), if it was scored
    application_status TEXT NOT NULL DEFAULT 'pending'  -- pending / applied / not_a_match (you set it)
)
"""

# Columns added after the first version. Databases created earlier get them automatically.
ADDED_COLUMNS = {
    "score": "INTEGER",
    "reason": "TEXT",
    "job_json": "TEXT",
    "details_json": "TEXT",
    "application_status": "TEXT NOT NULL DEFAULT 'pending'",  # old jobs start as pending
}

# If the job already exists we only refresh last_seen: nothing else is overwritten here
# (so the application_status you chose is never lost when a later run finds the job again).
UPSERT = """
INSERT INTO jobs (id, url, title, first_seen, last_seen, status, score, reason, job_json, details_json)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(id) DO UPDATE SET last_seen = excluded.last_seen
"""


@dataclass
class JobRecord:
    """Everything we want to remember about one job."""

    hit: SearchHit
    status: JobStatus
    score: int | None = None
    reason: str | None = None
    job: JobPosting | None = None
    details: JobScore | None = None


@dataclass
class StoredJob:
    """A row read back from the database."""

    id: str
    url: str
    title: str
    first_seen: str
    last_seen: str
    status: str
    score: int | None
    reason: str | None
    job: JobPosting | None  # None if we never got to read the page (or the saved JSON is outdated)
    details: JobScore | None
    application_status: ApplicationStatus = ApplicationStatus.PENDING


def _parse(model, raw: str | None):
    """Parse saved JSON into a model; None if absent or no longer valid (e.g. old schema)."""
    if not raw:
        return None
    try:
        return model.model_validate_json(raw)
    except ValueError:
        return None


def _parse_application_status(raw: str | None) -> ApplicationStatus:
    """The saved value, or PENDING if it is empty or not one we know."""
    try:
        return ApplicationStatus(raw)
    except ValueError:
        return ApplicationStatus.PENDING


class JobStore:
    """Use it with `with`, so the connection is always closed:

    with JobStore() as store:
        store.save_records(records)
    """

    def __init__(self, path: Path | str = DEFAULT_DB_PATH):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path)
        self._conn.execute(CREATE_TABLE)
        self._add_missing_columns()
        self._conn.commit()

    def _add_missing_columns(self) -> None:
        existing = {row[1] for row in self._conn.execute("PRAGMA table_info(jobs)")}
        for name, sql_type in ADDED_COLUMNS.items():
            if name not in existing:
                self._conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {sql_type}")

    def __enter__(self) -> "JobStore":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def close(self) -> None:
        self._conn.close()

    def seen_ids(self, ids: Iterable[str]) -> set[str]:
        """Which of these job ids are already in the database?

        We read all ids and intersect in Python: simple, and fast enough for the
        few thousand jobs one person accumulates.
        """
        rows = self._conn.execute("SELECT id FROM jobs").fetchall()
        return {row[0] for row in rows} & set(ids)

    def save_records(self, records: list[JobRecord]) -> int:
        """Save jobs. New ones are inserted; known ones only get last_seen updated.

        Returns how many jobs were new.
        """
        now = now_text()  # one moment for the whole batch
        ids = {job_id(r.hit.url) for r in records}
        already_known = self.seen_ids(ids)
        rows = [
            (
                job_id(r.hit.url),
                r.hit.url,
                (r.job.title if r.job and r.job.title else r.hit.title),
                now,
                now,
                r.status.value,
                r.score,
                r.reason,
                r.job.model_dump_json() if r.job else None,
                r.details.model_dump_json() if r.details else None,
            )
            for r in records
        ]
        with self._conn:  # commits on success, rolls back on error
            self._conn.executemany(UPSERT, rows)
        return len(ids - already_known)

    def set_application_status(self, stored_id: str, status: ApplicationStatus) -> None:
        """Record whether you applied to a job, or decided it is not a good match."""
        with self._conn:
            self._conn.execute(
                "UPDATE jobs SET application_status = ? WHERE id = ?", (status.value, stored_id)
            )

    def all_jobs(self) -> list[StoredJob]:
        """Every job, best score first (jobs without a score last, newest first)."""
        rows = self._conn.execute(
            "SELECT id, url, title, first_seen, last_seen, status, score, reason, job_json, details_json, "
            "application_status FROM jobs ORDER BY score IS NULL, score DESC, first_seen DESC"
        ).fetchall()
        return [
            StoredJob(
                id=r[0], url=r[1], title=r[2], first_seen=r[3], last_seen=r[4], status=r[5],
                score=r[6], reason=r[7], job=_parse(JobPosting, r[8]), details=_parse(JobScore, r[9]),
                application_status=_parse_application_status(r[10]),
            )
            for r in rows
        ]
