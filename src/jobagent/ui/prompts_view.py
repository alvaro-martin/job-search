"""Prompts tab: read, edit and save the system prompts the AI steps follow.

A saved prompt goes to data/prompts/ (see prompt_store.py) and is used from the next run on.
The default that ships with the program is never changed: "Restore default" brings it back.
"""

import streamlit as st

import extract_jobs
import generate_queries
import profile_parser
import prompt_store
import score_jobs
from prompt_store import PROMPTS, PromptError, PromptInfo

# What the program sends to the AI after the system prompt. Shown so you know what your
# prompt can rely on. They come from the steps themselves, so they can't go out of date.
HUMAN_TEMPLATES = {
    "parse": profile_parser.HUMAN_TEMPLATE,
    "query": generate_queries.HUMAN_TEMPLATE,
    "extract": extract_jobs.HUMAN_TEMPLATE,
    "score": score_jobs.HUMAN_TEMPLATE,
}


# ----------------------------- helpers ---------------------------------
def text_key(key: str) -> str:
    return f"prompt_text_{key}"


def flash_key(key: str) -> str:
    return f"prompt_flash_{key}"


def has_unsaved_changes(typed: str, in_use: str) -> bool:
    """Is the text in the box different from the prompt the program uses?"""
    return typed.replace("\r\n", "\n").strip() != in_use.strip()


# ----------------------------- buttons ---------------------------------
# These run BEFORE the page is redrawn, which is the only moment a widget's value can be
# changed from code. The result is shown by render_prompt through a "flash" message.
def save_clicked(key: str) -> None:
    try:
        prompt_store.save_prompt(key, st.session_state[text_key(key)])
    except PromptError as e:
        st.session_state[flash_key(key)] = ("error", str(e))
        return
    if prompt_store.is_customized(key):
        message = "Saved. The next run will use it."
    else:
        message = "Saved. It is the same as the default, so no customized copy is kept."
    st.session_state[flash_key(key)] = ("success", message)


def restore_clicked(key: str) -> None:
    try:
        prompt_store.reset_prompt(key)
        st.session_state[text_key(key)] = prompt_store.load_default(key)
    except PromptError as e:
        st.session_state[flash_key(key)] = ("error", str(e))
        return
    st.session_state[flash_key(key)] = ("success", "The default prompt is back.")


# ----------------------------- screen ----------------------------------
def show_flash(key: str) -> None:
    flash = st.session_state.pop(flash_key(key), None)
    if flash:
        kind, message = flash
        (st.success if kind == "success" else st.error)(message)


def restore_button(key: str, column=st) -> None:
    column.button(
        "Restore default", key=f"prompt_restore_{key}", on_click=restore_clicked, args=(key,),
        help="Deletes your copy and goes back to the prompt that ships with the program.",
    )


def show_read_only(info: PromptInfo) -> None:
    """The prompt comes from an environment variable: it can be read here but not changed."""
    path = prompt_store.env_override(info.key)
    st.warning(
        f"This prompt is set by the environment variable `{info.env_var}` (file `{path}`), "
        "so changes made here would not be used. Remove the variable to edit it here."
    )
    try:
        st.text_area("Prompt in use", value=prompt_store.load_prompt(info.key), height=300,
                     disabled=True, key=f"{text_key(info.key)}_readonly")
    except PromptError as e:
        st.error(str(e))


def render_prompt(info: PromptInfo) -> None:
    key = info.key
    st.caption(info.used_for)
    show_flash(key)

    if prompt_store.env_override(key) is not None:
        show_read_only(info)
        return

    try:
        in_use = prompt_store.load_prompt(key)
        customized = prompt_store.is_customized(key)
    except PromptError as e:
        st.error(f"{e}\n\nUse \"Restore default\" to start again from the original.")
        restore_button(key)
        return
    st.session_state.setdefault(text_key(key), in_use)

    if customized:
        st.caption(f"Using your customized prompt (data/prompts/{info.filename}).")
    else:
        st.caption("Using the default prompt that ships with the program.")

    typed = st.text_area("Prompt", height=420, key=text_key(key), label_visibility="collapsed")
    if has_unsaved_changes(typed, in_use):
        st.caption(":orange[You have changes that are not saved yet.]")
    save_column, restore_column, _ = st.columns([1, 2, 6])
    save_column.button(
        "Save", type="primary", key=f"prompt_save_{key}", on_click=save_clicked, args=(key,)
    )
    restore_button(key, restore_column)

    with st.expander("What the AI receives after this prompt"):
        st.caption(
            "The program adds this message on every call and fills in the words in {curly braces}. "
            "Your prompt can rely on it."
        )
        st.code(HUMAN_TEMPLATES[key], language="text")


def render() -> None:
    st.subheader("Prompts")
    st.caption(
        "These are the instructions the AI follows in each step. Edit one and press Save: "
        "it is used from the next run on, with nothing to restart. Your changes are kept in "
        "data/prompts/, so they survive restarts and rebuilds of the container. "
        "The prompts mention names of fields the AI has to fill (for example `is_job_posting` "
        "or `work_model`): keep those names, they come from the program. "
        "Don't edit a prompt while a run is in progress: that stops the run."
    )
    tabs = st.tabs([info.title for info in PROMPTS.values()])
    for tab, info in zip(tabs, PROMPTS.values(), strict=True):
        with tab:
            render_prompt(info)
