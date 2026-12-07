"""Ninth node: write the matches of this run to a markdown report, best score first.

The fixed texts are in the language of the settings (ui.language), from the "report.*" keys.
A report is written once: changing the language later does not change the old reports.

It runs BEFORE save_jobs on purpose: if writing the report fails, nothing is saved, so
the same jobs show up again in the next run instead of being lost.
"""

from datetime import datetime
from pathlib import Path

from i18n import DEFAULT_LANGUAGE, translate, translate_value
from logs import get_logger
from schemas.score import ScoredJob
from state import State

log = get_logger(__name__)
REPORTS_DIR = Path(__file__).parent / "data" / "reports"
# The aspects of a score, in the order of the "Scores" line (also the names of the weights).
ASPECT_NAMES = ["role", "stack", "experience", "logistics", "salary"]


def md_escape(text: str) -> str:
    """Keep titles from breaking markdown links and tables."""
    return text.replace("[", "\\[").replace("]", "\\]").replace("|", "\\|").replace("\n", " ")


def render_job(rank: int, scored: ScoredJob, language: str = DEFAULT_LANGUAGE) -> str:
    job, d = scored.job, scored.details

    def tr(key: str, **params) -> str:
        return translate(language, key, **params)

    title = md_escape(job.title or tr("report.no_title"))
    company = f" - {md_escape(job.company)}" if job.company else ""

    # Fixed options (remote, employee...) are shown by their display names; the rest is the
    # posting's own text.
    contracts = [translate_value(language, "contract_type", c) for c in job.contract_types]
    facts = [
        translate_value(language, "work_model", job.work_model) if job.work_model else None,
        ", ".join(contracts) or None,
        translate_value(language, "seniority", job.seniority) if job.seniority else None,
        job.location,
    ]
    lines = [
        f"## {rank}. [{scored.total_score}] {title}{company}",
        "",
        f"[{tr('report.open_posting')}]({job.url})",
        "",
    ]
    if any(facts):
        lines.append("- " + " · ".join(f for f in facts if f))
    if job.salary_text:
        lines.append("- " + tr("report.salary", value=md_escape(job.salary_text)))
    if job.required_stack:
        lines.append("- " + tr("report.required_stack", value=", ".join(job.required_stack)))
    if job.nice_to_have_stack:
        lines.append("- " + tr("report.nice_to_have", value=", ".join(job.nice_to_have_stack)))
    lines.append("- " + tr("report.why", value=md_escape(d.summary)))  # written by the AI
    scores = " · ".join(
        f"{translate_value(language, 'aspect', name)} "
        f"{getattr(d, name).score if getattr(d, name).score is not None else '-'}"
        for name in ASPECT_NAMES
    )
    lines.append("- " + tr("report.scores", value=scores))
    if job.unverified:
        # codes since stage 4c; older jobs hold English text, shown as it is
        items = ", ".join(translate_value(language, "unverified", f) for f in job.unverified)
        lines.append("- " + tr("report.unverified", items=items))
    return "\n".join(lines)


def render_report(state: State, generated_at: datetime) -> str:
    """The report, in the language of the settings (ui.language: the one the UI showed)."""
    language = state["settings"].ui.language
    scored = state["scored_jobs"]
    new = len(state["unique_hits"])
    rejected = len(state["rejected"])
    retry = new - len(scored) - rejected  # failed or over the cap: will come back next run

    counts = {
        "results": len(state["hits"]), "new": new, "rejected": rejected,
        "min_score": state["settings"].score.min_score, "matches": len(scored),
    }
    if retry > 0:
        summary = translate(language, "report.summary_with_retry", retry=retry, **counts)
    else:
        summary = translate(language, "report.summary", **counts)

    # The date keeps its format (YYYY-MM-DD) in every language.
    title = translate(language, "report.title", date=f"{generated_at:%Y-%m-%d}")
    parts = [f"# {title}", "", summary, ""]
    if scored:
        jobs = [render_job(i, s, language) for i, s in enumerate(scored, start=1)]
        parts.append("\n\n".join(jobs))
    else:
        parts.append(translate(language, "report.no_matches"))
    return "\n".join(parts) + "\n"


def write_report(state: State) -> dict:
    now = datetime.now()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORTS_DIR / f"report_{now:%Y-%m-%d_%H%M%S}.md"
    path.write_text(render_report(state, now), encoding="utf-8")
    log.info("%d matches written to %s", len(state["scored_jobs"]), path)
    return {"report_path": str(path)}
