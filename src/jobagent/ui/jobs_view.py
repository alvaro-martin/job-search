"""Jobs tab: browse everything in the database, follow your applications, see the details of a
job, read past reports and see the history of the runs.

Texts come from i18n (keys like "jobs.filter.application"). What the code works with is never
a translated text: the tables use the internal column names below, the filters compare the
values stored in the database (new, pending...), and widget keys do not depend on the language.
A translation is only what is shown: column headers (column_config) and the names of values
(i18n.translate_value). The one place where text comes back from the screen is the Application
column of the table (a dropdown cell holds the label of the chosen status); it is turned back
into a status with the labels of the language that built the table (changed_applications).
The reason of a rejection is stored without a language (reasons.py) and shown with reason_text().
"""

from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

import write_report
from i18n import (
    DEFAULT_LANGUAGE, current_language, t, tn, translate, translate_value, value_label,
)
from reasons import reason_text
from job_store import ApplicationStatus, JobStatus, JobStore, StoredJob
from run_history import RunHistory, RunRecord
from schemas.score import JobScore
from text_match import normalize_text

# Internal names of the columns of the jobs table. The headers shown are JOB_COLUMN_KEYS.
COL_SCORE = "score"
COL_APPLICATION = "application"
COL_STATUS = "status"
COL_TITLE = "title"
COL_COMPANY = "company"
COL_WORK_MODEL = "work_model"
COL_WHY = "why"
COL_FIRST_SEEN = "first_seen"
COL_LINK = "link"
COL_ASPECT = "aspect"  # the table of the score per aspect

JOB_COLUMN_KEYS = {
    COL_SCORE: "jobs.column.score",
    COL_APPLICATION: "jobs.column.application",
    COL_STATUS: "jobs.column.status",
    COL_TITLE: "jobs.column.title",
    COL_COMPANY: "jobs.column.company",
    COL_WORK_MODEL: "jobs.column.work_model",
    COL_WHY: "jobs.column.why",
    COL_FIRST_SEEN: "jobs.column.first_seen",
    COL_LINK: "jobs.column.link",
    COL_ASPECT: "jobs.column.aspect",
}

# Internal names of the columns of the history table, and the header key of each.
HISTORY_COLUMN_KEYS = {
    "started": "jobs.history.column.started",
    "duration": "jobs.history.column.duration",
    "status": "jobs.history.column.status",
    "trigger": "jobs.history.column.trigger",
    "results": "jobs.history.column.results",
    "new": "jobs.history.column.new",
    "rejected": "jobs.history.column.rejected",
    "matches": "jobs.history.column.matches",
    "retry": "jobs.history.column.retry",
    "report": "jobs.history.column.report",
    "error": "jobs.history.column.error",
}
HISTORY_COUNTERS = ["results", "new", "rejected", "matches", "retry"]

# The five aspects of a score, in the order of the details table. The names are internal (they
# are also the names of the score weights); i18n shows them as "value.aspect.<name>".
ASPECT_NAMES = ["role", "stack", "experience", "logistics", "salary"]


# ----------------------------- helpers (no Streamlit) ------------------
# The helpers that show text take the language as an argument, so they can be tested without
# a Streamlit session. The screens below pass current_language().
def application_labels(language: str) -> dict[ApplicationStatus, str]:
    """What the Application column shows for each status. The database keeps the status."""
    return {s: translate_value(language, "application_status", s) for s in ApplicationStatus}


def safe_link(url: str) -> str | None:
    """Only http(s) links are shown as clickable."""
    return url if url.lower().startswith(("http://", "https://")) else None


def job_matches(
    job: StoredJob,
    statuses: list[str],
    min_score: int,
    query: str,
    applications: list[ApplicationStatus] | None = None,
    language: str = DEFAULT_LANGUAGE,
) -> bool:
    """Whether a job passes the filters. The search looks at the reason as it is shown in
    `language` (the same text as the Why column), not at what the database stores."""
    if job.status not in statuses:
        return False
    if applications is not None and job.application_status not in applications:
        return False
    if min_score > 0 and (job.score is None or job.score < min_score):
        return False  # jobs rejected before scoring have no score
    if query.strip():
        parts = [job.title, reason_text(job.reason, language) or ""]
        if job.job:
            parts += [job.job.company or "", job.job.location or "", *job.job.required_stack]
        if normalize_text(query.strip()) not in normalize_text(" ".join(parts)):
            return False
    return True


def table_key(
    statuses: list[str],
    applications: list[ApplicationStatus],
    min_score: int,
    query: str,
    shown: list[StoredJob],
) -> str:
    """Widget key of the jobs table.

    It changes with the filters AND with the saved applications, so the edits the table
    remembers never point at the wrong row after a save. It is built only from internal values
    (statuses, enums, ids): no label goes in, so changing the language does not change it.
    """
    state = tuple((j.id, j.application_status) for j in shown)
    return f"jobs_table_{abs(hash((tuple(statuses), tuple(applications), min_score, query, state)))}"


def to_dataframe(jobs: list[StoredJob], language: str) -> pd.DataFrame:
    """The rows of the table. The columns have internal names; the headers are added on screen.

    The Application cells hold the label of the status in `language`, because a dropdown cell
    can only hold text. Everything else in the table is read-only.
    """
    labels = application_labels(language)
    return pd.DataFrame(
        [
            {
                COL_SCORE: j.score,
                COL_APPLICATION: labels[j.application_status],
                COL_STATUS: translate_value(language, "job_status", j.status),
                COL_TITLE: j.title,
                COL_COMPANY: j.job.company if j.job else None,
                COL_WORK_MODEL: (
                    translate_value(language, "work_model", j.job.work_model)
                    if j.job and j.job.work_model
                    else None
                ),
                COL_WHY: reason_text(j.reason, language),
                COL_FIRST_SEEN: j.first_seen,
                COL_LINK: safe_link(j.url),
            }
            for j in jobs
        ]
    ).astype({COL_SCORE: "float64"})


def changed_applications(
    jobs: list[StoredJob], edited: pd.DataFrame, language: str
) -> dict[str, ApplicationStatus]:
    """Which jobs got a different Application in the edited table: {job id: new status}.

    `jobs` are the rows that were shown, in the same order as the table. The edited table keeps
    the row numbers of the original one, so this still works if you sort by a column.
    `language` is the one the table was built with: its labels are turned back into statuses.
    A cell that is not a label of that language is ignored, never saved.
    """
    status_of = {label: status for status, label in application_labels(language).items()}
    changes = {}
    for position, label in edited[COL_APPLICATION].items():
        status = status_of.get(label)
        if status is not None and status != jobs[position].application_status:
            changes[jobs[position].id] = status
    return changes


def duration_text(started: str, finished: str | None) -> str:
    """'1m 05s' or '42s'; '-' if the run has no end time (still running, or it died)."""
    if not finished:
        return "-"
    seconds = int((datetime.fromisoformat(finished) - datetime.fromisoformat(started)).total_seconds())
    minutes, seconds = divmod(max(seconds, 0), 60)
    return f"{minutes}m {seconds:02d}s" if minutes else f"{seconds}s"


def history_dataframe(runs: list[RunRecord], language: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "started": r.started_at,
                "duration": duration_text(r.started_at, r.finished_at),
                "status": translate_value(language, "run_status", r.status),
                "trigger": translate_value(language, "run_trigger", r.triggered_by),
                "results": r.search_results,
                "new": r.new_jobs,
                "rejected": r.rejected,
                "matches": r.matches,
                "retry": r.to_retry,
                "report": Path(r.report_path).name if r.report_path else None,
                "error": r.error.splitlines()[0] if r.error else None,  # kept as written (English)
            }
            for r in runs
        ]
    ).astype({name: "float64" for name in HISTORY_COUNTERS})


def aspects_table(details: JobScore, language: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                COL_ASPECT: translate_value(language, "aspect", name),
                COL_SCORE: getattr(details, name).score,
                COL_WHY: getattr(details, name).reason,  # written by the AI: kept as it is
            }
            for name in ASPECT_NAMES
        ]
    ).astype({COL_SCORE: "float64"})


# ----------------------------- column headers --------------------------
def job_column_config(language: str) -> dict:
    """Headers and cell types of the jobs table, by internal column name."""
    header = {name: translate(language, key) for name, key in JOB_COLUMN_KEYS.items()}
    return {
        COL_SCORE: st.column_config.ProgressColumn(
            header[COL_SCORE], min_value=0, max_value=100, format="%d"
        ),
        COL_APPLICATION: st.column_config.SelectboxColumn(
            header[COL_APPLICATION],
            options=list(application_labels(language).values()),
            required=True,
            help=translate(language, "jobs.application.help"),
        ),
        COL_STATUS: st.column_config.TextColumn(header[COL_STATUS]),
        COL_TITLE: st.column_config.TextColumn(header[COL_TITLE]),
        COL_COMPANY: st.column_config.TextColumn(header[COL_COMPANY]),
        COL_WORK_MODEL: st.column_config.TextColumn(header[COL_WORK_MODEL]),
        COL_WHY: st.column_config.TextColumn(header[COL_WHY]),
        COL_FIRST_SEEN: st.column_config.TextColumn(header[COL_FIRST_SEEN]),
        COL_LINK: st.column_config.LinkColumn(
            header[COL_LINK], display_text=translate(language, "jobs.link.open")
        ),
    }


def aspects_column_config(language: str) -> dict:
    return {
        COL_ASPECT: st.column_config.TextColumn(translate(language, JOB_COLUMN_KEYS[COL_ASPECT])),
        COL_SCORE: st.column_config.NumberColumn(
            translate(language, JOB_COLUMN_KEYS[COL_SCORE]), format="%d"
        ),
        COL_WHY: st.column_config.TextColumn(translate(language, JOB_COLUMN_KEYS[COL_WHY])),
    }


def history_column_config(language: str) -> dict:
    config = {}
    for name, key in HISTORY_COLUMN_KEYS.items():
        header = translate(language, key)
        if name in HISTORY_COUNTERS:
            config[name] = st.column_config.NumberColumn(header, format="%d")
        else:
            config[name] = st.column_config.TextColumn(header)
    return config


# ----------------------------- details ---------------------------------
def show_details(j: StoredJob, language: str) -> None:
    st.markdown(f"### {j.title}")
    link = safe_link(j.url)
    if link:
        st.link_button(t("jobs.details.open_posting"), link)
    score = "-" if j.score is None else j.score
    st.write(
        t(
            "jobs.details.summary_line",
            application=application_labels(language)[j.application_status],
            status=translate_value(language, "job_status", j.status),
            score=score,
            first_seen=j.first_seen,
        )
    )
    if j.reason:
        rejected = j.status == JobStatus.REJECTED
        why = "jobs.details.why_rejected" if rejected else "jobs.details.why_fits"
        # A rejection is decoded into a sentence of the language; the fit summary of a kept job
        # (written by the AI) has no marker and is shown as it is.
        st.write(t("common.label_value", label=t(why), value=reason_text(j.reason, language)))

    if j.details:
        st.caption(t("jobs.details.aspects_caption"))
        st.dataframe(
            aspects_table(j.details, language), hide_index=True,
            column_config=aspects_column_config(language),
        )
    if not j.job:
        st.caption(t("jobs.details.no_page"))
        return

    job = j.job

    def option_name(group: str, value) -> str | None:
        return translate_value(language, group, value) if value else None

    contract = ", ".join(option_name("contract_type", c) for c in job.contract_types)
    # (key of the label, value). The facts about the job come from the posting and stay as
    # extracted; only the values that are fixed options (work model...) get a display name.
    facts = [
        ("jobs.fact.company", job.company),
        ("jobs.fact.location", job.location),
        ("jobs.fact.work_model", option_name("work_model", job.work_model)),
        ("jobs.fact.contract", contract or None),
        ("jobs.fact.seniority", option_name("seniority", job.seniority)),
        ("jobs.fact.years", job.min_years_experience),
        ("jobs.fact.salary", job.salary_text),
        ("jobs.fact.posted", str(job.posted_date) if job.posted_date else None),
        ("jobs.fact.languages", ", ".join(job.languages_required) or None),
        ("jobs.fact.required_stack", ", ".join(job.required_stack) or None),
        ("jobs.fact.nice_to_have", ", ".join(job.nice_to_have_stack) or None),
    ]
    for key, value in facts:
        if value is not None:
            st.write(t("common.label_value", label=t(key), value=value))
    if job.summary:
        st.write(t("common.label_value", label=t("jobs.fact.summary"), value=job.summary))
    if job.unverified:
        # codes since stage 4c; older jobs hold English text, shown as it is
        items = ", ".join(translate_value(language, "unverified", f) for f in job.unverified)
        st.warning(t("jobs.details.unverified", items=items))
    with st.expander(t("jobs.details.json")):
        st.json(job.model_dump(mode="json"))


# ----------------------------- screens ---------------------------------
def render_jobs() -> None:
    language = current_language()
    with JobStore() as store:
        jobs = store.all_jobs()
    if not jobs:
        st.info(t("jobs.empty"))
        return

    # The options of the filters are the internal values; format_func only changes what is shown,
    # so the selection kept in session_state is the same in every language.
    # The format_func callbacks use `language`, taken once here, and not t() or value_label():
    # Streamlit (and AppTest) can call them outside the script run, where the session language
    # is not readable, and the labels would not match the options drawn.
    present = sorted({j.status for j in jobs})
    c1, c2, c3, c4 = st.columns([2, 2, 1, 2])
    statuses = c1.multiselect(
        t("jobs.filter.status"), present,
        default=[s for s in present if s != JobStatus.REJECTED] or present,
        key="jobs_status", format_func=lambda s: translate_value(language, "job_status", s),
    )
    applications = c2.multiselect(
        t("jobs.filter.application"), list(ApplicationStatus), default=list(ApplicationStatus),
        key="jobs_application",
        format_func=lambda s: translate_value(language, "application_status", s),
    )
    min_score = c3.slider(t("jobs.filter.min_score"), 0, 100, 0, key="jobs_min_score")
    query = c4.text_input(t("jobs.filter.search"), key="jobs_query")

    shown = [
        j for j in jobs if job_matches(j, statuses, min_score, query, applications, language)
    ]
    st.caption(tn("jobs.count", len(jobs), shown=len(shown), total=len(jobs)))
    if not shown:
        st.info(t("jobs.no_match"))
        return

    table = to_dataframe(shown, language)
    edited = st.data_editor(
        table, hide_index=True, key=table_key(statuses, applications, min_score, query, shown),
        disabled=[column for column in table.columns if column != COL_APPLICATION],
        column_config=job_column_config(language),
    )
    changes = changed_applications(shown, edited, language)
    if changes:
        with JobStore() as store:
            for stored_id, status in changes.items():
                store.set_application_status(stored_id, status)
        st.rerun()

    by_id = {j.id: j for j in shown}
    chosen = st.selectbox(
        t("jobs.details.select"), list(by_id), index=None, key="jobs_details",
        placeholder=t("jobs.details.placeholder"),
        format_func=lambda job_id: translate(
            language, "jobs.details.option", title=by_id[job_id].title,
            application=application_labels(language)[by_id[job_id].application_status],
        ),
    )
    if chosen:
        st.divider()
        show_details(by_id[chosen], language)


def render_reports() -> None:
    folder = write_report.REPORTS_DIR
    files = sorted(folder.glob("report_*.md"), reverse=True) if folder.exists() else []
    if not files:
        st.info(t("jobs.reports.empty"))
        return
    chosen = st.selectbox(
        t("jobs.reports.select"), files, key="report_choice",
        format_func=lambda p: p.stem.removeprefix("report_").replace("_", " "),
    )
    # A report is shown as it was written, in the language of the run that wrote it.
    text = chosen.read_text(encoding="utf-8")
    st.download_button(
        t("jobs.reports.download"), data=text, file_name=chosen.name, mime="text/markdown"
    )
    with st.container(border=True):
        st.markdown(text)


def show_run_details(run: RunRecord) -> None:
    st.write(
        t(
            "jobs.history.run_line", id=run.id, status=value_label("run_status", run.status),
            started=run.started_at, trigger=value_label("run_trigger", run.triggered_by),
        )
    )
    if run.error:
        st.error(run.error)  # the error of the run is shown as it was logged (English)
    if run.report_path:
        path = Path(run.report_path)
        if path.exists():
            with st.container(border=True):
                st.markdown(path.read_text(encoding="utf-8"))
        else:
            st.caption(t("jobs.history.report_missing", name=path.name))


def render_history() -> None:
    language = current_language()
    with RunHistory() as history:
        runs = history.recent_runs()
    if not runs:
        st.info(t("jobs.history.empty"))
        return
    st.caption(tn("jobs.history.count", len(runs)))
    event = st.dataframe(
        history_dataframe(runs, language), hide_index=True, key="history_table",
        on_select="rerun", selection_mode="single-row",
        column_config=history_column_config(language),
    )
    rows = event.selection.rows
    if rows and rows[0] < len(runs):
        st.divider()
        show_run_details(runs[rows[0]])


def render() -> None:
    jobs_tab, reports_tab, history_tab = st.tabs(
        [t("jobs.tab.jobs"), t("jobs.tab.reports"), t("jobs.tab.history")]
    )
    with jobs_tab:
        render_jobs()
    with reports_tab:
        render_reports()
    with history_tab:
        render_history()
