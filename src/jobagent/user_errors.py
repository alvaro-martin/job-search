"""Errors the user reads, kept as a key and values so the screen can show them in its language.

Three pieces, none of them needs Streamlit:

  - UserError: the base of ConfigError (settings.py) and ProfileInputError (profile_parser.py).
    It carries the key of its text and the values. str(error) is the English text, so the logs,
    the command line and `pytest.raises(match=...)` see exactly what they always saw. The UI
    calls error_text(error, language) instead.
  - CodedValueError: what our own pydantic validators raise. Pydantic wraps it in a
    ValidationError ("value_error", with the exception in ctx["error"]), and validation_line()
    finds the key in it.
  - validation_line(): one line of a pydantic ValidationError ("where: what is wrong") in a
    language. The common error types have their own texts ("validation.*" keys); any other type
    is shown with pydantic's own English message. Field names stay as they are written in the
    files (they are the data structure, never translated).

Raw details that come from outside (an OSError, a network or API error) are values inside a
translated sentence and stay as they were raised (English).
"""

from pydantic import ValidationError

from i18n import DEFAULT_LANGUAGE, translate, translate_plural


class UserError(Exception):
    """An error whose message is meant for the user. `problems` are pydantic error dicts that
    are listed under the sentence (the "{problems}" placeholder of its text)."""

    def __init__(self, key: str, *, problems: list[dict] | None = None, **values):
        self.key = key
        self.values = values
        self.problems = list(problems or [])
        super().__init__(self.text(DEFAULT_LANGUAGE))

    def text(self, language: str) -> str:
        values = dict(self.values)
        if self.problems:
            lines = validation_lines(self.problems, language, show_input=True)
            values["problems"] = "\n".join(f"  - {line}" for line in lines)
        return translate(language, self.key, **values)


class CodedValueError(ValueError):
    """A ValueError of our own validators, with the key of its text. str() is the English."""

    def __init__(self, key: str, **values):
        self.key = key
        self.values = values
        super().__init__(translate(DEFAULT_LANGUAGE, key, **values))

    def text(self, language: str) -> str:
        return translate(language, self.key, **self.values)


# ----------------------------- pydantic errors -------------------------
# The error type of pydantic -> the key of its text. The keys are written out so that
# tests/test_locales.py finds them.
SIMPLE_TYPES = {
    "missing": "validation.missing",
    "extra_forbidden": "validation.extra_forbidden",
    "int_parsing": "validation.int_parsing",
    "int_type": "validation.int_parsing",
    "int_from_float": "validation.int_parsing",
    "float_parsing": "validation.float_parsing",
    "float_type": "validation.float_parsing",
    "string_type": "validation.string_type",
    "list_type": "validation.list_type",
    "model_type": "validation.model_type",
    "dict_type": "validation.model_type",
    "bool_parsing": "validation.bool_parsing",
    "bool_type": "validation.bool_parsing",
}
# Types whose text needs a value from ctx: type -> (key, the ctx name, the placeholder name).
LIMIT_TYPES = {
    "greater_than_equal": ("validation.greater_than_equal", "ge", "limit"),
    "less_than_equal": ("validation.less_than_equal", "le", "limit"),
    "greater_than": ("validation.greater_than", "gt", "limit"),
    "less_than": ("validation.less_than", "lt", "limit"),
}
# Types about a length: plural texts, the number is ctx["min_length"] or ctx["max_length"].
LENGTH_TYPES = {
    "too_short": ("validation.too_short", "min_length"),
    "too_long": ("validation.too_long", "max_length"),
    "string_too_short": ("validation.string_too_short", "min_length"),
    "string_too_long": ("validation.string_too_long", "max_length"),
}
CHOICE_TYPES = {"enum": "validation.choice", "literal_error": "validation.choice"}


def _expected(text: str) -> str:
    """Pydantic writes the choices as "'a', 'b' or 'c'": the 'or' is English, so a comma is used."""
    return text.replace(" or ", ", ")


def _problem(error: dict, language: str) -> str:
    """What is wrong, without the place."""
    kind, ctx = error.get("type"), error.get("ctx") or {}
    if kind == "value_error" and isinstance(ctx.get("error"), CodedValueError):
        return ctx["error"].text(language)
    if kind == "json_invalid":  # the detail of the JSON parser stays as it is (English)
        return translate(language, "validation.json_invalid", detail=ctx.get("error", ""))
    if kind in SIMPLE_TYPES:
        return translate(language, SIMPLE_TYPES[kind])
    if kind in LIMIT_TYPES and LIMIT_TYPES[kind][1] in ctx:
        key, name, placeholder = LIMIT_TYPES[kind]
        return translate(language, key, **{placeholder: ctx[name]})
    if kind in LENGTH_TYPES and isinstance(ctx.get(LENGTH_TYPES[kind][1]), int):
        key, name = LENGTH_TYPES[kind]
        return translate_plural(language, key, ctx[name])
    if kind in CHOICE_TYPES and "expected" in ctx:
        return translate(language, CHOICE_TYPES[kind], expected=_expected(str(ctx["expected"])))
    return str(error.get("msg", ""))  # a type we have no text for: pydantic's English message


def validation_line(
    error: dict, language: str = DEFAULT_LANGUAGE, show_input: bool = False
) -> str:
    """One error of pydantic as "where: what is wrong". With show_input, a simple value that was
    given is added ("(got 150)"), as the settings did."""
    where = " → ".join(str(part) for part in error.get("loc", ()))
    where = where or translate(language, "validation.top_level")
    line = translate(language, "validation.line", where=where, problem=_problem(error, language))
    value = error.get("input")
    simple = isinstance(value, str | int | float | bool)
    if show_input and simple and error.get("type") != "extra_forbidden":
        line = translate(language, "validation.with_input", line=line, value=repr(value))
    return line


def validation_lines(
    errors: list[dict], language: str = DEFAULT_LANGUAGE, show_input: bool = False
) -> list[str]:
    return [validation_line(e, language, show_input) for e in errors]


# ----------------------------- any exception ---------------------------
def error_text(error: BaseException, language: str) -> str:
    """The text of an exception for the screen, in `language` when it can be translated.

    A UserError and a ValidationError are translated; anything else (a network, API or disk
    error) is shown as it was raised, in English.
    """
    if isinstance(error, UserError | CodedValueError):
        return error.text(language)
    if isinstance(error, ValidationError):
        return "; ".join(validation_lines(error.errors(), language))
    return str(error)
