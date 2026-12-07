"""Guard: no visible English left in the screens.

Every text the user reads must come from i18n (t, tn, translate...). This test reads the code
of src/jobagent/ui (it does not run it) and fails when a string literal is passed as visible
text to a Streamlit call: the label of a widget, its help or placeholder, a message, a header,
a column header... An f-string counts too, unless its fixed parts are only markdown markup.

What is allowed without a translation is in ALLOWED: symbols and the brand name. A text that
is not visible (a widget key, a mime type, a format like "%d") is never checked, because only
the arguments in VISIBLE_KEYWORDS and the first argument of the calls in TEXT_CALLS are.
"""

import ast
import re
from pathlib import Path

import pytest

UI = Path(__file__).parent.parent / "src" / "jobagent" / "ui"

# Calls whose FIRST positional argument (or a list of them, for st.tabs) is shown as text.
# They are matched by the name of the method, whatever object it is called on (st, a column,
# a container, a status box...), because Streamlit offers the same methods everywhere.
TEXT_CALLS = {
    # messages and text
    "write", "markdown", "caption", "text", "title", "header", "subheader", "error", "warning",
    "info", "success", "toast", "spinner", "status", "expander", "tabs", "metric",
    "latex",
    # widgets (the first argument is the label)
    "button", "download_button", "link_button", "form_submit_button", "checkbox", "toggle",
    "radio", "selectbox", "multiselect", "select_slider", "slider", "text_input", "text_area",
    "number_input", "date_input", "time_input", "file_uploader", "color_picker", "pills",
    "segmented_control", "chat_input", "page_link",
    # column headers (st.column_config.*)
    "Column", "TextColumn", "NumberColumn", "CheckboxColumn", "SelectboxColumn", "LinkColumn",
    "ListColumn", "DatetimeColumn", "DateColumn", "TimeColumn", "ProgressColumn",
    "LineChartColumn", "BarChartColumn", "AreaChartColumn", "ImageColumn", "JSONColumn",
}
# Keyword arguments that are shown as text, in any Streamlit call of TEXT_CALLS.
VISIBLE_KEYWORDS = {"label", "help", "placeholder", "display_text", "body", "text", "caption"}

# Texts that need no translation: symbols, and the name of the app.
ALLOWED = {"", "✓", "✗", "✕", "❌", "✅", "⚠️", "-", "—", "·", "Job Agent"}

# Markdown that is markup, not words: headers, bold, lists, colours like :red[...].
MARKUP = re.compile(r":[a-z]+\[|[#*_`>\-\[\]():|·\s]")


def visible_words(node: ast.AST) -> str | None:
    """The words a literal would show, or None if `node` is not a literal with words."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        text = node.value.strip()
        return None if text in ALLOWED else (text or None)
    if isinstance(node, ast.JoinedStr):
        fixed = "".join(
            part.value for part in node.values
            if isinstance(part, ast.Constant) and isinstance(part.value, str)
        )
        words = MARKUP.sub("", fixed)
        return fixed.strip() if re.search(r"[^\W\d_]", words) else None
    if isinstance(node, ast.List | ast.Tuple):  # st.tabs(["A", "B"])
        found = [w for element in node.elts if (w := visible_words(element))]
        return ", ".join(found) or None
    return None


def call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    if isinstance(call.func, ast.Name):
        return call.func.id
    return None


def hardcoded_texts(source: str) -> list[tuple[int, str, str]]:
    """(line, call, text) for every literal shown as text in `source`."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or call_name(node) not in TEXT_CALLS:
            continue
        candidates = node.args[:1] + [k.value for k in node.keywords if k.arg in VISIBLE_KEYWORDS]
        for argument in candidates:
            words = visible_words(argument)
            if words:
                found.append((argument.lineno, call_name(node), words))
    return found


@pytest.mark.parametrize("path", sorted(UI.glob("*.py")), ids=lambda p: p.name)
def test_no_screen_shows_a_hardcoded_text(path):
    problems = hardcoded_texts(path.read_text(encoding="utf-8"))
    assert not problems, f"{path.name}: texts not taken from i18n: " + "; ".join(
        f"line {line} {call}({text!r})" for line, call, text in problems
    )


# ----------------------------- the guard itself ------------------------
@pytest.mark.parametrize("code", [
    'st.button("Save")',
    'st.error("Something failed")',
    'col.text_input(t("x"), help="Type here")',
    'st.text_area(t("x"), placeholder="e.g. Python")',
    'st.column_config.TextColumn("Title")',
    'st.tabs(["Jobs", t("jobs.tab.reports")])',
    'st.markdown(f"**Score:** {score}")',
    'status.write("done")',
    'st.expander(label="More")',
])
def test_the_guard_finds_a_hardcoded_text(code):
    assert hardcoded_texts(code)


@pytest.mark.parametrize("code", [
    'st.button(t("profile.save"), key="profile_save")',  # a key is not visible
    'st.markdown(f"### {title}")',  # markup only
    'st.markdown(f":red[{problem}]")',  # a colour is markup
    'st.markdown(f"#### {tr(\'profile.form.about\')}")',
    'st.write("✓")',
    'st.title("Job Agent")',
    'st.download_button(t("x"), data=text, file_name=name, mime="text/markdown")',
    'st.column_config.NumberColumn(header, format="%d")',
    'st.error(error_text(e, language))',
    'st.json(data)',  # not in TEXT_CALLS: shows data
])
def test_the_guard_lets_translated_texts_markup_and_symbols_through(code):
    assert not hardcoded_texts(code)
