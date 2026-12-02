"""Translations for the Streamlit interface. No UI code runs here, except in current_language().

How it works
  - One data file per language in locales/ (en.toml, es.toml, ...). English is the source of
    truth: it defines which keys exist.
  - Every visible text has a short, stable, hierarchical key, like "jobs.filter.application".
    The key is the identifier. The translated text is never used as an identifier anywhere
    (not in widget keys, not in dictionaries, not in DataFrame columns).
  - A text with variables uses named placeholders: "{shown} of {total} jobs". Each language
    can put them in any order. Never join translated pieces to build a sentence.
  - A text that depends on a number is stored once per plural form, as "key#one",
    "key#other" (and "key#few", "key#many" for Russian). tn() picks the form.
  - A literal brace is written doubled in the files: {{ and }}.

Fallbacks (nothing here ever raises because of a missing text)
  - A key missing in the chosen language: the English text is used.
  - A key missing in English too: the key itself is shown, so the mistake is visible.
  - A value without a label (see value_label): the value itself is shown.

In the UI use t(), tn() and value_label(): they read the language of the session. The pure
functions translate(), translate_plural() and translate_value() take the language as an
argument; they are what the tests use, and what code outside a Streamlit run should use.

To add a language: add it to LANGUAGES, its plural rule to PLURAL_RULES / PLURAL_FORMS, and
a locales/<code>.toml file. tests/test_locales.py then tells you what is missing.
"""

import string
import tomllib
from functools import lru_cache
from pathlib import Path

from logs import get_logger

log = get_logger(__name__)

LOCALES_DIR = Path(__file__).parent / "locales"
DEFAULT_LANGUAGE = "en"
# code -> the name of the language in that language (what the selector shows)
LANGUAGES = {
    "en": "English",
    "es": "Español",
    "pt": "Português",
    "de": "Deutsch",
    "ru": "Русский",
}
LANGUAGE_STATE_KEY = "language"  # in st.session_state; holds a code, never a translated text
PLURAL_SEPARATOR = "#"  # "jobs.count#one" is the "one" form of "jobs.count"


# ----------------------------- plurals ---------------------------------
def _one_or_other(count: int) -> str:
    return "one" if count == 1 else "other"


def _russian(count: int) -> str:
    n = abs(count)
    if n % 10 == 1 and n % 100 != 11:
        return "one"  # 1, 21, 101 ... (but not 11)
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "few"  # 2-4, 22-24 ... (but not 12-14)
    return "many"  # 0, 5-20, 25-30 ...


# Only whole numbers are counted in this app, so the rules are the integer rules.
# Spanish and Portuguese also have a "many" form for millions ("1 millón de ofertas") and
# Portuguese (Brazil) treats 0 like 1 in the standard tables; neither matters for the counts
# shown here, so they follow the simple English rule (0 is plural: "0 vagas").
PLURAL_RULES = {
    "en": _one_or_other,
    "es": _one_or_other,
    "pt": _one_or_other,
    "de": _one_or_other,
    "ru": _russian,
}
# The forms a message in each language must have (tests/test_locales.py checks it).
PLURAL_FORMS = {
    "en": ("one", "other"),
    "es": ("one", "other"),
    "pt": ("one", "other"),
    "de": ("one", "other"),
    "ru": ("one", "few", "many"),
}


def plural_form(language: str, count: int) -> str:
    """Which form of a text to use for `count` in `language`: "one", "other", "few" or "many"."""
    rule = PLURAL_RULES.get(language, PLURAL_RULES[DEFAULT_LANGUAGE])
    return rule(int(count))


# ----------------------------- the files -------------------------------
Message = str | dict[str, str]  # a text, or {plural form: text}


@lru_cache(maxsize=None)
def load_messages(language: str) -> dict[str, Message]:
    """The messages of one language: {key: text} or, for plurals, {key: {form: text}}.

    Cached, because the files are read-only while the app runs. Raises ValueError if a key
    is written both as a plain text and as a plural, or if a value is not a string.
    """
    with (LOCALES_DIR / f"{language}.toml").open("rb") as f:
        raw = tomllib.load(f)
    messages: dict[str, Message] = {}
    for name, text in raw.items():
        if not isinstance(text, str):
            raise ValueError(f"{language}.toml: {name!r} must be a text")
        key, separator, form = name.partition(PLURAL_SEPARATOR)
        if not separator:
            if isinstance(messages.get(key), dict):
                raise ValueError(f"{language}.toml: {key!r} is both a text and a plural")
            messages[key] = text
            continue
        forms = messages.setdefault(key, {})
        if not isinstance(forms, dict):
            raise ValueError(f"{language}.toml: {key!r} is both a text and a plural")
        forms[form] = text
    return messages


def placeholders(text: str) -> set[str]:
    """The names of the {placeholders} in a text. '{{' and '}}' are not placeholders."""
    return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}


def has_message(language: str, key: str) -> bool:
    return language in LANGUAGES and key in load_messages(language)


# ----------------------------- translating -----------------------------
def _pick(message: Message, language: str, count: int | None) -> str | None:
    """The text to use from a message, or None if it can't be used the way it was asked."""
    if isinstance(message, str):
        return message
    if count is None:
        return None  # a plural used with t(): a mistake, shown as the key
    forms = message
    for form in (plural_form(language, count), "other", "many"):
        if form in forms:
            return forms[form]
    return next(iter(forms.values()), None)


def _render(language: str, key: str, params: dict, count: int | None) -> str:
    if language not in LANGUAGES:
        language = DEFAULT_LANGUAGE
    # The chosen language first, then English. A key in neither is shown as itself.
    for code in dict.fromkeys((language, DEFAULT_LANGUAGE)):
        message = load_messages(code).get(key)
        if message is None:
            continue
        text = _pick(message, code, count)
        if text is None:
            continue
        try:
            return text.format_map(params)
        except (KeyError, IndexError, ValueError) as e:
            # A broken translation must not crash the page: show the text as written.
            log.warning("i18n: %s [%s] could not be formatted (%r)", key, code, e)
            return text
    return key


def translate(language: str, key: str, **params) -> str:
    """The text of `key` in `language`, with the {placeholders} filled from `params`."""
    return _render(language, key, params, None)


def translate_plural(language: str, key: str, count: int, **params) -> str:
    """Like translate(), for a text that depends on `count`. {count} is always available."""
    return _render(language, key, {"count": count, **params}, count)


def translate_value(language: str, group: str, value) -> str:
    """The display name of a value that is stored as-is (a status, a work model...).

    The value itself is never translated, only what the screen shows. A value without a
    label (a new status added to the code, an old row) is shown as it is rather than as a
    key: it is data, not interface text. tests/test_locales.py checks that every value the
    code knows has a label.
    """
    key = f"value.{group}.{value}"
    return translate(language, key) if has_message(DEFAULT_LANGUAGE, key) else str(value)


def value_from_label(group: str, label: str, language: str = DEFAULT_LANGUAGE) -> str | None:
    """The stored value whose display name is `label`: the way back from the screen.

    It looks in `language` first and then in every other language, because a cell of a table
    can still hold the name that was shown before the language was changed. The value itself
    ("basic") is accepted too. None if nothing matches. tests/test_locales.py checks that a name
    never belongs to two different values in the groups that are edited in a table.
    """
    prefix = f"value.{group}."
    for code in dict.fromkeys((language, *LANGUAGES)):
        if code not in LANGUAGES:
            continue
        for key, text in load_messages(code).items():
            if key.startswith(prefix) and text == label:
                return key.removeprefix(prefix)
    return label if has_message(DEFAULT_LANGUAGE, prefix + str(label)) else None


# ----------------------------- the session -----------------------------
def current_language() -> str:
    """The language chosen in this browser session (English if nothing valid is chosen)."""
    # Imported here so that settings.py and the tests can use LANGUAGES without Streamlit.
    import streamlit as st

    code = st.session_state.get(LANGUAGE_STATE_KEY, DEFAULT_LANGUAGE)
    return code if code in LANGUAGES else DEFAULT_LANGUAGE


def t(key: str, **params) -> str:
    return translate(current_language(), key, **params)


def tn(key: str, count: int, **params) -> str:
    return translate_plural(current_language(), key, count, **params)


def value_label(group: str, value) -> str:
    return translate_value(current_language(), group, value)
