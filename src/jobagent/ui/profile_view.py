"""Profile screen: upload a CV, add notes, let the AI draft a profile, review it, save it.

The profile can be edited in two ways, with the same validation and the same Save: a form,
or the raw JSON. The saved file (data/profile.json) is what the whole pipeline runs on.
"""

import io
import json
import re

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from paths import PROFILE_PATH
from profile_parser import ProfileInputError, extract_pdf_text, parse_profile
from schemas.schemas import ContractType, LanguageLevel, Seniority, WorkModel
from schemas.user_profile import ProfileDraft, UserProfile
from settings import ConfigError, load_settings

SENIORITY = [s.value for s in Seniority]
WORK_MODELS = [w.value for w in WorkModel]
CONTRACT_TYPES = [c.value for c in ContractType]
LANGUAGE_LEVELS = [level.value for level in LanguageLevel]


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


def format_errors(error: ValidationError) -> list[str]:
    return [" → ".join(str(p) for p in e["loc"]) + f": {e['msg']}" for e in error.errors()]


class ProfileJsonError(ValueError):
    """The JSON text can't be saved as a profile. `messages` has one readable line per problem."""

    def __init__(self, messages: list[str]):
        super().__init__("\n".join(messages))
        self.messages = messages


def draft_to_json(draft: ProfileDraft) -> str:
    """The text shown in the JSON editor. Same layout as the saved file."""
    return draft.model_dump_json(indent=2)


def profile_from_json(text: str) -> UserProfile:
    """Turn the text of the JSON editor into a profile the pipeline can run on.

    Raises ProfileJsonError, with messages written for the UI, if the text is not valid JSON
    or is not a valid profile (a typo in a field name, a wrong option, no target role...).
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ProfileJsonError([f"Not valid JSON: {e.msg} (line {e.lineno}, column {e.colno})"]) from e
    if not isinstance(data, dict):
        raise ProfileJsonError(
            ['The top level must be an object { ... } with "profile", "preferences" and "dealbreakers".']
        )
    try:
        return UserProfile.model_validate(data)
    except ValidationError as e:
        raise ProfileJsonError(format_errors(e)) from e


def load_saved_draft() -> tuple[ProfileDraft, str | None]:
    """The saved profile as an editable draft (or an empty one), plus an error message if any."""
    if not PROFILE_PATH.exists():
        return ProfileDraft(), None
    try:
        user = UserProfile.load(PROFILE_PATH)
    except (ValueError, OSError) as e:
        return ProfileDraft(), f"Could not read the saved profile, starting empty: {e}"
    return ProfileDraft.model_validate(user.model_dump(mode="json")), None


# ----------------------------- screen ----------------------------------
def init_state() -> None:
    if "draft" not in st.session_state:
        draft, error = load_saved_draft()
        st.session_state.draft = draft
        st.session_state.load_error = error
        # Widget keys include this number. Bumping it recreates every widget with new values.
        st.session_state.version = 0
        # Same idea for the JSON editor: bumping it rewrites the text box from the draft.
        st.session_state.json_version = 0


def analyze(uploaded, notes: str) -> None:
    try:
        model = load_settings().models.parse
        cv_text = extract_pdf_text(io.BytesIO(uploaded.getvalue())) if uploaded else ""
        with st.spinner("Reading your input with the AI..."):
            draft = parse_profile(cv_text=cv_text, notes=notes, model=model)
    except (ConfigError, ProfileInputError) as e:
        st.error(str(e))
        return
    except Exception as e:  # missing API key, network error, model error...
        st.error(f"The AI step failed: {e}\n\nCheck that the API key for your model is set in .env.")
        return
    st.session_state.draft = draft
    st.session_state.version += 1
    st.session_state.json_version += 1
    st.success("Draft created. Review and edit it below, then save.")


def df_languages(draft: ProfileDraft) -> pd.DataFrame:
    rows = [lang.model_dump(mode="json") for lang in draft.profile.languages]
    return pd.DataFrame(rows, columns=["name", "level"])


def df_experience(draft: ProfileDraft) -> pd.DataFrame:
    rows = [exp.model_dump(mode="json") for exp in draft.profile.experience]
    df = pd.DataFrame(rows, columns=["role", "company", "years", "description"])
    return df.astype({"years": "float64"})


def edit_form() -> None:
    draft: ProfileDraft = st.session_state.draft
    v = st.session_state.version
    key = lambda name: f"{name}_{v}"  # noqa: E731
    p, pref, d = draft.profile, draft.preferences, draft.dealbreakers
    sal = pref.salary

    with st.form("profile_form"):
        st.markdown("#### About you")
        summary = st.text_area("Summary", value=p.summary or "", key=key("summary"))
        years = st.number_input(
            "Years of experience", min_value=0.0, max_value=60.0, step=0.5,
            value=p.years_experience, key=key("years"),
        )
        skills = st.text_input("Skills (comma separated)", value=join_list(p.skills), key=key("skills"))
        st.caption("Languages")
        languages_df = st.data_editor(
            df_languages(draft), num_rows="dynamic", hide_index=True, key=key("languages"),
            column_config={
                "name": st.column_config.TextColumn("Language"),
                "level": st.column_config.SelectboxColumn("Level", options=LANGUAGE_LEVELS),
            },
        )
        st.caption("Experience")
        experience_df = st.data_editor(
            df_experience(draft), num_rows="dynamic", hide_index=True, key=key("experience"),
            column_config={
                "role": st.column_config.TextColumn("Role"),
                "company": st.column_config.TextColumn("Company"),
                "years": st.column_config.NumberColumn("Years", min_value=0, max_value=60),
                "description": st.column_config.TextColumn("Description"),
            },
        )

        st.markdown("#### What you want")
        target_roles = st.text_input(
            "Target roles (comma separated, at least one)", value=join_list(pref.target_roles),
            key=key("target_roles"),
        )
        seniority = st.multiselect("Seniority", SENIORITY, default=[s.value for s in pref.seniority], key=key("seniority"))
        work_models = st.multiselect("Work model", WORK_MODELS, default=[w.value for w in pref.work_models], key=key("work_models"))
        contract_types = st.multiselect("Contract type", CONTRACT_TYPES, default=[c.value for c in pref.contract_types], key=key("contract_types"))
        locations = st.text_input("Locations (comma separated)", value=join_list(pref.locations), key=key("locations"))
        c1, c2, c3, c4 = st.columns(4)
        sal_min = c1.number_input("Salary min", min_value=0, step=500, value=sal.min if sal else None, key=key("sal_min"))
        sal_max = c2.number_input("Salary max", min_value=0, step=500, value=sal.max if sal else None, key=key("sal_max"))
        currency = c3.text_input("Currency", value=sal.currency if sal else "BRL", max_chars=3, key=key("currency"))
        period = c4.selectbox("Per", ["month", "year"], index=0 if not sal or sal.period == "month" else 1, key=key("period"))
        keywords = st.text_input("Keywords you like to see (comma separated)", value=join_list(pref.keywords), key=key("keywords"))
        description = st.text_area("Describe your ideal job", value=pref.description or "", key=key("description"))

        st.markdown("#### What you don't want (strict: matching jobs are thrown out)")
        stacks = st.text_input("Technologies to avoid (comma separated)", value=join_list(d.stacks), key=key("stacks"))
        title_keywords = st.text_input(
            "Words that rule out a job when they are in the title",
            value=join_list(d.title_keywords), key=key("title_keywords"),
            help="Whole words, accents ignored. List variants too: estagio, estagiario, estagiaria.",
        )
        companies = st.text_input("Companies to skip (comma separated)", value=join_list(d.companies), key=key("companies"))
        d_work_models = st.multiselect("Work models to refuse", WORK_MODELS, default=[w.value for w in d.work_models], key=key("d_work_models"))
        d_contracts = st.multiselect("Contract types to refuse", CONTRACT_TYPES, default=[c.value for c in d.contract_types], key=key("d_contracts"))
        notes = st.text_area("Anything else you don't want", value=d.notes or "", key=key("d_notes"))

        saved = st.form_submit_button("Save profile", type="primary")

    if not saved:
        return

    salary = None
    if sal_min is not None or sal_max is not None:
        salary = {"min": sal_min, "max": sal_max, "currency": currency.strip().upper(), "period": period}

    data = {
        "profile": {
            "summary": summary.strip() or None,
            "years_experience": years,
            "skills": parse_list(skills),
            "languages": rows_from_editor(languages_df, "name"),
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
        st.error("The profile can't be saved yet:\n\n" + "\n".join(f"- {m}" for m in format_errors(e)))
        return
    user.save(PROFILE_PATH)
    st.session_state.draft = ProfileDraft.model_validate(user.model_dump(mode="json"))
    st.session_state.json_version += 1  # the JSON tab (drawn after this form) shows what was saved
    st.success(f"Profile saved to {PROFILE_PATH}")


# ----------------------------- JSON editor -----------------------------
def json_key() -> str:
    return f"profile_json_{st.session_state.json_version}"


# The buttons run BEFORE the page is redrawn, which is the only moment a widget's value can be
# replaced from code. The result is shown by json_editor through a "flash" message.
def save_json_clicked() -> None:
    try:
        user = profile_from_json(st.session_state[json_key()])
        user.save(PROFILE_PATH)
    except ProfileJsonError as e:
        st.session_state.json_flash = (
            "error",
            "Not saved. Fix this and press Save again:\n\n" + "\n".join(f"- {m}" for m in e.messages),
        )
        return  # the text box keeps what was typed, so nothing is lost
    except OSError as e:
        st.session_state.json_flash = ("error", f"Could not write the file: {e}")
        return
    st.session_state.draft = ProfileDraft.model_validate(user.model_dump(mode="json"))
    st.session_state.version += 1  # the form shows the new values
    st.session_state.json_version += 1  # the text box shows the saved text
    st.session_state.json_flash = ("success", f"Saved to {PROFILE_PATH}. The next run will use it.")


def discard_json_clicked() -> None:
    st.session_state.pop(json_key(), None)
    st.session_state.json_version += 1  # a new text box, filled again from the draft
    st.session_state.json_flash = ("success", "Your edits were discarded.")


def json_editor() -> None:
    original = draft_to_json(st.session_state.draft)

    flash = st.session_state.pop("json_flash", None)
    if flash:
        kind, message = flash
        (st.success if kind == "success" else st.error)(message)

    st.caption(
        "The whole profile as JSON. Change what you need and press Save: the file is checked "
        "first, and nothing is written if something is wrong. It shows the last saved or "
        "AI-drafted version, so changes in the Form tab that you have not saved are not here."
    )
    typed = st.text_area(
        "Profile JSON", value=original, height=520, key=json_key(), label_visibility="collapsed"
    )
    if typed.replace("\r\n", "\n").strip() != original.strip():
        st.caption(":orange[You have changes that are not saved yet.]")
    save_column, discard_column, _ = st.columns([1, 2, 6])
    save_column.button("Save profile", type="primary", key="profile_json_save", on_click=save_json_clicked)
    discard_column.button(
        "Discard edits", key="profile_json_discard", on_click=discard_json_clicked,
        help="Throws away what you typed and goes back to the last saved or AI-drafted version.",
    )


def render() -> None:
    init_state()
    if st.session_state.load_error:
        st.warning(st.session_state.load_error)

    st.subheader("1. Tell us about you")
    st.caption(
        "Upload your CV and/or write about yourself. Phone numbers, emails and links are removed "
        "before anything is sent to the AI. Your name and address are not."
    )
    uploaded = st.file_uploader("CV (PDF with selectable text)", type="pdf")
    notes = st.text_area(
        "What you want and don't want",
        height=150,
        placeholder="Example: I want remote AI engineer jobs in Brazil, CLT. No PHP, no internships.",
    )
    if st.button("Analyze with AI", type="primary"):
        analyze(uploaded, notes)

    st.divider()
    st.subheader("2. Review and edit")
    st.caption(
        "Edit with the form or directly as JSON. Pressing Analyze replaces both with the AI's "
        "draft. Nothing is saved until you press Save."
    )
    tab_form, tab_json = st.tabs(["Form", "JSON"])
    with tab_form:
        edit_form()
    with tab_json:  # drawn after the form on purpose: a form save refreshes the JSON text
        json_editor()

    with st.expander("Saved profile (JSON)"):
        if PROFILE_PATH.exists():
            st.code(PROFILE_PATH.read_text(encoding="utf-8"), language="json")
        else:
            st.write("No profile saved yet.")
