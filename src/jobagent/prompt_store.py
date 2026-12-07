"""The system prompts of the AI steps: where they are read from and where they are saved.

There is one version of every prompt per language (en, es, pt, de, ru), because the user edits
the prompt in their own language and the AI follows it in that language. Every prompt has a
default that ships with the program (src/jobagent/prompts/<language>/*.txt) and an optional
customized copy that you write from the Prompts tab of the UI (data/prompts/<language>/*.txt).
Each language keeps its own copy: changing the language of the interface never loses an edit.
The customized copy wins. The data folder is the one Docker keeps outside the image, so your
changes survive restarts and rebuilds. The shipped files are never modified.

The file that is used for a language, in this order:
  1. the file named by the prompt's environment variable (JOBAGENT_QUERY_PROMPT, ...), if it
     is set. This advanced override existed before the UI did, so it keeps working. It is one
     file and it is used for every language.
  2. the customized copy of that language in data/prompts/<language>/
  3. the default of that language that ships with the program. If a language has no file for
     a prompt, the English one is used, so a missing translation never stops a run.

Next to each system prompt there is the message the program sends after it (the "human"
template, with the {placeholders} the code fills in). It is not editable, but it is written in
the same language so the AI gets one language, not two. Its placeholders are part of the code.

Before there were languages, a customized copy was data/prompts/<file>. It is still read as the
English copy, and it is replaced by data/prompts/en/<file> the first time that copy is saved.

A prompt is read every time a step starts, so a saved change is used by the next run, with
nothing to restart. No UI code in here.
"""

import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from dotenv import load_dotenv

from i18n import DEFAULT_LANGUAGE, LANGUAGES
from paths import CUSTOM_PROMPTS_DIR, DEFAULT_PROMPTS_DIR
from user_errors import UserError

load_dotenv()  # the environment variables below may be set in the .env file

# Every AI call sends the prompt, so a very long one is slow and costs money.
MAX_PROMPT_CHARS = 20_000


class PromptError(UserError):
    """A prompt can't be read or saved. str() is the English text; the UI shows
    user_errors.error_text(error, language). Raise it with a key of "error.prompt.*"."""


class PromptSource(StrEnum):
    DEFAULT = "default"  # the one that ships with the program
    CUSTOM = "custom"  # your copy, saved from the UI
    ENV = "env"  # a file named by an environment variable


@dataclass(frozen=True)
class PromptInfo:
    key: str  # same names as settings.models: parse, query, extract, score
    title: str  # English; the UI shows the translated one (ui/prompts_view.py)
    used_for: str  # English, same
    filename: str  # the system prompt, in every language folder
    human_filename: str  # the message sent after it, in every language folder
    env_var: str


# In the order you meet them: the profile first, then the steps of a run.
PROMPTS: dict[str, PromptInfo] = {
    info.key: info
    for info in (
        PromptInfo(
            "parse", "Read your CV",
            "Profile tab, \"Analyze with AI\": turns your CV and notes into a draft profile.",
            "parse_profile_system.txt", "parse_profile_human.txt", "JOBAGENT_PARSE_PROMPT",
        ),
        PromptInfo(
            "query", "Search queries",
            "Run step \"Generating search queries\": writes the searches sent to the job boards.",
            "generate_queries_system.txt", "generate_queries_human.txt", "JOBAGENT_QUERY_PROMPT",
        ),
        PromptInfo(
            "extract", "Read a job posting",
            "Run step \"Reading each job posting\": pulls the facts out of each page.",
            "extract_job_system.txt", "extract_job_human.txt", "JOBAGENT_EXTRACT_PROMPT",
        ),
        PromptInfo(
            "score", "Score a job",
            "Run step \"Scoring the jobs\": judges how well each job fits you.",
            "score_job_system.txt", "score_job_human.txt", "JOBAGENT_SCORE_PROMPT",
        ),
    )
}


def _info(key: str) -> PromptInfo:
    try:
        return PROMPTS[key]
    except KeyError:
        raise PromptError("error.prompt.unknown", name=repr(key), prompts=", ".join(PROMPTS)) from None


def _language(language: str) -> str:
    """A language we have prompts for. Anything else is English."""
    return language if language in LANGUAGES else DEFAULT_LANGUAGE


def _shipped(filename: str, language: str) -> Path:
    """The shipped file of a language, or the English one if that language lacks it."""
    path = DEFAULT_PROMPTS_DIR / _language(language) / filename
    return path if path.exists() else DEFAULT_PROMPTS_DIR / DEFAULT_LANGUAGE / filename


def default_path(key: str, language: str = DEFAULT_LANGUAGE) -> Path:
    return _shipped(_info(key).filename, language)


def human_path(key: str, language: str = DEFAULT_LANGUAGE) -> Path:
    return _shipped(_info(key).human_filename, language)


def custom_path(key: str, language: str = DEFAULT_LANGUAGE) -> Path:
    return CUSTOM_PROMPTS_DIR / _language(language) / _info(key).filename


def legacy_path(key: str) -> Path:
    """Where a customized copy was kept before there were languages. It counts as English."""
    return CUSTOM_PROMPTS_DIR / _info(key).filename


def env_override(key: str) -> Path | None:
    """The file named by the prompt's environment variable, or None if it is not set."""
    value = os.getenv(_info(key).env_var, "").strip()
    return Path(value) if value else None


def _read(path: Path) -> str:
    try:
        # utf-8-sig also accepts a file saved with a BOM, as some Windows editors do
        return path.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeDecodeError) as e:
        raise PromptError("error.prompt.read_failed", path=str(path), reason=str(e)) from e


def load_default(key: str, language: str = DEFAULT_LANGUAGE) -> str:
    """The prompt that ships with the program, in `language`."""
    return _read(default_path(key, language))


def load_human_template(key: str, language: str = DEFAULT_LANGUAGE) -> str:
    """The message sent to the AI after the system prompt, with its {placeholders}."""
    return _read(human_path(key, language))


def load_custom(key: str, language: str = DEFAULT_LANGUAGE) -> str | None:
    """Your customized prompt in `language`, or None if there is none (an empty file is none)."""
    language = _language(language)
    path = custom_path(key, language)
    if not path.exists() and language == DEFAULT_LANGUAGE:
        path = legacy_path(key)
    if not path.exists():
        return None
    return _read(path) or None


def is_customized(key: str, language: str = DEFAULT_LANGUAGE) -> bool:
    return load_custom(key, language) is not None


def source(key: str, language: str = DEFAULT_LANGUAGE) -> PromptSource:
    """Where the prompt in use comes from."""
    if env_override(key) is not None:
        return PromptSource.ENV
    return PromptSource.CUSTOM if is_customized(key, language) else PromptSource.DEFAULT


def load_prompt(key: str, language: str = DEFAULT_LANGUAGE) -> str:
    """The prompt the program uses right now in `language`. This is what the AI steps call."""
    override = env_override(key)
    if override is not None:
        text = _read(override)
        if not text:
            raise PromptError(
                "error.prompt.env_file_empty", path=str(override), env_var=_info(key).env_var
            )
        return text
    return load_custom(key, language) or load_default(key, language)


def save_prompt(key: str, text: str, language: str = DEFAULT_LANGUAGE) -> None:
    """Save your version of a prompt in `language`. It is used from the next run on."""
    default = load_default(key, language)  # also checks that the key is known
    text = text.replace("\r\n", "\n").strip()
    if not text:
        raise PromptError("error.prompt.empty")
    if len(text) > MAX_PROMPT_CHARS:
        raise PromptError(
            "error.prompt.too_long", length=f"{len(text):,}", limit=f"{MAX_PROMPT_CHARS:,}"
        )
    if text == default:
        reset_prompt(key, language)  # nothing customized: keep following the default
        return

    path = custom_path(key, language)
    temp = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temporary file and swap it in, so a run that starts at this very moment
        # never reads a half-written prompt.
        temp.write_text(text + "\n", encoding="utf-8")
        os.replace(temp, path)
        if _language(language) == DEFAULT_LANGUAGE:
            legacy_path(key).unlink(missing_ok=True)  # the new copy replaces the old location
    except OSError as e:
        temp.unlink(missing_ok=True)
        raise PromptError("error.prompt.save_failed", path=str(path), reason=str(e)) from e


def reset_prompt(key: str, language: str = DEFAULT_LANGUAGE) -> None:
    """Delete your customized copy in `language`, so the default is used again."""
    paths = [custom_path(key, language)]
    if _language(language) == DEFAULT_LANGUAGE:
        paths.append(legacy_path(key))
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as e:
            raise PromptError("error.prompt.delete_failed", path=str(path), reason=str(e)) from e
