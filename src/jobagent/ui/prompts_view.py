"""Prompts tab: read, edit and save the system prompts the AI steps follow.

A saved prompt goes to data/prompts/ (see prompt_store.py) and is used from the next run on.
The default that ships with the program is never changed: "Restore default" brings it back.

The interface around the editors is translated (i18n keys "prompts.*"). The prompts themselves
are written in every language (src/jobagent/prompts/<language>/): the editor shows, and saves, the
prompt of the language of the interface, and a run uses the prompt of that language, so what you
read in the editor is exactly what the AI gets. Each language keeps its own text and its own
unsaved edit. The key of its editor includes the language, because the content differs, and the
text typed and not saved is also copied to `prompt_drafts`: Streamlit deletes the state of a
widget that is not drawn in a run, so without that copy an edit would be lost as soon as you
looked at another language. The
errors that prompt_store raises for the disk stay as they came. The tabs and the buttons are named
by the key of the prompt (parse, query, extract, score), never by their text.
"""

import streamlit as st

import prompt_store
from flash import set_flash, show_flash
from i18n import current_language, translate
from prompt_store import MAX_PROMPT_CHARS, PROMPTS, PromptError, PromptInfo
from user_errors import error_text

# The title of the tab of each prompt and what it is used for: the keys of the texts.
# (PromptInfo has them too, but in English, and prompt_store has no UI.)
PROMPT_TEXT_KEYS = {
    "parse": ("prompts.parse.title", "prompts.parse.used_for"),
    "query": ("prompts.query.title", "prompts.query.used_for"),
    "extract": ("prompts.extract.title", "prompts.extract.used_for"),
    "score": ("prompts.score.title", "prompts.score.used_for"),
}


# ----------------------------- helpers ---------------------------------
def text_key(key: str, language: str) -> str:
    """Session key of the editor of a prompt. The text depends on the language, so the key does."""
    return f"prompt_text_{language}_{key}"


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
def save_clicked(key: str, language: str) -> None:
    text = st.session_state[text_key(key, language)]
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
        prompt_store.save_prompt(key, text, language)
    except PromptError as e:
        # The error is kept and written in the language of the drawing (the disk detail inside
        # it stays in English).
        set_flash(flash_key(key), "error", "prompts.error.save_failed", reason=e)
        return
    if prompt_store.is_customized(key, language):
        set_flash(flash_key(key), "success", "prompts.saved")
    else:
        set_flash(flash_key(key), "success", "prompts.saved_same")


def restore_clicked(key: str, language: str) -> None:
    try:
        prompt_store.reset_prompt(key, language)
        st.session_state[text_key(key, language)] = prompt_store.load_default(key, language)
    except PromptError as e:
        set_flash(flash_key(key), "error", "prompts.error.restore_failed", reason=e)
        return
    set_flash(flash_key(key), "success", "prompts.restored")


# ----------------------------- screen ----------------------------------
def restore_button(key: str, language: str, column=st) -> None:
    column.button(
        translate(language, "prompts.restore"), key=f"prompt_restore_{key}",
        on_click=restore_clicked, args=(key, language),
        help=translate(language, "prompts.restore_help"),
    )


def show_read_only(info: PromptInfo, language: str) -> None:
    """The prompt comes from an environment variable: it can be read here but not changed."""
    path = prompt_store.env_override(info.key)
    st.warning(
        translate(language, "prompts.read_only", env_var=info.env_var, path=str(path))
    )
    try:
        st.text_area(
            translate(language, "prompts.in_use"),
            value=prompt_store.load_prompt(info.key, language),
            height=300, disabled=True, key=f"{text_key(info.key, language)}_readonly",
        )
    except PromptError as e:
        st.error(error_text(e, language))


def render_prompt(info: PromptInfo, language: str) -> None:
    key = info.key
    st.caption(translate(language, PROMPT_TEXT_KEYS[key][1]))
    show_flash(flash_key(key), language)

    if prompt_store.env_override(key) is not None:
        show_read_only(info, language)
        return

    try:
        in_use = prompt_store.load_prompt(key, language)
        customized = prompt_store.is_customized(key, language)
    except PromptError as e:
        st.error(translate(language, "prompts.read_error", reason=error_text(e, language)))
        restore_button(key, language)
        return
    # The editor of another language is not drawn now, and Streamlit forgets its state; its text
    # comes back from the drafts (or is the prompt in use, if nothing was typed).
    drafts = st.session_state.setdefault("prompt_drafts", {})
    widget_key = text_key(key, language)
    if widget_key not in st.session_state:
        st.session_state[widget_key] = drafts.get(widget_key, in_use)

    if customized:
        where = f"{language}/{info.filename}"  # data/prompts/<language>/<file>
        st.caption(translate(language, "prompts.using_custom", filename=where))
    else:
        st.caption(translate(language, "prompts.using_default"))

    # The prompt is what the AI reads: it is shown and saved as it is, in every language.
    typed = st.text_area(
        translate(language, "prompts.editor_label"), height=420, key=widget_key,
        label_visibility="collapsed",
    )
    drafts[widget_key] = typed
    if has_unsaved_changes(typed, in_use):
        st.caption(translate(language, "common.unsaved_changes"))
    save_column, restore_column, _ = st.columns([1, 2, 6])
    save_column.button(
        translate(language, "prompts.save"), type="primary", key=f"prompt_save_{key}",
        on_click=save_clicked, args=(key, language),
    )
    restore_button(key, language, restore_column)

    with st.expander(translate(language, "prompts.template_title")):
        st.caption(translate(language, "prompts.template_caption"))
        # the message the program sends after the prompt, in the same language; its
        # {placeholders} are filled in by the code
        st.code(prompt_store.load_human_template(key, language), language="text")


def render() -> None:
    language = current_language()
    st.subheader(translate(language, "prompts.title"))
    st.caption(translate(language, "prompts.caption"))
    titles = [translate(language, PROMPT_TEXT_KEYS[info.key][0]) for info in PROMPTS.values()]
    tabs = st.tabs(titles)
    for tab, info in zip(tabs, PROMPTS.values(), strict=True):
        with tab:
            render_prompt(info, language)
