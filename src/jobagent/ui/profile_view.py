"""Profile screen: upload a CV, add notes, let the AI draft a profile, review it, save it.

The profile can be edited in two ways, with the same validation and the same Save: a form,
or the raw JSON. The saved file (data/profile.json) is what the whole pipeline runs on.

Texts come from i18n (keys "profile.*"). What the code works with is never a translated text:
  - The tables use the internal names of the profile fields ("name", "level", "role"...), which
    are also the names in the JSON; the headers come from column_config.
  - The options of the dropdowns (seniority, work model, language level...) are the values
    stored in the profile file; only their display names are translated (format_func, which
    uses the language taken when the form is drawn). The Level cell of the languages table is
    the one place where text comes back from the screen: it holds the display name, and
    language_rows turns it back into the stored value (in any language, so a table edited
    before a language change still saves correctly).
  - Widget keys are fixed names plus a version number, never a text.
  - Messages kept for the next draw are a key and values (flash.py). What the AI wrote and what
    you wrote are shown as they came. The errors of the parser, of the settings and of pydantic
    are kept language-free (the exception, or pydantic's error dicts) and written in the
    language of the screen by user_errors.py; an error we have no text for stays in English.
"""

import io
import json
import re

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from flash import set_flash, show_flash
from i18n import current_language, translate, translate_value, value_from_label
from paths import PROFILE_PATH
from profile_parser import ProfileInputError, extract_pdf_text, parse_profile
from schemas.schemas import ContractType, LanguageLevel, Seniority, WorkModel
from schemas.user_profile import ProfileDraft, UserProfile
from settings import ConfigError, load_settings
from user_errors import error_text, validation_line, validation_lines

SENIORITY = [s.value for s in Seniority]
WORK_MODELS = [w.value for w in WorkModel]
CONTRACT_TYPES = [c.value for c in ContractType]
LANGUAGE_LEVELS = [level.value for level in LanguageLevel]
SALARY_PERIODS = ["month", "year"]

# Internal names of the columns of the two tables (the names of the fields in the profile),
# and the key of the header shown for each.
LANGUAGE_COLUMN_KEYS = {
    "name": "profile.languages.column.name",
    "level": "profile.languages.column.level",
}
EXPERIENCE_COLUMN_KEYS = {
    "role": "profile.experience.column.role",
    "company": "profile.experience.column.company",
    "years": "profile.experience.column.years",
    "description": "profile.experience.column.description",
}


# ----------------------------- helpers (no Streamlit) ------------------
def parse_list(text: str) -> list[str]:
    """'Python, SQL\\nDocker' -> ['Python', 'SQL', 'Docker']"""
    return [item.strip() for item in re.split(r"[,\n]", text or "") if item.strip()]


def join_list(items: list[str]) -> str:
    return ", ".join(items)


def _is_blank(value) -> bool:
    return value is None or (isinstance(value, float) and value != value) or (
        isinstance(value, str) and not value.strip()
    )


def rows_from_editor(df: pd.DataFrame, key_field: str) -> list[dict]:
    """Table rows -> list of dicts. Ignores empty cells and rows without `key_field`."""
    rows = []
    for record in df.to_dict("records"):
        clean = {}
        for key, value in record.items():
            if _is_blank(value):
                continue
            clean[key] = value.item() if hasattr(value, "item") else value  # numpy -> python
        if key_field in clean:
            rows.append(clean)
    return rows


def language_rows(df: pd.DataFrame, language: str) -> list[dict]:
    """The rows of the languages table, with the Level as the stored value ("advanced").

    The cell holds the display name of the level. It is turned back into the value with the
    names of `language` first and of every other language after it. A cell that is not the name
    of any level is left as it is, and the validation of the profile reports it.
    """
    rows = rows_from_editor(df, "name")
    for row in rows:
        if "level" in row:
            value = value_from_label("language_level", row["level"], language)
            if value is not None:
                row["level"] = value
    return rows


def salary_problem(sal_min, sal_max, currency: str) -> str | None:
    """"currency_missing" if a salary amount is given without its currency, else None.

    There is no default currency: you write it. The hint in the box is only a suggestion.
    """
    has_amount = sal_min is not None or sal_max is not None
    return "currency_missing" if has_amount and not (currency or "").strip() else None


def format_errors(error: ValidationError, language: str) -> list[str]:
    """The problems of a profile, one line each, in `language` (user_errors.validation_line)."""
    return validation_lines(error.errors(), language)


# A problem of the profile text, as (the key of its text or None, its values). Without a key
# it is one error of pydantic, kept as its dict under "error" and written when it is shown
# (or, for a problem made elsewhere, a line of text under "text", shown as it is).
Problem = tuple[str | None, dict]


def problem_text(language: str, key: str | None, values: dict) -> str:
    if key:
        return translate(language, key, **values)
    if "error" in values:
        return validation_line(values["error"], language)
    return values["text"]


def bullets(lines: list[str]) -> str:
    """Lines as a markdown list. The '- ' is markup, not text."""
    return "\n".join(f"- {line}" for line in lines)


class ProfileJsonError(ValueError):
    """The JSON text can't be saved as a profile.

    `problems` lists what is wrong in a language-free way, for the UI to show in its language.
    `messages` has the same, one readable line each in English, for tests and logs.
    """

    def __init__(self, problems: list[Problem]):
        self.problems = problems
        self.messages = [problem_text("en", key, values) for key, values in problems]
        super().__init__("\n".join(self.messages))


def draft_to_json(draft: ProfileDraft) -> str:
    """The text shown in the JSON editor. Same layout as the saved file."""
    return draft.model_dump_json(indent=2)


def profile_from_json(text: str) -> UserProfile:
    """Turn the text of the JSON editor into a profile the pipeline can run on.

    Raises ProfileJsonError, with problems written for the UI, if the text is not valid JSON
    or is not a valid profile (a typo in a field name, a wrong option, no target role...).
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ProfileJsonError(
            [("profile.json.invalid", {"reason": e.msg, "line": e.lineno, "column": e.colno})]
        ) from e
    if not isinstance(data, dict):
        raise ProfileJsonError([("profile.json.not_object", {})])
    try:
        return UserProfile.model_validate(data)
    except ValidationError as e:
        raise ProfileJsonError([(None, {"error": error}) for error in e.errors()]) from e


def load_saved_draft() -> tuple[ProfileDraft, Exception | None]:
    """The saved profile as an editable draft (or an empty one), plus why it could not be read.

    The reason is the exception as raised, not a text: the screen writes it in its language
    (user_errors.error_text) inside a translated sentence.
    """
    if not PROFILE_PATH.exists():
        return ProfileDraft(), None
    try:
        user = UserProfile.load(PROFILE_PATH)
    except (ValueError, OSError) as e:
        return ProfileDraft(), e
    return ProfileDraft.model_validate(user.model_dump(mode="json")), None


def df_languages(draft: ProfileDraft, language: str) -> pd.DataFrame:
    """The languages table. The Level cell shows the name of the level in `language`."""
    rows = [lang.model_dump(mode="json") for lang in draft.profile.languages]
    for row in rows:
        row["level"] = translate_value(language, "language_level", row["level"])
    return pd.DataFrame(rows, columns=["name", "level"])


def df_experience(draft: ProfileDraft) -> pd.DataFrame:
    rows = [exp.model_dump(mode="json") for exp in draft.profile.experience]
    df = pd.DataFrame(rows, columns=["role", "company", "years", "description"])
    return df.astype({"years": "float64"})


def language_level_names(language: str) -> list[str]:
    """What the Level dropdown of the languages table offers, in the order of the levels."""
    return [translate_value(language, "language_level", level) for level in LANGUAGE_LEVELS]


def languages_column_config(language: str) -> dict:
    return {
        "name": st.column_config.TextColumn(translate(language, LANGUAGE_COLUMN_KEYS["name"])),
        "level": st.column_config.SelectboxColumn(
            translate(language, LANGUAGE_COLUMN_KEYS["level"]),
            options=language_level_names(language),
        ),
    }


def experience_column_config(language: str) -> dict:
    header = {name: translate(language, key) for name, key in EXPERIENCE_COLUMN_KEYS.items()}
    return {
        "role": st.column_config.TextColumn(header["role"]),
        "company": st.column_config.TextColumn(header["company"]),
        "years": st.column_config.NumberColumn(header["years"], min_value=0, max_value=60),
        "description": st.column_config.TextColumn(header["description"]),
    }


# ----------------------------- screen ----------------------------------
def init_state() -> None:
    if "draft" not in st.session_state:
        draft, error = load_saved_draft()
        st.session_state.draft = draft
        st.session_state.load_error = error  # why it could not be read: the exception, not a text
        # Widget keys include this number. Bumping it recreates every widget with new values.
        st.session_state.version = 0
        # Same idea for the JSON editor: bumping it rewrites the text box from the draft.
        st.session_state.json_version = 0


def analyze(uploaded, notes: str, language: str) -> None:
    try:
        model = load_settings().models.parse
        cv_text = extract_pdf_text(io.BytesIO(uploaded.getvalue())) if uploaded else ""
        with st.spinner(translate(language, "profile.analyze_spinner")):
            # the prompt of the interface's language: the AI answers in it
            draft = parse_profile(cv_text=cv_text, notes=notes, model=model, language=language)
    except (ConfigError, ProfileInputError) as e:
        st.error(error_text(e, language))  # a message of the parser or the settings
        return
    except Exception as e:  # missing API key, network error, model error...
        st.error(translate(language, "profile.analyze_failed", reason=str(e)))
        return
    st.session_state.draft = draft
    st.session_state.version += 1
    st.session_state.json_version += 1
    st.success(translate(language, "profile.analyze_done"))


def edit_form(language: str) -> None:
    def tr(key: str, **params) -> str:
        return translate(language, key, **params)

    def names(group: str):
        """format_func of a dropdown: the display name of each stored value in `language`."""
        return lambda value: translate_value(language, group, value)

    draft: ProfileDraft = st.session_state.draft
    v = st.session_state.version
    key = lambda name: f"{name}_{v}"  # noqa: E731
    p, pref, d = draft.profile, draft.preferences, draft.dealbreakers
    sal = pref.salary

    with st.form("profile_form"):
        st.markdown(f"#### {tr('profile.form.about')}")
        summary = st.text_area(tr("profile.form.summary"), value=p.summary or "", key=key("summary"))
        years = st.number_input(
            tr("profile.form.years"), min_value=0.0, max_value=60.0, step=0.5,
            value=p.years_experience, key=key("years"),
        )
        skills = st.text_input(
            tr("profile.form.skills"), value=join_list(p.skills), key=key("skills")
        )
        st.caption(tr("profile.form.languages"))
        languages_df = st.data_editor(
            df_languages(draft, language), num_rows="dynamic", hide_index=True,
            key=key("languages"), column_config=languages_column_config(language),
        )
        st.caption(tr("profile.form.experience"))
        experience_df = st.data_editor(
            df_experience(draft), num_rows="dynamic", hide_index=True, key=key("experience"),
            column_config=experience_column_config(language),
        )

        st.markdown(f"#### {tr('profile.form.want')}")
        target_roles = st.text_input(
            tr("profile.form.target_roles"), value=join_list(pref.target_roles),
            key=key("target_roles"),
        )
        seniority = st.multiselect(
            tr("profile.form.seniority"), SENIORITY, default=[s.value for s in pref.seniority],
            key=key("seniority"), format_func=names("seniority"),
        )
        work_models = st.multiselect(
            tr("profile.form.work_model"), WORK_MODELS, default=[w.value for w in pref.work_models],
            key=key("work_models"), format_func=names("work_model"),
        )
        contract_types = st.multiselect(
            tr("profile.form.contract_type"), CONTRACT_TYPES,
            default=[c.value for c in pref.contract_types], key=key("contract_types"),
            format_func=names("contract_type"),
        )
        locations = st.text_input(
            tr("profile.form.locations"), value=join_list(pref.locations), key=key("locations")
        )
        c1, c2, c3, c4 = st.columns(4)
        sal_min = c1.number_input(
            tr("profile.form.salary_min"), min_value=0, step=500,
            value=sal.min if sal else None, key=key("sal_min"),
        )
        sal_max = c2.number_input(
            tr("profile.form.salary_max"), min_value=0, step=500,
            value=sal.max if sal else None, key=key("sal_max"),
        )
        currency = c3.text_input(
            tr("profile.form.currency"), value=sal.currency if sal else "", max_chars=3,
            key=key("currency"), placeholder=tr("profile.form.currency_hint"),
        )
        period = c4.selectbox(
            tr("profile.form.period"), SALARY_PERIODS,
            index=0 if not sal or sal.period == "month" else 1, key=key("period"),
            format_func=names("salary_period"),
        )
        keywords = st.text_input(
            tr("profile.form.keywords"), value=join_list(pref.keywords), key=key("keywords")
        )
        description = st.text_area(
            tr("profile.form.description"), value=pref.description or "", key=key("description")
        )

        st.markdown(f"#### {tr('profile.form.dont')}")
        stacks = st.text_input(
            tr("profile.form.stacks"), value=join_list(d.stacks), key=key("stacks")
        )
        title_keywords = st.text_input(
            tr("profile.form.title_keywords"), value=join_list(d.title_keywords),
            key=key("title_keywords"), help=tr("profile.form.title_keywords_help"),
        )
        companies = st.text_input(
            tr("profile.form.companies"), value=join_list(d.companies), key=key("companies")
        )
        d_work_models = st.multiselect(
            tr("profile.form.d_work_models"), WORK_MODELS, default=[w.value for w in d.work_models],
            key=key("d_work_models"), format_func=names("work_model"),
        )
        d_contracts = st.multiselect(
            tr("profile.form.d_contracts"), CONTRACT_TYPES,
            default=[c.value for c in d.contract_types], key=key("d_contracts"),
            format_func=names("contract_type"),
        )
        notes = st.text_area(tr("profile.form.d_notes"), value=d.notes or "", key=key("d_notes"))

        saved = st.form_submit_button(tr("profile.save"), type="primary")

    if not saved:
        return

    if salary_problem(sal_min, sal_max, currency):
        st.error(tr("profile.form.currency_missing", example=tr("profile.form.currency_hint")))
        return

    salary = None
    if sal_min is not None or sal_max is not None:
        salary = {
            "min": sal_min, "max": sal_max, "currency": currency.strip().upper(), "period": period,
        }

    data = {
        "profile": {
            "summary": summary.strip() or None,
            "years_experience": years,
            "skills": parse_list(skills),
            "languages": language_rows(languages_df, language),
            "experience": rows_from_editor(experience_df, "role"),
        },
        "preferences": {
            "target_roles": parse_list(target_roles),
            "seniority": seniority,
            "work_models": work_models,
            "contract_types": contract_types,
            "locations": parse_list(locations),
            "salary": salary,
            "keywords": parse_list(keywords),
            "description": description.strip() or None,
        },
        "dealbreakers": {
            "stacks": parse_list(stacks),
            "title_keywords": parse_list(title_keywords),
            "companies": parse_list(companies),
            "work_models": d_work_models,
            "contract_types": d_contracts,
            "notes": notes.strip() or None,
        },
    }
    try:
        user = ProfileDraft.model_validate(data).to_user_profile()
    except ValidationError as e:
        st.error(tr("profile.form.cannot_save", problems=bullets(format_errors(e, language))))
        return
    user.save(PROFILE_PATH)
    st.session_state.draft = ProfileDraft.model_validate(user.model_dump(mode="json"))
    # the JSON tab (drawn after this form) shows what was saved
    st.session_state.json_version += 1
    st.success(tr("profile.form.saved", path=str(PROFILE_PATH)))


# ----------------------------- JSON editor -----------------------------
def json_key() -> str:
    return f"profile_json_{st.session_state.json_version}"


# The buttons run BEFORE the page is redrawn, which is the only moment a widget's value can be
# replaced from code. The result is shown by json_editor: a "flash" message (flash.py), or, for
# the list of problems of the text, the problems themselves (keys and values, translated when
# drawn) under "json_problems".
def save_json_clicked() -> None:
    try:
        user = profile_from_json(st.session_state[json_key()])
        user.save(PROFILE_PATH)
    except ProfileJsonError as e:
        st.session_state.json_problems = e.problems
        return  # the text box keeps what was typed, so nothing is lost
    except OSError as e:
        set_flash("json_flash", "error", "profile.json.write_failed", reason=str(e))
        return
    st.session_state.draft = ProfileDraft.model_validate(user.model_dump(mode="json"))
    st.session_state.version += 1  # the form shows the new values
    st.session_state.json_version += 1  # the text box shows the saved text
    set_flash("json_flash", "success", "profile.json.saved", path=str(PROFILE_PATH))


def discard_json_clicked() -> None:
    st.session_state.pop(json_key(), None)
    st.session_state.json_version += 1  # a new text box, filled again from the draft
    set_flash("json_flash", "success", "profile.json.discarded")


def json_editor(language: str) -> None:
    def tr(key: str, **params) -> str:
        return translate(language, key, **params)

    original = draft_to_json(st.session_state.draft)

    show_flash("json_flash", language)
    problems = st.session_state.pop("json_problems", None)
    if problems:
        lines = [problem_text(language, key, values) for key, values in problems]
        st.error(tr("profile.json.not_saved", problems=bullets(lines)))

    st.caption(tr("profile.json.caption"))
    typed = st.text_area(
        tr("profile.json.label"), value=original, height=520, key=json_key(),
        label_visibility="collapsed",
    )
    if typed.replace("\r\n", "\n").strip() != original.strip():
        st.caption(tr("common.unsaved_changes"))
    save_column, discard_column, _ = st.columns([1, 2, 6])
    save_column.button(
        tr("profile.save"), type="primary", key="profile_json_save", on_click=save_json_clicked
    )
    discard_column.button(
        tr("profile.json.discard"), key="profile_json_discard", on_click=discard_json_clicked,
        help=tr("profile.json.discard_help"),
    )


def render() -> None:
    language = current_language()

    def tr(key: str, **params) -> str:
        return translate(language, key, **params)

    init_state()
    if st.session_state.load_error:
        reason = error_text(st.session_state.load_error, language)
        st.warning(tr("profile.load_error", reason=reason))

    st.subheader(tr("profile.step1.title"))
    st.caption(tr("profile.step1.caption"))
    # These two have a key: without one, a widget is the same widget only while its label is
    # the same, and changing the language would clear the CV and the notes.
    uploaded = st.file_uploader(tr("profile.cv.label"), type="pdf", key="profile_cv")
    notes = st.text_area(
        tr("profile.notes.label"), height=150, key="profile_notes",
        placeholder=tr("profile.notes.placeholder"),
    )
    if st.button(tr("profile.analyze"), type="primary", key="profile_analyze"):
        analyze(uploaded, notes, language)

    st.divider()
    st.subheader(tr("profile.step2.title"))
    st.caption(tr("profile.step2.caption"))
    tab_form, tab_json = st.tabs([tr("profile.tab.form"), tr("profile.tab.json")])
    with tab_form:
        edit_form(language)
    with tab_json:  # drawn after the form on purpose: a form save refreshes the JSON text
        json_editor(language)

    with st.expander(tr("profile.saved_title")):
        if PROFILE_PATH.exists():
            st.code(PROFILE_PATH.read_text(encoding="utf-8"), language="json")
        else:
            st.write(tr("profile.none_saved"))
