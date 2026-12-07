"""Why a job was rejected, stored without a language and shown in any language.

The pipeline writes the reason of a rejection into the database (jobs.reason). A sentence in
English would stay English forever, so the producers store a MARKER instead: "reason:" plus
compact JSON with a code and the values of the sentence, for example

    reason:{"code":"too_old","count":19,"max":7}

reason_text() turns it into the sentence of a language through the "reason.*" keys of the
locale files. Rules of the values:
  - a value called "count" picks the plural form ("posted 1 day ago" / "posted 19 days ago");
  - the values named in REASONS[code].value_groups are stored values (remote, contractor...)
    and are shown through their display names ("value.<group>.<value>"); a list is joined;
  - everything else (a dealbreaker term, the AI's summary or notes_reason) is shown as it is.

A text without the marker (rows saved before this module existed, the fit summary of a kept
job, anything unexpected) is returned unchanged: it is data, never an error.

The database structure does not change: jobs.reason is still a TEXT column.
"""

import json
from dataclasses import dataclass, field

from i18n import DEFAULT_LANGUAGE, translate, translate_plural, translate_value

MARKER = "reason:"


@dataclass(frozen=True)
class Reason:
    key: str  # the locale key of the sentence
    value_groups: dict[str, str] = field(default_factory=dict)  # value name -> "value.<group>"


# Every code a producer may store. The keys are written out (not built from the code) so that
# tests/test_locales.py finds them in this file.
REASONS = {
    # filter_by_title
    "title_keyword": Reason("reason.title_keyword"),  # term
    "title_stack": Reason("reason.title_stack"),  # term
    # extract_jobs
    "not_a_posting": Reason("reason.not_a_posting"),
    # filter_jobs
    "required_stack": Reason("reason.required_stack"),  # term
    "company": Reason("reason.company"),  # term
    "work_model": Reason("reason.work_model", {"work_model": "work_model"}),
    "contract_types": Reason("reason.contract_types", {"offered": "contract_type"}),
    "too_old": Reason("reason.too_old"),  # count (days), max
    # score_jobs
    "breaks_notes": Reason("reason.breaks_notes"),  # notes (written by the AI)
    "breaks_notes_unexplained": Reason("reason.breaks_notes_unexplained"),
    "low_score": Reason("reason.low_score"),  # score, min_score, summary (written by the AI)
}


def make_reason(code: str, **values) -> str:
    """The text to store for a rejection. `values` must be JSON types (str, int, list of str)."""
    if code not in REASONS:
        raise ValueError(f"unknown rejection reason: {code!r}")  # a bug in the producer
    data = {"code": code, **values}
    # ensure_ascii=False keeps a term like "Señor" readable in the database
    return MARKER + json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def decode(stored: str) -> tuple[str, dict] | None:
    """(code, values) of a stored marker, or None if `stored` is not one we can read."""
    if not stored.startswith(MARKER):
        return None
    try:
        data = json.loads(stored.removeprefix(MARKER))
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("code") not in REASONS:
        return None  # a code from a newer version, or broken text: shown as stored
    values = dict(data)
    return values.pop("code"), values


def _display(language: str, group: str, value) -> str:
    if isinstance(value, list):
        return ", ".join(translate_value(language, group, v) for v in value)
    return translate_value(language, group, value)


def reason_text(stored: str | None, language: str = DEFAULT_LANGUAGE) -> str | None:
    """The sentence of a stored reason in `language`. Text without the marker is returned as is."""
    if not stored:
        return stored
    decoded = decode(stored)
    if decoded is None:
        return stored
    code, values = decoded
    reason = REASONS[code]
    params = {
        name: _display(language, reason.value_groups[name], value)
        if name in reason.value_groups else value
        for name, value in values.items()
    }
    if isinstance(params.get("count"), int):
        return translate_plural(language, reason.key, **params)
    return translate(language, reason.key, **params)
