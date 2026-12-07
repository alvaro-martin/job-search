"""Reasons of a rejection and the "unverified" flags: stored without a language, shown in any.

The database keeps a marker ("reason:" + JSON) or a code; only what is shown is translated.
Text saved by older versions (plain English) must still be shown, unchanged.
"""

import json
import logging
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

JOBAGENT = Path(__file__).parent.parent / "src" / "jobagent"
sys.path.insert(0, str(JOBAGENT / "ui"))

import jobs_view  # noqa: E402
from filter_by_title import rejection_reason  # noqa: E402
from filter_jobs import UNVERIFIED_CODES, check_job  # noqa: E402
from i18n import LANGUAGES, translate, translate_value  # noqa: E402
from job_store import JobStatus, StoredJob  # noqa: E402
from logs import get_logger, log_rejected, reset_logging, setup_logging  # noqa: E402
from reasons import MARKER, REASONS, decode, make_reason, reason_text  # noqa: E402
from schemas.job import JobPosting  # noqa: E402
from schemas.schemas import ContractType, Dealbreakers, WorkModel  # noqa: E402
from schemas.search_hit import SearchHit  # noqa: E402

EVERY_LANGUAGE = list(LANGUAGES)
TODAY = date(2026, 11, 20)


def job(**fields) -> JobPosting:
    return JobPosting(
        url="https://example.com/job/1", is_job_posting=True, posted_date=TODAY, **fields
    )


# ----------------------------- the marker --------------------------------
def test_a_reason_is_stored_without_any_language():
    stored = make_reason("too_old", count=19, max=7)
    assert stored.startswith(MARKER)
    assert json.loads(stored.removeprefix(MARKER)) == {"code": "too_old", "count": 19, "max": 7}
    assert decode(stored) == ("too_old", {"count": 19, "max": 7})


def test_an_unknown_code_is_a_bug_of_the_producer():
    with pytest.raises(ValueError):
        make_reason("no_such_reason")


def test_a_term_with_accents_stays_readable_in_the_database():
    assert "Señor" in make_reason("title_keyword", term="Señor")


@pytest.mark.parametrize("old", [
    "excluded stack 'php' is required",  # saved by an older version
    "A good fit for a Python developer.",  # the fit summary of a kept job (AI text)
    "reason:{not json",  # broken
    'reason:{"code":"from_a_newer_version"}',  # a code this version doesn't know
    'reason:["a list"]',
])
@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_text_without_a_readable_marker_is_shown_as_it_is(old, language):
    assert reason_text(old, language) == old


def test_an_empty_reason_stays_empty():
    assert reason_text(None, "es") is None
    assert reason_text("", "es") == ""


# ----------------------------- the English text (the log) ---------------
@pytest.mark.parametrize("stored, english", [
    (make_reason("title_keyword", term="intern"), "title keyword 'intern' in title"),
    (make_reason("title_stack", term="php"), "excluded stack 'php' in title"),
    (make_reason("not_a_posting"), "not a single, open job posting (listing page or other)"),
    (make_reason("required_stack", term="php"), "excluded stack 'php' is required"),
    (make_reason("company", term="Acme"), "excluded company 'Acme'"),
    (make_reason("too_old", count=19, max=7), "posted 19 days ago (max 7)"),
    (make_reason("too_old", count=1, max=0), "posted 1 day ago (max 0)"),
    (make_reason("breaks_notes", notes="Needs a car"), "breaks your notes: Needs a car"),
    (make_reason("breaks_notes_unexplained"), "breaks your notes: see job"),
    (make_reason("low_score", score=40, min_score=60, summary="Too senior."),
     "score 40 is below 60: Too senior."),
])
def test_the_english_sentences_are_the_ones_the_pipeline_always_wrote(stored, english):
    assert reason_text(stored, "en") == english


def test_stored_values_are_shown_by_their_display_names():
    # The old English text used the raw values (remote, employee); now their names are shown.
    assert reason_text(make_reason("work_model", work_model="remote"), "en") == (
        "work model 'Remote' is excluded"
    )
    offered = make_reason("contract_types", offered=["employee", "contractor"])
    assert reason_text(offered, "en") == (
        "all the contract types offered are excluded (Employee, Contractor)"
    )
    assert "Remoto" in reason_text(make_reason("work_model", work_model="remote"), "es")


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
@pytest.mark.parametrize("code", sorted(REASONS))
def test_every_reason_reads_as_a_sentence_in_every_language(code, language):
    values = {"term": "php", "count": 3, "max": 2, "notes": "N", "score": 1, "min_score": 2,
              "summary": "S", "work_model": "remote", "offered": ["employee"]}
    text = reason_text(make_reason(code, **values), language)
    assert text and "{" not in text and "reason." not in text


def test_the_ai_text_inside_a_reason_is_never_translated():
    stored = make_reason("low_score", score=40, min_score=60, summary="Demasiado senior.")
    for language in EVERY_LANGUAGE:
        assert "Demasiado senior." in reason_text(stored, language)


def test_russian_picks_the_plural_form_of_the_days():
    days = {n: reason_text(make_reason("too_old", count=n, max=0), "ru") for n in (1, 3, 5, 21)}
    assert "день" in days[1] and "дня" in days[3] and "дней" in days[5] and "день" in days[21]


# ----------------------------- the producers -----------------------------
def test_a_title_rejection_stores_a_marker():
    hit = SearchHit(url="https://x", title="PHP Developer", query="q")
    stored = rejection_reason(hit, [("title_stack", "php")])
    assert decode(stored) == ("title_stack", {"term": "php"})
    assert reason_text(stored, "en") == "excluded stack 'php' in title"


@pytest.mark.parametrize("posting, dealbreakers, code", [
    (job(required_stack=["PHP"]), Dealbreakers(stacks=["php"]), "required_stack"),
    (job(company="Acme Corp"), Dealbreakers(companies=["acme"]), "company"),
    (job(work_model=WorkModel.ONSITE), Dealbreakers(work_models=[WorkModel.ONSITE]), "work_model"),
    (job(contract_types=[ContractType.FREELANCE]),
     Dealbreakers(contract_types=[ContractType.FREELANCE]), "contract_types"),
])
def test_every_dealbreaker_stores_its_code(posting, dealbreakers, code):
    stored, flags = check_job(posting, dealbreakers, TODAY, max_age_days=30)
    assert decode(stored)[0] == code and flags == []


def test_the_log_shows_the_reason_in_english(tmp_path):
    setup_logging(log_dir=tmp_path)
    try:
        rejected = [SimpleNamespace(hit=SimpleNamespace(title="Old job"),
                                    reason=make_reason("too_old", count=19, max=7))]
        log_rejected(get_logger("demo"), rejected)
        for handler in logging.getLogger("jobagent").handlers:
            handler.flush()
        text = (tmp_path / "jobagent.log").read_text(encoding="utf-8")
        assert "rejected: Old job (posted 19 days ago (max 7))" in text
        assert MARKER not in text
    finally:
        reset_logging()


# ----------------------------- unverified flags --------------------------
def test_the_flags_are_codes():
    posting = JobPosting(url="https://x", is_job_posting=True)  # says nothing
    dealbreakers = Dealbreakers(
        work_models=[WorkModel.ONSITE], contract_types=[ContractType.FREELANCE]
    )
    reason, flags = check_job(posting, dealbreakers, TODAY, max_age_days=7)
    assert reason is None
    assert flags == ["work_model", "contract_type", "posted_date"] == UNVERIFIED_CODES


def test_the_english_names_of_the_flags_are_the_old_texts():
    # so an old job (English text) and a new one (code) read the same in English
    names = [translate_value("en", "unverified", code) for code in UNVERIFIED_CODES]
    assert names == ["work model not stated", "contract type not stated", "posting date not stated"]


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_an_old_english_flag_is_shown_as_it_is(language):
    old = "work model not stated"
    assert translate_value(language, "unverified", old) == old


# ----------------------------- the Jobs tab ------------------------------
def rejected_job(reason: str) -> StoredJob:
    return StoredJob(
        id="1", url="https://example.com/1", title="Senior Dev", first_seen="2026-11-30 10:00:00",
        last_seen="2026-11-30 10:00:00", status=JobStatus.REJECTED, score=None, reason=reason,
        job=None, details=None,
    )


@pytest.mark.parametrize("language", EVERY_LANGUAGE)
def test_the_why_column_shows_the_reason_in_the_language(language):
    stored = make_reason("company", term="Acme")
    table = jobs_view.to_dataframe([rejected_job(stored)], language)
    assert table[jobs_view.COL_WHY][0] == translate(language, "reason.company", term="Acme")
    assert MARKER not in table[jobs_view.COL_WHY][0]


def test_the_why_column_shows_an_old_reason_as_it_was_saved():
    table = jobs_view.to_dataframe([rejected_job("excluded company 'Acme'")], "es")
    assert table[jobs_view.COL_WHY][0] == "excluded company 'Acme'"


def test_the_search_looks_at_the_text_shown_not_at_the_marker():
    j = rejected_job(make_reason("too_old", count=19, max=7))
    statuses = [JobStatus.REJECTED]
    assert jobs_view.job_matches(j, statuses, 0, "publicada hace", language="es")
    assert jobs_view.job_matches(j, statuses, 0, "posted 19 days", language="en")
    assert not jobs_view.job_matches(j, statuses, 0, "too_old", language="en")  # the code
    assert not jobs_view.job_matches(j, statuses, 0, "posted 19 days", language="es")
