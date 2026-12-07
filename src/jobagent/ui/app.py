"""Streamlit entry point.

Run from the project root:
    streamlit run src/jobagent/ui/app.py
"""

import sys
from pathlib import Path

# The project uses flat imports (from schemas..., import profile_parser), so the folder above
# this one must be on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st  # noqa: E402

import config_store  # noqa: E402
import jobs_view  # noqa: E402
import profile_view  # noqa: E402
import prompts_view  # noqa: E402
import run_view  # noqa: E402
from i18n import LANGUAGE_STATE_KEY, LANGUAGES, t  # noqa: E402
from logs import setup_logging  # noqa: E402
from settings import ConfigError  # noqa: E402
from user_errors import error_text  # noqa: E402

# Why the language could not be saved: the exception itself, never a translated text.
LANGUAGE_ERROR_KEY = "language_save_error"

setup_logging()  # console and data/logs/jobagent.log; does nothing if already set up

# The language lives in st.session_state under a fixed key (a code like "es", never a translated
# text). A new session starts with the one saved in config.toml, so it survives restarts.
if LANGUAGE_STATE_KEY not in st.session_state:
    st.session_state[LANGUAGE_STATE_KEY] = config_store.load_language()


def language_changed() -> None:
    """Remember the choice in config.toml. Runs before the page is drawn again.

    If it can't be written the language still changes for this session; the warning explains.
    """
    try:
        config_store.save_language(st.session_state[LANGUAGE_STATE_KEY])
    except ConfigError as e:
        st.session_state[LANGUAGE_ERROR_KEY] = e


st.set_page_config(page_title=t("app.title"), layout="wide")

title_column, language_column = st.columns([6, 1], vertical_alignment="bottom")
title_column.title(t("app.title"))
# The options are the codes and the names are shown by format_func, so the widget key and its
# value do not change with the language. Each language is named in itself.
language_column.selectbox(
    t("app.language.label"), list(LANGUAGES), format_func=LANGUAGES.get,
    key=LANGUAGE_STATE_KEY, on_change=language_changed,
    help=t("app.language.help"),  # the label stays visible: a hidden label hides its help too
)
language_error = st.session_state.pop(LANGUAGE_ERROR_KEY, None)
if language_error:
    language = st.session_state[LANGUAGE_STATE_KEY]
    st.warning(t("app.language.not_saved", reason=error_text(language_error, language)))

tab_profile, tab_prompts, tab_run, tab_jobs = st.tabs(
    [t("app.tab.profile"), t("app.tab.prompts"), t("app.tab.run"), t("app.tab.jobs")]
)

with tab_profile:
    profile_view.render()
with tab_prompts:
    prompts_view.render()
with tab_run:
    run_view.render()
with tab_jobs:
    jobs_view.render()
