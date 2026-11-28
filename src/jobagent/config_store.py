"""Save the run settings (the ones the Run tab edits) to data/config.toml. No UI code in here.

Only the settings in FIELDS are touched. Everything else in the file stays as it is: the job
board domains, the models, extract_depth and your own comments. Python can read TOML but not
write it, so the file is edited in place, line by line, instead of being generated again.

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

from paths import CONFIG_PATH
from settings import ConfigError, Settings, format_errors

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

NEW_FILE_HEADER = (
    "# Job Agent settings. This file was created by the Run tab.\n"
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


def update_text(text: str, values: dict[str, int | str]) -> str:
    """The TOML `text` with the values in FIELDS replaced. Comments and other settings stay.

    A value already in the file is replaced where it is, keeping the comment after it. A value
    that is missing is added at the end of its table, or in a new table at the end of the file.
    """
    wanted: dict[str, dict[str, str]] = {}
    for name, (table, key) in FIELDS.items():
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


def save_settings(new: Settings, path: Path | str | None = None) -> None:
    """Write the edited values of `new` into the config file (created if it does not exist).

    Raises ConfigError, leaving the file as it was, if the file can't be updated safely or
    can't be written.
    """
    path = Path(path) if path is not None else CONFIG_PATH
    try:
        old = path.read_text(encoding="utf-8-sig") if path.exists() else NEW_FILE_HEADER
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError(f"Could not read {path}: {e}") from e

    text = update_text(old, editable_values(new))
    try:
        reloaded = Settings.model_validate(tomllib.loads(text))
    except (tomllib.TOMLDecodeError, ValidationError):
        reloaded = None
    if reloaded != new:
        raise ConfigError(
            f"{path} is written in a way this screen can't update safely, so it was left "
            "as it was. Edit the file by hand, or change it back to the layout of config.example.toml."
        )
    if path.exists() and text == old:
        return  # nothing changed

    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        with contextlib.suppress(OSError):  # best effort: the real problem is the one to report
            tmp.unlink(missing_ok=True)
        raise ConfigError(f"Could not write {path}: {e}") from e
