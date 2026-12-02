"""Messages to show after a button press, kept as a key and values, never as translated text.

The buttons of the tabs run BEFORE the page is redrawn, which is the only moment a widget's
value can be replaced from code. They leave their result here, under a name, and the tab shows
it once when it draws the page (show_flash). What is kept is the KEY of the text and its values,
so the message is always drawn in the language of the moment, even if the language was changed
between the press and the drawing.
"""

import streamlit as st

from i18n import translate, translate_plural


def set_flash(name: str, kind: str, key: str, count: int | None = None, **params) -> None:
    """kind is "success" or "error". With a count the text is a plural. Values: text or numbers."""
    st.session_state[name] = (kind, key, count, params)


def show_flash(name: str, language: str) -> None:
    """Show the message kept under `name`, once, in `language`. Does nothing if there is none."""
    flash = st.session_state.pop(name, None)
    if not flash:
        return
    kind, key, count, params = flash
    if count is None:
        text = translate(language, key, **params)
    else:
        text = translate_plural(language, key, count, **params)
    (st.success if kind == "success" else st.error)(text)
