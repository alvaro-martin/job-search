"""Save the run settings (the ones the Run tab edits) to data/config.toml. No UI code in here.

Only the settings in FIELDS are touched by save_settings. Everything else in the file stays as
it is: the job board domains, the models, extract_depth and your own comments. Python can read
TOML but not write it, so the file is edited in place, line by line, instead of being generated
again.

The language of the interface is saved separately too (save_language, load_language): it lives
in its own [ui] table and is written when you pick a language, never by the Run tab's Save.

The job board domains are saved separately (add_domain, remove_domain, save_domains): the Run
tab writes them as soon as you add or remove one. Only the `domains = [...]` list is rewritten.
Which domains are ticked for one run is NOT saved anywhere: with_domains gives the settings of
that run only.

Before anything is written, the new text is read back and must give exactly the settings that
were asked for. If it does not (an unusual way of writing the file, for example), nothing is
written and ConfigError says so. The file is replaced in one step, so a crash can never leave
a half-written config.

The weights must add up to WEIGHTS_TOTAL here. settings.py itself accepts any total (only the
proportions matter to the scoring), so a config file written by hand with other totals still
loads; the Run tab just asks you to fix them before saving.
"""

import contextlib
import json
import os
import re
import tomllib
from pathlib import Path

from pydantic import ValidationError

from i18n import DEFAULT_LANGUAGE, LANGUAGES
from paths import CONFIG_PATH
from settings import ConfigError, Settings, format_errors, load_settings

WEIGHTS_TOTAL = 100
WEIGHT_NAMES = ("role", "stack", "experience", "logistics", "salary")

# name -> (table in the file, key in that table). The names are what the UI works with.
FIELDS: dict[str, tuple[str, str]] = {
    "time_range": ("search", "time_range"),
    "results_per_query": ("search", "results_per_query"),
    "max_queries": ("search", "max_queries"),
    "max_age_days": ("search", "max_age_days"),
    "max_pages": ("fetch", "max_pages"),
    "min_score": ("score", "min_score"),
    **{name: ("score.weights", name) for name in WEIGHT_NAMES},
}

# The setting of the language selector, kept apart from FIELDS: the Run tab does not edit it.
UI_FIELDS: dict[str, tuple[str, str]] = {"language": ("ui", "language")}

NEW_FILE_HEADER = (
    "# Job Agent settings. This file was created by Job Agent itself.\n"
    "# Every setting and what it means: src/jobagent/data/config.example.toml.\n"
    "# Anything left out here uses the default.\n"
)

_TABLE_LINE = re.compile(r"^\s*\[([^\[\]]+)\]\s*(?:#.*)?$")  # [search], [score.weights]


# ----------------------------- values ----------------------------------
def editable_values(settings: Settings) -> dict[str, int | str]:
    """The settings the Run tab edits, as one flat dict keyed by the names in FIELDS."""
    return {
        "time_range": settings.search.time_range,
        "results_per_query": settings.search.results_per_query,
        "max_queries": settings.search.max_queries,
        "max_age_days": settings.search.max_age_days,
        "max_pages": settings.fetch.max_pages,
        "min_score": settings.score.min_score,
        **settings.score.weights.model_dump(),
    }


def with_values(settings: Settings, values: dict[str, int | str]) -> Settings:
    """`settings` with the edited values on top, validated. Raises ConfigError if they can't be used."""
    total = sum(values[name] for name in WEIGHT_NAMES)
    if total != WEIGHTS_TOTAL:
        raise ConfigError(f"The score weights must add up to {WEIGHTS_TOTAL}, but they add up to {total}.")
    data = settings.model_dump()
    for name, (table, key) in FIELDS.items():
        target = data
        for part in table.split("."):
            target = target[part]
        target[key] = values[name]
    try:
        return Settings.model_validate(data)
    except ValidationError as e:
        problems = "\n".join(f"  - {line}" for line in format_errors(e))
        raise ConfigError(f"These settings can't be used:\n{problems}") from e


# ----------------------------- the file --------------------------------
def _render(value: int | str) -> str:
    return json.dumps(value)  # 7 -> 7, "week" -> "week" (with quotes)


def update_text(
    text: str, values: dict[str, int | str], fields: dict[str, tuple[str, str]] = FIELDS
) -> str:
    """The TOML `text` with the values in `fields` (FIELDS by default) replaced.
    Comments and other settings stay.

    A value already in the file is replaced where it is, keeping the comment after it. A value
    that is missing is added at the end of its table, or in a new table at the end of the file.
    """
    wanted: dict[str, dict[str, str]] = {}
    for name, (table, key) in fields.items():
        wanted.setdefault(table, {})[key] = _render(values[name])

    lines = text.splitlines()
    table = ""  # "" is the top of the file, before any [table]
    last_line: dict[str, int] = {}  # table -> index of its last line that has content
    done: set[tuple[str, str]] = set()
    for i, line in enumerate(lines):
        header = _TABLE_LINE.match(line)
        if header:
            table = re.sub(r"\s*\.\s*", ".", header.group(1).strip())
            last_line[table] = i
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        last_line[table] = i  # a value, or the rest of a multi-line one such as the domains list
        for key, value in wanted.get(table, {}).items():
            found = re.match(rf"^(\s*{re.escape(key)}\s*=\s*)(.*?)(\s*#.*)?$", line)
            if found:
                lines[i] = found.group(1) + value + (found.group(3) or "")
                done.add((table, key))
                break

    inserts: dict[int, list[str]] = {}
    appended: list[str] = []
    for name, keys in wanted.items():
        missing = [f"{key} = {value}" for key, value in keys.items() if (name, key) not in done]
        if not missing:
            continue
        if name in last_line:
            inserts.setdefault(last_line[name], []).extend(missing)
        else:
            appended += ["", f"[{name}]", *missing]

    out: list[str] = []
    for i, line in enumerate(lines):
        out.append(line)
        out.extend(inserts.get(i, []))
    out.extend(appended)
    return "\n".join(out).strip("\n") + "\n"


def _unsafe_message(path: Path) -> str:
    return (
        f"{path} is written in a way this screen can't update safely, so it was left "
        "as it was. Edit the file by hand, or change it back to the layout of config.example.toml."
    )


def _read_text(path: Path) -> str:
    """The text of the config file, or the header of a new one if there is no file yet."""
    try:
        return path.read_text(encoding="utf-8-sig") if path.exists() else NEW_FILE_HEADER
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError(f"Could not read {path}: {e}") from e


def _write_text(path: Path, text: str) -> None:
    """Replace the file in one step, so a crash can never leave a half-written config."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        with contextlib.suppress(OSError):  # best effort: the real problem is the one to report
            tmp.unlink(missing_ok=True)
        raise ConfigError(f"Could not write {path}: {e}") from e


def save_settings(new: Settings, path: Path | str | None = None) -> None:
    """Write the edited values of `new` into the config file (created if it does not exist).

    Raises ConfigError, leaving the file as it was, if the file can't be updated safely or
    can't be written.
    """
    path = Path(path) if path is not None else CONFIG_PATH
    old = _read_text(path)

    text = update_text(old, editable_values(new))
    try:
        reloaded = Settings.model_validate(tomllib.loads(text))
    except (tomllib.TOMLDecodeError, ValidationError):
        reloaded = None
    if reloaded != new:
        raise ConfigError(_unsafe_message(path))
    if path.exists() and text == old:
        return  # nothing changed
    _write_text(path, text)


# ----------------------------- the job board domains -------------------
_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*://")
_DOMAIN = re.compile(r"^[\w-]+(\.[\w-]+)+$")  # example.com, uk.indeed.com
_ITEM_WITH_COMMENT = re.compile(r'^\s*"([^"]*)"\s*,?\s*(#.*)$')  # "example.com",  # my favourite


class _Unsupported(Exception):
    """The domains list is written in a way that can't be edited in place."""


def clean_domain(raw: str) -> str:
    """What was typed, as a bare domain: 'https://Example.com/jobs?x=1' -> 'example.com'.

    Raises ConfigError, with a message to show, if it can't be a domain name.
    """
    domain = raw.strip().lower()
    if not domain:
        raise ConfigError("Type a domain first, like example.com.")
    domain = _SCHEME.sub("", domain)
    domain = re.split(r"[/?#]", domain, maxsplit=1)[0]
    if not _DOMAIN.match(domain):
        raise ConfigError(f"{raw.strip()!r} is not a domain name. Use a bare domain, like example.com.")
    return domain


def with_domains(settings: Settings, domains: list[str]) -> Settings:
    """`settings` searching only `domains`, validated. Nothing is written to the file.

    This is how a run uses just the job boards ticked in the Run tab. Raises ConfigError if
    the list is empty or has something that is not a domain.
    """
    if not domains:
        raise ConfigError("Select at least one job board to search.")
    data = settings.model_dump()
    data["search"]["domains"] = list(domains)
    try:
        return Settings.model_validate(data)
    except ValidationError as e:
        problems = "\n".join(f"  - {line}" for line in format_errors(e))
        raise ConfigError(f"These job boards can't be used:\n{problems}") from e


def _render_domains(domains: list[str], comments: dict[str, str] | None = None) -> list[str]:
    comments = comments or {}
    lines = ["domains = ["]
    for domain in domains:
        note = comments.get(domain)
        lines.append(f"    {json.dumps(domain, ensure_ascii=False)}," + (f"  {note}" if note else ""))
    lines.append("]")
    return lines


def _find_list_end(lines: list[str], start: int) -> tuple[int, str]:
    """(index of the line that closes the list opened on lines[start], the text after its `]`).

    Strings and comments are skipped, so a `]` inside them does not end the list.
    """
    depth = 0
    opened = False
    for i in range(start, len(lines)):
        line = lines[i]
        j = line.index("=") + 1 if i == start else 0
        quote = ""
        while j < len(line):
            c = line[j]
            if quote:
                if quote == '"' and c == "\\":
                    j += 1  # skip the escaped character
                elif c == quote:
                    quote = ""
            elif c in "\"'":
                if not opened:
                    raise _Unsupported  # the value is a string, not a list
                quote = c
            elif c == "#":
                break
            elif c == "[":
                depth += 1
                opened = True
            elif c == "]":
                depth -= 1
                if opened and depth == 0:
                    return i, line[j + 1 :]
            elif not opened and not c.isspace():
                raise _Unsupported  # the value is not a list
            j += 1
        if not opened:
            raise _Unsupported  # a list must start on the same line as its key
    raise _Unsupported


def update_domains_text(text: str, domains: list[str]) -> str:
    """The TOML `text` with its `domains = [...]` list (in [search]) replaced by `domains`.

    The list is written one domain per line. A comment after a domain stays with it, and a
    comment after the closing `]` stays. If there is no list yet, it is added at the end of
    [search] (or in a new [search] table). Everything else in the file is left as it is.
    """
    lines = text.splitlines()
    table = ""  # "" is the top of the file, before any [table]
    last_line: dict[str, int] = {}  # table -> index of its last line that has content
    start = None
    for i, line in enumerate(lines):
        header = _TABLE_LINE.match(line)
        if header:
            table = re.sub(r"\s*\.\s*", ".", header.group(1).strip())
            last_line[table] = i
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        last_line[table] = i
        if table == "search" and re.match(r"^\s*domains\s*=", line):
            start = i
            break

    if start is not None:
        end, rest = _find_list_end(lines, start)
        if rest.strip() and not rest.strip().startswith("#"):
            raise _Unsupported
        comments = {}
        for line in lines[start + 1 : end]:
            found = _ITEM_WITH_COMMENT.match(line)
            if found:
                comments[found.group(1).strip().lower()] = found.group(2)
        block = _render_domains(domains, comments)
        block[-1] += rest.rstrip()  # keeps "]  # my boards"
        lines[start : end + 1] = block
    else:
        block = _render_domains(domains)
        if "search" in last_line:
            at = last_line["search"] + 1
            lines[at:at] = block
        else:
            lines += ["", "[search]", *block]
    return "\n".join(lines).strip("\n") + "\n"


def save_domains(domains: list[str], path: Path | str | None = None) -> list[str]:
    """Write `domains` as the job board list of the config file. Returns the list as saved
    (cleaned, without repeats).

    Nothing else in the file changes. Before anything is written, the new text is read back
    and must give exactly the current settings with only the domains replaced. If it does not,
    ConfigError says so and the file is left as it was.
    """
    path = Path(path) if path is not None else CONFIG_PATH
    cleaned = list(dict.fromkeys(clean_domain(d) for d in domains))
    if not cleaned:
        raise ConfigError("Keep at least one job board: a search needs somewhere to look.")
    expected = with_domains(load_settings(path), cleaned)  # also refuses a broken config file
    old = _read_text(path)

    text = old
    try:
        text = update_domains_text(old, cleaned)
        reloaded = Settings.model_validate(tomllib.loads(text))
    except (_Unsupported, tomllib.TOMLDecodeError, ValidationError):
        reloaded = None
    if reloaded != expected:
        raise ConfigError(_unsafe_message(path))
    if path.exists() and text == old:
        return cleaned  # nothing changed
    _write_text(path, text)
    return cleaned


def add_domain(raw: str, path: Path | str | None = None) -> str:
    """Add what was typed (cleaned, see clean_domain) to the end of the list in the config file.

    Returns the domain as saved. Raises ConfigError if it is not a domain or is already there.
    """
    domain = clean_domain(raw)
    current = load_settings(path).search.domains
    if domain in current:
        raise ConfigError(f"{domain} is already in the list.")
    save_domains([*current, domain], path)
    return domain


def remove_domain(domain: str, path: Path | str | None = None) -> None:
    """Remove `domain` from the list in the config file. The last one can't be removed."""
    current = load_settings(path).search.domains
    if domain not in current:
        raise ConfigError(f"{domain} is not in the list. The file may have been edited meanwhile.")
    if len(current) == 1:
        raise ConfigError("This is the last job board. Add another one before removing it.")
    save_domains([d for d in current if d != domain], path)


# ----------------------------- the language of the interface -----------
def load_language(path: Path | str | None = None) -> str:
    """The saved language, or English if there is none or the file can't be read.

    The selector must never stop the app from starting: a broken config file is reported by
    the Run tab, which needs it, so here it just means "English".
    """
    try:
        return load_settings(path).ui.language
    except ConfigError:
        return DEFAULT_LANGUAGE


def save_language(code: str, path: Path | str | None = None) -> None:
    """Write the language of the interface as `language` in the [ui] table of the config file.

    Nothing else in the file changes. Like the other writers, it reads the new text back and
    refuses to write unless it gives exactly the current settings with only the language
    changed. If the language is already the saved one nothing is written, so choosing English
    on a fresh install does not create a file.
    """
    if code not in LANGUAGES:
        codes = ", ".join(LANGUAGES)
        raise ConfigError(f"{code!r} is not a language of the interface; use one of {codes}")
    path = Path(path) if path is not None else CONFIG_PATH
    current = load_settings(path)  # also refuses a broken config file
    if current.ui.language == code:
        return
    old = _read_text(path)

    # Job boards that are not written in the file follow the language, so they change with it.
    expected_data = {**current.model_dump(), "ui": {"language": code}}
    if "domains" not in (tomllib.loads(old).get("search") or {}):
        expected_data["search"] = {
            k: v for k, v in expected_data["search"].items() if k != "domains"
        }
    expected = Settings.model_validate(expected_data)

    text = old
    try:
        text = update_text(old, {"language": code}, UI_FIELDS)
        reloaded = Settings.model_validate(tomllib.loads(text))
    except (tomllib.TOMLDecodeError, ValidationError):
        reloaded = None
    if reloaded != expected:
        raise ConfigError(_unsafe_message(path))
    _write_text(path, text)
