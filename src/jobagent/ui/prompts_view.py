"""Prompts tab: read, edit and save the system prompts the AI steps follow.

A saved prompt goes to data/prompts/ (see prompt_store.py) and is used from the next run on.
The default that ships with the program is never changed: "Restore default" brings it back.

The interface around the editors is translated (i18n keys "prompts.*"). The prompts themselves,
the message the AI receives after them, and the errors that prompt_store raises for the disk are
not: the AI follows the prompts in English, so what you read in the editor is exactly what the
AI gets. The tabs and the buttons are named by the key of the prompt (parse, query, extract,
score), never by their text.
"""

import streamlit as st

import extract_jobs
import generate_queries
import profile_parser
import prompt_store
import score_jobs
from flash import set_flash, show_flash
from i18n import current_language, translate
from prompt_store import MAX_PROMPT_CHARS, PROMPTS, PromptError, PromptInfo

# What the program sends to the AI after the system prompt. Shown so you know what your
# prompt can rely on. They come from the steps themselves, so they can't go out of date.
HUMAN_TEMPLATES = {
    "parse": profile_parser.HUMAN_TEMPLATE,
    "query": generate_queries.HUMAN_TEMPLATE,
    "extract": extract_jobs.HUMAN_TEMPLATE,
    "score": score_jobs.HUMAN_TEMPLATE,
}

# The title of the tab of each prompt and what it is used for: the keys of the texts.
# (PromptInfo has them too, but in English, and prompt_store has no UI.)
PROMPT_TEXT_KEYS = {
    "parse": ("prompts.parse.title", "prompts.parse.used_for"),
    "query": ("prompts.query.title", "prompts.query.used_for"),
    "extract": ("prompts.extract.title", "prompts.extract.used_for"),
    "score": ("prompts.score.title", "prompts.score.used_for"),
}


# ----------------------------- helpers ---------------------------------
def text_key(key: str) -> str:
    return f"prompt_text_{key}"


def flash_key(key: str) -> str:
    return f"prompt_flash_{key}"


def has_unsaved_changes(typed: str, in_use: str) -> bool:
    """Is the text in the box different from the prompt the program uses?"""
    return typed.replace("\r\n", "\n").strip() != in_use.strip()


def prompt_problem(text: str) -> str | None:
    """Why `text` can't be saved as a prompt: "empty", "too_long", or None if it is fine.

    The same two rules as prompt_store.save_prompt, which stays the last line of defence. They
    are checked here first so that the user reads the reason in their language.
    """
    text = text.replace("\r\n", "\n").strip()
    if not text:
        return "empty"
    if len(text) > MAX_PROMPT_CHARS:
        return "too_long"
    return None


# ----------------------------- buttons ---------------------------------
# These run BEFORE the page is redrawn, which is the only moment a widget's value can be
# changed from code. The result is shown by render_prompt through a "flash" message (flash.py).
def save_clicked(key: str) -> None:
    text = st.session_state[text_key(key)]
    problem = prompt_problem(text)
    if problem == "empty":
        set_flash(flash_key(key), "error", "prompts.error.empty")
        return
    if problem == "too_long":
        length = len(text.replace("\r\n", "\n").strip())
        set_flash(
            flash_key(key), "error", "prompts.error.too_long", count=length, limit=MAX_PROMPT_CHARS
        )
        return
    try:
        prompt_store.save_prompt(key, text)
    except PromptError as e:
        # The reason is the error of prompt_store (the disk): shown as it came, in English.
        set_flash(flash_key(key), "error", "prompts.error.save_failed", reason=str(e))
        return
    if prompt_store.is_customized(key):
        set_flash(flash_key(key), "success", "prompts.saved")
    else:
        set_flash(flash_key(key), "success", "prompts.saved_same")


def restore_clicked(key: str) -> None:
    try:
        prompt_store.reset_prompt(key)
        st.session_state[text_key(key)] = prompt_store.load_default(key)
    except PromptError as e:
        set_flash(flash_key(key), "error", "prompts.error.restore_failed", reason=str(e))
        return
    set_flash(flash_key(key), "success", "prompts.restored")


# ----------------------------- screen ----------------------------------
def restore_button(key: str, language: str, column=st) -> None:
    column.button(
        translate(language, "prompts.restore"), key=f"prompt_restore_{key}",
        on_click=restore_clicked, args=(key,), help=translate(language, "prompts.restore_help"),
    )


def show_read_only(info: PromptInfo, language: str) -> None:
    """The prompt comes from an environment variable: it can be read here but not changed."""
    path = prompt_store.env_override(info.key)
    st.warning(
        translate(language, "prompts.read_only", env_var=info.env_var, path=str(path))
    )
    try:
        st.text_area(
            translate(language, "prompts.in_use"), value=prompt_store.load_prompt(info.key),
            height=300, disabled=True, key=f"{text_key(info.key)}_readonly",
        )
    except PromptError as e:
        st.error(str(e))  # the error of prompt_store: shown as it came


def render_prompt(info: PromptInfo, language: str) -> None:
    key = info.key
    st.caption(translate(language, PROMPT_TEXT_KEYS[key][1]))
    show_flash(flash_key(key), language)

    if prompt_store.env_override(key) is not None:
        show_read_only(info, language)
        return

    try:
        in_use = prompt_store.load_prompt(key)
        customized = prompt_store.is_customized(key)
    except PromptError as e:
        st.error(translate(language, "prompts.read_error", reason=str(e)))
        restore_button(key, language)
        return
    st.session_state.setdefault(text_key(key), in_use)

    if customized:
        st.caption(translate(language, "prompts.using_custom", filename=info.filename))
    else:
        st.caption(translate(language, "prompts.using_default"))

    # The prompt is what the AI reads: it is shown and saved as it is, in every language.
    typed = st.text_area(
        translate(language, "prompts.editor_label"), height=420, key=text_key(key),
        label_visibility="collapsed",
    )
    if has_unsaved_changes(typed, in_use):
        st.caption(translate(language, "common.unsaved_changes"))
    save_column, restore_column, _ = st.columns([1, 2, 6])
    save_column.button(
        translate(language, "prompts.save"), type="primary", key=f"prompt_save_{key}",
        on_click=save_clicked, args=(key,),
    )
    restore_button(key, language, restore_column)

    with st.expander(translate(language, "prompts.template_title")):
        st.caption(translate(language, "prompts.template_caption"))
        st.code(HUMAN_TEMPLATES[key], language="text")


def render() -> None:
    language = current_language()
    st.subheader(translate(language, "prompts.title"))
    st.caption(translate(language, "prompts.caption"))
    titles = [translate(language, PROMPT_TEXT_KEYS[info.key][0]) for info in PROMPTS.values()]
    tabs = st.tabs(titles)
    for tab, info in zip(tabs, PROMPTS.values(), strict=True):
        with tab:
            render_prompt(info, language)
