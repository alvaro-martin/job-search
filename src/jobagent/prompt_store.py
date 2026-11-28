"""The system prompts of the AI steps: where they are read from and where they are saved.

Every prompt has a default that ships with the program (src/jobagent/prompts/*.txt) and an
optional customized copy that you write from the Prompts tab of the UI (data/prompts/*.txt).
The customized copy wins. The data folder is the one Docker keeps outside the image, so your
changes survive restarts and rebuilds. The shipped files are never modified.

The file that is used, in this order:
  1. the file named by the prompt's environment variable (JOBAGENT_QUERY_PROMPT, ...), if it
     is set. This advanced override existed before the UI did, so it keeps working.
  2. the customized copy in data/prompts/
  3. the default that ships with the program

A prompt is read every time a step starts, so a saved change is used by the next run, with
nothing to restart. No UI code in here.
"""

import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from dotenv import load_dotenv

from paths import CUSTOM_PROMPTS_DIR, DEFAULT_PROMPTS_DIR

load_dotenv()  # the environment variables below may be set in the .env file

# Every AI call sends the prompt, so a very long one is slow and costs money.
MAX_PROMPT_CHARS = 20_000


class PromptError(Exception):
    """A prompt can't be read or saved. The message is written to be shown in the UI."""


class PromptSource(StrEnum):
    DEFAULT = "default"  # the one that ships with the program
    CUSTOM = "custom"  # your copy, saved from the UI
    ENV = "env"  # a file named by an environment variable


@dataclass(frozen=True)
class PromptInfo:
    key: str  # same names as settings.models: parse, query, extract, score
    title: str
    used_for: str  # shown in the UI
    filename: str  # in both folders
    env_var: str


# In the order you meet them: the profile first, then the steps of a run.
PROMPTS: dict[str, PromptInfo] = {
    info.key: info
    for info in (
        PromptInfo(
            "parse", "Read your CV",
            "Profile tab, \"Analyze with AI\": turns your CV and notes into a draft profile.",
            "parse_profile_system.txt", "JOBAGENT_PARSE_PROMPT",
        ),
        PromptInfo(
            "query", "Search queries",
            "Run step \"Generating search queries\": writes the searches sent to the job boards.",
            "generate_queries_system.txt", "JOBAGENT_QUERY_PROMPT",
        ),
        PromptInfo(
            "extract", "Read a job posting",
            "Run step \"Reading each job posting\": pulls the facts out of each page.",
            "extract_job_system.txt", "JOBAGENT_EXTRACT_PROMPT",
        ),
        PromptInfo(
            "score", "Score a job",
            "Run step \"Scoring the jobs\": judges how well each job fits you.",
            "score_job_system.txt", "JOBAGENT_SCORE_PROMPT",
        ),
    )
}


def _info(key: str) -> PromptInfo:
    try:
        return PROMPTS[key]
    except KeyError:
        raise PromptError(f"Unknown prompt {key!r}. The prompts are: {', '.join(PROMPTS)}.") from None


def default_path(key: str) -> Path:
    return DEFAULT_PROMPTS_DIR / _info(key).filename


def custom_path(key: str) -> Path:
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
        raise PromptError(f"Could not read the prompt file {path}: {e}") from e


def load_default(key: str) -> str:
    """The prompt that ships with the program."""
    return _read(default_path(key))


def load_custom(key: str) -> str | None:
    """Your customized prompt, or None if there is none (an empty file counts as none)."""
    path = custom_path(key)
    if not path.exists():
        return None
    return _read(path) or None


def is_customized(key: str) -> bool:
    return load_custom(key) is not None


def source(key: str) -> PromptSource:
    """Where the prompt in use comes from."""
    if env_override(key) is not None:
        return PromptSource.ENV
    return PromptSource.CUSTOM if is_customized(key) else PromptSource.DEFAULT


def load_prompt(key: str) -> str:
    """The prompt the program uses right now. This is what the AI steps call."""
    override = env_override(key)
    if override is not None:
        text = _read(override)
        if not text:
            raise PromptError(f"The prompt file {override} ({_info(key).env_var}) is empty.")
        return text
    return load_custom(key) or load_default(key)


def save_prompt(key: str, text: str) -> None:
    """Save your version of a prompt. It is used from the next run on."""
    default = load_default(key)  # also checks that the key is known
    text = text.replace("\r\n", "\n").strip()
    if not text:
        raise PromptError("The prompt is empty. Write the instructions, or restore the default.")
    if len(text) > MAX_PROMPT_CHARS:
        raise PromptError(
            f"The prompt has {len(text):,} characters and the limit is {MAX_PROMPT_CHARS:,}. "
            "It is sent with every AI call, so a long one is slow and costs more."
        )
    if text == default:
        reset_prompt(key)  # nothing customized: keep following the default
        return

    path = custom_path(key)
    temp = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temporary file and swap it in, so a run that starts at this very moment
        # never reads a half-written prompt.
        temp.write_text(text + "\n", encoding="utf-8")
        os.replace(temp, path)
    except OSError as e:
        temp.unlink(missing_ok=True)
        raise PromptError(f"Could not save the prompt to {path}: {e}") from e


def reset_prompt(key: str) -> None:
    """Delete your customized copy, so the default is used again."""
    path = custom_path(key)
    try:
        path.unlink(missing_ok=True)
    except OSError as e:
        raise PromptError(f"Could not delete {path}: {e}") from e
